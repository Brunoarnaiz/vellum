// Cliente de la API de Datum: streaming SSE sobre POST /api/chat (EventSource solo admite GET), sesiones, modelos,
// herramientas y adjuntos. Las rutas son las de hack-tc03 (dashboard/server.py, docs/chat/README.md §14), ahora
// relativas a VITE_DATUM_API_URL (src/vellum/fase06_revision/api) y con el JWT de Supabase en Authorization.
import { token } from "../supabase";

export const DATUM_URL = ((import.meta.env.VITE_DATUM_API_URL as string | undefined) ?? "").replace(/\/$/, "");
/** Sin VITE_DATUM_API_URL el chat se abre, pero avisa de que Datum aún no está desplegado. */
export const datumDisponible = DATUM_URL !== "";
const SIN_DATUM = "Datum aún no está disponible en vellum: su API (fase 06) no está desplegada. Cuando lo esté, configura VITE_DATUM_API_URL.";

async function pedir(ruta: string, init: RequestInit = {}): Promise<Response> {
  if (!datumDisponible) throw new Error(SIN_DATUM);
  const t = await token();
  const headers = new Headers(init.headers);
  if (t) headers.set("Authorization", `Bearer ${t}`);
  return fetch(`${DATUM_URL}${ruta}`, { ...init, headers });
}

export type ChatEvent = {
  type: string;
  [k: string]: unknown;
};

export type ChatSessionSummary = {
  id: string;
  title: string;
  tag?: string | null;
  model?: string;
  tokens_in?: number;
  tokens_out?: number;
  cost_usd?: number;
  message_count?: number;   // nº de mensajes guardados (chat/sesiones.py: listar_sesiones)
  updated_at?: string;
};

export type ChatModelOption = {
  id: string;
  label: string;
  nota?: string;
};

export async function chatStream(
  body: {
    mensaje: string;
    sesion?: string | null;
    contexto?: Record<string, unknown> | null;
    modelo?: string | null;
    permitir?: string | null;
    adjuntos?: string[] | null;
  },
  onEvent: (ev: ChatEvent) => void,
  signal: AbortSignal,
): Promise<void> {
  const r = await pedir("/api/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!r.ok || !r.body) throw new Error(await detalle(r, "chat"));
  const reader = r.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i: number;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const chunk = buf.slice(0, i);
      buf = buf.slice(i + 2);
      for (const line of chunk.split("\n")) {
        if (line.startsWith("data: ")) {
          onEvent(JSON.parse(line.slice(6)) as ChatEvent);
        }
      }
    }
  }
}

export async function listChatModels(): Promise<{ default: string; modelos: ChatModelOption[] }> {
  const r = await pedir("/api/chat/modelos");
  if (!r.ok) {
    return {
      default: "claude-haiku-5-5",
      modelos: [
        { id: "claude-haiku-5-5", label: "Haiku 5.5" },
        { id: "claude-sonnet-5-5", label: "Sonnet 5.5" },
        { id: "claude-opus-5-5", label: "Opus 5.5" },
      ],
    };
  }
  return r.json();
}

/** Una fila de ops.chat_tools: herramienta (kind = tool) o guía (kind = skill). */
export type ChatToolRow = {
  name: string;
  kind: "tool" | "skill";
  description: string;
  read_only?: boolean;
  skill?: string | null;
  triggers?: string[];
  examples?: string[];
};

async function detalle(r: Response, que: string): Promise<string> {
  try {
    const b = await r.json();
    if (b?.detail) return typeof b.detail === "string" ? b.detail : JSON.stringify(b.detail);
  } catch { /* sin JSON */ }
  return `${que}: ${r.status} ${r.statusText}`;
}

/** Conversaciones del usuario en ops.chat_sessions (las 50 últimas). Lanza el error del servidor si no se pueden leer. */
export async function listChatSessions(): Promise<ChatSessionSummary[]> {
  const r = await pedir("/api/chat/sesiones");
  if (!r.ok) throw new Error(await detalle(r, "sesiones"));
  return r.json();
}

export async function loadChatSession(id: string): Promise<{ id: string; messages: Array<{ role: string; content: unknown; at?: string; model?: string; tokens_in?: number; tokens_out?: number; cost_usd?: number }> }> {
  const r = await pedir(`/api/chat/sesiones/${encodeURIComponent(id)}`);
  if (!r.ok) throw new Error(await detalle(r, "sesión"));
  return r.json();
}

/** PDF adjunto al asistente: guardado en el servidor, todavía sin registrar (chat/adjuntos.py). */
export type AdjuntoMeta = { adjunto_id: string; file_name: string; size: number; page_count: number | null; sha256: string };

/** Sube un PDF para el asistente (POST /api/chat/adjuntos) con progreso; aún no lo registra en documents. */
export function subirAdjunto(file: File, onProgress: (p: number) => void): { promesa: Promise<AdjuntoMeta>; cancelar: () => void } {
  const xhr = new XMLHttpRequest();
  const promesa = new Promise<AdjuntoMeta>(async (resolve, reject) => {
    if (!datumDisponible) return reject(new Error(SIN_DATUM));
    const fd = new FormData();
    fd.append("file", file);
    xhr.open("POST", `${DATUM_URL}/api/chat/adjuntos`);
    const t = await token();
    if (t) xhr.setRequestHeader("Authorization", `Bearer ${t}`);
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      let body: { detail?: unknown } & Partial<AdjuntoMeta> = {};
      try { body = JSON.parse(xhr.responseText); } catch { /* sin JSON */ }
      if (xhr.status >= 200 && xhr.status < 300 && body.adjunto_id) resolve(body as AdjuntoMeta);
      else reject(new Error(typeof body.detail === "string" ? body.detail : `${xhr.status} ${xhr.statusText}`));
    };
    xhr.onerror = () => reject(new Error("No se pudo conectar con la API"));
    xhr.onabort = () => reject(new DOMException("Cancelado", "AbortError"));
    xhr.send(fd);
  });
  return { promesa, cancelar: () => xhr.abort() };
}

/** Quita del servidor un adjunto que no se llegó a enviar. */
export function borrarAdjunto(id: string): void {
  pedir(`/api/chat/adjuntos/${encodeURIComponent(id)}`, { method: "DELETE" }).catch(() => {});
}

/** Catálogo de herramientas y skills (ops.chat_tools), para enseñar qué sabe hacer el asistente. */
export async function listChatTools(): Promise<ChatToolRow[]> {
  const r = await pedir("/api/chat/tools");
  if (!r.ok) return [];
  return r.json();
}
