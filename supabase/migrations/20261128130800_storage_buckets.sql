-- =====================================================================================
-- Storage · buckets de ficheros (sustituyen a los Volumes de Databricks)
-- =====================================================================================
--   documents    PDF y demás ficheros recibidos (bronze.documents.storage_path)
--   pages        PNG de la vista general y de las teselas de cada página (silver.pages, silver.page_tiles)
--   extractions  copias de los JSON y salidas del extractor (silver.extractions.json_path)
--   ifc          IFC compilados, publicados y model_diff.ifc (silver.ifc_artifacts, gold.ifc_models, gold.revision_diffs)
--   reports      informes por versión y compilación, y BCF de cambios
-- Todos privados: storage.objects tiene RLS y no hay políticas, así que solo entra la clave secreta (worker). El
-- acceso de la web llegará con sec, mediante políticas o URL firmadas. El tamaño máximo es el global del proyecto.
-- =====================================================================================

insert into storage.buckets (id, name, public)
values
  ('documents',   'documents',   false),
  ('pages',       'pages',       false),
  ('extractions', 'extractions', false),
  ('ifc',         'ifc',         false),
  ('reports',     'reports',     false)
on conflict (id) do nothing;
