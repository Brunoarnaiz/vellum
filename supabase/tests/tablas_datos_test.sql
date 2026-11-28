-- Pruebas de las tablas de datos (bronze, silver, gold, ref) y de los buckets de Storage.
-- Se ejecutan con `supabase test db`. Todo va dentro de una transacción que se deshace al final.
begin;

create extension if not exists pgtap with schema extensions;

select plan(17);

-- ---------------------------------------------------------------- forma
select is(
  (select count(*)::int from pg_tables where schemaname in ('bronze', 'silver', 'gold', 'ref')),
  23,
  'hay 23 tablas de datos'
);

select is(
  (select count(*)::int from pg_tables where schemaname = 'ops' or tablename in ('ifc_artifacts') and schemaname = 'gold'),
  0,
  'ni ops ni gold.ifc_artifacts (la copia de compatibilidad) existen todavía'
);

select is(
  (select count(*)::int
     from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname in ('bronze', 'silver', 'gold', 'ref') and c.relkind = 'r' and not c.relrowsecurity),
  0,
  'todas las tablas tienen RLS activado'
);

select is(
  (select count(*)::int
     from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname in ('bronze', 'silver', 'gold', 'ref') and c.relkind = 'r'
      and obj_description(c.oid, 'pg_class') is null),
  0,
  'todas las tablas tienen comentario'
);

select is(
  (select count(*)::int
     from information_schema.columns col
    where col.table_schema in ('bronze', 'silver', 'gold', 'ref')
      and col_description(format('%I.%I', col.table_schema, col.table_name)::regclass, col.ordinal_position) is null),
  0,
  'todas las columnas tienen comentario'
);

-- Toda clave foránea tiene un índice que empieza por sus columnas
select is(
  (select count(*)::int
     from pg_constraint fk
     join pg_namespace n on n.oid = fk.connamespace
    where fk.contype = 'f' and n.nspname in ('bronze', 'silver', 'gold', 'ref')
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
     from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname in ('bronze', 'silver', 'gold', 'ref') and c.relkind = 'r'
      and (has_table_privilege('anon', c.oid, 'SELECT') or has_table_privilege('authenticated', c.oid, 'SELECT'))),
  0,
  'anon y authenticated no leen ninguna tabla'
);

select is(
  (select count(*)::int
     from pg_class c join pg_namespace n on n.oid = c.relnamespace
    where n.nspname in ('bronze', 'silver', 'gold', 'ref') and c.relkind = 'r'
      and has_table_privilege('service_role', c.oid, 'SELECT, INSERT, UPDATE, DELETE')),
  23,
  'service_role lee y escribe las 23'
);

-- ---------------------------------------------------------------- perfiles de procesado
select results_eq(
  'select profile_id from ref.processing_profiles order by profile_id',
  $$values ('GENERIC'), ('ROTATING_GENERIC'), ('STATIC_TANK'), ('STATIC_VESSEL')$$,
  'están los cuatro perfiles iniciales'
);

select throws_ok(
  $$insert into ref.processing_profiles (profile_id, is_fallback, active) values ('OTRO_FALLBACK', true, true)$$,
  '23505',
  null,
  'no puede haber dos perfiles de reserva activos'
);

select throws_ok(
  $$insert into ref.processing_profiles (profile_id, is_fallback, active, match_family) values ('SIN_CLASES', false, true, 'STATIC')$$,
  '23514',
  null,
  'un perfil activo normal necesita familia y clases'
);

-- ---------------------------------------------------------------- claves foráneas
insert into bronze.equipment (equipment_id, tag, profile_id) values ('eq-test', 'T-0001', 'STATIC_VESSEL');
insert into bronze.documents (doc_id, tag, equipment_id, rev) values ('doc-test', 'T-0001', 'eq-test', 1);
insert into silver.pages (page_id, doc_id, tag, rev, page_no) values ('pg-test', 'doc-test', 'T-0001', 1, 1);

-- El ciclo page_regions ↔ detected_tables entra en la misma transacción (claves deferrable)
insert into silver.page_regions (region_id, page_id, doc_id, table_id, bbox_pt)
values ('rg-test', 'pg-test', 'doc-test', 'tb-test', '{"x0": 0, "y0": 0, "x1": 10, "y1": 10}');
insert into silver.detected_tables (table_id, page_id, doc_id, region_id, cells)
values ('tb-test', 'pg-test', 'doc-test', 'rg-test', '[["MARK", "SIZE"], ["N1", "4\""], ["N2"]]');

select lives_ok('set constraints all immediate', 'regiones y tablas que se citan entre sí cumplen sus claves al cerrar');

select throws_ok(
  $$insert into silver.table_cells (cell_id, table_id, page_id, doc_id) values ('c-test', 'tb-no-existe', 'pg-test', 'doc-test')$$,
  '23503',
  null,
  'una celda de una tabla que no existe se rechaza'
);

select throws_ok(
  $$insert into silver.extracted_fields (json_id, source_table, validated_extraction_id) values ('j-test', 'VALIDATED', 'no-existe')$$,
  '23503',
  null,
  'un desglose de un JSON definitivo que no existe se rechaza'
);

select throws_ok(
  $$insert into gold.ifc_inspections (artifact_id, component_id, check_code, result) values ('art-no-existe', 'SHELL', 'SHELL_OD', 'PASS')$$,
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
  'storage.objects tiene RLS: sin políticas, solo entra la clave secreta'
);

select * from finish();
rollback;
