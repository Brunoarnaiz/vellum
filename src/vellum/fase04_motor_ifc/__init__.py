"""Fase 04 · Motor IFC: JSON definitivo → ``extracted_fields`` por un lado e IFC4 por otro.

Entra: una versión del JSON definitivo (``validated_extractions`` o ``modified_extractions``).
Sale: el IFC4 en borrador (``ifc_artifacts`` en DRAFT, ``ifc_component_map`` y el fichero en el bucket ``ifc``) y los
campos desglosados de las versiones que no los tengan (``extracted_fields``).

    entrada      carga de la versión (con su hash), metadatos del equipo y del perfil
    geometria    modelo paramétrico por familias: sólidos, puertos y supuestos
    ifc          escritura del IFC4 / IFC4X3, mapa de componentes y puertos
    faults       faults del equipo (los validadores y reglas de la fase 03 llegan ya ejecutados)
    compilacion  compilar, compilar_version y guardar_compilacion; engine_version
    cambios      IFC de cambios (model_diff.ifc) e IFC de la revisión anterior, cuando hay revisión anterior
    campos       relleno de extracted_fields para las versiones sin fila

Uso::

    from vellum.fase04_motor_ifc.compilacion import compilar_version
    comp = compilar_version(db, "VALIDATED", validated_extraction_id)

Lo que necesita la fase 05 para validar (el modelo, el ``Assembly`` y el informe de faults) va en la ``Compilacion``.
Las órdenes del motor (``ga2model/ifc_jobs.py`` y ``ga2model/ifc/queue_worker.py``) y el encadenado con las fases 05 y
06 están en ``vellum.core.orquestador.ifc``.
"""
