"""Consume la cola de trabajos y encadena las fases 01 → 05 para cada documento o versión del JSON.
Es el proceso que corre en el worker (``infra/``); sustituye a los Jobs, triggers y notebooks de Databricks.

Viene de hack-tc03: ``databricks/notebooks/`` (guardia, fases 01–03, motor IFC), ``extract/worker.py``,
``ga2model/ifc/queue_worker.py`` y ``dashboard/disparo.py``.
"""
