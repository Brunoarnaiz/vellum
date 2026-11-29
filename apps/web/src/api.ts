// Tipos del dashboard y la fachada `api` que usan los componentes.
//
// En hack-tc03 todo pasaba por una API FastAPI (dashboard/server.py) contra Databricks. Aquí no hay API propia:
//   · lecturas   → Postgres con RLS (src/datos/catalogo.ts, extraccion.ts): cada usuario ve sus planos (migración sec)
//   · ficheros   → URLs firmadas de Storage (src/datos/ficheros.ts): PDF del bucket documents, IFC del bucket ifc
//   · altas      → Edge Function documents-upload (src/datos/altas.ts): planifica, firma la subida y registra
//   · Datum      → su propia API (src/chat/sse.ts), cuando esté desplegada

import { catalogo, modelos } from "./datos/catalogo";
import { extraccion } from "./datos/extraccion";
import { urlDocumento, urlModelo } from "./datos/ficheros";
import { planPlano, planRevision, subirPlano, subirRevision } from "./datos/altas";

export interface Fuente {
  /** Ref del proyecto de Supabase (o el host de la instancia local) */
  proyecto: string;
  read_at: string;
  /** Correo del usuario de la sesión */
  user: string;
  /** Perfil en app_users: ADMIN ve y escribe todos los planos; USER, los de ejemplo, los suyos y los compartidos */
  rol: "ADMIN" | "USER";
  /** Lecturas opcionales que han fallado (progreso del pipeline, IFC…): el catálogo sale igual */
  error: string | null;
}

export interface Equipo {
  equipment_id: string;
  tag: string;
  family?: string | null;
  equipment_class?: string | null;
  support_type?: string | null;
  unit_system?: string | null;
  design_code?: string | null;
  flange_standard?: string | null;
  profile_id?: string | null;
  labels_confidence?: number | null;
  signals_agree?: boolean | null;
  classification_status?: string | null;
  review_reason?: string | null;
}

export interface Documento {
  doc_id: string;
  tag: string | null;
  equipment_id: string | null;
  doc_type: string | null;
  doc_type_hint: string | null;
  rev: number | null;
  rev_label: string | null;
  file_name: string;
  file_ext: string | null;
  page_count: number | null;
  size_bytes: number | null;
  is_latest: boolean | null;
  ingest_status: string | null;
  ingest_error?: string | null;
  uploaded_by: string | null;
  uploaded_at: string | null;
  data_alert: boolean | null;
  data_alert_pages: number[] | null;
  data_alert_detail: string | null;
  doc_family_id: string;
  revision_of_doc_id: string | null;
  supersedes_doc_id: string | null;
  lineage_source: string | null;
  text_quality: string | null;
  layout_family?: string | null;
  drawn_axis?: string | null;
  source_area: string | null;
  /** Clave del fichero en el bucket documents */
  storage_path: string | null;
}

export interface EtapaPipeline {
  tag: string;
  rev: number | null;
  /** SUCCEEDED si hay JSON crudo en extractions para esa revisión */
  extraction?: string;
  /** Estado del último JSON definitivo (validated_extractions.status) */
  validated?: string;
  overall_confidence?: number;
  /** SUCCEEDED (IFC generado, en borrador o publicado) · REJECTED (no pasó los controles G08–G11) */
  ifc?: string;
  ifc_artifact_id?: string;
  /** documentos que ha leído la última extracción de esa revisión (GA, HDM, VESOR, ESTRUCTURA) */
  docs?: string[];
}

export interface Catalogo {
  source: Fuente;
  equipos: Equipo[];
  documentos: Documento[];
  pipeline: EtapaPipeline[];
}

export interface Modelo {
  id: string;
  tag: string | null;
  rev: string | number | null;
  kind: "REFERENCIA" | "GENERADO" | "MUESTRA" | "LOCAL";
  file_name: string;
  size_bytes: number | null;
  doc_id?: string;
  label: string;
  /** Solo en los del motor: VALIDATED (publicado en ifc_models) o DRAFT (en ifc_artifacts, aún sin publicar). */
  status?: string | null;
  publicado?: boolean;
}

/** IFC del motor que aún no se ha publicado: se ve en 3D, pero no está en ifc_models. */
export const esBorrador = (m: { kind: string; status?: string | null }) => m.kind === "GENERADO" && m.status === "DRAFT";

export interface PlanRevision {
  rev: number;
  rev_label: string;
  storage_path: string;
  supersedes: { doc_id: string; file_name: string; rev: number | null } | null;
  family_size: number;
  /** Acceso del plano, con el que entra la revisión: EXAMPLE (lo ven todos) o PRIVATE */
  visibilidad: "EXAMPLE" | "PRIVATE" | null;
}

export interface PlanPlano {
  tag: string;
  doc_type: string;
  rev: number | null;
  storage_path: string;
  equipo_nuevo: boolean;
  parecidos: { doc_id: string; file_name: string; rev: number | null; doc_family_id: string }[];
}

export interface Alta {
  documento: Documento;
}

export const api = {
  catalogo,
  modelos,
  extraccion,
  /** URL firmada del PDF (o IFC de referencia) de un documento, para pdf.js o para abrirlo en otra pestaña */
  urlDocumento,
  /** URL firmada del fichero de un modelo de `api.modelos()` */
  urlModelo,
  planRevision,
  /** «Subir revisión»: el fichero entra como la siguiente revisión del plano de docId. */
  subirRevision,
  planPlano,
  /** «Subir plano»: un documento nuevo, que abre su propio plano. */
  subirPlano,
};

export async function sha256(file: File): Promise<string> {
  const buf = await file.arrayBuffer();
  const h = await crypto.subtle.digest("SHA-256", buf);
  return [...new Uint8Array(h)].map((b) => b.toString(16).padStart(2, "0")).join("");
}
