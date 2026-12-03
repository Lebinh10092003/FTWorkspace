import { forwardRef, useEffect, useImperativeHandle, useMemo, useRef, useState } from 'react';
import { AlertTriangle, CheckCircle2 } from 'lucide-react';
import type { Candidate, ExaminationSession } from './types';
import type { Partner } from './Partners';
import { formatBirthDate } from './ui';

export type ImportIssue = { level: 'error' | 'warning'; message: string; row?: number };
type BatchInfo = { number: number; date: string; adding?: number; existing?: number } | null;
export type BatchOption = { number: number; label: string };
type ImportReport = { batch?: BatchInfo; batchAdded?: number; sessionId: string; label: string; registrations: number; newCandidates: number; existingCandidates: number; newRegistrations: number; existingRegistrations: number; amount: number | null; assigned: number; alreadyAssigned: number; waiting: number };
type Match = { code: string; name: string; birthDate: string; school: string; reason: string };
type ProfileChange = { field: string; label: string; old: string; new: string };
type PreviewRow = { row: number; name: string; contest: string; sessionId: string; needsDecision?: boolean; resolvedCode?: string; skipped?: boolean; matches: Match[]; changes?: ProfileChange[] };
type Preview = {
  sheet: string; sheets: string[]; partner: Partial<Partner> & { address?: string }; newPartner: boolean;
  previewToken: string; canCommit: boolean; issues: ImportIssue[]; skippedRows?: number[];
  summary: { rows: number; candidates: number; newCandidates: number; existingCandidates: number; registrations: number; newRegistrations: number; existingRegistrations: number; preservedIndividualRegistrations?: number; batchAdditions?: number; sessions: number };
  routes: { contest: string; sessionId: string; options: { id: string; label: string }[] }[];
  groups: { sessionId: string; label: string; registrations: number; amount: number | null; assigned: number; waiting: number; batch?: BatchInfo }[];
  batchOptions?: BatchOption[];
  rows: PreviewRow[];
};
export type ImportResult = { items: Candidate[]; partners: Partner[]; sessions: ExaminationSession[]; issues: ImportIssue[]; summary: Preview['summary']; report: ImportReport[] };
type IssueGroup = { level: ImportIssue['level']; message: string; rows: number[] };

/** Where the school list comes from: an uploaded Excel file, or one tab of a Google Sheet. */
export type PanelSource = { kind: 'file'; initialFile: File | null } | { kind: 'sheet'; url: string; sheet: string };
export type PanelStatus = { batchOptions: BatchOption[]; hasSource: boolean; previewed: boolean; checking: boolean; canCommit: boolean; registrations: number; newRegistrations: number; batchAdditions: number; batchNumber: number; skipped: number; blockers: string[]; done: boolean; school: string; error: string };
export type SchoolImportPanelHandle = {
  check: () => void;
  /** With ``revalidate`` the list is checked again first (another school may have just been imported) and only imported when nothing changed. */
  commit: (options?: { revalidate?: boolean }) => Promise<ImportResult | null>;
};
export type Schedule = <T>(task: () => Promise<T>) => Promise<T>;

const fieldClass = 'mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm';
const DUPLICATE_DECISION = 'Cần xác nhận hồ sơ có khả năng trùng.';
const NEW_PROFILE = '__new__';
const runNow: Schedule = task => task();
const formatDay = (iso: string) => iso.split('-').reverse().join('/');
const batchText = (batch?: BatchInfo) => batch ? `Đợt ${batch.number} · ${formatDay(batch.date)}` : '';

/** Năm học đang diễn ra: từ tháng 7 là năm học mới (30/11/2026 → 2026-2027). */
export function currentAcademicYear(today = new Date()) {
  const year = today.getFullYear();
  return today.getMonth() >= 6 ? `${year}-${year + 1}` : `${year - 1}-${year}`;
}

export const academicYears = (sessions: ExaminationSession[]) => [...new Set(sessions.map(s => s.academicYear || (s.time.match(/20\d{2}/g) || []).slice(0, 2).join('-')).filter(Boolean))].sort().reverse();

// One message per kind with its rows, instead of one line per row.
export function groupIssues(issues: ImportIssue[]): IssueGroup[] {
  const groups = new Map<string, IssueGroup>();
  issues.forEach(issue => {
    const key = `${issue.level}|${issue.message}`;
    const group = groups.get(key) || { level: issue.level, message: issue.message, rows: [] };
    if (issue.row && !group.rows.includes(issue.row)) group.rows.push(issue.row);
    groups.set(key, group);
  });
  return [...groups.values()].sort((left, right) => Number(left.level === 'warning') - Number(right.level === 'warning'));
}

export const rowList = (rows: number[]) => rows.length ? `Dòng ${rows.slice(0, 30).join(', ')}${rows.length > 30 ? ` … (+${rows.length - 30})` : ''}` : '';

const authHeaders = (idToken?: string | null): Record<string, string> => idToken ? { Authorization: `Bearer ${idToken}` } : {};

export function usePartners(idToken?: string | null) {
  const [partners, setPartners] = useState<Partner[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    fetch('/api/examination/partners', { headers: authHeaders(idToken) })
      .then(async response => { if (!response.ok) throw new Error('Không thể tải danh sách đối tác.'); return response.json(); })
      .then(data => { if (active) { setPartners(data.partners || []); setLoaded(true); } })
      .catch(cause => { if (active) setError(cause.message); });
    return () => { active = false; };
  }, [idToken]);
  return { partners, setPartners, loaded, error };
}

type Props = {
  idToken?: string | null; sessions: ExaminationSession[]; source: PanelSource;
  partners: Partner[]; partnersLoaded: boolean; partnersError?: string;
  schedule?: Schedule; onStatus?: (status: PanelStatus) => void; onImported?: (result: ImportResult) => void;
  /** Năm học / đợt áp dụng chung (popup nhiều trường); mỗi khung vẫn sửa riêng được. */
  defaults?: { academicYear?: string; batch?: number };
};

const SchoolImportPanel = forwardRef<SchoolImportPanelHandle, Props>(function SchoolImportPanel({ idToken, sessions, source, partners, partnersLoaded, partnersError = '', schedule = runNow, onStatus, onImported, defaults }, ref) {
  const [partnerId, setPartnerId] = useState('');
  const [partner, setPartner] = useState<Partial<Partner>>({});
  const [file, setFile] = useState<File | null>(source.kind === 'file' ? source.initialFile : null);
  const [sheet, setSheet] = useState(source.kind === 'sheet' ? source.sheet : '');
  const years = useMemo(() => academicYears(sessions), [sessions]);
  const [academicYear, setAcademicYear] = useState(() => defaults?.academicYear ?? (years.includes(currentAcademicYear()) ? currentAcademicYear() : ''));
  const [batch, setBatch] = useState(defaults?.batch || 0);
  const [sessionMapping, setSessionMapping] = useState<Record<string, string>>({});
  const [candidateMatches, setCandidateMatches] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<Preview | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const hasSource = source.kind === 'sheet' || Boolean(file);
  const [stale, setStale] = useState(hasSource);
  const [rowFilter, setRowFilter] = useState<'review' | 'changes' | 'all'>('review');
  const revision = useRef(0);
  const active = useRef(true);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  // Any change re-checks the list automatically; the previous preview stays on
  // screen meanwhile so the operator keeps their place in the table.
  const invalidate = () => { revision.current += 1; setStale(true); setPreview(current => current ? { ...current, canCommit: false, previewToken: '' } : null); setError(''); };
  const choosePartner = (id: string) => {
    invalidate(); setPartnerId(id);
    setPartner(id ? partners.find(p => p.id === id) || {} : {});
  };
  const send = async (action: 'preview' | 'commit', previewToken?: string) => {
    const options = { action, partnerId, partner, academicYear, batch, sheet, sessionMapping, candidateMatches, previewToken };
    let response: Response;
    if (source.kind === 'sheet') {
      response = await fetch('/api/examination/import/school-sheet', { method: 'POST', body: JSON.stringify({ ...options, url: source.url }), headers: { 'Content-Type': 'application/json', ...authHeaders(idToken) } });
    } else {
      const body = new FormData();
      body.append('file', file as File);
      body.append('options', JSON.stringify(options));
      response = await fetch('/api/examination/import/school', { method: 'POST', body, headers: authHeaders(idToken) });
    }
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'Không thể nhập danh sách.');
    return data;
  };
  const runPreview = async (): Promise<Preview | null> => {
    if (!hasSource) { setError('Chọn file Excel trước khi kiểm tra.'); return null; }
    const currentRevision = revision.current;
    setBusy(true); setError('');
    try {
      const data: Preview = await schedule(() => send('preview'));
      if (!active.current || currentRevision !== revision.current) return null;
      setPreview(data); setStale(false);
      if (!data.newPartner && data.partner.id) { setPartnerId(data.partner.id); setPartner(data.partner); }
      return data;
    } catch (cause) {
      if (active.current) { setError((cause instanceof Error && cause.message) || 'Không thể kiểm tra danh sách.'); setStale(false); }
      return null;
    } finally { if (active.current) setBusy(false); }
  };
  const runCommit = async (token: string): Promise<ImportResult | null> => {
    setBusy(true); setError('');
    try {
      const data: ImportResult = await send('commit', token);
      if (!active.current) return data;
      setResult(data); setPreview(null); onImported?.(data);
      return data;
    } catch (cause) {
      if (active.current) {
        setError((cause instanceof Error && cause.message) || 'Không thể nhập danh sách.');
        // A rejected commit (expired/changed data) is re-checked, not discarded.
        revision.current += 1; setStale(true);
      }
      return null;
    } finally { if (active.current) setBusy(false); }
  };
  const commit = async ({ revalidate = false } = {}) => {
    if (result || !preview?.canCommit) return null;
    if (!revalidate) return runCommit(preview.previewToken);
    const before = preview.summary;
    const fresh = await runPreview();
    if (!fresh?.canCommit) return null;
    const after = fresh.summary;
    if (after.registrations !== before.registrations || after.newRegistrations !== before.newRegistrations || after.candidates !== before.candidates) {
      setError('Dữ liệu trên web vừa thay đổi (có thể do trường khác vừa nhập). Xem lại số liệu bên dưới rồi bấm nhập lần nữa.');
      return null;
    }
    return runCommit(fresh.previewToken);
  };
  useImperativeHandle(ref, () => ({ check: () => { void runPreview(); }, commit }));
  useEffect(() => {
    if (!stale || busy || !hasSource || !partnersLoaded || result) return;
    const timer = window.setTimeout(() => void runPreview(), 500);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [stale, busy, file, partnersLoaded, partnerId, partner, academicYear, batch, sheet, sessionMapping, candidateMatches]);
  // The shared year/batch of the multi-school popup reaches every frame.
  const firstDefaults = useRef(true);
  useEffect(() => {
    if (firstDefaults.current) { firstDefaults.current = false; return; }
    if (result) return;
    if (defaults?.academicYear !== undefined) { setAcademicYear(defaults.academicYear); setSessionMapping({}); }
    if (defaults?.batch !== undefined) setBatch(defaults.batch);
    invalidate();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [defaults?.academicYear, defaults?.batch]);
  const displayedPartner = partnerId ? partner : { ...(preview?.partner || {}), ...partner };
  const updatePartner = (field: keyof Partner, value: string) => {
    setPartner({ ...displayedPartner, [field]: value }); invalidate();
  };
  const chooseMatch = (row: number, code: string) => { setCandidateMatches(current => ({ ...current, [row]: code })); invalidate(); };

  // A pupil registering several contests is one decision, not one per contest.
  const pupils = useMemo(() => {
    const byRow = new Map<number, PreviewRow & { contests: string[] }>();
    (preview?.rows || []).forEach(row => {
      const current = byRow.get(row.row);
      if (current) { if (row.contest && !current.contests.includes(row.contest)) current.contests.push(row.contest); }
      else byRow.set(row.row, { ...row, contests: row.contest ? [row.contest] : [] });
    });
    return [...byRow.values()];
  }, [preview]);
  const undecided = pupils.filter(row => row.needsDecision && !candidateMatches[String(row.row)]);
  const reviewRows = pupils.filter(row => row.matches.length > 0 || row.skipped);
  // A profile the import will update (new phone, email added…), shown before it is written.
  const changedRows = pupils.filter(row => !row.skipped && (row.changes || []).length > 0 && (candidateMatches[String(row.row)] || row.resolvedCode || '') !== NEW_PROFILE);
  const visibleRows = rowFilter === 'all' ? pupils : rowFilter === 'changes' ? changedRows : reviewRows;
  const issueGroups = useMemo(() => groupIssues((preview?.issues || []).filter(issue => issue.message !== DUPLICATE_DECISION)), [preview]);
  // Row errors only drop that row; errors without a row block the whole list.
  const errorGroups = issueGroups.filter(group => group.level === 'error' && !group.rows.length);
  const skippedGroups = issueGroups.filter(group => group.level === 'error' && group.rows.length);
  const skippedCount = preview?.skippedRows?.length || 0;
  const warningGroups = issueGroups.filter(group => group.level === 'warning');
  const checking = busy || stale;
  // A possible duplicate is never left out silently: the school waits until
  // each such row has its profile chosen (chốt 01/12/2026: đủ 100% thí sinh).
  const blockers = [...errorGroups.map(group => group.message), ...(undecided.length ? [`Còn ${undecided.length} dòng nghi trùng cần chọn hồ sơ`] : [])];
  const shownError = error || partnersError;

  const statusRef = useRef(onStatus);
  statusRef.current = onStatus;
  const school = String(displayedPartner.school || '');
  const canCommit = Boolean(preview?.canCommit) && !undecided.length && !checking && !result;
  const registrations = preview?.summary.registrations || 0;
  const newRegistrations = preview?.summary.newRegistrations || 0;
  const batchAdditions = preview?.summary.batchAdditions || 0;
  const batchNumber = preview?.groups.find(group => group.batch)?.batch?.number || 0;
  const blockerKey = blockers.join('|');
  const previewed = Boolean(preview);
  const batchOptions = preview?.batchOptions;
  const batchKey = JSON.stringify(batchOptions || []);
  useEffect(() => {
    statusRef.current?.({ batchOptions: JSON.parse(batchKey), hasSource, previewed, checking, canCommit, registrations, newRegistrations, batchAdditions, batchNumber, skipped: skippedCount - undecided.length, blockers: blockerKey ? blockerKey.split('|') : [], done: Boolean(result), school, error: shownError });
  }, [batchKey, hasSource, previewed, checking, canCommit, registrations, newRegistrations, batchAdditions, batchNumber, skippedCount, undecided.length, blockerKey, result, school, shownError]);

  return <div>
    {shownError && <p role="alert" className="mb-4 rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{shownError}</p>}
    {result ? <div className="space-y-4">
      <h3 className="text-lg font-extrabold text-[#001e40]">Báo cáo kết quả nhập</h3>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{[
        ['Thí sinh trong file', result.summary.candidates], ['Hồ sơ thí sinh mới', result.summary.newCandidates],
        ['Hồ sơ đã có được dùng lại', result.summary.existingCandidates], ['Lượt đăng ký bổ sung', result.summary.newRegistrations],
      ].map(([label, count]) => <div key={label} className="rounded-xl bg-emerald-50 p-4"><p className="text-xs font-bold text-emerald-800">{label}</p><b className="mt-2 block text-2xl text-[#001e40]">{count}</b></div>)}</div>
      <p className="text-sm text-slate-600">{result.summary.registrations} lượt đăng ký thuộc {result.summary.sessions} kỳ, gồm {result.summary.existingRegistrations} lượt đã có. Một học sinh đăng ký nhiều cuộc thi chỉ được tính một lần ở tổng số thí sinh.</p>
      {!!result.summary.preservedIndividualRegistrations && <p className="rounded-lg bg-blue-50 p-3 text-sm text-[#001e40]">Giữ nguyên {result.summary.preservedIndividualRegistrations} lượt đăng ký cá nhân cùng dữ liệu thanh toán và phân phòng đã có. Các lượt này không tính lại vào khoản thu của trường.</p>}
      <div className="overflow-x-auto"><table className="ft-table min-w-[950px]"><thead><tr><th>Cuộc thi / Kỳ tổ chức</th><th>Học sinh đăng ký</th><th>Hồ sơ mới</th><th>Hồ sơ đã có</th><th>Đăng ký bổ sung</th><th>Đã thuộc kỳ</th><th>Lệ phí trong file</th><th>Đợt thi</th><th>Phân phòng</th></tr></thead><tbody>{result.report.map(group => <tr key={group.sessionId}><td className="font-bold">{group.label}</td><td>{group.registrations}</td><td>{group.newCandidates}</td><td>{group.existingCandidates}</td><td>{group.newRegistrations}</td><td>{group.existingRegistrations}</td><td>{group.amount === null ? 'Chưa đủ lệ phí' : `${group.amount.toLocaleString('vi-VN')}đ`}</td><td>{group.batch ? `${batchText(group.batch)} · ${group.batchAdded || 0} xếp mới` : 'Chờ Khảo thí xếp'}</td><td>{group.assigned} mới · {group.alreadyAssigned} đã phân · {group.waiting} chờ</td></tr>)}</tbody></table></div>
      <p className="text-sm text-emerald-800">Báo cáo đã được ghi vào nhật ký từng kỳ. Dữ liệu chờ đồng bộ vào các Sheet đã liên kết.</p>
      {groupIssues(result.issues).map(group => <p key={`${group.level}-${group.message}`} className="text-sm text-amber-800">{group.message}{group.rows.length ? ` (${rowList(group.rows)})` : ''}</p>)}
    </div> : <>
      <fieldset disabled={busy} className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 disabled:opacity-60">
        {source.kind === 'file'
          ? <label className="text-sm font-bold sm:col-span-2">File đăng ký (.xlsx){file && <span className="ml-2 font-normal text-slate-500">· {file.name}</span>}<input type="file" accept=".xlsx" className={fieldClass} onChange={event => { setFile(event.target.files?.[0] || null); setSheet(''); setSessionMapping({}); setCandidateMatches({}); setPreview(null); invalidate(); }} /></label>
          : <div className="text-sm font-bold sm:col-span-2">Tab Google Sheet<p className={`${fieldClass} truncate bg-slate-50 font-normal text-slate-700`}>{source.sheet}</p></div>}
        <label className="text-sm font-bold">Năm học<select className={fieldClass} value={academicYear} onChange={event => { setAcademicYear(event.target.value); setSessionMapping({}); invalidate(); }}><option value="">Tự xác định / tất cả</option>{years.map(year => <option key={year}>{year}</option>)}</select></label>
        <label className="text-sm font-bold lg:col-span-3">Đối tác trường học<select className={fieldClass} value={partnerId} onChange={event => choosePartner(event.target.value)} disabled={!partnersLoaded}><option value="">Chọn trường hoặc nhập trường mới</option>{partners.map(p => <option key={p.id} value={p.id}>{p.school} · {p.province} · {p.representative}</option>)}</select></label>
        {(['school', 'representative', 'phone', 'email', 'province', 'ward', 'level'] as const).map((field, index) => <label key={field} className="text-sm font-bold">{['Tên trường *', 'Người liên lạc', 'Số điện thoại', 'Email liên lạc', 'Tỉnh / Thành phố', 'Xã / Phường', 'Cấp học'][index]}<input type={field === 'email' ? 'email' : 'text'} readOnly={!!partnerId} className={fieldClass} value={displayedPartner[field] || ''} onChange={event => updatePartner(field, event.target.value)} /></label>)}
      </fieldset>
      <p className="mt-3 text-xs text-slate-500">Thông tin trường ở đầu {source.kind === 'sheet' ? 'tab' : 'file'} được đọc tự động. Mọi thay đổi bên dưới được kiểm tra lại ngay, không cần bấm lại. Ngày sinh, lớp, liên lạc còn thiếu được để trống để bổ sung sau.</p>
      {preview && <div className={`mt-5 space-y-4 ${checking ? 'opacity-70' : ''}`}>
        {source.kind === 'file' && preview.sheets.length > 1 && <label className="block text-sm font-bold">Tab danh sách<select disabled={busy} className={fieldClass} value={preview.sheet} onChange={event => { setSheet(event.target.value); invalidate(); }}>{preview.sheets.map(name => <option key={name}>{name}</option>)}</select></label>}
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{[
          ['Hồ sơ mới', `${preview.summary.newCandidates}`, `${preview.summary.candidates} học sinh trong ${source.kind === 'sheet' ? 'tab' : 'file'} · ${preview.summary.existingCandidates} đã có hồ sơ${changedRows.length ? ` · ${changedRows.length} hồ sơ cập nhật thông tin` : ''}`],
          ['Lượt đăng ký mới', `${preview.summary.newRegistrations}`, `${preview.summary.registrations} lượt trong ${source.kind === 'sheet' ? 'tab' : 'file'} · ${preview.summary.existingRegistrations} đã có${batchNumber ? ` · ${batchAdditions} lượt sẽ thêm Đợt ${batchNumber}` : ''}`],
          ['Kỳ tổ chức', `${preview.summary.sessions}`, `${preview.summary.rows} dòng trong ${source.kind === 'sheet' ? 'tab' : 'file'}`],
          [undecided.length ? 'Cần chọn hồ sơ' : 'Dòng sẽ bỏ qua', `${undecided.length || skippedCount - undecided.length}`, undecided.length ? 'Chọn ở bảng đối chiếu bên dưới rồi mới nhập được' : skippedCount ? 'Dòng lỗi dữ liệu, xem chi tiết bên dưới' : 'Không có'],
        ].map(([label, value, note]) => <div key={label} className={`rounded-xl p-3 ${(label === 'Cần chọn hồ sơ' || (label === 'Dòng sẽ bỏ qua' && skippedCount)) ? 'bg-amber-50' : 'bg-slate-50'}`}><p className="text-xs font-bold text-slate-600">{label}</p><b className="mt-1 block text-2xl text-[#001e40]">{value}</b><p className="text-xs text-slate-500">{note}</p></div>)}</div>
        {preview.routes.some(route => !route.sessionId || route.options.length > 1) && <div className="grid gap-3 sm:grid-cols-2">{preview.routes.map(route => <label key={route.contest} className="text-sm font-bold">{route.contest || 'Chưa có mã cuộc thi'}<select disabled={busy} value={sessionMapping[route.contest] || route.sessionId} className={fieldClass} onChange={event => { setSessionMapping({ ...sessionMapping, [route.contest]: event.target.value }); invalidate(); }}><option value="">Chọn kỳ tổ chức</option>{route.options.map(option => <option key={option.id} value={option.id}>{option.label}</option>)}</select></label>)}</div>}
        {!!batchOptions?.length && <label className="block text-sm font-bold">Đợt vòng loại<select disabled={busy} className={fieldClass} value={batch} onChange={event => { setBatch(Number(event.target.value)); invalidate(); }}><option value={0}>Chưa xếp đợt — Khảo thí xếp sau</option>{batchOptions.map(option => <option key={option.number} value={option.number}>{option.label}</option>)}</select><span className="mt-1 block text-xs font-normal text-slate-500">Áp dụng cho mọi học sinh trong danh sách, kể cả em đã thi đợt trước (giữ nguyên đợt cũ). Chỉ ghi đợt và ngày thi; phòng, ca, link vẫn do Khảo thí xếp.</span></label>}
        <div className="overflow-x-auto"><table className="ft-table"><thead><tr><th>Kỳ tổ chức</th><th>Lượt đăng ký</th><th>Lệ phí trong file</th><th>Đợt thi</th><th>Phân phòng</th></tr></thead><tbody>{preview.groups.map(group => <tr key={group.sessionId}><td>{group.label}</td><td>{group.registrations}</td><td>{group.amount === null ? 'Chưa đủ lệ phí' : `${group.amount.toLocaleString('vi-VN')}đ`}</td><td>{group.batch ? <>{batchText(group.batch)}<span className="block text-xs text-slate-500">{group.batch.adding ?? 0} sẽ thêm · {group.batch.existing ?? 0} đã có đợt này</span></> : (batchOptions?.length ? 'Chưa xếp' : '—')}</td><td>{group.assigned} sẽ phân · {group.waiting} chờ</td></tr>)}</tbody></table></div>
        {errorGroups.length > 0 && <div className="rounded-xl border border-rose-200 bg-rose-50 p-3" aria-live="polite"><p className="flex items-center gap-2 text-sm font-extrabold text-rose-800"><AlertTriangle className="h-4 w-4" />Lỗi chung của {source.kind === 'sheet' ? 'tab' : 'file'} — cần sửa trước khi nhập</p><ul className="mt-2 space-y-1 text-sm text-rose-800">{errorGroups.map(group => <li key={group.message}><b>{group.message}</b>{group.rows.length ? <span className="text-rose-700"> — {rowList(group.rows)}</span> : null}</li>)}</ul></div>}
        {skippedGroups.length > 0 && <div className="rounded-xl border border-amber-300 bg-amber-50 p-3"><p className="flex items-center gap-2 text-sm font-extrabold text-amber-900"><AlertTriangle className="h-4 w-4" />{skippedCount - undecided.length} dòng lỗi dữ liệu sẽ không được nhập; các học sinh khác vẫn nhập bình thường</p><ul className="mt-2 space-y-1 text-sm text-amber-900">{skippedGroups.map(group => <li key={group.message}><b>{group.message}</b> — {rowList(group.rows)}</li>)}</ul><p className="mt-2 text-xs text-amber-800">Sửa {source.kind === 'sheet' ? 'trên Sheet' : 'file'} rồi nhập lại, hoặc chọn hồ sơ ở bảng bên dưới với dòng nghi trùng.</p></div>}
        {warningGroups.length > 0 && <details className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"><summary className="cursor-pointer font-bold">{warningGroups.length} loại lưu ý (không chặn việc nhập)</summary><ul className="mt-2 space-y-1">{warningGroups.map(group => <li key={group.message}>{group.message}{group.rows.length ? <span className="text-amber-700"> — {group.rows.length} dòng ({rowList(group.rows)})</span> : null}</li>)}</ul></details>}
        <div className="rounded-xl border border-slate-200">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-3 py-2"><b className="text-sm text-[#001e40]">Đối chiếu hồ sơ học sinh</b><div className="flex gap-1 text-xs font-bold">{([['review', `Cần xem (${reviewRows.length})`], ['changes', `Có thay đổi (${changedRows.length})`], ['all', `Tất cả (${pupils.length})`]] as const).map(([value, label]) => <button key={value} type="button" onClick={() => setRowFilter(value)} className={`rounded-lg px-3 py-1.5 ${rowFilter === value ? 'bg-[#001e40] text-white' : 'bg-white text-slate-700 hover:bg-slate-100'}`}>{label}</button>)}</div></div>
          {visibleRows.length === 0 ? <p className="p-4 text-sm text-slate-600">{rowFilter === 'changes' ? 'Không có hồ sơ nào thay đổi thông tin so với web.' : 'Không có học sinh nào trùng hoặc gần giống hồ sơ trên web; tất cả sẽ được tạo hồ sơ mới hoặc dùng hồ sơ trùng khớp chắc chắn.'}</p> : <div className="max-h-[26rem] overflow-auto"><table className="ft-table min-w-[820px]"><thead className="sticky top-0 z-10"><tr><th className="w-16">Dòng</th><th className="w-56">Học sinh</th><th>Hồ sơ sẽ dùng</th></tr></thead><tbody>{visibleRows.map(row => {
            const chosen = candidateMatches[String(row.row)] || '';
            const effective = chosen || row.resolvedCode || '';
            const waiting = row.needsDecision && !chosen;
            return <tr key={row.row} className={waiting ? 'bg-amber-50/70' : ''}>
              <td className="align-top font-bold">{row.row}</td>
              <td className="align-top"><b>{row.name}</b><p className="mt-1 text-xs text-slate-500">{row.contests.join(', ') || 'Chưa có cuộc thi'}</p>{!!row.changes?.length && effective !== NEW_PROFILE && <ul className="mt-1.5 space-y-0.5 rounded-md bg-sky-50 px-2 py-1 text-[11px] text-sky-900" aria-label="Thông tin sẽ cập nhật">{row.changes.map(change => <li key={change.field}><b>{change.label}:</b> {change.old ? <><span className="text-slate-500 line-through">{change.old}</span> → </> : <span className="text-slate-500">(trống) → </span>}{change.new}</li>)}</ul>}{waiting ? <span className="mt-1 inline-block rounded-full bg-amber-200 px-2 py-0.5 text-[11px] font-bold text-amber-900">Chọn hồ sơ để nhập</span> : row.skipped ? <span className="mt-1 inline-block rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-bold text-rose-800">Bỏ qua do lỗi</span> : <span className="mt-1 inline-flex items-center gap-1 text-[11px] font-bold text-emerald-700"><CheckCircle2 className="h-3 w-3" />{effective === NEW_PROFILE ? 'Tạo hồ sơ mới' : effective ? `Dùng ${effective}` : 'Tạo hồ sơ mới'}</span>}</td>
              <td className="align-top">{row.matches.length ? <div className="flex flex-col gap-1.5">{row.matches.map(match => <button key={match.code} type="button" disabled={busy} onClick={() => chooseMatch(row.row, match.code)} className={`rounded-lg border px-3 py-2 text-left text-xs ${effective === match.code ? 'border-emerald-500 bg-emerald-50 ring-1 ring-emerald-400' : 'border-slate-200 bg-white hover:border-emerald-300'}`}><b>{match.code} · {match.name}</b> · {formatBirthDate(match.birthDate) || 'chưa có ngày sinh'}{match.school ? ` · ${match.school}` : ''}<span className="block text-slate-500">{match.reason}</span></button>)}<button type="button" disabled={busy} onClick={() => chooseMatch(row.row, NEW_PROFILE)} className={`rounded-lg border px-3 py-2 text-left text-xs font-bold ${effective === NEW_PROFILE ? 'border-sky-500 bg-sky-50 ring-1 ring-sky-400' : 'border-dashed border-slate-300 bg-white text-slate-700 hover:border-sky-300'}`}>Học sinh khác — tạo hồ sơ mới</button></div> : <span className="text-xs text-slate-500">Tạo hồ sơ mới (hoặc dùng chung hồ sơ với dòng cùng học sinh trong {source.kind === 'sheet' ? 'tab' : 'file'})</span>}</td>
            </tr>;
          })}</tbody></table></div>}
        </div>
      </div>}
    </>}
  </div>;
});

export default SchoolImportPanel;

/** Run at most ``limit`` previews at once so ten schools do not hit the server together. */
export function createSchedule(limit: number): Schedule {
  let running = 0;
  const queue: (() => void)[] = [];
  const next = () => { if (running < limit && queue.length) { running += 1; queue.shift()!(); } };
  return task => new Promise((resolve, reject) => {
    queue.push(() => { task().then(resolve, reject).finally(() => { running -= 1; next(); }); });
    next();
  });
}

