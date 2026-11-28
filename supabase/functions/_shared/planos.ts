// Planos y revisiones: la fila nueva de documents para «subir revisión» y «subir plano», sin escribir nada.
//
// Port de src/vellum/fase01_ingesta/revisiones.py (chain, lineage_changes, snapshot, next_rev, plan_revision) y de
// plan_plano de hack-tc03 (dashboard/altas.py), que en vellum aún no tenía equivalente. Mismas claves de Storage,
// mismos ids y mismo linaje que el worker Python; tests/web/test_paridad_planos.py compara las dos implementaciones.
//
// Única diferencia buscada: si el nombre del fichero tiene caracteres que Storage no admite en una clave (tildes, ñ…),
// la clave usa una versión saneada del nombre (file_name guarda el original). Con esos nombres Python fallaría al subir.

import { docFamilyIdFor, docIdFor, equipmentIdFor, parseName } from "./ids.ts";

export const UPLOADS = "uploads"; // carpeta de lo subido en el bucket documents (config.UPLOADS)
export const TIPOS = ["GA", "DATASHEET", "ORIENTATION", "STRUCTURE", "REFERENCE_MODEL", "OTHER"] as const;
export const TAG_RE = /^[A-Z0-9][A-Z0-9-]{0,38}[A-Z0-9]$/;
const EXPLICIT = new Set(["MANUAL", "DASHBOARD"]);

export class RevisionError extends Error {
  /** Documento ya registrado con el mismo contenido (para que la función decida qué contar de él) */
  duplicado?: Fila;
  constructor(msg: string, duplicado?: Fila) {
    super(msg);
    this.duplicado = duplicado;
  }
}

/** Una fila de documents con las columnas que usa el linaje (DOC_COLS de revisiones.py, más doc_type). */
export interface Fila {
  doc_id: string;
  storage_path: string | null;
  content_sha256: string | null;
  tag: string | null;
  doc_type?: string | null;
  doc_type_hint: string | null;
  rev: number | null;
  uploaded_at?: string | null;
  ingest_status: string | null;
  is_latest: boolean | null;
  supersedes_doc_id: string | null;
  doc_family_id: string;
  revision_of_doc_id: string | null;
  lineage_source: string | null;
  source_area?: string | null;
  file_name: string | null;
  equipment_id: string | null;
  uploaded_by?: string | null;
  [k: string]: unknown;
}

export interface Linaje {
  doc_id: string;
  is_latest: boolean;
  supersedes_doc_id: string | null;
  revision_of_doc_id: string | null;
  doc_family_id: string;
  lineage_source: string | null;
  rev: number | null;
}

const cmp = (a: string, b: string) => (a < b ? -1 : a > b ? 1 : 0); // orden de str en Python (por código)
const orden = (a: Fila, b: Fila) => ((a.rev ?? -1) - (b.rev ?? -1)) || cmp(a.storage_path ?? "", b.storage_path ?? "");
const asInt = (v: unknown) => (v == null ? null : Number(v));
const asBool = (v: unknown) => (v == null ? null : String(v).toLowerCase() === "true");

/** doc_id → is_latest, supersedes_doc_id y revision_of_doc_id según el plano y la revisión. Los duplicados no cuentan. */
export function chain(rows: Fila[]) {
  const out = new Map<string, { is_latest: boolean; supersedes_doc_id: string | null; revision_of_doc_id: string | null }>();
  const families = new Map<string, Fila[]>();
  for (const r of rows) {
    if (r.ingest_status === "DUPLICATE") out.set(r.doc_id, { is_latest: false, supersedes_doc_id: null, revision_of_doc_id: null });
    else families.set(r.doc_family_id, [...(families.get(r.doc_family_id) ?? []), r]);
  }
  for (const group of families.values()) {
    group.sort(orden);
    group.forEach((r, i) => out.set(r.doc_id, {
      is_latest: i === group.length - 1,
      supersedes_doc_id: i > 0 ? group[i - 1].doc_id : null,
      revision_of_doc_id: i > 0 ? group[0].doc_id : null,
    }));
  }
  return out;
}

type Foto = Map<string, { is_latest: boolean | null; supersedes_doc_id: string | null; doc_family_id: string; revision_of_doc_id: string | null; lineage_source: string | null; rev: number | null }>;

export function snapshot(rows: Fila[]): Foto {
  return new Map(rows.map((r) => [r.doc_id, {
    is_latest: asBool(r.is_latest), supersedes_doc_id: r.supersedes_doc_id ?? null, doc_family_id: r.doc_family_id,
    revision_of_doc_id: r.revision_of_doc_id ?? null, lineage_source: r.lineage_source ?? null, rev: asInt(r.rev),
  }]));
}

/** Filas (doc_id + linaje + rev) cuyo linaje ya no coincide con lo guardado (before). */
export function lineageChanges(rows: Fila[], before: Foto): Linaje[] {
  const want = chain(rows);
  const out: Linaje[] = [];
  for (const r of rows) {
    const w = want.get(r.doc_id)!;
    const now = { is_latest: w.is_latest, supersedes_doc_id: w.supersedes_doc_id, doc_family_id: r.doc_family_id,
      revision_of_doc_id: w.revision_of_doc_id, lineage_source: r.lineage_source ?? null, rev: asInt(r.rev) };
    const b = before.get(r.doc_id);
    const igual = b && b.is_latest === now.is_latest && b.supersedes_doc_id === now.supersedes_doc_id
      && b.doc_family_id === now.doc_family_id && b.revision_of_doc_id === now.revision_of_doc_id
      && b.lineage_source === now.lineage_source && b.rev === now.rev;
    if (!igual) out.push({ doc_id: r.doc_id, ...now });
  }
  return out;
}

/** Siguiente revisión de un plano: la mayor más uno. Un original sin número cuenta como 0. */
export function nextRev(family: Fila[]): number {
  const revs = family.filter((r) => r.ingest_status !== "DUPLICATE").map((r) => asInt(r.rev) || 0);
  return Math.max(...(revs.length ? revs : [0])) + 1;
}

export function find(rows: Fila[], ref: string): Fila {
  let hits = rows.filter((r) => r.doc_id === ref);
  if (!hits.length) hits = rows.filter((r) => (r.file_name ?? "").toLowerCase() === ref.toLowerCase());
  if (!hits.length) throw new RevisionError(`No hay ningún documento con doc_id o nombre «${ref}»`);
  if (hits.length > 1) hits = hits.filter((r) => r.ingest_status !== "DUPLICATE").length ? hits.filter((r) => r.ingest_status !== "DUPLICATE") : hits;
  if (hits.length > 1) throw new RevisionError(`«${ref}» corresponde a ${hits.length} documentos: indica el doc_id`);
  return hits[0];
}

export function familyOf(rows: Fila[], doc: Fila): Fila[] {
  return rows.filter((r) => r.doc_family_id === doc.doc_family_id && r.ingest_status !== "DUPLICATE").sort(orden);
}

const nombreBase = (p: string) => p.split("/").pop() ?? "";
/** PurePosixPath(nombre).suffix sin el punto y en minúsculas */
function sufijo(nombre: string): string {
  const n = nombreBase(nombre);
  const i = n.lastIndexOf(".");
  return i <= 0 || i === n.length - 1 ? "" : n.slice(i + 1).toLowerCase();
}
/** file_name.rsplit(".", 1)[-1].lower() si hay punto, como en revisiones.py */
const extDe = (nombre: string) => (nombre.includes(".") ? nombre.slice(nombre.lastIndexOf(".") + 1).toLowerCase() : "");

// Caracteres que Storage admite en una clave (isValidKey de storage-api), sin la barra
const CLAVE_OK = /^[A-Za-z0-9_!\-.*'() &$@=;:+,?]*$/;
/** El nombre tal cual si vale como clave de Storage; si no, sin tildes y con _ en lo que no valga. */
export function nombreClave(nombre: string): string {
  if (CLAVE_OK.test(nombre)) return nombre;
  return nombre.normalize("NFKD").replace(/\p{M}/gu, "").replace(/[^A-Za-z0-9_!\-.*'() &$@=;:+,]/g, "_");
}

function duplicado(rows: Fila[], sha256: string): void {
  const same = rows.filter((r) => r.content_sha256 === sha256);
  if (same.length) throw new RevisionError(`Ese fichero ya está registrado como ${same[0].file_name} (${same[0].doc_id})`, same[0]);
}

export interface PlanRevisionOut { nuevo: Fila; cambios: Linaje[]; familia: Fila[] }

/** plan_revision de revisiones.py: la revisión nueva del plano de ofRef, las filas que cambian y la familia final. */
export async function planRevision(rows: Fila[], ofRef: string, fileName: string, sha256: string, size: number,
  pageCount: number | null, user: string, now: string = new Date().toISOString()): Promise<PlanRevisionOut> {
  const before = snapshot(rows);
  const parent = find(rows, ofRef);
  if (parent.ingest_status === "DUPLICATE") throw new RevisionError(`${parent.file_name} es un duplicado: añade la revisión al plano original`);
  duplicado(rows, sha256);
  const family = familyOf(rows, parent);
  const rev = nextRev(family);
  const info = parseName(fileName);
  const ext = extDe(fileName);
  const expected = sufijo(parent.file_name ?? "");
  if (!["ifc", "pdf"].includes(ext) || ext !== expected) throw new RevisionError(`La revisión debe conservar el formato del documento original (.${expected})`);
  const uploadId = await docIdFor(`${user}/${sha256}`);
  const folder = `planos/${parent.doc_family_id}/rev${rev}/${uploadId}`;
  const name = nombreBase(fileName);
  const key = `${UPLOADS}/${folder}/${nombreClave(name)}`;
  const nuevo: Fila = {
    doc_id: await docIdFor(key), tag: parent.tag ?? null, equipment_id: parent.equipment_id ?? null,
    doc_type_hint: parent.doc_type_hint ?? null, doc_type: null, doc_type_confidence: null,
    naming_pattern: info.naming_pattern, tag_source: parent.tag ? "DASHBOARD" : null,
    layout_family: null, text_quality: null, drawn_axis: null, number_format: null,
    rev, rev_label: `rev${rev}`, languages: null,
    file_name: name, file_ext: ext, source_area: "UPLOAD",
    source_folder: folder, storage_path: key, content_sha256: sha256, size_bytes: size,
    page_count: pageCount, doc_family_id: parent.doc_family_id, lineage_source: "DASHBOARD",
    ingest_status: "UPLOADED", ingest_error: null, uploaded_by: user, uploaded_at: now,
    is_latest: null, supersedes_doc_id: null, revision_of_doc_id: null,
  };
  const everything = [...rows, nuevo];
  const changes = lineageChanges(everything, before);
  Object.assign(nuevo, changes.find((c) => c.doc_id === nuevo.doc_id));
  return { nuevo, cambios: changes.filter((c) => c.doc_id !== nuevo.doc_id), familia: familyOf(everything, nuevo) };
}

const tipoDe = (r: Fila) => r.doc_type || r.doc_type_hint || "OTHER";

export interface PlanPlanoOut { nuevo: Fila; parecidos: Fila[] }

/** plan_plano de hack-tc03 (dashboard/altas.py): un plano nuevo con el equipo y el tipo que indica el ingeniero. Abre
 *  su propio plano (doc_family_id del documento, linaje DASHBOARD), así nunca se mezcla con otro del mismo equipo y
 *  tipo. Devuelve también los planos vigentes del mismo equipo y tipo, por si el fichero es en realidad una revisión. */
export async function planPlano(rows: Fila[], tagIn: string, docType: string, fileName: string, sha256: string, size: number,
  pageCount: number | null, rev: number | null, user: string, now: string = new Date().toISOString()): Promise<PlanPlanoOut> {
  const tag = (tagIn || "").trim().toUpperCase();
  if (!TAG_RE.test(tag)) throw new RevisionError(`«${tag}» no es un TAG válido: letras, números y guiones, como 30V07 o KX-C-0001`);
  if (!(TIPOS as readonly string[]).includes(docType)) throw new RevisionError(`Tipo de documento desconocido: ${docType}`);
  const name = nombreBase(fileName);
  const ext = name.includes(".") ? name.slice(name.lastIndexOf(".") + 1).toLowerCase() : "";
  if (!["pdf", "ifc"].includes(ext)) throw new RevisionError("Solo se aceptan PDF (planos) o IFC (modelo de referencia)");
  if ((ext === "ifc") !== (docType === "REFERENCE_MODEL"))
    throw new RevisionError("Un IFC solo puede subirse como modelo 3D de referencia, y un modelo de referencia tiene que ser un IFC");
  if (rev != null && !(Number.isInteger(rev) && rev >= 0 && rev <= 99)) throw new RevisionError("La revisión tiene que estar entre 0 y 99");
  duplicado(rows, sha256);
  const info = parseName(name);
  const uploadId = await docIdFor(`${user}/${sha256}`);
  const folder = `planos/nuevos/${tag}/${uploadId}`;
  const key = `${UPLOADS}/${folder}/${nombreClave(name)}`;
  const docId = await docIdFor(key);
  const nuevo: Fila = {
    doc_id: docId, tag, equipment_id: await equipmentIdFor(tag),
    doc_type_hint: docType, doc_type: null, doc_type_confidence: null,
    naming_pattern: info.naming_pattern, tag_source: "DASHBOARD",
    layout_family: null, text_quality: null, drawn_axis: null, number_format: null,
    rev, rev_label: rev != null ? `rev${rev}` : null, languages: null,
    file_name: name, file_ext: ext, source_area: "UPLOAD", source_folder: folder,
    storage_path: key, content_sha256: sha256, size_bytes: size, page_count: pageCount,
    doc_family_id: await docFamilyIdFor(null, null, docId), lineage_source: "DASHBOARD",
    ingest_status: "UPLOADED", ingest_error: null, uploaded_by: user, uploaded_at: now,
    is_latest: null, supersedes_doc_id: null, revision_of_doc_id: null,
  };
  const before = snapshot(rows);
  const changes = lineageChanges([...rows, nuevo], before);
  Object.assign(nuevo, changes.find((c) => c.doc_id === docId));
  const parecidos = rows.filter((r) => (r.tag ?? "").toUpperCase() === tag && tipoDe(r) === docType
    && asBool(r.is_latest) && r.ingest_status !== "DUPLICATE");
  return { nuevo, parecidos };
}
