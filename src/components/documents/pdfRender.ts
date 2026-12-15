import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';

type PdfJs = typeof import('pdfjs-dist');
let lib: Promise<PdfJs> | null = null;

/** pdf.js is large; load it only when a proposal actually has evidence. */
export function loadPdfJs(): Promise<PdfJs> {
  if (!lib) {
    lib = import('pdfjs-dist').then(mod => { // ?v=2: bust browsers that cached the worker with the wrong MIME type (assets are immutable).
      mod.GlobalWorkerOptions.workerSrc = `${workerUrl}?v=2`; return mod; });
  }
  return lib;
}

export async function openPdf(data: ArrayBuffer) {
  const pdfjs = await loadPdfJs();
  return pdfjs.getDocument({ data: new Uint8Array(data) }).promise;
}

export type PdfDoc = Awaited<ReturnType<typeof openPdf>>;

export async function drawPage(pdf: PdfDoc, pageNumber: number, canvas: HTMLCanvasElement, width: number) {
  const page = await pdf.getPage(pageNumber);
  const base = page.getViewport({ scale: 1 });
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  const viewport = page.getViewport({ scale: (width / base.width) * ratio });
  canvas.width = Math.floor(viewport.width);
  canvas.height = Math.floor(viewport.height);
  canvas.style.width = `${width}px`;
  canvas.style.height = `${Math.floor(viewport.height / ratio)}px`;
  const context = canvas.getContext('2d');
  if (!context) return;
  await page.render({ canvasContext: context, viewport }).promise;
}
