"""Único sitio que habla con Supabase: tablas (Postgres), Storage (PDF, IFC, JSON) y colas.
El resto del código pide y guarda a través de esta capa y no sabe dónde vive el dato.
Tiene una versión en ficheros locales para los tests y para trabajar sin red.

Sustituye (se reescribe, no se copia) a los accesos a Databricks de hack-tc03: ``ingest/databricks_io.py``,
``extract/databricks_backend.py``, ``extract/local_store.py``, ``extract/local_jobs.py``,
``ga2model/resolve/spark_store.py``, ``dashboard/catalog.py`` y ``chat/conexion.py``.
"""
