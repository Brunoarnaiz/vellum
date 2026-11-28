// Clientes de Supabase para las Edge Functions:
//   admin()        clave secreta: se salta RLS. Para leer todo lo que hace falta para planificar y para escribir.
//   delUsuario()   la clave pública con el JWT de quien llama: lo que devuelve es lo que ese usuario ve (RLS de sec).
// Las Edge Functions reciben SUPABASE_URL y las claves en su entorno (en local, `supabase functions serve`).

import { createClient, type SupabaseClient } from "npm:@supabase/supabase-js@2.119.0";
import { HttpError } from "./cors.ts";

/** Primera clave de un JSON {"default": "..."} (SUPABASE_SECRET_KEYS / SUPABASE_PUBLISHABLE_KEYS). */
function deJson(v: string | undefined): string | undefined {
  if (!v) return undefined;
  try {
    const o = JSON.parse(v);
    return typeof o === "string" ? o : o.default ?? Object.values(o)[0];
  } catch {
    return undefined;
  }
}

const env = (k: string) => Deno.env.get(k) || undefined;
const URL_SB = () => env("SUPABASE_URL") ?? "";
const SECRETA = () => env("SUPABASE_SECRET_KEY") ?? deJson(env("SUPABASE_SECRET_KEYS")) ?? env("SUPABASE_SERVICE_ROLE_KEY") ?? "";
const PUBLICA = () => env("SUPABASE_PUBLISHABLE_KEY") ?? deJson(env("SUPABASE_PUBLISHABLE_KEYS")) ?? env("SUPABASE_ANON_KEY") ?? "";

const opciones = { auth: { persistSession: false, autoRefreshToken: false } };

export function admin(): SupabaseClient {
  return createClient(URL_SB(), SECRETA(), opciones);
}

export function delUsuario(jwt: string): SupabaseClient {
  return createClient(URL_SB(), PUBLICA(), { ...opciones, global: { headers: { Authorization: `Bearer ${jwt}` } } });
}

export interface Usuario {
  id: string;
  email: string;
  jwt: string;
}

/** Quién llama, por el JWT de Authorization. Sin sesión válida, 401. */
export async function usuario(req: Request, sb: SupabaseClient): Promise<Usuario> {
  const jwt = (req.headers.get("Authorization") ?? "").replace(/^Bearer\s+/i, "");
  if (!jwt) throw new HttpError(401, "Falta la sesión: vuelve a entrar");
  const { data, error } = await sb.auth.getUser(jwt);
  if (error || !data.user) throw new HttpError(401, "La sesión no es válida o ha caducado: vuelve a entrar");
  return { id: data.user.id, email: data.user.email ?? data.user.id, jwt };
}

/** Todas las filas de una consulta, de mil en mil (max_rows de la Data API). */
export async function todas<T>(consulta: (desde: number, hasta: number) => PromiseLike<{ data: unknown; error: { message: string } | null }>): Promise<T[]> {
  const out: T[] = [];
  for (let desde = 0; ; desde += 1000) {
    const { data, error } = await consulta(desde, desde + 999);
    if (error) throw new Error(error.message);
    const filas = (data ?? []) as T[];
    out.push(...filas);
    if (filas.length < 1000) return out;
  }
}
