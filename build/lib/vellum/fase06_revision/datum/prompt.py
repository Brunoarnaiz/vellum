"""Prompt del sistema en dos capas (la común, que se cachea, y la del usuario) y la cola de cada turno.

Viene de ``chat/prompt.py`` de hack-tc03, que juntaba dos identidades («Eres Datum» y «Eres el asistente de GA2MODEL»):
aquí hay una sola, con las reglas de consulta dentro. Las de los adjuntos y ``crear_html`` van en su guía y en su
herramienta.
"""

from __future__ import annotations

from typing import Any

from .consulta import REGLAS_CONSULTA

REGLAS = """Eres Datum, el asistente de ingeniería de Vellum: respondes sobre los planos GA de los equipos con lo que \
dicen los datos. Razona siempre en español: tu razonamiento y su resumen, en español.
- Antes de contestar con un dato, usa las herramientas. Nunca completes un valor de memoria.
- Si una herramienta devuelve ERROR, corrige los argumentos y vuelve a intentarlo una vez; si sigue, díselo al usuario.
- Varias consultas independientes van en la misma respuesta (se ejecutan a la vez).
- Nada se escribe sin el permiso del usuario: el botón de la tarjeta del plan («Aplicar» o «Registrar»).
- Respuestas cortas y técnicas, con tablas cuando haya más de tres valores."""


def sistema(catalogo: Any, usuario: str) -> list[dict[str, Any]]:
    """Bloques de ``system``: la capa común con ``cache_control`` y, aparte, quién pregunta."""
    lista = "\n".join(f"- {g.name}: {g.description}" for g in list(catalogo.guias.values())[:15])
    fijo = (f"{REGLAS}\n\n{REGLAS_CONSULTA}\nSkills (cárgalas con load_skill):\n{lista}\n\n"
            "IMPORTANTE: escribe SIEMPRE tu razonamiento interno (thinking) y su resumen en español, nunca en inglés.")
    return [{"type": "text", "text": fijo, "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": f"Usuario: {usuario}."}]


def cola(pantalla: dict[str, Any] | None, permitir: str | None = None,
         adjuntos: list[dict[str, Any]] | None = None) -> str | None:
    """Lo que va detrás del mensaje del usuario: el plano que tiene abierto en la web ([Pantalla]), los PDF que ha
    adjuntado ([Adjunto]) y el botón que acaba de pulsar («Aplicar» en un plan de modificación, «Registrar» en un
    alta de documento), si hay."""
    from .adjuntos import linea_cola

    partes = [linea_cola(m) for m in adjuntos or []]
    if pantalla and pantalla.get("tag"):
        donde = ([f"plano {pantalla['tag']}"]
                 + ([f"rev {pantalla['rev']}"] if pantalla.get("rev") is not None else [])
                 + ([f"página {pantalla['pagina']}"] if pantalla.get("pagina") is not None else []))
        partes.append("[Pantalla] El usuario tiene abierto: " + ", ".join(donde)
                      + ". Si pregunta por «este plano» o «aquí», es ese.")
    if permitir:
        boton = "Registrar" if permitir.startswith("doc-") else "Aplicar"
        partes.append(f"[El usuario ha pulsado «{boton}» en el plan {permitir}]")
    return "\n".join(partes) or None
