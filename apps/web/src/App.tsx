import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { Session } from "@supabase/supabase-js";
import { api, type Catalogo, type Documento, type Modelo } from "./api";
import { Acceso, PonerClave, SinConfigurar } from "./auth/Acceso";
import { Icon } from "./icons";
import { Planos } from "./planos/Planos";
import { SubirPlano } from "./planos/SubirPlano";
import { SubirRevision } from "./planos/SubirRevision";
import { PdfViewer, type PdfEstado } from "./pdf/PdfViewer";
import { Visor, type PestanaVisor } from "./visor/Visor";
import { Chat, type ChatContexto } from "./chat/Chat";
import { Paleta, useToast, type Orden } from "./ui";
import { configurado, llegaParaPonerClave, supabase } from "./supabase";
import { TIPO_DOC, claseEquipo, hace, iniciales, planosDe } from "./util";

type Vista = "planos" | "visor";

/** Sin sesión de Supabase Auth no se ve nada (RLS no deja leer a anon): primero, la pantalla de entrada. */
export default function App() {
  const [sesion, setSesion] = useState<Session | null | undefined>(undefined);
  const [ponerClave, setPonerClave] = useState(llegaParaPonerClave);
  useEffect(() => {
    if (!configurado) return;
    supabase.auth.getSession().then(({ data }) => setSesion(data.session));
    const { data } = supabase.auth.onAuthStateChange((evento, s) => {
      setSesion(s);
      if (evento === "PASSWORD_RECOVERY") setPonerClave(true);
    });
    return () => data.subscription.unsubscribe();
  }, []);
  if (!configurado) return <SinConfigurar />;
  if (sesion === undefined) return <div className="acceso"><span className="spin" /></div>;
  if (!sesion) return <Acceso />;
  if (ponerClave) return <PonerClave email={sesion.user.email ?? ""} onHecho={() => setPonerClave(false)} />;
  return <Dashboard key={sesion.user.id} />;
}

function Dashboard() {
  const toast = useToast();
  const [cat, setCat] = useState<Catalogo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [cargando, setCargando] = useState(false);
  const [modelos, setModelos] = useState<Modelo[]>([]);
  const [vista, setVista] = useState<Vista>(() => (location.hash === "#visor" ? "visor" : "planos"));
  const [selTag, setSelTag] = useState<string | null>(null);
  const [selFam, setSelFam] = useState<string | null>(null);
  const [pdf, setPdf] = useState<PdfEstado | null>(null);
  const [subir, setSubir] = useState<{ tag: string; family?: string; file?: File } | null>(null);
  const [subirPlano, setSubirPlano] = useState<false | { file?: File }>(false);   // file: viene de «Subir revisión»
  const [tabs, setTabs] = useState<PestanaVisor[]>([]);
  const [activa, setActiva] = useState<string | null>(null);
  const [paleta, setPaleta] = useState(false);
  const [chatAbierto, setChatAbierto] = useState(false);
  const [menuUsuario, setMenuUsuario] = useState(false);
  const linterna = useRef<HTMLDivElement>(null);

  const cargar = useCallback(async (refresh = false) => {
    setCargando(true);
    try {
      const c = await api.catalogo();
      setCat(c);
      setError(null);
      api.modelos().then(setModelos).catch(() => {});
      if (refresh) toast({ text: c.source.error ? `Catálogo releído, con avisos: ${c.source.error}` : "Catálogo releído de Supabase", kind: c.source.error ? "warn" : "ok" });
    } catch (e) {
      setError(String((e as Error).message || e));
    } finally {
      setCargando(false);
    }
  }, [toast]);

  useEffect(() => { cargar(); }, [cargar]);
  useEffect(() => {
    const t = setInterval(() => api.catalogo().then((c) => { setCat(c); return api.modelos().then(setModelos); }).catch(() => {}), 45000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => { history.replaceState(null, "", vista === "visor" ? "#visor" : "#planos"); }, [vista]);

  // linterna de cursor (rejilla en tinta alrededor del ratón)
  useEffect(() => {
    let raf = 0;
    const mv = (e: PointerEvent) => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        linterna.current?.style.setProperty("--mx", `${e.clientX}px`);
        linterna.current?.style.setProperty("--my", `${e.clientY}px`);
      });
    };
    window.addEventListener("pointermove", mv);
    return () => window.removeEventListener("pointermove", mv);
  }, []);

  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPaleta((p) => !p); }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "j") { e.preventDefault(); setChatAbierto((c) => !c); }
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, []);

  const abrirModelo = useCallback((m: Modelo, file?: File) => {
    setTabs((ts) => (ts.some((t) => t.id === m.id) ? ts : [...ts, { id: m.id, modelo: m, file }]));
    setActiva(m.id);
    setVista("visor");
  }, []);

  const cerrarPestana = useCallback((id: string) => {
    setTabs((ts) => {
      const i = ts.findIndex((t) => t.id === id);
      const rest = ts.filter((t) => t.id !== id);
      setActiva((a) => (a === id ? rest[Math.min(i, rest.length - 1)]?.id ?? null : a));
      return rest;
    });
  }, []);

  const abrirPlano = useCallback((revisiones: Documento[], idx: number, modo: PdfEstado["modo"] = "una") => {
    const n = revisiones.length;
    const cmp: [number, number] | undefined = n > 1 ? (idx > 0 ? [idx - 1, idx] : [0, 1]) : undefined;
    setPdf({ revisiones, idx, modo, cmp });
  }, []);

  /** Desde la trazabilidad del visor: abre el plano de donde salió un dato, en su página y con la caja resaltada. */
  const abrirEvidencia = useCallback((docName: string, page: number, bbox?: number[], etiqueta?: string) => {
    if (!cat) return;
    const d = cat.documentos.find((x) => x.file_name.toLowerCase() === docName.toLowerCase());
    if (!d) {
      toast({ text: <>«{docName}» no está en el catálogo{docName.startsWith("SYNTH") ? " (es una muestra sintética)" : ""}</>, kind: "warn" });
      return;
    }
    const plano = planosDe(cat.documentos).find((p) => p.family === d.doc_family_id);
    const revs = plano?.revisiones ?? [d];
    setPdf({ revisiones: revs, idx: Math.max(0, revs.findIndex((r) => r.doc_id === d.doc_id)), modo: "una", evidencia: { page, bbox, etiqueta } });
  }, [cat, toast]);

  /** Desde «lo que ha leído el pipeline»: el documento ya viene por doc_id. */
  const abrirEvidenciaDoc = useCallback((docId: string, page: number, bbox?: number[], etiqueta?: string) => {
    if (!cat) return;
    const d = cat.documentos.find((x) => x.doc_id === docId);
    if (!d) { toast({ text: "Ese documento no está en el catálogo visible", kind: "warn" }); return; }
    const plano = planosDe(cat.documentos).find((p) => p.family === d.doc_family_id);
    const revs = plano?.revisiones ?? [d];
    setPdf({ revisiones: revs, idx: Math.max(0, revs.findIndex((r) => r.doc_id === d.doc_id)), modo: "una", evidencia: { page, bbox, etiqueta } });
  }, [cat, toast]);

  const ordenes = useMemo<Orden[]>(() => {
    if (!cat) return [];
    const os: Orden[] = [];
    for (const e of cat.equipos)
      os.push({ id: `eq-${e.tag}`, grupo: "Equipos", titulo: e.tag, sub: claseEquipo(e), icono: "planos", run: () => { setSelTag(e.tag); setSelFam(null); setVista("planos"); } });
    const planos = planosDe(cat.documentos);
    for (const p of planos) {
      if (p.tipo === "REFERENCE_MODEL") continue;
      os.push({ id: `pl-${p.family}`, grupo: "Planos", titulo: p.vigente.file_name, sub: `${TIPO_DOC[p.tipo]?.largo ?? p.tipo} · ${p.revisiones.length} rev.`, icono: "archivo", run: () => abrirPlano(p.revisiones, p.revisiones.length - 1) });
    }
    for (const m of modelos)
      os.push({ id: `md-${m.id}`, grupo: "Modelos 3D", titulo: m.label, sub: m.file_name, icono: "cubo", run: () => abrirModelo(m) });
    for (const p of planos.filter((x) => x.tipo === "GA"))
      os.push({ id: `up-${p.family}`, grupo: "Acciones", titulo: `Subir revisión de ${p.vigente.file_name.replace(/_rev\d+\.pdf$/i, "")}`, sub: `será la rev${Math.max(0, ...p.revisiones.map((r) => r.rev ?? 0)) + 1}`, icono: "subir", run: () => setSubir({ tag: p.tag || "", family: p.family }) });
    os.push({ id: "a-chat", grupo: "Acciones", titulo: "Abrir Datum", sub: "preguntar a los planos, planificar cambios en 3D o pedir un informe en HTML · Ctrl J", icono: "chat", run: () => setChatAbierto(true) });
    os.push({ id: "a-plano", grupo: "Acciones", titulo: "Subir un plano nuevo", sub: "documento que aún no está en el sistema", icono: "subir", run: () => setSubirPlano({}) });
    os.push({ id: "a-reload", grupo: "Acciones", titulo: "Releer el catálogo", icono: "refrescar", run: () => cargar(true) });
    os.push({ id: "a-visor", grupo: "Acciones", titulo: "Ir al visor 3D", icono: "cubo", run: () => setVista("visor") });
    os.push({ id: "a-salir", grupo: "Acciones", titulo: "Cerrar sesión", sub: cat.source.user, icono: "x", run: () => { supabase.auth.signOut(); } });
    return os;
  }, [cat, modelos, abrirPlano, abrirModelo, cargar]);

  const chatContexto = useMemo<ChatContexto | null>(() => {
    if (pdf) {
      const d = pdf.revisiones[pdf.idx];
      if (d?.tag || selTag) {
        return {
          tag: d?.tag ?? selTag ?? undefined,
          rev: d?.rev ?? undefined,
          doc_id: d?.doc_id,
          pagina: pdf.evidencia?.page ?? undefined,
        };
      }
    }
    if (selTag) {
      const docs = cat?.documentos ?? [];
      const planos = planosDe(docs);
      const plano = (selFam ? planos.find((p) => p.family === selFam) : undefined)
        ?? planos.find((p) => p.tag === selTag && p.tipo === "GA")
        ?? planos.find((p) => p.tag === selTag);
      return {
        tag: selTag,
        rev: plano?.vigente.rev ?? undefined,
        doc_id: plano?.vigente.doc_id,
      };
    }
    return null;
  }, [pdf, selTag, selFam, cat]);

  const src = cat?.source;
  return (
    <div className="app">
      <div className="linterna" ref={linterna} />
      <header className="top">
        <span className="mark">vellum<i /></span>
        <nav className="migas">
          <span>Planos GA → IFC</span>
          <Icon n="der" s={14} />
          {vista === "planos" && selTag ? (
            <><button className="miga" onClick={() => { setSelTag(null); setSelFam(null); }}>Planos</button><Icon n="der" s={14} /><b>{selTag}</b></>
          ) : <b>{vista === "planos" ? "Planos" : "Visor 3D"}</b>}
        </nav>
        <div className="grow" />
        {src && (
          <span className="sig tip below" data-tip={src.error || `Leído ${hace(src.read_at)} · ${src.user}`}>
            <span className={`p ${src.error ? "off" : ""}`} />
            <b>Supabase</b> · <span className="mono">{src.proyecto}</span>
            {src.rol === "ADMIN" && <span className="chip mono" style={{ marginLeft: 2 }}>admin</span>}
          </span>
        )}
        <button className={`ibtn tip below`} data-tip="Releer de Supabase" onClick={() => cargar(true)} aria-label="Releer catálogo">
          <span style={{ display: "inline-grid", animation: cargando ? "gira .9s linear infinite" : undefined }}><Icon n="refrescar" s={17} /></span>
        </button>
        {src && (
          <span className="usuario">
            <button className="avatar" title={src.user} aria-label="Tu cuenta" aria-expanded={menuUsuario} onClick={() => setMenuUsuario((m) => !m)}>{iniciales(src.user)}</button>
            {menuUsuario && (
              <div className="usuario-menu" role="menu">
                <span className="quien"><b>{src.user}</b></span>
                <span className="label" style={{ fontWeight: 400 }}>
                  {src.rol === "ADMIN" ? "ADMIN: ves y escribes todos los planos" : "Ves los planos de ejemplo, los tuyos y los que te compartan"}
                </span>
                <button className="btn sm" role="menuitem" onClick={() => supabase.auth.signOut()}><Icon n="x" s={15} /> Cerrar sesión</button>
              </div>
            )}
          </span>
        )}
      </header>

      <main className="main">
        {vista === "planos" && (
          cat ? (
            <Planos cat={cat} modelos={modelos} selTag={selTag} selFam={selFam} onSel={(t, f) => { setSelTag(t); setSelFam(f ?? null); }}
              onAbrirPlano={abrirPlano} onSubir={(tag, family) => setSubir({ tag, family })} onSubirPlano={() => setSubirPlano({})} onAbrirModelo={abrirModelo} onEvidencia={abrirEvidenciaDoc} />
          ) : (
            <div className="vacio" style={{ paddingTop: 120 }}>
              {error ? <><div className="h3">No se pudo leer el catálogo</div><p className="muted">{error}</p><button className="btn" onClick={() => cargar(true)}>Reintentar</button></>
                : <div className="row" style={{ justifyContent: "center" }}><span className="spin" /> Leyendo planos…</div>}
            </div>
          )
        )}
        <div style={{ display: vista === "visor" ? "block" : "none", height: "100%" }}>
          <Visor visible={vista === "visor"} cat={cat} tabs={tabs} activa={activa} modelos={modelos}
            onActivar={setActiva} onCerrar={cerrarPestana} onAbrir={abrirModelo} onEvidencia={abrirEvidencia} />
        </div>
      </main>

      <nav className="dock" aria-label="Navegación">
        <button className="dk tip" data-tip="Gestor de planos" aria-current={vista === "planos" ? "page" : undefined} onClick={() => setVista("planos")}>
          <Icon n="planos" />{vista === "planos" && "Planos"}
        </button>
        <button className="dk tip" data-tip="Visor 3D (IFC)" aria-current={vista === "visor" ? "page" : undefined} onClick={() => setVista("visor")}>
          <Icon n="cubo" />{vista === "visor" && "Visor 3D"}
          {tabs.length > 0 && <span className="contador">{tabs.length}</span>}
        </button>
        <span className="sep" />
        {/* el dock solo navega y abre lo global (buscar, chat); subir o abrir ficheros va en cada pantalla */}
        <button className="dk tip" data-tip="Buscar (Ctrl K)" onClick={() => setPaleta(true)}><Icon n="buscar" /></button>
        <button className="dk tip" data-tip="Datum (Ctrl J)" aria-current={chatAbierto ? "true" : undefined} onClick={() => setChatAbierto((c) => !c)}>
          <Icon n="chat" />{chatAbierto && "Datum"}
        </button>
      </nav>

      <Chat open={chatAbierto} onClose={() => setChatAbierto(false)} contexto={chatContexto} onEvidencia={abrirEvidenciaDoc}
        onDocumento={() => cargar(true)} />

      {pdf && cat && <PdfViewer estado={pdf} onChange={setPdf} onClose={() => setPdf(null)} />}
      {subir && cat && (
        <SubirRevision cat={cat} tag={subir.tag} family={subir.family} fichero={subir.file} onClose={() => setSubir(null)}
          onPlanoNuevo={(file) => { setSubir(null); setSubirPlano({ file }); }}
          onHecho={async (doc) => {
            setSubir(null);
            await cargar();
            setSelTag(doc.tag);
            setSelFam(doc.doc_family_id);
            setVista("planos");
            toast({
              text: <><b>{doc.file_name}</b> registrada como <b>rev{doc.rev}</b> · ya es la vigente</>,
              action: { label: "Comparar con la anterior", run: () => {
                api.catalogo().then((c) => {
                  const p = planosDe(c.documentos).find((x) => x.family === doc.doc_family_id);
                  if (p && p.revisiones.length > 1) setPdf({ revisiones: p.revisiones, idx: p.revisiones.length - 1, modo: "comparar", cmp: [p.revisiones.length - 2, p.revisiones.length - 1] });
                });
              } },
            });
          }} />
      )}
      {subirPlano && cat && (
        <SubirPlano cat={cat} fichero={subirPlano.file} onClose={() => setSubirPlano(false)}
          onRevision={(tag, family, file) => { setSubirPlano(false); setSubir({ tag, family, file }); }}
          onHecho={async (doc) => {
            setSubirPlano(false);
            await cargar();
            setSelTag(doc.tag);
            setSelFam(doc.doc_family_id);
            setVista("planos");
            toast({ text: <><b>{doc.file_name}</b> registrado como plano nuevo de <b>{doc.tag}</b> · el pipeline lo recoge en su siguiente pasada</> });
          }} />
      )}
      {paleta && <Paleta ordenes={ordenes} onClose={() => setPaleta(false)} />}
    </div>
  );
}
