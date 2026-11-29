// Cliente de la API de Datum: streaming SSE sobre POST /api/chat (EventSource solo admite GET), sesiones, modelos,
// herramientas y adjuntos. Las rutas son las de hack-tc03 (dashboard/server.py, docs/chat/README.md §14), ahora
// relativas a VITE_DATUM_API_URL (src/vellum/fase06_revision/api) y con el JWT de Supabase en Authorization.
import { sha256 } from "../api";
import { principio } from "../pdf/pdfjs";
import { SUPABASE_KEY, SUPABASE_URL, token } from "../supabase";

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

/** Una fila de datum_tools: herramienta (kind = tool) o guía (kind = skill). */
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

/** Conversaciones del usuario en datum_sessions (las 50 últimas). Lanza el error del servidor si no se pueden leer. */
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

/** PDF adjunto al asistente: en el bucket privado datum, a la espera de que el usuario pulse «Registrar»
 * (src/vellum/fase06_revision/datum/adjuntos.py). */
export type AdjuntoMeta = { adjunto_id: string; file_name: string; size: number; page_count: number | null; sha256: string };
type Sitio = AdjuntoMeta & { subida: { bucket: string; path: string; token: string } };

/** PUT multipart a la URL de subida firmada (como storage-js uploadToSignedUrl, pero con progreso). */
function subirFirmado(s: Sitio["subida"], file: File, onProgress: (p: number) => void, xhr: XMLHttpRequest): Promise<void> {
  const ruta = s.path.split("/").map(encodeURIComponent).join("/");
  return new Promise<void>((resolve, reject) => {
    xhr.open("PUT", `${SUPABASE_URL}/storage/v1/object/upload/sign/${s.bucket}/${ruta}?token=${encodeURIComponent(s.token)}`);
    xhr.setRequestHeader("apikey", SUPABASE_KEY);
    xhr.setRequestHeader("x-upsert", "true");
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) return resolve();
      let msg = `${xhr.status} ${xhr.statusText}`;
      try { const b = JSON.parse(xhr.responseText); msg = b.message || b.error || msg; } catch { /* sin JSON */ }
      reject(new Error(`Storage no aceptó el PDF: ${msg}`));
    };
    xhr.onerror = () => reject(new Error("No se pudo subir el PDF a Storage"));
    xhr.onabort = () => reject(new DOMException("Cancelado", "AbortError"));
    const fd = new FormData();
    fd.append("cacheControl", "3600");
    fd.append("", file);
    xhr.send(fd);
  });
}

/** Sube un PDF para el asistente: la API le da sitio (POST /api/chat/adjuntos, con su SHA-256, páginas y el texto del
 * principio) y una URL firmada, y el navegador lo sube directo a Storage con progreso: no pasa por la API, que en
 * Vercel no admite cuerpos de más de 4,5 MB. Aún no lo registra en documents. */
export function subirAdjunto(file: File, onProgress: (p: number) => void): { promesa: Promise<AdjuntoMeta>; cancelar: () => void } {
  const xhr = new XMLHttpRequest();
  let cancelado = false;
  let sitio: Sitio | null = null;
  const promesa = (async () => {
    if (!datumDisponible) throw new Error(SIN_DATUM);
    const [hash, pdf] = await Promise.all([sha256(file), principio(file)]);
    if (cancelado) throw new DOMException("Cancelado", "AbortError");
    const r = await pedir("/api/chat/adjuntos", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ file_name: file.name, size: file.size, sha256: hash, page_count: pdf.paginas, texto: pdf.texto }),
    });
    if (!r.ok) throw new Error(await detalle(r, "adjunto"));
    sitio = (await r.json()) as Sitio;
    if (cancelado) throw new DOMException("Cancelado", "AbortError");
    await subirFirmado(sitio.subida, file, onProgress, xhr);
    const { adjunto_id, file_name, size, page_count, sha256: sha } = sitio;
    return { adjunto_id, file_name, size, page_count, sha256: sha };
  })().catch((e) => {
    if (sitio) borrarAdjunto(sitio.adjunto_id);   // el sitio reservado no se queda huérfano
    throw e;
  });
  return { promesa, cancelar: () => { cancelado = true; xhr.abort(); } };
}

/** Quita del servidor un adjunto que no se llegó a enviar. */
export function borrarAdjunto(id: string): void {
  pedir(`/api/chat/adjuntos/${encodeURIComponent(id)}`, { method: "DELETE" }).catch(() => {});
}

/** Catálogo de herramientas y skills (datum_tools), para enseñar qué sabe hacer el asistente. */
export async function listChatTools(): Promise<ChatToolRow[]> {
  const r = await pedir("/api/chat/tools");
  if (!r.ok) return [];
  return r.json();
}
