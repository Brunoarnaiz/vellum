"""Lectura del PDF: rutas A/B/C (texto, fuentes rotas, escaneado), OCR, líneas raster y regiones de página.

    documento      process_document: mide cada página, elige su ruta y saca las filas de las seis tablas silver
    paginas        fragmentos de texto, visibilidad, calidad del texto, tipo de página e imágenes (vista y recortes)
    fuentes        ruta B: tabla código → letra para fuentes sin Unicode, aprendida con OCR
    ocr            motores de OCR (Tesseract y Azure Document Intelligence) para las rutas B y C
    lineas_raster  líneas de tabla dentro de las imágenes y columnas virtuales (rutas C y mixta)
    regiones       zonas de la página con un solo tipo de información
    texto          utilidades de texto: palabras ilegibles, idiomas, formato de número, número y unidad
    vision         tablas leídas con Claude (solo si se pide --vision haiku)

Viene de hack-tc03: ``ingest/preprocess.py``, ``pages.py``, ``fontfix.py``, ``ocr.py``, ``raster_lines.py``,
``regions.py``, ``textutil.py`` y ``vision.py``.
"""
