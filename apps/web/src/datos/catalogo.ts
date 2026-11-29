// Catálogo del dashboard leído de Supabase con la sesión del usuario: equipos, documentos (cada plano agrupa sus
// revisiones por doc_family_id), el progreso del pipeline y los modelos IFC que puede abrir el visor.
//
// Viene de hack-tc03: dashboard/catalog.py. Allí leía bronze/silver/gold y las colas ops.* de Databricks; aquí lee
// las tablas de public y RLS deja solo lo que el usuario puede ver (migración sec). Sin colas ops todavía, el
// progreso sale de lo que ya han escrito las fases: extractions, validated_extractions, ifc_artifacts e ifc_models.

import type { Catalogo, Documento, Equipo, EtapaPipeline, Modelo } from "../api";
import { proyecto, supabase } from "../supabase";
import { registrarDocumentos, registrarModelos } from "./ficheros";

const PAGINA = 1000; // filas por petición (max_rows de la Data API)

const DOC_COLS = [
  "doc_id", "tag", "equipment_id", "doc_type", "doc_type_hint", "doc_type_confidence", "rev", "rev_label",
  "file_name", "file_ext", "page_count", "size_bytes", "is_latest", "ingest_status", "ingest_error",
  "uploaded_by", "uploaded_at", "data_alert", "data_alert_pages", "data_alert_detail",
  "doc_family_id", "revision_of_doc_id", "supersedes_doc_id", "lineage_source", "text_quality",
  "layout_family", "drawn_axis", "number_format", "source_area", "storage_path",
].join(",");
const EQ_COLS = [
  "equipment_id", "tag", "family", "equipment_class", "support_type", "unit_system", "design_code",
  "flange_standard", "profile_id", "labels_confidence", "signals_agree", "classification_status",
  "review_reason", "classified_by", "classified_at",
].join(",");
const IFC_COLS = "artifact_id,equipment_id,tag,rev,uri,status,schema_valid,ids_valid,ifc_schema,compiler_version,created_at";

export interface FilaIfc {
  artifact_id: string;
  equipment_id: string | null;
  tag: string;
  rev: string;
  uri: string;
  status: string;
  schema_valid: boolean | null;
  ids_valid: boolean | null;
  created_at: string;
  fuente: "gold" | "silver";
}

/** Todas las filas de una tabla visible, de mil en mil y en un orden estable (la clave primaria). */
async function todas<T>(tabla: string, columnas: string, orden: string): Promise<T[]> {
  const out: T[] = [];
  for (let desde = 0; ; desde += PAGINA) {
    const { data, error } = await supabase.from(tabla).select(columnas).order(orden).range(desde, desde + PAGINA - 1);
    if (error) throw new Error(`${tabla}: ${error.message}`);
    out.push(...((data ?? []) as T[]));
    if (!data || data.length < PAGINA) return out;
  }
}

/** Una lectura que puede faltar (tabla vacía, aún sin permiso…) no tumba el catálogo: se anota y se sigue. */
async function opcional<T>(nombre: string, avisos: string[], f: () => Promise<T[]>): Promise<T[] | null> {
  try {
    return await f();
  } catch (e) {
    avisos.push(`${nombre}: ${(e as Error).message}`);
    return null;
  }
}

const revNum = (rev: string | number | null | undefined): number | null =>
  rev == null ? null : typeof rev === "number" ? rev : /^\d+$/.test(rev) ? Number(rev) : null;

/** La fila más reciente por (tag, rev) según created_at. */
function ultimas<T extends { tag: string | null; rev: string | number | null; created_at: string | null }>(filas: T[]) {
  const out = new Map<string, T>();
  for (const f of filas) {
    const k = `${f.tag}|${f.rev}`;
    const ya = out.get(k);
    if (!ya || (f.created_at ?? "") > (ya.created_at ?? "")) out.set(k, f);
  }
  return out;
}

/**
 * Un IFC por (TAG, revisión) para el visor, también los que el motor dejó en DRAFT. Manda ifc_models (lo publicado);
 * si no hay, la última compilación de ifc_artifacts, salvo que esa última sea REJECTED: no se rescata una compilación
 * vieja tras un fallo. Es la regla de hack-tc03 (ifc_para_visor) con la compilación más reciente haciendo de vigente,
 * porque aún no hay cola ops.ifc_jobs.
 */
export function ifcParaVisor(gold: FilaIfc[], artefactos: FilaIfc[]): FilaIfc[] {
  const out = new Map<string, FilaIfc>();
  for (const g of gold) if (g.status !== "REJECTED" && !out.has(`${g.tag}|${g.rev}`)) out.set(`${g.tag}|${g.rev}`, g);
  for (const [k, a] of ultimas(artefactos)) if (!out.has(k) && a.status !== "REJECTED") out.set(k, a);
  return [...out.values()].sort((a, b) => a.tag.localeCompare(b.tag) || a.rev.localeCompare(b.rev, undefined, { numeric: true }));
}

/** Progreso por (tag, rev) a partir de lo que han escrito las fases 02 a 05. */
export function etapasPipeline(
  extracciones: { tag: string; rev: number | null; status: string; created_at: string; docs: { doc_id?: string }[] | null }[],
  validadas: { tag: string; rev: number | null; status: string; overall_confidence: number | null; created_at: string }[],
  gold: FilaIfc[],
  artefactos: FilaIfc[],
): EtapaPipeline[] {
  const etapas = new Map<string, EtapaPipeline>();
  const etapa = (tag: string, rev: number | null) => {
    const k = `${tag}|${rev}`;
    if (!etapas.has(k)) etapas.set(k, { tag, rev });
    return etapas.get(k)!;
  };
  for (const e of ultimas(extracciones).values()) {
    const s = etapa(e.tag, e.rev);
    s.extraction = "SUCCEEDED";
    s.docs = (e.docs ?? []).map((d) => d.doc_id).filter((d): d is string => !!d);
  }
  for (const v of ultimas(validadas).values()) {
    const s = etapa(v.tag, v.rev);
    s.validated = v.status;
    if (v.overall_confidence != null) s.overall_confidence = v.overall_confidence;
  }
  const publicados = new Map(gold.map((g) => [`${g.tag}|${g.rev}`, g]));
  for (const [k, a] of ultimas(artefactos)) {
    const g = publicados.get(k);
    const s = etapa(a.tag, revNum(a.rev));
    s.ifc = g || a.status !== "REJECTED" ? "SUCCEEDED" : "REJECTED";
    s.ifc_artifact_id = (g ?? a).artifact_id;
  }
  return [...etapas.values()];
}

let ultimoIfc: FilaIfc[] = [];
let ultimosDocs: Documento[] = [];
/** Nombre de fichero por doc_id del último catálogo leído (la evidencia del extractor cita doc_id). */
export const nombreDoc = (docId: string) => ultimosDocs.find((d) => d.doc_id === docId)?.file_name ?? "";

export async function catalogo(): Promise<Catalogo> {
  const { data: ses } = await supabase.auth.getSession();
  const usuario = ses.session?.user;
  if (!usuario) throw new Error("Sin sesión: vuelve a entrar");

  const [equipos, documentos, perfil] = await Promise.all([
    todas<Equipo>("equipment", EQ_COLS, "equipment_id"),
    todas<Documento>("documents", DOC_COLS, "doc_id"),
    supabase.from("app_users").select("role,active").eq("user_id", usuario.id).maybeSingle(),
  ]);
  equipos.sort((a, b) => (a.tag ?? "").localeCompare(b.tag ?? ""));
  documentos.sort((a, b) => (a.tag ?? "").localeCompare(b.tag ?? "") || (a.doc_type ?? "").localeCompare(b.doc_type ?? "")
    || (a.rev ?? -1) - (b.rev ?? -1));

  const avisos: string[] = [];
  const [ext, val, arts, gold] = await Promise.all([
    opcional("extracciones", avisos, () => todas<{ tag: string; rev: number | null; status: string; created_at: string; docs: { doc_id?: string }[] | null }>(
      "extractions", "extraction_id,tag,rev,status,created_at,docs:payload->documents", "extraction_id")),
    opcional("JSON definitivos", avisos, () => todas<{ tag: string; rev: number | null; status: string; overall_confidence: number | null; created_at: string }>(
      "validated_extractions", "validated_extraction_id,tag,rev,status,overall_confidence,created_at", "validated_extraction_id")),
    opcional("IFC del motor", avisos, () => todas<FilaIfc>("ifc_artifacts", IFC_COLS, "artifact_id")),
    opcional("IFC publicados", avisos, () => todas<FilaIfc>("ifc_models", IFC_COLS, "artifact_id")),
  ]);
  const silver = (arts ?? []).map((a) => ({ ...a, fuente: "silver" as const }));
  const publicados = (gold ?? []).map((g) => ({ ...g, fuente: "gold" as const }));
  ultimoIfc = ifcParaVisor(publicados, silver);
  ultimosDocs = documentos;
  registrarDocumentos(documentos);

  const p = perfil.data as { role?: string; active?: boolean } | null;
  return {
    source: {
      proyecto: proyecto(),
      read_at: new Date().toISOString(),
      user: usuario.email ?? usuario.id,
      rol: p?.role === "ADMIN" && p.active !== false ? "ADMIN" : "USER",
      error: avisos.length ? `No se pudo leer: ${avisos.join(" · ")}` : null,
    },
    equipos,
    documentos,
    pipeline: etapasPipeline(ext ?? [], val ?? [], publicados, silver),
  };
}

/**
 * Modelos que el visor puede abrir: los IFC de referencia (documentos .ifc, bucket documents) y los del motor
 * (bucket ifc, clave <snapshot>/<artifact>/model.ifc). Usa el último catálogo leído: llamar después de catalogo().
 */
export async function modelos(): Promise<Modelo[]> {
  const out: Modelo[] = [];
  const rutas: [string, { bucket: string; path: string }][] = [];
  for (const d of ultimosDocs) {
    if ((d.file_ext ?? "").toLowerCase() !== "ifc" || !d.storage_path || d.ingest_status === "DUPLICATE") continue;
    const id = `doc-${d.doc_id}`;
    out.push({ id, tag: d.tag, rev: d.rev, kind: "REFERENCIA", file_name: d.file_name, size_bytes: d.size_bytes,
      doc_id: d.doc_id, label: `${d.tag || d.file_name} · referencia` });
    rutas.push([id, { bucket: "documents", path: d.storage_path }]);
  }
  for (const g of ultimoIfc) {
    const id = `${g.fuente === "gold" ? "gold" : "ifc"}-${g.artifact_id}`;
    const borrador = g.status === "DRAFT";
    out.push({ id, tag: g.tag, rev: g.rev, kind: "GENERADO", file_name: `${g.tag}_rev${g.rev}.ifc`, size_bytes: null,
      status: g.status, publicado: g.fuente === "gold",
      label: `${g.tag} · rev ${g.rev} · ${borrador ? "borrador" : "generado"}` });
    rutas.push([id, { bucket: "ifc", path: g.uri }]);
  }
  registrarModelos(rutas);
  return out;
}
