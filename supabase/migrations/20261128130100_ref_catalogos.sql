-- =====================================================================================
-- ref · catálogos comunes: perfiles de procesado, reglas de inferencia y tablas de norma
-- =====================================================================================
-- Origen: GA2MODEL 0101 (ref.processing_profiles), 0103 (sus comprobaciones) y 0301 (ref.inference_rules,
-- ref.std_tables). Catálogos comunes, no datos de un equipo: RLS activado sin políticas, como el resto.
-- =====================================================================================

-- ---------------------------------------------------------------- ref.processing_profiles
create table if not exists ref.processing_profiles (
  profile_id          text not null,
  description         text,
  match_family        text,
  match_classes       text[] default '{}',
  json_schema_version text,
  required_fields     text[] default '{}',
  det_rules_version   text,
  supported_layouts   text[] default '{}',
  llm_prompt_version  text,
  validation_ruleset  text,
  ifc_template        text,
  review_checklist    text[] default '{}',
  is_fallback         boolean default false,
  active              boolean default true,
  updated_at          timestamptz default now(),
  constraint pk_processing_profiles primary key (profile_id),
  -- 0103: ningún perfil activo que no sea de reserva sin familia o sin clases
  constraint ck_processing_profiles_match check (
    not coalesce(active, false) or coalesce(is_fallback, false) or (match_family is not null and coalesce(cardinality(match_classes), 0) > 0)
  )
);
-- 0103: como mucho un perfil de reserva activo
create unique index if not exists ux_processing_profiles_fallback_activo
  on ref.processing_profiles ((true)) where is_fallback and active;

comment on table ref.processing_profiles is '1 fila = un perfil de procesado: qué buscar, cómo extraerlo, qué validar, qué plantilla 3D usar y qué revisa el humano para un tipo de equipo. Un tipo de máquina nuevo es una fila nueva, no código nuevo.';
comment on column ref.processing_profiles.profile_id is 'STATIC_VESSEL · STATIC_TANK · ROTATING_GENERIC · GENERIC…';
comment on column ref.processing_profiles.description is 'Para qué equipos sirve, en una frase';
comment on column ref.processing_profiles.match_family is 'Familia a la que se aplica (STATIC)';
comment on column ref.processing_profiles.match_classes is 'Clases a las que se aplica (VERTICAL_VESSEL, HORIZONTAL_VESSEL, COLUMN)';
comment on column ref.processing_profiles.json_schema_version is 'Esquema del JSON que produce este perfil';
comment on column ref.processing_profiles.required_fields is 'Campos obligatorios (dimensiones, soporte, ≥ 3 boquillas…). Si faltan muchos, se sospecha mala clasificación. Vocabulario: ENTIDAD.campo (tiene que aparecer en al menos una entidad de ese tipo) y ENTIDAD:minN (al menos N entidades de ese tipo con todos sus campos)';
comment on column ref.processing_profiles.det_rules_version is 'Reglas del extractor determinista';
comment on column ref.processing_profiles.supported_layouts is 'Plantillas (layout_family) que el extractor determinista sabe leer';
comment on column ref.processing_profiles.llm_prompt_version is 'Prompt del extractor LLM (resto del diseño inicial; el camino PDF → IFC es determinista)';
comment on column ref.processing_profiles.validation_ruleset is 'Reglas de validación (en recipientes: boquillas dentro de la carcasa; en bombas: aspiración ≥ impulsión…)';
comment on column ref.processing_profiles.ifc_template is 'Plantilla del motor IFC';
comment on column ref.processing_profiles.review_checklist is 'Qué debe comprobar el humano para este tipo de equipo';
comment on column ref.processing_profiles.is_fallback is 'Perfil genérico de reserva: si un equipo no encaja en ningún perfil, saca dimensiones generales y boquillas como cajas y avisa';
comment on column ref.processing_profiles.active is 'Si el perfil está en uso';
comment on column ref.processing_profiles.updated_at is 'Último cambio del perfil';

-- ---------------------------------------------------------------- ref.inference_rules
create table if not exists ref.inference_rules (
  rule_key            text not null,
  rule_id             text not null,
  scope               text not null,
  scope_id            text,
  equipment_class     text,
  param_key           text not null,
  param_value         jsonb not null,
  origin              text not null,
  template            text,
  source_doc_id       text,
  source_text         text,
  source_question_ids text[] default '{}',
  evidence_count      integer,
  status              text not null,
  proposed_by         text,
  approved_by         text,
  approved_at         timestamptz,
  backtest_accuracy   double precision,
  backtest_n          integer,
  suspended_reason    text,
  valid_from          timestamptz,
  updated_at          timestamptz default now(),
  constraint pk_inference_rules primary key (rule_key)
);
create index if not exists ix_inference_rules_rule on ref.inference_rules (rule_id, scope, scope_id);

comment on table ref.inference_rules is '1 fila = un parámetro de una regla de inferencia en una capa. Un proyecto nuevo son filas nuevas, no código nuevo. Las de proyecto pasan por guardarraíles: solo convenciones, ≥ 3 equipos, aprobación de otra persona, backtest ≥ 90 % y suspensión automática si se contradicen.';
comment on column ref.inference_rules.rule_key is 'Clave única: regla + ámbito + id del ámbito + clase + parámetro (PROJECT.NOZZLE_FACING@1|project|P-123|COLUMN|NOZZLE.facing)';
comment on column ref.inference_rules.rule_id is 'Regla del motor, con versión';
comment on column ref.inference_rules.scope is 'physics · public · company · client · project · equipment (manda la más específica). Las que salen de respuestas nacen en project, nunca en company';
comment on column ref.inference_rules.scope_id is 'Cliente, proyecto o equipo al que aplica; nulo en physics, public y company';
comment on column ref.inference_rules.equipment_class is 'Clase de equipo a la que aplica (COLUMN, TANK…); nulo = todas. Una respuesta de columnas no se aplica a tanques';
comment on column ref.inference_rules.param_key is 'Parámetro que fija: lwn_max_nps, NOZZLE.facing…';
comment on column ref.inference_rules.param_value is 'Valor del parámetro (JSON)';
comment on column ref.inference_rules.origin is 'NOTE (nota del plano) · SPEC (especificación del proyecto) · ANSWER (respuestas del ingeniero) · MANUAL';
comment on column ref.inference_rules.template is 'Plantilla de nota que lo reconoció, o nulo';
comment on column ref.inference_rules.source_doc_id is 'Documento del que sale (bronze.documents.doc_id) o especificación. Sin clave foránea: puede ser una especificación que no es un documento registrado';
comment on column ref.inference_rules.source_text is 'Cita literal de la nota, la cláusula o las preguntas';
comment on column ref.inference_rules.source_question_ids is 'Preguntas de silver.review_questions de las que sale (origin ANSWER)';
comment on column ref.inference_rules.evidence_count is 'Equipos distintos con la misma respuesta. Mínimo 3 para proponerla';
comment on column ref.inference_rules.status is 'PROPOSED · APPROVED · SUSPENDED (lecturas nuevas la contradicen) · RETIRED. Solo las APPROVED se aplican';
comment on column ref.inference_rules.proposed_by is 'Quién la propuso';
comment on column ref.inference_rules.approved_by is 'Quién la aprobó: tiene que ser otra persona';
comment on column ref.inference_rules.approved_at is 'Cuándo';
comment on column ref.inference_rules.backtest_accuracy is 'Acierto ocultando el dato en equipos aprobados que sí lo tienen leído. Mínimo 0,9 para aprobar';
comment on column ref.inference_rules.backtest_n is 'Casos del backtest. Mínimo 3';
comment on column ref.inference_rules.suspended_reason is 'Por qué se suspendió sola (qué equipos la contradicen)';
comment on column ref.inference_rules.valid_from is 'Desde cuándo aplica (re-evaluar equipos afectados al cambiar o retirarla)';
comment on column ref.inference_rules.updated_at is 'Último cambio';

-- ---------------------------------------------------------------- ref.std_tables
create table if not exists ref.std_tables (
  std_key     text not null,
  standard    text not null,
  edition     text,
  table_name  text,
  row_key     text not null,
  values_json jsonb not null,
  license     text,
  source      text,
  updated_at  timestamptz default now(),
  constraint pk_std_tables primary key (std_key)
);
create index if not exists ix_std_tables_standard on ref.std_tables (standard, table_name, row_key);

comment on table ref.std_tables is '1 fila = una fila de tabla de norma usada para modelar o comprobar (espejo de core/normas para SQL y MCP).';
comment on column ref.std_tables.std_key is 'Norma|edición|tabla|clave, p. ej. ASME B16.5|2017|WN|300|12';
comment on column ref.std_tables.standard is 'ASME B16.5, ASME B36.10M, ISO 261…';
comment on column ref.std_tables.edition is 'Edición usada';
comment on column ref.std_tables.table_name is 'Tabla o apartado';
comment on column ref.std_tables.row_key is 'Clave de la fila (clase y NPS, diámetro métrico…)';
comment on column ref.std_tables.values_json is 'Valores en JSON y en mm/kg/bar';
comment on column ref.std_tables.license is 'Libre, licencia de empresa o pendiente: nunca texto de la norma';
comment on column ref.std_tables.source is 'De dónde se tomó el dato';
comment on column ref.std_tables.updated_at is 'Último cambio';

alter table ref.processing_profiles enable row level security;
alter table ref.inference_rules enable row level security;
alter table ref.std_tables enable row level security;
