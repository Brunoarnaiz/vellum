"""Conversaciones de Datum en ``datum_sessions``: una fila por conversación, con su transcripción completa.

La transcripción (``messages``) solo crece: cada mensaje lleva los bloques de la API tal cual y, en las respuestas, el
modelo, los tokens y el coste. Para mandarla a la API, ``historial_api`` deja solo role y content y repara los
``tool_use`` que se quedaron sin resultado (un turno cortado); no recorta turnos ni resume, porque cambiar el principio
de la conversación invalida la caché y el razonamiento guardado de los modelos 5.5.

Cada conversación es de un usuario (``user_id`` de Supabase Auth): solo él la lee y le añade mensajes.

Viene de ``chat/sesiones.py`` de hack-tc03 (``ops.chat_sessions``), sin el modo en memoria, la compactación, la ventana
de 20 turnos ni la orquestación del turno (``turno.py``). Añadir mensajes es una sola operación (``Almacen.anadir``:
en Postgres, ``messages = messages || …``), así que varios procesos de la API no se pisan; dentro de un proceso, el
candado por conversación además pone los turnos de una misma conversación en fila.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import uuid
from decimal import Decimal
from typing import Any

TABLA = "datum_sessions"
CORTADO = "sin resultado: el turno se cortó"
LISTA = 50


def _ahora() -> str:
    return dt.datetime.now(dt.UTC).replace(microsecond=0).isoformat()


def historial_api(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """La transcripción como la quiere la API: solo role y content, y sin tool_use pendientes de resultado."""
    out: list[dict[str, Any]] = []
    pendientes: list[str] = []

    def cerrar_pendientes() -> None:
        nonlocal pendientes
        if pendientes:
            out.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": t, "is_error": True,
                                                     "content": CORTADO} for t in pendientes]})
            pendientes = []

    for msg in raw:
        content = msg.get("content")
        bloques = content if isinstance(content, list) else [{"type": "text", "text": str(content)}]
        if msg.get("role") == "assistant":
            cerrar_pendientes()
            out.append({"role": "assistant", "content": bloques})
            pendientes = [b["id"] for b in bloques if isinstance(b, dict) and b.get("type") == "tool_use"]
        elif any(isinstance(b, dict) and b.get("type") == "tool_result" for b in bloques):
            if not pendientes:
                continue                     # resultados sin su llamada: la API los rechazaría
            vistos = [b for b in bloques if isinstance(b, dict) and b.get("type") == "tool_result"
                      and b.get("tool_use_id") in pendientes]
            ids = {b["tool_use_id"] for b in vistos}
            vistos += [{"type": "tool_result", "tool_use_id": t, "is_error": True, "content": CORTADO}
                       for t in pendientes if t not in ids]
            out.append({"role": "user", "content": vistos})
            pendientes = []
        else:
            cerrar_pendientes()
            out.append({"role": "user", "content": bloques})
    cerrar_pendientes()
    while out and out[0]["role"] != "user":       # la API empieza siempre por el usuario
        out.pop(0)
    return out


class Sesiones:
    """Las conversaciones de ``datum_sessions`` en un almacén (``vellum.core.almacen``)."""

    def __init__(self, db, candados: dict[str, asyncio.Lock] | None = None):
        """``candados``: los de todo el proceso (la API crea unas Sesiones por petición y los comparte)."""
        self.db = db
        self._candados: dict[str, asyncio.Lock] = {} if candados is None else candados

    def candado(self, session_id: str) -> asyncio.Lock:
        return self._candados.setdefault(session_id, asyncio.Lock())

    def _fila(self, session_id: str, user_id: str) -> dict[str, Any]:
        filas = self.db.leer(TABLA, igual={"session_id": session_id, "user_id": user_id})
        if not filas:
            raise PermissionError("La conversación no existe o no es tuya")
        return filas[0]

    def crear(self, user_id: str, titulo: str, modelo: str, tag: str | None = None) -> dict[str, Any]:
        ahora = _ahora()
        fila = {"session_id": str(uuid.uuid4()), "user_id": user_id, "tag": tag,
                "title": " ".join((titulo or "").split())[:80] or "Nueva consulta", "model": modelo, "messages": [],
                "tokens_in": 0, "tokens_out": 0, "cost_usd": 0, "created_at": ahora, "updated_at": ahora}
        self.db.guardar(TABLA, [fila], "session_id")
        return fila

    def abrir(self, session_id: str, user_id: str) -> dict[str, Any]:
        """La conversación con su transcripción. PermissionError si no existe o es de otro."""
        return self._fila(session_id, user_id)

    def anadir(self, session_id: str, user_id: str, mensajes: list[dict[str, Any]], modelo: str | None = None) -> None:
        """Añade mensajes al final y suma sus tokens y su coste, en una sola operación del almacén (en Postgres, un
        UPDATE con ``messages || …``): dos procesos que añaden a la vez no se pisan."""
        for m in mensajes:
            if m.get("role") not in {"user", "assistant"} or not isinstance(m.get("content"), (str, list)):
                raise ValueError("Cada mensaje es user o assistant y su content, texto o lista de bloques")
        ahora = _ahora()
        modelo = next((m["model"] for m in reversed(mensajes) if m.get("model")), modelo)
        coste = sum((Decimal(str(m.get("cost_usd", 0))) for m in mensajes), Decimal(0))
        n = self.db.anadir(TABLA, {"session_id": session_id, "user_id": user_id},
                           listas={"messages": [{**m, "at": ahora} for m in mensajes]},
                           sumar={"tokens_in": sum(int(m.get("tokens_in", 0)) for m in mensajes),
                                  "tokens_out": sum(int(m.get("tokens_out", 0)) for m in mensajes),
                                  "cost_usd": coste.quantize(Decimal("0.000001"))},   # numeric(12,6): nunca float
                           poner={"updated_at": dt.datetime.fromisoformat(ahora)}
                           | ({"model": modelo} if modelo else {}))
        if not n:
            raise PermissionError("La conversación no existe o no es tuya")

    def listar(self, user_id: str) -> list[dict[str, Any]]:
        """Las 50 últimas conversaciones del usuario (la lista de la web), de la más reciente a la más antigua."""
        filas = self.db.leer(TABLA, igual={"user_id": user_id})
        filas.sort(key=lambda r: str(r["updated_at"] or ""), reverse=True)
        return [{"id": str(r["session_id"]), "title": r["title"], "tag": r["tag"], "model": r["model"],
                 "tokens_in": r["tokens_in"], "tokens_out": r["tokens_out"], "cost_usd": float(r["cost_usd"] or 0),
                 "message_count": len(r["messages"] or []), "created_at": r["created_at"],
                 "updated_at": r["updated_at"]} for r in filas[:LISTA]]


def usuario_por_correo(db, email: str) -> str:
    """El user_id de Supabase Auth de un correo (app_users). AlmacenError si no está dado de alta."""
    from vellum.core.almacen import AlmacenError

    filas = db.leer("app_users", ["user_id", "active"], igual={"email": email})
    if not filas or not filas[0]["active"]:
        raise AlmacenError(f"{email} no es un usuario activo de Vellum (app_users): las conversaciones son de un "
                           "usuario de Supabase Auth")
    return str(filas[0]["user_id"])
