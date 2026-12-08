// Xử lý ảnh chữ ký hoàn toàn trên trình duyệt (canvas): đọc mọi loại ảnh, xóa phông, cắt sát nét ký.

export const STAGE_W = 1200;
export const STAGE_H = 480;
const MAX_BYTES = 300 * 1024;

/** Đọc ảnh bất kỳ mà trình duyệt giải mã được (PNG, JPG, WebP, GIF, BMP, AVIF, HEIC trên Safari...). */
export async function loadImage(file: File): Promise<HTMLImageElement | ImageBitmap> {
  if (typeof createImageBitmap === 'function') {
    try { return await createImageBitmap(file); } catch { /* thử cách khác */ }
  }
  const url = URL.createObjectURL(file);
  try {
    return await new Promise<HTMLImageElement>((resolve, reject) => {
      const img = new Image();
      img.onload = () => resolve(img);
      img.onerror = () => reject(new Error('decode'));
      img.src = url;
    });
  } finally { setTimeout(() => URL.revokeObjectURL(url), 5000); }
}

export type Source = HTMLImageElement | ImageBitmap;
const dims = (s: Source) => ({
  w: 'naturalWidth' in s ? s.naturalWidth : s.width,
  h: 'naturalHeight' in s ? s.naturalHeight : s.height,
});

/** Màu phông: trung vị các điểm ở viền ảnh. */
export function estimateBackground(src: Source): [number, number, number] {
  const { w, h } = dims(src);
  const k = Math.min(1, 200 / Math.max(w, h));
  const c = document.createElement('canvas');
  c.width = Math.max(1, Math.round(w * k)); c.height = Math.max(1, Math.round(h * k));
  const ctx = c.getContext('2d', { willReadFrequently: true })!;
  ctx.drawImage(src, 0, 0, c.width, c.height);
  const d = ctx.getImageData(0, 0, c.width, c.height).data;
  const r: number[] = [], g: number[] = [], b: number[] = [];
  const add = (x: number, y: number) => { const i = (y * c.width + x) * 4; if (d[i + 3] > 128) { r.push(d[i]); g.push(d[i + 1]); b.push(d[i + 2]); } };
  for (let x = 0; x < c.width; x++) { add(x, 0); add(x, c.height - 1); }
  for (let y = 0; y < c.height; y++) { add(0, y); add(c.width - 1, y); }
  if (!r.length) return [255, 255, 255];
  const med = (a: number[]) => a.sort((x, y) => x - y)[a.length >> 1];
  return [med(r), med(g), med(b)];
}

export type View = { zoom: number; rotate: number; x: number; y: number };

/** Vẽ ảnh lên sân khấu theo xoay/thu phóng/dịch; phần ngoài ảnh tô màu phông. */
export function renderStage(canvas: HTMLCanvasElement, src: Source, bg: [number, number, number], v: View) {
  const { w, h } = dims(src);
  const ctx = canvas.getContext('2d')!;
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = `rgb(${bg[0]},${bg[1]},${bg[2]})`;
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  const fit = Math.min(canvas.width / w, canvas.height / h);
  ctx.translate(canvas.width / 2 + v.x, canvas.height / 2 + v.y);
  ctx.rotate((v.rotate * Math.PI) / 180);
  ctx.scale(fit * v.zoom, fit * v.zoom);
  ctx.drawImage(src, -w / 2, -h / 2);
}

/** Xóa phông: độ lệch màu so với phông -> độ trong suốt; giữ màu mực; cắt sát nét ký. Trả về PNG data URL. */
export function extractSignature(stage: HTMLCanvasElement, bg: [number, number, number], strength: number): string {
  const ctx = stage.getContext('2d', { willReadFrequently: true })!;
  const img = ctx.getImageData(0, 0, stage.width, stage.height);
  const d = img.data;
  const t0 = 6 + (100 - strength) * 0.5;   // ngưỡng bắt đầu coi là mực
  const t1 = t0 + 70;                       // từ đây là mực đặc
  let minX = stage.width, minY = stage.height, maxX = -1, maxY = -1;
  for (let y = 0; y < stage.height; y++) {
    for (let x = 0; x < stage.width; x++) {
      const i = (y * stage.width + x) * 4;
      const dist = Math.max(Math.abs(d[i] - bg[0]), Math.abs(d[i + 1] - bg[1]), Math.abs(d[i + 2] - bg[2]));
      const a = Math.max(0, Math.min(1, (dist - t0) / (t1 - t0)));
      if (a > 0) {
        // bỏ ảnh hưởng của phông để nét mảnh không bị viền sáng
        for (let k = 0; k < 3; k++) d[i + k] = Math.max(0, Math.min(255, bg[k] + (d[i + k] - bg[k]) / a));
        if (a > 0.25) { if (x < minX) minX = x; if (x > maxX) maxX = x; if (y < minY) minY = y; if (y > maxY) maxY = y; }
      }
      d[i + 3] = Math.round(a * 255);
    }
  }
  if (maxX < 0) return '';
  ctx.putImageData(img, 0, 0);
  const pad = 10;
  minX = Math.max(0, minX - pad); minY = Math.max(0, minY - pad);
  maxX = Math.min(stage.width - 1, maxX + pad); maxY = Math.min(stage.height - 1, maxY + pad);
  const out = document.createElement('canvas');
  out.width = maxX - minX + 1; out.height = maxY - minY + 1;
  out.getContext('2d')!.drawImage(stage, minX, minY, out.width, out.height, 0, 0, out.width, out.height);
  let url = out.toDataURL('image/png');
  // nén xuống dưới 300 KB bằng cách thu nhỏ dần
  let scale = 1;
  while (bytes(url) > MAX_BYTES && scale > 0.2) {
    scale *= 0.8;
    const s = document.createElement('canvas');
    s.width = Math.max(1, Math.round(out.width * scale)); s.height = Math.max(1, Math.round(out.height * scale));
    s.getContext('2d')!.drawImage(out, 0, 0, s.width, s.height);
    url = s.toDataURL('image/png');
  }
  return url;
}

export const bytes = (url: string) => Math.floor(((url.split(',')[1] || '').length * 3) / 4);
