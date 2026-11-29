// Cliente de Supabase del navegador: Auth (la sesión vive en localStorage), Postgres con RLS y Storage.
// Solo lleva la clave pública: lo que ve cada usuario lo deciden las políticas de la migración sec.

import { createClient, type SupabaseClient } from "@supabase/supabase-js";

export const SUPABASE_URL = (import.meta.env.VITE_SUPABASE_URL as string | undefined)?.replace(/\/$/, "") ?? "";
export const SUPABASE_KEY = (import.meta.env.VITE_SUPABASE_PUBLISHABLE_KEY as string | undefined) ?? "";

/** Falta configuración: la app enseña cómo arreglarlo en vez de romperse. */
export const configurado = Boolean(SUPABASE_URL && SUPABASE_KEY);

/** Se llega desde el enlace de una invitación o de recuperar la contraseña: hay que pedir una contraseña nueva. Se mira
 *  antes de crear el cliente, que consume los tokens de la URL (#access_token=…&type=invite) al arrancar. */
export const llegaParaPonerClave: boolean = (() => {
  try {
    const t = new URLSearchParams(location.hash.slice(1)).get("type") ?? new URLSearchParams(location.search).get("type");
    return t === "invite" || t === "recovery";
  } catch {
    return false;
  }
})();

export const supabase: SupabaseClient = createClient(
  SUPABASE_URL || "http://127.0.0.1:54321",
  SUPABASE_KEY || "sin-clave",
  { auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true } },
);

/** Identificador del proyecto (la parte de <ref>.supabase.co) o el host si es una instancia local. */
export function proyecto(): string {
  try {
    const h = new URL(SUPABASE_URL).hostname;
    return h.endsWith(".supabase.co") ? h.split(".")[0] : h;
  } catch {
    return "";
  }
}

/** Token de la sesión, para las llamadas que no hace supabase-js (subida con progreso, Datum). */
export async function token(): Promise<string | null> {
  const { data } = await supabase.auth.getSession();
  return data.session?.access_token ?? null;
}
