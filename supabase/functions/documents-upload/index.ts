// documents-upload: los botones «subir revisión» y «subir plano» de la web (apps/web).
//
// POST {accion, tipo, ...} con el JWT del usuario en Authorization:
//   accion  plan       qué pasará, sin escribir nada
//           subir      planifica otra vez con datos frescos y devuelve un token de subida firmada a esa clave
//           confirmar  comprueba que el fichero subido tiene el SHA-256 y el tamaño planificados y lo registra
//                      (public.registrar_subida: documento, equipo y acceso del plano, linaje; en una transacción)
//   tipo    revision   {doc_id}: el fichero entra como la siguiente revisión del plano de ese documento. Hace falta
//                      poder escribir en el plano (ADMIN, su dueño o un miembro con WRITE: sec.puede_escribir_plan)
//           plano      {tag, doc_type, rev}: un documento nuevo que abre su propio plano, PRIVATE de quien lo sube
//   siempre            {file_name, sha256, size, page_count}
//
// Viene de hack-tc03: dashboard/server.py (revision_plan, revision_alta, plano_plan, plano_alta) y dashboard/altas.py.
// La lógica de planos está en _shared/planos.ts (port de fase01_ingesta/revisiones.py). Abrir un plano nuevo de un
// equipo que ya existe pide poder escribir en uno de sus planos (_shared/acceso.ts). El documento
// queda UPLOADED y su fila despierta al worker (cola ops.jobs).

import { CORS, HttpError, json } from "../_shared/cors.ts";
import { type Fila, type Linaje, planPlano, planRevision, RevisionError } from "../_shared/planos.ts";
import { puedeAbrirPlano } from "../_shared/acceso.ts";
import { admin, delUsuario, todas, type Usuario, usuario } from "../_shared/supabase.ts";

const BUCKET = "documents";
// El límite de subida de Storage por defecto (config.toml: file_size_limit). «confirmar» baja el fichero entero para
// su SHA-256 y una Edge Function tiene ~256 MB: subirlo exige cambiar los dos.
const MAX_BYTES = 50 * 1024 * 1024;
const DOC_COLS = "doc_id,storage_path,content_sha256,tag,doc_type,doc_type_hint,rev,uploaded_at,ingest_status,is_latest," +
  "supersedes_doc_id,doc_family_id,revision_of_doc_id,lineage_source,source_area,file_name,equipment_id,uploaded_by";

interface Entrada {
  accion: "plan" | "subir" | "confirmar";
  tipo: "revision" | "plano";
  doc_id?: string;
  tag?: string;
  doc_type?: string;
  rev?: number | null;
  file_name: string;
  sha256: string;
  size: number;
  page_count?: number | null;
}

function validar(b: Record<string, unknown>): Entrada {
  const mal = (m: string) => { throw new HttpError(400, m); };
  if (!["plan", "subir", "confirmar"].includes(b.accion as string)) mal("accion: plan, subir o confirmar");
  if (!["revision", "plano"].includes(b.tipo as string)) mal("tipo: revision o plano");
  if (typeof b.file_name !== "string" || !b.file_name.trim() || b.file_name.length > 255 || b.file_name.includes("/")) mal("file_name no válido");
  if (typeof b.sha256 !== "string" || !/^[0-9a-f]{64}$/.test(b.sha256)) mal("sha256: 64 caracteres hexadecimales en minúscula");
  if (!Number.isInteger(b.size) || (b.size as number) <= 0) mal("size: bytes del fichero");
  if ((b.size as number) > MAX_BYTES) mal(`El fichero pasa de ${MAX_BYTES / 1024 / 1024} MB`);
  if (b.page_count != null && !(Number.isInteger(b.page_count) && (b.page_count as number) > 0 && (b.page_count as number) < 100000)) mal("page_count no válido");
  if (b.tipo === "revision" && (typeof b.doc_id !== "string" || !b.doc_id)) mal("doc_id: documento del plano al que se añade la revisión");
  if (b.tipo === "plano") {
    if (typeof b.tag !== "string") mal("tag: TAG del equipo");
    if (typeof b.doc_type !== "string") mal("doc_type: tipo de documento");
    if (b.rev != null && !Number.isInteger(b.rev)) mal("rev: número de revisión o null");
  }
  return b as unknown as Entrada;
}

type Sb = ReturnType<typeof admin>;

const leerDocumentos = (sb: Sb) =>
  todas<Fila>((desde, hasta) => sb.from("documents").select(DOC_COLS).order("doc_id").range(desde, hasta));

/** Lo que ve el usuario (RLS): documentos y equipos. Así un mensaje nunca habla de un plano ajeno. */
async function visibles(u: Usuario) {
  const sb = delUsuario(u.jwt);
  const [docs, eqs] = await Promise.all([
    todas<{ doc_id: string; tag: string | null }>((d, h) => sb.from("documents").select("doc_id,tag").order("doc_id").range(d, h)),
    todas<{ tag: string | null }>((d, h) => sb.from("equipment").select("equipment_id,tag").order("equipment_id").range(d, h)),
  ]);
  return { docs: new Set(docs.map((d) => d.doc_id)), tags: new Set([...docs, ...eqs].map((x) => (x.tag ?? "").toUpperCase()).filter(Boolean)) };
}

/** Lo mismo que sec.puede_escribir_plan (y fase01_ingesta/acceso.can_write): ADMIN, el dueño o un miembro con WRITE. */
async function puedeEscribir(sb: Sb, familia: string, userId: string): Promise<boolean> {
  const [perfil, acl, miembro] = await Promise.all([
    sb.from("app_users").select("role,active").eq("user_id", userId).maybeSingle(),
    sb.from("plan_acl").select("doc_family_id").eq("doc_family_id", familia).eq("owner_id", userId).maybeSingle(),
    sb.from("plan_members").select("user_id").eq("doc_family_id", familia).eq("user_id", userId).eq("access", "WRITE").maybeSingle(),
  ]);
  return (perfil.data?.role === "ADMIN" && perfil.data?.active !== false) || !!acl.data || !!miembro.data;
}

/** Si el equipo ya existe, abrirle un plano nuevo pide poder escribir en uno de sus planos (ver _shared/acceso.ts). */
async function puedeAbrirPlanoDe(sb: Sb, equipmentId: string, userId: string): Promise<boolean> {
  const [equipo, perfil, planes, compartidos] = await Promise.all([
    sb.from("equipment").select("equipment_id").eq("equipment_id", equipmentId).maybeSingle(),
    sb.from("app_users").select("role,active").eq("user_id", userId).maybeSingle(),
    sb.from("plan_acl").select("doc_family_id,owner_id").eq("equipment_id", equipmentId),
    sb.from("plan_members").select("doc_family_id").eq("user_id", userId).eq("access", "WRITE"),
  ]);
  for (const r of [equipo, perfil, planes, compartidos]) if (r.error) throw new Error(`No se pudo comprobar el acceso: ${r.error.message}`);
  return puedeAbrirPlano({
    existe: !!equipo.data,
    esAdmin: perfil.data?.role === "ADMIN" && perfil.data?.active !== false,
    planes: (planes.data ?? []) as { doc_family_id: string; owner_id: string | null }[],
    conEscritura: new Set((compartidos.data ?? []).map((m: { doc_family_id: string }) => m.doc_family_id)),
  }, userId);
}

async function sha256De(datos: ArrayBuffer): Promise<string> {
  const h = await crypto.subtle.digest("SHA-256", datos);
  return [...new Uint8Array(h)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Planifica con las filas de ahora. Un duplicado se cuenta con su nombre solo si el usuario lo ve. */
async function planificar(e: Entrada, u: Usuario, sb: Sb, filas: Fila[], vis: { docs: Set<string> }) {
  try {
    if (e.tipo === "revision") {
      if (!vis.docs.has(e.doc_id!)) throw new HttpError(404, "Plano desconocido");
      const p = await planRevision(filas, e.doc_id!, e.file_name, e.sha256, e.size, e.page_count ?? null, u.email);
      if (!(await puedeEscribir(sb, p.nuevo.doc_family_id, u.id)))
        throw new HttpError(403, "No puedes añadir revisiones a este plano: hace falta ser su dueño, ADMIN o tenerlo compartido con permiso de escritura");
      return { tipo: "revision" as const, ...p };
    }
    const p = await planPlano(filas, e.tag!, e.doc_type!, e.file_name, e.sha256, e.size, e.page_count ?? null, e.rev ?? null, u.email);
    const equipo = p.nuevo.equipment_id as string | null;
    if (equipo && !(await puedeAbrirPlanoDe(sb, equipo, u.id)))
      throw new HttpError(403, `Ya hay un equipo ${p.nuevo.tag} que no tienes compartido con permiso de escritura: pide acceso a su dueño o a un ADMIN, o súbelo como revisión de uno de sus planos`);
    return { tipo: "plano" as const, ...p, cambios: [] as Linaje[], familia: [] as Fila[] };
  } catch (err) {
    if (err instanceof RevisionError && err.duplicado) {
      const d = err.duplicado;
      // reintento de un «confirmar» que ya entró: misma persona, mismo fichero → se devuelve lo registrado
      if (e.accion === "confirmar" && d.uploaded_by === u.email && d.source_area === "UPLOAD" && d.file_name === e.file_name)
        return { tipo: "ya" as const, documento: d };
      throw new HttpError(409, vis.docs.has(d.doc_id) ? err.message : "Ese fichero ya está registrado en el sistema, en un plano que no tienes compartido");
    }
    if (err instanceof RevisionError) throw new HttpError(409, err.message);
    throw err;
  }
}

async function atender(req: Request): Promise<Response> {
  const sb = admin();
  const u = await usuario(req, sb);
  let cuerpo: Record<string, unknown>;
  try {
    cuerpo = await req.json();
  } catch {
    throw new HttpError(400, "El cuerpo tiene que ser JSON");
  }
  const e = validar(cuerpo);
  const [filas, vis] = await Promise.all([leerDocumentos(sb), visibles(u)]);
  const p = await planificar(e, u, sb, filas, vis);

  if (p.tipo === "ya") return json({ documento: p.documento });

  if (e.accion === "plan") {
    if (p.tipo === "revision") {
      const actual = p.familia.find((r) => r.doc_id !== p.nuevo.doc_id && String(r.is_latest).toLowerCase() === "true");
      const { data: acl } = await sb.from("plan_acl").select("visibility").eq("doc_family_id", p.nuevo.doc_family_id).maybeSingle();
      return json({
        rev: p.nuevo.rev, rev_label: p.nuevo.rev_label, storage_path: p.nuevo.storage_path,
        supersedes: actual ? { doc_id: actual.doc_id, file_name: actual.file_name, rev: actual.rev } : null,
        family_size: p.familia.length, visibilidad: acl?.visibility ?? null,
      });
    }
    return json({
      tag: p.nuevo.tag, doc_type: p.nuevo.doc_type_hint, rev: p.nuevo.rev, storage_path: p.nuevo.storage_path,
      equipo_nuevo: !vis.tags.has(String(p.nuevo.tag)),
      parecidos: p.parecidos.filter((r) => vis.docs.has(r.doc_id))
        .map((r) => ({ doc_id: r.doc_id, file_name: r.file_name, rev: r.rev, doc_family_id: r.doc_family_id })),
    });
  }

  const ruta = p.nuevo.storage_path as string;
  if (e.accion === "subir") {
    const { data, error } = await sb.storage.from(BUCKET).createSignedUploadUrl(ruta, { upsert: true });
    if (error || !data) throw new Error(`No se pudo firmar la subida: ${error?.message}`);
    return json({ bucket: BUCKET, path: data.path, token: data.token });
  }

  // confirmar: el fichero tiene que estar en la clave planificada y ser el que se planificó
  const { data: blob, error: errBajar } = await sb.storage.from(BUCKET).download(ruta);
  if (errBajar || !blob) {
    throw new HttpError(409, "El fichero no está donde se esperaba: puede que otra revisión entrase en el plano mientras subías. Vuelve a intentarlo");
  }
  const datos = await blob.arrayBuffer();
  if (datos.byteLength !== e.size || (await sha256De(datos)) !== e.sha256) {
    await sb.storage.from(BUCKET).remove([ruta]);
    throw new HttpError(409, "El fichero subido no coincide con el planificado (tamaño o SHA-256): vuelve a subirlo");
  }
  const { data: doc, error } = await sb.rpc("registrar_subida", {
    p_documento: p.nuevo,
    p_cambios: p.cambios,
    p_familia: p.familia.filter((r) => r.doc_id !== p.nuevo.doc_id).map((r) => r.doc_id),
    p_owner: u.id,
    p_set_by: `${e.tipo === "plano" ? "subir plano" : "subir revisión"} · ${u.email}`,
  });
  if (error) {
    if (/DUPLICADO/.test(error.message)) throw new HttpError(409, "Ese fichero acaba de registrarse desde otra subida");
    if (/PLANO_CAMBIADO/.test(error.message)) throw new HttpError(409, "El plano ha cambiado mientras subías (ha entrado otra revisión): vuelve a intentarlo");
    throw new Error(`No se pudo registrar: ${error.message}`);
  }
  return json({ documento: doc });
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") return new Response("ok", { headers: CORS });
  if (req.method !== "POST") return json({ detail: "Solo POST" }, 405);
  try {
    return await atender(req);
  } catch (err) {
    if (err instanceof HttpError) return json({ detail: err.message }, err.status);
    console.error("documents-upload", err);
    return json({ detail: `Error inesperado: ${(err as Error).message ?? err}` }, 500);
  }
});
