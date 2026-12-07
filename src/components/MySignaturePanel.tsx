import React, { useEffect, useRef, useState } from 'react';
import { LoaderCircle, PenLine, Trash2, Upload } from 'lucide-react';
import { appDialog } from './AppDialog';

const MAX_BYTES = 300 * 1024;
const CANVAS_W = 600;
const CANVAS_H = 200;

type Props = { idToken: string | null };

/** "Chữ ký của tôi": tải PNG hoặc vẽ tay, xem trước, lưu, xóa. */
export default function MySignaturePanel({ idToken }: Props) {
  const [saved, setSaved] = useState('');
  const [preview, setPreview] = useState('');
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
      .then(d => setSaved(d.hasSignature ? d.image : ''))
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

  const dataUrlBytes = (url: string) => Math.floor(((url.split(',')[1] || '').length * 3) / 4);

  const onFile = (file?: File) => {
    if (!file) return;
    setNotice('');
    if (file.type !== 'image/png') {
      setNotice('Vui lòng chọn ảnh PNG (nền trong suốt càng tốt).');
      return;
    }
    if (file.size > MAX_BYTES) {
      setNotice('Ảnh chữ ký tối đa 300 KB.');
      return;
    }
    const reader = new FileReader();
    reader.onload = () => setPreview(String(reader.result || ''));
    reader.onerror = () => setNotice('Không đọc được tệp.');
    reader.readAsDataURL(file);
  };

  const save = async () => {
    if (!idToken || !preview) return;
    if (dataUrlBytes(preview) > MAX_BYTES) {
      setNotice('Ảnh chữ ký tối đa 300 KB.');
      return;
    }
    setBusy(true);
    setNotice('');
    try {
      const res = await fetch('/api/auth/my-signature', { method: 'PUT', headers, body: JSON.stringify({ image: preview }) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Không thể lưu chữ ký.');
      setSaved(data.image || '');
      setPreview('');
      clearCanvas();
      if (fileRef.current) fileRef.current.value = '';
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
        Dùng để ký phiếu đề xuất kinh phí. Chỉ bạn xem được ảnh này. Ảnh PNG tối đa 300 KB.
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
              <Upload className="h-4 w-4" /> Tải ảnh PNG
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
              <input ref={fileRef} type="file" accept="image/png" onChange={e => onFile(e.target.files?.[0])} className="text-[13px]" />
              {preview && (
                <div className="mt-2 flex h-[120px] items-center justify-center rounded-xl border border-[var(--ft-border)] bg-white">
                  <img src={preview} alt="Xem trước chữ ký" className="max-h-[110px] max-w-full object-contain" />
                </div>
              )}
            </div>
          )}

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
