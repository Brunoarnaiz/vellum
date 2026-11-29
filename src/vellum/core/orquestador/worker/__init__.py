"""El worker: la cola ``ops.jobs`` y el encadenado de todas las fases, de un PDF subido a su IFC en ``ifc_models``.

    cola     ops.jobs en Postgres (o en memoria): encolar sin duplicar, reservar con lease, reintentos y DEAD_LETTER
    etapas   PREPROCESS y CLASSIFY (fase 01), EXTRACT (fase 02), INFER (fase 03), IFC (fases 04–06): qué hay
             pendiente en cada una y cómo se ejecuta una orden
    bucle    Worker: planificar → reservar → ejecutar → terminar, con latido; espera NOTIFY vellum_worker
    cli      python -m vellum worker run | planificar | estado | reintentar

Uso::

    from vellum.core.almacen import conectar
    from vellum.core.orquestador.worker import Worker, abrir_cola
    db = conectar()
    Worker(db, abrir_cola(db, "yo")).bucle(una_vez=True)

Viene de hack-tc03: ``ga2model/ifc_jobs.py``, ``ga2model/ifc/queue_worker.py`` y los Jobs de Databricks que
encadenaban los notebooks de las fases. El despliegue (imagen con Tesseract) está en ``infra/``.
"""
from vellum.core.orquestador.worker.bucle import Worker  # noqa: F401
from vellum.core.orquestador.worker.cli import abrir_cola  # noqa: F401
from vellum.core.orquestador.worker.cola import ETAPAS, ColaMemoria, ColaPostgres, Trabajo  # noqa: F401
from vellum.core.orquestador.worker.etapas import ETAPAS_POR_DEFECTO, Config, Etapa, Salida  # noqa: F401
