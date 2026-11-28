// Ventana «Subir revisión» (desde la ficha de un equipo): elige el plano, suelta el PDF, mira qué va a pasar (sin
// escribir) y registra. Los documentos nuevos van por «Subir plano», en el resumen.
import { useEffect, useMemo, useRef, useState } from "react";
import { api, sha256, type Catalogo, type Documento, type PlanRevision } from "../api";
import { Icon } from "../icons";
import { TIPO_DOC, bytes, cls, planosDe } from "../util";
import { Ventana } from "../ui";

const PREFIJO: Record<string, string> = { GAD: "GA", HDM: "DATASHEET", VESOR: "ORIENTATION", ESTRUCTURA: "STRUCTURE" };

export function SubirRevision({ cat, tag, family, fichero, onClose, onHecho, onPlanoNuevo }: {
  cat: Catalogo; tag: string; family?: string; fichero?: File; onClose: () => void; onHecho: (doc: Documento) => void;
  onPlanoNuevo: (file?: File) => void;
}) {
  const planos = useMemo(() => planosDe(cat.documentos.filter((d) => d.tag === tag)).filter((p) => p.tipo !== "REFERENCE_MODEL"), [cat, tag]);
  const [fam, setFam] = useState(() => (planos.find((p) => p.family === family) || planos.find((p) => p.tipo === "GA") || planos[0])?.family);
  // sin plano elegido de antemano, el nombre del fichero propone a cuál va (HDM_… → la hoja de datos)
  const [tocado, setTocado] = useState(!!family && planos.some((p) => p.family === family));
  const [deducido, setDeducido] = useState(false);
  const plano = planos.find((p) => p.family === fam);
  const [file, setFile] = useState<File | null>(fichero ?? null);   // viene ya elegido si se cambió desde «Subir plano»
  const [hash, setHash] = useState<string | null>(null);
  const [plan, setPlan] = useState<PlanRevision | null>(null);
  const [planErr, setPlanErr] = useState<string | null>(null);
  const [fase, setFase] = useState<"elegir" | "calculando" | "listo" | "subiendo">("elegir");
  const [prog, setProg] = useState(0);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  // cada vez que cambian el fichero o el plano destino, se vuelve a preguntar qué pasaría
  useEffect(() => {
    if (!file || !plano) return;
    let vivo = true;
    (async () => {
      setFase("calculando");
      setPlan(null);
      setPlanErr(null);
      const h = hash ?? (await sha256(file));
      if (!vivo) return;
      setHash(h);
      try {
        const p = await api.planRevision(plano.vigente.doc_id, { file_name: file.name, sha256: h, size: file.size });
        if (vivo) setPlan(p);
      } catch (e) {
        if (vivo) setPlanErr((e as Error).message);
      } finally {
        if (vivo) setFase("listo");
      }
    })();
    return () => { vivo = false; };
  }, [file, plano?.family]); // eslint-disable-line react-hooks/exhaustive-deps

  const elegir = (f?: File | null) => {
    if (!f) return;
    if (!/\.(pdf|ifc)$/i.test(f.name)) { setPlanErr("Solo se aceptan PDF (planos) o IFC"); setFile(null); return; }
    setHash(null);
    setFile(f);
    const m = f.name.match(/^(GAD|HDM|VESOR|ESTRUCTURA)_/i);
    const destino = m && planos.find((p) => p.tipo === PREFIJO[m[1].toUpperCase()]);
    if (!tocado && destino) { setFam(destino.family); setDeducido(true); }
  };

  // avisos por el nombre del fichero (el nombre es una pista, nunca decide)
  const avisos: { k: "warn" | "info"; t: string }[] = [];
  if (file && plano) {
    const m = file.name.match(/^(GAD|HDM|VESOR|ESTRUCTURA)_(.+?)(?:_rev(\d+))?\.pdf$/i);
    if (m) {
      if (m[2].toUpperCase() !== (plano.tag || "").toUpperCase()) avisos.push({ k: "warn", t: `El nombre apunta al equipo ${m[2].toUpperCase()}, pero lo vas a añadir a ${plano.tag}.` });
      if (PREFIJO[m[1].toUpperCase()] !== plano.tipo) avisos.push({ k: "warn", t: `El nombre dice ${m[1].toUpperCase()} y el plano destino es ${TIPO_DOC[plano.tipo]?.corto}.` });
      if (plan && m[3] && +m[3] !== plan.rev) avisos.push({ k: "info", t: `El nombre dice rev${m[3]}; se registrará como rev${plan.rev}, la siguiente libre del plano.` });
    } else if (/\.pdf$/i.test(file.name)) {
      avisos.push({ k: "info", t: "El nombre no sigue la convención GAD_<TAG>_revN: no pasa nada, el enlace al plano lo fija el botón." });
    }
  }

  const registrar = async () => {
    if (!file || !plano) return;
    setFase("subiendo");
    setProg(0);
    try {
      const r = await api.subirRevision(plano.vigente.doc_id, file, setProg);
      onHecho(r.documento);
    } catch (e) {
      setPlanErr((e as Error).message);
      setFase("listo");
    }
  };

  return (
    <Ventana titulo="Subir revisión" sub={<>{tag} · el fichero entra como la siguiente revisión del plano y pasa a ser la vigente</>} onClose={onClose} ancho={640}>
      <div className="label" style={{ marginBottom: 8 }}>Plano</div>
      <div className="col" style={{ gap: 8, marginBottom: 18 }}>
        {planos.map((p) => (
          <button key={p.family} onClick={() => { setFam(p.family); setTocado(true); setDeducido(false); }} className="plano" aria-pressed={p.family === fam}
            style={{ textAlign: "left", cursor: "pointer", ...(p.family === fam ? { borderColor: "var(--fg)", boxShadow: "inset 0 0 0 1px var(--fg)" } : {}) }}>
            <div className="row">
              <span className="tipo">{TIPO_DOC[p.tipo]?.corto || "DOC"}</span>
              <span className="nombre grow">{p.vigente.file_name}</span>
              <span className="chip mono lime">vigente{p.vigente.rev != null ? ` rev${p.vigente.rev}` : ""}</span>
              <span className="ir" style={p.family === fam ? { background: "var(--fg)", color: "var(--lime)", borderColor: "var(--fg)" } : undefined}>
                <Icon n={p.family === fam ? "check" : "mas"} s={15} />
              </span>
            </div>
          </button>
        ))}
      </div>

      {!file ? (
        <div className={cls("drop", drag && "on")} onClick={() => input.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); elegir(e.dataTransfer.files[0]); }}>
          <span className="mas" style={{ pointerEvents: "none" }}><Icon n="subir" s={18} /></span>
          <div style={{ fontWeight: 500 }}>Suelta aquí el PDF de la nueva revisión</div>
          <div className="label" style={{ fontWeight: 400 }}>
            o haz clic para elegirlo · se calcula su huella SHA-256 para detectar duplicados
          </div>
        </div>
      ) : (
        <div className="plano" style={{ background: "var(--bg-raised)" }}>
          <div className="row">
            <Icon n="archivo" />
            <span className="nombre grow">{file.name}</span>
            <span className="label">{bytes(file.size)}</span>
            {fase !== "subiendo" && <button className="ibtn sm" onClick={() => { setFile(null); setPlan(null); setPlanErr(null); setFase("elegir"); }} aria-label="Quitar fichero"><Icon n="x" s={15} /></button>}
          </div>
          <div className="mono faint" style={{ fontSize: 11.5, marginTop: 6 }}>sha256 {hash ? hash.slice(0, 24) + "…" : "calculando…"}</div>
        </div>
      )}
      <input ref={input} type="file" accept=".pdf,.ifc" hidden onChange={(e) => elegir(e.target.files?.[0])} />

      {deducido && plano && <div className="aviso ok" style={{ marginTop: 12 }}><Icon n="check" s={16} /><span>Plano elegido por el nombre del fichero: {TIPO_DOC[plano.tipo]?.largo.toLowerCase()}. Puedes cambiarlo arriba.</span></div>}
      {fase === "calculando" && <div className="row muted" style={{ marginTop: 16 }}><span className="spin" /> Comprobando con el catálogo…</div>}
      {planErr && <div className="aviso err" style={{ marginTop: 16 }}><Icon n="alerta" s={16} /><span>{planErr}</span></div>}

      {plan && plano && (
        <>
          <div className="resumen" style={{ marginTop: 16 }}>
            <div className="r"><span>Se registra como</span><span><span className="chip lime mono">rev{plan.rev}</span> &nbsp;de {TIPO_DOC[plano.tipo]?.largo.toLowerCase()} · {plano.tag}</span></div>
            <div className="r"><span>Sustituye a</span><span className="mono" style={{ fontSize: 13 }}>{plan.supersedes ? `${plan.supersedes.file_name} (rev${plan.supersedes.rev ?? "—"})` : "—"}</span></div>
            <div className="r"><span>Destino en Storage</span><span className="mono" style={{ fontSize: 11.5, wordBreak: "break-all" }}>documents/{plan.storage_path}</span></div>
            <div className="r"><span>Visibilidad</span><span>{plan.visibilidad === "EXAMPLE" ? "La del plano: de ejemplo, la ve todo el mundo" : "La del plano: privada (su dueño, los ADMIN y con quien se comparta)"} · <span className="mono">plan_acl</span></span></div>
            <div className="r"><span>Después</span><span>El pipeline la recoge en su siguiente pasada: preprocesado → extracción → IFC. El plano queda con {plan.family_size} revisiones.</span></div>
          </div>
          {avisos.map((a, i) => <div key={i} className={`aviso ${a.k}`} style={{ marginTop: 10 }}><Icon n="alerta" s={16} /><span>{a.t}</span></div>)}
          <div className="aviso ok" style={{ marginTop: 10 }}>
            <Icon n="db" s={16} />
            <span>El fichero sube a Storage y la Edge Function <span className="mono">documents-upload</span> lo registra en <span className="mono">documents</span> (linaje DASHBOARD) tras comprobar su SHA-256.</span>
          </div>
        </>
      )}

      {fase === "subiendo" && (
        <div style={{ marginTop: 16 }}>
          <div className="row label" style={{ marginBottom: 6 }}><span className="grow">{prog < 1 ? "Subiendo a Storage…" : "Comprobando y registrando…"}</span><span className="mono">{Math.round(prog * 100)} %</span></div>
          <div className="barra"><span style={{ width: `${Math.max(4, prog * 100)}%` }} /></div>
        </div>
      )}

      <div className="row" style={{ marginTop: 22, justifyContent: "flex-end" }}>
        <button className="btn ghost sm" onClick={() => onPlanoNuevo(file ?? undefined)} title="Abrir «Subir plano» con este mismo fichero">¿Es un documento nuevo, no una revisión?</button>
        <span className="grow" />
        <button className="btn ghost" onClick={onClose}>Cancelar</button>
        <button className="btn pri" disabled={!plan || fase !== "listo" || !!planErr} onClick={registrar}>
          <Icon n="subir" s={17} /> {plan ? `Registrar rev${plan.rev}` : "Registrar revisión"}
        </button>
      </div>
    </Ventana>
  );
}
