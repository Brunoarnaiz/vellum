"""Las cinco herramientas de consulta (solo lectura): su esquema, una sola definición, y el despachador.

Los esquemas son planos (sin objetos anidados): Haiku no respeta bien los anidados. Todas las respuestas llevan
``estado`` (RESUELTO · VARIOS · AMBIGUO · NO_ENCONTRADO · SIN_DATOS · ERROR) y ``siguiente_paso``, una frase para el
modelo con lo que debe hacer a continuación. ``REGLAS_CONSULTA`` va en el prompt del sistema.

Viene de ``rag/herramientas.py`` de hack-tc03, sin el formato de OpenAI ni el consultor global por defecto.
"""

from __future__ import annotations

from typing import Any

from .consultor import Consultor

REGLAS_CONSULTA = """Consultas sobre los planos GA de recipientes, columnas y tanques:
- Pasa siempre la pregunta literal del usuario en `pregunta`. Rellena tag, rev, entidad o concepto solo si el \
usuario los dijo de forma explícita.
- Si la herramienta devuelve AMBIGUO, pregunta al usuario cuál de las opciones quiere. No elijas tú.
- Si devuelve VARIOS, enseña todos los valores con su etiqueta.
- Cita cada valor con su unidad, la revisión y la página (evidencia.page_id). Si trae avisos (OCR, confianza \
baja, sin evidencia, alerta de datos), dilos.
- Si devuelve NO_ENCONTRADO, di que no está en el JSON validado y enseña lo que hay en el documento de origen.
"""

HERRAMIENTAS: list[dict[str, Any]] = [
    {
        "name": "consultar_campo",
        "description": (
            "Busca un dato de un plano (presión de diseño, espesor de la brida de la N3, orientación de una boquilla, "
            "peso en vacío…) en el JSON validado vigente y devuelve el valor con su unidad, revisión y evidencia "
            "(documento, página, recuadro). Identifica el equipo, la revisión y la boquilla por coincidencia exacta "
            "y el dato con un diccionario cerrado: si la pregunta no dice cuál de varios datos parecidos quiere, "
            "devuelve todos (VARIOS) o pide aclarar (AMBIGUO). Si el dato no está en el JSON, adjunta lo que hay en "
            "las tablas del documento de origen."),
        "parameters": {
            "pregunta": {"type": "string", "description": "La pregunta literal del usuario."},
            "tag": {"type": "string", "description": "TAG del equipo (80V01, BF-C-0001) si el usuario lo dijo."},
            "rev": {"type": "integer", "description": "Revisión (1, 2) si el usuario la dijo. Sin ella se "
                                                      "devuelven todas las revisiones."},
            "entidad": {"type": "string", "description": "Marca de la boquilla o elemento (N3, M1) si el usuario "
                                                         "la dijo."},
            "concepto": {"type": "string", "description": "Id exacto de listar_conceptos (NOZZLE.flange_thickness). "
                                                          "Solo si el usuario nombró el dato sin ambigüedad."},
        },
        "required": ["pregunta"],
    },
    {
        "name": "buscar_boquilla_por_servicio",
        "description": (
            "Encuentra las boquillas de un equipo por su servicio (alimentación, salida de vapor, venteo, drenaje, "
            "boca de hombre, transmisor de nivel…). Distingue entrada/salida y venteo/drenaje por palabras, no por "
            "parecido. Devuelve la marca de cada boquilla con su servicio y sus datos principales."),
        "parameters": {
            "servicio": {"type": "string", "description": "El servicio tal como lo dice el usuario."},
            "tag": {"type": "string", "description": "TAG del equipo."},
            "rev": {"type": "integer", "description": "Revisión, si el usuario la dijo."},
        },
        "required": ["servicio", "tag"],
    },
    {
        "name": "buscar_en_documento",
        "description": (
            "Busca directamente en las tablas y el texto de los documentos de origen del plano (GA, hoja de datos, "
            "VESOR, estructura), sin pasar por el JSON. Úsala para datos que el JSON no recoge (material, schedule, "
            "junta…) o para comprobar un valor. Con `entidad` sola devuelve la fila entera de esa boquilla en sus "
            "tablas; con `cabecera` devuelve esa columna; con `texto` busca ese texto."),
        "parameters": {
            "tag": {"type": "string", "description": "TAG del equipo."},
            "rev": {"type": "integer", "description": "Revisión del GA (la hoja de datos y el VESOR no tienen)."},
            "entidad": {"type": "string", "description": "Marca de la fila (N3)."},
            "texto": {"type": "string", "description": "Texto a buscar (DESIGN PRESSURE, material, SA-516)."},
            "cabecera": {"type": "string", "description": "Cabecera de columna de una tabla (MATERIAL, SCH)."},
        },
        "required": ["tag"],
    },
    {
        "name": "ver_evidencia",
        "description": (
            "Devuelve el fragmento de texto o la celda de tabla de la que salió un valor (con su página y recuadro "
            "para resaltarlo en el visor) y, si es una celda, la fila entera con sus cabeceras."),
        "parameters": {
            "ref": {"type": "string", "description": "evidencia.ref de un valor devuelto por consultar_campo."},
        },
        "required": ["ref"],
    },
    {
        "name": "listar_conceptos",
        "description": (
            "Lista los datos que se pueden consultar (id y nombre). Con tag, solo los que tiene ese plano y cuántos "
            "elementos tienen cada uno."),
        "parameters": {
            "tag": {"type": "string", "description": "TAG del equipo (opcional)."},
            "rev": {"type": "integer", "description": "Revisión (opcional)."},
        },
        "required": [],
    },
]

_POR_NOMBRE = {h["name"]: h for h in HERRAMIENTAS}


def _esquema(h: dict) -> dict:
    return {"type": "object", "properties": h["parameters"], "required": h["required"]}


def para_anthropic() -> list[dict]:
    """Formato ``tools`` de la API de Mensajes de Anthropic."""
    return [{"name": h["name"], "description": h["description"], "input_schema": _esquema(h)} for h in HERRAMIENTAS]


def _limpiar(nombre: str, args: dict) -> dict:
    props = _POR_NOMBRE[nombre]["parameters"]
    out = {}
    for k, v in (args or {}).items():
        if k not in props or v in (None, ""):
            continue
        if props[k]["type"] == "integer":
            try:
                v = int(str(v).strip().lower().removeprefix("rev").strip())
            except ValueError:
                raise ValueError(f"«{k}» tiene que ser un número entero")
        else:
            v = str(v)
        out[k] = v
    falta = [r for r in _POR_NOMBRE[nombre]["required"] if r not in out]
    if falta:
        raise ValueError(f"faltan argumentos obligatorios: {', '.join(falta)}")
    return out


def ejecutar(nombre: str, argumentos: dict | None, consultor: Consultor) -> dict:
    """Ejecuta una herramienta de consulta; nunca lanza: un fallo vuelve como ``estado: ERROR``."""
    if nombre not in _POR_NOMBRE:
        return {"estado": "ERROR", "motivo": f"Herramienta desconocida: {nombre}",
                "opciones": list(_POR_NOMBRE), "siguiente_paso": "Usa una de las herramientas disponibles."}
    try:
        return getattr(consultor, nombre)(**_limpiar(nombre, argumentos or {}))
    except Exception as e:
        return {"estado": "ERROR", "motivo": f"{type(e).__name__}: {e}"[:500],
                "siguiente_paso": "Revisa los argumentos o díselo al usuario; no inventes el dato."}
