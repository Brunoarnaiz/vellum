"""La Edge Function documents-upload planifica «subir revisión» con un port a TypeScript de nombres.py y revisiones.py
(supabase/functions/_shared). Este test comprueba que las dos implementaciones dan lo mismo: ids, lo que dice el nombre
del fichero y la revisión nueva con su linaje. Si una cambia sin la otra, falla.

Solo corre con Deno instalado (lo usa la CLI de Supabase para las Edge Functions).
"""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from vellum.fase01_ingesta.nombres import doc_family_id_for, doc_id_for, equipment_id_for, parse_name
from vellum.fase01_ingesta.revisiones import RevisionError, chain, plan_revision

DENO = shutil.which("deno")
pytestmark = pytest.mark.skipif(DENO is None, reason="sin Deno")
SCRIPT = Path(__file__).with_name("paridad_planos.ts")
AHORA = datetime(2026, 11, 29, 10, 0, tzinfo=timezone.utc)


def _deno(casos: dict) -> dict:
    r = subprocess.run([DENO, "run", "--quiet", "--allow-read", str(SCRIPT)], input=json.dumps(casos),
                       capture_output=True, text=True, timeout=120, check=False)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _fila(path: str, **extra) -> dict:
    name = path.rsplit("/", 1)[-1]
    info = parse_name(name)
    doc_id = doc_id_for(path)
    fila = {"doc_id": doc_id, "storage_path": path, "content_sha256": f"sha-{name}", "tag": info.tag, "doc_type": None,
            "doc_type_hint": info.doc_type_hint, "rev": info.rev, "uploaded_at": None, "ingest_status": "PREPROCESSED",
            "is_latest": None, "supersedes_doc_id": None,
            "doc_family_id": doc_family_id_for(info.tag, info.doc_type_hint, doc_id), "revision_of_doc_id": None,
            "lineage_source": "NAME", "source_area": "DATOS_RETO", "file_name": name,
            "equipment_id": equipment_id_for(info.tag) if info.tag else None, "uploaded_by": "system"}
    fila.update(extra)
    return fila


def _catalogo() -> list[dict]:
    """Dos equipos: un GA con rev1 y rev2, una HDM sin número, un IFC de referencia, un duplicado y un plano subido."""
    rows = [_fila("datos_reto/30V07/GAD_30V07_rev1.pdf"), _fila("datos_reto/30V07/GAD_30V07_rev2.pdf"),
            _fila("datos_reto/30V07/HDM_30V07.pdf"), _fila("datos_reto/30V07/30V07.ifc"),
            _fila("datos_reto/copias/GAD_30V07_rev2.pdf", ingest_status="DUPLICATE", content_sha256="sha-dup"),
            _fila("uploads/ana/COMPRESOR-GA2-Rev0.pdf", source_area="UPLOAD", lineage_source=None)]
    rows[-1]["doc_family_id"] = doc_family_id_for(None, None, rows[-1]["doc_id"])
    for r in rows:
        r.update(chain(rows)[r["doc_id"]])
    return rows


def test_ids_y_nombres_iguales_en_python_y_en_typescript():
    textos = ["datos_reto/30V07/GAD_30V07_rev1.pdf", "30V07", "kx-c-0001", "uploads/planos/x/rev2/y/plano año.pdf", "ñandú€"]
    nombres = ["GAD_30V07_rev2.pdf", "hdm_KX-C-0001.pdf", "VESOR_47T05.pdf", "ESTRUCTURA_47T05_rev0.pdf", "30V07.ifc",
               "modelo raro.ifc", "COMPRESOR-GA2-Rev0.pdf", "BOMBA_rev12.pdf", "notas.txt", "sin_extension", ".pdf",
               "GAD_X_rev.pdf", "Plano Año.PDF"]
    ts = _deno({"ids": textos, "nombres": nombres, "revisiones": []})
    for s, got in zip(textos, ts["ids"]):
        doc_id = doc_id_for(s)
        assert got == {"doc_id": doc_id, "equipment_id": equipment_id_for(s),
                       "family_con_tag": doc_family_id_for(s, "GA", doc_id),
                       "family_sin_tag": doc_family_id_for(None, None, doc_id)}, s
    for n, got in zip(nombres, ts["nombres"]):
        info = parse_name(n)
        assert got == {"tag": info.tag, "doc_type_hint": info.doc_type_hint, "rev": info.rev, "rev_label": info.rev_label,
                       "naming_pattern": info.naming_pattern}, n


@pytest.mark.parametrize("de, fichero, sha", [
    ("GAD_30V07_rev2.pdf", "GAD_30V07_rev3.pdf", "a" * 64),        # GA: rev3, sustituye a la rev2
    ("GAD_30V07_rev1.pdf", "otro nombre.pdf", "b" * 64),           # desde una revisión antigua: va al mismo plano
    ("HDM_30V07.pdf", "HDM_30V07_rev1.pdf", "c" * 64),             # original sin número: la nueva es la 1
    ("30V07.ifc", "30V07_b.ifc", "d" * 64),                        # IFC de referencia
    ("COMPRESOR-GA2-Rev0.pdf", "COMPRESOR-GA2-Rev1.pdf", "e" * 64),  # plano subido, sin TAG de convención
    ("GAD_30V07_rev2.pdf", "GAD_30V07_rev3.ifc", "f" * 64),        # error: cambia el formato
    ("GAD_30V07_rev2.pdf", "copia.pdf", "sha-HDM_30V07.pdf"),      # error: duplicado
])
def test_subir_revision_igual_en_python_y_en_typescript(de, fichero, sha):
    rows = _catalogo()
    of = next(r["doc_id"] for r in rows if r["file_name"] == de and r["ingest_status"] != "DUPLICATE")
    caso = {"rows": rows, "of": of, "file_name": fichero, "sha256": sha, "size": 1234, "page_count": 3,
            "user": "ana@empresa.es", "now": AHORA.isoformat()}
    ts = _deno({"ids": [], "nombres": [], "revisiones": [caso]})["revisiones"][0]
    try:
        new, changed, family = plan_revision([dict(r) for r in rows], of, fichero, sha, 1234, 3, "ana@empresa.es", AHORA)
    except RevisionError as e:
        assert ts == {"error": str(e)}
        return
    new["uploaded_at"] = AHORA.isoformat()
    assert ts["nuevo"] == new
    assert ts["cambios"] == changed
    assert ts["familia"] == [r["doc_id"] for r in family]
