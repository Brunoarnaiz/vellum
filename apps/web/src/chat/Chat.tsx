// Datum, el asistente de planos, con la terminal de LITS como modelo: ventana flotante que se arrastra y se redimensiona, o
// pantalla dividida; conversaciones pasadas de datum_sessions; selector de modelo; y el razonamiento, las skills y
// las herramientas de cada turno a la vista. Eventos y endpoints: docs/chat/README.md §14.
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type DragEvent, type KeyboardEvent } from "react";
import { Icon } from "../icons";
import { cls } from "../util";
import { ArchivoHtml } from "./ArchivoHtml";
import { Markdown } from "./Markdown";
import { Sesiones, etiquetaModelo, haceUtc, opcionModelo } from "./Sesiones";
import { ASAS, useVentana } from "./Ventana";
import { aplicar, cortarTurno, fmtArgs, repintar, uid, type AdjuntoChip, type Linea, type LineaTool, type MensajeGuardado, type Pensamiento } from "./eventos";
import {
  borrarAdjunto, chatStream, datumDisponible, listChatModels, listChatSessions, listChatTools, loadChatSession, subirAdjunto,
  type AdjuntoMeta, type ChatEvent, type ChatModelOption, type ChatSessionSummary, type ChatToolRow,
} from "./sse";

export type ChatContexto = { tag?: string; rev?: number | string | null; doc_id?: string | null; pagina?: number | null };

type Props = {
  open: boolean;
  onClose: () => void;
  contexto: ChatContexto | null;
  onEvidencia: (docId: string, page: number, bbox?: number[], etiqueta?: string) => void;
  /** registrar_documento dio de alta un PDF en documents: el dashboard relee el catálogo. */
  onDocumento?: () => void;
};

/** Un PDF en la entrada: subiendo (progreso), listo (meta del servidor) o con error. */
type Pendiente = { key: string; nombre: string; size: number; progreso: number; meta?: AdjuntoMeta; error?: string; cancelar?: () => void };

const MODELOS_POR_DEFECTO: ChatModelOption[] = [
  { id: "claude-haiku-5-5", label: "Haiku 5.5", nota: "Rápido · búsquedas puntuales de valores" },
  { id: "claude-sonnet-5-5", label: "Sonnet 5.5", nota: "Equilibrado · consultas técnicas diarias" },
  { id: "claude-opus-5-5", label: "Opus 5.5", nota: "Razonamiento profundo · comparativas y modificaciones" },
];
const MOTIVO: Record<string, string> = {
  historial: "ya activa en la conversación", disparador: "por lo que tienes abierto", parecido: "por parecido con la pregunta",
  cargada: "la pidió el modelo", "con la herramienta": "llega con su herramienta", automática: "elegida al empezar",
  adjunto: "has adjuntado un PDF",
};

const leer = (k: string) => { try { return localStorage.getItem(k); } catch { return null; } };
const guardar = (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* sin almacenamiento */ } };
const num = (n: number) => n.toLocaleString("es-ES");
const megas = (b: number) => `${(b / 1024 / 1024).toFixed(1).replace(".", ",")} MB`;
const conFicheros = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");
const dinero = (n: number) => `${n < 0.01 ? n.toFixed(4) : n.toFixed(3)}\u00a0$`.replace(".", ",");

export function Chat({ open, onClose, contexto, onEvidencia, onDocumento }: Props) {
  const v = useVentana(open);
  const [lineas, setLineas] = useState<Linea[]>([]);
  const [entrada, setEntrada] = useState("");
  const [sesion, setSesion] = useState<{ id: string; title?: string } | null>(null);
  const [vista, setVista] = useState<"conversacion" | "sesiones">("conversacion");
  const [sesiones, setSesiones] = useState<ChatSessionSummary[]>([]);
  const [estadoSes, setEstadoSes] = useState<{ estado: "cargando" | "ok" | "error"; error?: string }>({ estado: "cargando" });
  const [modelos, setModelos] = useState<ChatModelOption[]>(MODELOS_POR_DEFECTO);
  const [modelo, setModelo] = useState<string>(() => leer("vellum.chat.modelo") || MODELOS_POR_DEFECTO[0].id);
  const [menuModelo, setMenuModelo] = useState(false);
  const [plegar, setPlegar] = useState(() => leer("vellum.chat.plegar") === "1");
  const [catalogo, setCatalogo] = useState<ChatToolRow[]>([]);
  const [corriendo, setCorriendo] = useState(false);
  const [adjuntos, setAdjuntos] = useState<Pendiente[]>([]);
  const [arrastrando, setArrastrando] = useState(false);

  const abortRef = useRef<AbortController | null>(null);
  const turnoRef = useRef(0);          // cambia al empezar otra conversación: lo que llegue tarde del turno anterior se descarta
  const t0Ref = useRef(0);
  const modeloPaso = useRef<string | undefined>(undefined);   // el «done» no trae el modelo: sale del último «step»
  const plegarRef = useRef(plegar);
  const outRef = useRef<HTMLDivElement>(null);
  const pegado = useRef(true);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const ventanaRef = useRef<HTMLDivElement>(null);
  const cargado = useRef(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const quitados = useRef(new Set<string>());   // chips quitados mientras subían: al terminar se borran del servidor
  const onDocumentoRef = useRef(onDocumento);
  useEffect(() => { onDocumentoRef.current = onDocumento; }, [onDocumento]);

  useEffect(() => { plegarRef.current = plegar; guardar("vellum.chat.plegar", plegar ? "1" : "0"); }, [plegar]);
  useEffect(() => guardar("vellum.chat.modelo", modelo), [modelo]);

  const leerSesiones = useCallback(() => {
    setEstadoSes((e) => ({ estado: e.estado === "ok" ? "ok" : "cargando" }));
    listChatSessions()
      .then((s) => { setSesiones(s); setEstadoSes({ estado: "ok" }); })
      .catch((e) => setEstadoSes({ estado: "error", error: String((e as Error).message || e) }));
  }, []);

  // al abrir por primera vez: modelos, catálogo y sesiones
  useEffect(() => {
    if (!open || !datumDisponible) return;
    if (!cargado.current) {
      cargado.current = true;
      listChatModels().then((r) => {
        if (r.modelos?.length) {
          setModelos(r.modelos);
          setModelo((m) => (r.modelos.some((x) => x.id === m) ? m : r.default || r.modelos[0].id));
        }
      }).catch(() => {});
      listChatTools().then(setCatalogo).catch(() => {});
    }
    leerSesiones();
    setTimeout(() => inputRef.current?.focus(), 60);
  }, [open, leerSesiones]);

  // la salida baja sola mientras llega texto, salvo que hayas subido a leer algo
  useLayoutEffect(() => {
    const el = outRef.current;
    if (el && pegado.current) el.scrollTop = el.scrollHeight;
  }, [lineas, vista]);

  // la entrada crece con el texto
  useLayoutEffect(() => {
    const t = inputRef.current;
    if (!t) return;
    t.style.height = "auto";
    t.style.height = `${Math.min(t.scrollHeight, Math.round(window.innerHeight * 0.3))}px`;
  }, [entrada]);

  // PDF para el asistente (clip, arrastrar o pegar): se suben ya al servidor, sin registrar; van con la próxima pregunta
  const adjuntar = useCallback((files: File[]) => {
    for (const f of files) {
      const key = uid("adj");
      if (!(f.name.toLowerCase().endsWith(".pdf") || f.type === "application/pdf")) {
        setAdjuntos((as) => [...as, { key, nombre: f.name, size: f.size, progreso: 0, error: "solo PDF" }]);
        continue;
      }
      const { promesa, cancelar } = subirAdjunto(f, (p) => setAdjuntos((as) => as.map((a) => (a.key === key ? { ...a, progreso: p } : a))));
      setAdjuntos((as) => [...as, { key, nombre: f.name, size: f.size, progreso: 0, cancelar }]);
      promesa
        .then((meta) => {
          if (quitados.current.has(key)) { borrarAdjunto(meta.adjunto_id); return; }
          setAdjuntos((as) => as.map((a) => (a.key === key ? { ...a, meta, progreso: 1, cancelar: undefined } : a)));
        })
        .catch((e) => {
          if ((e as Error).name === "AbortError") return;
          setAdjuntos((as) => as.map((a) => (a.key === key ? { ...a, error: String((e as Error).message || e), cancelar: undefined } : a)));
        });
    }
    setTimeout(() => inputRef.current?.focus(), 30);
  }, []);

  const quitar = (key: string) => {
    const a = adjuntos.find((x) => x.key === key);
    quitados.current.add(key);
    a?.cancelar?.();
    if (a?.meta) borrarAdjunto(a.meta.adjunto_id);
    setAdjuntos((as) => as.filter((x) => x.key !== key));
  };

  const nueva = useCallback(() => {
    turnoRef.current++;
    abortRef.current?.abort();
    setSesion(null);
    setLineas([]);
    setVista("conversacion");
    pegado.current = true;
    setTimeout(() => inputRef.current?.focus(), 40);
  }, []);

  const abrirSesion = useCallback(async (id: string) => {
    const mio = ++turnoRef.current;
    abortRef.current?.abort();
    setVista("conversacion");
    pegado.current = true;
    const s = sesiones.find((x) => x.id === id);
    setSesion({ id, title: s?.title });
    setLineas([{ id: uid("sys"), kind: "compact", mode: "cargando", tokensBefore: 0, tokensAfter: 0, turns: 0 }]);
    try {
      const data = await loadChatSession(id);
      if (turnoRef.current !== mio) return;   // mientras tanto se abrió otra, se empezó una nueva o se preguntó algo
      setLineas(repintar((data.messages || []) as MensajeGuardado[]).map((l) => (l.kind === "thinking" ? { ...l, abierto: !plegarRef.current } : l)));
      const m = (data.messages || []).filter((x) => x.role === "assistant" && x.model).pop()?.model ?? s?.model;
      const op = opcionModelo(m, modelos);
      if (op) setModelo(op.id);
    } catch (e) {
      if (turnoRef.current !== mio) return;
      setLineas([{ id: uid("err"), kind: "error", message: `No se pudo abrir la conversación: ${String((e as Error).message || e)}` }]);
    }
  }, [sesiones, modelos]);

  const alEvento = useCallback((ev: ChatEvent) => {
    // (los eventos solo llegan mientras el turno sigue abierto: al parar se corta el stream)
    if (ev.type === "session") {
      if (typeof ev.id === "string") setSesion({ id: ev.id, title: typeof ev.title === "string" ? ev.title : undefined });
      return;
    }
    if (ev.type === "step" && typeof ev.model === "string") modeloPaso.current = ev.model;
    if (ev.type === "tool_result" && ev.name === "registrar_documento" && ev.ok && ev.estado === "RESUELTO") onDocumentoRef.current?.();
    const e = ev.type === "done" && !ev.model && modeloPaso.current ? { ...ev, model: modeloPaso.current } : ev;
    setLineas((ls) => aplicar(ls, e, performance.now(), plegarRef.current, t0Ref.current));
  }, []);

  const enviar = useCallback(async (texto?: string, permitir?: string) => {
    const desdeEntrada = texto === undefined;   // los adjuntos solo salen con lo escrito (no con sugerencias ni botones)
    if (desdeEntrada && adjuntos.some((a) => !a.meta && !a.error)) return;   // aún subiendo
    const listos = desdeEntrada ? adjuntos.filter((a): a is Pendiente & { meta: AdjuntoMeta } => !!a.meta) : [];
    let msg = (texto ?? entrada).trim();
    if (!msg && listos.length) msg = listos.length === 1 ? "Registra el PDF adjunto." : "Registra los PDF adjuntos.";
    if (!msg || corriendo) return;
    if (desdeEntrada) { setEntrada(""); setAdjuntos([]); }
    const chips: AdjuntoChip[] = listos.map((a) => ({ nombre: a.meta.file_name, paginas: a.meta.page_count, mb: megas(a.meta.size) }));
    const mio = ++turnoRef.current;
    setVista("conversacion");
    setMenuModelo(false);
    setCorriendo(true);
    pegado.current = true;
    t0Ref.current = performance.now();
    modeloPaso.current = undefined;
    const ctx = contexto?.tag
      ? `${contexto.tag}${contexto.rev != null ? ` · rev ${contexto.rev}` : ""}${contexto.pagina ? ` · p${contexto.pagina}` : ""}`
      : undefined;
    setLineas((ls) => [
      ...ls.map((l) => (permitir && l.kind === "permiso" && l.planId === permitir ? { ...l, enviado: true } : l)),
      { id: uid("u"), kind: "user", text: msg, ctx, ...(chips.length ? { adjuntos: chips } : {}) },
    ]);
    const ac = new AbortController();
    abortRef.current = ac;
    try {
      await chatStream({
        mensaje: msg, sesion: sesion?.id ?? null, contexto: contexto?.tag ? contexto : null, modelo, permitir: permitir ?? null,
        adjuntos: listos.length ? listos.map((a) => a.meta.adjunto_id) : null,
      }, alEvento, ac.signal);
    } catch (e) {
      const parado = (e as Error).name === "AbortError";
      if (turnoRef.current === mio)
        setLineas((ls) => [
          ...cortarTurno(ls, performance.now(), plegarRef.current, parado ? "sin respuesta: turno parado" : "sin respuesta: se cortó la conexión"),
          { id: uid("err"), kind: "error", message: parado ? "Turno parado." : String((e as Error).message || e) },
        ]);
    } finally {
      abortRef.current = null;
      setCorriendo(false);
      leerSesiones();
    }
  }, [entrada, adjuntos, corriendo, contexto, sesion, modelo, alEvento, leerSesiones]);

  // Las teclas pulsadas dentro de la ventana se quedan en ella: si no, escribir «f», «+», «p», flechas o Esc en una
  // pregunta llegaba a los atajos del visor PDF, del visor 3D o de los modales que hay debajo (escuchan en window).
  // Solo salen Ctrl/Cmd K y J (paleta y abrir/cerrar el asistente). Esc: para el turno; si no hay turno, cierra el menú
  // del modelo o la lista de sesiones.
  const onTeclaVentana = (e: KeyboardEvent<HTMLDivElement>) => {
    const atajo = (e.ctrlKey || e.metaKey) && ["k", "j"].includes(e.key.toLowerCase());
    if (!atajo) e.stopPropagation();
    if (e.key !== "Escape") return;
    if (corriendo && abortRef.current) { e.preventDefault(); abortRef.current.abort(); }
    else if (menuModelo) setMenuModelo(false);
    else if (vista === "sesiones") setVista("conversacion");
  };

  const onTecla = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); enviar(); }
  };

  const alternar = (id: string) =>
    setLineas((ls) => ls.map((l) => (l.id === id && l.kind === "thinking" ? { ...l, abierto: !l.abierto } : l)));
  const cambiarPlegar = () => {
    const nuevo = !plegar;
    setPlegar(nuevo);
    setLineas((ls) => ls.map((l) => (l.kind === "thinking" && !l.vivo ? { ...l, abierto: !nuevo } : l)));
  };

  const skills = useMemo(() => catalogo.filter((c) => c.kind === "skill"), [catalogo]);
  const herramientas = useMemo(() => catalogo.filter((c) => c.kind === "tool"), [catalogo]);
  const describir = useCallback((nombre: string) => catalogo.find((c) => c.name === nombre)?.description, [catalogo]);
  const resumen = useMemo(() => {
    const metas = lineas.filter((l): l is Extract<Linea, { kind: "meta" }> => l.kind === "meta");
    return { preguntas: lineas.filter((l) => l.kind === "user").length, coste: metas.reduce((s, m) => s + m.costUsd, 0) };
  }, [lineas]);

  if (!open) return null;

  const ultima = lineas[lineas.length - 1];
  const esperando = corriendo && !(ultima?.kind === "text" || (ultima?.kind === "thinking" && ultima.vivo));
  const ctxTexto = contexto?.tag
    ? `${contexto.tag}${contexto.rev != null ? ` · rev ${contexto.rev}` : ""}${contexto.pagina ? ` · p${contexto.pagina}` : ""}`
    : null;
  const sugerencias = contexto?.tag
    ? [`Ficha técnica de ${contexto.tag}`, `¿Qué presión y temperatura de diseño tiene ${contexto.tag}?`, `Lista las boquillas de ${contexto.tag}`, `¿Qué cambia entre las revisiones de ${contexto.tag}?`]
    : ["¿Qué equipos hay cargados?", "¿Cuál es la presión de diseño de 30V07?", "Lista las boquillas de KX-C-0008", "¿Qué cambia entre rev1 y rev2 de 47T05?"];
  const etiqueta = etiquetaModelo(modelo, modelos);
  const subiendo = adjuntos.some((a) => !a.meta && !a.error);
  const hayListos = adjuntos.some((a) => a.meta);

  return (
    <div ref={ventanaRef} className={cls("asis", v.modo, v.moviendo && "moviendo")} style={v.estilo} role="dialog" aria-label="Datum" aria-busy={corriendo}
      onKeyDown={onTeclaVentana}
      onDragEnter={(e) => { if (conFicheros(e)) { e.preventDefault(); setArrastrando(true); } }}
      onDragOver={(e) => { if (conFicheros(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; } }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setArrastrando(false); }}
      onDrop={(e) => { if (!conFicheros(e)) return; e.preventDefault(); e.stopPropagation(); setArrastrando(false); adjuntar(Array.from(e.dataTransfer.files)); }}>
      {arrastrando && <div className="as-drop"><Icon n="clip" s={22} /><b>Suelta el PDF</b><span>Datum lo registra como plano o revisión cuando pulses «Registrar»</span></div>}
      {v.modo === "partida" && <div className="as-borde" onPointerDown={v.onBorde} title="Arrastra para cambiar el ancho" />}
      {v.modo === "flota" && ASAS.map((d) => <div key={d} className={`as-asa ${d}`} onPointerDown={v.onAsa(d)} />)}

      <header className="as-cab" onPointerDown={v.onCabecera} onDoubleClick={v.restablecer}>
        <span className={cls("as-vivo", corriendo && "ocupado")} title={corriendo ? "Trabajando…" : "Listo"} />
        <h3>Datum</h3>
        {ctxTexto && <span className="as-ctx" title="Lo que tienes abierto en el dashboard: va con cada pregunta">{ctxTexto}</span>}
        <div className="as-acc">
          <button className={cls("as-b", vista === "sesiones" && "on")} aria-pressed={vista === "sesiones"} title="Conversaciones pasadas"
            onClick={() => { if (vista === "sesiones") setVista("conversacion"); else { setVista("sesiones"); leerSesiones(); } }}>
            <Icon n="historial" s={14} /><span className="lbl">Sesiones</span>
          </button>
          <button className="as-b" onClick={nueva} title="Conversación nueva"><Icon n="mas" s={14} /><span className="lbl">Nueva</span></button>
          <button className={cls("as-b solo", !plegar && "on")} aria-pressed={!plegar} aria-label="Razonamiento a la vista" onClick={cambiarPlegar}
            title={plegar ? "Razonamiento plegado: pulsa para dejarlo a la vista" : "Razonamiento a la vista: pulsa para plegarlo al terminar"}>
            ✻
          </button>
          {!v.estrecha && (
            <button className="as-b solo" aria-label={v.modo === "partida" ? "Ventana flotante" : "Pantalla dividida"} onClick={() => v.setModo(v.modo === "partida" ? "flota" : "partida")}
              title={v.modo === "partida" ? "Volver a ventana flotante" : "Pantalla dividida"}>
              <Icon n={v.modo === "partida" ? "flotar" : "dividir"} s={15} />
            </button>
          )}
          <button className="as-b solo x" aria-label="Cerrar el asistente" onClick={onClose} title="Cerrar (Ctrl J)"><Icon n="x" s={15} /></button>
        </div>
      </header>
      {!datumDisponible && (
        <div className="as-aviso" role="status">
          <b>Datum aún no está disponible.</b> Su API (fase 06) no está desplegada en vellum: el resto del dashboard
          funciona sin ella.
        </div>
      )}
      {sesion && vista === "conversacion" && (
        <div className="as-sub" title={sesion.id}>
          <span className="tit">{sesion.title || "Conversación"}</span>
          <span>{resumen.preguntas} {resumen.preguntas === 1 ? "pregunta" : "preguntas"}{resumen.coste > 0 ? ` · ${dinero(resumen.coste)}` : ""}</span>
        </div>
      )}

      {vista === "sesiones" ? (
        <Sesiones sesiones={sesiones} estado={estadoSes.estado} error={estadoSes.error} actual={sesion?.id ?? null} modelos={modelos}
          onAbrir={abrirSesion} onNueva={nueva} onRecargar={leerSesiones} />
      ) : (
        <div className="as-out" ref={outRef} onScroll={(e) => { const el = e.currentTarget; pegado.current = el.scrollHeight - el.scrollTop - el.clientHeight < 48; }}>
          {lineas.length === 0 ? (
            <div className="as-bien">
              <b>Datum</b>
              <p>Pregunta por datos de diseño, boquillas o revisiones: responde con la evidencia del plano y puedes abrirla. También planifica cambios en el modelo 3D, que solo se aplican si pulsas «Aplicar». Si le pasas un PDF (clip, arrastrar o pegar), lo da de alta como plano nuevo o como la revisión siguiente cuando pulses «Registrar». Y si le pides un informe, te lo prepara en HTML para descargar.</p>
              {catalogo.length > 0 && (
                <div className="as-cat">
                  <div><span className="as-ic sk">◆</span> {skills.length} skills: {skills.map((s) => <span key={s.name} className="as-pill" title={s.description}>{s.name}</span>)}</div>
                  <div><span className="as-ic tl">⏺</span> {herramientas.length} herramientas: {herramientas.map((t) => <span key={t.name} className={cls("as-pill", t.read_only === false && "escribe")} title={`${t.description}${t.read_only === false ? " · escribe (pide permiso)" : ""}`}>{t.name}</span>)}</div>
                </div>
              )}
              <div className="as-sug">
                {sugerencias.map((s) => <button key={s} onClick={() => enviar(s)}><span className="as-ps">›</span> {s}</button>)}
              </div>
            </div>
          ) : (
            lineas.map((l) => (
              <Fila key={l.id} l={l} corriendo={corriendo} describir={describir} modelos={modelos} onAlternar={alternar} onEvidencia={onEvidencia}
                onAplicar={(planId, mensaje) => enviar(mensaje ?? `Aplica el plan ${planId}`, planId)} />
            ))
          )}
          {esperando && <div className="as-espera" aria-label="Trabajando" />}
        </div>
      )}

      {adjuntos.length > 0 && (
        <div className="as-adjs" aria-label="PDF adjuntos">
          {adjuntos.map((a) => (
            <span key={a.key} className={cls("as-adj", a.error && "mal", !a.meta && !a.error && "sube")} title={a.error ? `${a.nombre}: ${a.error}` : a.nombre}>
              <Icon n="archivo" s={12} />
              <span className="nom">{a.nombre}</span>
              <span className="dim">{a.error ? a.error : a.meta ? `${a.meta.page_count ?? "?"} pág. · ${megas(a.meta.size)}` : `${Math.round(a.progreso * 100)} %`}</span>
              <button type="button" onClick={() => quitar(a.key)} title="Quitar" aria-label={`Quitar ${a.nombre}`}><Icon n="x" s={11} /></button>
              {!a.meta && !a.error && <i style={{ width: `${Math.round(a.progreso * 100)}%` }} />}
            </span>
          ))}
        </div>
      )}
      <form className="as-in" onSubmit={(e) => { e.preventDefault(); enviar(); }}>
        <span className="as-ps">›</span>
        <textarea ref={inputRef} rows={1} value={entrada} onChange={(e) => setEntrada(e.target.value)} onKeyDown={onTecla}
          onPaste={(e) => { const fs = Array.from(e.clipboardData?.files ?? []); if (fs.length) { e.preventDefault(); adjuntar(fs); } }}
          placeholder={corriendo ? "Trabajando… Esc para parar" : hayListos ? "Nota opcional o Enter para registrarlo" : "Pregunta por un plano o una revisión…"} aria-label="Mensaje" />
        <input ref={fileRef} type="file" accept="application/pdf,.pdf" multiple hidden
          onChange={(e) => { if (e.target.files?.length) adjuntar(Array.from(e.target.files)); e.target.value = ""; }} />
        <button type="button" className="as-clip" onClick={() => fileRef.current?.click()} disabled={corriendo}
          title="Adjuntar un PDF para registrarlo como plano o revisión (también puedes arrastrarlo o pegarlo)" aria-label="Adjuntar PDF">
          <Icon n="clip" s={16} />
        </button>
        <div className="as-mod-wrap">
          <button type="button" className="as-mod" aria-haspopup="menu" aria-expanded={menuModelo} disabled={corriendo}
            onClick={() => setMenuModelo((m) => !m)} title="Cambiar el modelo">
            {etiqueta} <Icon n="abajo" s={12} />
          </button>
          {menuModelo && (
            <div className="as-menu" role="menu">
              <div className="as-menu-t">Modelo</div>
              {modelos.map((m) => (
                <button key={m.id} type="button" role="menuitemradio" aria-checked={m.id === modelo} onClick={() => { setModelo(m.id); setMenuModelo(false); inputRef.current?.focus(); }}>
                  <span className="nombre">{m.label}<small>{m.nota ? ` · ${m.nota}` : ""}</small></span>
                </button>
              ))}
              <div className="as-menu-pie">Se usa desde la próxima pregunta</div>
            </div>
          )}
        </div>
        {corriendo ? (
          <button type="button" className="as-enviar parar" aria-label="Parar" onClick={() => abortRef.current?.abort()} title="Parar (Esc)"><Icon n="parar" s={14} /></button>
        ) : (
          <button type="submit" className="as-enviar" aria-label="Enviar" disabled={subiendo || (!entrada.trim() && !hayListos)}
            title={subiendo ? "Esperando a que termine de subir el PDF" : "Enviar (Enter)"}><Icon n="enviar" s={15} /></button>
        )}
      </form>
    </div>
  );
}

// ---------------------------------------------------------------- una línea de la terminal

function Fila({ l, corriendo, describir, modelos, onAlternar, onEvidencia, onAplicar }: {
  l: Linea; corriendo: boolean; describir: (n: string) => string | undefined; modelos: ChatModelOption[];
  onAlternar: (id: string) => void; onEvidencia: Props["onEvidencia"]; onAplicar: (planId: string, mensaje?: string) => void;
}) {
  switch (l.kind) {
    case "user":
      return (
        <div className="as-me">
          <span>{l.text}</span>
          {l.adjuntos?.length ? (
            <span className="as-me-adj">
              {l.adjuntos.map((a, i) => (
                <span key={i} className="as-adj fijo" title={a.nombre}>
                  <Icon n="archivo" s={12} /><span className="nom">{a.nombre}</span>
                  {(a.paginas || a.mb) && <span className="dim">{[a.paginas ? `${a.paginas} pág.` : null, a.mb].filter(Boolean).join(" · ")}</span>}
                </span>
              ))}
            </span>
          ) : null}
          {(l.ctx || l.at) && <span className="as-me-ctx">{[l.ctx, l.at ? haceUtc(l.at) : null].filter(Boolean).join(" · ")}</span>}
        </div>
      );
    case "skill":
      return <Skill nombre={l.name} motivo={l.reason} descripcion={describir(l.name)} />;
    case "compact":
      return l.mode === "cargando"
        ? <div className="as-sys"><span className="spin" style={{ width: 12, height: 12 }} /> Abriendo la conversación…</div>
        : <div className="as-sys">⟳ contexto compactado · {l.mode === "summary" ? `resumen de ${l.turns} turnos` : l.mode === "prune" ? "poda de resultados antiguos" : "recorte"} {l.tokensBefore > 0 ? ` · ${Math.round(l.tokensBefore / 1000)}k → ${Math.round(l.tokensAfter / 1000)}k tok` : ""}</div>;
    case "thinking":
      return <PensamientoVista p={l} onAlternar={onAlternar} />;
    case "tool":
      return <Herramienta t={l} descripcion={describir(l.name)} onEvidencia={onEvidencia} />;
    case "permiso": {
      const doc = l.tipo === "documento";
      return (
        <div className={cls("as-perm", doc && "doc", l.aplicado && "hecho")}>
          <div className="as-perm-cab">
            <span><b>{l.titulo ?? `Plan de cambio ${l.planId}`}</b>{!doc && l.tag ? ` · ${l.tag}` : ""}{!doc && l.rev != null ? ` · rev ${l.rev}` : ""}</span>
            <button type="button" disabled={l.aplicado || l.enviado || corriendo} onClick={() => onAplicar(l.planId, l.mensaje)}>
              {l.aplicado ? (doc ? "Registrado" : "Aplicado") : l.enviado ? (doc ? "Registrando…" : "Aplicando…") : (l.boton ?? "Aplicar")}
            </button>
          </div>
          <span className="as-perm-nota">{l.nota ?? "Nada se escribe hasta que lo apliques: entonces se guarda la versión del JSON y se encola el IFC."}</span>
          {l.datos && l.datos.length > 0 && (
            <dl className="as-perm-datos">
              {l.datos.map((d, i) => <div key={i}><dt>{d.k}</dt><dd className={d.k === "Destino" ? "mono" : undefined}>{d.v}</dd></div>)}
            </dl>
          )}
          {l.cambios.length > 0 && (
            <div className="md-tabla">
              <table>
                <thead><tr><th>Campo</th><th>Antes</th><th>Después</th></tr></thead>
                <tbody>
                  {l.cambios.map((c, i) => (
                    <tr key={i}>
                      <td className="mono">{c.field_path || "—"}</td>
                      <td className="mono">{c.value_before != null ? String(c.value_before) : "—"}{c.unit ? ` ${c.unit}` : ""}</td>
                      <td className="mono"><b>{c.value_after != null ? String(c.value_after) : "—"}{c.unit ? ` ${c.unit}` : ""}</b></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      );
    }
    case "text":
      return <div className="as-txt"><Markdown text={l.text} /></div>;
    case "meta": {
      const tok = l.tokensIn + l.tokensOut;
      const pct = l.contextTokens && l.contextLimit ? Math.round((l.contextTokens / l.contextLimit) * 100) : 0;
      const partes = [
        l.steps ? `${l.steps} ${l.steps === 1 ? "vuelta" : "vueltas"}` : null,
        `${l.skills} ${l.skills === 1 ? "skill" : "skills"}`,
        `${l.tools} ${l.tools === 1 ? "herramienta" : "herramientas"}`,
        tok ? `${num(tok)} tok${l.cacheRead ? ` (${num(l.cacheRead)} en caché)` : ""}` : null,
        l.contextTokens && l.contextLimit ? `contexto ${Math.round(l.contextTokens / 1000)}k/${Math.round(l.contextLimit / 1000)}k` : null,
        l.costUsd ? dinero(l.costUsd) : null,
        l.segundos ? `${l.segundos.toFixed(1).replace(".", ",")} s` : l.at ? haceUtc(l.at) : null,
        l.model ? etiquetaModelo(l.model, modelos) : null,
        l.stop && l.stop !== "answer" ? (l.stop === "max_steps" ? "cortado por vueltas" : l.stop) : null,
      ].filter(Boolean);
      return <div className={cls("as-meta", pct >= 75 && "aviso")}>{partes.join(" · ")}</div>;
    }
    case "error":
      return <div className="as-err">⚠ {l.message}</div>;
  }
}

function Skill({ nombre, motivo, descripcion }: { nombre: string; motivo: string; descripcion?: string }) {
  const [abierta, setAbierta] = useState(false);
  return (
    <div className={cls("as-skill", abierta && "abierta")}>
      <button type="button" onClick={() => setAbierta((a) => !a)} disabled={!descripcion} title={descripcion}>
        <span className="as-ic sk">◆</span> skill <b>{nombre}</b> <span className="dim">· {MOTIVO[motivo] ?? motivo}</span>
      </button>
      {abierta && descripcion && <div className="as-skill-txt">{descripcion}</div>}
    </div>
  );
}

function PensamientoVista({ p, onAlternar }: { p: Pensamiento; onAlternar: (id: string) => void }) {
  const titulo = p.vivo ? "Pensando…" : `Razonamiento${p.seg ? ` · ${p.seg.toFixed(1).replace(".", ",")} s` : ""} · ${num(p.text.length)} caracteres`;
  return (
    <div className={cls("as-th", p.vivo && "vivo", p.abierto && "abierto")}>
      <button type="button" onClick={() => onAlternar(p.id)} aria-expanded={p.abierto}>
        <span className="as-ic th">✻</span> {titulo} <Icon n={p.abierto ? "abajo" : "der"} s={12} />
      </button>
      {p.abierto && <div className="as-th-txt">{p.text || "…"}</div>}
    </div>
  );
}

function Herramienta({ t, descripcion, onEvidencia }: { t: LineaTool; descripcion?: string; onEvidencia: Props["onEvidencia"] }) {
  const [abierta, setAbierta] = useState(false);
  // crear_html: el documento va en la tarjeta de abajo, no en los argumentos de la línea
  const html = t.name === "crear_html" && typeof t.args.html === "string" ? t.args.html : null;
  const visibles = html != null ? { ...t.args, html: `${num(html.length)} caracteres` } : t.args;
  const args = fmtArgs(html != null ? { ...t.args, html: undefined } : t.args);
  return (
    <div className={cls("as-tool", !t.res && "pend", t.res && !t.res.ok && "mal")}>
      <button type="button" className="as-tool-cab" onClick={() => setAbierta((a) => !a)} title={descripcion}>
        <span className="as-ic tl">⏺</span><b>{t.name}</b><span className="as-args">({args})</span>
        {!t.res && t.escribiendo != null && <span className="as-escribe">escribiendo · {num(t.escribiendo)} caracteres</span>}
        {!t.res && <span className="spin" style={{ width: 11, height: 11, borderWidth: 1.5 }} />}
      </button>
      {abierta && (
        <div className="as-tool-det">
          {descripcion && <div className="dim">{descripcion}</div>}
          <pre>{JSON.stringify(visibles, null, 2)}</pre>
        </div>
      )}
      {html != null && t.res?.ok && <ArchivoHtml args={t.args} />}
      {t.res && (
        <div className="as-res">
          <span className="codo">⎿</span>
          <span>{t.res.summary || (t.res.ok ? "OK" : "ERROR")}{t.res.ms != null ? ` · ${num(t.res.ms)} ms` : ""}</span>
        </div>
      )}
      {t.evidencias.length > 0 && (
        <div className="as-ev">
          {t.evidencias.map((e, i) => (
            <button key={`${e.doc_id}-${e.page}-${i}`} type="button" onClick={() => onEvidencia(e.doc_id, e.page, e.bbox, e.etiqueta || `${t.name}`)}
              title={e.bbox ? "Abrir el plano en esta página, con el recuadro" : "Abrir el plano en esta página"}>
              <Icon n="archivo" s={11} /> p{e.page}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
