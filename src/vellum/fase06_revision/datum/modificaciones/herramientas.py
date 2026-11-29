"""Las tres herramientas de modificación de Datum: ver_versiones, planificar_modificacion y aplicar_modificacion.

Planificar no escribe: calcula la versión nueva sobre la de base y enseña los cambios con un ``plan_id``. Aplicar
guarda esa versión solo si el usuario ha pulsado «Aplicar» en ese plan (``ctx.permitidos``, vale una vez) y puede
escribir en algún plano del equipo.

El plan no se guarda en memoria del proceso (en hack-tc03 se perdía al reiniciar o con varios procesos): queda en la
conversación, en el resultado de ``planificar_modificacion`` (``planes_en`` lo recupera del historial), y al aplicar
se recalcula sobre la misma versión de base, que es inmutable; si no saliesen los mismos cambios, no se guarda.

Viene de ``_ver_versiones``, ``_planificar`` y ``_aplicar`` de ``chat/catalogo.py`` de hack-tc03, sin la cola
``ops.ifc_jobs``, el disparo de Jobs ni el interruptor de solo lectura (para quitar la escritura sin desplegar:
``enabled = false`` en datum_tools).
"""

from __future__ import annotations

import json
import uuid
from typing import Any

from ..consulta.identificadores import normalizar_tag
from . import versiones
from .aplicador import apply_plan
from .planificador import plan_edits

FORMAS_ADMITIDAS: tuple[str, ...] = (
    "Sube la boquilla N1 200 mm",
    "Cambia la elevación de N1 a 2500 mm",
    "Cambia N3 a rating 300#",
    "Cambia la orientación de N2 a 180 grados",
    "Cambia el diámetro interior a 2200 mm",
    "Pon la presión de diseño a 18 barg",
    "Añade una boquilla N9 de 4 pulgadas a 90 grados",
    "Elimina la boquilla N4",
)

DEFINICIONES: list[dict[str, Any]] = [
    {"name": "ver_versiones", "position": 60, "skill": None, "read_only": True,
     "description": ("Lista las versiones del JSON definitivo de un equipo (la versión 0 de la inferencia y las "
                     "modificaciones) en árbol, con autor, fecha, instrucción, campos cambiados y el estado de su IFC "
                     "(compilado, validado, publicado)."),
     "input_schema": {"type": "object", "properties": {
         "tag": {"type": "string", "description": "TAG del equipo (p. ej. 80V01, BF-C-0008)."},
         "rev": {"type": "integer", "description": "Revisión (opcional)."}}, "required": ["tag"]}},
    {"name": "planificar_modificacion", "position": 70, "skill": "modificaciones", "read_only": True,
     "description": ("Previsualiza SIN ESCRIBIR una modificación sobre la versión vigente de un equipo (boquillas, "
                     "envolvente, fondos, soporte o condiciones de diseño). Devuelve plan_id, los cambios exactos "
                     "(antes/después y unidad) y avisos de validación. Úsala SIEMPRE antes de aplicar."),
     "input_schema": {"type": "object", "properties": {
         "tag": {"type": "string", "description": "TAG del equipo (p. ej. 80V01, BF-C-0008)."},
         "instruccion": {"type": "string", "description": "Instrucción literal de cambio en español."},
         "rev": {"type": "integer", "description": "Revisión (opcional; por defecto la última)."},
         "json_id": {"type": "string",
                     "description": "Versión de base opcional (vacío = cabeza de la rama más reciente)."}},
         "required": ["tag", "instruccion"]}},
    {"name": "aplicar_modificacion", "position": 80, "skill": "modificaciones", "read_only": False,
     "description": ("Guarda como versión nueva el plan exacto devuelto por planificar_modificacion. Solo se ejecuta "
                     "tras pulsar el usuario el botón «Aplicar» de ese plan; sin ese clic devuelve PENDIENTE_PERMISO."),
     "input_schema": {"type": "object", "properties": {
         "plan_id": {"type": "string", "description": "plan_id devuelto por planificar_modificacion."}},
         "required": ["plan_id"]}},
]


def _rev(args: dict[str, Any]) -> int | None:
    v = args.get("rev")
    return None if v in (None, "") else int(str(v).strip().lower().removeprefix("rev").strip())


def _tag(args: dict[str, Any], ctx) -> tuple[str | None, dict | None]:
    raw = str(args.get("tag") or "").strip()
    if not raw:
        return None, {"estado": "ERROR", "motivo": "Falta el argumento obligatorio tag."}
    tags = ctx.consultor.datos.tags()
    tag = normalizar_tag(raw, tags)
    if not tag:
        return None, {"estado": "ERROR", "motivo": f"No existe el equipo «{raw}».", "opciones": tags}
    return tag, None


def _firma(cambios: list[dict[str, Any]]) -> list[tuple]:
    """Lo que tiene que coincidir entre la vista previa y lo aplicado (sin ids de trazabilidad ni horas)."""
    return [(c["field_path"], c["change_type"], c["value_before"], c["value_after"]) for c in cambios]


def ver_versiones(args: dict[str, Any], ctx, _cat) -> dict[str, Any]:
    tag, err = _tag(args, ctx)
    if err:
        return err
    vs = versiones.listar(ctx.db, tag, _rev(args))
    if not vs:
        return {"estado": "SIN_DATOS", "motivo": f"No hay versiones validadas para {tag}.",
                "siguiente_paso": "Informa al usuario de que la inferencia (fase 03) aún no ha volcado este equipo."}
    return {"estado": "VARIOS" if len(vs) > 1 else "RESUELTO", "tag": tag, "versiones": vs,
            "siguiente_paso": "Muestra las versiones con el estado de su IFC y si hay varias ramas (n_branches > 1)."}


def planificar(args: dict[str, Any], ctx, _cat) -> dict[str, Any]:
    tag, err = _tag(args, ctx)
    if err:
        return err
    inst = str(args.get("instruccion") or "").strip()
    if not inst:
        return {"estado": "ERROR", "motivo": "Falta el argumento obligatorio instruccion."}
    base, err = versiones.base(ctx.db, tag, _rev(args), str(args.get("json_id") or "").strip() or None)
    if err:
        return err
    plan = plan_edits(base["payload"], inst)
    if plan.needs_clarification:
        return {"estado": "AMBIGUO", "motivo": plan.clarification, "aclaracion": plan.clarification,
                "formas_admitidas": list(FORMAS_ADMITIDAS),
                "siguiente_paso": ("Si la frase está incompleta, pregunta al usuario. Si es una formulación distinta, "
                                   "reescríbela con una de formas_admitidas y vuelve a llamar a planificar_modificacion.")}
    try:
        vista = apply_plan(base, plan, modified_by="vista previa")
    except ValueError as e:
        return {"estado": "ERROR", "motivo": str(e),
                "siguiente_paso": "Explícale al usuario por qué no se puede y qué valores serían válidos."}
    plan_id = f"plan-{uuid.uuid4().hex[:8]}"
    res = {"estado": "RESUELTO", "plan_id": plan_id, "tag": base["tag"], "rev": base["rev"], "instruccion": inst,
           "validated_extraction_id": base["validated_extraction_id"],
           "base_modification_id": base["modification_id"], "cambios": vista.changes,
           "n_changes": len(vista.changes), "avisos": vista.warnings,
           # la tarjeta de la web (en directo y al reabrir la conversación)
           "permiso": {"titulo": f"Plan de cambio {plan_id}", "boton": "Aplicar", "mensaje": f"Aplica el plan {plan_id}",
                       "nota": ("Nada se escribe hasta que pulses «Aplicar»: entonces se guarda como versión nueva del "
                                "JSON; su IFC lo compila el tramo IFC del orquestador.")},
           "siguiente_paso": ("Muestra la tabla de cambios (elemento · campo · antes · después) y los avisos, y pide al "
                              "usuario que pulse el botón «Aplicar». No llames a aplicar_modificacion hasta que llegue "
                              "la confirmación del botón.")}
    ctx.planes[plan_id] = res
    return res


def aplicar(args: dict[str, Any], ctx, _cat) -> dict[str, Any]:
    plan_id = str(args.get("plan_id") or "").strip()
    if not plan_id:
        return {"estado": "ERROR", "motivo": "Falta el argumento obligatorio plan_id."}
    plan = ctx.planes.get(plan_id)
    if plan is None:
        return {"estado": "ERROR", "motivo": f"El plan «{plan_id}» no está en esta conversación.",
                "siguiente_paso": "Vuelve a llamar a planificar_modificacion para generar un plan_id nuevo."}
    if plan_id not in ctx.permitidos:
        return {"estado": "PENDIENTE_PERMISO", "plan_id": plan_id, "tag": plan["tag"], "rev": plan["rev"],
                "cambios": plan["cambios"], "permiso": plan.get("permiso"),
                "motivo": f"Falta pulsar el botón «Aplicar» del plan {plan_id}.",
                "siguiente_paso": "Pide al usuario que pulse «Aplicar» en la tarjeta del plan."}
    ctx.permitidos.discard(plan_id)                     # el permiso vale una sola vez
    if not ctx.user_id:
        return {"estado": "ERROR", "motivo": "Guardar una versión necesita un usuario con sesión.",
                "siguiente_paso": "Dile al usuario que entre con su cuenta para aplicar cambios."}
    db = ctx.db_escritura                              # el permiso se mira con todo a la vista y se guarda con él
    base = versiones.leer(db, plan["validated_extraction_id"], plan["base_modification_id"])
    if not versiones.puede_escribir(db, ctx.user_id, base["equipment_id"]):
        return {"estado": "ERROR", "motivo": f"No tienes permiso de escritura en ningún plano de {base['tag']}.",
                "siguiente_paso": "Dile al usuario que pida acceso de escritura al dueño del plano o a un ADMIN."}
    nueva = apply_plan(base, plan_edits(base["payload"], plan["instruccion"]), modified_by=ctx.usuario,
                       chatbot_session_id=ctx.session_id, chatbot_model=ctx.modelo)
    if _firma(nueva.changes) != _firma(plan["cambios"]):
        return {"estado": "ERROR", "motivo": "Los cambios ya no coinciden con los de la vista previa.",
                "siguiente_paso": "Vuelve a planificar la modificación y enséñale los cambios nuevos al usuario."}
    versiones.guardar(db, nueva)
    return {"estado": "RESUELTO", "tag": base["tag"], "rev": base["rev"], "modification_id": nueva.modification_id,
            "base_modification_id": base["modification_id"], "json_sha256": nueva.json_sha256,
            "n_changes": len(nueva.changes), "cambios": nueva.changes, "avisos": nueva.warnings,
            "siguiente_paso": ("Confirma al usuario el modification_id de la versión nueva. Su IFC se compila con el "
                               "tramo IFC (python -m vellum ifc run); hasta entonces las consultas siguen dando los "
                               "valores de la versión anterior. Su estado, con ver_versiones.")}


def planes_en(historial: list[dict[str, Any]],
              herramientas: tuple[str, ...] = ("planificar_modificacion",)) -> dict[str, dict[str, Any]]:
    """Los planes de esta conversación: los resultados RESUELTO de las herramientas que planifican, por plan_id."""
    llamadas = {b.get("id") for m in historial if m.get("role") == "assistant"
                for b in m.get("content") or [] if isinstance(b, dict) and b.get("type") == "tool_use"
                and b.get("name") in herramientas}
    planes: dict[str, dict[str, Any]] = {}
    for m in historial:
        if m.get("role") != "user" or not isinstance(m.get("content"), list):
            continue
        for b in m["content"]:
            if not (isinstance(b, dict) and b.get("type") == "tool_result" and b.get("tool_use_id") in llamadas):
                continue
            try:                            # el JSON va primero; detrás puede ir la guía de la skill
                res, _ = json.JSONDecoder().raw_decode(b.get("content") or "")
            except (TypeError, ValueError):
                continue                    # recortado: ese plan no se puede aplicar, hay que volver a planificar
            if isinstance(res, dict) and res.get("estado") == "RESUELTO" and res.get("plan_id"):
                planes[res["plan_id"]] = res
    return planes
