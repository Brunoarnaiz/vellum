// Visor IFC con pestañas: cada pestaña es un modelo (referencia, generado, muestra o un .ifc local arrastrado).
import { Fragment, useEffect, useMemo, useRef, useState, type ReactNode, type SyntheticEvent } from "react";
import { api, esBorrador, type Catalogo, type Equipo, type Modelo } from "../api";
import { Silueta, agrupar } from "../familias";
import { Icon } from "../icons";
import { bytes, cls, estadoPlano, mm, planosDe } from "../util";
import { useToast } from "../ui";
import { Engine, type Eje, type ItemCmp, type ModeloInfo, type ResumenCmp, type Vista, type VistaCmp } from "./engine";
import { nombreIfc, useDescargaIfc } from "./descarga";
import type { Boquilla, ElemMeta, Propiedades } from "./tipos";

export interface PestanaVisor { id: string; modelo: Modelo; file?: File }
interface Carga { fase: string; f: number; error?: string; info?: ModeloInfo }

interface Props {
  visible: boolean;
  cat: Catalogo | null;
  tabs: PestanaVisor[];
  activa: string | null;
  modelos: Modelo[];
  onActivar: (id: string) => void;
  onCerrar: (id: string) => void;
  onAbrir: (m: Modelo, file?: File) => void;
  onEvidencia: (doc: string, page: number, bbox?: number[], etiqueta?: string) => void;
}

const TIPOS: Record<string, string> = {
  IFCBEAM: "Vigas", IFCPLATE: "Chapas", IFCMECHANICALFASTENER: "Tornillería", IFCCOLUMN: "Pilares", IFCMEMBER: "Perfiles",
  IFCPIPEFITTING: "Boquillas y accesorios", IFCPIPESEGMENT: "Tubería", IFCBUILDINGELEMENTPART: "Envolvente y fondos",
  IFCDISCRETEACCESSORY: "Soporte y accesorios", IFCTANK: "Equipo", IFCBUILDINGELEMENTPROXY: "Elementos genéricos",
  IFCSTAIR: "Escaleras", IFCSTAIRFLIGHT: "Tramos de escalera", IFCRAILING: "Barandillas", IFCSLAB: "Losas", IFCFOOTING: "Cimentación",
  IFCDISTRIBUTIONPORT: "Puertos", IFCFLOWSEGMENT: "Segmentos", IFCFLOWFITTING: "Accesorios", IFCELEMENTASSEMBLY: "Conjuntos",
  IFCWALL: "Muros", IFCWALLSTANDARDCASE: "Muros", IFCCOVERING: "Revestimientos", IFCFURNISHINGELEMENT: "Mobiliario",
};
const nombreTipo = (t: string) => TIPOS[t] || t.replace(/^IFC/, "").toLowerCase().replace(/^./, (c) => c.toUpperCase());
const KIND: Record<string, string> = { REFERENCIA: "Referencia", GENERADO: "Generado", MUESTRA: "Muestra", LOCAL: "Local" };

/** Un IFC del motor en DRAFT: se ve en 3D, pero no ha pasado los controles ni está publicado en ifc_models. */
const BORRADOR_TIP = "Borrador (DRAFT): generado por el motor, aún sin publicar en ifc_models";
const Borrador = ({ m }: { m: Modelo }) =>
  esBorrador(m) ? <span className="chip warn borrador" title={BORRADOR_TIP}><i />borrador</span> : null;

async function descargar(url: string, onP: (f: number) => void): Promise<ArrayBuffer> {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
  const total = +(r.headers.get("content-length") || 0);
  if (!r.body || !total) return r.arrayBuffer();
  const rd = r.body.getReader();
  const out = new Uint8Array(total);
  let n = 0;
  for (;;) {
    const { done, value } = await rd.read();
    if (done) break;
    out.set(value, n);
    n += value.length;
    onP(n / total);
  }
  return out.buffer;
}

type TabInsp = "estructura" | "boquillas" | "propiedades";
const ATAJOS: [string, string][] = [
  ["F", "ajustar"], ["1–6", "vistas"], ["C", "corte"], ["M", "medir"], ["X", "rayos X"], ["I", "aislar"], ["H", "mostrar todo"],
  ["R", "rosa"], ["O", "ortográfica"], ["P", "detalles"], ["D", "descargar IFC"], ["Supr", "ocultar"], ["N", "siguiente cambio"], ["?", "atajos"], ["Esc", "salir"],
];

// ---- comparar revisiones: A es la base (el original), B la revisión que se le superpone
/** Orden del original a la última revisión: la referencia primero y después rev1 < rev2 (o revA < revB). */
const ordenRev = (x: Modelo, y: Modelo) =>
  (x.kind === "REFERENCIA" ? 0 : 1) - (y.kind === "REFERENCIA" ? 0 : 1)
  || String(x.rev ?? "").localeCompare(String(y.rev ?? ""), undefined, { numeric: true });
const pl = (n: number, s: string) => (n === 1 ? s : `${s}s`);
/** Nombre corto para los botones y la leyenda: «rev2», «Referencia» o el TAG. */
const corto = (m: Modelo) => (m.rev != null ? `rev${m.rev}` : m.kind === "REFERENCIA" ? "Referencia" : m.tag || m.file_name);
/** Las revisiones de un mismo equipo y origen (generadas, muestras…), del original a la última. */
const revisionesDe = (m: Modelo, modelos: Modelo[]) =>
  m.tag ? modelos.filter((x) => x.tag === m.tag && x.kind === m.kind && x.kind !== "REFERENCIA" && x.rev != null).sort(ordenRev) : [];
const PREF = "ga2m.visor.inspector";
const leerPref = (): { open: boolean; tab: TabInsp } => {
  try { return { open: false, tab: "estructura", ...JSON.parse(localStorage.getItem(PREF) || "{}") }; } catch { return { open: false, tab: "estructura" }; }
};

export function Visor({ visible, cat, tabs, activa, modelos, onActivar, onCerrar, onAbrir, onEvidencia }: Props) {
  const toast = useToast();
  const { descargar: bajarIfc, descargando } = useDescargaIfc();
  const host = useRef<HTMLDivElement>(null);
  const overlay = useRef<HTMLDivElement>(null);
  const brujula = useRef<HTMLDivElement>(null);
  const eng = useRef<Engine | null>(null);
  const [cargas, setCargas] = useState<Record<string, Carga>>({});
  const [sel, setSel] = useState<number | null>(null);
  const [props, setProps] = useState<Propiedades | null>(null);
  const [coords, setCoords] = useState<[number, number, number] | null>(null);
  const [herr, setHerr] = useState<"" | "corte" | "medir" | "cmp">("");
  const [corte, setCorte] = useState<{ eje: Eje; t: number; flip: boolean }>({ eje: "y", t: 0.5, flip: false });
  const [xray, setXray] = useState(false);
  const [rosa, setRosa] = useState(true);
  const [aristas, setAristas] = useState(true);
  const [orto, setOrto] = useState(false);
  const [vistasOpen, setVistasOpen] = useState(false);
  const [biblio, setBiblio] = useState(false);
  const [insp, setInsp] = useState(() => leerPref().open);
  const [inspTab, setInspTab] = useState<TabInsp>(() => leerPref().tab);
  const [atajos, setAtajos] = useState(false);
  const [fsNativo, setFsNativo] = useState(false);
  const [hov, setHov] = useState<number | null>(null);
  const [orbitando, setOrbitando] = useState(false);
  const etiqueta = useRef<HTMLDivElement>(null);
  const [cmp, setCmp] = useState<ResumenCmp | null>(null);
  const [cmpCon, setCmpCon] = useState<string>("");             // el modelo que se superpone al activo
  const [cmpBase, setCmpBase] = useState<"activo" | "otro">("activo");   // cuál de los dos es A (el original)
  const [vistaCmp, setVistaCmp] = useState<VistaCmp>("sup");
  const [parpadeo, setParpadeo] = useState(false);
  const [blinkB, setBlinkB] = useState(false);
  const [comunes, setComunes] = useState(true);
  const [focoI, setFocoI] = useState(-1);
  const [pendiente, setPendiente] = useState<{ a: string; b: Modelo } | null>(null);   // «Comparar» desde el inicio
  const cmpConRef = useRef("");
  const satelites = useRef(new Set<string>());   // cargados solo para superponerlos, sin pestaña propia
  // satélites que ya no hacen falta pero aún se están leyendo: se cierran al terminar. Cerrarlos a medias deja al
  // worker leyendo y, si se vuelven a pedir enseguida, las dos lecturas mezclarían su geometría con el mismo id.
  const porCerrar = useRef(new Set<string>());
  const [, forzar] = useState(0);
  const [dz, setDz] = useState(false);
  const fileIn = useRef<HTMLInputElement>(null);
  const promesas = useRef(new Map<string, Promise<ModeloInfo>>());
  const [, setListo] = useState(false);

  useEffect(() => { localStorage.setItem(PREF, JSON.stringify({ open: insp, tab: inspTab })); }, [insp, inspTab]);
  useEffect(() => {
    const h = () => setFsNativo(!!document.fullscreenElement);
    document.addEventListener("fullscreenchange", h);
    return () => document.removeEventListener("fullscreenchange", h);
  }, []);
  const pantallaCompleta = () => {
    if (document.fullscreenElement) document.exitFullscreen?.();
    else document.documentElement.requestFullscreen?.().catch(() => toast({ text: "El navegador no deja poner la pantalla completa", kind: "warn" }));
  };

  // ---- motor
  useEffect(() => {
    const e = new Engine(host.current!, overlay.current!);
    eng.current = e;
    e.onSelect = (id) => setSel(id);
    e.onCoords = (c) => setCoords(c);
    e.onHover = (id) => setHov(id);
    // la etiqueta sigue al cursor sin pasar por React; al arrastrar la cámara la interfaz se atenúa
    const el = host.current!;
    let down: { x: number; y: number } | null = null;
    const mover = (ev: PointerEvent) => {
      const r = el.getBoundingClientRect();
      if (etiqueta.current) etiqueta.current.style.transform = `translate(${ev.clientX - r.left + 14}px, ${ev.clientY - r.top + 16}px)`;
      if (down && ev.buttons && Math.hypot(ev.clientX - down.x, ev.clientY - down.y) > 6) setOrbitando(true);
    };
    const bajar = (ev: PointerEvent) => { down = { x: ev.clientX, y: ev.clientY }; };
    const soltar = () => { down = null; setOrbitando(false); };
    el.addEventListener("pointermove", mover);
    el.addEventListener("pointerdown", bajar);
    window.addEventListener("pointerup", soltar);
    window.addEventListener("pointercancel", soltar);
    (window as unknown as { ga2mVisor: Engine }).ga2mVisor = e;   // para depurar desde la consola
    setListo(true);
    return () => {
      el.removeEventListener("pointermove", mover);
      el.removeEventListener("pointerdown", bajar);
      window.removeEventListener("pointerup", soltar);
      window.removeEventListener("pointercancel", soltar);
      e.dispose(); eng.current = null;
    };
  }, []);

  /** Descarga y lee un modelo en el motor (una pestaña o el que se superpone al comparar); la geometría se pinta según llega. */
  const cargarModelo = (id: string, file?: File): Promise<ModeloInfo> => {
    const e = eng.current;
    if (!e) return Promise.reject(new Error("El visor aún no está listo"));
    const ya = e.info(id);
    if (ya) return Promise.resolve(ya);
    const enCurso = promesas.current.get(id);
    if (enCurso) return enCurso;
    const set = (c: Partial<Carga>) => setCargas((cs) => ({ ...cs, [id]: { ...(cs[id] || { fase: "", f: 0 }), ...c } }));
    const p = (async () => {
      try {
        set({ fase: "Descargando", f: 0, error: undefined });
        const buf = file ? await file.arrayBuffer() : await descargar(await api.urlModelo(id), (f) => set({ fase: "Descargando", f }));
        set({ fase: "Leyendo el IFC", f: 0 });
        const loadP = e.cargar(id, buf, (fase, f) => set({ fase, f }));
        if (activaRef.current === id) e.mostrar(id);
        const info = await loadP;
        set({ info, fase: "", f: 1 });
        if (porCerrar.current.delete(id) && !tabsRef.current.some((t) => t.id === id) && cmpConRef.current !== id) {
          e.cerrar(id);
          setCargas((cs) => { const n = { ...cs }; delete n[id]; return n; });
          return info;
        }
        if (activaRef.current === id) e.mostrar(id);
        return info;
      } catch (err) {
        porCerrar.current.delete(id);
        const msg = String((err as Error).message || err);
        if (msg !== "Carga cancelada") set({ error: msg });
        throw err;
      } finally {
        promesas.current.delete(id);
      }
    })();
    promesas.current.set(id, p);
    return p;
  };

  // ---- cargar la pestaña activa si aún no está; al cambiar de pestaña se sale de la comparación
  const prevActiva = useRef<string | null | undefined>(undefined);
  useEffect(() => {
    const e = eng.current;
    if (!e) return;
    const t = tabs.find((x) => x.id === activa);
    e.mostrar(t?.id ?? null);
    if (prevActiva.current !== activa) {
      prevActiva.current = activa;
      setSel(null); setProps(null); salirCmp(); setHerr((h) => (h === "cmp" ? "" : h));
      liberarSatelites();
    }
    if (!t || cargas[t.id]?.info) return;
    cargarModelo(t.id, t.file).catch(() => {});
  }, [activa, tabs]); // eslint-disable-line react-hooks/exhaustive-deps
  const activaRef = useRef(activa);
  activaRef.current = activa;
  const tabsRef = useRef(tabs);
  tabsRef.current = tabs;

  // ---- cerrar en el motor las pestañas que ya no están (y la comparación, si era con una de ellas)
  const prevTabs = useRef<string[]>([]);
  useEffect(() => {
    const ids = tabs.map((t) => t.id);
    for (const id of prevTabs.current) if (!ids.includes(id)) {
      if (id === cmpConRef.current) salirCmp();
      eng.current?.cerrar(id);
      setCargas((cs) => { const n = { ...cs }; delete n[id]; return n; });
    }
    for (const id of ids) satelites.current.delete(id);   // un modelo superpuesto que se abre en pestaña ya es de la pestaña
    prevTabs.current = ids;
  }, [tabs]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- propiedades del seleccionado
  useEffect(() => {
    if (sel == null || !activa) { setProps(null); return; }
    let vivo = true;
    eng.current?.propiedades(activa, sel).then((p) => vivo && setProps(p));
    return () => { vivo = false; };
  }, [sel, activa]);

  const info = activa ? cargas[activa]?.info : undefined;
  const carga = activa ? cargas[activa] : undefined;
  useEffect(() => { eng.current?.setBrujula(brujula.current); }, [info, activa]);
  // un modelo sin boquillas no puede quedarse en «Boquillas» (pestaña desactivada pero marcada y tabla vacía)
  useEffect(() => { if (info && !info.nozzles.length && inspTab === "boquillas") setInspTab("estructura"); }, [info, inspTab]);
  const tab = tabs.find((t) => t.id === activa);
  const meta = useMemo(() => new Map((info?.elements || []).map((e) => [e.id, e])), [info]);
  const selMeta = sel != null ? meta.get(sel) : undefined;
  const selNoz = sel != null ? info?.nozzles.find((n) => n.id === sel) : undefined;
  const hovMeta = hov != null && hov !== sel ? meta.get(hov) : undefined;
  const hovNoz = hovMeta ? info?.nozzles.find((n) => n.id === hovMeta.id) : undefined;

  // ---- herramientas
  const e = eng.current;
  const herrRef = useRef(herr);
  herrRef.current = herr;
  const toggleHerr = (h: "corte" | "medir" | "cmp") => {
    const cur = herrRef.current;
    const nuevo = cur === h ? "" : h;
    eng.current?.setMedir(nuevo === "medir");
    eng.current?.setCorte({ on: nuevo === "corte" });
    if (cur === "cmp" && nuevo !== "cmp") salirCmp();
    herrRef.current = nuevo;
    setHerr(nuevo);
  };
  const abrirInsp = (t: TabInsp) => { setInspTab(t); setInsp(true); };
  const elegir = (id: number) => { e?.seleccionar(id); setSel(id); e?.irA(id); };
  const quitarSel = () => { eng.current?.seleccionar(null); setSel(null); };

  // ---- superponer el original y una revisión
  /** Cierra en el motor los modelos cargados solo para comparar (salvo `salvo` y los que ya tienen pestaña). */
  const liberarSatelites = (salvo?: string) => {
    for (const id of [...satelites.current]) {
      if (id === salvo) continue;
      satelites.current.delete(id);
      if (tabsRef.current.some((t) => t.id === id)) continue;
      if (promesas.current.has(id)) { porCerrar.current.add(id); continue; }   // aún leyéndose: se cierra al acabar
      eng.current?.cerrar(id);
      setCargas((cs) => { const n = { ...cs }; delete n[id]; return n; });
    }
  };
  const salirCmp = () => {
    eng.current?.terminarComparacion();
    cmpConRef.current = "";
    setCmp(null); setCmpCon(""); setParpadeo(false); setVistaCmp("sup"); setComunes(true); setFocoI(-1);
  };
  /** Superpone `m` al modelo activo. Si no se dice cuál es la base, A es el anterior de los dos (el original). */
  const iniciarCmp = async (m: Modelo | null, base?: "activo" | "otro") => {
    const en = eng.current;
    if (!en || !tab) return;
    salirCmp();
    if (!m) return;
    const b = base ?? (ordenRev(m, tab.modelo) < 0 ? "otro" : "activo");
    cmpConRef.current = m.id;
    setCmpCon(m.id); setCmpBase(b);
    const abierta = tabs.find((t) => t.id === m.id);
    liberarSatelites(m.id);
    porCerrar.current.delete(m.id);   // si se estaba leyendo para cerrarlo, vuelve a hacer falta
    if (!abierta) satelites.current.add(m.id);
    try {
      await cargarModelo(m.id, abierta?.file);
    } catch (err) {
      if (cmpConRef.current === m.id) toast({ text: <>No se pudo cargar <b>{m.label}</b>: {String((err as Error).message || err)}</>, kind: "warn" });
      return;
    }
    // mientras se cargaba se pudo cambiar de pestaña, de modelo o salir de la comparación
    if (activaRef.current !== tab.id || cmpConRef.current !== m.id) return;
    quitarSel();
    const r = en.comparar(m.id, b);
    if (!r) {   // sin esto el panel se quedaría en «Preparando…»
      toast({ text: <>No se pudo superponer <b>{m.label}</b>: alguno de los dos modelos no terminó de leerse</>, kind: "warn" });
      salirCmp();
      return;
    }
    setCmp(r);
    if (r.modo === "centro") toast({ text: "Los modelos no comparten origen: se alinean por el centro de la base", kind: "warn" });
  };
  const verCmp = (v: VistaCmp) => {
    setParpadeo(false); setVistaCmp(v);
    eng.current?.setVistaCmp(v);
    if (v !== "sup" && cmp && (v === "a") !== (cmp.idA === activa)) quitarSel();   // el activo queda oculto
  };
  const siguienteCambio = (paso = 1) => {
    if (!cmp || !cmp.lista.length) return;
    const n = Math.min(cmp.lista.length, 200);
    const i = focoI < 0 ? (paso > 0 ? 0 : n - 1) : (focoI + paso + n) % n;
    setFocoI(i);
    eng.current?.enfocarCmp(cmp.lista[i]);
  };
  // parpadeo: alterna A y B cada 700 ms, cada uno con sus colores
  useEffect(() => {
    if (!parpadeo || !cmp) return;
    let b = false;
    quitarSel();
    eng.current?.setVistaCmp("a"); setBlinkB(false);
    const t = setInterval(() => { b = !b; eng.current?.setVistaCmp(b ? "b" : "a"); setBlinkB(b); }, 700);
    return () => { clearInterval(t); eng.current?.setVistaCmp(vistaCmpRef.current); };
  }, [parpadeo, cmp]); // eslint-disable-line react-hooks/exhaustive-deps
  const vistaCmpRef = useRef(vistaCmp);
  vistaCmpRef.current = vistaCmp;
  // al pulsar «Comparar» se propone el par original ↔ revisión del mismo equipo, como en el visor de planos
  useEffect(() => {
    if (herr !== "cmp" || cmpConRef.current || !tab || !info) return;
    const revs = revisionesDe(tab.modelo, modelos);
    if (revs.length < 2 || !revs.some((m) => m.id === tab.id)) return;
    iniciarCmp(revs[0].id === tab.id ? revs[revs.length - 1] : revs[0]);
  }, [herr]); // eslint-disable-line react-hooks/exhaustive-deps
  // «Comparar» desde el inicio: se abre el original y, cuando está cargado, se le superpone la revisión
  useEffect(() => {
    if (!pendiente || activa !== pendiente.a) return;
    const c = cargas[pendiente.a];
    if (c?.error) { setPendiente(null); return; }
    if (!c?.info) return;
    const b = pendiente.b;
    setPendiente(null);
    herrRef.current = "cmp";
    setHerr("cmp");
    iniciarCmp(b, "activo");
  }, [pendiente, activa, cargas]); // eslint-disable-line react-hooks/exhaustive-deps
  const compararDesdeInicio = (a: Modelo, b: Modelo) => { setPendiente({ a: a.id, b }); onAbrir(a); };

  const aislarSel = () => { if (sel != null) e?.aislar([sel]); };
  const tecla = useRef<(ev: KeyboardEvent) => void>(() => {});
  tecla.current = (ev: KeyboardEvent) => {
    if (!visible || !info) return;
    const t = ev.target as HTMLElement;
    if (["INPUT", "SELECT", "TEXTAREA"].includes(t?.tagName) || ev.metaKey || ev.ctrlKey || ev.altKey) return;
    if (document.querySelector(".velo, .pdfv")) return;
    const k = ev.key.toLowerCase();
    const vistas: Record<string, Vista> = { "1": "iso", "2": "planta", "3": "N", "4": "E", "5": "S", "6": "O" };
    if (k === "f") e?.encuadrar(sel != null ? [sel] : undefined, undefined, true);
    else if (k === "c") toggleHerr("corte");
    else if (k === "m") toggleHerr("medir");
    else if (k === "x") { setXray((x) => { e?.setXray(!x); return !x; }); }
    else if (k === "i") aislarSel();
    else if (k === "h") e?.mostrarTodo();
    else if (k === "r") setRosa((r) => { e?.setRosa(!r); return !r; });
    else if (k === "o") setOrto((o) => { e?.setOrto(!o); return !o; });
    else if (k === "p") setInsp((v) => !v);
    else if (k === "d") { if (tab) bajarIfc(tab.modelo, tab.file); }
    else if (k === "?") setAtajos((v) => !v);
    else if (k === "delete" || k === "backspace") { if (sel != null) { e?.ocultar([sel]); setSel(null); } }
    else if (k === "n" && cmp) siguienteCambio(ev.shiftKey ? -1 : 1);
    else if (vistas[k]) e?.vista(vistas[k]);
    else if (k === "escape") {
      if (atajos) setAtajos(false);
      else if (vistasOpen) setVistasOpen(false);
      else if (herr) toggleHerr(herr as "corte" | "medir" | "cmp");
      else if (sel != null) quitarSel();
      else if (insp) setInsp(false);
    } else return;
    ev.preventDefault();
  };
  useEffect(() => {
    const h = (ev: KeyboardEvent) => tecla.current(ev);
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);

  const abrirLocal = (f?: File | null) => {
    if (!f) return;
    if (!/\.ifc$/i.test(f.name)) { toast({ text: "Solo ficheros .ifc", kind: "warn" }); return; }
    onAbrir({ id: `local-${f.name}-${f.size}`, tag: f.name.replace(/\.ifc$/i, ""), rev: null, kind: "LOCAL", file_name: f.name, size_bytes: f.size, label: f.name }, f);
    setBiblio(false);
  };

  const sinPestanas = tabs.length === 0;
  // con qué se puede superponer el activo: el mismo equipo (original, revisiones, referencia) y las demás pestañas
  const mismoEquipo = tab?.modelo.tag ? modelos.filter((m) => m.tag === tab.modelo.tag && m.id !== tab.id).sort(ordenRev) : [];
  const otrasPestanas = tabs.filter((t) => t.id !== activa && !mismoEquipo.some((m) => m.id === t.id)).map((t) => t.modelo);
  const modeloCon = [...mismoEquipo, ...otrasPestanas].find((m) => m.id === cmpCon) ?? null;
  // la tarjeta de selección sobra si el inspector ya enseña ese mismo elemento
  const verSelcard = !!selMeta && !(insp && inspTab === "propiedades");
  // si falló la lectura (web-ifc) y no la descarga («404 …»), el fichero se puede bajar y abrir en otro visor
  const leibleFuera = !!carga?.error && !/^\d{3} /.test(carga.error);

  return (
    <div className={cls("visor", !sinPestanas && "fs", !sinPestanas && insp && info && "con-insp", orbitando && "orbitando")}
      onDragOver={(ev) => { if (ev.dataTransfer.types.includes("Files")) { ev.preventDefault(); setDz(true); } }}
      onDragLeave={(ev) => { if (ev.currentTarget === ev.target) setDz(false); }}
      onDrop={(ev) => { ev.preventDefault(); setDz(false); abrirLocal(ev.dataTransfer.files[0]); }}>
      <input ref={fileIn} type="file" accept=".ifc" hidden onChange={(ev) => abrirLocal(ev.target.files?.[0])} />

      {sinPestanas && <Inicio cat={cat} modelos={modelos} onAbrir={onAbrir} onComparar={compararDesdeInicio} onLocal={() => fileIn.current?.click()} onDescargar={(m) => bajarIfc(m)} />}

      <div className="escena" style={{ display: sinPestanas ? "none" : undefined }}>
        <div ref={host} className="lienzo" />
        <div ref={overlay} className="lienzo" style={{ pointerEvents: "none", overflow: "hidden" }} />
        <div ref={etiqueta} className={cls("hover-et", !!hovMeta && !orbitando && herr !== "medir" && "on")} aria-hidden="true">
          {hovMeta && (
            <>
              <b>{hovNoz?.mark ? `Boquilla ${hovNoz.mark}` : hovMeta.name || hovMeta.tag || `#${hovMeta.id}`}</b>
              <span>{nombreTipo(hovMeta.type)}{hovNoz?.nps != null ? ` · ${hovNoz.nps}"` : ""}{hovNoz?.orientation != null ? ` · ${Math.round(hovNoz.orientation)}°` : ""}</span>
            </>
          )}
        </div>

        {/* ---- barra superior: pestañas · abrir · controles de la vista */}
        <div className="vbar">
          <div className="riel vidrio" role="tablist" aria-label="Modelos abiertos">
            {tabs.map((t) => {
              const c = cargas[t.id];
              return (
                <button key={t.id} role="tab" className="pest" aria-selected={t.id === activa} onClick={() => onActivar(t.id)}
                  onMouseDown={(ev) => { if (ev.button === 1) { ev.preventDefault(); onCerrar(t.id); } }} title={t.modelo.file_name}>
                  <span className={`k ${t.modelo.kind}`} />
                  <span>{t.modelo.tag || t.modelo.file_name}</span>
                  {t.modelo.rev != null && <span className="pr">rev{t.modelo.rev}</span>}
                  {esBorrador(t.modelo) && <span className="pr draft" title={BORRADOR_TIP}>borrador</span>}
                  {c && !c.info && !c.error && <span className="spin" style={{ width: 12, height: 12 }} />}
                  {c?.error && <span style={{ color: "var(--red)" }}><Icon n="alerta" s={13} /></span>}
                  <span className="x" role="button" aria-label="Cerrar pestaña" onClick={(ev) => { ev.stopPropagation(); onCerrar(t.id); }}><Icon n="x" s={13} /></span>
                </button>
              );
            })}
          </div>
          <div style={{ position: "relative" }}>
            <button className="mas tip below" data-tip="Abrir otro modelo" onClick={() => setBiblio((b) => !b)} aria-label="Abrir otro modelo"><Icon n="mas" /></button>
            {biblio && <Biblioteca modelos={modelos} abiertos={tabs.map((t) => t.id)} onAbrir={(m) => { onAbrir(m); setBiblio(false); }} onLocal={() => fileIn.current?.click()} onClose={() => setBiblio(false)} />}
          </div>
          <div className="grow" />
          {/* siempre a la vista (también mientras carga o si web-ifc no lo abre): el ingeniero se lo lleva a su visor */}
          {tab && (
            <button className="btn pri tip below" data-tip={`Guardar ${nombreIfc(tab.modelo)} para abrirlo en tu visor (D)`}
              style={{ height: 44, borderRadius: 22, padding: "0 18px", flex: "none", boxShadow: "0 10px 28px rgba(14, 14, 16, 0.18)" }}
              disabled={descargando(tab.modelo.id)} onClick={() => bajarIfc(tab.modelo, tab.file)}>
              {descargando(tab.modelo.id) ? <span className="spin" style={{ width: 15, height: 15 }} /> : <Icon n="descargar" s={17} />}
              Descargar IFC
            </button>
          )}
          {info && (
            <>
              <div className="vgrupo vidrio">
                <button className="ibtn tip below" data-tip="Atajos de teclado (?)" aria-pressed={atajos} onClick={() => setAtajos((a) => !a)} aria-label="Atajos de teclado"><Icon n="teclado" s={17} /></button>
                <button className="ibtn tip below" data-tip={fsNativo ? "Salir de pantalla completa" : "Pantalla completa"} onClick={pantallaCompleta} aria-label="Pantalla completa">
                  <Icon n={fsNativo ? "contraer" : "expandir"} s={17} />
                </button>
                <button className="vtoggle" aria-pressed={insp} onClick={() => setInsp((v) => !v)} aria-label="Detalles del modelo">
                  <Icon n="panelDer" s={16} /> Detalles <span className="kbd">P</span>
                </button>
              </div>
              <button className="brujula-btn vidrio tip below" data-tip="Norte de planta (+Y) · clic: vista en planta" onClick={() => e?.vista("planta")}>
                <div ref={brujula} style={{ width: 30, height: 30, position: "relative", display: "grid", placeItems: "center" }}>
                  <svg width="30" height="30" viewBox="0 0 30 30"><path d="M15 3 L19 15 L15 13 L11 15 Z" fill="#C6EB2F" stroke="#0E0E10" strokeWidth="1.2" strokeLinejoin="round" /><path d="M15 27 L19 15 L15 17 L11 15 Z" fill="#fff" stroke="#0E0E10" strokeWidth="1.2" strokeLinejoin="round" /></svg>
                  <span className="mono" style={{ position: "absolute", top: -11, fontSize: 9, fontWeight: 600 }}>N</span>
                </div>
              </button>
            </>
          )}
        </div>
        {!info && <div ref={brujula} style={{ display: "none" }} />}

        {/* ---- izquierda: lo indispensable del equipo y las herramientas */}
        {info && tab && (
          <div className="vizq">
            <Ficha info={info} modelo={tab.modelo} onClick={() => { quitarSel(); abrirInsp("propiedades"); }} />
            <div className="herr vidrio" role="toolbar" aria-orientation="vertical" aria-label="Herramientas del visor">
              <B tip="Ajustar (F)" n="ajustar" on={() => e?.encuadrar(sel != null ? [sel] : undefined, undefined, true)} />
              <B tip="Vista y visualización (1-6)" n="vistas" pressed={vistasOpen} on={() => setVistasOpen((v) => !v)} />
              {vistasOpen && (
                <div className="pop vistas-pop" onMouseLeave={() => setVistasOpen(false)}>
                  <div className="grupo">Vista</div>
                  {([["iso", "Isométrica", "1"], ["planta", "Planta", "2"], ["N", "Alzado norte", "3"], ["E", "Alzado este", "4"], ["S", "Alzado sur", "5"], ["O", "Alzado oeste", "6"]] as [Vista, string, string][]).map(([v, l, k]) => (
                    <button key={v} className="btn ghost sm" onClick={() => { e?.vista(v); setVistasOpen(false); }}>{l}<span className="kbd">{k}</span></button>
                  ))}
                  <div className="grupo" style={{ marginTop: 4 }}>Visualización</div>
                  {([["Rosa de orientación", "R", rosa, () => { e?.setRosa(!rosa); setRosa(!rosa); }],
                    ["Aristas", "", aristas, () => { e?.setAristas(!aristas); setAristas(!aristas); }],
                    ["Proyección ortográfica", "O", orto, () => { e?.setOrto(!orto); setOrto(!orto); }]] as [string, string, boolean, () => void][]).map(([l, k, on, fn]) => (
                    <button key={l} className="btn ghost sm" aria-pressed={on} onClick={fn}>
                      <span className="row" style={{ gap: 8 }}><span className="ck">{on && <Icon n="check" s={11} w={2.4} />}</span>{l}</span>{k && <span className="kbd">{k}</span>}
                    </button>
                  ))}
                </div>
              )}
              <span className="sep" />
              <B tip="Plano de corte (C)" n="corte" pressed={herr === "corte"} on={() => toggleHerr("corte")} />
              <B tip="Medir (M)" n="regla" pressed={herr === "medir"} on={() => toggleHerr("medir")} />
              <B tip="Rayos X (X)" n="rayos" pressed={xray} on={() => { e?.setXray(!xray); setXray(!xray); }} />
              <B tip="Aislar selección (I)" n="aislar" disabled={sel == null} on={aislarSel} />
              <B tip="Mostrar todo (H)" n="todo" on={() => e?.mostrarTodo()} />
              <span className="sep" />
              <B tip="Superponer original y revisión" n="comparar" pressed={herr === "cmp"} on={() => toggleHerr("cmp")} />
              <B tip="Captura PNG" n="camara" on={() => e?.captura(`${tab?.modelo.tag || "modelo"}_${new Date().toISOString().slice(0, 10)}`)} />
            </div>
          </div>
        )}

        {info && herr === "corte" && (
          <div className="subherr vidrio">
            <div className="seg sm">
              {([["y", "Horizontal"], ["x", "Alzado X"], ["z", "Alzado Y"]] as [Eje, string][]).map(([k, l]) => (
                <button key={k} aria-pressed={corte.eje === k} onClick={() => { const c = { ...corte, eje: k }; setCorte(c); e?.setCorte({ on: true, ...c }); }}>{l}</button>
              ))}
            </div>
            <input type="range" min={0} max={1} step={0.001} value={corte.t} onChange={(ev) => { const c = { ...corte, t: +ev.target.value }; setCorte(c); e?.setCorte({ on: true, ...c }); }} aria-label="Posición del corte" />
            <span className="mono" style={{ minWidth: 120 }}>{e?.cotaCorte()}</span>
            <button className="btn sm" onClick={() => { const c = { ...corte, flip: !corte.flip }; setCorte(c); e?.setCorte({ on: true, ...c }); }}>Invertir</button>
            <button className="ibtn sm" onClick={() => toggleHerr("corte")} aria-label="Quitar el corte"><Icon n="x" s={14} /></button>
          </div>
        )}
        {info && herr === "medir" && (
          <div className="subherr vidrio">
            <span className="chip ink"><i />Medir</span>
            <span className="muted">Clic en dos puntos · se engancha a los vértices · Esc para salir</span>
            <button className="btn sm" onClick={() => e?.limpiarMedidas()}><Icon n="papelera" s={14} /> Borrar</button>
          </div>
        )}
        {/* ---- superponer: un solo panel a la derecha con qué se compara, cómo se ve y la lista de cambios */}
        {info && tab && herr === "cmp" && (
          <PanelCmp r={cmp} activo={tab.modelo} con={modeloCon} base={cmpBase} carga={cmpCon ? cargas[cmpCon] : undefined}
            mismoEquipo={mismoEquipo} otrasPestanas={otrasPestanas}
            vista={vistaCmp} parpadeo={parpadeo} blinkB={blinkB} comunes={comunes} focoI={focoI}
            onElegir={(m) => iniciarCmp(m)} onInvertir={() => modeloCon && iniciarCmp(modeloCon, cmpBase === "activo" ? "otro" : "activo")}
            onVista={verCmp} onParpadeo={() => { if (parpadeo) setParpadeo(false); else { setVistaCmp("sup"); setParpadeo(true); } }}
            onComunes={() => { e?.setComunesCmp(!comunes); setComunes(!comunes); }}
            onItem={(it, i) => { setFocoI(i); e?.enfocarCmp(it); }} onSiguiente={() => siguienteCambio(1)} onFin={() => toggleHerr("cmp")} />
        )}

        {/* ---- abajo: lo esencial de la selección y las coordenadas bajo el cursor */}
        {info && verSelcard && selMeta && (
          <SelCard m={selMeta} noz={selNoz} props={props} onCerrar={quitarSel} onIr={() => e?.irA(selMeta.id)} onAislar={aislarSel}
            onOcultar={() => { e?.ocultar([selMeta.id]); setSel(null); }} onDetalles={() => abrirInsp("propiedades")} onEvidencia={onEvidencia} />
        )}
        {info && coords && <div className="coords vidrio">X {mm(coords[0])} · Y {mm(coords[1])} · Z {mm(coords[2])} mm</div>}

        {info && atajos && (
          <div className="pop atajos-pop">
            <div className="row"><Icon n="teclado" s={15} /><b className="grow" style={{ fontSize: 13.5 }}>Atajos</b><button className="ibtn sm" onClick={() => setAtajos(false)} aria-label="Cerrar"><Icon n="x" s={14} /></button></div>
            <div className="g">{ATAJOS.map(([k, l]) => <Fragment key={k}><span className="kbd">{k}</span><span className="muted">{l}</span></Fragment>)}</div>
            <p className="faint" style={{ fontSize: 12, margin: "12px 0 0" }}>Clic: seleccionar · doble clic: acercar · clic central en una pestaña: cerrarla.</p>
          </div>
        )}

        {/* ---- inspector: todo lo demás, plegado por defecto */}
        <aside className="insp vidrio" aria-label="Detalles del modelo" aria-hidden={!insp}>
          <div className="pcab">
            <div className="seg sm">
              <button aria-pressed={inspTab === "estructura"} onClick={() => setInspTab("estructura")}><Icon n="capas" s={14} /> Estructura</button>
              <button aria-pressed={inspTab === "boquillas"} onClick={() => setInspTab("boquillas")} disabled={!info?.nozzles.length}>
                <Icon n="boquilla" s={14} /> Boquillas {info?.nozzles.length ? <span className="n">{info.nozzles.length}</span> : null}
              </button>
              <button aria-pressed={inspTab === "propiedades"} onClick={() => setInspTab("propiedades")}><Icon n="info" s={14} /> {selMeta ? "Elemento" : "Modelo"}</button>
            </div>
            <button className="ibtn sm" onClick={() => setInsp(false)} aria-label="Cerrar detalles"><Icon n="x" s={14} /></button>
          </div>
          <div className="pcuerpo">
            {info && insp && inspTab === "estructura" && <Arbol info={info} sel={sel} engine={e} onSel={elegir} onCambio={() => forzar((x) => x + 1)} />}
            {info && insp && inspTab === "boquillas" && <TablaBoquillas noz={info.nozzles} sel={sel} onHover={(id) => e?.resaltar(id != null ? [id] : [])} onSel={elegir} />}
            {info && insp && inspTab === "propiedades" && (selMeta ? (
              <PanelElemento m={selMeta} props={props} onEvidencia={onEvidencia}
                onAislar={aislarSel} onOcultar={() => { e?.ocultar([selMeta.id]); setSel(null); }} onIr={() => e?.irA(selMeta.id)} />
            ) : tab ? <ResumenModelo info={info} modelo={tab.modelo} onDescargar={() => bajarIfc(tab.modelo, tab.file)} /> : null)}
          </div>
        </aside>

        {carga && !carga.info && (
          <div className="carga">
            <div className="caja">
              {carga.error ? (
                <>
                  <div className="aviso err"><Icon n="alerta" s={16} /> No se pudo abrir: {carga.error}</div>
                  <div className="row" style={{ gap: 8, justifyContent: "center" }}>
                    {tab && leibleFuera && (
                      <button className="btn pri" disabled={descargando(tab.modelo.id)} onClick={() => bajarIfc(tab.modelo, tab.file)}>
                        <Icon n="descargar" s={16} /> Descargar IFC
                      </button>
                    )}
                    <button className="btn" onClick={() => tab && onCerrar(tab.id)}>Cerrar pestaña</button>
                  </div>
                  {tab && leibleFuera && <div className="faint" style={{ fontSize: 12 }}>Puedes abrirlo en tu visor de escritorio</div>}
                </>
              ) : (
                <>
                  <div className="h3" style={{ fontSize: 22 }}>{tab?.modelo.tag}</div>
                  <div className="muted" style={{ fontSize: 14 }}>{carga.fase || "Preparando"}… <span className="mono">{bytes(tab?.modelo.size_bytes)}</span></div>
                  <div className="barra" style={{ width: "100%" }}><span style={{ width: `${Math.max(3, carga.f * 100)}%` }} /></div>
                  <div className="faint" style={{ fontSize: 12 }}>web-ifc en segundo plano: puedes seguir usando el resto</div>
                </>
              )}
            </div>
          </div>
        )}
        {dz && <div className="dz-global">Suelta el .ifc para abrirlo en una pestaña nueva</div>}
      </div>
    </div>
  );
}

function B({ tip, n, on, pressed, disabled }: { tip: string; n: string; on: () => void; pressed?: boolean; disabled?: boolean }) {
  return (
    <button className="ibtn tip der" data-tip={tip} aria-label={tip} aria-pressed={pressed} disabled={disabled} onClick={on} style={disabled ? { opacity: 0.35 } : undefined}>
      <Icon n={n} s={18} />
    </button>
  );
}

// ---------------------------------------------------------------- lo indispensable, siempre a la vista

/** Ficha del equipo: qué es, de dónde sale y sus tres cifras de tamaño. Clic: el resumen completo en el inspector. */
function Ficha({ info, modelo, onClick }: { info: ModeloInfo; modelo: Modelo; onClick: () => void }) {
  const cifras: [string, string][] = [
    [mm(info.sizeMm.z), "alto, mm"],
    [`${mm(info.sizeMm.x)} × ${mm(info.sizeMm.y)}`, "planta, mm"],
  ];
  if (info.nozzles.length) cifras.push([String(info.nozzles.length), "boquillas"]);
  else cifras.push([info.elements.length.toLocaleString("es-ES"), "elementos"]);
  return (
    <button className="ficha vidrio" onClick={onClick} aria-label="Resumen del modelo">
      <span className="cab"><span className="pest" style={{ padding: 0, height: "auto", background: "none", boxShadow: "none" }}><span className={`k ${modelo.kind}`} /></span>{KIND[modelo.kind]}{esBorrador(modelo) ? " · borrador" : ""} · {info.schema}<span className="i"><Icon n="info" s={14} /></span></span>
      <span className="tag">{modelo.tag || modelo.file_name}{modelo.rev != null && <span className="rv">rev{modelo.rev}</span>}</span>
      <span className="cifras">{cifras.map(([v, l]) => <span className="cifra" key={l}><b>{v}</b><span>{l}</span></span>)}</span>
    </button>
  );
}

/** Lo esencial del elemento seleccionado; el resto de propiedades y la trazabilidad completa, en «Detalles». */
function SelCard({ m, noz, props, onCerrar, onIr, onAislar, onOcultar, onDetalles, onEvidencia }: {
  m: ElemMeta; noz?: Boquilla; props: Propiedades | null; onCerrar: () => void; onIr: () => void; onAislar: () => void; onOcultar: () => void;
  onDetalles: () => void; onEvidencia: Props["onEvidencia"];
}) {
  const traza = trazabilidad(props);
  const conf = traza.length ? Math.min(...traza.map((t) => t.c ?? 1)) : null;
  const pc = conf != null ? Math.round(conf * 100) : null;
  const conPlano = traza.find((t) => t.doc && t.p != null);
  return (
    <div className="selcard vidrio" role="region" aria-label="Elemento seleccionado">
      <div className="cab">
        <div className="grow">
          <div className="nm">{noz?.mark ? `Boquilla ${noz.mark}` : m.name || m.tag || `#${m.id}`}</div>
          <div className="tp">{nombreTipo(m.type)}{noz?.service ? ` · ${noz.service}` : m.tag && m.name ? ` · ${m.tag}` : ""}</div>
        </div>
        <button className="ibtn sm" onClick={onCerrar} aria-label="Quitar selección"><Icon n="x" s={14} /></button>
      </div>
      {noz && (
        <div className="datos">
          <span><b>{noz.nps != null ? `${noz.nps}"` : "—"}</b><span>NPS</span></span>
          <span><b>{noz.rating ? `${noz.rating}#` : "—"}</b><span>clase</span></span>
          <span><b>{noz.orientation != null ? `${Math.round(noz.orientation)}°` : "—"}</b><span>orient.</span></span>
          <span><b>{noz.elevation != null ? mm(noz.elevation) : "—"}</b><span>elev., mm</span></span>
        </div>
      )}
      {traza.length > 0 && (
        <div className={cls("traza-min conf", pc != null && pc < 80 && "bajo", pc != null && pc < 50 && "malo")}>
          <span className="b"><span style={{ width: `${pc ?? 0}%` }} /></span>
          <span>{traza.length} dato{traza.length === 1 ? "" : "s"} del plano · mín. {pc} %</span>
          {conPlano && (
            <button className="btn sm ghost" style={{ height: 24, padding: "0 8px", fontSize: 11.5 }}
              onClick={() => onEvidencia(conPlano.doc!, conPlano.p!, conPlano.b || undefined, `${conPlano.path} = ${conPlano.v}${conPlano.u ? " " + conPlano.u : ""}`)}>
              Ver en el plano <Icon n="flecha" s={12} />
            </button>
          )}
        </div>
      )}
      <div className="acciones">
        <button className="btn sm" onClick={onIr}><Icon n="ajustar" s={14} /> Enfocar</button>
        <button className="btn sm" onClick={onAislar}><Icon n="aislar" s={14} /> Aislar</button>
        <button className="btn sm ghost" onClick={onOcultar}><Icon n="ojoNo" s={14} /> Ocultar</button>
        <span className="grow" />
        <button className="btn sm pri" onClick={onDetalles}>Detalles <Icon n="flecha" s={14} /></button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- inicio y biblioteca

// Misma lógica que el inicio de Planos: en el centro, las familias de equipos con los modelos 3D de cada equipo (o en
// qué paso está su IFC); a la derecha, abrir un .ifc local y lo que no es de ningún equipo del catálogo (muestras).

/** En qué punto está el IFC de un equipo, para cuando aún no hay modelo generado que abrir. */
function estado3D(cat: Catalogo, e: Equipo, generados: Modelo[]): string {
  const ult = generados[generados.length - 1];
  if (ult) return `${esBorrador(ult) ? "IFC en borrador" : "IFC generado"} · rev${ult.rev ?? "—"}`;
  const ga = planosDe(cat.documentos.filter((d) => d.tag === e.tag)).find((p) => p.tipo === "GA");
  if (!ga) return "sin GA en el sistema";
  const est = estadoPlano(cat, ga, e);
  if (est.siguiente) return est.siguiente;
  if (est.estado === "revision") return "GA por revisar";
  return "IFC aún no publicado";
}

const revDe = (m: Modelo) => (m.rev == null ? "" : String(m.rev));

function Inicio({ cat, modelos, onAbrir, onComparar, onLocal, onDescargar }: {
  cat: Catalogo | null; modelos: Modelo[]; onAbrir: (m: Modelo) => void; onComparar: (a: Modelo, b: Modelo) => void; onLocal: () => void;
  onDescargar: (m: Modelo) => void;
}) {
  const bajar = (ev: SyntheticEvent, m: Modelo) => { ev.preventDefault(); ev.stopPropagation(); onDescargar(m); };
  const familias = cat ? agrupar(cat.equipos) : [];
  const tags = new Set(cat?.equipos.map((e) => e.tag) ?? []);
  const sueltos = modelos.filter((m) => !m.tag || !tags.has(m.tag));
  // parejas original ↔ última revisión entre las muestras (V-101 revA ↔ revB…)
  const paresSueltos = [...new Set(sueltos.map((m) => m.tag).filter(Boolean))]
    .map((t) => revisionesDe(sueltos.find((m) => m.tag === t)!, sueltos))
    .filter((rs) => rs.length > 1);
  const n = (k: Modelo["kind"]) => modelos.filter((m) => m.kind === k).length;
  const delEquipo = (tag: string) => modelos.filter((m) => m.tag === tag && m.kind !== "MUESTRA" && m.kind !== "LOCAL");

  return (
    <div className="inicio-visor"><div className="inicio">
      <div className="planos-cab">
        <div className="grow">
          <h1 className="h1">Visor 3D</h1>
          <p className="eyebrow" style={{ marginTop: 12 }}>{n("REFERENCIA")} de referencia · {n("GENERADO")} generados{n("MUESTRA") > 0 ? ` · ${n("MUESTRA")} muestras` : ""}</p>
        </div>
        <button className="btn pri tip below" data-tip="O arrástralo a cualquier parte · se abre en local, no se sube" onClick={onLocal}>
          <Icon n="archivo" /> Abrir .ifc
        </button>
      </div>
      <div className="inicio-cuerpo">
        <div className="familias">
          {!cat && <div className="vacio card"><span className="spin" /> Leyendo el catálogo…</div>}
          {familias.map((f) => {
            const con3d = f.es.filter((e) => delEquipo(e.tag).length > 0).length;
            return (
              <section key={f.k} className="card familia">
                <div className="fam-cab">
                  <Silueta k={f.k} />
                  <div className="grow" style={{ minWidth: 0 }}>
                    <h2 className="h3">{f.nombre}</h2>
                    <div className="label" style={{ fontWeight: 400, marginTop: 4 }}>
                      {f.es.length} {f.es.length === 1 ? "equipo" : "equipos"} · {con3d} con modelo 3D
                    </div>
                    <div className="barra-est fam-barra" role="img" aria-label={`${con3d} de ${f.es.length} con modelo 3D`}>
                      {con3d > 0 && <span className="procesado" style={{ flexGrow: con3d }} />}
                      {f.es.length - con3d > 0 && <span className="vacia" style={{ flexGrow: f.es.length - con3d }} />}
                    </div>
                  </div>
                </div>
                <div className="fam-eqs">
                  {f.es.map((e) => {
                    const ms = delEquipo(e.tag);
                    const gen = ms.filter((m) => m.kind === "GENERADO").sort((a, b) => revDe(a).localeCompare(revDe(b), undefined, { numeric: true }));
                    const ref = ms.filter((m) => m.kind === "REFERENCIA");
                    return (
                      <div key={e.tag} className="fam-eq v3d">
                        <span className="t">{e.tag}</span>
                        <span className="s">{estado3D(cat!, e, gen)}</span>
                        <span className="grow" />
                        {gen.map((m) => (
                          <button key={m.id} className={cls("mbtn", esBorrador(m) && "draft")} onClick={() => onAbrir(m)}
                            title={esBorrador(m) ? `${m.file_name} · ${BORRADOR_TIP}` : `${m.file_name} · ${bytes(m.size_bytes)}`}>
                            <i className="kd GENERADO" />rev{m.rev ?? "—"}{esBorrador(m) && <span className="mbtn-sub">borrador</span>}
                          </button>
                        ))}
                        {ref.map((m) => (
                          <button key={m.id} className="mbtn" onClick={() => onAbrir(m)} title={`${m.file_name} · ${bytes(m.size_bytes)}`}>
                            <i className="kd REFERENCIA" />Referencia
                          </button>
                        ))}
                        {gen.length > 1 && (
                          <button className="mbtn ico tip" data-tip={`Superponer rev${gen[0].rev} y rev${gen[gen.length - 1].rev}`}
                            aria-label={`Comparar rev${gen[0].rev} con rev${gen[gen.length - 1].rev}`} onClick={() => onComparar(gen[0], gen[gen.length - 1])}>
                            <Icon n="comparar" s={14} />
                          </button>
                        )}
                        {(gen.length > 0 || ref.length > 0) && (() => {
                          const m = gen[gen.length - 1] ?? ref[0];   // el más reciente: el último generado o la referencia
                          return (
                            <button className="mbtn ico tip" data-tip={`Descargar ${m.file_name}`} aria-label={`Descargar ${m.file_name}`}
                              onClick={(ev) => bajar(ev, m)}>
                              <Icon n="descargar" s={14} />
                            </button>
                          );
                        })()}
                        {ms.length === 0 && <span className="chip ghost">sin modelo</span>}
                      </div>
                    );
                  })}
                </div>
              </section>
            );
          })}
        </div>

        <aside className="lado">
          {/* abrir un .ifc local: el botón de arriba y soltarlo en cualquier parte del visor (no hace falta otra tarjeta) */}
          {sueltos.length > 0 && (
            <section className="card pendientes">
              <div className="pend-cab"><span className="h3" style={{ fontSize: 15 }}>Sin equipo en el catálogo</span><span className="contador">{sueltos.length}</span></div>
              <div className="pend-lista">
                {paresSueltos.map((rs) => (
                  <button key={`cmp-${rs[0].id}`} className="pend" onClick={() => onComparar(rs[0], rs[rs.length - 1])}>
                    <span className="l1">
                      <Icon n="comparar" s={14} />
                      <b>{rs[0].tag}</b><span className="tp">{corto(rs[0])} ↔ {corto(rs[rs.length - 1])}</span>
                      <span className="grow" />
                      <Icon n="flecha" s={14} />
                    </span>
                    <span className="l2">Superponer el original y la revisión</span>
                  </button>
                ))}
                {sueltos.map((m) => (
                  <button key={m.id} className="pend" onClick={() => onAbrir(m)}>
                    <span className="l1">
                      <i className={`kd ${m.kind}`} />
                      <b>{m.tag}</b>{m.rev != null && <span className="tp">rev{m.rev}</span>}
                      <span className="grow" />
                      <span className="pend-bajar tip" data-tip="Descargar IFC" role="button" tabIndex={0} aria-label={`Descargar ${m.file_name}`}
                        onClick={(ev) => bajar(ev, m)} onKeyDown={(ev) => { if (ev.key === "Enter" || ev.key === " ") bajar(ev, m); }}>
                        <Icon n="descargar" s={14} />
                      </span>
                      <Icon n="flecha" s={14} />
                    </span>
                    <span className="l2">{m.file_name} · {bytes(m.size_bytes)}</span>
                  </button>
                ))}
              </div>
            </section>
          )}
          <div className="leyenda-3d">
            <span title="IFC de referencia del cliente (documento REFERENCE_MODEL)"><i className="kd REFERENCIA" />Referencia</span>
            <span title="Generado por el motor IFC"><i className="kd GENERADO" />Generado</span>
            <span title={BORRADOR_TIP}><i className="kd GENERADO draft" />Borrador</span>
            {n("MUESTRA") > 0 && <span><i className="kd MUESTRA" />Muestra</span>}
          </div>
        </aside>
      </div>
    </div></div>
  );
}

function Biblioteca({ modelos, abiertos, onAbrir, onLocal, onClose }: { modelos: Modelo[]; abiertos: string[]; onAbrir: (m: Modelo) => void; onLocal: () => void; onClose: () => void }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="pop" style={{ position: "absolute", top: 48, left: 0, width: 360, zIndex: 20, padding: 8, maxHeight: 460, overflow: "auto" }}>
      {(["GENERADO", "REFERENCIA", "MUESTRA"] as const).map((k) => {
        const ms = modelos.filter((m) => m.kind === k);
        if (!ms.length) return null;
        return (
          <div key={k}>
            <div className="biblio-grupo">{KIND[k]}</div>
            {ms.map((m) => (
              <button key={m.id} className="btn ghost" style={{ width: "100%", justifyContent: "flex-start", borderRadius: 12, height: 44 }} onClick={() => onAbrir(m)}>
                <span className="pest" style={{ padding: 0, height: "auto", background: "none" }}><span className={`k ${m.kind}`} /></span>
                <span style={{ color: "var(--fg)" }}>{m.tag}{m.rev != null ? ` · rev${m.rev}` : ""}</span>
                <Borrador m={m} />
                <span className="grow" />
                {abiertos.includes(m.id) ? <span className="chip mono">abierto</span> : <span className="mono faint" style={{ fontSize: 11.5 }}>{bytes(m.size_bytes)}</span>}
              </button>
            ))}
          </div>
        );
      })}
      <div style={{ borderTop: "1px solid var(--line-soft)", marginTop: 6, paddingTop: 6 }}>
        <button className="btn ghost" style={{ width: "100%", justifyContent: "flex-start", borderRadius: 12 }} onClick={onLocal}><Icon n="archivo" s={16} /> Abrir un .ifc de tu equipo…</button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- panel izquierdo

function Arbol({ info, sel, engine, onSel, onCambio }: { info: ModeloInfo; sel: number | null; engine: Engine | null; onSel: (id: number) => void; onCambio: () => void }) {
  const [abiertos, setAbiertos] = useState<Set<string>>(() => new Set(info.porTipo.length <= 3 ? info.porTipo.map(([t]) => t) : []));
  const [q, setQ] = useState("");
  const [mas, setMas] = useState<Record<string, number>>({});
  const meta = useMemo(() => new Map(info.elements.map((e) => [e.id, e])), [info]);
  const ql = q.toLowerCase();
  const filtra = (e: ElemMeta) => !ql || `${e.name} ${e.tag} ${e.objectType} ${e.type}`.toLowerCase().includes(ql);
  useEffect(() => {
    if (sel == null) return;
    const t = meta.get(sel)?.type;
    if (t && !abiertos.has(t)) setAbiertos((a) => new Set(a).add(t));
    setTimeout(() => document.querySelector(".arbol .e.on")?.scrollIntoView({ block: "nearest" }), 30);
  }, [sel]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <div className="arbol">
      <div className="search" style={{ margin: "4px 2px 8px" }}>
        <Icon n="buscar" s={15} />
        <input className="input" style={{ height: 34 }} placeholder="Filtrar por nombre o tag" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {info.porTipo.map(([tipo, ids]) => {
        const vis = ids.filter((id) => filtra(meta.get(id)!));
        if (!vis.length) return null;
        const open = abiertos.has(tipo) || !!ql;
        const todosOcultos = ids.every((id) => !engine?.esVisible(id));
        const lim = mas[tipo] || 150;
        return (
          <div key={tipo}>
            <div className="g" onClick={() => setAbiertos((a) => { const n = new Set(a); n.has(tipo) ? n.delete(tipo) : n.add(tipo); return n; })}>
              <span style={{ transform: open ? "none" : "rotate(-90deg)", transition: "transform .2s", display: "inline-grid" }}><Icon n="abajo" s={14} /></span>
              <span className="grow" style={{ fontWeight: 500 }}>{nombreTipo(tipo)}</span>
              <span className="n">{vis.length}</span>
              <button className={cls("ojo", todosOcultos && "off")} aria-label="Mostrar u ocultar la clase"
                onClick={(e) => { e.stopPropagation(); engine?.setTipoVisible(tipo, todosOcultos); onCambio(); }}>
                <Icon n={todosOcultos ? "ojoNo" : "ojo"} s={14} />
              </button>
            </div>
            {open && vis.slice(0, lim).map((id) => {
              const e = meta.get(id)!;
              const visible = engine?.esVisible(id) ?? true;
              return (
                <div key={id} className={cls("e", sel === id && "on")} onClick={() => onSel(id)} title={`${e.type} #${id}`}>
                  <span className="nm">{e.name || e.tag || `#${id}`}</span>
                  {e.tag && e.name && <span className="mono faint" style={{ fontSize: 10.5, maxWidth: 80, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", flex: "none" }}>{e.tag}</span>}
                  <button className={cls("ojo", !visible && "off")} aria-label="Mostrar u ocultar"
                    onClick={(ev) => { ev.stopPropagation(); engine?.setVisible(id, !visible); onCambio(); }}>
                    <Icon n={visible ? "ojo" : "ojoNo"} s={13} />
                  </button>
                </div>
              );
            })}
            {open && vis.length > lim && <button className="btn ghost sm" style={{ marginLeft: 22 }} onClick={() => setMas((m) => ({ ...m, [tipo]: lim + 300 }))}>ver {Math.min(300, vis.length - lim)} más</button>}
          </div>
        );
      })}
    </div>
  );
}

function TablaBoquillas({ noz, sel, onHover, onSel }: { noz: Boquilla[]; sel: number | null; onHover: (id: number | null) => void; onSel: (id: number) => void }) {
  const [hov, setHov] = useState<number | null>(null);
  const R = 78;
  const enCasco = noz.filter((n) => n.orientation != null && n.location !== "top_head" && n.location !== "bottom_head");
  const h = (id: number | null) => { setHov(id); onHover(id); };
  return (
    <div style={{ padding: "8px 0 16px" }}>
      <div style={{ display: "grid", placeItems: "center", padding: "6px 0 10px" }}>
        <svg width={2 * R + 60} height={2 * R + 44} viewBox={`${-R - 30} ${-R - 22} ${2 * R + 60} ${2 * R + 44}`} aria-label="Orientación de boquillas en planta">
          <circle r={R} fill="none" stroke="#0E0E10" strokeOpacity=".55" />
          <circle r={R * 0.55} fill="#F7F8FA" stroke="#E4E5E9" />
          {Array.from({ length: 24 }, (_, i) => i * 15).map((d) => {
            const a = (d * Math.PI) / 180, l = d % 90 === 0 ? 10 : d % 45 === 0 ? 7 : 4;
            return <line key={d} x1={R * Math.sin(a)} y1={-R * Math.cos(a)} x2={(R - l) * Math.sin(a)} y2={-(R - l) * Math.cos(a)} stroke="#0E0E10" strokeOpacity=".55" />;
          })}
          {[["0°", 0], ["90°", 90], ["180°", 180], ["270°", 270]].map(([t, d]) => {
            const a = ((d as number) * Math.PI) / 180;
            return <text key={t} x={(R + 15) * Math.sin(a)} y={-(R + 15) * Math.cos(a) + 4} textAnchor="middle" fontSize="10" fontFamily="Geist Mono" fill="#5F6068">{t}</text>;
          })}
          <path d={`M0 ${-R - 16} l4 8 h-8z`} fill="#C6EB2F" stroke="#0E0E10" strokeWidth="1" />
          {enCasco.map((n) => {
            const a = ((n.orientation as number) * Math.PI) / 180;
            const on = n.id === hov || n.id === sel;
            const r0 = R * 0.55, r1 = R;
            return (
              <g key={n.id} onMouseEnter={() => h(n.id)} onMouseLeave={() => h(null)} onClick={() => onSel(n.id)} style={{ cursor: "pointer" }}>
                <line x1={r0 * Math.sin(a)} y1={-r0 * Math.cos(a)} x2={r1 * Math.sin(a)} y2={-r1 * Math.cos(a)} stroke={on ? "#0E0E10" : "#9A9BA2"} strokeWidth={on ? 2.2 : 1.2} />
                <circle cx={r1 * Math.sin(a)} cy={-r1 * Math.cos(a)} r={on ? 6 : 4.5} fill={on ? "#C6EB2F" : "#fff"} stroke="#0E0E10" strokeWidth="1.2" />
                {on && <text x={(r0 - 12) * Math.sin(a)} y={-(r0 - 12) * Math.cos(a) + 4} textAnchor="middle" fontSize="10.5" fontWeight="600" fontFamily="Geist Mono">{n.mark}</text>}
              </g>
            );
          })}
          <text y="4" textAnchor="middle" fontSize="10" fill="#7A7B83" fontFamily="Geist">planta</text>
        </svg>
      </div>
      <table className="tabla compacta">
        <thead><tr><th>Marca</th><th className="num">NPS</th><th>Clase</th><th className="num">Orient.</th><th className="num">Elev.</th></tr></thead>
        <tbody>
          {noz.map((n) => (
            <tr key={n.id} className={cls("click", (n.id === sel || n.id === hov) && "on")} onMouseEnter={() => h(n.id)} onMouseLeave={() => h(null)} onClick={() => onSel(n.id)} title={n.service || ""}>
              <td><b className="mono">{n.mark}</b><div className="faint" style={{ fontSize: 10.5, maxWidth: 92, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{n.service || n.location || ""}</div></td>
              <td className="num">{n.nps != null ? `${n.nps}"` : "—"}</td>
              <td className="mono" style={{ fontSize: 11 }}>{n.rating ? `${n.rating}#` : "—"}{n.facing ? <div className="faint">{n.facing}</div> : null}</td>
              <td className="num">{n.orientation != null ? `${Math.round(n.orientation)}°` : "—"}</td>
              <td className="num">{n.elevation != null ? mm(n.elevation) : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ---------------------------------------------------------------- panel derecho

interface CampoTraza { path: string; v: unknown; u: string | null; c: number | null; doc: string | null; p: number | null; b: number[] | null; m: string | null; s: string | null }

function trazabilidad(props: Propiedades | null): CampoTraza[] {
  const ps = props?.psets.find((p) => p.name === "GA2M_Traceability");
  const raw = ps?.props.find(([k]) => k === "Fields")?.[1];
  if (!raw) return [];
  try {
    const j = JSON.parse(raw);
    return Object.entries(j).map(([path, f]: [string, any]) => ({
      path, v: f.v, u: f.u ?? null, c: f.c ?? null, doc: f.doc ?? null, p: f.p ?? null, b: f.b?.[0] ?? null, m: f.m ?? null, s: f.s ?? null,
    }));
  } catch {
    return [];
  }
}

function PanelElemento({ m, props, onEvidencia, onAislar, onOcultar, onIr }: {
  m: ElemMeta; props: Propiedades | null; onEvidencia: Props["onEvidencia"]; onAislar: () => void; onOcultar: () => void; onIr: () => void;
}) {
  const toast = useToast();
  const [abiertos, setAbiertos] = useState<Set<string>>(new Set(["Atributos"]));
  const traza = trazabilidad(props);
  const conf = traza.length ? Math.min(...traza.map((t) => t.c ?? 1)) : null;
  const sec = (nombre: string, filas: [string, string][], extra?: ReactNode) => {
    const open = abiertos.has(nombre);
    return (
      <div className="pset" key={nombre}>
        <div className="t" onClick={() => setAbiertos((a) => { const n = new Set(a); n.has(nombre) ? n.delete(nombre) : n.add(nombre); return n; })}>
          <span style={{ transform: open ? "none" : "rotate(-90deg)", display: "inline-grid", transition: "transform .2s" }}><Icon n="abajo" s={12} /></span>
          <span className="grow">{nombre}</span><span className="faint">{filas.length}</span>
        </div>
        {open && filas.map(([k, v], i) => <div className="kv" key={k + i}><span title={k}>{k}</span><span>{v.length > 160 ? v.slice(0, 160) + "…" : v}</span></div>)}
        {open && extra}
      </div>
    );
  };
  return (
    <div className="props">
      <div style={{ padding: "12px 0 10px" }}>
        <div className="h3" style={{ fontSize: 18, wordBreak: "break-word" }}>{m.name || m.tag || `#${m.id}`}</div>
        <div className="row" style={{ marginTop: 8, flexWrap: "wrap", gap: 6 }}>
          <span className="chip mono">{m.type}</span>
          {m.objectType && <span className="chip mono ghost">{m.objectType}</span>}
          {m.tag && <span className="chip mono ghost">{m.tag}</span>}
        </div>
        {m.globalId && (
          <button className="btn ghost sm mono" style={{ marginTop: 8, paddingLeft: 0, fontSize: 11.5 }} onClick={() => { navigator.clipboard?.writeText(m.globalId!); toast({ text: "GlobalId copiado" }); }}>
            <Icon n="copiar" s={13} /> {m.globalId}
          </button>
        )}
        <div className="row" style={{ marginTop: 8, gap: 6 }}>
          <button className="btn sm" onClick={onIr}><Icon n="ajustar" s={14} /> Enfocar</button>
          <button className="btn sm" onClick={onAislar}><Icon n="aislar" s={14} /> Aislar</button>
          <button className="btn sm ghost" onClick={onOcultar}><Icon n="ojoNo" s={14} /> Ocultar</button>
        </div>
      </div>

      {traza.length > 0 && (
        <div className="traza">
          <div className="tc"><i /><span className="grow">Trazabilidad al plano</span>{conf != null && <span className="mono" style={{ fontSize: 11.5, color: "#b9bac0" }}>mín. {Math.round(conf * 100)} %</span>}</div>
          {traza.map((t) => {
            const pc = t.c != null ? Math.round(t.c * 100) : null;
            return (
              <div className="f" key={t.path}>
                <span className="p">{t.path}</span>
                <span className="v">{typeof t.v === "number" ? mm(t.v, Number.isInteger(t.v) ? 0 : 1) : String(t.v)}{t.u ? ` ${t.u}` : ""}</span>
                <div className={cls("conf", pc != null && pc < 80 && "bajo", pc != null && pc < 50 && "malo")}>
                  <span className="b"><span style={{ width: `${pc ?? 0}%` }} /></span>
                  <span>{pc != null ? `${pc} %` : "—"}</span>
                  <span className="faint">· {t.m || "?"}{t.s ? ` · ${t.s}` : ""}</span>
                  {t.doc && t.p != null && (
                    <button className="btn sm ghost" style={{ height: 24, padding: "0 8px", fontSize: 11.5 }} onClick={() => onEvidencia(t.doc!, t.p!, t.b || undefined, `${t.path} = ${t.v}${t.u ? " " + t.u : ""}`)}>
                      Ver en el plano <Icon n="flecha" s={12} />
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {!props && <div className="row muted" style={{ padding: "12px 0" }}><span className="spin" /> Leyendo propiedades…</div>}
      {props && sec("Atributos", props.attrs)}
      {props?.psets.map((p) => sec(p.name, p.props))}
    </div>
  );
}

function ResumenModelo({ info, modelo, onDescargar }: { info: ModeloInfo; modelo: Modelo; onDescargar: () => void }) {
  const filas: [string, string][] = [
    ["Fichero", modelo.file_name],
    ["Origen", KIND[modelo.kind]],
    ...(modelo.kind === "GENERADO" && modelo.status
      ? [["Estado", esBorrador(modelo) ? "Borrador (DRAFT) · sin publicar" : modelo.publicado ? `${modelo.status} · publicado` : modelo.status] as [string, string]]
      : []),
    ["Esquema", info.schema],
    ["Proyecto", info.project || "—"],
    ["Unidad de longitud", info.lengthUnit],
    ["Elementos con geometría", info.elements.length.toLocaleString("es-ES")],
    ["Triángulos", Math.round(info.triangles).toLocaleString("es-ES")],
    ["Altura total", `${mm(info.sizeMm.z)} mm`],
    ["Huella en planta", `${mm(info.sizeMm.x)} × ${mm(info.sizeMm.y)} mm`],
    ["Boquillas", info.nozzles.length ? String(info.nozzles.length) : "—"],
    ["Tamaño", bytes(modelo.size_bytes)],
  ];
  return (
    <div className="props">
      <div style={{ padding: "12px 0 6px" }}>
        <div className="eyebrow">{KIND[modelo.kind]}</div>
        <div className="h2" style={{ marginTop: 4 }}>{modelo.tag}</div>
        {esBorrador(modelo) && <p className="label" style={{ fontWeight: 400, marginTop: 6, color: "var(--amber-ink)" }}>{BORRADOR_TIP}.</p>}
        <button className="btn sm pri" style={{ marginTop: 10 }} onClick={onDescargar}><Icon n="descargar" s={14} /> Descargar IFC</button>
      </div>
      <div className="pset">{filas.map(([k, v]) => <div className="kv" key={k}><span>{k}</span><span>{v}</span></div>)}</div>
      <div className="pset">
        <div className="t">Clases IFC</div>
        {info.porTipo.slice(0, 10).map(([t, ids]) => <div className="kv" key={t}><span>{nombreTipo(t)}</span><span>{ids.length}</span></div>)}
      </div>
      <div className="pset">
        <div className="t"><Icon n="teclado" s={13} /> Atajos</div>
        <div style={{ display: "grid", gridTemplateColumns: "auto 1fr auto 1fr", gap: "6px 8px", alignItems: "center", fontSize: 12.5 }}>
          {ATAJOS.map(([k, l]) => <Fragment key={k}><span className="kbd">{k}</span><span className="muted">{l}</span></Fragment>)}
        </div>
      </div>
      <p className="faint" style={{ fontSize: 12, marginTop: 14 }}>Clic: seleccionar · doble clic: acercar · clic central en una pestaña: cerrarla.</p>
    </div>
  );
}

/**
 * Superponer dos modelos, como en el visor de planos: A es la base (el original) y B la revisión. «Superponer» pinta
 * las diferencias (rojo: solo en A, verde: solo en B, ámbar: cambia); «A» y «B» enseñan cada uno con sus colores y
 * «Parpadeo» los alterna. Los títulos van en `title` y no en .tip porque el panel tiene scroll y los recortaría.
 */
function PanelCmp({ r, activo, con, base, carga, mismoEquipo, otrasPestanas, vista, parpadeo, blinkB, comunes, focoI,
  onElegir, onInvertir, onVista, onParpadeo, onComunes, onItem, onSiguiente, onFin }: {
  r: ResumenCmp | null; activo: Modelo; con: Modelo | null; base: "activo" | "otro"; carga?: Carga;
  mismoEquipo: Modelo[]; otrasPestanas: Modelo[]; vista: VistaCmp; parpadeo: boolean; blinkB: boolean; comunes: boolean; focoI: number;
  onElegir: (m: Modelo | null) => void; onInvertir: () => void; onVista: (v: VistaCmp) => void; onParpadeo: () => void;
  onComunes: () => void; onItem: (it: ItemCmp, i: number) => void; onSiguiente: () => void; onFin: () => void;
}) {
  const activoEsA = base === "activo";
  const mA = activoEsA ? activo : con, mB = activoEsA ? con : activo;
  // nombres cortos («rev1», «Referencia»); si coinciden (dos modelos sin revisión) se usa la etiqueta completa
  const iguales = !!mA && !!mB && corto(mA) === corto(mB);
  const na = mA ? (iguales ? mA.label : corto(mA)) : "A", nb = mB ? (iguales ? mB.label : corto(mB)) : "B";
  const todos = [...mismoEquipo, ...otrasPestanas];
  const n = r ? Math.min(r.lista.length, 200) : 0;
  useEffect(() => { document.querySelector(".cmp-res .cl.on")?.scrollIntoView({ block: "nearest" }); }, [focoI]);

  const selector = (
    <select className="btn sm cmp-select" value={con?.id ?? ""} aria-label="Modelo que se superpone"
      onChange={(ev) => { const id = ev.target.value; ev.currentTarget.blur(); onElegir(todos.find((m) => m.id === id) ?? null); }}>
      <option value="">elige con qué superponer…</option>
      {mismoEquipo.length > 0 && (
        <optgroup label={`${activo.tag} · mismo equipo`}>{mismoEquipo.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}</optgroup>
      )}
      {otrasPestanas.length > 0 && (
        <optgroup label="Otras pestañas abiertas">{otrasPestanas.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}</optgroup>
      )}
    </select>
  );
  const fila = (letra: "A" | "B", m: Modelo | null, nota: string, extra?: ReactNode) => (
    <div className="cmp-fila">
      <span className={`cmp-letra ${letra}`} title={nota}>{letra}</span>
      {m === activo
        ? <span className="cmp-mod" title={m.file_name}><b>{m.label}</b><span className="faint">pestaña activa</span></span>
        : selector}
      {extra}
    </div>
  );
  const dim = (k: "z" | "x" | "y", l: string) => {
    if (!r) return null;
    const d = r.dimsB[k] - r.dimsA[k];
    return <div className="kv" key={k}><span>{l}</span><span>{mm(r.dimsA[k])} → {mm(r.dimsB[k])} <b style={{ color: Math.abs(d) < 2 ? "var(--dim)" : "var(--fg)" }}>{d >= 0 ? "+" : ""}{mm(d)}</b></span></div>;
  };
  const color = { mod: "var(--amber)", mov: "#F1D38A", add: "var(--green)", del: "var(--red)" };
  const total = r ? r.iguales + r.mod + r.mov + r.add + r.del : 0;
  const pct = r && total ? ((r.mod + r.mov + r.add + r.del) / total) * 100 : 0;

  return (
    <div className="card cmp-res pop" role="region" aria-label="Superponer revisiones">
      <div className="cab2">
        <Icon n="comparar" s={15} />
        <b className="grow" style={{ fontSize: 13.5 }}>Superponer revisiones</b>
        <button className="ibtn sm" onClick={onFin} aria-label="Terminar comparación" title="Terminar (Esc)"><Icon n="x" s={14} /></button>
      </div>

      <div className="cmp-sel">
        {fila("A", mA, "A: la base, el original")}
        {fila("B", mB, "B: la revisión que se le superpone", (
          <button className="ibtn sm" disabled={!con} onClick={onInvertir} aria-label="Intercambiar A y B" title="Intercambiar A y B">
            <span style={{ display: "inline-grid", transform: "rotate(90deg)" }}><Icon n="comparar" s={14} /></span>
          </button>
        ))}
        {!con && (
          <p className="faint cmp-nota">
            {mismoEquipo.length ? "Elige el original o una revisión del mismo equipo: los dos modelos se ponen en la misma escena."
              : otrasPestanas.length ? `No hay otras revisiones de ${activo.tag || "este modelo"}: puedes superponerle otra pestaña abierta.`
              : `No hay otro modelo de ${activo.tag || "este equipo"}. Abre otro .ifc en una pestaña para superponerlo.`}
          </p>
        )}
        {con && !r && (carga?.error
          ? <div className="aviso err"><Icon n="alerta" s={15} /> No se pudo cargar: {carga.error}</div>
          : (
            <div className="cmp-carga">
              <span className="muted"><span className="spin" style={{ width: 12, height: 12 }} /> {carga?.fase || "Preparando"} {con.label}… <span className="mono">{Math.round((carga?.f ?? 0) * 100)} %</span></span>
              <div className="barra"><span style={{ width: `${Math.max(3, (carga?.f ?? 0) * 100)}%` }} /></div>
            </div>
          ))}
      </div>

      {r && (
        <>
          <div className="cmp-modos">
            <div className="seg sm cmp-vistas" role="group" aria-label="Qué se ve">
              <button aria-pressed={vista === "sup" && !parpadeo} onClick={() => onVista("sup")}>Superponer</button>
              <button aria-pressed={vista === "a" && !parpadeo} className={cls(parpadeo && !blinkB && "vivo")} onClick={() => onVista("a")} title={`Solo ${mA?.label}`}>{na}</button>
              <button aria-pressed={vista === "b" && !parpadeo} className={cls(parpadeo && blinkB && "vivo")} onClick={() => onVista("b")} title={`Solo ${mB?.label}`}>{nb}</button>
              <button aria-pressed={parpadeo} onClick={onParpadeo} title="Alternar A y B cada 0,7 s">Parpadeo</button>
            </div>
          </div>
          <div className="cmp-ley">
            <span className="chip" title={`Solo en ${na}: no está en ${nb}`}><span className="sw" style={{ background: "var(--red)" }} />{r.del} {pl(r.del, "eliminado")}</span>
            <span className="chip" title={`Solo en ${nb}: no estaba en ${na}`}><span className="sw" style={{ background: "var(--green)" }} />{r.add} {pl(r.add, "nuevo")}</span>
            <span className="chip" title={`Cambia la forma o el tamaño: en rojo translúcido cómo era en ${na}, en ámbar cómo queda en ${nb}`}><span className="sw" style={{ background: "var(--amber)" }} />{r.mod} {pl(r.mod, "modificado")}</span>
            <span className="chip" title="Misma forma en otra posición: suele arrastrarlo otro cambio"><span className="sw" style={{ background: "#F1D38A" }} />{r.mov} {pl(r.mov, "desplazado")}</span>
            <button className="chip ghost cmp-comunes" aria-pressed={!comunes} onClick={onComunes} title={comunes ? "Ocultar lo que no cambia y ver solo las diferencias" : "Volver a mostrar lo que no cambia"}>
              <span className="sw" style={{ background: "#E4E5E9" }} />{r.iguales} {r.iguales === 1 ? "igual" : "iguales"} <Icon n={comunes ? "ojo" : "ojoNo"} s={12} />
            </button>
            <span className="chip ghost mono" title="Elementos que no son iguales en A y en B">{pct.toFixed(1).replace(".", ",")} % cambia</span>
          </div>
          <div className="cmp-sig">
            <button className="btn sm pri" disabled={!n} onClick={onSiguiente}>
              <Icon n="delta" s={14} /> Siguiente cambio <span className="mono" style={{ color: "#b9bac0" }}>{focoI >= 0 ? focoI + 1 : "–"}/{n}</span>
            </button>
            <span className="kbd" title="N: siguiente · Mayús+N: anterior">N</span>
          </div>
          {r.movComun != null && (
            <div className="aviso info" style={{ margin: "0 14px 8px" }}>
              <Icon n="delta" s={15} />
              <span>{r.mov} elementos se desplazan lo mismo ({mm(r.movComun)} mm): es un único cambio que los arrastra, no {r.mov} cambios.</span>
            </div>
          )}
          <div className="props" style={{ paddingTop: 0 }}>
            <div className="pset">
              <div className="t">Envolvente (mm), {na} → {nb}{r.modo === "centro" ? " · alineado por la base" : ""}</div>
              {dim("z", "Altura")}{dim("x", "Planta X")}{dim("y", "Planta Y")}
            </div>
          </div>
          {r.lista.slice(0, 200).map((it, i) => (
            <div key={it.key} className={cls("cl", i === focoI && "on")} onClick={() => onItem(it, i)}>
              <span className="sw" style={{ background: color[it.clase] }} />
              <span className="grow" style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={it.nombre}>{it.nombre}</span>
              {it.dMm != null && it.dMm >= 1 && <span className="mono faint" style={{ fontSize: 11, flex: "none" }}>{mm(it.dMm)} mm</span>}
            </div>
          ))}
          {r.lista.length > 200 && <div className="faint" style={{ padding: "8px 14px", fontSize: 12 }}>y {r.lista.length - 200} cambios más</div>}
          {r.lista.length === 0 && <div className="vacio" style={{ padding: 20 }}>Geometría idéntica (tolerancia 2 mm)</div>}
        </>
      )}
    </div>
  );
}
