"""Fase 02 · Extracción: páginas y tablas → JSON crudo con cita (capa A, lecturas).

Entra: lo que deja la fase 01 (documents, equipment con su perfil, pages, page_regions, text_spans, detected_tables y
page_tiles) y el perfil de processing_profiles.
Sale: una fila de extractions por equipo y revisión del GA, con el JSON crudo (``payload``) validado contra la capa A,
donde cada lectura cita documento, página, caja y fragmento o celda del plano. Copia del JSON y de la traza del
extractor en el bucket extractions.

    ordenes           una orden por equipo y revisión del GA: qué documentos se leen (job_id determinista)
    evidencia         lo que cita la orden, leído del almacén (Evidence)
    determinista/     el extractor por reglas, sin modelos de IA (DeterministicExtractor)
    vocabulario.yaml  cabeceras, notaciones, tipos y etiquetas en todos los idiomas: un plano nuevo se cubre aquí
    extraccion        ejecuta órdenes: valida, guarda en extractions y deja SUPERSEDED las anteriores
    evaluacion        frente a una verdad leída a mano (vive fuera de git, en VELLUM_DATOS/verdad)
    cli               python -m vellum extraccion …

Habla con el almacén solo a través de ``vellum.core.almacen``. Viene de hack-tc03: ``extract/``. La cola
(``extraction_jobs``, ``extraction_attempts``), los reintentos y el worker llegan con el orquestador.
"""
