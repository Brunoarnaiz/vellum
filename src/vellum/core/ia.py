"""Cliente de Claude para las partes con IA, que son opcionales (tablas con visión, clasificación con LLM…).

Credenciales, por orden:

    ANTHROPIC_API_KEY                         la API de Anthropic      modelos claude-haiku-5-5, claude-sonnet-5-5
    VERCEL_AI_GATEWAY (o AI_GATEWAY_API_KEY)  el AI Gateway de Vercel  modelos anthropic/claude-haiku-5.5, …

En los dos casos se usa el SDK de Anthropic (el gateway habla la API de Mensajes en https://ai-gateway.vercel.sh); solo
cambian la URL, la clave y cómo se llaman los modelos. Los modelos se piden por familia («haiku», «sonnet», «opus»)
o por su ID; VELLUM_LLM_HAIKU, VELLUM_LLM_SONNET y VELLUM_LLM_OPUS cambian el que toca a cada familia (por ejemplo
VELLUM_LLM_SONNET=haiku y VELLUM_LLM_OPUS=haiku para no usar más que Haiku).
"""

from __future__ import annotations

import os

GATEWAY_URL = "https://ai-gateway.vercel.sh"
# familia → (ID en la API de Anthropic, ID en el AI Gateway de Vercel)
MODELOS = {
    "haiku": ("claude-haiku-5-5", "anthropic/claude-haiku-5.5"),
    "sonnet": ("claude-sonnet-5-5", "anthropic/claude-sonnet-5.5"),
    "opus": ("claude-opus-5-5", "anthropic/claude-opus-5.5"),          # el juez de la fase 03
}


def clave_gateway() -> str | None:
    return os.environ.get("VERCEL_AI_GATEWAY") or os.environ.get("AI_GATEWAY_API_KEY")


def via_gateway() -> bool:
    """True si las llamadas van por el AI Gateway de Vercel (no hay ANTHROPIC_API_KEY y sí clave del gateway)."""
    return not os.environ.get("ANTHROPIC_API_KEY") and bool(clave_gateway())


def proveedor() -> str:
    return "AI Gateway de Vercel" if via_gateway() else "API de Anthropic"


def modelo(nombre: str) -> str:
    """ID del modelo para el proveedor en uso. ``nombre``: familia (haiku, sonnet), un ID de cualquiera de los dos
    proveedores, o el valor de VELLUM_LLM_HAIKU / VELLUM_LLM_SONNET si se pide la familia."""
    n = (nombre or "").strip()
    if n.lower() in MODELOS:
        n = os.environ.get(f"VELLUM_LLM_{n.upper()}") or n.lower()
    gw = via_gateway()
    for directo, pasarela in MODELOS.values():
        if n.lower() in (directo, pasarela):
            return pasarela if gw else directo
    if n.lower() in MODELOS:
        directo, pasarela = MODELOS[n.lower()]
        return pasarela if gw else directo
    return n


def razonamiento_breve() -> dict:
    """Parámetros para tareas acotadas (transcribir una tabla, rellenar una herramienta): esfuerzo bajo. Con el
    razonamiento por defecto de los modelos 5.5 la respuesta se cortaba en max_tokens; sin razonar nada, Haiku cuenta
    peor las celdas (prueba del 28/11 en GAD_47T05_rev2: 0 celdas aceptadas sin razonamiento, 54 con esfuerzo bajo).
    Quien lo usa deja margen en max_tokens, porque el razonamiento cuenta dentro del tope."""
    return {"output_config": {"effort": "low"}}


def cliente(timeout: float = 120, max_retries: int = 3):
    """Cliente del SDK de Anthropic contra el proveedor en uso."""
    import anthropic
    if via_gateway():
        return anthropic.Anthropic(api_key=clave_gateway(), base_url=GATEWAY_URL, timeout=timeout,
                                   max_retries=max_retries)
    return anthropic.Anthropic(timeout=timeout, max_retries=max_retries)


def cliente_async(timeout: float = 180, max_retries: int = 3):
    """El mismo cliente en asíncrono, para quien escucha el streaming mientras atiende otras peticiones (Datum)."""
    import anthropic
    if via_gateway():
        return anthropic.AsyncAnthropic(api_key=clave_gateway(), base_url=GATEWAY_URL, timeout=timeout,
                                        max_retries=max_retries)
    return anthropic.AsyncAnthropic(timeout=timeout, max_retries=max_retries)


def error_credenciales() -> str | None:
    """None si se puede llamar a los modelos (no hace ninguna llamada); si no, el motivo."""
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return "falta el paquete anthropic (pip install -e '.[ia]')"
    if via_gateway():
        return None
    try:
        cliente()
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {e} (pon ANTHROPIC_API_KEY o VERCEL_AI_GATEWAY en el .env)"
    return None
