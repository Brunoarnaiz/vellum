"""GlobalId deterministas.

El GUID de cada elemento depende solo del TAG y de la clave estable del componente (``NOZZLE:N3``, ``SHELL``...). Así
la boquilla N3 tiene el mismo GlobalId en rev A y en rev B, y el diff IFC↔IFC puede emparejar por GUID. Las relaciones
y conjuntos de propiedades derivan su GUID de los GUID que relacionan, de modo que dos ejecuciones con la misma
entrada producen el mismo fichero.

El espacio de nombres se mantiene el de GA2MODEL a propósito: los IFC que compila Vellum conservan los GlobalId de los
que compilaba hack-tc03, y el delta entre revisiones empareja también con los antiguos.

Es contrato compartido: lo usan el escritor IFC (fase 04), G08 (fase 05) y el delta entre revisiones (fase 06).
Viene de hack-tc03: ``ga2model/ifc/guids.py``.
"""
from __future__ import annotations

import uuid

import ifcopenshell
import ifcopenshell.guid

NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "https://indesia.org/hack-tc03/ga2model")


def stable_guid(*parts: str) -> str:
    raw = "|".join(str(p) for p in parts)
    return ifcopenshell.guid.compress(uuid.uuid5(NAMESPACE, raw).hex)


def element_guid(tag: str, key: str) -> str:
    return stable_guid("element", tag.strip().upper(), key)


def stabilize(ifc: ifcopenshell.file, tag: str) -> None:
    """Asigna GUID deterministas a todo IfcRoot que no tenga uno fijado por clave.

    Recorre las relaciones y los conjuntos de propiedades y deriva su GUID de
    lo que relacionan. Debe llamarse al final de la escritura.
    """
    seen: set[str] = set()
    fixed = {e.GlobalId for e in ifc.by_type("IfcObjectDefinition")}
    # conjuntos de propiedades: por elemento dueño + nombre
    for rel in ifc.by_type("IfcRelDefinesByProperties"):
        owners = sorted(o.GlobalId for o in rel.RelatedObjects)
        pdef = rel.RelatingPropertyDefinition
        name = getattr(pdef, "Name", "") or ""
        pdef.GlobalId = stable_guid("pset", tag, name, *owners)
        rel.GlobalId = stable_guid("rel-pset", tag, name, *owners)
    for rel in ifc.by_type("IfcRelationship"):
        if rel.is_a("IfcRelDefinesByProperties"):
            continue
        info = rel.get_info(recursive=False)
        keys = [rel.is_a()]
        for k, v in sorted(info.items()):
            if k in ("id", "type", "GlobalId", "OwnerHistory", "Name", "Description"):
                continue
            if isinstance(v, ifcopenshell.entity_instance):
                keys.append(f"{k}={getattr(v, 'GlobalId', None) or v.is_a() + ':' + str(getattr(v, 'Name', ''))}")
            elif isinstance(v, (tuple, list)):
                keys.append(k + "=" + ",".join(sorted(
                    (getattr(x, "GlobalId", None) or (x.is_a() + ":" + str(getattr(x, "Name", ""))))
                    if isinstance(x, ifcopenshell.entity_instance) else str(x) for x in v)))
        g = stable_guid("rel", tag, *keys)
        while g in seen or g in fixed:
            g = stable_guid("rel", tag, *keys, "dup", str(len(seen)))
        seen.add(g)
        rel.GlobalId = g
