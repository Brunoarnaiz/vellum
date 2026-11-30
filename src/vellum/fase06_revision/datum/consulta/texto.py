"""Normalización de texto y coincidencia de términos del diccionario.

Un término es una cadena de una o varias palabras. Cada palabra coincide con un token de la pregunta:
* `palabra`  → igual al token;
* `palab*`   → el token empieza por `palab`.
Las palabras de un término de varias tienen que aparecer seguidas (`maxim* admis*`).
"""

from __future__ import annotations

import re
import unicodedata

_TOKEN = re.compile(r"[a-z0-9]+|#")


def normalizar(texto: str) -> str:
    """Minúsculas, sin tildes, con Ø y " convertidos en palabras."""
    t = (texto or "").replace("Ø", " diametro ").replace("ø", " diametro ").replace("″", '"').replace("”", '"')
    t = t.replace('"', " pulgadas ")
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return t.lower()


def tokens(texto: str) -> list[str]:
    return _TOKEN.findall(normalizar(texto))


def _palabra(patron: str, token: str) -> bool:
    if patron.endswith("*"):
        return token.startswith(patron[:-1])
    return token == patron


def coincide(termino: str, toks: list[str]) -> bool:
    """¿Aparece el término (una o varias palabras seguidas) en la lista de tokens?"""
    partes = normalizar(termino).split()
    n = len(partes)
    if n == 0:
        return False
    for i in range(len(toks) - n + 1):
        if all(_palabra(p, toks[i + j]) for j, p in enumerate(partes)):
            return True
    return False


def alguno(terminos: tuple[str, ...] | list[str], toks: list[str]) -> bool:
    return any(coincide(t, toks) for t in terminos)


def compacto(texto: str) -> str:
    """Solo letras y cifras en mayúsculas: '30-V-07' → '30V07', 'n 3' → 'N3'."""
    return re.sub(r"[^A-Za-z0-9]", "", texto or "").upper()
