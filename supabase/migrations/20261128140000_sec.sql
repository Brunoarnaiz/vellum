-- =====================================================================================
-- Vellum · sec: perfiles de usuario y acceso por plano
-- =====================================================================================
-- Quién ve qué. La unidad de acceso es el PLANO (documents.doc_family_id): el original y todas sus revisiones se ven
-- o no se ven juntos, así que la revisión vigente (is_latest) es la misma para todos los que ven el plano.
--
--   app_users      perfil de cada usuario de Supabase Auth (ADMIN o USER). Se da de alta solo al crear el usuario.
--   plan_acl       1 fila por plano: EXAMPLE (lo ve todo el mundo) o PRIVATE (su dueño, los ADMIN y los miembros).
--                  Todo documento apunta a la fila de su plano (clave foránea): sin fila no hay documento.
--   plan_members   con quién se comparte un plano privado, para leer (READ) o también subir revisiones (WRITE).
--
-- Lo que deriva de un documento (páginas, texto, tablas, celdas, imágenes) se ve si se ve su plano. Lo que es de un
-- equipo (etiquetas, JSON, IFC, deltas) se ve si se ve algún plano del equipo. Los catálogos (perfiles y reglas) los
-- ve cualquier usuario con sesión. anon no ve nada.
--
-- El acceso de la web es solo de lectura (rol authenticated, con RLS). Lo escriben el worker y las Edge Functions con
-- la clave secreta, que se salta RLS: subir un fichero da de alta su plano como PRIVATE del usuario que lo sube; la
-- carga del reto (datos_reto/) entra como EXAMPLE. Añadir una revisión a un plano pide poder escribir en él
-- (sec.puede_escribir_plan): así una revisión privada nunca cambia la vigente de un plano de ejemplo.
--
-- Las funciones van en el esquema sec, que la API no expone: son security definer (leen las tablas sin pasar por RLS)
-- y solo las ejecutan authenticated y service_role. Las listas de visibles (planos, documentos, equipos) se usan con
-- «columna IN (SELECT sec.…())»: se calculan una vez por consulta y no una vez por fila.
--
-- El primer ADMIN se da a mano, con la clave secreta: python -m vellum ingesta users --email … --role ADMIN.
-- =====================================================================================

create schema if not exists sec;
comment on schema sec is 'Seguridad: funciones de acceso por plano que usan las políticas RLS. No se expone en la API.';
revoke all on schema sec from public;
grant usage on schema sec to authenticated, service_role;

-- =====================================================================================
-- Tablas
-- =====================================================================================

-- ---------------------------------------------------------------- app_users
create table if not exists public.app_users (
  user_id    uuid not null,
  email      text,
  role       text not null default 'USER',
  active     boolean not null default true,
  granted_by text,
  granted_at timestamptz default now(),
  constraint pk_app_users primary key (user_id),
  constraint fk_app_users_user_id foreign key (user_id) references auth.users (id) on delete cascade,
  constraint ck_app_users_role check (role in ('ADMIN', 'USER'))
);
create unique index if not exists ux_app_users_email on public.app_users (lower(email));

comment on table public.app_users is 'Sec · 1 fila = un usuario de Supabase Auth con su perfil. Se crea sola al darse de alta el usuario (rol USER); un ADMIN ve todos los planos.';
comment on column public.app_users.user_id is 'Usuario → auth.users';
comment on column public.app_users.email is 'Correo del usuario (copia de auth.users, para buscarlo)';
comment on column public.app_users.role is 'ADMIN (ve y escribe todos los planos) · USER (ve los de ejemplo, los suyos y los compartidos con él)';
comment on column public.app_users.active is 'false quita el perfil ADMIN sin borrar la fila (se comporta como USER)';
comment on column public.app_users.granted_by is 'Quién asignó el perfil';
comment on column public.app_users.granted_at is 'Cuándo se asignó';

-- ---------------------------------------------------------------- plan_acl
create table if not exists public.plan_acl (
  doc_family_id text not null,
  equipment_id  text,
  visibility    text not null,
  owner_id      uuid,
  set_by        text,
  updated_at    timestamptz default now(),
  constraint pk_plan_acl primary key (doc_family_id),
  constraint fk_plan_acl_equipment_id foreign key (equipment_id) references public.equipment (equipment_id),
  constraint fk_plan_acl_owner_id foreign key (owner_id) references auth.users (id) on delete set null,
  constraint ck_plan_acl_visibility check (visibility in ('EXAMPLE', 'PRIVATE'))
);
create index if not exists ix_plan_acl_equipment_id on public.plan_acl (equipment_id);
create index if not exists ix_plan_acl_owner_id on public.plan_acl (owner_id);

comment on table public.plan_acl is 'Sec · 1 fila = quién puede ver un plano (el original y todas sus revisiones). La escribe el registro junto con documents; la cambian su dueño o un ADMIN. Es la única fuente de verdad del acceso.';
comment on column public.plan_acl.doc_family_id is 'Plano: el doc_family_id que comparten el original y sus revisiones en documents';
comment on column public.plan_acl.equipment_id is 'Equipo del plano → equipment. Quien ve el plano ve también el equipo (sus etiquetas, JSON e IFC)';
comment on column public.plan_acl.visibility is 'EXAMPLE (planos de ejemplo del proyecto: los ve todo el mundo) · PRIVATE (solo su dueño, los ADMIN y los miembros)';
comment on column public.plan_acl.owner_id is 'Dueño → auth.users (quien lo subió). Nulo en la carga del reto: entonces solo cuentan los ADMIN y los miembros';
comment on column public.plan_acl.set_by is 'Quién fijó o cambió la visibilidad (el registro, la migración o una persona)';
comment on column public.plan_acl.updated_at is 'Cuándo se fijó o cambió por última vez';

-- ---------------------------------------------------------------- plan_members
create table if not exists public.plan_members (
  doc_family_id text not null,
  user_id       uuid not null,
  access        text not null default 'READ',
  granted_by    text,
  granted_at    timestamptz default now(),
  constraint pk_plan_members primary key (doc_family_id, user_id),
  constraint fk_plan_members_doc_family_id foreign key (doc_family_id) references public.plan_acl (doc_family_id) on delete cascade,
  constraint fk_plan_members_user_id foreign key (user_id) references auth.users (id) on delete cascade,
  constraint ck_plan_members_access check (access in ('READ', 'WRITE'))
);
create index if not exists ix_plan_members_user_id on public.plan_members (user_id);

comment on table public.plan_members is 'Sec · 1 fila = un plano compartido con un usuario. Da acceso aunque el plano sea PRIVATE.';
comment on column public.plan_members.doc_family_id is 'Plano → plan_acl';
comment on column public.plan_members.user_id is 'Usuario con quien se comparte → auth.users';
comment on column public.plan_members.access is 'READ (lo ve) · WRITE (además puede añadirle revisiones)';
comment on column public.plan_members.granted_by is 'Quién lo compartió';
comment on column public.plan_members.granted_at is 'Cuándo';

-- ---------------------------------------------------------------- plano de los ya registrados y clave foránea
-- Cada plano que ya tenga documentos recibe su fila: EXAMPLE si viene de la carga del reto, si no PRIVATE sin dueño.
insert into public.plan_acl (doc_family_id, equipment_id, visibility, owner_id, set_by, updated_at)
select d.doc_family_id, max(d.equipment_id),
       case when bool_or(d.source_area = 'DATOS_RETO') then 'EXAMPLE' else 'PRIVATE' end, null, 'migración sec', now()
from public.documents d
where d.doc_family_id is not null
group by d.doc_family_id
on conflict (doc_family_id) do nothing;

alter table public.documents drop constraint if exists fk_documents_doc_family_id;
alter table public.documents add constraint fk_documents_doc_family_id
  foreign key (doc_family_id) references public.plan_acl (doc_family_id) deferrable initially deferred;
-- Storage → documento (lo usa la política de ficheros y el registro)
create index if not exists ix_documents_storage_path on public.documents (storage_path);

alter table public.app_users enable row level security;
alter table public.plan_acl enable row level security;
alter table public.plan_members enable row level security;
revoke all on public.app_users, public.plan_acl, public.plan_members from anon, authenticated;
grant all on public.app_users, public.plan_acl, public.plan_members to service_role;

-- =====================================================================================
-- Alta automática de usuarios
-- =====================================================================================

create or replace function sec.alta_usuario()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
  insert into public.app_users (user_id, email, granted_by)
  values (new.id, new.email, 'alta automática')
  on conflict (user_id) do update set email = excluded.email;
  return new;
end
$$;
comment on function sec.alta_usuario() is 'Trigger de auth.users: da de alta el perfil (USER) de cada usuario nuevo y mantiene su correo';

drop trigger if exists sec_alta_usuario on auth.users;
create trigger sec_alta_usuario
  after insert or update of email on auth.users
  for each row execute function sec.alta_usuario();

-- usuarios que ya existían
insert into public.app_users (user_id, email, granted_by)
select u.id, u.email, 'migración sec' from auth.users u
on conflict (user_id) do nothing;

-- =====================================================================================
-- Funciones de acceso (las usa RLS)
-- =====================================================================================

create or replace function sec.is_admin()
returns boolean
language sql stable security definer set search_path = ''
as $$
  select exists (
    select 1 from public.app_users u
    where u.user_id = (select auth.uid()) and u.role = 'ADMIN' and u.active
  )
$$;
comment on function sec.is_admin() is 'true si el usuario de la sesión tiene perfil ADMIN activo';

create or replace function sec.planos_visibles()
returns setof text
language sql stable security definer set search_path = ''
as $$
  select a.doc_family_id
  from public.plan_acl a
  where (select sec.is_admin())
     or a.visibility = 'EXAMPLE'
     or a.owner_id = (select auth.uid())
     or exists (select 1 from public.plan_members m
                where m.doc_family_id = a.doc_family_id and m.user_id = (select auth.uid()))
$$;
comment on function sec.planos_visibles() is 'Planos (doc_family_id) que ve el usuario de la sesión: ADMIN todos; si no, los de ejemplo, los suyos y los compartidos con él';

create or replace function sec.docs_visibles()
returns setof text
language sql stable security definer set search_path = ''
as $$
  select d.doc_id from public.documents d where d.doc_family_id in (select sec.planos_visibles())
$$;
comment on function sec.docs_visibles() is 'Documentos que ve el usuario de la sesión: los de sus planos visibles';

create or replace function sec.equipos_visibles()
returns setof text
language sql stable security definer set search_path = ''
as $$
  select a.equipment_id from public.plan_acl a
  where a.equipment_id is not null and a.doc_family_id in (select sec.planos_visibles())
  union
  select e.equipment_id from public.equipment e where (select sec.is_admin())
$$;
comment on function sec.equipos_visibles() is 'Equipos que ve el usuario de la sesión: los que tienen algún plano visible (ADMIN, todos)';

create or replace function sec.puede_ver_plan(p_doc_family_id text)
returns boolean
language sql stable security definer set search_path = ''
as $$
  select p_doc_family_id in (select sec.planos_visibles())
$$;
comment on function sec.puede_ver_plan(text) is 'true si el usuario de la sesión ve el plano';

create or replace function sec.puede_escribir_plan(p_doc_family_id text)
returns boolean
language sql stable security definer set search_path = ''
as $$
  select (select sec.is_admin())
      or exists (select 1 from public.plan_acl a
                 where a.doc_family_id = p_doc_family_id and a.owner_id = (select auth.uid()))
      or exists (select 1 from public.plan_members m
                 where m.doc_family_id = p_doc_family_id and m.user_id = (select auth.uid()) and m.access = 'WRITE')
$$;
comment on function sec.puede_escribir_plan(text) is 'true si el usuario de la sesión puede añadir revisiones al plano y compartirlo: ADMIN, su dueño o un miembro con WRITE. Un plano de ejemplo solo lo escriben los ADMIN';

create or replace function sec.puede_ver_fichero(p_bucket text, p_name text)
returns boolean
language sql stable security definer set search_path = ''
as $$
  select case p_bucket
    when 'documents' then exists (select 1 from public.documents d
                                  where d.storage_path = p_name and d.doc_family_id in (select sec.planos_visibles()))
    when 'pages' then split_part(p_name, '/', 2) in (select sec.docs_visibles())
    else (select sec.is_admin())
  end
$$;
comment on function sec.puede_ver_fichero(text, text) is 'true si el usuario de la sesión puede bajar el fichero: el PDF de un plano visible (bucket documents) o las imágenes de sus páginas (bucket pages, <versión>/<doc_id>/…). El resto de buckets, de momento solo ADMIN';

revoke all on all functions in schema sec from public;
grant execute on all functions in schema sec to authenticated, service_role;
revoke execute on function sec.alta_usuario() from authenticated;

-- =====================================================================================
-- Políticas: lectura para authenticated, tabla a tabla
-- =====================================================================================

do $$
declare
  t text;
begin
  -- catálogos comunes
  foreach t in array array['processing_profiles', 'inference_rules'] loop
    execute format('grant select on public.%I to authenticated', t);
    execute format('drop policy if exists "sec: catálogo común" on public.%I', t);
    execute format('create policy "sec: catálogo común" on public.%I for select to authenticated using (true)', t);
  end loop;

  -- lo que deriva de un documento: se ve si se ve su plano
  foreach t in array array['pages', 'page_regions', 'page_tiles', 'text_spans', 'detected_tables', 'table_cells'] loop
    execute format('grant select on public.%I to authenticated', t);
    execute format('drop policy if exists "sec: documentos visibles" on public.%I', t);
    execute format('create policy "sec: documentos visibles" on public.%I for select to authenticated '
                   'using (doc_id in (select sec.docs_visibles()))', t);
  end loop;

  -- lo que es de un equipo: se ve si se ve algún plano del equipo
  foreach t in array array['equipment', 'extractions', 'validated_extractions', 'modified_extractions',
                           'review_questions', 'extracted_fields', 'ifc_artifacts', 'ifc_component_map',
                           'ifc_inspections', 'reference_comparisons', 'ifc_models', 'revision_diffs'] loop
    execute format('grant select on public.%I to authenticated', t);
    execute format('drop policy if exists "sec: equipos visibles" on public.%I', t);
    execute format('create policy "sec: equipos visibles" on public.%I for select to authenticated '
                   'using (equipment_id in (select sec.equipos_visibles()))', t);
  end loop;
end
$$;

grant select on public.documents to authenticated;
drop policy if exists "sec: planos visibles" on public.documents;
create policy "sec: planos visibles" on public.documents for select to authenticated
  using (doc_family_id in (select sec.planos_visibles()));

-- propuestas de documento por su documento; propuestas de equipo por su equipo
grant select on public.classifications to authenticated;
drop policy if exists "sec: documentos y equipos visibles" on public.classifications;
create policy "sec: documentos y equipos visibles" on public.classifications for select to authenticated
  using ((doc_id is not null and doc_id in (select sec.docs_visibles()))
         or (doc_id is null and equipment_id in (select sec.equipos_visibles())));

grant select on public.plan_acl to authenticated;
drop policy if exists "sec: planos visibles" on public.plan_acl;
create policy "sec: planos visibles" on public.plan_acl for select to authenticated
  using (doc_family_id in (select sec.planos_visibles()));

grant select on public.plan_members to authenticated;
drop policy if exists "sec: los míos y los de mis planos" on public.plan_members;
create policy "sec: los míos y los de mis planos" on public.plan_members for select to authenticated
  using (user_id = (select auth.uid()) or (select sec.puede_escribir_plan(doc_family_id)));

grant select on public.app_users to authenticated;
drop policy if exists "sec: mi perfil" on public.app_users;
create policy "sec: mi perfil" on public.app_users for select to authenticated
  using (user_id = (select auth.uid()) or (select sec.is_admin()));

-- Ficheros: el PDF de un plano visible y las imágenes de sus páginas. Los buckets siguen privados (sin URL pública).
drop policy if exists "sec: ficheros de planos visibles" on storage.objects;
create policy "sec: ficheros de planos visibles" on storage.objects for select to authenticated
  using (bucket_id in ('documents', 'pages') and sec.puede_ver_fichero(bucket_id, name));
