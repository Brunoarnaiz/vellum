"""Evaluación del JSON crudo frente a una verdad leída a mano de los planos (<verdad>/<TAG>_revN.json).

Por cada dato de la verdad:
* cobertura = el extractor emitió al menos una lectura con estado VALUE (o HOLD si la verdad dice HOLD);
* acierto = alguna de esas lecturas coincide (longitudes ±5 mm, ángulos ±2°, tamaños y ratings exactos, tipos de fondo
  normalizados).
Además cuenta las marcas de boquilla que el extractor ve y la verdad no tiene (posibles falsos positivos).

Las elevaciones se comparan tal cual: en la verdad van desde la TL de referencia (BTL o TL izquierda) y el extractor
las emite como vienen en el plano. Si el plano mide desde otro datum, la diferencia sale aquí y la corrige la
inferencia (que es la que convierte datums); por eso el informe dice también el datum que leyó el extractor.

Viene de hack-tc03: ``extract/evaluate.py``. Lee las extracciones vigentes del almacén; la verdad y sus
correcciones (``correcciones.json``, junto a los JSON de la verdad) viven fuera de git.
"""

from __future__ import annotations

import json
import os
import re
from collections import defaultdict
from pathlib import Path

from vellum.core.almacen import Almacen

from .extraccion import vigentes

HEAD = {"eliptica_2_1": "ELLIPSOIDAL_2_1", "hemisferica": "HEMISPHERICAL", "torisferica_asme": "TORISPHERICAL",
        "torisferica": "TORISPHERICAL", "klopper": "KLOPPER", "korbbogen": "KORBBOGEN", "plana": "FLAT",
        "conica": "CONE_ROOF", "domo": "DOME_ROOF"}
FIELDS = ["size", "rating", "elevation", "orientation"]


def _v(c):
    return c.get("valor") if isinstance(c, dict) else c


def _esp(c):
    return c.get("especial") if isinstance(c, dict) else None


def truth_of(path: Path) -> dict:
    j = json.loads(path.read_text(encoding="utf-8"))
    t: dict = {"nozzles": {}, "shell_id": None, "tl_tl": None, "heads": []}
    for b in j.get("boquillas", []):
        mark = re.sub(r"[^A-Z0-9]", "", b["marca"].upper())
        m = re.match(r"([A-Z]+)0*(\d+)([A-Z]?)$", mark)
        mark = f"{m.group(1)}{int(m.group(2))}{m.group(3)}" if m else mark
        pos = b.get("posicion", {})
        t["nozzles"][mark] = {"size": _v(b.get("tamano")), "rating": _v(b.get("clase")),
                              "elevation": _v(pos.get("elevacion")), "orientation": _v(pos.get("orientacion_deg")),
                              "hold": {k: _esp(pos.get(k)) for k in ("elevacion", "orientacion_deg")}}
    g = j.get("geometria", {})
    if g.get("virolas"):
        t["shell_id"] = _v(g["virolas"][0]["d_int"])
    t["tl_tl"] = _v(g.get("longitud_tl_tl"))
    t["heads"] = sorted({HEAD.get(_v(x["tipo"]), _v(x["tipo"])) for x in g.get("tapas", [])})
    return corrected(path.stem, t, path.parent / "correcciones.json")


# La verdad sale de planos reales: vive fuera de git, en VELLUM_DATOS/verdad (por defecto data/verdad), con los
# JSON de ga2ifc/ejemplos (<TAG>_revN.json) y sus correcciones comprobadas contra el GA (correcciones.json).
TRUTH_DIR = Path(os.environ.get("VELLUM_DATOS") or "data") / "verdad"
CORRECTIONS = TRUTH_DIR / "correcciones.json"


def corrected(key: str, t: dict, corrections: Path = CORRECTIONS) -> dict:
    """Aplica correcciones.json (errores de la verdad de ga2ifc comprobados contra el GA)."""
    c = json.loads(corrections.read_text(encoding="utf-8")).get(key) if corrections.exists() else None
    if not c:
        return t
    t["corregida"] = c.get("motivo", True)
    if c.get("reemplaza_boquillas"):
        t["nozzles"] = {}
    for mark, vals in c.get("boquillas", {}).items():
        n = t["nozzles"].setdefault(mark, {"size": None, "rating": None, "elevation": None, "orientation": None,
                                           "hold": {"elevacion": None, "orientacion_deg": None}})
        n.update({k: v for k, v in vals.items() if k in FIELDS})
    g = c.get("geometria", {})
    t["shell_id"] = g.get("shell_id", t["shell_id"])
    t["tl_tl"] = g.get("tl_tl", t["tl_tl"])
    return t


def _ok(field: str, read: float | str | None, truth) -> bool:
    if read is None or truth is None:
        return False
    if field in ("size", "rating"):
        return abs(float(read) - float(truth)) < 1e-6
    if field == "orientation":
        d = abs(float(read) - float(truth)) % 360
        return min(d, 360 - d) <= 2.0
    return abs(float(read) - float(truth)) <= 5.0


def score(payload: dict, truth: dict) -> dict:
    reads = defaultdict(list)
    for r in payload["readings"]:
        reads[(r["entity"], r["key"], r["field"])].append(r)
    res = {f: {"total": 0, "cubiertos": 0, "aciertos": 0, "fallos": []} for f in FIELDS + ["shell_id", "tl_tl", "heads"]}
    for mark, tv in truth["nozzles"].items():
        for f in FIELDS:
            if tv[f] is None and not tv["hold"].get({"elevation": "elevacion", "orientation": "orientacion_deg"}.get(f, "")):
                continue
            res[f]["total"] += 1
            rs = [r for r in reads.get(("NOZZLE", mark, f), []) if r["state"] in ("VALUE", "HOLD")]
            if not rs:
                continue
            res[f]["cubiertos"] += 1
            if any(_ok(f, r["value"], tv[f]) or (r["state"] == "HOLD" and tv[f] is None) for r in rs):
                res[f]["aciertos"] += 1
            else:
                res[f]["fallos"].append(f"{mark}: leído {[r['value'] for r in rs][:3]} (datum {rs[0].get('datum')}), verdad {tv[f]}")
    for f, key, fld in (("shell_id", "SHELL", "inner_diameter"), ("tl_tl", "SHELL", "tangent_length")):
        tv = truth[f]
        if tv is None:
            continue
        res[f]["total"] = 1
        rs = reads.get((key, "SHELL", fld), []) or reads.get((key, "SHELL", "height"), [])
        if rs:
            res[f]["cubiertos"] = 1
            if any(_ok("length", r["value"], tv) for r in rs):
                res[f]["aciertos"] = 1
            else:
                res[f]["fallos"].append(f"leído {[r['value'] for r in rs]}, verdad {tv}")
    heads_read = sorted({r["text"] for r in payload["readings"] if r["entity"] == "HEAD" and r["field"] == "type" and r["text"]})
    if truth["heads"]:
        res["heads"]["total"] = 1
        if heads_read:
            res["heads"]["cubiertos"] = 1
            if set(heads_read) <= set(truth["heads"]) or set(truth["heads"]) <= set(heads_read):
                res["heads"]["aciertos"] = 1
            else:
                res["heads"]["fallos"].append(f"leído {heads_read}, verdad {truth['heads']}")
    seen = {r["key"] for r in payload["readings"] if r["entity"] == "NOZZLE"}
    res["marcas"] = {"verdad": len(truth["nozzles"]), "vistas": len(seen), "comunes": len(seen & set(truth["nozzles"])),
                     "extra": sorted(seen - set(truth["nozzles"]))}
    return res


STD_NPS = {0.5, 0.75, 1, 1.25, 1.5, 2, 2.5, 3, 3.5, 4, 5, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24, 26, 28, 30, 32, 34,
           36, 38, 40, 42, 44, 46, 48, 50, 52, 54, 56, 58, 60}
STD_CLASS = {75, 125, 150, 250, 300, 400, 600, 900, 1500, 2500}
FIELDS_HO = ["size", "rating", "elevation", "orientation"]


def _values(payload: dict) -> dict:
    """(marca, campo) → lista de (valor, documento) de las lecturas VALUE de boquilla."""
    out = defaultdict(list)
    for r in payload["readings"]:
        if r["entity"] == "NOZZLE" and r["state"] == "VALUE" and r["field"] in FIELDS_HO and r["value"] is not None:
            out[(r["key"], r["field"])].append((r["value"], r["doc_id"]))
    return out


def _same(f: str, a: float, b: float) -> bool:
    return _ok(f, a, b)


def holdout_report(db: Almacen, holdout: list[str]) -> list[str]:
    """Indicadores sin verdad (equipos reservados: no se usan para ajustar reglas)."""
    ex = {(e["tag"], e["rev"]): e for e in vigentes(db, holdout)}
    lines = ["", "## Equipos reservados (sin verdad; no se usan para ajustar)", "",
             "| Equipo | Marcas | Con tamaño | Con rating | Con elevación | Con orientación | rev1↔rev2 iguales | GA↔HDM iguales | Plausibles | Obligatorios que faltan |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    tot = defaultdict(lambda: [0, 0])
    for tag in holdout:
        revs = sorted(r for t, r in ex if t == tag)
        if not revs:
            continue
        e = ex[(tag, revs[-1])]
        vals = _values(e["payload"])
        marks = {r["key"] for r in e["payload"]["readings"] if r["entity"] == "NOZZLE" and r["field"] == "mark"}
        cov = {f: sum(1 for m in marks if (m, f) in vals) for f in FIELDS_HO}
        # rev1 ↔ rev2: misma marca y campo en las dos revisiones
        agree = [0, 0]
        if len(revs) > 1:
            v1 = _values(ex[(tag, revs[0])]["payload"])
            for k, xs in vals.items():
                if k in v1:
                    agree[1] += 1
                    agree[0] += any(_same(k[1], a, b) for a, _ in xs for b, _ in v1[k])
        # GA ↔ HDM: el mismo dato leído en dos documentos
        cross = [0, 0]
        for (m, f), xs in vals.items():
            docs = {d for _, d in xs}
            if f in ("size", "rating") and len(docs) > 1:
                cross[1] += 1
                firsts = {}
                for v, d in xs:
                    firsts.setdefault(d, v)
                cross[0] += len({float(v) for v in firsts.values()}) == 1
        plaus = [0, 0]
        for (m, f), xs in vals.items():
            for v, _ in xs:
                if f in ("size", "rating", "orientation"):
                    plaus[1] += 1
                    plaus[0] += (v in STD_NPS or v > 60) if f == "size" else (v in STD_CLASS) if f == "rating" else (0 <= v < 360)
        for k, a in (("agree", agree), ("cross", cross), ("plaus", plaus)):
            tot[k][0] += a[0]
            tot[k][1] += a[1]
        n = len(marks)
        pct = lambda a, b: f"{100 * a / b:.0f} %" if b else "—"  # noqa: E731
        lines.append(f"| {tag} rev{revs[-1]} | {n} | {pct(cov['size'], n)} | {pct(cov['rating'], n)} | "
                     f"{pct(cov['elevation'], n)} | {pct(cov['orientation'], n)} | {pct(*agree)} ({agree[1]}) | "
                     f"{pct(*cross)} ({cross[1]}) | {pct(*plaus)} | {e['n_required_missing']} |")
    pct = lambda a, b: f"{100 * a / b:.0f} %" if b else "—"  # noqa: E731
    lines += ["", f"Total: rev1↔rev2 iguales {pct(*tot['agree'])} de {tot['agree'][1]} · GA↔HDM iguales "
                  f"{pct(*tot['cross'])} de {tot['cross'][1]} · plausibles {pct(*tot['plaus'])} de {tot['plaus'][1]}",
              "", "rev1↔rev2 no es una verdad: una diferencia puede ser un cambio real de revisión. Sirve para detectar "
                  "lecturas inestables."]
    return lines


def evaluate_store(db: Almacen, truth_dir: Path = TRUTH_DIR) -> str:
    rows = []
    agg = {f: [0, 0, 0] for f in FIELDS + ["shell_id", "tl_tl", "heads"]}
    lines = ["# Evaluación del extractor determinista", "",
             "## Equipos de ajuste, frente a la verdad de ga2ifc (con ellos se afinan las reglas: cifras optimistas)", "",
             "La verdad de 47T05 rev1 y KX-V-0016 rev1 va corregida contra el GA (verdad/correcciones.json).", ""]
    for ex in sorted(vigentes(db), key=lambda e: (e["tag"], e["rev"])):
        p = truth_dir / f"{ex['tag']}_rev{ex['rev']}.json"
        if not p.exists():
            continue
        s = score(ex["payload"], truth_of(p))
        rows.append((ex, s))
        for f in agg:
            agg[f][0] += s[f]["total"]
            agg[f][1] += s[f]["cubiertos"]
            agg[f][2] += s[f]["aciertos"]
    pct = lambda a, b: f"{100 * a / b:.0f} %" if b else "—"  # noqa: E731
    lines += ["| Dato | Total | Leídos (cobertura) | Correctos (sobre total) | Correctos (sobre leídos) |", "|---|---|---|---|---|"]
    names = {"size": "Boquilla · tamaño", "rating": "Boquilla · rating", "elevation": "Boquilla · elevación",
             "orientation": "Boquilla · orientación", "shell_id": "Diámetro interior", "tl_tl": "TL-TL / altura",
             "heads": "Tipo de fondos"}
    for f, (t, c, a) in agg.items():
        lines.append(f"| {names[f]} | {t} | {c} ({pct(c, t)}) | {a} ({pct(a, t)}) | {pct(a, c)} |")
    for ex, s in rows:
        m = s["marcas"]
        lines += ["", f"## {ex['tag']} rev{ex['rev']} · {ex['n_fields']} lecturas · faltan {ex['n_required_missing']} obligatorios",
                  f"Marcas: verdad {m['verdad']}, vistas {m['vistas']}, comunes {m['comunes']}, extra {m['extra'][:12]}"]
        for f in agg:
            x = s[f]
            if x["total"]:
                lines.append(f"- {names[f]}: {x['aciertos']}/{x['total']} correctos, {x['cubiertos']} leídos"
                             + (f" · fallos: {'; '.join(x['fallos'][:4])}" if x["fallos"] else ""))
    lines += holdout_report(db, HOLDOUT)
    seen = holdout_report(db, SEEN)
    seen[1] = "## Equipos mirados para corregir reglas (ya no son reservados; sin verdad)"
    lines += seen
    lines += ["", "## Verdad corregida (comprobada contra el plano; verdad/correcciones.json)", "",
              "- KX-V-0016 rev1, L3 y L4: la tabla del GA dice `L1-6 · 6 · 3\"`; ga2ifc decía 2\".",
              "- 47T05 rev1: rehecha entera desde la tabla de tubuladuras del GA (ga2ifc tenía tamaños «inferido» y"
              " alturas de otro datum). Alturas: «height over LP (JPM), mm from UK of annular ring». N5 fuera (sin fila"
              " en la tabla). Diámetro Ø20000 y altura de cilindro 23400 («ø20,0m x 23,4m»)."]
    return "\n".join(lines)


# Equipos de ajuste: los que tienen verdad en ga2ifc y con los que se afinan las reglas.
# Reservados: nunca se miran para ajustar; solo se miden con indicadores sin verdad.
TUNING = ["KX-C-0001", "KX-V-0016", "30V07", "47T05"]
HOLDOUT = ["KX-C-0003", "KX-C-0008", "31V07", "KP-T-710"]
# Mirados para corregir reglas el 26-11 (elevaciones): ya no cuentan como reservados.
SEEN = ["KU-V-110", "KW-C-0001"]
