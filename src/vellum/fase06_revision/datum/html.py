"""``crear_html``: Datum escribe un documento HTML (informe, ficha, comparativa…) y el chat se lo da al usuario para
descargarlo.

El HTML viaja en la propia llamada (``tool_use.input.html``): la web lo recibe en el evento ``tool`` (tarjeta con
«Descargar» y vista previa en un iframe aislado) y queda con la conversación en ``datum_sessions``, así que aquí no se
escribe nada. Esta función solo lo valida y devuelve al modelo un resumen corto, sin repetir el documento (ocuparía
otra vez el contexto).

Viene de ``chat/html.py`` de hack-tc03, tal cual.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

# Con MAX_TOKENS = 32000 de modelo.py el HTML no pasa de ~120 000 caracteres.
MAX_CHARS = 120_000

_EXTERNO = re.compile(r"""<(?:script|link|img|iframe)\b[^>]*\b(?:src|href)\s*=\s*["']?((?:https?:)?//[^\s"'>]+)""", re.I)


def nombre_archivo(nombre: str, titulo: str = "") -> str:
    """«Informe boquillas 30V07» → ``informe_boquillas_30v07.html`` (sin acentos ni caracteres raros)."""
    base = (nombre or titulo or "").strip()
    base = re.sub(r"\.html?$", "", base, flags=re.I)
    base = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode("ascii")
    base = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._-").lower()[:80]
    return f"{base or 'datum'}.html"


def crear_html(args: dict[str, Any], _ctx: Any = None, _cat: Any = None) -> dict[str, Any]:
    html = args.get("html")
    if not isinstance(html, str) or not html.strip():
        return {"estado": "ERROR", "motivo": "Falta el argumento html (el documento completo)."}
    if "<" not in html or not re.search(r"<[a-zA-Z!]", html):
        return {"estado": "ERROR", "motivo": "El argumento html no es HTML: escribe el documento con sus etiquetas."}
    n = len(html)
    if n > MAX_CHARS:
        return {
            "estado": "ERROR",
            "motivo": f"El HTML tiene {n:,} caracteres y el máximo es {MAX_CHARS:,}".replace(",", "."),
            "siguiente_paso": "Hazlo más compacto (CSS común en clases, tablas en vez de tarjetas repetidas) y vuelve a llamar.",
        }
    titulo = str(args.get("titulo") or "").strip()
    archivo = nombre_archivo(str(args.get("nombre") or ""), titulo)
    kb = max(1, round(len(html.encode("utf-8")) / 1024))
    res: dict[str, Any] = {
        "estado": "RESUELTO",
        "archivo": archivo,
        "titulo": titulo or archivo,
        "caracteres": n,
        "resumen": f"{archivo} · {kb} KB",
        "siguiente_paso": (
            "El usuario ya tiene en el chat la tarjeta con «Descargar» y la vista previa. No pegues el HTML ni "
            "repitas sus tablas en la respuesta: di en una o dos frases qué contiene y qué queda por comprobar."
        ),
    }
    externos = sorted({m.group(1)[:100] for m in _EXTERNO.finditer(html)})
    if externos:
        res["aviso"] = (
            "Carga recursos de internet; sin conexión no se verán. Si no son imprescindibles, vuelve a llamar sin ellos: "
            + "; ".join(externos[:3])
        )
    return res


DEFINICION: dict[str, Any] = {
    "name": "crear_html", "position": 87, "skill": None, "read_only": True,
    "description": (
        "Entrega al usuario un documento HTML que escribes tú (informe, ficha de equipo, tabla de boquillas, "
        "comparativa de revisiones, resumen para una reunión…): el chat le pone una tarjeta con «Descargar» y "
        "vista previa. Úsala cuando pida un informe, un documento, una página o algo que descargar, pasar o "
        "imprimir. Antes reúne los datos con las demás herramientas: todo valor del HTML sale de ellas, nada "
        "inventado (lo que falte, «sin dato»), con su revisión y su plano. El documento va completo y "
        "autocontenido: <!doctype html>, <meta charset=\"utf-8\">, CSS en <style>, gráficos en SVG en línea y "
        "nada cargado de internet (CDN, fuentes web, imágenes remotas), porque se abre sin conexión; en "
        "español y con @media print para A4. No pegues el HTML en tu respuesta."),
    "input_schema": {"type": "object", "properties": {
        "nombre": {"type": "string",
                   "description": "Nombre del fichero sin extensión, corto (p. ej. informe_boquillas_30V07)."},
        "titulo": {"type": "string", "description": "Título del documento, para la tarjeta del chat."},
        "html": {"type": "string", "description": "Documento HTML completo y autocontenido."}},
        "required": ["nombre", "titulo", "html"]},
}
