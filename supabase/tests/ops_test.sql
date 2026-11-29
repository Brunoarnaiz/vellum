-- Pruebas de la migración ops: la cola del worker no se ve desde la web y los cambios en las tablas la avisan.
-- Se ejecutan con `supabase test db`. Todo va dentro de una transacción que se deshace al final.
begin;

create extension if not exists pgtap with schema extensions;

select plan(12);

-- ---------------------------------------------------------------- tablas y restricciones
select has_table('ops', 'jobs', 'ops.jobs existe');
select has_table('ops', 'job_attempts', 'ops.job_attempts existe');
select col_is_pk('ops', 'jobs', 'job_id', 'job_id es la clave de ops.jobs');
select throws_ok(
  $$insert into ops.jobs (job_id, stage, stage_order, subject, lock_key, input_fingerprint)
    values ('j-mala', 'BAILAR', 9, 's', 'k', 'h')$$,
  '23514', null, 'una etapa que no existe no entra');
select throws_ok(
  $$insert into ops.jobs (job_id, stage, stage_order, subject, lock_key, input_fingerprint, status)
    values ('j-mala', 'IFC', 5, 's', 'k', 'h', 'HECHO')$$,
  '23514', null, 'un estado que no existe no entra');

-- ---------------------------------------------------------------- permisos: solo el worker y service_role
select ok(not has_schema_privilege('anon', 'ops', 'USAGE') and not has_schema_privilege('authenticated', 'ops', 'USAGE'),
          'anon y authenticated no entran en el esquema ops');
select ok(not has_table_privilege('authenticated', 'ops.jobs', 'SELECT')
          and not has_table_privilege('authenticated', 'ops.job_attempts', 'SELECT'),
          'authenticated no lee la cola');
select ok(has_table_privilege('service_role', 'ops.jobs', 'INSERT, SELECT, UPDATE, DELETE'),
          'service_role escribe en la cola');
select ok((select relrowsecurity from pg_class where oid = 'ops.jobs'::regclass)
          and (select relrowsecurity from pg_class where oid = 'ops.job_attempts'::regclass),
          'RLS activado en las dos tablas');

-- ---------------------------------------------------------------- disparo
select is((select count(*)::int from pg_trigger t join pg_class c on c.oid = t.tgrelid
           where t.tgname = 'ops_avisar_worker' and c.relnamespace = 'public'::regnamespace),
          5, 'documents, equipment, extractions, validated_extractions y modified_extractions avisan al worker');
select lives_ok($$insert into public.equipment (equipment_id, tag) values ('eOPS-1', 'OPS-1')$$,
                'el trigger no estorba al escribir');

-- ---------------------------------------------------------------- intentos colgados de su orden
insert into ops.jobs (job_id, stage, stage_order, subject, lock_key, input_fingerprint)
values ('j-1', 'EXTRACT', 3, 'OPS-1 rev1', 'OPS-1', 'h1');
insert into ops.job_attempts (attempt_id, job_id, attempt, worker) values ('j-1:1', 'j-1', 1, 'w1');
delete from ops.jobs where job_id = 'j-1';
select is((select count(*)::int from ops.job_attempts where job_id = 'j-1'), 0,
          'borrar una orden borra sus intentos');

select * from finish();
rollback;
