"""Fixtures de la fase 03: los equipos sintéticos de ``vellum.core.contrato.muestras``."""
import pytest

from vellum.core.contrato import muestras as samples


@pytest.fixture(params=list(samples.ALL))
def any_sample(request):
    return samples.ALL[request.param]()


@pytest.fixture
def vessel():
    return samples.vertical_vessel()
