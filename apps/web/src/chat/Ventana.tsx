// Ventana del asistente. Flotante: se arrastra por la cabecera y se redimensiona por bordes y esquinas. Pantalla
// dividida: pegada a la derecha a toda altura, el resto del dashboard le deja sitio y su borde izquierdo cambia el
// ancho. Recuerda posición, tamaño y modo; en pantallas estrechas siempre flota.
import { useCallback, useEffect, useState, type CSSProperties, type MouseEvent as RMouseEvent, type PointerEvent as RPointerEvent } from "react";

export type Modo = "flota" | "partida";
type Geo = { x: number; y: number; w: number; h: number };
type Arrastre = "mover" | "tamano" | "borde";

const MIN_W = 380;
const MIN_H = 340;
const MARGEN = 8;
const MIN_PARTIDA = 360;
export const ASAS = ["n", "s", "e", "w", "ne", "nw", "se", "sw"] as const;

const leer = (k: string) => { try { return localStorage.getItem(k); } catch { return null; } };
const guardar = (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* sin almacenamiento: no pasa nada */ } };

const anchoMax = () => Math.round(window.innerWidth * 0.72);
const puedePartir = () => window.innerWidth >= 900;

function ajustar(g: Geo): Geo {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const w = Math.max(Math.min(g.w, vw - 2 * MARGEN), Math.min(MIN_W, vw - 2 * MARGEN));
  const h = Math.max(Math.min(g.h, vh - 2 * MARGEN), Math.min(MIN_H, vh - 2 * MARGEN));
  return { w, h, x: Math.min(Math.max(g.x, MARGEN), vw - w - MARGEN), y: Math.min(Math.max(g.y, MARGEN), vh - h - MARGEN) };
}

function geoInicial(): Geo {
  const w = Math.min(540, window.innerWidth - 2 * MARGEN);
  const h = Math.min(700, window.innerHeight - 110);
  return ajustar({ x: window.innerWidth - w - 24, y: 76, w, h });
}

export function useVentana(abierta: boolean) {
  const [modo, setModo] = useState<Modo>(() => (leer("ga2m.chat.modo") === "partida" ? "partida" : "flota"));
  const [geo, setGeo] = useState<Geo>(() => {
    try {
      const g = JSON.parse(leer("ga2m.chat.geo") || "null");
      if (g && [g.x, g.y, g.w, g.h].every((n) => typeof n === "number")) return ajustar(g);
    } catch { /* geometría guardada rota: la de por defecto */ }
    return geoInicial();
  });
  const [ancho, setAncho] = useState(() => {
    const a = Number(leer("ga2m.chat.ancho"));
    return a >= MIN_PARTIDA ? a : Math.round(window.innerWidth * 0.42);
  });
  const [moviendo, setMoviendo] = useState<Arrastre | null>(null);
  const [estrecha, setEstrecha] = useState(!puedePartir());
  const efectivo: Modo = modo === "partida" && !estrecha ? "partida" : "flota";
  const anchoEf = Math.min(ancho, anchoMax());

  useEffect(() => guardar("ga2m.chat.modo", modo), [modo]);
  useEffect(() => { if (!moviendo) guardar("ga2m.chat.geo", JSON.stringify(geo)); }, [geo, moviendo]);
  useEffect(() => { if (!moviendo) guardar("ga2m.chat.ancho", String(ancho)); }, [ancho, moviendo]);

  // pantalla dividida: el dashboard deja sitio a la derecha (html.chat-partida y --chat-ancho, en styles.css)
  useEffect(() => {
    const html = document.documentElement;
    const on = abierta && efectivo === "partida";
    html.classList.toggle("chat-partida", on);
    if (on) html.style.setProperty("--chat-ancho", `${anchoEf}px`);
    return () => { html.classList.remove("chat-partida"); };
  }, [abierta, efectivo, anchoEf]);
  useEffect(() => { document.documentElement.classList.toggle("chat-arrastra", !!moviendo); }, [moviendo]);
  // cerrar a mitad de un arrastre: el elemento desaparece sin pointerup y html.chat-arrastra dejaría la app sin ratón
  useEffect(() => { if (!abierta) setMoviendo(null); }, [abierta]);
  useEffect(() => () => document.documentElement.classList.remove("chat-arrastra"), []);

  useEffect(() => {
    const f = () => { setGeo((g) => ajustar(g)); setEstrecha(!puedePartir()); };
    window.addEventListener("resize", f);
    return () => window.removeEventListener("resize", f);
  }, []);

  /** Arrastre con captura del puntero: sigue aunque el ratón pase por encima del visor 3D o del PDF. */
  const arrastrar = useCallback((e: RPointerEvent, tipo: Arrastre, mover: (dx: number, dy: number) => void) => {
    e.preventDefault();
    const el = e.currentTarget as HTMLElement;
    el.setPointerCapture(e.pointerId);
    const x0 = e.clientX;
    const y0 = e.clientY;
    setMoviendo(tipo);
    const mv = (ev: PointerEvent) => mover(ev.clientX - x0, ev.clientY - y0);
    const fin = () => {
      el.removeEventListener("pointermove", mv);
      el.removeEventListener("pointerup", fin);
      el.removeEventListener("pointercancel", fin);
      el.removeEventListener("lostpointercapture", fin);
      setMoviendo(null);
    };
    el.addEventListener("pointermove", mv);
    el.addEventListener("pointerup", fin);
    el.addEventListener("pointercancel", fin);
    el.addEventListener("lostpointercapture", fin);
  }, []);

  const onCabecera = (e: RPointerEvent) => {
    if (efectivo !== "flota" || e.button !== 0) return;
    if ((e.target as HTMLElement).closest("button, input, select, textarea, a, [data-no-arrastre]")) return;
    const g0 = geo;
    arrastrar(e, "mover", (dx, dy) => setGeo(ajustar({ ...g0, x: g0.x + dx, y: g0.y + dy })));
  };

  const onAsa = (dir: (typeof ASAS)[number]) => (e: RPointerEvent) => {
    if (e.button !== 0) return;
    const g0 = geo;
    arrastrar(e, "tamano", (dx, dy) => {
      let { x, y, w, h } = g0;
      if (dir.includes("e")) w = g0.w + dx;
      if (dir.includes("s")) h = g0.h + dy;
      if (dir.includes("w")) { w = g0.w - dx; x = g0.x + dx; }
      if (dir.includes("n")) { h = g0.h - dy; y = g0.y + dy; }
      // al encoger por la izquierda o por arriba, el borde contrario se queda quieto
      if (w < MIN_W) { if (dir.includes("w")) x -= MIN_W - w; w = MIN_W; }
      if (h < MIN_H) { if (dir.includes("n")) y -= MIN_H - h; h = MIN_H; }
      setGeo(ajustar({ x, y, w, h }));
    });
  };

  const onBorde = (e: RPointerEvent) => {
    if (e.button !== 0) return;
    const a0 = anchoEf;
    arrastrar(e, "borde", (dx) => setAncho(Math.max(MIN_PARTIDA, Math.min(anchoMax(), a0 - dx))));
  };

  /** Doble clic en la cabecera (no en sus botones): tamaño por defecto (si está flotando). */
  const restablecer = (e?: RMouseEvent) => {
    if (e && (e.target as HTMLElement).closest("button, input, select, textarea, a, [data-no-arrastre]")) return;
    if (efectivo === "flota") setGeo(geoInicial());
  };

  const estilo: CSSProperties = efectivo === "flota" ? { left: geo.x, top: geo.y, width: geo.w, height: geo.h } : { width: anchoEf };
  return { modo: efectivo, setModo, estrecha, moviendo, estilo, onCabecera, onAsa, onBorde, restablecer };
}
