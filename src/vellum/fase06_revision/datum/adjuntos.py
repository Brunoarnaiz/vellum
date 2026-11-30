"""PDF adjuntos al chat de Datum y su alta como plano o revisión: lo mismo que «Subir plano» y «Subir revisión» de la
web, pero desde la conversación.

1. La web pide sitio (``nuevo``): se validan nombre y tamaño, se guarda ``meta.json`` en el bucket privado ``datum``
   (``<user_id>/<adjunto_id>/``) y se firma la subida; el navegador sube el PDF directo a Storage, sin pasar por la
   API (Vercel no admite cuerpos de más de 4,5 MB). El turno lleva la línea ``[Adjunto] … adjunto_id=…`` en la cola.
2. ``planificar_alta_documento`` (no escribe): decide si es la revisión siguiente de un plano que el usuario ve o un
   plano nuevo, y se lo pregunta a la Edge Function ``documents-upload`` (``accion: plan``) con el JWT del usuario: ella
   tiene la lógica de planos (port de ``fase01_ingesta/revisiones.py``) y comprueba si puede escribir. El plan queda en
   la conversación con su tarjeta y el botón «Registrar».
3. ``registrar_documento`` (escribe, solo tras el clic): ``subir`` → el PDF pasa del bucket ``datum`` a la URL firmada
   de ``documents`` → ``confirmar`` (documento, equipo y acceso del plano en una transacción, con el usuario de dueño).
   Si la ruta que da ``subir`` no es la planificada (entró otra revisión entre medias), no se escribe nada.

El TAG y el tipo los saca el modelo del nombre del fichero y del texto del principio; aquí no se importa la fase 01
(ninguna fase importa de otra): quien planifica es la Edge Function.

Viene de ``chat/adjuntos.py`` de hack-tc03 (carpeta local del usuario, planes en disco y escritura en Databricks).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import tempfile
import uuid
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

from vellum.core.almacen import AlmacenError

BUCKET = "datum"
MAX_BYTES = 50 * 1024 * 1024          # el de documents-upload y el de Storage por defecto
MAX_POR_TURNO = 5
TEXTO_MAX = 4000
TIPOS = ("GA", "DATASHEET", "ORIENTATION", "STRUCTURE", "OTHER")
ID_RE = re.compile(r"^[0-9a-f]{12}$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
FUNCION = "documents-upload"


class AdjuntoError(ValueError):
    """Un adjunto que no se acepta (no es PDF, pasa del tamaño…): se le explica al usuario tal cual."""


# ------------------------------------------------------------------ el adjunto en Storage

def nombre_limpio(file_name: str) -> str:
    name = PurePosixPath((file_name or "").replace("\\", "/")).name.strip()
    if not name.lower().endswith(".pdf") or len(name) < 5:
        raise AdjuntoError("Solo se pueden adjuntar PDF")
    if len(name) > 200:
        raise AdjuntoError("El nombre del fichero es demasiado largo")
    return name


def _clave(user_id: str, aid: str, nombre: str = "") -> str:
    return f"{user_id}/{aid}/{nombre}".rstrip("/")


def publico(meta: dict[str, Any]) -> dict[str, Any]:
    return {k: meta.get(k) for k in ("adjunto_id", "file_name", "size", "sha256", "page_count")}


def nuevo(db, user_id: str, *, file_name: str, size: int, sha256: str, page_count: int | None = None,
          texto: str = "") -> dict[str, Any]:
    """Sitio para un adjunto: guarda su meta.json y devuelve su id y la subida firmada para el navegador."""
    name = nombre_limpio(file_name)
    if not isinstance(size, int) or size <= 0:
        raise AdjuntoError("size: los bytes del fichero")
    if size > MAX_BYTES:
        raise AdjuntoError(f"El PDF pasa de {MAX_BYTES // (1024 * 1024)} MB")
    if not SHA_RE.match(sha256 or ""):
        raise AdjuntoError("sha256: 64 caracteres hexadecimales en minúscula")
    if page_count is not None and not (isinstance(page_count, int) and 0 < page_count < 100_000):
        raise AdjuntoError("page_count no válido")
    aid = uuid.uuid4().hex[:12]
    meta = {"adjunto_id": aid, "file_name": name, "size": size, "sha256": sha256, "page_count": page_count,
            "texto": " ".join((texto or "").split())[:TEXTO_MAX],
            "creado": dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat()}
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / "meta.json"
        f.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        db.subir(BUCKET, _clave(user_id, aid, "meta.json"), f, "application/json")
    return {**publico(meta), "subida": {"bucket": BUCKET, **db.firmar_subida(BUCKET, _clave(user_id, aid, name))}}


def leer(db, user_id: str, aid: str) -> dict[str, Any] | None:
    """El meta.json de un adjunto del usuario, o None si no existe (o es de otro: la clave lleva su user_id)."""
    aid = (aid or "").strip()
    if not (user_id and ID_RE.match(aid)):
        return None
    try:
        return json.loads(db.bajar(BUCKET, _clave(user_id, aid, "meta.json")).read_text(encoding="utf-8"))
    except (AlmacenError, OSError, ValueError):
        return None


def fichero(db, user_id: str, meta: dict[str, Any]) -> bytes:
    """Los bytes del PDF que subió el navegador. AlmacenError si no llegó a subirse."""
    return db.bajar(BUCKET, _clave(user_id, meta["adjunto_id"], meta["file_name"])).read_bytes()


def borrar(db, user_id: str, aid: str) -> bool:
    if not (user_id and ID_RE.match(aid or "")):
        return False
    return db.borrar_ficheros(BUCKET, _clave(user_id, aid)) > 0


def _mb(size: int) -> str:
    return f"{size / 1024 / 1024:.1f}".replace(".", ",") + " MB"


def linea_cola(meta: dict[str, Any]) -> str:
    """La línea del adjunto en la cola del turno: la web la pinta como un chip y el modelo lee el adjunto_id."""
    pags = meta.get("page_count")
    return (f"[Adjunto] «{meta['file_name']}» · adjunto_id={meta['adjunto_id']}"
            + (f" · {pags} pág." if pags else "") + f" · {_mb(int(meta.get('size') or 0))}")


# ------------------------------------------------------------------ Edge Function y Storage, con la sesión del usuario

class Subidas:
    """Lo que habla con Supabase en nombre del usuario: la Edge Function documents-upload y la subida firmada."""

    def __init__(self, supabase_url: str | None = None, apikey: str | None = None):
        self.url = (supabase_url or os.environ.get("SUPABASE_URL") or "").rstrip("/")
        self.apikey = (apikey or os.environ.get("SUPABASE_PUBLISHABLE_KEY") or os.environ.get("SUPABASE_ANON_KEY")
                       or os.environ.get("SUPABASE_SECRET_KEY") or "")

    def funcion(self, token: str, cuerpo: dict[str, Any]) -> tuple[int, dict[str, Any]]:
        import requests

        try:
            r = requests.post(f"{self.url}/functions/v1/{FUNCION}", json=cuerpo, timeout=120,
                              headers={"Authorization": f"Bearer {token}", "apikey": self.apikey})
        except requests.RequestException as e:
            return 503, {"detail": f"No se pudo contactar con {FUNCION}: {type(e).__name__}"}
        try:
            datos = r.json()
        except ValueError:
            datos = {"detail": r.text[:300]}
        return r.status_code, datos if isinstance(datos, dict) else {"detail": str(datos)[:300]}

    def subir(self, bucket: str, path: str, token: str, datos: bytes) -> None:
        import requests

        ruta = "/".join(quote(p) for p in path.split("/"))
        r = requests.put(f"{self.url}/storage/v1/object/upload/sign/{bucket}/{ruta}", params={"token": token},
                         data=datos, timeout=300,
                         headers={"apikey": self.apikey, "x-upsert": "true", "Content-Type": "application/pdf"})
        if r.status_code >= 300:
            raise AlmacenError(f"Storage no aceptó el fichero: {r.status_code} {r.text[:200]}")


# ------------------------------------------------------------------ herramientas

DEFINICIONES: list[dict[str, Any]] = [
    {"name": "planificar_alta_documento", "position": 82, "skill": "documentos", "read_only": True,
     "description": ("Previsualiza SIN ESCRIBIR el alta de un PDF que el usuario ha adjuntado en el chat (línea "
                     "[Adjunto] … adjunto_id=…): si entra como la revisión siguiente de un plano que ya existe (lo mismo "
                     "que «Subir revisión») o como plano nuevo (lo mismo que «Subir plano»). Pasa el TAG y el tipo que "
                     "digan el nombre del fichero o el usuario. Devuelve plan_id y la tarjeta con el botón «Registrar»."),
     "input_schema": {"type": "object", "properties": {
         "adjunto_id": {"type": "string", "description": "adjunto_id de la línea [Adjunto] del mensaje."},
         "tag": {"type": "string", "description": "TAG del equipo (del nombre del fichero o del usuario), p. ej. 30V07."},
         "doc_type": {"type": "string", "enum": list(TIPOS),
                      "description": ("GA (plano general, GAD_), DATASHEET (hoja de datos, HDM_), ORIENTATION "
                                      "(VESOR_), STRUCTURE (ESTRUCTURA_) u OTHER.")},
         "revision_de": {"type": "string", "description": "doc_id (o nombre de fichero) del plano del que es revisión."},
         "como": {"type": "string", "enum": ["REVISION", "NUEVO"],
                  "description": "Fuerza revisión de un plano existente o plano nuevo (por defecto se decide solo)."},
         "rev": {"type": "integer", "description": "Revisión de un plano NUEVO (las revisiones se numeran solas)."}},
         "required": ["adjunto_id"]}},
    {"name": "registrar_documento", "position": 83, "skill": "documentos", "read_only": False,
     "description": ("Registra el PDF del plan devuelto por planificar_alta_documento: lo sube a Storage y lo da de alta "
                     "en documents (privado, del usuario). Solo se ejecuta tras pulsar el usuario «Registrar» en la "
                     "tarjeta; sin ese clic devuelve PENDIENTE_PERMISO."),
     "input_schema": {"type": "object", "properties": {
         "plan_id": {"type": "string", "description": "plan_id (doc-…) devuelto por planificar_alta_documento."}},
         "required": ["plan_id"]}},
]

COLUMNAS_DOC = ["doc_id", "file_name", "tag", "doc_type", "doc_type_hint", "rev", "is_latest", "ingest_status",
                "content_sha256"]


def _tipo(r: dict[str, Any]) -> str:
    return r.get("doc_type") or r.get("doc_type_hint") or "OTHER"


def _fila(r: dict[str, Any]) -> dict[str, Any]:
    return {"doc_id": r["doc_id"], "file_name": r.get("file_name"), "tag": r.get("tag"), "tipo": _tipo(r),
            "rev": r.get("rev"), "ingest_status": r.get("ingest_status")}


def _vigentes(docs: list[dict[str, Any]], tag: str, tipo: str) -> list[dict[str, Any]]:
    return [r for r in docs if (r.get("tag") or "").upper() == tag and _tipo(r) == tipo
            and str(r.get("is_latest")).lower() == "true" and r.get("ingest_status") != "DUPLICATE"]


def _sesion(ctx) -> dict[str, Any] | None:
    if not (ctx.user_id and getattr(ctx, "token", None)):
        return {"estado": "ERROR", "motivo": "Registrar documentos necesita un usuario con sesión en la web.",
                "siguiente_paso": "Dile al usuario que entre con su cuenta en la web y adjunte el PDF allí."}
    return None


def _subidas(ctx) -> Subidas:
    return getattr(ctx, "subidas", None) or Subidas()


def _cuerpo(plan: dict[str, Any], meta: dict[str, Any], accion: str) -> dict[str, Any]:
    destino = ({"tipo": "revision", "doc_id": plan["revision_de"]} if plan["como"] == "REVISION"
               else {"tipo": "plano", "tag": plan["tag"], "doc_type": plan["doc_type"], "rev": plan.get("rev")})
    return {"accion": accion, **destino, "file_name": meta["file_name"], "sha256": meta["sha256"],
            "size": int(meta["size"]), "page_count": meta.get("page_count")}


def _rev(v: Any) -> int | None:
    if v in (None, ""):
        return None
    try:
        return int(str(v).strip().lower().removeprefix("rev").strip())
    except ValueError:
        raise AdjuntoError(f"La revisión tiene que ser un número entero (llegó «{v}»)") from None


def planificar(args: dict[str, Any], ctx, _cat=None) -> dict[str, Any]:
    """Qué pasará al registrar el adjunto. No escribe: pregunta a documents-upload con ``accion: plan``."""
    err = _sesion(ctx)
    if err:
        return err
    aid = str(args.get("adjunto_id") or "").strip()
    meta = leer(ctx.db_escritura, ctx.user_id, aid)
    if meta is None:
        return {"estado": "ERROR", "motivo": f"No encuentro el adjunto «{aid}» de este usuario.",
                "siguiente_paso": "Pide al usuario que adjunte el PDF otra vez (clip o arrastrándolo al chat)."}
    como = str(args.get("como") or "").strip().upper() or None
    if como not in (None, "REVISION", "NUEVO"):
        return {"estado": "ERROR", "motivo": "como solo admite REVISION o NUEVO."}
    try:
        rev_arg = _rev(args.get("rev"))
    except AdjuntoError as e:
        return {"estado": "ERROR", "motivo": str(e)}

    docs = ctx.db.leer("documents", COLUMNAS_DOC)                 # los que ve el usuario (RLS)
    mismo = next((r for r in docs if r.get("content_sha256") == meta["sha256"]), None)
    if mismo:
        return {"estado": "YA_REGISTRADO", "documento": _fila(mismo), "resumen": f"ya está como {mismo['file_name']}",
                "motivo": f"Ese PDF ya está registrado como {mismo['file_name']} ({mismo['doc_id']}).",
                "siguiente_paso": "Dile al usuario dónde está; el mismo fichero no se registra dos veces."}

    # los TAG que ve el usuario: los de sus planos y los de sus equipos (un equipo puede no tener aún documentos)
    equipos = ctx.db.leer("equipment", ["tag"])
    conocidos = sorted({(r.get("tag") or "").upper() for r in [*docs, *equipos] if r.get("tag")})
    texto = f"{meta['file_name']} {meta.get('texto') or ''}".upper()
    en_texto = [t for t in conocidos if len(t) >= 4 and re.search(rf"(?<![A-Z0-9]){re.escape(t)}(?![A-Z0-9])", texto)]
    tag = str(args.get("tag") or "").strip().upper() or (en_texto[0] if len(en_texto) == 1 else None)
    tipo = str(args.get("doc_type") or "").strip().upper() or None
    if tipo and tipo not in TIPOS:
        return {"estado": "ERROR", "motivo": f"Tipo de documento desconocido: {tipo}.", "opciones": list(TIPOS)}

    padre = None
    de = None if como == "NUEVO" else (str(args.get("revision_de") or "").strip() or None)
    if de:
        padre = next((r for r in docs if de in (r["doc_id"], r.get("file_name"))), None)
        if padre is None:
            return {"estado": "ERROR", "motivo": f"No veo ningún plano «{de}».",
                    "opciones": [_fila(r) for r in _vigentes(docs, tag, tipo)] if tag and tipo else [],
                    "siguiente_paso": "Pregunta de qué plano es revisión (doc_id) o si es un plano nuevo."}
    elif como != "NUEVO":
        if not tag:
            return {"estado": "AMBIGUO", "motivo": "No sé de qué equipo es este PDF: ni el nombre ni el texto dan un "
                    "TAG que conozca.", "aclaracion": "¿De qué equipo (TAG) es?",
                    "opciones": en_texto or conocidos[:40], "file_name": meta["file_name"],
                    "texto_primera_pagina": (meta.get("texto") or "")[:600],
                    "siguiente_paso": ("Si el nombre del fichero lleva el TAG (GAD_<TAG>_revN…), vuelve a planificar "
                                       "con tag; si no, pregúntalo (o si es de un equipo nuevo).")}
        if not tipo:
            return {"estado": "AMBIGUO", "motivo": f"No sé qué tipo de documento es «{meta['file_name']}».",
                    "aclaracion": "¿Es un GA, una hoja de datos (DATASHEET), un VESOR (ORIENTATION) o una estructura?",
                    "opciones": list(TIPOS),
                    "siguiente_paso": "Dedúcelo del prefijo del nombre o pregúntalo, y vuelve a planificar con doc_type."}
        cands = _vigentes(docs, tag, tipo)
        if len(cands) > 1:
            return {"estado": "AMBIGUO", "motivo": f"{tag} tiene {len(cands)} planos {tipo} vigentes: no sé de cuál "
                    "es revisión.", "aclaracion": "¿De qué plano es revisión (o es un plano nuevo)?",
                    "opciones": [_fila(r) for r in cands],
                    "siguiente_paso": "Pregunta cuál y vuelve a planificar con revision_de=<doc_id>, o con como=NUEVO."}
        if cands:
            padre = cands[0]
        elif como == "REVISION":
            return {"estado": "SIN_DATOS", "motivo": f"No hay ningún plano {tipo} vigente de {tag} que veas del que "
                    "esto pueda ser revisión.", "siguiente_paso": "Pregunta si es un plano nuevo (como=NUEVO)."}
    if padre is None and not (tag and tipo):
        return {"estado": "AMBIGUO", "motivo": "Para un plano nuevo hacen falta el TAG y el tipo.",
                "aclaracion": "¿De qué equipo es y qué tipo de documento?", "opciones": list(TIPOS)}

    plan = ({"como": "REVISION", "revision_de": padre["doc_id"], "tag": padre.get("tag"), "doc_type": _tipo(padre),
             "rev": None} if padre else {"como": "NUEVO", "revision_de": None, "tag": tag, "doc_type": tipo,
                                          "rev": rev_arg})
    estado, r = _subidas(ctx).funcion(ctx.token, _cuerpo(plan, meta, "plan"))
    if estado >= 400 or "documento" in r:
        detalle = str(r.get("detail") or r.get("message") or f"{FUNCION} respondió {estado}")
        if estado == 409 and "ya está registrado" in detalle or "documento" in r:
            return {"estado": "YA_REGISTRADO", "motivo": detalle if estado >= 400 else "Ese PDF ya está registrado.",
                    "siguiente_paso": "Dile al usuario que ese fichero ya está en el sistema."}
        return {"estado": "ERROR", "motivo": detalle,
                "siguiente_paso": "Explícale al usuario por qué no se puede registrar así y qué haría falta."}

    avisos: list[str] = []
    if padre:
        plan["rev"] = r.get("rev")
        entra = f"rev{r.get('rev')} del plano de {padre.get('file_name')}"
        sustituye = r.get("supersedes")
        equipo_nuevo = False
        if tag and padre.get("tag") and tag != padre["tag"].upper():
            avisos.append(f"El PDF parece de {tag}, pero el plano elegido es de {padre['tag']}.")
        if tipo and tipo != _tipo(padre):
            avisos.append(f"El PDF parece {tipo}, pero el plano elegido es {_tipo(padre)}.")
    else:
        plan["tag"], plan["doc_type"], plan["rev"] = r.get("tag") or tag, r.get("doc_type") or tipo, r.get("rev")
        entra = f"plano nuevo {plan['doc_type']}" + (f" (rev{plan['rev']})" if plan["rev"] is not None else "")
        sustituye = None
        equipo_nuevo = bool(r.get("equipo_nuevo"))
        parecidos = r.get("parecidos") or []
        if parecidos:
            avisos.append(f"{plan['tag']} ya tiene {len(parecidos)} plano(s) {plan['doc_type']} "
                          f"({', '.join(p.get('file_name') or p['doc_id'] for p in parecidos[:3])}): este abre un "
                          "plano aparte. Si es una revisión, vuelve a planificar con revision_de.")

    plan_id = f"doc-{uuid.uuid4().hex[:8]}"
    pags = meta.get("page_count")
    datos = [{"k": "Fichero", "v": f"{meta['file_name']} · {pags or '?'} pág. · {_mb(int(meta['size']))}"},
             {"k": "Equipo", "v": (plan["tag"] or "—") + (" (equipo nuevo)" if equipo_nuevo else "")},
             {"k": "Tipo", "v": plan["doc_type"] or "—"},
             {"k": "Entra como", "v": entra}]
    if sustituye:
        datos.append({"k": "Sustituye a", "v": str(sustituye.get("file_name"))
                      + (f" (rev{sustituye['rev']})" if sustituye.get("rev") is not None else "")})
    datos.append({"k": "Acceso", "v": "privado, tuyo" if not padre else "el del plano"})
    permiso = {"tipo": "documento", "titulo": f"Alta de documento {plan_id}", "datos": datos, "boton": "Registrar",
               "mensaje": f"Registra el documento del plan {plan_id}",
               "nota": "Nada se escribe hasta que pulses «Registrar»: entonces se sube el PDF y se da de alta."}
    res = {"estado": "RESUELTO", "plan_id": plan_id, "adjunto_id": aid, **plan,
           "previsto": {"storage_path": r.get("storage_path"), "rev": plan["rev"]},
           "documento": {"file_name": meta["file_name"], "tag": plan["tag"], "tipo": plan["doc_type"],
                         "rev": plan["rev"], "page_count": pags},
           "sustituye": sustituye, "equipo_nuevo": equipo_nuevo, "avisos": avisos, "permiso": permiso,
           "resumen": f"{plan_id} · {entra} · pulsa «Registrar»",
           "siguiente_paso": ("Resume en 2-3 líneas qué se va a registrar y los avisos, y pide que pulse «Registrar» "
                              "en la tarjeta. No llames a registrar_documento hasta que llegue «[El usuario ha "
                              f"pulsado «Registrar» en el plan {plan_id}]».")}
    ctx.planes[plan_id] = res
    return res


def registrar(args: dict[str, Any], ctx, _cat=None) -> dict[str, Any]:
    """Sube el PDF y lo da de alta con documents-upload (subir → Storage → confirmar). Solo tras «Registrar»."""
    plan_id = str(args.get("plan_id") or "").strip()
    plan = ctx.planes.get(plan_id)
    if plan is None or not plan_id.startswith("doc-"):
        return {"estado": "ERROR", "motivo": f"El plan de alta «{plan_id}» no está en esta conversación.",
                "siguiente_paso": "Vuelve a llamar a planificar_alta_documento con el adjunto_id."}
    if plan_id not in ctx.permitidos:
        return {"estado": "PENDIENTE_PERMISO", "plan_id": plan_id, "tag": plan.get("tag"), "rev": plan.get("rev"),
                "permiso": plan.get("permiso"), "resumen": f"esperando «Registrar» · {plan_id}",
                "motivo": f"Falta pulsar «Registrar» en la tarjeta del plan {plan_id}.",
                "siguiente_paso": "Pide al usuario que pulse «Registrar» en la tarjeta."}
    ctx.permitidos.discard(plan_id)                     # el permiso vale una sola vez
    err = _sesion(ctx)
    if err:
        return err
    db = ctx.db_escritura
    meta = leer(db, ctx.user_id, plan["adjunto_id"])
    if meta is None:
        return {"estado": "ERROR", "motivo": "El PDF adjunto ya no está (se quitó o ya se registró).",
                "siguiente_paso": "Pide al usuario que lo adjunte otra vez y vuelve a planificar."}
    try:
        datos = fichero(db, ctx.user_id, meta)
    except AlmacenError:
        return {"estado": "ERROR", "motivo": "El PDF no llegó a subirse entero.",
                "siguiente_paso": "Pide al usuario que lo adjunte otra vez y vuelve a planificar."}
    if not datos.startswith(b"%PDF-"):
        return {"estado": "ERROR", "motivo": f"«{meta['file_name']}» no es un PDF."}
    if len(datos) != int(meta["size"]) or hashlib.sha256(datos).hexdigest() != meta["sha256"]:
        return {"estado": "ERROR", "motivo": "El fichero subido no es el que se adjuntó (tamaño o SHA-256).",
                "siguiente_paso": "Pide al usuario que lo adjunte otra vez."}

    sub = _subidas(ctx)
    estado, s = sub.funcion(ctx.token, _cuerpo(plan, meta, "subir"))
    if estado >= 400:
        return {"estado": "ERROR", "motivo": str(s.get("detail") or f"{FUNCION} respondió {estado}")}
    doc = s.get("documento")                            # ya estaba: el mismo fichero de la misma persona
    if doc is None:
        if s.get("path") != (plan.get("previsto") or {}).get("storage_path"):
            return {"estado": "ERROR", "motivo": "El plano ha cambiado desde la vista previa (ha entrado otra "
                    "revisión). No se ha escrito nada.",
                    "siguiente_paso": "Vuelve a planificar y enseña el plan nuevo antes de registrar."}
        try:
            sub.subir(s["bucket"], s["path"], s["token"], datos)
        except AlmacenError as e:
            return {"estado": "ERROR", "motivo": str(e)}
        estado, c = sub.funcion(ctx.token, _cuerpo(plan, meta, "confirmar"))
        if estado >= 400:
            return {"estado": "ERROR", "motivo": str(c.get("detail") or f"{FUNCION} respondió {estado}")}
        doc = c.get("documento") or {}
    borrar(db, ctx.user_id, meta["adjunto_id"])
    doc = {k: doc.get(k) for k in ("doc_id", "file_name", "tag", "doc_type_hint", "rev", "rev_label",
                                   "storage_path", "ingest_status", "doc_family_id", "is_latest")}
    rev = doc.get("rev")
    return {"estado": "RESUELTO", "plan_id": plan_id, "documento": doc,
            "resumen": (f"registrado · {str(doc.get('doc_id'))[:8]}" + (f" · rev{rev}" if rev is not None else "")
                        + f" · {doc.get('ingest_status') or 'UPLOADED'}"),
            "siguiente_paso": ("Confirma al usuario el doc_id, la revisión y que queda UPLOADED: el pipeline lo "
                               "procesará en su siguiente pasada (hasta entonces no hay datos de ese PDF). Ya aparece "
                               "en la lista de planos de la web.")}
