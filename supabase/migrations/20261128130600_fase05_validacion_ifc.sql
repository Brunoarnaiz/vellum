-- =====================================================================================
-- Fase 05 · Validación del IFC: resultados de los controles y publicación
-- =====================================================================================
-- Origen: GA2MODEL 0401 (gold.ifc_inspections, gold.reference_comparisons) y 0404 (gold.ifc_models).
--   gold.ifc_inspections        G10 · 1 fila = una comprobación geométrica del inspector sobre la malla del IFC
--   gold.reference_comparisons  G11 · 1 fila = la comparación del IFC con el de referencia
--   gold.ifc_models             publicación · como mucho un IFC vigente por equipo y revisión
-- G08 (esquema) y G09 (IDS) se guardan en silver.ifc_artifacts (schema_valid, ids_valid). La traza de cada control
-- por ejecución (ops.execution_gates) llega con la migración de ops.
-- Cambios respecto a Databricks: artifact_id apunta a silver.ifc_artifacts con clave foránea de verdad; metrics
-- (MAP) va en jsonb; las fechas ISO guardadas como texto pasan a timestamptz.
-- =====================================================================================

-- ---------------------------------------------------------------- gold.ifc_inspections (G10)
create table if not exists gold.ifc_inspections (
  artifact_id    text not null,
  equipment_id   text,
  component_id   text not null,
  check_code     text not null,
  expected_value double precision,
  measured_value double precision,
  unit           text,
  error_abs      double precision,
  tolerance      double precision,
  result         text not null,
  method         text,
  inspected_at   timestamptz,
  constraint pk_ifc_inspections primary key (artifact_id, component_id, check_code),
  constraint fk_ifc_inspections_artifact_id foreign key (artifact_id) references silver.ifc_artifacts (artifact_id),
  constraint fk_ifc_inspections_equipment_id foreign key (equipment_id) references bronze.equipment (equipment_id)
);
create index if not exists ix_ifc_inspections_equipment_id on gold.ifc_inspections (equipment_id);
create index if not exists ix_ifc_inspections_result on gold.ifc_inspections (artifact_id, result);

comment on table gold.ifc_inspections is 'G10 · 1 fila = una comprobación geométrica de ida y vuelta del inspector sobre el IFC materializado.';
comment on column gold.ifc_inspections.artifact_id is 'IFC inspeccionado → silver.ifc_artifacts';
comment on column gold.ifc_inspections.equipment_id is 'Equipo → bronze.equipment. Lo usará RLS para filtrar por equipo';
comment on column gold.ifc_inspections.component_id is 'Clave estable del componente (ROOT, SHELL, SKIRT, NOZZLE:N1…)';
comment on column gold.ifc_inspections.check_code is 'Código de medición: UNIT_SCALE, SHELL_OD, TL_TL, SKIRT_HEIGHT, BASE_RING_OD, NOZZLE_XYZ_ERR, NOZZLE_DIR_ERR, FLANGE_OD…';
comment on column gold.ifc_inspections.expected_value is 'Valor esperado según el JSON definitivo';
comment on column gold.ifc_inspections.measured_value is 'Valor medido sobre la malla real del IFC';
comment on column gold.ifc_inspections.unit is 'Unidad de la medición (mm, deg, m/unit)';
comment on column gold.ifc_inspections.error_abs is 'Error absoluto medido';
comment on column gold.ifc_inspections.tolerance is 'Tolerancia aplicada';
comment on column gold.ifc_inspections.result is 'PASS · FAIL · UNKNOWN';
comment on column gold.ifc_inspections.method is 'Método de medición (trimesh_world_mm, ifc_port_placement, ifc_unit_assignment)';
comment on column gold.ifc_inspections.inspected_at is 'Momento de la inspección';

-- ---------------------------------------------------------------- gold.reference_comparisons (G11)
create table if not exists gold.reference_comparisons (
  artifact_id   text not null,
  equipment_id  text,
  reference_uri text,
  status        text not null,
  metrics       jsonb,
  notes         text,
  compared_at   timestamptz,
  constraint pk_reference_comparisons primary key (artifact_id),
  constraint fk_reference_comparisons_artifact_id foreign key (artifact_id) references silver.ifc_artifacts (artifact_id),
  constraint fk_reference_comparisons_equipment_id foreign key (equipment_id) references bronze.equipment (equipment_id)
);
create index if not exists ix_reference_comparisons_equipment_id on gold.reference_comparisons (equipment_id);

comment on table gold.reference_comparisons is 'G11 · 1 fila = resultado de la comparación por malla frente al IFC de referencia del equipo.';
comment on column gold.reference_comparisons.artifact_id is 'IFC comparado → silver.ifc_artifacts';
comment on column gold.reference_comparisons.equipment_id is 'Equipo → bronze.equipment. Lo usará RLS para filtrar por equipo';
comment on column gold.reference_comparisons.reference_uri is 'Ruta del IFC de referencia, si existe';
comment on column gold.reference_comparisons.status is 'PASS · FAIL · SKIPPED_REFERENCE_UNAVAILABLE · REFERENCE_INCOMPATIBLE · REFERENCE_UNREADABLE';
comment on column gold.reference_comparisons.metrics is 'Métricas frente a la referencia, nombre → número (score, chamfer_mean_mm, iou, nozzle_pos_mean_mm…)';
comment on column gold.reference_comparisons.notes is 'Diagnóstico o motivo de incompatibilidad u omisión';
comment on column gold.reference_comparisons.compared_at is 'Momento de la comparación';

-- ---------------------------------------------------------------- gold.ifc_models (publicación)
create table if not exists gold.ifc_models (
  artifact_id      text not null,
  equipment_id     text not null,
  snapshot_id      text not null,
  extraction_id    text,
  tag              text not null,
  rev              text not null,
  uri              text not null,
  sha256           text not null,
  ifc_schema       text not null,
  compiler_version text not null,
  schema_valid     boolean,
  ids_valid        boolean,
  status           text not null,
  created_at       timestamptz not null,
  constraint pk_ifc_models primary key (equipment_id, rev),
  constraint fk_ifc_models_artifact_id foreign key (artifact_id) references silver.ifc_artifacts (artifact_id),
  constraint fk_ifc_models_equipment_id foreign key (equipment_id) references bronze.equipment (equipment_id)
);
create index if not exists ix_ifc_models_tag_rev on gold.ifc_models (tag, rev);
create index if not exists ix_ifc_models_artifact_id on gold.ifc_models (artifact_id);

comment on table gold.ifc_models is 'IFC definitivo: como máximo una fila por equipo y revisión. Se publica desde silver.ifc_artifacts solo si pasa G08, G09 y G10, y G11 o no hay referencia comparable.';
comment on column gold.ifc_models.artifact_id is 'Compilación publicada → silver.ifc_artifacts';
comment on column gold.ifc_models.equipment_id is 'Equipo → bronze.equipment. Lo usará RLS para filtrar por equipo';
comment on column gold.ifc_models.snapshot_id is 'Versión del JSON compilada (json_id: validated_extraction_id o modification_id)';
comment on column gold.ifc_models.extraction_id is 'JSON definitivo de origen (validated_extraction_id) o el JSON crudo en compilaciones antiguas';
comment on column gold.ifc_models.tag is 'TAG normalizado del equipo (p. ej. KX-C-0003)';
comment on column gold.ifc_models.rev is 'Revisión de ingeniería del equipo';
comment on column gold.ifc_models.uri is 'Ruta del fichero model.ifc en Storage (bucket ifc)';
comment on column gold.ifc_models.sha256 is 'Hash SHA-256 del fichero IFC';
comment on column gold.ifc_models.ifc_schema is 'Esquema IFC: IFC4 o IFC4X3';
comment on column gold.ifc_models.compiler_version is 'Versión del motor IFC';
comment on column gold.ifc_models.schema_valid is 'G08: true si la validación de esquema pasa con 0 errores';
comment on column gold.ifc_models.ids_valid is 'G09: true si cumple las reglas IDS';
comment on column gold.ifc_models.status is 'Estado de la compilación publicada (VALIDATED)';
comment on column gold.ifc_models.created_at is 'Momento de compilación';

alter table gold.ifc_inspections enable row level security;
alter table gold.reference_comparisons enable row level security;
alter table gold.ifc_models enable row level security;
