// Familias de equipos (para agrupar en las pantallas de inicio) y su silueta técnica: virola con fondos 2:1, líneas de
// tangencia, eje de trazo y punto, boquillas con brida y soporte. Solo decorativa.
import type { ReactNode } from "react";
import type { Equipo } from "./api";
import { CLASE } from "./util";

export const FAMILIAS: [string, string][] = [
  ["COLUMN", "Columnas"], ["VERTICAL_VESSEL", "Recipientes verticales"], ["HORIZONTAL_VESSEL", "Recipientes horizontales"],
  ["TANK", "Tanques"], ["PUMP", "Bombas"], ["COMPRESSOR", "Compresores"], ["TURBINE", "Turbinas"], ["UNKNOWN", "Sin clasificar"],
];

export const familiaDe = (e: Equipo) => (e.equipment_class && CLASE[e.equipment_class] ? e.equipment_class : "UNKNOWN");

/** Las familias que tienen algún equipo, en el orden de FAMILIAS. */
export function agrupar(equipos: Equipo[]) {
  return FAMILIAS.map(([k, nombre]) => ({ k, nombre, es: equipos.filter((e) => familiaDe(e) === k) })).filter((f) => f.es.length > 0);
}

const AUX = { stroke: "var(--faint)", strokeWidth: 0.9 };
const EJE = { ...AUX, strokeDasharray: "7 2 1.5 2" };
const BRIDA = { strokeWidth: 2.2 };

/** Boquilla: tubuladura desde (x, y) en la dirección (dx, dy) y brida al final. */
function Boq({ x, y, dx = 0, dy = 0 }: { x: number; y: number; dx?: number; dy?: number }) {
  const fx = x + dx, fy = y + dy;
  return (
    <>
      <path d={`M${x} ${y}L${fx} ${fy}`} />
      <path d={dx ? `M${fx} ${fy - 2.6}v5.2` : `M${fx - 2.6} ${fy}h5.2`} {...BRIDA} />
    </>
  );
}

const DIB: Record<string, ReactNode> = {
  COLUMN: (
    <>
      <path d="M40 1v96" {...EJE} />
      <path d="M33 14h14M33 78h14" {...AUX} />
      {[24, 31, 38, 45, 52, 59, 66].map((y) => <path key={y} d={`M33 ${y}h14`} {...AUX} strokeDasharray="2 1.5" />)}
      <path d="M33 78V14a7 3.5 0 0 1 14 0v64a7 3.5 0 0 1-14 0Z" />
      <path d="M33 78v15M47 78v15M27 93.5h26" strokeWidth={1.4} />
      <path d="M36 87h8v4h-8z" {...AUX} />
      <Boq x={40} y={10.5} dy={-5} />
      <Boq x={47} y={20} dx={6} />
      <Boq x={33} y={42} dx={-6} />
      <Boq x={47} y={62} dx={6} />
      <Boq x={33} y={72} dx={-6} />
    </>
  ),
  VERTICAL_VESSEL: (
    <>
      <path d="M40 4v90" {...EJE} />
      <path d="M26 26h28M26 68h28" {...AUX} />
      <path d="M26 68V26a14 7 0 0 1 28 0v42a14 7 0 0 1-28 0Z" />
      <path d="M26 58v36M54 58v36M22 94h8M50 94h8" />
      <Boq x={40} y={19} dy={-7} />
      <Boq x={54} y={36} dx={7} />
      <Boq x={26} y={56} dx={-7} />
      <Boq x={40} y={75} dy={6} />
    </>
  ),
  HORIZONTAL_VESSEL: (
    <>
      <path d="M2 50h76" {...EJE} />
      <path d="M17 36v28M63 36v28" {...AUX} />
      <path d="M17 36h46a7 14 0 0 1 0 28H17a7 14 0 0 1 0-28Z" />
      <path d="M22 64.5 23 78M32 64.5 31 78M48 64.5 49 78M58 64.5 57 78M19 78h16M45 78h16" />
      <path d="M27 64.5V78M53 64.5V78" {...AUX} />
      <Boq x={30} y={36} dy={-7} />
      <Boq x={50} y={36} dy={-7} />
      <Boq x={40} y={64} dy={6} />
      <Boq x={70} y={50} dx={6} />
      <Boq x={10} y={50} dx={-6} />
    </>
  ),
  TANK: (
    <>
      <path d="M40 22v72" {...EJE} />
      <path d="M12 58h56M12 72h56" {...AUX} />
      <path d="M12 44 40 36l28 8v42H12Z" />
      <path d="M12 44h56" {...AUX} />
      <path d="M6 86.5h68" strokeWidth={2.2} />
      <path d="M68 86 74 52h-6" {...AUX} />
      <Boq x={40} y={36} dy={-6} />
      <Boq x={12} y={80} dx={-6} />
      <Boq x={68} y={50} dx={6} />
    </>
  ),
  PUMP: (
    <>
      <path d="M4 58h72" {...EJE} />
      <circle cx="27" cy="58" r="12" />
      <path d="M39 58h6M45 50h24v16H45Z" />
      <path d="M49 50v16M53 50v16M57 50v16" {...AUX} />
      <path d="M12 76h60M18 70v6M62 66v10M30 70v6" />
      <Boq x={27} y={46} dy={-8} />
      <Boq x={15} y={58} dx={-7} />
    </>
  ),
};
DIB.COMPRESSOR = DIB.PUMP;
DIB.TURBINE = DIB.PUMP;
// desplazamiento vertical para que el contorno de cada dibujo quede centrado en el recuadro (centro en y = 50)
const DY: Record<string, number> = { VERTICAL_VESSEL: -3, HORIZONTAL_VESSEL: -3.5, TANK: -8, PUMP: -7, COMPRESSOR: -7, TURBINE: -7 };

export function Silueta({ k, s = 64 }: { k: string; s?: number }) {
  return (
    <svg className="silueta" viewBox="0 0 80 100" width={s} height={s * 1.25} fill="none" stroke="currentColor" strokeWidth="1.4"
      strokeLinejoin="round" strokeLinecap="round" aria-hidden="true">
      <g transform={`translate(0 ${DY[k] ?? 0})`}>
        {DIB[k] ?? <><path d="M16 38h48v40H16Z" strokeDasharray="4 3" /><path d="M10 84h60" {...AUX} /></>}
      </g>
    </svg>
  );
}
