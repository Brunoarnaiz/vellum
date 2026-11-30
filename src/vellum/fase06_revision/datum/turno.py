"""Un turno de Datum de principio a fin: catálogo → conversación → guías → bucle. Lo usan la CLI y la API.

    resultado = await turno(db, mensaje="presión de diseño de 30V07 rev 2", usuario="ana@x.es", emit=emit)

Con ``user_id`` la conversación se guarda en ``datum_sessions`` (nueva, o la de ``sesion`` si es suya); sin él el
turno no deja rastro (CLI de prueba). Las lecturas van por ``db``: quien llama decide con qué permisos (la API pasa un
``AlmacenUsuario``, con RLS). Lo que se guarda (la conversación y las versiones nuevas) va por ``escritura``, o por
``db`` si no se da.

``permitir`` es el ``plan_id`` cuyo botón («Aplicar» o «Registrar») acaba de pulsar el usuario: solo ese plan se
puede guardar en este turno, y solo si es de esta conversación. ``adjuntos``: los ``meta`` de los PDF que acaba de
adjuntar (``adjuntos.leer``); ``token``: su JWT, para que el alta de documentos hable con la Edge Function como él.

Viene de ``turno_chat`` de ``chat/sesiones.py`` de hack-tc03, sin compactación y sin embeddings.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from .bucle import run_turn
from .catalogo import PLANIFICAN, Contexto, leer
from .consulta import Consultor, DatosAlmacen
from .guias import elegir, guias_en
from .modelo import Modelo
from .modificaciones.herramientas import planes_en
from .prompt import cola, sistema
from .sesiones import Sesiones, historial_api


async def turno(db, *, mensaje: str, usuario: str, emit: Callable[[dict[str, Any]], Awaitable[None]],
                user_id: str | None = None, sesion: str | None = None, pantalla: dict[str, Any] | None = None,
                familia: str | None = None, permitir: str | None = None, sesiones: Sesiones | None = None,
                escritura: Any = None, adjuntos: list[dict[str, Any]] | None = None, token: str | None = None,
                subidas: Any = None, cliente: Any = None) -> dict[str, Any]:
    """Ejecuta un turno y devuelve el uso (pasos, motivo de parada, tokens y coste). ``cliente``: el de los tests."""
    extra = {"adjuntos": adjuntos or [], "token": token, "subidas": subidas}
    catalogo = await asyncio.to_thread(leer, db)
    modelo = Modelo(sistema(catalogo, usuario), familia, cliente=cliente)
    tag = (pantalla or {}).get("tag") or None

    if user_id is None:
        if sesion:
            raise PermissionError("Sin usuario no hay conversaciones que continuar")
        return await _turno(db, escritura, catalogo, modelo, mensaje, usuario, None, pantalla, permitir, [], None,
                            _no_guardar, emit, extra)

    st = sesiones or Sesiones(escritura if escritura is not None else db)
    if sesion:
        meta = await asyncio.to_thread(st.abrir, sesion, user_id)
    else:
        meta = await asyncio.to_thread(st.crear, user_id, mensaje, modelo.modelo, tag)
    sid = str(meta["session_id"])
    await emit({"type": "session", "id": sid, "title": meta["title"], "model": modelo.modelo,
                "created": not sesion})
    async with st.candado(sid):
        if sesion:                                   # releída dentro del candado: otro turno pudo añadir mensajes
            meta = await asyncio.to_thread(st.abrir, sid, user_id)

        async def guardar(msgs: list[dict[str, Any]]) -> None:
            await asyncio.to_thread(st.anadir, sid, user_id, msgs, modelo.modelo)

        return await _turno(db, escritura, catalogo, modelo, mensaje, usuario, user_id, pantalla, permitir,
                            historial_api(meta["messages"] or []), sid, guardar, emit, extra)


async def _no_guardar(_msgs: list[dict[str, Any]]) -> None:
    return None


async def _turno(db, escritura, catalogo, modelo, mensaje, usuario, user_id, pantalla, permitir, historial, sid,
                 guardar, emit, extra) -> dict[str, Any]:
    ya = guias_en(historial)
    ctx = Contexto(session_id=sid, usuario=usuario, consultor=Consultor(DatosAlmacen(db)), db=db, user_id=user_id,
                   modelo=modelo.modelo, guias=set(ya), permitidos={permitir} if permitir else set(),
                   planes=planes_en(historial, PLANIFICAN), escritura=escritura, token=extra["token"],
                   subidas=extra["subidas"])
    return await run_turn(mensaje=mensaje, cola=cola(pantalla, permitir, extra["adjuntos"]), historial=historial,
                          modelo=modelo, catalogo=catalogo, ctx=ctx,
                          guias_turno=elegir(catalogo.guias, bool((pantalla or {}).get("tag")), ya,
                                             bool(extra["adjuntos"])),
                          guardar=guardar, emit=emit)
