"""Orientaciones escritas en las plantas (rótulos 0°/90°/180°/270°) y el marco de cada planta.

Parte de ``vellum.fase02_extraccion.determinista`` (viene de ``extract/deterministic.py``)."""
from __future__ import annotations

import math

from .vocabulario import HOLD_RE
from .texto import angle_of
from .pagina import center, px
from .lecturas import Readings
from .cotas import _marks_in


# ------------------------------------------------------------------ orientaciones escritas
def _plan_frames(spans: list[dict]) -> list[tuple[float, float, float, float, float]]:
    """Plantas por sus rótulos cardinales. Regla 3: el 180° de una planta está alineado en vertical con su 0° (hay
    columnas con una planta por tramo y rótulos de varias plantas en la misma hoja); si falta, el marco sale del 90°."""
    card = {a: [s for s in spans if angle_of(s["text"]) == a] for a in (0, 90, 180, 270)}
    frames = []
    for z in card[0]:
        zc = center(z["bbox_pt"])
        opp = [(math.dist(zc, center(o["bbox_pt"])), center(o["bbox_pt"])) for o in card[180]
               if center(o["bbox_pt"])[1] > zc[1] and abs(center(o["bbox_pt"])[0] - zc[0]) < 0.2 * abs(center(o["bbox_pt"])[1] - zc[1])]
        opp = [o for o in opp if px(60) < o[0] < px(900)]
        if opp:
            d, oc = min(opp)
            cx, cy, r = (zc[0] + oc[0]) / 2, (zc[1] + oc[1]) / 2, d / 2
        else:   # sin 180°: el centro está a la altura del 90° y bajo el 0°
            q90 = [center(s["bbox_pt"]) for s in card[90] if center(s["bbox_pt"])[1] > zc[1] + px(30)
                   and px(30) < center(s["bbox_pt"])[0] - zc[0] < px(600) and abs((center(s["bbox_pt"])[0] - zc[0]) - (center(s["bbox_pt"])[1] - zc[1])) < 0.35 * (center(s["bbox_pt"])[1] - zc[1])]
            if not q90:
                continue
            qc = min(q90, key=lambda q: math.dist(q, zc))
            cx, cy, r = zc[0], qc[1], qc[1] - zc[1]
        q = [center(s["bbox_pt"]) for s in card[90] if abs(math.dist(center(s["bbox_pt"]), (cx, cy)) - r) < 0.4 * r]
        if not q:
            continue
        a0 = math.atan2(zc[0] - cx, -(zc[1] - cy))
        a90 = math.atan2(q[0][0] - cx, -(q[0][1] - cy))
        frames.append((cx, cy, r, a0, 1.0 if ((a90 - a0) % (2 * math.pi)) < math.pi else -1.0, z))
    return frames


def _angle_groups(R: Readings, inside: list[dict], known: set[str], done: set[str], angles: list[dict],
                  frame: tuple[float, float, float, float], datum: str | None) -> int:
    """Un ángulo para un grupo de marcas: «270º M6 M1», «150° L9 L10». Las marcas que siguen al ángulo en su misma
    línea, del mismo lado y en cadena (sin huecos), comparten el ángulo; la regla de la marca más cercana solo se lo
    daba a la primera. Se exige además que la posición dibujada de cada marca en la planta no lo contradiga."""
    cx, cy, a0, sense = frame
    n = 0
    for a in angles:
        if a not in inside:
            continue
        val = angle_of(a["text"])
        ax, ay = center(a["bbox_pt"])
        geo_a = math.degrees(sense * (math.atan2(ax - cx, -(ay - cy)) - a0)) % 360
        if min(abs(val - geo_a), 360 - abs(val - geo_a)) > 30:
            continue                                   # el rótulo no está dibujado hacia su ángulo: no es de esta planta
        h = a["bbox_pt"]["y1"] - a["bbox_pt"]["y0"]
        row = sorted((s for s in inside if s is not a and _marks_in(s, known)
                      and abs(center(s["bbox_pt"])[1] - ay) < max(px(4), 0.6 * h)),
                     key=lambda s: abs(center(s["bbox_pt"])[0] - ax))
        for side in (1, -1):
            edge = a["bbox_pt"]["x1"] if side > 0 else a["bbox_pt"]["x0"]
            for s in (q for q in row if (center(q["bbox_pt"])[0] - ax) * side > 0):
                gap = (s["bbox_pt"]["x0"] - edge) if side > 0 else (edge - s["bbox_pt"]["x1"])
                if gap > px(30):
                    break                              # hueco: ya no es el grupo de este ángulo
                edge = s["bbox_pt"]["x1"] if side > 0 else s["bbox_pt"]["x0"]
                sx, sy = center(s["bbox_pt"])
                geo = math.degrees(sense * (math.atan2(sx - cx, -(sy - cy)) - a0)) % 360
                if min(abs(val - geo), 360 - abs(val - geo)) > 30:
                    continue
                for m in _marks_in(s, known):
                    if m in done:
                        continue
                    R.add("NOZZLE", m, "orientation", value=val % 360, unit="deg", datum=datum,
                          raw=f"{a['text']} {s['text']}", span=a, conf=0.8,
                          note="grupo de marcas con un solo ángulo escrito")
                    done.add(m)
                    n += 1
    return n


def _orientations(R: Readings, spans: list[dict], known: set[str], horizontal: bool) -> None:
    angles = [s for s in spans if angle_of(s["text"]) is not None]
    done: set[str] = set()
    for i, (cx, cy, r, a0, sense, zero) in enumerate(_plan_frames(spans), 1):
        datum = None if horizontal else ("NORTE_HORARIO" if sense > 0 else "NORTE_ANTIHORARIO")
        inside = [s for s in spans if math.dist(center(s["bbox_pt"]), (cx, cy)) < 1.3 * r]
        mark_spans = [s for s in inside if _marks_in(s, known)]
        # Marco de la planta y posición de cada marca, tal como están dibujados (coordenadas de página, pt). Con esto
        # la inferencia calcula por geometría las orientaciones que el plano no escribe (eso es deducción, no lectura).
        plan = f"PLAN-{zero['page_id'].rsplit('_', 2)[-2]}-{i}"
        note = "marco de planta por sus rótulos cardinales; ángulo del 0° medido en la página desde arriba, horario"
        for fld, val, unit in (("plan_center_x", round(cx, 1), "pt"), ("plan_center_y", round(cy, 1), "pt"),
                               ("plan_radius", round(r, 1), "pt"), ("plan_zero_angle", round(math.degrees(a0) % 360, 2), "deg")):
            R.add("DRAWING", plan, fld, value=val, unit=unit, span=zero, raw=zero["text"], conf=0.8, note=note)
        R.add("DRAWING", plan, "plan_sense", text="CW" if sense > 0 else "CCW", span=zero, raw="0°→90°", conf=0.8,
              note="sentido de los ángulos en la planta: CW = horario en la página")
        for s in mark_spans:
            mx, my = center(s["bbox_pt"])
            for m in _marks_in(s, known):
                R.add("NOZZLE", m, "plan_x", value=round(mx, 1), unit="pt", span=s, conf=0.8, note=f"posición en {plan}")
                R.add("NOZZLE", m, "plan_y", value=round(my, 1), unit="pt", span=s, conf=0.8, note=f"posición en {plan}")
        found = 0
        for s in inside:
            for m in _marks_in(s, known):
                if m in done:
                    continue
                sx, sy = center(s["bbox_pt"])
                geo = math.degrees(sense * (math.atan2(sx - cx, -(sy - cy)) - a0)) % 360
                near = [(math.dist(center(a["bbox_pt"]), (sx, sy)), angle_of(a["text"]), a) for a in angles]
                near = [n for n in near if n[0] < px(60) and min(abs(n[1] - geo), 360 - abs(n[1] - geo)) < 20]
                # el ángulo tiene que ser de esta marca: es la más cercana al rótulo, o empata con la más cercana
                # (A1 y A2 junto al mismo «180º» → las dos)
                def mine(n):
                    ac = center(n[2]["bbox_pt"])
                    dmin = min(math.dist(center(q["bbox_pt"]), ac) for q in mark_spans)
                    return math.dist(center(s["bbox_pt"]), ac) <= dmin * 1.15 + 2
                near = [n for n in near if mine(n)]
                if near:
                    _, val, a = min(near, key=lambda n: n[0])
                    R.add("NOZZLE", m, "orientation", value=val % 360, unit="deg", datum=datum,
                          raw=f"{s['text']} {a['text']}", span=a, conf=0.85)
                    done.add(m)
                    found += 1
        # los grupos se rotulan a menudo por fuera del círculo de la planta: se miran hasta 1,8 radios (con las dos
        # comprobaciones de posición de _angle_groups, que evitan coger los de una planta vecina)
        wide = [s for s in spans if math.dist(center(s["bbox_pt"]), (cx, cy)) < 1.8 * r]
        found += _angle_groups(R, wide, known, done, angles, (cx, cy, a0, sense), datum)
        holds = [s for s in spans if HOLD_RE.search(s["text"]) and math.dist(center(s["bbox_pt"]), (cx, cy)) < 1.6 * r]
        if not found and holds:
            for m in sorted(known - done):
                R.add("NOZZLE", m, "orientation", state="HOLD", span=holds[0], conf=0.7,
                      note=f"planta sin boquillas: «{holds[0]['text']}»")
                done.add(m)
    if done:
        R.trace.append(f"{len(done)} orientaciones (escritas u HOLD)")
