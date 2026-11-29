"""PDF adjuntos al chat (planificar_alta_documento → «Registrar» → registrar_documento) y crear_html, con la Edge
Function documents-upload y el modelo falsos: sin red y sin gasto."""

from __future__ import annotations

import hashlib
import json

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from vellum.fase06_revision.api.app import Servicios, crear_app  # noqa: E402
from vellum.fase06_revision.api.auth import Usuario  # noqa: E402
from vellum.fase06_revision.datum import adjuntos  # noqa: E402
from vellum.fase06_revision.datum.catalogo import Contexto, leer  # noqa: E402
from vellum.fase06_revision.datum.consulta import Consultor, DatosAlmacen  # noqa: E402

ANA = "00000000-0000-0000-0000-00000000000a"
PDF = b"%PDF-1.4\n% plano de prueba\n" + b"x" * 2000
SHA = hashlib.sha256(PDF).hexdigest()
RUTA_REV3 = "uploads/planos/fam-30V07-GA/rev3/u1/GAD_30V07_rev3.pdf"


class SubidasFalsas:
    """Imita documents-upload (plan, subir, confirmar) y la subida firmada a Storage."""

    def __init__(self, ruta_subir: str = RUTA_REV3):
        self.llamadas: list[dict] = []
        self.subidos: dict[str, bytes] = {}
        self.ruta_subir = ruta_subir

    def funcion(self, token, cuerpo):
        assert token == "jwt-ana"
        self.llamadas.append(cuerpo)
        if cuerpo["accion"] == "plan":
            if cuerpo["tipo"] == "revision":
                return 200, {"rev": 3, "rev_label": "rev3", "storage_path": RUTA_REV3, "family_size": 2,
                             "supersedes": {"doc_id": "d-30v07-2", "file_name": "GAD_30V07_rev2.pdf", "rev": 2},
                             "visibilidad": "PRIVATE"}
            return 200, {"tag": cuerpo["tag"], "doc_type": cuerpo["doc_type"], "rev": cuerpo["rev"],
                         "storage_path": "uploads/planos/nuevos/X/u1/f.pdf", "equipo_nuevo": True, "parecidos": []}
        if cuerpo["accion"] == "subir":
            return 200, {"bucket": "documents", "path": self.ruta_subir, "token": "firmado"}
        return 200, {"documento": {"doc_id": "d-30v07-3", "file_name": cuerpo["file_name"], "rev": 3,
                                   "ingest_status": "UPLOADED", "storage_path": self.ruta_subir}}

    def subir(self, bucket, path, token, datos):
        assert (bucket, token) == ("documents", "firmado")
        self.subidos[path] = datos


class _NoCerrar:
    def __init__(self, db):
        self._db = db

    def __getattr__(self, k):
        return getattr(self._db, k)

    def cerrar(self):
        pass


@pytest.fixture
def db(db_plano):
    db_plano.guardar("documents", [
        {"doc_id": f"d-30v07-{r}", "file_name": f"GAD_30V07_rev{r}.pdf", "tag": "30V07", "doc_type": "GA", "rev": r,
         "is_latest": r == 2, "ingest_status": "READY", "content_sha256": f"{r}" * 64, "doc_family_id": "fam-30V07-GA",
         "storage_path": f"uploads/x/{r}.pdf", "uploaded_at": "2026-11-01T00:00:00+00:00"} for r in (1, 2)], "doc_id")
    return db_plano


def _adjuntar(db, nombre="GAD_30V07_rev3.pdf", texto="PLANO GENERAL 30V07"):
    meta = adjuntos.nuevo(db, ANA, file_name=nombre, size=len(PDF), sha256=SHA, page_count=1, texto=texto)
    tmp = db.raiz / "_pdf"
    tmp.write_bytes(PDF)
    db.subir(adjuntos.BUCKET, meta["subida"]["path"], tmp)          # lo que hace el navegador con la URL firmada
    return meta


def _ctx(db, subidas, **kw):
    return Contexto(session_id="s1", usuario="ana@x.es", consultor=Consultor(DatosAlmacen(db)), db=db, user_id=ANA,
                    token="jwt-ana", subidas=subidas, **kw)


# ------------------------------------------------------------------ herramientas

def test_planificar_y_registrar_una_revision(db):
    meta = _adjuntar(db)
    assert meta["subida"]["path"] == f"{ANA}/{meta['adjunto_id']}/GAD_30V07_rev3.pdf"
    sub = SubidasFalsas()
    ctx = _ctx(db, sub)
    plan = adjuntos.planificar({"adjunto_id": meta["adjunto_id"], "tag": "30v07", "doc_type": "GA"}, ctx)
    assert plan["estado"] == "RESUELTO" and plan["plan_id"].startswith("doc-")
    assert (plan["como"], plan["revision_de"], plan["rev"]) == ("REVISION", "d-30v07-2", 3)
    assert plan["permiso"]["boton"] == "Registrar" and plan["permiso"]["tipo"] == "documento"
    assert {"k": "Sustituye a", "v": "GAD_30V07_rev2.pdf (rev2)"} in plan["permiso"]["datos"]
    assert sub.llamadas == [{"accion": "plan", "tipo": "revision", "doc_id": "d-30v07-2",
                             "file_name": "GAD_30V07_rev3.pdf", "sha256": SHA, "size": len(PDF), "page_count": 1}]

    sin_clic = adjuntos.registrar({"plan_id": plan["plan_id"]}, ctx)
    assert sin_clic["estado"] == "PENDIENTE_PERMISO" and sin_clic["permiso"]["boton"] == "Registrar"
    assert len(sub.llamadas) == 1 and not sub.subidos

    ctx.permitidos.add(plan["plan_id"])
    hecho = adjuntos.registrar({"plan_id": plan["plan_id"]}, ctx)
    assert hecho["estado"] == "RESUELTO" and hecho["documento"]["doc_id"] == "d-30v07-3"
    assert hecho["resumen"] == "registrado · d-30v07- · rev3 · UPLOADED"
    assert [c["accion"] for c in sub.llamadas] == ["plan", "subir", "confirmar"]
    assert sub.subidos == {RUTA_REV3: PDF}
    assert adjuntos.leer(db, ANA, meta["adjunto_id"]) is None              # el adjunto se borra al registrarse
    assert plan["plan_id"] not in ctx.permitidos                          # el clic vale una vez


def test_si_entra_otra_revision_entre_medias_no_se_escribe(db):
    meta = _adjuntar(db)
    sub = SubidasFalsas(ruta_subir="uploads/planos/fam-30V07-GA/rev4/u1/GAD_30V07_rev3.pdf")
    ctx = _ctx(db, sub)
    plan = adjuntos.planificar({"adjunto_id": meta["adjunto_id"], "tag": "30V07", "doc_type": "GA"}, ctx)
    ctx.permitidos.add(plan["plan_id"])
    res = adjuntos.registrar({"plan_id": plan["plan_id"]}, ctx)
    assert res["estado"] == "ERROR" and "ha cambiado" in res["motivo"]
    assert [c["accion"] for c in sub.llamadas] == ["plan", "subir"] and not sub.subidos
    assert adjuntos.leer(db, ANA, meta["adjunto_id"]) is not None


def test_plano_nuevo_duplicado_y_lo_que_falta(db):
    sub = SubidasFalsas()
    ctx = _ctx(db, sub)
    meta = _adjuntar(db, "HDM_47T05.pdf", texto="hoja de datos")
    nuevo = adjuntos.planificar({"adjunto_id": meta["adjunto_id"], "tag": "47T05", "doc_type": "DATASHEET",
                                 "rev": 1}, ctx)
    assert (nuevo["estado"], nuevo["como"], nuevo["tag"], nuevo["equipo_nuevo"]) == ("RESUELTO", "NUEVO", "47T05", True)
    assert sub.llamadas[-1] | {"sha256": "-"} == {"accion": "plan", "tipo": "plano", "tag": "47T05",
                                                  "doc_type": "DATASHEET", "rev": 1, "file_name": "HDM_47T05.pdf",
                                                  "sha256": "-", "size": len(PDF), "page_count": 1}
    sin_tag = _adjuntar(db, "plano_raro.pdf", texto="")
    falta = adjuntos.planificar({"adjunto_id": sin_tag["adjunto_id"]}, ctx)
    assert falta["estado"] == "AMBIGUO" and "TAG" in falta["motivo"] and falta["file_name"] == "plano_raro.pdf"
    # 47T05 es un equipo que ve: el TAG sale del nombre y solo falta el tipo
    sin_tipo = adjuntos.planificar({"adjunto_id": meta["adjunto_id"]}, ctx)
    assert sin_tipo["estado"] == "AMBIGUO" and "tipo" in sin_tipo["motivo"]
    # un equipo sin documentos también cuenta como TAG conocido (sale del nombre del fichero)
    db.guardar("equipment", [{"equipment_id": "e-NUEVO-1", "tag": "NUEVO-1"}], "equipment_id")
    solo_eq = adjuntos.planificar({"adjunto_id": _adjuntar(db, "GAD_NUEVO-1.pdf", texto="")["adjunto_id"],
                                   "doc_type": "GA"}, ctx)
    assert (solo_eq["estado"], solo_eq["tag"], solo_eq["como"]) == ("RESUELTO", "NUEVO-1", "NUEVO")
    # el TAG del texto, si es uno conocido, vale; el tipo sigue faltando
    meta2 = _adjuntar(db, "plano.pdf", texto="Recipiente 30V07, alzado")
    tipo = adjuntos.planificar({"adjunto_id": meta2["adjunto_id"]}, ctx)
    assert tipo["estado"] == "AMBIGUO" and "tipo" in tipo["motivo"]
    db.actualizar("documents", [{"doc_id": "d-30v07-1", "content_sha256": SHA}], "doc_id")
    ya = adjuntos.planificar({"adjunto_id": meta2["adjunto_id"], "tag": "30V07", "doc_type": "GA"}, ctx)
    assert ya["estado"] == "YA_REGISTRADO" and "GAD_30V07_rev1.pdf" in ya["motivo"]
    otro = Contexto(session_id=None, usuario="x", consultor=ctx.consultor, db=db, user_id=None)
    assert adjuntos.planificar({"adjunto_id": meta2["adjunto_id"]}, otro)["estado"] == "ERROR"   # sin sesión


def test_nombre_y_tamano_del_adjunto(db):
    for mal, msg in ((dict(file_name="a.docx"), "Solo se pueden adjuntar PDF"),
                     (dict(size=60 * 1024 * 1024), "pasa de 50 MB"), (dict(sha256="x"), "sha256")):
        with pytest.raises(adjuntos.AdjuntoError, match=msg):
            adjuntos.nuevo(db, ANA, **({"file_name": "a.pdf", "size": 10, "sha256": SHA} | mal))
    assert adjuntos.leer(db, ANA, "../../etc") is None
    assert adjuntos.linea_cola({"file_name": "a.pdf", "adjunto_id": "abc", "page_count": 3, "size": 2202009}) == \
        "[Adjunto] «a.pdf» · adjunto_id=abc · 3 pág. · 2,1 MB"


def test_crear_html(db):
    cat = leer(db)
    ctx = _ctx(db, None)
    ok = cat.ejecutar("crear_html", {"nombre": "Informe 30V07", "titulo": "Informe", "html": "<h1>30V07</h1>"}, ctx)
    assert (ok["estado"], ok["archivo"]) == ("RESUELTO", "informe_30v07.html")
    assert cat.ejecutar("crear_html", {"nombre": "x", "titulo": "x", "html": "sin etiquetas"}, ctx)["estado"] == "ERROR"
    aviso = cat.ejecutar("crear_html", {"nombre": "x", "titulo": "x",
                                        "html": '<img src="https://cdn.x/y.png">'}, ctx)
    assert "internet" in aviso["aviso"]


# ------------------------------------------------------------------ por la API, como la web

def _texto(t):
    return {"type": "text", "text": t}


def _sse(r):
    return [json.loads(linea[6:]) for linea in r.text.split("\n") if linea.startswith("data: ")]


def test_por_la_api_adjuntar_planificar_pulsar_registrar(db, falso):
    sub = SubidasFalsas()
    ana = Usuario(ANA, "ana@x.es", {"sub": ANA}, token="jwt-ana")
    envuelto = _NoCerrar(db)
    estado: dict = {}

    def app(cliente):
        return TestClient(crear_app(Servicios(verificar=lambda t: ana, almacenes=lambda u: (envuelto, envuelto),
                                              cliente=cliente, subidas=sub)))

    cab = {"Authorization": "Bearer jwt-ana"}
    c = app(None)
    assert c.post("/api/chat/adjuntos", headers=cab, json={"file_name": "a.txt", "size": 1, "sha256": SHA}
                  ).status_code == 422
    r = c.post("/api/chat/adjuntos", headers=cab, json={"file_name": "GAD_30V07_rev3.pdf", "size": len(PDF),
                                                        "sha256": SHA, "page_count": 1, "texto": "30V07"})
    meta = r.json()
    assert r.status_code == 200 and meta["subida"]["bucket"] == "datum" and meta["page_count"] == 1
    tmp = db.raiz / "_pdf"
    tmp.write_bytes(PDF)
    db.subir("datum", meta["subida"]["path"], tmp)
    assert c.post("/api/chat", headers=cab, json={"mensaje": "x", "adjuntos": ["000000000000"]}).status_code == 404

    planifica = {"type": "tool_use", "id": "toolu_p", "name": "planificar_alta_documento",
                 "input": {"adjunto_id": meta["adjunto_id"], "tag": "30V07", "doc_type": "GA"}}
    cliente = falso({"content": [planifica], "stop": "tool_use"}, {"content": [_texto("Pulsa «Registrar».")]})
    ev = _sse(app(cliente).post("/api/chat", headers=cab, json={"mensaje": "Registra el PDF adjunto.",
                                                                 "adjuntos": [meta["adjunto_id"]]}))
    estado["sid"] = ev[0]["id"]
    assert {"type": "skill", "name": "documentos", "reason": "adjunto"} in ev
    permiso = next(e for e in ev if e["type"] == "permiso")
    assert permiso["boton"] == "Registrar" and permiso["plan_id"].startswith("doc-") and permiso["tipo"] == "documento"
    enviado = json.dumps(cliente.llamadas[0]["messages"], ensure_ascii=False)
    assert f"[Adjunto] «GAD_30V07_rev3.pdf» · adjunto_id={meta['adjunto_id']} · 1 pág." in enviado

    # El usuario pulsa «Registrar»: otro turno en la misma conversación con permitir=plan_id
    registra = {"type": "tool_use", "id": "toolu_r", "name": "registrar_documento",
                "input": {"plan_id": permiso["plan_id"]}}
    cliente2 = falso({"content": [registra], "stop": "tool_use"}, {"content": [_texto("Registrado.")]})
    ev2 = _sse(app(cliente2).post("/api/chat", headers=cab, json={
        "mensaje": permiso["mensaje"], "sesion": estado["sid"], "permitir": permiso["plan_id"]}))
    res = next(e for e in ev2 if e["type"] == "tool_result")
    assert res["ok"] and res["summary"] == "RESUELTO · registrado · d-30v07- · rev3 · UPLOADED"
    assert f"[El usuario ha pulsado «Registrar» en el plan {permiso['plan_id']}]" in json.dumps(
        cliente2.llamadas[0]["messages"], ensure_ascii=False)
    assert sub.subidos == {RUTA_REV3: PDF}
    assert c.delete(f"/api/chat/adjuntos/{meta['adjunto_id']}", headers=cab).json() == {"borrado": False}
