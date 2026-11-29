-- =====================================================================================
-- Vellum · crm y correo: empresas del CRM, buzones conectados y correos con planos
-- =====================================================================================
-- Lo que entra antes del registro, al principio del pipeline:
--   clients          empresas del CRM: el cliente del proyecto o el proveedor que dibuja el plano (o las dos cosas)
--   client_contacts  personas de esas empresas: su correo reconoce al remitente
--   mailboxes        buzones conectados (Microsoft 365 o Gmail), uno por usuario y dirección
--   inbound_emails   cada correo que el agente de correo examina, con sus adjuntos y lo que decidió
-- y en documents, de qué empresas es cada plano (client_id, supplier_id) y de qué correo salió.
--
-- Vellum trae la infraestructura; cada empresa que lo instala conecta su CRM (webhook genérico o alta manual) y su
-- propia aplicación OAuth de Microsoft o Google. El token de cada buzón va cifrado en Supabase Vault: la tabla solo
-- guarda el id del secreto, y solo service_role lo lee, con las funciones de abajo.
--
-- Del correo no se guarda el cuerpo: remitente, asunto, fecha y adjuntos bastan para decidir y auditar.
--
-- Acceso: escriben el worker y las Edge Functions con la clave secreta. Con sesión, la web lee el catálogo de
-- empresas, sus propios buzones y sus propios correos; los contactos (datos personales) solo los ve un ADMIN.
-- =====================================================================================

-- ---------------------------------------------------------------- clients
create table if not exists public.clients (
  client_id        text not null default gen_random_uuid()::text,
  name             text not null,
  legal_name       text,
  role             text not null default 'CLIENT',
  tax_id           text,
  country          text,
  email_domains    text[] not null default '{}',
  crm_system       text not null default 'MANUAL',
  crm_external_id  text,
  crm_raw          jsonb,
  active           boolean not null default true,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  synced_at        timestamptz,
  constraint pk_clients primary key (client_id),
  constraint ck_clients_role check (role in ('CLIENT', 'SUPPLIER', 'BOTH')),
  constraint ck_clients_crm_system check (crm_system in ('MANUAL', 'CSV', 'WEBHOOK', 'HUBSPOT', 'SALESFORCE', 'DYNAMICS')),
  constraint ck_clients_country check (country is null or country ~ '^[A-Z]{2}$'),
  constraint ck_clients_email_domains check (email_domains::text = lower(email_domains::text))
);
create unique index if not exists ux_clients_crm on public.clients (crm_system, crm_external_id)
  where crm_external_id is not null;
create index if not exists ix_clients_email_domains on public.clients using gin (email_domains);

comment on table public.clients is 'Ref · 1 fila = una empresa del CRM: el cliente del proyecto, el proveedor que dibuja los planos o las dos cosas. Da nombre de empresa a cada plano (documents.client_id y supplier_id).';
comment on column public.clients.client_id is 'Identificador de la empresa en Vellum';
comment on column public.clients.name is 'Nombre comercial, el que se ve en el dashboard';
comment on column public.clients.legal_name is 'Razón social, si el CRM la da';
comment on column public.clients.role is 'CLIENT (cliente del proyecto) · SUPPLIER (proveedor o fabricante que dibuja el plano) · BOTH';
comment on column public.clients.tax_id is 'Identificador fiscal (CIF, VAT…), si el CRM lo da';
comment on column public.clients.country is 'País, código ISO 3166-1 de dos letras (ES, DE…)';
comment on column public.clients.email_domains is 'Dominios de correo de la empresa, en minúsculas (acme.com): reconocen al remitente cuando no es un contacto conocido';
comment on column public.clients.crm_system is 'De dónde viene la fila: MANUAL · CSV · WEBHOOK · HUBSPOT · SALESFORCE · DYNAMICS';
comment on column public.clients.crm_external_id is 'Identificador de la empresa en su CRM. Con crm_system es único: la sincronización actualiza en vez de duplicar';
comment on column public.clients.crm_raw is 'Último registro tal como lo mandó el CRM, para auditar el mapeo de campos';
comment on column public.clients.active is 'false si el CRM la dio de baja: deja de reconocer remitentes, pero los planos la conservan';
comment on column public.clients.created_at is 'Cuándo se dio de alta en Vellum';
comment on column public.clients.updated_at is 'Última vez que cambió';
comment on column public.clients.synced_at is 'Última vez que llegó del CRM';

-- ---------------------------------------------------------------- client_contacts
create table if not exists public.client_contacts (
  contact_id       text not null default gen_random_uuid()::text,
  client_id        text not null,
  email            text not null,
  name             text,
  job_title        text,
  crm_external_id  text,
  active           boolean not null default true,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  constraint pk_client_contacts primary key (contact_id),
  constraint fk_client_contacts_client_id foreign key (client_id) references public.clients (client_id) on delete cascade,
  constraint uq_client_contacts_email unique (client_id, email),
  constraint ck_client_contacts_email check (email = lower(email) and email like '%_@_%')
);
create index if not exists ix_client_contacts_email on public.client_contacts (email);

comment on table public.client_contacts is 'Ref · 1 fila = una persona de una empresa del CRM. Su correo reconoce al remitente antes que el dominio. Son datos personales: solo los ve un ADMIN.';
comment on column public.client_contacts.contact_id is 'Identificador del contacto en Vellum';
comment on column public.client_contacts.client_id is 'Empresa → clients';
comment on column public.client_contacts.email is 'Correo, en minúsculas';
comment on column public.client_contacts.name is 'Nombre, si el CRM lo da';
comment on column public.client_contacts.job_title is 'Cargo, si el CRM lo da';
comment on column public.client_contacts.crm_external_id is 'Identificador del contacto en el CRM de su empresa (clients.crm_system)';
comment on column public.client_contacts.active is 'false si el CRM lo dio de baja: deja de reconocer remitentes';
comment on column public.client_contacts.created_at is 'Cuándo se dio de alta en Vellum';
comment on column public.client_contacts.updated_at is 'Última vez que cambió';

-- ---------------------------------------------------------------- mailboxes
create table if not exists public.mailboxes (
  mailbox_id              text not null default gen_random_uuid()::text,
  owner_id                uuid not null,
  provider                text not null,
  address                 text not null,
  display_name            text,
  status                  text not null default 'PENDING',
  import_mode             text not null default 'MIXED',
  folders                 text[] not null default '{}',
  search_query            text,
  vault_secret_id         uuid,
  sync_cursor             text,
  subscription_id         text,
  subscription_expires_at timestamptz,
  last_synced_at          timestamptz,
  last_error              text,
  error_count             integer not null default 0,
  created_at              timestamptz not null default now(),
  updated_at              timestamptz not null default now(),
  constraint pk_mailboxes primary key (mailbox_id),
  constraint fk_mailboxes_owner_id foreign key (owner_id) references auth.users (id) on delete cascade,
  constraint uq_mailboxes_address unique (owner_id, provider, address),
  constraint ck_mailboxes_provider check (provider in ('MICROSOFT_GRAPH', 'GMAIL')),
  constraint ck_mailboxes_status check (status in ('PENDING', 'ACTIVE', 'PAUSED', 'ERROR', 'REVOKED')),
  constraint ck_mailboxes_import_mode check (import_mode in ('MIXED', 'AUTO', 'PROPOSE')),
  constraint ck_mailboxes_address check (address = lower(address))
);
create index if not exists ix_mailboxes_owner_id on public.mailboxes (owner_id);

comment on table public.mailboxes is 'Bronze · 1 fila = un buzón de correo conectado por su dueño (Microsoft 365 o Gmail, OAuth de solo lectura). El agente de correo busca en él planos de clientes. El token va en Supabase Vault, no aquí.';
comment on column public.mailboxes.mailbox_id is 'Identificador del buzón en Vellum (también su carpeta en Storage: documents/email/<mailbox_id>/…)';
comment on column public.mailboxes.owner_id is 'Dueño → auth.users: quien lo conectó. Los planos que entran por él son PRIVATE suyos';
comment on column public.mailboxes.provider is 'MICROSOFT_GRAPH (Outlook, Microsoft 365) · GMAIL';
comment on column public.mailboxes.address is 'Dirección del buzón, en minúsculas';
comment on column public.mailboxes.display_name is 'Nombre que da el proveedor';
comment on column public.mailboxes.status is 'PENDING (falta terminar el OAuth) · ACTIVE · PAUSED (lo paró su dueño) · ERROR (falla al leer; ver last_error) · REVOKED (el permiso se retiró)';
comment on column public.mailboxes.import_mode is 'MIXED (entra directo si el remitente es de una empresa conocida y el adjunto parece un plano; si no, propuesta) · AUTO (todo lo que parece plano entra) · PROPOSE (nada entra sin aceptarlo)';
comment on column public.mailboxes.folders is 'Carpetas (Microsoft) o etiquetas (Gmail) que vigila. Vacío: la bandeja de entrada';
comment on column public.mailboxes.search_query is 'Filtro extra en la sintaxis del proveedor (por ejemplo, from:@acme.com en Gmail). Vacío: solo correos con adjuntos';
comment on column public.mailboxes.vault_secret_id is 'Id del secreto en vault.secrets con el token de refresco. Lo escriben y leen solo las funciones mailbox_*_token con service_role';
comment on column public.mailboxes.sync_cursor is 'Hasta dónde se leyó: deltaLink de Microsoft Graph o historyId de Gmail. Vacío: primera lectura';
comment on column public.mailboxes.subscription_id is 'Suscripción a avisos del proveedor (Graph subscription o Gmail watch), si la hay';
comment on column public.mailboxes.subscription_expires_at is 'Cuándo caduca la suscripción: hay que renovarla antes';
comment on column public.mailboxes.last_synced_at is 'Última lectura que terminó bien';
comment on column public.mailboxes.last_error is 'Último error al leer, legible';
comment on column public.mailboxes.error_count is 'Errores seguidos desde la última lectura buena';
comment on column public.mailboxes.created_at is 'Cuándo se conectó';
comment on column public.mailboxes.updated_at is 'Última vez que cambió';

-- ---------------------------------------------------------------- inbound_emails
create table if not exists public.inbound_emails (
  email_id             text not null default gen_random_uuid()::text,
  mailbox_id           text not null,
  provider_message_id  text not null,
  internet_message_id  text,
  thread_id            text,
  from_address         text,
  from_name            text,
  to_addresses         text[],
  subject              text,
  received_at          timestamptz,
  client_id            text,
  match_method         text,
  attachments          jsonb not null default '[]',
  decision             text not null,
  decision_reason      text,
  score                double precision,
  model                text,
  decided_by           text,
  decided_at           timestamptz,
  agent_version        text,
  created_at           timestamptz not null default now(),
  constraint pk_inbound_emails primary key (email_id),
  constraint fk_inbound_emails_mailbox_id foreign key (mailbox_id) references public.mailboxes (mailbox_id) on delete cascade,
  constraint fk_inbound_emails_client_id foreign key (client_id) references public.clients (client_id),
  constraint uq_inbound_emails_message unique (mailbox_id, provider_message_id),
  constraint ck_inbound_emails_decision check (decision in ('IMPORTED', 'PROPOSED', 'IGNORED', 'DUPLICATE', 'REJECTED', 'ERROR')),
  constraint ck_inbound_emails_match_method check (match_method is null or match_method in ('CONTACT', 'DOMAIN')),
  constraint ck_inbound_emails_attachments check (jsonb_typeof(attachments) = 'array')
);
create index if not exists ix_inbound_emails_mailbox_id on public.inbound_emails (mailbox_id, received_at desc);
create index if not exists ix_inbound_emails_client_id on public.inbound_emails (client_id);
create index if not exists ix_inbound_emails_internet_message_id on public.inbound_emails (internet_message_id);
create index if not exists ix_inbound_emails_propuestas on public.inbound_emails (mailbox_id) where decision = 'PROPOSED';

comment on table public.inbound_emails is 'Bronze · 1 fila = un correo con adjuntos que examinó el agente de correo, con lo que decidió de cada adjunto. No guarda el cuerpo del correo. Lo importado sigue como un documento más (documents.inbound_email_id).';
comment on column public.inbound_emails.email_id is 'Identificador del correo en Vellum (también su carpeta en Storage: documents/email/<mailbox_id>/<email_id>/…)';
comment on column public.inbound_emails.mailbox_id is 'Buzón donde se encontró → mailboxes';
comment on column public.inbound_emails.provider_message_id is 'Id del mensaje en el proveedor. Con el buzón es único: leerlo dos veces no lo duplica';
comment on column public.inbound_emails.internet_message_id is 'Message-ID del correo (RFC 5322): el mismo correo en dos buzones lo comparte';
comment on column public.inbound_emails.thread_id is 'Hilo o conversación en el proveedor';
comment on column public.inbound_emails.from_address is 'Remitente, en minúsculas';
comment on column public.inbound_emails.from_name is 'Nombre del remitente';
comment on column public.inbound_emails.to_addresses is 'Destinatarios (para y copia), en minúsculas';
comment on column public.inbound_emails.subject is 'Asunto';
comment on column public.inbound_emails.received_at is 'Cuándo llegó al buzón';
comment on column public.inbound_emails.client_id is 'Empresa del remitente → clients, si se reconoció';
comment on column public.inbound_emails.match_method is 'Cómo se reconoció: CONTACT (su correo es un contacto) · DOMAIN (por el dominio). Vacío: remitente desconocido';
comment on column public.inbound_emails.attachments is 'Un elemento por adjunto: name, content_type, size_bytes, sha256, storage_path (si se guardó), decision (IMPORTED · PROPOSED · IGNORED · DUPLICATE · REJECTED), reason y doc_id (si ya es un documento)';
comment on column public.inbound_emails.decision is 'Resumen del correo: IMPORTED (algún adjunto entró) · PROPOSED (espera que su dueño lo acepte) · IGNORED (ningún adjunto parece un plano) · DUPLICATE (ya estaba) · REJECTED (su dueño lo descartó) · ERROR';
comment on column public.inbound_emails.decision_reason is 'Por qué, legible (por ejemplo: remitente de ACME por dominio, adjunto con nombre de plano)';
comment on column public.inbound_emails.score is 'Confianza de 0 a 1 en que trae planos';
comment on column public.inbound_emails.model is 'Modelo de IA que opinó, si hubo duda. Vacío: decidieron las reglas';
comment on column public.inbound_emails.decided_by is 'Quién decidió: AGENT, LLM o el correo del usuario que aceptó o descartó la propuesta';
comment on column public.inbound_emails.decided_at is 'Cuándo se decidió';
comment on column public.inbound_emails.agent_version is 'Versión del agente de correo';
comment on column public.inbound_emails.created_at is 'Cuándo lo examinó el agente';

-- ---------------------------------------------------------------- documents: empresas y correo de origen
alter table public.documents add column if not exists client_id text;
alter table public.documents add column if not exists supplier_id text;
alter table public.documents add column if not exists party_source text;
alter table public.documents add column if not exists inbound_email_id text;

alter table public.documents drop constraint if exists fk_documents_client_id;
alter table public.documents add constraint fk_documents_client_id
  foreign key (client_id) references public.clients (client_id);
alter table public.documents drop constraint if exists fk_documents_supplier_id;
alter table public.documents add constraint fk_documents_supplier_id
  foreign key (supplier_id) references public.clients (client_id);
alter table public.documents drop constraint if exists fk_documents_inbound_email_id;
alter table public.documents add constraint fk_documents_inbound_email_id
  foreign key (inbound_email_id) references public.inbound_emails (email_id) on delete set null;
create index if not exists ix_documents_client_id on public.documents (client_id);
create index if not exists ix_documents_supplier_id on public.documents (supplier_id);
create index if not exists ix_documents_inbound_email_id on public.documents (inbound_email_id);

comment on column public.documents.client_id is 'Cliente del proyecto → clients. Lo decide la clasificación (etiqueta CLIENT); una persona siempre gana';
comment on column public.documents.supplier_id is 'Proveedor o fabricante que dibujó el plano → clients (etiqueta SUPPLIER)';
comment on column public.documents.party_source is 'De dónde salieron cliente y proveedor: EMAIL_SENDER (remitente del correo) · TITLE_BLOCK (cajetín del plano) · HUMAN';
comment on column public.documents.inbound_email_id is 'Correo del que salió el fichero → inbound_emails. Vacío si se subió a mano';
comment on column public.documents.source_area is 'Área de origen: DATOS_RETO (carga del reto) · UPLOAD (subido desde la web o la CLI) · EMAIL (traído por el agente de correo)';
comment on column public.classifications.label is 'Documento: DOC_TYPE · LAYOUT_FAMILY · LANGUAGES · NUMBER_FORMAT · DRAWN_AXIS · TAG · CLIENT · SUPPLIER (value = clients.client_id). Equipo: FAMILY · EQUIPMENT_CLASS · SUPPORT_TYPE · UNIT_SYSTEM · DESIGN_CODE · FLANGE_STANDARD';
comment on column public.classifications.source is 'FILENAME · TAG · FOLDER · TEXT_RULES · LLM · HUMAN · EXTRACTION_FEEDBACK · EMAIL_SENDER (empresa del remitente del correo)';

-- =====================================================================================
-- Token de cada buzón en Supabase Vault (solo service_role)
-- =====================================================================================

create or replace function public.mailbox_store_token(p_mailbox_id text, p_token text)
returns uuid
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_id uuid;
begin
  select vault_secret_id into v_id from public.mailboxes where mailbox_id = p_mailbox_id for update;
  if not found then
    raise exception 'no existe el buzón %', p_mailbox_id using errcode = 'P0002';
  end if;
  if v_id is null then
    v_id := vault.create_secret(p_token, 'mailbox:' || p_mailbox_id, 'Token de refresco OAuth del buzón ' || p_mailbox_id);
    update public.mailboxes set vault_secret_id = v_id, updated_at = now() where mailbox_id = p_mailbox_id;
  else
    perform vault.update_secret(v_id, p_token);
  end if;
  return v_id;
end
$$;
comment on function public.mailbox_store_token(text, text) is 'Guarda (o cambia) el token de refresco de un buzón en Supabase Vault y apunta su id en mailboxes. Solo service_role';

create or replace function public.mailbox_read_token(p_mailbox_id text)
returns text
language plpgsql
stable
security definer
set search_path = ''
as $$
-- plpgsql y no sql: así la migración también se aplica en un Postgres sin Vault (los tests de Python)
begin
  return (select s.decrypted_secret
          from public.mailboxes m join vault.decrypted_secrets s on s.id = m.vault_secret_id
          where m.mailbox_id = p_mailbox_id);
end
$$;
comment on function public.mailbox_read_token(text) is 'Token de refresco de un buzón, descifrado. Solo service_role (el agente de correo)';

create or replace function public.mailbox_forget_token(p_mailbox_id text)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_id uuid;
begin
  select vault_secret_id into v_id from public.mailboxes where mailbox_id = p_mailbox_id for update;
  if not found then
    raise exception 'no existe el buzón %', p_mailbox_id using errcode = 'P0002';
  end if;
  update public.mailboxes set vault_secret_id = null, status = 'REVOKED', updated_at = now()
  where mailbox_id = p_mailbox_id;
  if v_id is not null then
    delete from vault.secrets where id = v_id;
  end if;
end
$$;
comment on function public.mailbox_forget_token(text) is 'Borra el token de un buzón de Vault y lo deja REVOKED (desconectar). Solo service_role';

revoke all on function public.mailbox_store_token(text, text) from public, anon, authenticated;
revoke all on function public.mailbox_read_token(text) from public, anon, authenticated;
revoke all on function public.mailbox_forget_token(text) from public, anon, authenticated;
grant execute on function public.mailbox_store_token(text, text) to service_role;
grant execute on function public.mailbox_read_token(text) to service_role;
grant execute on function public.mailbox_forget_token(text) to service_role;

-- =====================================================================================
-- Acceso
-- =====================================================================================

alter table public.clients enable row level security;
alter table public.client_contacts enable row level security;
alter table public.mailboxes enable row level security;
alter table public.inbound_emails enable row level security;
revoke all on public.clients, public.client_contacts, public.mailboxes, public.inbound_emails from anon, authenticated;
grant all on public.clients, public.client_contacts, public.mailboxes, public.inbound_emails to service_role;
grant select on public.clients, public.client_contacts, public.mailboxes, public.inbound_emails to authenticated;

drop policy if exists "sec: catálogo común" on public.clients;
create policy "sec: catálogo común" on public.clients for select to authenticated using (true);

drop policy if exists "sec: solo ADMIN" on public.client_contacts;
create policy "sec: solo ADMIN" on public.client_contacts for select to authenticated using ((select sec.is_admin()));

-- vault_secret_id es solo el id del secreto: el token no sale de Vault sin service_role
drop policy if exists "sec: mis buzones" on public.mailboxes;
create policy "sec: mis buzones" on public.mailboxes for select to authenticated
  using (owner_id = (select auth.uid()) or (select sec.is_admin()));

drop policy if exists "sec: correos de mis buzones" on public.inbound_emails;
create policy "sec: correos de mis buzones" on public.inbound_emails for select to authenticated
  using (mailbox_id in (select m.mailbox_id from public.mailboxes m
                        where m.owner_id = (select auth.uid()) or (select sec.is_admin())));

-- Ficheros: además de los PDF de planos visibles, el dueño de un buzón ve los adjuntos que trajo su agente
-- (documents/email/<mailbox_id>/…), para revisar una propuesta antes de aceptarla. Conserva el caso del bucket ifc que
-- añadió la migración web (el visor 3D): quien vuelva a cambiar esta función tiene que mantener los tres casos.
-- La política de storage.objects que la usa no se toca aquí (la deja sec o web).
create or replace function sec.puede_ver_fichero(p_bucket text, p_name text)
returns boolean
language sql stable security definer set search_path = ''
as $$
  select case p_bucket
    when 'documents' then
      exists (select 1 from public.documents d
              where d.storage_path = p_name and d.doc_family_id in (select sec.planos_visibles()))
      or (split_part(p_name, '/', 1) = 'email'
          and exists (select 1 from public.mailboxes m
                      where m.mailbox_id = split_part(p_name, '/', 2)
                        and (m.owner_id = (select auth.uid()) or (select sec.is_admin()))))
    when 'pages' then split_part(p_name, '/', 2) in (select sec.docs_visibles())
    when 'ifc' then exists (select 1 from public.ifc_artifacts a
                            where a.artifact_id = split_part(p_name, '/', 2)
                              and a.equipment_id in (select sec.equipos_visibles()))
    else (select sec.is_admin())
  end
$$;
comment on function sec.puede_ver_fichero(text, text) is 'true si el usuario de la sesión puede bajar el fichero: el PDF de un plano visible o un adjunto que trajo su buzón (bucket documents, email/<mailbox_id>/…), las imágenes de sus páginas (bucket pages, <versión>/<doc_id>/…) o el IFC del motor de un equipo visible (bucket ifc, <snapshot_id>/<artifact_id>/…). El resto de buckets, de momento solo ADMIN';
revoke all on function sec.puede_ver_fichero(text, text) from public;
grant execute on function sec.puede_ver_fichero(text, text) to authenticated, service_role;
