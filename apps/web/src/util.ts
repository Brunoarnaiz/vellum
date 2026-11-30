// Etiquetas en español de los códigos del pipeline y utilidades de formato.
import type { Catalogo, Documento, Equipo, EtapaPipeline } from "./api";

export const CLASE: Record<string, string> = {
  COLUMN: "Columna",
  VERTICAL_VESSEL: "Recipiente vertical",
  HORIZONTAL_VESSEL: "Recipiente horizontal",
  TANK: "Tanque",
  PUMP: "Bomba",
  COMPRESSOR: "Compresor",
  TURBINE: "Turbina",
  UNKNOWN: "Sin clasificar",
};
export const SOPORTE: Record<string, string> = {
  SKIRT: "faldón",
  LEGS: "patas",
  SADDLES: "cunas",
  FLAT_BOTTOM_ANCHORED: "fondo plano anclado",
  BASEPLATE_SKID: "bancada",
  UNKNOWN: "soporte sin identificar",
};
export const TIPO_DOC: Record<string, { corto: string; largo: string }> = {
  GA: { corto: "GA", largo: "Plano de disposición general" },
  DATASHEET: { corto: "HDM", largo: "Hoja de datos mecánicos" },
  ORIENTATION: { corto: "VESOR", largo: "Orientación de boquillas" },
  STRUCTURE: { corto: "ESTR", largo: "Estructura" },
  REFERENCE_MODEL: { corto: "IFC", largo: "Modelo 3D de referencia" },
  VENDOR_PACKAGE: { corto: "VEND", largo: "Paquete de vendedor" },
  OTHER: { corto: "DOC", largo: "Otro documento" },
};
export const ORDEN_TIPO = ["GA", "DATASHEET", "ORIENTATION", "STRUCTURE", "REFERENCE_MODEL", "VENDOR_PACKAGE", "OTHER"];
export const INGESTA: Record<string, string> = {
  UPLOADED: "Registrado",
  MEASURED: "Medido",
  PREPROCESSED: "Preprocesado",
  FAILED: "Fallo en la ingesta",
  DUPLICATE: "Duplicado",
};
export const CALIDAD: Record<string, string> = {
  TEXT_OK: "texto vectorial",
  TEXT_GARBLED: "fuente rota (texto reparado)",
  TEXT_OUTLINED: "texto en trazos (OCR)",
  RASTER_ONLY: "imagen (OCR)",
  MIXED: "mixto",
};

export const CODIGO: Record<string, string> = {
  METRIC: "métrico", IMPERIAL: "imperial", MIXED: "mm + pulgadas",
  ASME_VIII: "ASME VIII", EN_13445: "EN 13445", API_650: "API 650", API_610: "API 610", API_617: "API 617",
  ASME_B16_5: "ASME B16.5", EN_1092_1: "EN 1092-1",
};
export const codigos = (xs: (string | null | undefined)[]) =>
  xs.filter((x): x is string => !!x && !["UNKNOWN", "OTHER"].includes(x)).map((x) => CODIGO[x] || x.replace(/_/g, " "));

export const tipoDoc =(d: Documento) => d.doc_type || d.doc_type_hint || "OTHER";

export function bytes(n?: number | null): string {
  if (n == null) return "—";
  if (n < 1024) return `${n} B`;
  if (n < 1024 ** 2) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 ** 2).toFixed(n < 10 * 1024 ** 2 ? 1 : 0).replace(".", ",")} MB`;
}

export function fecha(s?: string | null): string {
  if (!s) return "—";
  const d = new Date(s.replace(" ", "T"));
  if (Number.isNaN(+d)) return s;
  return d.toLocaleDateString("es-ES", { day: "2-digit", month: "short" }) + " " +
    d.toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
}

export function hace(s?: string | null): string {
  if (!s) return "";
  const d = new Date(s.replace(" ", "T"));
  const min = Math.round((Date.now() - +d) / 60000);
  if (Number.isNaN(min)) return "";
  if (min < 1) return "ahora";
  if (min < 60) return `hace ${min} min`;
  const h = Math.round(min / 60);
  if (h < 24) return `hace ${h} h`;
  return `hace ${Math.round(h / 24)} d`;
}

/** Cota en mm al modo de los planos: miles siempre separados por un espacio fino (es-ES no agrupa 4 cifras:
 *  «5542» al lado de «20.260») y coma decimal. */
export const mm = (v: number, dec = 0) =>
  v.toLocaleString("en-US", { minimumFractionDigits: dec, maximumFractionDigits: dec }).replace(/,/g, " ").replace(".", ",");

export function iniciales(user: string): string {
  const base = user.split("@")[0].replace(/[^a-zA-Z]/g, " ").trim();
  const parts = base.split(/\s+/);
  return (parts.length > 1 ? parts[0][0] + parts[1][0] : base.slice(0, 2)).toUpperCase() || "··";
}

/** Un plano = documentos de la misma familia (doc_family_id), ordenados por revisión. */
export interface Plano {
  family: string;
  tipo: string;
  tag: string | null;
  revisiones: Documento[];
  vigente: Documento;
}

export function planosDe(docs: Documento[]): Plano[] {
  const fam = new Map<string, Documento[]>();
  for (const d of docs) {
    if (d.ingest_status === "DUPLICATE") continue;
    const k = d.doc_family_id || d.doc_id;
    fam.set(k, [...(fam.get(k) || []), d]);
  }
  const out: Plano[] = [];
  for (const [family, revs] of fam) {
    revs.sort((a, b) => (a.rev ?? -1) - (b.rev ?? -1) || a.file_name.localeCompare(b.file_name));
    const vigente = revs.find((r) => r.is_latest) || revs[revs.length - 1];
    out.push({ family, tipo: tipoDoc(vigente), tag: vigente.tag, revisiones: revs, vigente });
  }
  return out.sort((a, b) => ORDEN_TIPO.indexOf(a.tipo) - ORDEN_TIPO.indexOf(b.tipo) || a.vigente.file_name.localeCompare(b.vigente.file_name));
}

// Estados de una etapa. Sin colas ops todavía, la extracción y el IFC llegan como SUCCEEDED (hay fila) o, el IFC,
// REJECTED (se compiló pero no pasó los controles G08–G11); los de cola (PENDING, RUNNING…) volverán con el orquestador.
const FIN = ["SUCCEEDED", "FAILED", "DEAD_LETTER", "CANCELLED", "REJECTED"];
const MAL = ["FAILED", "DEAD_LETTER", "REJECTED"];

export const PASOS = ["Registrado", "Preprocesado", "Extraído", "Validado", "IFC"] as const;

/** Paso del pipeline en el que está la revisión de un GA: índice del primero sin hacer (5 = todo hecho). */
export function pasoDe(doc: Documento, etapa?: EtapaPipeline): { hechos: number; error: boolean } {
  let hechos = 1;
  let error = doc.ingest_status === "FAILED";
  if (doc.ingest_status === "PREPROCESSED") hechos = 2;
  if (hechos === 2 && etapa?.extraction === "SUCCEEDED") hechos = 3;
  if (etapa?.extraction && MAL.includes(etapa.extraction)) error = true;
  if (hechos === 3 && etapa?.validated) hechos = 4;
  if (hechos === 4 && etapa?.ifc === "SUCCEEDED") hechos = 5;
  if (etapa?.ifc && MAL.includes(etapa.ifc)) error = true;
  return { hechos, error };
}

export function etapa(cat: Catalogo, tag: string | null, rev: number | null) {
  return cat.pipeline.find((p) => p.tag === tag && p.rev === rev);
}

/** Estado de un plano (de su revisión vigente) para la barra lateral y el resumen. */
export type Estado = "procesado" | "revision" | "ejecucion" | "referencia";
export const ESTADO: Record<Estado, string> = {
  procesado: "Procesado",
  revision: "Necesita revisión",
  ejecucion: "En ejecución",
  referencia: "Modelo de referencia",
};
export interface Motivo { k: "fallo" | "clasif" | "conf" | "alerta"; t: string; paginas?: number[] }
export interface EstadoPlano { estado: Estado; motivos: Motivo[]; paso?: { hechos: number; error: boolean }; siguiente?: string }

/** Etapa del pipeline de un documento que no es GA: la de la revisión más alta cuya extracción lo ha leído. */
export function etapaDeDoc(cat: Catalogo, d: Documento): EtapaPipeline | undefined {
  return cat.pipeline.filter((p) => p.docs?.includes(d.doc_id)).sort((a, b) => (b.rev ?? -1) - (a.rev ?? -1))[0];
}

/**
 * Necesita revisión: algo pide los ojos del ingeniero (fallo, clasificación dudosa, confianza baja o datos que no
 * entraron por texto vectorial). En ejecución: al plano le quedan pasos del pipeline. Procesado: el resto.
 * El GA lleva su propia extracción; la HDM, el VESOR y la ESTRUCTURA, la de la revisión del GA que los ha leído.
 */
export function estadoPlano(cat: Catalogo, p: Plano, eq?: Equipo): EstadoPlano {
  const v = p.vigente;
  if (p.tipo === "REFERENCE_MODEL") return { estado: "referencia", motivos: [] };
  const esGA = p.tipo === "GA";
  const et = esGA ? etapa(cat, v.tag, v.rev) : etapaDeDoc(cat, v);
  const paso = pasoDe(v, et);
  const motivos: Motivo[] = [];
  if (v.ingest_status === "FAILED") motivos.push({ k: "fallo", t: `Fallo en la ingesta${v.ingest_error ? `: ${v.ingest_error}` : ""}` });
  if (et?.extraction && MAL.includes(et.extraction))
    motivos.push({ k: "fallo", t: esGA ? "La extracción del GA ha fallado" : "Ha fallado la extracción que lee este documento" });
  if (esGA && et?.ifc && MAL.includes(et.ifc))
    motivos.push({ k: "fallo", t: et.ifc === "REJECTED" ? "El IFC generado no ha pasado los controles (G08–G11)" : "El motor IFC no ha podido generar el modelo" });
  if (esGA && eq?.classification_status === "NEEDS_REVIEW") motivos.push({ k: "clasif", t: eq.review_reason || "Clasificación del equipo por confirmar" });
  if (esGA && et?.overall_confidence != null && et.overall_confidence < 0.7)
    motivos.push({ k: "conf", t: `Confianza de la extracción ${Math.round(et.overall_confidence * 100)} %` });
  if (v.data_alert) motivos.push({ k: "alerta", t: v.data_alert_detail || "Alguna página no entró por texto vectorial", paginas: v.data_alert_pages?.map(Number) });

  const ex = et?.extraction;
  let siguiente: string | undefined;
  if (paso.hechos <= 1) siguiente = v.ingest_status === "MEASURED" ? "preprocesando" : "en cola de preprocesado";
  else if (paso.hechos === 2)
    siguiente = ex === "RUNNING" ? "extrayendo" : ex === "RETRY_WAIT" ? "reintentando la extracción" : ex === "PENDING" ? "en cola de extracción" : "pendiente de extracción";
  else if (paso.hechos === 3) siguiente = "pendiente de validación";
  else if (et?.ifc && !FIN.includes(et.ifc)) siguiente = et.ifc === "RUNNING" ? "generando el IFC" : "en cola del motor IFC";
  else if (paso.hechos === 4 && !et?.ifc) siguiente = "pendiente del motor IFC";

  if (motivos.length) return { estado: "revision", motivos, paso, siguiente };
  return { estado: siguiente ? "ejecucion" : "procesado", motivos, paso, siguiente };
}

/** Nombre corto de un plano: sin extensión ni sufijo de revisión (GAD_30V07_rev2.pdf → GAD_30V07). */
export const nombreCorto = (f: string) => f.replace(/\.(pdf|ifc)$/i, "").replace(/_rev\d+$/i, "");

export function claseEquipo(e?: Equipo) {
  if (!e) return "";
  const c = CLASE[e.equipment_class || "UNKNOWN"] || e.equipment_class;
  const s = e.support_type && e.support_type !== "UNKNOWN" ? ` · ${SOPORTE[e.support_type] || e.support_type}` : "";
  return c + s;
}

export const cls = (...xs: (string | false | null | undefined)[]) => xs.filter(Boolean).join(" ");
