"""Consume la cola de trabajos y encadena las fases 01 → 06 para cada documento o versión del JSON.
Es el proceso que corre en el worker (``infra/``); sustituye a los Jobs, triggers y notebooks de Databricks.

    ifc    tramo IFC: versión del JSON definitivo → compilar (04) → G08–G11 (05) → delta (06) → ifc_models

Las fases no se importan entre sí: el orquestador es lo único que las compone. De momento las órdenes se calculan al
vuelo; la cola persistente (``ops.*_jobs``) y el encadenado 01 → 03 llegan con la migración ``ops``.

Viene de hack-tc03: ``databricks/notebooks/`` (guardia, fases 01–03, motor IFC), ``extract/worker.py``,
``ga2model/ifc/queue_worker.py`` y ``dashboard/disparo.py``.
"""
