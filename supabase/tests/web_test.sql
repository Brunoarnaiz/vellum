-- Pruebas de la migración web: el bucket ifc para el visor y registrar_subida (Edge Function documents-upload).
-- Se ejecutan con `supabase test db`. Todo va dentro de una transacción que se deshace al final.
begin;

create extension if not exists pgtap with schema extensions;

select plan(16);

-- ---------------------------------------------------------------- datos: ana ve X-1 (EXAMPLE), bea solo lo suyo
insert into auth.users (id, email) values
  ('00000000-0000-0000-0000-0000000000a1', 'ana@x.es'),
  ('00000000-0000-0000-0000-0000000000b1', 'bea@x.es');
insert into public.equipment (equipment_id, tag) values ('eX-1', 'X-1'), ('eZ-3', 'Z-3');
insert into public.plan_acl (doc_family_id, equipment_id, visibility, owner_id) values
  ('fX-GA', 'eX-1', 'EXAMPLE', null),
  ('fZ-GA', 'eZ-3', 'PRIVATE', '00000000-0000-0000-0000-0000000000a1');
insert into public.documents (doc_id, doc_family_id, equipment_id, tag, rev, is_latest, storage_path, content_sha256, file_name) values
  ('dX1', 'fX-GA', 'eX-1', 'X-1', 1, true, 'datos_reto/X-1/GAD_X-1_rev1.pdf', 'sha-x1', 'GAD_X-1_rev1.pdf'),
  ('dZ1', 'fZ-GA', 'eZ-3', 'Z-3', 1, true, 'uploads/ana/GAD_Z-3.pdf', 'sha-z1', 'GAD_Z-3.pdf');
insert into public.ifc_artifacts (artifact_id, equipment_id, snapshot_id, tag, rev, uri, sha256, ifc_schema, compiler_version, status, created_at) values
  ('aX', 'eX-1', 'sX', 'X-1', '1', 'sX/aX/model.ifc', 'h', 'IFC4', 'v1', 'DRAFT', now()),
  ('aZ', 'eZ-3', 'sZ', 'Z-3', '1', 'sZ/aZ/model.ifc', 'h', 'IFC4', 'v1', 'DRAFT', now());

-- ---------------------------------------------------------------- permisos de registrar_subida
select ok(
  has_function_privilege('service_role', 'public.registrar_subida(jsonb, jsonb, text[], uuid, text)', 'EXECUTE'),
  'service_role ejecuta registrar_subida'
);
select ok(
  not has_function_privilege('anon', 'public.registrar_subida(jsonb, jsonb, text[], uuid, text)', 'EXECUTE')
  and not has_function_privilege('authenticated', 'public.registrar_subida(jsonb, jsonb, text[], uuid, text)', 'EXECUTE')
  and not has_function_privilege('public', 'public.registrar_subida(jsonb, jsonb, text[], uuid, text)', 'EXECUTE'),
  'ni anon, ni authenticated, ni public ejecutan registrar_subida: la web no escribe'
);

-- ---------------------------------------------------------------- bucket ifc: por equipo visible
set local role authenticated;
select set_config('request.jwt.claims', '{"sub": "00000000-0000-0000-0000-0000000000b1"}', true);
select ok(sec.puede_ver_fichero('ifc', 'sX/aX/model.ifc'), 'bea baja el IFC de un equipo de ejemplo');
select ok(sec.puede_ver_fichero('ifc', 'sX/aX/model_diff.ifc'), 'y su IFC de cambios, en la misma carpeta');
select ok(not sec.puede_ver_fichero('ifc', 'sZ/aZ/model.ifc'), 'bea no baja el IFC de un equipo privado de ana');
select ok(not sec.puede_ver_fichero('ifc', 'sX/desconocido/model.ifc'), 'un artefacto que no existe no se firma');
select set_config('request.jwt.claims', '{"sub": "00000000-0000-0000-0000-0000000000a1"}', true);
select ok(sec.puede_ver_fichero('ifc', 'sZ/aZ/model.ifc'), 'ana baja el IFC de su equipo privado');
reset role;

select ok(
  exists (select 1 from pg_policies where schemaname = 'storage' and tablename = 'objects'
                                      and policyname = 'sec: ficheros de planos visibles' and qual like '%ifc%'),
  'la política de Storage incluye el bucket ifc'
);

-- ---------------------------------------------------------------- registrar_subida: plano nuevo
set local role service_role;
select is(
  public.registrar_subida(
    '{"doc_id": "dN1", "doc_family_id": "fN", "equipment_id": "eN-9", "tag": "n-9", "rev": 1, "is_latest": true,
      "storage_path": "uploads/planos/nuevos/N-9/u/GAD_N-9_rev1.pdf", "content_sha256": "sha-n1", "file_name": "GAD_N-9_rev1.pdf",
      "source_area": "UPLOAD", "lineage_source": "DASHBOARD", "ingest_status": "UPLOADED", "uploaded_at": "2026-11-29T10:00:00Z"}'::jsonb,
    '[]'::jsonb, '{}', '00000000-0000-0000-0000-0000000000b1', 'subir plano · bea@x.es')->>'doc_id',
  'dN1',
  'un plano nuevo se registra y devuelve su fila'
);
select is((select tag from public.equipment where equipment_id = 'eN-9'), 'N-9', 'con su equipo nuevo (TAG en mayúsculas)');
select results_eq(
  $$select visibility, owner_id from public.plan_acl where doc_family_id = 'fN'$$,
  $$values ('PRIVATE'::text, '00000000-0000-0000-0000-0000000000b1'::uuid)$$,
  'y su plano PRIVATE de quien lo sube'
);

select throws_like(
  $$select public.registrar_subida('{"doc_id": "dN2", "doc_family_id": "fN2", "storage_path": "uploads/x.pdf", "content_sha256": "sha-n1"}'::jsonb,
                                   '[]'::jsonb, '{}', null, 'prueba')$$,
  '%DUPLICADO%',
  'el mismo contenido no entra dos veces'
);

-- ---------------------------------------------------------------- registrar_subida: revisión
select throws_like(
  $$select public.registrar_subida('{"doc_id": "dX2", "doc_family_id": "fX-GA", "equipment_id": "eX-1", "rev": 2,
                                     "storage_path": "uploads/planos/fX-GA/rev2/u/GAD_X-1_rev2.pdf", "content_sha256": "sha-x2"}'::jsonb,
                                   '[]'::jsonb, '{}', null, 'prueba')$$,
  '%PLANO_CAMBIADO%',
  'una revisión planificada con otra familia (aquí, vacía) no entra'
);

select is(
  public.registrar_subida(
    '{"doc_id": "dX2", "doc_family_id": "fX-GA", "equipment_id": "eX-1", "tag": "X-1", "rev": 2, "is_latest": true,
      "supersedes_doc_id": "dX1", "revision_of_doc_id": "dX1", "lineage_source": "DASHBOARD",
      "storage_path": "uploads/planos/fX-GA/rev2/u/GAD_X-1_rev2.pdf", "content_sha256": "sha-x2", "file_name": "GAD_X-1_rev2.pdf"}'::jsonb,
    '[{"doc_id": "dX1", "is_latest": false, "supersedes_doc_id": null, "revision_of_doc_id": null,
       "doc_family_id": "fX-GA", "lineage_source": null, "rev": 1}]'::jsonb,
    '{dX1}', null, 'subir revisión · ana@x.es')->>'supersedes_doc_id',
  'dX1',
  'la revisión entra y sustituye a la anterior'
);
select is((select is_latest from public.documents where doc_id = 'dX1'), false, 'la anterior deja de ser la vigente');
select is((select visibility from public.plan_acl where doc_family_id = 'fX-GA'), 'EXAMPLE', 'y el plano conserva su acceso');
reset role;

select * from finish();
rollback;
