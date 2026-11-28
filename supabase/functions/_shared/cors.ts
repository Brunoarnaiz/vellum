// CORS de las Edge Functions que llama la web (apps/web en Vercel vive en otro dominio que Supabase).
export const CORS: Record<string, string> = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, x-client-info, apikey, content-type",
  "Access-Control-Allow-Methods": "POST, OPTIONS",
};

export function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { ...CORS, "Content-Type": "application/json" } });
}

/** Error con su código HTTP, para responder {detail} sin perder el mensaje. */
export class HttpError extends Error {
  constructor(public status: number, msg: string) {
    super(msg);
  }
}
