"""Planos y revisiones: a qué plano pertenece cada documento y en qué orden van sus revisiones.

Un plano (doc_family_id) agrupa el documento original y sus revisiones. El enlace llega por tres vías
(documents.lineage_source):

    NAME       propuesta por el nombre del fichero; solo en datos_reto.
    MANUAL     fijado a mano: plan_link() · `python -m vellum ingesta link`.
    DASHBOARD  botón «añadir revisión» de un plano: add_revision() · `python -m vellum ingesta add-revision`.

Con el plano de cada documento fijado, chain() deduce el resto: cuál es la vigente (is_latest), a cuál sustituye
cada una (supersedes_doc_id) y cuál es el original (revision_of_doc_id).

Viene de hack-tc03: ``ingest/revisions.py``. Sin la reserva de acceso en sec.document_acl (llegará con las tablas sec).
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from . import config
from .nombres import doc_family_id_for, doc_id_for, parse_name

EXPLICIT = {"MANUAL", "DASHBOARD"}
LINEAGE_COLS = ["is_latest", "supersedes_doc_id", "doc_family_id", "revision_of_doc_id", "lineage_source"]
DOC_COLS = ["doc_id", "storage_path", "content_sha256", "tag", "doc_type_hint", "rev", "uploaded_at", "ingest_status",
            "is_latest", "supersedes_doc_id", "doc_family_id", "revision_of_doc_id", "lineage_source", "source_area",
            "file_name", "equipment_id", "uploaded_by"]


class RevisionError(Exception):
    pass


def as_bool(v) -> bool | None:
    return None if v is None else str(v).lower() == "true"


def as_int(v) -> int | None:
    return None if v is None else int(v)


def assign_family(r: dict) -> None:
    """Fija el plano de un documento. Lo fijado a mano o desde el dashboard no se toca; el nombre solo propone en datos_reto."""
    if r.get("lineage_source") in EXPLICIT and r.get("doc_family_id"):
        return
    if r.get("source_area") == "DATOS_RETO" and r.get("tag"):
        r["doc_family_id"] = doc_family_id_for(r["tag"], r.get("doc_type_hint"), r["doc_id"])
        r["lineage_source"] = "NAME"
    else:
        r["doc_family_id"] = doc_family_id_for(None, None, r["doc_id"])
        r["lineage_source"] = None


def _order(r: dict) -> tuple:
    rev = as_int(r.get("rev"))
    return (rev if rev is not None else -1, r["storage_path"])


def chain(rows: list[dict]) -> dict[str, dict]:
    """doc_id → is_latest, supersedes_doc_id y revision_of_doc_id, según el plano y la revisión de cada fila.
    Los duplicados no cuentan como revisión."""
    out: dict[str, dict] = {}
    families: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("ingest_status") == "DUPLICATE":
            out[r["doc_id"]] = {"is_latest": False, "supersedes_doc_id": None, "revision_of_doc_id": None}
        else:
            families.setdefault(r["doc_family_id"], []).append(r)
    for group in families.values():
        group.sort(key=_order)
        for i, r in enumerate(group):
            out[r["doc_id"]] = {"is_latest": i == len(group) - 1,
                                "supersedes_doc_id": group[i - 1]["doc_id"] if i > 0 else None,
                                "revision_of_doc_id": group[0]["doc_id"] if i > 0 else None}
    return out


def lineage_changes(rows: list[dict], before: dict[str, dict]) -> list[dict]:
    """Filas (doc_id + LINEAGE_COLS + rev) de los documentos cuyo linaje ya no coincide con lo guardado (before)."""
    want = chain(rows)
    changes = []
    for r in rows:
        now = dict(want[r["doc_id"]], doc_family_id=r["doc_family_id"], lineage_source=r.get("lineage_source"),
                   rev=as_int(r.get("rev")))
        if before.get(r["doc_id"]) != now:
            changes.append({"doc_id": r["doc_id"], **now})
    return changes


def snapshot(rows: list[dict]) -> dict[str, dict]:
    return {r["doc_id"]: dict({c: r.get(c) for c in LINEAGE_COLS}, is_latest=as_bool(r.get("is_latest")),
                              rev=as_int(r.get("rev"))) for r in rows}


def next_rev(family: list[dict]) -> int:
    """Número de la siguiente revisión de un plano: la mayor que tenga más uno. Un original sin número cuenta como 0."""
    return max([as_int(r.get("rev")) or 0 for r in family if r.get("ingest_status") != "DUPLICATE"] or [0]) + 1


def find(rows: list[dict], ref: str) -> dict:
    """Un documento por doc_id o por nombre de fichero."""
    hits = [r for r in rows if r["doc_id"] == ref] or [r for r in rows if (r.get("file_name") or "").lower() == ref.lower()]
    if not hits:
        raise RevisionError(f"No hay ningún documento con doc_id o nombre «{ref}»")
    if len(hits) > 1:
        hits = [r for r in hits if r.get("ingest_status") != "DUPLICATE"] or hits
    if len(hits) > 1:
        raise RevisionError(f"«{ref}» corresponde a {len(hits)} documentos: indica el doc_id")
    return hits[0]


def family_of(rows: list[dict], doc: dict) -> list[dict]:
    return sorted([r for r in rows if r["doc_family_id"] == doc["doc_family_id"] and r.get("ingest_status") != "DUPLICATE"],
                  key=_order)


# ---------------------------------------------------------------- a mano

def plan_link(rows: list[dict], doc_ref: str, to_ref: str | None, rev: int | None = None) -> tuple[dict, list[dict]]:
    """Liga un documento al plano de otro (to_ref) o lo deja como plano propio (to_ref=None). No escribe nada:
    devuelve el documento y las filas que cambian."""
    before = snapshot(rows)
    doc = find(rows, doc_ref)
    if doc.get("ingest_status") == "DUPLICATE":
        raise RevisionError(f"{doc['file_name']} es un duplicado: se enlaza el original, no la copia")
    if to_ref is None:
        doc["doc_family_id"] = doc_family_id_for(None, None, doc["doc_id"])
    else:
        target = find(rows, to_ref)
        if target["doc_id"] == doc["doc_id"]:
            raise RevisionError("Un documento no puede ser revisión de sí mismo")
        others = [r for r in family_of(rows, target) if r["doc_id"] != doc["doc_id"]]
        doc["doc_family_id"] = target["doc_family_id"]
        if rev is None and doc.get("rev") is None:
            rev = next_rev(others)
        taken = {as_int(r.get("rev")): r["file_name"] for r in others}
        final = rev if rev is not None else as_int(doc.get("rev"))
        if final in taken:
            raise RevisionError(f"El plano ya tiene una revisión {final} ({taken[final]}): indica otra con --rev "
                                f"(la siguiente libre es {next_rev(others)})")
    if rev is not None:
        doc["rev"] = rev
    doc["lineage_source"] = "MANUAL"
    return doc, lineage_changes(rows, before)


# ---------------------------------------------------------------- botón «añadir revisión»

def plan_revision(rows: list[dict], of_ref: str, file_name: str, sha256: str, size: int, page_count: int | None,
                  user: str, now: datetime | None = None) -> tuple[dict, list[dict], list[dict]]:
    """Prepara una revisión nueva del plano al que pertenece of_ref. No escribe nada: devuelve la fila nueva,
    las filas existentes que cambian y la familia tal como queda."""
    now = now or datetime.now(timezone.utc)
    before = snapshot(rows)
    parent = find(rows, of_ref)
    if parent.get("ingest_status") == "DUPLICATE":
        raise RevisionError(f"{parent['file_name']} es un duplicado: añade la revisión al plano original")
    same = [r for r in rows if r.get("content_sha256") == sha256]
    if same:
        raise RevisionError(f"Ese fichero ya está registrado como {same[0]['file_name']} ({same[0]['doc_id']})")
    family = family_of(rows, parent)
    rev = next_rev(family)
    info = parse_name(file_name)
    ext = file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
    expected = PurePosixPath(parent["file_name"]).suffix.lower().lstrip(".")
    if ext not in ("ifc", "pdf") or ext != expected:
        raise RevisionError(f"La revisión debe conservar el formato del documento original (.{expected})")
    upload_id = doc_id_for(f"{user}/{sha256}")
    folder = f"planos/{parent['doc_family_id']}/rev{rev}/{upload_id}"
    key = f"{config.UPLOADS}/{folder}/{PurePosixPath(file_name).name}"
    new = {
        "doc_id": doc_id_for(key), "tag": parent.get("tag"), "equipment_id": parent.get("equipment_id"),
        "doc_type_hint": parent.get("doc_type_hint"), "doc_type": None, "doc_type_confidence": None,
        "naming_pattern": info.naming_pattern, "tag_source": "DASHBOARD" if parent.get("tag") else None,
        "layout_family": None, "text_quality": None, "drawn_axis": None, "number_format": None,
        "rev": rev, "rev_label": f"rev{rev}", "languages": None,
        "file_name": PurePosixPath(file_name).name, "file_ext": ext, "source_area": "UPLOAD",
        "source_folder": folder, "storage_path": key, "content_sha256": sha256, "size_bytes": size,
        "page_count": page_count, "doc_family_id": parent["doc_family_id"], "lineage_source": "DASHBOARD",
        "ingest_status": "UPLOADED", "ingest_error": None, "uploaded_by": user, "uploaded_at": now,
    }
    everything = rows + [new]
    changes = lineage_changes(everything, before)
    new.update(next(c for c in changes if c["doc_id"] == new["doc_id"]))
    return new, [c for c in changes if c["doc_id"] != new["doc_id"]], family_of(everything, new)


def add_revision(db, of_ref: str, local_file: Path, user: str | None = None, dry_run: bool = False,
                 user_id: str | None = None) -> dict:
    """Lo que hace el botón «añadir revisión» de un plano: sube el fichero, lo registra como la siguiente revisión de
    ese plano y actualiza cuál es la vigente. Devuelve la fila nueva de documents.
    user_id: usuario de Supabase Auth que la sube; tiene que poder escribir en el plano (acceso.can_write). Sin él,
    la sube el operador del worker, que puede con todos."""
    from .acceso import can_write
    from .registro import page_count_of, sha256_of

    local_file = Path(local_file)
    if not local_file.is_file():
        raise RevisionError(f"No existe el fichero {local_file}")
    rows = load_documents(db)
    if user_id is not None:
        parent = find(rows, of_ref)
        if not can_write(db, parent["doc_family_id"], user_id):
            raise RevisionError(f"Ese usuario no puede añadir revisiones al plano de {parent['file_name']}: hace falta "
                                "ser su dueño, ADMIN o tenerlo compartido con permiso WRITE")
    user = user or db.usuario
    ext = local_file.suffix.lower()
    new, changed, _ = plan_revision(rows, of_ref, local_file.name, sha256_of(local_file), local_file.stat().st_size,
                                    page_count_of(local_file) if ext == ".pdf" else None, user)
    if dry_run:
        return new
    db.subir(config.BUCKET_DOCUMENTS, new["storage_path"], local_file)   # el fichero antes que la fila que lo nombra
    write_lineage(db, [new] + changed)
    return new


# ---------------------------------------------------------------- almacén

def load_documents(db) -> list[dict]:
    return db.leer("documents", DOC_COLS)


def ensure_equipment(db, documents: list[dict], now: datetime | None = None) -> int:
    """Crea el equipo (solo equipment_id, tag y created_at) de los documentos nuevos que lo traen y aún no existe:
    documents.equipment_id es clave foránea. Las etiquetas las pone después la clasificación."""
    now = now or datetime.now(timezone.utc)
    wanted = {d["equipment_id"]: d.get("tag") for d in documents if d.get("equipment_id")}
    if not wanted:
        return 0
    have = {r["equipment_id"] for r in db.leer("equipment", ["equipment_id"], en={"equipment_id": list(wanted)})}
    rows = [{"equipment_id": e, "tag": (t or "").upper() or None, "created_at": now}
            for e, t in wanted.items() if e not in have]
    db.guardar("equipment", rows, "equipment_id")
    return len(rows)


def write_lineage(db, documents: list[dict], with_rev: bool = True, owner_id: str | None = None,
                  inherit: dict[str, str] | None = None) -> None:
    """Inserta las filas nuevas y actualiza el linaje de las que ya existían (y su revisión, salvo with_rev=False:
    el registro no cambia números de revisión), todo junto: con el equipo y la fila de acceso de cada plano nuevo
    (documents.doc_family_id apunta a plan_acl). owner_id: dueño de los planos nuevos que no son de datos_reto;
    inherit: plano nuevo → plano del que sale (acceso.ensure_plan_acl)."""
    from .acceso import ensure_plan_acl

    with db.transaccion():
        ensure_equipment(db, documents)
        ensure_plan_acl(db, documents, owner_id=owner_id, inherit=inherit)
        db.guardar("documents", documents, "doc_id", LINEAGE_COLS + (["rev"] if with_rev else []))
