import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { CheckCircle2, Copy, Download, ExternalLink, KeyRound, Plus, Save, Search, Trash2, Upload } from 'lucide-react';
import LookupCorrectionQueue from './LookupCorrectionQueue';
import ConfirmModal from '../ConfirmModal';
import { matchesSearch } from '../../lib/searchText';

/* Khảo thí → Tra cứu thí sinh: quản trị trang công khai /khaothi/thongtinthisinh.
   Bật từng kỳ thi cho "Tra cứu thông tin dự thi" / "Tra cứu điểm", chọn cột được hiện,
   xem ngày điểm được công bố, và cấp mã cho nhà trường (chốt 08/12/2026). */

type PageDocument = { title: string; url: string };
type PageContent = { examNote: string; practiceNote: string; supportTitle: string; supportTime: string; supportNote: string; supportLink: string; zaloLink: string; facebookLink: string; documents: PageDocument[]; duration?: string; reportLink?: string; deviceNotes?: string[] };
type SessionSettings = { info: boolean; score: boolean; promo: boolean; infoFields: string[]; scoreFields: string[]; note: string; page: PageContent };
type RoundDay = { date: string; candidates: number; scored: number; releaseDate: string; released: boolean };
type LookupSession = { sessionId: string; code: string; name: string; session: string; candidates: number; practiceCandidates: number; settings: SessionSettings; rounds: { roundId: string; round: string; days: RoundDay[] }[] };
type DraftPracticeResult = { eligible: number; newLinks: number; updatedLinks: number; unmatched: number; incomplete: number; conflicts: number; preview: boolean };
type PracticeResult = { saved: number; links: number; unknown: string[]; invalid: string[]; practiceCandidates: number };
type SettingsPayload = { publicUrl: string; canManage: boolean; sessions: LookupSession[]; fields: { info: Record<string, string>; score: Record<string, string> } };
type SchoolRow = { partnerId: string; school: string; known: boolean; sessions: string[]; students: number; registrations: number; hasKey: boolean; hint: string; updatedAt: string };
type IssuedKey = { partnerId: string; school: string; key: string };

const card = 'rounded-xl border border-slate-200 bg-white p-5 shadow-sm';
const chip = (on: boolean) => `inline-flex min-h-9 items-center gap-1.5 rounded-lg border px-3 text-xs font-bold transition ${on ? 'border-[#0863bc] bg-[#edf5ff] text-[#0863bc]' : 'border-slate-200 bg-white text-slate-500 hover:border-slate-300'}`;

async function api<T>(path: string, idToken: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, { ...init, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${idToken}`, ...(init.headers || {}) } });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || 'Không tải được dữ liệu.');
  return data as T;
}

function Toggle({ checked, disabled, onChange, label }: { checked: boolean; disabled?: boolean; onChange: (value: boolean) => void; label: string }) {
  return <label className={`inline-flex items-center gap-2 text-sm font-bold ${disabled ? 'opacity-60' : 'cursor-pointer'}`}>
    <input type="checkbox" className="h-5 w-5 rounded border-slate-300 accent-[#0863bc]" checked={checked} disabled={disabled} onChange={event => onChange(event.target.checked)} />
    <span className={checked ? 'text-[#0863bc]' : 'text-slate-600'}>{label}</span>
  </label>;
}

const textInput = 'mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm disabled:bg-slate-50';

/** Nội dung trang tra cứu thông tin của một kỳ, theo bố cục mail xác nhận (chốt 10/12/2026). */
function PageEditor({ page, disabled, onChange }: { page: PageContent; disabled: boolean; onChange: (page: PageContent) => void }) {
  const set = (key: keyof PageContent) => (event: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => onChange({ ...page, [key]: event.target.value });
  const field = (key: keyof PageContent, label: string, placeholder: string, long = false) => <label className="block"><span className="text-xs font-bold text-slate-500">{label}</span>
    {long ? <textarea rows={2} value={String(page[key] || '')} disabled={disabled} onChange={set(key)} placeholder={placeholder} className={textInput} />
      : <input value={String(page[key] || '')} disabled={disabled} onChange={set(key)} placeholder={placeholder} className={textInput} />}</label>;
  const docs = page.documents || [];
  const setDoc = (index: number, patch: Partial<PageDocument>) => onChange({ ...page, documents: docs.map((doc, i) => i === index ? { ...doc, ...patch } : doc) });
  return <div className="rounded-xl border border-slate-200 bg-white p-4 lg:col-span-2">
    <p className="text-xs font-bold uppercase text-slate-500">Nội dung trang tra cứu thông tin (theo mẫu mail xác nhận)</p>
    <div className="mt-3 grid gap-3 md:grid-cols-2">
      <div className="md:col-span-2">{field('examNote', 'Ghi chú thông tin dự thi', 'Ví dụ: Thi trực tuyến, giám sát qua Google Meet; có mặt trước giờ thi 30 phút.', true)}</div>
      {field('duration', 'Thời lượng bài thi', '60 phút')}
      {field('reportLink', 'Phiếu khiếu nại/báo lỗi', 'https://forms.gle/...')}
      <label className="block md:col-span-2"><span className="text-xs font-bold text-slate-500">Lưu ý bắt buộc về thiết bị và camera (mỗi dòng một ý)</span>
        <textarea rows={4} value={(page.deviceNotes || []).join('\n')} disabled={disabled} onChange={event => onChange({ ...page, deviceNotes: event.target.value.split('\n') })} placeholder="Thiết bị 1 – Máy tính làm bài…" className={textInput} /></label>
      <div className="md:col-span-2">{field('practiceNote', 'Ghi chú bài thi thử', 'Ví dụ: Hai bài thi thử mở đến 12:00 ngày 13/12/2026, mỗi bài 60 phút, có giám sát camera và màn hình.', true)}</div>
      {field('supportTitle', 'Tên buổi hỗ trợ', 'Buổi hỗ trợ trực tuyến qua Google Meet')}
      {field('supportTime', 'Thời gian buổi hỗ trợ', '19:00–20:00 thứ Sáu, 11/12/2026')}
      {field('supportLink', 'Link Google Meet', 'https://meet.google.com/...')}
      {field('supportNote', 'Mô tả buổi hỗ trợ', 'Hướng dẫn làm bài thi thử, bài thi chính thức và giải đáp thắc mắc.')}
      {field('zaloLink', 'Nhóm Zalo chung', 'https://zalo.me/g/...')}
      {field('facebookLink', 'Fanpage', 'https://www.facebook.com/...')}
    </div>
    <p className="mt-4 text-xs font-bold text-slate-500">Tài liệu (Hướng dẫn dự thi, Quy chế…; link Drive xem được công khai)</p>
    <div className="mt-2 grid gap-2">
      {docs.map((doc, index) => <div key={index} className="grid gap-2 sm:grid-cols-[1fr_2fr_auto]">
        <input value={doc.title} disabled={disabled} onChange={event => setDoc(index, { title: event.target.value })} placeholder="Tên tài liệu" aria-label="Tên tài liệu" className={textInput.replace('mt-1 ', '')} />
        <input value={doc.url} disabled={disabled} onChange={event => setDoc(index, { url: event.target.value })} placeholder="https://drive.google.com/..." aria-label="Link tài liệu" className={textInput.replace('mt-1 ', '')} />
        {!disabled && <button type="button" onClick={() => onChange({ ...page, documents: docs.filter((_, i) => i !== index) })} aria-label="Xóa tài liệu" className="inline-flex min-h-10 items-center justify-center rounded-lg border border-slate-300 px-3 text-slate-500 hover:text-rose-600"><Trash2 className="h-4 w-4" aria-hidden="true" /></button>}
      </div>)}
      {!disabled && docs.length < 6 && <button type="button" onClick={() => onChange({ ...page, documents: [...docs, { title: '', url: '' }] })} className="inline-flex w-fit items-center gap-1.5 rounded-lg border border-dashed border-[#0863bc] px-3 py-2 text-xs font-bold text-[#0863bc]"><Plus className="h-3.5 w-3.5" aria-hidden="true" />Thêm tài liệu</button>}
    </div>
  </div>;
}

/** Dán từ Sheet "Mã hồ sơ, link/mã thi thử 1, link/mã thi thử 2" để mỗi em thấy link riêng trên trang tra cứu. */
function PracticeImporter({ sessionId, fieo, count, idToken, onDone, onReload }: {
  sessionId: string; fieo: boolean; count: number; idToken: string; onDone: (count: number) => void; onReload: () => void;
}) {
  const [text, setText] = useState('');
  const [until, setUntil] = useState('');
  const [untilTime, setUntilTime] = useState('');
  const [examDate, setExamDate] = useState('');
  const [draftResult, setDraftResult] = useState<DraftPracticeResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<PracticeResult | null>(null);
  const [problem, setProblem] = useState('');
  const rows = text.split(/\r?\n/).map(line => line.split(/\t|\s*[|;,]\s*/).map(cell => cell.trim())).filter(cells => /^FT-\d+$/i.test(cells[0] || ''));
  const submit = async () => {
    setBusy(true); setProblem(''); setResult(null);
    try {
      const data = await api<PracticeResult>('/api/examination/lookup/practice-links', idToken, { method: 'POST', body: JSON.stringify({
        sessionId, availableUntil: until, untilTime, titles: ['Bài thi thử số 1', 'Bài thi thử số 2', 'Bài thi thử số 3', 'Bài thi thử số 4'],
        rows: rows.map(cells => ({ code: cells[0], links: cells.slice(1) })) }) });
      setResult(data); onDone(data.practiceCandidates); setText('');
    } catch (error) { setProblem(error instanceof Error ? error.message : 'Không nạp được.'); } finally { setBusy(false); }
  };
  const fromDraft = async (preview: boolean) => {
    setBusy(true); setProblem(''); setDraftResult(null);
    try {
      const data = await api<DraftPracticeResult>('/api/examination/lookup/practice-links', idToken, {
        method: 'POST', body: JSON.stringify({ sessionId, fromFieoDraft: true, examDate, availableUntil: until, untilTime, preview }),
      });
      setDraftResult(data);
      if (!preview) onReload();
    } catch (error) { setProblem(error instanceof Error ? error.message : 'Không đọc được tab nháp.'); }
    finally { setBusy(false); }
  };
  return <div className="rounded-xl border border-slate-200 bg-white p-4 lg:col-span-2">
    <p className="text-xs font-bold uppercase text-slate-500">Link thi thử riêng của thí sinh · đang có {count} thí sinh</p>
    <p className="mt-1 text-xs text-slate-500">Dán các cột Mã hồ sơ, Link_thi_thu_1, Link_thi_thu_2 từ tab Nháp (chỉ mã Quilgo hoặc cả đường link đều được). Mỗi em được thay toàn bộ link cũ của kỳ này.</p>
    <textarea rows={4} value={text} onChange={event => setText(event.target.value)} placeholder={'FT-00801\tjGosprsf3LybM0yh\tTgflWGccyNdFyghv'} className={`${textInput} font-mono`} />
    <div className="mt-2 flex flex-wrap items-end gap-3">
      <label className="block"><span className="text-xs font-bold text-slate-500">Hiện đến ngày</span><input type="date" value={until} onChange={event => { setUntil(event.target.value); setDraftResult(null); }} className={textInput} /></label>
      <label className="block"><span className="text-xs font-bold text-slate-500">Giờ đóng (không bắt buộc)</span><input type="time" value={untilTime} onChange={event => { setUntilTime(event.target.value); setDraftResult(null); }} className={textInput} /></label>
      <button type="button" disabled={busy || !rows.length} onClick={() => void submit()} className="inline-flex min-h-10 items-center gap-2 rounded-lg bg-[#0863bc] px-4 text-sm font-bold text-white disabled:opacity-50"><Upload className="h-4 w-4" aria-hidden="true" />{busy ? 'Đang nạp…' : `Nạp link cho ${rows.length} thí sinh`}</button>
    </div>
    {fieo && <div className="mt-4 border-t border-slate-200 pt-3">
      <div className="flex flex-wrap items-end gap-3">
        <label className="block"><span className="text-xs font-bold text-slate-500">Ngày thi của đợt trên tab Nháp FIEO chính thức</span>
          <input type="date" value={examDate} onChange={event => { setExamDate(event.target.value); setDraftResult(null); }} className={textInput} /></label>
        <button type="button" disabled={busy || !examDate || !until} onClick={() => void fromDraft(true)} className="min-h-11 rounded-lg border border-[#0863bc] px-4 text-sm font-bold text-[#0863bc] disabled:opacity-50">Kiểm tra từ Sheet</button>
        {draftResult?.preview && draftResult.newLinks + draftResult.updatedLinks > 0 &&
          <button type="button" disabled={busy} onClick={() => void fromDraft(false)} className="min-h-11 rounded-lg bg-[#0863bc] px-4 text-sm font-bold text-white">Nạp link từ Sheet</button>}
      </div>
      {draftResult && <p role="status" className="mt-2 text-sm text-slate-700">
        {draftResult.preview ? 'Kiểm tra xong.' : 'Đã nạp từ Sheet.'} {draftResult.eligible} thí sinh khớp. {draftResult.newLinks} link mới, {draftResult.updatedLinks} link cập nhật hạn.
        {' '}{draftResult.unmatched} dòng chưa khớp, {draftResult.incomplete} dòng thiếu link hoặc link sai, {draftResult.conflicts} dòng có link trùng hoặc khác dữ liệu đã lưu.
      </p>}
    </div>}
    {problem && <p role="alert" className="mt-2 text-sm font-semibold text-rose-700">{problem}</p>}
    {result && <p role="status" className="mt-2 text-sm text-emerald-800">Đã nạp {result.links} link cho {result.saved} thí sinh.{result.unknown.length ? ` Không thuộc kỳ: ${result.unknown.join(', ')}.` : ''}{result.invalid.length ? ` Link không hợp lệ: ${result.invalid.join(', ')}.` : ''}</p>}
  </div>;
}

export default function CandidateLookupAdmin({ idToken }: { idToken: string }) {
  const [data, setData] = useState<SettingsPayload | null>(null);
  const [draft, setDraft] = useState<Record<string, SessionSettings>>({});
  const [schools, setSchools] = useState<SchoolRow[]>([]);
  const [issued, setIssued] = useState<IssuedKey[]>([]);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [saving, setSaving] = useState(false);
  const [busyKeys, setBusyKeys] = useState(false);
  const [showArchived, setShowArchived] = useState(false);
  const [schoolQuery, setSchoolQuery] = useState('');
  const [confirmReset, setConfirmReset] = useState<SchoolRow | null>(null);

  const load = useCallback(async () => {
    try {
      const [settings, schoolData] = await Promise.all([
        api<SettingsPayload>('/api/examination/lookup/settings', idToken),
        api<{ schools: SchoolRow[] }>('/api/examination/lookup/schools', idToken),
      ]);
      setData(settings);
      setDraft(Object.fromEntries(settings.sessions.map(item => [item.sessionId, item.settings])));
      setSchools(schoolData.schools);
    } catch (problem) { setError(problem instanceof Error ? problem.message : 'Không tải được dữ liệu.'); }
  }, [idToken]);
  useEffect(() => { void load(); }, [load]);

  const canManage = !!data?.canManage;
  const dirty = useMemo(() => !!data && data.sessions.some(item => JSON.stringify(item.settings) !== JSON.stringify(draft[item.sessionId])), [data, draft]);
  const update = (sessionId: string, patch: Partial<SessionSettings>) => setDraft(current => ({ ...current, [sessionId]: { ...current[sessionId], ...patch } }));
  const toggleField = (sessionId: string, kind: 'infoFields' | 'scoreFields', field: string) => {
    const fields = draft[sessionId][kind];
    update(sessionId, { [kind]: fields.includes(field) ? fields.filter(item => item !== field) : [...fields, field] });
  };

  const save = async () => {
    setSaving(true); setError(''); setNotice('');
    try {
      const saved = await api<SettingsPayload>('/api/examination/lookup/settings', idToken, { method: 'PUT', body: JSON.stringify({ sessions: draft }) });
      setData(saved);
      setDraft(Object.fromEntries(saved.sessions.map(item => [item.sessionId, item.settings])));
      setNotice('Đã lưu cài đặt. Trang tra cứu áp dụng ngay.');
    } catch (problem) { setError(problem instanceof Error ? problem.message : 'Không lưu được.'); } finally { setSaving(false); }
  };

  const issueKeys = async (body: Record<string, unknown>) => {
    setBusyKeys(true); setError(''); setNotice('');
    try {
      const result = await api<{ issued: IssuedKey[]; schools: SchoolRow[] }>('/api/examination/lookup/schools', idToken, { method: 'POST', body: JSON.stringify(body) });
      setIssued(current => [...result.issued, ...current.filter(item => !result.issued.some(next => next.partnerId === item.partnerId))]);
      setSchools(result.schools);
    } catch (problem) { setError(problem instanceof Error ? problem.message : 'Không tạo được mã.'); } finally { setBusyKeys(false); }
  };

  const exportKeys = async () => {
    const XLSX = await import('xlsx');
    const sheet = XLSX.utils.aoa_to_sheet([['Trường', 'Mã khóa', 'Trang tra cứu'], ...issued.map(item => [item.school, item.key, data?.publicUrl || ''])]);
    const book = XLSX.utils.book_new();
    XLSX.utils.book_append_sheet(book, sheet, 'Mã tra cứu');
    XLSX.writeFile(book, `Ma tra cuu nha truong ${new Date().toLocaleDateString('vi-VN').replace(/\//g, '-')}.xlsx`);
  };

  const copy = (text: string, message: string) => { void navigator.clipboard.writeText(text).then(() => setNotice(message)).catch(() => undefined); };

  if (!data) return <div className={card}>{error ? <p role="alert" className="text-sm font-semibold text-rose-700">{error}</p> : <p className="text-sm text-slate-500">Đang tải cài đặt tra cứu…</p>}</div>;

  const enabledCount = Object.values(draft).filter(item => item.info || item.score).length;
  const sessions = data.sessions.filter(item => showArchived || draft[item.sessionId]?.info || draft[item.sessionId]?.score || !/lưu trữ/i.test(item.session));
  const shownSchools = schools.filter(item => matchesSearch(`${item.school} ${item.sessions.join(' ')}`, schoolQuery));
  const missing = schools.filter(item => !item.hasKey && item.known).length;

  return <div className="space-y-6">
    <section className={`${card} flex flex-wrap items-center justify-between gap-4`}>
      <div className="min-w-0">
        <p className="text-xs font-bold uppercase tracking-wide text-[#aa3000]">Trang công khai</p>
        <h2 className="mt-1 text-xl font-extrabold text-[#001e40]">Tra cứu thông tin thí sinh</h2>
        <p className="mt-1 break-all text-sm text-slate-600">{data.publicUrl}</p>
        <p className="mt-1 text-sm text-slate-500">Đang mở {enabledCount} kỳ thi. Điểm của mỗi vòng chỉ hiện từ ngày thi + 3 ngày (hoặc ngày công bố khai ở vòng thi, nếu muộn hơn).</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <a href={data.publicUrl} target="_blank" rel="noreferrer" className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-[#0863bc] px-4 text-sm font-bold text-white"><ExternalLink className="h-4 w-4" aria-hidden="true" />Mở trang</a>
        <button type="button" onClick={() => copy(data.publicUrl, 'Đã sao chép link trang tra cứu.')} className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-slate-300 px-4 text-sm font-bold text-[#001e40]"><Copy className="h-4 w-4" aria-hidden="true" />Sao chép link</button>
      </div>
    </section>

    <LookupCorrectionQueue token={idToken} />

    {(error || notice) && <p role={error ? 'alert' : 'status'} className={`rounded-lg border px-4 py-3 text-sm font-semibold ${error ? 'border-rose-200 bg-rose-50 text-rose-700' : 'border-emerald-200 bg-emerald-50 text-emerald-800'}`}>{error || notice}</p>}

    <section className={card}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-lg font-extrabold text-[#001e40]">Cuộc thi hiện trên trang tra cứu</h2>
          <p className="mt-1 text-sm text-slate-500">Kỳ nào không bật thì không có trong ô "Cuộc thi". Chọn những cột được phép hiện cho phụ huynh và nhà trường (nhà trường không bao giờ thấy mật khẩu).</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <Toggle checked={showArchived} onChange={setShowArchived} label="Hiện cả kỳ lưu trữ" />
          {canManage && <button type="button" disabled={!dirty || saving} onClick={() => void save()} className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-[#0863bc] px-4 text-sm font-bold text-white disabled:opacity-50"><Save className="h-4 w-4" aria-hidden="true" />{saving ? 'Đang lưu…' : 'Lưu cài đặt'}</button>}
        </div>
      </div>
      <div className="mt-4 grid gap-4">
        {sessions.map(item => {
          const value = draft[item.sessionId];
          const open = value.info || value.score;
          return <article key={item.sessionId} className={`rounded-xl border p-4 ${open ? 'border-[#cfe0f7] bg-[#f8fbff]' : 'border-slate-200 bg-white'}`}>
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="font-extrabold text-[#001e40]">{item.code} <span className="font-semibold text-slate-500">· {item.session}</span></p>
                <p className="text-sm text-slate-500">{item.name} · {item.candidates.toLocaleString('vi-VN')} thí sinh</p>
              </div>
              <div className="flex flex-wrap gap-4">
                <Toggle checked={value.info} disabled={!canManage} onChange={checked => update(item.sessionId, { info: checked })} label="Tra cứu thông tin dự thi" />
                <Toggle checked={value.score} disabled={!canManage} onChange={checked => update(item.sessionId, { score: checked })} label="Tra cứu điểm" />
                <Toggle checked={value.promo} disabled={!canManage} onChange={checked => update(item.sessionId, { promo: checked })} label="Quảng cáo trên trang" />
              </div>
            </div>
            {open && <div className="mt-4 grid gap-4 lg:grid-cols-2">
              {value.info && <div><p className="text-xs font-bold uppercase text-slate-500">Cột thông tin dự thi</p><div className="mt-2 flex flex-wrap gap-2">
                {Object.entries(data.fields.info).map(([field, label]) => <button key={field} type="button" disabled={!canManage} aria-pressed={value.infoFields.includes(field)} onClick={() => toggleField(item.sessionId, 'infoFields', field)} className={chip(value.infoFields.includes(field))}>{value.infoFields.includes(field) && <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />}{label}</button>)}
              </div></div>}
              {value.score && <div><p className="text-xs font-bold uppercase text-slate-500">Cột điểm</p><div className="mt-2 flex flex-wrap gap-2">
                {Object.entries(data.fields.score).map(([field, label]) => <button key={field} type="button" disabled={!canManage} aria-pressed={value.scoreFields.includes(field)} onClick={() => toggleField(item.sessionId, 'scoreFields', field)} className={chip(value.scoreFields.includes(field))}>{value.scoreFields.includes(field) && <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />}{label}</button>)}
              </div></div>}
              <label className="block lg:col-span-2"><span className="text-xs font-bold uppercase text-slate-500">Ghi chú hiện dưới ô Cuộc thi (không bắt buộc)</span>
                <input value={value.note} disabled={!canManage} maxLength={500} onChange={event => update(item.sessionId, { note: event.target.value })} placeholder="Ví dụ: Điểm FIMO đợt 2 công bố ngày 09/12/2026." className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm" /></label>
              {value.info && <PageEditor page={value.page} disabled={!canManage} onChange={page => update(item.sessionId, { page })} />}
              {value.info && canManage && <PracticeImporter sessionId={item.sessionId} fieo={item.code === 'FIEO'} count={item.practiceCandidates} idToken={idToken} onReload={() => {
                  void api<SettingsPayload>('/api/examination/lookup/settings', idToken).then(next => setData(next)).catch(() => undefined);
                }}
                onDone={count => setData(current => current && { ...current, sessions: current.sessions.map(row => row.sessionId === item.sessionId ? { ...row, practiceCandidates: count } : row) })} />}
              {item.rounds.length > 0 && <div className="overflow-x-auto lg:col-span-2"><table className="min-w-full text-left text-sm">
                <thead className="text-xs uppercase text-slate-500"><tr><th className="py-2 pr-4">Vòng</th><th className="py-2 pr-4">Ngày thi</th><th className="py-2 pr-4">Thí sinh</th><th className="py-2 pr-4">Đã có điểm</th><th className="py-2">Điểm hiện từ</th></tr></thead>
                <tbody>{item.rounds.flatMap(round => round.days.map(day => <tr key={`${round.roundId}-${day.date}`} className="border-t border-slate-100">
                  <td className="py-2 pr-4 font-semibold text-[#001e40]">{round.round}</td><td className="py-2 pr-4">{day.date}</td><td className="py-2 pr-4">{day.candidates}</td><td className="py-2 pr-4">{day.scored}</td>
                  <td className="py-2">{day.releaseDate}{day.released ? <span className="ml-2 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-bold text-emerald-700">Đang hiện</span> : <span className="ml-2 rounded-full bg-amber-50 px-2 py-0.5 text-xs font-bold text-amber-700">Chưa tới ngày</span>}</td>
                </tr>))}</tbody>
              </table></div>}
            </div>}
          </article>;
        })}
      </div>
    </section>

    <section className={card}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-lg font-extrabold text-[#001e40]"><KeyRound className="h-5 w-5 text-[#aa3000]" aria-hidden="true" />Mã tra cứu cho nhà trường</h2>
          <p className="mt-1 max-w-3xl text-sm text-slate-500">Các trường đã đăng ký theo nhóm (nhập danh sách trường). Mã chỉ hiện một lần ngay khi tạo: tải Excel hoặc sao chép để gửi trường. Đổi mã thì mã cũ hết hiệu lực.</p>
        </div>
        {canManage && <button type="button" disabled={busyKeys || !missing} onClick={() => void issueKeys({ missingOnly: true })} className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-[#0863bc] px-4 text-sm font-bold text-white disabled:opacity-50">{busyKeys ? 'Đang tạo…' : `Tạo mã cho ${missing} trường chưa có`}</button>}
      </div>

      {issued.length > 0 && <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-sm font-bold text-emerald-900">Mã vừa tạo ({issued.length}). Lưu lại ngay: rời trang sẽ không xem lại được.</p>
          <div className="flex flex-wrap gap-2">
            <button type="button" onClick={() => void exportKeys()} className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-emerald-300 bg-white px-3 text-sm font-bold text-emerald-800"><Download className="h-4 w-4" aria-hidden="true" />Tải Excel</button>
            <button type="button" onClick={() => copy(issued.map(item => `${item.school}: ${item.key}`).join('\n') + `\nTrang tra cứu: ${data.publicUrl}`, 'Đã sao chép danh sách mã.')} className="inline-flex min-h-10 items-center gap-2 rounded-lg border border-emerald-300 bg-white px-3 text-sm font-bold text-emerald-800"><Copy className="h-4 w-4" aria-hidden="true" />Sao chép tất cả</button>
          </div>
        </div>
        <ul className="mt-3 grid gap-1.5 text-sm">{issued.map(item => <li key={item.partnerId} className="flex flex-wrap items-center gap-3"><code className="rounded bg-white px-2 py-1 font-bold tracking-widest text-[#001e40] ring-1 ring-emerald-200">{item.key}</code><span className="font-semibold text-emerald-900">{item.school}</span></li>)}</ul>
      </div>}

      <label className="relative mt-4 block max-w-sm"><span className="sr-only">Tìm trường</span><Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" aria-hidden="true" />
        <input value={schoolQuery} onChange={event => setSchoolQuery(event.target.value)} placeholder="Tìm trường…" className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm" /></label>
      {shownSchools.length === 0 ? <p className="mt-4 text-sm text-slate-500">{schools.length ? 'Không có trường phù hợp.' : 'Chưa có trường nào đăng ký theo nhóm. Mã được tạo sau khi nhập danh sách của trường ở Nhập dữ liệu.'}</p>
        : <div className="mt-3 overflow-x-auto"><table className="min-w-full text-left text-sm">
          <thead className="bg-slate-50 text-xs uppercase text-slate-500"><tr><th className="px-3 py-2">Trường</th><th className="px-3 py-2">Cuộc thi</th><th className="px-3 py-2">Học sinh</th><th className="px-3 py-2">Mã tra cứu</th><th className="px-3 py-2"><span className="sr-only">Thao tác</span></th></tr></thead>
          <tbody>{shownSchools.map(item => <tr key={item.partnerId} className="border-t border-slate-100">
            <td className="px-3 py-2.5 font-semibold text-[#001e40]">{item.school}{!item.known && <span className="ml-2 text-xs font-normal text-amber-700">(chưa có hồ sơ đối tác)</span>}</td>
            <td className="px-3 py-2.5">{item.sessions.join(', ')}</td>
            <td className="px-3 py-2.5">{item.students}{item.registrations !== item.students && <span className="ml-1 text-xs text-slate-500">({item.registrations} lượt)</span>}</td>
            <td className="px-3 py-2.5">{item.hasKey ? <span className="text-emerald-700">Đã có (…{item.hint}) · {new Date(item.updatedAt).toLocaleDateString('vi-VN')}</span> : <span className="text-slate-400">Chưa có</span>}</td>
            <td className="px-3 py-2.5 text-right">{canManage && item.known && <button type="button" disabled={busyKeys} onClick={() => item.hasKey ? setConfirmReset(item) : void issueKeys({ partnerIds: [item.partnerId] })} className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-bold text-[#001e40] disabled:opacity-50">{item.hasKey ? 'Đổi mã' : 'Tạo mã'}</button>}</td>
          </tr>)}</tbody>
        </table></div>}
    </section>
    <ConfirmModal isOpen={!!confirmReset} onClose={() => setConfirmReset(null)} onConfirm={() => { const target = confirmReset; setConfirmReset(null); if (target) void issueKeys({ partnerIds: [target.partnerId] }); }}
      title="Đổi mã tra cứu" message={`Mã cũ của ${confirmReset?.school || ''} sẽ hết hiệu lực ngay. Bạn cần gửi mã mới cho trường. Tiếp tục?`} confirmText="Đổi mã mới" type="warning" />
  </div>;
}
