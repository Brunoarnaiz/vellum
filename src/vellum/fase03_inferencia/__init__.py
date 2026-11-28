"""Fase 03 · Inferencia: JSON crudo (capa A) → JSON definitivo (capa B) y preguntas mínimas.

Entra: la extracción vigente de cada equipo y revisión (extractions), las tablas de la fase 01 de sus documentos, el
maestro de equipos (equipment), el JSON crudo de su otra revisión y el definitivo de la anterior.
Sale: validated_extractions (el JSON definitivo, versión 0), su desglose en extracted_fields (con los veredictos del
juez y las preguntas que deciden cada campo) y review_questions (como mucho 3 para ingeniería y una consulta técnica
al cliente). La extracción pasa a INFERRED.

    resolutor/   capa A → EquipmentModel → reglas → capa B; lecturas cruzadas, tablas de la fase 01 y preguntas
    reglas/      capa de inferencia: reglas con grado A–D y capas de conocimiento (física … proyecto … equipo)
    validadores/ relaciones físicas y normativas entre campos
    juez         segunda opinión de Claude en los casos dudosos (opcional y apagado por defecto)
    filas        la fila de validated_extractions
    tablas       run_extraction: lee del almacén, resuelve y escribe en una transacción
    cli          python -m vellum inferencia …
    calidad/     (sin migrar: los gates de datos no están en el camino hasta validated_extractions)

Todo determinista salvo el juez, que nunca escribe números. Habla con el almacén solo a través de
``vellum.core.almacen``. Viene de hack-tc03: ``ga2model/resolve/``, ``ga2model/infer/`` y ``ga2model/validators/``.
"""
