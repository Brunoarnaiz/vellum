// deno test --allow-read supabase/functions/_shared/
// Casos de «subir revisión» y «subir plano» (vienen de hack-tc03: dashboard/tests/test_dashboard.py). La igualdad con
// el Python de fase01_ingesta la comprueba tests/web/test_paridad_planos.py.
import { assert, assertEquals, assertNotEquals, assertRejects } from "jsr:@std/assert@1.0.13";
import { docFamilyIdFor, docIdFor, equipmentIdFor, parseName, uuid5 } from "./ids.ts";
import { chain, type Fila, nextRev, nombreClave, planPlano, planRevision, RevisionError } from "./planos.ts";

const AHORA = "2026-11-29T10:00:00.000Z";

async function fila(path: string, extra: Partial<Fila> = {}): Promise<Fila> {
  const docId = await docIdFor(path);
  const name = path.split("/").pop()!;
  const info = parseName(name);
  return {
    doc_id: docId, storage_path: path, content_sha256: `sha-${name}`, tag: info.tag, doc_type: null, doc_type_hint: info.doc_type_hint,
    rev: info.rev, ingest_status: "PREPROCESSED", is_latest: null, supersedes_doc_id: null,
    doc_family_id: await docFamilyIdFor(info.tag, info.doc_type_hint, docId), revision_of_doc_id: null, lineage_source: "NAME",
    source_area: "DATOS_RETO", file_name: name, equipment_id: info.tag ? await equipmentIdFor(info.tag) : null, uploaded_by: "system",
    ...extra,
  };
}

/** Un equipo del reto: GA rev1 y rev2 (vigente) y su HDM. */
async function reto(): Promise<Fila[]> {
  const rows = [
    await fila("datos_reto/XX-C-0001/GAD_XX-C-0001_rev1.pdf"),
    await fila("datos_reto/XX-C-0001/GAD_XX-C-0001_rev2.pdf"),
    await fila("datos_reto/XX-C-0001/HDM_XX-C-0001.pdf"),
  ];
  const lin = chain(rows);
  return rows.map((r) => ({ ...r, ...lin.get(r.doc_id)! }));
}

Deno.test("uuid5 da lo mismo que uuid.uuid5 de Python", async () => {
  // python -c "import uuid; print(uuid.uuid5(uuid.NAMESPACE_DNS, 'python.org'))"
  assertEquals(await uuid5("6ba7b810-9dad-11d1-80b4-00c04fd430c8", "python.org"), "886313e1-3b8a-5372-9b90-0c9aee199e5d");
});

Deno.test("parse_name: convención, nombres de mecánicos e IFC", () => {
  assertEquals(parseName("GAD_80V01_rev2.pdf"), { tag: "80V01", doc_type_hint: "GA", rev: 2, rev_label: "rev2", naming_pattern: "STANDARD" });
  assertEquals(parseName("hdm_bf-c-0001.pdf").doc_type_hint, "DATASHEET");
  assertEquals(parseName("COMPRESOR-GA2-Rev0.pdf"), { tag: "COMPRESOR-GA2", doc_type_hint: "GA", rev: 0, rev_label: "Rev0", naming_pattern: "LEGACY" });
  assertEquals(parseName("80V01.ifc").doc_type_hint, "REFERENCE_MODEL");
  assertEquals(parseName("notas.txt").naming_pattern, "UNKNOWN");
});

Deno.test("subir revisión: siguiente número, sustituye a la vigente y cambia el linaje", async () => {
  const rows = await reto();
  const rev2 = rows[1];
  const p = await planRevision(rows, rev2.doc_id, "GAD_XX-C-0001_rev3.pdf", "a".repeat(64), 10, 4, "ana@x.es", AHORA);
  assertEquals(p.nuevo.rev, 3);
  assertEquals(p.nuevo.is_latest, true);
  assertEquals(p.nuevo.supersedes_doc_id, rev2.doc_id);
  assertEquals(p.nuevo.revision_of_doc_id, rows[0].doc_id);
  assertEquals(p.nuevo.doc_family_id, rev2.doc_family_id);
  assertEquals(p.nuevo.lineage_source, "DASHBOARD");
  assert((p.nuevo.storage_path as string).startsWith(`uploads/planos/${rev2.doc_family_id}/rev3/`));
  assertEquals(p.cambios.map((c) => [c.doc_id, c.is_latest]), [[rev2.doc_id, false]]);
  assertEquals(p.familia.length, 3);
});

Deno.test("subir revisión: duplicado por contenido y formato distinto del original", async () => {
  const rows = await reto();
  const e = await assertRejects(() => planRevision(rows, rows[1].doc_id, "otro.pdf", "sha-GAD_XX-C-0001_rev1.pdf", 1, null, "ana"), RevisionError);
  assert(e.message.includes("ya está registrado") && e.duplicado?.doc_id === rows[0].doc_id);
  await assertRejects(() => planRevision(rows, rows[1].doc_id, "modelo.ifc", "b".repeat(64), 1, null, "ana"), RevisionError, "formato");
});

Deno.test("subir plano: plano propio, equipo conocido y aviso de un GA vigente del mismo equipo", async () => {
  const rows = await reto();
  const hdm = await planPlano(rows, "xx-c-0001", "DATASHEET", "HDM_XX-C-0001_bis.pdf", "c".repeat(64), 5, 1, null, "ana", AHORA);
  assertEquals(hdm.nuevo.tag, "XX-C-0001");
  assertEquals(hdm.nuevo.equipment_id, rows[0].equipment_id);
  assertEquals(hdm.nuevo.doc_family_id, await docFamilyIdFor(null, null, hdm.nuevo.doc_id));
  assertEquals(hdm.nuevo.is_latest, true);
  assert((hdm.nuevo.storage_path as string).startsWith("uploads/planos/nuevos/XX-C-0001/"));
  assertEquals(hdm.parecidos.map((r) => r.file_name), ["HDM_XX-C-0001.pdf"]);

  const ga = await planPlano(rows, "XX-C-0001", "GA", "GAD_XX-C-0001_rev3.pdf", "d".repeat(64), 5, 1, 3, "ana", AHORA);
  assertEquals(ga.parecidos.map((r) => r.file_name), ["GAD_XX-C-0001_rev2.pdf"]);
  assertEquals(ga.nuevo.rev_label, "rev3");
});

Deno.test("subir plano: TAG, tipo, formato y revisión se validan", async () => {
  const sha = "e".repeat(64);
  await assertRejects(() => planPlano([], "mal tag", "GA", "a.pdf", sha, 1, null, null, "ana"), RevisionError, "TAG");
  await assertRejects(() => planPlano([], "V-1", "PLANO", "a.pdf", sha, 1, null, null, "ana"), RevisionError, "Tipo");
  await assertRejects(() => planPlano([], "V-1", "GA", "V-1.ifc", sha, 1, null, null, "ana"), RevisionError, "modelo 3D de referencia");
  await assertRejects(() => planPlano([], "V-1", "REFERENCE_MODEL", "a.pdf", sha, 1, null, null, "ana"), RevisionError, "modelo 3D de referencia");
  await assertRejects(() => planPlano([], "V-1", "GA", "a.docx", sha, 1, null, null, "ana"), RevisionError, "Solo se aceptan");
  await assertRejects(() => planPlano([], "V-1", "GA", "a.pdf", sha, 1, null, 100, "ana"), RevisionError, "entre 0 y 99");
});

Deno.test("mismo nombre y otro contenido: claves distintas; mismo contenido: mismo doc_id", async () => {
  const plan = async (sha: string) => (await planPlano([], "V-101", "GA", "plano.pdf", sha, 20, 1, 1, "ana", AHORA)).nuevo;
  const a = await plan("a".repeat(64)), b = await plan("b".repeat(64));
  assertNotEquals(a.storage_path, b.storage_path);
  assertNotEquals(a.doc_id, b.doc_id);
  assertEquals((await plan("a".repeat(64))).doc_id, a.doc_id);
});

Deno.test("la siguiente revisión ignora duplicados; un original sin número cuenta como 0", async () => {
  const sinNumero = await fila("datos_reto/X/VESOR_X.pdf");
  assertEquals(nextRev([sinNumero]), 1);
  assertEquals(nextRev([{ ...sinNumero, rev: 7, ingest_status: "DUPLICATE" }]), 1);
});

Deno.test("nombres que Storage no admite: clave saneada, file_name original", async () => {
  assertEquals(nombreClave("GAD_80V01_rev1.pdf"), "GAD_80V01_rev1.pdf");
  assertEquals(nombreClave("Plano año revisión.pdf"), "Plano ano revision.pdf");
  assertEquals(nombreClave("a#b%c.pdf"), "a_b_c.pdf");
  const p = await planPlano([], "V-1", "GA", "Disposición general.pdf", "f".repeat(64), 1, 1, null, "ana", AHORA);
  assertEquals(p.nuevo.file_name, "Disposición general.pdf");
  assert((p.nuevo.storage_path as string).endsWith("/Disposicion general.pdf"));
});
