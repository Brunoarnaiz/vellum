"""Constantes de la fase 01 y dónde deja cada cosa en Storage. Lo que cambia entre entornos va por variable de entorno.

Storage (claves dentro de cada bucket; es lo que guardan las columnas *_path):

    documents/datos_reto/<carpetas>/<fichero>                      carga inicial del reto (source_area DATOS_RETO)
    documents/uploads/planos/<plano>/rev<N>/<subida>/<fichero>     revisiones añadidas a un plano (UPLOAD)
    documents/uploads/<lo que sea>                                 otras subidas (UPLOAD)
    documents/…/<TAG>.ifcZIP                                       IFC de referencia que no cabe en Storage, comprimido
    pages/<PREPROC_VERSION>/<doc_id>/p001_overview.png             vista general de cada página
    pages/<PREPROC_VERSION>/<doc_id>/tiles/p001_r00c00.png         recortes a 300 ppp
"""

from __future__ import annotations

import os
from pathlib import Path

PREPROC_VERSION = "v1"          # cambia si cambia la lógica del preprocesado: las filas nuevas conviven con las viejas
TILE_DPI = 300                   # resolución de los recortes
TILE_MAX_PX = 2576               # lado máximo de un recorte (límite de visión de los LLM)
TILE_OVERLAP_PT = 36.0           # solape entre recortes vecinos (0,5"): ninguna cota queda partida
OVERVIEW_MAX_PX = 2576           # lado máximo de la vista general
ANALYSIS_DPI = 100               # render interno para medir tinta (no se guarda)

# Rutas B y C (OCR)
OCR_DPI = 300                    # resolución a la que se lee la página entera (ruta C)
OCR_TILE_PX = 2400               # lado de cada recorte que lee el OCR
OCR_OVERLAP_PT = 96.0            # solape entre recortes del OCR: una palabra larga cabe entera en alguno
OCR_MIN_CONF = 0.70              # confianza mínima de una palabra de OCR (las de un carácter piden 0,90)
CROP_TEXT_PX = 40                # altura del texto en los recortes de una línea (ruta B)
FONTFIX_MIN_SHARE = 0.5          # ruta B: la letra ganadora de un código necesita al menos la mitad de los votos
AZURE_DPI = 300                  # resolución de la página que se envía a Document Intelligence
AZURE_MAX_PX = 9900              # lado máximo de la imagen (el servicio admite 10 000 px): un A0 queda a ~210 ppp
AZURE_MIN_CONF = 0.5             # confianza mínima de una palabra de Document Intelligence
VISION_DPI = 300                 # resolución del recorte de tabla que lee el modelo con visión
VISION_MIN_DPI = 250             # por debajo (tabla muy ancha), se usa directamente el modelo de reserva
VISION_MAX_ROWS = 20             # filas por recorte: tablas largas se leen por trozos
VISION_MAX_TOKENS = 16000        # tope de la respuesta de cada recorte (incluye el razonamiento del modelo)
FONTFIX_PAGE_OK = 0.15           # ruta B: una página queda reparada si le quedan menos de un 15 % de palabras ilegibles

# Storage
BUCKET_DOCUMENTS = "documents"
BUCKET_PAGES = "pages"
DATOS_RETO = "datos_reto"        # carpeta de la carga inicial en el bucket documents
UPLOADS = "uploads"              # carpeta de lo subido después
DERIVED_ROOT = PREPROC_VERSION   # carpeta de las imágenes de esta versión del preprocesado en el bucket pages


def storage_max_bytes() -> int:
    """Tamaño máximo de un fichero en Storage: VELLUM_STORAGE_MAX_MB o 50 (el límite del plan gratuito de Supabase).
    Un IFC más grande se sube comprimido como .ifcZIP (ver ``cli.cmd_upload``)."""
    return int(float(os.environ.get("VELLUM_STORAGE_MAX_MB") or 50) * 1024 * 1024)


def out_dir() -> Path:
    """Carpeta local de trabajo (imágenes antes de subirlas, simulaciones): VELLUM_OUT_DIR o out/ingesta."""
    return Path(os.environ.get("VELLUM_OUT_DIR") or "out/ingesta")
