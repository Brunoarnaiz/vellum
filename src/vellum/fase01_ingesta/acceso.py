"""Acceso por plano desde la fase 01: las tablas plan_acl, plan_members y app_users de la migración sec.

La unidad de acceso es el plano (doc_family_id): el original y todas sus revisiones se ven juntos. Aquí se decide
el acceso de cada plano nuevo y se comprueba quién puede escribir en uno. La web lee con RLS; el worker y la CLI
escriben con la clave secreta, que se salta RLS, así que las comprobaciones de escritura se hacen aquí (son las mismas
que sec.puede_escribir_plan).

    plano nuevo de datos_reto/          EXAMPLE, sin dueño
    plano nuevo subido                  PRIVATE, dueño = quien lo sube (sin dueño: solo lo ven los ADMIN)
    revisión añadida a un plano         entra con el acceso de su plano; pide poder escribir en él
    documento desligado (link --unlink) su plano nuevo copia el acceso y los miembros del que tenía
"""

from __future__ import annotations

from datetime import datetime, timezone

VISIBILITIES = ("EXAMPLE", "PRIVATE")
ACCESS = ("READ", "WRITE")
ROLES = ("ADMIN", "USER")
MEMBER_KEY = ["doc_family_id", "user_id"]


class AccessError(Exception):
    pass


def default_visibility(doc: dict) -> str:
    """EXAMPLE para la carga del reto; cualquier otra cosa (o una fila sin área) nace cerrada."""
    return "EXAMPLE" if doc.get("source_area") == "DATOS_RETO" else "PRIVATE"


def ensure_plan_acl(db, documents: list[dict], owner_id: str | None = None, inherit: dict[str, str] | None = None,
                    set_by: str = "registro", now: datetime | None = None) -> list[dict]:
    """Crea la fila de acceso de los planos de `documents` que aún no la tienen y devuelve las creadas. Los que ya la
    tienen no se tocan. inherit: plano nuevo → plano del que sale (copia visibilidad, dueño y miembros)."""
    now = now or datetime.now(timezone.utc)
    families: dict[str, dict] = {}
    for d in documents:
        if d.get("doc_family_id"):
            families.setdefault(d["doc_family_id"], d)
    if not families:
        return []
    have = {r["doc_family_id"] for r in db.leer("plan_acl", ["doc_family_id"], en={"doc_family_id": list(families)})}
    inherit = {k: v for k, v in (inherit or {}).items() if k in families and k not in have}
    sources = ({r["doc_family_id"]: r for r in db.leer("plan_acl", en={"doc_family_id": sorted(set(inherit.values()))})}
               if inherit else {})
    members_of: dict[str, list[dict]] = {}
    if sources:
        for m in db.leer("plan_members", en={"doc_family_id": list(sources)}):
            members_of.setdefault(m["doc_family_id"], []).append(m)
    rows, members = [], []
    for fam, d in families.items():
        if fam in have:
            continue
        src = sources.get(inherit.get(fam))
        if src:
            rows.append({"doc_family_id": fam, "equipment_id": d.get("equipment_id") or src["equipment_id"],
                         "visibility": src["visibility"], "owner_id": src["owner_id"],
                         "set_by": f"{set_by} (copiado de {src['doc_family_id']})", "updated_at": now})
            members += [dict(m, doc_family_id=fam) for m in members_of.get(src["doc_family_id"], [])]
        else:
            vis = default_visibility(d)
            rows.append({"doc_family_id": fam, "equipment_id": d.get("equipment_id"), "visibility": vis,
                         "owner_id": owner_id if vis == "PRIVATE" else None, "set_by": set_by, "updated_at": now})
    db.guardar("plan_acl", rows, "doc_family_id")
    db.guardar("plan_members", members, MEMBER_KEY)
    return rows


# ---------------------------------------------------------------- usuarios

def user_by_email(db, email: str) -> dict:
    """Perfil de app_users por correo (lo crea solo el alta en Supabase Auth)."""
    hits = [u for u in db.leer("app_users") if (u.get("email") or "").lower() == email.strip().lower()]
    if not hits:
        raise AccessError(f"No hay ningún usuario con el correo {email}: tiene que darse de alta antes en Supabase "
                          "Auth (invitación desde el panel o registro en la web)")
    return hits[0]


def is_admin(db, user_id: str | None) -> bool:
    if not user_id:
        return False
    return any(u["role"] == "ADMIN" and u["active"] is not False
               for u in db.leer("app_users", ["role", "active"], igual={"user_id": user_id}))


def can_write(db, doc_family_id: str, user_id: str | None) -> bool:
    """Lo mismo que sec.puede_escribir_plan: ADMIN, el dueño del plano o un miembro con WRITE."""
    if not user_id:
        return False
    if is_admin(db, user_id):
        return True
    if db.leer("plan_acl", ["doc_family_id"], igual={"doc_family_id": doc_family_id, "owner_id": user_id}):
        return True
    return bool(db.leer("plan_members", ["user_id"], igual={"doc_family_id": doc_family_id, "user_id": user_id,
                                                            "access": "WRITE"}))


def set_role(db, user_id: str, role: str, active: bool | None, granted_by: str,
             now: datetime | None = None) -> None:
    if role not in ROLES:
        raise AccessError(f"Rol {role} no vale: {', '.join(ROLES)}")
    row = {"user_id": user_id, "role": role, "granted_by": granted_by, "granted_at": now or datetime.now(timezone.utc)}
    if active is not None:
        row["active"] = active
    db.actualizar("app_users", [row], "user_id")


# ---------------------------------------------------------------- un plano

def plan_access(db, doc_family_id: str) -> tuple[dict, list[dict]]:
    acl = db.leer("plan_acl", igual={"doc_family_id": doc_family_id})
    if not acl:
        raise AccessError(f"El plano {doc_family_id} no tiene fila de acceso")
    return acl[0], db.leer("plan_members", igual={"doc_family_id": doc_family_id}, orden=["user_id"])


def change_plan(db, doc_family_id: str, by: str, visibility: str | None = None, owner_id: str | None = None,
                share: list[tuple[str, str]] = (), unshare: list[str] = (), now: datetime | None = None) -> None:
    """Cambia la visibilidad o el dueño de un plano y con quién se comparte, todo junto."""
    now = now or datetime.now(timezone.utc)
    if visibility is not None and visibility not in VISIBILITIES:
        raise AccessError(f"Visibilidad {visibility} no vale: {', '.join(VISIBILITIES)}")
    for _, access in share:
        if access not in ACCESS:
            raise AccessError(f"Acceso {access} no vale: {', '.join(ACCESS)}")
    plan_access(db, doc_family_id)                     # que exista
    with db.transaccion():
        upd = {"doc_family_id": doc_family_id, "set_by": by, "updated_at": now}
        if visibility is not None:
            upd["visibility"] = visibility
        if owner_id is not None:
            upd["owner_id"] = owner_id
        db.actualizar("plan_acl", [upd], "doc_family_id")
        db.guardar("plan_members", [{"doc_family_id": doc_family_id, "user_id": u, "access": a, "granted_by": by,
                                     "granted_at": now} for u, a in share], MEMBER_KEY, ["access", "granted_by",
                                                                                         "granted_at"])
        for u in unshare:
            db.borrar("plan_members", igual={"doc_family_id": doc_family_id, "user_id": u})
