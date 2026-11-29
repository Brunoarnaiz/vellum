// pdf.js configurado una sola vez (el worker va como asset aparte) para el visor y para contar páginas al subir.
import * as pdfjs from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

export { pdfjs };

/** Páginas y texto de las primeras páginas de un PDF local: lo que lee Datum para saber de qué equipo es un adjunto
 * (el cajetín suele llevar el TAG). { paginas: null, texto: "" } si no se puede leer. */
export async function principio(file: File, hojas = 2, max = 4000): Promise<{ paginas: number | null; texto: string }> {
  try {
    const doc = await pdfjs.getDocument({ data: new Uint8Array(await file.arrayBuffer()) }).promise;
    const trozos: string[] = [];
    for (let i = 1; i <= Math.min(hojas, doc.numPages); i++) {
      const c = await (await doc.getPage(i)).getTextContent();
      trozos.push(c.items.map((it) => ("str" in it ? it.str : "")).join(" "));
    }
    const n = doc.numPages;
    await doc.destroy();
    return { paginas: n, texto: trozos.join(" ").replace(/\s+/g, " ").trim().slice(0, max) };
  } catch {
    return { paginas: null, texto: "" };
  }
}

/** Número de páginas de un PDF local (documents.page_count); null si no es PDF o no se puede leer. */
export async function paginas(file: File): Promise<number | null> {
  if (!/\.pdf$/i.test(file.name)) return null;
  try {
    const doc = await pdfjs.getDocument({ data: new Uint8Array(await file.arrayBuffer()) }).promise;
    const n = doc.numPages;
    await doc.destroy();
    return n;
  } catch {
    return null;
  }
}
