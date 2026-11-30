"""Guías (skills) de Datum: cómo hacer bien una tarea con las herramientas (ficha de equipo, boquillas…).

Cada guía es un Markdown de ``guias/`` con su cabecera (name, description, triggers, examples). ``publicar`` las sube a
``datum_tools`` (kind = skill) y el turno las lee de allí. Una guía entra en la conversación de tres formas: por
disparador (``pantalla``: el usuario tiene un plano abierto en la web; ``adjunto``: ha adjuntado un PDF), porque el
modelo la carga con ``load_skill``, o porque usa una herramienta que cuelga de ella. Una vez dentro sigue delante toda la conversación.

Viene de ``chat/skills.py`` de hack-tc03, sin la elección por embedding (los vectores eran de Databricks).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

CARPETA = Path(__file__).parent / "guias"
MARCA = re.compile(r"\[Skill «([a-z][a-z0-9_]{1,62})» activa")


@dataclass
class GuiaMd:
    name: str
    description: str
    triggers: list[str]
    examples: list[str]
    body: str


def _lista(valor: Any, separador: str | None = None) -> list[str]:
    if isinstance(valor, list):
        return [str(x).strip() for x in valor if str(x).strip()]
    if isinstance(valor, str) and valor.strip():
        return [x.strip() for x in valor.split(separador)] if separador else [valor.strip()]
    return []


def cargar_md(carpeta: Path = CARPETA) -> list[GuiaMd]:
    """Las guías de la carpeta, por orden de nombre de fichero."""
    out = []
    for p in sorted(carpeta.glob("*.md")):
        partes = p.read_text(encoding="utf-8").split("---", 2)
        if len(partes) < 3:
            raise ValueError(f"{p.name}: falta la cabecera entre ---")
        meta = yaml.safe_load(partes[1]) or {}
        out.append(GuiaMd(name=str(meta["name"]).strip(), description=str(meta["description"]).strip(),
                          triggers=_lista(meta.get("triggers")), examples=_lista(meta.get("examples"), "|"),
                          body=partes[2].strip()))
    return out


def guia(g: Any) -> str:
    """Cabecera + cuerpo de una guía (una ``Fila`` de datum_tools o una ``GuiaMd``)."""
    return f"[Skill «{g.name}» activa: su guía, que sigue delante mientras dure la conversación.]\n\n{g.body}"


def guias_en(messages: list[dict[str, Any]]) -> set[str]:
    """Nombres de las guías que ya están en el historial."""
    nombres: set[str] = set()
    for m in messages:
        if m.get("role") != "user" or isinstance(m.get("content"), str):
            continue
        for b in m.get("content") or []:
            if isinstance(b, dict) and b.get("type") == "tool_result" and isinstance(b.get("content"), str):
                nombres.update(MARCA.findall(b["content"]))
    return nombres


def elegir(guias: dict[str, Any], pantalla: bool, ya: set[str], adjunto: bool = False) -> list[tuple[Any, str]]:
    """[(guía, motivo)] que entran solas en este turno: las de disparador ``pantalla`` si hay un plano abierto y las
    de ``adjunto`` si llega un PDF."""
    out: list[tuple[Any, str]] = []
    for g in guias.values():
        disparadores = g.triggers or []
        if g.name in ya:
            continue
        if adjunto and "adjunto" in disparadores:
            out.append((g, "adjunto"))
        elif pantalla and "pantalla" in disparadores:
            out.append((g, "disparador"))
    return out
