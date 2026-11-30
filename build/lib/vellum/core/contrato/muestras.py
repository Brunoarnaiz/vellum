"""Equipos de muestra sintéticos (no son datos del reto).

Sirven para tests, para la demo sin datos y como rev1 del generador de
revisiones sintéticas. Cada valor lleva una fuente ficticia (documento,
página, caja, ids de palabra) para ejercitar la trazabilidad.
"""
from __future__ import annotations

import itertools
from typing import Callable

from vellum.core.contrato import esquema as S
from vellum.core.contrato.esquema import (DocType, ElevationDatum, EquipmentModel, EquipmentType, HeadType, Method, NozzleDirection,
                     NozzleLocation, SupportType)


class _Src:
    """Genera fuentes ficticias con ids de palabra y cajas crecientes."""

    def __init__(self, doc: str, doc_type: DocType = DocType.GA, rev: str = "A"):
        self.doc, self.doc_type, self.rev = doc, doc_type, rev
        self._ids = itertools.count(1)
        self._y = itertools.count(0)

    def __call__(self, txt: str, page: int = 1) -> S.Source:
        wid = next(self._ids)
        row = next(self._y)
        x0, y0 = 60.0 + (row // 60) * 280.0, 40.0 + (row % 60) * 12.0
        return S.Source(doc=self.doc, doc_type=self.doc_type, rev=self.rev, page=page,
                        boxes=[S.Box(x0=x0, y0=y0, x1=x0 + 6.0 * max(len(txt), 2), y1=y0 + 9.0)],
                        word_ids=[wid], text=txt)


def _attach(model: EquipmentModel, src: _Src) -> EquipmentModel:
    """Pone una fuente ficticia a cada campo con valor que no la tenga."""
    for path, f in S.flatten(model).items():
        if f.value is not None and f.source is None and f.method != Method.INFERRED:
            txt = f"{f.value}" + (f" {f.unit}" if f.unit else "")
            f.source = src(txt, page=2 if path.startswith("nozzles") else 1)
            f.method = Method.SYNTHETIC
            f.signals = {"vector_text": 1.0, "exact_word_match": 1.0}
    return model


L, M, P, T, A, X, I = S.length, S.mass, S.pressure, S.temperature, S.angle, S.text, S.integer


def _nz(mark: str, nps: float, rating: int, service: str, *, elev: float | None = None, orient: float | None = None,
        proj: float | None = None, loc: NozzleLocation = NozzleLocation.SHELL, ro: float | None = None,
        direction: NozzleDirection | None = None, px: float | None = None, py: float | None = None,
        vec: list[float] | None = None) -> S.Nozzle:
    return S.Nozzle(
        mark=X(mark), size=S.nps(nps), rating=I(rating), facing=X("RF"), flange_type=X("WN"), service=X(service),
        location=S.NozzleLocationField(value=loc, confidence=0.95),
        direction=S.NozzleDirectionField(value=direction, confidence=0.95) if direction else S.NozzleDirectionField(),
        direction_vector=vec,
        elevation=L(elev) if elev is not None else S.Length(),
        orientation=A(orient) if orient is not None else S.Angle(),
        projection=L(proj) if proj is not None else S.Length(),
        radial_offset=L(ro) if ro is not None else S.Length(),
        position_x=L(px) if px is not None else S.Length(),
        position_y=L(py) if py is not None else S.Length(),
    )


def _base(tag: str, etype: EquipmentType, title: str, rev: str = "A") -> EquipmentModel:
    m = EquipmentModel(tag=X(tag), rev=rev, equipment_type=S.EquipmentTypeField(value=etype, confidence=0.99),
                       title=X(title), project=X("DEMO-SINTETICO"))
    m.documents = [S.DocumentRef(doc=f"SYNTH-GA-{tag}.pdf", doc_type=DocType.GA, number=f"GA-{tag}", rev=rev,
                                 title=title, pages=2, vector=True)]
    m.revision.letter = X(rev)
    m.revision.date = X("2026-11-20")
    m.revision.drawing_number = X(f"GA-{tag}")
    m.revision.description = X("Emitido para diseño" if rev == "A" else f"Revisión {rev}")
    return m


def _conv(m: EquipmentModel, datum: ElevationDatum, proj_ref=S.ProjectionReference.AXIS) -> None:
    m.conventions.elevation_datum = S.ElevationDatumField(value=datum, confidence=0.9)
    m.conventions.projection_reference = S.ProjectionReferenceField(value=proj_ref, confidence=0.9)
    m.conventions.orientation_zero = A(0.0)
    m.conventions.orientation_clockwise = S.Flag(value=True, confidence=0.9)


def vertical_vessel(tag: str = "V-101") -> EquipmentModel:
    m = _base(tag, EquipmentType.VERTICAL_VESSEL, "SEPARADOR DE ALTA PRESIÓN")
    _conv(m, ElevationDatum.BASE)
    m.shell = S.Shell(inside_diameter=L(2000), thickness=L(12), tangent_length=L(6000))
    m.bottom_head = S.Head(type=S.HeadTypeField(value=HeadType.ELLIPSOIDAL_2_1, confidence=0.95), thickness=L(12))
    m.top_head = S.Head(type=S.HeadTypeField(value=HeadType.ELLIPSOIDAL_2_1, confidence=0.95), thickness=L(12))
    m.support = S.Support(type=S.SupportTypeField(value=SupportType.SKIRT, confidence=0.95),
                          skirt=S.Skirt(height=L(2000), thickness=L(10), base_ring_od=L(2400), base_ring_id=L(1800),
                                        base_ring_thickness=L(25), bolt_circle=L(2250), bolt_count=I(12),
                                        bolt_size=X("M30")))
    m.nozzles = [
        _nz("N1", 8, 300, "ENTRADA DE ALIMENTACIÓN", elev=6500, orient=90, proj=1300),
        _nz("N2", 6, 300, "SALIDA DE LÍQUIDO", loc=NozzleLocation.BOTTOM_HEAD, proj=800, orient=0),
        _nz("N3", 4, 300, "RECIRCULACIÓN", elev=4200, orient=180, proj=1250),
        _nz("N4", 6, 300, "SALIDA DE GAS", loc=NozzleLocation.TOP_HEAD, proj=800, orient=0),
        _nz("M1", 24, 300, "BOCA DE HOMBRE", elev=3200, orient=270, proj=1350),
        _nz("LI1", 2, 300, "INDICADOR DE NIVEL", elev=3000, orient=45, proj=1200),
        _nz("LI2", 2, 300, "INDICADOR DE NIVEL", elev=6500, orient=45, proj=1200),
        _nz("PSV", 3, 300, "VÁLVULA DE SEGURIDAD", loc=NozzleLocation.TOP_HEAD, ro=600, orient=135, proj=650),
        _nz("TI1", 1, 300, "TEMPERATURA", elev=5000, orient=315, proj=1200),
        _nz("PI1", 1, 300, "PRESIÓN", elev=7400, orient=225, proj=1200),
    ]
    m.weights = S.Weights(empty=M(9800), operating=M(25000), test=M(30800))
    m.cog = S.CenterOfGravity(elevation=L(4700))
    m.design = S.Design(code=X("ASME VIII Div. 1"), design_pressure=P(10), design_temperature=T(200),
                        min_design_temperature=T(-10), operating_pressure=P(7.5), operating_temperature=T(150),
                        test_pressure=P(13), corrosion_allowance=L(3), joint_efficiency=S.Ratio(value=1.0, unit=""),
                        material_shell=X("SA-516 Gr.70"), material_heads=X("SA-516 Gr.70"),
                        material_nozzles=X("SA-105"), fluid=X("HIDROCARBURO"),
                        fluid_density=S.Density(value=750, unit="kg/m3", confidence=0.9),
                        capacity=S.volume(20.9))
    m.platforms = [S.Platform(elevation=L(7200), orientation_from=A(0), orientation_to=A(180), width=L(1000))]
    return _attach(m, _Src(f"SYNTH-GA-{tag}.pdf"))


def vertical_on_legs(tag: str = "V-102") -> EquipmentModel:
    m = _base(tag, EquipmentType.VERTICAL_VESSEL, "DEPÓSITO DE CONDENSADO")
    _conv(m, ElevationDatum.BTL)
    m.shell = S.Shell(inside_diameter=L(900), thickness=L(8), tangent_length=L(1800))
    m.bottom_head = S.Head(type=S.HeadTypeField(value=HeadType.TORISPHERICAL_ASME, confidence=0.9), thickness=L(8))
    m.top_head = S.Head(type=S.HeadTypeField(value=HeadType.TORISPHERICAL_ASME, confidence=0.9), thickness=L(8))
    m.support = S.Support(type=S.SupportTypeField(value=SupportType.LEGS, confidence=0.95),
                          legs=S.Legs(count=I(4), height=L(900), size=L(114.3), profile=X("pipe")))
    m.nozzles = [
        _nz("N1", 3, 150, "ENTRADA", elev=1500, orient=0, proj=700),
        _nz("N2", 2, 150, "SALIDA", loc=NozzleLocation.BOTTOM_HEAD, proj=450),
        _nz("N3", 2, 150, "VENTEO", loc=NozzleLocation.TOP_HEAD, proj=450),
    ]
    m.weights = S.Weights(empty=M(650), operating=M(1650), test=M(1980))
    m.design = S.Design(design_pressure=P(3.5), design_temperature=T(120), material_shell=X("SA-240 304L"),
                        corrosion_allowance=L(0), capacity=S.volume(1.26))
    return _attach(m, _Src(f"SYNTH-GA-{tag}.pdf"))


def horizontal_drum(tag: str = "D-201") -> EquipmentModel:
    m = _base(tag, EquipmentType.HORIZONTAL_VESSEL, "ACUMULADOR DE REFLUJO")
    _conv(m, ElevationDatum.AXIS)
    m.shell = S.Shell(inside_diameter=L(2400), thickness=L(14), tangent_length=L(7200))
    m.bottom_head = S.Head(type=S.HeadTypeField(value=HeadType.ELLIPSOIDAL_2_1, confidence=0.95), thickness=L(14))
    m.top_head = S.Head(type=S.HeadTypeField(value=HeadType.ELLIPSOIDAL_2_1, confidence=0.95), thickness=L(14))
    m.support = S.Support(type=S.SupportTypeField(value=SupportType.SADDLES, confidence=0.95),
                          saddles=S.Saddles(count=I(2), positions=[L(1400), L(5800)], axis_height=L(1800),
                                            width=L(300), base_length=L(2100), contact_angle=A(120)))
    m.nozzles = [
        _nz("N1", 10, 150, "ENTRADA", elev=900, orient=0, proj=1600),
        _nz("N2", 8, 150, "SALIDA DE LÍQUIDO", elev=6300, orient=180, proj=1600),
        _nz("N3", 4, 150, "SALIDA DE GAS", elev=6300, orient=0, proj=1600),
        _nz("M1", 24, 150, "BOCA DE HOMBRE", loc=NozzleLocation.TOP_HEAD, proj=1100),
        _nz("LG1", 2, 150, "VISOR DE NIVEL", loc=NozzleLocation.BOTTOM_HEAD, ro=700, orient=90, proj=900),
        _nz("D1", 2, 150, "DRENAJE", elev=3600, orient=180, proj=1500),
    ]
    m.weights = S.Weights(empty=M(11800), operating=M(32000), test=M(48100))
    m.design = S.Design(design_pressure=P(6), design_temperature=T(120), material_shell=X("SA-516-70"),
                        corrosion_allowance=L(3), capacity=S.volume(36.2))
    return _attach(m, _Src(f"SYNTH-GA-{tag}.pdf"))


def column(tag: str = "C-301") -> EquipmentModel:
    m = _base(tag, EquipmentType.COLUMN, "COLUMNA DESBUTANIZADORA")
    _conv(m, ElevationDatum.BASE)
    m.shell = S.Shell(inside_diameter=L(1800), thickness=L(16), tangent_length=L(22800), sections=[
        S.ShellSection(kind=X("cylinder"), inside_diameter=L(1800), thickness=L(16), length=L(12000)),
        S.ShellSection(kind=X("cone"), inside_diameter=L(1800), inside_diameter_top=L(1200), thickness=L(16),
                       length=L(800)),
        S.ShellSection(kind=X("cylinder"), inside_diameter=L(1200), thickness=L(14), length=L(10000)),
    ])
    m.bottom_head = S.Head(type=S.HeadTypeField(value=HeadType.KLOPPER, confidence=0.9), thickness=L(20))
    m.top_head = S.Head(type=S.HeadTypeField(value=HeadType.KLOPPER, confidence=0.9), thickness=L(16))
    m.support = S.Support(type=S.SupportTypeField(value=SupportType.SKIRT, confidence=0.95),
                          skirt=S.Skirt(height=L(3000), thickness=L(12)))
    m.nozzles = [
        _nz("N1", 6, 300, "ALIMENTACIÓN", elev=11000, orient=90, proj=1250),
        _nz("N2", 8, 300, "FONDO A REHERVIDOR", loc=NozzleLocation.BOTTOM_HEAD, proj=900),
        _nz("N3", 10, 300, "RETORNO REHERVIDOR", elev=4200, orient=270, proj=1250),
        _nz("N4", 8, 300, "VAPOR DE CABEZA", loc=NozzleLocation.TOP_HEAD, proj=700),
        _nz("N5", 4, 300, "REFLUJO", elev=24000, orient=90, proj=950),
        _nz("M1", 24, 300, "BOCA DE HOMBRE", elev=6000, orient=0, proj=1300),
        _nz("M2", 24, 300, "BOCA DE HOMBRE", elev=20000, orient=0, proj=1000),
        _nz("LT1", 2, 300, "TRANSMISOR DE NIVEL", elev=3800, orient=135, proj=1150),
        _nz("LT2", 2, 300, "TRANSMISOR DE NIVEL", elev=6800, orient=135, proj=1150),
        _nz("TI1", 1, 300, "TEMPERATURA", elev=16000, orient=45, proj=1150),
        _nz("PSV", 4, 300, "VÁLVULA DE SEGURIDAD", loc=NozzleLocation.TOP_HEAD, ro=350, orient=180, proj=650),
    ]
    m.weights = S.Weights(empty=M(38500), operating=M(61000), test=M(87000))
    m.design = S.Design(design_pressure=P(16), design_temperature=T(230), material_shell=X("SA-516-70"),
                        corrosion_allowance=L(3), capacity=S.volume(46.0))
    m.platforms = [S.Platform(elevation=L(7500), orientation_from=A(300), orientation_to=A(60), width=L(1200)),
                   S.Platform(elevation=L(21000), orientation_from=A(300), orientation_to=A(120), width=L(1200))]
    return _attach(m, _Src(f"SYNTH-GA-{tag}.pdf"))


def storage_tank(tag: str = "T-401") -> EquipmentModel:
    m = _base(tag, EquipmentType.STORAGE_TANK, "TANQUE DE ALMACENAMIENTO DE AGUA")
    _conv(m, ElevationDatum.BASE, S.ProjectionReference.SHELL_OD)
    m.shell = S.Shell(inside_diameter=L(8000), thickness=L(10), tangent_length=L(10000))
    m.bottom_head = S.Head(type=S.HeadTypeField(value=HeadType.FLAT, confidence=0.95), thickness=L(8))
    m.top_head = S.Head(type=S.HeadTypeField(value=HeadType.CONE_ROOF, confidence=0.95), thickness=L(6))
    m.support = S.Support(type=S.SupportTypeField(value=SupportType.FLAT_BOTTOM, confidence=0.95))
    m.nozzles = [
        _nz("N1", 8, 150, "ENTRADA", elev=9000, orient=0, proj=300),
        _nz("N2", 10, 150, "SALIDA", elev=400, orient=180, proj=300),
        _nz("M1", 24, 150, "BOCA DE HOMBRE", elev=800, orient=90, proj=350),
        _nz("V1", 6, 150, "VENTEO", loc=NozzleLocation.ROOF, ro=0, proj=500),
    ]
    m.weights = S.Weights(empty=M(42000), operating=M(540000), test=M(545000))
    m.design = S.Design(design_pressure=P(0.02), design_temperature=T(60), material_shell=X("A283-C"),
                        capacity=S.volume(502.0))
    return _attach(m, _Src(f"SYNTH-GA-{tag}.pdf"))


def pump(tag: str = "P-501") -> EquipmentModel:
    m = _base(tag, EquipmentType.PUMP, "BOMBA DE REFLUJO")
    _conv(m, ElevationDatum.BASE)
    m.package = S.Package(baseplate_length=L(1900), baseplate_width=L(750), baseplate_height=L(250),
                          shaft_height=L(650), casing_length=L(550), casing_diameter=L(520), driver_length=L(850),
                          driver_diameter=L(450), coupling_length=L(220))
    m.nozzles = [
        _nz("S", 6, 300, "ASPIRACIÓN", px=150, py=0, proj=550, direction=NozzleDirection.CUSTOM,
            vec=[-1.0, 0.0, 0.0]),
        _nz("D", 4, 300, "IMPULSIÓN", px=400, py=0, elev=1150, direction=NozzleDirection.UP),
    ]
    m.weights = S.Weights(empty=M(1450), operating=M(1500))
    m.design = S.Design(design_pressure=P(19), design_temperature=T(90), material_shell=X("A216 WCB"))
    return _attach(m, _Src(f"SYNTH-GA-{tag}.pdf"))


ALL: dict[str, Callable[[], EquipmentModel]] = {
    "V-101": vertical_vessel,
    "V-102": vertical_on_legs,
    "D-201": horizontal_drum,
    "C-301": column,
    "T-401": storage_tank,
    "P-501": pump,
}


def all_samples() -> list[EquipmentModel]:
    return [f() for f in ALL.values()]
