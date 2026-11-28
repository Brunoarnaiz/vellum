-- Pruebas de la migración sec: perfiles, acceso por plano y políticas RLS.
-- Se ejecutan con `supabase test db`. Todo va dentro de una transacción que se deshace al final.
-- (Qué ve cada usuario fila a fila lo prueban también los tests de Python en tests/core/test_sec.py.)
begin;

create extension if not exists pgtap with schema extensions;

select plan(12);

-- ---------------------------------------------------------------- forma
select set_eq(
  $$select tablename::text from pg_tables where schemaname = 'public' and tablename in ('app_users', 'plan_acl', 'plan_members')$$,
  $$values ('app_users'), ('plan_acl'), ('plan_members')$$,
  'las tres tablas de sec están en public'
);

select is(
  (select count(*)::int from pg_class c
    where c.relnamespace = 'public'::regnamespace and c.relname in ('app_users', 'plan_acl', 'plan_members')
      and (not c.relrowsecurity or obj_description(c.oid, 'pg_class') not like 'Sec · %')),
  0,
  'tienen RLS activado y su comentario empieza por Sec ·'
);

select is(
  (select count(*)::int from pg_class c
     join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
    where c.relnamespace = 'public'::regnamespace and c.relname in ('app_users', 'plan_acl', 'plan_members')
      and col_description(c.oid, a.attnum) is null),
  0,
  'todas sus columnas tienen comentario'
);

select ok(
  exists (select 1 from pg_constraint where conname = 'fk_documents_doc_family_id' and condeferrable),
  'cada documento apunta a la fila de acceso de su plano (clave foránea diferible)'
);

-- ---------------------------------------------------------------- permisos
select is(
  (select count(*)::int from pg_class c
    where c.relnamespace = 'public'::regnamespace and c.relkind = 'r'
      and (has_table_privilege('anon', c.oid, 'SELECT, INSERT, UPDATE, DELETE')
           or has_table_privilege('authenticated', c.oid, 'INSERT, UPDATE, DELETE'))),
  0,
  'anon no tiene permisos en public y authenticated no escribe en ninguna tabla'
);

select is(
  (select count(*)::int from pg_class c
    where c.relnamespace = 'public'::regnamespace and c.relkind = 'r'
      and has_table_privilege('authenticated', c.oid, 'SELECT')
      and not exists (select 1 from pg_policies p where p.schemaname = 'public' and p.tablename = c.relname
                                                     and 'authenticated' = any(p.roles) and p.cmd = 'SELECT')),
  0,
  'toda tabla que authenticated puede leer tiene su política de lectura'
);

select is(
  (select count(*)::int from pg_class c
    where c.relnamespace = 'public'::regnamespace and c.relkind = 'r'
      and not has_table_privilege('authenticated', c.oid, 'SELECT')),
  0,
  'authenticated puede leer (filtrado por RLS) todas las tablas de public'
);

select ok(
  exists (select 1 from pg_policies where schemaname = 'storage' and tablename = 'objects'
                                      and policyname = 'sec: ficheros de planos visibles'),
  'Storage: política de lectura de los ficheros de planos visibles'
);

-- ---------------------------------------------------------------- funciones
select is(
  (select count(*)::int from pg_proc p
    where p.pronamespace = 'sec'::regnamespace
      and (not p.prosecdef or not coalesce(p.proconfig::text[] @> array['search_path=""'], false))),
  0,
  'las funciones de sec son security definer con search_path vacío'
);

select is(
  (select count(*)::int from pg_proc p
    where p.pronamespace = 'sec'::regnamespace
      and (has_function_privilege('anon', p.oid, 'EXECUTE') or has_function_privilege('public', p.oid, 'EXECUTE'))),
  0,
  'ni anon ni public ejecutan las funciones de sec'
);

select ok(
  not has_schema_privilege('anon', 'sec', 'USAGE') and has_schema_privilege('authenticated', 'sec', 'USAGE'),
  'el esquema sec solo lo usa authenticated (y service_role)'
);

select ok(
  exists (select 1 from pg_trigger where tgname = 'sec_alta_usuario' and tgrelid = 'auth.users'::regclass),
  'cada usuario nuevo de Supabase Auth recibe su perfil (trigger sec_alta_usuario)'
);

select * from finish();
rollback;
