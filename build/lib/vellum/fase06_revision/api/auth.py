"""Quién llama a la API: el usuario de Supabase Auth de la web, por su JWT (``Authorization: Bearer …``).

El token lo valida el propio Supabase Auth (``GET /auth/v1/user``): firma, caducidad y que la sesión siga viva (un
cierre de sesión lo invalida), sin guardar aquí claves ni depender del algoritmo de firma del proyecto. La respuesta se
recuerda un minuto por token (nunca más allá de su caducidad) para no preguntar en cada petición. Los claims del JWT
son los que luego ven las políticas RLS (``request.jwt.claims``) al leer como el usuario.

Viene de ``_chat_identity`` de ``dashboard/server.py`` de hack-tc03, que se fiaba de las cabeceras que reenviaba
Databricks Apps (``x-forwarded-email``/``x-forwarded-access-token``).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass, field
from typing import Any

RECORDAR_S = 60


class NoAutorizado(Exception):
    """Sin sesión, o con una que Supabase Auth no acepta (401)."""


class AuthNoDisponible(Exception):
    """Supabase Auth no contesta o contesta mal (503): el token puede ser bueno."""


@dataclass(frozen=True)
class Usuario:
    id: str
    email: str
    claims: dict[str, Any] = field(hash=False, compare=False)
    token: str = field(default="", repr=False, hash=False, compare=False)


def claims_de(token: str) -> dict[str, Any]:
    """El contenido (payload) de un JWT, sin verificar la firma: solo para un token que Auth ya ha aceptado."""
    try:
        cuerpo = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(cuerpo + "=" * (-len(cuerpo) % 4)))
    except (IndexError, ValueError) as e:
        raise NoAutorizado("El token no es un JWT") from e


class Verificador:
    """``Verificador()(token) -> Usuario``. Lee SUPABASE_URL y la clave pública (o la secreta) del entorno."""

    def __init__(self, supabase_url: str | None = None, apikey: str | None = None, recordar_s: int = RECORDAR_S):
        self.url = (supabase_url or os.environ.get("SUPABASE_URL") or "").rstrip("/")
        self.apikey = (apikey or os.environ.get("SUPABASE_PUBLISHABLE_KEY") or os.environ.get("SUPABASE_ANON_KEY")
                       or os.environ.get("SUPABASE_SECRET_KEY") or "")
        self.recordar_s = recordar_s
        self._vistos: dict[str, tuple[float, Usuario]] = {}
        self._cerrojo = threading.Lock()

    def __call__(self, token: str) -> Usuario:
        if not token:
            raise NoAutorizado("Falta la sesión: entra con tu cuenta")
        clave = hashlib.sha256(token.encode()).hexdigest()
        ahora = time.time()
        with self._cerrojo:
            visto = self._vistos.get(clave)
        if visto and visto[0] > ahora:
            return visto[1]
        claims = claims_de(token)
        if float(claims.get("exp") or 0) <= ahora:
            raise NoAutorizado("La sesión ha caducado: vuelve a entrar")
        u = self._preguntar(token, claims)
        with self._cerrojo:
            if len(self._vistos) > 5000:
                self._vistos = {k: v for k, v in self._vistos.items() if v[0] > ahora}
            self._vistos[clave] = (min(ahora + self.recordar_s, float(claims["exp"])), u)
        return u

    def _preguntar(self, token: str, claims: dict[str, Any]) -> Usuario:
        import requests

        if not (self.url and self.apikey):
            raise AuthNoDisponible("Faltan SUPABASE_URL y la clave pública de Supabase para validar sesiones")
        try:
            r = requests.get(f"{self.url}/auth/v1/user", timeout=10,
                             headers={"apikey": self.apikey, "Authorization": f"Bearer {token}"})
        except requests.RequestException as e:
            raise AuthNoDisponible(f"Supabase Auth no contesta: {type(e).__name__}") from e
        if r.status_code in (401, 403):
            raise NoAutorizado("La sesión no es válida o ha caducado: vuelve a entrar")
        if r.status_code != 200:
            raise AuthNoDisponible(f"Supabase Auth respondió {r.status_code}")
        datos = r.json()
        if str(datos.get("id")) != str(claims.get("sub")) or claims.get("role") != "authenticated":
            raise NoAutorizado("El token no es de un usuario con sesión")
        return Usuario(id=str(datos["id"]), email=str(datos.get("email") or claims.get("email") or ""), claims=claims,
                       token=token)
