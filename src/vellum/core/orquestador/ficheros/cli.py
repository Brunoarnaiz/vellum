"""Línea de comandos sobre ficheros (``python -m vellum ficheros …``): JSON e IFC en disco, sin almacén ni red.

    samples         [--out DIR]                          las 5 muestras sintéticas: JSON, IFC, IDS y validación
    ifc             MODELO.json [--out X.ifc] [--infer --rules R.yaml …]
                                                         IFC de un JSON (EquipmentModel o capa B), sin validar
    ifc-contrato    [MODELO.json …] [--out DIR]          IFC de cada JSON definitivo (contracts/ejemplos por defecto)
    compilar        MODELO.json [--anterior A.json] [--ref REF.ifc] [--out DIR]
                                                         la tubería entera: IFC, G08–G11, IFC de cambios y delta
    validate        X.ifc [--html IDS.html]              G08 (esquema, unidades, sólidos) y G09 (IDS)
    inspect         X.ifc MODELO.json                    G10: la geometría del IFC frente al JSON
    compare         NUESTRO.ifc REFERENCIA.ifc           G11: frente a un IFC de referencia
    faults          MODELO.json [--json]                 informe de faults (validadores y reglas de la fase 03)
    schemas         [--out contracts/esquemas]           JSON Schema de los contratos que salen del código
    infer           MODELO.json [--rules …] [--notes …] [--prev A.json] [--out X.json]
                                                         capa de inferencia sobre un modelo
    infer-backtest  [--baseline F] [--check] [--update]  «ocultar y predecir» sobre las muestras (puerta de regresión)
    infer-rules                                          catálogo de reglas y plantillas de notas
    infer-fit       MODELO.json … [--out empresa.yaml]   priors de empresa a partir de equipos validados
    resolve         LECTURAS.json [--out X.json] [--rows DIR]
                                                         JSON crudo (capa A) → JSON definitivo (capa B)

Los JSON pueden ser ``EquipmentModel`` o el JSON definitivo del contrato (capa B, ``ga2model.model/…``); se cargan como
los carga el tramo IFC, con la plantilla que declare el JSON. El diff entre revisiones está en
``python -m vellum revision``. Nada de esto llama a modelos de pago salvo ``resolve --juez``.

Viene de hack-tc03: ``ga2model/cli.py``. ``bundle`` es ahora ``compilar``; ``bank`` (banco sintético) no está.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

LINEA_BASE = Path("bench/inferencia_linea_base.json")
EJEMPLOS = Path("contracts/ejemplos")


def _cargar(p: str | Path):
    from vellum.fase04_motor_ifc.entrada.carga import load_equipment_payload

    return load_equipment_payload(Path(p))


def _modelo(p: str | Path):
    return _cargar(p)[0]


def cmd_samples(a) -> int:
    from vellum.core.contrato.muestras import all_samples
    from vellum.fase03_inferencia.validadores import validate_model
    from vellum.fase04_motor_ifc.ifc import write_ifc
    from vellum.fase05_validacion_ifc.g08_esquema import validate_ifc

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    malos = 0
    for m in all_samples():
        t = m.tag_value
        (out / f"{t}.json").write_text(m.model_dump_json(indent=1), encoding="utf-8")
        write_ifc(m, out / f"{t}.ifc")
        rep = validate_ifc(out / f"{t}.ifc", ids_html=out / f"{t}.ids.html")
        (out / f"{t}.validacion.md").write_text(rep.to_markdown() + "\n\n" + validate_model(m).to_markdown() + "\n",
                                                encoding="utf-8")
        malos += not rep.ok
        print(f"{t}: IFC {'válido' if rep.ok else 'CON ERRORES'} → {out / (t + '.ifc')}")
    return 1 if malos else 0


def cmd_ifc(a) -> int:
    from vellum.fase04_motor_ifc.geometria import build_assembly
    from vellum.fase04_motor_ifc.ifc import write_ifc

    m, plantilla = _cargar(a.model)
    if a.infer:
        from vellum.fase03_inferencia.reglas import complete, params_from

        m = complete(m, params_from(a.rules))
    out = a.out or str(Path(a.model).with_suffix(".ifc"))
    write_ifc(m, out, schema=a.schema, origin=a.origin, geometry=a.geometry,
              assembly=build_assembly(m, origin=a.origin, ifc_template=plantilla))
    print(out)
    return 0


def cmd_ifc_contrato(a) -> int:
    from vellum.fase04_motor_ifc.geometria import build_assembly
    from vellum.fase04_motor_ifc.ifc import write_ifc
    from vellum.fase05_validacion_ifc.g08_esquema import validate_ifc

    modelos = [Path(p) for p in a.models] or sorted(EJEMPLOS.glob("*.modelo.json"))
    if not modelos:
        print(f"No hay modelos: pasa ficheros *.modelo.json o ejecútalo desde la raíz del repo ({EJEMPLOS}/)",
              file=sys.stderr)
        return 2
    fallos = 0
    for mp in modelos:
        try:
            m, plantilla = _cargar(mp)
            out = Path(a.out) / m.tag_value / f"rev{m.rev}.ifc"
            write_ifc(m, out, schema=a.schema, assembly=build_assembly(m, ifc_template=plantilla))
            rep = validate_ifc(out)
            fallos += not rep.ok
            print(f"{'OK ' if rep.ok else 'MAL'} {out}")
        except Exception as e:  # noqa: BLE001 — un modelo roto no impide generar los demás
            fallos += 1
            print(f"ERR {mp}: {type(e).__name__}: {e}"[:400])
    return 1 if fallos else 0


def cmd_compilar(a) -> int:
    from .tuberia import compilar_ficheros

    out = Path(a.out or Path("out/compilar") / Path(a.model).name.split(".")[0])
    p = compilar_ficheros(a.model, out, anterior=a.anterior, ifc_anterior=a.ifc_anterior, referencia=a.ref,
                          schema=a.schema, timestamp=a.timestamp, ids=not a.sin_ids)
    if a.json:
        print(json.dumps(p.resumen(), ensure_ascii=False, indent=1))
    else:
        print(f"{p.artifact_id} · {p.estado} · faults bloqueantes: {p.faults_bloqueantes}")
        for k, r in p.controles.items():
            print(f"   {k}  {r}")
        print(f"   IFC          {p.ifc}")
        if p.ifc_cambios:
            print(f"   IFC cambios  {p.ifc_cambios}")
        print(f"   informes     {out} (resumen.json, validacion.md{', delta/' if p.ifc_cambios else ''})")
    return 0 if p.validacion_ok else 1


def cmd_validate(a) -> int:
    from vellum.fase05_validacion_ifc.g08_esquema import validate_ifc

    rep = validate_ifc(a.ifc, ids_html=a.html)
    print(rep.to_markdown())
    return 0 if rep.ok else 1


def cmd_inspect(a) -> int:
    from vellum.fase04_motor_ifc.geometria import build_assembly
    from vellum.fase05_validacion_ifc.g10_geometria import inspect_ifc

    m, plantilla = _cargar(a.model)
    rep = inspect_ifc(a.ifc, m, assembly=build_assembly(m, origin=a.origin, ifc_template=plantilla))
    print(rep.model_dump_json(indent=1) if a.json else rep.to_markdown())
    return 0 if rep.passed else 1


def cmd_compare(a) -> int:
    from vellum.fase05_validacion_ifc.g11_referencia import compare

    print(compare(a.ours, a.ref, name=Path(a.ref).stem).to_markdown())
    return 0


def cmd_faults(a) -> int:
    from vellum.fase03_inferencia.reglas import run_checks
    from vellum.fase03_inferencia.validadores import validate_model
    from vellum.fase04_motor_ifc.faults import detect_faults

    m = _modelo(a.model)
    rep = detect_faults(m, validacion=validate_model(m), comprobaciones=run_checks(m, include_validators=False))
    print(rep.model_dump_json(indent=1) if a.json else rep.to_markdown())
    return 1 if rep.blocking else 0


def esquemas() -> dict[str, dict]:
    """Los JSON Schema que salen del código: nombre del fichero → esquema."""
    from vellum.core.contrato.esquema import EquipmentModel
    from vellum.core.contrato.faults import FaultReport
    from vellum.fase03_inferencia.reglas import InferenceReport
    from vellum.fase06_revision.delta.semantica import RevisionDelta

    return {f"{nombre}.schema.json": modelo.model_json_schema()
            for nombre, modelo in (("equipment", EquipmentModel), ("fault_report", FaultReport),
                                   ("revision_delta", RevisionDelta), ("inference_report", InferenceReport))}


def cmd_schemas(a) -> int:
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for nombre, esquema in esquemas().items():
        (out / nombre).write_text(json.dumps(esquema, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(out / nombre)
    return 0


def cmd_infer(a) -> int:
    from vellum.fase03_inferencia.reglas import Scope, infer, params_from

    notas = [(Path(n).name, Path(n).read_text(encoding="utf-8")) for n in a.notes]
    rep, hecho = infer(_modelo(a.model), params_from(a.rules), notes=notas or None, notes_scope=Scope(a.notes_scope),
                       prev=_modelo(a.prev) if a.prev else None)
    if a.out:
        Path(a.out).write_text(hecho.model_dump_json(indent=1), encoding="utf-8")
    if a.report:
        Path(a.report).write_text(rep.model_dump_json(indent=1), encoding="utf-8")
    print(rep.model_dump_json(indent=1) if a.json else rep.to_markdown())
    return 0


def comprobar_backtest(res: dict, base: dict) -> list[str]:
    """Lo que empeora frente a la línea base: cobertura, acierto o el acierto de algún grado."""
    peor = [k for k in ("coverage", "accuracy") if res[k] + 1e-9 < base.get(k, 0)]
    peor += [f"grado {g}" for g, v in base.get("by_grade", {}).items()
             if res["by_grade"].get(g, {}).get("accuracy", 0) + 1e-9 < v["accuracy"]]
    return peor


def cmd_infer_backtest(a) -> int:
    from vellum.core.contrato.muestras import all_samples
    from vellum.fase03_inferencia.reglas import backtest as B

    res = B.run(all_samples())
    print(B.to_markdown(res))
    base = Path(a.baseline)
    if a.check:
        if not base.exists():
            print(f"No está la línea base {base}: genérala con --update", file=sys.stderr)
            return 2
        peor = comprobar_backtest(res, json.loads(base.read_text(encoding="utf-8")))
        if peor:
            print("EMPEORA: " + ", ".join(peor))
            return 1
        print(f"Igual o mejor que la línea base ({base})")
    if a.update:
        base.parent.mkdir(parents=True, exist_ok=True)
        B.save(res, base)
        print(f"línea base: {base}")
    return 0


def cmd_infer_rules(a) -> int:
    from vellum.fase03_inferencia.reglas.notas import TEMPLATES
    from vellum.fase03_inferencia.reglas.registro import rules

    print("| Regla | Qué hace | Tipo | Grado | Capa | Fuente |")
    print("|---|---|---|---|---|---|")
    for spec, _ in sorted(rules(), key=lambda r: r[0].id):
        print(f"| `{spec.id}` | {spec.title} | {spec.kind} | {spec.grade.value} | {spec.scope.value} | "
              f"{spec.source or ''} |")
    print("\n| Plantilla de nota | Qué reconoce |")
    print("|---|---|")
    for t in TEMPLATES:
        print(f"| `{t.id}` | {t.title} |")
    return 0


def cmd_infer_fit(a) -> int:
    import yaml

    from vellum.fase03_inferencia.reglas import backtest as B

    ajustado = B.fit_priors(_modelo(p) for p in a.models)
    if not ajustado:
        print("Hacen falta al menos 3 equipos con peso en vacío para ajustar priors", file=sys.stderr)
        return 1
    Path(a.out).write_text(yaml.safe_dump(ajustado, allow_unicode=True, sort_keys=False), encoding="utf-8")
    print(a.out)
    return 0


def cmd_resolve(a) -> int:
    from vellum.core.contrato.capas.desglose import extracted_fields_row
    from vellum.fase03_inferencia.filas import validated_extraction_row
    from vellum.fase03_inferencia.resolutor.proceso import resolve

    rd = json.loads(Path(a.readings).read_text(encoding="utf-8"))
    rd = rd.get("payload", rd)                   # también una fila de extractions exportada
    notas = [(Path(n).name, Path(n).read_text(encoding="utf-8")) for n in a.notes]
    juez = None
    if a.juez:
        from vellum.core import ia
        from vellum.fase03_inferencia.juez import Judge

        err = ia.error_credenciales()
        if err:
            print(f"ERROR: el juez no puede llamar al modelo: {err}", file=sys.stderr)
            return 2
        juez = Judge(model_key=a.juez_modelo)
    r = resolve(rd, notes=notas, judge=juez, as_of=a.as_of)
    m = r.model
    n_por = Counter(c["type"] for c in m["components"])
    print(f"{m['equipment']['tag']} rev {m['equipment']['rev']} · {m['equipment']['class']} · "
          + ", ".join(f"{k} {v}" for k, v in n_por.items()))
    print(f"contrato: {'OK' if r.ok else 'ERRORES'} · sha256 {r.model_sha256[:12]}…"
          + (" · necesita revisión" if r.needs_review else ""))
    for e in r.errors[:20]:
        print(f"  ✗ {e}")
    sev = Counter(i["severity"] for i in m["issues"])
    print("avisos: " + (", ".join(f"{k} {sev[k]}" for k in ("BLOCKER", "MAJOR", "MINOR", "INFO") if sev[k]) or "ninguno"))
    for i in [i for i in m["issues"] if i["severity"] in ("BLOCKER", "MAJOR")][:15]:
        print(f"  · {i['code']:<18} {i.get('component') or '':<22} {i['message']}")
    print(f"triaje: {r.review_status} · {len(r.questions)} preguntas")
    for q in r.questions:
        print(f"  ? [{q['audience']}] {q['question_text']}")
    if a.out:
        Path(a.out).write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
        print(a.out)
    if a.rows:
        out = Path(a.rows)
        out.mkdir(parents=True, exist_ok=True)
        ex_id = (m["inputs"].get("extraction_ids") or ["local"])[0]
        v = validated_extraction_row(r, extraction_id=ex_id, equipment_id=None, created_at=m["inputs"]["as_of"],
                                     judge_model=getattr(juez, "model_id", None) if juez and r.judge else None)
        f = extracted_fields_row(m, rd, json_id=v["validated_extraction_id"], source_table="VALIDATED",
                                 validated_extraction_id=v["validated_extraction_id"], equipment_id=None,
                                 created_at=m["inputs"]["as_of"], verdicts=r.judge)
        for nombre, fila in (("validated_extractions", v), ("extracted_fields", f)):
            (out / f"{nombre}.json").write_text(json.dumps(fila, ensure_ascii=False, indent=1, default=str),
                                                encoding="utf-8")
        print(f"filas: {out} (validated_extractions.json y extracted_fields.json)")
    return 0 if r.ok else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="python -m vellum ficheros", description=__doc__.split("\n\n")[0],
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("samples", help="las 5 muestras sintéticas: JSON, IFC, informe IDS y validación")
    s.add_argument("--out", default="out/samples")
    s = sub.add_parser("ifc", help="IFC de un JSON (EquipmentModel o capa B), sin validar")
    s.add_argument("model")
    s.add_argument("--out", help="por defecto, el JSON con extensión .ifc")
    s.add_argument("--schema", default="IFC4", choices=["IFC4", "IFC4X3"])
    s.add_argument("--origin", default="datum")
    s.add_argument("--geometry", default="parametric")
    s.add_argument("--infer", action="store_true", help="completa el modelo con la capa de inferencia antes")
    s.add_argument("--rules", nargs="*", default=[], help="YAML de capas de conocimiento (empresa, proyecto…)")
    s = sub.add_parser("ifc-contrato", help="IFC y G08 de cada JSON definitivo → <out>/<TAG>/rev<N>.ifc")
    s.add_argument("models", nargs="*", help=f"*.modelo.json; por defecto {EJEMPLOS}/*.modelo.json")
    s.add_argument("--out", default="out/contrato")
    s.add_argument("--schema", default="IFC4", choices=["IFC4", "IFC4X3"])
    s = sub.add_parser("compilar", help="la tubería entera sin almacén: IFC, G08–G11, IFC de cambios y delta")
    s.add_argument("model")
    s.add_argument("--anterior", help="JSON de la revisión anterior: IFC de cambios, diff, resumen y BCF")
    s.add_argument("--ifc-anterior", help="IFC ya compilado de la revisión anterior (si no, se escribe de su JSON)")
    s.add_argument("--ref", help="IFC de referencia para G11")
    s.add_argument("--out", help="carpeta de salida (por defecto out/compilar/<nombre del JSON>)")
    s.add_argument("--schema", default="IFC4", choices=["IFC4", "IFC4X3"])
    s.add_argument("--timestamp", help="fecha fija de compilación (ISO): mismo IFC byte a byte")
    s.add_argument("--sin-ids", action="store_true", help="sin G09 (IDS)")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("validate", help="G08 (esquema, unidades, sólidos) y G09 (IDS) de un IFC")
    s.add_argument("ifc")
    s.add_argument("--html", help="informe IDS en HTML")
    s = sub.add_parser("inspect", help="G10: la geometría del IFC frente al JSON")
    s.add_argument("ifc")
    s.add_argument("model")
    s.add_argument("--origin", default="datum")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("compare", help="G11: frente a un IFC de referencia")
    s.add_argument("ours")
    s.add_argument("ref")
    s = sub.add_parser("faults", help="informe de faults (validadores y reglas de la fase 03)")
    s.add_argument("model")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("schemas", help="JSON Schema de los contratos que salen del código")
    s.add_argument("--out", default="contracts/esquemas")
    s = sub.add_parser("infer", help="capa de inferencia sobre un modelo")
    s.add_argument("model")
    s.add_argument("--rules", nargs="*", default=[], help="YAML de capas: company/client/project/equipment")
    s.add_argument("--notes", nargs="*", default=[], help="ficheros de texto con notas de planos o HDM")
    s.add_argument("--notes-scope", default="project", choices=["company", "client", "project", "equipment"])
    s.add_argument("--prev", help="JSON de la revisión anterior (herencia y cambios derivados)")
    s.add_argument("--out", help="JSON completado")
    s.add_argument("--report", help="informe de inferencia en JSON")
    s.add_argument("--json", action="store_true")
    s = sub.add_parser("infer-backtest", help="«ocultar y predecir» sobre las muestras: la puerta de regresión")
    s.add_argument("--baseline", default=str(LINEA_BASE))
    s.add_argument("--check", action="store_true", help="sale con 1 si empeora frente a la línea base")
    s.add_argument("--update", action="store_true", help="reescribe la línea base")
    sub.add_parser("infer-rules", help="catálogo de reglas y plantillas de notas")
    s = sub.add_parser("infer-fit", help="priors de empresa a partir de equipos validados")
    s.add_argument("models", nargs="+")
    s.add_argument("--out", default="empresa.yaml")
    s = sub.add_parser("resolve", help="JSON crudo (capa A) → JSON definitivo (capa B)")
    s.add_argument("readings", help="lecturas ga2model.readings/1.0 (o una fila de extractions con payload)")
    s.add_argument("--out", help="JSON definitivo (capa B)")
    s.add_argument("--rows", help="carpeta para las filas de validated_extractions y extracted_fields")
    s.add_argument("--notes", nargs="*", default=[], help="ficheros de texto con notas del plano")
    s.add_argument("--as-of", help="fecha fija para inputs.as_of (reproducible)")
    s.add_argument("--juez", action="store_true", help="revisa los casos dudosos con el juez LLM (gasta en modelos)")
    s.add_argument("--juez-modelo", choices=["opus", "sonnet", "haiku"],
                   help="por defecto Opus (VELLUM_LLM_OPUS=haiku para probar con Haiku)")
    return ap


COMANDOS = {"samples": cmd_samples, "ifc": cmd_ifc, "ifc-contrato": cmd_ifc_contrato, "compilar": cmd_compilar,
            "validate": cmd_validate, "inspect": cmd_inspect, "compare": cmd_compare, "faults": cmd_faults,
            "schemas": cmd_schemas, "infer": cmd_infer, "infer-backtest": cmd_infer_backtest,
            "infer-rules": cmd_infer_rules, "infer-fit": cmd_infer_fit, "resolve": cmd_resolve}


def main(argv: list[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    return COMANDOS[a.cmd](a)
