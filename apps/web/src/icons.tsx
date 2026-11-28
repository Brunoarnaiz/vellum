// Iconos en SVG con el trazo del cockpit de StudyFlow (estilo lucide, trazo 1.7, sin librería).
import type { ReactNode } from "react";

const P: Record<string, ReactNode> = {
  panel: (<><rect x="3" y="4" width="18" height="16" rx="2.5" /><path d="M9 4v16" /></>),
  resumen: (<><rect x="4" y="4" width="7" height="7" rx="1.5" /><rect x="13" y="4" width="7" height="7" rx="1.5" /><rect x="4" y="13" width="7" height="7" rx="1.5" /><rect x="13" y="13" width="7" height="7" rx="1.5" /></>),
  planos: (<><path d="M4 4h10l6 6v10H4z" /><path d="M14 4v6h6" /><path d="M8 14h8M8 17h5" /></>),
  cubo: (<><path d="M12 3 20 7.5v9L12 21l-8-4.5v-9z" /><path d="M12 12 20 7.5M12 12v9M12 12 4 7.5" /></>),
  buscar: (<><circle cx="11" cy="11" r="6.5" /><path d="m20 20-4.2-4.2" /></>),
  subir: (<><path d="M12 16V4" /><path d="m7 9 5-5 5 5" /><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" /></>),
  descargar: (<><path d="M12 4v12" /><path d="m7 11 5 5 5-5" /><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" /></>),
  mas: (<><path d="M12 5v14M5 12h14" /></>),
  x: (<><path d="M6 6l12 12M18 6 6 18" /></>),
  flecha: (<><path d="M5 12h14" /><path d="m13 6 6 6-6 6" /></>),
  atras: (<><path d="M19 12H5" /><path d="m11 18-6-6 6-6" /></>),
  ojo: (<><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" /></>),
  ojoNo: (<><path d="M3 3l18 18" /><path d="M10.6 5.1A10.6 10.6 0 0 1 12 5c6.4 0 10 7 10 7a17 17 0 0 1-3.2 4.1M6.6 6.6C3.9 8.4 2 12 2 12s3.6 7 10 7a10 10 0 0 0 5.4-1.6" /><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2" /></>),
  comparar: (<><rect x="3" y="4" width="8" height="16" rx="1.5" /><rect x="13" y="4" width="8" height="16" rx="1.5" /></>),
  capas: (<><path d="m12 3 9 5-9 5-9-5z" /><path d="m3 13 9 5 9-5" /></>),
  ajustar: (<><path d="M4 9V5a1 1 0 0 1 1-1h4M15 4h4a1 1 0 0 1 1 1v4M20 15v4a1 1 0 0 1-1 1h-4M9 20H5a1 1 0 0 1-1-1v-4" /></>),
  corte: (<><path d="M3 12h18" strokeDasharray="2 3" /><path d="M6 4h12v5H6zM6 15h12v5H6z" /></>),
  regla: (<><path d="M3 17 17 3l4 4L7 21z" /><path d="m7 13 2 2M10 10l2 2M13 7l2 2" /></>),
  rayos: (<><rect x="4" y="4" width="16" height="16" rx="3" strokeDasharray="3 2.5" /><circle cx="12" cy="12" r="3" /></>),
  aislar: (<><circle cx="12" cy="12" r="3" /><path d="M12 2v3M12 19v3M2 12h3M19 12h3" /></>),
  todo: (<><path d="M3 7V5a2 2 0 0 1 2-2h2M17 3h2a2 2 0 0 1 2 2v2M21 17v2a2 2 0 0 1-2 2h-2M7 21H5a2 2 0 0 1-2-2v-2" /><circle cx="12" cy="12" r="1.2" /></>),
  camara: (<><path d="M4 8h3l2-3h6l2 3h3v11H4z" /><circle cx="12" cy="13" r="3.5" /></>),
  brujula: (<><circle cx="12" cy="12" r="9" /><path d="m15.5 8.5-2 5-5 2 2-5z" /></>),
  vistas: (<><path d="M12 3 20 7.5v9L12 21l-8-4.5v-9z" /><path d="M4 7.5 12 12l8-4.5" /></>),
  orto: (<><rect x="4" y="4" width="16" height="16" rx="1" /><path d="M4 12h16M12 4v16" /></>),
  aristas: (<><path d="M4 18 12 4l8 14z" /></>),
  panelIzq: (<><rect x="3" y="4" width="18" height="16" rx="3" /><path d="M9 4v16" /></>),
  panelDer: (<><rect x="3" y="4" width="18" height="16" rx="3" /><path d="M15 4v16" /></>),
  refrescar: (<><path d="M20 11a8 8 0 1 0-2.3 5.7" /><path d="M20 4v7h-7" /></>),
  alerta: (<><path d="M12 3 2 20h20z" /><path d="M12 10v4M12 17v.5" /></>),
  check: (<><path d="m5 12 4.5 4.5L19 7" /></>),
  copiar: (<><rect x="8" y="8" width="12" height="12" rx="2" /><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3" /></>),
  zoomMas: (<><circle cx="11" cy="11" r="6.5" /><path d="m20 20-4.2-4.2M8.5 11h5M11 8.5v5" /></>),
  zoomMenos: (<><circle cx="11" cy="11" r="6.5" /><path d="m20 20-4.2-4.2M8.5 11h5" /></>),
  expandir: (<><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" /></>),
  contraer: (<><path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5" /></>),
  info: (<><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8v.5" /></>),
  izq: (<><path d="m15 18-6-6 6-6" /></>),
  der: (<><path d="m9 18 6-6-6-6" /></>),
  abajo: (<><path d="m6 9 6 6 6-6" /></>),
  boquilla: (<><circle cx="12" cy="12" r="4" /><path d="M12 2v6M4 12H2M22 12h-2M12 22v-2" /><circle cx="12" cy="12" r="8.5" strokeDasharray="2 3" /></>),
  archivo: (<><path d="M6 3h8l5 5v13H6z" /><path d="M14 3v5h5" /></>),
  clip: (<><path d="m20.5 11.2-8.3 8.3a5.2 5.2 0 0 1-7.4-7.4l8.6-8.6a3.4 3.4 0 0 1 4.9 4.9l-8.6 8.6a1.7 1.7 0 0 1-2.4-2.4l7.9-7.9" /></>),
  enlace: (<><path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1" /><path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1" /></>),
  teclado: (<><rect x="2" y="6" width="20" height="12" rx="2" /><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10" /></>),
  db: (<><ellipse cx="12" cy="5.5" rx="7.5" ry="2.5" /><path d="M4.5 5.5v13c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5v-13M4.5 12c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5" /></>),
  delta: (<><path d="M12 4 3 20h18z" /></>),
  papelera: (<><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3" /></>),
  historial: (<><path d="M3.5 12a8.5 8.5 0 1 0 2.6-6.1" /><path d="M3 4v4.5h4.5" /><path d="M12 7.5V12l3 2" /></>),
  dividir: (<><rect x="3" y="4" width="18" height="16" rx="2.5" /><path d="M13 4v16" /><path d="M13 4h5.5A2.5 2.5 0 0 1 21 6.5v11a2.5 2.5 0 0 1-2.5 2.5H13z" fill="currentColor" stroke="none" opacity=".18" /></>),
  flotar: (<><rect x="3" y="4" width="18" height="16" rx="2.5" /><rect x="11" y="10" width="7.5" height="7" rx="1.5" /></>),
  enviar: (<><path d="M12 19V5" /><path d="m6 11 6-6 6 6" /></>),
  parar: (<><rect x="6.5" y="6.5" width="11" height="11" rx="2" fill="currentColor" stroke="none" /></>),
  chat: (<><path d="M21 12a8 8 0 0 1-8 8H5l-2 2V12a8 8 0 1 1 18 0z" /><path d="M8.5 11.5h7M8.5 14.5h4.5" /></>),
};

export function Icon({ n, s = 18, w = 1.7, className }: { n: keyof typeof P | string; s?: number; w?: number; className?: string }) {
  return (
    <svg className={className} width={s} height={s} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={w}
      strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {P[n]}
    </svg>
  );
}
