// Motor del visor: un único renderizador three.js para todas las pestañas. Cada pestaña es un Modelo3D con su grupo,
// su cámara guardada y su estado (ocultos, aislados). web-ifc trabaja en un worker (ifc.worker.ts).
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import type { AWorker, Boquilla, DeWorker, ElemMeta, GeoChunk, Propiedades } from "./tipos";

export interface ModeloInfo {
  id: string;
  schema: string;
  project: string | null;
  lengthUnit: string;
  elements: ElemMeta[];
  nozzles: Boquilla[];
  porTipo: [string, number[]][];
  triangles: number;
  mmPorUnidad: number;
  sizeMm: { x: number; y: number; z: number };   // x/y en planta, z = altura (convención IFC)
}

export type Vista = "iso" | "planta" | "N" | "S" | "E" | "O";
export type Eje = "x" | "y" | "z";

export interface Medida { id: number; mm: number; dz: number }
/** idA: el elemento en A (la base, el original); idB: en B (la revisión). */
export interface ItemCmp { key: string; nombre: string; tipo: string; clase: "mod" | "mov" | "add" | "del"; idA?: number; idB?: number; dMm?: number }
export interface ResumenCmp {
  iguales: number; mod: number; mov: number; add: number; del: number; lista: ItemCmp[];
  dimsA: ModeloInfo["sizeMm"]; dimsB: ModeloInfo["sizeMm"]; modo: "coord" | "centro"; movComun: number | null;
  idA: string; idB: string;   // qué modelo hace de A y cuál de B (el activo puede ser cualquiera de los dos)
}
/** Qué se ve al comparar: los dos superpuestos con las diferencias en color, o solo A o solo B con sus colores. */
export type VistaCmp = "sup" | "a" | "b";

interface Modelo3D {
  id: string;
  group: THREE.Group;
  meshes: Map<number, THREE.Mesh>;
  meta: Map<number, ElemMeta>;
  bbox: THREE.Box3;
  coord: THREE.Matrix4;
  info?: ModeloInfo;
  cam?: { pos: THREE.Vector3; target: THREE.Vector3; zoom: number; ortho: boolean };
  hidden: Set<number>;
  aislados: Set<number> | null;
  tiposOcultos: Set<string>;
  conAristas: boolean;
}

const C = { lima: 0xc6eb2f, tinta: 0x0e0e10, rojo: 0xd7263d, verde: 0x2e9e3e, ambar: 0xe3a008, gris: 0xd5d6db };
const OFFSET = { polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 };

export class Engine {
  readonly renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camP: THREE.PerspectiveCamera;
  private camO: THREE.OrthographicCamera;
  private cam: THREE.PerspectiveCamera | THREE.OrthographicCamera;
  private controls: OrbitControls;
  private ray = new THREE.Raycaster();
  private worker: Worker;
  private modelos = new Map<string, Modelo3D>();
  private activo: Modelo3D | null = null;
  private cargas = new Map<string, { resolve: (i: ModeloInfo) => void; reject: (e: Error) => void; onProgress?: (fase: string, f: number) => void }>();
  private propsPend = new Map<number, (p: Propiedades) => void>();
  private reqId = 0;
  private sucio = true;
  private raf = 0;
  private ro: ResizeObserver;
  private grid: THREE.GridHelper | null = null;
  private plano = new THREE.Plane(new THREE.Vector3(0, -1, 0), 0);
  private planoVis: THREE.Mesh;
  private corte: { on: boolean; eje: Eje; t: number; flip: boolean } = { on: false, eje: "y", t: 0.5, flip: false };
  private rosa: THREE.Group | null = null;
  private rosaOn = true;
  private rosaLabels: { el: HTMLElement; p: THREE.Vector3 }[] = [];
  private medir = false;
  private medPend: THREE.Vector3 | null = null;
  private medidas: { id: number; obj: THREE.Object3D; el: HTMLElement; mid: THREE.Vector3 }[] = [];
  private medCursor: THREE.Mesh;
  private sel: number | null = null;
  private hov: number | null = null;
  private resaltados = new Set<number>();
  private xray = false;
  private aristas = true;
  // comparación: «otro» se superpone al activo; el activo hace de A (base) o de B (revisión)
  private cmp: {
    otro: Modelo3D; activoEsA: boolean; claseActivo: Map<number, string>; claseOtro: Map<number, string>;
    vista: VistaCmp; comunes: boolean; foco: { idA?: number; idB?: number } | null;
  } | null = null;
  private brujula: HTMLElement | null = null;
  readonly mats: Record<string, THREE.Material>;
  private matsOpac = new Map<number, THREE.Material>();
  private todosMats: THREE.Material[] = [];
  private down: { x: number; y: number } | null = null;

  onSelect?: (id: number | null) => void;
  onHover?: (id: number | null) => void;
  onCoords?: (mm: [number, number, number] | null) => void;
  onMedidas?: (m: Medida[]) => void;

  constructor(private host: HTMLElement, private overlay: HTMLElement) {
    this.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, alpha: false });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setClearColor(0xffffff, 1);
    this.renderer.localClippingEnabled = true;
    host.appendChild(this.renderer.domElement);
    this.renderer.domElement.tabIndex = 0;

    this.camP = new THREE.PerspectiveCamera(40, 1, 0.01, 10000);
    this.camO = new THREE.OrthographicCamera(-1, 1, 1, -1, -10000, 10000);
    this.cam = this.camP;
    this.camP.position.set(10, 8, 10);
    this.scene.add(this.camP, this.camO);
    for (const cam of [this.camP, this.camO]) {
      const luz = new THREE.DirectionalLight(0xffffff, 1.6);
      luz.position.set(0.4, 1, 0.6);
      cam.add(luz);
    }
    this.scene.add(new THREE.HemisphereLight(0xffffff, 0xb9bac0, 1.5));

    this.controls = new OrbitControls(this.cam, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.12;
    this.controls.screenSpacePanning = true;
    this.controls.addEventListener("change", () => (this.sucio = true));

    const lam = (o: THREE.MeshLambertMaterialParameters) => this.reg(new THREE.MeshLambertMaterial({ side: THREE.DoubleSide, ...OFFSET, ...o }));
    this.mats = {
      base: lam({ vertexColors: true }),
      sel: lam({ color: C.lima, emissive: 0x3a4a00, emissiveIntensity: 0.35 }),
      hover: lam({ color: 0xe9f8a8, emissive: 0x2a3300, emissiveIntensity: 0.15 }),
      ghost: lam({ color: C.gris, transparent: true, opacity: 0.09, depthWrite: false }),
      gris: lam({ color: 0xe4e5e9, transparent: true, opacity: 0.55, depthWrite: false }),
      rojo: lam({ color: C.rojo, transparent: true, opacity: 0.55, depthWrite: false }),
      rojoS: lam({ color: C.rojo }),
      verde: lam({ color: C.verde }),
      ambar: lam({ color: C.ambar }),
      ambarSuave: lam({ color: 0xf1d38a, transparent: true, opacity: 0.6, depthWrite: false }),
      arista: this.reg(new THREE.LineBasicMaterial({ color: C.tinta, transparent: true, opacity: 0.42 })),
    };

    this.planoVis = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), new THREE.MeshBasicMaterial({ color: C.lima, transparent: true, opacity: 0.12, side: THREE.DoubleSide, depthWrite: false }));
    this.planoVis.add(new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.PlaneGeometry(1, 1)), new THREE.LineBasicMaterial({ color: C.tinta })));
    this.planoVis.visible = false;
    this.scene.add(this.planoVis);

    this.medCursor = new THREE.Mesh(new THREE.SphereGeometry(1, 16, 12), new THREE.MeshBasicMaterial({ color: C.tinta, depthTest: false }));
    this.medCursor.renderOrder = 10;
    this.medCursor.visible = false;
    this.scene.add(this.medCursor);

    this.worker = new Worker(new URL("./ifc.worker.ts", import.meta.url), { type: "module" });
    this.worker.onmessage = (e: MessageEvent<DeWorker>) => this.mensaje(e.data);

    this.ro = new ResizeObserver(() => this.redimensionar());
    this.ro.observe(host);
    this.redimensionar();
    this.eventos();
    const loop = () => {
      this.raf = requestAnimationFrame(loop);
      if (this.controls.update() || this.sucio) this.pintar();
    };
    loop();
  }

  private reg<T extends THREE.Material>(m: T): T {
    this.todosMats.push(m);
    return m;
  }

  dispose() {
    // las etiquetas de la rosa y de las medidas son HTML del overlay, que sobrevive al motor (recarga en caliente)
    this.rosaLabels.forEach((l) => l.el.remove());
    this.medidas.forEach((m) => m.el.remove());
    cancelAnimationFrame(this.raf);
    this.ro.disconnect();
    this.worker.terminate();
    this.controls.dispose();
    this.renderer.dispose();
    this.renderer.domElement.remove();
  }

  // ---------------------------------------------------------------- carga

  cargar(id: string, buffer: ArrayBuffer, onProgress?: (fase: string, f: number) => void): Promise<ModeloInfo> {
    const m: Modelo3D = {
      id, group: new THREE.Group(), meshes: new Map(), meta: new Map(), bbox: new THREE.Box3(), coord: new THREE.Matrix4(),
      hidden: new Set(), aislados: null, tiposOcultos: new Set(), conAristas: false,
    };
    m.group.name = id;
    this.modelos.set(id, m);
    return new Promise((resolve, reject) => {
      this.cargas.set(id, { resolve, reject, onProgress });
      this.worker.postMessage({ type: "load", id, buffer } satisfies AWorker, [buffer]);
    });
  }

  private mensaje(d: DeWorker) {
    if (d.type === "progress") {
      this.cargas.get(d.id)?.onProgress?.(d.phase, d.total ? d.done / d.total : 0);
    } else if (d.type === "geo") {
      const m = this.modelos.get(d.id);
      if (m) this.anadirGeo(m, d.chunk);
    } else if (d.type === "done") {
      const m = this.modelos.get(d.id);
      const p = this.cargas.get(d.id);
      if (!m || !p) return;
      for (const e of d.elements) m.meta.set(e.id, e);
      m.coord.fromArray(d.coord);
      m.bbox.setFromObject(m.group);
      const size = m.bbox.getSize(new THREE.Vector3());
      const maxDim = Math.max(size.x, size.y, size.z);
      const mmPorUnidad = maxDim > 300 ? 1 : 1000;
      const porTipo = new Map<string, number[]>();
      let tris = 0;
      for (const e of d.elements) porTipo.set(e.type, [...(porTipo.get(e.type) || []), e.id]);
      for (const mesh of m.meshes.values()) tris += (mesh.geometry.index?.count || 0) / 3;
      m.info = {
        id: d.id, schema: d.schema, project: d.project, lengthUnit: d.lengthUnit, elements: d.elements, nozzles: d.nozzles,
        porTipo: [...porTipo.entries()].sort((a, b) => b[1].length - a[1].length), triangles: tris, mmPorUnidad,
        sizeMm: { x: size.x * mmPorUnidad, y: size.z * mmPorUnidad, z: size.y * mmPorUnidad },
      };
      this.cargas.delete(d.id);
      if (this.activo === m) { this.encuadrar(); this.prepararEscena(); }
      this.construirAristas(m);
      p.resolve(m.info);
    } else if (d.type === "props") {
      this.propsPend.get(d.reqId)?.(d.props);
      this.propsPend.delete(d.reqId);
    } else if (d.type === "error") {
      if (d.id && this.cargas.has(d.id)) { this.cargas.get(d.id)!.reject(new Error(d.message)); this.cargas.delete(d.id); this.modelos.delete(d.id); }
      if (d.reqId != null) this.propsPend.delete(d.reqId);
    }
  }

  private anadirGeo(m: Modelo3D, c: GeoChunk) {
    const nV = c.pos.length / 3;
    for (let i = 0; i < c.col.length; i++) c.col[i] = srgbALineal(c.col[i]);
    for (let k = 0; k < c.ids.length; k++) {
      const vs = c.vStart[k], ve = k + 1 < c.ids.length ? c.vStart[k + 1] : nV;
      const is = c.iStart[k], ie = k + 1 < c.ids.length ? c.iStart[k + 1] : c.idx.length;
      if (ve <= vs || ie <= is) continue;
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.BufferAttribute(c.pos.subarray(vs * 3, ve * 3), 3));
      g.setAttribute("normal", new THREE.BufferAttribute(c.nor.subarray(vs * 3, ve * 3), 3));
      g.setAttribute("color", new THREE.BufferAttribute(c.col.subarray(vs * 3, ve * 3), 3));
      const n = ie - is;
      const idx = ve - vs < 65535 ? new Uint16Array(n) : new Uint32Array(n);
      for (let j = 0; j < n; j++) idx[j] = c.idx[is + j] - vs;
      g.setIndex(new THREE.BufferAttribute(idx, 1));
      g.computeBoundingBox();
      g.computeBoundingSphere();
      const op = c.opacity[k];
      const mat = op < 0.999 ? this.matOpacidad(op) : this.mats.base;
      const mesh = new THREE.Mesh(g, mat);
      mesh.userData = { id: c.ids[k], mat0: mat };
      mesh.matrixAutoUpdate = false;
      m.meshes.set(c.ids[k], mesh);
      m.group.add(mesh);
    }
    if (this.activo === m) {
      if (m.meshes.size && m.meshes.size === c.ids.length) { m.bbox.setFromObject(m.group); this.encuadrar(); }
      this.sucio = true;
    }
  }

  private matOpacidad(op: number) {
    const k = Math.round(op * 20) / 20;
    if (!this.matsOpac.has(k)) {
      const mt = this.reg(new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide, transparent: true, opacity: Math.max(k, 0.15), depthWrite: false }));
      mt.clippingPlanes = this.corte.on ? [this.plano] : null;
      this.matsOpac.set(k, mt);
    }
    return this.matsOpac.get(k)!;
  }

  /** Aristas en tinta (aspecto de plano técnico): solo en modelos manejables, por tandas para no bloquear. */
  private construirAristas(m: Modelo3D) {
    if (!m.info || m.info.triangles > 600_000 || m.meshes.size > 6000) return;
    const meshes = [...m.meshes.values()];
    let i = 0;
    const tanda = () => {
      const fin = Math.min(i + 150, meshes.length);
      for (; i < fin; i++) {
        const mesh = meshes[i];
        const l = new THREE.LineSegments(new THREE.EdgesGeometry(mesh.geometry, 28), this.mats.arista);
        l.matrixAutoUpdate = false;
        l.raycast = () => {};
        l.visible = this.aristas;
        mesh.add(l);
      }
      this.sucio = true;
      if (i < meshes.length) setTimeout(tanda, 0);
      else m.conAristas = true;
    };
    tanda();
  }

  info(id: string) {
    return this.modelos.get(id)?.info;
  }

  cerrar(id: string) {
    const m = this.modelos.get(id);
    if (!m) return;
    // si aún se estaba leyendo, la promesa de carga no queda colgada
    const pend = this.cargas.get(id);
    if (pend) { pend.reject(new Error("Carga cancelada")); this.cargas.delete(id); }
    if (this.cmp && (this.cmp.otro === m || this.activo === m)) this.terminarComparacion();
    if (this.activo === m) { this.scene.remove(m.group); this.activo = null; }
    m.group.traverse((o) => { if ((o as THREE.Mesh).geometry) (o as THREE.Mesh).geometry.dispose(); });
    this.modelos.delete(id);
    this.worker.postMessage({ type: "close", id } satisfies AWorker);
    this.sucio = true;
  }

  propiedades(id: string, expressID: number): Promise<Propiedades> {
    const reqId = ++this.reqId;
    return new Promise((resolve) => {
      this.propsPend.set(reqId, resolve);
      this.worker.postMessage({ type: "props", id, reqId, expressID } satisfies AWorker);
    });
  }

  // ---------------------------------------------------------------- pestañas

  mostrar(id: string | null) {
    if (this.activo?.id === id) return;
    if (this.cmp) this.terminarComparacion();
    if (this.activo) {
      this.activo.cam = { pos: this.cam.position.clone(), target: this.controls.target.clone(), zoom: this.cam.zoom, ortho: this.cam === this.camO };
      this.scene.remove(this.activo.group);
    }
    this.sel = null; this.hov = null; this.resaltados.clear();
    this.limpiarMedidas();
    this.activo = id ? this.modelos.get(id) || null : null;
    if (this.activo) {
      this.scene.add(this.activo.group);
      const c = this.activo.cam;
      if (c) {
        this.setOrto(c.ortho, false);
        this.cam.position.copy(c.pos); this.controls.target.copy(c.target); this.cam.zoom = c.zoom; this.cam.updateProjectionMatrix();
      } else if (!this.activo.bbox.isEmpty()) this.encuadrar();
      this.prepararEscena();
      this.refrescar();
    }
    this.sucio = true;
  }

  /** Rejilla del suelo, rosa de orientación y corte según el modelo activo. */
  private prepararEscena() {
    const m = this.activo;
    if (this.grid) { this.scene.remove(this.grid); this.grid.geometry.dispose(); this.grid = null; }
    if (this.rosa) { this.scene.remove(this.rosa); this.rosa = null; }
    this.rosaLabels.forEach((l) => l.el.remove());
    this.rosaLabels = [];
    if (!m || m.bbox.isEmpty()) return;
    const size = m.bbox.getSize(new THREE.Vector3());
    const c = m.bbox.getCenter(new THREE.Vector3());
    const lado = Math.max(size.x, size.z) * 3;
    const paso = niceStep(lado / 30);
    const div = Math.max(4, Math.round(lado / paso));
    this.grid = new THREE.GridHelper(div * paso, div, 0xd5d6db, 0xecedf0);
    this.grid.position.set(c.x, m.bbox.min.y - size.y * 0.002, c.z);
    (this.grid.material as THREE.Material).transparent = true;
    (this.grid.material as THREE.Material).opacity = 0.9;
    this.scene.add(this.grid);
    this.construirRosa(m);
    this.aplicarCorte();
  }

  private construirRosa(m: Modelo3D) {
    const size = m.bbox.getSize(new THREE.Vector3());
    const c = m.bbox.getCenter(new THREE.Vector3());
    const R = Math.max(size.x, size.z) * 0.5 * 1.45 + Math.max(size.x, size.z) * 0.05;
    const y = m.bbox.min.y + size.y * 0.004;
    const g = new THREE.Group();
    const pts: THREE.Vector3[] = [];
    for (let i = 0; i <= 128; i++) { const a = (i / 128) * Math.PI * 2; pts.push(new THREE.Vector3(c.x + R * Math.sin(a), y, c.z - R * Math.cos(a))); }
    const lm = new THREE.LineBasicMaterial({ color: C.tinta, transparent: true, opacity: 0.55 });
    g.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), lm));
    const ticks: THREE.Vector3[] = [];
    for (let d = 0; d < 360; d += 5) {
      const a = THREE.MathUtils.degToRad(d);
      const len = d % 90 === 0 ? 0.12 : d % 45 === 0 ? 0.08 : d % 15 === 0 ? 0.05 : 0.025;
      const s = Math.sin(a), co = Math.cos(a);
      ticks.push(new THREE.Vector3(c.x + R * s, y, c.z - R * co), new THREE.Vector3(c.x + R * (1 - len) * s, y, c.z - R * (1 - len) * co));
    }
    g.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(ticks), lm));
    // flecha del norte (lima con filo de tinta)
    const flecha = new THREE.Shape();
    const w = R * 0.05;
    flecha.moveTo(0, R * 1.16); flecha.lineTo(-w, R * 1.02); flecha.lineTo(w, R * 1.02); flecha.closePath();
    const fm = new THREE.Mesh(new THREE.ShapeGeometry(flecha), new THREE.MeshBasicMaterial({ color: C.lima, side: THREE.DoubleSide }));
    fm.rotation.x = -Math.PI / 2;
    fm.position.set(c.x, y, c.z);
    g.add(fm);
    const card: [number, string][] = [[0, "0° N"], [90, "90° E"], [180, "180° S"], [270, "270° O"]];
    for (const [d, t] of card) this.etiquetaRosa(t, d, R * 1.24, c, y, "card");
    // boquillas sobre la rosa, como en un plano de orientación (VESOR)
    const marcas: THREE.Vector3[] = [];
    for (const n of m.info?.nozzles || []) {
      if (n.orientation == null || n.location === "top_head" || n.location === "bottom_head") continue;
      const a = THREE.MathUtils.degToRad(n.orientation);
      marcas.push(new THREE.Vector3(c.x + R * 0.86 * Math.sin(a), y, c.z - R * 0.86 * Math.cos(a)), new THREE.Vector3(c.x + R * Math.sin(a), y, c.z - R * Math.cos(a)));
      this.etiquetaRosa(`${n.mark} ${Math.round(n.orientation)}°`, n.orientation, R * 0.76, c, y, "boq");
    }
    if (marcas.length) g.add(new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(marcas), new THREE.LineBasicMaterial({ color: 0x6c8a00 })));
    g.visible = this.rosaOn;
    g.traverse((o) => (o.raycast = () => {}));
    this.rosa = g;
    this.scene.add(g);
  }

  private etiquetaRosa(t: string, deg: number, r: number, c: THREE.Vector3, y: number, kind: "card" | "boq") {
    const a = THREE.MathUtils.degToRad(deg);
    const el = document.createElement("div");
    el.className = "rosa-l";
    el.textContent = t;
    if (kind === "boq") { el.style.background = "#C6EB2F"; el.style.boxShadow = "0 0 0 1px #0E0E10"; el.style.fontSize = "11px"; }
    el.style.display = this.rosaOn ? "" : "none";
    this.overlay.appendChild(el);
    this.rosaLabels.push({ el, p: new THREE.Vector3(c.x + r * Math.sin(a), y, c.z - r * Math.cos(a)) });
  }

  setRosa(on: boolean) {
    this.rosaOn = on;
    if (this.rosa) this.rosa.visible = on;
    this.rosaLabels.forEach((l) => (l.el.style.display = on ? "" : "none"));
    this.sucio = true;
  }

  setBrujula(el: HTMLElement | null) {
    this.brujula = el;
    this.sucio = true;
  }

  // ---------------------------------------------------------------- cámara

  private redimensionar() {
    const w = this.host.clientWidth, h = this.host.clientHeight;
    if (!w || !h) return;
    this.renderer.setSize(w, h, false);
    this.camP.aspect = w / h;
    this.camP.updateProjectionMatrix();
    this.ajustarOrto();
    this.sucio = true;
  }

  private ajustarOrto(r?: number) {
    const w = this.host.clientWidth || 1, h = this.host.clientHeight || 1;
    const half = r ?? (this.camO.top || 1);
    this.camO.left = (-half * w) / h; this.camO.right = (half * w) / h; this.camO.top = half; this.camO.bottom = -half;
    this.camO.updateProjectionMatrix();
  }

  setOrto(on: boolean, conservar = true) {
    const nueva = on ? this.camO : this.camP;
    if (nueva === this.cam) return;
    if (conservar) {
      nueva.position.copy(this.cam.position);
      if (on) {
        const dist = this.cam.position.distanceTo(this.controls.target);
        this.ajustarOrto(dist * Math.tan(THREE.MathUtils.degToRad(this.camP.fov / 2)));
        this.camO.zoom = 1;
      }
    }
    this.cam = nueva;
    this.controls.object = nueva;
    nueva.updateProjectionMatrix();
    this.sucio = true;
  }

  get orto() { return this.cam === this.camO; }

  private caja(ids?: number[]) {
    const m = this.activo;
    const b = new THREE.Box3();
    if (!m) return b;
    if (ids?.length) for (const id of ids) { const mesh = m.meshes.get(id); if (mesh) b.expandByObject(mesh); }
    else for (const mesh of m.meshes.values()) if (mesh.visible) b.expandByObject(mesh);
    if (b.isEmpty()) b.copy(m.bbox);
    if (this.cmp) b.expandByObject(this.cmp.otro.group);
    return b;
  }

  encuadrar(ids?: number[], dir?: THREE.Vector3, animar = false) {
    const b = this.caja(ids);
    if (b.isEmpty()) return;
    const s = b.getBoundingSphere(new THREE.Sphere());
    const r = Math.max(s.radius, 1e-3);
    const d = (dir ?? this.cam.position.clone().sub(this.controls.target)).normalize();
    if (!isFinite(d.x) || d.lengthSq() < 0.5) d.set(1, 0.8, 1).normalize();
    const dist = r / Math.sin(THREE.MathUtils.degToRad(this.camP.fov / 2)) * 1.32;
    const pos = s.center.clone().add(d.multiplyScalar(dist));
    this.camP.near = Math.max(dist / 1000, 1e-3); this.camP.far = dist * 50; this.camP.updateProjectionMatrix();
    this.camO.near = -dist * 50; this.camO.far = dist * 50;
    this.ajustarOrto(r * 1.32);
    this.camO.zoom = 1;
    this.camO.updateProjectionMatrix();
    if (animar) this.volar(pos, s.center);
    else { this.cam.position.copy(pos); this.controls.target.copy(s.center); }
    this.medCursor.scale.setScalar(r * 0.008);
    this.sucio = true;
  }

  vista(v: Vista) {
    const dirs: Record<Vista, THREE.Vector3> = {
      iso: new THREE.Vector3(1, 0.85, 1.15), planta: new THREE.Vector3(0, 1, 0.0001),
      N: new THREE.Vector3(0, 0, -1), S: new THREE.Vector3(0, 0, 1), E: new THREE.Vector3(1, 0, 0), O: new THREE.Vector3(-1, 0, 0),
    };
    this.encuadrar(undefined, dirs[v], true);
  }

  private volar(pos: THREE.Vector3, target: THREE.Vector3) {
    const p0 = this.cam.position.clone(), t0 = this.controls.target.clone();
    const t1 = performance.now();
    const paso = () => {
      const k = Math.min(1, (performance.now() - t1) / 450);
      const e = 1 - Math.pow(1 - k, 3);
      this.cam.position.lerpVectors(p0, pos, e);
      this.controls.target.lerpVectors(t0, target, e);
      this.sucio = true;
      if (k < 1) requestAnimationFrame(paso);
    };
    paso();
  }

  irA(id: number) {
    const m = this.activo;
    const mesh = m?.meshes.get(id);
    if (!m || !mesh) return;
    const b = new THREE.Box3().setFromObject(mesh);
    const s = b.getBoundingSphere(new THREE.Sphere());
    const r = Math.max(s.radius * 2.2, m.bbox.getSize(new THREE.Vector3()).length() * 0.12);
    const d = this.cam.position.clone().sub(this.controls.target).normalize();
    this.volar(s.center.clone().add(d.multiplyScalar(r / Math.sin(THREE.MathUtils.degToRad(this.camP.fov / 2)))), s.center);
  }

  // ---------------------------------------------------------------- estado visual

  /** Material de cada elemento según selección, resaltado, rayos X y comparación. */
  refrescar() {
    const m = this.activo;
    if (!m) return;
    const cmp = this.cmp;
    // al superponer: A (base) en rojo lo que se va, B (revisión) en verde lo nuevo y en ámbar lo que cambia;
    // lo igual se ve una sola vez, en gris, en el modelo activo (el que se puede seleccionar)
    const sup = !!cmp && cmp.vista === "sup";
    const pintarMesh = (mesh: THREE.Mesh, esOtro: boolean) => {
      const id = mesh.userData.id as number;
      const clase = sup ? (esOtro ? cmp!.claseOtro.get(id) || "same" : cmp!.claseActivo.get(id)) : undefined;
      const esA = esOtro ? !cmp?.activoEsA : !!cmp?.activoEsA;
      let mat: THREE.Material = mesh.userData.mat0;
      let vis = true;
      if (clase) {
        if (clase === "same") { mat = this.mats.gris; vis = !esOtro && cmp!.comunes; }
        else if (esA) mat = clase === "mod" ? this.mats.rojo : clase === "mov" ? this.mats.ghost : this.mats.rojoS;
        else mat = clase === "mod" ? this.mats.ambar : clase === "mov" ? this.mats.ambarSuave : this.mats.verde;
        const f = cmp!.foco;
        if (f && clase !== "same" && id === (esA ? f.idA : f.idB)) mat = this.mats.sel;
      }
      else if (this.xray) mat = this.mats.ghost;
      if (!esOtro && (id === this.sel || this.resaltados.has(id))) mat = this.mats.sel;
      else if (!esOtro && id === this.hov) mat = this.mats.hover;
      mesh.material = mat;
      if (!esOtro) vis = vis && !m.hidden.has(id) && !(m.aislados && !m.aislados.has(id)) && !m.tiposOcultos.has(m.meta.get(id)?.type || "");
      mesh.visible = vis;
      const linea = mesh.children[0] as THREE.LineSegments | undefined;
      if (linea) linea.visible = this.aristas && !this.xray && !clase;
    };
    // «solo A» / «solo B»: cada modelo con sus colores y el otro oculto
    const verActivo = !cmp || cmp.vista === "sup" || (cmp.vista === "a") === cmp.activoEsA;
    m.group.visible = verActivo;
    for (const mesh of m.meshes.values()) pintarMesh(mesh, false);
    if (cmp) {
      cmp.otro.group.visible = cmp.vista === "sup" || !verActivo;
      for (const mesh of cmp.otro.meshes.values()) pintarMesh(mesh, true);
    }
    this.sucio = true;
  }

  seleccionar(id: number | null) { this.sel = id; this.refrescar(); }
  resaltar(ids: number[]) { this.resaltados = new Set(ids); this.refrescar(); }
  setHover(id: number | null) { if (this.hov !== id) { this.hov = id; this.refrescar(); } }
  setXray(on: boolean) { this.xray = on; this.refrescar(); }
  setAristas(on: boolean) { this.aristas = on; this.refrescar(); }

  aislar(ids: number[] | null) {
    if (!this.activo) return;
    this.activo.aislados = ids && ids.length ? new Set(ids) : null;
    this.refrescar();
    if (ids?.length) this.encuadrar(ids, undefined, true);
  }

  ocultar(ids: number[]) {
    if (!this.activo) return;
    ids.forEach((i) => this.activo!.hidden.add(i));
    if (this.sel != null && ids.includes(this.sel)) this.sel = null;
    this.refrescar();
  }

  mostrarTodo() {
    if (!this.activo) return;
    this.activo.hidden.clear(); this.activo.aislados = null; this.activo.tiposOcultos.clear();
    this.refrescar();
  }

  setTipoVisible(tipo: string, vis: boolean) {
    if (!this.activo) return;
    if (vis) this.activo.tiposOcultos.delete(tipo); else this.activo.tiposOcultos.add(tipo);
    this.refrescar();
  }

  setVisible(id: number, vis: boolean) {
    if (!this.activo) return;
    if (vis) this.activo.hidden.delete(id); else this.activo.hidden.add(id);
    this.refrescar();
  }

  esVisible(id: number) {
    const m = this.activo;
    return !!m && !m.hidden.has(id) && !(m.aislados && !m.aislados.has(id)) && !m.tiposOcultos.has(m.meta.get(id)?.type || "");
  }

  // ---------------------------------------------------------------- corte

  setCorte(c: Partial<{ on: boolean; eje: Eje; t: number; flip: boolean }>) {
    this.corte = { ...this.corte, ...c };
    this.aplicarCorte();
  }

  private aplicarCorte() {
    const m = this.activo;
    const on = this.corte.on && !!m && !m.bbox.isEmpty();
    for (const mt of this.todosMats) { mt.clippingPlanes = on ? [this.plano] : null; mt.needsUpdate = true; }
    this.planoVis.visible = on;
    if (on && m) {
      const b = m.bbox, size = b.getSize(new THREE.Vector3()), c = b.getCenter(new THREE.Vector3());
      const ax = this.corte.eje;
      const lo = b.min[ax], hi = b.max[ax];
      const v = lo + (hi - lo) * this.corte.t;
      const n = new THREE.Vector3(ax === "x" ? -1 : 0, ax === "y" ? -1 : 0, ax === "z" ? -1 : 0);
      if (this.corte.flip) n.negate();
      this.plano.setFromNormalAndCoplanarPoint(n, new THREE.Vector3(ax === "x" ? v : c.x, ax === "y" ? v : c.y, ax === "z" ? v : c.z));
      this.planoVis.position.set(ax === "x" ? v : c.x, ax === "y" ? v : c.y, ax === "z" ? v : c.z);
      this.planoVis.rotation.set(ax === "y" ? -Math.PI / 2 : 0, ax === "x" ? Math.PI / 2 : 0, 0);
      const pad = 1.15;
      if (ax === "y") this.planoVis.scale.set(size.x * pad, size.z * pad, 1);
      else if (ax === "x") this.planoVis.scale.set(size.z * pad, size.y * pad, 1);
      else this.planoVis.scale.set(size.x * pad, size.y * pad, 1);
    }
    this.sucio = true;
  }

  /** Punto de la escena → coordenadas del IFC en mm (deshace COORDINATE_TO_ORIGIN y el giro Y-arriba de web-ifc). */
  aIfc(p: THREE.Vector3): [number, number, number] {
    const m = this.activo;
    const mmU = m?.info?.mmPorUnidad ?? 1000;
    const o = m ? p.clone().applyMatrix4(m.coord.clone().invert()) : p;
    return [o.x * mmU, -o.z * mmU, o.y * mmU];
  }

  /** Cota del corte en mm, en coordenadas del IFC (X, Y en planta; Z = elevación). */
  cotaCorte(): string {
    const m = this.activo;
    if (!m?.info) return "";
    const ax = this.corte.eje, b = m.bbox;
    const p = b.getCenter(new THREE.Vector3());
    p[ax] = b.min[ax] + (b.max[ax] - b.min[ax]) * this.corte.t;
    const [x, y, z] = this.aIfc(p);
    const [nombre, v] = ax === "y" ? ["Z", z] : ax === "x" ? ["X", x] : ["Y", y];
    return `${nombre} = ${Math.round(v).toLocaleString("es-ES")} mm`;
  }

  // ---------------------------------------------------------------- medir

  setMedir(on: boolean) {
    this.medir = on;
    this.medPend = null;
    this.medCursor.visible = false;
    this.renderer.domElement.style.cursor = on ? "crosshair" : "";
    this.sucio = true;
  }

  limpiarMedidas() {
    for (const md of this.medidas) { this.scene.remove(md.obj); md.el.remove(); }
    this.medidas = [];
    this.medPend = null;
    this.onMedidas?.([]);
    this.sucio = true;
  }

  private anadirMedida(a: THREE.Vector3, b: THREE.Vector3) {
    const mmU = this.activo?.info?.mmPorUnidad ?? 1000;
    const g = new THREE.Group();
    const lm = new THREE.LineBasicMaterial({ color: C.tinta, depthTest: false });
    const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([a, b]), lm);
    line.renderOrder = 9;
    g.add(line);
    for (const p of [a, b]) {
      const s = new THREE.Mesh(new THREE.SphereGeometry(1, 12, 8), new THREE.MeshBasicMaterial({ color: C.lima, depthTest: false }));
      s.scale.copy(this.medCursor.scale);
      s.position.copy(p);
      s.renderOrder = 10;
      g.add(s);
    }
    this.scene.add(g);
    const mm = a.distanceTo(b) * mmU;
    const dz = Math.abs(b.y - a.y) * mmU;
    const el = document.createElement("div");
    el.className = "medida";
    el.textContent = `${Math.round(mm).toLocaleString("es-ES")} mm${dz > 1 && Math.abs(dz - mm) > 1 ? ` · ΔZ ${Math.round(dz).toLocaleString("es-ES")}` : ""}`;
    this.overlay.appendChild(el);
    const id = Date.now();
    this.medidas.push({ id, obj: g, el, mid: a.clone().add(b).multiplyScalar(0.5) });
    this.onMedidas?.(this.medidas.map((x) => ({ id: x.id, mm: 0, dz: 0 })));
    this.sucio = true;
  }

  // ---------------------------------------------------------------- comparar

  /**
   * Superpone el modelo `idOtro` al activo y clasifica cada elemento de A (la base, el original) frente a B (la
   * revisión). `base` dice cuál de los dos es A: el activo (lo normal si es el original) o el otro.
   */
  comparar(idOtro: string, base: "activo" | "otro" = "activo", modo: "coord" | "centro" = "coord"): ResumenCmp | null {
    const act = this.activo, otro = this.modelos.get(idOtro);
    if (!act?.info || !otro?.info || act === otro) return null;
    if (this.cmp) this.terminarComparacion();
    // el otro en el sistema del activo
    otro.group.matrixAutoUpdate = false;
    if (modo === "coord") otro.group.matrix.copy(act.coord).multiply(otro.coord.clone().invert());
    else {
      const ca = act.bbox.getCenter(new THREE.Vector3()); ca.y = act.bbox.min.y;
      const co = otro.bbox.getCenter(new THREE.Vector3()); co.y = otro.bbox.min.y;
      otro.group.matrix.makeTranslation(ca.x - co.x, ca.y - co.y, ca.z - co.z);
    }
    otro.group.updateMatrixWorld(true);
    const bbO = new THREE.Box3().setFromObject(otro.group);
    if (modo === "coord" && !bbO.intersectsBox(act.bbox)) return this.comparar(idOtro, base, "centro");
    this.scene.add(otro.group);
    const activoEsA = base === "activo";
    const a = activoEsA ? act : otro, b = activoEsA ? otro : act;
    if (!a.info || !b.info) return null;

    const claves = (m: Modelo3D) => {
      const tags = new Map<string, number>();
      for (const e of m.meta.values()) if (e.tag) tags.set(e.tag, (tags.get(e.tag) || 0) + 1);
      const out = new Map<string, number>();
      const rep = new Map<string, number>();
      for (const e of m.meta.values()) {
        let k = e.tag && tags.get(e.tag) === 1 ? `T:${e.tag}` : e.globalId ? `G:${e.globalId}` : `N:${e.type}:${e.name}`;
        if (out.has(k)) { const n = (rep.get(k) || 1) + 1; rep.set(k, n); k = `${k}#${n}`; }
        out.set(k, e.id);
      }
      return out;
    };
    const ka = claves(a), kb = claves(b);
    const mmU = act.info.mmPorUnidad;   // las cajas salen en unidades de la escena, que son las del activo
    const tol = 2 / mmU;
    const boxDe = (m: Modelo3D, id: number) => { const mesh = m.meshes.get(id); return mesh ? new THREE.Box3().setFromObject(mesh) : null; };
    const claseA = new Map<number, string>(), claseB = new Map<number, string>();
    const lista: ItemCmp[] = [];
    let iguales = 0;
    for (const [k, idA] of ka) {
      const ea = a.meta.get(idA)!;
      const idB = kb.get(k);
      if (idB == null) { claseA.set(idA, "del"); lista.push({ key: k, nombre: ea.name || ea.tag || `#${idA}`, tipo: ea.type, clase: "del", idA }); continue; }
      const A = boxDe(a, idA), B = boxDe(b, idB);
      const igual = A && B && A.min.distanceTo(B.min) < tol && A.max.distanceTo(B.max) < tol;
      if (igual) { iguales++; claseA.set(idA, "same"); claseB.set(idB, "same"); }
      else {
        // misma forma (caja del mismo tamaño) en otra posición = desplazado: suele ser un cambio derivado
        const mismaForma = A && B && A.getSize(new THREE.Vector3()).distanceTo(B.getSize(new THREE.Vector3())) < tol;
        const clase = mismaForma ? "mov" : "mod";
        claseA.set(idA, clase); claseB.set(idB, clase);
        const d = A && B ? A.getCenter(new THREE.Vector3()).distanceTo(B.getCenter(new THREE.Vector3())) * mmU : undefined;
        lista.push({ key: k, nombre: ea.name || ea.tag || `#${idA}`, tipo: ea.type, clase, idA, idB, dMm: d });
      }
    }
    for (const [k, idB] of kb) if (!ka.has(k)) {
      const eb = b.meta.get(idB)!;
      claseB.set(idB, "add");
      lista.push({ key: k, nombre: eb.name || eb.tag || `#${idB}`, tipo: eb.type, clase: "add", idB });
    }
    this.cmp = {
      otro, activoEsA, claseActivo: activoEsA ? claseA : claseB, claseOtro: activoEsA ? claseB : claseA,
      vista: "sup", comunes: true, foco: null,
    };
    this.refrescar();
    this.encuadrar(undefined, undefined, true);
    const orden = { mod: 0, add: 1, del: 2, mov: 3 };
    lista.sort((x, y) => orden[x.clase] - orden[y.clase] || (y.dMm || 0) - (x.dMm || 0));
    // desplazamiento común de los «mov»: si todos se mueven lo mismo, es un único cambio de cota que arrastra al resto
    const movs = lista.filter((x) => x.clase === "mov");
    return {
      iguales, mod: lista.filter((x) => x.clase === "mod").length, mov: movs.length, add: lista.filter((x) => x.clase === "add").length,
      del: lista.filter((x) => x.clase === "del").length, lista, dimsA: a.info.sizeMm, dimsB: b.info.sizeMm, modo,
      movComun: movs.length > 1 && movs.every((x) => Math.abs((x.dMm || 0) - (movs[0].dMm || 0)) < 2) ? movs[0].dMm ?? null : null,
      idA: a.id, idB: b.id,
    };
  }

  terminarComparacion() {
    if (!this.cmp) return;
    const o = this.cmp.otro;
    this.scene.remove(o.group);
    o.group.visible = true;
    o.group.matrix.identity();
    o.group.updateMatrixWorld(true);
    for (const mesh of o.meshes.values()) { mesh.material = mesh.userData.mat0; mesh.visible = true; const l = mesh.children[0]; if (l) l.visible = this.aristas; }
    if (this.activo) this.activo.group.visible = true;
    this.cmp = null;
    this.refrescar();
  }

  /** Superponer, solo A o solo B (el parpadeo es alternar entre «a» y «b»). */
  setVistaCmp(v: VistaCmp) {
    if (!this.cmp || this.cmp.vista === v) return;
    this.cmp.vista = v;
    if (v === "b" ? this.cmp.activoEsA : v === "a" ? !this.cmp.activoEsA : false) { this.sel = null; this.hov = null; }
    this.refrescar();
  }

  /** Mostrar u ocultar lo que no cambia entre A y B, para quedarse solo con las diferencias. */
  setComunesCmp(on: boolean) {
    if (!this.cmp) return;
    this.cmp.comunes = on;
    this.refrescar();
  }

  enfocarCmp(it: ItemCmp | null) {
    const c = this.cmp;
    if (!c) return;
    c.foco = it ? { idA: it.idA, idB: it.idB } : null;
    this.refrescar();
    if (!it || !this.activo) return;
    // se vuela al elemento en el modelo que se está viendo (en «superponer», el del activo si lo tiene)
    const enActivo = c.activoEsA ? it.idA : it.idB, enOtro = c.activoEsA ? it.idB : it.idA;
    const verActivo = this.activo.group.visible, verOtro = c.otro.group.visible;
    const mesh = (verActivo && enActivo != null ? this.activo.meshes.get(enActivo) : undefined)
      ?? (verOtro && enOtro != null ? c.otro.meshes.get(enOtro) : undefined)
      ?? (enActivo != null ? this.activo.meshes.get(enActivo) : enOtro != null ? c.otro.meshes.get(enOtro) : undefined);
    if (!mesh) return;
    const s = new THREE.Box3().setFromObject(mesh).getBoundingSphere(new THREE.Sphere());
    const r = Math.max(s.radius * 2.2, this.activo.bbox.getSize(new THREE.Vector3()).length() * 0.12);
    const d = this.cam.position.clone().sub(this.controls.target).normalize();
    this.volar(s.center.clone().add(d.multiplyScalar(r / Math.sin(THREE.MathUtils.degToRad(this.camP.fov / 2)))), s.center);
  }

  // ---------------------------------------------------------------- ratón

  private pick(cx: number, cy: number): { id: number; p: THREE.Vector3; mesh: THREE.Mesh; face: THREE.Face | null } | null {
    const m = this.activo;
    if (!m || !m.group.visible) return null;   // comparando y viendo solo el otro modelo: nada que seleccionar
    const r = this.renderer.domElement.getBoundingClientRect();
    this.ray.setFromCamera(new THREE.Vector2(((cx - r.left) / r.width) * 2 - 1, -((cy - r.top) / r.height) * 2 + 1), this.cam);
    const objs: THREE.Object3D[] = [];
    for (const mesh of m.meshes.values()) if (mesh.visible && mesh.material !== this.mats.ghost) objs.push(mesh);
    if (!objs.length && this.xray) for (const mesh of m.meshes.values()) if (mesh.visible) objs.push(mesh);
    const hits = this.ray.intersectObjects(objs, false);
    for (const h of hits) {
      if (this.corte.on && this.plano.distanceToPoint(h.point) < 0) continue;
      return { id: (h.object as THREE.Mesh).userData.id, p: h.point, mesh: h.object as THREE.Mesh, face: h.face ?? null };
    }
    return null;
  }

  /** Imán a vértice: si el punto está cerca (en pantalla) de un vértice de la cara, se engancha a él. */
  private iman(h: NonNullable<ReturnType<Engine["pick"]>>): THREE.Vector3 {
    if (!h.face) return h.p;
    const pos = h.mesh.geometry.getAttribute("position") as THREE.BufferAttribute;
    const r = this.renderer.domElement.getBoundingClientRect();
    const scr = (v: THREE.Vector3) => { const p = v.clone().project(this.cam); return new THREE.Vector2((p.x + 1) * r.width / 2, (1 - p.y) * r.height / 2); };
    const sp = scr(h.p);
    let best = h.p, bd = 14;
    for (const i of [h.face.a, h.face.b, h.face.c]) {
      const v = new THREE.Vector3().fromBufferAttribute(pos, i).applyMatrix4(h.mesh.matrixWorld);
      const d = scr(v).distanceTo(sp);
      if (d < bd) { bd = d; best = v; }
    }
    return best;
  }

  private eventos() {
    const el = this.renderer.domElement;
    let rafMove = 0;
    el.addEventListener("pointerdown", (e) => { this.down = { x: e.clientX, y: e.clientY }; });
    el.addEventListener("pointermove", (e) => {
      if (e.buttons) return;
      cancelAnimationFrame(rafMove);
      rafMove = requestAnimationFrame(() => {
        const h = this.pick(e.clientX, e.clientY);
        if (this.medir) {
          this.medCursor.visible = !!h;
          if (h) this.medCursor.position.copy(this.iman(h));
          this.sucio = true;
        } else {
          const id = h?.id ?? null;
          if (id !== this.hov) { this.setHover(id); this.onHover?.(id); }
        }
        this.onCoords?.(h ? this.aIfc(h.p) : null);
      });
    });
    el.addEventListener("pointerleave", () => { this.setHover(null); this.onHover?.(null); this.onCoords?.(null); this.medCursor.visible = false; this.sucio = true; });
    el.addEventListener("pointerup", (e) => {
      if (!this.down || Math.hypot(e.clientX - this.down.x, e.clientY - this.down.y) > 4 || e.button !== 0) return;
      const h = this.pick(e.clientX, e.clientY);
      if (this.medir) {
        if (!h) return;
        const p = this.iman(h);
        if (!this.medPend) this.medPend = p;
        else { this.anadirMedida(this.medPend, p); this.medPend = null; }
        return;
      }
      this.sel = h?.id ?? null;
      this.refrescar();
      this.onSelect?.(this.sel);
    });
    el.addEventListener("dblclick", (e) => {
      const h = this.pick(e.clientX, e.clientY);
      if (h && !this.medir) this.irA(h.id);
    });
  }

  // ---------------------------------------------------------------- pintado

  private pintar() {
    this.sucio = false;
    this.renderer.render(this.scene, this.cam);
    const w = this.host.clientWidth, h = this.host.clientHeight;
    const proy = (p: THREE.Vector3, el: HTMLElement) => {
      const v = p.clone().project(this.cam);
      const fuera = v.z > 1 || v.z < -1;
      el.style.left = `${((v.x + 1) / 2) * w}px`;
      el.style.top = `${((1 - v.y) / 2) * h}px`;
      el.style.visibility = fuera ? "hidden" : "visible";
    };
    for (const md of this.medidas) proy(md.mid, md.el);
    if (this.rosaOn) for (const l of this.rosaLabels) proy(l.p, l.el);
    if (this.brujula) {
      // ángulo en pantalla del norte de planta (−Z en three = +Y en IFC)
      const o = this.controls.target.clone().project(this.cam);
      const n = this.controls.target.clone().add(new THREE.Vector3(0, 0, -1)).project(this.cam);
      const ang = Math.atan2(n.x - o.x, n.y - o.y);
      this.brujula.style.transform = `rotate(${ang}rad)`;
    }
  }

  captura(nombre: string) {
    this.pintar();
    const a = document.createElement("a");
    a.href = this.renderer.domElement.toDataURL("image/png");
    a.download = `${nombre}.png`;
    a.click();
  }
}

/** Los colores del IFC vienen en sRGB; three trabaja en lineal. */
function srgbALineal(c: number) {
  return c < 0.04045 ? c * 0.0773993808 : Math.pow(c * 0.9478672986 + 0.0521327014, 2.4);
}

function niceStep(x: number) {
  const p = Math.pow(10, Math.floor(Math.log10(x)));
  const f = x / p;
  return (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * p;
}
