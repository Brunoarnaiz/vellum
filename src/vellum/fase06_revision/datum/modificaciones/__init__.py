"""Modificaciones de Datum: cambiar datos de un equipo a petición del ingeniero, como versión nueva del JSON.

    planificador   instrucción → EditPlan (determinista; pide aclaración en vez de adivinar)
    aplicador      EditPlan + versión de base → versión nueva que cumple el contrato, con sus cambios
    versiones      árbol de versiones de un equipo, guardar una nueva y quién puede hacerlo
    herramientas   ver_versiones, planificar_modificacion y aplicar_modificacion (las del catálogo)

Viene de ``chatbot/`` de hack-tc03 (ver la cabecera de cada módulo para lo que cambia).
"""

from .aplicador import VersionNueva, apply_plan
from .planificador import EditOp, EditPlan, plan_edits

__all__ = ["EditOp", "EditPlan", "VersionNueva", "apply_plan", "plan_edits"]
