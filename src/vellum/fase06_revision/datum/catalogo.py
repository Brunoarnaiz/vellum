"""Catálogo de Datum: las herramientas y guías que ve el modelo, guardadas en ``datum_tools``.

* ``filas_codigo`` — el catálogo tal como lo define el código (herramientas de consulta, ``load_skill``,
  ``search_skills`` y las guías de ``guias/``). Es la fuente de verdad.
* ``publicar`` — lleva ese catálogo a ``datum_tools``: añade lo nuevo, actualiza lo que cambió y desactiva lo que ya
  no está. No reactiva lo que alguien apagó a mano (``enabled = false``).
* ``leer`` — el catálogo activo de la tabla, que es el que usa cada turno.
* ``Catalogo`` — da las definiciones en un orden fijo (prefijo que se cachea) y ejecuta una herramienta por su
  ``target`` en ``REGISTRO``. Nunca lanza: cualquier fallo vuelve al modelo como ``estado: ERROR``. Una herramienta
  que escribe no corre sin la guía de su skill delante.

Viene de ``chat/catalogo.py`` y ``chat/publicar.py`` de hack-tc03. Sin el handler ``sql`` (funciones de Unity
Catalog que ninguna fila usaba), sin embeddings y sin Perplexity. El alta de documentos adjuntos está en
``adjuntos.py`` y ``crear_html`` en ``html.py``.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import adjuntos
from .consulta import Consultor
from .consulta import ejecutar as ejecutar_consulta
from .consulta import para_anthropic as consulta_para_anthropic
from .guias import cargar_md
from .html import DEFINICION as DEF_HTML
from .html import crear_html
from .modificaciones import herramientas as modificaciones

TABLA = "datum_tools"
COLUMNAS = ["name", "kind", "description", "input_schema", "target", "skill", "read_only", "enabled", "position",
            "body", "triggers", "examples"]
CONTENIDO = ["kind", "description", "input_schema", "target", "skill", "read_only", "position", "body", "triggers",
             "examples"]
_PAGINA = re.compile(r"_p(\d+)_")


@dataclass
class Fila:
    """Una fila de ``datum_tools``."""

    name: str
    kind: str                                  # tool · skill
    description: str
    input_schema: dict[str, Any] | None = None
    target: str | None = None
    skill: str | None = None
    read_only: bool = True
    position: int = 100
    body: str | None = None
    triggers: list[str] = field(default_factory=list)
    examples: list[str] = field(default_factory=list)
    enabled: bool = True

    def fila(self) -> dict[str, Any]:
        return {c: getattr(self, c) for c in COLUMNAS}


@dataclass
class Contexto:
    """Lo que necesita una herramienta para ejecutarse en un turno."""

    session_id: str | None
    usuario: str
    consultor: Consultor
    db: Any = None                                           # el almacén de las lecturas (en la API, con RLS)
    user_id: str | None = None                               # usuario de Supabase Auth; sin él no se escribe
    modelo: str | None = None                                # modelo del asistente (modified_extractions.chatbot_model)
    guias: set[str] = field(default_factory=set)
    permitidos: set[str] = field(default_factory=set)       # planes con el botón «Aplicar» pulsado en este turno
    planes: dict[str, dict[str, Any]] = field(default_factory=dict)   # plan_id → resultado de planificar
    escritura: Any = None                                    # el que guarda (sin RLS); sin él, ``db``
    token: str | None = None                                 # JWT del usuario, para las Edge Functions
    subidas: Any = None                                      # adjuntos.Subidas (los tests ponen uno falso)

    @property
    def db_escritura(self) -> Any:
        return self.escritura if self.escritura is not None else self.db


# ------------------------------------------------------------------ funciones del registro

def _load_skill(args: dict[str, Any], ctx: Contexto, cat: Catalogo) -> dict[str, Any]:
    nombre = str(args.get("nombre") or "").strip()
    g = cat.guias.get(nombre)
    if not g:
        return {"estado": "ERROR", "motivo": f"No existe la skill «{nombre}».", "opciones": sorted(cat.guias)}
    if nombre in ctx.guias:
        return {"estado": "RESUELTO", "motivo": f"La guía de «{nombre}» ya está activa en esta conversación."}
    ctx.guias.add(nombre)
    return {"estado": "RESUELTO", "guia": g}


def _search_skills(args: dict[str, Any], ctx: Contexto, cat: Catalogo) -> dict[str, Any]:
    consulta = str(args.get("consulta") or "").strip()
    if not consulta:
        return {"estado": "ERROR", "motivo": "Falta el argumento consulta."}
    palabras = {w for w in re.findall(r"[a-záéíóúñ0-9]+", consulta.lower()) if len(w) >= 3}
    ranked = []
    for g in cat.guias.values():
        texto = f"{g.name} {g.description} {' '.join(g.examples)}".lower()
        ranked.append((sum(1 for w in palabras if w in texto) / max(1, len(palabras)), g))
    ranked.sort(key=lambda t: t[0], reverse=True)
    top = [{"name": g.name, "description": g.description, "parecido": round(sc, 3)} for sc, g in ranked[:3]]
    return {"estado": "VARIOS" if top else "SIN_DATOS", "skills": top,
            "siguiente_paso": "Si alguna aplica, cárgala con load_skill."}


def _consulta(nombre: str) -> Callable[[dict[str, Any], Contexto, Catalogo], dict[str, Any]]:
    def _run(args: dict[str, Any], ctx: Contexto, _cat: Catalogo) -> dict[str, Any]:
        return ejecutar_consulta(nombre, args, ctx.consultor)
    return _run


REGISTRO: dict[str, Callable[[dict[str, Any], Contexto, Catalogo], dict[str, Any]]] = {
    **{f"consulta.{h['name']}": _consulta(h["name"]) for h in consulta_para_anthropic()},
    "chat.load_skill": _load_skill,
    "chat.search_skills": _search_skills,
    "modificaciones.ver_versiones": modificaciones.ver_versiones,
    "modificaciones.planificar": modificaciones.planificar,
    "modificaciones.aplicar": modificaciones.aplicar,
    "documentos.planificar": adjuntos.planificar,
    "documentos.registrar": adjuntos.registrar,
    "chat.crear_html": crear_html,
}
_DESTINO_MOD = {"ver_versiones": "modificaciones.ver_versiones", "planificar_modificacion": "modificaciones.planificar",
                "aplicar_modificacion": "modificaciones.aplicar"}
_DESTINO_DOC = {"planificar_alta_documento": "documentos.planificar", "registrar_documento": "documentos.registrar"}
PLANIFICAN = ("planificar_modificacion", "planificar_alta_documento")   # sus planes llevan la tarjeta con el botón


# ------------------------------------------------------------------ catálogo del código

_SKILL_DE = {"buscar_boquilla_por_servicio": "boquillas", "ver_evidencia": "evidencia"}


def filas_codigo() -> list[Fila]:
    """El catálogo completo tal como lo define el código, en su orden."""
    filas = [Fila(name=h["name"], kind="tool", description=h["description"], input_schema=h["input_schema"],
                  target=f"consulta.{h['name']}", skill=_SKILL_DE.get(h["name"]), position=10 * (i + 1))
             for i, h in enumerate(consulta_para_anthropic())]
    filas += [Fila(name=d["name"], kind="tool", description=d["description"], input_schema=d["input_schema"],
                   target=_DESTINO_MOD[d["name"]], skill=d["skill"], read_only=d["read_only"], position=d["position"])
              for d in modificaciones.DEFINICIONES]
    filas += [Fila(name=d["name"], kind="tool", description=d["description"], input_schema=d["input_schema"],
                   target=_DESTINO_DOC[d["name"]], skill=d["skill"], read_only=d["read_only"], position=d["position"])
              for d in adjuntos.DEFINICIONES]
    filas.append(Fila(name=DEF_HTML["name"], kind="tool", description=DEF_HTML["description"],
                      input_schema=DEF_HTML["input_schema"], target="chat.crear_html", position=DEF_HTML["position"]))
    filas += [
        Fila(name="load_skill", kind="tool", target="chat.load_skill", position=90,
             description=("Carga la guía de una skill de la lista del sistema cuando la pregunta va de eso y su guía "
                          "no está ya en la conversación. Síguela al pie de la letra."),
             input_schema={"type": "object", "properties": {"nombre": {"type": "string",
                                                                        "description": "Nombre de la skill."}},
                           "required": ["nombre"]}),
        Fila(name="search_skills", kind="tool", target="chat.search_skills", position=95,
             description=("Busca las 3 skills más parecidas a una consulta cuando no tienes claro qué guía cargar "
                          "con load_skill."),
             input_schema={"type": "object", "properties": {"consulta": {
                 "type": "string", "description": "Descripción breve de lo que quieres hacer."}},
                 "required": ["consulta"]}),
    ]
    filas += [Fila(name=g.name, kind="skill", description=g.description, position=100 + 10 * i, body=g.body,
                   triggers=g.triggers, examples=g.examples) for i, g in enumerate(cargar_md())]
    return sorted(filas, key=lambda f: (f.position, f.name))


# ------------------------------------------------------------------ tabla

def _desde_fila(r: dict[str, Any]) -> Fila:
    return Fila(**{c: r[c] for c in COLUMNAS if c in r and r[c] is not None})


def leer(db) -> Catalogo:
    """El catálogo activo de ``datum_tools``. Vacío es un error: hay que publicar primero."""
    from vellum.core.almacen import AlmacenError

    filas = [_desde_fila(r) for r in db.leer(TABLA, COLUMNAS, igual={"enabled": True})]
    if not filas:
        raise AlmacenError(f"{TABLA} no tiene herramientas activas: publícalas con «python -m vellum datum publicar»")
    return Catalogo(filas)


def publicar(db, filas: list[Fila] | None = None, *, escribir: bool = True) -> dict[str, list[str]]:
    """Lleva el catálogo del código a ``datum_tools``. Devuelve qué nombres se añaden, cambian y desactivan."""
    filas = filas or filas_codigo()
    actuales = {r["name"]: r for r in db.leer(TABLA, COLUMNAS)}
    codigo = {f.name: f.fila() for f in filas}
    nuevas = [codigo[n] for n in codigo if n not in actuales]
    cambian = [codigo[n] for n in codigo if n in actuales
               and not all(_igual(codigo[n][c], actuales[n][c]) for c in CONTENIDO)]
    quitar = sorted(n for n, r in actuales.items() if n not in codigo and r["enabled"])
    cambios = {"nuevas": [f["name"] for f in nuevas], "cambian": [f["name"] for f in cambian], "desactivar": quitar}
    if escribir and any(cambios.values()):
        ahora = dt.datetime.now(dt.UTC).isoformat()
        with db.transaccion():          # una herramienta apunta a su skill: entran juntas
            if nuevas:
                db.guardar(TABLA, [f | {"enabled": True, "created_at": ahora, "updated_at": ahora} for f in nuevas],
                           "name")
            if cambian:
                db.actualizar(TABLA, [{"name": f["name"], **{c: f[c] for c in CONTENIDO}, "updated_at": ahora}
                                      for f in cambian], "name")
            if quitar:
                db.actualizar(TABLA, [{"name": n, "enabled": False, "updated_at": ahora} for n in quitar], "name")
    return cambios


def _igual(a: Any, b: Any) -> bool:
    if isinstance(a, (dict, list)) or isinstance(b, (dict, list)):
        return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    return a == b


# ------------------------------------------------------------------ el catálogo en el turno

class Catalogo:
    """Catálogo activo: herramientas en su orden fijo y guías por nombre."""

    def __init__(self, filas: list[Fila]):
        ordenadas = sorted(filas, key=lambda f: (f.position, f.name))
        self.herramientas = [f for f in ordenadas if f.kind == "tool"]
        self.guias = {f.name: f for f in ordenadas if f.kind == "skill"}
        self._por_nombre = {f.name: f for f in self.herramientas}

    def definiciones(self) -> list[dict[str, Any]]:
        """Las herramientas en el orden de la tabla; ``load_skill`` solo admite las guías que hay."""
        defs = []
        for f in self.herramientas:
            schema = dict(f.input_schema or {"type": "object", "properties": {}})
            if f.name == "load_skill" and self.guias:
                schema = {**schema, "properties": {"nombre": {"type": "string", "enum": sorted(self.guias)}},
                          "required": ["nombre"]}
            defs.append({"name": f.name, "description": f.description, "input_schema": schema})
        return defs

    def ejecutar(self, nombre: str, args: dict[str, Any] | None, ctx: Contexto) -> dict[str, Any]:
        f = self._por_nombre.get(nombre)
        if not f:
            return {"estado": "ERROR", "motivo": f"No existe la herramienta {nombre}."}
        guia_extra = None
        if f.skill and f.skill not in ctx.guias and f.skill in self.guias:
            guia_extra = self.guias[f.skill]
            ctx.guias.add(f.skill)
            if not f.read_only:
                return {"estado": "ERROR", "_guia": guia_extra,
                        "motivo": f"Lee antes la guía de la skill «{f.skill}» (va aquí detrás) y vuelve a llamar."}
        fn = REGISTRO.get(f.target or "")
        try:
            res = fn(args or {}, ctx, self) if fn else {"estado": "ERROR", "motivo": f"destino desconocido: {f.target}"}
        except Exception as e:  # noqa: BLE001 — el modelo recibe el fallo y decide
            res = {"estado": "ERROR", "motivo": f"{type(e).__name__}: {e}"[:500]}
        if guia_extra is not None:
            res["_guia"] = guia_extra
        return res


# ------------------------------------------------------------------ para la interfaz: resumen y evidencias

def _valores(x: Any):
    if isinstance(x, dict):
        if "valor" in x:
            yield x
        for k, v in x.items():
            if k != "_guia":
                yield from _valores(v)
    elif isinstance(x, list):
        for v in x:
            yield from _valores(v)


def resumen(nombre: str, res: dict[str, Any]) -> str:
    """Una línea para la interfaz con lo que devolvió una herramienta."""
    estado = str(res.get("estado", "?"))
    if nombre == "load_skill" and estado == "RESUELTO" and res.get("guia"):
        return f"skill {res['guia'].name}"
    if estado == "AMBIGUO":
        opts = res.get("opciones") or []
        return f"AMBIGUO · {len(opts)} opciones" if opts else f"AMBIGUO · {str(res.get('motivo', ''))[:80]}"
    if estado in ("ERROR", "NO_ENCONTRADO", "SIN_DATOS"):
        return f"{estado} · {str(res.get('motivo', ''))[:80]}"
    if isinstance(res.get("resumen"), str) and res["resumen"]:
        return f"{estado} · {res['resumen']}"
    if estado == "PENDIENTE_PERMISO":
        return f"esperando «Aplicar» · {len(res.get('cambios', []))} cambios"
    if "cambios" in res:
        return (f"{estado} · {len(res['cambios'])} cambios"
                + (f" · {res['modification_id']}" if res.get("modification_id") else ""))
    if nombre == "ver_versiones" and res.get("versiones"):
        vs = res["versiones"]
        return f"{len(vs)} versión(es) · {vs[0].get('n_branches', 1)} rama(s)"
    vals = list(_valores(res))
    if vals:
        v = vals[0]
        uno = f"{v.get('etiqueta', '')} {v.get('valor')} {v.get('unidad') or ''}".strip()
        pag = (v.get("evidencia") or {}).get("page_id")
        return (f"{estado} · {uno}" + (f" · rev {v['rev']}" if v.get("rev") else "") + (f" · {pag}" if pag else "")
                + (f" (+{len(vals) - 1})" if len(vals) > 1 else ""))
    return estado


def evidencias(res: dict[str, Any]) -> list[dict[str, Any]]:
    """Recuadros para el visor de PDF: cualquier dict con doc_id y page_id (hasta 8, sin repetir)."""
    out: list[dict[str, Any]] = []
    vistos: set[tuple[str, str, str]] = set()

    def andar(x: Any) -> None:
        if isinstance(x, dict):
            if x.get("doc_id") and x.get("page_id"):
                caja = x.get("bbox_pt") or x.get("bbox_fila_pt")
                clave = (str(x["doc_id"]), str(x["page_id"]), json.dumps(caja, sort_keys=True, default=str))
                if clave not in vistos:
                    vistos.add(clave)
                    m = _PAGINA.search(str(x["page_id"]))
                    out.append({"doc_id": x["doc_id"], "page_id": x["page_id"],
                                "page": int(m.group(1)) if m else None, "bbox_pt": caja})
            for k, v in x.items():
                if k != "_guia":
                    andar(v)
        elif isinstance(x, list):
            for v in x:
                andar(v)

    andar(res)
    return out[:8]
