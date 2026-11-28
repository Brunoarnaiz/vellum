"""Capa de inferencia: deduce lo que el plano no dice, caza lo imposible y pregunta lo mínimo.

Conocimiento por capas (física < público < empresa < cliente < proyecto < equipo), reglas como datos y cada valor con
su porqué (grado A física o geometría · B norma · C práctica de proyecto o empresa · D estadística).

    base         Grade, Scope, Params, Proposal, Check… (el vocabulario de la capa)
    registro     reglas registradas y parámetros por capa (conocimiento.yaml + empresa + proyecto + notas)
    catalogo/    las reglas, por componente (diseño, geometría, fondos, boquillas, soporte, soldaduras)
    notas        plantillas que convierten notas del plano en parámetros de proyecto o equipo, con cita literal
    revisiones   herencia entre revisiones (lo leído en la anterior, grado D)
    motor        infer / complete / run_checks: aplica las reglas por precedencia y valida
    diagnostico  causa mínima de las incoherencias y la pregunta que las cierra
    informe      InferenceReport
    backtest     acierto de una regla ocultando el dato en equipos que sí lo tienen leído

Viene de hack-tc03: ``ga2model/infer/`` (``rules/`` → ``catalogo/``, ``engine`` → ``motor``, ``registry`` →
``registro``, ``notes`` → ``notas``, ``diagnosis`` → ``diagnostico``, ``report`` → ``informe``, ``revisions`` →
``revisiones``).
"""
from vellum.fase03_inferencia.reglas.base import Grade, Params, Scope
from vellum.fase03_inferencia.reglas.motor import complete, infer, run_checks
from vellum.fase03_inferencia.reglas.notas import extract_rules
from vellum.fase03_inferencia.reglas.registro import default_params, params_from
from vellum.fase03_inferencia.reglas.informe import InferenceReport

__all__ = ["Grade", "Params", "Scope", "complete", "infer", "run_checks", "extract_rules", "default_params",
           "params_from", "InferenceReport"]
