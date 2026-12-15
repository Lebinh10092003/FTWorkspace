import { useCallback, useEffect, useRef, useState } from 'react';
import { Crop, Download, FileText, Image as ImageIcon, Loader2, Paperclip, Trash2, Upload, X } from 'lucide-react';
import { appDialog } from '../AppDialog';
import { drawPage, openPdf, type PdfDoc } from './pdfRender';

export type EvidenceSelection = { page: number; rect: [number, number, number, number] | null };
export type EvidenceItem = {
  id: number; name: string; kind: string; size: number; pageCount: number; selection: EvidenceSelection[];
  uploaderEmail: string; uploaderName: string; mine: boolean; canEdit: boolean;
};
type Listing = { results: EvidenceItem[]; canAdd: boolean; maxBytes: number; maxFiles: number };
type Headers = Record<string, string>;

const ACCEPT = '.pdf,.png,.jpg,.jpeg,.gif,.webp,.bmp,.doc,.docx,.odt,.rtf,.txt,.xls,.xlsx,.ods,.csv,.ppt,.pptx,.odp';
const sizeText = (n: number) => (n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
const describe = (s: EvidenceSelection[]) => (s.length ? `${s.length} trang/vùng sẽ in kèm phiếu` : 'Chưa chọn trang nào — sẽ không in kèm');

function useEvidence(auth: string, draftId: string) {
  const [data, setData] = useState<Listing | null>(null);
  const [version, setVersion] = useState(0);
  const base = `/api/documents/funding-proposal/${encodeURIComponent(draftId)}/evidence`;
  const headers: Headers = { Authorization: `Bearer ${auth}` };
  useEffect(() => {
    let cancelled = false;
    fetch(base, { headers: { Authorization: `Bearer ${auth}` } })
      .then(r => (r.ok ? r.json() : null)).then(d => { if (!cancelled) setData(d); }).catch(() => {});
    return () => { cancelled = true; };
  }, [base, auth, version]);
  return { data, base, headers, reload: () => setVersion(v => v + 1) };
}

async function fetchBlob(url: string, headers: Headers) {
  const res = await fetch(url, { headers });
  if (!res.ok) throw new Error('Không tải được tệp.');
  return res.blob();
}

/** Crop dialog: pick whole pages and/or rectangles from the source PDF. */
function CropDialog({ item, base, headers, onClose, onSaved }: {
  item: EvidenceItem; base: string; headers: Headers; onClose: () => void; onSaved: () => void;
}) {
  const [pdf, setPdf] = useState<PdfDoc | null>(null);
  const [page, setPage] = useState(1);
  const [picked, setPicked] = useState<EvidenceSelection[]>(item.selection);
  const [rect, setRect] = useState<[number, number, number, number] | null>(null);
  const [error, setError] = useState('');
  const [saving, setSaving] = useState(false);
  const canvas = useRef<HTMLCanvasElement>(null);
  const holder = useRef<HTMLDivElement>(null);
  const drag = useRef<{ x: number; y: number } | null>(null);

  useEffect(() => {
    let cancelled = false;
    fetchBlob(`${base}/${item.id}/source`, headers).then(b => b.arrayBuffer()).then(openPdf)
      .then(doc => { if (!cancelled) setPdf(doc); })
      .catch((e: unknown) => setError(`Không mở được tệp để cắt (${e instanceof Error ? e.message : 'lỗi không rõ'}).`));
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [item.id]);

  useEffect(() => {
    if (!pdf || !canvas.current || !holder.current) return;
    const width = Math.max(240, Math.min(holder.current.clientWidth - 24, 760));
    setRect(null);
    void drawPage(pdf, page, canvas.current, width).catch(() => setError('Không vẽ được trang này.'));
  }, [pdf, page]);

  const point = (e: React.PointerEvent) => {
    const box = canvas.current!.getBoundingClientRect();
    return { x: Math.min(Math.max((e.clientX - box.left) / box.width, 0), 1), y: Math.min(Math.max((e.clientY - box.top) / box.height, 0), 1) };
  };
  const down = (e: React.PointerEvent) => { (e.currentTarget as Element).setPointerCapture(e.pointerId); drag.current = point(e); setRect(null); };
  const move = (e: React.PointerEvent) => {
    if (!drag.current) return;
    const p = point(e), s = drag.current;
    setRect([Math.min(s.x, p.x), Math.min(s.y, p.y), Math.max(s.x, p.x), Math.max(s.y, p.y)]);
  };
  const up = () => { drag.current = null; setRect(r => (r && (r[2] - r[0] < 0.02 || r[3] - r[1] < 0.02) ? null : r)); };

  const add = (r: EvidenceSelection['rect']) => {
    setPicked(cur => (cur.some(s => s.page === page && JSON.stringify(s.rect) === JSON.stringify(r)) ? cur : [...cur, { page, rect: r }]));
    setRect(null);
  };
  const save = async () => {
    setSaving(true); setError('');
    try {
      const res = await fetch(`${base}/${item.id}`, {
        method: 'PATCH', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ selection: picked }),
      });
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).error || 'Không lưu được.');
      onSaved(); onClose();
    } catch (e: any) { setError(e.message || 'Không lưu được.'); } finally { setSaving(false); }
  };

  return (
    <div role="dialog" aria-modal="true" aria-label="Chọn nội dung minh chứng" className="fixed inset-0 z-[80] flex items-stretch justify-center bg-slate-900/60 p-0 sm:p-4">
      <div className="flex w-full max-w-5xl flex-col overflow-hidden bg-white dark:bg-slate-900 sm:rounded-2xl">
        <div className="flex items-center justify-between gap-2 border-b border-slate-200 dark:border-slate-700 px-4 py-3">
          <p className="min-w-0 truncate text-sm font-bold">Chọn nội dung in kèm: {item.name}</p>
          <button type="button" aria-label="Đóng" onClick={onClose} className="min-h-[44px] min-w-[44px] rounded-lg p-2 hover:bg-slate-100 dark:hover:bg-slate-800"><X className="mx-auto h-5 w-5" /></button>
        </div>
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto lg:flex-row">
          <div ref={holder} className="min-w-0 flex-1 overflow-auto bg-slate-100 dark:bg-slate-950 p-3">
            <div className="mb-2 flex flex-wrap items-center gap-2 text-xs font-bold">
              <button type="button" disabled={page <= 1} onClick={() => setPage(p => p - 1)} className="ft-btn ft-btn-secondary min-h-[44px] px-3">Trang trước</button>
              <span>Trang {page}/{item.pageCount}</span>
              <button type="button" disabled={page >= item.pageCount} onClick={() => setPage(p => p + 1)} className="ft-btn ft-btn-secondary min-h-[44px] px-3">Trang sau</button>
            </div>
            <p className="mb-2 text-xs text-slate-600 dark:text-slate-300">Kéo trên trang để khoanh vùng cần giữ, rồi bấm “Thêm vùng đã khoanh”. Hoặc thêm cả trang.</p>
            <div className="relative inline-block max-w-full select-none touch-none" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}>
              <canvas ref={canvas} className="block max-w-full bg-white shadow" />
              {rect && <div className="pointer-events-none absolute border-2 border-blue-600 bg-blue-500/20"
                style={{ left: `${rect[0] * 100}%`, top: `${rect[1] * 100}%`, width: `${(rect[2] - rect[0]) * 100}%`, height: `${(rect[3] - rect[1]) * 100}%` }} />}
              {!pdf && !error && <Loader2 className="absolute left-1/2 top-1/2 h-6 w-6 animate-spin" />}
            </div>
          </div>
          <div className="w-full shrink-0 space-y-3 border-t border-slate-200 dark:border-slate-700 p-4 lg:w-72 lg:border-l lg:border-t-0">
            <div className="grid gap-2">
              <button type="button" disabled={!rect} onClick={() => add(rect)} className="ft-btn ft-btn-primary min-h-[44px] px-3 text-sm disabled:opacity-40"><Crop className="mr-1 inline h-4 w-4" />Thêm vùng đã khoanh</button>
              <button type="button" onClick={() => add(null)} className="ft-btn ft-btn-secondary min-h-[44px] px-3 text-sm">Thêm cả trang {page}</button>
              <button type="button" onClick={() => setPicked(Array.from({ length: item.pageCount }, (_, i) => ({ page: i + 1, rect: null })))} className="ft-btn ft-btn-secondary min-h-[44px] px-3 text-sm">Chọn cả tệp ({item.pageCount} trang)</button>
            </div>
            <p className="text-xs font-bold">{describe(picked)}</p>
            <ol className="max-h-56 space-y-1 overflow-y-auto text-xs">
              {picked.map((s, i) => (
                <li key={i} className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 dark:border-slate-700 px-2 py-1.5">
                  <button type="button" className="min-w-0 truncate text-left font-semibold" onClick={() => setPage(s.page)}>{i + 1}. Trang {s.page} · {s.rect ? 'vùng cắt' : 'cả trang'}</button>
                  <button type="button" aria-label="Bỏ" onClick={() => setPicked(cur => cur.filter((_, j) => j !== i))} className="min-h-[36px] min-w-[36px] rounded p-1 text-rose-600"><Trash2 className="mx-auto h-4 w-4" /></button>
                </li>
              ))}
            </ol>
            {error && <p role="alert" className="text-xs font-semibold text-rose-700">{error}</p>}
            <button type="button" disabled={saving} onClick={() => void save()} className="ft-btn ft-btn-primary min-h-[44px] w-full px-3 text-sm">{saving ? 'Đang lưu…' : 'Lưu lựa chọn'}</button>
          </div>
        </div>
      </div>
    </div>
  );
}

export default function FundingEvidencePanel({ auth, draftId, onChanged }: {
  auth: string; draftId: string; onChanged?: () => void;
}) {
  const { data, base, headers, reload } = useEvidence(auth, draftId);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [crop, setCrop] = useState<EvidenceItem | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const changed = useCallback(() => { reload(); onChanged?.(); }, [onChanged]); // eslint-disable-line react-hooks/exhaustive-deps

  const upload = async (files: FileList | null) => {
    if (!files?.length || !data) return;
    setError(''); setBusy(true);
    try {
      let room = data.maxFiles - data.results.length;
      for (const file of Array.from(files)) {
        if (room <= 0) { setError(`Mỗi phiếu tối đa ${data.maxFiles} tệp.`); break; }
        if (file.size > data.maxBytes) { setError(`${file.name}: vượt quá 50 MB.`); continue; }
        const form = new FormData();
        form.append('file', file);
        const res = await fetch(base, { method: 'POST', headers, body: form });
        const body = await res.json().catch(() => ({}));
        if (!res.ok) { setError(`${file.name}: ${body.error || 'không tải lên được.'}`); continue; }
        room -= 1;
        changed();
        if (body.pageCount > 1) setCrop(body);
      }
    } catch { setError('Mất kết nối khi tải lên. Thử lại.'); } finally { setBusy(false); if (input.current) input.current.value = ''; }
  };
  const remove = async (item: EvidenceItem) => {
    if (!(await appDialog.confirm(`Xóa minh chứng “${item.name}”?`, { title: 'Xóa minh chứng', confirmText: 'Xóa', tone: 'danger' }))) return;
    const res = await fetch(`${base}/${item.id}`, { method: 'DELETE', headers });
    if (!res.ok) setError((await res.json().catch(() => ({}))).error || 'Không xóa được.'); else changed();
  };
  const download = async (item: EvidenceItem) => {
    try {
      const url = URL.createObjectURL(await fetchBlob(`${base}/${item.id}/raw`, headers));
      const a = document.createElement('a'); a.href = url; a.download = item.name; document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
    } catch { setError('Không tải được tệp gốc.'); }
  };

  if (!data) return null;
  const rows = data.results;
  if (!rows.length && !data.canAdd) return null;
  return (
    <section aria-label="Minh chứng đính kèm" className="rounded-2xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="flex items-center gap-2 text-sm font-bold"><Paperclip className="h-4 w-4" />Minh chứng đính kèm ({rows.length}/{data.maxFiles})</h3>
        {data.canAdd && (
          <>
            <input ref={input} type="file" multiple accept={ACCEPT} className="hidden" onChange={e => void upload(e.target.files)} />
            <button type="button" disabled={busy || rows.length >= data.maxFiles} onClick={() => input.current?.click()} className="ft-btn ft-btn-secondary min-h-[44px] px-3 text-sm">
              {busy ? <Loader2 className="mr-1 inline h-4 w-4 animate-spin" /> : <Upload className="mr-1 inline h-4 w-4" />}Thêm tệp
            </button>
          </>
        )}
      </div>
      <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">PDF, ảnh, Word, Excel, PowerPoint… tối đa 50 MB/tệp. Phần chọn sẽ được in sau trang chữ ký; tệp gốc đầy đủ vẫn tải về được.</p>
      {error && <p role="alert" className="mt-2 text-xs font-semibold text-rose-700">{error}</p>}
      <ul className="mt-3 space-y-2">
        {rows.map(item => (
          <li key={item.id} className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 dark:border-slate-700 px-3 py-2">
            {item.kind === 'image' ? <ImageIcon className="h-5 w-5 shrink-0" /> : <FileText className="h-5 w-5 shrink-0" />}
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-semibold">{item.name}</p>
              <p className="text-xs text-slate-600 dark:text-slate-300">{sizeText(item.size)} · {item.pageCount} trang · {item.uploaderName} · {describe(item.selection)}</p>
            </div>
            {item.canEdit && <button type="button" onClick={() => setCrop(item)} className="ft-btn ft-btn-secondary min-h-[44px] px-3 text-xs"><Crop className="mr-1 inline h-4 w-4" />Chọn / cắt</button>}
            <button type="button" onClick={() => void download(item)} className="ft-btn ft-btn-secondary min-h-[44px] px-3 text-xs"><Download className="mr-1 inline h-4 w-4" />Tải gốc</button>
            {item.canEdit && <button type="button" aria-label={`Xóa ${item.name}`} onClick={() => void remove(item)} className="min-h-[44px] min-w-[44px] rounded-lg p-2 text-rose-600"><Trash2 className="mx-auto h-4 w-4" /></button>}
          </li>
        ))}
      </ul>
      {crop && <CropDialog item={crop} base={base} headers={headers} onClose={() => setCrop(null)} onSaved={changed} />}
    </section>
  );
}

/** Evidence pages drawn under the A4 sheet in the print preview. */
export function EvidencePreview({ auth, draftId, version }: { auth: string; draftId: string; version: number }) {
  const [pdf, setPdf] = useState<PdfDoc | null>(null);
  const [state, setState] = useState<'loading' | 'none' | 'error' | 'ok'>('loading');
  useEffect(() => {
    let cancelled = false;
    setState('loading');
    fetch(`/api/documents/funding-proposal/${encodeURIComponent(draftId)}/evidence/combined`, { headers: { Authorization: `Bearer ${auth}` } })
      .then(async res => {
        if (res.status === 204 || res.status === 403 || res.status === 404) { if (!cancelled) { setPdf(null); setState('none'); } return; }
        if (!res.ok) throw new Error();
        const doc = await openPdf(await res.arrayBuffer());
        if (!cancelled) { setPdf(doc); setState('ok'); }
      })
      .catch(() => { if (!cancelled) setState('error'); });
    return () => { cancelled = true; };
  }, [draftId, auth, version]);
  if (state === 'none') return null;
  return (
    <div className="fp-evidence mt-4">
      <p className="fp-evidence-title mb-2 text-xs font-bold uppercase tracking-wide text-slate-600 dark:text-slate-300">Minh chứng đính kèm (sau trang chữ ký)</p>
      {state === 'loading' && <p className="text-xs text-slate-600">Đang tải minh chứng…</p>}
      {state === 'error' && <p role="alert" className="text-xs font-semibold text-rose-700">Không hiển thị được minh chứng.</p>}
      {pdf && Array.from({ length: pdf.numPages }, (_, i) => <EvidencePage key={`${version}-${i}`} pdf={pdf} n={i + 1} />)}
    </div>
  );
}

function EvidencePage({ pdf, n }: { pdf: PdfDoc; n: number }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => { if (ref.current) void drawPage(pdf, n, ref.current, 794).catch(() => {}); }, [pdf, n]);
  return <div className="fp-evidence-page"><canvas ref={ref} /></div>;
}
