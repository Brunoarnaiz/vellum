"""Contrato JSON de dos capas y un paso de código puro entre medias.

    capa A · lecturas   esquemas/readings.schema.json         lo escribe el extractor (fase 02) → extractions.payload
    capa B · canónico   esquemas/equipment_model.schema.json  lo escribe el resolutor (fase 03) → validated_extractions

Valida las dos capas (esquema + coherencia que JSON Schema no puede expresar) y calcula sus hashes canónicos.

    lecturas   campos obligatorios del perfil sobre la capa A (extractions.n_required_missing)
    desglose   capa B → extracted_fields, cambios del ingeniero (modified_extractions) y obligatorios sobre la capa B
    compat     capa B → EquipmentModel de ``vellum.core.contrato.esquema`` (lo que leen inferencia y motor IFC)

Los dos JSON Schema se escriben a mano (son el contrato entre fases) y viajan dentro del paquete. Los identificadores
``ga2model.readings/1.0`` y ``ga2model.model/1.0`` van en cada payload guardado: no se renombran.

Viene de hack-tc03: ``ga2model/contract/`` y ``contracts/{readings,equipment_model}.schema.json``.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterator

ESQUEMAS = Path(__file__).with_name("esquemas")
READINGS_SCHEMA = ESQUEMAS / "readings.schema.json"
MODEL_SCHEMA = ESQUEMAS / "equipment_model.schema.json"
READINGS_VERSION = "ga2model.readings/1.0"
MODEL_VERSION = "ga2model.model/1.0"

ORDER = ["SHELL", "HEAD", "SUPPORT", "NOZZLE", "PLATFORM", "LADDER", "INTERNAL", "BASEPLATE", "CASING", "DRIVER", "BODY"]


@lru_cache(maxsize=2)
def _validator(path: Path):
    import jsonschema
    schema = json.loads(path.read_text(encoding="utf-8"))
    jsonschema.Draft202012Validator.check_schema(schema)
    return jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())


def _schema_errors(path: Path, doc: dict) -> list[str]:
    return [f"{'/'.join(map(str, e.absolute_path)) or '(raíz)'}: {e.message}"
            for e in sorted(_validator(path).iter_errors(doc), key=lambda e: list(map(str, e.absolute_path)))]


def natkey(s: str) -> list:
    """Orden natural de claves: N2 antes que N10 (regla D8)."""
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


# ------------------------------------------------------------------ capa A
def validate_readings(doc: dict) -> list[str]:
    """Errores de la capa A: esquema + coherencia (rid únicos, documentos citados declarados, una lectura por
    (entidad, clave, campo, cita)). Lista vacía = válido."""
    errs = _schema_errors(READINGS_SCHEMA, doc)
    if errs:
        return errs
    rids = [r["rid"] for r in doc["readings"]]
    dup = sorted({r for r in rids if rids.count(r) > 1})
    if dup:
        errs.append(f"rid repetidos: {dup[:5]}")
    docs = {d["doc_id"] for d in doc["documents"]}
    undeclared = sorted({r["doc_id"] for r in doc["readings"]} - docs)
    if undeclared:
        errs.append(f"lecturas de documentos no declarados en documents: {undeclared[:5]}")
    seen = set()
    for r in doc["readings"]:
        k = (r["entity"], r["key"], r["field"], r["doc_id"], r.get("ref"), r.get("page_id"))
        if k in seen and r.get("ref"):
            errs.append(f"{r['rid']}: misma lectura y misma cita dos veces ({r['entity']}:{r['key']}.{r['field']})")
        seen.add(k)
    alert_docs = {d["doc_id"] for d in doc["documents"] if d.get("data_alert")}
    for r in doc["readings"]:
        if r["method"] == "PDF_TEXT" and r["doc_id"] in alert_docs and r.get("page_id") is None and not r["data_alert"]:
            errs.append(f"{r['rid']}: documento con data_alert y lectura sin página: no se puede garantizar el dato")
    return errs


# ------------------------------------------------------------------ capa B
def params_index(model: dict) -> dict[str, dict]:
    idx = {}
    for c in model["components"]:
        for k, p in c["params"].items():
            idx[f"{c['id']}.{k}"] = p
    for k, p in model["frame"]["world"].items():
        idx[f"frame.world.{k}"] = p
    return idx


def all_params(model: dict) -> Iterator[tuple[str, str, dict]]:
    for c in model["components"]:
        for k, p in c["params"].items():
            yield c["id"], k, p
        if "evidence" in c:
            yield c["id"], "evidence", c["evidence"]
    for k, p in model["frame"]["world"].items():
        yield "frame", k, p
    for g, grp in model["attributes"].items():
        for k, p in grp.items():
            yield "attributes." + g, k, p


def validate_model(model: dict, readings: dict | None = None) -> list[str]:
    """Errores de la capa B: esquema + coherencia (ids únicos y con el prefijo de su type, orden D8, hosts que
    existen, src que apuntan a lecturas o parámetros que existen, todo DEFAULT/HOLD/TBD con aviso y data_alert
    heredado de las lecturas). Con `readings`, comprueba también los r:… contra esas lecturas."""
    errs = _schema_errors(MODEL_SCHEMA, model)
    if errs:
        return errs
    ids = [c["id"] for c in model["components"]]
    if len(ids) != len(set(ids)):
        errs.append("ids de componente repetidos")
    keys = [(ORDER.index(c["type"]), natkey(c["id"].split(":", 1)[1])) for c in model["components"]]
    if keys != sorted(keys):
        errs.append("componentes fuera del orden de D8 (tipo y clave natural)")
    for c in model["components"]:
        if c.get("host") and c["host"] not in ids:
            errs.append(f"{c['id']}: host {c['host']} no existe")
    idx = params_index(model)
    rd = {r["rid"]: r for r in readings["readings"]} if readings else None
    for cid, k, p in all_params(model):
        refs = p.get("src", []) + [s for a in p.get("alt", []) for s in a["src"]]
        for s in refs:
            if s.startswith("chg:"):          # cambio del ingeniero → modified_extractions.changes
                continue
            if s.startswith("r:"):
                if rd is not None and s not in rd:
                    errs.append(f"{cid}.{k}: src {s} no está en las lecturas")
            elif s not in idx:
                errs.append(f"{cid}.{k}: src {s} no existe en el modelo")
        if rd is not None and p.get("b") in ("READ", "RECONCILED", "HUMAN"):
            if any(rd.get(s, {}).get("data_alert") for s in refs if s.startswith("r:")) and not p.get("data_alert"):
                errs.append(f"{cid}.{k}: sale de una lectura con data_alert y no la hereda")
    for i in model["issues"]:
        for s in i.get("src", []):
            if s.startswith("r:") and rd is not None and s not in rd:
                errs.append(f"issue {i['code']}: src {s} no está en las lecturas")
    pending = {c for c, k, p in all_params(model) if (p.get("b") == "DEFAULT" or p.get("drawing_state"))
               and not c.startswith("attributes")}
    flagged = {i.get("component") for i in model["issues"]}
    missing = sorted(pending - flagged)
    if missing:
        errs.append(f"DEFAULT/HOLD/TBD sin aviso en issues: {missing[:5]}")
    alerted = {c for c, k, p in all_params(model) if p.get("data_alert") and not c.startswith("attributes")}
    flagged_alert = {i.get("component") for i in model["issues"] if i["code"] == "DATA_ALERT"}
    if alerted - flagged_alert:
        errs.append(f"parámetros con data_alert sin aviso DATA_ALERT: {sorted(alerted - flagged_alert)[:5]}")
    return errs


# ------------------------------------------------------------------ hashes canónicos (D9)
def _jcs(o: Any) -> str:
    """Serialización canónica en el espíritu de JCS (RFC 8785): claves ordenadas, sin espacios, UTF-8 y números
    en su forma más corta (los enteros sin «.0»). Igual que RFC 8785 para todos los valores que usa el contrato
    (enteros y decimales redondeados a 0,1 mm / 0,01°)."""
    if isinstance(o, bool) or o is None:
        return json.dumps(o)
    if isinstance(o, float):
        if not math.isfinite(o):
            raise ValueError("JCS no admite NaN ni infinito")
        return str(int(o)) if o.is_integer() and abs(o) < 1e21 else repr(o)
    if isinstance(o, (int, str)):
        return json.dumps(o, ensure_ascii=False)
    if isinstance(o, list):
        return "[" + ",".join(_jcs(x) for x in o) + "]"
    if isinstance(o, dict):
        return "{" + ",".join(json.dumps(k, ensure_ascii=False) + ":" + _jcs(o[k]) for k in sorted(o)) + "}"
    raise TypeError(f"tipo no serializable: {type(o).__name__}")


def sha256_jcs(doc: dict) -> str:
    return hashlib.sha256(_jcs(doc).encode("utf-8")).hexdigest()


def model_sha256(model: dict) -> str:
    """Hash que se firma (D9)."""
    return sha256_jcs(model)


def readings_sha256(readings: dict) -> str:
    """Lo que el canónico guarda en inputs.readings_sha256."""
    return sha256_jcs(readings)
