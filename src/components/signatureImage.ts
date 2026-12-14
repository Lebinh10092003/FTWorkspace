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

/** Màu phông: màu phổ biến nhất ở viền ảnh; vùng trong suốt coi là phông trắng. */
export function estimateBackground(src: Source): [number, number, number] {
  const { w, h } = dims(src);
  const k = Math.min(1, 200 / Math.max(w, h));
  const c = document.createElement('canvas');
  c.width = Math.max(1, Math.round(w * k)); c.height = Math.max(1, Math.round(h * k));
  const ctx = c.getContext('2d', { willReadFrequently: true })!;
  ctx.drawImage(src, 0, 0, c.width, c.height);
  const d = ctx.getImageData(0, 0, c.width, c.height).data;
  // Gom viền theo ô độ sáng; lấy ô nhiều điểm nhất để nét mực chạm viền không kéo màu phông theo.
  const bins = new Map<number, { n: number; r: number; g: number; b: number }>();
  const add = (x: number, y: number) => {
    const i = (y * c.width + x) * 4;
    const R = d[i + 3] > 128 ? d[i] : 255, G = d[i + 3] > 128 ? d[i + 1] : 255, B = d[i + 3] > 128 ? d[i + 2] : 255;
    const key = (0.299 * R + 0.587 * G + 0.114 * B) >> 4;
    const bin = bins.get(key) || { n: 0, r: 0, g: 0, b: 0 };
    bin.n++; bin.r += R; bin.g += G; bin.b += B; bins.set(key, bin);
  };
  for (let x = 0; x < c.width; x++) { add(x, 0); add(x, c.height - 1); }
  for (let y = 0; y < c.height; y++) { add(0, y); add(c.width - 1, y); }
  let best: { n: number; r: number; g: number; b: number } | undefined;
  for (const bin of bins.values()) if (!best || bin.n > best.n) best = bin;
  if (!best) return [255, 255, 255];
  return [Math.round(best.r / best.n), Math.round(best.g / best.n), Math.round(best.b / best.n)];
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

/** Lọc cực đại phân tách (đóng hình thái): xóa nét tối mảnh, giữ phông sáng. */
function maxFilter(src: Float32Array, w: number, h: number, r: number): Float32Array {
  const tmp = new Float32Array(w * h), out = new Float32Array(w * h);
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      let m = 0; const a = Math.max(0, x - r), b = Math.min(w - 1, x + r);
      for (let k = a; k <= b; k++) { const v = src[y * w + k]; if (v > m) m = v; }
      tmp[y * w + x] = m;
    }
  }
  for (let x = 0; x < w; x++) {
    for (let y = 0; y < h; y++) {
      let m = 0; const a = Math.max(0, y - r), b = Math.min(h - 1, y + r);
      for (let k = a; k <= b; k++) { const v = tmp[k * w + x]; if (v > m) m = v; }
      out[y * w + x] = m;
    }
  }
  return out;
}

function boxBlur(src: Float32Array, w: number, h: number, r: number): Float32Array {
  const tmp = new Float32Array(w * h), out = new Float32Array(w * h);
  for (let y = 0; y < h; y++) {
    let sum = 0, n = 0;
    for (let x = -r; x < w; x++) {
      const add = x + r, del = x - r - 1;
      if (add < w) { sum += src[y * w + add]; n++; }
      if (del >= 0) { sum -= src[y * w + del]; n--; }
      if (x >= 0) tmp[y * w + x] = sum / n;
    }
  }
  for (let x = 0; x < w; x++) {
    let sum = 0, n = 0;
    for (let y = -r; y < h; y++) {
      const add = y + r, del = y - r - 1;
      if (add < h) { sum += tmp[add * w + x]; n++; }
      if (del >= 0) { sum -= tmp[del * w + x]; n--; }
      if (y >= 0) out[y * w + x] = sum / n;
    }
  }
  return out;
}

/** Bản đồ phông cục bộ (độ sáng): theo dõi được bóng đổ / ánh sáng không đều. */
function backgroundMap(lum: Float32Array, w: number, h: number, r: number): Float32Array {
  return boxBlur(maxFilter(lum, w, h, r), w, h, r);
}

type Ink = { alpha: Float32Array; lum: Float32Array; bg: Float32Array };

/** Tính "độ mực" từng điểm: tối hơn phông cục bộ và (có màu mực HOẶC rất tối) -> loại nếp nhăn/bóng xám.
 *  Vùng trong suốt của ảnh nguồn không phải mực: coi như phông khi tính độ sáng và nhân vào alpha cuối. */
function inkMap(d: Uint8ClampedArray, w: number, h: number, r: number, t0: number, t1: number): Ink {
  const n = w * h, lum = new Float32Array(n), sa = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    sa[i] = d[i * 4 + 3] / 255;
    const l = 0.299 * d[i * 4] + 0.587 * d[i * 4 + 1] + 0.114 * d[i * 4 + 2];
    lum[i] = 255 + (l - 255) * sa[i];
  }
  const bg = backgroundMap(lum, w, h, r);
  const alpha = new Float32Array(n);
  for (let i = 0; i < n; i++) {
    const R = d[i * 4], G = d[i * 4 + 1], B = d[i * 4 + 2];
    const b = Math.max(bg[i], 40);
    const dark = (b - lum[i]) / b;
    let a = Math.max(0, Math.min(1, (dark - t0) / (t1 - t0)));
    if (a > 0) {
      const chroma = Math.max(R, G, B) - Math.min(R, G, B);
      const gate = Math.max(Math.min(1, Math.max(0, (chroma - 10) / 20)), Math.min(1, Math.max(0, (0.5 - lum[i] / b) / 0.15)));
      a *= gate;
    }
    alpha[i] = a * sa[i];
  }
  return { alpha, lum, bg };
}

/** Cụm nét mực lớn nhất (theo ô lưới) -> hộp bao [x0,y0,x1,y1] theo điểm ảnh; null nếu không có. */
function largestCluster(alpha: Float32Array, w: number, h: number, cell: number, thr: number, border = 0): [number, number, number, number] | null {
  const cw = Math.ceil(w / cell), ch = Math.ceil(h / cell);
  const sum = new Float32Array(cw * ch);
  for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
    if (x < border || y < border || x >= w - border || y >= h - border) continue;
    const a = alpha[y * w + x]; if (a > thr) sum[((y / cell) | 0) * cw + ((x / cell) | 0)] += a;
  }
  const on = new Uint8Array(cw * ch);
  for (let i = 0; i < on.length; i++) on[i] = sum[i] > 0.4 ? 1 : 0;
  // nối các ô cách nhau <= 2 ô
  const lab = new Int32Array(cw * ch).fill(-1);
  let best = -1, bestScore = 0, bb: [number, number, number, number] | null = null, id = 0;
  for (let s0 = 0; s0 < on.length; s0++) {
    if (!on[s0] || lab[s0] >= 0) continue;
    const stack = [s0]; lab[s0] = id; let score = 0, x0 = cw, y0 = ch, x1 = -1, y1 = -1;
    while (stack.length) {
      const c = stack.pop()!; const cx = c % cw, cy = (c / cw) | 0;
      score += sum[c]; if (cx < x0) x0 = cx; if (cx > x1) x1 = cx; if (cy < y0) y0 = cy; if (cy > y1) y1 = cy;
      for (let dy = -2; dy <= 2; dy++) for (let dx = -2; dx <= 2; dx++) {
        const nx = cx + dx, ny = cy + dy; if (nx < 0 || ny < 0 || nx >= cw || ny >= ch) continue;
        const k = ny * cw + nx; if (on[k] && lab[k] < 0) { lab[k] = id; stack.push(k); }
      }
    }
    if (score > bestScore) { bestScore = score; best = id; bb = [x0 * cell, y0 * cell, Math.min(w, (x1 + 1) * cell), Math.min(h, (y1 + 1) * cell)]; }
    id++;
  }
  return best >= 0 ? bb : null;
}

/**
 * Tự tìm vùng chữ ký trong ảnh chụp (kể cả ảnh to, chữ ký nhỏ, ánh sáng không đều) và cắt lấy vùng đó
 * ở độ phân giải cao. Không tìm được thì trả về chính ảnh gốc.
 */
export function autoCropSignature(src: Source): Source {
  const { w, h } = dims(src);
  const k = Math.min(1, 1000 / Math.max(w, h));
  const ww = Math.max(1, Math.round(w * k)), hh = Math.max(1, Math.round(h * k));
  const c = document.createElement('canvas'); c.width = ww; c.height = hh;
  const ctx = c.getContext('2d', { willReadFrequently: true })!;
  ctx.drawImage(src, 0, 0, ww, hh);
  const { alpha } = inkMap(ctx.getImageData(0, 0, ww, hh).data, ww, hh, Math.max(6, Math.round(Math.max(ww, hh) / 70)), 0.12, 0.35);
  const box = largestCluster(alpha, ww, hh, 6, 0.3, Math.round(Math.max(ww, hh) * 0.02));
  if (!box) return src;
  const bw = box[2] - box[0], bh = box[3] - box[1];
  const mx = Math.max(bw * 0.25, 20), my = Math.max(bh * 0.4, 20);
  const x0 = Math.max(0, box[0] - mx) / k, y0 = Math.max(0, box[1] - my) / k;
  const x1 = Math.min(ww, box[2] + mx) / k, y1 = Math.min(hh, box[3] + my) / k;
  const cw = x1 - x0, ch = y1 - y0;
  if (cw < 8 || ch < 8) return src;
  const out = document.createElement('canvas');
  const up = Math.min(1, 1800 / Math.max(cw, ch));
  out.width = Math.max(1, Math.round(cw * up)); out.height = Math.max(1, Math.round(ch * up));
  out.getContext('2d')!.drawImage(src, x0, y0, cw, ch, 0, 0, out.width, out.height);
  return out as unknown as Source;
}

/** Xóa phông thích ứng (phông cục bộ), giữ màu mực, bỏ nét lạc xa, cắt sát nét ký. Trả về PNG data URL. */
export function extractSignature(stage: HTMLCanvasElement, _bg: [number, number, number], strength: number): string {
  const ctx = stage.getContext('2d', { willReadFrequently: true })!;
  const W = stage.width, H = stage.height;
  const img = ctx.getImageData(0, 0, W, H);
  const d = img.data;
  const t0 = 0.03 + (100 - strength) * 0.0014;   // mạnh -> ngưỡng thấp -> giữ cả nét nhạt
  const t1 = t0 + 0.22;
  const { alpha, lum, bg } = inkMap(d, W, H, 16, t0, t1);
  const box = largestCluster(alpha, W, H, 6, 0.25);
  if (!box) return '';
  const keep = 30; // giữ nét cách cụm chính không quá 30px
  const bx0 = Math.max(0, box[0] - keep), by0 = Math.max(0, box[1] - keep), bx1 = Math.min(W, box[2] + keep), by1 = Math.min(H, box[3] + keep);
  let minX = W, minY = H, maxX = -1, maxY = -1;
  for (let y = 0; y < H; y++) for (let x = 0; x < W; x++) {
    const p = y * W + x, i = p * 4;
    let a = alpha[p];
    if (x < bx0 || x >= bx1 || y < by0 || y >= by1) a = 0;
    if (a > 0) {
      const b = Math.max(bg[p], 40), f = 255 / b;
      for (let q = 0; q < 3; q++) {
        const flat = Math.min(255, d[i + q] * f);          // san phẳng ánh sáng
        d[i + q] = Math.max(0, Math.min(255, 255 + (flat - 255) / a));  // tách khỏi nền trắng
      }
      if (a > 0.25) { if (x < minX) minX = x; if (x > maxX) maxX = x; if (y < minY) minY = y; if (y > maxY) maxY = y; }
    }
    d[i + 3] = Math.round(a * 255);
  }
  void lum;
  if (maxX < 0) return '';
  ctx.putImageData(img, 0, 0);
  const pad = 10;
  minX = Math.max(0, minX - pad); minY = Math.max(0, minY - pad);
  maxX = Math.min(W - 1, maxX + pad); maxY = Math.min(H - 1, maxY + pad);
  const out = document.createElement('canvas');
  out.width = maxX - minX + 1; out.height = maxY - minY + 1;
  out.getContext('2d')!.drawImage(stage, minX, minY, out.width, out.height, 0, 0, out.width, out.height);
  let url = out.toDataURL('image/png');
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
