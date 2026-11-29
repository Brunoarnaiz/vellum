#!/usr/bin/env bash
# Despliega la API de Datum en Vercel (proyecto vellum-datum, región dub1, al lado de Supabase en eu-west-1).
#
#   apps/datum-api/desplegar.sh [carpeta-de-montaje]
#
# Monta una carpeta con index.py, requirements.txt, vercel.json y solo la parte de vellum que usa Datum
# (core y fase06_revision/{api,datum}: sin ifcopenshell, numpy ni las demás fases) y la despliega en producción.
# Necesita VERCEL_TOKEN y VERCEL_SCOPE en el entorno o en el .env de la raíz. Las variables del proyecto en Vercel
# (DATABASE_URL, SUPABASE_URL, SUPABASE_SECRET_KEY, SUPABASE_PUBLISHABLE_KEY, VERCEL_AI_GATEWAY,
# VELLUM_DATUM_MODELO, VELLUM_CACHE_DIR=/tmp/vellum) se ponen una vez con `vercel env add` (ver docs/fases/06-revision.md).
set -euo pipefail

AQUI="$(cd "$(dirname "$0")" && pwd)"
RAIZ="$(cd "$AQUI/../.." && pwd)"
DEST="${1:-$(mktemp -d)/vellum-datum}"
PROYECTO="${VELLUM_DATUM_PROYECTO:-vellum-datum}"

if [[ -z "${VERCEL_TOKEN:-}" || -z "${VERCEL_SCOPE:-}" ]] && [[ -f "$RAIZ/.env" ]]; then
  VERCEL_TOKEN="${VERCEL_TOKEN:-$(grep -m1 '^VERCEL_TOKEN=' "$RAIZ/.env" | cut -d= -f2-)}"
  VERCEL_SCOPE="${VERCEL_SCOPE:-$(grep -m1 '^VERCEL_SCOPE=' "$RAIZ/.env" | cut -d= -f2-)}"
fi
VERCEL_SCOPE="${VERCEL_SCOPE:-brunoarnaizs-projects}"         # el equipo de la web (vellum-five-orcin.vercel.app)
: "${VERCEL_TOKEN:?falta VERCEL_TOKEN}"

mkdir -p "$DEST/vellum/fase06_revision"
cp "$AQUI/index.py" "$AQUI/requirements.txt" "$AQUI/vercel.json" "$DEST/"
cp "$RAIZ/src/vellum/__init__.py" "$DEST/vellum/"
cp "$RAIZ/src/vellum/fase06_revision/__init__.py" "$DEST/vellum/fase06_revision/"
for d in core fase06_revision/api fase06_revision/datum; do
  mkdir -p "$DEST/vellum/$d"
  (cd "$RAIZ/src/vellum/$d" && tar --exclude=__pycache__ -cf - .) | (cd "$DEST/vellum/$d" && tar -xf -)
done
echo "montado en $DEST ($(du -sh "$DEST" | cut -f1))"

cd "$DEST"
vercel link --yes --project "$PROYECTO" --scope "$VERCEL_SCOPE" --token "$VERCEL_TOKEN" >/dev/null
vercel deploy --prod --yes --scope "$VERCEL_SCOPE" --token "$VERCEL_TOKEN"
