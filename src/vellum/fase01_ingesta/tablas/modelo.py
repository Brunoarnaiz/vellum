"""Piezas comunes de las tablas: segmentos, la tabla detectada y sus celdas combinadas."""

from __future__ import annotations

from dataclasses import dataclass, field

TOL = 1.5          # tolerancia de cruce entre segmentos (pt)
MIN_SEG = 6.0      # longitud mínima de un segmento útil (pt)
MIN_ROW_H = 4.0    # filas más bajas que esto son rayado, no filas


@dataclass
class Seg:
    pos: float      # y si es horizontal, x si es vertical
    a: float        # inicio (x0 o y0)
    b: float        # fin (x1 o y1)

    @property
    def length(self) -> float:
        return self.b - self.a


@dataclass
class Table:
    bbox: tuple[float, float, float, float]
    cells: list[list[str]]
    header_levels: int
    header: list[str]
    column_roles: list[str]
    kind: str
    rotation: int
    confidence: float
    title: str | None = None
    span_ids: list[int] = field(default_factory=list)
    word_cells: dict = field(default_factory=dict)
    row_bounds: list[tuple[float, float]] = field(default_factory=list)   # (y0, y1) de cada fila de `cells`
    col_bounds: list[tuple[float, float]] = field(default_factory=list)   # (x0, x1) de cada columna de `cells`
    source: str | None = None       # AZURE_DI si la tabla la da el modelo de maquetación; None si sale de la rejilla
    cell_boxes: dict = field(default_factory=dict)     # (fila, columna) → caja, cuando no sale de row/col_bounds
    cell_spans: dict = field(default_factory=dict)     # (fila, columna) → (filas, columnas) de una celda combinada
    inner_title: str | None = None  # rótulo que ocupa todo el ancho de la tabla (WEIGHT TABLE): título, no cabecera

def covering(spans: dict) -> dict[tuple[int, int], tuple[int, int]]:
    """Posición tapada por una celda combinada → la celda que la tapa (su esquina de arriba a la izquierda)."""
    return {(r, c): a for a, (rs, cs) in spans.items()
            for r in range(a[0], a[0] + rs) for c in range(a[1], a[1] + cs) if (r, c) != a}
