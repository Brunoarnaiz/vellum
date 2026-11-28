// Visor de planos (pdf.js) con comparación de revisiones por superposición:
// rojo = solo en la revisión anterior (borrado), verde = solo en la nueva (añadido), gris = sin cambios.
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { api, type Documento } from "../api";
import { Icon } from "../icons";
import { useToast } from "../ui";
import { cls } from "../util";
import { pdfjs } from "./pdfjs";

export interface PdfEstado {
  revisiones: Documento[];
  idx: number;
  modo: "una" | "comparar";
  cmp?: [number, number];
  evidencia?: { page: number; bbox?: number[]; etiqueta?: string };
}

const MAX_PX = 16e6;          // píxeles por lienzo: A0 a ~1,4 px/pt, A3 a ~4 px/pt
const MAX_LADO = 6000;
const docs = new Map<string, Promise<PDFDocumentProxy>>();
/** El PDF de un documento, por URL firmada de Storage. Si falla se olvida, para que se pueda reintentar. */
const cargarDoc = (id: string) => {
  if (!docs.has(id)) {
    const p = api.urlDocumento(id).then((url) => pdfjs.getDocument({ url }).promise);
    p.catch(() => docs.delete(id));
    docs.set(id, p);
  }
  return docs.get(id)!;
};

interface Zona { x: number; y: number; w: number; h: number; peso: number }
type VistaCmp = "sup" | "a" | "b";

export function PdfViewer({ estado, onChange, onClose }: { estado: PdfEstado; onChange: (e: PdfEstado) => void; onClose: () => void }) {
  const { revisiones, idx, modo } = estado;
  const toast = useToast();
  /** La pestaña se abre ya (si no, el bloqueador de ventanas la para) y se le pone la URL firmada cuando llega. */
  const abrirOriginal = async (id: string) => {
    const w = window.open("", "_blank");
    try {
      const url = await api.urlDocumento(id);
      if (w) { w.opener = null; w.location.href = url; } else window.open(url, "_blank", "noopener");
    } catch (e) {
      w?.close();
      toast({ text: `No se pudo abrir el PDF: ${(e as Error).message}`, kind: "err" });
    }
  };
  const cmp = estado.cmp ?? (revisiones.length > 1 ? [revisiones.length - 2, revisiones.length - 1] as [number, number] : undefined);
  const comparando = modo === "comparar" && !!cmp;
  const docA = comparando ? revisiones[cmp![0]] : revisiones[idx];
  const docB = comparando ? revisiones[cmp![1]] : null;

  const lienzo = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const capas = useRef<{ a?: ImageData; b?: ImageData; w: number; h: number }>({ w: 0, h: 0 });
  const [pagina, setPagina] = useState(estado.evidencia?.page ?? 1);
  const [paginas, setPaginas] = useState(1);
  const [pt, setPt] = useState({ w: 0, h: 0 });        // tamaño de la hoja en puntos
  const [q, setQ] = useState(1);                        // píxeles del lienzo por punto
  const [vista, setVista] = useState({ x: 0, y: 0, z: 1 });
  const [cargando, setCargando] = useState(true);
  const [err, setErr] = useState<string | null>(null);
  const [off, setOff] = useState({ dx: 0, dy: 0 });     // desplazamiento de B en píxeles del lienzo
  const [vistaCmp, setVistaCmp] = useState<VistaCmp>("sup");
  const [parpadeo, setParpadeo] = useState(false);
  const [atenuar, setAtenuar] = useState(true);
  const [zonas, setZonas] = useState<Zona[]>([]);
  const [zonaI, setZonaI] = useState(-1);
  const [cambio, setCambio] = useState<number | null>(null);
  const [drag, setDrag] = useState(false);
  const [escala, setEscala] = useState(1);
  const yaAjustado = useRef(false);

  // ---- encuadre
  const ajustar = useCallback((w = pt.w, h = pt.h) => {
    const el = lienzo.current;
    if (!el || !w) return;
    const z = Math.min(el.clientWidth / w, el.clientHeight / h) * 0.94;
    setVista({ z, x: (el.clientWidth - w * z) / 2, y: (el.clientHeight - h * z) / 2 });
  }, [pt]);

  const irA = useCallback((x: number, y: number, w: number, h: number, frac = 0.35) => {
    const el = lienzo.current;
    if (!el) return;
    const z = Math.min((el.clientWidth * frac) / Math.max(w, 20), (el.clientHeight * frac) / Math.max(h, 20), 12);
    setVista({ z, x: el.clientWidth / 2 - (x + w / 2) * z, y: el.clientHeight / 2 - (y + h / 2) * z });
  }, []);

  // ---- render
  useEffect(() => {
    let vivo = true;
    const tareas: { cancel: () => void }[] = [];
    (async () => {
      setCargando(true);
      setErr(null);
      try {
        const pa = await cargarDoc(docA.doc_id);
        const pb = docB ? await cargarDoc(docB.doc_id) : null;
        if (!vivo) return;
        const n = pb ? Math.min(pa.numPages, pb.numPages) : pa.numPages;
        setPaginas(n);
        const p = Math.min(Math.max(1, pagina), n);
        const pageA = await pa.getPage(p);
        const vp1 = pageA.getViewport({ scale: 1 });
        const maxPx = pb ? MAX_PX * 0.56 : MAX_PX;   // al comparar se recompone en cada flecha: lienzo algo menor
        const s = Math.min(MAX_LADO / Math.max(vp1.width, vp1.height), Math.sqrt(maxPx / (vp1.width * vp1.height)));
        const W = Math.floor(vp1.width * s), H = Math.floor(vp1.height * s);
        const ca = document.createElement("canvas");
        ca.width = W; ca.height = H;
        const xa = ca.getContext("2d", { willReadFrequently: true })!;
        xa.fillStyle = "#fff"; xa.fillRect(0, 0, W, H);
        const ta = pageA.render({ canvasContext: xa, viewport: pageA.getViewport({ scale: s }) });
        tareas.push(ta);
        await ta.promise;
        let imgB: ImageData | undefined;
        if (pb) {
          const pageB = await pb.getPage(p);
          const vb1 = pageB.getViewport({ scale: 1 });
          const sb = W / vb1.width;   // misma anchura en píxeles: si la hoja cambió de tamaño, se escala al ancho
          const cb = document.createElement("canvas");
          cb.width = W; cb.height = Math.max(H, Math.floor(vb1.height * sb));
          const xb = cb.getContext("2d", { willReadFrequently: true })!;
          xb.fillStyle = "#fff"; xb.fillRect(0, 0, cb.width, cb.height);
          const tb = pageB.render({ canvasContext: xb, viewport: pageB.getViewport({ scale: sb }) });
          tareas.push(tb);
          await tb.promise;
          // Hojas de distinto tamaño o margen: se casa la caja de tinta (el marco del plano) de B con la de A
          const imgA0 = xa.getImageData(0, 0, W, H);
          const ka = cajaTinta(imgA0), kb = cajaTinta(xb.getImageData(0, 0, cb.width, cb.height));
          let e = (ka.x1 - ka.x0) / Math.max(1, kb.x1 - kb.x0);
          const ey = (ka.y1 - ka.y0) / Math.max(1, kb.y1 - kb.y0);
          let tx = ka.x0 - kb.x0 * e, ty = ka.y0 - kb.y0 * e;
          if (!isFinite(e) || Math.abs(e - ey) / e > 0.03 || e < 0.5 || e > 2 || Math.abs(e - 1) < 0.002) { e = 1; tx = 0; ty = 0; }
          setEscala(e);
          imgB = transformar(cb, W, H, e, tx, ty);
        }
        if (!vivo) return;
        capas.current = { a: xa.getImageData(0, 0, W, H), b: imgB, w: W, h: H };
        setQ(s);
        setPt({ w: vp1.width, h: vp1.height });
        if (pb && !yaAjustado.current) {
          yaAjustado.current = true;
          setOff(autoAlinear(capas.current.a!, imgB!, W, H));
        } else {
          pintar();
        }
        if (!vista.z || vista.z === 1) {
          const el = lienzo.current!;
          const z = Math.min(el.clientWidth / vp1.width, el.clientHeight / vp1.height) * 0.94;
          setVista({ z, x: (el.clientWidth - vp1.width * z) / 2, y: (el.clientHeight - vp1.height * z) / 2 });
        }
      } catch (e: any) {
        if (vivo && e?.name !== "RenderingCancelledException") setErr(String(e?.message || e));
      } finally {
        if (vivo) setCargando(false);
      }
    })();
    return () => { vivo = false; tareas.forEach((t) => t.cancel()); };
  }, [docA.doc_id, docB?.doc_id, pagina]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- composición (una revisión, o superposición de dos con desplazamiento)
  const pintar = useCallback(() => {
    const cv = canvas.current;
    const { a, b, w, h } = capas.current;
    if (!cv || !a) return;
    cv.width = w; cv.height = h;
    const ctx = cv.getContext("2d")!;
    if (!b || vistaCmp === "a" || (parpadeo && vistaCmp === "sup" && blinkOn.current)) { ctx.putImageData(a, 0, 0); return; }
    if (vistaCmp === "b" || parpadeo) { ctx.putImageData(desplazar(b, w, h, off.dx, off.dy), 0, 0); return; }
    const out = ctx.createImageData(w, h);
    const A = a.data, B = b.data, O = out.data;
    const gris = atenuar ? [150, 150, 156] : [14, 14, 16];
    // intensidad de tinta de cada revisión (B ya desplazada) y máscaras de trazo
    const n = w * h;
    const ia = new Uint8Array(n), ib = new Uint8Array(n), ma = new Uint8Array(n), mb = new Uint8Array(n);
    for (let y = 0; y < h; y++) {
      const yb = y - off.dy;
      for (let x = 0; x < w; x++) {
        const p = y * w + x, i = p * 4;
        const da = 255 - (A[i] * 0.3 + A[i + 1] * 0.59 + A[i + 2] * 0.11);
        ia[p] = da;
        if (da > 90) ma[p] = 1;
        const xb = x - off.dx;
        if (xb >= 0 && xb < w && yb >= 0 && yb < h) {
          const j = (yb * w + xb) * 4;
          const db = 255 - (B[j] * 0.3 + B[j + 1] * 0.59 + B[j + 2] * 0.11);
          ib[p] = db;
          if (db > 90) mb[p] = 1;
        }
      }
    }
    // tolerancia: un trazo es común si la otra revisión tiene tinta a ≤ r píxeles (reescalado, antialias)
    const r = Math.max(1, Math.round(q * 0.7));
    const cerca_a = dilatar(ma, w, h, r), cerca_b = dilatar(mb, w, h, r);
    let tinta = 0, cambiado = 0;
    const cell = Math.max(24, Math.round(w / 90));
    const cw = Math.ceil(w / cell), ch = Math.ceil(h / cell);
    const calor = new Float32Array(cw * ch);
    for (let p = 0; p < n; p++) {
      const i = p * 4;
      const sa = ma[p] && !cerca_b[p], sb = mb[p] && !cerca_a[p];
      if (sa) { const k = ia[p] / 255; O[i] = 255 - k * 40; O[i + 1] = 255 - k * 217; O[i + 2] = 255 - k * 194; }
      else if (sb) { const k = ib[p] / 255; O[i] = 255 - k * 209; O[i + 1] = 255 - k * 97; O[i + 2] = 255 - k * 193; }
      else { const k = Math.max(ia[p], ib[p]) / 255; O[i] = 255 - k * (255 - gris[0]); O[i + 1] = 255 - k * (255 - gris[1]); O[i + 2] = 255 - k * (255 - gris[2]); }
      O[i + 3] = 255;
      if (ma[p] || mb[p]) {
        tinta++;
        if (sa || sb) { cambiado++; const x = p % w, y = (p / w) | 0; calor[((y / cell) | 0) * cw + ((x / cell) | 0)]++; }
      }
    }
    ctx.putImageData(out, 0, 0);
    setCambio(tinta ? cambiado / tinta : 0);
    const maxArea = w * h * 0.25;
    setZonas(agrupar(calor, cw, ch, cell, cell * cell * 0.02).filter((z) => z.w * z.h < maxArea)
      .map((z) => ({ x: z.x / q, y: z.y / q, w: z.w / q, h: z.h / q, peso: z.peso })));
  }, [off, vistaCmp, parpadeo, atenuar, q]);

  useLayoutEffect(() => { pintar(); }, [pintar]);

  // parpadeo: alterna A y B cada 600 ms
  const blinkOn = useRef(false);
  useEffect(() => {
    if (!parpadeo) return;
    const t = setInterval(() => { blinkOn.current = !blinkOn.current; pintar(); }, 600);
    return () => clearInterval(t);
  }, [parpadeo, pintar]);

  // evidencia: encuadra la caja al cargar
  useEffect(() => {
    const ev = estado.evidencia;
    if (!ev?.bbox || !pt.w || cargando) return;
    const [x0, y0, x1, y1] = ev.bbox;
    irA(x0, y0, x1 - x0, y1 - y0, 0.18);
  }, [estado.evidencia, pt.w, cargando, irA]);

  // ---- teclado
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (e.key === "Escape") { onClose(); return; }
      if ((e.target as HTMLElement)?.tagName === "INPUT") return;
      if (e.key === "f" || e.key === "0") ajustar();
      if (e.key === "+" || e.key === "=") zoomEn(1.25);
      if (e.key === "-") zoomEn(0.8);
      if (comparando && e.key.startsWith("Arrow")) {
        e.preventDefault();
        const st = e.shiftKey ? 10 : 1;
        setOff((o) => ({ dx: o.dx + (e.key === "ArrowRight" ? st : e.key === "ArrowLeft" ? -st : 0), dy: o.dy + (e.key === "ArrowDown" ? st : e.key === "ArrowUp" ? -st : 0) }));
      }
      if (comparando && (e.key === "n" || e.key === "N") && zonas.length) {
        const i = (zonaI + (e.shiftKey ? -1 + zonas.length : 1)) % zonas.length;
        setZonaI(i); const z = zonas[i]; irA(z.x, z.y, z.w, z.h);
      }
      if (!comparando && e.key === "PageDown") setPagina((p) => Math.min(p + 1, paginas));
      if (!comparando && e.key === "PageUp") setPagina((p) => Math.max(p - 1, 1));
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  });

  const zoomEn = (f: number, cx?: number, cy?: number) => {
    const el = lienzo.current!;
    const px = cx ?? el.clientWidth / 2, py = cy ?? el.clientHeight / 2;
    setVista((v) => {
      const z = Math.min(Math.max(v.z * f, 0.05), 40);
      return { z, x: px - ((px - v.x) * z) / v.z, y: py - ((py - v.y) * z) / v.z };
    });
  };

  // rueda = zoom alrededor del cursor; arrastrar = mover
  useEffect(() => {
    const el = lienzo.current!;
    const w = (e: WheelEvent) => {
      e.preventDefault();
      const r = el.getBoundingClientRect();
      zoomEn(Math.exp(-e.deltaY * 0.0015), e.clientX - r.left, e.clientY - r.top);
    };
    el.addEventListener("wheel", w, { passive: false });
    return () => el.removeEventListener("wheel", w);
  }, []);
  const arrastre = useRef<{ x: number; y: number; vx: number; vy: number } | null>(null);

  const ev = estado.evidencia;
  const nombre = comparando ? `${docA.file_name}  ↔  ${docB!.file_name}` : docA.file_name;
  const setModo = (m: "una" | "comparar", i = idx) => {
    yaAjustado.current = false;
    onChange({ ...estado, modo: m, idx: i, evidencia: m === "una" ? estado.evidencia : undefined });
  };

  return (
    <div className="pdfv" role="dialog" aria-label={`Plano ${nombre}`}>
      <div className="cab">
        <button className="ibtn" onClick={onClose} aria-label="Volver"><Icon n="atras" /></button>
        <div style={{ minWidth: 0 }}>
          <div className="mono" style={{ fontWeight: 500, fontSize: 14, whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis", maxWidth: "36vw" }}>{nombre}</div>
          <div className="label" style={{ fontWeight: 400 }}>{docA.tag} · {comparando ? "superposición de revisiones" : `${docA.rev != null ? `revisión ${docA.rev}` : "sin número de revisión"}${docA.is_latest ? " (vigente)" : ""}`}</div>
        </div>
        <div className="grow" />
        {revisiones.length > 0 && (
          <div className="seg sm" role="group" aria-label="Revisión">
            {revisiones.map((r, i) => (
              <button key={r.doc_id} aria-pressed={!comparando && i === idx} onClick={() => setModo("una", i)}>
                rev{r.rev ?? "—"}{r.is_latest && <span style={{ width: 6, height: 6, borderRadius: 3, background: "var(--lime)", boxShadow: "0 0 0 1px var(--fg)" }} />}
              </button>
            ))}
            {revisiones.length > 1 && (
              <button aria-pressed={comparando} onClick={() => setModo("comparar")}><Icon n="comparar" s={14} /> Comparar</button>
            )}
          </div>
        )}
        {comparando && revisiones.length > 2 && (
          <div className="row" style={{ gap: 4 }}>
            <select className="btn sm" value={cmp![0]} onChange={(e) => { yaAjustado.current = false; onChange({ ...estado, cmp: [+e.target.value, cmp![1]] }); }}>
              {revisiones.map((r, i) => <option key={r.doc_id} value={i}>rev{r.rev}</option>)}
            </select>
            <span className="dim">↔</span>
            <select className="btn sm" value={cmp![1]} onChange={(e) => { yaAjustado.current = false; onChange({ ...estado, cmp: [cmp![0], +e.target.value] }); }}>
              {revisiones.map((r, i) => <option key={r.doc_id} value={i}>rev{r.rev}</option>)}
            </select>
          </div>
        )}
        <div className="row" style={{ gap: 2 }}>
          <button className="ibtn" disabled={pagina <= 1} onClick={() => setPagina((p) => p - 1)} aria-label="Página anterior"><Icon n="izq" /></button>
          <span className="mono" style={{ fontSize: 13, minWidth: 54, textAlign: "center" }}>{pagina} / {paginas}</span>
          <button className="ibtn" disabled={pagina >= paginas} onClick={() => setPagina((p) => p + 1)} aria-label="Página siguiente"><Icon n="der" /></button>
        </div>
        <span style={{ width: 1, height: 24, background: "var(--line)" }} />
        <button className="ibtn" onClick={() => zoomEn(0.8)} aria-label="Alejar"><Icon n="zoomMenos" /></button>
        <span className="mono" style={{ fontSize: 12, minWidth: 46, textAlign: "center" }}>{Math.round(vista.z * 100)} %</span>
        <button className="ibtn" onClick={() => zoomEn(1.25)} aria-label="Acercar"><Icon n="zoomMas" /></button>
        <button className="btn sm" onClick={() => ajustar()}><Icon n="ajustar" s={15} /> Ajustar</button>
        <button className="ibtn tip below" data-tip="Abrir el PDF original" onClick={() => abrirOriginal(docA.doc_id)} aria-label="Abrir original"><Icon n="enlace" /></button>
      </div>

      <div ref={lienzo} className={cls("lienzo", drag && "drag")}
        onPointerDown={(e) => { (e.target as HTMLElement).setPointerCapture(e.pointerId); arrastre.current = { x: e.clientX, y: e.clientY, vx: vista.x, vy: vista.y }; setDrag(true); }}
        onPointerMove={(e) => { const a = arrastre.current; if (a) setVista((v) => ({ ...v, x: a.vx + e.clientX - a.x, y: a.vy + e.clientY - a.y })); }}
        onPointerUp={() => { arrastre.current = null; setDrag(false); }}
        onDoubleClick={(e) => { const r = lienzo.current!.getBoundingClientRect(); zoomEn(2, e.clientX - r.left, e.clientY - r.top); }}>
        <div className="hoja" style={{ width: pt.w, height: pt.h, transform: `translate(${vista.x}px, ${vista.y}px) scale(${vista.z})` }}>
          <canvas ref={canvas} style={{ width: pt.w, height: pt.h }} />
          {ev?.bbox && !comparando && pagina === ev.page && (
            <div className="ev" style={{ left: ev.bbox[0] - 3, top: ev.bbox[1] - 3, width: ev.bbox[2] - ev.bbox[0] + 6, height: ev.bbox[3] - ev.bbox[1] + 6, borderWidth: 2 / vista.z }} />
          )}
          {comparando && vistaCmp === "sup" && !parpadeo && zonas.map((z, i) => (
            <div key={i} style={{
              position: "absolute", left: z.x - 4, top: z.y - 4, width: z.w + 8, height: z.h + 8, borderRadius: 10 / vista.z,
              border: `${(i === zonaI ? 2.5 : 1.5) / vista.z}px dashed ${i === zonaI ? "#0E0E10" : "rgba(215,38,61,.55)"}`, pointerEvents: "none",
            }} />
          ))}
        </div>
        {(cargando || err) && (
          <div className="cargando">
            {err ? <div className="aviso err"><Icon n="alerta" s={16} /> {err}</div> : <div className="row"><span className="spin" /> Dibujando el plano…</div>}
          </div>
        )}
        {ev?.etiqueta && !comparando && (
          <div className="flota-inf"><span className="chip lime mono">evidencia</span> <span>{ev.etiqueta}</span> <span className="dim">· pág. {ev.page}</span>
            {ev.bbox && <button className="btn sm ghost" onClick={() => ev.bbox && irA(ev.bbox[0], ev.bbox[1], ev.bbox[2] - ev.bbox[0], ev.bbox[3] - ev.bbox[1], 0.18)}>Centrar</button>}</div>
        )}
        {comparando && (
          <div className="flota-inf" style={{ padding: "6px 8px 6px 16px", gap: 10, whiteSpace: "nowrap" }}>
            <div className="leyenda" style={{ whiteSpace: "nowrap" }}>
              <span><i style={{ background: "#D7263D" }} />rev{docA.rev}</span>
              <span><i style={{ background: "#2E9E3E" }} />rev{docB!.rev}</span>
              <span className="tip" data-tip="Clic: alternar gris / negro" style={{ cursor: "pointer" }} onClick={() => setAtenuar((a) => !a)}>
                <i style={{ background: atenuar ? "#96969C" : "#0E0E10" }} />común
              </span>
            </div>
            {cambio != null && <span className="chip mono tip" data-tip="Trazo que solo está en una de las dos revisiones">{(cambio * 100).toFixed(1).replace(".", ",")} % cambia</span>}
            {escala !== 1 && <span className="chip mono warn tip" data-tip="La hoja cambió de tamaño o escala entre revisiones: se ha reescalado para superponerlas"><i />escala ×{escala.toFixed(3).replace(".", ",")}</span>}
            <div className="seg sm">
              <button aria-pressed={vistaCmp === "sup" && !parpadeo} onClick={() => { setVistaCmp("sup"); setParpadeo(false); }}>Superponer</button>
              <button aria-pressed={vistaCmp === "a"} onClick={() => { setVistaCmp("a"); setParpadeo(false); }}>rev{docA.rev}</button>
              <button aria-pressed={vistaCmp === "b"} onClick={() => { setVistaCmp("b"); setParpadeo(false); }}>rev{docB!.rev}</button>
              <button aria-pressed={parpadeo} onClick={() => { setVistaCmp("sup"); setParpadeo((p) => !p); }}>Parpadeo</button>
            </div>
            <button className="btn sm pri" disabled={!zonas.length} onClick={() => { const i = (zonaI + 1) % zonas.length; setZonaI(i); const z = zonas[i]; irA(z.x, z.y, z.w, z.h); }}>
              <Icon n="delta" s={14} /> Siguiente cambio {zonas.length ? <span className="mono" style={{ color: "#b9bac0" }}>{zonaI + 1 > 0 ? zonaI + 1 : "–"}/{zonas.length}</span> : null}
            </button>
            <button className="btn sm ghost tip" data-tip={`Desplazamiento ${off.dx}, ${off.dy} px · flechas para ajustar (Mayús ×10) · N siguiente cambio`}
              onClick={() => { const { a, b, w, h } = capas.current; if (a && b) setOff(autoAlinear(a, b, w, h)); }}>Alinear</button>
          </div>
        )}
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- utilidades de imagen

/** Caja que encierra la tinta de la hoja (filas y columnas con algo de trazo), ignorando motas sueltas. */
function cajaTinta(img: ImageData) {
  const { width: w, height: h, data } = img;
  const cols = new Uint32Array(w), rows = new Uint32Array(h);
  for (let y = 0; y < h; y += 2) for (let x = 0; x < w; x += 2) {
    if (data[(y * w + x) * 4] < 150) { cols[x]++; rows[y]++; }
  }
  const umbral = (n: number) => Math.max(3, n * 0.004);
  const borde = (a: Uint32Array, lim: number) => {
    let i0 = 0, i1 = a.length - 1;
    while (i0 < a.length && a[i0] < lim) i0++;
    while (i1 > i0 && a[i1] < lim) i1--;
    return [i0, i1];
  };
  const [x0, x1] = borde(cols, umbral(h / 2));
  const [y0, y1] = borde(rows, umbral(w / 2));
  return { x0, y0, x1, y1 };
}

/** Máscara dilatada r píxeles (máximo en una ventana cuadrada, en dos pasadas). */
function dilatar(m: Uint8Array, w: number, h: number, r: number): Uint8Array {
  const t = new Uint8Array(m.length), o = new Uint8Array(m.length);
  for (let y = 0; y < h; y++) {
    let c = 0;
    const row = y * w;
    for (let x = 0; x < Math.min(r, w); x++) c += m[row + x];
    for (let x = 0; x < w; x++) {
      if (x + r < w) c += m[row + x + r];
      if (x - r - 1 >= 0) c -= m[row + x - r - 1];
      t[row + x] = c > 0 ? 1 : 0;
    }
  }
  for (let x = 0; x < w; x++) {
    let c = 0;
    for (let y = 0; y < Math.min(r, h); y++) c += t[y * w + x];
    for (let y = 0; y < h; y++) {
      if (y + r < h) c += t[(y + r) * w + x];
      if (y - r - 1 >= 0) c -= t[(y - r - 1) * w + x];
      o[y * w + x] = c > 0 ? 1 : 0;
    }
  }
  return o;
}

/** Dibuja B con escala y traslación en un lienzo del tamaño de A. */
function transformar(cb: HTMLCanvasElement, w: number, h: number, e: number, tx: number, ty: number): ImageData {
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  const x = c.getContext("2d", { willReadFrequently: true })!;
  x.fillStyle = "#fff"; x.fillRect(0, 0, w, h);
  x.setTransform(e, 0, 0, e, tx, ty);
  x.drawImage(cb, 0, 0);
  return x.getImageData(0, 0, w, h);
}

function desplazar(img: ImageData, w: number, h: number, dx: number, dy: number): ImageData {
  if (!dx && !dy) return img;
  const out = new ImageData(w, h);
  out.data.fill(255);
  for (let y = 0; y < h; y++) {
    const ys = y - dy;
    if (ys < 0 || ys >= h) continue;
    const x0 = Math.max(0, dx), x1 = Math.min(w, w + dx);
    out.data.set(img.data.subarray((ys * w + x0 - dx) * 4, (ys * w + x1 - dx) * 4), (y * w + x0) * 4);
  }
  return out;
}

/** Busca el desplazamiento de B que mejor solapa su tinta con la de A, a baja resolución (±~100 px). */
function autoAlinear(a: ImageData, b: ImageData, w: number, h: number): { dx: number; dy: number } {
  const f = Math.max(6, Math.round(w / 700));
  const sw = Math.floor(w / f), sh = Math.floor(h / f);
  const mask = (img: ImageData) => {
    const m = new Uint8Array(sw * sh);
    for (let y = 0; y < sh; y++) for (let x = 0; x < sw; x++) {
      let dark = 0;
      for (let yy = 0; yy < f; yy += 2) for (let xx = 0; xx < f; xx += 2) {
        const i = ((y * f + yy) * w + (x * f + xx)) * 4;
        if (img.data[i] < 160) { dark = 1; break; }
      }
      m[y * sw + x] = dark;
    }
    return m;
  };
  const ma = mask(a), mb = mask(b);
  const R = Math.max(4, Math.round(100 / f));
  let best = { s: -1, dx: 0, dy: 0 };
  for (let dy = -R; dy <= R; dy++) for (let dx = -R; dx <= R; dx++) {
    let s = 0;
    for (let y = Math.max(0, dy); y < Math.min(sh, sh + dy); y++) {
      const ra = y * sw, rb = (y - dy) * sw;
      for (let x = Math.max(0, dx); x < Math.min(sw, sw + dx); x++) s += ma[ra + x] & mb[rb + x - dx];
    }
    if (s > best.s || (s === best.s && Math.abs(dx) + Math.abs(dy) < Math.abs(best.dx) + Math.abs(best.dy))) best = { s, dx, dy };
  }
  return { dx: best.dx * f, dy: best.dy * f };
}

/** Agrupa celdas con muchos píxeles cambiados en zonas (relleno por vecindad), de mayor a menor. */
function agrupar(calor: Float32Array, cw: number, ch: number, cell: number, umbral: number): Zona[] {
  const hot = new Uint8Array(cw * ch);
  for (let i = 0; i < hot.length; i++) hot[i] = calor[i] > umbral ? 1 : 0;
  const seen = new Uint8Array(cw * ch);
  const out: Zona[] = [];
  for (let i = 0; i < hot.length; i++) {
    if (!hot[i] || seen[i]) continue;
    let x0 = cw, y0 = ch, x1 = 0, y1 = 0, peso = 0;
    const pila = [i];
    seen[i] = 1;
    while (pila.length) {
      const c = pila.pop()!;
      const cx = c % cw, cy = (c / cw) | 0;
      x0 = Math.min(x0, cx); y0 = Math.min(y0, cy); x1 = Math.max(x1, cx); y1 = Math.max(y1, cy);
      peso += calor[c];
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        const nx = cx + dx, ny = cy + dy;
        if (nx < 0 || ny < 0 || nx >= cw || ny >= ch) continue;
        const n = ny * cw + nx;
        if (hot[n] && !seen[n]) { seen[n] = 1; pila.push(n); }
      }
    }
    out.push({ x: x0 * cell, y: y0 * cell, w: (x1 - x0 + 1) * cell, h: (y1 - y0 + 1) * cell, peso });
  }
  return out.sort((a, b) => b.peso - a.peso).slice(0, 40);
}
