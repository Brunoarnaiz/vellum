-- Pruebas de las tablas de datos (todas en public) y de los buckets de Storage.
-- Se ejecutan con `supabase test db`. Todo va dentro de una transacción que se deshace al final.
begin;

create extension if not exists pgtap with schema extensions;

select plan(19);

-- Las 22 tablas de datos, con su capa
create temp table esperadas (tabla text primary key, capa text) on commit drop;
insert into esperadas values
  ('equipment', 'Bronze'), ('documents', 'Bronze'), ('classifications', 'Bronze'),
  ('pages', 'Silver'), ('page_regions', 'Silver'), ('page_tiles', 'Silver'), ('text_spans', 'Silver'),
  ('detected_tables', 'Silver'), ('table_cells', 'Silver'), ('extractions', 'Silver'),
  ('validated_extractions', 'Silver'), ('modified_extractions', 'Silver'), ('review_questions', 'Silver'),
  ('extracted_fields', 'Silver'), ('ifc_artifacts', 'Silver'),
  ('ifc_component_map', 'Gold'), ('ifc_inspections', 'Gold'), ('reference_comparisons', 'Gold'),
  ('ifc_models', 'Gold'), ('revision_diffs', 'Gold'),
  ('processing_profiles', 'Ref'), ('inference_rules', 'Ref');

-- ---------------------------------------------------------------- forma
select set_eq(
  $$select tablename::text from pg_tables where schemaname = 'public' and tablename in (select tabla from esperadas)$$,
  $$select tabla from esperadas$$,
  'las 22 tablas de datos están en public'
);

select is(
  (select count(*)::int from pg_namespace where nspname in ('bronze', 'silver', 'gold', 'ref')),
  0,
  'no quedan esquemas bronze, silver, gold ni ref (ops es la cola del worker: ops_test.sql)'
);

select is(
  (select count(*)::int
     from esperadas e join pg_class c on c.relname = e.tabla and c.relnamespace = 'public'::regnamespace
    where not c.relrowsecurity),
  0,
  'todas las tablas tienen RLS activado'
);

select is(
  (select count(*)::int
     from esperadas e join pg_class c on c.relname = e.tabla and c.relnamespace = 'public'::regnamespace
    where obj_description(c.oid, 'pg_class') is null
       or obj_description(c.oid, 'pg_class') not like e.capa || ' · %'),
  0,
  'cada tabla tiene comentario y empieza por su capa (Bronze · / Silver · / Gold · / Ref ·)'
);

select is(
  (select count(*)::int
     from esperadas e
     join pg_class c on c.relname = e.tabla and c.relnamespace = 'public'::regnamespace
     join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
    where col_description(c.oid, a.attnum) is null),
  0,
  'todas las columnas tienen comentario'
);

select is(
  (select count(*)::int
     from esperadas e join pg_class c on c.relname = e.tabla and c.relnamespace = 'public'::regnamespace
     left join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
    where obj_description(c.oid, 'pg_class') ~ '\m(bronze|silver|gold|ref)\.'
       or col_description(c.oid, a.attnum) ~ '\m(bronze|silver|gold|ref)\.'),
  0,
  'ningún comentario cita los esquemas viejos'
);

-- Toda clave foránea tiene un índice que empieza por sus columnas
select is(
  (select count(*)::int
     from pg_constraint fk
    where fk.contype = 'f' and fk.connamespace = 'public'::regnamespace
      and not exists (
        select 1 from pg_index i
         where i.indrelid = fk.conrelid
           and (i.indkey::int2[])[0:cardinality(fk.conkey) - 1] = fk.conkey
      )),
  0,
  'ninguna clave foránea se queda sin índice'
);

-- ---------------------------------------------------------------- permisos
select is(
  (select count(*)::int
     from esperadas e join pg_class c on c.relname = e.tabla and c.relnamespace = 'public'::regnamespace
    where has_table_privilege('anon', c.oid, 'SELECT, INSERT, UPDATE, DELETE')
       or has_table_privilege('authenticated', c.oid, 'INSERT, UPDATE, DELETE')),
  0,
  'anon no tiene ningún permiso y authenticated solo lee (las filas que dejan ver las políticas de sec)'
);

select is(
  (select count(*)::int
     from esperadas e join pg_class c on c.relname = e.tabla and c.relnamespace = 'public'::regnamespace
    where has_table_privilege('service_role', c.oid, 'SELECT, INSERT, UPDATE, DELETE')),
  22,
  'service_role lee y escribe las 22'
);

-- Una tabla nueva en public tampoco nace abierta (permisos por defecto)
create table public.tabla_de_prueba_permisos (id int);
select ok(
  not has_table_privilege('anon', 'public.tabla_de_prueba_permisos', 'SELECT')
  and not has_table_privilege('authenticated', 'public.tabla_de_prueba_permisos', 'SELECT'),
  'una tabla nueva en public no da permiso a anon ni authenticated'
);

-- ---------------------------------------------------------------- perfiles de procesado
select results_eq(
  'select profile_id from public.processing_profiles order by profile_id',
  $$values ('GENERIC'), ('ROTATING_GENERIC'), ('STATIC_TANK'), ('STATIC_VESSEL')$$,
  'están los cuatro perfiles iniciales'
);

select throws_ok(
  $$insert into public.processing_profiles (profile_id, is_fallback, active) values ('OTRO_FALLBACK', true, true)$$,
  '23505',
  null,
  'no puede haber dos perfiles de reserva activos'
);

select throws_ok(
  $$insert into public.processing_profiles (profile_id, is_fallback, active, match_family) values ('SIN_CLASES', false, true, 'STATIC')$$,
  '23514',
  null,
  'un perfil activo normal necesita familia y clases'
);

-- ---------------------------------------------------------------- claves foráneas
insert into public.equipment (equipment_id, tag, profile_id) values ('eq-test', 'T-0001', 'STATIC_VESSEL');
insert into public.documents (doc_id, tag, equipment_id, rev) values ('doc-test', 'T-0001', 'eq-test', 1);
insert into public.pages (page_id, doc_id, tag, rev, page_no) values ('pg-test', 'doc-test', 'T-0001', 1, 1);

-- El ciclo page_regions ↔ detected_tables entra en la misma transacción (claves deferrable)
insert into public.page_regions (region_id, page_id, doc_id, table_id, bbox_pt)
values ('rg-test', 'pg-test', 'doc-test', 'tb-test', '{"x0": 0, "y0": 0, "x1": 10, "y1": 10}');
insert into public.detected_tables (table_id, page_id, doc_id, region_id, cells)
values ('tb-test', 'pg-test', 'doc-test', 'rg-test', '[["MARK", "SIZE"], ["N1", "4\""], ["N2"]]');

select lives_ok('set constraints all immediate', 'regiones y tablas que se citan entre sí cumplen sus claves al cerrar');

select throws_ok(
  $$insert into public.table_cells (cell_id, table_id, page_id, doc_id) values ('c-test', 'tb-no-existe', 'pg-test', 'doc-test')$$,
  '23503',
  null,
  'una celda de una tabla que no existe se rechaza'
);

select throws_ok(
  $$insert into public.extracted_fields (json_id, source_table, validated_extraction_id) values ('j-test', 'VALIDATED', 'no-existe')$$,
  '23503',
  null,
  'un desglose de un JSON definitivo que no existe se rechaza'
);

select throws_ok(
  $$insert into public.ifc_inspections (artifact_id, component_id, check_code, result) values ('art-no-existe', 'SHELL', 'SHELL_OD', 'PASS')$$,
  '23503',
  null,
  'una inspección de un IFC que no existe se rechaza'
);

-- ---------------------------------------------------------------- Storage
select results_eq(
  'select id::text, public from storage.buckets where id in (''documents'', ''pages'', ''extractions'', ''ifc'', ''reports'') order by id',
  $$values ('documents', false), ('extractions', false), ('ifc', false), ('pages', false), ('reports', false)$$,
  'los cinco buckets existen y son privados'
);

select ok(
  (select relrowsecurity from pg_class where oid = 'storage.objects'::regclass),
  'storage.objects tiene RLS: entra la clave secreta y, para leer, quien ve el plano (políticas de sec)'
);

select * from finish();
rollback;
