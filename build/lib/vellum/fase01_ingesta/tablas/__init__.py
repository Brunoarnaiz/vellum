"""Detección de tablas por rejilla y lectura de sus celdas.

Viene de hack-tc03: ``ingest/tables.py``, partido por responsabilidades:

    modelo       Seg, Table y las celdas combinadas
    segmentos    segmentos alineados con los ejes, sacados de los dibujos vectoriales
    rejilla      rejillas candidatas y detect_tables
    cabecera     niveles de cabecera, papel de cada columna por su rótulo y tipo de tabla
    papeles      papeles por contenido (boquillas y conexiones) y finish_table
    celdas       filas de table_cells: estado del valor, número, unidad y marca de fila
    maquetacion  tablas del modelo de maquetación de Azure Document Intelligence

Aquí se reexporta la API pública, para usarlo como el antiguo módulo: ``from vellum.fase01_ingesta import tablas as T``.
"""

from .modelo import (  # noqa: F401
    MIN_ROW_H, MIN_SEG, TOL, covering, Seg, Table,
)
from .segmentos import (  # noqa: F401
    extract_segments,
)
from .cabecera import (  # noqa: F401
    HEADER_SCAN, column_role, header_levels, table_kind,
)
from .celdas import (  # noqa: F401
    MARK_KINDS, cell_number, cell_rows, header_unit, row_mark, value_state,
)
from .papeles import (  # noqa: F401
    finish_table, refine_roles,
)
from .rejilla import (  # noqa: F401
    detect_tables, header_with_parents, merged_groups, one_text, reading_order,
)
from .maquetacion import (  # noqa: F401
    add_layout_tables, table_from_layout,
)
