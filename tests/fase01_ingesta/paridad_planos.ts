// Lado TypeScript de test_paridad_web.py: lee casos en JSON por stdin y responde con lo que calcula el port de
// supabase/functions/_shared (ids.ts, planos.ts) que usa la Edge Function documents-upload.
import { docFamilyIdFor, docIdFor, equipmentIdFor, parseName } from "../../supabase/functions/_shared/ids.ts";
import { planRevision, RevisionError } from "../../supabase/functions/_shared/planos.ts";

const casos = JSON.parse(await new Response(Deno.stdin.readable).text());

const ids = [];
for (const s of casos.ids) {
  const docId = await docIdFor(s);
  ids.push({ doc_id: docId, equipment_id: await equipmentIdFor(s), family_con_tag: await docFamilyIdFor(s, "GA", docId),
    family_sin_tag: await docFamilyIdFor(null, null, docId) });
}
const nombres = casos.nombres.map((n: string) => parseName(n));
const revisiones = [];
for (const c of casos.revisiones) {
  try {
    const p = await planRevision(c.rows, c.of, c.file_name, c.sha256, c.size, c.page_count, c.user, c.now);
    revisiones.push({ nuevo: p.nuevo, cambios: p.cambios, familia: p.familia.map((r) => r.doc_id) });
  } catch (e) {
    if (!(e instanceof RevisionError)) throw e;
    revisiones.push({ error: e.message });
  }
}
console.log(JSON.stringify({ ids, nombres, revisiones }));
