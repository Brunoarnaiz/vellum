"""El paquete tiene core y las seis fases, y todas se importan.
"""

import importlib
import pkgutil

import vellum

FASES = [
    "fase01_ingesta",
    "fase02_extraccion",
    "fase03_inferencia",
    "fase04_motor_ifc",
    "fase05_validacion_ifc",
    "fase06_revision",
]


def test_src_solo_tiene_core_y_las_seis_fases():
    paquetes = sorted(m.name for m in pkgutil.iter_modules(vellum.__path__) if m.ispkg)
    assert paquetes == ["core", *FASES]


def test_todos_los_subpaquetes_se_importan():
    for m in pkgutil.walk_packages(vellum.__path__, prefix="vellum."):
        importlib.import_module(m.name)


def test_validacion_ifc_tiene_los_cuatro_controles():
    fase05 = importlib.import_module("vellum.fase05_validacion_ifc")
    controles = sorted(m.name for m in pkgutil.iter_modules(fase05.__path__) if m.name.startswith("g"))
    assert controles == ["g08_esquema", "g09_ids", "g10_geometria", "g11_referencia"]


def _imports_de_fases(fichero):
    """Las fases que importa un fichero (``vellum.faseNN_…`` en import o from)."""
    import ast

    out = set()
    for nodo in ast.walk(ast.parse(fichero.read_text(encoding="utf-8"))):
        nombres = [a.name for a in nodo.names] if isinstance(nodo, ast.Import) else (
            [nodo.module] if isinstance(nodo, ast.ImportFrom) and nodo.module and nodo.level == 0 else [])
        for n in nombres:
            partes = n.split(".")
            if len(partes) > 1 and partes[0] == "vellum" and partes[1] in FASES:
                out.add(partes[1])
    return out


def test_ninguna_fase_importa_de_otra_y_solo_el_orquestador_las_compone():
    """Regla entre sesiones: lo que una fase necesita de otra entra por parámetro o lo pasa el orquestador."""
    from pathlib import Path

    raiz = Path(vellum.__file__).parent
    malos = []
    for f in sorted(raiz.rglob("*.py")):
        rel = f.relative_to(raiz)
        propia = rel.parts[0]
        ajenas = _imports_de_fases(f) - {propia}
        if ajenas and not rel.as_posix().startswith("core/orquestador/"):
            malos.append(f"{rel.as_posix()} → {sorted(ajenas)}")
    assert malos == []
