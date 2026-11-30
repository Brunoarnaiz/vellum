"""Entre revisiones: herencia de lo que falta y cambios derivados que deberían aparecer.

* **Herencia** (grado D): si la rev2 no da un dato que la rev1 sí daba, se propone el de la rev1 marcado
  como heredado. Lo normal es que no haya cambiado, pero nunca pasa a validado solo.
* **Cambios derivados** (comprobación): si cambia algo que arrastra a otros campos y esos no cambian, se
  señala (`UNEXPECTED_DELTA`). Usa la misma física que el diff (``physics.elevations_follow_support``).
"""
from __future__ import annotations

from vellum.core.contrato import fisica as PH
from vellum.core.contrato import esquema as S
from vellum.core.contrato.esquema import mm
from vellum.fase03_inferencia.reglas.base import Check, Grade, Proposal, Scope

_SKIP_PREFIX = ("revision.", "documents", "extraction.", "tag", "rev", "title", "project")


def carry_forward(prev: S.EquipmentModel, cur: S.EquipmentModel) -> list[Proposal]:
    fp, fc = S.flatten(prev), S.flatten(cur)
    out = []
    for path, f in fp.items():
        if path.startswith(_SKIP_PREFIX) or f.value is None or f.method == S.Method.INFERRED:
            continue
        g = fc.get(path)
        if g is None or g.value is not None:
            continue
        val = f.value.value if hasattr(f.value, "value") else f.value
        out.append(Proposal(path, val, f.unit, Grade.D, "REV.CARRY_FORWARD@1", Scope.EQUIPMENT, [],
                            f"Heredado de la rev {prev.rev}: la rev {cur.rev} no lo da",
                            source=(f.source.doc if f.source else None), confidence=round(0.7 * f.confidence, 3)))
    return out


def _changed(a: float | None, b: float | None, tol: float) -> bool:
    return a is not None and b is not None and abs(a - b) > tol


def expected_deltas(prev: S.EquipmentModel, cur: S.EquipmentModel) -> list[Check]:
    out: list[Check] = []
    # soporte más alto o más bajo con elevaciones medidas desde la base: las boquillas deben moverse igual
    hs_a, hs_b = PH.support_height(prev), PH.support_height(cur)
    if _changed(hs_a, hs_b, 1.0) and PH.elevations_follow_support(cur):
        delta = hs_b - hs_a
        for n in cur.nozzles:
            na = prev.nozzle(n.key)
            if na is None or (n.location.value or S.NozzleLocation.SHELL) != S.NozzleLocation.SHELL:
                continue
            ea, eb = mm(na.elevation), mm(n.elevation)
            if ea is None or eb is None:
                continue
            moved = eb - ea
            out.append(Check("REV.UNEXPECTED_DELTA@1", [f"nozzles[{n.key}].elevation", "support"],
                             abs(moved - delta) <= 5.0,
                             f"{n.key}: el soporte cambia {delta:+.0f} mm y las elevaciones se miden desde la base; "
                             f"la boquilla se mueve {moved:+.0f} mm", scope=Scope.PHYSICS, expected=delta,
                             actual=moved, hypothesis="Elevación no actualizada en la rev nueva"
                             if abs(moved) < 1 else None))
    # espesor de envolvente distinto y mismo peso en vacío
    ta, tb = mm(prev.shell.thickness), mm(cur.shell.thickness)
    wa, wb = prev.weights.empty.si_value, cur.weights.empty.si_value
    if _changed(ta, tb, 0.5) and wa is not None and wb is not None:
        out.append(Check("REV.UNEXPECTED_DELTA@1", ["weights.empty", "shell.thickness"], abs(wb - wa) > 1.0,
                         f"El espesor de envolvente pasa de {ta:.0f} a {tb:.0f} mm y el peso en vacío no cambia",
                         scope=Scope.PHYSICS, hypothesis="Peso no recalculado en la rev nueva"))
    # dimensiones que cambian el volumen y misma capacidad / mismo peso de prueba
    geo_changed = _changed(mm(prev.shell.inside_diameter), mm(cur.shell.inside_diameter), 1.0) or \
        _changed(mm(prev.shell.tangent_length), mm(cur.shell.tangent_length), 1.0)
    if geo_changed:
        for path, a, b in (("design.capacity", prev.design.capacity.si_value, cur.design.capacity.si_value),
                           ("weights.test", prev.weights.test.si_value, cur.weights.test.si_value)):
            if a is not None and b is not None:
                out.append(Check("REV.UNEXPECTED_DELTA@1", [path, "shell.inside_diameter", "shell.tangent_length"],
                                 abs(b - a) > 1e-6 * max(1.0, abs(a)),
                                 f"Cambian diámetro o TL-TL y {path} no cambia", scope=Scope.PHYSICS,
                                 hypothesis=f"{path} no recalculado en la rev nueva"))
    return out
