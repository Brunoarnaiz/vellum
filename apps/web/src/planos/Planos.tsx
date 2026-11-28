// Gestor de planos. Sin nada elegido: resumen de lo que está en marcha y lo que falta por revisar, filtrable por familia de
// equipo. A la izquierda, una
// barra plegable con el buscador y los estados de cada plano. Al elegir un plano, la ficha de su equipo ocupa la pantalla.
import { Fragment, useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import type { Catalogo, Documento, Equipo, Modelo } from "../api";
import { Icon } from "../icons";
import { Silueta, agrupar } from "../familias";
import { useDescargaIfc } from "../visor/descarga";
import { ExtraccionEquipo } from "./Extraccion";
import {
  CALIDAD, CLASE, ESTADO, INGESTA, PASOS, TIPO_DOC, bytes, claseEquipo, cls, codigos, estadoPlano, etapa, fecha, hace, nombreCorto,
  pasoDe, planosDe, type Estado, type EstadoPlano, type Motivo, type Plano,
} from "../util";

interface Props {
  cat: Catalogo;
  modelos: Modelo[];
  selTag: string | null;
  selFam: string | null;
  onSel: (tag: string | null, family?: string | null) => void;
  onAbrirPlano: (revs: Documento[], idx: number, modo?: "una" | "comparar") => void;
  onSubir: (tag: string, family?: string) => void;
  onSubirPlano: () => void;
  onAbrirModelo: (m: Modelo) => void;
  onEvidencia: (docId: string, page: number, bbox?: number[], etiqueta?: string) => void;
}

interface Fila { p: Plano; e: Equipo; est: EstadoPlano }
type Filtro = "todos" | Exclude<Estado, "referencia">;
const FILTROS: [Filtro, string][] = [["todos", "Todos"], ["procesado", "Procesados"], ["revision", "Necesita revisión"], ["ejecucion", "En ejecución"]];
const MOTIVO: Record<Motivo["k"], string> = { fallo: "Fallo", clasif: "Clasificación", conf: "Confianza", alerta: "Datos no garantizados" };
const PESO: Record<Motivo["k"], number> = { fallo: 0, clasif: 1, conf: 2, alerta: 3 };

const leer = (k: string) => { try { return localStorage.getItem(k); } catch { return null; } };
const guardar = (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* sin almacenamiento: no pasa nada */ } };

export function Planos({ cat, modelos, selTag, selFam, onSel, onAbrirPlano, onSubir, onSubirPlano, onAbrirModelo, onEvidencia }: Props) {
  const [filtro, setFiltro] = useState<Filtro>("todos");
  const [plegada, setPlegada] = useState(() => leer("ga2m.lateral") === "plegada");
  useEffect(() => guardar("ga2m.lateral", plegada ? "plegada" : "abierta"), [plegada]);

  const porTag = useMemo(() => {
    const m = new Map<string, Documento[]>();
    for (const d of cat.documentos) if (d.tag) m.set(d.tag, [...(m.get(d.tag) || []), d]);
    return m;
  }, [cat]);

  const equipos = useMemo(() => {
    const tags = new Set(cat.equipos.map((e) => e.tag));
    const extra: Equipo[] = [...porTag.keys()].filter((t) => !tags.has(t)).map((t) => ({ equipment_id: t, tag: t, equipment_class: "UNKNOWN" }));
    return [...cat.equipos, ...extra].sort((a, b) => a.tag.localeCompare(b.tag));
  }, [cat, porTag]);

  const filas = useMemo<Fila[]>(
    () => equipos.flatMap((e) => planosDe(porTag.get(e.tag) || []).map((p) => ({ p, e, est: estadoPlano(cat, p, e) }))),
    [cat, equipos, porTag],
  );

  const sel = selTag ? equipos.find((e) => e.tag === selTag) : undefined;

  return (
    <div className="planos">
      <Lateral filas={filas} filtro={filtro} setFiltro={setFiltro} plegada={plegada} setPlegada={setPlegada}
        selTag={selTag} selFam={selFam} onSel={onSel} />
      <div className="planos-main">
        {sel ? (
          <Detalle key={sel.tag} cat={cat} e={sel} docs={porTag.get(sel.tag) || []} modelos={modelos.filter((m) => m.tag === sel.tag)}
            selFam={selFam} onCerrar={() => onSel(null)}
            onAbrirPlano={onAbrirPlano} onSubir={onSubir} onAbrirModelo={onAbrirModelo} onEvidencia={onEvidencia} />
        ) : (
          <Resumen cat={cat} equipos={equipos} filas={filas} onSel={onSel} onSubirPlano={onSubirPlano} onEvidencia={onEvidencia}
            onEstado={(f) => { setFiltro(f); setPlegada(false); }} />
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- barra lateral (izquierda)

function Lateral({ filas, filtro, setFiltro, plegada, setPlegada, selTag, selFam, onSel }: {
  filas: Fila[]; filtro: Filtro; setFiltro: (f: Filtro) => void; plegada: boolean; setPlegada: (p: boolean) => void;
  selTag: string | null; selFam: string | null; onSel: Props["onSel"];
}) {
  const [q, setQ] = useState("");
  const [foco, setFoco] = useState(false);
  const cuenta = (f: Filtro) => filas.filter((x) => f === "todos" || x.est.estado === f).length;

  if (plegada) {
    return (
      <aside className="lateral plegada" aria-label="Planos">
        <button className="ibtn tip der" data-tip="Abrir la barra" aria-label="Abrir la barra" onClick={() => setPlegada(false)}><Icon n="panel" s={17} /></button>
        <button className="ibtn tip der" data-tip="Buscar un plano" aria-label="Buscar un plano" onClick={() => { setFoco(true); setPlegada(false); }}><Icon n="buscar" s={17} /></button>
        <button className={cls("ibtn tip der", !selTag && "on")} data-tip="Resumen" aria-label="Resumen" onClick={() => onSel(null)}><Icon n="resumen" s={17} /></button>
        <span className="lat-sep" />
        {FILTROS.map(([k, l]) => (
          <button key={k} className="lat-mini tip der" data-tip={l} aria-pressed={filtro === k} onClick={() => { setFiltro(k); setPlegada(false); }}>
            <i className={`pt ${k}`} /><span>{cuenta(k)}</span>
          </button>
        ))}
      </aside>
    );
  }

  const tokens = q.toLowerCase().split(/\s+/).filter(Boolean);
  const visibles = filas.filter((x) => {
    if (filtro !== "todos" && x.est.estado !== filtro) return false;
    if (!tokens.length) return true;
    const t = TIPO_DOC[x.p.tipo];
    const h = [x.e.tag, CLASE[x.e.equipment_class || ""] || "", t?.largo || "", t?.corto || "", ...x.p.revisiones.map((d) => d.file_name)].join(" ").toLowerCase();
    return tokens.every((k) => h.includes(k));
  });
  const grupos = new Map<string, Fila[]>();
  for (const x of visibles) grupos.set(x.e.tag, [...(grupos.get(x.e.tag) || []), x]);

  return (
    <aside className="lateral" aria-label="Planos">
      <div className="lat-cab">
        <button className={cls("lat-home", !selTag && "on")} onClick={() => onSel(null)}><Icon n="resumen" s={15} /> Resumen</button>
        <div className="grow" />
        <button className="ibtn sm tip der" data-tip="Plegar la barra" aria-label="Plegar la barra" onClick={() => { setFoco(false); setPlegada(true); }}>
          <Icon n="panel" s={16} />
        </button>
      </div>
      <div className="search fino">
        <Icon n="buscar" s={14} />
        <input className="input" placeholder="TAG, tipo o fichero" value={q} autoFocus={foco} onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => e.key === "Escape" && setQ("")} />
        {q && <button className="limpiar" aria-label="Borrar la búsqueda" onClick={() => setQ("")}><Icon n="x" s={12} /></button>}
      </div>
      <nav className="lat-est" aria-label="Estado del plano">
        {FILTROS.map(([k, l]) => (
          <button key={k} aria-pressed={filtro === k} onClick={() => setFiltro(k)}>
            <i className={`pt ${k}`} /><span className="grow">{l}</span><span className="n">{cuenta(k)}</span>
          </button>
        ))}
      </nav>
      <div className="lat-lista">
        {grupos.size === 0 && <div className="vacio" style={{ padding: "28px 12px", fontSize: 13 }}>Ningún plano coincide</div>}
        {[...grupos].map(([tag, xs]) => (
          <div key={tag} className="lat-grupo">
            <button className={cls("lat-eq", selTag === tag && !selFam && "on")} onClick={() => onSel(tag, null)}>
              <span className="t">{tag}</span>
              <span className="c">{CLASE[xs[0].e.equipment_class || "UNKNOWN"] || ""}</span>
            </button>
            {xs.map(({ p, est }) => (
              <button key={p.family} className={cls("lat-pl", selFam === p.family && "on")} onClick={() => onSel(tag, p.family)}
                title={`${p.vigente.file_name} · ${ESTADO[est.estado]}${est.siguiente ? ` · ${est.siguiente}` : ""}`}>
                <span className={cls("tipo", p.tipo === "REFERENCE_MODEL" && "ifc")}>{TIPO_DOC[p.tipo]?.corto || "DOC"}</span>
                <span className="nm">{nombreCorto(p.vigente.file_name)}</span>
                {p.vigente.rev != null && <span className="rv">rev{p.vigente.rev}</span>}
                <i className={`pt ${est.estado}`} />
              </button>
            ))}
          </div>
        ))}
      </div>
    </aside>
  );
}

// ---------------------------------------------------------------- resumen del sistema

/** «Datos no garantizados: p11 texto reparado… Sigue el proceso; contrastar…» → «p11 texto reparado…». */
const alertaCorta = (t: string) => t.replace(/^Datos no garantizados:\s*/i, "").replace(/\.?\s*Sigue el proceso.*$/i, "");

type Orden = "equipo" | "urgencia";

function Resumen({ cat, equipos, filas, onSel, onSubirPlano, onEstado, onEvidencia }: {
  cat: Catalogo; equipos: Equipo[]; filas: Fila[]; onSel: Props["onSel"]; onSubirPlano: () => void; onEstado: (f: Filtro) => void; onEvidencia: Props["onEvidencia"];
}) {
  const [orden, setOrden] = useState<Orden>(() => (leer("ga2m.orden") === "urgencia" ? "urgencia" : "equipo"));
  useEffect(() => guardar("ga2m.orden", orden), [orden]);
  const [fam, setFam] = useState<string | null>(() => leer("ga2m.familia"));
  useEffect(() => guardar("ga2m.familia", fam ?? ""), [fam]);
  const familias = agrupar(equipos);
  const famSel = familias.find((f) => f.k === fam) ?? null;   // si la guardada ya no existe: todas
  const todos = filas.filter((x) => x.est.estado !== "referencia");
  const pdfs = famSel ? todos.filter((x) => famSel.es.includes(x.e)) : todos;
  const cuenta = (k: Estado) => pdfs.filter((x) => x.est.estado === k).length;
  const reparto: [Filtro, number, string][] = [
    ["procesado", cuenta("procesado"), cuenta("procesado") === 1 ? "procesado" : "procesados"],
    ["ejecucion", cuenta("ejecucion"), "en ejecución"],
    ["revision", cuenta("revision"), cuenta("revision") === 1 ? "necesita revisión" : "necesitan revisión"],
  ];
  // una sola lista: lo que está en marcha y lo que falta por revisar. Por equipo (el orden de la barra) o por urgencia:
  // fallo → clasificación → confianza → en ejecución → datos no garantizados
  const urgencia = (x: Fila) => (x.est.estado === "revision" ? Math.min(...x.est.motivos.map((m) => PESO[m.k])) : 2.5);
  const lista = pdfs.filter((x) => x.est.estado === "revision" || x.est.estado === "ejecucion");
  if (orden === "urgencia") lista.sort((a, b) => urgencia(a) - urgencia(b));

  return (
    <div className="resumen-sis">
      <div className="planos-cab">
        <div className="grow">
          <h1 className="h1">Planos</h1>
          <p className="kicker">Lo que está en marcha en el sistema y lo que falta por revisar. Las revisiones se suben desde la ficha de cada equipo.</p>
        </div>
        <button className="btn pri lg" onClick={onSubirPlano}><Icon n="subir" /> Subir plano</button>
      </div>

      <div className="fam-filtros" role="group" aria-label="Filtrar por familia">
        <button className="fam-f" aria-pressed={!famSel} onClick={() => setFam(null)}>
          <span className="fam-todas"><Icon n="resumen" s={18} /></span>
          <span className="fam-tx"><b>Todas</b><span>{equipos.length} equipos · {todos.length} planos</span></span>
        </button>
        {familias.map((f) => {
          const n = todos.filter((x) => f.es.includes(x.e)).length;
          return (
            <button key={f.k} className="fam-f" aria-pressed={famSel?.k === f.k} onClick={() => setFam(famSel?.k === f.k ? null : f.k)}>
              <Silueta k={f.k} s={30} />
              <span className="fam-tx"><b>{f.nombre}</b><span>{f.es.length} {f.es.length === 1 ? "equipo" : "equipos"} · {n} {n === 1 ? "plano" : "planos"}</span></span>
            </button>
          );
        })}
      </div>

      <div className="reparto">
        <div className="barra-est" role="img" aria-label={reparto.map(([, n, l]) => `${n} ${l}`).join(", ")}>
          {reparto.filter(([, n]) => n > 0).map(([k, n, l]) => (
            <button key={k} className={k} style={{ flexGrow: n }} onClick={() => onEstado(k)} title={`${n} ${l}`} aria-label={`Ver ${n} ${l}`} />
          ))}
        </div>
        <div className="leyenda-est">
          {reparto.map(([k, n, l]) => (
            <button key={k} onClick={() => onEstado(k)}><i className={`pt ${k}`} /><b>{n}</b> {l}</button>
          ))}
          <span className="grow" />
          <span className="label" style={{ fontWeight: 400 }}>{pdfs.length} planos · leído {hace(cat.source.read_at) || "ahora"}</span>
        </div>
      </div>

      <section className="card res-lista">
        <div className="res-cab">
          <h2 className="h3">En marcha y sin revisar</h2>
          <span className="contador">{lista.length}</span>
          <span className="grow" />
          <div className="seg sm" role="group" aria-label="Orden">
            <button aria-pressed={orden === "equipo"} onClick={() => setOrden("equipo")}>Por equipo</button>
            <button aria-pressed={orden === "urgencia"} onClick={() => setOrden("urgencia")}>Por urgencia</button>
          </div>
        </div>
        {lista.length === 0 && <div className="vacio">Todo procesado y revisado</div>}
        {lista.map((x) => (
          <DocFila key={x.p.family} x={x} onAbrir={() => onSel(x.e.tag, x.p.family)} onEvidencia={onEvidencia} />
        ))}
      </section>
    </div>
  );
}

function DocFila({ x, onAbrir, onEvidencia }: { x: Fila; onAbrir: () => void; onEvidencia: Props["onEvidencia"] }) {
  const { p, e, est } = x;
  const v = p.vigente;
  const t = TIPO_DOC[p.tipo] || TIPO_DOC.OTHER;
  const hechos = est.paso?.hechos ?? 0;
  const error = !!est.paso?.error;
  const meta = [
    v.rev != null ? `rev${v.rev}` : "sin número de revisión",
    t.largo,
    v.page_count ? `${v.page_count} pág.` : null,
    v.text_quality ? CALIDAD[v.text_quality] || v.text_quality : null,
    `registrado ${hace(v.uploaded_at)}`,
  ].filter(Boolean);
  const tecla = (ev: KeyboardEvent) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); onAbrir(); } };
  return (
    <div className="doc-fila" role="button" tabIndex={0} onClick={onAbrir} onKeyDown={tecla}>
      <div className="df-info">
        <div className="row" style={{ gap: 10 }}>
          <span className="tipo">{t.corto}</span>
          <span className="nombre">{v.file_name}</span>
          <ChipEstado est={est} />
        </div>
        <div className="df-eq"><b>{e.tag}</b><span>{claseEquipo(e)}</span></div>
        <div className="df-meta">{meta.join(" · ")}</div>
      </div>
      <div className="stepper df-pasos" aria-label={`${Math.min(hechos, PASOS.length)} de ${PASOS.length} pasos del pipeline`}>
        {PASOS.map((s, i) => (
          <div key={s} className={cls("st", i < hechos && "ok", i === hechos && !error && "now", i === hechos && error && "mal")}>
            <span className="b" />
            <span>{s}</span>
          </div>
        ))}
      </div>
      {est.motivos.length > 0 && (
        <div className="motivos">
          {est.motivos.map((m, i) => (
            <div key={i} className={cls("motivo", m.k)}>
              <span className="mk">{MOTIVO[m.k]}</span>
              <span className="mt" title={m.t}>{m.k === "alerta" ? alertaCorta(m.t) : m.t}</span>
              {m.paginas && m.paginas.length > 0 && (
                <span className="pgs">
                  {m.paginas.map((pg) => (
                    <button key={pg} className="pg" title={`Abrir la página ${pg}`}
                      onClick={(ev) => { ev.stopPropagation(); onEvidencia(v.doc_id, pg, undefined, "página con datos no garantizados"); }}>
                      p{pg}
                    </button>
                  ))}
                </span>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- ficha del equipo (pantalla completa)

function Detalle({ cat, e, docs, modelos, selFam, onCerrar, onAbrirPlano, onSubir, onAbrirModelo, onEvidencia }: {
  cat: Catalogo; e: Equipo; docs: Documento[]; modelos: Modelo[]; selFam: string | null; onCerrar: () => void;
  onAbrirPlano: Props["onAbrirPlano"]; onSubir: Props["onSubir"]; onAbrirModelo: Props["onAbrirModelo"]; onEvidencia: Props["onEvidencia"];
}) {
  const pls = planosDe(docs);
  const ga = pls.find((p) => p.tipo === "GA");
  const revsValidadas = cat.pipeline.filter((p) => p.tag === e.tag && p.validated && p.rev != null).map((p) => p.rev as number).sort((a, b) => a - b);
  const ref = modelos.find((m) => m.kind === "REFERENCIA");
  // IFC que ha generado el motor, de la última revisión a la primera: cada uno se abre en el visor desde aquí y el de
  // la última revisión también se descarga
  const gens = modelos.filter((m) => m.kind === "GENERADO").sort((a, b) => Number(b.rev) - Number(a.rev));
  const gen = gens[0];
  const { descargar, descargando } = useDescargaIfc();
  const chips = codigos([e.design_code, e.flange_standard, e.unit_system]);
  return (
    <div className="card detalle">
      <div className="cabd">
        <button className="btn ghost sm volver" onClick={onCerrar}><Icon n="atras" s={15} /> Resumen</button>
        <div className="row" style={{ alignItems: "flex-start", marginTop: 6 }}>
          <div className="grow">
            <div className="eyebrow">Equipo</div>
            <div className="tagbig" style={{ marginTop: 6 }}>{e.tag}</div>
            <div className="muted" style={{ marginTop: 8 }}>{claseEquipo(e)}</div>
          </div>
          <div className="col" style={{ alignItems: "flex-end" }}>
            {e.classification_status === "AUTO_OK" && <span className="chip ok"><i />Clasificado automáticamente</span>}
            {e.classification_status === "CONFIRMED" && <span className="chip ok"><i />Clasificación confirmada</span>}
            {e.classification_status === "NEEDS_REVIEW" && <span className="chip err"><i />Revisar clasificación</span>}
            {e.labels_confidence != null && <span className="chip mono ghost">confianza {Math.round(e.labels_confidence * 100)} %</span>}
          </div>
        </div>
        {chips.length > 0 && (
          <div className="row" style={{ marginTop: 14, flexWrap: "wrap", gap: 6 }}>
            {chips.map((c) => <span key={c} className="chip mono">{c}</span>)}
          </div>
        )}
        {e.review_reason && <div className="aviso err" style={{ marginTop: 14 }}><Icon n="alerta" s={16} /><span>{e.review_reason}</span></div>}
        {/* subir, comparar, abrir en 3D y bajar el IFC de referencia van en la tarjeta de cada plano; aquí solo los IFC
            generados por el motor, que no tienen tarjeta propia: verlos en el visor (cada revisión) y bajar el último */}
        {gen && (
          <div className="acciones" style={{ marginTop: 18 }}>
            {gens.map((m) => (
              <button key={m.id} className={cls("btn", m === gen && "pri")} onClick={() => onAbrirModelo(m)}
                title={`Abrir ${m.file_name} en el visor 3D`}>
                <Icon n="cubo" s={17} /> Ver IFC rev{m.rev} en 3D{m.status === "DRAFT" ? " · borrador" : ""}
              </button>
            ))}
            <button className="btn" disabled={descargando(gen.id)} onClick={() => descargar(gen)} title={gen.file_name}>
              <Icon n="descargar" s={17} /> Descargar IFC rev{gen.rev}
            </button>
          </div>
        )}
      </div>

      <div className="sec">
        <div className="row" style={{ marginBottom: 12 }}>
          <div className="h3 grow" style={{ fontSize: 17 }}>Planos y revisiones</div>
          <span className="label">{pls.length} {pls.length === 1 ? "documento" : "planos"}</span>
        </div>
        <div className="planos-cards">
          {pls.map((p) => (
            <PlanoCard key={p.family} p={p} est={estadoPlano(cat, p, e)} sel={p.family === selFam} modelo={p.tipo === "REFERENCE_MODEL" ? ref : undefined}
              onAbrir={(i, modo) => onAbrirPlano(p.revisiones, i, modo)} onSubir={() => onSubir(e.tag, p.family)} onAbrirModelo={onAbrirModelo}
              onDescargar={descargar} />
          ))}
        </div>
      </div>

      {ga && (
        <div className="sec">
          <div className="h3" style={{ fontSize: 17, marginBottom: 12 }}>Pipeline del GA</div>
          <div className="col" style={{ gap: 14 }}>
            {[...ga.revisiones].reverse().map((r) => {
              const et = etapa(cat, r.tag, r.rev);
              const { hechos, error } = pasoDe(r, et);
              return (
                <div key={r.doc_id} className="row" style={{ gap: 14, alignItems: "flex-start" }}>
                  <span className={cls("chip mono", r.is_latest && "lime")} style={{ minWidth: 58, justifyContent: "center" }}>rev{r.rev ?? "—"}</span>
                  <div className="stepper grow">
                    {PASOS.map((s, i) => (
                      <div key={s} className={cls("st", i < hechos && "ok", i === hechos && !error && "now")}>
                        <span className="b" style={i === hechos && error ? { background: "var(--red)" } : undefined} />
                        <span>{s}</span>
                      </div>
                    ))}
                  </div>
                  {et?.overall_confidence != null && <span className="chip mono ghost">{Math.round(et.overall_confidence * 100)} %</span>}
                </div>
              );
            })}
          </div>
        </div>
      )}

      {revsValidadas.length > 0 && (
        <ExtraccionEquipo tag={e.tag} revs={revsValidadas} revInicial={revsValidadas[revsValidadas.length - 1]} onEvidencia={onEvidencia} />
      )}
    </div>
  );
}

function ChipEstado({ est }: { est: EstadoPlano }) {
  if (est.estado === "referencia") return null;
  if (est.estado === "revision") return <span className="chip warn"><i />necesita revisión</span>;
  if (est.estado === "ejecucion") return <span className="chip"><i className="pt ejecucion" />{est.siguiente}</span>;
  return <span className="chip ghost"><i className="pt procesado" />procesado</span>;
}

function PlanoCard({ p, est, sel, modelo, onAbrir, onSubir, onAbrirModelo, onDescargar }: {
  p: Plano; est: EstadoPlano; sel: boolean; modelo?: Modelo;
  onAbrir: (idx: number, modo?: "una" | "comparar") => void; onSubir: () => void; onAbrirModelo: (m: Modelo) => void; onDescargar: (m: Modelo) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { if (sel) ref.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, [sel]);
  const t = TIPO_DOC[p.tipo] || TIPO_DOC.OTHER;
  const v = p.vigente;
  const esIfc = p.tipo === "REFERENCE_MODEL";
  const n = p.revisiones.length;
  const sig = Math.max(0, ...p.revisiones.map((r) => r.rev ?? 0)) + 1;
  const det = [
    t.largo,
    v.page_count ? `${v.page_count} pág.` : null,
    bytes(v.size_bytes),
    v.ingest_status && !esIfc ? INGESTA[v.ingest_status] || v.ingest_status : null,
    v.text_quality ? CALIDAD[v.text_quality] || v.text_quality : null,
  ].filter(Boolean);
  return (
    <div ref={ref} className={cls("plano", sel && "sel")}>
      <div className="row">
        <span className={cls("tipo", esIfc && "ifc")}>{t.corto}</span>
        <span className="nombre grow" title={v.file_name}>{v.file_name}</span>
        <ChipEstado est={est} />
        {esIfc ? (
          modelo && (
            <>
              <button className="btn sm" onClick={() => onDescargar(modelo)}><Icon n="descargar" s={15} /> Descargar</button>
              <button className="btn sm pri" onClick={() => onAbrirModelo(modelo)}><Icon n="cubo" s={15} /> Abrir en 3D</button>
            </>
          )
        ) : (
          <button className="btn sm" onClick={() => onAbrir(n - 1)}><Icon n="ojo" s={15} /> Ver</button>
        )}
      </div>
      <div className="label" style={{ marginTop: 6, fontWeight: 400 }}>{det.join(" · ")}</div>

      {!esIfc && (
        <div className="timeline" role="list" aria-label="Revisiones">
          {p.revisiones.map((r, i) => (
            <Fragment key={r.doc_id}>
              {i > 0 && <span className="tr" />}
              <button role="listitem" className={cls("rv", r.is_latest && "vig")} onClick={() => onAbrir(i)}
                title={`${r.file_name} · ${r.uploaded_by || ""}`}>
                <span className="d" />
                <span className="l">rev{r.rev ?? "—"}</span>
                <span className="s">{r.is_latest ? "vigente" : r.source_area === "UPLOAD" ? "subida" : fecha(r.uploaded_at).split(" ")[0] + " " + (fecha(r.uploaded_at).split(" ")[1] || "")}</span>
              </button>
            </Fragment>
          ))}
        </div>
      )}

      {v.data_alert && (
        <div className="aviso warn" style={{ marginTop: 10 }}>
          <Icon n="alerta" s={16} />
          <span>{v.data_alert_detail || "Datos no garantizados: alguna página no entró por texto vectorial"}</span>
        </div>
      )}
      {est.motivos.filter((m) => m.k === "fallo" || m.k === "conf").map((m, i) => (
        <div key={i} className={cls("aviso", m.k === "fallo" ? "err" : "warn")} style={{ marginTop: 10 }}>
          <Icon n="alerta" s={16} /><span>{m.t}</span>
        </div>
      ))}

      {!esIfc && (
        <div className="acciones">
          {n > 1 && <button className="btn sm" onClick={() => onAbrir(n - 1, "comparar")}><Icon n="comparar" s={15} /> Comparar rev{p.revisiones[n - 2].rev} ↔ rev{v.rev}</button>}
          <button className="btn sm" onClick={onSubir} title="Subir la siguiente revisión de este plano"><Icon n="subir" s={15} /> Subir rev{sig}</button>
        </div>
      )}
    </div>
  );
}
