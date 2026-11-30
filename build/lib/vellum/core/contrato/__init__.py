"""Contrato canónico de datos: el JSON que se pasan las fases.

    esquema    EquipmentModel y Traced (valor, unidad, valor SI, cita, confianza, método, estado), partido por bloques
    unidades   unidades de plano, números en cualquier formato y conversión a SI
    capas      las dos capas del JSON: A (lecturas con cita, fase 02) y B (modelo definitivo, fase 03); validación,
               hashes, desglose en extracted_fields y paso de la capa B a EquipmentModel
    fisica     relaciones físicas compartidas (capacidad, peso de acero, alturas)
    faults     modelos de los faults (lo que impide publicar un dato); ``detect_faults`` vive en la fase 04
    muestras   seis equipos sintéticos para tests y demos (no son datos del reto)
    guids      GlobalId deterministas del IFC (los usan el motor IFC, G08 y el delta; lo trae la fase 04)

Viene de hack-tc03: ``ga2model/schema.py`` (partido en ``esquema/``), ``units.py``, ``contract/``, ``physics.py``,
``samples.py`` y los modelos de ``faults.py``. Las rutas de módulo cambian; los nombres de funciones y clases no.
"""
