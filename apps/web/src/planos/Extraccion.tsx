// «Lo que ha leído el pipeline»: el modelo validado de un equipo con la evidencia de cada dato en el plano.
import { useEffect, useState } from "react";
import { api } from "../api";
import type { Evid, Extraccion, Hoja } from "../datos/extraccion";
import { Icon } from "../icons";
import { cls, mm } from "../util";

const CAMPO: Record<string, string> = {
  "design.code": "Código de diseño", "design.design_pressure": "Presión de diseño", "design.design_temperature": "Temperatura de diseño",
  "design.test_pressure": "Presión de prueba", "design.mdmt": "MDMT", "design.corrosion_allowance": "Sobreespesor de corrosión",
  "operating.operating_pressure": "Presión de operación", "operating.operating_temperature": "Temperatura de operación",
  "operating.fluid": "Fluido", "weights.empty": "Peso vacío", "weights.operating": "Peso en operación", "weights.lifting": "Peso de izado",
  "weights.test": "Peso en prueba",
};
const ORIGEN: Record<string, [string, string]> = {
  READ: ["leído", "ok"], RECONCILED: ["reconciliado", ""], DERIVED: ["derivado", ""], INFERRED: ["inferido", "warn"],
  STANDARD: ["norma", ""], DEFAULT: ["por defecto", "warn"], ENGINEER: ["ingeniero", "lime"],
};
const KIND: Record<string, string> = {
  CYLINDER: "virola", ELLIPSOIDAL: "fondo elíptico", TORISPHERICAL: "fondo toriesférico", HEMISPHERICAL: "fondo semiesférico", CONE: "cono",
  SKIRT: "faldón", LEGS: "patas", SADDLE: "cuna", NOZZLE: "boquilla", MANHOLE: "boca de hombre", INSTRUMENT: "instrumento", VENT: "venteo",
  PLATFORM: "plataforma", LADDER: "escalera", FLAT_BOTTOM: "fondo plano", ROOF: "techo",
};
const KIND_PL: Record<string, string> = {
  CYLINDER: "virolas", ELLIPSOIDAL: "fondos elípticos", TORISPHERICAL: "fondos toriesféricos", HEMISPHERICAL: "fondos semiesféricos",
  CONE: "conos", NOZZLE: "boquillas", MANHOLE: "bocas de hombre", INSTRUMENT: "instrumentos", VENT: "venteos", PLATFORM: "plataformas",
  LADDER: "escaleras", SADDLE: "cunas",
};
const ESTADO: Record<string, string> = { VALIDATED: "validado", NEEDS_REVIEW: "por revisar", REJECTED: "rechazado" };
const SEV: Record<string, [string, string]> = { MAJOR: ["importante", "err"], MINOR: ["menor", "warn"], INFO: ["info", "ghost"] };
const UNIDAD: Record<string, string> = { degC: "°C", barg: "barg", kg: "kg", mm: "mm", deg: "°" };

function valor(h: Hoja) {
  const v = typeof h.v === "number" ? mm(h.v, Number.isInteger(h.v) ? 0 : 1) : String(h.v ?? "—");
  return `${v}${h.u ? ` ${UNIDAD[h.u] || h.u}` : ""}`;
}

export function ExtraccionEquipo({ tag, revs, revInicial, onEvidencia }: {
  tag: string; revs: number[]; revInicial: number | null;
  onEvidencia: (docId: string, page: number, bbox?: number[], etiqueta?: string) => void;
}) {
  const [rev, setRev] = useState<number | null>(revInicial);
  const [d, setD] = useState<Extraccion | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [verComp, setVerComp] = useState(false);
  const [verIss, setVerIss] = useState(false);

  useEffect(() => {
    let vivo = true;
    setD(null); setErr(null);
    api.extraccion(tag, rev)   // con caché de 5 minutos por (tag, rev)
      .then((x) => { if (vivo) setD(x); })
      .catch((e) => vivo && setErr(String(e.message || e)));
    return () => { vivo = false; };
  }, [tag, rev]);

  const ver = (h: { evid: Evid[] }, etiqueta: string) => {
    const e = h.evid.find((x) => x.page != null);
    if (e) onEvidencia(e.doc_id, e.page!, e.bbox || undefined, etiqueta);
  };
  const BotonVer = ({ h, etiqueta }: { h: { evid: Evid[] }; etiqueta: string }) =>
    h.evid.some((x) => x.page != null)
      ? <button className="ibtn sm tip" data-tip={`Ver en el plano · ${h.evid[0].method || ""}`} onClick={() => ver(h, etiqueta)} aria-label="Ver en el plano"><Icon n="ojo" s={14} /></button>
      : <span style={{ width: 28 }} />;

  const porTipo = new Map<string, number>();
  d?.componentes.forEach((c) => porTipo.set(c.kind, (porTipo.get(c.kind) || 0) + 1));

  return (
    <div className="sec">
      <div className="row" style={{ marginBottom: 12, flexWrap: "wrap" }}>
        <div className="h3 grow" style={{ fontSize: 17 }}>Lo que ha leído el pipeline</div>
        {revs.length > 1 && (
          <div className="seg sm">
            {revs.map((r) => <button key={r} aria-pressed={rev === r} onClick={() => setRev(r)}>rev{r}</button>)}
          </div>
        )}
      </div>
      {!d && !err && <div className="row muted" style={{ fontSize: 13 }}><span className="spin" /> Leyendo el modelo validado y sus lecturas…</div>}
      {err && <div className="aviso info"><Icon n="db" s={16} /><span>{err}</span></div>}
      {d && (
        <>
          <div className="row" style={{ gap: 6, flexWrap: "wrap", marginBottom: 12 }}>
            {d.overall_confidence != null && <span className={cls("chip mono", d.overall_confidence >= 0.8 ? "lime" : "warn")}><i />confianza {Math.round(d.overall_confidence * 100)} %</span>}
            <span className="chip mono ghost">{d.n_lecturas} lecturas</span>
            <span className="chip mono ghost">{d.componentes.length} componentes</span>
            <span className="chip mono ghost">{ESTADO[d.status] || d.status.toLowerCase()}</span>
          </div>

          <table className="tabla compacta" style={{ marginBottom: 14 }}>
            <tbody>
              {d.atributos.map((a) => {
                const k = `${a.grupo}.${a.campo}`;
                const o = ORIGEN[a.b || ""] || [a.b?.toLowerCase() || "", ""];
                const pc = a.conf != null ? Math.round(a.conf * 100) : null;
                return (
                  <tr key={k} title={a.raw || ""}>
                    <td className="muted" style={{ fontSize: 12.5 }}>{CAMPO[k] || k}</td>
                    <td className="mono" style={{ fontSize: 12.5, fontWeight: 600 }}>{valor(a)}{a.alt > 0 && <span className="faint tip" data-tip="Había otros valores candidatos" style={{ fontWeight: 400 }}> · {a.alt} alt.</span>}</td>
                    <td><span className={cls("chip mono", o[1])} style={{ fontSize: 10.5 }}>{o[0]}</span></td>
                    <td className="num" style={{ color: pc != null && pc < 80 ? "var(--amber-ink)" : undefined }}>{pc != null ? `${pc} %` : "—"}</td>
                    <td style={{ width: 30 }}><BotonVer h={a} etiqueta={`${CAMPO[k] || k} = ${valor(a)}`} /></td>
                  </tr>
                );
              })}
            </tbody>
          </table>

          <div className="row" style={{ gap: 6, flexWrap: "wrap", marginBottom: 8 }}>
            {[...porTipo.entries()].map(([k, n]) => <span key={k} className="chip"><b className="mono">{n}</b> {n > 1 ? KIND_PL[k] || KIND[k] || k.toLowerCase() : KIND[k] || k.toLowerCase()}</span>)}
            <button className="btn sm ghost" onClick={() => setVerComp((v) => !v)}>{verComp ? "Ocultar" : "Ver"} componentes <Icon n={verComp ? "abajo" : "der"} s={13} /></button>
          </div>
          {verComp && (
            <div className="col" style={{ gap: 6, marginBottom: 12 }}>
              {d.componentes.map((c) => (
                <div key={c.id} className="plano" style={{ padding: "8px 12px" }}>
                  <div className="row" style={{ marginBottom: 6 }}><b className="mono" style={{ fontSize: 12.5 }}>{c.id}</b><span className="label">{KIND[c.kind] || c.kind}</span></div>
                  <div className="row" style={{ gap: 4, flexWrap: "wrap" }}>
                    {c.params.map((p) => (
                      <button key={p.param} className={cls("chip mono", p.b === "INFERRED" && "warn", p.data_alert && "warn")} style={{ fontSize: 11, cursor: p.evid.length ? "pointer" : "default" }}
                        title={`${p.b || ""}${p.rule ? " · " + p.rule : ""}${p.conf != null ? " · " + Math.round(p.conf * 100) + " %" : ""}`}
                        onClick={() => ver(p, `${c.id} ${p.param} = ${valor(p)}`)}>
                        <span className="faint">{p.param}</span> {valor(p)}{p.evid.length > 0 && <Icon n="ojo" s={11} />}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}

          {d.issues.length > 0 && (
            <>
              <div className="row" style={{ marginTop: 6, marginBottom: 8 }}>
                <span className="label grow">Avisos de la inferencia</span>
                {(["MAJOR", "MINOR", "INFO"] as const).map((s) => {
                  const n = d.issues.filter((i) => i.severity === s).length;
                  return n ? <span key={s} className={cls("chip", SEV[s][1])}><i />{n} {SEV[s][0]}</span> : null;
                })}
              </div>
              <div className="col" style={{ gap: 6 }}>
                {(verIss ? d.issues : d.issues.slice(0, 4)).map((i, k) => (
                  <div key={k} className={cls("aviso", i.severity === "MAJOR" ? "err" : i.severity === "MINOR" ? "warn" : "info")} style={{ alignItems: "center" }}>
                    <span className="mono" style={{ fontSize: 11, flex: "none", minWidth: 74 }}>{i.component || i.code}</span>
                    <span className="grow" style={{ fontSize: 12.5 }}>{i.message}</span>
                    <BotonVer h={i} etiqueta={i.message.slice(0, 80)} />
                  </div>
                ))}
              </div>
              {d.issues.length > 4 && <button className="btn sm ghost" style={{ marginTop: 6 }} onClick={() => setVerIss((v) => !v)}>{verIss ? "Ver menos" : `Ver los ${d.issues.length} avisos`}</button>}
            </>
          )}
        </>
      )}
    </div>
  );
}
