// De los eventos del chat (SSE, docs/chat/README.md §14) y de las conversaciones guardadas en ops.chat_sessions a las
// líneas de la terminal. Puro: sin React, para poder repintar una sesión igual que se vio en directo.
import type { ChatEvent } from "./sse";

export type Evidencia = { doc_id: string; page: number; bbox?: number[]; etiqueta?: string };
export type Cambio = { field_path?: string; value_before?: unknown; value_after?: unknown; unit?: string | null };
export type Resultado = { ok: boolean; estado?: string; summary: string; ms?: number };
export type AdjuntoChip = { nombre: string; paginas?: number | null; mb?: string };
export type DatoTarjeta = { k: string; v: string };

export type Linea =
  | { id: string; kind: "user"; text: string; ctx?: string; at?: string; adjuntos?: AdjuntoChip[] }
  | { id: string; kind: "skill"; name: string; reason: string }
  | { id: string; kind: "compact"; mode: string; tokensBefore: number; tokensAfter: number; turns: number }
  | { id: string; kind: "thinking"; text: string; abierto: boolean; vivo: boolean; t0: number; seg?: number }
  | {
      id: string; kind: "tool"; toolId: string; name: string; args: Record<string, unknown>; res?: Resultado; evidencias: Evidencia[];
      escribiendo?: number;   // caracteres de la llamada mientras el modelo aún la escribe (tool_input, p. ej. crear_html)
    }
  | {
      id: string; kind: "permiso"; planId: string; tag?: string; rev?: number | string | null; cambios: Cambio[]; aplicado: boolean;
      enviado?: boolean;
      // tarjeta de alta de documento (planificar_alta_documento): tipo «documento», sus datos y el texto del botón
      tipo?: string; titulo?: string; datos?: DatoTarjeta[]; boton?: string; mensaje?: string; nota?: string;
    }
  | { id: string; kind: "text"; text: string }
  | {
      id: string; kind: "meta"; steps?: number; stop?: string; tokensIn: number; tokensOut: number; cacheRead: number;
      costUsd: number; contextTokens?: number; contextLimit?: number; segundos?: number; model?: string;
      skills: number; tools: number; at?: string;
    }
  | { id: string; kind: "error"; message: string };

export type Pensamiento = Extract<Linea, { kind: "thinking" }>;
export type LineaTool = Extract<Linea, { kind: "tool" }>;
type LineaPermiso = Extract<Linea, { kind: "permiso" }>;

let seq = 0;
export const uid = (p: string) => `${p}-${Date.now().toString(36)}-${++seq}`;

// ---------------------------------------------------------------- utilidades

/** Página de un page_id («<doc>_p009_v1» → 9). */
export function paginaDe(pageId: unknown): number | undefined {
  const m = typeof pageId === "string" ? pageId.match(/_p(\d+)(?:_|$)/) : null;
  return m ? Number(m[1]) : undefined;
}

export function bboxDe(raw: unknown): number[] | undefined {
  if (Array.isArray(raw) && raw.length === 4 && raw.every((n) => typeof n === "number")) return raw as number[];
  if (raw && typeof raw === "object") {
    const o = raw as Record<string, unknown>;
    const v = [o.x0, o.y0, o.x1, o.y1];
    if (v.every((n) => typeof n === "number")) return v as number[];
  }
  return undefined;
}

/** Recuadros para el visor: cualquier dict con doc_id + page_id, esté donde esté (§9.5). */
export function evidenciasDe(res: unknown): Evidencia[] {
  const out: Evidencia[] = [];
  const vistos = new Set<string>();
  const andar = (x: unknown) => {
    if (Array.isArray(x)) { x.forEach(andar); return; }
    if (!x || typeof x !== "object") return;
    const o = x as Record<string, unknown>;
    if (typeof o.doc_id === "string" && (o.page_id || o.page)) {
      const page = typeof o.page === "number" ? o.page : paginaDe(o.page_id);
      if (page) {
        const k = `${o.doc_id}|${page}`;
        if (!vistos.has(k)) {
          vistos.add(k);
          out.push({ doc_id: o.doc_id, page, bbox: bboxDe(o.bbox_pt ?? o.bbox_fila_pt ?? o.bbox), etiqueta: typeof o.etiqueta === "string" ? o.etiqueta : undefined });
        }
      }
    }
    for (const [k, v] of Object.entries(o)) if (k !== "_guia") andar(v);
  };
  andar(res);
  return out.slice(0, 8);
}

function valores(x: unknown, out: Record<string, unknown>[] = []): Record<string, unknown>[] {
  if (Array.isArray(x)) x.forEach((v) => valores(v, out));
  else if (x && typeof x === "object") {
    const o = x as Record<string, unknown>;
    if ("valor" in o) out.push(o);
    for (const [k, v] of Object.entries(o)) if (k !== "_guia") valores(v, out);
  }
  return out;
}

/** El «⎿» de una herramienta a partir de su resultado guardado (la misma regla que chat/ al emitir tool_result). */
export function resumenDe(res: Record<string, unknown>): string {
  const estado = String(res.estado ?? (res.ok === false ? "ERROR" : "OK"));
  if (estado === "AMBIGUO") return `AMBIGUO · ${Array.isArray(res.opciones) ? res.opciones.length : 0} opciones`;
  if (["ERROR", "NO_ENCONTRADO", "SIN_DATOS"].includes(estado)) return `${estado} · ${String(res.motivo ?? res.error ?? "").slice(0, 80)}`;
  if (typeof res.resumen === "string" && res.resumen) return `${estado} · ${res.resumen}`;
  if (estado === "PENDIENTE_PERMISO") return `esperando «Aplicar» · ${Array.isArray(res.cambios) ? res.cambios.length : 0} cambios`;
  if (Array.isArray(res.cambios)) return `${estado} · ${res.cambios.length} cambios${res.modification_id ? ` · ${res.modification_id}` : ""}`;
  const vals = valores(res);
  if (vals.length) {
    const v = vals[0];
    const uno = `${v.etiqueta ?? ""} ${v.valor} ${v.unidad ?? ""}`.trim();
    const pag = paginaDe((v.evidencia as Record<string, unknown> | undefined)?.page_id);
    return `${estado} · ${uno}${v.rev ? ` · rev ${v.rev}` : ""}${pag ? ` · p${pag}` : ""}${vals.length > 1 ? ` (+${vals.length - 1})` : ""}`;
  }
  if (typeof res.resumen === "string") return res.resumen;
  return estado;
}

export function fmtArgs(args: Record<string, unknown>): string {
  return Object.entries(args || {})
    .filter(([, v]) => v !== undefined && v !== null && v !== "")
    .map(([k, v]) => {
      const s = typeof v === "string" ? v : JSON.stringify(v);
      return `${k}: ${s.length > 40 ? s.slice(0, 38) + "…" : s}`;
    })
    .join(", ");
}

const desde = (ls: Linea[]) => {
  let i = ls.length - 1;
  while (i >= 0 && ls[i].kind !== "user") i--;
  return ls.slice(i + 1);
};

/** Cierra los «Pensando…» que siguen vivos (llega texto, una herramienta o el final). */
function cerrarPensamientos(ls: Linea[], ahora: number, plegar: boolean): Linea[] {
  return ls
    .filter((l) => !(l.kind === "thinking" && l.vivo && !l.text.trim()))
    .map((l) => (l.kind === "thinking" && l.vivo ? { ...l, vivo: false, seg: (ahora - l.t0) / 1000, abierto: plegar ? false : l.abierto } : l));
}

/** El turno acaba sin terminar del todo (error, o parado): «Aplicar» vuelve a estar disponible si no llegó a aplicarse. */
function soltarPermisos(ls: Linea[]): Linea[] {
  return ls.some((l) => l.kind === "permiso" && l.enviado && !l.aplicado)
    ? ls.map((l) => (l.kind === "permiso" && l.enviado && !l.aplicado ? { ...l, enviado: false } : l))
    : ls;
}

/** Turno cortado (Esc, error del stream o del servidor): se cierra el razonamiento, las herramientas que seguían en
 * marcha dejan de girar y el botón «Aplicar» se reactiva si el cambio no llegó a escribirse. */
export function cortarTurno(ls: Linea[], ahora: number, plegar: boolean, motivo: string): Linea[] {
  const c = cerrarPensamientos(ls, ahora, plegar);
  let i = c.length - 1;
  while (i >= 0 && c[i].kind !== "user") i--;
  return soltarPermisos(c.map((l, j) => (j > i && l.kind === "tool" && !l.res ? { ...l, res: { ok: false, estado: "SIN_RESPUESTA", summary: motivo } } : l)));
}

/** aplicar_modificacion respondió bien: la tarjeta de su plan pasa a «Aplicado». */
function marcarAplicado(ls: Linea[], planId: string): Linea[] {
  let i = ls.findIndex((l) => l.kind === "permiso" && l.planId === planId);
  if (i < 0) i = ls.findIndex((l) => l.kind === "permiso" && l.enviado && !l.aplicado);
  if (i < 0) return ls;
  const copia = ls.slice();
  copia[i] = { ...(copia[i] as LineaPermiso), aplicado: true, enviado: false };
  return copia;
}

const aplicadoBien = (ok: boolean, estado?: string) => ok && !["ERROR", "PENDIENTE_PERMISO", "NO_ENCONTRADO"].includes(String(estado));
/** Las herramientas que escriben con el botón de una tarjeta: al responder bien, su tarjeta pasa a «hecho». */
export const ESCRIBEN = new Set(["aplicar_modificacion", "registrar_documento"]);

/** Los campos de la tarjeta que vienen del evento «permiso» o del «permiso» guardado en el resultado. */
function tarjeta(o: Record<string, unknown>): Partial<LineaPermiso> {
  const datos = Array.isArray(o.datos)
    ? (o.datos as unknown[]).filter((d): d is DatoTarjeta => !!d && typeof d === "object" && typeof (d as DatoTarjeta).k === "string")
        .map((d) => ({ k: d.k, v: String(d.v ?? "") }))
    : undefined;
  const txt = (k: string) => (typeof o[k] === "string" && o[k] ? (o[k] as string) : undefined);
  return { tipo: txt("tipo"), titulo: txt("titulo"), datos, boton: txt("boton"), mensaje: txt("mensaje"), nota: txt("nota") };
}

/** «[Adjunto] «GAD_X_rev2.pdf» · adjunto_id=… · 3 pág. · 2,1 MB» (prompt.cola) → chip. */
export function adjuntoDeLinea(linea: string): AdjuntoChip | null {
  const m = /^\[Adjunto\] «(.+?)»(.*)$/.exec(linea);
  if (!m) return null;
  const pags = /·\s*(\d+) pág\./.exec(m[2]);
  const mb = /·\s*([\d,]+ MB)/.exec(m[2]);
  return { nombre: m[1], paginas: pags ? Number(pags[1]) : null, mb: mb?.[1] };
}

function adjuntar(ls: Linea[], toolId: string, f: (l: LineaTool) => LineaTool): Linea[] {
  for (let i = ls.length - 1; i >= 0; i--) {
    const l = ls[i];
    if (l.kind === "tool" && (!toolId || l.toolId === toolId)) {
      const copia = ls.slice();
      copia[i] = f(l);
      return copia;
    }
  }
  return ls;
}

// ---------------------------------------------------------------- en directo

/** Una línea más (o una actualización) por cada evento del SSE. plegar: el razonamiento se pliega al terminar. */
export function aplicar(ls: Linea[], ev: ChatEvent, ahora: number, plegar: boolean, t0Turno: number): Linea[] {
  switch (ev.type) {
    case "skill":
      return [...ls, { id: uid("sk"), kind: "skill", name: String(ev.name ?? ""), reason: String(ev.reason ?? "") }];
    case "compact":
      return [...ls, {
        id: uid("cmp"), kind: "compact", mode: String(ev.mode ?? "prune"), tokensBefore: Number(ev.tokens_before ?? 0),
        tokensAfter: Number(ev.tokens_after ?? 0), turns: Number(ev.turns_compacted ?? 0),
      }];
    case "thinking_start":
      return [...ls, { id: uid("th"), kind: "thinking", text: "", abierto: true, vivo: true, t0: ahora }];
    case "thinking": {
      const delta = String(ev.delta ?? "");
      if (!delta) return ls;
      const u = ls[ls.length - 1];
      if (u?.kind === "thinking" && u.vivo) return [...ls.slice(0, -1), { ...u, text: u.text + delta }];
      return [...ls, { id: uid("th"), kind: "thinking", text: delta, abierto: true, vivo: true, t0: ahora }];
    }
    case "text": {
      const delta = String(ev.delta ?? "");
      if (!delta) return ls;
      const c = cerrarPensamientos(ls, ahora, plegar);
      const u = c[c.length - 1];
      if (u?.kind === "text") return [...c.slice(0, -1), { ...u, text: u.text + delta }];
      return [...c, { id: uid("tx"), kind: "text", text: delta }];
    }
    case "tool_input": {   // el modelo sigue escribiendo una llamada larga: la línea aparece ya y cuenta caracteres
      const toolId = String(ev.id ?? "");
      const chars = Number(ev.chars ?? 0);
      const nombre = typeof ev.nombre === "string" ? { nombre: ev.nombre } : {};
      if (ls.some((l) => l.kind === "tool" && l.toolId === toolId)) {
        return adjuntar(ls, toolId, (l) => ({ ...l, args: { ...l.args, ...nombre }, escribiendo: chars }));
      }
      return [...cerrarPensamientos(ls, ahora, plegar), {
        id: uid("tl"), kind: "tool", toolId, name: String(ev.name ?? ""), args: nombre, evidencias: [], escribiendo: chars,
      }];
    }
    case "tool": {
      const args = (ev.args && typeof ev.args === "object" ? ev.args : {}) as Record<string, unknown>;
      const toolId = String(ev.id ?? "");
      if (toolId && ls.some((l) => l.kind === "tool" && l.toolId === toolId)) {
        return adjuntar(ls, toolId, (l) => ({ ...l, args, escribiendo: undefined }));
      }
      return [...cerrarPensamientos(ls, ahora, plegar), {
        id: uid("tl"), kind: "tool", toolId, name: String(ev.name ?? ""), args, evidencias: [],
      }];
    }
    case "tool_result": {
      const estado = typeof ev.estado === "string" ? ev.estado : undefined;
      let planAplicado: string | null = null;
      const c = adjuntar(ls, String(ev.id ?? ""), (l) => {
        if (ESCRIBEN.has(l.name) && aplicadoBien(Boolean(ev.ok), estado)) planAplicado = String(l.args.plan_id ?? "");
        return { ...l, res: { ok: Boolean(ev.ok), estado, summary: String(ev.summary ?? ""), ms: typeof ev.ms === "number" ? ev.ms : undefined } };
      });
      return planAplicado === null ? c : marcarAplicado(c, planAplicado);
    }
    case "evidence": {
      const docId = String(ev.doc_id ?? "");
      const page = typeof ev.page === "number" ? ev.page : paginaDe(ev.page_id);
      if (!docId || !page) return ls;
      const e: Evidencia = { doc_id: docId, page, bbox: bboxDe(ev.bbox_pt ?? ev.bbox_fila_pt ?? ev.bbox), etiqueta: typeof ev.etiqueta === "string" ? ev.etiqueta : undefined };
      return adjuntar(ls, String(ev.tool_id ?? ""), (l) =>
        l.evidencias.some((x) => x.doc_id === e.doc_id && x.page === e.page) ? l : { ...l, evidencias: [...l.evidencias, e] });
    }
    case "permiso": {
      const planId = String(ev.plan_id ?? "");
      if (!planId) return ls;
      const cambios = Array.isArray(ev.cambios) ? (ev.cambios as Cambio[]) : [];
      const i = ls.findIndex((l) => l.kind === "permiso" && l.planId === planId);
      const extra = tarjeta(ev);
      if (i >= 0) {   // otro permiso para el mismo plan: se reactiva el botón
        const copia = ls.slice();
        const previa = copia[i] as LineaPermiso;
        copia[i] = { ...previa, ...Object.fromEntries(Object.entries(extra).filter(([, v]) => v !== undefined)), cambios, aplicado: false, enviado: false };
        return copia;
      }
      return [...ls, {
        id: uid("prm"), kind: "permiso", planId, tag: typeof ev.tag === "string" ? ev.tag : undefined,
        rev: (ev.rev as number | string | null | undefined) ?? null, cambios, aplicado: false, ...extra,
      }];
    }
    case "done": {
      const c = soltarPermisos(cerrarPensamientos(ls, ahora, plegar));
      const turno = desde(c);
      return [...c, {
        id: uid("dn"), kind: "meta", steps: Number(ev.steps ?? 0), stop: String(ev.stop ?? "answer"),
        tokensIn: Number(ev.tokens_in ?? 0), tokensOut: Number(ev.tokens_out ?? 0), cacheRead: Number(ev.cache_read ?? 0),
        costUsd: Number(ev.cost_usd ?? 0), contextTokens: Number(ev.context_tokens ?? 0) || undefined,
        contextLimit: Number(ev.context_limit ?? 0) || undefined, segundos: Math.max(0.1, (ahora - t0Turno) / 1000),
        model: typeof ev.model === "string" ? ev.model : undefined,
        skills: turno.filter((l) => l.kind === "skill").length, tools: turno.filter((l) => l.kind === "tool").length,
      }];
    }
    case "error":
      return [...cortarTurno(ls, ahora, plegar, "sin respuesta: el turno terminó con error"), { id: uid("err"), kind: "error", message: String(ev.message ?? ev.code ?? "Error en el chat") }];
    default:
      return ls;
  }
}

// ---------------------------------------------------------------- conversación guardada

type Bloque = Record<string, unknown>;
export type MensajeGuardado = { role: string; content: unknown; at?: string; model?: string; tokens_in?: number; tokens_out?: number; cost_usd?: number; compaction?: boolean };

function textoDe(content: unknown): string {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) return content.map((b) => (b && typeof b === "object" && typeof (b as Bloque).text === "string" ? (b as Bloque).text : "")).join("\n");
  return content == null ? "" : JSON.stringify(content);
}

const RESUMEN = "[Resumen de conversación anterior";
const ACUSE = "Entendido. Continúo con este resumen";

/** «[Pantalla] El usuario tiene abierto: plano 30V07, rev 2, página 1. Si pregunta…» → «30V07 · rev 2 · p1» (como en directo). */
function ctxDePantalla(linea: string): string {
  const m = /tiene abierto:\s*(.*?)\.\s*Si pregunta/.exec(linea);
  const donde = (m ? m[1] : linea.replace(/^\[Pantalla\]\s*/, "")).trim();
  return donde.replace(/^plano\s+/, "").replace(/,\s*rev\s+/, " · rev ").replace(/,\s*página\s+/, " · p");
}

/** Resultado guardado de una herramienta: JSON, a veces con la guía de su skill detrás («\n\n[Skill «x» activa…») o
 * recortado («…[recortado…»). Devuelve el JSON si se puede leer y la skill que llegó con la herramienta. */
function leerResultado(raw: string): { j: Record<string, unknown> | null; skill?: string; recortado: boolean } {
  const corte = raw.indexOf("\n\n[Skill «");
  const cuerpo = corte >= 0 ? raw.slice(0, corte) : raw;
  const skill = corte >= 0 ? /\[Skill «([^»]+)»/.exec(raw.slice(corte))?.[1] : undefined;
  try {
    const j = JSON.parse(cuerpo);
    return { j: j && typeof j === "object" && !Array.isArray(j) ? (j as Record<string, unknown>) : null, skill, recortado: false };
  } catch {
    return { j: null, skill, recortado: cuerpo.includes("…[recortado") };
  }
}

/** Repinta una sesión de ops.chat_sessions con las mismas líneas que se vieron en directo, más el coste de cada respuesta. */
export function repintar(mensajes: MensajeGuardado[]): Linea[] {
  const out: Linea[] = [];
  const nombres = new Map<string, { name: string; input: Record<string, unknown> }>();
  let saltarAcuse = false;
  let acc: { tokensIn: number; tokensOut: number; cost: number; model?: string; at?: string; pasos: number } | null = null;

  const cerrarTurno = () => {
    if (!acc || !acc.pasos) { acc = null; return; }
    const turno = desde(out);
    out.push({
      id: uid("dn"), kind: "meta", steps: acc.pasos, tokensIn: acc.tokensIn, tokensOut: acc.tokensOut, cacheRead: 0,
      costUsd: acc.cost, model: acc.model, at: acc.at,
      skills: turno.filter((l) => l.kind === "skill").length, tools: turno.filter((l) => l.kind === "tool").length,
    });
    acc = null;
  };

  for (const m of mensajes) {
    const bloques: Bloque[] = Array.isArray(m.content) ? (m.content as Bloque[]) : typeof m.content === "string" ? [{ type: "text", text: m.content }] : [];
    // compactación: en directo era una sola línea «⟳ contexto compactado», no una pregunta (ni cuenta como tal)
    const primero = bloques.find((b) => b.type === "text" && typeof b.text === "string");
    if (m.role === "user" && (m.compaction === true || String(primero?.text ?? "").startsWith(RESUMEN))) {
      cerrarTurno();
      const turnos = Number(/\((\d+) turnos compactados/.exec(String(primero?.text ?? ""))?.[1] ?? 0);
      out.push({ id: uid("cmp"), kind: "compact", mode: "summary", tokensBefore: 0, tokensAfter: 0, turns: turnos });
      saltarAcuse = true;
      continue;
    }
    if (m.role === "assistant" && saltarAcuse && String(primero?.text ?? "").startsWith(ACUSE)) { saltarAcuse = false; continue; }
    saltarAcuse = false;

    if (m.role === "user") {
      const textos: string[] = [];
      const adjuntos: AdjuntoChip[] = [];
      let ctx: string | undefined;
      for (const b of bloques) {
        if (b.type === "text" && typeof b.text === "string") {
          // la cola del turno (prompt.cola) no es texto del usuario: [Pantalla] va a la línea de contexto y el aviso de
          // «Aplicar» no se enseña
          const propias: string[] = [];
          for (const linea of b.text.split("\n")) {
            const adj = adjuntoDeLinea(linea);
            if (linea.startsWith("[Pantalla]")) ctx = ctxDePantalla(linea);
            else if (adj) adjuntos.push(adj);
            else if (!linea.startsWith("[El usuario ha pulsado «")) propias.push(linea);
          }
          const t = propias.join("\n").trim();
          if (t) textos.push(t);
        } else if (b.type === "tool_result") {
          const tid = String(b.tool_use_id ?? "");
          const uso = nombres.get(tid);
          if (uso?.name === "load_skill") continue;
          const raw = textoDe(b.content);
          const { j, skill, recortado } = leerResultado(raw);
          let res: Resultado = { ok: !b.is_error, summary: recortado ? "resultado recortado (muy largo)" : raw.slice(0, 120) };
          let evs: Evidencia[] = [];
          if (j) {
            const estado = typeof j.estado === "string" ? j.estado : undefined;
            res = { ok: j.ok === false || b.is_error ? false : estado !== "ERROR", estado, summary: resumenDe(j) };
            evs = evidenciasDe(j);
          }
          for (let i = out.length - 1; i >= 0; i--) {
            const l = out[i];
            if (l.kind === "tool" && l.toolId === tid) { out[i] = { ...l, res, evidencias: evs }; break; }
          }
          if (skill) out.push({ id: uid("sk"), kind: "skill", name: skill, reason: "con la herramienta" });
          const conTarjeta = j && j.plan_id && (j.estado === "PENDIENTE_PERMISO" || (res.ok && j.permiso && typeof j.permiso === "object"));
          if (j && conTarjeta) {
            const extra = j.permiso && typeof j.permiso === "object" ? tarjeta(j.permiso as Record<string, unknown>) : {};
            const k = out.findIndex((l) => l.kind === "permiso" && l.planId === String(j.plan_id));
            if (k >= 0) out[k] = { ...(out[k] as LineaPermiso), aplicado: false };   // volvió a pedirse: misma tarjeta
            else out.push({
              id: uid("prm"), kind: "permiso", planId: String(j.plan_id), tag: typeof j.tag === "string" ? j.tag : undefined,
              rev: (j.rev as number | string | null | undefined) ?? null, cambios: Array.isArray(j.cambios) ? (j.cambios as Cambio[]) : [], aplicado: false,
              ...extra,
            });
          }
          if (uso && ESCRIBEN.has(uso.name) && aplicadoBien(res.ok, res.estado)) {
            const plan = String(uso.input.plan_id ?? "");
            const k = out.findIndex((l) => l.kind === "permiso" && l.planId === plan);
            if (k >= 0) out[k] = { ...(out[k] as LineaPermiso), aplicado: true };
          }
        }
      }
      if (textos.length || adjuntos.length) {
        cerrarTurno();
        out.push({ id: uid("u"), kind: "user", text: textos.join("\n"), ctx, at: m.at, ...(adjuntos.length ? { adjuntos } : {}) });
      }
    } else if (m.role === "assistant") {
      if (m.tokens_in != null || m.cost_usd != null) {
        acc ??= { tokensIn: 0, tokensOut: 0, cost: 0, pasos: 0 };
        acc.tokensIn += Number(m.tokens_in ?? 0);
        acc.tokensOut += Number(m.tokens_out ?? 0);
        acc.cost += Number(m.cost_usd ?? 0);
        acc.model = m.model ?? acc.model;
        acc.at = m.at ?? acc.at;
        acc.pasos += 1;
      }
      for (const b of bloques) {
        if (b.type === "thinking" && typeof b.thinking === "string" && b.thinking.trim()) {
          out.push({ id: uid("th"), kind: "thinking", text: b.thinking, abierto: false, vivo: false, t0: 0 });
        } else if (b.type === "tool_use") {
          const tid = String(b.id ?? "");
          const name = String(b.name ?? "");
          const input = (b.input && typeof b.input === "object" ? b.input : {}) as Record<string, unknown>;
          nombres.set(tid, { name, input });
          if (name === "load_skill") out.push({ id: uid("sk"), kind: "skill", name: String(input.nombre ?? input.name ?? ""), reason: tid.startsWith("toolu_auto") ? "automática" : "cargada" });
          else out.push({ id: uid("tl"), kind: "tool", toolId: tid, name, args: input, evidencias: [] });
        } else if (b.type === "text" && typeof b.text === "string" && b.text.trim()) {
          out.push({ id: uid("tx"), kind: "text", text: b.text });
        }
      }
    }
  }
  cerrarTurno();
  return out;
}
