"""Registro: cada fichero del bucket documents → una fila en documents (y su equipo, si es nuevo).

No lee el contenido más allá del hash y el número de páginas: el tipo final, la plantilla y las etiquetas
llegan después (preprocesado y clasificación). El nombre de fichero solo da pistas.

Viene de hack-tc03: ``ingest/register.py``. Las rutas del Volume pasan a claves de Storage y el acceso por documento
(sec.document_acl) llegará con las tablas sec.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

import pymupdf

from . import config
from .nombres import doc_id_for, equipment_id_for, parse_name
from .revisiones import LINEAGE_COLS, assign_family, lineage_changes, snapshot


@dataclass
class Registration:
    documents: list[dict] = field(default_factory=list)     # nuevas + existentes cuyo linaje cambia
    new: int = 0
    duplicates: int = 0
    already: int = 0
    lineage_updates: int = 0


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def page_count_of(path: Path) -> int | None:
    try:
        with pymupdf.open(path) as d:
            return d.page_count
    except Exception:
        return None


def area_of(storage_path: str) -> tuple[str, str]:
    """(source_area, source_folder): carpeta relativa al área (datos_reto/ o uploads/)."""
    rel = PurePosixPath(storage_path.lstrip("/"))
    top = rel.parts[0] if rel.parts else ""
    area = "DATOS_RETO" if top == config.DATOS_RETO else "UPLOAD"
    folder = str(PurePosixPath(*rel.parts[1:-1])) if len(rel.parts) > 2 else ""
    return area, folder


def build_registration(files: list[tuple[str, Path, int]], existing: list[dict], current_user: str,
                       now: datetime | None = None) -> Registration:
    """files: (clave en el bucket documents, copia local, tamaño). existing: filas ya registradas en documents."""
    now = now or datetime.now(timezone.utc)
    reg = Registration()
    known_paths = {e["storage_path"] for e in existing}
    rows: list[dict] = []
    for key, local, size in files:
        if key in known_paths:
            reg.already += 1
            continue
        name = PurePosixPath(key).name
        info = parse_name(name)
        area, folder = area_of(key)
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        owner = "system" if area == "DATOS_RETO" else current_user
        rows.append({
            "doc_id": doc_id_for(key), "tag": info.tag,
            "equipment_id": equipment_id_for(info.tag) if info.tag else None,
            "doc_type_hint": info.doc_type_hint, "doc_type": None, "doc_type_confidence": None,
            "naming_pattern": info.naming_pattern, "tag_source": "FILENAME" if info.tag else None,
            "layout_family": None, "text_quality": None, "drawn_axis": None, "number_format": None,
            "rev": info.rev, "rev_label": info.rev_label, "languages": None,
            "file_name": name, "file_ext": ext, "source_area": area, "source_folder": folder,
            "storage_path": key, "content_sha256": sha256_of(local), "size_bytes": size,
            "page_count": page_count_of(local) if ext == "pdf" else None,
            "supersedes_doc_id": None, "is_latest": None, "doc_family_id": None, "revision_of_doc_id": None,
            "lineage_source": None,
            "ingest_status": "UPLOADED", "ingest_error": None,
            "uploaded_by": owner, "uploaded_at": now,
        })

    # Duplicados por hash del fichero (nunca por texto). Original: el ya registrado (que no sea a su vez un duplicado:
    # si se borró el original y se vuelve a registrar, no pasa a ser copia de su copia); si no, el que está en la
    # carpeta de su TAG; si no, el primero por ruta.
    def preference(r: dict) -> tuple:
        path = r.get("storage_path") or ""
        in_tag_folder = bool(r.get("tag")) and PurePosixPath(path).parent.name.upper() == r["tag"]
        kept = r.get("_existing") and r.get("ingest_status") != "DUPLICATE"
        return (0 if kept else 1, 0 if in_tag_folder else 1, path)

    everything = [dict(e, _existing=True) for e in existing] + rows
    by_hash: dict[str, list[dict]] = {}
    for r in everything:
        by_hash.setdefault(r["content_sha256"], []).append(r)
    for group in by_hash.values():
        group.sort(key=preference)
        for dup in group[1:]:
            if not dup.get("_existing"):
                dup["ingest_status"] = "DUPLICATE"
                dup["ingest_error"] = f"Mismo contenido que {group[0]['storage_path']}"
                reg.duplicates += 1

    # Planos y revisiones (ver revisiones.py). En datos_reto el nombre propone el plano (TAG + tipo); lo fijado a mano
    # o desde el dashboard se respeta, y lo subido fuera de «añadir revisión» queda como plano propio.
    before = snapshot([r for r in everything if r.get("_existing")])
    for r in everything:
        assign_family(r)
    changes = {c["doc_id"]: c for c in lineage_changes(everything, before)}
    changed_existing: list[dict] = []
    for r in everything:
        c = changes.get(r["doc_id"])
        if r.get("_existing"):
            if c:
                changed_existing.append({k: c[k] for k in ["doc_id", *LINEAGE_COLS]})
        else:
            r.update({k: c[k] for k in LINEAGE_COLS})

    reg.documents = rows + changed_existing
    reg.new = len(rows)
    reg.lineage_updates = len(changed_existing)
    return reg
