"""Genera docs/base-de-datos.html a partir del esquema real de la base de datos.

Lee de Postgres (DATABASE_URL) las tablas de public, sus columnas, claves, comentarios, los buckets de Storage y el
historial de migraciones, y los mezcla con la presentación de abajo (el flujo: qué agente lee y escribe cada tabla,
y las columnas que le interesan al ingeniero). Si una tabla de la base no sale en el flujo, un agente cita algo que no
existe o una columna elegida no existe, falla: así el documento no se desfasa en silencio.

    python scripts/esquema_html.py            # usa DATABASE_URL del entorno o del .env
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PLANTILLA = Path(__file__).with_name("esquema_html.plantilla.html")
SALIDA = RAIZ / "docs" / "base-de-datos.html"

# ----------------------------------------------------------------------------------------------- presentación
# El flujo, de arriba abajo. Columnas: L (catálogos y quien revisa), c1, c2 (el camino principal), c3, R (la lectura
# del plano, un almacén que leen varios agentes). Filas: el orden en que pasa un plano. Las alturas las mide el
# navegador; aquí solo va la posición relativa.
TABLAS_FLUJO = {
    # tabla: (columna, fila, frase corta)
    "documents": ("c2", 2, "un fichero recibido y su revisión"),
    "equipment": ("c1", 4, "un equipo (TAG), su clase y su perfil"),
    "classifications": ("c1", 5, "historial de cada etiqueta propuesta"),
    "processing_profiles": ("L", 4, "qué leer y comprobar por tipo de equipo"),
    "extractions": ("c2", 6, "JSON crudo del extractor, con su cita"),
    "inference_rules": ("L", 7, "reglas de empresa, cliente o proyecto"),
    "validated_extractions": ("c2", 8, "JSON definitivo (versión 0)"),
    "review_questions": ("c3", 8, "lo mínimo que hay que confirmar"),
    "modified_extractions": ("c3", 9, "cada versión tras un cambio, auditada"),
    "extracted_fields": ("c3", 11, "cada campo: valor, unidad, caja y confianza"),
    "ifc_artifacts": ("c2", 11, "cada IFC compilado, también los rechazados"),
    "ifc_component_map": ("c1", 11, "pieza ↔ GlobalId del IFC"),
    "ifc_inspections": ("c1", 13, "G10 · cada medida frente al plano"),
    "reference_comparisons": ("c3", 13, "G11 · frente al IFC de referencia"),
    "ifc_models": ("c2", 15, "el IFC publicado, uno por equipo y revisión"),
    "revision_diffs": ("c2", 17, "delta rev1 → rev2, IFC coloreado y BCF"),
}

# Las seis tablas de la lectura del plano van juntas: las escribe el preprocesado y las leen cuatro agentes
ALMACEN = {
    "id": "lectura", "titulo": "Lectura del plano", "col": "R", "desde": 3, "hasta": 7,
    "texto": "lo que hay en cada página, con su posición",
    "tablas": [
        ("pages", "una página del PDF"),
        ("page_regions", "una zona: vista, tabla, notas"),
        ("page_tiles", "un recorte a 300 dpi"),
        ("text_spans", "un texto con su caja"),
        ("detected_tables", "una tabla del plano"),
        ("table_cells", "una celda, con su marca y su papel"),
    ],
}

INICIO = {"id": "pdf", "col": "c2", "fila": 0, "titulo": "PDF subido",
          "texto": "plano GA, hoja de datos, orientación o IFC de referencia · Storage documents"}

# Los agentes: qué leen (flecha gris), qué escriben (flecha negra), qué consultan o actualizan (etiqueta) y el ciclo
# de revisión (flecha discontinua). clase: determinista · humano · asistente
AGENTES = [
    {"id": "registro", "nombre": "Registro", "fase": "01", "col": "c2", "fila": 1, "clase": "determinista",
     "texto": "Da de alta cada fichero: TAG y revisión por el nombre, y a qué plano pertenece.",
     "corre": "Edge Function documents-upload", "codigo": "src/vellum/fase01_ingesta (registro)",
     "lee": ["pdf"], "escribe": ["documents"]},
    {"id": "preprocesado", "nombre": "Preprocesado", "fase": "01", "col": "c2", "fila": 3, "clase": "determinista",
     "texto": "Mide cada página y la lee por su ruta: texto del PDF, texto reparado u OCR.",
     "corre": "worker", "codigo": "src/vellum/fase01_ingesta/preprocesado · tablas",
     "lee": ["documents"], "escribe": ["lectura"], "etiquetas": ["PNG → Storage pages"]},
    {"id": "clasificador", "nombre": "Clasificador", "fase": "01", "col": "c2", "fila": 4, "clase": "determinista",
     "texto": "Decide tipo de documento, familia, clase y soporte, y asigna el perfil. Si no cuadra, a revisión.",
     "corre": "worker", "codigo": "src/vellum/fase01_ingesta/clasificacion",
     "lee": ["lectura"], "escribe": ["equipment", "classifications"],
     "consulta": ["processing_profiles"], "actualiza": ["documents"]},
    {"id": "extractor", "nombre": "Extractor", "fase": "02", "col": "c2", "fila": 5, "clase": "determinista",
     "texto": "Lee tablas y textos con reglas y escribe el JSON crudo; cada dato cita su sitio en el plano.",
     "corre": "worker", "codigo": "src/vellum/fase02_extraccion",
     "lee": ["lectura"], "escribe": ["extractions"], "consulta": ["equipment", "processing_profiles"]},
    {"id": "inferencia", "nombre": "Inferencia", "fase": "03", "col": "c2", "fila": 7, "clase": "determinista",
     "texto": "Cruza GA, hoja de datos, orientación y la otra revisión; completa con reglas A–D y pregunta lo dudoso.",
     "corre": "worker", "codigo": "src/vellum/fase03_inferencia",
     "lee": ["extractions", "lectura", "inference_rules"], "escribe": ["validated_extractions", "review_questions"],
     "consulta": ["equipment", "processing_profiles"], "etiquetas": ["juez IA opcional, apagado"]},
    {"id": "ingeniero", "nombre": "Ingeniero", "fase": "06", "col": "R", "fila": 8, "clase": "humano",
     "texto": "Contesta las preguntas con un clic. Cada respuesta es una versión nueva; si vale para el proyecto, propone una regla.",
     "corre": "web → Edge Function review-apply", "codigo": "apps/web · supabase/functions/review-apply",
     "lee": ["review_questions"], "ciclo": ["modified_extractions"], "actualiza": ["review_questions", "inference_rules"]},
    {"id": "desglose", "nombre": "Desglose", "fase": "04", "col": "c3", "fila": 10, "clase": "determinista",
     "texto": "Parte cada versión del JSON en campos sueltos, listos para buscar y para el visor.",
     "corre": "worker", "codigo": "src/vellum/fase04_motor_ifc/campos",
     "lee": ["validated_extractions", "modified_extractions"], "escribe": ["extracted_fields"]},
    {"id": "motor", "nombre": "Motor IFC", "fase": "04", "col": "c2", "fila": 10, "clase": "determinista",
     "texto": "Modela el equipo con familias paramétricas y escribe el IFC4 con GUID estables por pieza.",
     "corre": "worker", "codigo": "src/vellum/fase04_motor_ifc",
     "lee": ["validated_extractions", "modified_extractions"], "escribe": ["ifc_artifacts", "ifc_component_map"],
     "consulta": ["processing_profiles"], "etiquetas": ["IFC → Storage ifc"]},
    {"id": "datum", "nombre": "Datum", "fase": "06", "col": "R", "fila": 11, "clase": "asistente",
     "texto": "Responde con la evidencia del plano y propone cambios; solo se escriben al pulsar «Aplicar».",
     "corre": "API de Datum (Python) → review-apply", "codigo": "src/vellum/fase06_revision/datum · api",
     "lee": ["extracted_fields"], "ciclo": ["modified_extractions"],
     "consulta": ["documents", "ifc_models"]},
    {"id": "controles", "nombre": "Controles G08–G11", "fase": "05", "col": "c2", "fila": 12, "clase": "determinista",
     "texto": "Esquema (G08), reglas IDS (G09), geometría medida sobre la malla (G10) y referencia (G11).",
     "corre": "worker", "codigo": "src/vellum/fase05_validacion_ifc/g08…g11",
     "lee": ["ifc_artifacts"], "escribe": ["ifc_inspections", "reference_comparisons"],
     "actualiza": ["ifc_artifacts"], "consulta": ["documents"]},
    {"id": "publicacion", "nombre": "Publicación", "fase": "05", "col": "c2", "fila": 14, "clase": "determinista",
     "texto": "Publica el IFC solo si pasa los controles; si no, queda en borrador, visible y marcado.",
     "corre": "worker", "codigo": "src/vellum/fase05_validacion_ifc/publicacion",
     "lee": ["ifc_inspections", "reference_comparisons"], "escribe": ["ifc_models"], "consulta": ["ifc_artifacts"]},
    {"id": "delta", "nombre": "Delta", "fase": "06", "col": "c2", "fila": 16, "clase": "determinista",
     "texto": "Compara la revisión nueva con la anterior: cambios por causa raíz, IFC coloreado y BCF.",
     "corre": "worker", "codigo": "src/vellum/fase06_revision/delta",
     "lee": ["ifc_models"], "escribe": ["revision_diffs"],
     "consulta": ["validated_extractions", "modified_extractions"], "etiquetas": ["BCF → Storage reports"]},
]

# Flechas que necesitan salir o entrar por un lado concreto para no cruzar cajas: (de, a): (lado de salida, de entrada)
LADOS = {
    ("clasificador", "classifications"): ("left", "right"),
    ("inferencia", "review_questions"): ("right", "top"),
    ("validated_extractions", "desglose"): ("right", "left"),
    ("modified_extractions", "motor"): ("left", "right"),
    ("ingeniero", "modified_extractions"): ("bottom", "right"),
    ("datum", "modified_extractions"): ("top", "right"),
    ("motor", "ifc_component_map"): ("left", "top"),
    ("controles", "ifc_inspections"): ("left", "top"),
    ("controles", "reference_comparisons"): ("right", "top"),
    ("ifc_inspections", "publicacion"): ("bottom", "left"),
    ("reference_comparisons", "publicacion"): ("bottom", "right"),
}

# Buckets de Storage y qué tablas apuntan a sus ficheros
BUCKETS = {
    "documents": ("PDF y ficheros recibidos", ["documents"]),
    "pages": ("PNG de páginas y recortes", ["pages", "page_tiles"]),
    "extractions": ("copias de los JSON", ["extractions"]),
    "ifc": ("IFC compilados, publicados y coloreados", ["ifc_artifacts", "ifc_models", "revision_diffs"]),
    "reports": ("informes y BCF", ["revision_diffs"]),
}

# Lo que aún no existe
PENDIENTE = [
    {"titulo": "ops · colas del orquestador", "texto": "Órdenes de extracción y del motor IFC, intentos, traza de "
     "cada control (G08–G11), backtest de la inferencia y sesiones del asistente.",
     "tablas": ["extraction_jobs", "extraction_attempts", "ifc_jobs", "execution_gates", "inference_backtest",
                "chat_sessions", "chat_tools"]},
    {"titulo": "vistas", "texto": "IFC vigente por equipo, versiones que se pueden publicar y KPIs de calidad.",
     "tablas": ["v_ifc_current", "v_ifc_publishable", "v_ifc_source_versions", "v_kpi_ifc_quality",
                "v_kpi_reference_audit", "v_kpi_revisions_summary"]},
    {"titulo": "sec · quién ve qué", "texto": "Usuarios y permisos por equipo: políticas RLS con Supabase Auth.",
     "tablas": ["app_users", "document_acl"]},
]

# Lo que le interesa al ingeniero de la empresa, en el orden en que lo usa. Columnas elegidas; el resto se pliega.
INGENIERO = [
    {"paso": "1", "titulo": "Tus planos y tus equipos", "texto": "Cada fichero que subes y el equipo al que pertenece.",
     "tablas": [
        ("documents", "Cada plano, hoja de datos u orientación que entra, con su revisión y su plano de origen.",
         ["file_name", "tag", "doc_type", "rev", "rev_label", "doc_family_id", "revision_of_doc_id", "is_latest",
          "languages", "number_format", "text_quality", "data_alert", "data_alert_detail", "ingest_status",
          "uploaded_by", "uploaded_at"]),
        ("equipment", "El equipo (TAG) con su clasificación. Si algo no cuadra, queda en revisión y dice por qué.",
         ["tag", "family", "equipment_class", "support_type", "unit_system", "design_code", "flange_standard",
          "profile_id", "classification_status", "review_reason", "classified_by", "classified_at"]),
     ]},
    {"paso": "2", "titulo": "Lo que se leyó del plano", "texto": "El JSON definitivo y, campo a campo, de dónde sale cada dato.",
     "tablas": [
        ("validated_extractions", "El resumen de cada JSON definitivo: cuánto se leyó, cuánto completó una regla y qué falta.",
         ["tag", "rev", "status", "review_status", "n_open_questions", "overall_confidence", "n_fields",
          "n_fields_rules", "n_required_missing", "created_at"]),
        ("extracted_fields", "Cada dato del equipo con su valor, su unidad, la caja del plano de donde sale y su confianza.",
         ["tag", "rev", "source_table", "n_fields", "fields"]),
     ]},
    {"paso": "3", "titulo": "Lo que tienes que confirmar", "texto": "Como mucho tres preguntas por equipo, con opciones leídas del plano.",
     "tablas": [
        ("review_questions", "La duda que más avisos cierra. Se contesta con un clic; el IFC no espera por ella.",
         ["tag", "rev", "audience", "kind", "question_text", "options", "current_option_id", "priority", "status",
          "answer_option_id", "answer_value", "answer_scope", "answered_by", "answered_at", "tq_ref"]),
     ]},
    {"paso": "4", "titulo": "Tus cambios", "texto": "Nada se sobrescribe: cada cambio es una versión nueva, auditada.",
     "tablas": [
        ("modified_extractions", "Quién cambió qué, cuándo y con qué instrucción; valor de antes y de después.",
         ["tag", "rev", "instruction", "modified_by", "modified_at", "n_changes", "changed_fields", "changes",
          "base_modification_id"]),
     ]},
    {"paso": "5", "titulo": "El IFC y sus controles", "texto": "Solo se publica el IFC que pasa los controles.",
     "tablas": [
        ("ifc_models", "El IFC vigente de cada equipo y revisión, listo para abrir en cualquier visor.",
         ["tag", "rev", "uri", "ifc_schema", "schema_valid", "ids_valid", "status", "compiler_version", "created_at"]),
        ("ifc_inspections", "G10: cada medida del modelo comparada con lo que dice el plano, con su tolerancia.",
         ["component_id", "check_code", "expected_value", "measured_value", "unit", "error_abs", "tolerance", "result"]),
        ("reference_comparisons", "G11: el IFC frente al de referencia del equipo, si lo hay.",
         ["reference_uri", "status", "metrics", "notes"]),
     ]},
    {"paso": "6", "titulo": "Qué cambió entre revisiones", "texto": "El delta rev1 → rev2, agrupado por causa raíz.",
     "tablas": [
        ("revision_diffs", "Los cambios entre dos revisiones, con resumen, IFC coloreado y BCF para el gestor de incidencias.",
         ["tag", "rev_from", "rev_to", "has_changes", "headline", "n_root_causes", "n_changes_total", "n_pending",
          "n_administrative", "diff_ifc_uri", "bcf_uri", "summary_json"]),
     ]},
    {"paso": "7", "titulo": "Las reglas por tipo de equipo", "texto": "Qué se exige y qué revisa el humano en cada tipo de equipo.",
     "tablas": [
        ("processing_profiles", "Un perfil por tipo de equipo. Un tipo nuevo es una fila nueva, no código nuevo.",
         ["profile_id", "description", "match_family", "match_classes", "required_fields", "review_checklist", "active"]),
     ]},
]

# Claves de cada elemento de extracted_fields.fields que importan al ingeniero
CAMPOS_FIELDS = [
    ("field_path", "Ruta del dato en el JSON (nozzles[N3].elevation)"),
    ("entity_type · entity_key · field_name", "Qué pieza y qué dato: NOZZLE · N3 · elevation"),
    ("value_num · value_text", "El valor"),
    ("value_state", "VALUE · HOLD · TBD · NOT_APPLICABLE · NOT_OBSERVED. Un HOLD del plano no es un dato que falte"),
    ("unit · datum_ref", "Unidad (mm, deg, in, barg…) y referencia de la cota (BTL, TL, EJE…)"),
    ("raw_text", "Texto literal leído en el plano (4\"-300# RF)"),
    ("value_origin · basis · grade · rule_id", "Quién lo puso: leído, regla (grado A–D, con su regla) o ingeniero"),
    ("confidence", "Confianza calibrada, de 0 a 1"),
    ("validation_status · validation_note", "OK · WARNING · CONFLICT · ERROR, y por qué"),
    ("source_doc_id · source_page_id · source_bbox_pt", "Documento, página y caja del plano: lo que el visor resalta"),
    ("question_id", "Pregunta abierta que decide este campo"),
]


# ----------------------------------------------------------------------------------------------- base de datos
def leer_env() -> None:
    env = RAIZ / ".env"
    if "DATABASE_URL" in os.environ or not env.exists():
        return
    for line in env.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if s and not s.startswith("#") and "=" in s:
            k, v = s.split("=", 1)
            v = v.strip().strip("'\"")
            os.environ.setdefault(k.strip(), v)


def leer_esquema() -> dict:
    import psycopg

    with psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=20) as conn:
        tablas: dict[str, dict] = {}
        for oid, nombre, comentario in conn.execute(
            "select c.oid, c.relname, obj_description(c.oid, 'pg_class') from pg_class c "
            "where c.relnamespace = 'public'::regnamespace and c.relkind = 'r' order by c.relname"
        ):
            capa, _, texto = (comentario or "").partition(" · ")
            tablas[nombre] = {"oid": oid, "capa": capa.lower() or "sin_capa", "comentario": texto, "columnas": [],
                              "fks": [], "pk": []}
        por_oid = {t["oid"]: n for n, t in tablas.items()}

        for relid, col, tipo, notnull, comentario in conn.execute(
            "select a.attrelid, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, "
            "col_description(a.attrelid, a.attnum) from pg_attribute a "
            "join pg_class c on c.oid = a.attrelid "
            "where c.relnamespace = 'public'::regnamespace and c.relkind = 'r' and a.attnum > 0 "
            "and not a.attisdropped order by a.attrelid, a.attnum"
        ):
            tablas[por_oid[relid]]["columnas"].append(
                {"nombre": col, "tipo": tipo, "obligatoria": notnull, "comentario": comentario or ""})

        for relid, tipo, cols, frelid, fcols, deferrable in conn.execute(
            "select con.conrelid, con.contype, "
            "array(select a.attname from unnest(con.conkey) k join pg_attribute a on a.attrelid = con.conrelid and a.attnum = k), "
            "con.confrelid, "
            "array(select a.attname from unnest(con.confkey) k join pg_attribute a on a.attrelid = con.confrelid and a.attnum = k), "
            "con.condeferrable "
            "from pg_constraint con where con.connamespace = 'public'::regnamespace and con.contype in ('p', 'f')"
        ):
            t = tablas[por_oid[relid]]
            if tipo == "p":
                t["pk"] = list(cols)
            else:
                t["fks"].append({"cols": list(cols), "a": por_oid[frelid], "a_cols": list(fcols),
                                 "diferida": deferrable})

        migraciones = [v for (v,) in conn.execute(
            "select version from supabase_migrations.schema_migrations order by version")]
        buckets = {i: p for i, p in conn.execute("select id, public from storage.buckets")}
        version_pg = conn.execute("show server_version").fetchone()[0].split()[0]

    for t in tablas.values():
        del t["oid"]
    return {"tablas": tablas, "migraciones": migraciones, "buckets": buckets, "postgres": version_pg}


# ----------------------------------------------------------------------------------------------- comprobaciones
def comprobar(db: dict) -> None:
    errores = []
    en_almacen = [n for n, _ in ALMACEN["tablas"]]
    en_mapa = list(TABLAS_FLUJO) + en_almacen
    for n in db["tablas"]:
        if n not in en_mapa:
            errores.append(f"la tabla {n} está en la base pero no sale en el flujo (TABLAS_FLUJO o ALMACEN)")
    for n in en_mapa:
        if n not in db["tablas"]:
            errores.append(f"el flujo dibuja {n}, que no existe en la base")
    nodos = set(TABLAS_FLUJO) | {ALMACEN["id"], INICIO["id"]} | {a["id"] for a in AGENTES}
    escritas = set()
    for a in AGENTES:
        for clave in ("lee", "escribe", "ciclo"):
            for n in a.get(clave, []):
                if n not in nodos:
                    errores.append(f"el agente {a['id']} ({clave}) apunta a {n}, que no es un nodo del flujo")
        for clave in ("consulta", "actualiza"):
            errores += [f"el agente {a['id']} ({clave}) cita {n}, que no existe" for n in a.get(clave, [])
                        if n not in db["tablas"]]
        escritas |= set(a.get("escribe", [])) | set(a.get("ciclo", [])) | set(a.get("actualiza", []))
    for n in TABLAS_FLUJO:
        if n not in escritas and n not in ("processing_profiles",):
            errores.append(f"ningún agente escribe {n}")
    for (de, a) in LADOS:
        if de not in nodos or a not in nodos:
            errores.append(f"LADOS cita una flecha con un nodo que no existe: {de} → {a}")
    for g in INGENIERO:
        for n, _, cols in g["tablas"]:
            existentes = {c["nombre"] for c in db["tablas"].get(n, {}).get("columnas", [])}
            for c in cols:
                if c not in existentes:
                    errores.append(f"{n}.{c} está en la sección del ingeniero pero no existe")
    for b, (_, ts) in BUCKETS.items():
        if b not in db["buckets"]:
            errores.append(f"el bucket {b} no existe en Storage")
        errores += [f"bucket {b}: la tabla {t} no existe" for t in ts if t not in db["tablas"]]
    if errores:
        sys.exit("No se genera el documento:\n  - " + "\n  - ".join(errores))


def main() -> None:
    leer_env()
    db = leer_esquema()
    comprobar(db)
    datos = {
        "generado": date.today().isoformat(),
        "postgres": db["postgres"],
        "migraciones": db["migraciones"],
        "tablas": db["tablas"],
        "flujo": {
            "tablas": [{"id": n, "col": c, "fila": f, "corta": d} for n, (c, f, d) in TABLAS_FLUJO.items()],
            "almacen": {**ALMACEN, "tablas": [{"id": n, "corta": d} for n, d in ALMACEN["tablas"]]},
            "inicio": INICIO,
            "agentes": AGENTES,
            "lados": [{"de": de, "a": a, "sale": s, "entra": e} for (de, a), (s, e) in LADOS.items()],
        },
        "buckets": [{"id": b, "texto": t, "tablas": ts, "publico": db["buckets"][b]} for b, (t, ts) in BUCKETS.items()],
        "pendiente": PENDIENTE,
        "ingeniero": [{**g, "tablas": [{"nombre": n, "para": p, "columnas": cs} for n, p, cs in g["tablas"]]}
                      for g in INGENIERO],
        "campos_fields": CAMPOS_FIELDS,
    }
    html = PLANTILLA.read_text(encoding="utf-8").replace(
        "/*__DATOS__*/null", json.dumps(datos, ensure_ascii=False).replace("</", "<\\/"))
    SALIDA.write_text(html, encoding="utf-8")
    n_cols = sum(len(t["columnas"]) for t in db["tablas"].values())
    n_fks = sum(len(t["fks"]) for t in db["tablas"].values())
    print(f"{SALIDA.relative_to(RAIZ)}: {len(db['tablas'])} tablas, {n_cols} columnas, {n_fks} claves foráneas")


if __name__ == "__main__":
    main()
