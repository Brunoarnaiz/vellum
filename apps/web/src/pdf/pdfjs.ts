// pdf.js configurado una sola vez (el worker va como asset aparte) para el visor y para contar páginas al subir.
import * as pdfjs from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";

pdfjs.GlobalWorkerOptions.workerSrc = workerUrl;

export { pdfjs };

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
