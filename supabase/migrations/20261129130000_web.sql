-- =====================================================================================
-- Vellum · web: lo que necesita el dashboard (apps/web) además de sec
-- =====================================================================================
-- 1. El visor 3D baja los IFC del motor (bucket ifc, clave <snapshot_id>/<artifact_id>/model.ifc o model_diff.ifc)
--    de los equipos que el usuario ve. Hasta ahora ese bucket solo lo leían los ADMIN.
-- 2. registrar_subida: lo que escribe la Edge Function documents-upload al confirmar «subir revisión» o «subir plano»
--    (el documento nuevo, su equipo y la fila de acceso de su plano si son nuevos, y el linaje de las revisiones que
--    cambian), todo en una transacción. La planificación (qué revisión, qué clave, qué cambia) la hace la función en
--    TypeScript, port de fase01_ingesta/revisiones.py; aquí solo se comprueba, con cerrojo, que nada ha cambiado desde
--    que se planificó: ni otro documento con el mismo contenido, ni otra revisión en el mismo plano.
--    Solo la ejecuta service_role: la web sigue sin escribir en ninguna tabla.
-- =====================================================================================

-- ---------------------------------------------------------------- 1. ficheros del bucket ifc

create or replace function sec.puede_ver_fichero(p_bucket text, p_name text)
returns boolean
language sql stable security definer set search_path = ''
as $$
  select case p_bucket
    when 'documents' then exists (select 1 from public.documents d
                                  where d.storage_path = p_name and d.doc_family_id in (select sec.planos_visibles()))
    when 'pages' then split_part(p_name, '/', 2) in (select sec.docs_visibles())
    when 'ifc' then exists (select 1 from public.ifc_artifacts a
                            where a.artifact_id = split_part(p_name, '/', 2)
                              and a.equipment_id in (select sec.equipos_visibles()))
    else (select sec.is_admin())
  end
$$;
comment on function sec.puede_ver_fichero(text, text) is 'true si el usuario de la sesión puede bajar el fichero: el PDF de un plano visible (bucket documents), las imágenes de sus páginas (bucket pages, <versión>/<doc_id>/…) o el IFC del motor de un equipo visible (bucket ifc, <snapshot_id>/<artifact_id>/…). El resto de buckets, de momento solo ADMIN';

drop policy if exists "sec: ficheros de planos visibles" on storage.objects;
create policy "sec: ficheros de planos visibles" on storage.objects for select to authenticated
  using (bucket_id in ('documents', 'pages', 'ifc') and sec.puede_ver_fichero(bucket_id, name));

-- ---------------------------------------------------------------- 2. registrar_subida

create or replace function public.registrar_subida(
  p_documento jsonb,
  p_cambios   jsonb,
  p_familia   text[],
  p_owner     uuid,
  p_set_by    text
)
returns jsonb
language plpgsql
security invoker
set search_path = ''
as $$
declare
  v_doc    text := p_documento->>'doc_id';
  v_fam    text := p_documento->>'doc_family_id';
  v_sha    text := p_documento->>'content_sha256';
  v_equipo text := p_documento->>'equipment_id';
  v_dup    record;
  v_ahora  text[];
begin
  if v_doc is null or v_fam is null or v_sha is null or p_documento->>'storage_path' is null then
    raise exception using errcode = '22023', message = 'registrar_subida: faltan doc_id, doc_family_id, content_sha256 o storage_path';
  end if;

  -- Una subida a la vez por plano y por contenido (dos pestañas que suben lo mismo, dos revisiones a la vez)
  perform pg_advisory_xact_lock(hashtextextended('vellum.plano:' || v_fam, 0));
  perform pg_advisory_xact_lock(hashtextextended('vellum.sha:' || v_sha, 0));

  select d.doc_id, d.file_name into v_dup from public.documents d where d.content_sha256 = v_sha limit 1;
  if found then
    raise exception using errcode = 'P0001', message = 'DUPLICADO', detail = v_dup.doc_id;
  end if;

  select coalesce(array_agg(d.doc_id order by d.doc_id), '{}') into v_ahora
  from public.documents d
  where d.doc_family_id = v_fam and coalesce(d.ingest_status, '') <> 'DUPLICATE';
  if v_ahora is distinct from (select coalesce(array_agg(x order by x), '{}') from unnest(coalesce(p_familia, '{}')) x) then
    raise exception using errcode = 'P0001', message = 'PLANO_CAMBIADO', detail = v_fam;
  end if;

  -- documents.equipment_id y documents.doc_family_id son claves foráneas: primero el equipo y la fila de acceso
  if v_equipo is not null then
    insert into public.equipment (equipment_id, tag, created_at)
    values (v_equipo, nullif(upper(coalesce(p_documento->>'tag', '')), ''), now())
    on conflict (equipment_id) do nothing;
  end if;
  insert into public.plan_acl (doc_family_id, equipment_id, visibility, owner_id, set_by, updated_at)
  values (v_fam, v_equipo, 'PRIVATE', p_owner, p_set_by, now())
  on conflict (doc_family_id) do nothing;

  insert into public.documents
  select * from jsonb_populate_record(null::public.documents, p_documento);

  update public.documents d
     set is_latest          = c.is_latest,
         supersedes_doc_id  = c.supersedes_doc_id,
         revision_of_doc_id = c.revision_of_doc_id,
         doc_family_id      = c.doc_family_id,
         lineage_source     = c.lineage_source,
         rev                = c.rev
    from jsonb_to_recordset(coalesce(p_cambios, '[]'::jsonb)) as c(
           doc_id text, is_latest boolean, supersedes_doc_id text, revision_of_doc_id text,
           doc_family_id text, lineage_source text, rev integer)
   where d.doc_id = c.doc_id and d.doc_id <> v_doc;

  return (select to_jsonb(d) from public.documents d where d.doc_id = v_doc);
end
$$;
comment on function public.registrar_subida(jsonb, jsonb, text[], uuid, text) is 'Escribe una subida de la web (Edge Function documents-upload) en una transacción: documento nuevo, su equipo y la fila de acceso de su plano si faltan (PRIVATE de p_owner), y el linaje de las revisiones que cambian. Falla con DUPLICADO si ya hay un documento con ese contenido y con PLANO_CAMBIADO si el plano ya no tiene los documentos p_familia con los que se planificó. Solo service_role';

revoke all on function public.registrar_subida(jsonb, jsonb, text[], uuid, text) from public, anon, authenticated;
grant execute on function public.registrar_subida(jsonb, jsonb, text[], uuid, text) to service_role;
