"""Bucle de un turno de Datum: streaming, herramientas en paralelo, guías y coste.

Un turno: mensaje del usuario (con la cola [Pantalla]) → guías que entran solas → vueltas del modelo con sus
herramientas (todas las de una vuelta a la vez) → cierre en texto. Cada mensaje se guarda en cuanto existe y los
bloques de la API van tal cual (el razonamiento con su firma no se toca). El historial solo crece: no se poda ni se
resume, porque los modelos 5.5 ligan su razonamiento a la conversación. Si la conversación se acerca al tope de
contexto, el turno no se envía y se pide empezar otra.

Viene de ``chat/bucle.py`` de hack-tc03, sin la poda intra-turno.

Eventos de ``emit`` (los que pinta la web): skill, step, thinking_start, thinking, text, tool_input, tool,
tool_result, evidence, permiso (la tarjeta con el botón «Aplicar» de un plan) y done.
"""

from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from .catalogo import PLANIFICAN, Contexto, evidencias, resumen
from .guias import guia, guias_en

MAX_VUELTAS = int(os.environ.get("VELLUM_DATUM_MAX_VUELTAS", "12"))
MAX_RESULTADO = 12_000         # caracteres de un resultado de herramienta que ve el modelo
LIMITE_CONTEXTO = int(os.environ.get("VELLUM_DATUM_LIMITE_CONTEXTO", "800000"))   # de 1M, con sitio para la salida

NOTA_RECHAZO = "(El modelo no ha querido responder a esto. Reformula la pregunta.)"
NOTA_TOPE = ("Esta conversación ha llegado al tope de contexto y no se puede seguir sin perder información. "
             "Empieza una conversación nueva (puedes pegar en ella lo que necesites de esta).")
CORTADA = ("tu respuesta llegó al tope de salida y esta llamada se cortó a medias; no se ha hecho nada. "
           "Mándala otra vez con menos texto.")

Emit = Callable[[dict[str, Any]], Awaitable[None]]


def estimar_tokens(messages: list[dict[str, Any]], margen: int = 6000) -> int:
    """Estimación conservadora (~3,2 caracteres por token en español técnico y JSON), con margen para el sistema."""
    return margen + sum(6 + int(len(json.dumps(m.get("content", ""), ensure_ascii=False, default=str)) / 3.2) + 1
                        for m in messages)


def _bloques(final: Any) -> dict[str, Any]:
    return {"role": "assistant",
            "content": [b.model_dump(exclude_none=True) if hasattr(b, "model_dump") else dict(b) for b in final.content]}


async def run_turn(*, mensaje: str, cola: str | None, historial: list[dict[str, Any]], modelo: Any, catalogo: Any,
                   ctx: Contexto, guias_turno: list[tuple[Any, str]],
                   guardar: Callable[[list[dict[str, Any]]], Awaitable[None]], emit: Emit,
                   max_vueltas: int | None = None) -> dict[str, Any]:
    """Ejecuta un turno completo y devuelve el uso (pasos, motivo de parada, tokens y coste)."""
    tope = max_vueltas if max_vueltas is not None else MAX_VUELTAS
    uso: dict[str, Any] = {"tokens_in": 0, "tokens_out": 0, "cache_read": 0, "cost_usd": 0.0,
                           "context_tokens": estimar_tokens(historial), "context_limit": LIMITE_CONTEXTO}
    if uso["context_tokens"] > LIMITE_CONTEXTO:
        await emit({"type": "text", "delta": NOTA_TOPE})
        return await _fin(emit, 0, uso, "context_limit")

    # 1. Mensaje del usuario (con su cola detrás), guardado al empezar
    user_msg = {"role": "user", "content": [{"type": "text", "text": mensaje}]
                + ([{"type": "text", "text": cola}] if cola else [])}
    await guardar([user_msg])
    messages = list(historial) + [user_msg]
    ctx.guias |= guias_en(messages)

    # 2. Las guías del turno entran como un load_skill sintético
    nuevas = [(g, motivo) for g, motivo in guias_turno if g.name not in ctx.guias]
    if nuevas:
        usos = [{"type": "tool_use", "id": f"toolu_auto_{uuid.uuid4().hex[:16]}", "name": "load_skill",
                 "input": {"nombre": g.name}} for g, _ in nuevas]
        par = [{"role": "assistant", "content": usos},
               {"role": "user", "content": [{"type": "tool_result", "tool_use_id": u["id"], "content": guia(g)}
                                            for u, (g, _) in zip(usos, nuevas)]}]
        await guardar(par)
        messages += par
        for g, motivo in nuevas:
            ctx.guias.add(g.name)
            await emit({"type": "skill", "name": g.name, "reason": motivo})

    tools = catalogo.definiciones()
    for paso in range(1, tope + 2):
        if estimar_tokens(messages) > LIMITE_CONTEXTO:
            await guardar([{"role": "assistant", "content": [{"type": "text", "text": NOTA_TOPE}]}])
            await emit({"type": "text", "delta": NOTA_TOPE})
            return await _fin(emit, paso - 1, uso, "context_limit")
        ultima = paso > tope           # sin vueltas: una más sin herramientas para que cierre siempre en texto
        final = await modelo.vuelta(messages, tools, emit, tool_choice={"type": "none"} if ultima else None)
        sello = await _contar(final, modelo, uso, paso, emit)

        if final.stop_reason == "refusal":
            await guardar([{"role": "assistant", "content": [{"type": "text", "text": NOTA_RECHAZO}], **sello}])
            await emit({"type": "text", "delta": NOTA_RECHAZO})
            return await _fin(emit, paso, uso, "refusal")

        asistente = _bloques(final)
        llamadas = [b for b in final.content if getattr(b, "type", None) == "tool_use"]
        if ultima or not llamadas:
            await guardar([{**asistente, **sello}])
            return await _fin(emit, paso, uso, "max_steps" if ultima else "answer")

        cortada = final.stop_reason == "max_tokens"
        resultados = await asyncio.gather(*(_ejecutar(b, catalogo, ctx, emit, cortada and b is llamadas[-1])
                                            for b in llamadas))
        tool_msg = {"role": "user", "content": list(resultados)}
        await guardar([{**asistente, **sello}, tool_msg])
        messages += [asistente, tool_msg]
    raise AssertionError("inalcanzable: la última vuelta siempre cierra")


async def _contar(final: Any, modelo: Any, uso: dict[str, Any], paso: int, emit: Emit) -> dict[str, Any]:
    u = final.usage
    nombre = getattr(final, "model", "") or modelo.modelo
    tin = int(getattr(u, "input_tokens", 0) or 0)
    tout = int(getattr(u, "output_tokens", 0) or 0)
    cread = int(getattr(u, "cache_read_input_tokens", 0) or 0)
    coste = modelo.coste(u)
    uso["tokens_in"] += tin
    uso["tokens_out"] += tout
    uso["cache_read"] += cread
    uso["cost_usd"] = round(uso["cost_usd"] + coste, 6)
    uso["context_tokens"] = tin + cread
    await emit({"type": "step", "step": paso, "model": nombre, "tokens_in": tin, "tokens_out": tout,
                "cache_read": cread, "cost_usd": coste, "context_tokens": tin + cread,
                "context_limit": LIMITE_CONTEXTO})
    return {"model": nombre, "tokens_in": tin, "tokens_out": tout, "cost_usd": coste}


async def _ejecutar(b: Any, catalogo: Any, ctx: Contexto, emit: Emit, cortada: bool) -> dict[str, Any]:
    await emit({"type": "tool", "id": b.id, "name": b.name, "args": b.input})
    t0 = time.monotonic()
    if cortada:
        res: dict[str, Any] = {"estado": "ERROR", "motivo": CORTADA}
    else:
        res = await asyncio.to_thread(catalogo.ejecutar, b.name, b.input, ctx)
    ok = res.get("estado") != "ERROR"
    await emit({"type": "tool_result", "id": b.id, "name": b.name, "ok": ok, "estado": res.get("estado"),
                "summary": resumen(b.name, res), "ms": int((time.monotonic() - t0) * 1000)})
    # La tarjeta con el botón («Aplicar» o «Registrar») sale en cuanto hay un plan listo (la guía prohíbe escribir
    # antes del clic) y otra vez si la herramienta que escribe llega sin él. Un alta de documento trae su tarjeta
    # (tipo, título, datos, botón) en «permiso».
    plan_listo = b.name in PLANIFICAN and res.get("estado") == "RESUELTO" and res.get("plan_id")
    if plan_listo or res.get("estado") == "PENDIENTE_PERMISO":
        await emit({"type": "permiso", "tool_id": b.id, "plan_id": res.get("plan_id"), "tag": res.get("tag"),
                    "rev": res.get("rev"), "cambios": res.get("cambios", []), **(res.get("permiso") or {})})
    guia_extra = res.pop("_guia", None)
    if b.name == "load_skill" and ok and res.get("guia") is not None:
        await emit({"type": "skill", "name": res["guia"].name, "reason": "cargada"})
        texto = guia(res["guia"])
    else:
        for ev in evidencias(res):
            await emit({"type": "evidence", "tool_id": b.id, **ev})
        texto = json.dumps(res, ensure_ascii=False, default=str)
        if len(texto) > MAX_RESULTADO:
            texto = texto[:MAX_RESULTADO] + " …[recortado: pide menos o usa ver_evidencia]"
    if guia_extra is not None:
        await emit({"type": "skill", "name": guia_extra.name, "reason": "con la herramienta"})
        texto += "\n\n" + guia(guia_extra)
    return {"type": "tool_result", "tool_use_id": b.id, "content": texto, **({} if ok else {"is_error": True})}


async def _fin(emit: Emit, pasos: int, uso: dict[str, Any], stop: str) -> dict[str, Any]:
    await emit({"type": "done", "steps": pasos, "stop": stop, **uso})
    return {"steps": pasos, "stop": stop, **uso}
