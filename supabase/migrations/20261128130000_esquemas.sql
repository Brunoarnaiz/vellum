-- =====================================================================================
-- Esquemas de datos de vellum y quién puede tocarlos
-- =====================================================================================
-- Cuatro esquemas, el mismo reparto por capas que en GA2MODEL:
--   bronze  documentos recibidos y equipos, tal como llegan y se clasifican
--   silver  lo que se lee de los planos, las versiones del JSON y el historial del motor IFC
--   gold    lo publicado tras los controles: IFC definitivos, inspecciones, comparaciones y deltas
--   ref     catálogos comunes: perfiles de procesado, reglas de inferencia y tablas de norma
-- El esquema ops (colas y controles del orquestador) y sec (usuarios y permisos) llegan en migraciones propias.
--
-- Acceso: ninguno de estos esquemas se expone por la API pública. Solo el worker (conexión de servidor como
-- propietario) y la clave secreta (service_role) leen y escriben. anon y authenticated no tienen permiso; cuando
-- llegue sec, se les darán con políticas RLS por equipo. Todas las tablas nacen con RLS activado y sin políticas.
-- =====================================================================================

create schema if not exists bronze;
create schema if not exists silver;
create schema if not exists gold;
create schema if not exists ref;

comment on schema bronze is 'Bronze: documentos recibidos, equipos y propuestas de clasificación';
comment on schema silver is 'Silver: lo leído de los planos (páginas, regiones, teselas, texto, tablas), las versiones del JSON y el historial del motor IFC';
comment on schema gold is 'Gold: lo publicado tras los controles (IFC definitivos, inspecciones, comparaciones con referencia y deltas entre revisiones)';
comment on schema ref is 'Ref: catálogos comunes (perfiles de procesado, reglas de inferencia, tablas de norma)';

-- Solo service_role, además del propietario. Lo que se cree después en estos esquemas hereda lo mismo.
do $$
declare
  s text;
begin
  foreach s in array array['bronze', 'silver', 'gold', 'ref'] loop
    execute format('revoke all on schema %I from public, anon, authenticated', s);
    execute format('grant usage on schema %I to service_role', s);
    execute format('alter default privileges in schema %I grant all on tables to service_role', s);
    execute format('alter default privileges in schema %I grant all on sequences to service_role', s);
    execute format('alter default privileges in schema %I grant execute on functions to service_role', s);
    execute format('alter default privileges in schema %I revoke all on tables from public, anon, authenticated', s);
    execute format('alter default privileges in schema %I revoke execute on functions from public, anon, authenticated', s);
  end loop;
end
$$;
