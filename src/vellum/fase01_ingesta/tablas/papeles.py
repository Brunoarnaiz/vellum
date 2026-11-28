"""Papeles de columna por contenido (tablas de boquillas y conexiones) y cierre de cada tabla."""

from __future__ import annotations

import re

from .cabecera import column_role, table_kind
from .celdas import _MARK_TOKEN, MARK_KINDS, _upper, row_mark
from .modelo import Table

# ---------------------------------------------------------------- papeles por contenido

# Valores que delatan el papel de una columna sin cabecera reconocible (solo en tablas de boquillas y conexiones)
_CONTENT_ROLES = [(role, re.compile(rx)) for role, rx in [
    ("RATING", r"^\d{2,4}\s*(#|LBS?)$|^CL(ASS)?\.?\s*\d{2,4}\s*#?$|^PN\s*\d{1,3}$"),
    ("SIZE", r"^\d{1,2}(?:[.,]\d+)?(?:[ -]\d/\d)?\s*(\"|”|'')|^\d/\d\s*(\"|”)|^DN\s*\d{2,4}$"),
    ("ORIENTATION", r"^\d{1,3}(?:[.,]\d+)?\s*[°º]$"),
    ("ELEVATION", r"^(EL|ELEV)\.?\s*[+±-]?\s*\d"),
    ("SCHEDULE", r"^(SCH|THK)\.?\s*\S+|^(XXS|XS|STD)$"),
    ("TYPE", r"^(L?WN|SO|SW|BL|LJ|L?WNRF|SORF|PIPE)(\s|$)"),
]]
_INT = re.compile(r"^\d{1,3}$")
_NOZZLE_ROLES = {"QTY", "SIZE", "RATING", "FACING", "TYPE", "SCHEDULE", "SERVICE", "PROJECTION", "ORIENTATION",
                 "ELEVATION", "FORCE", "MOMENT", "X", "Y", "Z"}


def _data_values(t: Table, j: int) -> list[str]:
    return [t.cells[i][j].strip() for i in range(t.header_levels, len(t.cells)) if j < len(t.cells[i]) and t.cells[i][j].strip()]


def _mark_share(t: Table, j: int) -> float:
    """Cuánto parece de marcas una columna: 1 por cada valor con marca con cifras (N1, A3, L1-8, 781), ½ si son solo
    letras cortas (A, MH) y 0 si no hay marca (Design Code:, PWHT:, una nota). Vale la media de toda la columna o
    la de sus ocho primeros valores, la mayor: hay rejillas con la lista de boquillas arriba y una sección de datos
    de diseño debajo (GAD_BF-V-0016_rev2), y la columna de marcas no deja de serlo por las etiquetas de abajo."""
    vals = _data_values(t, j)
    if not vals:
        return 0.0
    scores = []
    for v in vals:
        m = row_mark(v)
        if m is None:
            scores.append(0.0)
        elif len(v.split()) == 1:
            # una marca con letra y cifras (N6, K3A) puntúa algo más que un número solo (781, que puede ser marca, o
            # 10, que puede ser el nº de línea del formulario): ante un empate gana la columna de marcas con letra
            scores.append((1.0 if _MARK_TOKEN.match(m) else 0.9) if any(ch.isdigit() for ch in m) else 0.5)
        else:     # marca dentro de un texto (N5 (deleted)) o solo un número en una frase (Thk 90 Insulation)
            scores.append(0.75 if any(_MARK_TOKEN.match(w) for w in m.split()) else 0.5)
    head = scores[:8]
    return max(sum(scores) / len(scores), sum(head) / len(head) if len(head) >= 3 else 0.0)


def _is_line_counter(t: Table, j: int) -> bool:
    """Columna de nº de línea de un formulario (1, 2, 3… también en las filas de cabecera). Puede acabar con los
    textos del cajetín del pie (DOCUMENT TITLE, HDM-BF-C-0003): basta con que el 80 % sean números crecientes."""
    vals = [row[j].strip() for row in t.cells if j < len(row) and row[j].strip()]
    nums = [int(v) for v in vals if _INT.match(v)]
    if len(nums) < 5 or len(nums) < 0.8 * len(vals):
        return False
    return all(b > a for a, b in zip(nums, nums[1:]))


def refine_roles(t: Table) -> None:
    """Revisa los papeles de las columnas con su contenido, después de leer la cabecera:
    · MARK solo se queda en la columna que de verdad trae marcas. Si hay varias, en la que más (una columna «Nozzle
      Type» o «NOZZLE DATA / ANCHO REF.» no es la de marcas); las demás toman el papel de su cabecera sin MARK. En
      una hoja de datos la columna de etiquetas (ITEM Nº, Design Code:, PWHT:) no es MARK.
    · La columna de nº de línea de los formularios es LINE_NO.
    · En las tablas de boquillas y conexiones, una columna sin papel por su cabecera lo toma de sus valores si al
      menos el 60 % lo delata (de toda la columna o de sus ocho primeros valores): 300# → RATING, 12" → SIZE,
      90° → ORIENTATION, EL.+1500 → ELEVATION, Sch. 40 → SCHEDULE, WN RF → TYPE; y si la tabla no tiene columna
      MARK y ya parece de boquillas, la que trae marcas (N1, K3B) lo es."""
    roles = list(t.column_roles)
    marks = [j for j, r in enumerate(roles) if r == "MARK"]
    share = {j: _mark_share(t, j) for j in marks}
    keep = max(marks, key=lambda j: (share[j], -j)) if marks else None
    # con un solo valor, la columna solo es de marcas si ese valor es una marca limpia (N1 en una hoja de datos de una
    # boquilla), no un texto con números (la de «WEIGHT & CAPACITY / … Nozzles…», con una nota debajo)
    if keep is not None and (share[keep] < 0.5 or (len(_data_values(t, keep)) < 2 and share[keep] < 0.9)):
        keep = None
    for j in marks:
        if j != keep:
            roles[j] = column_role(t.header[j] if j < len(t.header) else "", frozenset({"MARK"}))
    for j, r in enumerate(roles):
        if r == "UNKNOWN" and _is_line_counter(t, j):
            roles[j] = "LINE_NO"
    t.column_roles = roles
    if t.kind not in MARK_KINDS:
        return
    for j, r in enumerate(roles):
        if r != "UNKNOWN":
            continue
        vals = [_upper(v) for v in _data_values(t, j)]
        if len(vals) < 2:
            continue
        for role, rx in _CONTENT_ROLES:
            hits = [bool(rx.search(v)) for v in vals]
            head = hits[:8]       # como en _mark_share: la lista arriba y otra sección (o basura de OCR) debajo
            if sum(hits) >= 0.6 * len(hits) or (len(head) >= 3 and sum(head) >= 0.6 * len(head)):
                roles[j] = role
                break
    # Una columna de marcas sin cabecera solo se reconoce en una tabla que ya parece de boquillas (dos papeles
    # propios): en una rejilla del dibujo con etiquetas de boquilla sueltas (H1B, K5) no hay columna MARK.
    if "MARK" not in roles and len(set(roles) & _NOZZLE_ROLES) >= 2:
        cands = [j for j, r in enumerate(roles) if r == "UNKNOWN" and len(_data_values(t, j)) >= 2]
        best = max(cands, key=lambda j: (_mark_share(t, j), -j), default=None)
        if best is not None and _mark_share(t, best) >= 0.6:
            roles[best] = "MARK"
    t.column_roles = roles


def finish_table(t: Table, title: str | None) -> None:
    """Título de encima, tipo y papeles definitivos de una tabla. El tipo se decide dos veces: los papeles por
    contenido solo se buscan en tablas de boquillas, y pueden confirmar el tipo (NOZZLE_LOADS con FORCE)."""
    t.title = title
    t.kind = table_kind(t, title)
    refine_roles(t)
    kind = table_kind(t, title)
    if kind != t.kind:          # al revisar MARK cambió el tipo: los papeles por contenido dependen de él
        t.kind = kind
        refine_roles(t)
        t.kind = table_kind(t, title)
