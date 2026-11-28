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
