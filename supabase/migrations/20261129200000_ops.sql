-- =====================================================================================
-- Vellum · ops: la cola del worker
-- =====================================================================================
-- Una fila de ops.jobs = una orden del worker para una etapa: preprocesar los PDF de un equipo (fase 01), clasificarlo
-- (fase 01), extraer una revisión de su GA (fase 02), resolver una extracción (fase 03) o compilar una versión del
-- JSON hasta ifc_models (fases 04–06). La escribe y la consume el worker Python (vellum.core.orquestador.worker); la
-- web no la ve.
--
-- Sustituye a ops.extraction_jobs, ops.extraction_attempts y ops.ifc_jobs de hack-tc03 con una sola tabla y el mismo
-- patrón: estados, reserva con lease, reintentos con espera creciente, DEAD_LETTER y una huella que no deja encolar
-- dos veces lo mismo. Las órdenes de extracción llevan el job_id que calcula la fase 02 (el de extractions.job_id).
--
-- Disparo: los cambios en documents, equipment, extractions, validated_extractions y modified_extractions avisan con
-- NOTIFY vellum_worker; el worker, que escucha (LISTEN), planifica en el momento en vez de esperar a la siguiente
-- vuelta. Sin conexión que escuche (pooler en modo transacción), el worker sigue planificando cada pocos segundos.
-- =====================================================================================

create schema if not exists ops;
comment on schema ops is 'Colas del worker: órdenes (jobs) e intentos (job_attempts). Solo el worker y service_role';

revoke all on schema ops from public, anon, authenticated;
grant usage on schema ops to service_role;
alter default privileges in schema ops revoke all on tables from public, anon, authenticated;
alter default privileges in schema ops revoke execute on functions from public, anon, authenticated;

-- =====================================================================================
-- ops.jobs · una orden de una etapa
-- =====================================================================================

create table if not exists ops.jobs (
  job_id             text not null,
  stage              text not null,
  stage_order        smallint not null,
  subject            text not null,
  lock_key           text not null,
  tag                text,
  rev                text,
  equipment_id       text,
  seq                integer not null default 0,
  input_fingerprint  text not null,
  payload            jsonb,
  status             text not null default 'PENDING',
  priority           integer not null default 0,
  attempt_count      integer not null default 0,
  max_attempts       integer not null default 3,
  next_attempt_at    timestamptz,
  locked_by          text,
  lease_until        timestamptz,
  last_error_type    text,
  last_error_detail  text,
  result             jsonb,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now(),
  started_at         timestamptz,
  finished_at        timestamptz,
  constraint pk_jobs primary key (job_id),
  constraint ck_jobs_stage check (stage in ('PREPROCESS', 'CLASSIFY', 'EXTRACT', 'INFER', 'IFC')),
  constraint ck_jobs_status check (status in ('PENDING', 'RUNNING', 'SUCCEEDED', 'RETRY_WAIT', 'DEAD_LETTER',
                                              'CANCELLED'))
);

-- lo que reserva el worker: por etapa y, dentro de cada una, por prioridad y revisión
create index if not exists ix_jobs_reserva on ops.jobs (stage_order, priority desc, seq, created_at)
  where status in ('PENDING', 'RETRY_WAIT', 'RUNNING');
-- una sola orden en marcha por equipo
create index if not exists ix_jobs_en_marcha on ops.jobs (lock_key) where status = 'RUNNING';
create index if not exists ix_jobs_tag on ops.jobs (tag);
create index if not exists ix_jobs_stage_status on ops.jobs (stage, status);

alter table ops.jobs enable row level security;
revoke all on ops.jobs from public, anon, authenticated;
grant all on ops.jobs to service_role;

comment on table ops.jobs is 'Una orden del worker para una etapa: «haz esto con estas entradas». La misma huella no se encola dos veces; unas entradas nuevas (otro documento, otra versión del extractor o del motor IFC) dan otra orden';
comment on column ops.jobs.job_id is 'Identificador de la orden. EXTRACT: el job_id de la fase 02 (extractions.job_id). IFC: uuid5 del ifc_job_id del tramo IFC y la referencia del equipo. El resto: uuid5 de la etapa y la huella';
comment on column ops.jobs.stage is 'PREPROCESS (fase 01: PDF → silver) · CLASSIFY (fase 01: equipment) · EXTRACT (fase 02: extractions) · INFER (fase 03: validated_extractions) · IFC (fases 04–06: ifc_artifacts → ifc_models)';
comment on column ops.jobs.stage_order is 'Orden de la etapa en la cadena (1 PREPROCESS … 5 IFC): el worker reserva antes las de las primeras etapas';
comment on column ops.jobs.subject is 'Sobre qué trabaja: el TAG (PREPROCESS, CLASSIFY), «TAG revN» (EXTRACT), el extraction_id (INFER) o el json_id (IFC)';
comment on column ops.jobs.lock_key is 'Clave de exclusión (el TAG): dos órdenes con la misma clave no corren a la vez, así las revisiones de un equipo van en orden';
comment on column ops.jobs.seq is 'Orden dentro de la etapa: la revisión (la anterior se compila antes que la siguiente)';
comment on column ops.jobs.input_fingerprint is 'Huella de las entradas (documentos, versiones, hashes): de ahí sale job_id';
comment on column ops.jobs.payload is 'Lo que el planificador sabía al encolar (documentos, ids, versión del motor). El worker vuelve a comprobar que la orden sigue pendiente antes de ejecutarla: si no, CANCELLED';
comment on column ops.jobs.status is 'PENDING · RUNNING · SUCCEEDED · RETRY_WAIT (falló; se reintenta en next_attempt_at) · DEAD_LETTER (agotó intentos o el fallo no se arregla reintentando) · CANCELLED (ya no hacía falta)';
comment on column ops.jobs.attempt_count is 'Intentos empezados (también los que se perdieron porque el worker murió)';
comment on column ops.jobs.max_attempts is 'Máximo de intentos antes de DEAD_LETTER';
comment on column ops.jobs.next_attempt_at is 'Cuándo puede reintentarse (RETRY_WAIT): espera creciente, 30 s × 4^(intento − 1) por defecto';
comment on column ops.jobs.locked_by is 'Worker que la tiene reservada. Solo ese worker puede terminarla';
comment on column ops.jobs.lease_until is 'Hasta cuándo dura la reserva (el worker la renueva mientras trabaja): si caduca, otro worker la retoma';
comment on column ops.jobs.last_error_type is 'TRANSIENT (red, base de datos) · ERROR · LEASE_EXPIRED · los de cada etapa (PREPROCESS_FAILED, los de extractions y los de ops.ifc_jobs: NOT_FOUND, HASH_MISMATCH, INVALID_JSON, IFC_INVALID)';
comment on column ops.jobs.result is 'Resumen al terminar: ids que escribió (extraction_id, validated_extraction_id, artifact_id…), avisos y la cola de la salida';

-- =====================================================================================
-- ops.job_attempts · un intento de una orden
-- =====================================================================================

create table if not exists ops.job_attempts (
  attempt_id    text not null,
  job_id        text not null,
  attempt       integer not null,
  worker        text,
  status        text not null default 'RUNNING',
  error_type    text,
  error_detail  text,
  started_at    timestamptz not null default now(),
  finished_at   timestamptz,
  constraint pk_job_attempts primary key (attempt_id),
  constraint fk_job_attempts_job_id foreign key (job_id) references ops.jobs (job_id) on delete cascade,
  constraint ck_job_attempts_status check (status in ('RUNNING', 'SUCCEEDED', 'FAILED', 'CANCELLED', 'LOST'))
);
create index if not exists ix_job_attempts_job_id on ops.job_attempts (job_id);

alter table ops.job_attempts enable row level security;
revoke all on ops.job_attempts from public, anon, authenticated;
grant all on ops.job_attempts to service_role;

comment on table ops.job_attempts is 'Un intento de una orden de ops.jobs: quién, cuándo y cómo acabó';
comment on column ops.job_attempts.attempt_id is '<job_id>:<intento>';
comment on column ops.job_attempts.status is 'RUNNING · SUCCEEDED · FAILED · CANCELLED · LOST (el worker murió o perdió la reserva)';

-- extractions ya apuntaba a la cola de hack-tc03
comment on column public.extractions.job_id is 'Orden que la produjo → ops.jobs (etapa EXTRACT; el mismo job_id que calcula la fase 02). Sin clave foránea: una extracción lanzada a mano no pasa por la cola';
comment on column public.extractions.attempt_id is 'Intento que la produjo → ops.job_attempts (vacío si se lanzó a mano)';

-- =====================================================================================
-- Disparo: NOTIFY vellum_worker cuando cambia algo que puede dar trabajo
-- =====================================================================================

create or replace function ops.avisar_worker()
returns trigger
language plpgsql
security invoker
set search_path = ''
as $$
begin
  perform pg_notify('vellum_worker', tg_table_name);
  return null;
end
$$;
comment on function ops.avisar_worker() is 'Trigger por sentencia: avisa al worker (canal vellum_worker, con el nombre de la tabla) de que hay algo nuevo que planificar';
revoke all on function ops.avisar_worker() from public, anon, authenticated;

do $$
declare
  t text;
begin
  foreach t in array array['documents', 'equipment', 'extractions', 'validated_extractions', 'modified_extractions']
  loop
    execute format('drop trigger if exists ops_avisar_worker on public.%I', t);
    execute format('create trigger ops_avisar_worker after insert or update on public.%I '
                   'for each statement execute function ops.avisar_worker()', t);
  end loop;
end
$$;
