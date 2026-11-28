-- =====================================================================================
-- Fase 06 · Revisión: delta entre revisiones
-- =====================================================================================
-- Origen: GA2MODEL 0402 (gold.revision_diffs).
--   gold.revision_diffs   1 fila = comparación semántica y 3D entre la revisión anterior y la actual de un equipo
-- Los cambios del ingeniero (silver.modified_extractions) y las preguntas (silver.review_questions) van con el JSON,
-- en la migración de las fases 02 y 03, porque las versiones del JSON los necesitan antes.
-- Cambios respecto a Databricks: artifact_id y previous_artifact_id apuntan a silver.ifc_artifacts con clave foránea
-- de verdad; los *_json van en jsonb; compared_at pasa a timestamptz.
-- =====================================================================================

create table if not exists gold.revision_diffs (
  diff_id              text not null,
  artifact_id          text not null,
  previous_artifact_id text,
  equipment_id         text,
  tag                  text not null,
  rev_from             text not null,
  rev_to               text not null,
  has_changes          boolean not null,
  n_root_causes        integer not null,
  n_changes_total      integer not null,
  n_pending            integer not null,
  n_administrative     integer not null,
  headline             text,
  diff_ifc_uri         text,
  bcf_uri              text,
  changes_json         jsonb,
  ifc_diff_json        jsonb,
  summary_json         jsonb,
  compared_at          timestamptz not null,
  constraint pk_revision_diffs primary key (diff_id),
  constraint fk_revision_diffs_artifact_id foreign key (artifact_id) references silver.ifc_artifacts (artifact_id),
  constraint fk_revision_diffs_previous_artifact_id foreign key (previous_artifact_id) references silver.ifc_artifacts (artifact_id),
  constraint fk_revision_diffs_equipment_id foreign key (equipment_id) references bronze.equipment (equipment_id)
);
create index if not exists ix_revision_diffs_tag_rev_to on gold.revision_diffs (tag, rev_to);
create index if not exists ix_revision_diffs_artifact_id on gold.revision_diffs (artifact_id);
create index if not exists ix_revision_diffs_previous_artifact_id on gold.revision_diffs (previous_artifact_id);
create index if not exists ix_revision_diffs_equipment_id on gold.revision_diffs (equipment_id);

comment on table gold.revision_diffs is '1 fila = comparación semántica y 3D entre la revisión anterior y la actual de un equipo: cambios por causa raíz, resumen ejecutivo, IFC coloreado y BCF.';
comment on column gold.revision_diffs.diff_id is 'ID determinista de la comparación entre revisiones';
comment on column gold.revision_diffs.artifact_id is 'IFC de la revisión actual → silver.ifc_artifacts';
comment on column gold.revision_diffs.previous_artifact_id is 'IFC de la revisión anterior, si existe → silver.ifc_artifacts';
comment on column gold.revision_diffs.equipment_id is 'Equipo → bronze.equipment. Lo usará RLS para filtrar por equipo';
comment on column gold.revision_diffs.tag is 'TAG normalizado del equipo';
comment on column gold.revision_diffs.rev_from is 'Revisión anterior (p. ej. 1)';
comment on column gold.revision_diffs.rev_to is 'Revisión actual (p. ej. 2)';
comment on column gold.revision_diffs.has_changes is 'True si hay cambios de ingeniería confirmados';
comment on column gold.revision_diffs.n_root_causes is 'Número de cambios por causa raíz';
comment on column gold.revision_diffs.n_changes_total is 'Total de cambios, incluidos los derivados';
comment on column gold.revision_diffs.n_pending is 'Cambios pendientes de confirmar por baja confianza';
comment on column gold.revision_diffs.n_administrative is 'Cambios administrativos (cajetín, fechas, firmas)';
comment on column gold.revision_diffs.headline is 'Resumen ejecutivo de una línea';
comment on column gold.revision_diffs.diff_ifc_uri is 'Ruta en Storage (bucket ifc) del model_diff.ifc coloreado (verde, ámbar y rojo fantasma)';
comment on column gold.revision_diffs.bcf_uri is 'Ruta en Storage (bucket reports) del changes.bcf, con una cámara por cambio';
comment on column gold.revision_diffs.changes_json is 'Delta de revisión completo (RevisionDelta)';
comment on column gold.revision_diffs.ifc_diff_json is 'Diff geométrico y de propiedades IFC↔IFC por GlobalId';
comment on column gold.revision_diffs.summary_json is 'Resumen ejecutivo (ExecutiveSummary) con disciplinas y horas estimadas';
comment on column gold.revision_diffs.compared_at is 'Momento de la comparación';

alter table gold.revision_diffs enable row level security;
