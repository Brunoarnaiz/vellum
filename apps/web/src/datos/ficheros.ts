// Ficheros de Storage con URL firmada: el PDF (o IFC de referencia) de un documento en el bucket documents y el IFC
// del motor en el bucket ifc. Los buckets son privados; la política de storage.objects (sec.puede_ver_fichero) solo
// deja firmar lo que el usuario puede ver. Viene de hack-tc03: /api/documentos/{id}/archivo y /api/modelos/{id}/archivo.

import type { Documento } from "../api";
import { supabase } from "../supabase";

const VIGENCIA_S = 3600;
const MARGEN_MS = 5 * 60_000; // se vuelve a firmar si a la URL le quedan menos de 5 minutos

const rutasDoc = new Map<string, string>();
const rutasModelo = new Map<string, { bucket: string; path: string }>();
const firmadas = new Map<string, { url: string; hasta: number }>();

export function registrarDocumentos(docs: Documento[]) {
  for (const d of docs) if (d.storage_path) rutasDoc.set(d.doc_id, d.storage_path);
}

export function registrarModelos(rutas: [string, { bucket: string; path: string }][]) {
  for (const [id, r] of rutas) rutasModelo.set(id, r);
}

async function firmar(bucket: string, path: string): Promise<string> {
  const k = `${bucket}/${path}`;
  const ya = firmadas.get(k);
  if (ya && ya.hasta - Date.now() > MARGEN_MS) return ya.url;
  const { data, error } = await supabase.storage.from(bucket).createSignedUrl(path, VIGENCIA_S);
  if (error || !data?.signedUrl) {
    const msg = error?.message || "sin URL";
    throw new Error(/not found|no existe|object/i.test(msg) ? `El fichero no está en Storage o no tienes acceso (${bucket}/${path})` : msg);
  }
  firmadas.set(k, { url: data.signedUrl, hasta: Date.now() + VIGENCIA_S * 1000 });
  return data.signedUrl;
}

export async function urlDocumento(docId: string): Promise<string> {
  const path = rutasDoc.get(docId);
  if (!path) throw new Error("Ese documento no está en el catálogo visible");
  return firmar("documents", path);
}

export async function urlModelo(id: string): Promise<string> {
  const r = rutasModelo.get(id);
  if (!r) throw new Error("Modelo desconocido");
  return firmar(r.bucket, r.path);
}
