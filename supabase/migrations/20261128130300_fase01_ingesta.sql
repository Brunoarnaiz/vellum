-- =====================================================================================
-- Fase 01 · Ingesta: documentos, equipos y lo que se lee de cada página
-- =====================================================================================
-- Origen: GA2MODEL 0101 y 0104–0112, en su estado final (columnas añadidas y comentarios vigentes).
--   bronze.equipment         1 fila = un equipo (TAG) con sus etiquetas de enrutado y su perfil
--   bronze.documents         1 fila = un fichero recibido
--   bronze.classifications   1 fila = una propuesta de etiqueta (historial)
--   silver.pages             1 fila = una página, para una versión del preprocesado
--   silver.page_regions      1 fila = una zona de una página con un solo tipo de información
--   silver.page_tiles        1 fila = un recorte rasterizado de una página
--   silver.text_spans        1 fila = un fragmento de texto con su posición
--   silver.detected_tables   1 fila = una tabla detectada, separada en celdas
--   silver.table_cells       1 fila = una celda de una tabla detectada
-- Cambios respecto a Databricks:
--   · Las claves foráneas se hacen cumplir. Las que forman ciclo (page_regions ↔ detected_tables) o apuntan a la
--     misma tabla (documents → documents) son deferrable: se comprueban al cerrar la transacción.
--   · Las cajas STRUCT<x0, y0, x1, y1> van en jsonb {"x0", "y0", "x1", "y1"} (puntos de página).
--   · CLUSTER BY (tag, rev) pasa a índice; las columnas con clave foránea llevan su índice.
--   · bronze.documents.volume_path pasa a storage_path (ruta en Storage, bucket documents).
--   · RLS activado sin políticas: el filtro por equipo o documento llega con sec.
-- =====================================================================================

-- ---------------------------------------------------------------- bronze.equipment
create table if not exists bronze.equipment (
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
  constraint fk_equipment_profile_id foreign key (profile_id) references ref.processing_profiles (profile_id)
);
create index if not exists ix_equipment_tag on bronze.equipment (tag);
create index if not exists ix_equipment_profile_id on bronze.equipment (profile_id);

comment on table bronze.equipment is '1 fila = un equipo (TAG) con sus etiquetas finales de enrutado y el perfil de procesado asignado. Todos sus documentos (GA, HDM, VESOR…) comparten estas etiquetas.';
comment on column bronze.equipment.equipment_id is 'Identificador del equipo';
comment on column bronze.equipment.tag is 'TAG del equipo, único (KX-C-0001)';
comment on column bronze.equipment.family is 'STATIC (recipientes, columnas, tanques) · ROTATING (bombas, compresores, turbinas) · STRUCTURE · UNKNOWN';
comment on column bronze.equipment.equipment_class is 'VERTICAL_VESSEL · HORIZONTAL_VESSEL · COLUMN · TANK · PUMP · COMPRESSOR · TURBINE · UNKNOWN. Ampliable desde el catálogo';
comment on column bronze.equipment.support_type is 'SKIRT (faldón) · LEGS (patas) · SADDLES (sillas) · FLAT_BOTTOM_ANCHORED (tanque anclado) · BASEPLATE_SKID (bancada) · UNKNOWN. Elige la plantilla 3D del soporte';
comment on column bronze.equipment.unit_system is 'METRIC · IMPERIAL · MIXED (lo habitual: cotas en mm y boquillas en pulgadas) · UNKNOWN';
comment on column bronze.equipment.design_code is 'Norma de diseño: ASME_VIII · EN_13445 · API_650 · API_610 · API_617 · OTHER · UNKNOWN';
comment on column bronze.equipment.flange_standard is 'Cómo se expresan las boquillas: ASME_B16_5 (4" 300#) · EN_1092_1 (DN100 PN16) · UNKNOWN. Ojo: hay tablas con cabecera DN y valores en pulgadas';
comment on column bronze.equipment.profile_id is 'Perfil de procesado asignado → ref.processing_profiles';
comment on column bronze.equipment.labels_confidence is 'La confianza más baja entre las etiquetas que deciden el perfil';
comment on column bronze.equipment.signals_agree is 'Si las fuentes (nombre, texto, HDM, visión) coinciden. Si no, va a revisión aunque la confianza sea alta';
comment on column bronze.equipment.classification_status is 'PENDING · AUTO_OK · NEEDS_REVIEW · CONFIRMED · OVERRIDDEN';
comment on column bronze.equipment.label_version is 'Sube cada vez que cambia una etiqueta. Al cambiar, se crean órdenes nuevas (reprocesado)';
comment on column bronze.equipment.reroute_reason is 'Por qué se volvió a clasificar ("faltan 9 de 12 campos con el perfil STATIC_VESSEL")';
comment on column bronze.equipment.review_reason is 'Por qué el equipo necesita revisión humana (NEEDS_REVIEW): fuentes que discrepan, confianza baja o perfil de reserva. Nulo si AUTO_OK; se conserva al confirmarlo o corregirlo';
comment on column bronze.equipment.classified_by is 'system o la persona que confirmó o corrigió';
comment on column bronze.equipment.classified_at is 'Cuándo se fijaron las etiquetas actuales';
comment on column bronze.equipment.created_at is 'Cuándo apareció el equipo por primera vez';

-- ---------------------------------------------------------------- bronze.documents
create table if not exists bronze.documents (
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
  constraint fk_documents_equipment_id foreign key (equipment_id) references bronze.equipment (equipment_id),
  constraint fk_documents_supersedes_doc_id foreign key (supersedes_doc_id) references bronze.documents (doc_id)
    deferrable initially deferred,
  constraint fk_documents_revision_of_doc_id foreign key (revision_of_doc_id) references bronze.documents (doc_id)
    deferrable initially deferred
);
create index if not exists ix_documents_tag_rev on bronze.documents (tag, rev);
create index if not exists ix_documents_equipment_id on bronze.documents (equipment_id);
create index if not exists ix_documents_doc_family_id on bronze.documents (doc_family_id);
create index if not exists ix_documents_content_sha256 on bronze.documents (content_sha256);
create index if not exists ix_documents_supersedes_doc_id on bronze.documents (supersedes_doc_id);
create index if not exists ix_documents_revision_of_doc_id on bronze.documents (revision_of_doc_id);

comment on table bronze.documents is '1 fila = un fichero recibido. Guarda la pista que da el nombre y el tipo final tras clasificar. No se borra nunca; solo cambia su estado.';
comment on column bronze.documents.doc_id is 'Identificador único del documento (UUID)';
comment on column bronze.documents.tag is 'Equipo, sacado del nombre del fichero (KX-C-0001)';
comment on column bronze.documents.equipment_id is 'Equipo al que pertenece → bronze.equipment';
comment on column bronze.documents.doc_type_hint is 'Tipo que sugiere el nombre del fichero. Es solo una pista';
comment on column bronze.documents.doc_type is 'Tipo final tras clasificar: GA · DATASHEET (HDM) · ORIENTATION (VESOR) · STRUCTURE (ESTRUCTURA) · REFERENCE_MODEL (IFC) · VENDOR_PACKAGE · OTHER. Códigos genéricos, no los nombres propios de un proyecto';
comment on column bronze.documents.doc_type_confidence is 'Confianza en doc_type, de 0 a 1';
comment on column bronze.documents.naming_pattern is 'Cómo se interpretó el nombre: STANDARD (GAD_<TAG>_revN) · LEGACY (COMPRESOR-GA2-Rev0) · UNKNOWN';
comment on column bronze.documents.tag_source is 'FILENAME · CONTENT · MISMATCH. El TAG casi nunca aparece en el plano y a veces no coincide con el del nombre';
comment on column bronze.documents.layout_family is 'Plantilla reconocida (GA_BILINGUAL_SINGLE_SHEET, GA_MULTI_SHEET, DS_BLUE_HEADER, DS_API650_FORM…). Decide si el extractor determinista sabe leerlo';
comment on column bronze.documents.text_quality is 'Peor calidad de texto entre sus páginas: TEXT_OK · TEXT_GARBLED · TEXT_OUTLINED · RASTER_ONLY · MIXED';
comment on column bronze.documents.drawn_axis is 'En un GA, eje del equipo tal como está dibujado: AXIS_VERTICAL · AXIS_HORIZONTAL. Puede no coincidir con el real (hay columnas dibujadas tumbadas)';
comment on column bronze.documents.number_format is 'DECIMAL_COMMA · DECIMAL_POINT · MIXED. Imprescindible para leer números: 1.600 puede ser 1600 mm';
comment on column bronze.documents.rev is 'Revisión según el nombre (GA y, a veces, la hoja de datos). Puede empezar en 0';
comment on column bronze.documents.rev_label is 'La revisión tal como viene en el nombre (rev1, Rev0)';
comment on column bronze.documents.languages is 'Idiomas presentes (EN, ES, DE, NL): hay planos bilingües';
comment on column bronze.documents.file_name is 'Nombre original del fichero';
comment on column bronze.documents.file_ext is 'pdf, png, ifc…';
comment on column bronze.documents.source_area is 'De dónde entró: DATOS_RETO (carga inicial por lotes) o UPLOAD (botón subir)';
comment on column bronze.documents.source_folder is 'Carpeta de origen. Pista para clasificar, nunca decisiva';
comment on column bronze.documents.storage_path is 'Ruta del fichero en Storage (bucket documents)';
comment on column bronze.documents.content_sha256 is 'Hash del fichero: detecta duplicados. Nunca hash del texto (dos revisiones pueden tener el mismo texto aunque el dibujo cambie)';
comment on column bronze.documents.size_bytes is 'Tamaño del fichero';
comment on column bronze.documents.page_count is 'Número de páginas';
comment on column bronze.documents.supersedes_doc_id is 'Documento de la revisión anterior del mismo tipo y equipo → bronze.documents';
comment on column bronze.documents.is_latest is 'Si es la versión vigente para ese equipo y tipo';
comment on column bronze.documents.ingest_status is 'UPLOADED · MEASURED (1a terminado: formato y ruta de cada página) · PREPROCESSED (1b terminado: evidencia en silver) · FAILED · DUPLICATE';
comment on column bronze.documents.ingest_error is 'Mensaje de error si FAILED';
comment on column bronze.documents.uploaded_by is 'Quién lo subió (system en la carga inicial)';
comment on column bronze.documents.uploaded_at is 'Cuándo se registró';
comment on column bronze.documents.data_alert is 'Alerta de datos no garantizados: true si alguna página no entró por la ruta A (su texto viene de texto reparado u OCR); false si todas fueron por A; nulo si aún no se ha preprocesado. El documento sigue el proceso igual';
comment on column bronze.documents.data_alert_pages is 'Páginas (page_no) que no entraron por la ruta A';
comment on column bronze.documents.data_alert_detail is 'Aviso legible: «Datos no garantizados: p1 texto reparado (ruta B) · p9-10 OCR (ruta C)…»';
comment on column bronze.documents.doc_family_id is 'Identificador del plano: lo comparten todas las revisiones del mismo plano (mismo equipo y tipo de documento). Estable: sale del TAG y del tipo. Un documento sin TAG es su propia familia. Agrupar por esta columna = una fila por plano';
comment on column bronze.documents.revision_of_doc_id is 'En una revisión, el doc_id del documento original (primera emisión registrada de ese plano) → bronze.documents. Nulo en el original, en los duplicados y en los documentos sin TAG. Es revisión = no nulo';
comment on column bronze.documents.lineage_source is 'Cómo se ligó el documento a su plano (doc_family_id): NAME (propuesto por el nombre del fichero) · MANUAL (fijado a mano) · DASHBOARD (botón añadir revisión) · nulo (sin enlazar: es su propio plano). MANUAL y DASHBOARD no se recalculan';

-- ---------------------------------------------------------------- silver.pages
create table if not exists silver.pages (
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
  constraint fk_pages_doc_id foreign key (doc_id) references bronze.documents (doc_id)
);
create index if not exists ix_pages_tag_rev on silver.pages (tag, rev);
create index if not exists ix_pages_doc_id on silver.pages (doc_id);

comment on table silver.pages is '1 fila = una página de un PDF, para una versión concreta del preprocesado.';
comment on column silver.pages.page_id is 'doc_id + page_no + preproc_version';
comment on column silver.pages.doc_id is 'Documento al que pertenece → bronze.documents';
comment on column silver.pages.tag is 'Equipo (repetido de documents)';
comment on column silver.pages.rev is 'Revisión (repetida de documents)';
comment on column silver.pages.page_no is 'Número de página, empezando en 1';
comment on column silver.pages.preproc_version is 'Versión del preprocesado que generó la fila (v1)';
comment on column silver.pages.width_pt is 'Ancho de la página en puntos';
comment on column silver.pages.height_pt is 'Alto de la página en puntos';
comment on column silver.pages.paper_size is 'A0 · A1 · A2 · A3 · A4 · LETTER · CUSTOM';
comment on column silver.pages.rotation is 'Rotación declarada en el PDF: 0, 90, 180 o 270';
comment on column silver.pages.content_rotation is 'Giro real del dibujo dentro de la hoja, aunque el PDF no lo declare (hay planos girados 90°)';
comment on column silver.pages.text_quality is 'TEXT_OK · TEXT_GARBLED (texto ilegible por fuentes rotas) · TEXT_OUTLINED (texto convertido en trazos) · RASTER_ONLY · MIXED. Se mide en el paso 1a y decide la ruta de la página';
comment on column silver.pages.route is 'Ruta por la que el paso 1b extrajo el texto: PDF_TEXT (A, texto bueno) · FONT_MAP_FIX (B, texto ilegible traducido con una tabla aprendida por OCR) · OCR (C: texto en trazos, página escaneada, o página de B que no quedó legible) · MIXED (A donde hay capa de texto legible, C en el resto). Los recortes se generan siempre';
comment on column silver.pages.n_text_chars is 'Caracteres de texto extraíble (señal para text_quality)';
comment on column silver.pages.garbled_ratio is 'Proporción de palabras ilegibles. Contar caracteres no basta: el texto roto también tiene muchos';
comment on column silver.pages.n_vector_paths is 'Trazos vectoriales (señal para text_quality)';
comment on column silver.pages.raster_coverage is 'Proporción de página cubierta por imágenes, de 0 a 1 (tablas pegadas como imagen, páginas escaneadas)';
comment on column silver.pages.median_font_pt is 'Tamaño de letra mediano. Señal para clasificar: hojas de datos de 5 a 7 pt, planos de 9 a 13 pt';
comment on column silver.pages.page_type is 'Planos: GA_FULL_SHEET · GA_VIEWS_SHEET · GA_TABLES_SHEET · GA_NOTES_SHEET · GA_DETAILS_SHEET · GA_ISOMETRIC_SHEET · ORIENTATION_SHEET · STRUCTURE_SHEET. Hojas de datos: DS_DESIGN · DS_NOZZLES · DS_NOTES · DS_FOUNDATION · DS_SKETCH · DS_CHECKBOX_FORM · DS_PROCESS · DS_ATTACHMENT_SEPARATOR. Además, BLANK';
comment on column silver.pages.page_type_confidence is 'Confianza en page_type, de 0 a 1';
comment on column silver.pages.printed_page_label is 'Paginación impresa en la hoja (PAGE 2 OF 12). Puede no coincidir con page_no si se quitaron portadas';
comment on column silver.pages.overview_path is 'PNG de la vista general en Storage (bucket pages); también la miniatura para clasificar';
comment on column silver.pages.overview_px_w is 'Ancho de la vista general en píxeles (≤ 2576)';
comment on column silver.pages.overview_px_h is 'Alto de la vista general en píxeles';
comment on column silver.pages.raster_dpi is 'Resolución de los recortes (300)';
comment on column silver.pages.processed_at is 'Cuándo se procesó';

-- ---------------------------------------------------------------- bronze.classifications
create table if not exists bronze.classifications (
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
  constraint fk_classifications_doc_id foreign key (doc_id) references bronze.documents (doc_id),
  constraint fk_classifications_equipment_id foreign key (equipment_id) references bronze.equipment (equipment_id),
  constraint fk_classifications_evidence_page_id foreign key (evidence_page_id) references silver.pages (page_id)
);
create index if not exists ix_classifications_doc_id on bronze.classifications (doc_id);
create index if not exists ix_classifications_equipment_id on bronze.classifications (equipment_id);
create index if not exists ix_classifications_evidence_page_id on bronze.classifications (evidence_page_id);

comment on table bronze.classifications is '1 fila = una propuesta de etiqueta hecha por una fuente (nombre, reglas de texto, modelo, humano…). Solo se añaden filas: es el historial que explica cada etiqueta y permite auditar y reenrutar.';
comment on column bronze.classifications.classification_id is 'Identificador de la propuesta';
comment on column bronze.classifications.scope is 'DOCUMENT (tipo de documento, idioma) o EQUIPMENT (familia, clase, medidas, norma)';
comment on column bronze.classifications.doc_id is 'Documento etiquetado o del que sale la evidencia → bronze.documents';
comment on column bronze.classifications.equipment_id is 'Equipo etiquetado → bronze.equipment';
comment on column bronze.classifications.label is 'Documento: DOC_TYPE · LAYOUT_FAMILY · LANGUAGES · NUMBER_FORMAT · DRAWN_AXIS · TAG. Equipo: FAMILY · EQUIPMENT_CLASS · SUPPORT_TYPE · UNIT_SYSTEM · DESIGN_CODE · FLANGE_STANDARD';
comment on column bronze.classifications.value is 'Valor propuesto (COLUMN, MIXED…)';
comment on column bronze.classifications.source is 'FILENAME · TAG · FOLDER · TEXT_RULES · LLM · HUMAN · EXTRACTION_FEEDBACK';
comment on column bronze.classifications.confidence is 'Confianza de la propuesta, de 0 a 1';
comment on column bronze.classifications.evidence_text is 'Texto citado que justifica la etiqueta ("DESIGN CODE: ASME VIII DIV.1"). Obligatorio si la propuesta viene de un modelo';
comment on column bronze.classifications.evidence_page_id is 'Página de la evidencia → silver.pages';
comment on column bronze.classifications.evidence_bbox_pt is 'Dónde está la evidencia en la página: {"x0", "y0", "x1", "y1"} en puntos';
comment on column bronze.classifications.classifier_version is 'Versión de las reglas o del prompt (rules-v1, haiku-prompt-v1)';
comment on column bronze.classifications.model is 'Modelo usado; nulo en reglas y humano';
comment on column bronze.classifications.is_applied is 'Si es la propuesta que acabó aplicándose en equipment o documents';
comment on column bronze.classifications.created_at is 'Cuándo se hizo la propuesta';

-- ---------------------------------------------------------------- silver.page_regions
create table if not exists silver.page_regions (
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
  constraint fk_page_regions_page_id foreign key (page_id) references silver.pages (page_id),
  constraint fk_page_regions_doc_id foreign key (doc_id) references bronze.documents (doc_id)
);
create index if not exists ix_page_regions_tag_rev on silver.page_regions (tag, rev);
create index if not exists ix_page_regions_page_id on silver.page_regions (page_id);
create index if not exists ix_page_regions_doc_id on silver.page_regions (doc_id);
create index if not exists ix_page_regions_table_id on silver.page_regions (table_id);

comment on table silver.page_regions is '1 fila = una zona de una página con un solo tipo de información: una vista del dibujo, una tabla, un bloque de notas o una zona en blanco. Agrupa la evidencia por tipo de información para que el extractor sepa dónde buscar cada dato.';
comment on column silver.page_regions.region_id is 'Identificador de la zona';
comment on column silver.page_regions.page_id is 'Página → silver.pages';
comment on column silver.page_regions.doc_id is 'Documento → bronze.documents';
comment on column silver.page_regions.tag is 'Equipo';
comment on column silver.page_regions.rev is 'Revisión';
comment on column silver.page_regions.region_type is 'Vistas: VIEW_ELEVATION · VIEW_PLAN · VIEW_SECTION · VIEW_END · VIEW_DETAIL · VIEW_ISOMETRIC · VIEW_FOUNDATION · NORTH_SYMBOL. Otras: TABLE · NOTES · LEGEND · TITLE_BLOCK · ANONYMIZED_BLANK · OTHER';
comment on column silver.page_regions.title_text is 'Rótulo de la zona tal como aparece (SECTION FROM … TO …, VISTA SUPERIOR, NOZZLE SCHEDULE)';
comment on column silver.page_regions.bbox_pt is 'Posición de la zona en la página: {"x0", "y0", "x1", "y1"} en puntos';
comment on column silver.page_regions.rotation is 'Giro del contenido de la zona (hay tablas pegadas giradas 90°)';
comment on column silver.page_regions.is_raster is 'Si la zona es una imagen sin texto: hay que leerla con OCR o visión';
comment on column silver.page_regions.is_empty_or_hold is 'Zona presente pero vacía o pendiente (TO BE DEFINED BY CLIENT, HOLD)';
comment on column silver.page_regions.table_id is 'Si la zona es una tabla, su contenido en celdas → silver.detected_tables';
comment on column silver.page_regions.detection_method is 'RULES (rótulos y posición) · VISION · LLM';
comment on column silver.page_regions.confidence is 'Confianza en region_type, de 0 a 1';

-- ---------------------------------------------------------------- silver.page_tiles
create table if not exists silver.page_tiles (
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
  constraint fk_page_tiles_page_id foreign key (page_id) references silver.pages (page_id),
  constraint fk_page_tiles_doc_id foreign key (doc_id) references bronze.documents (doc_id)
);
create index if not exists ix_page_tiles_tag_rev on silver.page_tiles (tag, rev);
create index if not exists ix_page_tiles_page_id on silver.page_tiles (page_id);
create index if not exists ix_page_tiles_doc_id on silver.page_tiles (doc_id);

comment on table silver.page_tiles is '1 fila = un recorte rectangular de una página, rasterizado a alta resolución.';
comment on column silver.page_tiles.tile_id is 'page_id + fila + columna';
comment on column silver.page_tiles.page_id is 'Página a la que pertenece → silver.pages';
comment on column silver.page_tiles.doc_id is 'Documento → bronze.documents';
comment on column silver.page_tiles.tag is 'Equipo';
comment on column silver.page_tiles.rev is 'Revisión';
comment on column silver.page_tiles.grid_row is 'Fila dentro de la rejilla de recortes';
comment on column silver.page_tiles.grid_col is 'Columna dentro de la rejilla de recortes';
comment on column silver.page_tiles.bbox_pt is 'Zona de la página que cubre: {"x0", "y0", "x1", "y1"} en puntos. Es la clave para traducir píxeles a coordenadas de página';
comment on column silver.page_tiles.overlap_pt is 'Solape con los recortes vecinos, para no partir ninguna cota';
comment on column silver.page_tiles.dpi is 'Resolución del recorte (300)';
comment on column silver.page_tiles.px_w is 'Ancho en píxeles (≤ 2576)';
comment on column silver.page_tiles.px_h is 'Alto en píxeles (≤ 2576)';
comment on column silver.page_tiles.image_path is 'PNG del recorte en Storage (bucket pages)';
comment on column silver.page_tiles.ink_ratio is 'Proporción de píxeles no blancos: los recortes casi vacíos (zonas anonimizadas) se descartan';

-- ---------------------------------------------------------------- silver.text_spans
create table if not exists silver.text_spans (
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
  constraint fk_text_spans_page_id foreign key (page_id) references silver.pages (page_id),
  constraint fk_text_spans_doc_id foreign key (doc_id) references bronze.documents (doc_id),
  constraint fk_text_spans_region_id foreign key (region_id) references silver.page_regions (region_id)
    deferrable initially deferred
);
create index if not exists ix_text_spans_tag_rev on silver.text_spans (tag, rev);
create index if not exists ix_text_spans_page_id on silver.text_spans (page_id);
create index if not exists ix_text_spans_doc_id on silver.text_spans (doc_id);
create index if not exists ix_text_spans_region_id on silver.text_spans (region_id);

comment on table silver.text_spans is '1 fila = un fragmento de texto con su posición, de la capa de texto del PDF o del OCR.';
comment on column silver.text_spans.span_id is 'Identificador del fragmento';
comment on column silver.text_spans.page_id is 'Página → silver.pages';
comment on column silver.text_spans.doc_id is 'Documento → bronze.documents';
comment on column silver.text_spans.tag is 'Equipo';
comment on column silver.text_spans.rev is 'Revisión';
comment on column silver.text_spans.region_id is 'Zona en la que está el texto → silver.page_regions';
comment on column silver.text_spans.text_raw is 'Texto tal como sale de la capa del PDF; si la fuente estaba rota, con sus códigos crudos (KZZK^/KE en vez de CORROSION). Nulo en las líneas que vienen del OCR de la página (ruta C)';
comment on column silver.text_spans.text is 'Texto limpio: igual a text_raw (ruta A), traducido con la tabla código → carácter (ruta B) o leído por OCR (ruta C). Nulo si el fragmento sigue ilegible. En símbolos (casillas, flechas) es el carácter tal cual';
comment on column silver.text_spans.decode_method is 'NONE · FONT_MAP_FIX (ruta B: traducido con la tabla código → carácter aprendida con OCR de recortes) · OCR (línea leída por OCR en la ruta C, o fragmento de la ruta B que la tabla no pudo traducir y se leyó de su recorte)';
comment on column silver.text_spans.bbox_pt is 'Posición en la página: {"x0", "y0", "x1", "y1"} en puntos';
comment on column silver.text_spans.angle_deg is 'Ángulo del texto: las cotas verticales van a 90°';
comment on column silver.text_spans.font_size is 'Tamaño de letra en puntos (nulo en las líneas de OCR)';
comment on column silver.text_spans.source is 'De dónde sale la posición: PDF_TEXT (capa de texto del PDF: rutas A y B) · OCR_TESSERACT (OCR local, ruta C) · AZURE_DI (OCR de Document Intelligence, ruta C) · CLAUDE_VISION (texto de una celda de tabla leído con visión en las rutas C y mixta; la caja es la de la celda, sacada de las líneas de la rejilla)';
comment on column silver.text_spans.ocr_confidence is 'Confianza de 0 a 1: del OCR (ruta C o lectura del recorte) o de la traducción de la ruta B (la de la letra menos segura del fragmento). Nulo en la ruta A';
comment on column silver.text_spans.is_visible is 'Si el texto se ve en la página renderizada. Descarta texto fantasma: presente en la capa de texto pero invisible';
comment on column silver.text_spans.token_kind is 'DIMENSION · NOZZLE_MARK · ANGLE · ELEVATION · NPS · DN · RATING · PLACEHOLDER (HOLD, TBD, N/A) · TEXT · SYMBOL (casillas y flechas de fuentes de símbolos). Nulo si el fragmento es ilegible';
comment on column silver.text_spans.numeric_value is 'Valor numérico si el texto lo contiene (3200)';
comment on column silver.text_spans.unit_hint is 'Unidad deducida: mm · " · ft-in · ° · # · bar · kg/cm² · kPa · kg';
comment on column silver.text_spans.original_span is 'Línea anterior al corte por celdas: {"line_id", "text_raw", "text", "bbox_pt"}. line_id es común a sus trozos; text_raw es nulo en OCR y text si es ilegible. Es contexto, no otra fila de evidencia. Nulo en filas no reprocesadas';

-- ---------------------------------------------------------------- silver.detected_tables
create table if not exists silver.detected_tables (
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
  constraint fk_detected_tables_page_id foreign key (page_id) references silver.pages (page_id),
  constraint fk_detected_tables_doc_id foreign key (doc_id) references bronze.documents (doc_id),
  constraint fk_detected_tables_region_id foreign key (region_id) references silver.page_regions (region_id)
    deferrable initially deferred
);
create index if not exists ix_detected_tables_tag_rev on silver.detected_tables (tag, rev);
create index if not exists ix_detected_tables_page_id on silver.detected_tables (page_id);
create index if not exists ix_detected_tables_doc_id on silver.detected_tables (doc_id);
create index if not exists ix_detected_tables_region_id on silver.detected_tables (region_id);

-- La otra mitad del ciclo con page_regions (0101 la dejaba pendiente)
alter table silver.page_regions drop constraint if exists fk_page_regions_table_id;
alter table silver.page_regions add constraint fk_page_regions_table_id
  foreign key (table_id) references silver.detected_tables (table_id) deferrable initially deferred;

comment on table silver.detected_tables is '1 fila = una tabla detectada en una página, ya separada en celdas. Vale igual para la tabla de boquillas de un GA que para las tablas de una hoja de datos. Puede venir pegada como imagen y girada.';
comment on column silver.detected_tables.table_id is 'Identificador de la tabla';
comment on column silver.detected_tables.page_id is 'Página → silver.pages';
comment on column silver.detected_tables.doc_id is 'Documento → bronze.documents';
comment on column silver.detected_tables.tag is 'Equipo';
comment on column silver.detected_tables.rev is 'Revisión';
comment on column silver.detected_tables.bbox_pt is 'Posición de la tabla en la página: {"x0", "y0", "x1", "y1"} en puntos';
comment on column silver.detected_tables.region_id is 'Zona a la que corresponde → silver.page_regions';
comment on column silver.detected_tables.rotation is 'Giro de la tabla (0 o 90): hay cabeceras verticales y tablas pegadas giradas';
comment on column silver.detected_tables.header_levels is 'Filas de cabecera (0 a 6). Cero si una tabla cortada empieza directamente por datos; no se descarta su primera marca. En hojas de datos la cabecera puede ir debajo de identificación y título';
comment on column silver.detected_tables.n_rows is 'Número de filas';
comment on column silver.detected_tables.n_cols is 'Número de columnas';
comment on column silver.detected_tables.header is 'Cabecera detectada, tal cual';
comment on column silver.detected_tables.column_roles is 'Papel normalizado de cada columna: MARK · QTY · SIZE · OD · RATING · FACING · TYPE · SCHEDULE · PROJECTION · REINFORCEMENT · SERVICE · REMARKS · STANDARD · ORIENTATION · ELEVATION · X · Y · Z · FORCE · MOMENT · LINE_NO · REVISION · UNKNOWN. Traduce MARCA, ITEM, Pos., Stutzen o NOZZLE MARK al mismo papel (vocabulario en inglés, español y alemán, el mismo que el del extractor), así el determinista funciona aunque cada plantilla use columnas distintas';
comment on column silver.detected_tables.cells is 'Contenido, fila a fila: array JSON de arrays de texto (las filas pueden tener distinta longitud)';
comment on column silver.detected_tables.table_kind_guess is 'NOZZLE_SCHEDULE · TERMINAL_POINTS · NOZZLE_LOADS · DESIGN_DATA · WEIGHTS · FOUNDATION_LOADS · MATERIALS · BOM · PLATFORMS · ACCESSORIES · WELD_ORIENTATION (soldaduras: no confundir con boquillas) · COG · PROCESS_DATA · REFERENCE_DOCS · NOTES · UNKNOWN';
comment on column silver.detected_tables.method is 'De dónde sale el texto de las celdas: PDF_TEXT · FONT_MAP_FIX (texto reparado, ruta B) · OCR_TESSERACT · AZURE_DI (OCR, ruta C) · CLAUDE_VISION (leída celda a celda con visión, rutas C y mixta; las filas que no cuadraban se quedan con el OCR) · VISION_PENDING (no se pudo leer con código)';
comment on column silver.detected_tables.detection_confidence is 'Confianza de la detección, de 0 a 1';

-- ---------------------------------------------------------------- silver.table_cells
create table if not exists silver.table_cells (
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
  constraint fk_table_cells_table_id foreign key (table_id) references silver.detected_tables (table_id),
  constraint fk_table_cells_page_id foreign key (page_id) references silver.pages (page_id),
  constraint fk_table_cells_doc_id foreign key (doc_id) references bronze.documents (doc_id)
);
create index if not exists ix_table_cells_tag_rev on silver.table_cells (tag, rev);
create index if not exists ix_table_cells_table_id on silver.table_cells (table_id);
create index if not exists ix_table_cells_page_id on silver.table_cells (page_id);
create index if not exists ix_table_cells_doc_id on silver.table_cells (doc_id);
create index if not exists ix_table_cells_role_key on silver.table_cells (column_role, row_key);

comment on table silver.table_cells is '1 fila = una celda de una tabla detectada, con su posición en la página, el papel de su columna y la marca de su fila. Es la evidencia que cita silver.extracted_fields con source_ref_type = TABLE_CELL.';
comment on column silver.table_cells.cell_id is 'table_id + fila + columna (…_t00_r03_c02)';
comment on column silver.table_cells.table_id is 'Tabla a la que pertenece → silver.detected_tables';
comment on column silver.table_cells.page_id is 'Página → silver.pages';
comment on column silver.table_cells.doc_id is 'Documento → bronze.documents';
comment on column silver.table_cells.tag is 'Equipo';
comment on column silver.table_cells.rev is 'Revisión';
comment on column silver.table_cells.row_idx is 'Fila, desde 0 y contando la cabecera: la misma posición que en detected_tables.cells';
comment on column silver.table_cells.col_idx is 'Columna, desde 0';
comment on column silver.table_cells.row_span is 'Filas que ocupa la celda (1 si no está combinada). Una celda combinada sale de las líneas de la rejilla: casillas vecinas sin la línea que las separa (dibujada en el resto de la tabla) y con un solo texto; Azure DI las da directamente. La celda va en su esquina de arriba a la izquierda, con la caja de todo el grupo, y las posiciones que tapa no tienen fila';
comment on column silver.table_cells.col_span is 'Columnas que ocupa la celda (1 si no está combinada). Mismo criterio que row_span: un rótulo de grupo encima de varias columnas, un rating común a varias boquillas';
comment on column silver.table_cells.is_header is 'Si row_idx < detected_tables.header_levels. Una tabla sin cabecera tiene header_levels = 0 y ninguna de sus filas se descarta como cabecera';
comment on column silver.table_cells.header_text is 'Cabecera de su columna, con los niveles unidos (detected_tables.header)';
comment on column silver.table_cells.column_role is 'Papel de su columna (detected_tables.column_roles): MARK · QTY · SIZE · OD (diámetro exterior) · RATING · FACING · TYPE · SCHEDULE · PROJECTION · REINFORCEMENT · SERVICE · REMARKS · STANDARD · ORIENTATION · ELEVATION · X · Y · Z · FORCE · MOMENT (tablas de cargas) · LINE_NO (nº de línea del formulario) · REVISION (columna REV) · UNKNOWN. Sale de la cabecera y, en tablas de boquillas, de los valores de la columna si la cabecera no lo dice. MARK solo está en la columna que de verdad trae marcas';
comment on column silver.table_cells.row_key is 'Marca de la fila (N1, K3B, L1-6, SV1÷8): el valor de la columna MARK sin la descripción que lo acompañe, nunca el texto de la primera celda. Es el mismo en todas las filas que tapa una marca combinada y en una fila de continuación (sin marca propia y solo con texto: servicio, notas), que lleva el de la fila de arriba. Nulo en la cabecera y si la tabla no tiene columna MARK';
comment on column silver.table_cells.text is 'Contenido de la celda: el mismo texto que detected_tables.cells, ya limpio (no el crudo de text_spans.text_raw). Vacío si no tiene texto';
comment on column silver.table_cells.value_state is 'VALUE · EMPTY · HOLD · TBD · NOT_APPLICABLE. Una casilla con HOLD no es una casilla vacía';
comment on column silver.table_cells.numeric_value is 'Valor numérico si el texto lo contiene (3200)';
comment on column silver.table_cells.unit_hint is 'Unidad deducida de la celda o, si no la lleva, de su cabecera (ELEV. (mm)): mm · " · ft-in · ° · # · bar · kg/cm² · kPa · kg';
comment on column silver.table_cells.bbox_pt is 'Posición de la celda en la página: {"x0", "y0", "x1", "y1"} en puntos. Es lo que el visor resalta';
comment on column silver.table_cells.span_ids is 'Fragmentos de texto que forman la celda → silver.text_spans (vacío si la celda está vacía)';
comment on column silver.table_cells.method is 'De dónde sale el texto de la celda: PDF_TEXT · FONT_MAP_FIX (texto reparado, ruta B) · OCR_TESSERACT · AZURE_DI (OCR, ruta C) · CLAUDE_VISION (leída con visión, rutas C y mixta). En una página mixta puede no coincidir con detected_tables.method. Distinto de PDF_TEXT = dato no garantizado';

alter table bronze.equipment enable row level security;
alter table bronze.documents enable row level security;
alter table bronze.classifications enable row level security;
alter table silver.pages enable row level security;
alter table silver.page_regions enable row level security;
alter table silver.page_tiles enable row level security;
alter table silver.text_spans enable row level security;
alter table silver.detected_tables enable row level security;
alter table silver.table_cells enable row level security;
