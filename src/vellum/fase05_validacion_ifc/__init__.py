"""Fase 05 · Validación del IFC: cuatro controles y la publicación.

Entra: el IFC en borrador de la fase 04, con lo que dejó su compilación (el modelo, el ``Assembly`` esperado y el
informe de faults), que pasa quien encadena las fases.
Sale: el resultado de cada control (G08 y G09 en ``ifc_artifacts``, G10 en ``ifc_inspections``, G11 en
``reference_comparisons``) y, si todos pasan, el IFC publicado en ``ifc_models``; si no, se queda en borrador, visible.

    lectura          IFC → mallas por elemento en mundo y mm (la comparten los cuatro controles)
    g08_esquema      esquema y comprobaciones propias
    g09_ids          reglas IDS
    g10_geometria    inspector geométrico (el más grande)
    g11_referencia   comparación con el IFC de referencia
    controles        validar y guardar_validacion: los cuatro controles y el estado del artefacto
    publicacion      publicar: la compilación vigente de cada equipo y revisión, si pasó los controles

Uso, con la ``Compilacion`` de la fase 04::

    from vellum.fase05_validacion_ifc.controles import guardar_validacion, validar
    from vellum.fase05_validacion_ifc.g11_referencia import buscar_referencia
    from vellum.fase05_validacion_ifc.publicacion import publicar

    ref = buscar_referencia(db, equipment_id=comp.ifc_artifact["equipment_id"], tag=comp.model.tag_value)
    v = validar(comp.ifc_path, comp.model, comp.assembly, artifact_id=comp.artifact_id,
                fault_report=comp.fault_report, reference_ifc=ref and ref[0], reference_uri=ref and ref[1],
                timestamp=comp.created_at, equipment_id=comp.ifc_artifact["equipment_id"])
    guardar_validacion(db, v)
    publicar(db, comp.ifc_artifact["equipment_id"], comp.model.rev)
"""
