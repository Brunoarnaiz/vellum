// Botones «subir revisión» y «subir plano». La web no escribe en las tablas (RLS es solo de lectura): todo pasa por la
// Edge Function documents-upload, que comprueba quién eres y si puedes escribir en el plano.
//
//   1. plan       qué pasará (revisión, ruta, a cuál sustituye, duplicados). No escribe nada.
//   2. subir      vuelve a planificar con datos frescos y devuelve un token de subida firmada para esa ruta.
//   3. (Storage)  el navegador sube el fichero directo a Storage, con barra de progreso.
//   4. confirmar  la función comprueba que el fichero subido tiene ese SHA-256 y tamaño y lo registra en documents
//                 (y su equipo y la fila de acceso del plano, si son nuevos), todo en una transacción.
//
// Viene de hack-tc03: POST /api/planos/{doc_id}/revision[/plan] y /api/planos/nuevo[/plan] (dashboard/server.py).

import { sha256, type Alta, type PlanPlano, type PlanRevision } from "../api";
import { paginas } from "../pdf/pdfjs";
import { SUPABASE_KEY, SUPABASE_URL, supabase } from "../supabase";

const FUNCION = "documents-upload";

async function llamar<T>(body: Record<string, unknown>): Promise<T> {
  const { data, error } = await supabase.functions.invoke(FUNCION, { body });
  if (error) {
    let msg = error.message;
    const ctx = (error as { context?: Response }).context;
    if (ctx && typeof ctx.json === "function") {
      try {
        const b = await ctx.json();
        msg = b?.detail || b?.error || b?.message || msg;
      } catch { /* respuesta sin JSON */ }
    }
    if (/Failed to send a request/i.test(msg)) msg = `No se pudo contactar con la Edge Function ${FUNCION}: ¿está desplegada?`;
    throw new Error(msg);
  }
  return data as T;
}

type Fichero = { file_name: string; sha256: string; size: number };

export const planRevision = (docId: string, f: Fichero) =>
  llamar<PlanRevision>({ accion: "plan", tipo: "revision", doc_id: docId, ...f });

export const planPlano = (b: { tag: string; doc_type: string; rev: number | null } & Fichero) =>
  llamar<PlanPlano>({ accion: "plan", tipo: "plano", ...b });

/** PUT multipart a la URL de subida firmada, como storage-js uploadToSignedUrl pero con progreso (XHR). */
function subirFirmado(bucket: string, path: string, tokenSubida: string, file: File, onProgress: (p: number) => void) {
  const ruta = path.split("/").map(encodeURIComponent).join("/");
  const url = `${SUPABASE_URL}/storage/v1/object/upload/sign/${bucket}/${ruta}?token=${encodeURIComponent(tokenSubida)}`;
  return new Promise<void>((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", url);
    xhr.setRequestHeader("apikey", SUPABASE_KEY);
    xhr.setRequestHeader("x-upsert", "true");
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) return resolve();
      let msg = `${xhr.status} ${xhr.statusText}`;
      try {
        const b = JSON.parse(xhr.responseText);
        msg = b.message || b.error || msg;
      } catch { /* sin JSON */ }
      reject(new Error(`Storage no aceptó el fichero: ${msg}`));
    };
    xhr.onerror = () => reject(new Error("No se pudo subir el fichero a Storage"));
    const fd = new FormData();
    fd.append("cacheControl", "3600");
    fd.append("", file);
    xhr.send(fd);
  });
}

async function alta(base: Record<string, unknown>, file: File, onProgress: (p: number) => void): Promise<Alta> {
  const [hash, pages] = await Promise.all([sha256(file), paginas(file)]);
  const datos = { ...base, file_name: file.name, sha256: hash, size: file.size, page_count: pages };
  const s = await llamar<{ bucket: string; path: string; token: string }>({ accion: "subir", ...datos });
  await subirFirmado(s.bucket, s.path, s.token, file, onProgress);
  onProgress(1);
  return llamar<Alta>({ accion: "confirmar", ...datos });
}

export const subirRevision = (docId: string, file: File, onProgress: (p: number) => void) =>
  alta({ tipo: "revision", doc_id: docId }, file, onProgress);

export const subirPlano = (file: File, tag: string, docType: string, rev: number | null, onProgress: (p: number) => void) =>
  alta({ tipo: "plano", tag, doc_type: docType, rev }, file, onProgress);
