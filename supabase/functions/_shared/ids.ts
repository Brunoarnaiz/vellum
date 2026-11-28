// Identificadores estables y lo que dice el nombre del fichero. Es un port exacto de
// src/vellum/fase01_ingesta/nombres.py (mismo espacio uuid5): un documento registrado desde la web tiene el mismo
// doc_id, plano y equipo que si lo registrase el worker Python. tests/web/test_paridad_planos.py lo comprueba.

const NS = "6f6c0d3e-3c55-4b3e-9a51-2a2d6a0f7c11"; // _NS de nombres.py

function bytesDeUuid(u: string): Uint8Array {
  return Uint8Array.from(u.replace(/-/g, "").match(/../g)!.map((x) => parseInt(x, 16)));
}

/** uuid.uuid5(ns, nombre) de Python: SHA-1 del espacio + el nombre en UTF-8, con versión 5 y variante RFC 4122. */
export async function uuid5(ns: string, nombre: string): Promise<string> {
  const datos = new Uint8Array([...bytesDeUuid(ns), ...new TextEncoder().encode(nombre)]);
  const h = new Uint8Array(await crypto.subtle.digest("SHA-1", datos)).slice(0, 16);
  h[6] = (h[6] & 0x0f) | 0x50;
  h[8] = (h[8] & 0x3f) | 0x80;
  const x = [...h].map((b) => b.toString(16).padStart(2, "0")).join("");
  return `${x.slice(0, 8)}-${x.slice(8, 12)}-${x.slice(12, 16)}-${x.slice(16, 20)}-${x.slice(20)}`;
}

/** doc_id de un fichero por su clave en el bucket documents (datos_reto/…, uploads/…). */
export const docIdFor = (storagePath: string) => uuid5(NS, "document:" + storagePath);

/** Plano: el mismo para todas las revisiones de un equipo y tipo. Sin TAG, cada documento es su propio plano. */
export function docFamilyIdFor(tag: string | null, docType: string | null, docId: string): Promise<string> {
  if (!tag) return uuid5(NS, "family:document:" + docId);
  return uuid5(NS, `family:${tag.toUpperCase()}|${(docType || "OTHER").toUpperCase()}`);
}

export const equipmentIdFor = (tag: string) => uuid5(NS, "equipment:" + tag.toUpperCase());

export interface NameInfo {
  tag: string | null;
  doc_type_hint: string;
  rev: number | null;
  rev_label: string | null;
  naming_pattern: "STANDARD" | "LEGACY" | "UNKNOWN";
}

const PREFIX_TYPES: Record<string, string> = { GAD: "GA", HDM: "DATASHEET", VESOR: "ORIENTATION", ESTRUCTURA: "STRUCTURE" };
const EXT_TYPES: Record<string, string> = { ifc: "REFERENCE_MODEL" };
const STANDARD = /^(GAD|HDM|VESOR|ESTRUCTURA)_(.+?)(?:_(rev\d+))?$/i;
const IFC = /^([A-Z0-9][A-Z0-9-]*[A-Z0-9])$/i;
const LEGACY = /^(.+?)[-_](rev\d+)$/i;

/** parse_name de nombres.py: TAG, tipo y revisión que propone el nombre. Es solo una pista. */
export function parseName(fileName: string): NameInfo {
  const i = fileName.lastIndexOf(".");
  let stem = i >= 0 ? fileName.slice(0, i) : "";
  let ext = i >= 0 ? fileName.slice(i + 1).toLowerCase() : "";
  if (!stem) {
    stem = fileName;
    ext = "";
  }
  const revOf = (label: string | undefined) => (label ? parseInt(label.replace(/\D/g, ""), 10) : null);

  if (ext in EXT_TYPES) {
    const m = IFC.exec(stem);
    return { tag: m ? m[1].toUpperCase() : null, doc_type_hint: EXT_TYPES[ext], rev: null, rev_label: null,
      naming_pattern: m ? "STANDARD" : "UNKNOWN" };
  }
  if (ext !== "pdf") return { tag: null, doc_type_hint: "OTHER", rev: null, rev_label: null, naming_pattern: "UNKNOWN" };
  let m = STANDARD.exec(stem);
  if (m) {
    return { tag: m[2].toUpperCase(), doc_type_hint: PREFIX_TYPES[m[1].toUpperCase()], rev: revOf(m[3]), rev_label: m[3] ?? null,
      naming_pattern: "STANDARD" };
  }
  m = LEGACY.exec(stem);
  if (m) {
    // Sin convención: el "TAG" es el nombre sin la revisión (COMPRESOR-GA1 y COMPRESOR-GA2 son equipos distintos)
    const tag = m[1].toUpperCase();
    const hint = /(^|[-_])GA\d*($|[-_])/.test(tag) ? "GA" : "OTHER";
    return { tag, doc_type_hint: hint, rev: revOf(m[2]), rev_label: m[2], naming_pattern: "LEGACY" };
  }
  return { tag: null, doc_type_hint: "OTHER", rev: null, rev_label: null, naming_pattern: "UNKNOWN" };
}
