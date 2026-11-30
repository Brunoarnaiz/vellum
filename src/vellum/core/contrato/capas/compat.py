"""Compatibilidad: JSON canónico (capa B) → EquipmentModel 1.1.0 de ``vellum.core.contrato.esquema``.

Mientras las fases 03 (inferencia) y 04 (motor IFC) leen EquipmentModel, este adaptador les da el mismo equipo
sin que cambien nada. Es una proyección: lo que EquipmentModel no sabe guardar (medidas de norma explícitas,
base de cada valor, alternativas) queda en el canónico, que sigue siendo la fuente.

Convenciones (las del canónico, §4.3 de json_canonico.md, traducidas a las de EquipmentModel):
* Vertical y tanque: s = cota desde la TL inferior / base de virola → elevation con datum BTL; θ desde el norte de
  planta, horario visto desde arriba (orientation_zero = 0, clockwise = true).
* Horizontal: s = estación desde la TL de START → elevation; θ = 0 arriba y horario mirando de START hacia END.
  La geometría del motor IFC dibuja +sinθ hacia +Y con clockwise = true; el canónico va hacia −Y (u(θ) = (0, −sin θ, cos θ)),
  así que aquí se declara clockwise = false. Lo comprueban los tests del motor IFC (fase 04).
* Proyección RADIAL: face_distance es del eje a la cara → projection con referencia AXIS.
* Boquilla AXIAL: radial_offset = r; projection = |face_s − s_tangent| (referencia TANGENT_LINE).
"""

from __future__ import annotations

from typing import Any

from vellum.core.contrato import esquema as S

_CLASS = {"VERTICAL_VESSEL": "vertical_vessel", "HORIZONTAL_VESSEL": "horizontal_vessel", "COLUMN": "column",
          "TANK": "storage_tank", "PUMP": "pump", "COMPRESSOR": "compressor"}
_HEAD = {"ELLIPSOIDAL": "ellipsoidal_2_1", "HEMISPHERICAL": "hemispherical", "TORISPHERICAL": "torispherical_asme",
         "CONICAL": "conical", "FLAT": "flat", "SPHERICAL_CAP": "dome_roof"}
_SUPPORT = {"SKIRT": "skirt", "LEGS": "legs", "SADDLE": "saddles", "LUGS": "lugs", "FLAT_BOTTOM": "flat_bottom"}
_METHOD_BY_READING = {"PDF_TEXT": S.Method.VECTOR_TEXT, "DECODED_TEXT": S.Method.VECTOR_TEXT, "OCR": S.Method.OCR,
                      "VISION": S.Method.VLM, "HUMAN": S.Method.MANUAL, "FILENAME": S.Method.INFERRED}
_METHOD_BY_BASIS = {"DERIVED": S.Method.COMPUTED, "STANDARD": S.Method.INFERRED, "INFERRED": S.Method.INFERRED,
                    "DEFAULT": S.Method.INFERRED}
_DESIGN = {"code": ("code", None), "design_pressure": ("design_pressure", "pressure"),
           "external_pressure": ("external_pressure", "pressure"), "operating_pressure": ("operating_pressure", "pressure"),
           "test_pressure": ("test_pressure", "pressure"), "design_temperature": ("design_temperature", "temperature"),
           "min_design_temperature": ("min_design_temperature", "temperature"),
           "operating_temperature": ("operating_temperature", "temperature"),
           "corrosion_allowance": ("corrosion_allowance", "length"), "material_shell": ("material_shell", None),
           "material_heads": ("material_heads", None), "fluid": ("fluid", None), "capacity": ("capacity", "volume")}
_UNIT = {"barg": "barg", "bara": "bara", "degC": "°C", "mm": "mm", "kg": "kg", "m3": "m3"}


class _Ctx:
    def __init__(self, model: dict, readings: dict | None):
        self.model = model
        self.rd = {r["rid"]: r for r in readings["readings"]} if readings else {}
        self.docs = {d["doc_id"]: d for d in readings["documents"]} if readings else {}

    def source(self, p: dict) -> S.Source | None:
        rids = [s for s in p.get("src", []) if s.startswith("r:") and s in self.rd]
        if not rids:
            return None
        r = self.rd[rids[0]]
        dtype = {"GA": "GA", "DATASHEET": "HDM", "ORIENTATION": "VESOR", "STRUCTURE": "ESTRUCTURA"}.get(
            self.docs.get(r["doc_id"], {}).get("doc_type"), "OTHER")
        box = S.Box(x0=r["bbox"][0], y0=r["bbox"][1], x1=r["bbox"][2], y1=r["bbox"][3]) if r.get("bbox") else None
        refs = []
        if r.get("ref") and r.get("ref_type"):
            refs.append(S.EvidenceRef(ref_type=r["ref_type"], ref_id=r["ref"], page_id=r.get("page_id"),
                                      preproc_version=r.get("preproc_version"), box=box,
                                      row=r.get("row") if r["ref_type"] == "TABLE_CELL" else None,
                                      col=r.get("col") if r["ref_type"] == "TABLE_CELL" else None))
        return S.Source(doc=r["doc_id"], doc_type=S.DocType(dtype), boxes=[box] if box else [], text=r.get("raw"),
                        refs=refs)

    def traced(self, cls, p: dict | None, unit: str | None = None, value: Any = None):
        if p is None:
            return cls()
        v = p["v"] if value is None else value
        b = p["b"]
        src = self.source(p)
        if b in ("READ", "RECONCILED", "HUMAN") and src is not None:
            rid = next(s for s in p["src"] if s in self.rd)
            method = _METHOD_BY_READING[self.rd[rid]["method"]]
            if self.rd[rid].get("ref_type") == "TABLE_CELL" and method == S.Method.VECTOR_TEXT:
                method = S.Method.TABLE
        else:
            method = _METHOD_BY_BASIS.get(b, S.Method.COMPUTED)
        kw: dict[str, Any] = {"confidence": float(p.get("conf", 0.5)), "method": method, "source": src,
                              "status": S.Status.CORRECTED if b == "HUMAN" else S.Status.DRAFT}
        reasons = []
        if p.get("drawing_state"):
            reasons.append(f"{p['drawing_state']} en el plano: valor por defecto")
        if b == "DEFAULT":
            reasons.append("valor por defecto (sin base)")
        if p.get("data_alert"):
            reasons.append("dato no garantizado (no viene de la ruta A)")
            kw["signals"] = {"data_alert": 1.0}
        if p.get("rule"):
            reasons.append(p["rule"])
        if reasons:
            kw["reason"] = " · ".join(reasons)
        if p.get("grade") and method in (S.Method.INFERRED, S.Method.COMPUTED) and v is not None:
            kw["inference"] = S.Inference(grade=p["grade"], rule_id=p.get("rule") or "UNSPECIFIED@0",
                                          inputs=[s for s in p.get("src", [])], p05=p.get("p05"), p95=p.get("p95"),
                                          alternatives=p.get("alternatives", {}))
        if cls in (S.Text,):
            v = None if v is None else str(v)
        if issubclass(cls, S.Quantity):
            return cls(value=float(v), unit=unit, **kw)
        if cls is S.Integer:
            return cls(value=int(round(v)), **kw)
        return cls(value=v, **kw)


def projection_losses(model: dict) -> list[str]:
    """Lo que EquipmentModel 1.1 no puede guardar y por tanto el motor actual no dibujará igual que el canónico.
    Vacío = la proyección es fiel. Sirve para avisar en la demo y para saber qué migrar primero en la fase 04."""
    out = []
    for c in model["components"]:
        p = c["params"]
        if c["type"] == "NOZZLE" and c.get("mount") == "RADIAL" and abs(p["offset"]["v"]) > 0.05:
            out.append(f"{c['id']}.offset = {p['offset']['v']:g} mm: EquipmentModel no tiene desplazamiento lateral")
        if c["type"] == "PLATFORM" and c["kind"] == "RECTANGULAR":
            out.append(f"{c['id']}: plataforma rectangular sin equivalente en EquipmentModel")
        if c["type"] in ("LADDER", "INTERNAL", "BODY", "BASEPLATE", "CASING", "DRIVER"):
            out.append(f"{c['id']}: {c['type']} sin equivalente en EquipmentModel")
        if c["type"] == "SUPPORT" and c["kind"] in ("LUGS", "FLAT_BOTTOM"):
            out.append(f"{c['id']}: soporte {c['kind']} solo como tipo, sin sus medidas")
    if any(c["type"] == "NOZZLE" for c in model["components"]):
        out.append("NOZZLE:*: medidas de brida y cuello del canónico (B16.5/B36.10) no pasan; el motor actual las recalcula")
    return out


def _comp(model: dict, prefix: str) -> list[dict]:
    return [c for c in model["components"] if c["type"] == prefix]


def _cuello_por_norma(p: dict) -> dict:
    """Diámetro exterior del cuello de una boquilla. Si salió de la tabla ASME B36.10M (regla STD.ASME_B36_10M) se
    recalcula con el NPS final, como en resolve.em_to_b: el juez de la fase 03 puede cambiar el NPS después y el
    derivado se quedaba con el anterior (47T05: NPS 12 con cuello de 42", 1067 mm, y G10 fallaba)."""
    neck = p["neck_outer_diameter"]
    nps = (p.get("nps") or {}).get("v")
    if nps is None or not str(neck.get("rule") or "").startswith("STD.ASME_B36_10M"):
        return neck
    from vellum.core.normas import tuberia as PIPE

    try:
        n = float(nps)
        od = PIPE.pipe_od(PIPE._norm_nps(n)) if PIPE.is_standard_nps(n) else round(n * 25.4 + 10, 1)
    except (TypeError, ValueError, KeyError):
        return neck
    if neck.get("v") is not None and abs(float(neck["v"]) - od) <= 1.0:
        return neck
    return {**neck, "v": od}


def to_equipment_model(model: dict, readings: dict | None = None) -> S.EquipmentModel:
    c = _Ctx(model, readings)
    eq, frame = model["equipment"], model["frame"]
    horizontal = frame.get("axis") == "HORIZONTAL"
    L = lambda p: c.traced(S.Length, p, "mm")  # noqa: E731
    A = lambda p: c.traced(S.Angle, p, "deg")  # noqa: E731

    m = S.EquipmentModel(
        schema_version=S.JSON_SCHEMA_VERSION,
        tag=S.Text(value=eq["tag"], confidence=1.0, method=S.Method.INFERRED, reason="equipment.tag del canónico"),
        rev=str(eq["rev"]),
        equipment_type=S.EquipmentTypeField(value=S.EquipmentType(_CLASS.get(eq["class"], "other")), confidence=1.0,
                                            method=S.Method.INFERRED, reason="equipment.class del canónico"),
        documents=[S.DocumentRef(doc=d["doc_id"], doc_type=S.DocType({"GA": "GA", "DATASHEET": "HDM",
                                                                       "ORIENTATION": "VESOR", "STRUCTURE": "ESTRUCTURA"}
                                                                      .get(d["doc_type"], "OTHER")),
                                 rev=None if d.get("rev") is None else str(d["rev"]))
                   for d in (readings or {}).get("documents", [])],
    )
    m.conventions.elevation_datum = S.ElevationDatumField(value=S.ElevationDatum.BTL, confidence=1.0,
                                                          method=S.Method.INFERRED, reason=f"frame.origin {frame['origin']}")
    m.conventions.orientation_zero = S.Angle(value=0.0, unit="deg", confidence=1.0, method=S.Method.INFERRED,
                                             reason=f"frame.theta_zero {frame.get('theta_zero')}")
    m.conventions.orientation_clockwise = S.Flag(value=not horizontal, confidence=1.0, method=S.Method.INFERRED,
                                                 reason="canónico: horizontales giran hacia −Y (ver compat.py)"
                                                 if horizontal else "horario visto desde arriba")
    m.conventions.projection_reference = S.ProjectionReferenceField(value=S.ProjectionReference.AXIS, confidence=1.0,
                                                                    method=S.Method.INFERRED, reason="face_distance")
    m.conventions.head_projection_reference = S.ProjectionReferenceField(
        value=S.ProjectionReference.TANGENT_LINE, confidence=1.0, method=S.Method.INFERRED, reason="|face_s - s_tangent|")

    # carcasa
    shells = _comp(model, "SHELL")
    if shells:
        first, last = shells[0]["params"], shells[-1]["params"]
        idp = first.get("inner_diameter") or first.get("inner_diameter_s0")
        m.shell.inside_diameter = L(idp)
        m.shell.thickness = L(first["thickness"])
        tl = {"v": last["s1"]["v"] - first["s0"]["v"], "b": "DERIVED",
              "src": [f"{shells[-1]['id']}.s1", f"{shells[0]['id']}.s0"], "rule": "GEO.TL_TL@1", "conf": 1.0}
        # El TL-TL calculado vale lo que valga el peor de sus dos extremos: si uno se infirió (o va por defecto), el
        # TL-TL también, con su grado y su confianza (antes salía COMPUTED con confianza 1 y la forma inventada pasaba).
        ends = [last["s1"], first["s0"]]
        tl["conf"] = min(float(e.get("conf", 1.0)) for e in ends)
        weak = [e for e in ends if e.get("b") in ("INFERRED", "STANDARD", "DEFAULT")]
        if weak:
            w = max(weak, key=lambda e: ("ABCD".find(e.get("grade") or "D"), e.get("b") == "DEFAULT"))
            tl.update(b=w["b"], **({"grade": w["grade"]} if w.get("grade") else {}),
                      rule=w.get("rule") or "GEO.TL_TL@1")
        m.shell.tangent_length = L(tl)
        if len(shells) > 1:
            for sh in shells:
                p = sh["params"]
                cone = sh["kind"] == "CONE"
                m.shell.sections.append(S.ShellSection(
                    kind=S.Text(value="cone" if cone else "cylinder"),
                    inside_diameter=L(p.get("inner_diameter_s0") if cone else p["inner_diameter"]),
                    inside_diameter_top=L(p["inner_diameter_s1"]) if cone else S.Length(),
                    thickness=L(p["thickness"]),
                    length=L({"v": p["s1"]["v"] - p["s0"]["v"], "b": "DERIVED", "src": [f"{sh['id']}.s1", f"{sh['id']}.s0"],
                              "rule": "GEO.SECTION_LENGTH@1", "conf": 1.0})))

    # fondos
    for h in _comp(model, "HEAD"):
        key = h["id"].split(":", 1)[1]
        p = h["params"]
        target = "bottom_head" if key in ("BOTTOM", "START") else "top_head"
        kind = _HEAD.get(h["kind"], "flat")
        if key == "ROOF" and h["kind"] == "CONICAL":
            kind = "cone_roof"
        head = S.Head(type=S.HeadTypeField(value=S.HeadType(kind), confidence=h.get("evidence", {}).get("conf", 0.9),
                                           method=S.Method.VECTOR_TEXT, source=c.source(h.get("evidence", {}))),
                      thickness=L(p["thickness"]),
                      depth=L(p.get("depth")) if p.get("depth") else S.Length(),
                      straight_flange=L(p.get("straight_flange")) if p.get("straight_flange") else S.Length(),
                      crown_radius=L(p.get("crown_radius")) if p.get("crown_radius") else S.Length(),
                      knuckle_radius=L(p.get("knuckle_radius")) if p.get("knuckle_radius") else S.Length())
        setattr(m, target, head)

    # soporte
    sups = _comp(model, "SUPPORT")
    if sups:
        kinds = {s["kind"] for s in sups}
        main = "SADDLE" if "SADDLE" in kinds else sorted(kinds)[0]
        m.support.type = S.SupportTypeField(value=S.SupportType(_SUPPORT[main]), confidence=1.0, method=S.Method.VECTOR_TEXT,
                                            source=c.source(sups[0].get("evidence", {})))
        for s in sups:
            p = s["params"]
            if s["kind"] == "SKIRT":
                # Sin cota de arriba la altura queda vacía (nada inventado): el motor pone su supuesto y lo anota.
                top, base = p.get("s_top") or {}, p.get("s_base") or {}
                od_p = p.get("outer_diameter_top") or p.get("outer_diameter")
                brod_p = p.get("base_ring_outer_diameter") or p.get("base_ring_od")
                brid_p = p.get("base_ring_inner_diameter") or p.get("base_ring_id")
                m.support.skirt = S.Skirt(
                    height=(L({**base, "v": top["v"] - base["v"]})
                            if top.get("v") is not None and base.get("v") is not None else S.Length()),
                    outside_diameter=L(od_p) if od_p else S.Length(),
                    thickness=L(p["thickness"]) if p.get("thickness") else S.Length(),
                    base_ring_od=L(brod_p) if brod_p else S.Length(),
                    base_ring_id=L(brid_p) if brid_p else S.Length(),
                    base_ring_thickness=L(p["base_ring_thickness"]) if p.get("base_ring_thickness") else S.Length(),
                    bolt_circle=L(p["anchor_circle_diameter"]) if p.get("anchor_circle_diameter") else S.Length(),
                    bolt_count=c.traced(S.Integer, p["anchor_count"]) if p.get("anchor_count") else S.Integer())
            elif s["kind"] == "LEGS":
                m.support.legs = S.Legs(count=c.traced(S.Integer, p["count"]),
                                        height=L({**p["s_base"], "v": p["s_top"]["v"] - p["s_base"]["v"]}),
                                        size=L(p["section_width"]), profile=S.Text(value=p["section"]["v"].lower()),
                                        circle_diameter=L(p["pitch_diameter"]), start_orientation=A(p["theta_first"]))
            elif s["kind"] == "FLAT_BOTTOM" and not any(h["id"] in ("HEAD:BOTTOM", "HEAD:START")
                                                        for h in _comp(model, "HEAD")):
                # tanque: en el canónico el fondo plano es un soporte; el motor actual lo dibuja como fondo inferior
                m.bottom_head = S.Head(type=S.HeadTypeField(value=S.HeadType.FLAT, confidence=1.0,
                                                            method=S.Method.VECTOR_TEXT,
                                                            source=c.source(s.get("evidence", {})),
                                                            reason="SUPPORT:FLAT_BOTTOM del canónico"),
                                       thickness=L(p["thickness"]),
                                       depth=S.Length(value=0.0, unit="mm", confidence=1.0, method=S.Method.COMPUTED,
                                                      reason="fondo plano"))
        saddles = [s for s in sups if s["kind"] == "SADDLE"]
        if saddles:
            p0 = saddles[0]["params"]
            m.support.saddles = S.Saddles(count=S.Integer(value=len(saddles), confidence=1.0, method=S.Method.COMPUTED),
                                          positions=[L(s["params"]["s_center"]) for s in saddles],
                                          axis_height=L(p0["axis_height"]), width=L(p0["width"]),
                                          base_length=L(p0["base_plate_length"]), contact_angle=A(p0["contact_angle"]))

    # boquillas
    heads = {h["id"]: h for h in _comp(model, "HEAD")}
    for n in _comp(model, "NOZZLE"):
        p, mark = n["params"], n["id"].split(":", 1)[1]
        # Norma de la brida: solo se da por COMPUTED si el canónico la trae; si falta o es nula, el Nozzle se queda con
        # el valor por defecto del contrato 1.1 (ASME como INFERRED, 0.8), no con un ASME/PN con confianza 1.
        rsys = (p.get("rating_system") or {}).get("v")
        norma = ({"rating_system": S.Text(value="ASME" if str(rsys).upper().startswith("ASME") else "PN",
                                          confidence=1.0, method=S.Method.COMPUTED)} if rsys else {})
        noz = S.Nozzle(mark=S.Text(value=mark, confidence=1.0, method=S.Method.VECTOR_TEXT,
                                   source=c.source(n.get("evidence", {}))),
                       size=c.traced(S.Quantity, p["nps"], "in"),
                       size_system=S.Text(value="NPS", confidence=1.0, method=S.Method.COMPUTED),
                       rating=c.traced(S.Integer, p["rating_class"]),
                       **norma,
                       facing=c.traced(S.Text, p["facing"]), flange_type=c.traced(S.Text, p["flange_type"]),
                       schedule=c.traced(S.Text, p["schedule"]) if p.get("schedule") else S.Text(),
                       service=c.traced(S.Text, p["service"]) if p.get("service") else S.Text(),
                       neck_outside_diameter=L(_cuello_por_norma(p)) if p.get("neck_outer_diameter") else S.Length())
        if n["mount"] == "RADIAL":
            noz.location = S.NozzleLocationField(value=S.NozzleLocation.SHELL)
            noz.direction = S.NozzleDirectionField(value=S.NozzleDirection.RADIAL)
            noz.elevation, noz.orientation, noz.projection = L(p["s"]), A(p["theta"]), L(p["face_distance"])
        elif n["mount"] == "AXIAL":
            host = heads.get(n.get("host") or "", {})
            hk = (n.get("host") or "").split(":")[-1]
            noz.location = S.NozzleLocationField(value=S.NozzleLocation.BOTTOM_HEAD if hk in ("BOTTOM", "START")
                                                 else S.NozzleLocation.ROOF if hk == "ROOF" else S.NozzleLocation.TOP_HEAD)
            noz.direction = S.NozzleDirectionField(value=S.NozzleDirection.AXIAL)
            noz.radial_offset, noz.orientation, noz.elevation = L(p["r"]), A(p["theta"]), L(p["face_s"])
            if host:
                st = host["params"]["s_tangent"]["v"]
                noz.projection = L({**p["face_s"], "v": abs(p["face_s"]["v"] - st), "b": "DERIVED",
                                    "src": [f"{n['id']}.face_s", f"{host['id']}.s_tangent"], "rule": "COMPAT.HEAD_PROJECTION@1"})
        else:  # CARTESIAN
            noz.location = S.NozzleLocationField(value=S.NozzleLocation.CASING)
            noz.direction = S.NozzleDirectionField(value=S.NozzleDirection.CUSTOM)
            noz.position_x, noz.position_y, noz.elevation = L(p["x"]), L(p["y"]), L(p["z"])
            noz.direction_vector = [p["dir_x"]["v"], p["dir_y"]["v"], p["dir_z"]["v"]]
        m.nozzles.append(noz)

    # plataformas circulares (las rectangulares y las escaleras no tienen sitio en EquipmentModel: siguen en el canónico)
    for pl in _comp(model, "PLATFORM"):
        if pl["kind"] == "CIRCULAR":
            p = pl["params"]
            m.platforms.append(S.Platform(elevation=L(p["s"]), orientation_from=A(p["theta_start"]),
                                          orientation_to=A(p["theta_end"]), width=L(p["width"])))

    # atributos
    attrs = model.get("attributes") or {}
    for k, p in (attrs.get("design") or {}).items():
        if k in _DESIGN:
            name, dim = _DESIGN[k]
            cls = {"pressure": S.Pressure, "temperature": S.Temperature, "length": S.Length, "volume": S.Volume,
                   None: S.Text}[dim]
            setattr(m.design, name, c.traced(cls, p, _UNIT.get(p.get("u"))) if dim else c.traced(S.Text, p))
    for k, p in (attrs.get("weights") or {}).items():
        if k in ("empty", "operating", "test", "shipping"):
            setattr(m.weights, k, c.traced(S.Mass, p, "kg"))
    inputs = model.get("inputs") or {}
    m.extraction = S.ExtractionMeta(pipeline_version=inputs.get("resolver_version") or "",
                                    run_id=",".join(inputs.get("extraction_ids") or []),
                                    created_at=inputs.get("as_of"))
    return m
