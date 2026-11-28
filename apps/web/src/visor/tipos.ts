// Mensajes entre el visor y el worker de web-ifc.

export interface ElemMeta {
  id: number;            // expressID
  type: string;          // IFCPIPEFITTING…
  name: string | null;
  tag: string | null;
  objectType: string | null;
  globalId: string | null;
}

export interface Boquilla {
  id: number;
  mark: string;
  nps: number | null;
  rating: string | null;
  facing: string | null;
  orientation: number | null;
  elevation: number | null;   // FaceZ en mm
  service: string | null;
  location: string | null;
}

export interface GeoChunk {
  ids: Int32Array;            // expressID de cada elemento
  vStart: Int32Array;         // primer vértice de cada elemento (en pos/3)
  iStart: Int32Array;         // primer índice de cada elemento
  opacity: Float32Array;
  pos: Float32Array;
  nor: Float32Array;
  col: Float32Array;
  idx: Uint32Array;
}

export interface Propiedades {
  attrs: [string, string][];
  psets: { name: string; props: [string, string][] }[];
}

export type DeWorker =
  | { type: "progress"; id: string; phase: string; done: number; total: number }
  | { type: "geo"; id: string; chunk: GeoChunk }
  | { type: "done"; id: string; schema: string; elements: ElemMeta[]; nozzles: Boquilla[]; coord: number[]; lengthUnit: string; project: string | null }
  | { type: "props"; reqId: number; props: Propiedades }
  | { type: "error"; id?: string; reqId?: number; message: string };

export type AWorker =
  | { type: "load"; id: string; buffer: ArrayBuffer }
  | { type: "props"; id: string; reqId: number; expressID: number }
  | { type: "close"; id: string };
