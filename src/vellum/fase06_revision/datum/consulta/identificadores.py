"""Identificadores por coincidencia exacta: TAG, revisión y clave de entidad (marca de boquilla).

Nunca se aproxima: 80V01 y 81V01 se diferencian en un dígito y 'BF-C-1' no es 'BF-C-0001'. Lo único que se
tolera es el separador: '80-V-01', '80 V 01' y '80v01' son el mismo TAG; 'N-3' y 'n3' son la misma boquilla.
"""

from __future__ import annotations

import re

from .texto import compacto

_REV = re.compile(r"\brev(?:isi[oó]n)?\.?\s*[-_]?\s*(\d{1,2})\b", re.IGNORECASE)
_CLAVE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{1,3})\s?[-_.]?\s?(\d{1,3})([A-Za-z]?)(?![A-Za-z0-9])")
_NUMERO_BOQUILLA = re.compile(r"\b(?:boquilla|tobera|conexi[oó]n|nozzle)\s+(?:n[º°o.]?\s*)?(\d{1,3})([A-Za-z]?)\b",
                              re.IGNORECASE)


def _patron_tag(tag: str) -> re.Pattern:
    trozos = re.findall(r"[A-Za-z]+|\d+", tag)
    cuerpo = r"[-_ ]?".join(re.escape(t) for t in trozos)
    return re.compile(rf"(?<![A-Za-z0-9]){cuerpo}(?![A-Za-z0-9])", re.IGNORECASE)


def detectar_tags(texto: str, tags: list[str]) -> list[str]:
    """TAGs conocidos que aparecen en el texto (puede haber varios)."""
    return [t for t in tags if _patron_tag(t).search(texto or "")]


def normalizar_tag(valor: str, tags: list[str]) -> str | None:
    """El TAG conocido que corresponde a un valor dado por el chatbot ('80-v-01' → '80V01'); None si no existe."""
    c = compacto(valor)
    return next((t for t in tags if compacto(t) == c), None)


def detectar_rev(texto: str) -> int | None:
    m = _REV.search(texto or "")
    return int(m.group(1)) if m else None


def detectar_claves(texto: str, claves: list[str]) -> list[str]:
    """Claves de entidad existentes que aparecen escritas en el texto ('N3', 'n-3A', 'M 1')."""
    por_compacto = {compacto(k): k for k in claves}
    vistas: list[str] = []
    for m in _CLAVE.finditer(texto or ""):
        k = por_compacto.get((m.group(1) + m.group(2) + m.group(3)).upper())
        if k and k not in vistas:
            vistas.append(k)
    return vistas


def claves_inexistentes(texto: str, claves: list[str]) -> list[str]:
    """Marcas escritas en el texto con el mismo prefijo que las existentes (N, M…) pero que no existen ('N7' cuando
    solo hay N1-N5). Sirve para decir «la N7 no está en el JSON» en vez de responder de otra boquilla."""
    prefijos = {m.group(1) for k in claves if (m := re.fullmatch(r"([A-Z]{1,3})\d{1,3}[A-Z]?", compacto(k)))}
    existentes = {compacto(k) for k in claves}
    out = []
    for m in _CLAVE.finditer(texto or ""):
        c = (m.group(1) + m.group(2) + m.group(3)).upper()
        if m.group(1).upper() in prefijos and c not in existentes and c not in out:
            out.append(c)
    return out


def claves_por_numero(texto: str, claves: list[str]) -> list[str]:
    """«boquilla 3» no dice si es N3, N3A o M3: devuelve las claves con ese número para preguntar, nunca elige."""
    m = _NUMERO_BOQUILLA.search(texto or "")
    if not m:
        return []
    num, suf = m.group(1).lstrip("0") or "0", m.group(2).upper()
    out = []
    for k in claves:
        km = re.fullmatch(r"([A-Za-z]{1,3})0*(\d+)([A-Za-z]?)", compacto(k))
        if km and km.group(2) == num and (not suf or km.group(3) == suf):
            out.append(k)
    return out


def normalizar_clave(valor: str, claves: list[str]) -> str | None:
    c = compacto(valor)
    return next((k for k in claves if compacto(k) == c), None)
