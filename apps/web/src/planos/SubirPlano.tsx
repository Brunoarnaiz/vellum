// Ventana «Subir plano»: un documento que aún no está en el sistema. Se eligen el equipo (o se escribe uno nuevo), el
// tipo y la revisión; el nombre del fichero los propone. Las revisiones de un plano que ya existe se suben desde la
// ficha de su equipo, para que queden enlazadas a su plano.
import { useEffect, useMemo, useRef, useState } from "react";
import { api, sha256, type Catalogo, type Documento, type PlanPlano } from "../api";
import { Icon } from "../icons";
import { TIPO_DOC, bytes, cls, nombreCorto } from "../util";
import { Ventana } from "../ui";

const TIPOS: [string, string][] = [
  ["GA", "disposición general"], ["DATASHEET", "hoja de datos"], ["ORIENTATION", "orientación"],
  ["STRUCTURE", "estructura"], ["REFERENCE_MODEL", "modelo de referencia"], ["OTHER", "otro"],
];
const PREFIJO: Record<string, string> = { GAD: "GA", HDM: "DATASHEET", VESOR: "ORIENTATION", ESTRUCTURA: "STRUCTURE" };
const TAG_RE = /^[A-Z0-9][A-Z0-9-]{0,38}[A-Z0-9]$/;

/** Lo que propone el nombre del fichero (la misma convención que fase01_ingesta/nombres.py: parse_name). */
function propuesta(nombre: string): { tag?: string; tipo?: string; rev?: number } {
  const m = nombre.match(/^(GAD|HDM|VESOR|ESTRUCTURA)_(.+?)(?:_rev(\d+))?\.pdf$/i);
  if (m) return { tag: m[2].toUpperCase(), tipo: PREFIJO[m[1].toUpperCase()], rev: m[3] ? +m[3] : undefined };
  const i = nombre.match(/^([A-Z0-9][A-Z0-9-]*[A-Z0-9])\.ifc$/i);
  if (i) return { tag: i[1].toUpperCase(), tipo: "REFERENCE_MODEL" };
  if (/\.ifc$/i.test(nombre)) return { tipo: "REFERENCE_MODEL" };
  const r = nombre.match(/[-_]rev(\d+)\.pdf$/i);
  return r ? { rev: +r[1] } : {};
}

export function SubirPlano({ cat, fichero, onClose, onHecho, onRevision }: {
  cat: Catalogo; fichero?: File; onClose: () => void; onHecho: (doc: Documento) => void;
  onRevision: (tag: string, family: string, file?: File) => void;
}) {
  const tags = useMemo(
    () => [...new Set([...cat.equipos.map((e) => e.tag), ...cat.documentos.map((d) => d.tag).filter((t): t is string => !!t)])].sort(),
    [cat],
  );
  const [tag, setTag] = useState("");
  const [escribir, setEscribir] = useState(false);
  const [tipo, setTipo] = useState("GA");
  const [tipoTocado, setTipoTocado] = useState(false);
  const [rev, setRev] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [hash, setHash] = useState<string | null>(null);
  const [plan, setPlan] = useState<PlanPlano | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [fase, setFase] = useState<"elegir" | "calculando" | "listo" | "subiendo">("elegir");
  const [prog, setProg] = useState(0);
  const [drag, setDrag] = useState(false);
  const [deducido, setDeducido] = useState<string[]>([]);
  // TAG y revisión que puso el nombre del fichero (no tú): al cambiar de fichero se vuelven a deducir
  const [tagAuto, setTagAuto] = useState(false);
  const [revAuto, setRevAuto] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  const esIfc = !!file && /\.ifc$/i.test(file.name);
  const tagOk = TAG_RE.test(tag);
  const revN = rev.trim() === "" ? null : Number(rev);
  const revOk = revN === null || (Number.isInteger(revN) && revN >= 0 && revN <= 99);

  // cada vez que cambian el fichero, el equipo, el tipo o la revisión se vuelve a preguntar qué pasaría (sin escribir)
  useEffect(() => {
    setPlan(null);
    if (!file || !tagOk || !revOk) { setFase("elegir"); return; }
    let vivo = true;
    const t = setTimeout(async () => {
      setFase("calculando");
      setErr(null);
      const h = hash ?? (await sha256(file));
      if (!vivo) return;
      setHash(h);
      try {
        const p = await api.planPlano({ tag, doc_type: tipo, rev: revN, file_name: file.name, sha256: h, size: file.size });
        if (vivo) setPlan(p);
      } catch (e) {
        if (vivo) setErr((e as Error).message);
      } finally {
        if (vivo) setFase("listo");
      }
    }, 250);
    return () => { vivo = false; clearTimeout(t); };
  }, [file, tag, tipo, rev]); // eslint-disable-line react-hooks/exhaustive-deps

  // el nombre propone; lo que ya has elegido tú no se pisa (lo que dedujo el fichero anterior, sí)
  const elegir = (f?: File | null) => {
    if (!f) return;
    if (!/\.(pdf|ifc)$/i.test(f.name)) { setErr("Solo se aceptan PDF (planos) o IFC (modelo de referencia)"); return; }
    setErr(null);
    setHash(null);
    setFile(f);
    const pr = propuesta(f.name);
    const d: string[] = [];
    if (!tag || tagAuto) {
      if (pr.tag) { setTag(pr.tag); setTagAuto(true); setEscribir(!tags.includes(pr.tag)); d.push(tags.includes(pr.tag) ? `el equipo ${pr.tag}` : `un equipo nuevo, ${pr.tag}`); }
      else if (tagAuto) { setTag(""); setTagAuto(false); setEscribir(false); }
    }
    if (pr.tipo && (!tipoTocado || pr.tipo === "REFERENCE_MODEL")) { setTipo(pr.tipo); d.push(TIPO_DOC[pr.tipo].largo.toLowerCase()); }
    else if (/\.pdf$/i.test(f.name) && tipo === "REFERENCE_MODEL") setTipo("GA");
    if (rev === "" || revAuto) {
      if (pr.rev != null) { setRev(String(pr.rev)); setRevAuto(true); d.push(`rev${pr.rev}`); }
      else if (revAuto) { setRev(""); setRevAuto(false); }
    }
    setDeducido(d);
  };
  // viene ya elegido si se cambió desde «Subir revisión» («¿Es un documento nuevo?»)
  useEffect(() => { if (fichero) elegir(fichero); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const pr = file ? propuesta(file.name) : {};
  const avisos: string[] = [];
  if (pr.tag && tagOk && pr.tag !== tag) avisos.push(`El nombre apunta al equipo ${pr.tag}, pero lo vas a registrar en ${tag}.`);
  if (pr.tipo && pr.tipo !== tipo) avisos.push(`El nombre dice ${TIPO_DOC[pr.tipo].corto} y lo vas a registrar como ${TIPO_DOC[tipo].corto}.`);

  const registrar = async () => {
    if (!file || !plan) return;
    setFase("subiendo");
    setProg(0);
    try {
      const r = await api.subirPlano(file, tag, tipo, revN, setProg);
      onHecho(r.documento);
    } catch (e) {
      setErr((e as Error).message);
      setFase("listo");
    }
  };

  return (
    <Ventana titulo="Subir plano" sub="Un documento nuevo en el sistema. Las revisiones de un plano que ya existe se suben desde la ficha de su equipo." onClose={onClose} ancho={680}>
      {!file ? (
        <div className={cls("drop", drag && "on")} onClick={() => input.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); elegir(e.dataTransfer.files[0]); }}>
          <span className="mas" style={{ pointerEvents: "none" }}><Icon n="subir" s={18} /></span>
          <div style={{ fontWeight: 500 }}>Suelta aquí el PDF del plano (o el IFC de referencia)</div>
          <div className="label" style={{ fontWeight: 400 }}>
            o haz clic para elegirlo · si se llama GAD_&lt;TAG&gt;_revN, HDM_&lt;TAG&gt;… el equipo, el tipo y la revisión se rellenan solos
          </div>
        </div>
      ) : (
        <div className="plano" style={{ background: "var(--bg-raised)" }}>
          <div className="row">
            <Icon n="archivo" />
            <span className="nombre grow">{file.name}</span>
            <span className="label">{bytes(file.size)}</span>
            {fase !== "subiendo" && (
              <button className="ibtn sm" aria-label="Quitar fichero" onClick={() => { setFile(null); setHash(null); setPlan(null); setErr(null); setDeducido([]); }}>
                <Icon n="x" s={15} />
              </button>
            )}
          </div>
          <div className="mono faint" style={{ fontSize: 11.5, marginTop: 6 }}>sha256 {hash ? hash.slice(0, 24) + "…" : "calculando…"}</div>
        </div>
      )}
      <input ref={input} type="file" accept=".pdf,.ifc" hidden onChange={(e) => elegir(e.target.files?.[0])} />
      {deducido.length > 0 && (
        <div className="aviso ok" style={{ marginTop: 10 }}><Icon n="check" s={16} /><span>Del nombre del fichero: {deducido.join(", ")}. Puedes cambiarlo abajo.</span></div>
      )}

      <div className="label" style={{ margin: "18px 0 8px" }}>Equipo</div>
      <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>
        {tags.map((t) => (
          <button key={t} className={cls("chip mono", !escribir && t === tag && "ink")} style={{ cursor: "pointer", height: 30, padding: "0 12px" }}
            aria-pressed={!escribir && t === tag} onClick={() => { setTag(t); setTagAuto(false); setEscribir(false); }}>{t}</button>
        ))}
        <button className={cls("chip", escribir && "ink")} style={{ cursor: "pointer", height: 30, padding: "0 12px" }} aria-pressed={escribir}
          onClick={() => { setEscribir(true); setTagAuto(false); if (tags.includes(tag)) setTag(""); }}>
          <Icon n="mas" s={13} /> Equipo nuevo
        </button>
      </div>
      {escribir && (
        <div className="row" style={{ marginTop: 10, gap: 10 }}>
          <input className="input mono" style={{ width: 220, paddingLeft: 14 }} placeholder="TAG, p. ej. 82V03" value={tag} autoFocus
            onChange={(e) => { setTag(e.target.value.toUpperCase().replace(/\s+/g, "")); setTagAuto(false); }} aria-label="TAG del equipo nuevo" />
          {tag && !tagOk && <span className="label" style={{ color: "var(--red)", fontWeight: 400 }}>letras, números y guiones</span>}
          {tagOk && tags.includes(tag) && <span className="label" style={{ fontWeight: 400 }}>ese equipo ya existe</span>}
        </div>
      )}

      <div className="label" style={{ margin: "18px 0 8px" }}>Tipo de documento</div>
      <div className="row" style={{ flexWrap: "wrap", gap: 6 }}>
        {TIPOS.map(([k, l]) => {
          const off = file ? (k === "REFERENCE_MODEL") !== esIfc : false;
          return (
            <button key={k} className={cls("chip", k === tipo && "ink")} style={{ cursor: off ? "not-allowed" : "pointer", height: 30, padding: "0 12px", opacity: off ? 0.4 : 1 }}
              aria-pressed={k === tipo} disabled={off} onClick={() => { setTipo(k); setTipoTocado(true); }}>
              <span className="mono" style={{ fontSize: 11, fontWeight: 600 }}>{TIPO_DOC[k].corto}</span> {l}
            </button>
          );
        })}
      </div>

      <div className="row" style={{ margin: "18px 0 0", gap: 12 }}>
        <span className="label">Revisión</span>
        <input className="input mono" style={{ width: 110, height: 34, paddingLeft: 14 }} inputMode="numeric" placeholder="sin número" value={rev}
          onChange={(e) => { setRev(e.target.value.replace(/\D/g, "").slice(0, 2)); setRevAuto(false); }} aria-label="Número de revisión" />
        <span className="label" style={{ fontWeight: 400 }}>la del propio documento (rev1, rev2…); déjala vacía si no tiene</span>
      </div>

      {fase === "calculando" && <div className="row muted" style={{ marginTop: 16 }}><span className="spin" /> Comprobando con el catálogo…</div>}
      {err && <div className="aviso err" style={{ marginTop: 16 }}><Icon n="alerta" s={16} /><span>{err}</span></div>}
      {file && !tagOk && <div className="aviso info" style={{ marginTop: 16 }}><Icon n="alerta" s={16} /><span>Elige el equipo al que pertenece el plano, o escribe el TAG de uno nuevo.</span></div>}

      {plan && (
        <>
          {plan.parecidos.map((x) => (
            <div key={x.doc_id} className="aviso warn" style={{ marginTop: 16, alignItems: "center" }}>
              <Icon n="alerta" s={16} />
              <span className="grow">
                {plan.tag} ya tiene {TIPO_DOC[plan.doc_type]?.largo.toLowerCase()} vigente: <span className="mono">{x.file_name}</span>
                {x.rev != null ? ` (rev${x.rev})` : ""}. Si este fichero es una revisión suya, súbelo como revisión para que quede enlazado a ese plano.
              </span>
              <button className="btn sm" onClick={() => onRevision(plan.tag, x.doc_family_id, file ?? undefined)}>Subir como revisión de {nombreCorto(x.file_name)}</button>
            </div>
          ))}
          <div className="resumen" style={{ marginTop: 16 }}>
            <div className="r"><span>Se registra como</span><span><span className="chip lime">plano nuevo</span> &nbsp;{TIPO_DOC[plan.doc_type]?.largo.toLowerCase()} · {plan.tag}{plan.rev != null ? ` · rev${plan.rev}` : ""}</span></div>
            <div className="r"><span>Equipo</span><span>{plan.equipo_nuevo ? <>Nuevo: entra en <span className="mono">equipment</span> con el plano; la clasificación le pondrá sus etiquetas</> : "Ya está en el catálogo"}</span></div>
            <div className="r"><span>Destino en Storage</span><span className="mono" style={{ fontSize: 11.5, wordBreak: "break-all" }}>documents/{plan.storage_path}</span></div>
            <div className="r"><span>Visibilidad</span><span>Privada, a tu nombre ({cat.source.user}): la ven tú, los ADMIN y con quien la compartas · <span className="mono">plan_acl</span></span></div>
            <div className="r"><span>Después</span><span>El pipeline lo recoge en su siguiente pasada: preprocesado → clasificación → extracción. Sus revisiones se suben desde la ficha del equipo.</span></div>
          </div>
          {avisos.map((a, i) => <div key={i} className="aviso warn" style={{ marginTop: 10 }}><Icon n="alerta" s={16} /><span>{a}</span></div>)}
          <div className="aviso ok" style={{ marginTop: 10 }}>
            <Icon n="db" s={16} />
            <span>El fichero sube a Storage y la Edge Function <span className="mono">documents-upload</span> lo registra en <span className="mono">documents</span> como plano propio (linaje DASHBOARD) tras comprobar su SHA-256.</span>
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
        <button className="btn ghost" onClick={onClose}>Cancelar</button>
        <button className="btn pri" disabled={!plan || fase !== "listo" || !!err} onClick={registrar}>
          <Icon n="subir" s={17} /> Registrar plano
        </button>
      </div>
    </Ventana>
  );
}
