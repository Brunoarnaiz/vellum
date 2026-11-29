"""Acceso por plano desde la fase 01: qué acceso nace con cada plano, quién puede añadirle revisiones, compartir,
desligar y perfiles. Con el almacén local y, si hay VELLUM_TEST_DATABASE_URL, con Postgres."""

from __future__ import annotations

import uuid
from pathlib import Path

import pymupdf
import pytest

from vellum.core.almacen import AlmacenSupabase
from vellum.fase01_ingesta import cli


def pdf(path: Path, text: str) -> Path:
    d = pymupdf.open()
    d.new_page(width=400, height=300).insert_text((40, 60), text, fontsize=12)
    path.parent.mkdir(parents=True, exist_ok=True)
    d.save(path)
    d.close()
    return path


def alta(almacen, email: str) -> str:
    """Como el alta en Supabase Auth: en Postgres el trigger crea el perfil; en local se escribe a mano."""
    if isinstance(almacen, AlmacenSupabase):
        uid = almacen._db().execute("INSERT INTO auth.users (email) VALUES (%s) RETURNING id", (email,)).fetchone()["id"]
        return str(uid)
    uid = str(uuid.uuid4())
    almacen.guardar("app_users", [{"user_id": uid, "email": email, "role": "USER", "active": True}], "user_id")
    return uid


@pytest.fixture
def run(almacen, tmp_path, monkeypatch):
    monkeypatch.setenv("VELLUM_OUT_DIR", str(tmp_path / "out"))
    if isinstance(almacen, AlmacenSupabase):
        almacen._db().execute("DELETE FROM auth.users")
    return lambda *args: cli.main([str(a) for a in args], db=almacen)


def acl(almacen, **igual) -> list[dict]:
    return almacen.leer("plan_acl", igual=igual)


def family(almacen, file_name: str) -> str:
    return almacen.leer("documents", ["doc_family_id"], igual={"file_name": file_name})[0]["doc_family_id"]


def test_acceso_por_plano(run, almacen, tmp_path, capsys):
    ana, bea, admin = (alta(almacen, f"{n}@x.es") for n in ("ana", "bea", "admin"))
    owner_of = {ana: "ana", bea: "bea", admin: "admin", None: None}

    # ---- el reto entra como ejemplo; lo subido, privado de quien lo sube
    pdf(tmp_path / "reto" / "X-1" / "GAD_X-1_rev1.pdf", "GA X-1 rev1")
    pdf(tmp_path / "reto" / "X-1" / "GAD_X-1_rev2.pdf", "GA X-1 rev2")
    pdf(tmp_path / "suyo" / "GAD_Y-2_rev1.pdf", "GA Y-2 de ana")
    run("upload", tmp_path / "reto")
    run("upload", tmp_path / "suyo", "--prefix", "uploads/ana")
    assert run("register", "--owner", "ana@x.es") == 0
    fx, fy = family(almacen, "GAD_X-1_rev1.pdf"), family(almacen, "GAD_Y-2_rev1.pdf")
    assert family(almacen, "GAD_X-1_rev2.pdf") == fx                        # las dos revisiones, un solo plano
    assert [(a["visibility"], owner_of[a["owner_id"]]) for a in acl(almacen, doc_family_id=fx)] == [("EXAMPLE", None)]
    assert [(a["visibility"], owner_of[a["owner_id"]]) for a in acl(almacen, doc_family_id=fy)] == [("PRIVATE", "ana")]
    assert almacen.contar("plan_acl") == 2
    assert run("register", "--owner", "nadie@x.es") == 1                    # un dueño que no existe
    assert "No hay ningún usuario" in capsys.readouterr().err

    # ---- revisiones: hace falta poder escribir en el plano
    rev = pdf(tmp_path / "rev" / "GAD_Y-2_rev2.pdf", "GA Y-2 rev2")
    assert run("add-revision", "--of", "GAD_Y-2_rev1.pdf", rev, "--owner", "bea@x.es") == 1
    assert run("access", "--plan", "GAD_Y-2_rev1.pdf", "--share", "bea@x.es") == 0          # READ: aún no basta
    assert run("add-revision", "--of", "GAD_Y-2_rev1.pdf", rev, "--owner", "bea@x.es") == 1
    assert run("access", "--plan", fy, "--share", "bea@x.es:write") == 0
    assert run("add-revision", "--of", "GAD_Y-2_rev1.pdf", rev, "--owner", "bea@x.es") == 0
    assert family(almacen, "GAD_Y-2_rev2.pdf") == fy and almacen.contar("plan_acl") == 2    # entra en su plano
    assert almacen.leer("documents", ["uploaded_by"], igual={"file_name": "GAD_Y-2_rev2.pdf"}) == [
        {"uploaded_by": "bea@x.es"}]

    # ---- un plano de ejemplo solo lo escriben los ADMIN
    rev3 = pdf(tmp_path / "rev" / "GAD_X-1_rev3.pdf", "GA X-1 rev3")
    assert run("add-revision", "--of", "GAD_X-1_rev1.pdf", rev3, "--owner", "ana@x.es") == 1
    assert run("add-revision", "--of", "GAD_X-1_rev1.pdf", rev3, "--owner", "admin@x.es") == 1   # aún es USER
    assert run("users", "--email", "admin@x.es", "--role", "ADMIN") == 0
    assert run("add-revision", "--of", "GAD_X-1_rev1.pdf", rev3, "--owner", "admin@x.es") == 0
    assert run("users") == 0 and "ADMIN activo   admin@x.es" in capsys.readouterr().out

    # ---- desligar una revisión: su plano nuevo copia el acceso y los miembros
    assert run("link", "--doc", "GAD_Y-2_rev2.pdf", "--unlink") == 0
    fy2 = family(almacen, "GAD_Y-2_rev2.pdf")
    assert fy2 != fy
    assert [(a["visibility"], owner_of[a["owner_id"]]) for a in acl(almacen, doc_family_id=fy2)] == [("PRIVATE", "ana")]
    assert [(owner_of[m["user_id"]], m["access"]) for m in almacen.leer("plan_members", igual={"doc_family_id": fy2})] \
        == [("bea", "WRITE")]

    # ---- cambiar visibilidad, dueño y dejar de compartir
    assert run("access", "--plan", fy, "--set", "EXAMPLE", "--owner", "bea@x.es", "--unshare", "bea@x.es") == 0
    a = acl(almacen, doc_family_id=fy)[0]
    assert (a["visibility"], owner_of[a["owner_id"]]) == ("EXAMPLE", "bea")
    assert almacen.contar("plan_members", igual={"doc_family_id": fy}) == 0
    assert run("access") == 0
    out = capsys.readouterr().out
    assert "EXAMPLE" in out and "GAD_Y-2_rev1.pdf" in out and "compartido con bea@x.es:WRITE" in out

    # ---- borrar: --doc conserva el acceso del plano; --all lo borra y deja los perfiles
    rid = almacen.leer("documents", ["doc_id"], igual={"file_name": "GAD_Y-2_rev1.pdf"})[0]["doc_id"]
    assert run("reset", "--doc", rid, "--yes") == 0 and acl(almacen, doc_family_id=fy)
    assert run("register") == 0 and family(almacen, "GAD_Y-2_rev1.pdf") == fy
    assert run("reset", "--all", "--yes") == 0
    assert almacen.contar("plan_acl") == 0 and almacen.contar("plan_members") == 0 and almacen.contar("app_users") == 3


def test_simular_cambios_de_acceso(run, almacen, tmp_path):
    alta(almacen, "ana@x.es")
    pdf(tmp_path / "suyo" / "GAD_Y-2_rev1.pdf", "GA Y-2")
    run("upload", tmp_path / "suyo", "--prefix", "uploads")
    run("register", "--owner", "ana@x.es")
    assert run("access", "--plan", "GAD_Y-2_rev1.pdf", "--set", "EXAMPLE", "--dry-run") == 0
    assert acl(almacen)[0]["visibility"] == "PRIVATE"
    assert run("users", "--email", "ana@x.es", "--role", "ADMIN", "--dry-run") == 0
    assert almacen.leer("app_users", ["role"]) == [{"role": "USER"}]


def test_run_registra_con_dueno(run, almacen, tmp_path):
    """`ingesta run` pasa --owner al registro (antes se caía: el registro pedía un dueño que run no le daba)."""
    ana = alta(almacen, "ana@empresa.es")
    pdf(tmp_path / "sub" / "a" / "GAD_RUN-1_rev1.pdf", "GENERAL ARRANGEMENT RUN-1")
    assert run("upload", tmp_path / "sub" / "a", "--prefix", "uploads/a") == 0
    assert run("run", "--prefix", "uploads/a", "--owner", "ana@empresa.es", "--ocr", "none", "--no-tiles",
               "--workers", 1) in (0, 1)
    assert [(a["visibility"], a["owner_id"]) for a in acl(almacen, doc_family_id=family(almacen, "GAD_RUN-1_rev1.pdf"))] \
        == [("PRIVATE", ana)]
    assert almacen.leer("documents", ["ingest_status"], igual={"file_name": "GAD_RUN-1_rev1.pdf"}) \
        == [{"ingest_status": "PREPROCESSED"}]
    # sin --owner también corre: el plano nace PRIVATE sin dueño (solo lo ven los ADMIN)
    pdf(tmp_path / "sub" / "b" / "GAD_RUN-2_rev1.pdf", "GENERAL ARRANGEMENT RUN-2")
    assert run("upload", tmp_path / "sub" / "b", "--prefix", "uploads/b") == 0
    assert run("run", "--prefix", "uploads/b", "--ocr", "none", "--no-tiles", "--workers", 1) in (0, 1)
    assert [(a["visibility"], a["owner_id"]) for a in acl(almacen, doc_family_id=family(almacen, "GAD_RUN-2_rev1.pdf"))] \
        == [("PRIVATE", None)]
