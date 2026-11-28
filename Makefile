PY ?= .venv/bin/python

.PHONY: install test db-push functions-deploy

install:                ## entorno local con todo
	python3 -m venv .venv
	$(PY) -m pip install -e ".[almacen,ingesta,ia,validacion,delta,datum,dev]"

test:                   ## tests de Python
	$(PY) -m pytest

db-push:                ## aplica supabase/migrations al proyecto enlazado (supabase link)
	supabase db push

functions-deploy:       ## despliega todas las Edge Functions
	supabase functions deploy
