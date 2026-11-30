"""Verdad de cada plano sintético, sacada del mismo modelo que lo dibuja.

Tres salidas por plano:

* ``verdad/<TAG>_revN.json``: formato de ``vellum extraccion evaluate`` (boquillas con tamaño, clase, elevación y
  orientación; diámetro interior, TL-TL y fondos). Las elevaciones van como las escribe el plano: desde la BTL.
* ``verdad/<TAG>_revN.modelo.json``: ``EquipmentModel`` 1.x completo. Cada dato que el plano escribe lleva como
  fuente la caja exacta (en puntos PDF) donde el generador lo puso.
* ``Vessels/<TAG>/<TAG>.ifc``: IFC de referencia compilado con el motor de Vellum desde la última revisión, para
  que G11 compare el IFC del pipeline con él (lo mismo que hacían los IFC de referencia del reto).
"""
from __future__ import annotations

import json
import tempfile
from pathlib import Path

from vellum.core.contrato import esquema as S
from vellum.core.contrato.esquema import (DocType, ElevationDatum, EquipmentModel, Method, NozzleDirection,
                                          NozzleLocation, ProjectionReference, SupportType)

from .lienzo.hoja import Palabra
from .modelo import Equipo

_FONDO_ES = {"ellipsoidal_2_1": "eliptica_2_1", "hemispherical": "hemisferica", "torispherical_asme": "torisferica_asme",
             "torispherical_80_10": "torisferica", "klopper": "klopper", "korbbogen": "korbbogen", "flat": "plana",
             "conical": "conica", "dome_roof": "domo"}


def _elevacion_plano(e: Equipo, b) -> float:
    if b.ubicacion == "shell" or b.direccion == "codo":
        return float(b.z)
    return float(e.z_cara(b))


def verdad_extraccion(e: Equipo) -> dict:
    return {
        "tag": e.tag,
        "rev": e.rev,
        "fuente": "bench.sinteticos (generado; no es un plano real)",
        "boquillas": [{"marca": b.marca, "tamano": b.nps, "clase": b.clase, "servicio": b.servicio,
                       "posicion": {"elevacion": _elevacion_plano(e, b), "orientacion_deg": float(b.orient)}}
                      for b in e.boquillas],
        "geometria": {
            "virolas": [{"d_int": t.di, "espesor": t.espesor, "largo": t.largo, "tipo": t.tipo}
                        for t in e.tramos],
            "longitud_tl_tl": e.tl_tl,
            "tapas": [{"tipo": _FONDO_ES.get(e.fondo_sup.tipo.value, e.fondo_sup.tipo.value), "posicion": "superior"},
                      {"tipo": _FONDO_ES.get(e.fondo_inf.tipo.value, e.fondo_inf.tipo.value), "posicion": "inferior"}],
        },
    }


class _Fuentes:
    """Busca la caja que el generador registró para cada etiqueta semántica."""

    def __init__(self, doc: str, rev: str, palabras: list[Palabra]):
        self.doc, self.rev = doc, rev
        self.por_etiqueta: dict[str, list[Palabra]] = {}
        for p in palabras:
            if p.etiqueta:
                self.por_etiqueta.setdefault(p.etiqueta, []).append(p)

    def __call__(self, *etiquetas: str) -> S.Source | None:
        for et in etiquetas:
            ps = self.por_etiqueta.get(et)
            if ps:
                p = ps[0]
                x0, y0, x1, y1 = p.caja
                return S.Source(doc=self.doc, doc_type=DocType.GA, rev=self.rev, page=1,
                                boxes=[S.Box(x0=round(x0, 2), y0=round(y0, 2), x1=round(x1, 2), y1=round(y1, 2))],
                                text=p.texto)
        return None


def _con(campo, fuente: S.Source | None):
    campo.method = Method.SYNTHETIC
    campo.confidence = 1.0
    if fuente is not None:
        campo.source = fuente
    return campo


def modelo_canonico(e: Equipo, doc: str, palabras: list[Palabra]) -> EquipmentModel:
    F = _Fuentes(doc, e.rev, palabras)
    L, P, T, A, X, I, M = S.length, S.pressure, S.temperature, S.angle, S.text, S.integer, S.mass
    m = EquipmentModel(tag=_con(X(e.tag), F("tag", "dd.tag")), rev=e.rev,
                       equipment_type=S.EquipmentTypeField(value=e.tipo, confidence=1.0, method=Method.SYNTHETIC),
                       title=_con(X(e.denominacion), F("titulo", "dd.titulo")),
                       project=_con(X(e.proyecto), F("proyecto")))
    m.documents = [S.DocumentRef(doc=doc, doc_type=DocType.GA, number=e.numero_plano, rev=e.rev,
                                 title=f"{e.denominacion} - GENERAL ARRANGEMENT", pages=1, vector=True)]
    ult = e.revisiones[-1] if e.revisiones else (e.rev, e.fecha, e.descripcion_rev, None, None, None)
    m.revision = S.RevisionInfo(letter=_con(X(e.rev), F("rev")), date=_con(X(e.fecha), F(f"rev.{e.rev}.fecha")),
                                description=_con(X(ult[2]), F(f"rev.{e.rev}.desc")),
                                drawing_number=_con(X(e.numero_plano), F("numero")),
                                drawn_by=X(ult[3]), checked_by=X(ult[4]), approved_by=X(ult[5]))
    c = e.convenciones
    m.conventions = S.Conventions(
        elevation_datum=S.ElevationDatumField(value=ElevationDatum.BTL if c.datum == "btl" else ElevationDatum.BASE,
                                              confidence=1.0, method=Method.SYNTHETIC),
        orientation_zero=A(c.cero, method=Method.SYNTHETIC, confidence=1.0),
        orientation_clockwise=S.Flag(value=c.horario, confidence=1.0, method=Method.SYNTHETIC),
        projection_reference=S.ProjectionReferenceField(value=ProjectionReference.AXIS, confidence=1.0,
                                                        method=Method.SYNTHETIC),
        head_projection_reference=S.ProjectionReferenceField(value=ProjectionReference.TANGENT_LINE, confidence=1.0,
                                                             method=Method.SYNTHETIC),
    )
    t0 = e.tramos[0]
    m.shell = S.Shell(
        inside_diameter=_con(L(t0.di), F("tramo.0.di")),
        outside_diameter=_con(L(t0.di + 2 * (t0.espesor + t0.chapado)), None),
        thickness=_con(L(t0.espesor + t0.chapado, reason=f"{t0.espesor:.0f} + {t0.chapado:.0f} de chapado"
                         if t0.chapado else None), F("tramo.0.espesor")),
        tangent_length=_con(L(e.tl_tl), F("tl_tl")),
        sections=[S.ShellSection(kind=X("cone" if t.tipo == "cone" else "cylinder"), inside_diameter=L(t.di),
                                 inside_diameter_top=L(t.di_arriba) if t.tipo == "cone" else S.Length(),
                                 thickness=_con(L(t.espesor + t.chapado), F(f"tramo.{i}.espesor")),
                                 length=_con(L(t.largo), F(f"tramo.{i}.largo")))
                  for i, t in enumerate(e.tramos)] if len(e.tramos) > 1 else [],
    )
    for arriba, nombre in ((True, "top_head"), (False, "bottom_head")):
        f = e.fondo_sup if arriba else e.fondo_inf
        setattr(m, nombre, S.Head(type=S.HeadTypeField(value=f.tipo, confidence=1.0, method=Method.SYNTHETIC,
                                                       source=F("fondo.sup" if arriba else "fondo.inf")),
                                  thickness=_con(L(f.espesor), F("fondo.sup" if arriba else "fondo.inf")),
                                  straight_flange=L(f.pestana)))
    if e.faldon:
        fa = e.faldon
        m.support = S.Support(type=S.SupportTypeField(value=SupportType.SKIRT, confidence=1.0, method=Method.SYNTHETIC),
                              skirt=S.Skirt(height=_con(L(fa.altura), F("faldon.altura", "faldon.bobr")),
                                            outside_diameter=_con(L(fa.od), F("faldon.od")),
                                            thickness=_con(L(fa.espesor), F("faldon.espesor")),
                                            base_ring_od=_con(L(fa.anillo_od), F("faldon.anillo_od")),
                                            base_ring_id=_con(L(fa.anillo_id), F("faldon.anillo_id")),
                                            base_ring_thickness=_con(L(fa.anillo_espesor), F("faldon.anillo")),
                                            bolt_circle=_con(L(fa.bcd), F("faldon.bcd")),
                                            bolt_count=_con(I(fa.n_pernos), F("faldon.pernos")),
                                            bolt_size=_con(X(fa.perno), F("faldon.pernos"))))
    grupo_de = {}
    from .vistas.tablas_epc import filas_boquillas
    for etiqueta, bs in filas_boquillas(e):
        for b in bs:
            grupo_de[b.marca] = etiqueta
    nozzles = []
    for b in e.boquillas:
        g = grupo_de.get(b.marca, b.marca)
        loc = {"shell": NozzleLocation.SHELL, "top_head": NozzleLocation.TOP_HEAD,
               "bottom_head": NozzleLocation.BOTTOM_HEAD}[b.ubicacion]
        cota = next((k for k in F.por_etiqueta if k.startswith("cota.") and b.marca in k[5:].split("+")), None)
        n = S.Nozzle(
            mark=_con(X(b.marca), F(f"marca.{b.marca}", f"planta.marca.{b.marca}")),
            size=_con(S.nps(b.nps), F(f"tabla.tamano.{g}")),
            rating=_con(I(b.clase), F(f"tabla.clase.{g}")),
            facing=_con(X(b.cara), None), flange_type=_con(X(b.tipo), None), schedule=_con(X(b.sch), None),
            service=_con(X(b.servicio), F(f"tabla.servicio.{g}")),
            location=S.NozzleLocationField(value=loc, confidence=1.0, method=Method.SYNTHETIC),
            orientation=_con(A(float(b.orient)), F(f"planta.ang.{b.marca}")),
            neck_outside_diameter=L(round(b.od_tubo, 1)),
        )
        if b.ubicacion == "shell":
            n.elevation = _con(L(float(b.z)), F(cota) if cota else None)
            n.projection = _con(L(b.proyeccion), F(f"tabla.proy.{g}", f"proy.{b.marca}"))
            n.direction = S.NozzleDirectionField(value=NozzleDirection.RADIAL, confidence=1.0, method=Method.SYNTHETIC)
        elif b.direccion == "codo":
            n.elevation = _con(L(float(b.z)), F(cota) if cota else None)
            n.projection = _con(L(b.proyeccion), F(f"proy.{b.marca}"))
            n.direction = S.NozzleDirectionField(value=NozzleDirection.RADIAL, confidence=1.0, method=Method.SYNTHETIC)
            n.radial_offset = L(0.0)
        else:
            n.projection = _con(L(b.proyeccion), F(f"tabla.proy.{g}"))
            n.radial_offset = _con(L(b.radial), F(f"radial.{b.marca}"))
        nozzles.append(n)
    m.nozzles = nozzles
    p = e.pesos()
    m.weights = S.Weights(empty=_con(M(p["empty"]), F("peso.vacio")), operating=_con(M(p["operating"]), F("peso.operacion")),
                          test=_con(M(p["test"]), F("peso.prueba")), shipping=_con(M(p["transport"]), F("peso.transporte")))
    m.cog = S.CenterOfGravity(elevation=_con(L(float(e.cdg())), F("cdg.vacio")))
    d = e.diseno
    m.design = S.Design(
        code=_con(X(d.codigo), F("dd.codigo")), design_pressure=_con(P(d.p_int), F("dd.p_int")),
        external_pressure=P(None, reason=f"{d.p_ext} (vacío total)" if d.p_ext == "FV" else None),
        design_temperature=_con(T(d.t_diseno), F("dd.t_diseno")),
        min_design_temperature=_con(T(d.mdmt), F("dd.mdmt")), operating_pressure=_con(P(d.p_op), F("dd.p_op")),
        operating_temperature=_con(T(d.t_op), F("dd.t_op")), test_pressure=_con(P(e.p_prueba()), F("dd.p_prueba")),
        corrosion_allowance=_con(L(d.corrosion), F("dd.ca")),
        joint_efficiency=S.Ratio(value=d.eficiencia, unit="", confidence=1.0, method=Method.SYNTHETIC,
                                 source=F("dd.eficiencia")),
        material_shell=X(e.tramos[-1].material), material_heads=X(e.fondo_sup.material),
        material_nozzles=X(e.material_boquillas), material_skirt=X(e.faldon.material if e.faldon else None),
        fluid=_con(X(d.fluido), F("dd.fluido")),
        fluid_density=S.Density(value=d.densidad, unit="kg/m3", confidence=1.0, method=Method.SYNTHETIC),
        capacity=_con(S.volume(round(e.volumen_interior(), 1)), F("dd.volumen")),
        insulation_thickness=L(d.aislamiento_mm), radiography=X(d.radiografia),
        pwht=S.Flag(value=d.pwht, confidence=1.0, method=Method.SYNTHETIC),
    )
    m.platforms = [S.Platform(elevation=_con(L(pl.z), F(f"plataforma.{i}")), orientation_from=A(pl.desde),
                              orientation_to=A(pl.hasta), width=L(pl.ancho))
                   for i, pl in enumerate(e.plataformas, 1)]
    m.extraction = S.ExtractionMeta(pipeline_version="bench.sinteticos", created_at=f"{e.fecha}T00:00:00")
    return m


def escribir(out: Path, e: Equipo, n_rev: int, doc: str, palabras: list[Palabra]) -> EquipmentModel:
    carpeta = out / "verdad"
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / f"{e.tag}_rev{n_rev}.json").write_text(
        json.dumps(verdad_extraccion(e), ensure_ascii=False, indent=1), encoding="utf-8")
    m = modelo_canonico(e, doc, palabras)
    (carpeta / f"{e.tag}_rev{n_rev}.modelo.json").write_text(m.model_dump_json(indent=1), encoding="utf-8")
    return m


def ifc_referencia(m: EquipmentModel, destino: Path) -> Path:
    """Compila el IFC de referencia con el motor de Vellum y lo deja en ``destino``."""
    from vellum.fase04_motor_ifc.compilacion import compilar

    with tempfile.TemporaryDirectory() as tmp:
        c = compilar(m, snapshot_id=f"ref-{m.tag_value}-{m.rev}", out_dir=tmp, timestamp="2026-11-29T00:00:00")
        ifc = Path(tmp) / c.ifc_artifact["uri"]
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(ifc.read_bytes())
    return destino
