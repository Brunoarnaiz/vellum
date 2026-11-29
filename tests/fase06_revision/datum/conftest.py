"""Fixtures de Datum: el plano sintético con todos los conceptos del JSON definitivo.

No son datos reales: los valores son inventados y solo sirven para comprobar que cada pregunta llega al campo correcto
(o se abstiene). Las claves imitan las de extracted_fields (N3, TOP_HEAD, SKIRT, DESIGN, WEIGHT, WORLD). Viene de
``rag/tests/plano_sintetico.py`` de hack-tc03.
"""

from __future__ import annotations

import copy
from types import SimpleNamespace as NS

import anthropic.types as T
import pytest

from vellum.fase06_revision.datum.consulta import DatosMemoria, Version
from vellum.fase06_revision.datum.consulta.conceptos import CONCEPTOS

TAGS = ["47T05", "30V07", "31V07", "KX-C-0001", "KX-C-0003", "KX-C-0008", "KX-V-0016", "KP-T-710", "KU-V-110",
        "KW-C-0001"]
CLAVES = {"NOZZLE": ["N1", "N2", "N3", "N3A", "N5", "M1"], "HEAD": ["TOP_HEAD", "BOTTOM_HEAD"], "SHELL": ["1"],
          "SUPPORT": ["SKIRT"], "DESIGN_DATA": ["DESIGN"], "WEIGHT": ["WEIGHT"], "FRAME": ["WORLD"]}
SERVICIOS = {"N1": "FEED INLET", "N2": "OVERHEAD VAPOR OUTLET", "N3": "REFLUX INLET", "N3A": "VENT", "N5": "DRAIN",
             "M1": "MANHOLE W/BLIND FLANGE & DAVIT"}
TEXTO = {"kind", "type", "code", "facing", "flange_type", "rating_system", "service", "role", "section"}


def campos(rev: int, vocabulario: str = "json") -> list[dict]:
    out = []
    for c in CONCEPTOS:
        if c.vocabulario != vocabulario or c.deriva:
            continue
        for i, k in enumerate(CLAVES[c.entidad]):
            txt = c.campo in TEXTO
            if c.campo == "service":
                val = SERVICIOS.get(k, "SVC")
            else:
                val = f"{c.campo.upper()}_{k}" if txt else float(100 * rev + i)
            out.append({
                "field_path": f"{c.entidad}:{k}.{c.campo}", "entity_type": c.entidad, "entity_key": k,
                "field_name": c.campo, "value_num": None if txt else val, "value_text": val if txt else None,
                "value_state": "VALUE", "value_origin": "INFERENCE", "unit": None if txt else "mm",
                "raw_text": str(val), "method": "PDF_TEXT", "source_doc_id": "doc-ga",
                "source_page_id": "doc-ga_p001_v1", "source_bbox_pt": {"x0": 1.0, "y0": 2.0, "x1": 3.0, "y1": 4.0},
                "source_ref": f"ref-{c.campo}-{k}", "source_ref_type": "TABLE_CELL" if c.entidad == "NOZZLE" else "SPAN",
                "confidence": 0.9, "validation_status": "OK",
            })
    return out


def plano(tags: list[str] | None = None) -> DatosMemoria:
    vs = [Version(t, r, f"json-{t}-{r}", "MEMORIA", campos(r)) for t in (tags or TAGS) for r in (1, 2)]
    return DatosMemoria(vs, TAGS)


@pytest.fixture
def sintetico():
    """El módulo de arriba como objeto: ``sintetico.plano()``, ``sintetico.campos(2)``, ``sintetico.TAGS``."""
    import sys
    return sys.modules[__name__]


ANA = "00000000-0000-0000-0000-00000000000a"
BEA = "00000000-0000-0000-0000-00000000000b"


@pytest.fixture
def db_plano(tmp_path):
    """Almacén local con el plano sintético en extracted_fields, dos usuarios (ana y bea) y el catálogo publicado."""
    from vellum.core.almacen import AlmacenLocal
    from vellum.fase06_revision.datum import publicar

    db = AlmacenLocal(tmp_path / "almacen")
    db.guardar("equipment", [{"equipment_id": f"e-{t}", "tag": t} for t in TAGS], "equipment_id")
    db.guardar("extracted_fields", [
        {"json_id": f"json-{t}-{r}", "source_table": "VALIDATED", "validated_extraction_id": f"ve-{t}-{r}",
         "equipment_id": f"e-{t}", "tag": t, "rev": r, "created_at": f"2026-11-0{r}T10:00:00+00:00",
         "fields": campos(r)} for t in TAGS for r in (1, 2)], "json_id")
    db.guardar("app_users", [{"user_id": ANA, "email": "ana@x.es", "active": True},
                             {"user_id": BEA, "email": "bea@x.es", "active": False}], "user_id")
    publicar(db)
    return db


# ------------------------------------------------------------------ modelo falso

class _Stream:
    def __init__(self, r):
        self.r = r

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    def __aiter__(self):
        return self._eventos()

    async def _eventos(self):
        for b in self.r["content"]:
            if b["type"] == "thinking":
                yield NS(type="content_block_start", content_block=NS(type="thinking"))
                if b.get("thinking"):
                    yield NS(type="content_block_delta", delta=NS(type="thinking_delta", thinking=b["thinking"]))
            elif b["type"] == "text":
                yield NS(type="content_block_delta", delta=NS(type="text_delta", text=b["text"]))

    async def get_final_message(self):
        return T.Message.model_validate({
            "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-haiku-5-5",
            "content": self.r["content"], "stop_reason": self.r.get("stop", "end_turn"), "stop_sequence": None,
            "usage": {"input_tokens": 1000, "output_tokens": 200}})


class ClienteFalso:
    """Imita ``AsyncAnthropic().messages.stream``: devuelve las respuestas del guion en orden y apunta cada llamada."""

    def __init__(self, *guion):
        self.guion = list(guion)
        self.llamadas: list[dict] = []
        self.messages = self

    def stream(self, **kw):
        self.llamadas.append(copy.deepcopy(kw))
        return _Stream(self.guion.pop(0))


@pytest.fixture
def falso():
    """``falso(respuesta, …)``: un cliente que imita el streaming del SDK con respuestas guionizadas."""
    return ClienteFalso
