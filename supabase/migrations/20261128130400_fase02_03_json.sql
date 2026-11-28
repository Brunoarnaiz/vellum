-- =====================================================================================
-- Fases 02 y 03 · el JSON del equipo: crudo, definitivo, sus versiones y las preguntas para ingeniería
-- =====================================================================================
-- Origen: GA2MODEL 0201, 0302, 0303 y 0304, en su estado final.
--   silver.extractions             1 fila = un JSON crudo del extractor (fase 02). Inmutable
--   silver.validated_extractions   1 fila = un JSON definitivo de la inferencia (fase 03, versión 0). Inmutable salvo status
--   silver.modified_extractions    1 fila = una versión del JSON tras un cambio del ingeniero. Solo se añaden filas
--   silver.review_questions        1 fila = una pregunta mínima sobre una versión del JSON definitivo
-- Cambios respecto a Databricks:
--   · review_questions pasa de ops a silver: son datos de la fase 03 sobre una versión del JSON, no una cola.
--   · payload (VARIANT) y las listas de STRUCT (changes, options) van en jsonb.
--   · extractions.job_id y attempt_id quedan sin clave foránea hasta que se migren ops.extraction_jobs y
--     ops.extraction_attempts; esa migración la añadirá.
-- =====================================================================================

-- ---------------------------------------------------------------- silver.extractions
create table if not exists silver.extractions (
  extraction_id          text not null,
  job_id                 text,
  attempt_id             text,
  equipment_id           text,
  tag                    text,
  rev                    integer,
  profile_id             text,
  extractor_version      text,
  schema_version         text,
  class_seen             text,
  payload                jsonb,
  json_path              text,
  json_sha256            text,
  n_fields               integer,
  n_required_missing     integer,
  overall_confidence_raw double precision,
  status                 text,
  created_at             timestamptz,
  constraint pk_extractions primary key (extraction_id),
  constraint fk_extractions_equipment_id foreign key (equipment_id) references bronze.equipment (equipment_id),
  constraint fk_extractions_profile_id foreign key (profile_id) references ref.processing_profiles (profile_id)
);
create index if not exists ix_extractions_tag_rev on silver.extractions (tag, rev);
create index if not exists ix_extractions_equipment_id on silver.extractions (equipment_id);
create index if not exists ix_extractions_profile_id on silver.extractions (profile_id);
create index if not exists ix_extractions_job_id on silver.extractions (job_id);

comment on table silver.extractions is '1 fila = una extracción completa: el JSON crudo que produjo el extractor determinista para una orden. No se modifica nunca: la inferencia lo lee y escribe el JSON definitivo en validated_extractions.';
comment on column silver.extractions.extraction_id is 'Identificador de la extracción';
comment on column silver.extractions.job_id is 'Orden que la produjo → ops.extraction_jobs (clave foránea pendiente de la migración de ops)';
comment on column silver.extractions.attempt_id is 'Intento que la produjo → ops.extraction_attempts (clave foránea pendiente de la migración de ops)';
comment on column silver.extractions.equipment_id is 'Equipo → bronze.equipment. Lo usará RLS para filtrar por equipo';
comment on column silver.extractions.tag is 'Equipo';
comment on column silver.extractions.rev is 'Revisión';
comment on column silver.extractions.profile_id is 'Perfil con el que se extrajo → ref.processing_profiles';
comment on column silver.extractions.extractor_version is 'Versión de las reglas del extractor';
comment on column silver.extractions.schema_version is 'Versión del esquema del JSON (capa A, lecturas)';
comment on column silver.extractions.class_seen is 'Clase de equipo que el extractor ve en el plano. Si no coincide con la de equipment, es señal de mala clasificación';
comment on column silver.extractions.payload is 'El JSON crudo, tal como salió del extractor. Inmutable';
comment on column silver.extractions.json_path is 'Copia del JSON en Storage (bucket extractions)';
comment on column silver.extractions.json_sha256 is 'Hash del JSON crudo. La inferencia lo copia en inputs.readings_sha256';
comment on column silver.extractions.n_fields is 'Campos extraídos';
comment on column silver.extractions.n_required_missing is 'Campos obligatorios del perfil que faltan. Si son muchos, el equipo vuelve a clasificación';
comment on column silver.extractions.overall_confidence_raw is 'Confianza global declarada por el extractor, sin calibrar';
comment on column silver.extractions.status is 'EXTRACTED (recién salido del extractor) · INFERRED (la inferencia ya lo ha leído) · SUPERSEDED (hay una extracción más nueva)';
comment on column silver.extractions.created_at is 'Cuándo se generó';

-- ---------------------------------------------------------------- silver.validated_extractions
create table if not exists silver.validated_extractions (
  validated_extraction_id text not null,
  extraction_id           text,
  equipment_id            text,
  tag                     text,
  rev                     integer,
  profile_id              text,
  inference_version       text,
  model                   text,
  schema_version          text,
  payload                 jsonb,
  json_sha256             text,
  n_fields                integer,
  n_fields_changed        integer,
  n_fields_rules          integer,
  n_fields_judge          integer,
  n_required_missing      integer,
  overall_confidence      double precision,
  status                  text,
  review_status           text,
  n_open_questions        integer,
  created_at              timestamptz,
  constraint pk_validated_extractions primary key (validated_extraction_id),
  constraint fk_validated_extractions_extraction_id foreign key (extraction_id) references silver.extractions (extraction_id),
  constraint fk_validated_extractions_equipment_id foreign key (equipment_id) references bronze.equipment (equipment_id),
  constraint fk_validated_extractions_profile_id foreign key (profile_id) references ref.processing_profiles (profile_id)
);
create index if not exists ix_validated_extractions_tag_rev on silver.validated_extractions (tag, rev);
create index if not exists ix_validated_extractions_extraction_id on silver.validated_extractions (extraction_id);
create index if not exists ix_validated_extractions_equipment_id on silver.validated_extractions (equipment_id);
create index if not exists ix_validated_extractions_profile_id on silver.validated_extractions (profile_id);

comment on table silver.validated_extractions is '1 fila = un JSON definitivo: el que escribe la inferencia a partir de un JSON crudo de extractions. Es la versión 0. No se modifica nunca: los cambios del ingeniero crean versiones nuevas en modified_extractions.';
comment on column silver.validated_extractions.validated_extraction_id is 'Identificador del JSON definitivo';
comment on column silver.validated_extractions.extraction_id is 'JSON crudo del que parte → silver.extractions';
comment on column silver.validated_extractions.equipment_id is 'Equipo → bronze.equipment. Lo usará RLS para filtrar por equipo';
comment on column silver.validated_extractions.tag is 'Equipo';
comment on column silver.validated_extractions.rev is 'Revisión';
comment on column silver.validated_extractions.profile_id is 'Perfil del equipo → ref.processing_profiles';
comment on column silver.validated_extractions.inference_version is 'Versión del proceso de inferencia';
comment on column silver.validated_extractions.model is 'Modelo del juez si revisó algún caso; nulo si todo fue determinista';
comment on column silver.validated_extractions.schema_version is 'Versión del esquema del JSON (capa B, modelo)';
comment on column silver.validated_extractions.payload is 'El JSON definitivo (versión 0). Inmutable. El motor IFC lo lee cuando su orden dice VALIDATED';
comment on column silver.validated_extractions.json_sha256 is 'Hash del JSON definitivo: garantiza que lo que se compila, revisa y aprueba es exactamente esto';
comment on column silver.validated_extractions.n_fields is 'Campos del JSON definitivo';
comment on column silver.validated_extractions.n_fields_changed is 'Campos que la inferencia añadió o corrigió respecto al JSON crudo: n_fields_rules + n_fields_judge';
comment on column silver.validated_extractions.n_fields_rules is 'Campos que añadió o corrigió una regla determinista (value_origin INFERENCE)';
comment on column silver.validated_extractions.n_fields_judge is 'Campos en los que el juez eligió otro valor ya leído (value_origin JUDGE)';
comment on column silver.validated_extractions.n_required_missing is 'Campos obligatorios del perfil que siguen faltando';
comment on column silver.validated_extractions.overall_confidence is 'Confianza global del JSON definitivo';
comment on column silver.validated_extractions.status is 'VALIDATED (recién escrito) · MODIFIED (tiene al menos una versión en modified_extractions) · APPROVED · REJECTED · SUPERSEDED';
comment on column silver.validated_extractions.review_status is 'Triaje: AUTO_APPROVED (nada que preguntar: listo sin humano; no cuenta como verdad firmada para aprender) · NEEDS_REVIEW (tiene preguntas abiertas en silver.review_questions)';
comment on column silver.validated_extractions.n_open_questions is 'Preguntas sin contestar sobre este JSON y sus versiones';
comment on column silver.validated_extractions.created_at is 'Cuándo se escribió';

-- ---------------------------------------------------------------- silver.modified_extractions
create table if not exists silver.modified_extractions (
  modification_id         text not null,
  validated_extraction_id text not null,
  base_modification_id    text,
  equipment_id            text,
  tag                     text,
  rev                     integer,
  instruction             text,
  chatbot_session_id      text,
  chatbot_model           text,
  modified_by             text,
  modified_at             timestamptz,
  n_changes               integer,
  changed_fields          text[],
  changes                 jsonb,
  payload                 jsonb,
  json_sha256             text,
  constraint pk_modified_extractions primary key (modification_id),
  constraint fk_modified_extractions_validated_extraction_id foreign key (validated_extraction_id)
    references silver.validated_extractions (validated_extraction_id),
  constraint fk_modified_extractions_base_modification_id foreign key (base_modification_id)
    references silver.modified_extractions (modification_id) deferrable initially deferred,
  constraint fk_modified_extractions_equipment_id foreign key (equipment_id) references bronze.equipment (equipment_id)
);
create index if not exists ix_modified_extractions_tag_rev on silver.modified_extractions (tag, rev);
create index if not exists ix_modified_extractions_validated on silver.modified_extractions (validated_extraction_id, modified_at);
create index if not exists ix_modified_extractions_base on silver.modified_extractions (base_modification_id);
create index if not exists ix_modified_extractions_equipment_id on silver.modified_extractions (equipment_id);

comment on table silver.modified_extractions is '1 fila = una versión del JSON definitivo tras la instrucción de un ingeniero, con el JSON completo, su id único y el del JSON original. Los campos cambiados van en columnas. Solo se añaden filas: es el historial de versiones.';
comment on column silver.modified_extractions.modification_id is 'Id único de esta versión del JSON';
comment on column silver.modified_extractions.validated_extraction_id is 'JSON original de la inferencia del que sale esta versión → silver.validated_extractions';
comment on column silver.modified_extractions.base_modification_id is 'Versión sobre la que se hizo el cambio; nula si se hizo sobre el JSON original → silver.modified_extractions';
comment on column silver.modified_extractions.equipment_id is 'Equipo → bronze.equipment. Lo usará RLS para filtrar por equipo';
comment on column silver.modified_extractions.tag is 'Equipo';
comment on column silver.modified_extractions.rev is 'Revisión';
comment on column silver.modified_extractions.instruction is 'Texto literal de la instrucción del ingeniero';
comment on column silver.modified_extractions.chatbot_session_id is 'Conversación del asistente en la que se pidió el cambio';
comment on column silver.modified_extractions.chatbot_model is 'Modelo del asistente';
comment on column silver.modified_extractions.modified_by is 'Usuario que pidió el cambio';
comment on column silver.modified_extractions.modified_at is 'Día y hora de la versión. Ordena las versiones de un mismo JSON original';
comment on column silver.modified_extractions.n_changes is 'Campos cambiados respecto a la versión de base';
comment on column silver.modified_extractions.changed_fields is 'Rutas de los campos cambiados (nozzles[N3].elevation), para filtrar sin abrir changes';
comment on column silver.modified_extractions.changes is 'Un elemento por campo cambiado: [{"field_path", "entity_key" (N3), "field_name" (elevation), "change_type" (UPDATE · ADD · DELETE), "value_before" (nulo en ADD), "value_after" (nulo en DELETE), "unit"}]';
comment on column silver.modified_extractions.payload is 'JSON definitivo completo de esta versión. Es lo que compila el motor IFC cuando su orden dice MODIFIED. Inmutable';
comment on column silver.modified_extractions.json_sha256 is 'Hash de ese JSON. La orden del motor IFC lo copia y el motor no compila si no coincide';

-- ---------------------------------------------------------------- silver.review_questions
create table if not exists silver.review_questions (
  question_id             text not null,
  validated_extraction_id text not null,
  modification_id         text,
  equipment_id            text,
  tag                     text,
  rev                     integer,
  audience                text not null,
  kind                    text not null,
  field_paths             text[],
  question_text           text,
  options                 jsonb,
  current_option_id       text,
  closes_issues           integer,
  priority                double precision,
  asked_by                text,
  judge_reason            text,
  pattern_key             text,
  allow_project_scope     boolean,
  status                  text not null,
  answer_option_id        text,
  answer_value            text,
  answer_scope            text,
  answered_by             text,
  answered_at             timestamptz,
  result_modification_id  text,
  result_rule_key         text,
  tq_ref                  text,
  created_at              timestamptz,
  constraint pk_review_questions primary key (question_id),
  constraint fk_review_questions_validated_extraction_id foreign key (validated_extraction_id)
    references silver.validated_extractions (validated_extraction_id),
  constraint fk_review_questions_modification_id foreign key (modification_id)
    references silver.modified_extractions (modification_id),
  constraint fk_review_questions_result_modification_id foreign key (result_modification_id)
    references silver.modified_extractions (modification_id),
  constraint fk_review_questions_equipment_id foreign key (equipment_id) references bronze.equipment (equipment_id),
  constraint fk_review_questions_result_rule_key foreign key (result_rule_key) references ref.inference_rules (rule_key)
);
create index if not exists ix_review_questions_tag_rev on silver.review_questions (tag, rev);
create index if not exists ix_review_questions_validated on silver.review_questions (validated_extraction_id);
create index if not exists ix_review_questions_modification_id on silver.review_questions (modification_id);
create index if not exists ix_review_questions_result_modification_id on silver.review_questions (result_modification_id);
create index if not exists ix_review_questions_equipment_status on silver.review_questions (equipment_id, status);
create index if not exists ix_review_questions_result_rule_key on silver.review_questions (result_rule_key);
create index if not exists ix_review_questions_pattern_key on silver.review_questions (pattern_key);

comment on table silver.review_questions is '1 fila = una pregunta mínima sobre una versión del JSON definitivo: la duda que más avisos cierra, con sus opciones leídas. Como mucho 3 por equipo para el ingeniero y una consulta técnica para el cliente. Se contesta con un clic. El humano no para la tubería: el IFC sale siempre, y la respuesta entra como una versión nueva en modified_extractions.';
comment on column silver.review_questions.question_id is 'Identificador de la pregunta (uuid5 de la versión, el patrón y los campos: relanzar no la duplica)';
comment on column silver.review_questions.validated_extraction_id is 'JSON original sobre el que se pregunta → silver.validated_extractions';
comment on column silver.review_questions.modification_id is 'Versión concreta si la pregunta sale de una modificación; nula si sale de la de la inferencia → silver.modified_extractions';
comment on column silver.review_questions.equipment_id is 'Equipo → bronze.equipment. Lo usará RLS para filtrar por equipo';
comment on column silver.review_questions.tag is 'Equipo';
comment on column silver.review_questions.rev is 'Revisión';
comment on column silver.review_questions.audience is 'ENGINEER (lo resuelven los planos) · CLIENT (solo lo sabe el cliente: HOLD, TBD; sale como consulta técnica)';
comment on column silver.review_questions.kind is 'CONFLICT · CHECK_FAILED · PROVISIONAL · WEAK_INFERENCE · DATA_ALERT · MISSING';
comment on column silver.review_questions.field_paths is 'Campos que decide la respuesta (NOZZLE:N1.s). Una duda repetida en muchas piezas es una sola pregunta';
comment on column silver.review_questions.question_text is 'La pregunta en una línea, por plantilla';
comment on column silver.review_questions.options is 'Opciones cerradas, cada una con el sitio del plano de donde sale: [{"option_id", "label", "value_num", "value_text", "unit", "source_doc_id", "source_page_id", "source_bbox_pt" {"x0", "y0", "x1", "y1"}, "source_ref", "source_tile_path" (tesela de silver.page_tiles que contiene la caja: el recorte que se enseña con la opción; nulo si no cita un sitio del plano)}]';
comment on column silver.review_questions.current_option_id is 'La opción que usa el modelo mientras nadie contesta';
comment on column silver.review_questions.closes_issues is 'Avisos que se cierran al contestarla';
comment on column silver.review_questions.priority is 'Avisos que cierra × gravedad × impacto en el IFC. Ordena las preguntas';
comment on column silver.review_questions.asked_by is 'RULES (la capa de inferencia) · JUDGE (el juez contestó REVIEW)';
comment on column silver.review_questions.judge_reason is 'Motivo del juez si la abrió él';
comment on column silver.review_questions.pattern_key is 'La duda sin el equipo (NOZZLE.facing|MISSING): agrupa la misma pregunta en todo el proyecto';
comment on column silver.review_questions.allow_project_scope is 'Si la respuesta puede valer para el proyecto: solo convenciones (tipo de brida, cara…), nunca medidas de la pieza';
comment on column silver.review_questions.status is 'OPEN · SENT_TO_CLIENT · ANSWERED · CLOSED_BY_OTHER (otra respuesta la resolvió al recalcular) · SUPERSEDED · DISMISSED';
comment on column silver.review_questions.answer_option_id is 'Opción elegida';
comment on column silver.review_questions.answer_value is 'Valor escrito a mano o respuesta del cliente';
comment on column silver.review_questions.answer_scope is 'EQUIPMENT (por defecto: solo este plano) · PROJECT (propone regla, con guardarraíles)';
comment on column silver.review_questions.answered_by is 'Quién contestó';
comment on column silver.review_questions.answered_at is 'Cuándo';
comment on column silver.review_questions.result_modification_id is 'Versión que creó la respuesta → silver.modified_extractions';
comment on column silver.review_questions.result_rule_key is 'Regla de proyecto que salió de ella → ref.inference_rules';
comment on column silver.review_questions.tq_ref is 'Número de la consulta técnica al cliente';
comment on column silver.review_questions.created_at is 'Cuándo se abrió';

alter table silver.extractions enable row level security;
alter table silver.validated_extractions enable row level security;
alter table silver.modified_extractions enable row level security;
alter table silver.review_questions enable row level security;
