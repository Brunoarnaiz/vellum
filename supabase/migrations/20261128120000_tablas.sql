-- =====================================================================================
-- Vellum · tablas de datos
-- =====================================================================================
-- Las 23 tablas que guardan información, todas en public. La capa de cada una (Bronze, Silver, Gold, Ref) va al
-- principio de su comentario:
--   Ref      catálogos comunes: perfiles de procesado, reglas de inferencia y tablas de norma
--   Bronze   documentos recibidos, equipos y propuestas de clasificación
--   Silver   lo leído de los planos, las versiones del JSON, las preguntas y el historial del motor IFC
--   Gold     lo publicado tras los controles: IFC definitivos, inspecciones, comparaciones y deltas
-- Las colas y controles del orquestador (ops), las vistas y los usuarios y permisos (sec) llegan aparte.
--
-- Traducido de las migraciones de Databricks de GA2MODEL, en su estado final:
--   · Las claves foráneas se hacen cumplir. Las que forman ciclo (page_regions ↔ detected_tables) o apuntan a la
--     misma tabla son deferrable: se comprueban al cerrar la transacción.
--   · STRUCT, VARIANT, MAP y listas de STRUCT van en jsonb; las cajas, como {"x0", "y0", "x1", "y1"} en puntos.
--   · Las fechas ISO guardadas como texto pasan a timestamptz; CLUSTER BY pasa a índice; cada clave foránea
--     lleva su índice.
--   · review_questions es Silver (datos de la fase 03), no una cola. gold.ifc_artifacts no existe: era una copia de
--     ifc_artifacts. documents.volume_path pasa a storage_path.
--
-- Acceso: RLS activado y sin políticas en todas. anon y authenticated no tienen permiso (Supabase se lo da por
-- defecto en public; aquí se quita, también para las tablas que se creen después). Solo entran el propietario
-- (worker) y service_role. El acceso de la web llegará con sec, tabla a tabla.
-- =====================================================================================

-- =====================================================================================
-- Permisos: nada para anon y authenticated, todo para service_role
-- =====================================================================================

alter default privileges in schema public revoke all on tables from anon, authenticated;
alter default privileges in schema public revoke all on sequences from anon, authenticated;
alter default privileges in schema public revoke execute on functions from anon, authenticated;

-- =====================================================================================
-- Ref · catálogos comunes: perfiles de procesado, reglas de inferencia y tablas de norma
-- =====================================================================================

create table if not exists public.processing_profiles (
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
  on public.processing_profiles ((true)) where is_fallback and active;

comment on table public.processing_profiles is 'Ref · 1 fila = un perfil de procesado: qué buscar, cómo extraerlo, qué validar, qué plantilla 3D usar y qué revisa el humano para un tipo de equipo. Un tipo de máquina nuevo es una fila nueva, no código nuevo.';
comment on column public.processing_profiles.profile_id is 'STATIC_VESSEL · STATIC_TANK · ROTATING_GENERIC · GENERIC…';
comment on column public.processing_profiles.description is 'Para qué equipos sirve, en una frase';
comment on column public.processing_profiles.match_family is 'Familia a la que se aplica (STATIC)';
comment on column public.processing_profiles.match_classes is 'Clases a las que se aplica (VERTICAL_VESSEL, HORIZONTAL_VESSEL, COLUMN)';
comment on column public.processing_profiles.json_schema_version is 'Esquema del JSON que produce este perfil';
comment on column public.processing_profiles.required_fields is 'Campos obligatorios (dimensiones, soporte, ≥ 3 boquillas…). Si faltan muchos, se sospecha mala clasificación. Vocabulario: ENTIDAD.campo (tiene que aparecer en al menos una entidad de ese tipo) y ENTIDAD:minN (al menos N entidades de ese tipo con todos sus campos)';
comment on column public.processing_profiles.det_rules_version is 'Reglas del extractor determinista';
comment on column public.processing_profiles.supported_layouts is 'Plantillas (layout_family) que el extractor determinista sabe leer';
comment on column public.processing_profiles.llm_prompt_version is 'Prompt del extractor LLM (resto del diseño inicial; el camino PDF → IFC es determinista)';
comment on column public.processing_profiles.validation_ruleset is 'Reglas de validación (en recipientes: boquillas dentro de la carcasa; en bombas: aspiración ≥ impulsión…)';
comment on column public.processing_profiles.ifc_template is 'Plantilla del motor IFC';
comment on column public.processing_profiles.review_checklist is 'Qué debe comprobar el humano para este tipo de equipo';
comment on column public.processing_profiles.is_fallback is 'Perfil genérico de reserva: si un equipo no encaja en ningún perfil, saca dimensiones generales y boquillas como cajas y avisa';
comment on column public.processing_profiles.active is 'Si el perfil está en uso';
comment on column public.processing_profiles.updated_at is 'Último cambio del perfil';

-- ---------------------------------------------------------------- inference_rules
create table if not exists public.inference_rules (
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
create index if not exists ix_inference_rules_rule on public.inference_rules (rule_id, scope, scope_id);

comment on table public.inference_rules is 'Ref · 1 fila = un parámetro de una regla de inferencia en una capa. Un proyecto nuevo son filas nuevas, no código nuevo. Las de proyecto pasan por guardarraíles: solo convenciones, ≥ 3 equipos, aprobación de otra persona, backtest ≥ 90 % y suspensión automática si se contradicen.';
comment on column public.inference_rules.rule_key is 'Clave única: regla + ámbito + id del ámbito + clase + parámetro (PROJECT.NOZZLE_FACING@1|project|P-123|COLUMN|NOZZLE.facing)';
comment on column public.inference_rules.rule_id is 'Regla del motor, con versión';
comment on column public.inference_rules.scope is 'physics · public · company · client · project · equipment (manda la más específica). Las que salen de respuestas nacen en project, nunca en company';
comment on column public.inference_rules.scope_id is 'Cliente, proyecto o equipo al que aplica; nulo en physics, public y company';
comment on column public.inference_rules.equipment_class is 'Clase de equipo a la que aplica (COLUMN, TANK…); nulo = todas. Una respuesta de columnas no se aplica a tanques';
comment on column public.inference_rules.param_key is 'Parámetro que fija: lwn_max_nps, NOZZLE.facing…';
comment on column public.inference_rules.param_value is 'Valor del parámetro (JSON)';
comment on column public.inference_rules.origin is 'NOTE (nota del plano) · SPEC (especificación del proyecto) · ANSWER (respuestas del ingeniero) · MANUAL';
comment on column public.inference_rules.template is 'Plantilla de nota que lo reconoció, o nulo';
comment on column public.inference_rules.source_doc_id is 'Documento del que sale (documents.doc_id) o especificación. Sin clave foránea: puede ser una especificación que no es un documento registrado';
comment on column public.inference_rules.source_text is 'Cita literal de la nota, la cláusula o las preguntas';
comment on column public.inference_rules.source_question_ids is 'Preguntas de review_questions de las que sale (origin ANSWER)';
comment on column public.inference_rules.evidence_count is 'Equipos distintos con la misma respuesta. Mínimo 3 para proponerla';
comment on column public.inference_rules.status is 'PROPOSED · APPROVED · SUSPENDED (lecturas nuevas la contradicen) · RETIRED. Solo las APPROVED se aplican';
comment on column public.inference_rules.proposed_by is 'Quién la propuso';
comment on column public.inference_rules.approved_by is 'Quién la aprobó: tiene que ser otra persona';
comment on column public.inference_rules.approved_at is 'Cuándo';
comment on column public.inference_rules.backtest_accuracy is 'Acierto ocultando el dato en equipos aprobados que sí lo tienen leído. Mínimo 0,9 para aprobar';
comment on column public.inference_rules.backtest_n is 'Casos del backtest. Mínimo 3';
comment on column public.inference_rules.suspended_reason is 'Por qué se suspendió sola (qué equipos la contradicen)';
comment on column public.inference_rules.valid_from is 'Desde cuándo aplica (re-evaluar equipos afectados al cambiar o retirarla)';
comment on column public.inference_rules.updated_at is 'Último cambio';

-- ---------------------------------------------------------------- std_tables
create table if not exists public.std_tables (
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
create index if not exists ix_std_tables_standard on public.std_tables (standard, table_name, row_key);

comment on table public.std_tables is 'Ref · 1 fila = una fila de tabla de norma usada para modelar o comprobar (espejo de core/normas para SQL y MCP).';
comment on column public.std_tables.std_key is 'Norma|edición|tabla|clave, p. ej. ASME B16.5|2017|WN|300|12';
comment on column public.std_tables.standard is 'ASME B16.5, ASME B36.10M, ISO 261…';
comment on column public.std_tables.edition is 'Edición usada';
comment on column public.std_tables.table_name is 'Tabla o apartado';
comment on column public.std_tables.row_key is 'Clave de la fila (clase y NPS, diámetro métrico…)';
comment on column public.std_tables.values_json is 'Valores en JSON y en mm/kg/bar';
comment on column public.std_tables.license is 'Libre, licencia de empresa o pendiente: nunca texto de la norma';
comment on column public.std_tables.source is 'De dónde se tomó el dato';
comment on column public.std_tables.updated_at is 'Último cambio';

alter table public.processing_profiles enable row level security;
alter table public.inference_rules enable row level security;
alter table public.std_tables enable row level security;

-- =====================================================================================
-- Fase 01 · Ingesta: documentos, equipos y lo que se lee de cada página
-- =====================================================================================

create table if not exists public.equipment (
  equipment_id          text not null,
  tag                   text,
  family                text,
  equipment_class       text,
  support_type          text,
  unit_system           text,
  design_code           text,
  flange_standard       text,
  profile_id            text,
  labels_confidence     double precision,
  signals_agree         boolean,
  classification_status text,
  label_version         integer,
  reroute_reason        text,
  review_reason         text,
  classified_by         text,
  classified_at         timestamptz,
  created_at            timestamptz,
  constraint pk_equipment primary key (equipment_id),
  constraint fk_equipment_profile_id foreign key (profile_id) references public.processing_profiles (profile_id)
);
create index if not exists ix_equipment_tag on public.equipment (tag);
create index if not exists ix_equipment_profile_id on public.equipment (profile_id);

comment on table public.equipment is 'Bronze · 1 fila = un equipo (TAG) con sus etiquetas finales de enrutado y el perfil de procesado asignado. Todos sus documentos (GA, HDM, VESOR…) comparten estas etiquetas.';
comment on column public.equipment.equipment_id is 'Identificador del equipo';
comment on column public.equipment.tag is 'TAG del equipo, único (KX-C-0001)';
comment on column public.equipment.family is 'STATIC (recipientes, columnas, tanques) · ROTATING (bombas, compresores, turbinas) · STRUCTURE · UNKNOWN';
comment on column public.equipment.equipment_class is 'VERTICAL_VESSEL · HORIZONTAL_VESSEL · COLUMN · TANK · PUMP · COMPRESSOR · TURBINE · UNKNOWN. Ampliable desde el catálogo';
comment on column public.equipment.support_type is 'SKIRT (faldón) · LEGS (patas) · SADDLES (sillas) · FLAT_BOTTOM_ANCHORED (tanque anclado) · BASEPLATE_SKID (bancada) · UNKNOWN. Elige la plantilla 3D del soporte';
comment on column public.equipment.unit_system is 'METRIC · IMPERIAL · MIXED (lo habitual: cotas en mm y boquillas en pulgadas) · UNKNOWN';
comment on column public.equipment.design_code is 'Norma de diseño: ASME_VIII · EN_13445 · API_650 · API_610 · API_617 · OTHER · UNKNOWN';
comment on column public.equipment.flange_standard is 'Cómo se expresan las boquillas: ASME_B16_5 (4" 300#) · EN_1092_1 (DN100 PN16) · UNKNOWN. Ojo: hay tablas con cabecera DN y valores en pulgadas';
comment on column public.equipment.profile_id is 'Perfil de procesado asignado → processing_profiles';
comment on column public.equipment.labels_confidence is 'La confianza más baja entre las etiquetas que deciden el perfil';
comment on column public.equipment.signals_agree is 'Si las fuentes (nombre, texto, HDM, visión) coinciden. Si no, va a revisión aunque la confianza sea alta';
comment on column public.equipment.classification_status is 'PENDING · AUTO_OK · NEEDS_REVIEW · CONFIRMED · OVERRIDDEN';
comment on column public.equipment.label_version is 'Sube cada vez que cambia una etiqueta. Al cambiar, se crean órdenes nuevas (reprocesado)';
comment on column public.equipment.reroute_reason is 'Por qué se volvió a clasificar ("faltan 9 de 12 campos con el perfil STATIC_VESSEL")';
comment on column public.equipment.review_reason is 'Por qué el equipo necesita revisión humana (NEEDS_REVIEW): fuentes que discrepan, confianza baja o perfil de reserva. Nulo si AUTO_OK; se conserva al confirmarlo o corregirlo';
comment on column public.equipment.classified_by is 'system o la persona que confirmó o corrigió';
comment on column public.equipment.classified_at is 'Cuándo se fijaron las etiquetas actuales';
comment on column public.equipment.created_at is 'Cuándo apareció el equipo por primera vez';

-- ---------------------------------------------------------------- documents
create table if not exists public.documents (
  doc_id              text not null,
  tag                 text,
  equipment_id        text,
  doc_type_hint       text,
  doc_type            text,
  doc_type_confidence double precision,
  naming_pattern      text,
  tag_source          text,
  layout_family       text,
  text_quality        text,
  drawn_axis          text,
  number_format       text,
  rev                 integer,
  rev_label           text,
  languages           text[],
  file_name           text,
  file_ext            text,
  source_area         text,
  source_folder       text,
  storage_path        text,
  content_sha256      text,
  size_bytes          bigint,
  page_count          integer,
  supersedes_doc_id   text,
  is_latest           boolean,
  ingest_status       text,
  ingest_error        text,
  uploaded_by         text,
  uploaded_at         timestamptz,
  data_alert          boolean,
  data_alert_pages    integer[],
  data_alert_detail   text,
  doc_family_id       text,
  revision_of_doc_id  text,
  lineage_source      text,
  constraint pk_documents primary key (doc_id),
  constraint fk_documents_equipment_id foreign key (equipment_id) references public.equipment (equipment_id),
  constraint fk_documents_supersedes_doc_id foreign key (supersedes_doc_id) references public.documents (doc_id)
    deferrable initially deferred,
  constraint fk_documents_revision_of_doc_id foreign key (revision_of_doc_id) references public.documents (doc_id)
    deferrable initially deferred
);
create index if not exists ix_documents_tag_rev on public.documents (tag, rev);
create index if not exists ix_documents_equipment_id on public.documents (equipment_id);
create index if not exists ix_documents_doc_family_id on public.documents (doc_family_id);
create index if not exists ix_documents_content_sha256 on public.documents (content_sha256);
create index if not exists ix_documents_supersedes_doc_id on public.documents (supersedes_doc_id);
create index if not exists ix_documents_revision_of_doc_id on public.documents (revision_of_doc_id);

comment on table public.documents is 'Bronze · 1 fila = un fichero recibido. Guarda la pista que da el nombre y el tipo final tras clasificar. No se borra nunca; solo cambia su estado.';
comment on column public.documents.doc_id is 'Identificador único del documento (UUID)';
comment on column public.documents.tag is 'Equipo, sacado del nombre del fichero (KX-C-0001)';
comment on column public.documents.equipment_id is 'Equipo al que pertenece → equipment';
comment on column public.documents.doc_type_hint is 'Tipo que sugiere el nombre del fichero. Es solo una pista';
comment on column public.documents.doc_type is 'Tipo final tras clasificar: GA · DATASHEET (HDM) · ORIENTATION (VESOR) · STRUCTURE (ESTRUCTURA) · REFERENCE_MODEL (IFC) · VENDOR_PACKAGE · OTHER. Códigos genéricos, no los nombres propios de un proyecto';
comment on column public.documents.doc_type_confidence is 'Confianza en doc_type, de 0 a 1';
comment on column public.documents.naming_pattern is 'Cómo se interpretó el nombre: STANDARD (GAD_<TAG>_revN) · LEGACY (COMPRESOR-GA2-Rev0) · UNKNOWN';
comment on column public.documents.tag_source is 'FILENAME · CONTENT · MISMATCH. El TAG casi nunca aparece en el plano y a veces no coincide con el del nombre';
comment on column public.documents.layout_family is 'Plantilla reconocida (GA_BILINGUAL_SINGLE_SHEET, GA_MULTI_SHEET, DS_BLUE_HEADER, DS_API650_FORM…). Decide si el extractor determinista sabe leerlo';
comment on column public.documents.text_quality is 'Peor calidad de texto entre sus páginas: TEXT_OK · TEXT_GARBLED · TEXT_OUTLINED · RASTER_ONLY · MIXED';
comment on column public.documents.drawn_axis is 'En un GA, eje del equipo tal como está dibujado: AXIS_VERTICAL · AXIS_HORIZONTAL. Puede no coincidir con el real (hay columnas dibujadas tumbadas)';
comment on column public.documents.number_format is 'DECIMAL_COMMA · DECIMAL_POINT · MIXED. Imprescindible para leer números: 1.600 puede ser 1600 mm';
comment on column public.documents.rev is 'Revisión según el nombre (GA y, a veces, la hoja de datos). Puede empezar en 0';
comment on column public.documents.rev_label is 'La revisión tal como viene en el nombre (rev1, Rev0)';
comment on column public.documents.languages is 'Idiomas presentes (EN, ES, DE, NL): hay planos bilingües';
comment on column public.documents.file_name is 'Nombre original del fichero';
comment on column public.documents.file_ext is 'pdf, png, ifc…';
comment on column public.documents.source_area is 'De dónde entró: DATOS_RETO (carga inicial por lotes) o UPLOAD (botón subir)';
comment on column public.documents.source_folder is 'Carpeta de origen. Pista para clasificar, nunca decisiva';
comment on column public.documents.storage_path is 'Ruta del fichero en Storage (bucket documents)';
comment on column public.documents.content_sha256 is 'Hash del fichero: detecta duplicados. Nunca hash del texto (dos revisiones pueden tener el mismo texto aunque el dibujo cambie)';
comment on column public.documents.size_bytes is 'Tamaño del fichero';
comment on column public.documents.page_count is 'Número de páginas';
comment on column public.documents.supersedes_doc_id is 'Documento de la revisión anterior del mismo tipo y equipo → documents';
comment on column public.documents.is_latest is 'Si es la versión vigente para ese equipo y tipo';
comment on column public.documents.ingest_status is 'UPLOADED · MEASURED (1a terminado: formato y ruta de cada página) · PREPROCESSED (1b terminado: evidencia en silver) · FAILED · DUPLICATE';
comment on column public.documents.ingest_error is 'Mensaje de error si FAILED';
comment on column public.documents.uploaded_by is 'Quién lo subió (system en la carga inicial)';
comment on column public.documents.uploaded_at is 'Cuándo se registró';
comment on column public.documents.data_alert is 'Alerta de datos no garantizados: true si alguna página no entró por la ruta A (su texto viene de texto reparado u OCR); false si todas fueron por A; nulo si aún no se ha preprocesado. El documento sigue el proceso igual';
comment on column public.documents.data_alert_pages is 'Páginas (page_no) que no entraron por la ruta A';
comment on column public.documents.data_alert_detail is 'Aviso legible: «Datos no garantizados: p1 texto reparado (ruta B) · p9-10 OCR (ruta C)…»';
comment on column public.documents.doc_family_id is 'Identificador del plano: lo comparten todas las revisiones del mismo plano (mismo equipo y tipo de documento). Estable: sale del TAG y del tipo. Un documento sin TAG es su propia familia. Agrupar por esta columna = una fila por plano';
comment on column public.documents.revision_of_doc_id is 'En una revisión, el doc_id del documento original (primera emisión registrada de ese plano) → documents. Nulo en el original, en los duplicados y en los documentos sin TAG. Es revisión = no nulo';
comment on column public.documents.lineage_source is 'Cómo se ligó el documento a su plano (doc_family_id): NAME (propuesto por el nombre del fichero) · MANUAL (fijado a mano) · DASHBOARD (botón añadir revisión) · nulo (sin enlazar: es su propio plano). MANUAL y DASHBOARD no se recalculan';

-- ---------------------------------------------------------------- pages
create table if not exists public.pages (
  page_id              text not null,
  doc_id               text,
  tag                  text,
  rev                  integer,
  page_no              integer,
  preproc_version      text,
  width_pt             double precision,
  height_pt            double precision,
  paper_size           text,
  rotation             integer,
  content_rotation     integer,
  text_quality         text,
  route                text,
  n_text_chars         integer,
  garbled_ratio        double precision,
  n_vector_paths       integer,
  raster_coverage      double precision,
  median_font_pt       double precision,
  page_type            text,
  page_type_confidence double precision,
  printed_page_label   text,
  overview_path        text,
  overview_px_w        integer,
  overview_px_h        integer,
  raster_dpi           integer,
  processed_at         timestamptz,
  constraint pk_pages primary key (page_id),
  constraint fk_pages_doc_id foreign key (doc_id) references public.documents (doc_id)
);
create index if not exists ix_pages_tag_rev on public.pages (tag, rev);
create index if not exists ix_pages_doc_id on public.pages (doc_id);

comment on table public.pages is 'Silver · 1 fila = una página de un PDF, para una versión concreta del preprocesado.';
comment on column public.pages.page_id is 'doc_id + page_no + preproc_version';
comment on column public.pages.doc_id is 'Documento al que pertenece → documents';
comment on column public.pages.tag is 'Equipo (repetido de documents)';
comment on column public.pages.rev is 'Revisión (repetida de documents)';
comment on column public.pages.page_no is 'Número de página, empezando en 1';
comment on column public.pages.preproc_version is 'Versión del preprocesado que generó la fila (v1)';
comment on column public.pages.width_pt is 'Ancho de la página en puntos';
comment on column public.pages.height_pt is 'Alto de la página en puntos';
comment on column public.pages.paper_size is 'A0 · A1 · A2 · A3 · A4 · LETTER · CUSTOM';
comment on column public.pages.rotation is 'Rotación declarada en el PDF: 0, 90, 180 o 270';
comment on column public.pages.content_rotation is 'Giro real del dibujo dentro de la hoja, aunque el PDF no lo declare (hay planos girados 90°)';
comment on column public.pages.text_quality is 'TEXT_OK · TEXT_GARBLED (texto ilegible por fuentes rotas) · TEXT_OUTLINED (texto convertido en trazos) · RASTER_ONLY · MIXED. Se mide en el paso 1a y decide la ruta de la página';
comment on column public.pages.route is 'Ruta por la que el paso 1b extrajo el texto: PDF_TEXT (A, texto bueno) · FONT_MAP_FIX (B, texto ilegible traducido con una tabla aprendida por OCR) · OCR (C: texto en trazos, página escaneada, o página de B que no quedó legible) · MIXED (A donde hay capa de texto legible, C en el resto). Los recortes se generan siempre';
comment on column public.pages.n_text_chars is 'Caracteres de texto extraíble (señal para text_quality)';
comment on column public.pages.garbled_ratio is 'Proporción de palabras ilegibles. Contar caracteres no basta: el texto roto también tiene muchos';
comment on column public.pages.n_vector_paths is 'Trazos vectoriales (señal para text_quality)';
comment on column public.pages.raster_coverage is 'Proporción de página cubierta por imágenes, de 0 a 1 (tablas pegadas como imagen, páginas escaneadas)';
comment on column public.pages.median_font_pt is 'Tamaño de letra mediano. Señal para clasificar: hojas de datos de 5 a 7 pt, planos de 9 a 13 pt';
comment on column public.pages.page_type is 'Planos: GA_FULL_SHEET · GA_VIEWS_SHEET · GA_TABLES_SHEET · GA_NOTES_SHEET · GA_DETAILS_SHEET · GA_ISOMETRIC_SHEET · ORIENTATION_SHEET · STRUCTURE_SHEET. Hojas de datos: DS_DESIGN · DS_NOZZLES · DS_NOTES · DS_FOUNDATION · DS_SKETCH · DS_CHECKBOX_FORM · DS_PROCESS · DS_ATTACHMENT_SEPARATOR. Además, BLANK';
comment on column public.pages.page_type_confidence is 'Confianza en page_type, de 0 a 1';
comment on column public.pages.printed_page_label is 'Paginación impresa en la hoja (PAGE 2 OF 12). Puede no coincidir con page_no si se quitaron portadas';
comment on column public.pages.overview_path is 'PNG de la vista general en Storage (bucket pages); también la miniatura para clasificar';
comment on column public.pages.overview_px_w is 'Ancho de la vista general en píxeles (≤ 2576)';
comment on column public.pages.overview_px_h is 'Alto de la vista general en píxeles';
comment on column public.pages.raster_dpi is 'Resolución de los recortes (300)';
comment on column public.pages.processed_at is 'Cuándo se procesó';

-- ---------------------------------------------------------------- classifications
create table if not exists public.classifications (
  classification_id  text not null,
  scope              text,
  doc_id             text,
  equipment_id       text,
  label              text,
  value              text,
  source             text,
  confidence         double precision,
  evidence_text      text,
  evidence_page_id   text,
  evidence_bbox_pt   jsonb,
  classifier_version text,
  model              text,
  is_applied         boolean,
  created_at         timestamptz,
  constraint pk_classifications primary key (classification_id),
  constraint fk_classifications_doc_id foreign key (doc_id) references public.documents (doc_id),
  constraint fk_classifications_equipment_id foreign key (equipment_id) references public.equipment (equipment_id),
  constraint fk_classifications_evidence_page_id foreign key (evidence_page_id) references public.pages (page_id)
);
create index if not exists ix_classifications_doc_id on public.classifications (doc_id);
create index if not exists ix_classifications_equipment_id on public.classifications (equipment_id);
create index if not exists ix_classifications_evidence_page_id on public.classifications (evidence_page_id);

comment on table public.classifications is 'Bronze · 1 fila = una propuesta de etiqueta hecha por una fuente (nombre, reglas de texto, modelo, humano…). Solo se añaden filas: es el historial que explica cada etiqueta y permite auditar y reenrutar.';
comment on column public.classifications.classification_id is 'Identificador de la propuesta';
comment on column public.classifications.scope is 'DOCUMENT (tipo de documento, idioma) o EQUIPMENT (familia, clase, medidas, norma)';
comment on column public.classifications.doc_id is 'Documento etiquetado o del que sale la evidencia → documents';
comment on column public.classifications.equipment_id is 'Equipo etiquetado → equipment';
comment on column public.classifications.label is 'Documento: DOC_TYPE · LAYOUT_FAMILY · LANGUAGES · NUMBER_FORMAT · DRAWN_AXIS · TAG. Equipo: FAMILY · EQUIPMENT_CLASS · SUPPORT_TYPE · UNIT_SYSTEM · DESIGN_CODE · FLANGE_STANDARD';
comment on column public.classifications.value is 'Valor propuesto (COLUMN, MIXED…)';
comment on column public.classifications.source is 'FILENAME · TAG · FOLDER · TEXT_RULES · LLM · HUMAN · EXTRACTION_FEEDBACK';
comment on column public.classifications.confidence is 'Confianza de la propuesta, de 0 a 1';
comment on column public.classifications.evidence_text is 'Texto citado que justifica la etiqueta ("DESIGN CODE: ASME VIII DIV.1"). Obligatorio si la propuesta viene de un modelo';
comment on column public.classifications.evidence_page_id is 'Página de la evidencia → pages';
comment on column public.classifications.evidence_bbox_pt is 'Dónde está la evidencia en la página: {"x0", "y0", "x1", "y1"} en puntos';
comment on column public.classifications.classifier_version is 'Versión de las reglas o del prompt (rules-v1, haiku-prompt-v1)';
comment on column public.classifications.model is 'Modelo usado; nulo en reglas y humano';
comment on column public.classifications.is_applied is 'Si es la propuesta que acabó aplicándose en equipment o documents';
comment on column public.classifications.created_at is 'Cuándo se hizo la propuesta';

-- ---------------------------------------------------------------- page_regions
create table if not exists public.page_regions (
  region_id        text not null,
  page_id          text,
  doc_id           text,
  tag              text,
  rev              integer,
  region_type      text,
  title_text       text,
  bbox_pt          jsonb,
  rotation         integer,
  is_raster        boolean,
  is_empty_or_hold boolean,
  table_id         text,
  detection_method text,
  confidence       double precision,
  constraint pk_page_regions primary key (region_id),
  constraint fk_page_regions_page_id foreign key (page_id) references public.pages (page_id),
  constraint fk_page_regions_doc_id foreign key (doc_id) references public.documents (doc_id)
);
create index if not exists ix_page_regions_tag_rev on public.page_regions (tag, rev);
create index if not exists ix_page_regions_page_id on public.page_regions (page_id);
create index if not exists ix_page_regions_doc_id on public.page_regions (doc_id);
create index if not exists ix_page_regions_table_id on public.page_regions (table_id);

comment on table public.page_regions is 'Silver · 1 fila = una zona de una página con un solo tipo de información: una vista del dibujo, una tabla, un bloque de notas o una zona en blanco. Agrupa la evidencia por tipo de información para que el extractor sepa dónde buscar cada dato.';
comment on column public.page_regions.region_id is 'Identificador de la zona';
comment on column public.page_regions.page_id is 'Página → pages';
comment on column public.page_regions.doc_id is 'Documento → documents';
comment on column public.page_regions.tag is 'Equipo';
comment on column public.page_regions.rev is 'Revisión';
comment on column public.page_regions.region_type is 'Vistas: VIEW_ELEVATION · VIEW_PLAN · VIEW_SECTION · VIEW_END · VIEW_DETAIL · VIEW_ISOMETRIC · VIEW_FOUNDATION · NORTH_SYMBOL. Otras: TABLE · NOTES · LEGEND · TITLE_BLOCK · ANONYMIZED_BLANK · OTHER';
comment on column public.page_regions.title_text is 'Rótulo de la zona tal como aparece (SECTION FROM … TO …, VISTA SUPERIOR, NOZZLE SCHEDULE)';
comment on column public.page_regions.bbox_pt is 'Posición de la zona en la página: {"x0", "y0", "x1", "y1"} en puntos';
comment on column public.page_regions.rotation is 'Giro del contenido de la zona (hay tablas pegadas giradas 90°)';
comment on column public.page_regions.is_raster is 'Si la zona es una imagen sin texto: hay que leerla con OCR o visión';
comment on column public.page_regions.is_empty_or_hold is 'Zona presente pero vacía o pendiente (TO BE DEFINED BY CLIENT, HOLD)';
comment on column public.page_regions.table_id is 'Si la zona es una tabla, su contenido en celdas → detected_tables';
comment on column public.page_regions.detection_method is 'RULES (rótulos y posición) · VISION · LLM';
comment on column public.page_regions.confidence is 'Confianza en region_type, de 0 a 1';

-- ---------------------------------------------------------------- page_tiles
create table if not exists public.page_tiles (
  tile_id    text not null,
  page_id    text,
  doc_id     text,
  tag        text,
  rev        integer,
  grid_row   integer,
  grid_col   integer,
  bbox_pt    jsonb,
  overlap_pt double precision,
  dpi        integer,
  px_w       integer,
  px_h       integer,
  image_path text,
  ink_ratio  double precision,
  constraint pk_page_tiles primary key (tile_id),
  constraint fk_page_tiles_page_id foreign key (page_id) references public.pages (page_id),
  constraint fk_page_tiles_doc_id foreign key (doc_id) references public.documents (doc_id)
);
create index if not exists ix_page_tiles_tag_rev on public.page_tiles (tag, rev);
create index if not exists ix_page_tiles_page_id on public.page_tiles (page_id);
create index if not exists ix_page_tiles_doc_id on public.page_tiles (doc_id);

comment on table public.page_tiles is 'Silver · 1 fila = un recorte rectangular de una página, rasterizado a alta resolución.';
comment on column public.page_tiles.tile_id is 'page_id + fila + columna';
comment on column public.page_tiles.page_id is 'Página a la que pertenece → pages';
comment on column public.page_tiles.doc_id is 'Documento → documents';
comment on column public.page_tiles.tag is 'Equipo';
comment on column public.page_tiles.rev is 'Revisión';
comment on column public.page_tiles.grid_row is 'Fila dentro de la rejilla de recortes';
comment on column public.page_tiles.grid_col is 'Columna dentro de la rejilla de recortes';
comment on column public.page_tiles.bbox_pt is 'Zona de la página que cubre: {"x0", "y0", "x1", "y1"} en puntos. Es la clave para traducir píxeles a coordenadas de página';
comment on column public.page_tiles.overlap_pt is 'Solape con los recortes vecinos, para no partir ninguna cota';
comment on column public.page_tiles.dpi is 'Resolución del recorte (300)';
comment on column public.page_tiles.px_w is 'Ancho en píxeles (≤ 2576)';
comment on column public.page_tiles.px_h is 'Alto en píxeles (≤ 2576)';
comment on column public.page_tiles.image_path is 'PNG del recorte en Storage (bucket pages)';
comment on column public.page_tiles.ink_ratio is 'Proporción de píxeles no blancos: los recortes casi vacíos (zonas anonimizadas) se descartan';

-- ---------------------------------------------------------------- text_spans
create table if not exists public.text_spans (
  span_id        text not null,
  page_id        text,
  doc_id         text,
  tag            text,
  rev            integer,
  region_id      text,
  text_raw       text,
  text           text,
  decode_method  text,
  bbox_pt        jsonb,
  angle_deg      double precision,
  font_size      double precision,
  source         text,
  ocr_confidence double precision,
  is_visible     boolean,
  token_kind     text,
  numeric_value  double precision,
  unit_hint      text,
  original_span  jsonb,
  constraint pk_text_spans primary key (span_id),
  constraint fk_text_spans_page_id foreign key (page_id) references public.pages (page_id),
  constraint fk_text_spans_doc_id foreign key (doc_id) references public.documents (doc_id),
  constraint fk_text_spans_region_id foreign key (region_id) references public.page_regions (region_id)
    deferrable initially deferred
);
create index if not exists ix_text_spans_tag_rev on public.text_spans (tag, rev);
create index if not exists ix_text_spans_page_id on public.text_spans (page_id);
create index if not exists ix_text_spans_doc_id on public.text_spans (doc_id);
create index if not exists ix_text_spans_region_id on public.text_spans (region_id);

comment on table public.text_spans is 'Silver · 1 fila = un fragmento de texto con su posición, de la capa de texto del PDF o del OCR.';
comment on column public.text_spans.span_id is 'Identificador del fragmento';
comment on column public.text_spans.page_id is 'Página → pages';
comment on column public.text_spans.doc_id is 'Documento → documents';
comment on column public.text_spans.tag is 'Equipo';
comment on column public.text_spans.rev is 'Revisión';
comment on column public.text_spans.region_id is 'Zona en la que está el texto → page_regions';
comment on column public.text_spans.text_raw is 'Texto tal como sale de la capa del PDF; si la fuente estaba rota, con sus códigos crudos (KZZK^/KE en vez de CORROSION). Nulo en las líneas que vienen del OCR de la página (ruta C)';
comment on column public.text_spans.text is 'Texto limpio: igual a text_raw (ruta A), traducido con la tabla código → carácter (ruta B) o leído por OCR (ruta C). Nulo si el fragmento sigue ilegible. En símbolos (casillas, flechas) es el carácter tal cual';
comment on column public.text_spans.decode_method is 'NONE · FONT_MAP_FIX (ruta B: traducido con la tabla código → carácter aprendida con OCR de recortes) · OCR (línea leída por OCR en la ruta C, o fragmento de la ruta B que la tabla no pudo traducir y se leyó de su recorte)';
comment on column public.text_spans.bbox_pt is 'Posición en la página: {"x0", "y0", "x1", "y1"} en puntos';
comment on column public.text_spans.angle_deg is 'Ángulo del texto: las cotas verticales van a 90°';
comment on column public.text_spans.font_size is 'Tamaño de letra en puntos (nulo en las líneas de OCR)';
comment on column public.text_spans.source is 'De dónde sale la posición: PDF_TEXT (capa de texto del PDF: rutas A y B) · OCR_TESSERACT (OCR local, ruta C) · AZURE_DI (OCR de Document Intelligence, ruta C) · CLAUDE_VISION (texto de una celda de tabla leído con visión en las rutas C y mixta; la caja es la de la celda, sacada de las líneas de la rejilla)';
comment on column public.text_spans.ocr_confidence is 'Confianza de 0 a 1: del OCR (ruta C o lectura del recorte) o de la traducción de la ruta B (la de la letra menos segura del fragmento). Nulo en la ruta A';
comment on column public.text_spans.is_visible is 'Si el texto se ve en la página renderizada. Descarta texto fantasma: presente en la capa de texto pero invisible';
comment on column public.text_spans.token_kind is 'DIMENSION · NOZZLE_MARK · ANGLE · ELEVATION · NPS · DN · RATING · PLACEHOLDER (HOLD, TBD, N/A) · TEXT · SYMBOL (casillas y flechas de fuentes de símbolos). Nulo si el fragmento es ilegible';
comment on column public.text_spans.numeric_value is 'Valor numérico si el texto lo contiene (3200)';
comment on column public.text_spans.unit_hint is 'Unidad deducida: mm · " · ft-in · ° · # · bar · kg/cm² · kPa · kg';
comment on column public.text_spans.original_span is 'Línea anterior al corte por celdas: {"line_id", "text_raw", "text", "bbox_pt"}. line_id es común a sus trozos; text_raw es nulo en OCR y text si es ilegible. Es contexto, no otra fila de evidencia. Nulo en filas no reprocesadas';

-- ---------------------------------------------------------------- detected_tables
create table if not exists public.detected_tables (
  table_id             text not null,
  page_id              text,
  doc_id               text,
  tag                  text,
  rev                  integer,
  bbox_pt              jsonb,
  region_id            text,
  rotation             integer,
  header_levels        integer,
  n_rows               integer,
  n_cols               integer,
  header               text[],
  column_roles         text[],
  cells                jsonb,
  table_kind_guess     text,
  method               text,
  detection_confidence double precision,
  constraint pk_detected_tables primary key (table_id),
  constraint fk_detected_tables_page_id foreign key (page_id) references public.pages (page_id),
  constraint fk_detected_tables_doc_id foreign key (doc_id) references public.documents (doc_id),
  constraint fk_detected_tables_region_id foreign key (region_id) references public.page_regions (region_id)
    deferrable initially deferred
);
create index if not exists ix_detected_tables_tag_rev on public.detected_tables (tag, rev);
create index if not exists ix_detected_tables_page_id on public.detected_tables (page_id);
create index if not exists ix_detected_tables_doc_id on public.detected_tables (doc_id);
create index if not exists ix_detected_tables_region_id on public.detected_tables (region_id);

-- La otra mitad del ciclo con page_regions (0101 la dejaba pendiente)
alter table public.page_regions drop constraint if exists fk_page_regions_table_id;
alter table public.page_regions add constraint fk_page_regions_table_id
  foreign key (table_id) references public.detected_tables (table_id) deferrable initially deferred;

comment on table public.detected_tables is 'Silver · 1 fila = una tabla detectada en una página, ya separada en celdas. Vale igual para la tabla de boquillas de un GA que para las tablas de una hoja de datos. Puede venir pegada como imagen y girada.';
comment on column public.detected_tables.table_id is 'Identificador de la tabla';
comment on column public.detected_tables.page_id is 'Página → pages';
comment on column public.detected_tables.doc_id is 'Documento → documents';
comment on column public.detected_tables.tag is 'Equipo';
comment on column public.detected_tables.rev is 'Revisión';
comment on column public.detected_tables.bbox_pt is 'Posición de la tabla en la página: {"x0", "y0", "x1", "y1"} en puntos';
comment on column public.detected_tables.region_id is 'Zona a la que corresponde → page_regions';
comment on column public.detected_tables.rotation is 'Giro de la tabla (0 o 90): hay cabeceras verticales y tablas pegadas giradas';
comment on column public.detected_tables.header_levels is 'Filas de cabecera (0 a 6). Cero si una tabla cortada empieza directamente por datos; no se descarta su primera marca. En hojas de datos la cabecera puede ir debajo de identificación y título';
comment on column public.detected_tables.n_rows is 'Número de filas';
comment on column public.detected_tables.n_cols is 'Número de columnas';
comment on column public.detected_tables.header is 'Cabecera detectada, tal cual';
comment on column public.detected_tables.column_roles is 'Papel normalizado de cada columna: MARK · QTY · SIZE · OD · RATING · FACING · TYPE · SCHEDULE · PROJECTION · REINFORCEMENT · SERVICE · REMARKS · STANDARD · ORIENTATION · ELEVATION · X · Y · Z · FORCE · MOMENT · LINE_NO · REVISION · UNKNOWN. Traduce MARCA, ITEM, Pos., Stutzen o NOZZLE MARK al mismo papel (vocabulario en inglés, español y alemán, el mismo que el del extractor), así el determinista funciona aunque cada plantilla use columnas distintas';
comment on column public.detected_tables.cells is 'Contenido, fila a fila: array JSON de arrays de texto (las filas pueden tener distinta longitud)';
comment on column public.detected_tables.table_kind_guess is 'NOZZLE_SCHEDULE · TERMINAL_POINTS · NOZZLE_LOADS · DESIGN_DATA · WEIGHTS · FOUNDATION_LOADS · MATERIALS · BOM · PLATFORMS · ACCESSORIES · WELD_ORIENTATION (soldaduras: no confundir con boquillas) · COG · PROCESS_DATA · REFERENCE_DOCS · NOTES · UNKNOWN';
comment on column public.detected_tables.method is 'De dónde sale el texto de las celdas: PDF_TEXT · FONT_MAP_FIX (texto reparado, ruta B) · OCR_TESSERACT · AZURE_DI (OCR, ruta C) · CLAUDE_VISION (leída celda a celda con visión, rutas C y mixta; las filas que no cuadraban se quedan con el OCR) · VISION_PENDING (no se pudo leer con código)';
comment on column public.detected_tables.detection_confidence is 'Confianza de la detección, de 0 a 1';

-- ---------------------------------------------------------------- table_cells
create table if not exists public.table_cells (
  cell_id       text not null,
  table_id      text,
  page_id       text,
  doc_id        text,
  tag           text,
  rev           integer,
  row_idx       integer,
  col_idx       integer,
  row_span      integer,
  col_span      integer,
  is_header     boolean,
  header_text   text,
  column_role   text,
  row_key       text,
  text          text,
  value_state   text,
  numeric_value double precision,
  unit_hint     text,
  bbox_pt       jsonb,
  span_ids      text[],
  method        text,
  constraint pk_table_cells primary key (cell_id),
  constraint fk_table_cells_table_id foreign key (table_id) references public.detected_tables (table_id),
  constraint fk_table_cells_page_id foreign key (page_id) references public.pages (page_id),
  constraint fk_table_cells_doc_id foreign key (doc_id) references public.documents (doc_id)
);
create index if not exists ix_table_cells_tag_rev on public.table_cells (tag, rev);
create index if not exists ix_table_cells_table_id on public.table_cells (table_id);
create index if not exists ix_table_cells_page_id on public.table_cells (page_id);
create index if not exists ix_table_cells_doc_id on public.table_cells (doc_id);
create index if not exists ix_table_cells_role_key on public.table_cells (column_role, row_key);

comment on table public.table_cells is 'Silver · 1 fila = una celda de una tabla detectada, con su posición en la página, el papel de su columna y la marca de su fila. Es la evidencia que cita extracted_fields con source_ref_type = TABLE_CELL.';
comment on column public.table_cells.cell_id is 'table_id + fila + columna (…_t00_r03_c02)';
comment on column public.table_cells.table_id is 'Tabla a la que pertenece → detected_tables';
comment on column public.table_cells.page_id is 'Página → pages';
comment on column public.table_cells.doc_id is 'Documento → documents';
comment on column public.table_cells.tag is 'Equipo';
comment on column public.table_cells.rev is 'Revisión';
comment on column public.table_cells.row_idx is 'Fila, desde 0 y contando la cabecera: la misma posición que en detected_tables.cells';
comment on column public.table_cells.col_idx is 'Columna, desde 0';
comment on column public.table_cells.row_span is 'Filas que ocupa la celda (1 si no está combinada). Una celda combinada sale de las líneas de la rejilla: casillas vecinas sin la línea que las separa (dibujada en el resto de la tabla) y con un solo texto; Azure DI las da directamente. La celda va en su esquina de arriba a la izquierda, con la caja de todo el grupo, y las posiciones que tapa no tienen fila';
comment on column public.table_cells.col_span is 'Columnas que ocupa la celda (1 si no está combinada). Mismo criterio que row_span: un rótulo de grupo encima de varias columnas, un rating común a varias boquillas';
comment on column public.table_cells.is_header is 'Si row_idx < detected_tables.header_levels. Una tabla sin cabecera tiene header_levels = 0 y ninguna de sus filas se descarta como cabecera';
comment on column public.table_cells.header_text is 'Cabecera de su columna, con los niveles unidos (detected_tables.header)';
comment on column public.table_cells.column_role is 'Papel de su columna (detected_tables.column_roles): MARK · QTY · SIZE · OD (diámetro exterior) · RATING · FACING · TYPE · SCHEDULE · PROJECTION · REINFORCEMENT · SERVICE · REMARKS · STANDARD · ORIENTATION · ELEVATION · X · Y · Z · FORCE · MOMENT (tablas de cargas) · LINE_NO (nº de línea del formulario) · REVISION (columna REV) · UNKNOWN. Sale de la cabecera y, en tablas de boquillas, de los valores de la columna si la cabecera no lo dice. MARK solo está en la columna que de verdad trae marcas';
comment on column public.table_cells.row_key is 'Marca de la fila (N1, K3B, L1-6, SV1÷8): el valor de la columna MARK sin la descripción que lo acompañe, nunca el texto de la primera celda. Es el mismo en todas las filas que tapa una marca combinada y en una fila de continuación (sin marca propia y solo con texto: servicio, notas), que lleva el de la fila de arriba. Nulo en la cabecera y si la tabla no tiene columna MARK';
comment on column public.table_cells.text is 'Contenido de la celda: el mismo texto que detected_tables.cells, ya limpio (no el crudo de text_spans.text_raw). Vacío si no tiene texto';
comment on column public.table_cells.value_state is 'VALUE · EMPTY · HOLD · TBD · NOT_APPLICABLE. Una casilla con HOLD no es una casilla vacía';
comment on column public.table_cells.numeric_value is 'Valor numérico si el texto lo contiene (3200)';
comment on column public.table_cells.unit_hint is 'Unidad deducida de la celda o, si no la lleva, de su cabecera (ELEV. (mm)): mm · " · ft-in · ° · # · bar · kg/cm² · kPa · kg';
comment on column public.table_cells.bbox_pt is 'Posición de la celda en la página: {"x0", "y0", "x1", "y1"} en puntos. Es lo que el visor resalta';
comment on column public.table_cells.span_ids is 'Fragmentos de texto que forman la celda → text_spans (vacío si la celda está vacía)';
comment on column public.table_cells.method is 'De dónde sale el texto de la celda: PDF_TEXT · FONT_MAP_FIX (texto reparado, ruta B) · OCR_TESSERACT · AZURE_DI (OCR, ruta C) · CLAUDE_VISION (leída con visión, rutas C y mixta). En una página mixta puede no coincidir con detected_tables.method. Distinto de PDF_TEXT = dato no garantizado';

alter table public.equipment enable row level security;
alter table public.documents enable row level security;
alter table public.classifications enable row level security;
alter table public.pages enable row level security;
alter table public.page_regions enable row level security;
alter table public.page_tiles enable row level security;
alter table public.text_spans enable row level security;
alter table public.detected_tables enable row level security;
alter table public.table_cells enable row level security;

-- =====================================================================================
-- Fases 02 y 03 · el JSON del equipo: crudo, definitivo, sus versiones y las preguntas
-- =====================================================================================

create table if not exists public.extractions (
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
  constraint fk_extractions_equipment_id foreign key (equipment_id) references public.equipment (equipment_id),
  constraint fk_extractions_profile_id foreign key (profile_id) references public.processing_profiles (profile_id)
);
create index if not exists ix_extractions_tag_rev on public.extractions (tag, rev);
create index if not exists ix_extractions_equipment_id on public.extractions (equipment_id);
create index if not exists ix_extractions_profile_id on public.extractions (profile_id);
create index if not exists ix_extractions_job_id on public.extractions (job_id);

comment on table public.extractions is 'Silver · 1 fila = una extracción completa: el JSON crudo que produjo el extractor determinista para una orden. No se modifica nunca: la inferencia lo lee y escribe el JSON definitivo en validated_extractions.';
comment on column public.extractions.extraction_id is 'Identificador de la extracción';
comment on column public.extractions.job_id is 'Orden que la produjo → ops.extraction_jobs (clave foránea pendiente de la migración de ops)';
comment on column public.extractions.attempt_id is 'Intento que la produjo → ops.extraction_attempts (clave foránea pendiente de la migración de ops)';
comment on column public.extractions.equipment_id is 'Equipo → equipment. Lo usará RLS para filtrar por equipo';
comment on column public.extractions.tag is 'Equipo';
comment on column public.extractions.rev is 'Revisión';
comment on column public.extractions.profile_id is 'Perfil con el que se extrajo → processing_profiles';
comment on column public.extractions.extractor_version is 'Versión de las reglas del extractor';
comment on column public.extractions.schema_version is 'Versión del esquema del JSON (capa A, lecturas)';
comment on column public.extractions.class_seen is 'Clase de equipo que el extractor ve en el plano. Si no coincide con la de equipment, es señal de mala clasificación';
comment on column public.extractions.payload is 'El JSON crudo, tal como salió del extractor. Inmutable';
comment on column public.extractions.json_path is 'Copia del JSON en Storage (bucket extractions)';
comment on column public.extractions.json_sha256 is 'Hash del JSON crudo. La inferencia lo copia en inputs.readings_sha256';
comment on column public.extractions.n_fields is 'Campos extraídos';
comment on column public.extractions.n_required_missing is 'Campos obligatorios del perfil que faltan. Si son muchos, el equipo vuelve a clasificación';
comment on column public.extractions.overall_confidence_raw is 'Confianza global declarada por el extractor, sin calibrar';
comment on column public.extractions.status is 'EXTRACTED (recién salido del extractor) · INFERRED (la inferencia ya lo ha leído) · SUPERSEDED (hay una extracción más nueva)';
comment on column public.extractions.created_at is 'Cuándo se generó';

-- ---------------------------------------------------------------- validated_extractions
create table if not exists public.validated_extractions (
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
  constraint fk_validated_extractions_extraction_id foreign key (extraction_id) references public.extractions (extraction_id),
  constraint fk_validated_extractions_equipment_id foreign key (equipment_id) references public.equipment (equipment_id),
  constraint fk_validated_extractions_profile_id foreign key (profile_id) references public.processing_profiles (profile_id)
);
create index if not exists ix_validated_extractions_tag_rev on public.validated_extractions (tag, rev);
create index if not exists ix_validated_extractions_extraction_id on public.validated_extractions (extraction_id);
create index if not exists ix_validated_extractions_equipment_id on public.validated_extractions (equipment_id);
create index if not exists ix_validated_extractions_profile_id on public.validated_extractions (profile_id);

comment on table public.validated_extractions is 'Silver · 1 fila = un JSON definitivo: el que escribe la inferencia a partir de un JSON crudo de extractions. Es la versión 0. No se modifica nunca: los cambios del ingeniero crean versiones nuevas en modified_extractions.';
comment on column public.validated_extractions.validated_extraction_id is 'Identificador del JSON definitivo';
comment on column public.validated_extractions.extraction_id is 'JSON crudo del que parte → extractions';
comment on column public.validated_extractions.equipment_id is 'Equipo → equipment. Lo usará RLS para filtrar por equipo';
comment on column public.validated_extractions.tag is 'Equipo';
comment on column public.validated_extractions.rev is 'Revisión';
comment on column public.validated_extractions.profile_id is 'Perfil del equipo → processing_profiles';
comment on column public.validated_extractions.inference_version is 'Versión del proceso de inferencia';
comment on column public.validated_extractions.model is 'Modelo del juez si revisó algún caso; nulo si todo fue determinista';
comment on column public.validated_extractions.schema_version is 'Versión del esquema del JSON (capa B, modelo)';
comment on column public.validated_extractions.payload is 'El JSON definitivo (versión 0). Inmutable. El motor IFC lo lee cuando su orden dice VALIDATED';
comment on column public.validated_extractions.json_sha256 is 'Hash del JSON definitivo: garantiza que lo que se compila, revisa y aprueba es exactamente esto';
comment on column public.validated_extractions.n_fields is 'Campos del JSON definitivo';
comment on column public.validated_extractions.n_fields_changed is 'Campos que la inferencia añadió o corrigió respecto al JSON crudo: n_fields_rules + n_fields_judge';
comment on column public.validated_extractions.n_fields_rules is 'Campos que añadió o corrigió una regla determinista (value_origin INFERENCE)';
comment on column public.validated_extractions.n_fields_judge is 'Campos en los que el juez eligió otro valor ya leído (value_origin JUDGE)';
comment on column public.validated_extractions.n_required_missing is 'Campos obligatorios del perfil que siguen faltando';
comment on column public.validated_extractions.overall_confidence is 'Confianza global del JSON definitivo';
comment on column public.validated_extractions.status is 'VALIDATED (recién escrito) · MODIFIED (tiene al menos una versión en modified_extractions) · APPROVED · REJECTED · SUPERSEDED';
comment on column public.validated_extractions.review_status is 'Triaje: AUTO_APPROVED (nada que preguntar: listo sin humano; no cuenta como verdad firmada para aprender) · NEEDS_REVIEW (tiene preguntas abiertas en review_questions)';
comment on column public.validated_extractions.n_open_questions is 'Preguntas sin contestar sobre este JSON y sus versiones';
comment on column public.validated_extractions.created_at is 'Cuándo se escribió';

-- ---------------------------------------------------------------- modified_extractions
create table if not exists public.modified_extractions (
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
    references public.validated_extractions (validated_extraction_id),
  constraint fk_modified_extractions_base_modification_id foreign key (base_modification_id)
    references public.modified_extractions (modification_id) deferrable initially deferred,
  constraint fk_modified_extractions_equipment_id foreign key (equipment_id) references public.equipment (equipment_id)
);
create index if not exists ix_modified_extractions_tag_rev on public.modified_extractions (tag, rev);
create index if not exists ix_modified_extractions_validated on public.modified_extractions (validated_extraction_id, modified_at);
create index if not exists ix_modified_extractions_base on public.modified_extractions (base_modification_id);
create index if not exists ix_modified_extractions_equipment_id on public.modified_extractions (equipment_id);

comment on table public.modified_extractions is 'Silver · 1 fila = una versión del JSON definitivo tras la instrucción de un ingeniero, con el JSON completo, su id único y el del JSON original. Los campos cambiados van en columnas. Solo se añaden filas: es el historial de versiones.';
comment on column public.modified_extractions.modification_id is 'Id único de esta versión del JSON';
comment on column public.modified_extractions.validated_extraction_id is 'JSON original de la inferencia del que sale esta versión → validated_extractions';
comment on column public.modified_extractions.base_modification_id is 'Versión sobre la que se hizo el cambio; nula si se hizo sobre el JSON original → modified_extractions';
comment on column public.modified_extractions.equipment_id is 'Equipo → equipment. Lo usará RLS para filtrar por equipo';
comment on column public.modified_extractions.tag is 'Equipo';
comment on column public.modified_extractions.rev is 'Revisión';
comment on column public.modified_extractions.instruction is 'Texto literal de la instrucción del ingeniero';
comment on column public.modified_extractions.chatbot_session_id is 'Conversación del asistente en la que se pidió el cambio';
comment on column public.modified_extractions.chatbot_model is 'Modelo del asistente';
comment on column public.modified_extractions.modified_by is 'Usuario que pidió el cambio';
comment on column public.modified_extractions.modified_at is 'Día y hora de la versión. Ordena las versiones de un mismo JSON original';
comment on column public.modified_extractions.n_changes is 'Campos cambiados respecto a la versión de base';
comment on column public.modified_extractions.changed_fields is 'Rutas de los campos cambiados (nozzles[N3].elevation), para filtrar sin abrir changes';
comment on column public.modified_extractions.changes is 'Un elemento por campo cambiado: [{"field_path", "entity_key" (N3), "field_name" (elevation), "change_type" (UPDATE · ADD · DELETE), "value_before" (nulo en ADD), "value_after" (nulo en DELETE), "unit"}]';
comment on column public.modified_extractions.payload is 'JSON definitivo completo de esta versión. Es lo que compila el motor IFC cuando su orden dice MODIFIED. Inmutable';
comment on column public.modified_extractions.json_sha256 is 'Hash de ese JSON. La orden del motor IFC lo copia y el motor no compila si no coincide';

-- ---------------------------------------------------------------- review_questions
create table if not exists public.review_questions (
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
    references public.validated_extractions (validated_extraction_id),
  constraint fk_review_questions_modification_id foreign key (modification_id)
    references public.modified_extractions (modification_id),
  constraint fk_review_questions_result_modification_id foreign key (result_modification_id)
    references public.modified_extractions (modification_id),
  constraint fk_review_questions_equipment_id foreign key (equipment_id) references public.equipment (equipment_id),
  constraint fk_review_questions_result_rule_key foreign key (result_rule_key) references public.inference_rules (rule_key)
);
create index if not exists ix_review_questions_tag_rev on public.review_questions (tag, rev);
create index if not exists ix_review_questions_validated on public.review_questions (validated_extraction_id);
create index if not exists ix_review_questions_modification_id on public.review_questions (modification_id);
create index if not exists ix_review_questions_result_modification_id on public.review_questions (result_modification_id);
create index if not exists ix_review_questions_equipment_status on public.review_questions (equipment_id, status);
create index if not exists ix_review_questions_result_rule_key on public.review_questions (result_rule_key);
create index if not exists ix_review_questions_pattern_key on public.review_questions (pattern_key);

comment on table public.review_questions is 'Silver · 1 fila = una pregunta mínima sobre una versión del JSON definitivo: la duda que más avisos cierra, con sus opciones leídas. Como mucho 3 por equipo para el ingeniero y una consulta técnica para el cliente. Se contesta con un clic. El humano no para la tubería: el IFC sale siempre, y la respuesta entra como una versión nueva en modified_extractions.';
comment on column public.review_questions.question_id is 'Identificador de la pregunta (uuid5 de la versión, el patrón y los campos: relanzar no la duplica)';
comment on column public.review_questions.validated_extraction_id is 'JSON original sobre el que se pregunta → validated_extractions';
comment on column public.review_questions.modification_id is 'Versión concreta si la pregunta sale de una modificación; nula si sale de la de la inferencia → modified_extractions';
comment on column public.review_questions.equipment_id is 'Equipo → equipment. Lo usará RLS para filtrar por equipo';
comment on column public.review_questions.tag is 'Equipo';
comment on column public.review_questions.rev is 'Revisión';
comment on column public.review_questions.audience is 'ENGINEER (lo resuelven los planos) · CLIENT (solo lo sabe el cliente: HOLD, TBD; sale como consulta técnica)';
comment on column public.review_questions.kind is 'CONFLICT · CHECK_FAILED · PROVISIONAL · WEAK_INFERENCE · DATA_ALERT · MISSING';
comment on column public.review_questions.field_paths is 'Campos que decide la respuesta (NOZZLE:N1.s). Una duda repetida en muchas piezas es una sola pregunta';
comment on column public.review_questions.question_text is 'La pregunta en una línea, por plantilla';
comment on column public.review_questions.options is 'Opciones cerradas, cada una con el sitio del plano de donde sale: [{"option_id", "label", "value_num", "value_text", "unit", "source_doc_id", "source_page_id", "source_bbox_pt" {"x0", "y0", "x1", "y1"}, "source_ref", "source_tile_path" (tesela de page_tiles que contiene la caja: el recorte que se enseña con la opción; nulo si no cita un sitio del plano)}]';
comment on column public.review_questions.current_option_id is 'La opción que usa el modelo mientras nadie contesta';
comment on column public.review_questions.closes_issues is 'Avisos que se cierran al contestarla';
comment on column public.review_questions.priority is 'Avisos que cierra × gravedad × impacto en el IFC. Ordena las preguntas';
comment on column public.review_questions.asked_by is 'RULES (la capa de inferencia) · JUDGE (el juez contestó REVIEW)';
comment on column public.review_questions.judge_reason is 'Motivo del juez si la abrió él';
comment on column public.review_questions.pattern_key is 'La duda sin el equipo (NOZZLE.facing|MISSING): agrupa la misma pregunta en todo el proyecto';
comment on column public.review_questions.allow_project_scope is 'Si la respuesta puede valer para el proyecto: solo convenciones (tipo de brida, cara…), nunca medidas de la pieza';
comment on column public.review_questions.status is 'OPEN · SENT_TO_CLIENT · ANSWERED · CLOSED_BY_OTHER (otra respuesta la resolvió al recalcular) · SUPERSEDED · DISMISSED';
comment on column public.review_questions.answer_option_id is 'Opción elegida';
comment on column public.review_questions.answer_value is 'Valor escrito a mano o respuesta del cliente';
comment on column public.review_questions.answer_scope is 'EQUIPMENT (por defecto: solo este plano) · PROJECT (propone regla, con guardarraíles)';
comment on column public.review_questions.answered_by is 'Quién contestó';
comment on column public.review_questions.answered_at is 'Cuándo';
comment on column public.review_questions.result_modification_id is 'Versión que creó la respuesta → modified_extractions';
comment on column public.review_questions.result_rule_key is 'Regla de proyecto que salió de ella → inference_rules';
comment on column public.review_questions.tq_ref is 'Número de la consulta técnica al cliente';
comment on column public.review_questions.created_at is 'Cuándo se abrió';

alter table public.extractions enable row level security;
alter table public.validated_extractions enable row level security;
alter table public.modified_extractions enable row level security;
alter table public.review_questions enable row level security;

-- =====================================================================================
-- Fase 04 · Motor IFC: el JSON desglosado (extracted_fields) por un lado y el IFC por otro
-- =====================================================================================

create table if not exists public.extracted_fields (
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
    references public.validated_extractions (validated_extraction_id),
  constraint fk_extracted_fields_modification_id foreign key (modification_id)
    references public.modified_extractions (modification_id),
  constraint fk_extracted_fields_equipment_id foreign key (equipment_id) references public.equipment (equipment_id)
);
create index if not exists ix_extracted_fields_tag_rev on public.extracted_fields (tag, rev);
create index if not exists ix_extracted_fields_validated on public.extracted_fields (validated_extraction_id);
create index if not exists ix_extracted_fields_modification_id on public.extracted_fields (modification_id);
create index if not exists ix_extracted_fields_equipment_id on public.extracted_fields (equipment_id);
-- Búsquedas dentro de fields sin desplegar la tabla (fields @> '[{"entity_key": "N3"}]')
create index if not exists ix_extracted_fields_fields on public.extracted_fields using gin (fields jsonb_path_ops);

comment on table public.extracted_fields is 'Silver · 1 fila = una versión del JSON desglosada (json_id), con sus campos en fields: un elemento por campo con su valor, su unidad y la evidencia. Se genera al escribir cada versión de validated_extractions y modified_extractions; las filas no se actualizan. No la lee el motor IFC: la leen el asistente (busca campos en su versión de base), el visor, el dashboard y el delta.';
comment on column public.extracted_fields.json_id is 'Versión desglosada, una fila por versión: validated_extraction_id en la de la inferencia, modification_id en una modificación';
comment on column public.extracted_fields.source_table is 'De qué tabla sale la versión: VALIDATED (validated_extractions) · MODIFIED (modified_extractions)';
comment on column public.extracted_fields.validated_extraction_id is 'JSON original del que sale la versión → validated_extractions';
comment on column public.extracted_fields.modification_id is 'Versión modificada desglosada; nula en la de la inferencia → modified_extractions';
comment on column public.extracted_fields.equipment_id is 'Equipo → equipment. Lo usará RLS para filtrar por equipo';
comment on column public.extracted_fields.tag is 'Equipo';
comment on column public.extracted_fields.rev is 'Revisión';
comment on column public.extracted_fields.json_sha256 is 'Hash del JSON desglosado: el mismo que el de su fila en validated_extractions o modified_extractions y el de su orden del motor IFC. Si no coincide, el desglose es de otra versión';
comment on column public.extracted_fields.n_fields is 'Campos de la versión (elementos de fields)';
comment on column public.extracted_fields.created_at is 'Cuándo se desglosó';
comment on column public.extracted_fields.fields is $c$Un elemento por campo de la versión. Claves de cada elemento:
field_path (ruta en el JSON: nozzles[N3].elevation) · entity_type (recipiente: SHELL · HEAD · SUPPORT · NOZZLE; rotativo: BASEPLATE · DRIVER · NOZZLE; comunes: EQUIPMENT · PLATFORM · WEIGHT · DESIGN_DATA) · entity_key (qué elemento: N3, TOP_HEAD, SKIRT…; con field_name es la clave para comparar versiones y revisiones) · field_name (qué dato: elevation, orientation, size, rating, inner_diameter…) ·
value_num · value_text · value_state (VALUE · HOLD · TBD · NOT_APPLICABLE · NOT_OBSERVED; un HOLD en el plano no es un campo que falte) · value_origin (EXTRACTOR: tal cual del determinista · INFERENCE: lo añadió o corrigió una regla determinista · JUDGE: el juez eligió otro valor entre los ya leídos, nunca escribe números nuevos · ENGINEER: lo cambió un ingeniero en esta versión o en una anterior) · unit (mm · deg · in · barg · °C · kg) · datum_ref (BTL, TL, EJE, BASE_FALDON, NORTE_HORARIO…) · raw_text (texto literal leído: 4"-300# RF) · method (PDF_TEXT · DECODED_TEXT · OCR · VISION · DEFAULT_NORMA) ·
source_doc_id (→ documents) · source_page_id (→ pages) · source_bbox_pt ({"x0", "y0", "x1", "y1"} en puntos: lo que el visor resalta) · source_ref (id del elemento usado → text_spans · table_cells · page_regions · page_tiles) · source_ref_type (SPAN · TABLE_CELL · REGION · TILE) ·
confidence_raw (declarada por el extractor, sin calibrar) · confidence (calibrada por la inferencia) · validation_status (PENDING · OK · WARNING · CONFLICT · ERROR) · validation_note ·
basis (READ · RECONCILED · HUMAN · DERIVED: cuenta exacta, grado A · STANDARD: tabla de norma, grado B · INFERRED: regla de proyecto o estadística, grado C o D · DEFAULT: valor de referencia, con aviso) · grade (A física o geometría · B norma · C práctica de proyecto o empresa · D estadística; nulo si se leyó) · rule_id (regla con versión que lo puso: GEO.OD_FROM_ID@1…; nulo si se leyó tal cual) · judge_verdict (AGREE · DISAGREE · REVIEW; nulo si el juez no lo revisó) · judge_reason · question_id (pregunta abierta que decide este campo → review_questions; el visor lo marca «pendiente de respuesta»).$c$;

-- ---------------------------------------------------------------- ifc_artifacts
create table if not exists public.ifc_artifacts (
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
  constraint fk_silver_ifc_artifacts_equipment_id foreign key (equipment_id) references public.equipment (equipment_id)
);
create index if not exists ix_silver_ifc_artifacts_tag_rev on public.ifc_artifacts (tag, rev);
create index if not exists ix_silver_ifc_artifacts_equipment_id on public.ifc_artifacts (equipment_id);
create index if not exists ix_silver_ifc_artifacts_snapshot_id on public.ifc_artifacts (snapshot_id);

comment on table public.ifc_artifacts is 'Silver · Historial del motor IFC: una fila por compilación, incluidos DRAFT y REJECTED. Lo publicado está en ifc_models.';
comment on column public.ifc_artifacts.artifact_id is 'ID determinista del artefacto IFC (sha256 truncado de snapshot, content_hash, esquema y versión)';
comment on column public.ifc_artifacts.equipment_id is 'Equipo → equipment. Lo usará RLS para filtrar por equipo';
comment on column public.ifc_artifacts.snapshot_id is 'Versión del JSON compilada (json_id: validated_extraction_id o modification_id). Sin clave foránea: puede apuntar a cualquiera de las dos tablas';
comment on column public.ifc_artifacts.extraction_id is 'JSON definitivo de origen (validated_extraction_id) o, en compilaciones antiguas, el JSON crudo (extraction_id). Sin clave foránea por esa ambigüedad';
comment on column public.ifc_artifacts.tag is 'TAG normalizado del equipo (p. ej. KX-C-0003)';
comment on column public.ifc_artifacts.rev is 'Revisión de ingeniería del equipo';
comment on column public.ifc_artifacts.uri is 'Ruta del fichero model.ifc en Storage (bucket ifc)';
comment on column public.ifc_artifacts.sha256 is 'Hash SHA-256 del fichero IFC generado (el motor es determinista: mismo JSON, mismo fichero)';
comment on column public.ifc_artifacts.ifc_schema is 'Esquema IFC generado: IFC4 o IFC4X3';
comment on column public.ifc_artifacts.compiler_version is 'Versión del motor IFC';
comment on column public.ifc_artifacts.schema_valid is 'G08: true si la validación de esquema pasa con 0 errores';
comment on column public.ifc_artifacts.ids_valid is 'G09: true si cumple las reglas IDS';
comment on column public.ifc_artifacts.status is 'DRAFT · VALIDATED · REJECTED';
comment on column public.ifc_artifacts.created_at is 'Momento de compilación (determinista: lo fija el motor, no la base de datos)';

-- ---------------------------------------------------------------- ifc_component_map
create table if not exists public.ifc_component_map (
  artifact_id     text not null,
  equipment_id    text,
  component_id    text not null,
  ifc_global_id   text not null,
  ifc_entity_type text not null,
  port_global_id  text,
  constraint pk_ifc_component_map primary key (artifact_id, component_id),
  constraint fk_ifc_component_map_artifact_id foreign key (artifact_id) references public.ifc_artifacts (artifact_id),
  constraint fk_ifc_component_map_equipment_id foreign key (equipment_id) references public.equipment (equipment_id)
);
create index if not exists ix_ifc_component_map_equipment_id on public.ifc_component_map (equipment_id);
create index if not exists ix_ifc_component_map_global_id on public.ifc_component_map (ifc_global_id);

comment on table public.ifc_component_map is 'Gold · 1 fila = correspondencia componente ↔ GlobalId IFC ↔ puerto, para la trazabilidad, el visor y el MCP.';
comment on column public.ifc_component_map.artifact_id is 'IFC al que pertenece → ifc_artifacts';
comment on column public.ifc_component_map.equipment_id is 'Equipo → equipment. Lo usará RLS para filtrar por equipo';
comment on column public.ifc_component_map.component_id is 'Clave estable del componente (ROOT, SHELL, SKIRT, NOZZLE:N1…)';
comment on column public.ifc_component_map.ifc_global_id is 'GlobalId determinista de la entidad IFC: la misma pieza tiene el mismo GlobalId en todas las revisiones';
comment on column public.ifc_component_map.ifc_entity_type is 'Clase IFC (IfcTank, IfcBuildingElementPart, IfcPipeFitting…)';
comment on column public.ifc_component_map.port_global_id is 'GlobalId del IfcDistributionPort asociado (si es boquilla)';

alter table public.extracted_fields enable row level security;
alter table public.ifc_artifacts enable row level security;
alter table public.ifc_component_map enable row level security;

-- =====================================================================================
-- Fase 05 · Validación del IFC: G10, G11 y publicación (G08 y G09 van en ifc_artifacts)
-- =====================================================================================

create table if not exists public.ifc_inspections (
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
  constraint fk_ifc_inspections_artifact_id foreign key (artifact_id) references public.ifc_artifacts (artifact_id),
  constraint fk_ifc_inspections_equipment_id foreign key (equipment_id) references public.equipment (equipment_id)
);
create index if not exists ix_ifc_inspections_equipment_id on public.ifc_inspections (equipment_id);
create index if not exists ix_ifc_inspections_result on public.ifc_inspections (artifact_id, result);

comment on table public.ifc_inspections is 'Gold · G10 · 1 fila = una comprobación geométrica de ida y vuelta del inspector sobre el IFC materializado.';
comment on column public.ifc_inspections.artifact_id is 'IFC inspeccionado → ifc_artifacts';
comment on column public.ifc_inspections.equipment_id is 'Equipo → equipment. Lo usará RLS para filtrar por equipo';
comment on column public.ifc_inspections.component_id is 'Clave estable del componente (ROOT, SHELL, SKIRT, NOZZLE:N1…)';
comment on column public.ifc_inspections.check_code is 'Código de medición: UNIT_SCALE, SHELL_OD, TL_TL, SKIRT_HEIGHT, BASE_RING_OD, NOZZLE_XYZ_ERR, NOZZLE_DIR_ERR, FLANGE_OD…';
comment on column public.ifc_inspections.expected_value is 'Valor esperado según el JSON definitivo';
comment on column public.ifc_inspections.measured_value is 'Valor medido sobre la malla real del IFC';
comment on column public.ifc_inspections.unit is 'Unidad de la medición (mm, deg, m/unit)';
comment on column public.ifc_inspections.error_abs is 'Error absoluto medido';
comment on column public.ifc_inspections.tolerance is 'Tolerancia aplicada';
comment on column public.ifc_inspections.result is 'PASS · FAIL · UNKNOWN';
comment on column public.ifc_inspections.method is 'Método de medición (trimesh_world_mm, ifc_port_placement, ifc_unit_assignment)';
comment on column public.ifc_inspections.inspected_at is 'Momento de la inspección';

-- ---------------------------------------------------------------- reference_comparisons (G11)
create table if not exists public.reference_comparisons (
  artifact_id   text not null,
  equipment_id  text,
  reference_uri text,
  status        text not null,
  metrics       jsonb,
  notes         text,
  compared_at   timestamptz,
  constraint pk_reference_comparisons primary key (artifact_id),
  constraint fk_reference_comparisons_artifact_id foreign key (artifact_id) references public.ifc_artifacts (artifact_id),
  constraint fk_reference_comparisons_equipment_id foreign key (equipment_id) references public.equipment (equipment_id)
);
create index if not exists ix_reference_comparisons_equipment_id on public.reference_comparisons (equipment_id);

comment on table public.reference_comparisons is 'Gold · G11 · 1 fila = resultado de la comparación por malla frente al IFC de referencia del equipo.';
comment on column public.reference_comparisons.artifact_id is 'IFC comparado → ifc_artifacts';
comment on column public.reference_comparisons.equipment_id is 'Equipo → equipment. Lo usará RLS para filtrar por equipo';
comment on column public.reference_comparisons.reference_uri is 'Ruta del IFC de referencia, si existe';
comment on column public.reference_comparisons.status is 'PASS · FAIL · SKIPPED_REFERENCE_UNAVAILABLE · REFERENCE_INCOMPATIBLE · REFERENCE_UNREADABLE';
comment on column public.reference_comparisons.metrics is 'Métricas frente a la referencia, nombre → número (score, chamfer_mean_mm, iou, nozzle_pos_mean_mm…)';
comment on column public.reference_comparisons.notes is 'Diagnóstico o motivo de incompatibilidad u omisión';
comment on column public.reference_comparisons.compared_at is 'Momento de la comparación';

-- ---------------------------------------------------------------- ifc_models (publicación)
create table if not exists public.ifc_models (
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
  constraint fk_ifc_models_artifact_id foreign key (artifact_id) references public.ifc_artifacts (artifact_id),
  constraint fk_ifc_models_equipment_id foreign key (equipment_id) references public.equipment (equipment_id)
);
create index if not exists ix_ifc_models_tag_rev on public.ifc_models (tag, rev);
create index if not exists ix_ifc_models_artifact_id on public.ifc_models (artifact_id);

comment on table public.ifc_models is 'Gold · IFC definitivo: como máximo una fila por equipo y revisión. Se publica desde ifc_artifacts solo si pasa G08, G09 y G10, y G11 o no hay referencia comparable.';
comment on column public.ifc_models.artifact_id is 'Compilación publicada → ifc_artifacts';
comment on column public.ifc_models.equipment_id is 'Equipo → equipment. Lo usará RLS para filtrar por equipo';
comment on column public.ifc_models.snapshot_id is 'Versión del JSON compilada (json_id: validated_extraction_id o modification_id)';
comment on column public.ifc_models.extraction_id is 'JSON definitivo de origen (validated_extraction_id) o el JSON crudo en compilaciones antiguas';
comment on column public.ifc_models.tag is 'TAG normalizado del equipo (p. ej. KX-C-0003)';
comment on column public.ifc_models.rev is 'Revisión de ingeniería del equipo';
comment on column public.ifc_models.uri is 'Ruta del fichero model.ifc en Storage (bucket ifc)';
comment on column public.ifc_models.sha256 is 'Hash SHA-256 del fichero IFC';
comment on column public.ifc_models.ifc_schema is 'Esquema IFC: IFC4 o IFC4X3';
comment on column public.ifc_models.compiler_version is 'Versión del motor IFC';
comment on column public.ifc_models.schema_valid is 'G08: true si la validación de esquema pasa con 0 errores';
comment on column public.ifc_models.ids_valid is 'G09: true si cumple las reglas IDS';
comment on column public.ifc_models.status is 'Estado de la compilación publicada (VALIDATED)';
comment on column public.ifc_models.created_at is 'Momento de compilación';

alter table public.ifc_inspections enable row level security;
alter table public.reference_comparisons enable row level security;
alter table public.ifc_models enable row level security;

-- =====================================================================================
-- Fase 06 · Revisión: delta entre revisiones
-- =====================================================================================

create table if not exists public.revision_diffs (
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
  constraint fk_revision_diffs_artifact_id foreign key (artifact_id) references public.ifc_artifacts (artifact_id),
  constraint fk_revision_diffs_previous_artifact_id foreign key (previous_artifact_id) references public.ifc_artifacts (artifact_id),
  constraint fk_revision_diffs_equipment_id foreign key (equipment_id) references public.equipment (equipment_id)
);
create index if not exists ix_revision_diffs_tag_rev_to on public.revision_diffs (tag, rev_to);
create index if not exists ix_revision_diffs_artifact_id on public.revision_diffs (artifact_id);
create index if not exists ix_revision_diffs_previous_artifact_id on public.revision_diffs (previous_artifact_id);
create index if not exists ix_revision_diffs_equipment_id on public.revision_diffs (equipment_id);

comment on table public.revision_diffs is 'Gold · 1 fila = comparación semántica y 3D entre la revisión anterior y la actual de un equipo: cambios por causa raíz, resumen ejecutivo, IFC coloreado y BCF.';
comment on column public.revision_diffs.diff_id is 'ID determinista de la comparación entre revisiones';
comment on column public.revision_diffs.artifact_id is 'IFC de la revisión actual → ifc_artifacts';
comment on column public.revision_diffs.previous_artifact_id is 'IFC de la revisión anterior, si existe → ifc_artifacts';
comment on column public.revision_diffs.equipment_id is 'Equipo → equipment. Lo usará RLS para filtrar por equipo';
comment on column public.revision_diffs.tag is 'TAG normalizado del equipo';
comment on column public.revision_diffs.rev_from is 'Revisión anterior (p. ej. 1)';
comment on column public.revision_diffs.rev_to is 'Revisión actual (p. ej. 2)';
comment on column public.revision_diffs.has_changes is 'True si hay cambios de ingeniería confirmados';
comment on column public.revision_diffs.n_root_causes is 'Número de cambios por causa raíz';
comment on column public.revision_diffs.n_changes_total is 'Total de cambios, incluidos los derivados';
comment on column public.revision_diffs.n_pending is 'Cambios pendientes de confirmar por baja confianza';
comment on column public.revision_diffs.n_administrative is 'Cambios administrativos (cajetín, fechas, firmas)';
comment on column public.revision_diffs.headline is 'Resumen ejecutivo de una línea';
comment on column public.revision_diffs.diff_ifc_uri is 'Ruta en Storage (bucket ifc) del model_diff.ifc coloreado (verde, ámbar y rojo fantasma)';
comment on column public.revision_diffs.bcf_uri is 'Ruta en Storage (bucket reports) del changes.bcf, con una cámara por cambio';
comment on column public.revision_diffs.changes_json is 'Delta de revisión completo (RevisionDelta)';
comment on column public.revision_diffs.ifc_diff_json is 'Diff geométrico y de propiedades IFC↔IFC por GlobalId';
comment on column public.revision_diffs.summary_json is 'Resumen ejecutivo (ExecutiveSummary) con disciplinas y horas estimadas';
comment on column public.revision_diffs.compared_at is 'Momento de la comparación';

alter table public.revision_diffs enable row level security;

-- =====================================================================================
-- Permisos sobre las tablas recién creadas
-- =====================================================================================

do $$
declare
  t record;
begin
  for t in select tablename from pg_tables where schemaname = 'public' loop
    execute format('revoke all on public.%I from anon, authenticated', t.tablename);
    execute format('grant all on public.%I to service_role', t.tablename);
  end loop;
end
$$;
