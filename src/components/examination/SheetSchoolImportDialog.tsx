import { Fragment, useMemo, useRef, useState } from 'react';
import { AlertTriangle, ArrowLeft, CheckCircle2, LoaderCircle, Sheet, X } from 'lucide-react';
import type { ExaminationSession } from './types';
import SchoolImportPanel, { academicYears, createSchedule, currentAcademicYear, usePartners, type BatchOption, type ImportResult, type PanelStatus, type SchoolImportPanelHandle } from './SchoolImportPanel';

type Tab = { name: string; ok: boolean; error: string; rows: number; school: string; notes: string[] };
type Listing = { spreadsheetId: string; title: string; tabs: Tab[] };
export type SheetImportSummary = { schools: number; candidates: number; newRegistrations: number };

const fieldClass = 'w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm';

// A Google Sheet that gathers the Excel lists of several schools, one per tab.
// Every tab is a separate school import, shown exactly like the single-file dialog.
export default function SheetSchoolImportDialog({ idToken, sessions, onClose, onImported, onFinished }: {
  idToken?: string | null; sessions: ExaminationSession[]; onClose: () => void;
  onImported: (result: ImportResult) => void; onFinished: (summary: SheetImportSummary) => void;
}) {
  const [url, setUrl] = useState('');
  const [listing, setListing] = useState<Listing | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [step, setStep] = useState<'tabs' | 'schools'>('tabs');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [statuses, setStatuses] = useState<Record<string, PanelStatus>>({});
  const [committing, setCommitting] = useState(false);
  const summary = useRef<SheetImportSummary>({ schools: 0, candidates: 0, newRegistrations: 0 });
  const { partners, setPartners, loaded, error: partnersError } = usePartners(idToken);
  const panels = useRef<Record<string, SchoolImportPanelHandle | null>>({});
  const schedule = useMemo(() => createSchedule(2), []);
  const readable = listing?.tabs.filter(tab => tab.ok) || [];
  const years = useMemo(() => academicYears(sessions), [sessions]);
  const [shared, setShared] = useState<{ academicYear: string; batch: number }>(() => ({ academicYear: years.includes(currentAcademicYear()) ? currentAcademicYear() : '', batch: 0 }));
  const titleBatch = Number((listing?.title.match(/đợt\s*(\d+)/i) || [])[1] || 0);

  const readSheet = async () => {
    if (!url.trim()) { setError('Dán link Google Sheet trước.'); return; }
    setLoading(true); setError('');
    try {
      const response = await fetch('/api/examination/import/school-sheet', { method: 'POST', body: JSON.stringify({ action: 'tabs', url: url.trim() }), headers: { 'Content-Type': 'application/json', ...(idToken ? { Authorization: `Bearer ${idToken}` } : {}) } });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Không đọc được Sheet.');
      setListing(data);
      // "Danh sách … đợt 2 …": the Sheet title names the batch; still editable.
      setShared(current => ({ ...current, batch: Number((String(data.title).match(/đợt\s*(\d+)/i) || [])[1] || 0) }));
      setSelected(data.tabs.filter((tab: Tab) => tab.ok).map((tab: Tab) => tab.name));
    } catch (cause) {
      setListing(null); setError((cause instanceof Error && cause.message) || 'Không đọc được Sheet.');
    } finally { setLoading(false); }
  };
  const toggle = (name: string) => setSelected(current => current.includes(name) ? current.filter(item => item !== name) : [...current, name]);
  // Keep the Sheet's tab order whatever order the boxes were ticked in.
  const chosen = readable.filter(tab => selected.includes(tab.name));
  const statusHandlers = useMemo(() => Object.fromEntries(chosen.map(tab => [tab.name, (status: PanelStatus) => setStatuses(current => ({ ...current, [tab.name]: status }))])), [chosen.map(tab => tab.name).join('\n')]); // eslint-disable-line react-hooks/exhaustive-deps

  const states = chosen.map(tab => ({ tab, status: statuses[tab.name] }));
  const ready = states.filter(({ status }) => status?.canCommit);
  const done = states.filter(({ status }) => status?.done);
  const checking = states.filter(({ status }) => !status || status.checking);
  const attention = states.filter(({ status }) => status && !status.done && !status.checking && !status.canCommit);
  const readyRegistrations = ready.reduce((total, { status }) => total + status.newRegistrations, 0);
  const batchOptions = useMemo(() => {
    const byNumber = new Map<number, BatchOption>();
    Object.values(statuses).forEach(status => status.batchOptions.forEach(option => { if (!byNumber.has(option.number) || option.label.length > byNumber.get(option.number)!.label.length) byNumber.set(option.number, option); }));
    if (shared.batch && !byNumber.has(shared.batch)) byNumber.set(shared.batch, { number: shared.batch, label: `Đợt ${shared.batch}` });
    return [...byNumber.values()].sort((a, b) => a.number - b.number);
  }, [statuses, shared.batch]);

  const commitAll = async () => {
    setCommitting(true);
    try {
      // One school after another: each is checked again right before it is
      // imported, because the previous school may have changed shared profiles.
      // A school that fails keeps its message in its frame; the others go on.
      for (const { tab } of ready) {
        const result = await panels.current[tab.name]?.commit({ revalidate: true });
        if (!result) continue;
        summary.current = { schools: summary.current.schools + 1, candidates: summary.current.candidates + result.summary.candidates, newRegistrations: summary.current.newRegistrations + result.summary.newRegistrations };
      }
    } finally { setCommitting(false); }
  };
  const close = () => { if (summary.current.schools) onFinished(summary.current); onClose(); };

  if (step === 'tabs') return <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4" role="dialog" aria-modal="true" aria-labelledby="sheet-import-title">
    <div className="flex max-h-[calc(100vh-2rem)] w-full max-w-3xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
      <div className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-4"><div><h2 id="sheet-import-title" className="flex items-center gap-2 text-xl font-extrabold text-[#001e40]"><Sheet className="h-6 w-6" />Nhập từ Google Sheet</h2><p className="mt-1 text-sm text-slate-600">Mỗi tab là danh sách của một trường. Web đọc một lần và nhập vào hệ thống; không ghi gì lên Sheet.</p></div><button type="button" aria-label="Đóng" onClick={onClose} className="rounded-lg p-2 hover:bg-slate-100"><X /></button></div>
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
        <form className="flex flex-wrap gap-2" onSubmit={event => { event.preventDefault(); void readSheet(); }}>
          <label className="min-w-0 flex-1 text-sm font-bold">Link Google Sheet<input autoFocus type="url" inputMode="url" placeholder="https://docs.google.com/spreadsheets/d/…" className={`mt-1 ${fieldClass}`} value={url} onChange={event => setUrl(event.target.value)} /></label>
          <button type="submit" disabled={loading} className="ft-primary self-end disabled:opacity-50">{loading ? <LoaderCircle className="h-4 w-4 animate-spin" /> : null}{listing ? 'Đọc lại' : 'Đọc Sheet'}</button>
        </form>
        {error && <p role="alert" className="mt-4 rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{error}</p>}
        {listing && <div className="mt-5">
          <div className="flex flex-wrap items-center justify-between gap-2"><p className="text-sm font-extrabold text-[#001e40]">{listing.title} · {readable.length}/{listing.tabs.length} tab đọc được</p>
            <div className="flex gap-1 text-xs font-bold"><button type="button" onClick={() => setSelected(readable.map(tab => tab.name))} className="rounded-lg px-3 py-1.5 hover:bg-slate-100">Chọn tất cả</button><button type="button" onClick={() => setSelected([])} className="rounded-lg px-3 py-1.5 hover:bg-slate-100">Bỏ chọn tất cả</button></div></div>
          <ul className="mt-2 divide-y divide-slate-100 rounded-xl border border-slate-200">{listing.tabs.map(tab => <li key={tab.name}>
            <label className={`flex items-start gap-3 px-4 py-3 ${tab.ok ? 'cursor-pointer hover:bg-slate-50' : 'cursor-not-allowed bg-slate-50/60'}`}>
              <input type="checkbox" className="mt-1 h-4 w-4 accent-emerald-600" disabled={!tab.ok} checked={tab.ok && selected.includes(tab.name)} onChange={() => toggle(tab.name)} />
              <span className="min-w-0 flex-1"><b className={tab.ok ? 'text-[#001e40]' : 'text-slate-500'}>{tab.name}</b>
                {tab.ok ? <span className="block text-xs text-slate-600">{tab.school && tab.school !== tab.name ? `${tab.school} · ` : ''}{tab.rows} học sinh{!tab.school ? ' · chưa có thông tin trường ở đầu tab, tìm đối tác theo tên tab' : ''}{tab.notes.length ? ` · ${tab.notes.length} cột đọc theo vị trí mẫu` : ''}</span>
                  : <span className="mt-0.5 flex items-start gap-1 text-xs text-rose-700"><AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />Không đọc được: {tab.error}</span>}
              </span>
            </label>
          </li>)}</ul>
        </div>}
      </div>
      <div className="flex flex-wrap items-center justify-end gap-3 border-t border-slate-200 bg-slate-50 px-6 py-3">
        <button type="button" onClick={onClose} className="rounded-lg border bg-white px-4 py-2 text-sm font-bold">Đóng</button>
        <button type="button" disabled={!chosen.length} onClick={() => { setStatuses({}); setStep('schools'); }} className="ft-primary disabled:opacity-50">Tiếp tục với {chosen.length} trường</button>
      </div>
    </div>
  </div>;

  const finished = done.length === chosen.length;
  return <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4" role="dialog" aria-modal="true" aria-labelledby="sheet-schools-title">
    <div className="flex max-h-[calc(100vh-2rem)] w-[min(144rem,calc(100vw-2rem))] flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
      <div className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-4">
        <div className="flex items-start gap-3">
          <button type="button" aria-label="Chọn lại tab" title="Chọn lại tab" disabled={committing || done.length > 0} onClick={() => setStep('tabs')} className="mt-0.5 rounded-lg p-2 hover:bg-slate-100 disabled:opacity-40"><ArrowLeft className="h-5 w-5" /></button>
          <div><h2 id="sheet-schools-title" className="flex items-center gap-2 text-xl font-extrabold text-[#001e40]"><Sheet className="h-6 w-6" />Nhập {chosen.length} trường · {listing?.title}</h2><p className="mt-1 text-sm text-slate-600">Mỗi khung là một trường, kiểm tra và nhập riêng như khi nhập file Excel của một trường. Trường còn lỗi không chặn các trường khác.</p></div>
        </div>
        <button type="button" aria-label="Đóng" disabled={committing} onClick={close} className="rounded-lg p-2 hover:bg-slate-100 disabled:opacity-50"><X /></button>
      </div>
      <div className="flex flex-wrap items-end gap-4 border-b border-slate-200 bg-white px-6 py-3">
        <p className="text-sm font-extrabold text-[#001e40]">Áp dụng cho tất cả trường</p>
        <label className="text-sm font-bold">Năm học<select disabled={committing || done.length > 0} className={`mt-1 ${fieldClass} min-w-40`} value={shared.academicYear} onChange={event => setShared(current => ({ ...current, academicYear: event.target.value }))}><option value="">Tự xác định / tất cả</option>{years.map(year => <option key={year}>{year}</option>)}</select></label>
        <label className="text-sm font-bold">Đợt vòng loại{titleBatch > 0 && shared.batch === titleBatch && <span className="ml-1 font-normal text-slate-500">(theo tên Sheet)</span>}<select disabled={committing || done.length > 0} className={`mt-1 ${fieldClass} min-w-72`} value={shared.batch} onChange={event => setShared(current => ({ ...current, batch: Number(event.target.value) }))}><option value={0}>Chưa xếp đợt — Khảo thí xếp sau</option>{batchOptions.map(option => <option key={option.number} value={option.number}>{option.label}</option>)}</select></label>
        <p className="max-w-md text-xs text-slate-500">Đổi ở đây thì mọi khung đổi theo; từng khung vẫn sửa riêng được.</p>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto bg-slate-100/70 p-5">
        <div className={`grid items-start gap-5 ${chosen.length > 1 ? 'xl:grid-cols-2' : 'mx-auto max-w-6xl'}`}>
          {chosen.map(tab => {
            const status = statuses[tab.name];
            return <section key={tab.name} aria-label={tab.name} className="min-w-0 rounded-2xl border border-slate-200 bg-white shadow-sm">
              <header className="flex flex-wrap items-center justify-between gap-2 rounded-t-2xl border-b border-slate-200 bg-slate-50 px-5 py-3">
                <h3 className="min-w-0 truncate text-lg font-extrabold text-[#001e40]" title={tab.name}>{tab.name}</h3>
                {status?.done ? <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-3 py-1 text-xs font-bold text-emerald-800"><CheckCircle2 className="h-3.5 w-3.5" />Đã nhập</span>
                  : !status || status.checking ? <span className="inline-flex items-center gap-1 rounded-full bg-slate-200 px-3 py-1 text-xs font-bold text-slate-700"><LoaderCircle className="h-3.5 w-3.5 animate-spin" />Đang kiểm tra</span>
                  : status.canCommit ? <span className="rounded-full bg-emerald-50 px-3 py-1 text-xs font-bold text-emerald-800 ring-1 ring-emerald-200">Sẵn sàng · {status.newRegistrations} lượt mới{status.batchNumber ? ` · ${status.batchAdditions} thêm Đợt ${status.batchNumber}` : ''}{status.skipped ? ` · bỏ ${status.skipped} dòng lỗi` : ''}</span>
                  : <span className="rounded-full bg-rose-50 px-3 py-1 text-xs font-bold text-rose-800 ring-1 ring-rose-200">Cần xử lý</span>}
              </header>
              <div className="p-5">
                <SchoolImportPanel ref={handle => { panels.current[tab.name] = handle; }} idToken={idToken} sessions={sessions} source={{ kind: 'sheet', url: url.trim(), sheet: tab.name }} partners={partners} partnersLoaded={loaded} partnersError={partnersError} schedule={schedule} defaults={shared} onStatus={statusHandlers[tab.name]} onImported={result => { setPartners(result.partners); onImported(result); }} />
              </div>
            </section>;
          })}
        </div>
      </div>
      <div className="flex flex-wrap items-center justify-end gap-3 border-t border-slate-200 bg-slate-50 px-6 py-3">
        <p className="mr-auto text-sm font-semibold" aria-live="polite">{committing ? <span className="inline-flex items-center gap-2 text-slate-600"><LoaderCircle className="h-4 w-4 animate-spin" />Đang nhập từng trường…</span>
          : finished ? <span className="text-emerald-700">Đã nhập xong {done.length} trường.</span>
          : <span className="text-slate-700">{[
            ready.length ? <span key="ready" className="text-emerald-700">{ready.length} trường sẵn sàng · {readyRegistrations} lượt mới</span> : null,
            checking.length ? <span key="checking">{checking.length} đang kiểm tra</span> : null,
            attention.length ? <span key="attention" className="text-rose-700">{attention.length} trường cần xử lý: {attention.map(({ tab }) => tab.name).join(', ')}</span> : null,
            done.length ? <span key="done">{done.length} đã nhập</span> : null,
          ].filter(Boolean).map((part, index) => <Fragment key={index}>{index ? ' · ' : ''}{part}</Fragment>)}</span>}</p>
        {finished ? <button type="button" onClick={close} className="ft-primary">Hoàn tất</button> : <>
          <button type="button" onClick={close} disabled={committing} className="rounded-lg border bg-white px-4 py-2 text-sm font-bold">{done.length ? 'Đóng' : 'Hủy'}</button>
          <button type="button" disabled={committing || !ready.length} onClick={() => void commitAll()} className="ft-primary disabled:opacity-50">{ready.length ? `Nhập ${ready.length} trường · ${readyRegistrations} lượt mới` : 'Xác nhận nhập'}</button>
        </>}
      </div>
    </div>
  </div>;
}
