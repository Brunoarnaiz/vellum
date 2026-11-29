"""El modelo de Datum: una vuelta en streaming con la API de Mensajes, directa o por el AI Gateway de Vercel.

El proveedor y la clave los decide ``vellum.core.ia`` (ANTHROPIC_API_KEY o VERCEL_AI_GATEWAY). Los modelos se piden por
familia (haiku, sonnet, opus), así que VELLUM_LLM_SONNET=haiku o VELLUM_LLM_OPUS=haiku también valen aquí.

    VELLUM_DATUM_MODELO      familia por defecto (haiku mientras las pruebas sean solo con Haiku)
    VELLUM_DATUM_ESFUERZO    low · medium · high (medium: el defecto de Opus 5.5 y Haiku 5.5, pero se fija explícito)
    VELLUM_DATUM_MAX_TOKENS  tope de salida de una vuelta, razonamiento incluido (32000)

Viene de ``chat/modelo.py`` de hack-tc03 (Model Serving de Databricks). El coste es una estimación con la tarifa
pública: ni Databricks ni el gateway lo devolvían en la respuesta.
"""

from __future__ import annotations

import os
import re
from collections.abc import Awaitable, Callable
from typing import Any

from vellum.core import ia

MAX_TOKENS = int(os.environ.get("VELLUM_DATUM_MAX_TOKENS", "32000"))   # cabe un documento largo con su razonamiento
AVISO_ENTRADA = 2000          # cada cuántos caracteres de una llamada larga se avisa de que sigue escribiendo
_NOMBRE_PARCIAL = re.compile(r'"nombre"\s*:\s*"([^"\\]{1,80})"')

FAMILIAS: tuple[dict[str, str], ...] = (
    {"id": "opus", "label": "Opus 5.5", "nota": "Razonamiento profundo · comparativas y modificaciones"},
    {"id": "sonnet", "label": "Sonnet 5.5", "nota": "Equilibrado · consultas técnicas diarias"},
    {"id": "haiku", "label": "Haiku 5.5", "nota": "Rápido · búsquedas puntuales de valores"},
)

# USD por millón de tokens (entrada, salida), tarifa de lista de Anthropic a noviembre de 2026
TARIFAS: dict[str, tuple[float, float]] = {
    "opus-5-5": (4.0, 20.0),
    "sonnet-5-5": (2.0, 10.0),
    "haiku-5-5": (0.10, 0.50),
}
TARIFA_DESCONOCIDA = TARIFAS["opus-5-5"]      # la más cara: nunca subestimar el coste


def coste(modelo: str | None, tokens_in: int, tokens_out: int) -> float:
    """Coste estimado en USD de una vuelta; nunca cero si hubo tokens. Vale el ID directo o el del gateway."""
    clave = (modelo or "").lower().replace(".", "-")          # anthropic/claude-haiku-5.5 → …haiku-5-5
    tin, tout = next((t for k, t in TARIFAS.items() if k in clave), TARIFA_DESCONOCIDA)
    estimado = (max(tokens_in, 0) * tin + max(tokens_out, 0) * tout) / 1_000_000
    return max(0.000001, round(estimado, 6)) if estimado > 0 else 0.0


def familia_por_defecto() -> str:
    f = (os.environ.get("VELLUM_DATUM_MODELO") or "haiku").strip().lower()
    return f if f in {m["id"] for m in FAMILIAS} else "haiku"


def modelos_disponibles() -> dict[str, Any]:
    """Lo que enseña el selector de la web: la familia por defecto y las que se pueden elegir."""
    return {"default": familia_por_defecto(), "modelos": [dict(m) for m in FAMILIAS]}


def resolver_familia(solicitada: str | None) -> str:
    """La familia pedida (``haiku`` o un ID que la contenga, como ``claude-haiku-5-5``); si no, la de por defecto."""
    s = (solicitada or "").strip().lower()
    return next((m["id"] for m in FAMILIAS if m["id"] in s), None) or familia_por_defecto()


class Modelo:
    """Una vuelta en streaming con razonamiento adaptativo resumido (se enseña en la interfaz)."""

    def __init__(self, sistema: list[dict[str, Any]], familia: str | None = None, esfuerzo: str | None = None,
                 cliente: Any = None):
        self.sistema = sistema
        self.familia = resolver_familia(familia)
        self.modelo = ia.modelo(self.familia)
        self.esfuerzo = esfuerzo or os.environ.get("VELLUM_DATUM_ESFUERZO", "medium")
        self._cliente = cliente

    def cliente(self):
        if self._cliente is None:
            self._cliente = ia.cliente_async()
        return self._cliente

    async def vuelta(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
                     emit: Callable[[dict[str, Any]], Awaitable[None]], tool_choice: dict[str, Any] | None = None):
        kwargs: dict[str, Any] = {
            "model": self.modelo, "max_tokens": MAX_TOKENS, "system": self.sistema, "tools": tools,
            "messages": messages, "thinking": {"type": "adaptive", "display": "summarized"},
            "output_config": {"effort": self.esfuerzo},
        }
        if tool_choice:
            kwargs["tool_choice"] = tool_choice
        uso: dict[str, Any] = {}          # la llamada que se está escribiendo: id, nombre, JSON parcial y aviso
        async with self.cliente().messages.stream(**kwargs) as stream:
            async for ev in stream:
                if ev.type == "content_block_start" and getattr(ev.content_block, "type", None) == "thinking":
                    await emit({"type": "thinking_start"})
                elif ev.type == "content_block_start" and getattr(ev.content_block, "type", None) == "tool_use":
                    uso = {"id": ev.content_block.id, "name": ev.content_block.name, "json": "", "avisado": 0}
                elif ev.type == "content_block_delta":
                    if ev.delta.type == "thinking_delta":
                        await emit({"type": "thinking", "delta": ev.delta.thinking})
                    elif ev.delta.type == "text_delta":
                        await emit({"type": "text", "delta": ev.delta.text})
                    elif ev.delta.type == "input_json_delta" and uso:
                        uso["json"] += ev.delta.partial_json or ""
                        n = len(uso["json"])
                        if n - uso["avisado"] >= AVISO_ENTRADA:
                            uso["avisado"] = n
                            m = _NOMBRE_PARCIAL.search(uso["json"])
                            await emit({"type": "tool_input", "id": uso["id"], "name": uso["name"], "chars": n,
                                        **({"nombre": m.group(1)} if m else {})})
            return await stream.get_final_message()

    def coste(self, usage: Any) -> float:
        return coste(self.modelo, int(getattr(usage, "input_tokens", 0) or 0),
                     int(getattr(usage, "output_tokens", 0) or 0))
