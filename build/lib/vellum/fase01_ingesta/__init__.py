"""Fase 01 · Ingesta: PDF → páginas, texto con coordenadas, tablas y clasificación del documento y del equipo.

Entra: un fichero en el bucket documents de Storage (subido o de la carga del reto).
Sale: documents y equipment (Bronze); pages, page_regions, page_tiles, text_spans, detected_tables y table_cells
(Silver), con las imágenes de cada página en el bucket pages; classifications y las etiquetas de enrutado del equipo
con su perfil de processing_profiles.

    registro       alta e identidad de cada fichero: hash, duplicados, planos y revisiones por el nombre
    revisiones     planos y revisiones: vigente, a cuál sustituye, enlace a mano y «añadir revisión»
    acceso         acceso por plano (plan_acl, plan_members, app_users): el de cada plano nuevo y quién escribe
    nombres        lo que dice el nombre del fichero (TAG, tipo, revisión) y los identificadores estables
    preprocesado/  lectura del PDF: rutas A/B/C, OCR, regiones e imágenes (process_document)
    tablas/        detección de tablas por rejilla y sus celdas
    clasificacion/ paso 2: etiquetas del documento y del equipo, perfil y revisión humana
    config         constantes y dónde deja cada cosa en Storage
    cli            python -m vellum ingesta …

Todo el camino es determinista por defecto; la IA (Azure Document Intelligence, tablas con visión, clasificación con
Claude) solo entra si se pide con su flag. Habla con el almacén solo a través de ``vellum.core.almacen``.

Viene de hack-tc03: ``ingest/``. Los Jobs y el orquestador que encadenan las fases llegan aparte.
"""
