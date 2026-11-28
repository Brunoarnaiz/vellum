// Descargar el .ifc tal cual, para que el ingeniero lo abra en su visor (Navisworks, Solibri, BIMcollab, BlenderBIM…).
import { useCallback, useRef, useState } from "react";
import { api, type Modelo } from "../api";
import { useToast } from "../ui";

/** Nombre con el que se guarda: el del fichero, con el tag delante si no lo lleva (las muestras se llaman `revA.ifc`). */
export function nombreIfc(m: Modelo): string {
  const limpio = (s: string) => s.replace(/[^\w.-]+/g, "_");
  let f = limpio((m.file_name || "").trim()) || "modelo";
  if (!/\.ifc$/i.test(f)) f += ".ifc";
  const tag = m.tag ? limpio(m.tag) : "";
  return tag && !f.toLowerCase().includes(tag.toLowerCase()) ? `${tag}_${f}` : f;
}

/** Baja el IFC (URL firmada de Storage) y lo guarda. Pasa por un blob: el enlace firmado no lleva `download` y así
 *  un error de Storage no se guarda como si fuera el modelo. */
export async function descargarIfc(m: Modelo, file?: File): Promise<void> {
  let blob: Blob = file as Blob;
  if (!blob) {
    const r = await fetch(await api.urlModelo(m.id));
    if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
    blob = await r.blob();
  }
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = nombreIfc(m);
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}

/** `descargar(m)` con aviso al terminar o fallar; `descargando(id)` para desactivar el botón mientras baja. */
export function useDescargaIfc() {
  const toast = useToast();
  const enCurso = useRef(new Set<string>());
  const [, repintar] = useState(0);
  const descargar = useCallback(async (m: Modelo, file?: File) => {
    if (enCurso.current.has(m.id)) return;
    enCurso.current.add(m.id);
    repintar((x) => x + 1);
    try {
      await descargarIfc(m, file);
      toast({ text: `IFC descargado: ${nombreIfc(m)}`, kind: "ok" });
    } catch (err) {
      toast({ text: `No se pudo descargar el IFC: ${(err as Error).message || err}`, kind: "err" });
    } finally {
      enCurso.current.delete(m.id);
      repintar((x) => x + 1);
    }
  }, [toast]);
  const descargando = useCallback((id: string) => enCurso.current.has(id), []);
  return { descargar, descargando };
}
