"""Resolutor: JSON crudo (capa A, ``extractions``) → JSON definitivo (capa B, ``validated_extractions``), pasando por la
capa de inferencia.

    from vellum.fase03_inferencia.resolutor import resolve
    out = resolve(readings)                    # out.model (capa B), out.report, out.questions …

Pasos: normalizar → convenciones → reconciliar → completar (reglas A–D de ``vellum.fase03_inferencia.reglas``) → juez
opcional → validar con ``vellum.core.contrato.capas.validate_model`` → hash. Todo es determinista salvo el juez, que
nunca escribe números y queda en caché por el hash de su entrada.

    a_to_em          capa A (lecturas) → EquipmentModel con la procedencia de cada valor
    huecos           propuestas de las lecturas cruzadas (otro documento, la otra revisión) para el motor
    gap_resolver     las lecturas cruzadas: tablas de norma, materiales y la otra revisión
    contexto_silver  las 6 tablas de la fase 01 de los documentos del JSON crudo: lo que el extractor no pasó a lecturas
    em_to_b          EquipmentModel completado → capa B, con la base y la evidencia de cada parámetro
    preguntas        preguntas mínimas (las que más avisos cierran) y triaje
    reglas_proyecto  reglas de proyecto que salen de respuestas, con guardarraíles (≥ 3 equipos, backtest, aprobación)
    proceso          resolve: lo encadena

Viene de hack-tc03: ``ga2model/resolve/`` (``pipeline`` → ``proceso``, ``gaps`` → ``huecos``, ``questions`` →
``preguntas``, ``project_rules`` → ``reglas_proyecto``, ``silver_context`` → ``contexto_silver``). El ``resolve/`` de la
raíz de hack-tc03 es una copia antigua y no se migra.
"""
__all__ = ["resolve", "ResolveResult"]


def __getattr__(name: str):
    """Importación perezosa: importar el paquete no carga el resolutor ni la geometría (trimesh, shapely…)."""
    if name in __all__:
        from vellum.fase03_inferencia.resolutor import proceso

        return getattr(proceso, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
