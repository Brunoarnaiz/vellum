"""EquipmentModel completado por la capa de inferencia → capa B (``ga2model.model/1.0``).

Cada número sale con su base (json_canonico.md §4.2):

* lo leído → ``READ`` (o ``RECONCILED`` si hubo lecturas distintas, con ``alt``);
* lo que rellenó una regla de la capa → ``DERIVED`` (grado A), ``STANDARD`` (grado B de norma pública) o
  ``INFERRED`` (grado C o D; las reglas de proyecto y de equipo de grado B pasan a C porque el contrato reserva
  B para la norma);
* medidas de norma que el motor necesita (DN, cuello, brida) → ``STANDARD`` con su tabla;
* lo que nadie sabe → ``DEFAULT`` con aviso ``DEFAULT_USED``.
"""
from __future__ import annotations

import math
import re
from typing import Any

from vellum.core.contrato import esquema as S
from vellum.core.contrato.capas import ORDER, natkey
from vellum.core.normas.fondos import standard_depth
from vellum.core.contrato.esquema import mm
from vellum.core.normas import bridas as FL
from vellum.core.normas import tuberia as PIPE
from vellum.fase03_inferencia.resolutor.a_to_em import Prov

HEAD_KIND = {S.HeadType.ELLIPSOIDAL_2_1: "ELLIPSOIDAL", S.HeadType.HEMISPHERICAL: "HEMISPHERICAL",
             S.HeadType.TORISPHERICAL_ASME: "TORISPHERICAL", S.HeadType.TORISPHERICAL_80_10: "TORISPHERICAL",
             S.HeadType.KLOPPER: "TORISPHERICAL", S.HeadType.KORBBOGEN: "TORISPHERICAL",
             S.HeadType.CONICAL: "CONICAL", S.HeadType.CONE_ROOF: "CONICAL", S.HeadType.FLAT: "FLAT",
             S.HeadType.DOME_ROOF: "SPHERICAL_CAP"}
# radios de corona y nudillo (fracciones de D): ASME F&D, 80/10, DIN 28011, DIN 28013
TORI = {S.HeadType.TORISPHERICAL_ASME: (1.0, 0.06, "STD.ASME_FD_HEAD@2021"),
        S.HeadType.TORISPHERICAL_80_10: (0.8, 0.10, "STD.TORI_80_10_HEAD@1"),
        S.HeadType.KLOPPER: (1.0, 0.10, "STD.DIN_28011@2012"), S.HeadType.KORBBOGEN: (0.8, 0.154, "STD.DIN_28013@2012")}


# reglas que son una cuenta sobre lecturas (no un cambio de datum o de unidad): el valor sale DERIVED, no READ
COMPUTED_PREFIXES = ("GEO.", "SUPPORT.", "SUP.", "NOZ.")


def _r(v: Any) -> Any:
    if isinstance(v, float):
        return round(v, 1) if abs(v) >= 1 else round(v, 4)
    return v


class _B:
    def __init__(self, em: S.EquipmentModel, prov: dict[str, Prov], extras: dict, readings: dict,
                 project_defaults: dict | None = None):
        self.project = project_defaults or {}
        self.em = em
        self.prov = prov
        self.extras = extras
        self.rd = {r["rid"]: r for r in readings["readings"]}
        self.issues: list[dict] = []
        self.flat = S.flatten(em)
        self.evidence: dict[str, dict] = {}

    # ------------------------------------------------------------------------- envoltorios
    def _issue(self, code: str, sev: str, cid: str | None, param: str | None, msg: str, src: list[str] | None = None):
        i = {"code": code, "severity": sev, "component": cid, "param": param, "message": msg}
        if src:
            i["src"] = sorted(set(src))
        self.issues.append(i)

    def _rids(self, paths: list[str]) -> list[str]:
        out: list[str] = []
        for p in paths:
            pv = self.prov.get(p)
            if pv:
                out += pv.rids
            elif p in self.rd:  # la entrada ya es una lectura (propuestas de vellum.fase03_inferencia.resolutor.huecos)
                out.append(p)
        return sorted(set(out))

    def _piece_rids(self, cid: str) -> list[str]:
        """Una lectura de esta revisión que prueba que la pieza existe (la boquilla por su marca; si no, el tag)."""
        typ, _, key = cid.partition(":")
        if typ == "NOZZLE":
            k = re.sub(r"(?<=[A-Z])0+(?=\d)", "", key.upper())
            for r in self.rd.values():
                if r["entity"] == "NOZZLE" and re.sub(r"(?<=[A-Z])0+(?=\d)", "", str(r["key"]).upper().replace(" ", "")) == k:
                    return [r["rid"]]
        return [r["rid"] for r in self.rd.values() if r["entity"] == "EQUIPMENT"][:1]

    def _alert(self, rids: list[str]) -> bool:
        return any(self.rd.get(r, {}).get("data_alert") for r in rids)

    def read(self, pv: Prov, v: Any, cid: str, param: str, rule: str | None = None) -> dict:
        p: dict[str, Any] = {"v": _r(v), "b": "READ", "src": sorted(set(pv.rids)), "conf": round(float(pv.conf), 3)}
        if pv.grade:  # cálculo con incertidumbre sobre lecturas (orientación por la planta…)
            p["b"] = {"A": "DERIVED", "B": "STANDARD"}.get(pv.grade, "INFERRED")
            p["grade"], p["rule"] = pv.grade, pv.rule
            if pv.spread is not None and isinstance(v, (int, float)):
                p["p05"], p["p95"] = _r(v - pv.spread), _r(v + pv.spread)
            if pv.grade in ("C", "D"):
                self._issue("INFERRED", "MINOR" if pv.grade == "C" else "MAJOR", cid, param,
                            pv.note or f"{cid}.{param} = {p['v']} estimado (grado {pv.grade})", p["src"])
            if pv.data_alert or self._alert(p["src"]):
                p["data_alert"] = True
            return p
        r = rule or pv.rule
        if pv.alts:
            p["b"] = "RECONCILED"
            p["alt"] = [{"v": _r(a["v"]), "src": sorted(set(a["src"])), "conf": round(float(a["conf"]), 3)}
                        for a in pv.alts]
            r = r or "RECONCILE.PRECEDENCE@1"
            self._issue("CONFLICT", "MAJOR" if isinstance(p["v"], (int, float)) else "MINOR", cid, param,
                        f"{cid}.{param}: lecturas distintas; gana {p['v']} por precedencia de fuente"
                        f" ({', '.join(str(a['v']) for a in p['alt'])} quedan como alternativas)",
                        p["src"] + [s for a in p["alt"] for s in a["src"]])
        if r:
            p["rule"] = r
            if p["b"] == "READ" and r.startswith(COMPUTED_PREFIXES):  # cuenta sobre lecturas (OD = ID + 2t…)
                p["b"], p["grade"] = "DERIVED", "A"
        if pv.data_alert or self._alert(p["src"]):
            p["data_alert"] = True
        if pv.drawing_state:  # cifra provisional del plano (HOLD/TBD): se dibuja, pero queda marcada
            p["drawing_state"] = pv.drawing_state
            p["conf"] = min(p["conf"], 0.6)
            self._issue(pv.drawing_state, "MAJOR", cid, param,
                        f"{cid}.{param} = {p['v']} está en {pv.drawing_state} en el plano: valor provisional",
                        p["src"])
        return p

    def default(self, v: Any, cid: str, param: str, rule: str, msg: str, sev: str = "MINOR",
                pv: Prov | None = None) -> dict:
        if rule in self.project and (pv is None or not pv.drawing_state):
            # regla de proyecto aprobada (con sus guardarraíles): sustituye al valor de referencia, nunca a lo leído
            from vellum.fase03_inferencia.resolutor.reglas_proyecto import src_id
            val, key = self.project[rule]
            rid = key.split("|", 1)[0]
            p = {"v": _r(val), "b": "INFERRED", "src": [src_id(key)], "rule": rid, "conf": 0.7, "grade": "C"}
            self._issue("INFERRED", "MINOR", cid, param, f"{cid}.{param} = {p['v']} por la regla del proyecto "
                        f"{rid} (no está en el plano)")
            return p
        p: dict[str, Any] = {"v": _r(v), "b": "DEFAULT", "rule": rule, "conf": 0}
        if pv is not None and pv.drawing_state:
            p["drawing_state"] = pv.drawing_state
            self._issue(pv.drawing_state, "MAJOR", cid, param,
                        f"{cid}.{param} está en {pv.drawing_state} en el plano: se dibuja con un valor de referencia",
                        pv.rids)
        else:
            self._issue("DEFAULT_USED", sev, cid, param, msg)
        return p

    def derived(self, v: Any, cid: str, rule: str, src: list[str], grade: str = "A", conf: float = 1.0) -> dict:
        b = {"A": "DERIVED", "B": "STANDARD"}.get(grade, "INFERRED")
        p = {"v": _r(v), "b": b, "src": sorted(set(src)), "rule": rule, "conf": round(conf, 3), "grade": grade}
        if self._alert(p["src"]):
            p["data_alert"] = True
        return p

    def from_traced(self, path: str, cid: str, param: str, *, value: Any = None, fallback_src: list[str] | None = None,
                    default: Any = None, default_rule: str | None = None, default_msg: str | None = None,
                    default_sev: str = "MINOR", si_scale: float = 1000.0) -> dict | None:
        """Parámetro desde un campo del EquipmentModel. ``si_scale`` pasa p05/p95 de SI a la unidad del parámetro."""
        t = self.flat.get(path)
        v = value
        if v is None and t is not None and t.value is not None:
            v = mm(t) if isinstance(t, S.Length) else (t.value.value if hasattr(t.value, "value") else t.value)
        pv = self.prov.get(path)
        if t is not None and t.inference is not None and v is not None:
            inf = t.inference
            grade = inf.grade
            if grade == "B" and inf.scope != "public":
                grade = "C"  # regla de proyecto o de equipo: el contrato reserva B para la norma
            src = self._rids([i for i in inf.inputs]) or list(fallback_src or [])
            if not src:
                src = list(fallback_src or [])
            if not src and inf.rule_id.startswith("REV."):
                src = self._piece_rids(cid)  # heredado de la otra revisión: se cita la pieza en esta
            p = self.derived(v, cid, inf.rule_id, src, grade, t.confidence) if src else None
            if p is None:  # sin entradas citables: valor por defecto honesto
                return self.default(v, cid, param, inf.rule_id, f"{cid}.{param} = {v} sin entradas citables")
            if inf.p05 is not None and inf.p95 is not None and isinstance(v, (int, float)):
                sc = 1.0 if isinstance(t, S.Angle) else si_scale  # los ángulos no pasan por SI: ya van en grados
                p["p05"], p["p95"] = _r(inf.p05 * sc), _r(inf.p95 * sc)
            if inf.alternatives:
                p["alternatives"] = {str(k): float(x) for k, x in inf.alternatives.items()}
            if inf.rule_id.startswith("SILVER.") and path in self.evidence:
                p["ev"] = dict(self.evidence[path])  # celda o fragmento de silver del que sale el valor
            if pv is not None and pv.drawing_state:  # el plano lo deja en HOLD/TBD: se dibuja la predicción, marcada
                p["drawing_state"] = pv.drawing_state
                self._issue(pv.drawing_state, "MAJOR", cid, param,
                            f"{cid}.{param} está en {pv.drawing_state} en el plano: se dibuja {p['v']} ({inf.rule_id})",
                            pv.rids)
            if grade in ("C", "D"):
                self._issue("INFERRED", "MINOR" if grade == "C" else "MAJOR", cid, param,
                            f"{cid}.{param} = {p['v']} inferido (grado {grade}): {inf.explanation}", src)
            return p
        if pv is not None and v is not None:
            return self.read(pv, v, cid, param)
        if default is not None:
            return self.default(default, cid, param, default_rule or "DEFAULT.UNSPECIFIED@1",
                                default_msg or f"{cid}.{param} no leído: {default}", default_sev, pv)
        return None


_DECLASH_MARGIN = 50.0  # mm entre bridas (el Inspector A09 marca choque si las caras se solapan)


def _declash(comps: list[dict], b: "_B") -> None:
    """Las boquillas sin posición en el plano no se dibujan encima de otra.

    Lo que nadie leyó ni dedujo sale con un valor por defecto (mitad de TL-TL, 0°, en el eje del fondo) y todas
    las que comparten ese valor acababan en el mismo punto: el Inspector A09 lo veía como colisión (BU-V-110: 14
    boquillas en s = 7050 mm, θ = 0°). Este repaso solo mueve parámetros DEFAULT, nunca lo leído ni lo deducido:

    1. Una boquilla de fondo con orientación conocida no va en el eje (en el eje la orientación no significa nada):
       sale a 0,6 del radio del fondo (NOZ.AXIAL_OFF_AXIS_BY_ORIENTATION@1, grado D, citando su orientación).
    2. Si aún choca, la boquilla con parámetros DEFAULT se coloca en el primer hueco sin choque: gira si solo le
       falta la orientación, sube o baja dentro de su virola si solo le falta la cota, y si le faltan las dos
       prueba primero a lo largo del eje (en un horizontal las bocas van en la generatriz superior). Sigue siendo
       DEFAULT (confianza 0) y con aviso: el ingeniero la coloca en el visor o en el chat."""
    shells = {c["id"]: c for c in comps if c["type"] == "SHELL"}
    heads = {c["id"]: c for c in comps if c["type"] == "HEAD"}
    noz = sorted((c for c in comps if c["type"] == "NOZZLE"), key=lambda c: natkey(c["id"].split(":", 1)[1]))

    def V(c: dict, k: str) -> Any:
        p = c["params"].get(k)
        return None if not isinstance(p, dict) else p.get("v")

    def D(c: dict, k: str) -> bool:
        p = c["params"].get(k)
        return isinstance(p, dict) and p.get("b") == "DEFAULT"

    def face(c: dict, **ov: float) -> tuple[tuple[float, float, float], float] | None:
        """Centro de la cara de la brida (x, y, s) en el sistema del equipo y radio de la brida."""
        g = {k: ov.get(k, V(c, k)) for k in ("s", "theta", "face_distance", "face_s", "r", "x", "y", "z")}
        rf = float(V(c, "flange_outer_diameter") or 150.0) / 2.0
        m = c.get("mount")
        if m == "RADIAL" and None not in (g["s"], g["theta"], g["face_distance"]):
            t = math.radians(g["theta"])
            return (g["face_distance"] * math.sin(t), g["face_distance"] * math.cos(t), g["s"]), rf
        if m == "AXIAL" and g["face_s"] is not None:
            t, r = math.radians(g["theta"] or 0.0), g["r"] or 0.0
            return (r * math.sin(t), r * math.cos(t), g["face_s"]), rf
        if m == "CARTESIAN" and None not in (g["x"], g["y"], g["z"]):
            return (g["x"], g["y"], g["z"]), rf
        return None

    def obstacles(c: dict) -> list[tuple]:
        """Lo que ocupa una boquilla: la cara de la brida; en las cartesianas (salida lateral bajo el fondo) también
        el tramo desde el eje hasta la cara, que pasa por donde irían las del eje del fondo."""
        f = face(c)
        if f is None:
            return []
        if c.get("mount") != "CARTESIAN":
            return [f]
        (x, y, z), rf = f
        n = max(1, int(math.hypot(x, y) // max(rf, 50.0)))
        return [((x * i / n, y * i / n, z), rf) for i in range(n + 1)]

    def hits(f: tuple, placed: list[tuple[str, tuple]]) -> str | None:
        (p, r) = f
        for cid, (q, rq) in placed:
            if math.dist(p, q) < r + rq + _DECLASH_MARGIN:
                return cid
        return None

    def mark(c: dict) -> str:
        return c["id"].split(":", 1)[1]

    # 1. fondos: orientación conocida → fuera del eje
    for c in noz:
        if c.get("mount") != "AXIAL" or not D(c, "r") or D(c, "theta") or V(c, "theta") is None:
            continue
        h = heads.get(c.get("host") or "")
        if h is None:
            continue
        a = float(h["params"]["inner_diameter"]["v"]) / 2.0
        rf = float(V(c, "flange_outer_diameter") or 150.0) / 2.0
        r = min(max(0.6 * a, rf + 100.0), a - rf - 100.0)
        if r <= 0:
            continue
        src = list(c["params"]["theta"].get("src") or [])
        if not src:
            continue
        c["params"]["r"] = {"v": _r(r), "b": "INFERRED", "src": sorted(set(src)),
                            "rule": "NOZ.AXIAL_OFF_AXIS_BY_ORIENTATION@1", "conf": 0.3, "grade": "D"}
        b._issue("INFERRED", "MAJOR", c["id"], "r", f"{mark(c)}: radio en el fondo no leído; con orientación "
                 f"{V(c, 'theta'):g}° no puede ir en el eje: a r = {r:.0f} mm (0,6 del radio, grado D)", src)

    # 2. lo que siga chocando y tenga posición DEFAULT busca hueco
    def movable(c: dict) -> list[str]:
        m = c.get("mount")
        keys = {"RADIAL": ("s", "theta"), "AXIAL": ("r", "theta")}.get(m, ())
        return [k for k in keys if D(c, k)]

    placed: list[tuple[str, tuple]] = []
    for c in noz:  # primero las que tienen posición: son obstáculos fijos
        if not movable(c):
            placed += [(c["id"], f) for f in obstacles(c)]
    for c in noz:
        mv = movable(c)
        if not mv or (f0 := face(c)) is None:
            continue
        other = hits(f0, placed)
        if other is None:
            placed.append((c["id"], f0))
            continue
        rf = f0[1]
        th0 = float(V(c, "theta") or 0.0)
        ths = [th0] if "theta" not in mv else \
            [(th0 + d) % 360.0 for d in (0, 90, 180, 270, 45, 135, 225, 315)] + \
            [float(d) for d in range(0, 360, 15) if d % 45]
        cands: list[dict[str, float]] = []
        if c.get("mount") == "RADIAL":
            sh = shells.get(c.get("host") or "")
            s0 = float(V(c, "s"))
            lo, hi = s0, s0
            if sh is not None:
                lo = float(sh["params"]["s0"]["v"]) + rf + 150.0
                hi = float(sh["params"]["s1"]["v"]) - rf - 150.0
            step = max(2.0 * rf + 200.0, 300.0)
            ss = [s0]
            if "s" in mv and hi > lo:
                k = 1
                while s0 - k * step >= lo or s0 + k * step <= hi:
                    ss += [x for x in (s0 + k * step, s0 - k * step) if lo <= x <= hi]
                    k += 1
            order = [(s, t) for t in ths for s in ss] if "s" in mv else [(s, t) for s in ss for t in ths]
            cands = [{"s": s, "theta": t} for s, t in order]
        else:  # AXIAL: radio por defecto (en el eje) y quizá también orientación
            h = heads.get(c.get("host") or "")
            if h is None:
                continue
            a = float(h["params"]["inner_diameter"]["v"]) / 2.0
            rs = [x for x in (0.6 * a, 0.4 * a, 0.75 * a) if rf + 100.0 <= x <= a - rf - 100.0] if "r" in mv \
                else [float(V(c, "r") or 0.0)]
            cands = [{"r": r, "theta": t} for r in rs for t in ths]
        for cand in cands:
            f = face(c, **cand)
            if f is not None and hits(f, placed) is None:
                moved = []
                for k, v in cand.items():
                    if k in mv and abs(float(v) - float(V(c, k) or 0.0)) > 1e-6:
                        c["params"][k] = {"v": _r(v), "b": "DEFAULT", "rule": "DEFAULT.SPREAD_UNPLACED@1", "conf": 0}
                        moved.append(f"{'θ' if k == 'theta' else k} = {v:g}")
                if moved:
                    b._issue("DEFAULT_USED", "MAJOR", c["id"], None,
                             f"{mark(c)}: posición no leída; se coloca en {', '.join(moved)} para no dibujarla encima de "
                             f"{other.split(':', 1)[1]} (valor de referencia, confianza 0): colocarla en el visor o el chat")
                placed.append((c["id"], f))
                break
        else:
            placed.append((c["id"], f0))
            b._issue("DEFAULT_USED", "MAJOR", c["id"], None,
                     f"{mark(c)}: posición no leída y sin hueco libre en su virola: se queda encima de "
                     f"{other.split(':', 1)[1]}")

    # 3. una posición deducida (grado C/D, ±15° o más) que choca se corre lo mínimo: dos bocas no ocupan el mismo
    #    sitio, y la deducción tiene esa holgura. Lo leído no se toca: si chocan dos leídas queda el aviso del A09.
    estimates = ("VIEW_MARK_POSITION", "PLAN_MARK_FIT", "FROM_PLAN_POSITION", "BY_SERVICE", "SIBLING", "OFF_AXIS")
    def label_key(p: dict) -> tuple:  # el rótulo de silver (ev.ref) si lo hay; si no, las lecturas citadas
        ref = (p.get("ev") or {}).get("ref")
        return ("ev", ref) if ref else tuple(sorted(p.get("src") or []))

    shared_src: dict[tuple, int] = {}
    for c in noz:
        p = c["params"].get("theta")
        if isinstance(p, dict) and p.get("b") == "INFERRED" and (p.get("src") or p.get("ev")):
            shared_src[label_key(p)] = shared_src.get(label_key(p), 0) + 1

    def nudgeable(c: dict) -> list[str]:
        """Solo estimaciones: grado D, o grado C de una regla geométrica o de prior. Un ángulo escrito junto a la
        marca o una celda de la tabla (grado C por el emparejamiento) es casi una lectura y no se corre, salvo que
        el mismo rótulo valga para varias marcas («335º L4 L6»): entonces no sitúa a cada una con precisión."""
        out = []
        for k in ("theta", "s", "r"):
            p = c["params"].get(k)
            if not isinstance(p, dict) or p.get("b") != "INFERRED":
                continue
            shared = k == "theta" and shared_src.get(label_key(p), 0) > 1
            if p.get("grade") == "D" or (p.get("grade") == "C" and (shared or any(e in str(p.get("rule") or "")
                                                                                 for e in estimates))):
                out.append(k)
        return out

    occ = {c["id"]: obstacles(c) for c in noz}

    def clash_of(c: dict, fs: list[tuple] | None = None) -> str | None:
        rest = [(k, g) for k, gs in occ.items() if k != c["id"] for g in gs]
        for f in (occ[c["id"]] if fs is None else fs):
            if (o := hits(f, rest)) is not None:
                return o
        return None

    def low_first(c: dict) -> tuple:
        return (0 if any(c["params"][k].get("grade") == "D" for k in nudgeable(c)) else 1,
                natkey(c["id"].split(":", 1)[1]))

    for c in sorted(noz, key=low_first):
        other = clash_of(c)
        if other is None or not nudgeable(c):
            continue
        done = False
        for k in nudgeable(c):
            v0 = float(V(c, k))
            if k == "theta":  # grado D (herencia, moda de hermanas): más holgura que una deducción de la planta
                ds = (5, 10, 15, 20, 25, 30, 40, 50) + ((60, 70, 80, 90) if c["params"][k].get("grade") == "D" else ())
                vals = [(v0 + d * sg) % 360.0 for d in ds for sg in (1, -1)]
            elif k == "s":
                vals = [v0 + d * sg for d in (50, 100, 150, 200, 300) for sg in (1, -1)]
            else:
                h = heads.get(c.get("host") or "")
                if h is None:
                    continue
                a = float(h["params"]["inner_diameter"]["v"]) / 2.0
                rf = float(V(c, "flange_outer_diameter") or 150.0) / 2.0
                vals = [x for x in (0.4 * a, 0.75 * a, 0.5 * a, 0.7 * a) if rf + 100.0 <= x <= a - rf - 100.0]
                # En el eje, si cabe: en un fondo estrecho no queda radio libre fuera del eje (BF-V-0016: B1 de 6" en un
                # fondo de 800 mm, apartada del eje por su orientación deducida, chocaba con el venteo V1)
                if rf + 100.0 <= a:
                    vals.append(0.0)
            for v in vals:
                f = face(c, **{k: v})
                if f is None or clash_of(c, [f]) is not None:
                    continue
                old = dict(c["params"][k])
                c["params"][k] = {**old, "v": _r(v), "rule": "NOZ.NUDGE_NO_CLASH@1"}
                occ[c["id"]] = [f]
                b._issue("INFERRED", "MINOR", c["id"], k,
                         f"{mark(c)}: {'θ' if k == 'theta' else k} deducido ({old.get('rule')}) = {old.get('v')} chocaba "
                         f"con {other.split(':', 1)[1]}: se corre a {v:g} (dentro de la holgura de la deducción)",
                         list(old.get("src") or []))
                done = True
                break
            if done:
                break


def _r_at_height(head: dict, z: float) -> float:
    """Radio al que la superficie del fondo está a altura z sobre su línea de tangencia (como gap_resolver)."""
    p = head["params"]
    a = p["inner_diameter"]["v"] / 2
    h = p["depth"]["v"]
    if h <= 0:
        return 0.85 * a
    z = min(max(z, 0.0), h)
    if head.get("kind") == "CONICAL":
        r = a * (1 - z / h)
    elif head.get("kind") == "SPHERICAL_CAP":
        rc = (p.get("crown_radius") or {}).get("v") or 2 * a
        r = math.sqrt(max(rc ** 2 - (z + rc - h) ** 2, 0.0))
    else:  # elipsoidal, semiesférico, toriesférico (aprox. por la elipse de la misma profundidad)
        r = a * math.sqrt(max(1 - (z / h) ** 2, 0.0))
    return min(r, 0.85 * a)


_INSTRUMENT_MARK = re.compile(r"^(K|L|LG|LT|LI|LS|P|PI|PT|PG|T|TI|TT|TE|TW|F|FT)\d+[A-Z]?$")


def _nozzle_kind(n: S.Nozzle) -> str:
    svc = (n.service.value or "").upper()
    nps = n.size.value or 0
    if "MANHOLE" in svc or "BOCA" in svc or (n.key.startswith("M") and nps >= 16):
        return "MANHOLE"
    if "HANDHOLE" in svc:
        return "HANDHOLE"
    if any(k in svc for k in ("VENT", "VENTEO")):
        return "VENT"
    if any(k in svc for k in ("DRAIN", "DRENAJE", "PURGA")):
        return "DRAIN"
    if any(k in svc for k in ("LEVEL", "NIVEL", "TEMP", "PRESS", "PRESIÓN", "PRESION", "TRANSMITTER", "GAUGE",
                              "INSTRUMENT", "SKIN", "STAND PIPE", "STANDPIPE", "THERMOWELL", "TERMOPOZO")):
        return "INSTRUMENT"
    # convención de marcas (ISA 5.1 abreviada): L, P, T, K, F… seguidas de número son tomas de instrumento
    if _INSTRUMENT_MARK.match(n.key) and not any(k in svc for k in ("INLET", "OUTLET", "ENTRADA", "SALIDA")):
        return "INSTRUMENT"
    return "NOZZLE"


def em_to_model(em: S.EquipmentModel, prov: dict[str, Prov], extras: dict, frame: dict, readings: dict,
                inputs: dict, *, project_rules: list[dict] | None = None, project_id: str | None = None,
                evidence: dict[str, dict] | None = None) -> dict:
    """``evidence``: ruta del EquipmentModel → evidencia directa (``ev`` del contrato) de los valores que salen de
    las tablas silver y no de una lectura (vellum.fase03_inferencia.resolutor.contexto_silver)."""
    eq_cls0 = {S.EquipmentType.VERTICAL_VESSEL: "VERTICAL_VESSEL", S.EquipmentType.COLUMN: "COLUMN",
               S.EquipmentType.HORIZONTAL_VESSEL: "HORIZONTAL_VESSEL", S.EquipmentType.STORAGE_TANK: "TANK"}
    defaults = {}
    if project_rules:
        from vellum.fase03_inferencia.resolutor.reglas_proyecto import active_defaults
        defaults = active_defaults(project_rules, project_id=project_id,
                                   equipment_class=eq_cls0.get(em.etype, readings.get("class_seen") or "UNKNOWN"))
    b = _B(em, prov, extras, readings, defaults)
    b.evidence = evidence or {}
    comps: list[dict] = []
    horizontal, tank = frame["horizontal"], frame["tank"]
    fr: dict[str, Any] = {"kind": "AXISYMMETRIC", "axis": "HORIZONTAL" if horizontal else "VERTICAL",
                          "origin": "SHELL_BASE" if tank else "TL_START",
                          "theta_zero": "TOP" if horizontal else "PLANT_NORTH"}

    # ---------------------------------------------------------------------------- carcasa
    tl = mm(em.shell.tangent_length)
    sh_id = mm(em.shell.inside_diameter)
    shells = []
    if em.shell.sections:
        for i, sec in enumerate(em.shell.sections):
            cid = f"SHELL:{i + 1}"
            cone = (sec.kind.value or "") == "cone"
            s0x, s1x = extras.get(f"{cid}.s0"), extras.get(f"{cid}.s1")
            params: dict[str, Any] = {}
            params["s0"] = b.read(s0x[1], s0x[0], cid, "s0") if s0x and s0x[0] is not None else \
                b.default(0.0 if i == 0 else 0.0, cid, "s0", "DEFAULT.SECTION_START@1", f"{cid}: inicio de tramo no leído")
            params["s1"] = b.read(s1x[1], s1x[0], cid, "s1") if s1x and s1x[0] is not None else \
                b.default((tl or 1000.0), cid, "s1", "DEFAULT.SECTION_END@1", f"{cid}: fin de tramo no leído", "MAJOR")
            if cone:
                params["inner_diameter_s0"] = b.from_traced(f"shell.sections[{i}].inside_diameter", cid,
                                                            "inner_diameter_s0", default=sh_id or 1000.0,
                                                            default_sev="MAJOR")
                params["inner_diameter_s1"] = b.from_traced(f"shell.sections[{i}].inside_diameter_top", cid,
                                                            "inner_diameter_s1", default=sh_id or 1000.0,
                                                            default_sev="MAJOR")
            else:
                params["inner_diameter"] = b.from_traced(f"shell.sections[{i}].inside_diameter", cid, "inner_diameter",
                                                         default=sh_id or 1000.0, default_sev="MAJOR")
            params["thickness"] = b.from_traced(f"shell.sections[{i}].thickness", cid, "thickness",
                                                default=mm(em.shell.thickness) or 10.0)
            shells.append({"id": cid, "type": "SHELL", "kind": "CONE" if cone else "CYLINDER", "params": params})
    else:
        cid = "SHELL:1"
        params = {}
        tl_p = b.from_traced("shell.tangent_length", cid, "s1", fallback_src=[], default=(sh_id or 1000.0) * 3,
                             default_rule="DEFAULT.TL_FROM_DIAMETER@1",
                             default_msg="TL-TL no leída: 3 diámetros de referencia", default_sev="BLOCKER")
        s0x, s1x = extras.get(f"{cid}.s0"), extras.get(f"{cid}.s1")
        if s0x and s0x[0] is not None and abs(float(s0x[0])) < 1.0:
            params["s0"] = b.read(s0x[1], 0.0, cid, "s0")
        else:
            params["s0"] = {"v": 0.0, "b": "DERIVED", "src": [f"{cid}.s1"], "rule": "FRAME.ORIGIN_AT_TL_START@1",
                            "conf": 1.0, "grade": "A"}
        params["s1"] = tl_p
        params["inner_diameter"] = b.from_traced("shell.inside_diameter", cid, "inner_diameter", default=1000.0,
                                                 default_sev="BLOCKER")
        params["thickness"] = b.from_traced("shell.thickness", cid, "thickness", default=10.0,
                                            default_rule="DEFAULT.SHELL_THICKNESS@1")
        shells.append({"id": cid, "type": "SHELL", "kind": "CYLINDER", "params": params})
    comps += shells
    first, last = shells[0], shells[-1]
    tl_v = last["params"]["s1"]["v"] - first["params"]["s0"]["v"]

    def diam(sh: dict, end: str) -> tuple[float, str]:
        p = sh["params"]
        if sh["kind"] == "CONE":
            k = "inner_diameter_s0" if end == "s0" else "inner_diameter_s1"
            return p[k]["v"], f"{sh['id']}.{k}"
        return p["inner_diameter"]["v"], f"{sh['id']}.inner_diameter"

    # ---------------------------------------------------------------------------- fondos
    def head(target: str, key: str, end: str, sh: dict, s_tan_key: str):
        h: S.Head = getattr(em, target)
        cid = f"HEAD:{key}"
        ht = h.type.value or (S.HeadType.ELLIPSOIDAL_2_1 if not tank else S.HeadType.CONE_ROOF)
        kind = HEAD_KIND.get(ht, "ELLIPSOIDAL")
        d, dsrc = diam(sh, s_tan_key)
        params: dict[str, Any] = {
            "s_tangent": {"v": sh["params"][s_tan_key]["v"], "b": "DERIVED", "src": [f"{sh['id']}.{s_tan_key}"],
                          "rule": "GEO.HEAD_AT_SHELL_END@1", "conf": 1.0, "grade": "A"},
            "inner_diameter": {"v": _r(d), "b": "DERIVED", "src": [dsrc], "rule": "GEO.HEAD_ID_EQ_SHELL_ID@1",
                               "conf": 1.0, "grade": "A"},
        }
        th = b.from_traced(f"{target}.thickness", cid, "thickness")
        if th is None:
            st = sh["params"]["thickness"]
            th = b.derived(st["v"], cid, "HEAD.THICKNESS_EQ_SHELL@1", [f"{sh['id']}.thickness"], "D", 0.4)
            b._issue("INFERRED", "MAJOR", cid, "thickness", f"{cid}: espesor no leído, el de la envolvente (grado D)",
                     [f"{sh['id']}.thickness"])
        params["thickness"] = th
        dp = b.from_traced(f"{target}.depth", cid, "depth")
        if dp is None:
            if kind == "FLAT":
                dp = {"v": 0.0, "b": "DERIVED", "src": [f"{cid}.inner_diameter"], "rule": "GEO.FLAT_HEAD_DEPTH@1",
                      "conf": 1.0, "grade": "A"}
            elif tank:
                dp = b.default(round(0.1 * d, 1), cid, "depth", "DEFAULT.ROOF_HEIGHT_10PCT@1",
                               f"{cid}: altura del techo no leída: 10 % del diámetro", "MINOR")
            else:
                try:
                    dv = standard_depth(ht, d)
                except Exception:
                    dv = d / 4
                dp = {"v": _r(dv), "b": "DERIVED", "src": [f"{cid}.inner_diameter"],
                      "rule": "GEO.ELLIPSOIDAL_2_1_DEPTH@1" if kind == "ELLIPSOIDAL" else "GEO.HEAD_DEPTH_BY_TYPE@1",
                      "conf": 1.0, "grade": "A"}
        params["depth"] = dp
        if kind == "TORISPHERICAL":
            fc, fk, rule = TORI.get(ht, TORI[S.HeadType.TORISPHERICAL_ASME])
            params["crown_radius"] = b.derived(fc * d, cid, rule, [f"{cid}.inner_diameter"], "B", 0.9)
            params["knuckle_radius"] = b.derived(fk * d, cid, rule, [f"{cid}.inner_diameter"], "B", 0.9)
        if kind == "SPHERICAL_CAP":
            params["crown_radius"] = b.derived(d, cid, "GEO.DOME_CROWN_EQ_D@1", [f"{cid}.inner_diameter"], "A", 0.7)
        sf = b.from_traced(f"{target}.straight_flange", cid, "straight_flange")
        if sf is not None:
            params["straight_flange"] = sf
        ev_src = b._rids([f"{target}.type"])
        c = {"id": cid, "type": "HEAD", "kind": kind, "end": end, "params": params}
        if ev_src:
            c["evidence"] = {"b": "READ", "src": ev_src, "conf": round(h.type.confidence, 3)}
            if b._alert(ev_src):
                c["evidence"]["data_alert"] = True
        else:
            c["evidence"] = {"b": "DEFAULT", "rule": "DEFAULT.HEAD_KIND@1", "conf": 0}
            b._issue("DEFAULT_USED", "MAJOR", cid, None, f"{cid}: tipo de fondo no leído, {kind} de referencia")
        comps.append(c)

    if horizontal:
        head("bottom_head", "START", "START", first, "s0")
        head("top_head", "END", "END", last, "s1")
    elif tank:
        head("top_head", "ROOF", "END", last, "s1")
    else:
        head("bottom_head", "BOTTOM", "START", first, "s0")
        head("top_head", "TOP", "END", last, "s1")

    # ---------------------------------------------------------------------------- soporte
    sup = em.support
    shell_od = diam(first, "s0")[0] + 2 * first["params"]["thickness"]["v"]
    world_z = None
    if sup.skirt is not None:
        cid = "SUPPORT:SKIRT"
        hp = b.from_traced("support.skirt.height", cid, "s_base")
        if hp is None:
            low = [(mm(n.elevation), b._rids([f"nozzles[{n.key}].elevation"])) for n in em.nozzles
                   if mm(n.elevation) is not None and mm(n.elevation) < 0 and f"nozzles[{n.key}].elevation" in prov]
            if low:
                lo, src = min(low, key=lambda x: x[0])
                v = max(2000.0, math.ceil((abs(lo) + 600.0) / 100.0) * 100.0)
                hp = b.derived(v, cid, "SUP.SKIRT_CLEARS_BOTTOM_NOZZLES@1", src, "C", 0.5)
                b._issue("INFERRED", "MAJOR", cid, "s_base",
                         f"Altura de faldón no escrita en el plano: {v:g} mm, lo justo para que la boquilla más baja "
                         f"(cota {lo:g}) salga 600 mm por encima de la base (grado C)", src)
            else:
                hp = b.default(2000.0, cid, "s_base", "DEFAULT.SKIRT_HEIGHT@1",
                               "Altura de faldón no escrita en el plano: 2000 mm de referencia", "MAJOR")
        s_base = dict(hp)
        s_base["v"] = _r(-abs(hp["v"]))
        if s_base["b"] == "READ":
            s_base["rule"] = "DATUM.SKIRT_HEIGHT_TO_S_BASE@1"
        odp = b.from_traced("support.skirt.outside_diameter", cid, "outer_diameter_top",
                            fallback_src=[f"{first['id']}.thickness"],
                            default=shell_od, default_rule="DEFAULT.SKIRT_OD_EQ_SHELL_OD@1")
        stx = extras.get(f"{cid}.s_top")
        params = {"s_top": b.read(stx[1], stx[0], cid, "s_top") if stx and stx[0] is not None else
                  {"v": 0.0, "b": "DERIVED", "src": ["HEAD:BOTTOM.s_tangent"], "rule": "SKIRT.TOP_AT_BTL@1",
                   "conf": 0.9, "grade": "A"},
                  "s_base": s_base, "outer_diameter_top": odp,
                  "outer_diameter_base": {"v": odp["v"], "b": "DERIVED", "src": [f"{cid}.outer_diameter_top"],
                                          "rule": "SKIRT.CYLINDRICAL@1", "conf": 0.8, "grade": "A"},
                  "thickness": b.from_traced("support.skirt.thickness", cid, "thickness",
                                             default=first["params"]["thickness"]["v"],
                                             default_rule="DEFAULT.SKIRT_THICKNESS_EQ_SHELL@1")}
        params["base_ring_outer_diameter"] = b.from_traced("support.skirt.base_ring_od", cid, "base_ring_outer_diameter",
                                                           default=round(odp["v"] + 300, 1),
                                                           default_rule="DEFAULT.BASE_RING_OD@1")
        params["base_ring_inner_diameter"] = b.from_traced("support.skirt.base_ring_id", cid, "base_ring_inner_diameter",
                                                           default=round(odp["v"] - 300, 1),
                                                           default_rule="DEFAULT.BASE_RING_ID@1")
        brt = b.from_traced("support.skirt.base_ring_thickness", cid, "base_ring_thickness")
        if brt is None:
            # práctica de taller: el anillo base dobla el espesor del faldón (mín. 20 mm), redondeado a 5 mm
            skt = params["thickness"]
            v = max(20.0, math.ceil(2 * skt["v"] / 5.0) * 5.0)
            if skt["b"] == "DEFAULT":
                brt = b.default(v, cid, "base_ring_thickness", "DEFAULT.BASE_RING_THICKNESS@1",
                                f"Anillo base no leído: {v:g} mm de referencia")
            else:
                brt = b.derived(v, cid, "SUP.RING_T_2X_SKIRT@1", [f"{cid}.thickness"], "D", 0.4)
                b._issue("INFERRED", "MINOR", cid, "base_ring_thickness",
                         f"Anillo base no leído: {v:g} mm (2 × espesor de faldón, grado D)", [f"{cid}.thickness"])
        params["base_ring_thickness"] = brt
        for path, name in (("support.skirt.bolt_count", "anchor_count"), ("support.skirt.bolt_circle",
                                                                           "anchor_circle_diameter")):
            pp = b.from_traced(path, cid, name)
            if pp is not None:
                params[name] = pp
        comps.append({"id": cid, "type": "SUPPORT", "kind": "SKIRT", "params": params,
                      "evidence": {"b": "READ", "src": b._rids(["support.type"]) or params["s_base"].get("src") or [],
                                   "conf": 0.9} if b._rids(["support.type"]) else
                      {"b": "DEFAULT", "rule": "DEFAULT.SUPPORT_KIND@1", "conf": 0}})
        if not b._rids(["support.type"]):
            b._issue("DEFAULT_USED", "MINOR", cid, None, "Tipo de soporte deducido de la clave")
        world_z = {"v": _r(abs(s_base["v"])), "b": "DERIVED", "src": [f"{cid}.s_base"],
                   "rule": "FRAME.Z_FROM_SKIRT_BASE@1", "conf": 0.9, "grade": "A"}
    if sup.saddles is not None:
        sd = sup.saddles
        for i, pos in enumerate(sd.positions or []):
            cid = f"SUPPORT:SADDLE-{i + 1}"
            role = extras.get(f"{cid}.role")
            params = {"s_center": b.from_traced(f"support.saddles.positions[{i}]", cid, "s_center",
                                                default=round(tl_v * (0.2 if i == 0 else 0.8), 1),
                                                default_rule="DEFAULT.SADDLE_AT_0_2L@1", default_sev="MAJOR"),
                      "role": b.read(role[1], role[0], cid, "role") if role and role[0] else
                      b.default("FIXED" if i == 0 else "SLIDING", cid, "role", "DEFAULT.SADDLE_ROLE@1",
                                "Silleta fija o deslizante no leída"),
                      "width": b.from_traced("support.saddles.width", cid, "width", default=200.0,
                                             default_rule="DEFAULT.SADDLE_WIDTH@1"),
                      "axis_height": b.from_traced("support.saddles.axis_height", cid, "axis_height",
                                                   default=round(shell_od, 1), default_rule="DEFAULT.SADDLE_AXIS@1",
                                                   default_sev="MAJOR"),
                      "contact_angle": b.from_traced("support.saddles.contact_angle", cid, "contact_angle",
                                                     default=120.0, default_rule="DEFAULT.SADDLE_CONTACT_120@1",
                                                     default_msg="Ángulo de contacto no leído: 120°"),
                      "base_plate_length": b.from_traced("support.saddles.base_length", cid, "base_plate_length",
                                                         default=round(shell_od * 0.85, 1),
                                                         default_rule="DEFAULT.SADDLE_BASE_LENGTH@1")}
            c = {"id": cid, "type": "SUPPORT", "kind": "SADDLE", "params": params}
            ev = [r for r in b.rd if b.rd[r]["entity"] == "SUPPORT" and b.rd[r]["key"] == f"SADDLE-{i + 1}"
                  and b.rd[r]["field"] == "type"]
            if ev:
                c["evidence"] = {"b": "READ", "src": sorted(ev), "conf": 0.9}
                if b._alert(ev):
                    c["evidence"]["data_alert"] = True
            comps.append(c)
        if sd.positions:
            world_z = {"v": comps[-1]["params"]["axis_height"]["v"], "b": "DERIVED",
                       "src": ["SUPPORT:SADDLE-1.axis_height"], "rule": "FRAME.Z_FROM_SADDLE_AXIS@1", "conf": 0.9,
                       "grade": "A"}
    if sup.legs is not None:
        cid = "SUPPORT:LEGS"
        hp = b.from_traced("support.legs.height", cid, "s_base", default=1000.0, default_sev="MAJOR",
                           default_rule="DEFAULT.LEGS_HEIGHT@1")
        s_base = dict(hp)
        s_base["v"] = _r(-abs(hp["v"]))
        params = {"count": b.from_traced("support.legs.count", cid, "count", default=4,
                                         default_rule="DEFAULT.LEGS_COUNT@1"),
                  "theta_first": b.from_traced("support.legs.start_orientation", cid, "theta_first", default=45.0,
                                               default_rule="DEFAULT.LEGS_THETA@1"),
                  "pitch_diameter": b.from_traced("support.legs.circle_diameter", cid, "pitch_diameter",
                                                  default=round(shell_od, 1), default_rule="DEFAULT.LEGS_PITCH_EQ_OD@1"),
                  "s_top": {"v": 0.0, "b": "DERIVED", "src": ["HEAD:BOTTOM.s_tangent"], "rule": "LEGS.TOP_AT_BTL@1",
                            "conf": 0.8, "grade": "A"},
                  "s_base": s_base,
                  "section": b.default("PIPE", cid, "section", "DEFAULT.LEGS_SECTION@1", "Perfil de patas no leído"),
                  "section_width": b.from_traced("support.legs.size", cid, "section_width", default=114.3,
                                                 default_rule="DEFAULT.LEGS_SECTION_WIDTH@1")}
        comps.append({"id": cid, "type": "SUPPORT", "kind": "LEGS", "params": params})
        world_z = {"v": _r(abs(s_base["v"])), "b": "DERIVED", "src": [f"{cid}.s_base"],
                   "rule": "FRAME.Z_FROM_LEGS_BASE@1", "conf": 0.8, "grade": "A"}
    if tank:
        cid = "SUPPORT:FLAT_BOTTOM"
        params = {"thickness": b.from_traced("bottom_head.thickness", cid, "thickness", default=8.0,
                                             default_rule="DEFAULT.TANK_BOTTOM_THICKNESS@1"),
                  "projection": b.default(50.0, cid, "projection", "DEFAULT.TANK_BOTTOM_PROJECTION@1",
                                          "Vuelo del fondo de tanque no leído: 50 mm")}
        c = {"id": cid, "type": "SUPPORT", "kind": "FLAT_BOTTOM", "params": params}
        ev = [r for r in b.rd if b.rd[r]["entity"] == "SUPPORT" and b.rd[r]["field"] == "type"]
        if ev:
            c["evidence"] = {"b": "READ", "src": sorted(ev), "conf": 0.9}
            if b._alert(ev):
                c["evidence"]["data_alert"] = True
        comps.append(c)
        world_z = {"v": params["thickness"]["v"], "b": "DERIVED", "src": [f"{cid}.thickness"],
                   "rule": "FRAME.Z_TANK_ON_BOTTOM@1", "conf": 0.9, "grade": "A"}

    # ---------------------------------------------------------------------------- boquillas
    heads_by_loc = {S.NozzleLocation.BOTTOM_HEAD: "HEAD:START" if horizontal else "HEAD:BOTTOM",
                    S.NozzleLocation.TOP_HEAD: "HEAD:END" if horizontal else "HEAD:TOP",
                    S.NozzleLocation.ROOF: "HEAD:ROOF"}
    head_ids = {c["id"]: c for c in comps if c["type"] == "HEAD"}

    def host_shell(s: float | None) -> dict:
        if s is None:
            return first
        for sh in shells:
            if sh["params"]["s0"]["v"] - 1e-6 <= s <= sh["params"]["s1"]["v"] + 1e-6:
                return sh
        return first if s < first["params"]["s0"]["v"] else last

    for n in em.nozzles:
        cid, p = f"NOZZLE:{n.key}", f"nozzles[{n.key}]"
        loc = n.location.value or S.NozzleLocation.SHELL
        if loc == S.NozzleLocation.SHELL and shells:
            # la ubicación se fijó al leer; una regla posterior (drenaje bajo el fondo, herencia…) puede haber dejado
            # la cota fuera de la TL: entonces la boquilla no está en la virola sino en un fondo (montaje axial)
            el_t = b.flat.get(f"{p}.elevation")
            s_el = mm(el_t) if el_t is not None and el_t.value is not None else None
            s_lo, s_hi = shells[0]["params"]["s0"]["v"], shells[-1]["params"]["s1"]["v"]
            s1p = shells[-1]["params"]["s1"]
            # La TL heredada de la revisión anterior vale lo que valía allí: BF-V-0016 rev2 hereda la de rev1 (deducida
            # de las cotas de boquilla) y B1, con la cara leída a 2579 mm sobre una TL de 2150, se quedaba en la virola
            tl_read = s1p.get("b") in ("READ", "RECONCILED", "DERIVED") or \
                str(s1p.get("rule") or "").startswith(("SHELL.TL_FROM_NOZZLE_ELEVATIONS",  # la TL ya las dejó fuera
                                                       "REV.CARRY_FORWARD"))
            el_inferred = el_t is not None and el_t.method == S.Method.INFERRED
            roof = head_ids.get("HEAD:ROOF", {}).get("params", {}).get("depth", {}).get("v") if tank else None
            in_roof = roof is not None and s1p.get("b") != "DEFAULT" and s_el is not None and \
                s_hi + 1.0 < s_el <= s_hi + float(roof) + 1000.0  # tanque: entre lo alto de la virola y el techo
            if s_el is not None and ((s_el < s_lo - 1.0 and not tank) or in_roof or
                                     ((tl_read or el_inferred) and s_el > s_hi + 1.0)):
                # el origen es fijo; por arriba, la TL tiene que ser leída o la cota calculada contra ella (venteo
                # sobre el fondo superior). BF-V-0016 rev1: cotas leídas sobre tramos con extremos por defecto
                loc = S.NozzleLocation.ROOF if tank else \
                    S.NozzleLocation.BOTTOM_HEAD if s_el < s_lo else S.NozzleLocation.TOP_HEAD
                b._issue("VALIDATION_WARNING", "MINOR", cid, None,
                         f"{n.key}: cota {s_el:g} fuera de la TL ({s_lo:g}–{s_hi:g}): va en el fondo, montaje axial")
        elif loc in heads_by_loc and n.location.method == S.Method.COMPUTED and shells:
            # al revés: se puso en un fondo al leer, pero la cota final (heredada…) cae dentro de la TL; la cara de una
            # boquilla de fondo siempre queda fuera, así que es de la virola
            el_t = b.flat.get(f"{p}.elevation")
            s_el = mm(el_t) if el_t is not None and el_t.value is not None else None
            s_lo, s_hi = shells[0]["params"]["s0"]["v"], shells[-1]["params"]["s1"]["v"]
            if s_el is not None and s_lo + 1.0 < s_el < s_hi - 1.0 and (b.flat.get(f"{p}.radial_offset") is None or
                                                                       b.flat[f"{p}.radial_offset"].value is None):
                loc = S.NozzleLocation.SHELL
                b._issue("VALIDATION_WARNING", "MINOR", cid, None,
                         f"{n.key}: cota {s_el:g} dentro de la TL ({s_lo:g}–{s_hi:g}): va en la virola, montaje radial")
        params: dict[str, Any] = {}
        na = n.size.value_state == S.ValueState.NOT_APPLICABLE
        d_nps = 1.0 if _nozzle_kind(n) == "INSTRUMENT" else 2.0
        params["nps"] = b.from_traced(f"{p}.size", cid, "nps", default=d_nps, default_rule="DEFAULT.NPS@1",
                                      default_msg=f"{n.key}: tamaño " + ("«no aplica» en el plano (toma sin brida)"
                                                  if na else "no leído") + f", {d_nps:g}\" de referencia para dibujar",
                                      default_sev="MAJOR")
        nps = params["nps"]["v"]
        if (n.size.unit or "").lower() == "mm" and params["nps"]["b"] != "DEFAULT":  # DN leído → NPS
            try:
                nps = PIPE.dn_to_nps(int(round(params["nps"]["v"])))
            except KeyError:
                nps = 2.0
            params["nps"] = b.derived(nps, cid, "STD.DN_TO_NPS@1", params["nps"]["src"], "B", 0.95)
        try:
            dn = PIPE.nps_to_dn(PIPE._norm_nps(nps))
        except (KeyError, ValueError):
            dn = round(nps * 25)
        params["dn"] = b.derived(float(dn), cid, "STD.NPS_TO_DN@1", [f"{cid}.nps"], "B", 1.0)
        params["rating_class"] = b.from_traced(f"{p}.rating", cid, "rating_class", fallback_src=[f"{cid}.nps"],
                                               default=150, default_rule="DEFAULT.RATING_150@1",
                                               default_msg=f"{n.key}: clase no leída, 150# de referencia",
                                               default_sev="MAJOR")
        rsys = "EN_1092_1" if (n.rating_system.value or "ASME").upper() == "PN" else "ASME_B16_5"
        if rsys == "ASME_B16_5" and nps > 24:
            rsys = "ASME_B16_47A"
        params["rating_system"] = b.derived(rsys, cid, "STD.RATING_NOTATION_POUND_IS_ASME@1", [f"{cid}.rating_class"],
                                            "A", 1.0)
        params["flange_type"] = b.from_traced(f"{p}.flange_type", cid, "flange_type", fallback_src=[f"{cid}.nps"],
                                              default="WN", default_rule="DEFAULT.FLANGE_WN@1",
                                              default_msg=f"{n.key}: tipo de brida no leído, WN")
        params["facing"] = b.from_traced(f"{p}.facing", cid, "facing", fallback_src=[f"{cid}.rating_class"],
                                         default="RF", default_rule="DEFAULT.FACING_RF@1",
                                         default_msg=f"{n.key}: cara no leída, RF")
        if params["flange_type"]["v"] not in ("WN", "LWN", "SO", "BL", "LJ", "SW", "THD", "PAD", "OTHER"):
            params["flange_type"]["v"] = "OTHER"
        if params["facing"]["v"] not in ("RF", "FF", "RTJ", "MFM", "TG", "OTHER"):
            params["facing"]["v"] = "OTHER"
        for path, name in ((f"{p}.schedule", "schedule"), (f"{p}.service", "service")):
            pp = b.from_traced(path, cid, name)
            if pp is not None and str(pp["v"]).strip():
                params[name] = pp
        params["neck_outer_diameter"] = b.derived(PIPE.pipe_od(PIPE._norm_nps(nps)) if PIPE.is_standard_nps(nps)
                                                  else round(nps * 25.4 + 10, 1), cid, "STD.ASME_B36_10M@2018",
                                                  [f"{cid}.nps"], "B", 1.0)
        neck_x = extras.get(f"{cid}.neck_thickness")
        if neck_x and neck_x[0] is not None:
            params["neck_thickness"] = b.read(neck_x[1], neck_x[0], cid, "neck_thickness")
        else:
            sch = params.get("schedule", {}).get("v")
            try:
                wt = PIPE.wall_thickness(PIPE._norm_nps(nps), str(sch) if sch else "STD")
            except Exception:
                wt = PIPE.wall_thickness(PIPE._norm_nps(nps), None) if PIPE.is_standard_nps(nps) else 6.0
            params["neck_thickness"] = b.derived(wt, cid, "STD.ASME_B36_10M_STD_WALL@2018",
                                                 [f"{cid}.nps"] + ([f"{cid}.schedule"] if sch else []), "B", 0.8)
        rating = int(params["rating_class"]["v"])
        try:
            fd = FL.flange(PIPE._norm_nps(nps), rating if FL.is_standard_rating(rating) else 150)
            g, rule = ("D", "NOZ.FLANGE_DIMS_EXTRAPOLATED@1") if fd.estimated else ("B", "STD.ASME_B16_5@2020")
            src = [f"{cid}.nps", f"{cid}.rating_class"]
            params["flange_outer_diameter"] = b.derived(fd.od, cid, rule, src, g, 0.95 if g == "B" else 0.4)
            params["flange_thickness"] = b.derived(fd.thickness, cid, rule, src, g, 0.95 if g == "B" else 0.4)
            if fd.estimated:
                b._issue("INFERRED", "MINOR", cid, "flange_outer_diameter",
                         f"{n.key}: NPS {nps:g} > 24, brida extrapolada (B16.47 no tabulada)")
        except (KeyError, ValueError):
            params["flange_outer_diameter"] = b.default(round(nps * 25.4 * 2, 1), cid, "flange_outer_diameter",
                                                        "DEFAULT.FLANGE_OD@1", f"{n.key}: brida sin tabla")
            params["flange_thickness"] = b.default(30.0, cid, "flange_thickness", "DEFAULT.FLANGE_THICKNESS@1",
                                                   f"{n.key}: brida sin tabla")
        lateral = None
        if loc in heads_by_loc and heads_by_loc[loc] in head_ids and not horizontal and not tank:
            hc0 = head_ids[heads_by_loc[loc]]
            el, ori = b.flat.get(f"{p}.elevation"), b.flat.get(f"{p}.orientation")
            ro = b.flat.get(f"{p}.radial_offset")
            if hc0["end"] == "START" and el is not None and el.value is not None and ori is not None and \
                    ori.value is not None and (ro is None or ro.value is None) and f"{p}.elevation" in prov:
                s_el = mm(el)
                if s_el < hc0["params"]["s_tangent"]["v"] - hc0["params"]["depth"]["v"] - 1.0:
                    lateral = (s_el, float(ori.value))
        if lateral is not None:
            # salida lateral bajo el fondo inferior (atraviesa el faldón): cartesiana en el marco del equipo
            s_el, th = lateral
            t = math.radians(th)
            ez, eo = b._rids([f"{p}.elevation"]), b._rids([f"{p}.orientation"])
            pr = b.from_traced(f"{p}.projection", cid, "face_distance")
            sk_r = next((c["params"]["outer_diameter_top"]["v"] / 2 for c in comps if c["id"] == "SUPPORT:SKIRT"),
                        shell_od / 2)
            if pr is not None:
                rr, rg, rc = pr["v"], "A", 0.9
            else:
                rr, rg, rc = sk_r + 200.0, "D", 0.4
                b._issue("INFERRED", "MAJOR", cid, "x", f"{n.key}: salida lateral bajo el fondo sin proyección "
                         f"leída: boca a 200 mm fuera del faldón (grado D)", ez + eo)
            params["x"] = b.derived(rr * math.sin(t), cid, "NOZ.POLAR_TO_CARTESIAN@1", ez + eo, rg, rc)
            params["y"] = b.derived(rr * math.cos(t), cid, "NOZ.POLAR_TO_CARTESIAN@1", ez + eo, rg, rc)
            zp = b.from_traced(f"{p}.elevation", cid, "z")
            zp["rule"] = "NOZ.POLAR_TO_CARTESIAN@1"
            params["z"] = zp
            for k_, v_ in (("dir_x", math.sin(t)), ("dir_y", math.cos(t)), ("dir_z", 0.0)):
                params[k_] = b.derived(round(v_, 6) + 0.0, cid, "NOZ.RADIAL_DIRECTION@1", eo, "A", 0.9)
            params["neck_length"] = b.default(250.0, cid, "neck_length", "DEFAULT.NECK_LENGTH@1",
                                              f"{n.key}: longitud de cuello no leída, 250 mm")
            b._issue("VALIDATION_WARNING", "MINOR", cid, None,
                     f"{n.key}: cota bajo el fondo inferior con orientación: salida lateral modelada en cartesianas")
            comps.append({"id": cid, "type": "NOZZLE", "kind": _nozzle_kind(n), "mount": "CARTESIAN", "host": None,
                          "params": params})
        elif loc in heads_by_loc and heads_by_loc[loc] in head_ids:
            host = heads_by_loc[loc]
            hc = head_ids[host]
            sgn = 1.0 if hc["end"] == "END" else -1.0
            params["r"] = b.from_traced(f"{p}.radial_offset", cid, "r",
                                        default=0.0 if True else None, default_rule="DEFAULT.AXIAL_ON_AXIS@1",
                                        default_msg=f"{n.key}: distancia al eje no leída, en el eje")
            if params["r"]["v"] < 0:
                params["r"]["v"] = abs(params["r"]["v"])
            params["theta"] = b.from_traced(f"{p}.orientation", cid, "theta", default=0.0,
                                            default_rule="DEFAULT.THETA_0@1",
                                            default_msg=f"{n.key}: orientación no leída, 0°")
            ep = b.from_traced(f"{p}.elevation", cid, "face_s")
            if ep is not None and ep["b"] in ("READ", "RECONCILED"):
                params["face_s"] = ep
            else:
                pr = b.from_traced(f"{p}.projection", cid, "face_s")
                st = hc["params"]["s_tangent"]["v"]
                if pr is not None:
                    params["face_s"] = b.derived(st + sgn * pr["v"], cid, "NOZ.FACE_S_FROM_TL_PROJECTION@1",
                                                 pr.get("src", []) + [f"{host}.s_tangent"], "A", pr.get("conf", 0.8))
                else:
                    params["face_s"] = b.default(round(st + sgn * (hc["params"]["depth"]["v"] + 250), 1), cid, "face_s",
                                                 "DEFAULT.AXIAL_FACE@1",
                                                 f"{n.key}: proyección no leída, 250 mm fuera del fondo", "MAJOR")
            fs = params["face_s"]
            avail = abs(fs["v"] - hc["params"]["s_tangent"]["v"]) - 150.0  # altura de la superficie bajo la cara
            if params["r"]["b"] == "DEFAULT" and avail < hc["params"]["depth"]["v"] - 1.0:
                # la cara queda por debajo del vértice del fondo: no puede ir en el eje (la brida quedaría dentro). Su
                # radio es el del punto del fondo a esa altura menos 150 mm de cuello (BP-T-710: techo de 2,5 m)
                r_ = _r_at_height(hc, max(avail, 0.0))
                params["r"] = b.derived(round(r_, 1), cid, "NOZ.AXIAL_R_FROM_FACE_ELEVATION@1",
                                        list(fs.get("src", [])) + [f"{host}.depth", f"{host}.inner_diameter"], "C", 0.4)
                b._issue("INFERRED", "MINOR", cid, "r", f"{n.key}: cara a {fs['v']:g} mm, por debajo del vértice del "
                         f"fondo: fuera del eje, a r = {r_:.0f} mm (grado C)", [x for x in fs.get("src", [])
                                                                              if str(x).startswith("r:")])
            comps.append({"id": cid, "type": "NOZZLE", "kind": _nozzle_kind(n), "mount": "AXIAL", "host": host,
                          "params": params})
        else:
            s_p = b.from_traced(f"{p}.elevation", cid, "s", default=round(tl_v / 2, 1),
                                default_rule="DEFAULT.NOZZLE_MID_TL@1",
                                default_msg=f"{n.key}: elevación no leída, a mitad de TL-TL", default_sev="MAJOR")
            hs = host_shell(s_p["v"])
            params["s"] = s_p
            params["theta"] = b.from_traced(f"{p}.orientation", cid, "theta", default=0.0,
                                            default_rule="DEFAULT.THETA_0@1",
                                            default_msg=f"{n.key}: orientación no leída, 0°", default_sev="MAJOR")
            off = extras.get(f"{cid}.offset")
            params["offset"] = b.read(off[1], off[0], cid, "offset") if off and off[0] is not None else \
                {"v": 0.0, "b": "DERIVED", "src": [f"{cid}.theta"], "rule": "NOZ.RADIAL_NO_OFFSET@1", "conf": 0.9,
                 "grade": "A"}
            rad = diam(hs, "s0")[0] / 2 + hs["params"]["thickness"]["v"]
            fdp = b.from_traced(f"{p}.projection", cid, "face_distance",
                                default=round(rad + 200 + params["flange_thickness"]["v"], 1),
                                default_rule="DEFAULT.STANDOUT_200@1",
                                default_msg=f"{n.key}: proyección no leída, 200 mm sobre la envolvente")
            if (fdp["b"] in ("READ", "RECONCILED") or str(fdp.get("rule") or "").startswith("SILVER.")) and \
                    fdp["v"] < rad - 1.0:
                # una proyección menor que el radio exterior no puede medirse desde el eje: es desde la virola
                # (costumbre de tanques y de hojas de boquillas); si no, la brida quedaría dentro del equipo
                fdp = {**fdp, "v": _r(rad + fdp["v"]), "b": "DERIVED", "grade": "A",
                       "rule": "NOZ.PROJECTION_FROM_SHELL_OD@1"}
                fdp.pop("alt", None)
                b._issue("VALIDATION_WARNING", "MINOR", cid, "face_distance",
                         f"{n.key}: proyección leída menor que el radio exterior ({rad:g} mm): se mide desde la "
                         f"virola, cara a {fdp['v']:g} mm del eje", fdp.get("src"))
            params["face_distance"] = fdp
            comps.append({"id": cid, "type": "NOZZLE", "kind": _nozzle_kind(n), "mount": "RADIAL", "host": hs["id"],
                          "params": params})
        ev = b._rids([f"{p}.size", f"{p}.rating"])
        if ev:
            comps[-1]["evidence"] = {"b": "READ", "src": ev, "conf": 0.9}
            if b._alert(ev):
                comps[-1]["evidence"]["data_alert"] = True

    # ---------------------------------------------------------------------------- plataformas y escaleras
    def xp(cid: str, fld: str, name: str, default: Any = None, rule: str | None = None, msg: str | None = None):
        x = extras.get(f"{cid}.{fld}")
        if x and x[0] is not None:
            return b.read(x[1], x[0], cid, name)
        if default is None:
            return None
        return b.default(default, cid, name, rule or f"DEFAULT.{name.upper()}@1", msg or f"{cid}.{name} no leído")

    def keys_of(kind: str) -> list[str]:
        return sorted({k.split(".", 1)[0].split(":", 1)[1] for k in extras if k.startswith(kind + ":")}, key=natkey)

    for k in keys_of("PLATFORM"):
        cid = f"PLATFORM:{k}"
        if any(f"{cid}.{f}" in extras for f in ("corner_x", "corner_y", "corner_z")):
            params = {"x": xp(cid, "corner_x", "x", 0.0), "y": xp(cid, "corner_y", "y", 0.0),
                      "z": xp(cid, "corner_z", "z", 0.0, "DEFAULT.PLATFORM_Z@1", f"{cid}: cota no leída"),
                      "length": xp(cid, "length", "length", 2000.0), "width": xp(cid, "width", "width", 1000.0),
                      "thickness": xp(cid, "thickness", "thickness", 30.0, "DEFAULT.PLATFORM_THICKNESS@1",
                                      f"{cid}: espesor de rejilla no leído, 30 mm")}
            comps.append({"id": cid, "type": "PLATFORM", "kind": "RECTANGULAR", "params": params})
        else:
            params = {"s": xp(cid, "elevation", "s", round(tl_v, 1), "DEFAULT.PLATFORM_AT_TOP@1",
                              f"{cid}: cota no leída, en la tangente superior"),
                      "theta_start": xp(cid, "orientation_start", "theta_start", 0.0),
                      "theta_end": xp(cid, "orientation_end", "theta_end", 90.0),
                      "inner_radius": xp(cid, "inner_radius", "inner_radius", round(shell_od / 2 + 150, 1),
                                         "DEFAULT.PLATFORM_CLEARANCE_150@1",
                                         f"{cid}: radio interior no leído, 150 mm de holgura sobre la envolvente"),
                      "width": xp(cid, "width", "width", 1000.0),
                      "thickness": xp(cid, "thickness", "thickness", 30.0, "DEFAULT.PLATFORM_THICKNESS@1",
                                      f"{cid}: espesor de rejilla no leído, 30 mm")}
            comps.append({"id": cid, "type": "PLATFORM", "kind": "CIRCULAR", "params": params})
    for k in keys_of("LADDER"):
        cid = f"LADDER:{k}"
        cage = extras.get(f"{cid}.cage")
        params = {"s_bottom": xp(cid, "elevation_bottom", "s_bottom", 0.0),
                  "s_top": xp(cid, "elevation_top", "s_top", round(tl_v, 1)),
                  "theta": xp(cid, "orientation", "theta", 0.0),
                  "radial_distance": xp(cid, "radial_distance", "radial_distance", round(shell_od / 2 + 200, 1),
                                        "DEFAULT.LADDER_CLEARANCE_200@1"),
                  "width": xp(cid, "width", "width", 600.0, "DEFAULT.LADDER_WIDTH@1",
                              f"{cid}: ancho no leído, 600 mm")}
        caged = cage is not None and str(cage[0]).strip().upper() not in ("", "NO", "FALSE", "0", "NONE")
        comps.append({"id": cid, "type": "LADDER", "kind": "CAGED" if caged else "UNCAGED", "params": params})
        if tank:
            b._issue("VALIDATION_WARNING", "INFO", cid, None,
                     "Escalera de tanque (suele ser helicoidal) simplificada como escalera vertical")

    # ---------------------------------------------------------------------------- frame
    fr["world"] = {"x": {"v": 0.0, "b": "DEFAULT", "rule": "FRAME.WORLD_XY_DEFAULT@1", "conf": 0},
                   "y": {"v": 0.0, "b": "DEFAULT", "rule": "FRAME.WORLD_XY_DEFAULT@1", "conf": 0},
                   "z": world_z or {"v": 0.0, "b": "DEFAULT", "rule": "FRAME.WORLD_Z_DEFAULT@1", "conf": 0},
                   "azimuth": {"v": 90.0 if horizontal else 0.0, "b": "DEFAULT", "rule": "FRAME.AZIMUTH_DEFAULT@1",
                               "conf": 0}}
    b._issue("DEFAULT_USED", "INFO", "frame", "world",
             "Sin plot plan: el equipo se coloca en el origen y con el rumbo por defecto")

    # ---------------------------------------------------------------------------- atributos
    attrs: dict[str, dict] = {}
    UNITS = {S.Pressure: ("barg", 1e-5), S.Temperature: ("degC", 1.0), S.Length: ("mm", 1000.0),
             S.Mass: ("kg", 1.0), S.Volume: ("m3", 1.0), S.Density: ("", 1.0)}

    def attr(group: str, name: str, path: str):
        t = b.flat.get(path)
        if t is None or (t.value is None and path not in prov):
            return
        u, k = next(((u, k) for c, (u, k) in UNITS.items() if isinstance(t, c)), ("", 1.0))
        if isinstance(t, S.Quantity) and t.si_value is not None:
            v = t.si_value * k
        else:
            v = t.value.value if hasattr(t.value, "value") else t.value
        if v is None:
            pv = prov.get(path)
            if pv and pv.drawing_state:
                attrs.setdefault(group, {})[name] = {"v": 0, "b": "DEFAULT", "rule": "DEFAULT.ATTRIBUTE_HOLD@1",
                                                     "conf": 0, "drawing_state": pv.drawing_state, "u": u,
                                                     "raw": pv.raw or ""}
            return
        pp = b.from_traced(path, f"attributes.{group}", name, value=v, fallback_src=[], si_scale=k)
        if pp is None:
            return
        pp["u"] = u
        pv = prov.get(path)
        if pv and pv.raw:
            pp["raw"] = str(pv.raw)
        attrs.setdefault(group, {})[name] = pp

    for name in ("code", "design_pressure", "test_pressure", "operating_pressure", "design_temperature",
                 "min_design_temperature", "corrosion_allowance", "material_shell", "material_heads",
                 "material_nozzles", "fluid", "joint_efficiency"):
        attr("design", name, f"design.{name}")
    mx = extras.get("attributes.design.mawp")
    if mx and mx[0] is not None:
        pp = b.read(mx[1], mx[0], "attributes.design", "mawp")
        pp["u"] = "barg"
        attrs.setdefault("design", {})["mawp"] = pp
    attr("capacity", "volume", "design.capacity")
    for name in ("empty", "operating", "test"):
        attr("weights", name, f"weights.{name}")
    # los avisos de atributos no llevan componente de modelo
    for i in b.issues:
        if (i.get("component") or "").startswith("attributes"):
            i["component"] = None

    for c in comps:
        ev = c.get("evidence")
        if ev and ev.get("src") and b._alert(ev["src"]):
            ev["data_alert"] = True
    _declash(comps, b)
    comps.sort(key=lambda c: (ORDER.index(c["type"]), natkey(c["id"].split(":", 1)[1])))
    # aviso DATA_ALERT por componente con datos no garantizados
    for c in comps:
        if any(isinstance(v, dict) and v.get("data_alert") for v in c["params"].values()) or \
                c.get("evidence", {}).get("data_alert"):
            b._issue("DATA_ALERT", "MINOR", c["id"], None,
                     f"{c['id']}: datos leídos de texto reparado u OCR, no garantizados: verificar")
    eq_cls = {S.EquipmentType.VERTICAL_VESSEL: "VERTICAL_VESSEL", S.EquipmentType.COLUMN: "COLUMN",
              S.EquipmentType.HORIZONTAL_VESSEL: "HORIZONTAL_VESSEL", S.EquipmentType.STORAGE_TANK: "TANK"}
    model = {"schema": "ga2model.model/1.0",
             "equipment": {"tag": em.tag_value, "rev": int(readings.get("rev") or 0),
                           "rev_label": f"rev{readings.get('rev')}", "family": "STATIC",
                           "class": eq_cls.get(em.etype, readings.get("class_seen") or "UNKNOWN"),
                           "profile_id": readings.get("profile_id") or "GENERIC",
                           "template": "tank" if tank else "vessel", "label_version": 1},
             "inputs": inputs, "frame": fr, "components": comps, "attributes": attrs,
             "issues": b.issues}
    return model
