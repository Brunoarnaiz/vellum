"""Exportación de cambios como incidencias BCF 2.1 (una por cambio, con disciplina y punto de vista).

Cada incidencia lleva el GlobalId del elemento afectado (los GUID son
deterministas por TAG + componente, así que la incidencia apunta al mismo
elemento en cualquier revisión), la disciplina responsable en ``Labels`` y una
cámara que mira a la boquilla o pieza.

Viene de hack-tc03: ``ga2model/impact/bcf.py`` (el ``Assembly`` llega como parámetro: la fase 06 no importa de la fase 04).
"""
from __future__ import annotations

import datetime as dt
import io
import uuid
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

from typing import Any

from vellum.core.contrato.esquema import EquipmentModel
from vellum.core.contrato.guids import NAMESPACE, element_guid

from .semantica import RevisionDelta

_VERSION = """<?xml version="1.0" encoding="UTF-8"?>
<Version VersionId="2.1"><DetailedVersion>2.1</DetailedVersion></Version>"""


def _element_key(change_element: str) -> str:
    m = {"TOP_HEAD": "HEAD:TOP", "BOTTOM_HEAD": "HEAD:BOTTOM"}
    return m.get(change_element, change_element)


def write_bcf(delta: RevisionDelta, model: EquipmentModel, path: str | Path, summary=None, *,
              assembly: Any) -> Path:
    """Escribe ``changes.bcf``. ``assembly`` es la geometría del modelo (``build_assembly(model)`` de la fase
    04): de ahí salen los centros a los que mira cada cámara."""
    if assembly is None:
        raise ValueError("write_bcf necesita el Assembly del modelo (fase 04: build_assembly(model))")
    asm = assembly
    centers = {c.key: c.mesh().bounds.mean(axis=0) / 1000.0 for c in asm.components}
    disc_by_id = {}
    if summary is not None:
        disc_by_id = {it.change_id: list(it.disciplines) for it in summary.items}
    now = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    # El zip se monta en memoria y se escribe de una vez: zipfile vuelve atrás a reescribir cabeceras, y los Volumes
    # de Unity Catalog (/Volumes/...) no admiten escrituras no secuenciales (OSError: [Errno 95] en Databricks).
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("bcf.version", _VERSION)
        for c in delta.changes + delta.pending:
            tid = str(uuid.uuid5(NAMESPACE, f"bcf|{delta.tag}|{delta.rev_a}|{delta.rev_b}|{c.id}"))
            vid = str(uuid.uuid5(NAMESPACE, f"bcfv|{tid}"))
            key = _element_key(c.element)
            guid = element_guid(delta.tag, key) if key in centers else element_guid(delta.tag, "EQUIPMENT")
            labels = "".join(f"<Labels>{escape(d)}</Labels>" for d in (disc_by_id.get(c.id) or c.disciplines))
            derived = "".join(f"\n- {escape(d.message)}" for d in c.derived)
            markup = f"""<?xml version="1.0" encoding="UTF-8"?>
<Markup>
  <Topic Guid="{tid}" TopicType="Cambio de revisión" TopicStatus="{'Abierto' if c.status == 'confirmado' else 'Pendiente de confirmar'}">
    <Title>{escape(c.message[:250])}</Title>
    <Priority>Normal</Priority>{labels}
    <CreationDate>{now}</CreationDate>
    <CreationAuthor>Vellum</CreationAuthor>
    <Description>{escape(f"{delta.tag} rev {delta.rev_a} → {delta.rev_b}. {c.message}")}{derived}</Description>
  </Topic>
  <Viewpoints Guid="{vid}"><Viewpoint>viewpoint.bcfv</Viewpoint></Viewpoints>
</Markup>"""
            ctr = centers.get(key)
            if ctr is None:
                ctr = asm.mesh().bounds.mean(axis=0) / 1000.0
            cam = ctr + [6.0, -6.0, 4.0]
            d = ctr - cam
            d = d / ((d ** 2).sum() ** 0.5)
            view = f"""<?xml version="1.0" encoding="UTF-8"?>
<VisualizationInfo Guid="{vid}">
  <Components>
    <Selection><Component IfcGuid="{guid}"/></Selection>
    <Visibility DefaultVisibility="true"/>
  </Components>
  <PerspectiveCamera>
    <CameraViewPoint><X>{cam[0]:.4f}</X><Y>{cam[1]:.4f}</Y><Z>{cam[2]:.4f}</Z></CameraViewPoint>
    <CameraDirection><X>{d[0]:.5f}</X><Y>{d[1]:.5f}</Y><Z>{d[2]:.5f}</Z></CameraDirection>
    <CameraUpVector><X>0</X><Y>0</Y><Z>1</Z></CameraUpVector>
    <FieldOfView>60</FieldOfView>
  </PerspectiveCamera>
</VisualizationInfo>"""
            z.writestr(f"{tid}/markup.bcf", markup)
            z.writestr(f"{tid}/viewpoint.bcfv", view)
    out.write_bytes(buf.getvalue())
    return out
