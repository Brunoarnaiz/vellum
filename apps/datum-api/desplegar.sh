#!/usr/bin/env bash
# Despliega la API de Datum en tu cuenta de Vercel (proyecto VELLUM_DATUM_PROYECTO, por defecto vellum-datum).
# La región está en vercel.json (dub1, Irlanda): ponla al lado de la de tu proyecto de Supabase.
#
#   apps/datum-api/desplegar.sh [carpeta-de-montaje]
#
# Monta una carpeta con index.py, requirements.txt, vercel.json y solo la parte de vellum que usa Datum
# (core y fase06_revision/{api,datum}: sin ifcopenshell, numpy ni las demás fases) y la despliega en producción.
# Necesita VERCEL_TOKEN en el entorno o en el .env de la raíz; VERCEL_SCOPE solo si el proyecto va en un equipo
# de Vercel (vacío = tu cuenta personal). Las variables del proyecto en Vercel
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
SCOPE=()
if [[ -n "${VERCEL_SCOPE:-}" ]]; then SCOPE=(--scope "$VERCEL_SCOPE"); fi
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
vercel link --yes --project "$PROYECTO" "${SCOPE[@]}" --token "$VERCEL_TOKEN" >/dev/null
vercel deploy --prod --yes "${SCOPE[@]}" --token "$VERCEL_TOKEN"
