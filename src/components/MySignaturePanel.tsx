import React, { useEffect, useRef, useState } from 'react';
import { LoaderCircle, PenLine, Trash2, Upload } from 'lucide-react';
import { appDialog } from './AppDialog';
import { STAGE_W, STAGE_H, loadImage, estimateBackground, renderStage, extractSignature, autoCropSignature, type Source, type View } from './signatureImage';

const MAX_BYTES = 300 * 1024;
const CANVAS_W = 600;
const CANVAS_H = 200;

type Props = { idToken: string | null };

/** "Chữ ký của tôi": tải PNG hoặc vẽ tay, xem trước, lưu, xóa. */
export default function MySignaturePanel({ idToken }: Props) {
  const [saved, setSaved] = useState('');
  const [raw, setPreview] = useState('');
  const [preview, setColored] = useState('');
  const [color, setColor] = useState('#111827');
  const [fullName, setFullName] = useState('');
  const [mode, setMode] = useState<'upload' | 'draw'>('draw');
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState('');
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const drawing = useRef(false);
  const fileRef = useRef<HTMLInputElement>(null);

  const headers = { 'Content-Type': 'application/json', Authorization: `Bearer ${idToken}` };

  useEffect(() => {
    if (!idToken) return;
    fetch('/api/auth/my-signature', { headers })
      .then(r => r.json())
      .then(d => { setSaved(d.hasSignature ? d.image : ''); setFullName(d.fullName || ''); })
      .catch(() => setNotice('Không thể tải chữ ký.'));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [idToken]);

  const clearCanvas = () => {
    const c = canvasRef.current;
    c?.getContext('2d')?.clearRect(0, 0, c.width, c.height);
    setPreview('');
  };

  const point = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const c = e.currentTarget;
    const r = c.getBoundingClientRect();
    return { x: ((e.clientX - r.left) * c.width) / r.width, y: ((e.clientY - r.top) * c.height) / r.height };
  };

  const onDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const ctx = e.currentTarget.getContext('2d');
    if (!ctx) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    drawing.current = true;
    ctx.lineWidth = 3;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    ctx.strokeStyle = '#111827';
    const p = point(e);
    ctx.beginPath();
    ctx.moveTo(p.x, p.y);
    ctx.lineTo(p.x + 0.1, p.y + 0.1);
    ctx.stroke();
  };
  const onMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    if (!drawing.current) return;
    const ctx = e.currentTarget.getContext('2d');
    if (!ctx) return;
    const p = point(e);
    ctx.lineTo(p.x, p.y);
    ctx.stroke();
  };
  const onUp = () => {
    if (!drawing.current) return;
    drawing.current = false;
    setPreview(canvasRef.current?.toDataURL('image/png') || '');
  };

  useEffect(() => {
    if (!raw) { setColored(''); return; }
    let live = true;
    const img = new Image();
    img.onload = () => {
      if (!live) return;
      const c = document.createElement('canvas');
      c.width = img.width; c.height = img.height;
      const ctx = c.getContext('2d')!;
      ctx.drawImage(img, 0, 0);
      const d = ctx.getImageData(0, 0, c.width, c.height);
      const rr = parseInt(color.slice(1, 3), 16), gg = parseInt(color.slice(3, 5), 16), bb = parseInt(color.slice(5, 7), 16);
      for (let i = 0; i < d.data.length; i += 4) { d.data[i] = rr; d.data[i + 1] = gg; d.data[i + 2] = bb; }
      ctx.putImageData(d, 0, 0);
      setColored(c.toDataURL('image/png'));
    };
    img.src = raw;
    return () => { live = false; };
  }, [raw, color]);

  const dataUrlBytes = (url: string) => Math.floor(((url.split(',')[1] || '').length * 3) / 4);

  const stageRef = useRef<HTMLCanvasElement>(null);
  const srcRef = useRef<Source | null>(null);
  const bgRef = useRef<[number, number, number]>([255, 255, 255]);
  const dragRef = useRef<{ x: number; y: number } | null>(null);
  const [hasSrc, setHasSrc] = useState(false);
  const [view, setView] = useState<View>({ zoom: 1, rotate: 0, x: 0, y: 0 });
  const [strength, setStrength] = useState(60);

  useEffect(() => {
    const st = stageRef.current;
    if (!st || !srcRef.current) return;
    renderStage(st, srcRef.current, bgRef.current, view);
    const tmp = document.createElement('canvas');
    tmp.width = st.width; tmp.height = st.height;
    tmp.getContext('2d')!.drawImage(st, 0, 0);
    setPreview(extractSignature(tmp, bgRef.current, strength));
  }, [view, strength, hasSrc]);

  const onFile = async (file?: File) => {
    if (!file) return;
    setNotice('');
    try {
      const img = await loadImage(file);
      const cropped = autoCropSignature(img);
      srcRef.current = cropped;
      bgRef.current = estimateBackground(cropped);
      setView({ zoom: 1, rotate: 0, x: 0, y: 0 });
      setHasSrc(true);
    } catch {
      srcRef.current = null;
      setHasSrc(false);
      setPreview('');
      setNotice('Trình duyệt không đọc được ảnh này. Thử ảnh JPG/PNG/WebP hoặc chụp lại.');
    }
  };

  const stageDown = (e: React.PointerEvent<HTMLCanvasElement>) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    dragRef.current = { x: e.clientX, y: e.clientY };
  };
  const stageMove = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const d = dragRef.current;
    if (!d) return;
    const k = STAGE_W / e.currentTarget.getBoundingClientRect().width;
    const dx = (e.clientX - d.x) * k, dy = (e.clientY - d.y) * k;
    dragRef.current = { x: e.clientX, y: e.clientY };
    setView(v => ({ ...v, x: v.x + dx, y: v.y + dy }));
  };
  const stageUp = () => { dragRef.current = null; };

  const save = async () => {
    if (!idToken || !preview) return;
    if (dataUrlBytes(preview) > MAX_BYTES) {
      setNotice('Ảnh chữ ký tối đa 300 KB.');
      return;
    }
    setBusy(true);
    setNotice('');
    try {
      const res = await fetch('/api/auth/my-signature', { method: 'PUT', headers, body: JSON.stringify({ image: preview, fullName: fullName.trim() }) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Không thể lưu chữ ký.');
      setSaved(data.image || '');
      setPreview('');
      clearCanvas();
      if (fileRef.current) fileRef.current.value = '';
      srcRef.current = null;
      setHasSrc(false);
      setNotice('Đã lưu chữ ký.');
    } catch (e: any) {
      setNotice(e.message || 'Không thể lưu chữ ký.');
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!idToken) return;
    const ok = await appDialog.confirm('Xóa chữ ký của bạn? Phiếu mới sẽ cần thêm chữ ký trước khi ký.', {
      title: 'Xóa chữ ký',
      confirmText: 'Xóa chữ ký',
      tone: 'danger',
    });
    if (!ok) return;
    setBusy(true);
    setNotice('');
    try {
      const res = await fetch('/api/auth/my-signature', { method: 'DELETE', headers });
      if (!res.ok) throw new Error('Không thể xóa chữ ký.');
      setSaved('');
      setNotice('Đã xóa chữ ký.');
    } catch (e: any) {
      setNotice(e.message || 'Không thể xóa chữ ký.');
    } finally {
      setBusy(false);
    }
  };

  const tabCls = (on: boolean) =>
    `flex items-center gap-2 px-3 min-h-[40px] rounded-xl text-[13px] font-bold border cursor-pointer ${
      on ? 'bg-sky-50 text-sky-700 border-sky-200' : 'border-transparent text-[var(--ft-text-sub)] hover:bg-[var(--ft-surface-2)]'
    }`;

  return (
    <section id="my-signature" className="mt-6 rounded-2xl border border-[var(--ft-border)] p-4 sm:p-5 bg-[var(--ft-surface-2)]/50">
      <h3 className="font-extrabold text-[var(--ft-text-main)] text-base">Chữ ký của tôi</h3>
      <p className="mt-1 text-[13px] text-[var(--ft-text-sub)]">
        Dùng để ký phiếu đề xuất kinh phí. Chỉ bạn xem được ảnh này. Tải mọi loại ảnh, hệ thống tự xóa phông và cắt sát nét ký.
      </p>

      <div className="mt-4 grid gap-4 md:grid-cols-2">
        <div>
          <p className="text-[12px] font-bold uppercase text-[var(--ft-text-sub)]">Chữ ký hiện tại</p>
          <div className="mt-2 flex h-[120px] items-center justify-center rounded-xl border border-dashed border-[var(--ft-border)] bg-white">
            {saved ? (
              <img src={saved} alt="Chữ ký hiện tại" className="max-h-[110px] max-w-full object-contain" />
            ) : (
              <span className="text-[13px] text-slate-500">Chưa có chữ ký</span>
            )}
          </div>
          {saved && (
            <button
              type="button"
              onClick={remove}
              disabled={busy}
              className="mt-2 inline-flex items-center gap-2 rounded-xl px-3 min-h-[40px] text-[13px] font-bold text-red-600 hover:bg-red-50 disabled:opacity-50 cursor-pointer"
            >
              <Trash2 className="h-4 w-4" /> Xóa chữ ký
            </button>
          )}
        </div>

        <div>
          <div className="flex gap-2">
            <button type="button" className={tabCls(mode === 'draw')} onClick={() => { setMode('draw'); setPreview(''); setNotice(''); }}>
              <PenLine className="h-4 w-4" /> Vẽ tay
            </button>
            <button type="button" className={tabCls(mode === 'upload')} onClick={() => { setMode('upload'); setPreview(''); setNotice(''); }}>
              <Upload className="h-4 w-4" /> Tải ảnh
            </button>
          </div>

          {mode === 'draw' ? (
            <div className="mt-2">
              <canvas
                ref={canvasRef}
                width={CANVAS_W}
                height={CANVAS_H}
                onPointerDown={onDown}
                onPointerMove={onMove}
                onPointerUp={onUp}
                onPointerCancel={onUp}
                aria-label="Vẽ chữ ký"
                className="w-full touch-none rounded-xl border border-[var(--ft-border)] bg-white"
                style={{ aspectRatio: `${CANVAS_W} / ${CANVAS_H}` }}
              />
              <button type="button" onClick={clearCanvas} className="mt-1 text-[13px] font-bold text-sky-700 cursor-pointer min-h-[40px]">
                Vẽ lại
              </button>
            </div>
          ) : (
            <div className="mt-2">
              <input ref={fileRef} id="sig-file" type="file" accept="image/*,.heic,.heif,.webp,.avif,.bmp" onChange={e => onFile(e.target.files?.[0])} className="sr-only" />
              <label htmlFor="sig-file" className="flex min-h-[56px] cursor-pointer items-center justify-center gap-2 rounded-xl border-2 border-dashed border-sky-400 bg-sky-50 px-4 text-[14px] font-bold text-sky-700 hover:bg-sky-100">
                <Upload className="h-5 w-5" /> {hasSrc ? 'Chọn ảnh khác' : 'Chọn ảnh chữ ký (chụp hoặc tải lên)'}
              </label>
              {hasSrc && (
                <div className="mt-2 space-y-2">
                  <canvas
                    ref={stageRef}
                    width={STAGE_W}
                    height={STAGE_H}
                    onPointerDown={stageDown}
                    onPointerMove={stageMove}
                    onPointerUp={stageUp}
                    onPointerCancel={stageUp}
                    aria-label="Kéo để di chuyển ảnh"
                    className="w-full touch-none cursor-move rounded-xl border border-[var(--ft-border)]"
                    style={{ aspectRatio: `${STAGE_W} / ${STAGE_H}` }}
                  />
                  <p className="text-[12px] text-slate-500">Kéo ảnh để dịch chuyển; chỉnh phóng to/xoay cho vừa nét chữ ký.</p>
                  <label className="block text-[12px] font-bold">Phóng to
                    <input type="range" min={0.2} max={4} step={0.05} value={view.zoom} onChange={e => setView(v => ({ ...v, zoom: Number(e.target.value) }))} className="w-full" />
                  </label>
                  <label className="block text-[12px] font-bold">Xoay ({view.rotate}°)
                    <input type="range" min={-180} max={180} step={1} value={view.rotate} onChange={e => setView(v => ({ ...v, rotate: Number(e.target.value) }))} className="w-full" />
                  </label>
                  <label className="block text-[12px] font-bold">Độ xóa phông
                    <input type="range" min={0} max={100} step={1} value={strength} onChange={e => setStrength(Number(e.target.value))} className="w-full" />
                  </label>
                  <div className="flex gap-2">
                    <button type="button" onClick={() => setView(v => ({ ...v, rotate: ((v.rotate + 90 + 180) % 360) - 180 }))} className="text-[13px] font-bold text-sky-700 cursor-pointer min-h-[40px]">Xoay 90°</button>
                    <button type="button" onClick={() => setView({ zoom: 1, rotate: 0, x: 0, y: 0 })} className="text-[13px] font-bold text-sky-700 cursor-pointer min-h-[40px]">Đặt lại</button>
                  </div>
                  <p className="text-[12px] font-bold uppercase text-[var(--ft-text-sub)]">Kết quả (chỉ còn chữ ký, nền trong suốt)</p>
                  <div className="flex h-[120px] items-center justify-center rounded-xl border border-[var(--ft-border)]" style={{ background: 'repeating-conic-gradient(#e5e7eb 0% 25%, #fff 0% 50%) 50% / 16px 16px' }}>
                    {preview ? <img src={preview} alt="Xem trước chữ ký" className="max-h-[110px] max-w-full object-contain" /> : <span className="text-[13px] text-slate-500">Không thấy nét ký, chỉnh lại độ xóa phông</span>}
                  </div>
                </div>
              )}
            </div>
          )}

          <div className="mt-3">
            <p className="text-[12px] font-bold uppercase text-[var(--ft-text-sub)]">Màu chữ ký</p>
            <div className="mt-1 flex flex-wrap items-center gap-2">
              {[['#111827', 'Đen'], ['#1d4ed8', 'Xanh dương'], ['#0f2f7a', 'Xanh đậm'], ['#b91c1c', 'Đỏ']].map(([c, n]) => (
                <button key={c} type="button" aria-label={n} title={n} onClick={() => setColor(c)}
                  className={`h-9 w-9 rounded-full border-2 cursor-pointer ${color === c ? 'border-sky-500 ring-2 ring-sky-200' : 'border-white shadow'}`} style={{ background: c }} />
              ))}
              <input type="color" aria-label="Chọn màu khác" value={color} onChange={e => setColor(e.target.value)} className="h-9 w-12 cursor-pointer rounded border border-[var(--ft-border)] bg-white" />
            </div>
            {mode === 'draw' && <p className="mt-1 text-[12px] text-slate-500">Màu áp dụng khi lưu; nét vẽ trên khung vẫn hiện màu đen.</p>}
            {raw && <div className="mt-2 flex h-[80px] items-center justify-center rounded-xl border border-[var(--ft-border)] bg-white">
              {preview && <img src={preview} alt="Xem trước màu" className="max-h-[70px] max-w-full object-contain" />}</div>}
          </div>
          <label className="mt-3 block text-[12px] font-bold uppercase text-[var(--ft-text-sub)]">Họ và tên đầy đủ (hiện khi ký)
            <input type="text" value={fullName} maxLength={120} onChange={e => setFullName(e.target.value)} placeholder="Để trống = dùng tên tài khoản"
              className="mt-1 w-full rounded-xl border border-[var(--ft-border)] bg-white px-3 min-h-[44px] text-[14px] font-normal normal-case text-[var(--ft-text-main)]" />
          </label>
          <button
            type="button"
            onClick={save}
            disabled={busy || !preview}
            className="mt-2 inline-flex items-center gap-2 rounded-xl bg-sky-600 px-4 min-h-[44px] text-[13px] font-bold text-white hover:bg-sky-700 disabled:opacity-50 cursor-pointer"
          >
            {busy && <LoaderCircle className="h-4 w-4 animate-spin" />} Lưu chữ ký
          </button>
        </div>
      </div>
      {notice && <p role="status" className="mt-3 text-[13px] text-[var(--ft-text-sub)]">{notice}</p>}
    </section>
  );
}
