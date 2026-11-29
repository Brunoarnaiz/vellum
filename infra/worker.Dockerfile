# Imagen del worker de vellum: la cola ops.jobs y las fases 01 → 06 encadenadas (python -m vellum worker run).
#
#   docker build -f infra/worker.Dockerfile -t vellum-worker .
#   docker run --rm --env-file .env vellum-worker                       # el worker en marcha
#   docker run --rm --env-file .env vellum-worker worker estado          # cualquier otro comando de python -m vellum
#
# Necesita DATABASE_URL (pooler en modo sesión o conexión directa: el modo transacción no deja escuchar los avisos),
# SUPABASE_URL y SUPABASE_SECRET_KEY. No lleva extras de IA: el worker nunca llama a modelos de pago.
FROM python:3.12-slim

# Tesseract con español e inglés: el OCR de las rutas B y C de la fase 01
RUN apt-get update \
 && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-spa tesseract-ocr-eng \
 && rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    VELLUM_CACHE_DIR=/tmp/vellum/cache \
    VELLUM_OUT_DIR=/tmp/vellum/out

WORKDIR /app

# Dependencias primero (cambian poco: la capa se reutiliza entre despliegues)
COPY pyproject.toml README.md ./
RUN mkdir -p src/vellum && touch src/vellum/__init__.py \
 && pip install ".[almacen,ingesta,validacion,delta]" \
 && pip uninstall -y vellum \
 && rm -rf src build

COPY src ./src
# Las migraciones: el esquema que el almacén local lee para comportarse como Postgres
COPY supabase/migrations ./supabase/migrations
RUN pip install --no-deps . && rm -rf build src/*.egg-info \
 && python -c "import vellum; assert vellum.__version__"

RUN useradd --create-home --uid 10001 vellum && mkdir -p /tmp/vellum && chown -R vellum /tmp/vellum
USER vellum

ENTRYPOINT ["python", "-m", "vellum"]
CMD ["worker", "run"]
