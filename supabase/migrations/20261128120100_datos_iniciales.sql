-- =====================================================================================
-- Vellum · datos iniciales: perfiles de procesado y buckets de Storage
-- =====================================================================================
-- Perfiles (los de GA2MODEL; relanzar no duplica):
--   STATIC_VESSEL     STATIC   · VERTICAL_VESSEL, HORIZONTAL_VESSEL, COLUMN
--   STATIC_TANK       STATIC   · TANK
--   ROTATING_GENERIC  ROTATING · PUMP, COMPRESSOR, TURBINE
--   GENERIC           perfil de reserva (is_fallback): lo que no encaje en ninguno
-- Cómo se elige (fase 01, clasificación): active, match_family = equipment.family y equipment_class dentro de
-- match_classes. Si no encaja ninguno: GENERIC, aviso «perfil de reserva» y NEEDS_REVIEW.
-- required_fields es el mínimo geométrico: medidas, tag, soporte y al menos 3 boquillas con posición y orientación.
-- Un campo con value_state HOLD o TBD cuenta como presente. Las versiones (det_rules_version, supported_layouts,
-- llm_prompt_version) son las de la carga inicial; se ponen al día cuando se migre la fase 02.
--
-- Buckets, todos privados (storage.objects tiene RLS y no hay políticas: solo entra la clave secreta):
--   documents    PDF y demás ficheros recibidos (documents.storage_path)
--   pages        PNG de la vista general y de las teselas (pages, page_tiles)
--   extractions  copias de los JSON y salidas del extractor (extractions.json_path)
--   ifc          IFC compilados, publicados y model_diff.ifc (ifc_artifacts, ifc_models, revision_diffs)
--   reports      informes por versión y compilación, y BCF de cambios
-- =====================================================================================

insert into public.processing_profiles as t (
  profile_id, description, match_family, match_classes, json_schema_version, required_fields,
  det_rules_version, supported_layouts, llm_prompt_version, validation_ruleset, ifc_template,
  review_checklist, is_fallback, active, updated_at
) values
(
  'STATIC_VESSEL',
  'Recipientes a presión verticales y horizontales y columnas: carcasa, fondos, soporte (faldón, patas o sillas) y boquillas',
  'STATIC',
  array['VERTICAL_VESSEL', 'HORIZONTAL_VESSEL', 'COLUMN'],
  'v0',
  array[
    'EQUIPMENT.tag',
    'SHELL.inner_diameter', 'SHELL.tangent_length',
    'HEAD:min2', 'HEAD.type',
    'SUPPORT.type', 'SUPPORT.height',
    'NOZZLE:min3', 'NOZZLE.size', 'NOZZLE.rating', 'NOZZLE.elevation', 'NOZZLE.orientation'
  ],
  null,
  array[]::text[],
  'v0',
  'static_vessel-v0',
  'vessel',
  array[
    'TAG: el del nombre del fichero coincide con el del contenido (tag_source distinto de MISMATCH)',
    'Eje: el eje real coincide con el dibujado (hay columnas verticales dibujadas tumbadas en hoja apaisada)',
    'Datum: las elevaciones se miden desde la referencia que indica el plano (BTL, TL, base del faldón), sin imponer Z = 0 en la base',
    'Boquillas: misma marca y mismos datos en GA, HDM y VESOR, con las marcas normalizadas (N01 = N1, L1-6 = L1 a L6) y los conflictos revisados',
    'Boquillas: ninguna fila es una nota numerada (en algunos GA las notas se llaman N1, N2...)',
    'Orientación: el ángulo de cada boquilla sale de la vista en planta o del VESOR, no de la tabla',
    'Números: separador decimal correcto (1.600 puede ser 1600 mm) y unidades mixtas (mm y pulgadas)',
    'Longitudes: la TL-TL del GA coincide con la del VESOR',
    'Soporte: el tipo (faldón, patas o sillas) se confirma en la vista, no solo en el texto'
  ],
  false,
  true,
  now()
),
(
  'STATIC_TANK',
  'Tanques de almacenamiento de fondo plano (API 650): virolas, techo, fondo anclado y boquillas de virola, fondo y techo',
  'STATIC',
  array['TANK'],
  'v0',
  array[
    'EQUIPMENT.tag',
    'SHELL.inner_diameter', 'SHELL.height',
    'HEAD:min1', 'HEAD.type',
    'SUPPORT.type',
    'NOZZLE:min3', 'NOZZLE.size', 'NOZZLE.rating', 'NOZZLE.elevation', 'NOZZLE.orientation'
  ],
  null,
  array[]::text[],
  'v0',
  'static_tank-v0',
  'tank',
  array[
    'TAG: el del nombre del fichero coincide con el del contenido (la hoja de datos puede citar otro TAG que el plano)',
    'Boquillas: están todas las tablas (virola, fondo, techo fijo y techo flotante) y ninguna boquilla sale dos veces',
    'Tablas en imagen: las tablas pegadas como imagen o giradas 90 grados se han leído con OCR o visión',
    'Texto en trazos: los planos sin texto real se han leído con OCR y sus números se han revisado',
    'Orientación: ángulo de cada boquilla (de la tabla o de la planta) y elevación de las de virola',
    'Revisiones de la HDM: los cambios marcados en rojo o como Deleted están reflejados'
  ],
  false,
  true,
  now()
),
(
  'ROTATING_GENERIC',
  'Máquinas rotativas (bombas, compresores y turbinas) como envolvente simplificada: bancada, carcasa, accionamiento y puntos de conexión',
  'ROTATING',
  array['PUMP', 'COMPRESSOR', 'TURBINE'],
  'v0',
  array[
    'EQUIPMENT.tag', 'EQUIPMENT.overall_height',
    'BASEPLATE.length', 'BASEPLATE.width',
    'NOZZLE:min2', 'NOZZLE.size', 'NOZZLE.rating',
    'NOZZLE.position_x', 'NOZZLE.position_y', 'NOZZLE.position_z', 'NOZZLE.direction'
  ],
  null,
  array[]::text[],
  'v0',
  'rotating-v0',
  'rotating',
  array[
    'TAG: los GA de máquinas suelen no traer TAG en el nombre del fichero, hay que asignarlo a mano',
    'Puntos de conexión: aspiración e impulsión identificadas, con tamaño y rating',
    'Coordenadas: origen y ejes del sistema de referencia de X, Y y Z de los puntos de conexión',
    'Unidades: mm, pies y pulgadas o pulgadas en fracción mezcladas en el mismo plano',
    'Texto fantasma: no se han tomado como datos textos ocultos o duplicados del PDF'
  ],
  false,
  true,
  now()
),
(
  'GENERIC',
  'Perfil de reserva para equipos que no encajan en ningún perfil: medidas generales y boquillas como cajas, siempre con aviso y revisión',
  null,
  array[]::text[],
  'v0',
  array['EQUIPMENT.tag', 'EQUIPMENT.overall_length', 'EQUIPMENT.overall_width', 'EQUIPMENT.overall_height'],
  null,
  array[]::text[],
  'v0',
  'generic-v0',
  'generic_box',
  array[
    'Encaje: confirmar que el equipo no encaja en ningún perfil, o proponer uno nuevo',
    'Medidas generales: largo, ancho y alto del equipo revisados en el plano',
    'Boquillas: las que se hayan sacado van como cajas, revisar su posición'
  ],
  true,
  true,
  now()
)
on conflict (profile_id) do update set
  description         = excluded.description,
  match_family        = excluded.match_family,
  match_classes       = excluded.match_classes,
  json_schema_version = excluded.json_schema_version,
  required_fields     = excluded.required_fields,
  det_rules_version   = excluded.det_rules_version,
  supported_layouts   = excluded.supported_layouts,
  llm_prompt_version  = excluded.llm_prompt_version,
  validation_ruleset  = excluded.validation_ruleset,
  ifc_template        = excluded.ifc_template,
  review_checklist    = excluded.review_checklist,
  is_fallback         = excluded.is_fallback,
  active              = excluded.active,
  updated_at          = now();

-- Comprobaciones de la 0103 que no caben en una restricción de la tabla. Si fallan, la migración se para.
do $$
begin
  if (select count(*) from public.processing_profiles where is_fallback and active) <> 1 then
    raise exception 'public.processing_profiles: tiene que haber exactamente un perfil de reserva activo';
  end if;
  if exists (
    select cls
    from public.processing_profiles, unnest(match_classes) as cls
    where active
    group by cls
    having count(*) > 1
  ) then
    raise exception 'public.processing_profiles: hay una clase en dos perfiles activos';
  end if;
end
$$;

-- ---------------------------------------------------------------- buckets

insert into storage.buckets (id, name, public)
values
  ('documents',   'documents',   false),
  ('pages',       'pages',       false),
  ('extractions', 'extractions', false),
  ('ifc',         'ifc',         false),
  ('reports',     'reports',     false)
on conflict (id) do nothing;
