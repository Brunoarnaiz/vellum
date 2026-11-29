PY ?= .venv/bin/python

.PHONY: install test lint test-db test-functions web-build ci worker worker-image db-push functions-deploy

install:                ## entorno local con todo
	python3 -m venv .venv
	$(PY) -m pip install -e ".[almacen,ingesta,ia,validacion,delta,datum,dev]"

test:                   ## tests de Python (los de Postgres, con VELLUM_TEST_DATABASE_URL: ver tests/conftest.py)
	$(PY) -m pytest

lint:                   ## lo mismo que el CI: errores de sintaxis y nombres sin definir
	$(PY) -m ruff check src tests apps/datum-api --select E9,F63,F7,F82

test-db:                ## pgTAP de supabase/tests (antes: supabase start o supabase db start)
	supabase test db

test-functions:         ## tipos y tests de las Edge Functions (Deno)
	cd supabase/functions && deno task check && deno task test

web-build:              ## tsc + vite build de la web
	cd apps/web && npm ci --no-audit --no-fund && npm run build

ci: lint test test-functions web-build   ## lo del CI que no necesita Docker (.github/workflows/ci.yml)

worker:                 ## el worker en marcha contra el proyecto del .env (ver infra/README.md)
	$(PY) -m vellum worker run

worker-image:           ## imagen del worker (Tesseract + fases 01–06)
	docker build -f infra/worker.Dockerfile -t vellum-worker .

db-push:                ## aplica supabase/migrations al proyecto enlazado (supabase link)
	supabase db push

functions-deploy:       ## despliega todas las Edge Functions
	supabase functions deploy
