"""Fixtures del motor IFC: los equipos sintéticos de ``vellum.core.contrato.muestras`` y los ejemplos ficticios de la
capa B (``contracts/ejemplos``)."""
import json
from pathlib import Path

import pytest

from vellum.core.contrato import muestras as samples

EJEMPLOS = Path(__file__).resolve().parents[2] / "contracts" / "ejemplos"
TS = "2026-11-25T00:00:00"


@pytest.fixture(params=list(samples.ALL))
def any_sample(request):
    return samples.ALL[request.param]()


@pytest.fixture
def vessel():
    return samples.vertical_vessel()


@pytest.fixture
def ejemplo():
    """Lee un ejemplo del contrato por nombre (``EJ-V-0001_rev1.modelo``)."""
    return lambda nombre: json.loads((EJEMPLOS / f"{nombre}.json").read_text(encoding="utf-8"))
