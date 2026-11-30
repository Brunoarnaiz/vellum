"""La API HTTP de Datum para la web (``apps/web/src/chat/sse.ts``).

    POST   /api/chat                     un turno en streaming (SSE): razonamiento, herramientas, texto y uso
    GET    /api/chat/modelos             las familias de modelo que se pueden elegir y la de por defecto
    GET    /api/chat/tools               el catálogo activo de datum_tools (herramientas y guías)
    GET    /api/chat/sesiones            las 50 últimas conversaciones del usuario
    GET    /api/chat/sesiones/{id}       una conversación con su transcripción completa
    POST   /api/chat/adjuntos            sitio para un PDF adjunto: su id y la subida firmada a Storage
    DELETE /api/chat/adjuntos/{id}       quita un adjunto que no se llegó a enviar
    GET    /api/salud                    para el despliegue (sin sesión)

Todas las rutas de datos piden el JWT de Supabase del usuario. Los PDF adjuntos no pasan por aquí: el navegador los
sube directo a Storage con la URL firmada (Vercel no admite cuerpos de más de 4,5 MB); ver ``datum/adjuntos.py``. Las lecturas van con sus permisos (``AlmacenUsuario``:
RLS, así Datum solo habla de los planos que él ve); lo que se guarda (su conversación y, tras el botón «Aplicar», la
versión nueva si puede escribir en el plano) va con el almacén de servicio. Cada petición abre y cierra sus
conexiones, así que vale igual con un proceso que con muchos (Vercel).

Eventos del SSE (``data: {json}``): ``session`` y los de ``datum/bucle.py`` (skill, step, thinking_start, thinking,
text, tool_input, tool, tool_result, evidence, permiso, done) y ``error``. Cada 15 s sin eventos va un comentario
``: latido`` para que ningún proxy corte la conexión. Si la web corta el stream (Esc), el turno se cancela.

Viene de la parte de chat de ``dashboard/server.py`` de hack-tc03, sin ``/api/chat/salud`` (diagnóstico de
Databricks Apps).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..datum import adjuntos
from ..datum.catalogo import leer as leer_catalogo
from ..datum.modelo import modelos_disponibles
from ..datum.sesiones import Sesiones
from ..datum.turno import turno
from .auth import AuthNoDisponible, NoAutorizado, Usuario, Verificador

log = logging.getLogger("vellum.datum.api")

LATIDO_S = 15
# La web en local (npm run dev). La de producción de cada instalación va en VELLUM_DATUM_ORIGENES.
ORIGENES = ("http://localhost:5173", "http://127.0.0.1:5173")


class ChatIn(BaseModel):
    mensaje: str = Field(min_length=1, max_length=20_000)
    sesion: str | None = None
    contexto: dict[str, Any] | None = None       # lo que tiene abierto la web: tag, rev, doc_id, pagina
    modelo: str | None = None                    # familia (haiku, sonnet, opus) o un ID que la contenga
    permitir: str | None = None                  # plan_id cuyo botón «Aplicar» acaba de pulsar
    adjuntos: list[str] | None = None            # adjunto_id de los PDF que van con este mensaje


class AdjuntoIn(BaseModel):
    file_name: str = Field(min_length=1, max_length=255)
    size: int
    sha256: str
    page_count: int | None = None
    texto: str | None = Field(default=None, max_length=20_000)   # el principio del PDF (pdf.js), para el TAG


def _almacenes(u: Usuario) -> tuple[Any, Any]:
    from vellum.core.almacen import conectar, conectar_como
    return conectar_como(u.claims), conectar()


@dataclass
class Servicios:
    """Lo que la API necesita del exterior; los tests lo sustituyen."""

    verificar: Callable[[str], Usuario] = field(default_factory=Verificador)
    almacenes: Callable[[Usuario], tuple[Any, Any]] = _almacenes     # (lecturas como el usuario, escritura)
    cliente: Any = None                                              # cliente del modelo (None: el de vellum.core.ia)
    subidas: Any = None                                              # Edge Function y Storage (None: adjuntos.Subidas)


def _origenes() -> list[str]:
    extra = [o.strip().rstrip("/") for o in os.environ.get("VELLUM_DATUM_ORIGENES", "").split(",") if o.strip()]
    return list(dict.fromkeys([*ORIGENES, *extra]))


def _cerrar(*dbs: Any) -> None:
    for db in dbs:
        try:
            db.cerrar()
        except Exception:  # noqa: BLE001 — cerrar nunca tumba una respuesta
            log.exception("al cerrar el almacén")


def crear_app(servicios: Servicios | None = None) -> FastAPI:
    """La aplicación. Sin ``servicios``, los de verdad, con las variables del .env (o del entorno)."""
    if servicios is None:
        from vellum.core.almacen import cargar_env
        cargar_env()
    s = servicios or Servicios()
    candados: dict[str, asyncio.Lock] = {}
    app = FastAPI(title="Datum", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(CORSMiddleware, allow_origins=_origenes(), allow_methods=["GET", "POST", "DELETE"],
                       allow_headers=["Authorization", "Content-Type"], max_age=600)

    def usuario(request: Request) -> Usuario:
        cab = request.headers.get("authorization", "")
        if not cab.lower().startswith("bearer "):
            raise HTTPException(401, "Falta la sesión: entra con tu cuenta")
        try:
            return s.verificar(cab[7:].strip())
        except NoAutorizado as e:
            raise HTTPException(401, str(e)) from e
        except AuthNoDisponible as e:
            raise HTTPException(503, str(e)) from e

    def lecturas(u: Usuario) -> tuple[Any, Any]:
        return s.almacenes(u)

    @app.get("/api/salud")
    def salud() -> dict[str, Any]:
        return {"ok": True, "servicio": "datum"}

    @app.get("/api/chat/modelos")
    def modelos() -> dict[str, Any]:
        return modelos_disponibles()

    @app.get("/api/chat/tools")
    def tools(u: Usuario = Depends(usuario)) -> list[dict[str, Any]]:
        db, esc = lecturas(u)
        try:
            cat = leer_catalogo(db)
            return [{"name": f.name, "kind": f.kind, "description": f.description, "read_only": f.read_only,
                     "skill": f.skill, "triggers": f.triggers, "examples": f.examples}
                    for f in [*cat.herramientas, *cat.guias.values()]]
        finally:
            _cerrar(db, esc)

    @app.get("/api/chat/sesiones")
    def sesiones(u: Usuario = Depends(usuario)) -> list[dict[str, Any]]:
        db, esc = lecturas(u)
        try:
            return Sesiones(db).listar(u.id)
        finally:
            _cerrar(db, esc)

    @app.get("/api/chat/sesiones/{session_id}")
    def sesion(session_id: str, u: Usuario = Depends(usuario)) -> dict[str, Any]:
        db, esc = lecturas(u)
        try:
            fila = Sesiones(db).abrir(session_id, u.id)
        except PermissionError as e:
            raise HTTPException(404, "La conversación no existe o no es tuya") from e
        finally:
            _cerrar(db, esc)
        return {"id": str(fila["session_id"]), "title": fila["title"], "tag": fila["tag"],
                "messages": fila["messages"] or []}

    @app.post("/api/chat/adjuntos")
    def adjunto_nuevo(body: AdjuntoIn, u: Usuario = Depends(usuario)) -> dict[str, Any]:
        db, esc = lecturas(u)
        try:
            return adjuntos.nuevo(esc, u.id, file_name=body.file_name, size=body.size, sha256=body.sha256,
                                  page_count=body.page_count, texto=body.texto or "")
        except adjuntos.AdjuntoError as e:
            raise HTTPException(422, str(e)) from e
        finally:
            _cerrar(db, esc)

    @app.delete("/api/chat/adjuntos/{adjunto_id}")
    def adjunto_borrar(adjunto_id: str, u: Usuario = Depends(usuario)) -> dict[str, bool]:
        db, esc = lecturas(u)
        try:
            return {"borrado": adjuntos.borrar(esc, u.id, adjunto_id)}
        finally:
            _cerrar(db, esc)

    def _metas(esc: Any, u: Usuario, ids: list[str]) -> list[dict[str, Any]]:
        if len(ids) > adjuntos.MAX_POR_TURNO:
            raise HTTPException(422, f"Como mucho {adjuntos.MAX_POR_TURNO} PDF por mensaje")
        metas = [adjuntos.leer(esc, u.id, a) for a in ids]
        if any(m is None for m in metas):
            raise HTTPException(404, "Un PDF adjunto ya no está: vuelve a adjuntarlo")
        return metas  # type: ignore[return-value]

    @app.post("/api/chat")
    async def chat(body: ChatIn, u: Usuario = Depends(usuario)) -> StreamingResponse:
        db, esc = await asyncio.to_thread(lecturas, u)
        try:
            metas = await asyncio.to_thread(_metas, esc, u, body.adjuntos or [])
        except HTTPException:
            await asyncio.to_thread(_cerrar, db, esc)
            raise
        cola: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

        async def emit(ev: dict[str, Any]) -> None:
            await cola.put(ev)

        async def trabajo() -> None:
            try:
                await turno(db, mensaje=body.mensaje, usuario=u.email or u.id, emit=emit, user_id=u.id,
                            sesion=body.sesion, pantalla=body.contexto, familia=body.modelo, permitir=body.permitir,
                            sesiones=Sesiones(esc, candados), escritura=esc, adjuntos=metas, token=u.token,
                            subidas=s.subidas, cliente=s.cliente)
            except PermissionError as e:
                await emit({"type": "error", "code": "PermissionError", "message": str(e)})
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 — el fallo va al stream y la web lo pinta
                log.exception("turno de Datum")
                await emit({"type": "error", "code": type(e).__name__, "message": str(e)[:500]})
            finally:
                await asyncio.to_thread(_cerrar, db, esc)
                await cola.put(None)

        tarea = asyncio.create_task(trabajo())

        async def flujo():
            try:
                while True:
                    try:
                        ev = await asyncio.wait_for(cola.get(), timeout=LATIDO_S)
                    except TimeoutError:
                        yield ": latido\n\n"
                        continue
                    if ev is None:
                        return
                    yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"
            finally:
                if not tarea.done():
                    tarea.cancel()

        return StreamingResponse(flujo(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return app
