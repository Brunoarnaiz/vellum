"""Fase 06 · Revisión: lo que usa el ingeniero para revisar, comparar y aprobar.
La web (``apps/web``) se apoya en esta fase y en Supabase.

    delta    rev anterior → actual: diff semántico, IFC↔IFC, resumen de impacto, BCF y revision_diffs
    cli      python -m vellum revision diff|ifcdiff|summary
    datum    el asistente: consulta, modificaciones, adjuntos y crear_html
    api      HTTP de Datum para la web (streaming, JWT de Supabase, lecturas con RLS)
    mcp      servidor MCP de solo lectura (no se hace)

El delta entra en el camino al IFC publicado: lo encadena el tramo IFC del orquestador (``vellum.core.orquestador.ifc``).
"""
