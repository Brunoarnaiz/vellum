"""Soldaduras: distancia mínima entre boquillas y costuras (regla del proyecto)."""
from __future__ import annotations

from vellum.core.contrato import fisica as PH
from vellum.core.contrato.esquema import NozzleLocation, mm
from vellum.core.normas import tuberia as PIPE
from vellum.fase03_inferencia.reglas.base import Check, Grade, RuleSpec, Scope
from vellum.fase03_inferencia.reglas.registro import rule
from vellum.fase03_inferencia.reglas.catalogo._util import fmt, nozzle_nps, shell_thickness


def _seams(m) -> list[tuple[float, str]]:
    """Costuras circunferenciales (z desde la TL inferior): tangentes y cambios de tramo."""
    tl = mm(m.shell.tangent_length)
    out = []
    if tl is not None:
        out += [(0.0, "TL inferior"), (tl, "TL superior")]
    z = 0.0
    for i, s in enumerate(m.shell.sections[:-1]):
        ln = mm(s.length)
        if ln is None:
            break
        z += ln
        out.append((z, f"unión tramo {i + 1}-{i + 2}"))
    return out


@rule(RuleSpec("WELD.NOZZLE_SEAM_DISTANCE@1", "Distancia mínima de boquilla a costura", Grade.B, Scope.PROJECT,
               ("nozzles[*].elevation",), source="parámetros weld_min_distance_mm y weld_min_distance_t_factor",
               kind="check"))
def nozzle_seam(ctx):
    mn, scope, src = ctx.param_scope("weld_min_distance_mm")
    k, _, _ = ctx.param_scope("weld_min_distance_t_factor")
    if mn is None and k is None:
        return
    m = ctx.model
    t = shell_thickness(m) or 0.0
    need = max(float(mn or 0), float(k or 0) * t)
    seams = _seams(m)
    if not seams:
        return
    for n in m.nozzles:
        if (n.location.value or NozzleLocation.SHELL) != NozzleLocation.SHELL:
            continue
        z = PH.nozzle_absolute_elevation(m, n)
        nps = nozzle_nps(n)
        if z is None or nps is None or not PIPE.is_standard_nps(nps):
            continue
        r = PIPE.pipe_od(nps) / 2
        zs, name = min(seams, key=lambda s: abs(s[0] - z))
        gap = abs(z - zs) - r
        yield Check("WELD.NOZZLE_SEAM_DISTANCE@1", [f"nozzles[{n.key}].elevation", "shell.tangent_length"],
                    gap >= need, f"{n.key}: borde del cuello a {fmt(gap, 0)} mm de la {name}; mínimo "
                                 f"{fmt(need, 0)} mm (máx. de {fmt(float(mn or 0), 0)} mm y {fmt(float(k or 0), 0)}·t)",
                    scope=scope, source=src, actual=gap, expected=need,
                    hypothesis=None if gap >= need else "Mover la boquilla o la costura, o confirmar con el fabricante")
