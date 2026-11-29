"""run_extraction sobre el almacén: lo que lee y lo que escribe (validated_extractions, extracted_fields,
review_questions y el estado de extractions), con el almacén local y con Postgres (claves foráneas incluidas).

Usa el ejemplo ficticio del contrato (contracts/ejemplos/EJ-V-0001_rev1): 57 lecturas de GA, HDM y VESOR con un
conflicto de ángulo en N3 (270° frente a 265°) y una proyección en HOLD. Siempre está, así que estos tests corren sin
datos reales. Sustituyen a los del MemStore de hack-tc03 (tests/test_resolve.py y tests/test_resolve_silver.py).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from vellum.core.contrato.capas import params_index, validate_model
from vellum.fase03_inferencia import cli
from vellum.fase03_inferencia import tablas as T
from vellum.fase03_inferencia.juez import Judge

EJ = Path(__file__).resolve().parents[2] / "contracts" / "ejemplos" / "EJ-V-0001_rev1.lecturas.json"
AS_OF = "2026-11-26T00:00:00Z"
EQ = {"equipment_id": "eq-ej", "tag": "EJ-V-0001", "family": "STATIC", "equipment_class": "VERTICAL_VESSEL",
      "support_type": "SKIRT", "profile_id": "STATIC_VESSEL", "label_version": 1}


def lecturas(rev: int = 1) -> dict:
    rd = json.loads(EJ.read_text(encoding="utf-8"))
    rd["rev"] = rev
    return rd


def alta(db, extraction_id: str, rd: dict, created_at: str = "2026-11-26T10:00:00Z", status: str = "EXTRACTED"):
    """El equipo, sus documentos y la extracción, como los dejarían las fases 01 y 02."""
    with db.transaccion():
        db.guardar("equipment", [EQ], "equipment_id")
        db.guardar("documents", [{"doc_id": d["doc_id"], "tag": rd["tag"], "equipment_id": EQ["equipment_id"],
                                  "doc_type": d["doc_type"]} for d in rd["documents"]], "doc_id")
        db.guardar("extractions", [{"extraction_id": extraction_id, "equipment_id": EQ["equipment_id"],
                                    "tag": rd["tag"], "rev": rd["rev"], "profile_id": "STATIC_VESSEL",
                                    "status": status, "created_at": created_at, "payload": rd}], "extraction_id")


# ------------------------------------------------------------------ escritura
def test_escribe_las_tres_tablas_y_marca_la_extraccion(almacen):
    alta(almacen, "ex-1", lecturas())
    res, v, f = T.run_extraction(almacen, "ex-1", now=AS_OF)
    assert res.errors == [] and validate_model(res.model, lecturas()) == []
    [vx] = almacen.leer("validated_extractions")
    assert vx["validated_extraction_id"] == v["validated_extraction_id"] and vx["status"] == "VALIDATED"
    assert vx["json_sha256"] == res.model_sha256 and vx["payload"] == json.loads(json.dumps(res.model))
    assert vx["n_fields_rules"] > 0 and vx["n_fields_judge"] == 0 and vx["model"] is None
    assert vx["n_fields_changed"] == vx["n_fields_rules"] + vx["n_fields_judge"]
    assert vx["review_status"] == "NEEDS_REVIEW" and vx["n_open_questions"] == len(res.questions) > 0
    assert vx["profile_id"] == "STATIC_VESSEL" and vx["equipment_id"] == EQ["equipment_id"]
    [ef] = almacen.leer("extracted_fields")
    assert ef["json_id"] == vx["validated_extraction_id"] and ef["source_table"] == "VALIDATED"
    assert ef["n_fields"] == len(ef["fields"]) == vx["n_fields"] and ef["json_sha256"] == vx["json_sha256"]
    qs = almacen.leer("review_questions")
    assert len(qs) == len(res.questions) and {q["status"] for q in qs} == {"OPEN"}
    conflicto = next(q for q in qs if q["kind"] == "CONFLICT")
    assert conflicto["field_paths"] == ["NOZZLE:N3.theta"] and len(conflicto["options"]) >= 2
    n3 = next(x for x in ef["fields"] if x["field_path"] == "NOZZLE:N3.theta")
    assert n3["question_id"] == conflicto["question_id"], "el campo apunta a la pregunta que lo decide"
    assert any(q["audience"] == "CLIENT" and q["kind"] == "PROVISIONAL" for q in qs), "el HOLD va al cliente"
    assert almacen.leer("extractions", igual={"extraction_id": "ex-1"})[0]["status"] == "INFERRED"


def test_sin_escribir_no_toca_nada(almacen):
    alta(almacen, "ex-1", lecturas())
    res, v, f = T.run_extraction(almacen, "ex-1", write=False, now=AS_OF)
    assert v["validated_extraction_id"] and f["fields"]
    assert almacen.contar("validated_extractions") == 0 and almacen.contar("review_questions") == 0
    assert almacen.leer("extractions")[0]["status"] == "EXTRACTED"


def test_volver_a_resolver_deja_un_solo_definitivo_vigente(almacen):
    alta(almacen, "ex-1", lecturas())
    _, v1, _ = T.run_extraction(almacen, "ex-1", now=AS_OF)
    _, v_igual, _ = T.run_extraction(almacen, "ex-1", now=AS_OF)        # misma entrada y misma fecha: el mismo
    assert v_igual["validated_extraction_id"] == v1["validated_extraction_id"]
    assert [v["status"] for v in almacen.leer("validated_extractions")] == ["VALIDATED"]
    _, v2, _ = T.run_extraction(almacen, "ex-1", now="2026-11-27T00:00:00Z")   # otra fecha (as_of): otro definitivo
    st = {v["validated_extraction_id"]: v["status"] for v in almacen.leer("validated_extractions")}
    assert st == {v1["validated_extraction_id"]: "SUPERSEDED", v2["validated_extraction_id"]: "VALIDATED"}
    abiertas = almacen.leer("review_questions", igual={"status": "OPEN"})
    assert {q["validated_extraction_id"] for q in abiertas} == {v2["validated_extraction_id"]}
    assert T.pendientes(almacen) == [] and [r["extraction_id"] for r in T.pendientes(almacen, reprocess=True)] == ["ex-1"]


def test_extraccion_nueva_deja_atras_la_anterior_y_su_definitivo(almacen):
    alta(almacen, "vieja", lecturas(), created_at="2026-11-26T09:00:00Z")
    T.run_extraction(almacen, "vieja", now=AS_OF)
    alta(almacen, "nueva", lecturas(), created_at="2026-11-26T10:00:00Z")
    with pytest.raises(ValueError, match="no es la extracción vigente"):
        T.run_extraction(almacen, "vieja", now=AS_OF)
    assert [r["extraction_id"] for r in T.pendientes(almacen)] == ["nueva"]
    T.run_extraction(almacen, "nueva", now=AS_OF)
    ex = {r["extraction_id"]: r["status"] for r in almacen.leer("extractions")}
    assert ex == {"vieja": "SUPERSEDED", "nueva": "INFERRED"}
    vx = {v["extraction_id"]: v["status"] for v in almacen.leer("validated_extractions")}
    assert vx == {"vieja": "SUPERSEDED", "nueva": "VALIDATED"}
    with pytest.raises(ValueError, match="SUPERSEDED"):
        T.run_extraction(almacen, "vieja", now=AS_OF)


def test_si_la_fase02_ya_supero_la_extraccion_vieja_su_definitivo_tambien_cae(almacen):
    """La fase 02 deja SUPERSEDED la extracción vieja al guardar la nueva: su JSON definitivo y sus preguntas abiertas
    tienen que caer igual al resolver la nueva (antes se quedaban VALIDATED y OPEN)."""
    alta(almacen, "vieja", lecturas(), created_at="2026-11-26T09:00:00Z")
    T.run_extraction(almacen, "vieja", now=AS_OF)
    assert almacen.leer("review_questions", igual={"status": "OPEN"})
    almacen.actualizar("extractions", [{"extraction_id": "vieja", "status": "SUPERSEDED"}], "extraction_id")
    alta(almacen, "nueva", lecturas(), created_at="2026-11-26T10:00:00Z")
    T.run_extraction(almacen, "nueva", now=AS_OF)
    vx = {v["extraction_id"]: v["status"] for v in almacen.leer("validated_extractions")}
    assert vx == {"vieja": "SUPERSEDED", "nueva": "VALIDATED"}
    viejo = [v["validated_extraction_id"] for v in almacen.leer("validated_extractions", igual={"extraction_id": "vieja"})]
    assert not [q for q in almacen.leer("review_questions", igual={"status": "OPEN"})
                if q["validated_extraction_id"] in viejo]


def test_la_rev2_lee_la_otra_revision_y_el_definitivo_de_la_anterior(almacen):
    alta(almacen, "r1", lecturas(1))
    T.run_extraction(almacen, "r1", now=AS_OF)
    rd2 = lecturas(2)
    rd2["readings"] = [r for r in rd2["readings"] if not (r["entity"] == "NOZZLE" and r["key"] == "N1"
                                                          and r["field"] == "size")]
    alta(almacen, "r2", rd2)
    ex2 = almacen.leer("extractions", igual={"extraction_id": "r2"})[0]
    assert T.other_revision(almacen, ex2, 2)["rev"] == 1
    assert T.previous_model(almacen, EQ["equipment_id"], "EJ-V-0001", 2) is not None
    res, v, _ = T.run_extraction(almacen, "r2", now=AS_OF)
    n1 = params_index(res.model)["NOZZLE:N1.nps"]
    assert n1["v"] == params_index(T.run_extraction(almacen, "r1", write=False, now=AS_OF)[0].model)["NOZZLE:N1.nps"]["v"]
    assert n1["b"] != "READ", "el tamaño de N1 no está en la rev2: sale de la rev1 (herencia), no de una lectura"
    assert {r["rev"] for r in almacen.leer("validated_extractions")} == {1, 2}


def test_proyecto_activa_sus_reglas_aprobadas(almacen, monkeypatch):
    alta(almacen, "ex-1", lecturas())
    vistas = {}
    original = T.resolve

    def espia(*a, **k):
        vistas["rules"], vistas["project_id"] = k["project_rules"], k["project_id"]
        return original(*a, **k)

    monkeypatch.setattr(T, "resolve", espia)
    T.run_extraction(almacen, "ex-1", write=False, now=AS_OF)
    assert vistas == {"rules": None, "project_id": None}
    T.run_extraction(almacen, "ex-1", write=False, now=AS_OF, project_id="P-1")
    assert vistas["rules"] == [] and vistas["project_id"] == "P-1"


# ------------------------------------------------------------------ juez (cliente falso: nunca llama a un modelo)
class _Cliente:
    def __init__(self, fn):
        self.fn, self.calls, self.messages = fn, 0, self

    def create(self, **kw):
        self.calls += 1
        casos = json.loads(kw["messages"][0]["content"].split("<datos_del_plano>\n", 1)[1]
                           .split("\n</datos_del_plano>", 1)[0])
        return SimpleNamespace(stop_reason="tool_use",
                               content=[SimpleNamespace(type="tool_use", input={"verdicts": self.fn(casos)})])


def test_el_juez_elige_otro_valor_leido_y_queda_en_las_tablas(almacen, tmp_path):
    alta(almacen, "ex-1", lecturas())
    base = T.run_extraction(almacen, "ex-1", write=False, now=AS_OF)[0]
    antes = params_index(base.model)["NOZZLE:N3.theta"]
    assert antes.get("alt"), "N3 tiene dos ángulos leídos: es un conflicto"

    def veredictos(casos):
        return [{"case_id": c["case_id"], "verdict": "DISAGREE" if c["target"] == "NOZZLE:N3.theta" else "AGREE",
                 "pick_index": 1 if c["target"] == "NOZZLE:N3.theta" else -1, "reason": "el VESOR manda",
                 "citation": ""} for c in casos]

    cliente = _Cliente(veredictos)
    juez = Judge(client=cliente, cache_dir=tmp_path, model_key="opus")
    res, v, f = T.run_extraction(almacen, "ex-1", judge=juez, now=AS_OF)
    p = params_index(res.model)["NOZZLE:N3.theta"]
    assert p["v"] == antes["alt"][0]["v"] and p["rule"] == "JUDGE.PICK_CANDIDATE@1"
    vx = almacen.leer("validated_extractions", igual={"validated_extraction_id": v["validated_extraction_id"]})[0]
    assert vx["n_fields_judge"] >= 1 and vx["model"] == juez.model_id
    campo = next(x for x in almacen.leer("extracted_fields")[0]["fields"] if x["field_path"] == "NOZZLE:N3.theta")
    assert campo["value_origin"] == "JUDGE" and campo["judge_verdict"] == "DISAGREE"
    # la segunda vez sale de la caché: no se vuelve a llamar al modelo
    T.run_extraction(almacen, "ex-1", judge=juez, write=False, now=AS_OF)
    assert cliente.calls == 1


# ------------------------------------------------------------------ CLI
def test_cli(almacen, capsys):
    alta(almacen, "ex-1", lecturas())
    assert cli.main(["run", "--dry-run"], db=almacen) == 0
    assert almacen.contar("validated_extractions") == 0
    assert cli.main(["run"], db=almacen) == 0
    out = capsys.readouterr().out
    assert "EJ-V-0001  rev1 → OK" in out and "1 bien, 0 con fallo" in out
    assert cli.main(["run"], db=almacen) == 0
    assert "Nada que resolver" in capsys.readouterr().out
    assert cli.main(["status"], db=almacen) == 0
    assert "NEEDS_REVIEW" in capsys.readouterr().out
    assert cli.main(["show", "--tag", "EJ-V-0001"], db=almacen) == 0
    assert "NOZZLE:N3" in capsys.readouterr().out
    assert cli.main(["show", "--tag", "EJ-V-0001", "--json"], db=almacen) == 0
    assert json.loads(capsys.readouterr().out)["equipment"]["tag"] == "EJ-V-0001"
    assert cli.main(["preguntas"], db=almacen) == 0
    assert "CONFLICT" in capsys.readouterr().out


def test_cli_juez_sin_credenciales_no_resuelve(almacen, capsys, monkeypatch):
    pytest.importorskip("anthropic")
    alta(almacen, "ex-1", lecturas())
    monkeypatch.setattr("vellum.core.ia.error_credenciales", lambda: "sin clave")
    assert cli.main(["run", "--juez"], db=almacen) == 2
    assert almacen.contar("validated_extractions") == 0


def test_lecturas_del_ejemplo_no_se_tocan(almacen):
    rd = lecturas()
    alta(almacen, "ex-1", copy.deepcopy(rd))
    T.run_extraction(almacen, "ex-1", now=AS_OF)
    assert almacen.leer("extractions")[0]["payload"] == rd, "el JSON crudo es inmutable"
