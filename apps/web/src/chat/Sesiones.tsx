// Conversaciones pasadas (datum_sessions): en la misma ventana, en el sitio de la conversación, agrupadas por equipo.
import { useMemo, useState } from "react";
import { Icon } from "../icons";
import { cls } from "../util";
import type { ChatModelOption, ChatSessionSummary } from "./sse";

/** «hace 3 h» para una hora del servidor (UTC, a veces sin zona). */
export function haceUtc(s?: string | null): string {
  if (!s) return "";
  const iso = /[zZ]|[+-]\d\d:?\d\d$/.test(s) ? s.replace(" ", "T") : s.replace(" ", "T") + "Z";
  const min = Math.round((Date.now() - +new Date(iso)) / 60000);
  if (Number.isNaN(min)) return "";
  if (min < 1) return "ahora";
  if (min < 60) return `hace ${min} min`;
  const h = Math.round(min / 60);
  if (h < 24) return `hace ${h} h`;
  const d = Math.round(h / 24);
  return d < 30 ? `hace ${d} d` : new Date(iso).toLocaleDateString("es-ES", { day: "numeric", month: "short" });
}

/** La opción del selector de un modelo guardado: «anthropic/claude-haiku-5.5» (gateway), «claude-haiku-5-5» o «haiku». */
export const opcionModelo = (id: string | null | undefined, modelos: ChatModelOption[]) =>
  !id ? undefined : modelos.find((m) => m.id === id) ?? modelos.find((m) => id.toLowerCase().replace(/\./g, "-").includes(m.id));

export const etiquetaModelo = (id: string | null | undefined, modelos: ChatModelOption[]) =>
  !id ? "" : opcionModelo(id, modelos)?.label ?? id.replace(/^anthropic\//, "");

const coste = (n?: number) => (n ? `${n < 0.01 ? n.toFixed(4) : n.toFixed(2)}\u00a0$`.replace(".", ",") : "");

export function Sesiones({ sesiones, estado, error, actual, modelos, onAbrir, onNueva, onRecargar }: {
  sesiones: ChatSessionSummary[]; estado: "cargando" | "ok" | "error"; error?: string; actual: string | null;
  modelos: ChatModelOption[]; onAbrir: (id: string) => void; onNueva: () => void; onRecargar: () => void;
}) {
  const [q, setQ] = useState("");
  const grupos = useMemo(() => {
    const t = q.trim().toLowerCase();
    const vis = sesiones.filter((s) => !t || [s.title, s.tag, s.model].join(" ").toLowerCase().includes(t));
    const m = new Map<string, ChatSessionSummary[]>();
    for (const s of vis) m.set(s.tag || "", [...(m.get(s.tag || "") || []), s]);
    return [...m].sort(([a], [b]) => (!a ? 1 : !b ? -1 : a.localeCompare(b)));
  }, [sesiones, q]);
  const total = grupos.reduce((n, [, xs]) => n + xs.length, 0);

  return (
    <div className="as-ses">
      <div className="as-ses-cab">
        <div className="as-ses-busca">
          <Icon n="buscar" s={13} />
          <input placeholder="Buscar por título, equipo o modelo" value={q} onChange={(e) => setQ(e.target.value)} autoFocus />
        </div>
        <button className="as-b" aria-label="Recargar las sesiones" onClick={onRecargar} title="Volver a leer las conversaciones"><Icon n="refrescar" s={13} /></button>
        <button className="as-b" onClick={onNueva}><Icon n="mas" s={13} /> Nueva</button>
      </div>

      {estado === "cargando" && <div className="as-ses-t"><span className="spin" style={{ width: 14, height: 14 }} /> Leyendo tus conversaciones…</div>}
      {estado === "error" && <div className="as-ses-t err">No se pudieron leer las conversaciones: {error}</div>}
      {estado === "ok" && total === 0 && (
        <div className="as-ses-t">{q ? "Ninguna conversación coincide" : "Aún no hay conversaciones guardadas. La primera pregunta abre una."}</div>
      )}

      {grupos.map(([tag, xs]) => (
        <details key={tag || "-"} className="as-grupo" open>
          <summary>{tag || "Sin equipo"} <span className="n">{xs.length}</span></summary>
          <ul>
            {xs.map((s) => (
              <li key={s.id}>
                <button className="as-ses-i" aria-current={s.id === actual} onClick={() => onAbrir(s.id)} title={s.id}>
                  <span className="tit">{s.title || "Sin título"}</span>
                  <span className="cuando">{haceUtc(s.updated_at)}</span>
                  <span className="res">
                    {[etiquetaModelo(s.model, modelos), s.message_count ? `${s.message_count} mensajes` : null,
                      s.tokens_in || s.tokens_out ? `${((s.tokens_in || 0) + (s.tokens_out || 0)).toLocaleString("es-ES")} tok` : null,
                      coste(s.cost_usd) || null].filter(Boolean).join(" · ")}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </details>
      ))}
      <div className={cls("as-ses-pie", estado !== "ok" && "oculto")}>Guardadas en <span className="mono">datum_sessions</span> · solo ves las tuyas</div>
    </div>
  );
}
