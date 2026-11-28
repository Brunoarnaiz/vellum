/// <reference lib="webworker" />
// Worker de web-ifc: abre el IFC, saca la geometría por elemento (ya colocada) y responde a consultas de propiedades.
// Así un IFC de 56 MB no congela la interfaz.
import * as WebIFC from "web-ifc";
import wasmUrl from "web-ifc/web-ifc.wasm?url";
import type { AWorker, Boquilla, DeWorker, ElemMeta, GeoChunk, Propiedades } from "./tipos";

const ctx = self as unknown as DedicatedWorkerGlobalScope;
const api = new WebIFC.IfcAPI();
let listo: Promise<void> | null = null;
const modelos = new Map<string, number>();

const init = () => (listo ??= api.Init((p: string) => (p.endsWith(".wasm") ? wasmUrl : p), true).then(() => {
  // los IFC de Tekla traen geometría que web-ifc no sabe mallar (avisos por centenares): solo se ven en modo depuración
  api.SetLogLevel(WebIFC.LogLevel.LOG_LEVEL_OFF);
}));
const post = (m: DeWorker, transfer: Transferable[] = []) => ctx.postMessage(m, transfer);

/** Decodifica el escape de texto de STEP (\X2\00D3\X0\, \X\E9, \S\…). */
function txt(v: unknown): string | null {
  if (v == null) return null;
  let s = String(v);
  if (!s.includes("\\")) return s;
  s = s.replace(/\\X2\\([0-9A-F]+)\\X0\\/gi, (_, h: string) => {
    let out = "";
    for (let i = 0; i < h.length; i += 4) out += String.fromCharCode(parseInt(h.slice(i, i + 4), 16));
    return out;
  });
  s = s.replace(/\\X\\([0-9A-F]{2})/gi, (_, h: string) => String.fromCharCode(parseInt(h, 16)));
  s = s.replace(/\\S\\(.)/g, (_, c: string) => String.fromCharCode(c.charCodeAt(0) + 128));
  return s;
}

const val = (o: any): any => (o && typeof o === "object" && "value" in o ? o.value : o);

function fmt(v: any): string {
  v = val(v);
  if (v == null) return "—";
  if (typeof v === "number") return Number.isInteger(v) ? String(v) : String(+v.toFixed(4));
  if (typeof v === "boolean") return v ? "sí" : "no";
  if (Array.isArray(v)) return v.map(fmt).join(", ");
  if (typeof v === "object") return v.expressID ? `#${v.expressID}` : "…";
  if (v === ".T.") return "sí";
  if (v === ".F.") return "no";
  return txt(v) ?? "—";
}

function psetsPlanos(psets: any[]): { name: string; props: [string, string][] }[] {
  const out: { name: string; props: [string, string][] }[] = [];
  for (const p of psets || []) {
    const name = txt(val(p?.Name)) || `#${p?.expressID}`;
    const props: [string, string][] = [];
    for (const h of p?.HasProperties || []) {
      const n = txt(val(h?.Name)) || "?";
      if (h?.NominalValue !== undefined) props.push([n, fmt(h.NominalValue)]);
      else if (h?.EnumerationValues) props.push([n, fmt(h.EnumerationValues)]);
      else if (h?.ListValues) props.push([n, fmt(h.ListValues)]);
      else props.push([n, "—"]);
    }
    for (const q of p?.Quantities || []) {
      const n = txt(val(q?.Name)) || "?";
      const v = q?.LengthValue ?? q?.AreaValue ?? q?.VolumeValue ?? q?.WeightValue ?? q?.CountValue ?? q?.TimeValue;
      props.push([n, fmt(v)]);
    }
    if (props.length) out.push({ name, props });
  }
  return out;
}

async function cargar(id: string, buffer: ArrayBuffer) {
  await init();
  post({ type: "progress", id, phase: "Leyendo el IFC", done: 0, total: 1 });
  const mid = api.OpenModel(new Uint8Array(buffer), { COORDINATE_TO_ORIGIN: true, CIRCLE_SEGMENTS: 24 });
  modelos.set(id, mid);
  const schema = api.GetModelSchema(mid);

  // ---- geometría: un bloque cada ~250 elementos, con los búferes transferidos (sin copia)
  let ids: number[] = [], vStart: number[] = [], iStart: number[] = [], opac: number[] = [];
  let pos: number[] = [], nor: number[] = [], col: number[] = [], idx: number[] = [];
  const conGeo: number[] = [];
  const flush = () => {
    if (!ids.length) return;
    const chunk: GeoChunk = {
      ids: Int32Array.from(ids), vStart: Int32Array.from(vStart), iStart: Int32Array.from(iStart), opacity: Float32Array.from(opac),
      pos: Float32Array.from(pos), nor: Float32Array.from(nor), col: Float32Array.from(col), idx: Uint32Array.from(idx),
    };
    post({ type: "geo", id, chunk }, [chunk.ids.buffer, chunk.vStart.buffer, chunk.iStart.buffer, chunk.opacity.buffer, chunk.pos.buffer, chunk.nor.buffer, chunk.col.buffer, chunk.idx.buffer]);
    ids = []; vStart = []; iStart = []; opac = []; pos = []; nor = []; col = []; idx = [];
  };

  api.StreamAllMeshes(mid, (mesh: WebIFC.FlatMesh, i: number, total: number) => {
    const geoms = mesh.geometries;
    const n = geoms.size();
    ids.push(mesh.expressID);
    vStart.push(pos.length / 3);
    iStart.push(idx.length);
    conGeo.push(mesh.expressID);
    let minA = 1;
    for (let g = 0; g < n; g++) {
      const pg = geoms.get(g);
      const geo = api.GetGeometry(mid, pg.geometryExpressID);
      const v = api.GetVertexArray(geo.GetVertexData(), geo.GetVertexDataSize());
      const ix = api.GetIndexArray(geo.GetIndexData(), geo.GetIndexDataSize());
      const m = pg.flatTransformation;  // 4x4 por columnas
      const base = pos.length / 3;
      const c = pg.color;
      minA = Math.min(minA, c.w);
      for (let k = 0; k < v.length; k += 6) {
        const x = v[k], y = v[k + 1], z = v[k + 2], nx = v[k + 3], ny = v[k + 4], nz = v[k + 5];
        pos.push(m[0] * x + m[4] * y + m[8] * z + m[12], m[1] * x + m[5] * y + m[9] * z + m[13], m[2] * x + m[6] * y + m[10] * z + m[14]);
        let tx = m[0] * nx + m[4] * ny + m[8] * nz, ty = m[1] * nx + m[5] * ny + m[9] * nz, tz = m[2] * nx + m[6] * ny + m[10] * nz;
        const l = Math.hypot(tx, ty, tz) || 1;
        tx /= l; ty /= l; tz /= l;
        nor.push(tx, ty, tz);
        col.push(c.x, c.y, c.z);
      }
      for (let k = 0; k < ix.length; k++) idx.push(ix[k] + base);
      geo.delete();
    }
    opac.push(minA);
    if (ids.length >= 250 || pos.length > 1.5e6) flush();
    if (i % 50 === 0) post({ type: "progress", id, phase: "Generando la geometría", done: i, total });
  });
  flush();

  // ---- metadatos de los elementos con geometría
  post({ type: "progress", id, phase: "Leyendo propiedades", done: 0, total: conGeo.length });
  const elements: ElemMeta[] = [];
  const candidatas: ElemMeta[] = [];
  for (const eid of conGeo) {
    let line: any = null;
    try { line = api.GetLine(mid, eid, false); } catch { /* sin línea */ }
    const type = api.GetNameFromTypeCode(api.GetLineType(mid, eid)) || "IFC?";
    const e: ElemMeta = {
      id: eid, type: type.toUpperCase(), name: txt(val(line?.Name)), tag: txt(val(line?.Tag)),
      objectType: txt(val(line?.ObjectType)), globalId: txt(val(line?.GlobalId)),
    };
    elements.push(e);
    const esBoq = e.objectType === "NOZZLE" || (e.tag || "").startsWith("NOZZLE") || /boquilla|nozzle/i.test(e.name || "");
    if (esBoq) candidatas.push(e);
  }

  // ---- boquillas (GA2M_Nozzle del motor; si no, lo que diga el nombre)
  const nozzles: Boquilla[] = [];
  for (const e of candidatas) {
    let props: Record<string, string> = {};
    try {
      const ps = psetsPlanos(await api.properties.getPropertySets(mid, e.id, true));
      for (const p of ps) if (/nozzle|port/i.test(p.name)) for (const [k, v] of p.props) props[k] ??= v;
    } catch { props = {}; }
    const num = (k: string) => (props[k] != null && props[k] !== "—" && !Number.isNaN(+props[k]) ? +props[k] : null);
    nozzles.push({
      id: e.id, mark: props.Mark || (e.tag || "").replace(/^NOZZLE:/, "") || e.name || `#${e.id}`,
      nps: num("NPS"), rating: props.Rating || null, facing: props.Facing || null, orientation: num("Orientation_deg"),
      elevation: num("FaceZ_mm"), service: props.Service || null, location: props.Location || null,
    });
  }

  // ---- unidad de longitud y proyecto
  let lengthUnit = "m";
  try {
    const us = api.GetLineIDsWithType(mid, WebIFC.IFCSIUNIT);
    for (let i = 0; i < us.size(); i++) {
      const u: any = api.GetLine(mid, us.get(i), false);
      if (val(u?.UnitType) === "LENGTHUNIT") lengthUnit = `${val(u?.Prefix) === "MILLI" ? "mm" : val(u?.Prefix) === "CENTI" ? "cm" : "m"}`;
    }
  } catch { /* sin unidades */ }
  let project: string | null = null;
  try {
    const ps = api.GetLineIDsWithType(mid, WebIFC.IFCPROJECT);
    if (ps.size()) { const p: any = api.GetLine(mid, ps.get(0), false); project = txt(val(p?.LongName)) || txt(val(p?.Name)); }
  } catch { /* sin proyecto */ }

  post({ type: "done", id, schema, elements, nozzles, coord: api.GetCoordinationMatrix(mid), lengthUnit, project });
}

async function propiedades(id: string, eid: number): Promise<Propiedades> {
  const mid = modelos.get(id);
  if (mid == null) throw new Error("Modelo cerrado");
  const line: any = api.GetLine(mid, eid, false);
  const attrs: [string, string][] = [["Clase IFC", api.GetNameFromTypeCode(api.GetLineType(mid, eid))], ["expressID", `#${eid}`]];
  for (const [k, v] of Object.entries(line || {})) {
    if (["expressID", "type", "OwnerHistory", "ObjectPlacement", "Representation"].includes(k)) continue;
    if (v == null) continue;
    const f = fmt(v);
    if (f !== "—" && !f.startsWith("#")) attrs.push([k, f]);
  }
  // Ojo: en web-ifc 0.0.66, getPropertySets(…, true, true) devuelve SOLO los del tipo. Se piden por separado.
  let psets: Propiedades["psets"] = [];
  try { psets = psetsPlanos(await api.properties.getPropertySets(mid, eid, true)); } catch { /* sin psets */ }
  try {
    const deTipo = psetsPlanos(await api.properties.getPropertySets(mid, eid, true, true));
    psets.push(...deTipo.map((p) => ({ ...p, name: `${p.name} (tipo)` })));
  } catch { /* sin tipo */ }
  return { attrs, psets };
}

ctx.onmessage = async (ev: MessageEvent<AWorker>) => {
  const m = ev.data;
  try {
    if (m.type === "load") await cargar(m.id, m.buffer);
    else if (m.type === "props") post({ type: "props", reqId: m.reqId, props: await propiedades(m.id, m.expressID) });
    else if (m.type === "close") {
      const mid = modelos.get(m.id);
      if (mid != null) { api.CloseModel(mid); modelos.delete(m.id); }
    }
  } catch (e: any) {
    post({ type: "error", id: (m as any).id, reqId: (m as any).reqId, message: String(e?.message || e) });
  }
};
