// «Lo que ha leído el pipeline»: el JSON definitivo de un equipo (validated_extractions) con la evidencia de cada
// dato resuelta a documento, página y caja, a partir de las lecturas del JSON crudo (extractions.payload.readings).
// Viene de hack-tc03: GET /api/equipos/{tag}/extraccion (dashboard/server.py, _hoja).

import { supabase } from "../supabase";
import { nombreDoc } from "./catalogo";

export interface Evid { doc_id: string; file_name: string; page: number | null; bbox: number[] | null; raw: string | null; method: string | null; conf: number | null }
export interface Hoja { v: unknown; u: string | null; conf: number | null; b: string | null; raw: string | null; rule: string | null; data_alert: boolean; alt: number; evid: Evid[] }
export interface Extraccion {
  tag: string; rev: number; overall_confidence: number | null; status: string; created_at: string; n_lecturas: number;
  equipment?: unknown; frame?: unknown; inputs?: unknown;
  atributos: (Hoja & { grupo: string; campo: string })[];
  componentes: { id: string; kind: string; params: (Hoja & { param: string })[] }[];
  issues: { code: string; severity: string; message: string; component: string | null; param: string | null; evid: Evid[] }[];
}

type Lectura = { rid?: string; doc_id?: string; page_id?: string | null; bbox?: number[] | null; raw?: string; text?: string | null; method?: string; conf?: number };
type Hojita = { v?: unknown; u?: string; conf?: number; b?: string; raw?: string; rule?: string; data_alert?: boolean; alt?: unknown[]; src?: string[] };

const TAG_OK = /^[A-Za-z0-9_.-]{1,40}$/;
const UUID = /^[0-9a-f-]{36}$/;

/** Un valor del modelo con sus lecturas resueltas a documento, página y caja. */
export function hoja(leaf: Hojita, lect: Map<string, Lectura>, nombre: (docId: string) => string): Hoja {
  const evid: Evid[] = [];
  for (const rid of leaf.src ?? []) {
    const r = lect.get(rid);
    if (!r) continue;
    const m = /_p(\d+)_/.exec(r.page_id ?? "");
    evid.push({ doc_id: r.doc_id ?? "", file_name: nombre(r.doc_id ?? ""), page: m ? Number(m[1]) : null, bbox: r.bbox ?? null,
      raw: r.raw || r.text || null, method: r.method ?? null, conf: r.conf ?? null });
  }
  return { v: leaf.v, u: leaf.u || null, conf: leaf.conf ?? null, b: leaf.b ?? null, raw: leaf.raw ?? null, rule: leaf.rule ?? null,
    data_alert: !!leaf.data_alert, alt: (leaf.alt ?? []).length, evid };
}

const esHoja = (x: unknown): x is Hojita => !!x && typeof x === "object" && "v" in (x as object);

const cache = new Map<string, { at: number; datos: Extraccion }>();

export async function extraccion(tag: string, rev: number | null): Promise<Extraccion> {
  if (!TAG_OK.test(tag)) throw new Error("TAG no válido");
  const k = `${tag}|${rev}`;
  const hit = cache.get(k);
  if (hit && Date.now() - hit.at < 300_000) return hit.datos;

  let q = supabase.from("validated_extractions").select("rev,payload,overall_confidence,status,created_at").eq("tag", tag);
  if (rev != null) q = q.eq("rev", rev);
  const { data, error } = await q.order("rev", { ascending: false }).order("created_at", { ascending: false }).limit(1);
  if (error) throw new Error(error.message);
  const fila = data?.[0] as { rev: number; payload: Record<string, any>; overall_confidence: number | null; status: string; created_at: string } | undefined;
  if (!fila) throw new Error(`Aún no hay extracción validada de ${tag}`);
  const p = fila.payload ?? {};

  const ids = ((p.inputs ?? {}).extraction_ids ?? []).filter((i: unknown) => typeof i === "string" && UUID.test(i)) as string[];
  const lect = new Map<string, Lectura>();
  if (ids.length) {
    const { data: crudas, error: e2 } = await supabase.from("extractions").select("readings:payload->readings").in("extraction_id", ids);
    if (e2) throw new Error(e2.message);
    for (const c of (crudas ?? []) as { readings: Lectura[] | null }[])
      for (const r of c.readings ?? []) if (r.rid) lect.set(r.rid, r);
  }

  const atributos: Extraccion["atributos"] = [];
  for (const [grupo, campos] of Object.entries((p.attributes ?? {}) as Record<string, Record<string, unknown>>))
    for (const [campo, leaf] of Object.entries(campos ?? {}))
      if (esHoja(leaf)) atributos.push({ grupo, campo, ...hoja(leaf, lect, nombreDoc) });
  const componentes: Extraccion["componentes"] = ((p.components ?? []) as Record<string, any>[]).map((comp) => ({
    id: comp.id, kind: comp.kind,
    params: Object.entries((comp.params ?? {}) as Record<string, unknown>).filter(([, v]) => esHoja(v))
      .map(([param, v]) => ({ param, ...hoja(v as Hojita, lect, nombreDoc) })),
  }));
  const issues: Extraccion["issues"] = ((p.issues ?? []) as Record<string, any>[]).map((i) => ({
    code: i.code, severity: i.severity, message: i.message, component: i.component ?? null, param: i.param ?? null,
    evid: hoja(i, lect, nombreDoc).evid,
  }));
  const datos: Extraccion = {
    tag, rev: Number(fila.rev), overall_confidence: fila.overall_confidence != null ? Number(fila.overall_confidence) : null,
    status: fila.status, created_at: fila.created_at, equipment: p.equipment, frame: p.frame, inputs: p.inputs,
    atributos, componentes, issues, n_lecturas: lect.size,
  };
  cache.set(k, { at: Date.now(), datos });
  return datos;
}
