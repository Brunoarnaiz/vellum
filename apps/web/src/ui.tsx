// Piezas comunes: avisos (toasts), paleta ⌘K y ventana modal.
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Icon } from "./icons";

// ---------------------------------------------------------------- avisos

export interface Toast {
  id: number;
  text: ReactNode;
  kind?: "ok" | "err" | "warn";
  action?: { label: string; run: () => void };
}
const ToastCtx = createContext<(t: Omit<Toast, "id">) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((t: Omit<Toast, "id">) => {
    const id = Date.now() + Math.random();
    setItems((xs) => [...xs.slice(-3), { ...t, id }]);
    setTimeout(() => setItems((xs) => xs.filter((x) => x.id !== id)), t.action ? 9000 : 5200);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {items.map((t) => (
          <div key={t.id} className={`toast ${t.kind || ""}`}>
            <i />
            <span className="grow">{t.text}</span>
            {t.action && (
              <button onClick={() => { t.action!.run(); setItems((xs) => xs.filter((x) => x.id !== t.id)); }}>
                {t.action.label}
              </button>
            )}
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

// ---------------------------------------------------------------- ventana modal

export function Ventana({ titulo, sub, onClose, children, ancho }: {
  titulo: ReactNode; sub?: ReactNode; onClose: () => void; children: ReactNode; ancho?: number;
}) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <div className="velo" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="pop ventana" role="dialog" aria-modal="true" style={ancho ? { width: `min(${ancho}px, calc(100vw - 32px))` } : undefined}>
        <div className="cab">
          <div className="grow">
            <div className="h3" style={{ fontSize: 18 }}>{titulo}</div>
            {sub && <div className="label" style={{ marginTop: -2 }}>{sub}</div>}
          </div>
          <button className="ibtn" onClick={onClose} aria-label="Cerrar"><Icon n="x" /></button>
        </div>
        <div className="cuerpo">{children}</div>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- paleta ⌘K

export interface Orden {
  id: string;
  grupo: string;
  titulo: string;
  sub?: string;
  icono?: string;
  run: () => void;
}

export function Paleta({ ordenes, onClose }: { ordenes: Orden[]; onClose: () => void }) {
  const [q, setQ] = useState("");
  const [i, setI] = useState(0);
  const lista = useRef<HTMLDivElement>(null);
  const hits = useMemo(() => {
    const toks = q.toLowerCase().split(/\s+/).filter(Boolean);
    return ordenes.filter((o) => {
      const h = `${o.titulo} ${o.sub || ""} ${o.grupo}`.toLowerCase();
      return toks.every((t) => h.includes(t));
    }).slice(0, 60);
  }, [q, ordenes]);
  useEffect(() => setI(0), [q]);
  useEffect(() => {
    lista.current?.querySelector(".it.on")?.scrollIntoView({ block: "nearest" });
  }, [i]);
  const go = (o?: Orden) => { if (o) { onClose(); o.run(); } };
  let last = "";
  return (
    <div className="velo" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="pop paleta" role="dialog" aria-label="Paleta de órdenes">
        <div style={{ position: "relative" }}>
          <span style={{ position: "absolute", left: 20, top: 20, color: "var(--dim)" }}><Icon n="buscar" /></span>
          <input autoFocus placeholder="Busca un TAG, un plano, un modelo o una acción…" value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setI((x) => Math.min(x + 1, hits.length - 1)); }
              if (e.key === "ArrowUp") { e.preventDefault(); setI((x) => Math.max(x - 1, 0)); }
              if (e.key === "Enter") go(hits[i]);
              if (e.key === "Escape") onClose();
            }} />
        </div>
        <div className="lista" ref={lista}>
          {hits.length === 0 && <div className="vacio">Nada coincide con «{q}»</div>}
          {hits.map((o, k) => {
            const head = o.grupo !== last ? <div className="grupo">{o.grupo}</div> : null;
            last = o.grupo;
            return (
              <div key={o.id}>
                {head}
                <div className={`it ${k === i ? "on" : ""}`} onMouseEnter={() => setI(k)} onClick={() => go(o)}>
                  <span className="dim"><Icon n={o.icono || "flecha"} s={17} /></span>
                  <span className="t">{o.titulo}</span>
                  {o.sub && <span className="dim grow" style={{ fontSize: 13, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{o.sub}</span>}
                  {k === i && <span className="kbd">↵</span>}
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
