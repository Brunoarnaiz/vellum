// Tarjeta de un documento de crear_html (chat/html.py): descargarlo y verlo aquí mismo. El HTML lo escribió el modelo,
// así que la vista previa va en un iframe aislado (sandbox sin allow-same-origin): ni ve la sesión ni llama a la API.
import { useMemo, useState } from "react";
import { Icon } from "../icons";

const esc = (s: string) => s.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c] as string);

/** El documento tal cual, con lo mínimo para abrirse bien desde disco: doctype, y charset utf-8 para los acentos. */
export function documentoHtml(html: string, titulo: string): string {
  let d = html.trim();
  if (!/<html[\s>]/i.test(d)) d = `<html lang="es"><head><title>${esc(titulo)}</title></head><body>\n${d}\n</body></html>`;
  if (!/<meta[^>]+charset/i.test(d)) {
    d = /<head[\s>]/i.test(d)
      ? d.replace(/<head[^>]*>/i, (h) => `${h}<meta charset="utf-8">`)
      : d.replace(/<html[^>]*>/i, (h) => `${h}<head><meta charset="utf-8"></head>`);
  }
  return /^<!doctype/i.test(d) ? d : `<!doctype html>\n${d}`;
}

/** La misma regla que chat/html.py: «Informe boquillas 80V01» → informe_boquillas_80v01.html. */
export function nombreHtml(nombre: unknown, titulo: unknown): string {
  const base = String(nombre || titulo || "").trim().replace(/\.html?$/i, "")
    .normalize("NFKD").replace(/[^\x00-\x7f]/g, "")
    .replace(/[^A-Za-z0-9._-]+/g, "_").replace(/^[._-]+|[._-]+$/g, "").toLowerCase().slice(0, 80);
  return `${base || "datum"}.html`;
}

export function ArchivoHtml({ args }: { args: Record<string, unknown> }) {
  const [ver, setVer] = useState(false);
  const titulo = String(args.titulo || args.nombre || "Documento");
  const nombre = nombreHtml(args.nombre, args.titulo);
  const doc = useMemo(() => documentoHtml(String(args.html ?? ""), titulo), [args.html, titulo]);
  const kb = useMemo(() => Math.max(1, Math.round(new Blob([doc]).size / 1024)), [doc]);
  const descargar = () => {
    const url = URL.createObjectURL(new Blob([doc], { type: "text/html;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = nombre;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 60_000);
  };
  return (
    <div className="as-html">
      <div className="as-html-cab">
        <span className="as-html-ic"><Icon n="archivo" s={16} /></span>
        <span className="as-html-tit"><b title={titulo}>{titulo}</b><span title={nombre}>{nombre} · {kb} KB</span></span>
        <button type="button" className="as-html-b" aria-pressed={ver} onClick={() => setVer((x) => !x)}>{ver ? "Ocultar" : "Vista previa"}</button>
        <button type="button" className="as-html-b pri" onClick={descargar}><Icon n="descargar" s={14} /> Descargar</button>
      </div>
      {ver && <iframe className="as-html-ver" title={titulo} sandbox="allow-scripts allow-popups allow-modals" srcDoc={doc} />}
    </div>
  );
}
