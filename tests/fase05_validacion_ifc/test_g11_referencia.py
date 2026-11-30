"""G11 · Referencias sin recipiente (estructura), ilegibles boquilla a boquilla, perdidas, la comparación real, los
fondos del comparador, el agrupado de piezas y la búsqueda del IFC de referencia en ``documents``.

Viene de hack-tc03: ``tests/test_g11_referencia_estructura.py``, ``tests/test_mesh_compare_cluster.py`` y
``test_referencia_registrada_perdida…`` de ``tests/test_ifc_publication.py``.
"""
from __future__ import annotations

import time
from collections import Counter
from types import SimpleNamespace

import ifcopenshell
import ifcopenshell.guid
import numpy as np
import pytest
import trimesh

from vellum.core.almacen import AlmacenLocal
from vellum.core.contrato import muestras as samples
from vellum.fase04_motor_ifc.ifc import write_ifc
from vellum.fase05_validacion_ifc.g11_referencia import evaluacion
from vellum.fase05_validacion_ifc.g11_referencia import (EMPTY, EQUIPMENT, STRUCTURE_ONLY, Part, Recovered,
                                                         buscar_referencia, classify_reference, evaluate_reference,
                                                         without_structure)
from vellum.fase05_validacion_ifc.g11_referencia.recuperar import _cluster, _head_depths
from vellum.fase05_validacion_ifc.g11_referencia.tipo import _kind
from vellum.fase05_validacion_ifc.lectura import ElementMesh, iter_meshes

TS = "2026-11-25T00:00:00"


def _ifc(path, classes: dict[str, int], schema: str = "IFC2X3"):
    f = ifcopenshell.file(schema=schema)
    ctx = f.createIfcGeometricRepresentationContext(None, "Model", 3, 1e-5,
                                                    f.createIfcAxis2Placement3D(f.createIfcCartesianPoint((0.0, 0.0, 0.0))))
    for cls, n in classes.items():
        for _ in range(n):
            rep = f.createIfcProductDefinitionShape(None, None, [f.createIfcShapeRepresentation(ctx, "Body", "Brep", [])])
            f.create_entity(cls, GlobalId=ifcopenshell.guid.new(), Representation=rep)
    f.write(str(path))
    return path


def test_referencia_tekla_solo_estructura(tmp_path):
    p = _ifc(tmp_path / "tekla.ifc", {"IfcBeam": 5, "IfcPlate": 4, "IfcMechanicalFastener": 3, "IfcColumn": 2,
                                      "IfcMember": 1, "IfcGrid": 1})
    k = classify_reference(p)
    assert k.kind == STRUCTURE_ONLY and k.structural == 15


def test_g11_estructura_es_incompatible_y_no_bloquea(tmp_path):
    p = _ifc(tmp_path / "tekla.ifc", {"IfcBeam": 2, "IfcPlate": 2, "IfcColumn": 1})
    row, gate, reason = evaluate_reference([], "a", p, "01")
    assert (row["status"], gate, reason) == ("REFERENCE_INCOMPATIBLE", "PASS", "REFERENCE_STRUCTURE_ONLY")
    assert row["metrics"] == {"structural_elements": 5.0}
    assert "IfcBeam 2" in row["notes"]


def _g11_con(monkeypatch, tmp_path, ref_nozzles: int, ours_nozzles: int, score: float):
    """evaluate_reference con el lector y el comparador simulados (los IFC del reto no van a git)."""
    p = _ifc(tmp_path / "ref.ifc", {"IfcBuildingElementProxy": 3})
    box = trimesh.creation.box((1, 1, 1))
    monkeypatch.setattr(evaluacion, "iter_meshes",
                        lambda _p: [ElementMesh("1", "IfcBuildingElementProxy", None, None, None, box)])
    noz = SimpleNamespace()
    monkeypatch.setattr(evaluacion, "recover",
                        lambda _m: SimpleNamespace(shell_diameter=4200.0, nozzles=[noz] * ref_nozzles))
    comp = SimpleNamespace(score=score, chamfer_mean_mm=None, hausdorff95_mm=None, iou=0.69, params=[],
                           nozzle_matches=[], nozzle_recall=0.01, diagnosis=["giro 90°"],
                           ours=SimpleNamespace(nozzles=[noz] * ours_nozzles))
    monkeypatch.setattr(evaluacion, "compare_meshes", lambda *a, **k: comp)
    return evaluate_reference([], "art", p, "01")


def test_g11_referencia_ilegible_no_bloquea_pero_guarda_las_cifras(monkeypatch, tmp_path):
    # KX-C-0003: el comparador lee 245 «boquillas» en su IFC de referencia y la nota (52) no mide el modelo
    row, gate, reason = _g11_con(monkeypatch, tmp_path, ref_nozzles=245, ours_nozzles=14, score=52.2)
    assert (row["status"], gate, reason) == ("REFERENCE_INCOMPATIBLE", "PASS", "REFERENCE_NOZZLES_UNREADABLE")
    assert row["metrics"]["score"] == 52.2 and row["metrics"]["iou"] == 0.69
    assert row["metrics"]["ref_nozzles_read"] == 245.0
    assert "245 boquillas" in row["notes"] and "giro 90°" in row["notes"]


def test_g11_referencia_legible_con_nota_baja_sigue_fallando(monkeypatch, tmp_path):
    row, gate, reason = _g11_con(monkeypatch, tmp_path, ref_nozzles=12, ours_nozzles=14, score=52.2)
    assert (row["status"], gate, reason) == ("FAIL", "FAIL", "REFERENCE_MISMATCH")
    # un modelo con muchas boquillas no convierte en «ilegible» una referencia que lee lo mismo
    row, gate, reason = _g11_con(monkeypatch, tmp_path, ref_nozzles=100, ours_nozzles=40, score=52.2)
    assert (gate, reason) == ("FAIL", "REFERENCE_MISMATCH")
    row, gate, _ = _g11_con(monkeypatch, tmp_path, ref_nozzles=245, ours_nozzles=14, score=75.0)
    assert (row["status"], gate) == ("PASS", "PASS")   # si aprueba, aprueba: la regla solo evita el falso suspenso


def test_referencia_registrada_perdida_no_equivale_a_equipo_sin_referencia(tmp_path):
    row, gate, reason = evaluate_reference([], "a", tmp_path / "perdido.ifc", "01")
    assert (row["status"], gate, reason) == ("REFERENCE_UNREADABLE", "REVIEW_REQUIRED", "REFERENCE_NOT_FOUND")
    row, gate, reason = evaluate_reference([], "a", None, "01")
    assert (row["status"], gate, reason) == ("SKIPPED_REFERENCE_UNAVAILABLE", "SKIPPED_REFERENCE_UNAVAILABLE",
                                             "NO_REFERENCE_IFC")


def test_comparacion_real_con_su_propio_ifc_y_con_otro(tmp_path):
    ours = tmp_path / "v101.ifc"
    write_ifc(samples.vertical_vessel(), ours, timestamp=TS)
    otro = tmp_path / "c301.ifc"
    write_ifc(samples.ALL["C-301"](), otro, timestamp=TS)
    meshes = iter_meshes(ours)
    row, gate, reason = evaluate_reference(meshes, "a", ours, "01")
    assert (row["status"], gate, reason) == ("PASS", "PASS", "REFERENCE_MATCH")
    assert row["metrics"]["score"] >= 99.0 and row["metrics"]["nozzle_recall"] == 1.0
    row, gate, reason = evaluate_reference(meshes, "a", otro, "01")
    assert (gate, reason) == ("FAIL", "REFERENCE_MISMATCH")


def test_referencia_con_recipiente_o_vacia():
    assert _kind(Counter({"IfcBuildingElementProxy": 1909})) == EQUIPMENT
    assert _kind(Counter({"IfcBeam": 10, "IfcPipeFitting": 1})) == EQUIPMENT
    assert _kind(Counter({"IfcPipeFitting": 10, "IfcDiscreteAccessory": 2})) == EQUIPMENT
    assert _kind(Counter({"IfcGrid": 3})) == EMPTY
    assert _kind(Counter()) == EMPTY


def test_referencia_mixta_quita_la_estructura():
    box = trimesh.creation.box((1, 1, 1))
    ms = [ElementMesh(str(i), c, None, None, None, box) for i, c in
          enumerate(["IfcBuildingElementProxy", "IfcBeam", "IfcPlate", "IfcPipeFitting", "IfcGrid",
                     "IfcDiscreteAccessory"])]
    assert [m.ifc_class for m in without_structure(ms)] == ["IfcBuildingElementProxy", "IfcPipeFitting",
                                                            "IfcDiscreteAccessory"]


def _part(s_min: float, s_max: float) -> Part:
    return Part(trimesh.creation.box((1, 1, 1)), "g", s_min=s_min, s_max=s_max)


def _rec(s_btl: float, s_ttl: float, d: float) -> Recovered:
    return Recovered(axis="z", axis_point=[0, 0, 0], shell_diameter=d, s_btl=s_btl, s_ttl=s_ttl)


def test_fondos_en_los_extremos():
    rec = _rec(0.0, 10000.0, 2000.0)
    _head_depths(rec, [_part(-500.0, 0.0), _part(10000.0, 10500.0)], 1000.0)
    assert (rec.head_depth_bottom, rec.head_depth_top) == (500.0, 500.0)
    assert not rec.warnings


def test_platos_interiores_no_son_fondos():
    # Columna con bandejas planas dentro de la envolvente y sin fondos reconocidos (caso KX-C-0003).
    rec = _rec(80.0, 32945.0, 4200.0)
    _head_depths(rec, [_part(5065.0, 5075.0), _part(5925.0, 5935.0)], 2100.0)
    assert rec.head_depth_bottom is None and rec.head_depth_top is None
    assert len(rec.warnings) == 2


def test_fondo_imposible_no_se_mide():
    # Una placa de base 8 m por debajo de la TL no es un fondo de 8 m; el fondo real sí cuenta.
    rec = _rec(0.0, 10000.0, 2000.0)
    _head_depths(rec, [_part(-8000.0, -7990.0), _part(-500.0, 0.0)], 1000.0)
    assert rec.head_depth_bottom == 500.0
    rec = _rec(0.0, 10000.0, 2000.0)
    _head_depths(rec, [_part(-8000.0, -7990.0)], 1000.0)
    assert rec.head_depth_bottom is None


# ------------------------------------------------------------------ _cluster

def _cluster_doble_bucle(parts, gap=5.0):
    """El ``_cluster`` de antes (O(n²) en Python), como referencia de lo que tiene que salir."""
    n = len(parts)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    b = np.array([p.mesh.bounds for p in parts]) if parts else np.zeros((0, 2, 3))
    for i in range(n):
        for j in range(i + 1, n):
            if np.all(b[i, 0] - gap <= b[j, 1]) and np.all(b[j, 0] - gap <= b[i, 1]):
                parent[find(i)] = find(j)
    groups = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(parts[i])
    return list(groups.values())


def _piezas(n, seed, lado=6000.0, tam=(20.0, 400.0)):
    """Cajas aleatorias: solo ``mesh.bounds`` importa a ``_cluster``."""
    rng = np.random.default_rng(seed)
    lo = rng.uniform(0, lado, (n, 3))
    hi = lo + rng.uniform(*tam, (n, 3))
    return [SimpleNamespace(mesh=SimpleNamespace(bounds=np.stack([lo[k], hi[k]])), k=k) for k in range(n)]


def _ids(groups):
    return [[p.k for p in g] for g in groups]


@pytest.mark.parametrize("n,seed", [(0, 0), (1, 0), (2, 1), (60, 2), (400, 3), (900, 4)])
def test_mismos_grupos_que_el_doble_bucle(n, seed):
    parts = _piezas(n, seed)
    assert _ids(_cluster(parts)) == _ids(_cluster_doble_bucle(parts))


def test_holgura_en_el_borde():
    """Separadas justo ``gap`` se unen; un poco más, no (misma desigualdad no estricta que antes)."""
    caja = lambda x0, k: SimpleNamespace(mesh=SimpleNamespace(bounds=np.array([[x0, 0, 0], [x0 + 10, 10, 10]])), k=k)  # noqa: E731
    juntas = [caja(0, 0), caja(15, 1)]  # hueco de 5 = gap
    separadas = [caja(0, 0), caja(15.01, 1)]
    assert _ids(_cluster(juntas)) == _ids(_cluster_doble_bucle(juntas)) == [[0, 1]]
    assert _ids(_cluster(separadas)) == _ids(_cluster_doble_bucle(separadas)) == [[0], [1]]


def test_miles_de_piezas_en_segundos():
    """KW-C-0001 mete 10 047 piezas: el doble bucle tardaba ~2,7 min por llamada."""
    parts = _piezas(8000, 7, lado=60000.0, tam=(5.0, 300.0))
    t = time.perf_counter()
    groups = _cluster(parts)
    assert time.perf_counter() - t < 10.0
    assert sum(len(g) for g in groups) == len(parts)


# ------------------------------------------------------------------ referencia en documents

def test_busca_la_referencia_vigente_del_equipo(tmp_path):
    db = AlmacenLocal(tmp_path / "almacen")
    assert buscar_referencia(db, equipment_id="EQ-1", tag="V-101") is None
    origen = tmp_path / "ref.ifc"
    write_ifc(samples.vertical_vessel(), origen, timestamp=TS)
    db.subir("documents", "EQ-1/ref_rev2.ifc", origen)
    db.guardar("documents", [
        {"doc_id": "d-old", "equipment_id": "EQ-1", "tag": "V-101", "doc_type": "REFERENCE_MODEL", "rev": 1,
         "is_latest": False, "storage_path": "EQ-1/ref_rev1.ifc"},
        {"doc_id": "d-new", "equipment_id": "EQ-1", "tag": "V-101", "doc_type": "REFERENCE_MODEL", "rev": 2,
         "is_latest": True, "storage_path": "EQ-1/ref_rev2.ifc"},
        {"doc_id": "d-ga", "equipment_id": "EQ-1", "tag": "V-101", "doc_type": "GA", "rev": 3, "is_latest": True,
         "storage_path": "EQ-1/ga.pdf"},
    ], "doc_id")
    local, clave = buscar_referencia(db, equipment_id="EQ-1")
    assert clave == "EQ-1/ref_rev2.ifc" and local.endswith("ref_rev2.ifc")
    assert buscar_referencia(db, tag="V-101")[1] == clave
    db.guardar("documents", [{"doc_id": "d-sin", "equipment_id": "EQ-2", "doc_type": "REFERENCE_MODEL",
                              "is_latest": True}], "doc_id")
    with pytest.raises(ValueError, match="storage_path"):
        buscar_referencia(db, equipment_id="EQ-2")
