"""core/ia: qué proveedor y qué ID de modelo se usan según las credenciales del entorno."""

from __future__ import annotations

from vellum.core import ia


def test_sin_credenciales_va_a_anthropic_con_sus_ids():
    assert not ia.via_gateway()
    assert ia.modelo("haiku") == "claude-haiku-5-5" and ia.modelo("sonnet") == "claude-sonnet-5-5"


def test_con_la_clave_de_vercel_va_por_el_gateway(monkeypatch):
    monkeypatch.setenv("VERCEL_AI_GATEWAY", "vck_prueba")
    assert ia.via_gateway() and ia.proveedor() == "AI Gateway de Vercel"
    assert ia.modelo("haiku") == "anthropic/claude-haiku-5.5"
    assert ia.modelo("claude-sonnet-5-5") == "anthropic/claude-sonnet-5.5"      # un ID directo se traduce
    c = ia.cliente()
    assert str(c.base_url).rstrip("/") == ia.GATEWAY_URL and c.api_key == "vck_prueba"
    assert ia.error_credenciales() is None


def test_anthropic_manda_sobre_el_gateway(monkeypatch):
    monkeypatch.setenv("VERCEL_AI_GATEWAY", "vck_prueba")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-prueba")
    assert not ia.via_gateway() and ia.modelo("anthropic/claude-haiku-5.5") == "claude-haiku-5-5"


def test_solo_haiku(monkeypatch):
    monkeypatch.setenv("VERCEL_AI_GATEWAY", "vck_prueba")
    monkeypatch.setenv("VELLUM_LLM_SONNET", "haiku")
    assert ia.modelo("sonnet") == ia.modelo("haiku") == "anthropic/claude-haiku-5.5"
    from vellum.fase01_ingesta.clasificacion import LlmClassifier
    from vellum.fase01_ingesta.preprocesado.vision import TableVision
    tv = TableVision()
    assert tv.model == tv.fallback == "anthropic/claude-haiku-5.5"
    assert LlmClassifier("sonnet").endpoint == "anthropic/claude-haiku-5.5"
