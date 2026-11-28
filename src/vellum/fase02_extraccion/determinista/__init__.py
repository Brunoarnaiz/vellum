"""Extractor determinista: tablas de la fase 01 → JSON crudo (capa A, ``core/contrato/capas/esquemas/``).

Principio del contrato: la capa A es LO QUE DICE EL PLANO. Cada lectura es un dato literal con su cita en las tablas
de la fase 01; nada se convierte (unidades y datums del plano) ni se deduce (eso es la inferencia, fase 03). Por eso
no se emite, por ejemplo, una orientación calculada por la posición de una marca en la planta: solo los ángulos
escritos.

Reglas:
* Boquillas: tablas detectadas con columna MARK y alguna de SERVICE, TYPE, FACING, QTY o SIZE (las de cargas no las
  tienen; WELD_ORIENTATION y NOZZLE_LOADS se descartan). Marcas normalizadas (N01 = N1) y grupos expandidos
  (L1-6, SV1÷8). Cada celda se cita con su cell_id (table_id + _rFF_cCC, el formato de table_cells).
  El tamaño también se busca dentro de la descripción («4" FOAM INJECTION», tablas por OCR).
* Elevación: cada «EL.±» con su número (en el mismo fragmento o justo a la derecha) junto a una marca conocida en la
  misma fila. Datum BTL si en ese documento hay un «T.L.» junto a «EL.±0.00».
* Orientación: ángulo escrito junto a una marca dentro de una planta (rótulos 0°/90°/180°/270°) y coherente con su
  posición (±30°). Planta con «TO BE DEFINED»/«HOLD» sin marcas → orientación HOLD para las boquillas conocidas.
* Carcasa, fondos, soporte, diseño y pesos: etiqueta (es/en) y valor en la misma fila, y textos de fondo
  («SEMI-ELLIPTICAL HEAD 2:1 INS.ø 4150 THK. MIN. 26»).
* TAG: casi nunca está en el plano (cajetín borrado): sale del nombre del fichero (method FILENAME).

Viene de hack-tc03: ``extract/deterministic.py``, partido por responsabilidades:

    vocabulario   vocabulario.yaml compilado (cabeceras, notaciones, tipos, etiquetas) y la versión del extractor
    texto         marcas, grupos de marcas, números, tamaños, ratings y ángulos
    pagina        escala por la letra mediana, centros y sistema de lectura de un texto girado
    lecturas      constructor de lecturas con su cita (Readings)
    cotas         elevaciones del dibujo y ordenadas de los horizontales
    boquillas     tablas de boquillas (rejilla o texto alineado) y marcas del dibujo
    orientaciones ángulos escritos en las plantas y marco de cada planta
    etiquetas     datos de diseño, pesos y norma: etiqueta y valor en la misma fila
    carcasa       diámetro por tramo, TL-TL, cotas con rótulo, fondos, soporte y clase vista
    extractor     DeterministicExtractor, que lo encadena

Aquí se reexporta la API (también los nombres privados que usan los tests), para usarlo como el antiguo módulo:
``from vellum.fase02_extraccion import determinista as D``.
"""
from .vocabulario import (  # noqa: F401
    VOCAB_FILE, _alt, load_vocab, VOCAB, RULES_VERSION, VERSION, EL_RE, HOLD_RE, HEAD_TYPES, SUPPORTS,
    DESIGN_LABELS, WEIGHT_LABELS, CODE_RE, ID_RE, TLTL_RE, HEADER_ROLES, TO_TL_RE,
)
from .texto import (  # noqa: F401
    MARK_RE, RANGE_RE, NUM_RE, UNIT_RE, FLANGE, FACING, norm_mark, expand_marks, number, parse_size, parse_rating,
    angle_of,
)
from .pagina import (  # noqa: F401
    REF_FONT_PT, set_scale, px, center, text_frame, _square, _quarter, _along,
)
from .lecturas import (  # noqa: F401
    DOC_CONF, DOC_TYPE, SPAN_METHOD, TABLE_METHOD, Readings,
)
from .cotas import (  # noqa: F401
    SIGNED_RE, is_elevation, _el_value, _marks_in, _elevations, _ordinates,
)
from .boquillas import (  # noqa: F401
    NOZZLE_TABLE_KINDS, _nozzle_tables, _row_marks, header_role, _text_tables, _drawing_marks,
)
from .orientaciones import (  # noqa: F401
    _plan_frames, _orientations,
)
from .etiquetas import (  # noqa: F401
    _row_value, _unit_in, _FREE_NUM, design_value, _labels,
)
from .carcasa import (  # noqa: F401
    _labelled_dimension, _next_value, _inside_tangent_lines, _SIGNED_TO_TL, _axis_and_up, _shell_heads, _supports,
    _class_seen,
)
from .extractor import (  # noqa: F401
    DeterministicExtractor,
)
