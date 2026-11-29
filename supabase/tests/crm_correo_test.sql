-- Pruebas de la migración crm_correo: empresas del CRM, buzones, correos, token en Vault y quién ve qué.
-- Se ejecutan con `supabase test db`. Todo va dentro de una transacción que se deshace al final.
begin;

create extension if not exists pgtap with schema extensions;

select plan(25);

create temp table nuevas (tabla text primary key, capa text) on commit drop;
insert into nuevas values
  ('clients', 'Ref'), ('client_contacts', 'Ref'), ('mailboxes', 'Bronze'), ('inbound_emails', 'Bronze');

-- ---------------------------------------------------------------- forma
select set_eq(
  $$select tablename::text from pg_tables where schemaname = 'public' and tablename in (select tabla from nuevas)$$,
  $$select tabla from nuevas$$,
  'las cuatro tablas de crm y correo están en public'
);

select is(
  (select count(*)::int
     from nuevas n join pg_class c on c.relname = n.tabla and c.relnamespace = 'public'::regnamespace
    where not c.relrowsecurity or obj_description(c.oid, 'pg_class') not like n.capa || ' · %'),
  0,
  'tienen RLS y su comentario empieza por su capa (Ref · / Bronze ·)'
);

select is(
  (select count(*)::int
     from pg_class c join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
    where c.relnamespace = 'public'::regnamespace
      and (c.relname in (select tabla from nuevas)
           or (c.relname = 'documents' and a.attname in ('client_id', 'supplier_id', 'party_source', 'inbound_email_id')))
      and col_description(c.oid, a.attnum) is null),
  0,
  'todas sus columnas, y las nuevas de documents, tienen comentario'
);

select set_eq(
  $$select conname::text from pg_constraint where conrelid = 'public.documents'::regclass and contype = 'f'
      and conname in ('fk_documents_client_id', 'fk_documents_supplier_id', 'fk_documents_inbound_email_id')$$,
  $$values ('fk_documents_client_id'), ('fk_documents_supplier_id'), ('fk_documents_inbound_email_id')$$,
  'documents apunta a su cliente, su proveedor y su correo de origen'
);

-- ---------------------------------------------------------------- permisos
select is(
  (select count(*)::int from nuevas n
    where has_table_privilege('anon', 'public.' || n.tabla, 'SELECT, INSERT, UPDATE, DELETE')
       or has_table_privilege('authenticated', 'public.' || n.tabla, 'INSERT, UPDATE, DELETE')),
  0,
  'anon no ve nada y authenticated no escribe'
);

select is(
  (select count(*)::int from unnest(array['public.mailbox_store_token(text, text)', 'public.mailbox_read_token(text)',
                                          'public.mailbox_forget_token(text)']) f
    where has_function_privilege('anon', f, 'EXECUTE') or has_function_privilege('authenticated', f, 'EXECUTE')
       or not has_function_privilege('service_role', f, 'EXECUTE')),
  0,
  'las funciones del token solo las ejecuta service_role'
);

select is(
  (select count(*)::int from pg_proc p
    where p.pronamespace = 'public'::regnamespace and p.proname like 'mailbox\_%\_token'
      and (not p.prosecdef or not coalesce(p.proconfig::text[] @> array['search_path=""'], false))),
  0,
  'las funciones del token son security definer con search_path vacío'
);

select ok(
  pg_get_functiondef('sec.puede_ver_fichero(text, text)'::regprocedure) ~ 'when ''ifc'' then',
  'la función de ficheros conserva el caso del bucket ifc (el visor 3D) además del correo'
);

-- ---------------------------------------------------------------- reglas de los datos
insert into public.clients (client_id, name, role, email_domains, crm_system, crm_external_id)
values ('cli-acme', 'ACME Ingeniería', 'CLIENT', '{acme.com}', 'WEBHOOK', 'crm-1'),
       ('cli-vendor', 'Vessels SA', 'SUPPLIER', '{vessels.es}', 'MANUAL', null);
insert into public.client_contacts (client_id, email, name) values ('cli-acme', 'ana@acme.com', 'Ana');

select throws_ok(
  $$insert into public.clients (name, role) values ('Otra', 'PARTNER')$$, '23514', null,
  'el papel de una empresa es CLIENT, SUPPLIER o BOTH');

select throws_ok(
  $$insert into public.clients (name, crm_system, crm_external_id) values ('ACME bis', 'WEBHOOK', 'crm-1')$$, '23505', null,
  'la misma empresa del mismo CRM no se duplica');

select throws_ok(
  $$insert into public.clients (name, email_domains) values ('Mayúsculas', '{ACME.com}')$$, '23514', null,
  'los dominios van en minúsculas');

select throws_ok(
  $$insert into public.client_contacts (client_id, email) values ('cli-acme', 'Luis@ACME.com')$$, '23514', null,
  'el correo de un contacto va en minúsculas');

-- dos usuarios: A tiene un buzón con un correo; B no tiene nada
insert into auth.users (id, email) values
  ('00000000-0000-4000-8000-00000000000a', 'a@empresa.test'),
  ('00000000-0000-4000-8000-00000000000b', 'b@empresa.test');
insert into public.mailboxes (mailbox_id, owner_id, provider, address, status)
values ('mb-a', '00000000-0000-4000-8000-00000000000a', 'MICROSOFT_GRAPH', 'a@empresa.test', 'ACTIVE');
insert into public.inbound_emails (email_id, mailbox_id, provider_message_id, from_address, subject, client_id,
                                   match_method, decision, attachments)
values ('em-1', 'mb-a', 'AAMk-1', 'ana@acme.com', 'GA V-101 rev B', 'cli-acme', 'CONTACT', 'PROPOSED',
        '[{"name": "V-101_GA_revB.pdf", "decision": "PROPOSED", "storage_path": "email/mb-a/em-1/V-101_GA_revB.pdf"}]');

select throws_ok(
  $$insert into public.mailboxes (owner_id, provider, address) values ('00000000-0000-4000-8000-00000000000a', 'YAHOO', 'x@y.z')$$,
  '23514', null, 'el proveedor de un buzón es MICROSOFT_GRAPH o GMAIL');

select throws_ok(
  $$insert into public.inbound_emails (mailbox_id, provider_message_id, decision) values ('mb-a', 'AAMk-1', 'IGNORED')$$,
  '23505', null, 'leer dos veces el mismo mensaje no lo duplica');

select throws_ok(
  $$insert into public.inbound_emails (mailbox_id, provider_message_id, decision, attachments) values ('mb-a', 'AAMk-2', 'IGNORED', '{}')$$,
  '23514', null, 'attachments es una lista');

-- ---------------------------------------------------------------- token en Vault
select isnt(public.mailbox_store_token('mb-a', 'refresh-1'), null, 'el token se guarda en Vault');
select is(public.mailbox_read_token('mb-a'), 'refresh-1', 'y se lee descifrado con service_role');
select lives_ok($$select public.mailbox_store_token('mb-a', 'refresh-2')$$, 'guardarlo otra vez lo cambia');
select is(
  (select count(*)::int from vault.secrets where name = 'mailbox:mb-a'),
  1,
  'cambiar el token no deja secretos sueltos'
);
select is(public.mailbox_read_token('mb-a'), 'refresh-2', 'se lee el token nuevo');

-- ---------------------------------------------------------------- quién ve qué
set local role authenticated;
set local request.jwt.claims = '{"sub": "00000000-0000-4000-8000-00000000000a"}';

select results_eq(
  $$select (select count(*) from public.mailboxes)::int, (select count(*) from public.inbound_emails)::int,
           (select count(*) from public.clients)::int, (select count(*) from public.client_contacts)::int$$,
  $$values (1, 1, 2, 0)$$,
  'A ve su buzón, su correo y las empresas, pero no los contactos (solo ADMIN)'
);
select ok(sec.puede_ver_fichero('documents', 'email/mb-a/em-1/V-101_GA_revB.pdf'),
          'A puede abrir el adjunto que trajo su buzón');

set local request.jwt.claims = '{"sub": "00000000-0000-4000-8000-00000000000b"}';
select results_eq(
  $$select (select count(*) from public.mailboxes)::int, (select count(*) from public.inbound_emails)::int$$,
  $$values (0, 0)$$,
  'B no ve el buzón ni los correos de A'
);
select ok(not sec.puede_ver_fichero('documents', 'email/mb-a/em-1/V-101_GA_revB.pdf'),
          'B no puede abrir los adjuntos del buzón de A');

reset role;

-- ---------------------------------------------------------------- desconectar
select public.mailbox_forget_token('mb-a');
select results_eq(
  $$select status, vault_secret_id is null, (select count(*)::int from vault.secrets where name = 'mailbox:mb-a')
      from public.mailboxes where mailbox_id = 'mb-a'$$,
  $$values ('REVOKED'::text, true, 0)$$,
  'desconectar borra el token de Vault y deja el buzón REVOKED'
);

select * from finish();
rollback;
