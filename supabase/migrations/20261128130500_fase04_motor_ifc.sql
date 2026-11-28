-- =====================================================================================
-- Fase 04 · Motor IFC: el JSON definitivo desglosado (extracted_fields) por un lado y el IFC por otro
-- =====================================================================================
-- Origen: GA2MODEL 0201 + 0302 + 0303 (silver.extracted_fields), 0404 (silver.ifc_artifacts) y 0401
-- (gold.ifc_component_map), en su estado final.
--   silver.extracted_fields   1 fila = una versión del JSON desglosada; fields lleva un elemento por campo
--   silver.ifc_artifacts      1 fila = una compilación del motor IFC, también las DRAFT y REJECTED
--   gold.ifc_component_map    1 fila = un componente del IFC con su GlobalId y su puerto
-- Cambios respecto a Databricks:
--   · gold.ifc_artifacts desaparece: era una copia de silver.ifc_artifacts que la 0404 dejó por compatibilidad.
--     Todo lo que apuntaba a ella apunta ahora a silver.ifc_artifacts, con clave foránea de verdad.
--   · fields (ARRAY<STRUCT>) va en jsonb; las fechas ISO guardadas como texto pasan a timestamptz.
--   · rev se queda en texto en las tablas del IFC, como en el original.
-- =====================================================================================

-- ---------------------------------------------------------------- silver.extracted_fields
create table if not exists silver.extracted_fields (
  json_id                 text not null,
  source_table            text not null,
  validated_extraction_id text not null,
  modification_id         text,
  equipment_id            text,
  tag                     text,
  rev                     integer,
  json_sha256             text,
  n_fields                integer,
  created_at              timestamptz,
  fields                  jsonb,
  constraint pk_extracted_fields primary key (json_id),
  constraint ck_extracted_fields_source_table check (source_table in ('VALIDATED', 'MODIFIED')),
  constraint fk_extracted_fields_validated_extraction_id foreign key (validated_extraction_id)
    references silver.validated_extractions (validated_extraction_id),
  constraint fk_extracted_fields_modification_id foreign key (modification_id)
    references silver.modified_extractions (modification_id),
  constraint fk_extracted_fields_equipment_id foreign key (equipment_id) references bronze.equipment (equipment_id)
);
create index if not exists ix_extracted_fields_tag_rev on silver.extracted_fields (tag, rev);
create index if not exists ix_extracted_fields_validated on silver.extracted_fields (validated_extraction_id);
create index if not exists ix_extracted_fields_modification_id on silver.extracted_fields (modification_id);
create index if not exists ix_extracted_fields_equipment_id on silver.extracted_fields (equipment_id);
-- Búsquedas dentro de fields sin desplegar la tabla (fields @> '[{"entity_key": "N3"}]')
create index if not exists ix_extracted_fields_fields on silver.extracted_fields using gin (fields jsonb_path_ops);

comment on table silver.extracted_fields is '1 fila = una versión del JSON desglosada (json_id), con sus campos en fields: un elemento por campo con su valor, su unidad y la evidencia. Se genera al escribir cada versión de validated_extractions y modified_extractions; las filas no se actualizan. No la lee el motor IFC: la leen el asistente (busca campos en su versión de base), el visor, el dashboard y el delta.';
comment on column silver.extracted_fields.json_id is 'Versión desglosada, una fila por versión: validated_extraction_id en la de la inferencia, modification_id en una modificación';
comment on column silver.extracted_fields.source_table is 'De qué tabla sale la versión: VALIDATED (validated_extractions) · MODIFIED (modified_extractions)';
comment on column silver.extracted_fields.validated_extraction_id is 'JSON original del que sale la versión → silver.validated_extractions';
comment on column silver.extracted_fields.modification_id is 'Versión modificada desglosada; nula en la de la inferencia → silver.modified_extractions';
comment on column silver.extracted_fields.equipment_id is 'Equipo → bronze.equipment. Lo usará RLS para filtrar por equipo';
comment on column silver.extracted_fields.tag is 'Equipo';
comment on column silver.extracted_fields.rev is 'Revisión';
comment on column silver.extracted_fields.json_sha256 is 'Hash del JSON desglosado: el mismo que el de su fila en validated_extractions o modified_extractions y el de su orden del motor IFC. Si no coincide, el desglose es de otra versión';
comment on column silver.extracted_fields.n_fields is 'Campos de la versión (elementos de fields)';
comment on column silver.extracted_fields.created_at is 'Cuándo se desglosó';
comment on column silver.extracted_fields.fields is $c$Un elemento por campo de la versión. Claves de cada elemento:
field_path (ruta en el JSON: nozzles[N3].elevation) · entity_type (recipiente: SHELL · HEAD · SUPPORT · NOZZLE; rotativo: BASEPLATE · DRIVER · NOZZLE; comunes: EQUIPMENT · PLATFORM · WEIGHT · DESIGN_DATA) · entity_key (qué elemento: N3, TOP_HEAD, SKIRT…; con field_name es la clave para comparar versiones y revisiones) · field_name (qué dato: elevation, orientation, size, rating, inner_diameter…) ·
value_num · value_text · value_state (VALUE · HOLD · TBD · NOT_APPLICABLE · NOT_OBSERVED; un HOLD en el plano no es un campo que falte) · value_origin (EXTRACTOR: tal cual del determinista · INFERENCE: lo añadió o corrigió una regla determinista · JUDGE: el juez eligió otro valor entre los ya leídos, nunca escribe números nuevos · ENGINEER: lo cambió un ingeniero en esta versión o en una anterior) · unit (mm · deg · in · barg · °C · kg) · datum_ref (BTL, TL, EJE, BASE_FALDON, NORTE_HORARIO…) · raw_text (texto literal leído: 4"-300# RF) · method (PDF_TEXT · DECODED_TEXT · OCR · VISION · DEFAULT_NORMA) ·
source_doc_id (→ bronze.documents) · source_page_id (→ silver.pages) · source_bbox_pt ({"x0", "y0", "x1", "y1"} en puntos: lo que el visor resalta) · source_ref (id del elemento usado → text_spans · table_cells · page_regions · page_tiles) · source_ref_type (SPAN · TABLE_CELL · REGION · TILE) ·
confidence_raw (declarada por el extractor, sin calibrar) · confidence (calibrada por la inferencia) · validation_status (PENDING · OK · WARNING · CONFLICT · ERROR) · validation_note ·
basis (READ · RECONCILED · HUMAN · DERIVED: cuenta exacta, grado A · STANDARD: tabla de norma, grado B · INFERRED: regla de proyecto o estadística, grado C o D · DEFAULT: valor de referencia, con aviso) · grade (A física o geometría · B norma · C práctica de proyecto o empresa · D estadística; nulo si se leyó) · rule_id (regla con versión que lo puso: GEO.OD_FROM_ID@1…; nulo si se leyó tal cual) · judge_verdict (AGREE · DISAGREE · REVIEW; nulo si el juez no lo revisó) · judge_reason · question_id (pregunta abierta que decide este campo → silver.review_questions; el visor lo marca «pendiente de respuesta»).$c$;

-- ---------------------------------------------------------------- silver.ifc_artifacts
create table if not exists silver.ifc_artifacts (
  artifact_id      text not null,
  equipment_id     text,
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
  constraint pk_silver_ifc_artifacts primary key (artifact_id),
  constraint fk_silver_ifc_artifacts_equipment_id foreign key (equipment_id) references bronze.equipment (equipment_id)
);
create index if not exists ix_silver_ifc_artifacts_tag_rev on silver.ifc_artifacts (tag, rev);
create index if not exists ix_silver_ifc_artifacts_equipment_id on silver.ifc_artifacts (equipment_id);
create index if not exists ix_silver_ifc_artifacts_snapshot_id on silver.ifc_artifacts (snapshot_id);

comment on table silver.ifc_artifacts is 'Historial del motor IFC: una fila por compilación, incluidos DRAFT y REJECTED. Lo publicado está en gold.ifc_models.';
comment on column silver.ifc_artifacts.artifact_id is 'ID determinista del artefacto IFC (sha256 truncado de snapshot, content_hash, esquema y versión)';
comment on column silver.ifc_artifacts.equipment_id is 'Equipo → bronze.equipment. Lo usará RLS para filtrar por equipo';
comment on column silver.ifc_artifacts.snapshot_id is 'Versión del JSON compilada (json_id: validated_extraction_id o modification_id). Sin clave foránea: puede apuntar a cualquiera de las dos tablas';
comment on column silver.ifc_artifacts.extraction_id is 'JSON definitivo de origen (validated_extraction_id) o, en compilaciones antiguas, el JSON crudo (extraction_id). Sin clave foránea por esa ambigüedad';
comment on column silver.ifc_artifacts.tag is 'TAG normalizado del equipo (p. ej. BF-C-0003)';
comment on column silver.ifc_artifacts.rev is 'Revisión de ingeniería del equipo';
comment on column silver.ifc_artifacts.uri is 'Ruta del fichero model.ifc en Storage (bucket ifc)';
comment on column silver.ifc_artifacts.sha256 is 'Hash SHA-256 del fichero IFC generado (el motor es determinista: mismo JSON, mismo fichero)';
comment on column silver.ifc_artifacts.ifc_schema is 'Esquema IFC generado: IFC4 o IFC4X3';
comment on column silver.ifc_artifacts.compiler_version is 'Versión del motor IFC';
comment on column silver.ifc_artifacts.schema_valid is 'G08: true si la validación de esquema pasa con 0 errores';
comment on column silver.ifc_artifacts.ids_valid is 'G09: true si cumple las reglas IDS';
comment on column silver.ifc_artifacts.status is 'DRAFT · VALIDATED · REJECTED';
comment on column silver.ifc_artifacts.created_at is 'Momento de compilación (determinista: lo fija el motor, no la base de datos)';

-- ---------------------------------------------------------------- gold.ifc_component_map
create table if not exists gold.ifc_component_map (
  artifact_id     text not null,
  equipment_id    text,
  component_id    text not null,
  ifc_global_id   text not null,
  ifc_entity_type text not null,
  port_global_id  text,
  constraint pk_ifc_component_map primary key (artifact_id, component_id),
  constraint fk_ifc_component_map_artifact_id foreign key (artifact_id) references silver.ifc_artifacts (artifact_id),
  constraint fk_ifc_component_map_equipment_id foreign key (equipment_id) references bronze.equipment (equipment_id)
);
create index if not exists ix_ifc_component_map_equipment_id on gold.ifc_component_map (equipment_id);
create index if not exists ix_ifc_component_map_global_id on gold.ifc_component_map (ifc_global_id);

comment on table gold.ifc_component_map is '1 fila = correspondencia componente ↔ GlobalId IFC ↔ puerto, para la trazabilidad, el visor y el MCP.';
comment on column gold.ifc_component_map.artifact_id is 'IFC al que pertenece → silver.ifc_artifacts';
comment on column gold.ifc_component_map.equipment_id is 'Equipo → bronze.equipment. Lo usará RLS para filtrar por equipo';
comment on column gold.ifc_component_map.component_id is 'Clave estable del componente (ROOT, SHELL, SKIRT, NOZZLE:N1…)';
comment on column gold.ifc_component_map.ifc_global_id is 'GlobalId determinista de la entidad IFC: la misma pieza tiene el mismo GlobalId en todas las revisiones';
comment on column gold.ifc_component_map.ifc_entity_type is 'Clase IFC (IfcTank, IfcBuildingElementPart, IfcPipeFitting…)';
comment on column gold.ifc_component_map.port_global_id is 'GlobalId del IfcDistributionPort asociado (si es boquilla)';

alter table silver.extracted_fields enable row level security;
alter table silver.ifc_artifacts enable row level security;
alter table gold.ifc_component_map enable row level security;
