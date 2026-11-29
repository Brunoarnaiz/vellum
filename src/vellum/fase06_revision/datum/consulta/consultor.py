"""El consultor: lo que hay detrás de cada herramienta de consulta de Datum.

Viene de ``rag/resolver.py`` de hack-tc03, sin el respaldo por vectores: el chat siempre lo creaba sin vectorizador,
así que las respuestas son las mismas que daba Datum.

Estados de una respuesta (los mismos en todas las herramientas):
* RESUELTO       — un dato (un concepto de una entidad), en una o varias revisiones.
* VARIOS         — varios datos: el grupo entero cuando la pregunta no dice cuál, o una ficha.
* AMBIGUO        — falta algo para no confundirse (equipo, boquilla, elemento, concepto). Hay que preguntar.
* NO_ENCONTRADO  — no está en el JSON vigente. Se adjunta lo que hay en el documento de origen (sin RAG).
* SIN_DATOS      — el plano no tiene versión desglosada todavía.
* ERROR          — argumentos imposibles (TAG o concepto que no existen…).
"""

from __future__ import annotations

from typing import Any

from .conceptos import CATALOGO, CONCEPTOS, Concepto, filtrar_claves, resolver_concepto
from .datos import Datos, Version
from .identificadores import (claves_inexistentes, claves_por_numero, detectar_claves, detectar_rev, detectar_tags,
                              normalizar_clave, normalizar_tag)
from .servicios import es_basura, puntuar
from .texto import tokens

LIMITE_VALORES = 40          # más valores que esto en una respuesta → se pide concretar
CONFIANZA_BAJA = 0.6
METODOS_NO_GARANTIZADOS = {"OCR": "leído por OCR", "DECODED_TEXT": "leído de texto reparado",
                           "VISION": "leído por visión"}

PASOS = {
    "RESUELTO": "Responde con el valor, la unidad, la revisión y la página de la evidencia. Si hay avisos, dilos.",
    "VARIOS": "Enseña todos los valores con su etiqueta; no elijas uno si la pregunta no lo decía.",
    "AMBIGUO": "Pregunta al usuario cuál de las opciones quiere. No elijas tú.",
    "NO_ENCONTRADO": "Di que no está en el JSON validado y enseña lo que hay en el documento de origen "
                     "(evidencia_origen). Puedes afinar con buscar_en_documento.",
    "SIN_DATOS": "Di que ese plano aún no tiene versión validada.",
    "ERROR": "Corrige los argumentos (usa las opciones que se indican).",
}

# Palabras que no dicen qué dato se pide (para distinguir «¿qué hay de la N3?» de «¿material de la N3?»).
_VACIAS = {"que", "cual", "cuales", "cuanto", "cuanta", "cuantos", "de", "del", "la", "el", "los", "las", "lo", "en",
           "es", "son", "tiene", "tienen", "hay", "dame", "dime", "muestra", "ensename", "ver", "y", "a", "al", "por",
           "para", "con", "rev", "revision", "boquilla", "boquillas", "tobera", "conexion", "nozzle", "equipo",
           "plano", "sobre", "me", "una", "un", "su", "sus", "esta", "este", "esa", "ese", "valor", "dato", "datos",
           "info", "informacion", "todo", "todos", "resumen", "ficha", "the", "of", "what", "is"}


def _valor(f: dict) -> Any:
    return f.get("value_num") if f.get("value_num") is not None else f.get("value_text")


def _avisos_campo(f: dict, alertas_doc: dict[str, bool]) -> list[str]:
    av = []
    if not f.get("source_ref"):
        av.append(f"sin evidencia en el plano: valor inferido ({f.get('method') or 'sin método'})")
    m = METODOS_NO_GARANTIZADOS.get((f.get("method") or "").upper())
    if m:
        av.append(f"{m}: dato no garantizado")
    if f.get("data_alert") or alertas_doc.get(f.get("source_doc_id") or "", False):
        av.append("el documento tiene alerta de datos no garantizados")
    conf = f.get("confidence") if f.get("confidence") is not None else f.get("confidence_raw")
    if conf is not None and conf < CONFIANZA_BAJA:
        av.append(f"confianza baja ({conf:.2f})")
    vs = (f.get("validation_status") or "").upper()
    if vs in ("WARNING", "CONFLICT", "ERROR"):
        av.append(f"validación {vs}" + (f": {f.get('validation_note')}" if f.get("validation_note") else ""))
    st = (f.get("value_state") or "VALUE").upper()
    if st != "VALUE":
        av.append(f"estado {st}")
    if (f.get("value_origin") or "").upper() == "ENGINEER":
        av.append("valor cambiado por un ingeniero")
    return av


def _evidencia(f: dict) -> dict | None:
    if not (f.get("source_ref") or f.get("source_page_id")):
        return None
    return {"doc_id": f.get("source_doc_id"), "page_id": f.get("source_page_id"), "bbox_pt": f.get("source_bbox_pt"),
            "ref": f.get("source_ref"), "ref_type": f.get("source_ref_type"), "texto_leido": f.get("raw_text"),
            "metodo": f.get("method")}


def compactar_fila(celdas: list[dict]) -> dict:
    """Fila de tabla para el modelo: cabecera → texto (sin celdas vacías) y un recuadro de la fila para el visor."""
    cajas = [c["bbox_pt"] for c in celdas if c.get("bbox_pt") and c.get("texto")]
    caja = ({"x0": min(b["x0"] for b in cajas), "y0": min(b["y0"] for b in cajas),
             "x1": max(b["x1"] for b in cajas), "y1": max(b["y1"] for b in cajas)} if cajas else None)
    return {"celdas": [{"cabecera": c.get("cabecera"), "texto": c.get("texto"), "papel": c.get("papel")}
                       for c in celdas if c.get("texto")], "bbox_fila_pt": caja}


def _terminos_busqueda(c: Concepto) -> list[str]:
    """Términos para buscar el concepto en el documento: inglés del nombre de campo y etiqueta en español, con y sin
    tildes. Los pesos llevan «weight» delante o detrás («operating» solo encuentra temperaturas)."""
    from .texto import normalizar

    en = c.campo.replace("_", " ")
    if c.entidad == "WEIGHT":
        en = f"{en} weight"
    es = c.etiqueta.split("(")[0].strip()
    return list(dict.fromkeys([en, es, normalizar(es)]))


class Consultor:
    def __init__(self, datos: Datos):
        self.datos = datos

    # ================================================================ utilidades

    def _resolver_tag(self, pregunta: str, tag: str | None) -> tuple[str | None, dict | None]:
        tags = self.datos.tags()
        if tag:
            t = normalizar_tag(tag, tags)
            if not t:
                return None, self._salida("ERROR", motivo=f"No existe el equipo «{tag}».", opciones=tags)
            return t, None
        vistos = detectar_tags(pregunta, tags)
        if len(vistos) == 1:
            return vistos[0], None
        motivo = "La pregunta nombra varios equipos." if vistos else "La pregunta no dice de qué equipo."
        return None, self._salida("AMBIGUO", motivo=motivo, opciones=vistos or tags)

    def _alertas_doc(self, tag: str, rev: int | None) -> dict[str, bool]:
        return {d["doc_id"]: d["data_alert"] for d in self.datos.documentos(tag, rev)}

    @staticmethod
    def _salida(estado: str, **extra) -> dict:
        out = {"estado": estado}
        out.update({k: v for k, v in extra.items() if v not in (None, [], {})})
        out["siguiente_paso"] = PASOS[estado]
        return out

    def _fila_valor(self, v: Version, c: Concepto, f: dict, alertas: dict[str, bool]) -> dict:
        return {"rev": v.rev, "entidad_tipo": c.entidad, "entidad": f.get("entity_key"), "concepto": c.id,
                "etiqueta": c.etiqueta, "valor": _valor(f), "unidad": f.get("unit"),
                "origen": f.get("value_origin"), "confianza": f.get("confidence", f.get("confidence_raw")),
                "validacion": f.get("validation_status"), "evidencia": _evidencia(f),
                "avisos": _avisos_campo(f, alertas), "version": {"json_id": v.json_id, "origen": v.origen}}

    def _derivado(self, v: Version, c: Concepto) -> dict | None:
        if not c.deriva or c.deriva[0] != "resta":
            return None
        a, b = (CATALOGO[x] for x in c.deriva[1:])
        fa, fb = v.indice().get((a.entidad, a.campo)), v.indice().get((b.entidad, b.campo))
        if not (fa and fb) or _valor(fa[0]) is None or _valor(fb[0]) is None:
            return None
        try:
            val = float(_valor(fa[0])) - float(_valor(fb[0]))
        except (TypeError, ValueError):
            return None
        return {"rev": v.rev, "entidad_tipo": c.entidad, "entidad": fa[0].get("entity_key"), "concepto": c.id,
                "etiqueta": c.etiqueta, "valor": round(val, 3), "unidad": fa[0].get("unit"), "origen": "DERIVADO",
                "evidencia": _evidencia(fa[0]), "evidencia_2": _evidencia(fb[0]),
                "avisos": [f"calculado: {a.campo} − {b.campo}"], "version": {"json_id": v.json_id, "origen": v.origen}}

    # ================================================================ consultar_campo

    def consultar_campo(self, pregunta: str = "", tag: str | None = None, rev: int | None = None,
                        entidad: str | None = None, concepto: str | None = None) -> dict:
        pregunta = pregunta or ""
        tag, err = self._resolver_tag(pregunta, tag)
        if err:
            return err
        rev = int(rev) if rev not in (None, "") else detectar_rev(pregunta)
        versiones = self.datos.versiones(tag, rev)
        interp: dict[str, Any] = {"tag": tag, "revisiones": [v.rev for v in versiones] or ([rev] if rev else [])}
        if not versiones:
            otras = [v.rev for v in self.datos.versiones(tag)] if rev is not None else []
            motivo = f"{tag}" + (f" rev{rev}" if rev is not None else "") + " no tiene versión desglosada."
            if otras:
                motivo += f" Sí hay de las revisiones {otras}."
            return self._salida("SIN_DATOS", interpretacion=interp, motivo=motivo, opciones=otras)

        # ---- entidades (claves exactas)
        todas_claves = list(dict.fromkeys(k for v in versiones for k in v.claves()))
        claves: list[str] = []
        clave_ausente = None
        if entidad:
            k = normalizar_clave(entidad, todas_claves)
            if k:
                claves = [k]
            else:
                clave_ausente = entidad.strip().upper()
        else:
            claves = detectar_claves(pregunta, todas_claves)
            ausentes = claves_inexistentes(pregunta, todas_claves)
            if not claves and ausentes:
                clave_ausente = ausentes[0]
            elif not claves:
                posibles = claves_por_numero(pregunta, todas_claves)
                if posibles:
                    return self._salida("AMBIGUO", interpretacion=interp, opciones=posibles,
                                        motivo="«boquilla N» no dice la marca exacta: ¿cuál de estas?")
        tipos_fijados: set[str] = set()
        for k in claves:
            t = next((v.tipo_de_clave(k) for v in versiones if v.tipo_de_clave(k)), None)
            if t:
                tipos_fijados.add(t)
        if clave_ausente:
            tipos_fijados.add("NOZZLE")
        interp["entidades"] = claves or ([clave_ausente] if clave_ausente else [])

        # ---- conceptos
        metodo = "DICCIONARIO"
        avisos: list[str] = []
        if concepto:
            c = CATALOGO.get(concepto) or next((x for x in CONCEPTOS if x.id.lower() == concepto.lower()), None)
            if not c:
                return self._salida("ERROR", interpretacion=interp, motivo=f"No existe el concepto «{concepto}».",
                                    opciones=[x.id for x in CONCEPTOS if x.vocabulario == "json"])
            rc = resolver_concepto(pregunta, tipos_fijados) if pregunta else None
            if rc and rc.principal and c not in rc.grupo and rc.metodo == "DICCIONARIO":
                return self._salida(
                    "AMBIGUO", interpretacion=interp,
                    motivo=f"El concepto pedido ({c.id}) no encaja con lo que dice la pregunta.",
                    opciones=[{"concepto": x.id, "etiqueta": x.etiqueta} for x in [c] + rc.principal])
            principal, grupo, metodo = [c], [c], "EXPLICITO"
        else:
            rc = resolver_concepto(pregunta, tipos_fijados)
            if rc.ambiguo:
                return self._salida("AMBIGUO", interpretacion=interp, motivo=rc.motivo,
                                    opciones=[{"concepto": x.id, "etiqueta": x.etiqueta} for x in rc.principal])
            principal, grupo, metodo = rc.principal, rc.grupo, rc.metodo
            if rc.metodo == "NINGUNO":
                ident = set(tokens(tag)) | {k.lower() for k in claves} | set(tokens(clave_ausente or ""))
                contenido = [t for t in tokens(pregunta) if t not in _VACIAS and not t.isdigit() and t not in ident
                             and not (t.startswith("rev") and t[3:].isdigit())]
                if (claves or clave_ausente) and not contenido:
                    ents = tipos_fijados
                    principal = grupo = [x for x in CONCEPTOS if x.entidad in ents]
                    metodo = "FICHA"
                elif claves or clave_ausente:
                    principal = grupo = []
                    metodo = "NINGUNO"
                else:
                    return self._salida("AMBIGUO", interpretacion=interp, motivo="No reconozco qué dato pides.")
        interp["conceptos"] = [{"id": c.id, "etiqueta": c.etiqueta} for c in principal]
        interp["metodo_concepto"] = metodo

        # ---- valores
        alertas = self._alertas_doc(tag, rev)
        valores = [] if clave_ausente else self._valores(versiones, principal, claves, pregunta, alertas)
        if not valores and not clave_ausente:
            valores = [d for v in versiones for c in principal if (d := self._derivado(v, c))]
        if not valores and not clave_ausente and grupo and grupo != principal:
            valores = self._valores(versiones, grupo, claves, pregunta, alertas)

        if valores:
            usados = list(dict.fromkeys(x["concepto"] for x in valores))
            interp["conceptos"] = [{"id": u, "etiqueta": CATALOGO[u].etiqueta} for u in usados]
            if len(valores) > LIMITE_VALORES:
                ks = sorted({x["entidad"] for x in valores})
                revs = sorted({x["rev"] for x in valores if x["rev"] is not None})
                if len(ks) > 1:
                    return self._salida("AMBIGUO", interpretacion=interp, opciones=ks[:60],
                                        motivo=f"Salen {len(valores)} valores: ¿de qué elemento?")
                if len(revs) > 1:
                    return self._salida("AMBIGUO", interpretacion=interp, opciones=revs,
                                        motivo=f"Salen {len(valores)} valores: ¿de qué revisión?")
            distintos = {(x["concepto"], x["entidad"]) for x in valores}
            estado = "RESUELTO" if len(distintos) == 1 else "VARIOS"
            return self._salida(estado, interpretacion=interp, valores=valores, avisos=avisos)

        # ---- no está en el JSON: al documento de origen, sin RAG
        origen = self._buscar_origen(versiones, tag, rev, claves or ([clave_ausente] if clave_ausente else []),
                                     principal, pregunta)
        if clave_ausente:
            motivo = f"La entidad «{clave_ausente}» no está en el JSON de {tag}."
        elif principal:
            motivo = "Ese dato no está en el JSON vigente (" + ", ".join(c.etiqueta for c in principal) + ")."
        else:
            motivo = "No reconozco qué dato pides; se adjunta lo que hay en el documento de origen."
        return self._salida("NO_ENCONTRADO", interpretacion=interp, motivo=motivo, evidencia_origen=origen,
                            avisos=avisos)

    def _valores(self, versiones: list[Version], conceptos: list[Concepto], claves: list[str], pregunta: str,
                 alertas: dict[str, bool]) -> list[dict]:
        out = []
        for v in versiones:
            for c in conceptos:
                campos = v.indice().get((c.entidad, c.campo), [])
                if not campos:
                    continue
                ks_tipo = [k for k in claves if v.tipo_de_clave(k) == c.entidad]
                if ks_tipo:
                    campos = [f for f in campos if f.get("entity_key") in ks_tipo]
                elif claves:
                    continue            # la pregunta nombra otra entidad: este concepto no es de ella
                elif len({f.get("entity_key") for f in campos}) > 1 and c.entidad != "NOZZLE":
                    elegidas = filtrar_claves(pregunta, [f.get("entity_key") for f in campos])
                    campos = [f for f in campos if f.get("entity_key") in elegidas]
                out += [self._fila_valor(v, c, f, alertas) for f in campos]
        return out

    def _docs_de(self, versiones: list[Version], tag: str, rev: int | None) -> tuple[list[str], dict[str, dict]]:
        docs = {d["doc_id"]: d for d in self.datos.documentos(tag, rev)}
        ids = list(dict.fromkeys([*docs] + [d for v in versiones for d in v.documentos()]))
        return ids, docs

    def _buscar_origen(self, versiones: list[Version], tag: str, rev: int | None, claves: list[str],
                       conceptos: list[Concepto], pregunta: str) -> dict:
        """Lo que hay en las tablas del documento de origen: la fila de la entidad (con las columnas que el JSON
        no recoge) o, para datos del equipo, los fragmentos con el nombre del dato y su línea."""
        try:
            ids, docs = self._docs_de(versiones, tag, rev)
            out: dict[str, Any] = {}
            filas = []
            for k in claves[:3]:
                # la fila ya conocida por un campo de la entidad que cita una celda
                refs = [f for v in versiones for f in v.campos
                        if f.get("entity_key") == k and f.get("source_ref_type") == "TABLE_CELL" and f.get("source_ref")]
                vistas = set()
                for f in refs[:4]:
                    ev = self.datos.evidencia(f["source_ref"])
                    if ev and ev.get("fila") and (ev["table_id"], ev["row_idx"]) not in vistas:
                        vistas.add((ev["table_id"], ev["row_idx"]))
                        filas.append({"entidad": k, "doc_id": ev["doc_id"], "page_id": ev["page_id"],
                                      "table_id": ev["table_id"], "row_idx": ev["row_idx"],
                                      **compactar_fila(ev["fila"])})
                if not vistas:
                    for r in self.datos.filas_por_clave(ids, k):
                        filas.append({"entidad": k, **{x: y for x, y in r.items() if x != "celdas"},
                                      **compactar_fila(r["celdas"])})
            if filas:
                for r in filas:
                    r["doc_type"] = docs.get(r.get("doc_id"), {}).get("doc_type")
                out["filas"] = filas
            if not claves and conceptos:
                terms = [t for c in conceptos[:4] for t in _terminos_busqueda(c)]
                frag = self.datos.buscar_fragmentos(ids, terms)
                for r in frag:
                    r["doc_type"] = docs.get(r.get("doc_id"), {}).get("doc_type")
                if frag:
                    out["fragmentos"] = frag
            out["documentos"] = [{"doc_id": d, "doc_type": docs.get(d, {}).get("doc_type"),
                                  "alerta_datos": docs.get(d, {}).get("data_alert")} for d in ids]
            return out
        except Exception as e:
            return {"error": f"no se pudo buscar en el documento: {type(e).__name__}: {e}"[:300]}

    # ================================================================ buscar_boquilla_por_servicio

    def buscar_boquilla_por_servicio(self, servicio: str, tag: str | None = None, rev: int | None = None) -> dict:
        tag, err = self._resolver_tag(servicio, tag)
        if err:
            return err
        rev = int(rev) if rev not in (None, "") else detectar_rev(servicio)
        versiones = self.datos.versiones(tag, rev)
        interp = {"tag": tag, "revisiones": [v.rev for v in versiones], "servicio": servicio}
        if not versiones:
            return self._salida("SIN_DATOS", interpretacion=interp, motivo=f"{tag} no tiene versión desglosada.")
        alertas = self._alertas_doc(tag, rev)
        filas, basura = [], 0
        for v in versiones:
            for f in v.indice().get(("NOZZLE", "service"), []):
                texto = f.get("value_text") or ""
                if es_basura(texto):
                    basura += 1
                    continue
                p = puntuar(servicio, texto)
                if p > 0:
                    filas.append((p, v, f))
        avisos = [f"{basura} servicios descartados por ser basura del extractor (chapas, fondos, ratings)"] if basura else []
        if filas:
            mejor = max(p for p, _, _ in filas)
            top = [(v, f) for p, v, f in filas if p == mejor]
            res = [self._resumen_boquilla(v, f, alertas) for v, f in top]
            estado = "RESUELTO" if len({r["entidad"] for r in res}) == 1 else "VARIOS"
            return self._salida(estado, interpretacion=interp, boquillas=res[:LIMITE_VALORES], avisos=avisos)
        return self._salida("NO_ENCONTRADO", interpretacion=interp, avisos=avisos,
                            motivo="Ninguna boquilla tiene ese servicio en el JSON.")

    def _resumen_boquilla(self, v: Version, f: dict, alertas: dict[str, bool]) -> dict:
        k = f.get("entity_key")
        res = {"rev": v.rev, "entidad": k, "servicio": f.get("value_text"), "evidencia": _evidencia(f),
               "avisos": _avisos_campo(f, alertas)}
        datos = {}
        for campo in ("dn", "nps", "size", "rating_class", "rating", "facing", "s", "elevation", "theta", "orientation"):
            for g in v.indice().get(("NOZZLE", campo), []):
                if g.get("entity_key") == k and _valor(g) is not None:
                    datos[campo] = f"{_valor(g)}" + (f" {g['unit']}" if g.get("unit") else "")
        res["datos"] = datos
        return res

    # ================================================================ buscar_en_documento

    def buscar_en_documento(self, tag: str, rev: int | None = None, entidad: str | None = None,
                            texto: str | None = None, cabecera: str | None = None) -> dict:
        tag, err = self._resolver_tag("", tag)
        if err:
            return err
        if not (entidad or texto or cabecera):
            return self._salida("ERROR", motivo="Indica al menos entidad, texto o cabecera.")
        rev = int(rev) if rev not in (None, "") else None
        versiones = self.datos.versiones(tag, rev)
        ids, docs = self._docs_de(versiones, tag, rev)
        interp = {"tag": tag, "rev": rev, "entidad": entidad, "texto": texto, "cabecera": cabecera,
                  "documentos": [{"doc_id": d, "doc_type": docs.get(d, {}).get("doc_type")} for d in ids]}
        if not ids:
            return self._salida("SIN_DATOS", interpretacion=interp, motivo=f"No hay documentos de {tag}.")
        out: dict[str, Any] = {}
        if entidad and not (texto or cabecera):
            out["filas"] = [{**{x: y for x, y in r.items() if x != "celdas"}, **compactar_fila(r["celdas"])}
                            for r in self.datos.filas_por_clave(ids, entidad)]
        else:
            terms = [texto] if texto else []
            out["celdas"] = self.datos.buscar_celdas(ids, terms, [cabecera] if cabecera else None, entidad)
            if texto and not entidad:
                out["fragmentos"] = self.datos.buscar_fragmentos(ids, terms)
            if texto and not any(out.values()):
                palabras = [w for w in texto.split() if len(w) > 3][:5]
                if len(palabras) > 1:
                    out["celdas"] = self.datos.buscar_celdas(ids, palabras, [cabecera] if cabecera else None, entidad)
                    if not entidad:
                        out["fragmentos"] = self.datos.buscar_fragmentos(ids, palabras)
        for lista in out.values():
            for r in lista:
                d = docs.get(r.get("doc_id"), {})
                r["doc_type"], r["alerta_datos"] = d.get("doc_type"), d.get("data_alert")
        out = {k: v for k, v in out.items() if v}
        if not out:
            return self._salida("NO_ENCONTRADO", interpretacion=interp, motivo="Nada coincide en los documentos.")
        n = sum(len(v) for v in out.values())
        return self._salida("RESUELTO" if n == 1 else "VARIOS", interpretacion=interp, **out)

    # ================================================================ ver_evidencia

    def ver_evidencia(self, ref: str) -> dict:
        if not ref:
            return self._salida("ERROR", motivo="Falta ref (source_ref de un valor).")
        ev = self.datos.evidencia(ref)
        if not ev:
            return self._salida("NO_ENCONTRADO", motivo=f"No hay fragmento ni celda con id {ref}.")
        if ev.get("fila"):
            ev["fila"] = compactar_fila(ev["fila"])
        return self._salida("RESUELTO", evidencia=ev)

    # ================================================================ listar_conceptos

    def listar_conceptos(self, tag: str | None = None, rev: int | None = None) -> dict:
        if not tag:
            return self._salida("VARIOS", conceptos=[{"concepto": c.id, "etiqueta": c.etiqueta}
                                                     for c in CONCEPTOS if c.vocabulario == "json"])
        tag, err = self._resolver_tag("", tag)
        if err:
            return err
        versiones = self.datos.versiones(tag, int(rev) if rev not in (None, "") else None)
        if not versiones:
            return self._salida("SIN_DATOS", motivo=f"{tag} no tiene versión desglosada.")
        cuenta: dict[tuple[str, str], int] = {}
        for v in versiones:
            for k, fs in v.indice().items():
                cuenta[k] = max(cuenta.get(k, 0), len(fs))
        out = []
        for (e, f), n in sorted(cuenta.items()):
            c = CATALOGO.get(f"{e}.{f}")
            out.append({"concepto": f"{e}.{f}", "etiqueta": c.etiqueta if c else "(sin etiqueta en el diccionario)",
                        "elementos": n})
        return self._salida("VARIOS", interpretacion={"tag": tag, "revisiones": [v.rev for v in versiones]},
                            conceptos=out)
