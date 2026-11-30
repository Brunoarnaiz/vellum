"""Línea de comandos de la fase 01 (``python -m vellum ingesta …``).

    upload       CARPETA [--prefix datos_reto] [--force] [--dry-run]   ficheros locales → bucket documents
    register     [--prefix CARPETA] [--owner CORREO] [--dry-run]        bucket documents → documents, equipos y acceso
    preprocess   [--tag TAG ...] [--limit N] [--reprocess] [--not-route-a] [--ocr MOTOR] [--vision haiku|none]
                 [--no-tiles] [--workers N] [--batch N] [--dry-run]
    classify     [--tag TAG ...] [--all] [--llm] [--model haiku|sonnet] [--dry-run]
    review       [--list] | --tag TAG [--set ETIQUETA=VALOR ...] [--note TEXTO] [--dry-run]
    run          [--prefix CARPETA] [--owner CORREO] [--tag TAG ...] …  registro → preprocesado → clasificación
    planos       [--tag TAG ...] [--only-revised]
    link         --doc DOC (--to DOC | --unlink) [--rev N] [--dry-run]
    add-revision --of DOC FICHERO [--owner CORREO] [--user U] [--dry-run]
    access       [--tag TAG ...] | --plan DOC [--set EXAMPLE|PRIVATE] [--owner CORREO] [--share CORREO[:WRITE] ...]
                 [--unshare CORREO ...]                                 acceso por plano (tablas sec)
    users        [--list] | --email CORREO --role ADMIN|USER [--active|--inactive]
    azure-check  [PDF] [--page N]   (prueba la clave de Document Intelligence con una página)
    status
    reset        (--all | --doc DOC_ID ...) --yes

Opción común: ``--almacen supabase | local | local:<carpeta>`` (por defecto VELLUM_ALMACEN o supabase; ver
``vellum.core.almacen``). Sin IA por defecto: OCR con Tesseract, tablas con el OCR y clasificación solo con reglas.
La IA se pide con su flag (``--ocr auto|azure``, ``--vision haiku``, ``classify --llm``).

Viene de hack-tc03: ``ingest/cli.py``. Los Jobs y el orquestador que encadenan estos pasos llegan aparte.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import uuid
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

from vellum.core.almacen import Almacen, AlmacenError, conectar
from vellum.core.almacen.base import json_default

from . import config
from .acceso import AccessError
from .registro import build_registration
from .revisiones import load_documents, write_lineage

# Tablas silver de la fase 01 con su clave, en el orden en que se insertan (las claves foráneas mandan): la página
# primero, luego tablas y regiones (se apuntan entre sí, comprobación diferida), fragmentos, celdas y recortes.
SILVER = [("pages", "page_id"), ("detected_tables", "table_id"), ("page_regions", "region_id"),
          ("text_spans", "span_id"), ("table_cells", "cell_id"), ("page_tiles", "tile_id")]
CHILDREN_DELETE_ORDER = ["table_cells", "text_spans", "page_tiles", "page_regions", "detected_tables"]
CLASSIFY_DOC_COLS = ["equipment_id", "doc_type", "doc_type_confidence", "tag_source", "layout_family", "drawn_axis"]
OCR_CHOICES = ["tesseract", "auto", "azure", "none"]


def _run_id() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:6]


def unclassified(d: dict) -> bool:
    """Documento listo para el paso 2 y aún sin clasificar: PDF preprocesado o fichero que no es PDF (IFC).
    doc_type solo lo pone la clasificación (equipment_id ya lo pone el registro por el TAG)."""
    return bool(d.get("tag")) and d.get("doc_type") is None and (
        d.get("ingest_status") == "PREPROCESSED" or (d.get("file_ext") != "pdf" and d.get("ingest_status") == "UPLOADED"))


# ---------------------------------------------------------------- upload

def cmd_upload(db: Almacen, args) -> int:
    """Sube una carpeta local al bucket documents (la carga inicial del reto va a datos_reto/)."""
    src = Path(args.folder)
    if not src.is_dir():
        print(f"No existe la carpeta {src}", file=sys.stderr)
        return 2
    prefix = (args.prefix if args.prefix is not None else config.DATOS_RETO).strip("/")
    have = dict(db.listar(config.BUCKET_DOCUMENTS, prefix))
    pairs, skipped, packed, too_big = [], 0, [], []
    limit = config.storage_max_bytes()
    for p in sorted(src.rglob("*")):
        if not p.is_file() or p.name.startswith("."):
            continue
        key = f"{prefix}/{p.relative_to(src).as_posix()}" if prefix else p.relative_to(src).as_posix()
        if p.stat().st_size > limit:
            if p.suffix.lower() != ".ifc":
                too_big.append(p)
                continue
            # Un IFC de referencia que no cabe se sube como .ifcZIP (el formato comprimido del estándar, que
            # ifcopenshell abre igual): se lista con su clave nueva y se comprime solo si hay que subirlo.
            key = key[: -len(p.suffix)] + ".ifcZIP"
            if not args.force and key in have:
                skipped += 1
                continue
            packed.append(p.name)
            pairs.append((p, key))
            continue
        if not args.force and have.get(key) == p.stat().st_size:
            skipped += 1
            continue
        pairs.append((p, key))
    print(f"{len(pairs)} ficheros para subir a {config.BUCKET_DOCUMENTS}/{prefix or ''} · {skipped} ya estaban")
    for name in packed:
        print(f"   {name} pasa de {limit // 2**20} MB: se sube comprimido como .ifcZIP")
    for p in too_big:
        print(f"   ✗ {p.name} pasa de {limit // 2**20} MB (límite de Storage, VELLUM_STORAGE_MAX_MB): no se sube",
              file=sys.stderr)
    if args.dry_run or not pairs:
        print("Simulación: no se ha subido nada." if args.dry_run else "Nada que subir.")
        return 1 if too_big else 0
    work = config.out_dir() / "ifczip"
    pairs = [(_ifczip(p, work) if k.endswith(".ifcZIP") else p, k) for p, k in pairs]
    db.subir_varios(config.BUCKET_DOCUMENTS, pairs)
    if too_big:
        print(f"✓ Subidos {len(pairs)} ficheros; {len(too_big)} no caben en Storage", file=sys.stderr)
        return 1
    print(f"✓ Subidos {len(pairs)} ficheros. Falta registrarlos: python -m vellum ingesta register")
    return 0


def _ifczip(ifc: Path, work: Path) -> Path:
    """Comprime un IFC como .ifcZIP: un zip con el .ifc dentro, que es lo que abren ifcopenshell y los visores."""
    import zipfile
    work.mkdir(parents=True, exist_ok=True)
    out = work / (ifc.stem + ".ifcZIP")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        z.write(ifc, ifc.name)
    return out


# ---------------------------------------------------------------- register

def cmd_register(db: Almacen, args) -> int:
    prefix = (args.prefix or "").strip("/")
    print(f"Listando {config.BUCKET_DOCUMENTS}/{prefix} en {db.descripcion} …")
    listed = db.listar(config.BUCKET_DOCUMENTS, prefix)
    existing = load_documents(db)
    known = {e["storage_path"] for e in existing}
    files = [(key, db.bajar(config.BUCKET_DOCUMENTS, key) if key not in known else None, size) for key, size in listed]
    owner_id = _owner_id(db, args.owner)
    reg = build_registration(files, existing, args.owner or db.usuario)
    print(f"{len(listed)} ficheros · {reg.new} nuevos ({reg.duplicates} duplicados) · {reg.already} ya registrados · "
          f"{reg.lineage_updates} cambios de linaje (plano, original, vigente) en los existentes")
    by_type = Counter((r.get("doc_type_hint"), r.get("ingest_status")) for r in reg.documents if "file_name" in r)
    for (t, st), n in sorted(by_type.items(), key=lambda x: str(x)):
        print(f"   {t or '-':16} {st:10} {n}")
    if args.dry_run or not reg.documents:
        print("Simulación: no se ha escrito nada." if args.dry_run else "Nada que registrar.")
        return 0
    write_lineage(db, reg.documents, with_rev=False, owner_id=owner_id)
    print(f"✓ Registrados {reg.new} documentos en documents ({db.descripcion})")
    return 0


# ---------------------------------------------------------------- preprocess

def cmd_preprocess(db: Almacen, args) -> int:
    from .preprocesado.documento import DocResult, process_document
    from .preprocesado.ocr import make_engine

    only_alert = getattr(args, "not_route_a", False)
    states = ["UPLOADED", "MEASURED", "FAILED"] + (["PREPROCESSED"] if args.reprocess or only_alert else [])
    # --not-route-a: solo los documentos con alguna página fuera de la ruta A (los que llevan la alerta de datos no
    # garantizados), para repetirlos con otro motor de OCR.
    docs = db.leer("documents", ["doc_id", "tag", "rev", "doc_type_hint", "storage_path", "data_alert"],
                   igual={"file_ext": "pdf"}, en={"ingest_status": states}, orden=["storage_path"])
    if only_alert:
        docs = [d for d in docs if d["data_alert"]]
    if args.tag:
        wanted = {t.upper() for t in args.tag}
        docs = [d for d in docs if (d.get("tag") or "").upper() in wanted]
    if args.limit:
        docs = docs[: args.limit]
    if not docs:
        print("No hay documentos pendientes de preprocesar.")
        return 0
    run_id = _run_id()
    run_dir = config.out_dir() / run_id
    print(f"Preprocesando {len(docs)} documentos (run {run_id}, salida local {run_dir}) …")
    print(f"   OCR (rutas B y C): {_ocr_label(args.ocr)}")
    try:
        engine_ok = make_engine(args.ocr) is not None
    except Exception:  # noqa: BLE001
        engine_ok = False
    if not engine_ok and args.ocr != "none":
        print("No hay motor de OCR: las páginas de las rutas B y C se quedarían sin texto. Instala Tesseract "
              "(sudo apt install tesseract-ocr tesseract-ocr-spa), configura Azure DI o pasa --ocr none a propósito.",
              file=sys.stderr)
        return 2
    vision_mode = getattr(args, "vision", "none")
    label, vision_error = _vision_label(vision_mode, args.ocr)
    print(f"   Tablas de las rutas C y mixta: {label}")
    if vision_error:
        print(f"No se puede llamar al modelo con visión ({vision_error}). Pon ANTHROPIC_API_KEY en el .env o pasa "
              "--vision none (las tablas se quedarían con el OCR).", file=sys.stderr)
        return 2
    for d in docs:
        d["_local"] = str(db.bajar(config.BUCKET_DOCUMENTS, d["storage_path"]))

    batch = max(1, args.batch)
    totals: Counter = Counter()
    t0 = time.time()
    for start in range(0, len(docs), batch):
        chunk = docs[start:start + batch]
        with ProcessPoolExecutor(max_workers=max(1, args.workers)) as ex:
            futs = [ex.submit(process_document, {k: v for k, v in d.items() if not k.startswith("_")}, d["_local"],
                              str(run_dir), config.DERIVED_ROOT, not args.no_tiles, args.ocr, vision_mode)
                    for d in chunk]
            results = []
            for d, f in zip(chunk, futs):
                try:
                    results.append(f.result())
                except Exception as e:  # noqa: BLE001  el proceso hijo murió (memoria, fallo de MuPDF): solo ese documento
                    err = f"{type(e).__name__}: {e}"
                    results.append(DocResult(doc_id=d["doc_id"], error=err, doc_update={
                        "doc_id": d["doc_id"], "ingest_status": "FAILED", "ingest_error": err[:2000]}))
        rows: dict[str, list[dict]] = {t: [] for t, _ in SILVER}
        images, updates, failed = [], [], []
        for d, r in zip(chunk, results):
            name = Path(d["storage_path"]).name
            if r.error:
                print(f"   ✗ {name}: {r.error}")
                totals["fallidos"] += 1
            else:
                print(f"   ✓ {name}: {len(r.pages)} pág · {len(r.spans)} textos · {len(r.tables)} tablas · "
                      f"{len(r.cells)} celdas · {len(r.regions)} regiones · {len(r.tiles)} recortes")
            for note in r.notes:
                print(f"        {note}")
            if r.doc_update.get("data_alert"):
                totals["con alerta"] += 1
            totals["visión llamadas"] += r.vision_calls
            totals["visión entrada"] += r.vision_tokens[0]
            totals["visión salida"] += r.vision_tokens[1]
            rows["pages"] += r.pages
            rows["page_regions"] += r.regions
            rows["page_tiles"] += r.tiles
            rows["text_spans"] += r.spans
            rows["detected_tables"] += r.tables
            rows["table_cells"] += r.cells
            images += r.images
            if r.error:     # un FAILED solo cambia estado y error: conserva page_count y lo que ya tuviera
                failed.append({k: r.doc_update[k] for k in ("doc_id", "ingest_status", "ingest_error")})
            else:
                updates.append(r.doc_update)
        for t, _ in SILVER:
            totals[t] += len(rows[t])
        part = f"b{start // batch:03d}"
        if args.dry_run:
            _write_local(rows, run_dir / part)
            continue
        db.subir_varios(config.BUCKET_PAGES, [(Path(a), b) for a, b in images])
        totals["fallidos"] += save_batch(db, rows, updates, failed,
                                         {d["doc_id"]: Path(d["storage_path"]).name for d in chunk})
    print(f"{'Simulación terminada' if args.dry_run else '✓ Cargado'} en {time.time() - t0:.0f}s: "
          + " · ".join(f"{t}={totals[t]}" for t, _ in SILVER)
          + (f" · fallidos={totals['fallidos']}" if totals["fallidos"] else "")
          + (f" · ⚠ con alerta de datos no garantizados={totals['con alerta']} (siguen el proceso)"
             if totals["con alerta"] else ""))
    if totals["visión llamadas"]:
        print(f"   Tablas leídas con visión: {totals['visión llamadas']} llamadas · {totals['visión entrada']:,} tokens "
              f"de entrada y {totals['visión salida']:,} de salida".replace(",", "."))
    if args.dry_run:
        print(f"Filas (JSON) e imágenes en {run_dir} (no se ha subido ni escrito nada)")
    return 1 if totals["fallidos"] else 0


def save_batch(db: Almacen, rows: dict[str, list[dict]], updates: list[dict], failed: list[dict],
               names: dict[str, str]) -> int:
    """Guarda un lote de una vez y, si el almacén lo rechaza, documento a documento: el que no entra queda FAILED con
    el error y el resto del lote se guarda (antes, un solo documento malo paraba el preprocesado entero). Devuelve
    cuántos documentos fallaron al guardar."""
    try:
        save_silver(db, rows, updates + failed)
        return 0
    except Exception as e:  # noqa: BLE001
        batch_error = e
    if len(updates) > 1:
        print(f"   ⚠ El lote no entró de una vez ({type(batch_error).__name__}): se guarda documento a documento")
    bad = 0
    for u in updates:
        did = u["doc_id"]
        try:
            if len(updates) == 1:
                raise batch_error                      # un lote de un solo documento ya se ha intentado
            save_silver(db, {t: [r for r in rows[t] if r.get("doc_id") == did] for t, _ in SILVER}, [u])
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__} al guardar: {e}"
            print(f"   ✗ {names.get(did, did)}: {err}")
            db.actualizar("documents", [{"doc_id": did, "ingest_status": "FAILED", "ingest_error": err[:2000]}],
                          "doc_id")
            bad += 1
    if failed:
        db.actualizar("documents", failed, "doc_id")
    return bad


def save_silver(db: Almacen, rows: dict[str, list[dict]], doc_updates: list[dict]) -> None:
    """Las filas de un lote, todo o nada: las páginas se actualizan en su sitio (las citan classifications) y el
    resto de filas de esas páginas se sustituye. Después, el estado de cada documento."""
    page_ids = [p["page_id"] for p in rows["pages"]]
    with db.transaccion():
        if page_ids:
            db.guardar("pages", rows["pages"], "page_id", "*")
            for t in CHILDREN_DELETE_ORDER:
                db.borrar(t, en={"page_id": page_ids})
            for t, key in SILVER[1:]:
                db.guardar(t, rows[t], key)
        db.actualizar("documents", doc_updates, "doc_id")


def _ocr_label(name: str) -> str:
    from .preprocesado.ocr import AzureDI, make_engine, tesseract_langs
    try:
        engine = make_engine(name)
    except Exception as e:  # noqa: BLE001
        return f"no disponible ({e})"
    if engine is None:
        return "ninguno: las páginas de las rutas B y C se quedan sin texto"
    if isinstance(engine, AzureDI):
        return (f"Azure Document Intelligence, modelo {engine.model} (rutas B y C, texto y tablas)"
                + ("; Tesseract de reserva si falla" if tesseract_langs() else "; sin Tesseract de reserva"))
    return f"Tesseract ({engine.langs})"


def _vision_label(mode: str, ocr_name: str) -> tuple[str, str | None]:
    """Texto para la consola y, si hace falta el modelo y no hay credenciales, el motivo."""
    from .preprocesado import vision
    from .preprocesado.ocr import AzureLayout, make_engine
    if mode == "none":
        return "con el OCR (sin visión)", None
    try:
        azure = isinstance(make_engine(ocr_name), AzureLayout)
    except Exception:  # noqa: BLE001
        azure = False
    if azure:
        return "las del modelo de maquetación de Azure (la visión no hace falta)", None
    err = vision.session_error()
    model = vision.TableVision()
    return (f"leídas con visión: {vision.short_model(model.model)} a {config.VISION_DPI} ppp, "
            f"{vision.short_model(model.fallback)} si no cuadra con la rejilla"), err


def _write_local(rows: dict[str, list[dict]], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for t, rs in rows.items():
        if rs:
            (out / f"{t}.json").write_text(json.dumps(rs, default=json_default, ensure_ascii=False))


# ---------------------------------------------------------------- paso 2: clasificar y enrutar

def cmd_classify(db: Almacen, args) -> int:
    from .clasificacion import LlmClassifier, classify_tag, load_equipment, load_evidence, load_profiles, thumbnail

    now = datetime.now(timezone.utc)
    tags = [t.upper() for t in args.tag] if args.tag else None
    if not tags and not args.all:
        # Por defecto, los equipos con algún documento sin clasificar (cargas nuevas o una revisión subida).
        tags = sorted({d["tag"].upper() for d in db.leer("documents", ["tag", "doc_type", "ingest_status", "file_ext"])
                       if unclassified(d)})
        if not tags:
            print("No hay equipos con documentos pendientes de clasificar (usa --tag o --all para reclasificar).")
            return 0
    evidence = load_evidence(db, tags, config.PREPROC_VERSION)
    previous = load_equipment(db, list(evidence))

    def image_loader(page: dict) -> bytes | None:
        return thumbnail(db.bajar(config.BUCKET_PAGES, page["overview_path"])) if page.get("overview_path") else None

    if not evidence:
        print("No hay documentos preprocesados de esos equipos.")
        return 0
    profiles = load_profiles(db)
    if not profiles:
        print("processing_profiles está vacío: aplica las migraciones (make db-push)", file=sys.stderr)
        return 1
    llm = LlmClassifier(args.model) if args.llm else None
    print(f"Clasificando {len(evidence)} equipos ({sum(len(v) for v in evidence.values())} documentos) · "
          f"{'solo reglas' if llm is None else 'reglas + ' + llm.model_name} …")
    results = []
    counts: Counter = Counter()
    for tag in sorted(evidence):
        res = classify_tag(tag, evidence[tag], profiles, previous.get(tag), llm, image_loader, now)
        results.append(res)
        e = res.equipment
        counts[e["classification_status"]] += 1
        mark = "✓" if e["classification_status"] in ("AUTO_OK", "CONFIRMED", "OVERRIDDEN") else "⚠"
        print(f"   {mark} {tag:10} {e['equipment_class']:17} {e['support_type']:20} {e['profile_id'] or '-':15} "
              f"{e['classification_status']:12} confianza {float(e['labels_confidence'] or 0):.2f}"
              + ("" if res.changed else " · sin cambios"))
        llm_by = {p.label: p for p in res.proposals if p.source == "LLM"}
        for label in ("EQUIPMENT_CLASS", "SUPPORT_TYPE"):
            d = res.decisions.get(label)
            if d and label in llm_by and llm_by[label].value != d.value:
                print(f"        LLM propone {label} = {llm_by[label].value} ({llm_by[label].confidence:.2f})")
        for note in res.notes:
            print(f"        {note}")
        for u in res.doc_updates:
            ev = next(x for x in evidence[tag] if x.doc_id == u["doc_id"])
            if u.get("doc_type") and u["doc_type"] != ev.doc.get("doc_type_hint"):
                print(f"        {ev.doc.get('file_name')}: el contenido dice {u['doc_type']}, el nombre {ev.doc.get('doc_type_hint')}")
    summary = " · ".join(f"{k}={v}" for k, v in sorted(counts.items()))
    if args.dry_run:
        out = config.out_dir() / "classify_dry_run.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps([{"tag": r.tag, "equipment": r.equipment, "notes": r.notes, "documents": r.doc_updates,
                                    "proposals": [p.row(now) for p in r.proposals]} for r in results],
                                  default=str, ensure_ascii=False, indent=1))
        print(f"Simulación: {summary}. Detalle en {out} (no se ha escrito nada).")
        return 0
    write_classification(db, results, now)
    print(f"✓ Clasificados {len(results)} equipos: {summary}")
    if counts["NEEDS_REVIEW"]:
        print("   Los NEEDS_REVIEW se confirman o corrigen con: python -m vellum ingesta review --tag TAG "
              "[--set ETIQUETA=VALOR]")
    return 0


def _equipment_update_cols(db: Almacen) -> list[str]:
    return [c for c in db.columnas("equipment") if c not in ("equipment_id", "created_at")]


def write_classification(db: Almacen, results, now) -> None:
    with db.transaccion():
        eq_rows = [r.equipment for r in results if r.changed]
        db.guardar("equipment", eq_rows, "equipment_id", _equipment_update_cols(db))
        props = {}
        for r in results:
            for p in r.proposals:
                props[p.classification_id] = p.row(now)
        if props:
            db.guardar("classifications", list(props.values()), "classification_id", ["is_applied"])
            # Las propuestas automáticas anteriores de estos equipos que ya no se aplican dejan de estarlo
            applied = {cid for cid, row in props.items() if row["is_applied"]}
            eids = [r.equipment["equipment_id"] for r in results]
            stale = [{"classification_id": c["classification_id"], "is_applied": False}
                     for c in db.leer("classifications", ["classification_id", "source"], igual={"is_applied": True},
                                      en={"equipment_id": eids})
                     if c["source"] != "HUMAN" and c["classification_id"] not in applied]
            db.actualizar("classifications", stale, "classification_id")
        docs = [{k: u[k] for k in ["doc_id", *CLASSIFY_DOC_COLS] if k in u} for r in results for u in r.doc_updates]
        db.actualizar("documents", docs, "doc_id")


def cmd_review(db: Almacen, args) -> int:
    from .clasificacion import EQUIPMENT_COLUMN, apply_review, load_equipment, load_profiles

    if args.list or not args.tag:
        rows = db.leer("equipment", ["tag", "equipment_class", "support_type", "profile_id", "labels_confidence",
                                     "review_reason"], igual={"classification_status": "NEEDS_REVIEW"}, orden=["tag"])
        if not rows:
            print("No hay equipos pendientes de revisión.")
        for r in rows:
            print(f"   ⚠ {r['tag']:10} {r['equipment_class'] or '-':17} {r['support_type'] or '-':20} "
                  f"{r['profile_id'] or '-':15} confianza {float(r['labels_confidence'] or 0):.2f}\n"
                  f"        {r['review_reason'] or ''}")
        return 0
    tag = args.tag.upper()
    prev = load_equipment(db, [tag]).get(tag)
    if not prev:
        print(f"{tag} no está clasificado: clasifícalo antes (python -m vellum ingesta classify --tag {tag})",
              file=sys.stderr)
        return 1
    sets = {}
    for item in args.set or []:
        k, _, v = item.partition("=")
        sets[k.strip()] = v.strip()
    user = db.usuario
    now = datetime.now(timezone.utc)
    try:
        eq, props, changed = apply_review(prev, sets, user, args.note, load_profiles(db), now)
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    print(f"{tag}: " + " · ".join(f"{k}={eq[c]}" for k, c in EQUIPMENT_COLUMN.items()) + f" · perfil {eq['profile_id']}")
    print(f"   {prev['classification_status']} → {eq['classification_status']}"
          + (f" (corrige {', '.join(changed)})" if changed else "") + f" · versión de etiquetas {eq['label_version']}")
    if args.dry_run:
        print("Simulación: no se ha escrito nada.")
        return 0
    with db.transaccion():
        db.guardar("equipment", [eq], "equipment_id", _equipment_update_cols(db))
        if changed:
            stale = [{"classification_id": c["classification_id"], "is_applied": False}
                     for c in db.leer("classifications", ["classification_id"], igual={
                         "is_applied": True, "equipment_id": eq["equipment_id"]}, en={"label": changed})]
            db.actualizar("classifications", stale, "classification_id")
        db.guardar("classifications", [p.row(now) for p in props], "classification_id", ["is_applied"])
    print(f"✓ {tag} {eq['classification_status']} por {user}")
    return 0


def cmd_run(db: Almacen, args) -> int:
    """Registro → preprocesado → clasificación: el flujo entero hasta equipment."""
    steps = [("registro", cmd_register, argparse.Namespace(prefix=args.prefix, owner=args.owner, dry_run=False)),
             ("preprocesado", cmd_preprocess, argparse.Namespace(
                 dry_run=False, reprocess=False, not_route_a=False, tag=args.tag, limit=None, no_tiles=args.no_tiles,
                 workers=args.workers, batch=args.batch, ocr=args.ocr, vision=args.vision)),
             ("clasificación", cmd_classify, argparse.Namespace(
                 dry_run=False, tag=args.tag, all=False, llm=args.llm, model=args.model))]
    worst = 0
    for name, fn, ns in steps:
        print(f"\n━━ {name} ━━")
        rc = fn(db, ns)
        if rc == 2 or (rc and name == "registro"):
            print(f"✗ El paso {name} falló: se para el flujo", file=sys.stderr)
            return rc
        worst = max(worst, rc)
    print()
    cmd_status(db, argparse.Namespace())
    return worst


# ---------------------------------------------------------------- planos y revisiones

def _print_family(family: list[dict], mark: str | None = None) -> None:
    from .revisiones import as_bool, as_int
    for r in family:
        rev = as_int(r.get("rev"))
        role = "original" if not r.get("revision_of_doc_id") else "revisión"
        print(f"      {'→' if r['doc_id'] == mark else ' '} rev {'-' if rev is None else rev:<3} {role:9} "
              f"{'vigente' if as_bool(r.get('is_latest')) else '':8} {(r.get('lineage_source') or '-'):10} "
              f"{r['file_name']}  [{r['doc_id']}]")


def cmd_planos(db: Almacen, args) -> int:
    """Lista los planos con sus revisiones: lo que se necesita para enlazarlos a mano."""
    from .revisiones import family_of
    rows = load_documents(db)
    seen: set[str] = set()
    wanted = {t.upper() for t in args.tag or []}
    for r in sorted(rows, key=lambda r: (r.get("tag") or "~", r.get("doc_type_hint") or "", r["storage_path"])):
        if r["doc_family_id"] in seen or r.get("ingest_status") == "DUPLICATE":
            continue
        seen.add(r["doc_family_id"])
        if wanted and (r.get("tag") or "").upper() not in wanted:
            continue
        family = family_of(rows, r)
        if args.only_revised and len(family) < 2:
            continue
        print(f"   {r.get('tag') or '(sin TAG)'} · {r.get('doc_type_hint')} · plano {r['doc_family_id']}")
        _print_family(family)
    return 0


def cmd_link(db: Almacen, args) -> int:
    """Enlace a mano: este documento es revisión del plano de aquel (o es un plano propio, con --unlink)."""
    from .revisiones import RevisionError, family_of, find, plan_link
    if bool(args.to) == bool(args.unlink):
        print("Indica --to DOCUMENTO (su plano) o --unlink (plano propio)", file=sys.stderr)
        return 2
    rows = load_documents(db)
    try:
        before = find(rows, args.doc)["doc_family_id"]
        doc, changes = plan_link(rows, args.doc, None if args.unlink else args.to, args.rev)
    except RevisionError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    for r in rows:   # para enseñar cómo queda
        r.update(next((c for c in changes if c["doc_id"] == r["doc_id"]), {}))
    print(f"   {doc['file_name']} → plano {doc['doc_family_id']}")
    _print_family(family_of(rows, doc), mark=doc["doc_id"])
    if not changes:
        print("Ya estaba así: nada que cambiar.")
        return 0
    if args.dry_run:
        print(f"Simulación: cambiarían {len(changes)} documentos; no se ha escrito nada.")
        return 0
    if doc["doc_family_id"] != before and not args.unlink:
        old, new = (db.leer("plan_acl", ["visibility"], igual={"doc_family_id": f}) for f in (before, doc["doc_family_id"]))
        if old and new and old[0]["visibility"] != new[0]["visibility"]:
            print(f"   ⚠ El documento pasa de un plano {old[0]['visibility']} a uno {new[0]['visibility']}: "
                  "ahora lo ve quien ve su plano nuevo")
    write_lineage(db, changes, inherit={doc["doc_family_id"]: before})
    print(f"✓ Enlace fijado a mano ({len(changes)} documentos actualizados)")
    return 0


def cmd_add_revision(db: Almacen, args) -> int:
    """Lo mismo que el botón «añadir revisión» del dashboard."""
    from .revisiones import RevisionError, add_revision, family_of
    try:
        user_id = _owner_id(db, args.owner)
        new = add_revision(db, args.of, Path(args.file), user=args.user or args.owner, dry_run=args.dry_run,
                           user_id=user_id)
    except RevisionError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    print(f"   {new['file_name']} entra como revisión {new['rev']} del plano {new['doc_family_id']}"
          f" (original {new['revision_of_doc_id']}, sustituye a {new['supersedes_doc_id']})")
    if args.dry_run:
        print("Simulación: no se ha subido ni escrito nada.")
        return 0
    rows = load_documents(db)
    _print_family(family_of(rows, next(r for r in rows if r["doc_id"] == new["doc_id"])), mark=new["doc_id"])
    print(f"✓ Revisión registrada: doc_id {new['doc_id']}. Falta preprocesarla: python -m vellum ingesta preprocess")
    return 0


# ---------------------------------------------------------------- prueba de Azure

def cmd_azure_check(db: Almacen | None, args) -> int:
    """Envía una página al modelo de maquetación y enseña qué devuelve. No toca el almacén ni escribe nada."""
    import pymupdf

    from .preprocesado import ocr
    endpoint, key = ocr.azure_credentials()
    if not (endpoint and key):
        print("Faltan AZURE_DI_ENDPOINT y AZURE_DI_KEY (en el entorno o en el .env de la raíz del repo).", file=sys.stderr)
        return 2
    if not args.pdf:
        print("Indica un PDF local: python -m vellum ingesta azure-check FICHERO.pdf [--page N]", file=sys.stderr)
        return 2
    pdf = Path(args.pdf)
    if not pdf.is_file():
        print(f"No existe {pdf}", file=sys.stderr)
        return 2
    engine = ocr.AzureLayout(endpoint, key)
    with pymupdf.open(pdf) as d:
        page = d[args.page - 1]
        if page.rotation:
            page.set_rotation(0)
        t0 = time.time()
        try:
            lay = engine.layout(page)
        except Exception as e:  # noqa: BLE001
            print(f"✗ {type(e).__name__}: {e}", file=sys.stderr)
            return 1
    words = [w for ln in lay.lines for w in ln.words]
    confs = sorted(w[2] for w in words)
    print(f"✓ {pdf.name} p{args.page} · enviada como {lay.sent_as} · {time.time() - t0:.0f} s · "
          f"API {'Form Recognizer 2023-07-31' if engine.legacy else engine.api_version}"
          f" · extras: {', '.join(engine.features) or 'ninguno'}")
    print(f"   {len(lay.lines)} líneas, {len(words)} palabras ({lay.words_dropped} descartadas) · confianza mediana "
          f"{confs[len(confs) // 2]:.2f}, 10 % más bajo {confs[len(confs) // 10]:.2f}" if confs else "   sin texto")
    angles = Counter(int(round(ln.angle / 90.0)) % 4 * 90 for ln in lay.lines)
    print(f"   orientación de las líneas: {dict(sorted(angles.items()))}")
    for i, t in enumerate(lay.tables):
        filled = sum(1 for c in t.cells if c.text.strip())
        print(f"   tabla {i + 1}: {t.n_rows} filas × {t.n_cols} columnas, {filled} celdas con texto")
        for r in range(min(t.n_rows, args.rows)):
            row = sorted((c for c in t.cells if c.row == r), key=lambda c: c.col)
            print("      " + " | ".join(c.text.replace("\n", " ")[:14] for c in row))
    return 0


# ---------------------------------------------------------------- acceso por plano (tablas sec)

def _owner_id(db: Almacen, email: str | None) -> str | None:
    """user_id de app_users por correo (AccessError si no existe), o None sin correo."""
    from .acceso import user_by_email
    return user_by_email(db, email)["user_id"] if email else None


def _emails(db: Almacen) -> dict:
    return {u["user_id"]: u["email"] for u in db.leer("app_users", ["user_id", "email"])}


def _resolve_plan(db: Almacen, ref: str) -> tuple[str, list[dict]]:
    """Plano por doc_family_id, doc_id o nombre de fichero de cualquiera de sus documentos."""
    from .revisiones import family_of, find
    rows = load_documents(db)
    if any(r["doc_family_id"] == ref for r in rows):
        fam = ref
    else:
        fam = find(rows, ref)["doc_family_id"]
    return fam, family_of(rows, {"doc_family_id": fam})


def cmd_access(db: Almacen, args) -> int:
    """Lista el acceso de los planos o cambia el de uno: visibilidad, dueño y con quién se comparte."""
    from .acceso import change_plan, plan_access, user_by_email
    from .revisiones import RevisionError
    emails = _emails(db)
    if not args.plan:
        docs = load_documents(db)
        wanted = {t.upper() for t in args.tag or []}
        members: dict[str, list[str]] = {}
        for m in db.leer("plan_members"):
            members.setdefault(m["doc_family_id"], []).append(f"{emails.get(m['user_id'], m['user_id'])}:{m['access']}")
        for a in db.leer("plan_acl", orden=["doc_family_id"]):
            fam = [d for d in docs if d["doc_family_id"] == a["doc_family_id"] and d.get("ingest_status") != "DUPLICATE"]
            tag = next((d["tag"] for d in fam if d.get("tag")), None)
            if wanted and (tag or "").upper() not in wanted:
                continue
            names = ", ".join(sorted(d["file_name"] for d in fam)) or "(sin documentos)"
            owner = emails.get(a["owner_id"], a["owner_id"]) if a["owner_id"] else "-"
            shared = f" · compartido con {', '.join(sorted(members[a['doc_family_id']]))}" \
                if a["doc_family_id"] in members else ""
            print(f"   {a['visibility']:8} {tag or '(sin TAG)':12} dueño {owner}{shared}\n"
                  f"            {names}  [{a['doc_family_id']}]")
        return 0
    try:
        fam, family = _resolve_plan(db, args.plan)
        owner = user_by_email(db, args.owner)["user_id"] if args.owner else None
        share = []
        for item in args.share or []:
            email, _, access = item.partition(":")
            share.append((user_by_email(db, email)["user_id"], (access or "READ").upper()))
        unshare = [user_by_email(db, e)["user_id"] for e in args.unshare or []]
        if args.set or owner or share or unshare:
            if args.dry_run:
                print("Simulación: no se ha cambiado nada.")
            else:
                change_plan(db, fam, by=db.usuario, visibility=args.set, owner_id=owner, share=share, unshare=unshare)
        acl, members = plan_access(db, fam)
    except RevisionError as e:
        print(f"✗ {e}", file=sys.stderr)
        return 1
    print(f"   plano {fam} · {acl['visibility']} · dueño {emails.get(acl['owner_id'], acl['owner_id']) or '-'}"
          f" · cambiado por {acl['set_by'] or '-'}")
    for m in members:
        print(f"      compartido con {emails.get(m['user_id'], m['user_id'])} ({m['access']})")
    for r in family:
        print(f"      {r['file_name']}  [{r['doc_id']}]")
    return 0


def cmd_users(db: Almacen, args) -> int:
    """Perfiles de usuario (app_users). Los usuarios se dan de alta en Supabase Auth; aquí solo cambia su rol."""
    from .acceso import set_role, user_by_email
    if args.email:
        if not args.role and args.active is None:
            print("Indica --role ADMIN|USER o --active/--inactive", file=sys.stderr)
            return 2
        user = user_by_email(db, args.email)
        if not args.dry_run:
            set_role(db, user["user_id"], (args.role or user["role"]).upper(), args.active, granted_by=db.usuario)
        print(f"{'Simulación: ' if args.dry_run else '✓ '}{user['email']} → {(args.role or user['role']).upper()}"
              + ("" if args.active is None else (" activo" if args.active else " inactivo")))
        return 0
    rows = db.leer("app_users", orden=["email"])
    if not rows:
        print("No hay usuarios: se crean solos al darse de alta en Supabase Auth.")
    for u in rows:
        print(f"   {u['role']:5} {'activo  ' if u['active'] is not False else 'inactivo'} {u['email'] or '-'}  "
              f"[{u['user_id']}]")
    return 0


# ---------------------------------------------------------------- status y reset

def cmd_status(db: Almacen, args) -> int:
    print(f"Almacén {db.descripcion}")
    for t in ["documents", "equipment", "classifications", "plan_acl", "plan_members"] + [t for t, _ in SILVER]:
        print(f"   {t:24} {db.contar(t):>8}")
    docs = db.leer("documents", ["file_name", "tag", "doc_type", "file_ext", "ingest_status", "data_alert",
                                 "data_alert_detail"], orden=["file_name"])
    for st, n in sorted(Counter(d["ingest_status"] for d in docs).items(), key=lambda x: str(x[0])):
        print(f"      documentos {st or '-':14} {n}")
    alerts = [d for d in docs if d["data_alert"]]
    if alerts:
        print(f"   ⚠ {len(alerts)} documentos con alerta de datos no garantizados (siguen el proceso):")
        for d in alerts:
            print(f"      {d['file_name']}: {(d['data_alert_detail'] or '').removeprefix('Datos no garantizados: ')}")
    acl = Counter(a["visibility"] for a in db.leer("plan_acl", ["visibility"]))
    if acl:
        print("   planos: " + " · ".join(f"{v} {n}" for v, n in sorted(acl.items())))
    eq = db.leer("equipment", ["tag", "equipment_class", "support_type", "profile_id", "classification_status",
                               "labels_confidence"], orden=["tag"])
    if eq:
        print(f"   Equipos ({len(eq)}):")
        for e in eq:
            st = e["classification_status"]
            mark = "⚠" if st == "NEEDS_REVIEW" else ("·" if st is None else "✓")
            print(f"      {mark} {e['tag'] or '-':10} {e['equipment_class'] or '-':17} {e['support_type'] or '-':20} "
                  f"{e['profile_id'] or '-':15} {st or 'sin clasificar':14} {float(e['labels_confidence'] or 0):.2f}")
    pend = sum(1 for d in docs if unclassified(d))
    if pend:
        print(f"   {pend} documentos preprocesados sin clasificar: python -m vellum ingesta classify")
    return 0


def cmd_reset(db: Almacen, args) -> int:
    if not args.yes:
        print("Borra filas de documents, de las tablas silver (y sus imágenes del bucket pages) y de classifications; "
              "con --all, también equipment y el acceso por plano (plan_acl, plan_members). Con --doc, el acceso del "
              "plano se queda (al volver a registrarlo recupera el mismo). Los ficheros del bucket documents y los "
              "perfiles de usuario se quedan. Repite con --yes.")
        return 2
    if args.all:
        ids = None
    else:
        ids = [i for i in args.doc if all(ch.isalnum() or ch == "-" for ch in i)]
        if not ids:
            print("Indica --all o --doc DOC_ID", file=sys.stderr)
            return 2
    with db.transaccion():
        if ids is None:
            for t in ["classifications", *CHILDREN_DELETE_ORDER, "pages", "documents", "plan_members", "plan_acl",
                      "equipment"]:
                print(f"   borrado {t}: {db.borrar(t, todo=True)}")
        else:
            page_ids = [p["page_id"] for p in db.leer("pages", ["page_id"], en={"doc_id": ids})]
            n = db.borrar("classifications", en={"doc_id": ids})
            n += db.borrar("classifications", en={"evidence_page_id": page_ids}) if page_ids else 0
            print(f"   borrado classifications: {n}")
            for t in [*CHILDREN_DELETE_ORDER, "pages"]:
                print(f"   borrado {t}: {db.borrar(t, en={'doc_id': ids})}")
            # Las revisiones que apuntan a los borrados se quedan sin enlace hasta el próximo register, que lo rehace
            for col in ("supersedes_doc_id", "revision_of_doc_id"):
                refs = db.leer("documents", ["doc_id"], en={col: ids})
                db.actualizar("documents", [{"doc_id": r["doc_id"], col: None} for r in refs if r["doc_id"] not in ids],
                              "doc_id")
            print(f"   borrado documents: {db.borrar('documents', en={'doc_id': ids})}")
    if ids is None:
        n = db.borrar_ficheros(config.BUCKET_PAGES, config.DERIVED_ROOT)
    else:
        n = sum(db.borrar_ficheros(config.BUCKET_PAGES, f"{config.DERIVED_ROOT}/{i}") for i in ids)
    print(f"   {n} imágenes borradas del bucket {config.BUCKET_PAGES}")
    return 0


# ---------------------------------------------------------------- main

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m vellum ingesta",
                                 description="Fase 01: subida, registro, preprocesado y clasificación")
    ap.add_argument("--almacen", help="supabase · local · local:<carpeta> (por defecto VELLUM_ALMACEN o supabase)")
    sub = ap.add_subparsers(dest="command", required=True)
    up = sub.add_parser("upload", help="carpeta local → bucket documents (por defecto bajo datos_reto/)")
    up.add_argument("folder")
    up.add_argument("--prefix", help="carpeta del bucket (por defecto datos_reto; '' para la raíz)")
    up.add_argument("--force", action="store_true", help="sube también los que ya están con el mismo tamaño")
    up.add_argument("--dry-run", action="store_true")
    r = sub.add_parser("register", help="bucket documents → documents (y equipos nuevos)")
    r.add_argument("--prefix", help="carpeta del bucket (por defecto, todo)")
    r.add_argument("--owner", metavar="CORREO", help="dueño de los planos nuevos subidos (no los de datos_reto, que "
                                                      "son de ejemplo); sin él solo los ven los ADMIN")
    r.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("preprocess", help="PDF registrados → seis tablas silver e imágenes en el bucket pages")
    p.add_argument("--tag", nargs="*")
    p.add_argument("--limit", type=int)
    p.add_argument("--reprocess", action="store_true", help="incluye los ya preprocesados")
    p.add_argument("--not-route-a", action="store_true",
                   help="solo los documentos con alguna página fuera de la ruta A (rutas B, C o mixta), aunque ya "
                        "estén preprocesados: para repetirlos con otro motor de OCR")
    p.add_argument("--no-tiles", action="store_true", help="sin recortes a 300 ppp (más rápido)")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--batch", type=int, default=6, help="documentos por lote de carga")
    p.add_argument("--dry-run", action="store_true", help="procesa y deja filas e imágenes en local, sin escribir")
    p.add_argument("--ocr", choices=OCR_CHOICES, default="tesseract",
                   help="motor de OCR: tesseract (por defecto) · auto = Document Intelligence si AZURE_DI_ENDPOINT y "
                        "AZURE_DI_KEY están en el entorno, si no Tesseract · azure · none")
    p.add_argument("--vision", choices=["haiku", "none"], default="none",
                   help="tablas con rejilla de las rutas C y mixta: none = se quedan con el OCR (por defecto); haiku = "
                        "las lee Claude Haiku a 300 ppp (Sonnet si no cuadra)")
    c = sub.add_parser("classify", help="paso 2: documentos preprocesados → classifications + equipment")
    c.add_argument("--tag", nargs="*")
    c.add_argument("--all", action="store_true", help="reclasifica todos los equipos (por defecto, los que tienen "
                                                     "documentos sin clasificar)")
    c.add_argument("--llm", action="store_true", help="añade la propuesta de Claude a las reglas")
    c.add_argument("--model", choices=["haiku", "sonnet"], help="modelo con --llm (por defecto VELLUM_LLM_MODEL o haiku)")
    c.add_argument("--dry-run", action="store_true")
    v = sub.add_parser("review", help="revisión humana: lista los NEEDS_REVIEW, confirma o corrige un equipo")
    v.add_argument("--list", action="store_true")
    v.add_argument("--tag")
    v.add_argument("--set", nargs="*", metavar="ETIQUETA=VALOR",
                   help="corrige etiquetas: EQUIPMENT_CLASS=COLUMN SUPPORT_TYPE=SKIRT …; sin --set confirma")
    v.add_argument("--note")
    v.add_argument("--dry-run", action="store_true")
    u = sub.add_parser("run", help="flujo entero: registro → preprocesado → clasificación")
    u.add_argument("--prefix", help="carpeta del bucket documents que se registra (por defecto, todo)")
    u.add_argument("--owner", metavar="CORREO", help="dueño de los planos nuevos subidos (como en register)")
    u.add_argument("--tag", nargs="*")
    u.add_argument("--no-tiles", action="store_true")
    u.add_argument("--workers", type=int, default=4)
    u.add_argument("--batch", type=int, default=6)
    u.add_argument("--ocr", choices=OCR_CHOICES, default="tesseract")
    u.add_argument("--vision", choices=["haiku", "none"], default="none")
    u.add_argument("--llm", action="store_true")
    u.add_argument("--model", choices=["haiku", "sonnet"])
    pl = sub.add_parser("planos", help="lista los planos con sus revisiones (doc_id, revisión, cómo se enlazó)")
    pl.add_argument("--tag", nargs="*")
    pl.add_argument("--only-revised", action="store_true", help="solo los planos con más de una revisión")
    lk = sub.add_parser("link", help="enlace a mano: un documento es revisión del plano de otro")
    lk.add_argument("--doc", required=True, help="doc_id o nombre de fichero del documento que se enlaza")
    lk.add_argument("--to", help="doc_id o nombre de cualquier documento del plano al que pertenece")
    lk.add_argument("--unlink", action="store_true", help="lo deja como plano propio")
    lk.add_argument("--rev", type=int, help="número de revisión (por defecto, el que ya tiene)")
    lk.add_argument("--dry-run", action="store_true")
    ar = sub.add_parser("add-revision", help="añade un PDF como la siguiente revisión de un plano (botón del dashboard)")
    ar.add_argument("--of", required=True, help="doc_id o nombre de cualquier documento del plano")
    ar.add_argument("file", help="fichero local de la revisión")
    ar.add_argument("--owner", metavar="CORREO", help="usuario que la sube: tiene que poder escribir en el plano "
                                                       "(dueño, ADMIN o compartido con WRITE)")
    ar.add_argument("--user", help="nombre en uploaded_by (por defecto, el correo de --owner o VELLUM_USUARIO)")
    ar.add_argument("--dry-run", action="store_true")
    az = sub.add_parser("azure-check", help="prueba la clave de Document Intelligence con una página (no escribe nada)")
    az.add_argument("pdf", nargs="?", help="PDF local")
    az.add_argument("--page", type=int, default=1)
    az.add_argument("--rows", type=int, default=6, help="filas de cada tabla que se enseñan")
    ac = sub.add_parser("access", help="acceso por plano: lista, visibilidad, dueño y con quién se comparte")
    ac.add_argument("--tag", nargs="*", help="al listar, solo los planos de esos equipos")
    ac.add_argument("--plan", help="doc_family_id, doc_id o nombre de cualquier documento del plano")
    ac.add_argument("--set", choices=["EXAMPLE", "PRIVATE"], help="EXAMPLE = lo ve todo el mundo; PRIVATE = su dueño, "
                                                                  "los ADMIN y los miembros")
    ac.add_argument("--owner", metavar="CORREO", help="nuevo dueño del plano")
    ac.add_argument("--share", nargs="*", metavar="CORREO[:WRITE]", help="comparte el plano (READ por defecto)")
    ac.add_argument("--unshare", nargs="*", metavar="CORREO")
    ac.add_argument("--dry-run", action="store_true")
    us = sub.add_parser("users", help="perfiles de usuario: lista o cambia el rol (ADMIN, USER)")
    us.add_argument("--list", action="store_true")
    us.add_argument("--email")
    us.add_argument("--role", choices=["ADMIN", "USER"])
    us.add_argument("--active", dest="active", action="store_const", const=True, default=None)
    us.add_argument("--inactive", dest="active", action="store_const", const=False)
    us.add_argument("--dry-run", action="store_true")
    sub.add_parser("status", help="filas por tabla y equipos")
    z = sub.add_parser("reset", help="borra la carga (para repetirla)")
    z.add_argument("--all", action="store_true")
    z.add_argument("--doc", nargs="*", default=[])
    z.add_argument("--yes", action="store_true")
    return ap


COMMANDS = {"upload": cmd_upload, "register": cmd_register, "preprocess": cmd_preprocess, "classify": cmd_classify,
            "review": cmd_review, "run": cmd_run, "status": cmd_status, "reset": cmd_reset, "planos": cmd_planos,
            "link": cmd_link, "add-revision": cmd_add_revision, "azure-check": cmd_azure_check, "access": cmd_access,
            "users": cmd_users}


def main(argv: list[str] | None = None, db: Almacen | None = None) -> int:
    """``db``: un almacén ya abierto (tests); si no, el de --almacen o VELLUM_ALMACEN."""
    args = build_parser().parse_args(argv)
    own = db is None
    try:
        if args.command == "azure-check":
            from vellum.core.almacen import cargar_env
            cargar_env()
            return cmd_azure_check(None, args)
        db = db or conectar(args.almacen)
        return COMMANDS[args.command](db, args)
    except (AlmacenError, AccessError) as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    finally:
        if own and db is not None:
            db.cerrar()
