import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { ArrowLeft, Award, Banknote, CalendarCheck, KeyRound, Link2, RefreshCw, UserCheck, Users } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { bearerHeaders, formatDateVN, formatVND } from '../../lib/format';
import { normalizeSearchText } from '../../lib/searchText';
import { shiftDateKey } from '../../lib/vnDate';
import ConfirmModal from '../ConfirmModal';
import FormField from '../ui/FormField';
import ModalDialog from '../ui/ModalDialog';
import StatCard from '../ui/StatCard';

/** Khảo thí → Báo cáo số liệu: số liệu lấy từ khaothi.fermat.vn, chỉ để xem (backend/khaothi_report). */

const API = '/api/examination/khaothi-report';
const SHOWN_ROWS = 15;
const STALE_MS = 60 * 60 * 1000;

type Measure = { entries: number; present: number; absent: number; published: number; awards: number; average: number | null };
type SeasonFees = { expected: number; paid: number; refunded: number; outstanding: number };
type SeasonRow = Measure & {
  id: number; code: string; name: string; competition: string; competitionName: string; year: string; status: string;
  registrations: number; fees?: SeasonFees;
};
type Connection = {
  connected: boolean; keyHint: string; updatedAt: string | null; error: string;
  canConnect: boolean; canRefresh: boolean; canViewFees: boolean;
};
type Overview = Connection & { seasons: SeasonRow[] };
type Choice = { key: string; label: string; count: number };
type Group = Measure & { key: string | number | null; label: string; registrations: number; province?: string | null };
type Report = {
  season: { code: string; name: string; academic_year: string; status_label: string };
  filters: { sittings: { id: number; label: string }[]; grades: number[]; provinces: string[] };
  totals: Measure & { registrations: number; confirmed: number; unpaid: number };
  byDay: { day: string; count: number }[];
  byStatus: Choice[]; byFee: Choice[]; byChannel: Choice[]; awards: Choice[];
  byGrade: Group[]; byProvince: Group[]; bySchool: Group[];
  sittings: (Measure & { id: number; name: string; round: string; isMock: boolean; examDate: string; status: string })[];
  fees: (SeasonFees & { pending: number; kept: number; byMonth: { month: string; paid: number; refunded: number }[] }) | null;
};
type Filters = { sitting: string; grade: string; province: string };
const NO_FILTERS: Filters = { sitting: '', grade: '', province: '' };

const number = (value: number) => value.toLocaleString('vi-VN');
const percent = (value: number | null) => (value == null ? '—' : `${value.toLocaleString('vi-VN')}%`);
const shortDay = (day: string) => `${day.slice(8, 10)}/${day.slice(5, 7)}`;
const monthLabel = (month: string) => `${month.slice(5, 7)}/${month.slice(0, 4)}`;

async function call<T>(token: string, path = '', init: RequestInit = {}): Promise<T> {
  const response = await fetch(`${API}${path}`, { cache: 'no-store', ...init, headers: bearerHeaders(token, Boolean(init.body)) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.error || body.detail || 'Không tải được báo cáo. Thử lại sau ít phút.');
  return body as T;
}
const messageOf = (problem: unknown) => (problem instanceof Error ? problem.message : 'Không tải được báo cáo.');

/** Thêm những ngày không có đăng ký để biểu đồ không dồn hai ngày cách xa nhau lại cạnh nhau. */
export function fillDays(rows: { day: string; count: number }[]) {
  if (!rows.length) return [];
  const counts = new Map(rows.map((row) => [row.day, row.count]));
  const filled: { day: string; count: number }[] = [];
  for (let day = rows[0].day; day <= rows[rows.length - 1].day; day = shiftDateKey(day, 1)) filled.push({ day, count: counts.get(day) || 0 });
  return filled;
}

function Freshness({ data }: { data: Connection }) {
  if (!data.updatedAt) return null;
  const at = new Date(data.updatedAt);
  const text = at.toLocaleString('vi-VN', { hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit', year: 'numeric', timeZone: 'Asia/Ho_Chi_Minh' });
  return <span className={Date.now() - at.getTime() > STALE_MS ? 'font-semibold text-amber-700' : ''}>Cập nhật lúc {text}.</span>;
}

function Section({ title, note, children }: { title: string; note?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="ft-surface min-w-0 p-5">
      <h2 className="text-lg font-bold text-[#001e40]">{title}</h2>
      {note && <p className="mt-1 text-sm text-slate-500">{note}</p>}
      <div className="mt-4">{children}</div>
    </section>
  );
}

function Columns({ data, x, label, format, bars }: {
  data: object[]; x: string; label: (value: string) => string; format: (value: number) => string;
  bars: { key: string; name: string; color: string }[];
}) {
  return (
    <div className="h-64 text-slate-500">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ left: 0, right: 8, top: 8 }}>
          <CartesianGrid vertical={false} stroke="#94a3b8" strokeOpacity={0.3} />
          <XAxis dataKey={x} tickFormatter={label} tickLine={false} axisLine={false} minTickGap={16} fontSize={12} tick={{ fill: 'currentColor' }} />
          <YAxis tickFormatter={(value) => Number(value).toLocaleString('vi-VN', { notation: 'compact' })} tickLine={false} axisLine={false} allowDecimals={false} width={48} fontSize={12} tick={{ fill: 'currentColor' }} />
          <Tooltip formatter={(value, name) => [format(Number(value || 0)), name]} labelFormatter={(value) => label(String(value))} />
          {bars.map((bar) => <Bar key={bar.key} dataKey={bar.key} name={bar.name} fill={bar.color} radius={[4, 4, 0, 0]} maxBarSize={48} />)}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

const MEASURES: { label: string; value: (row: Measure) => string }[] = [
  { label: 'Lượt dự thi', value: (row) => number(row.entries) },
  { label: 'Có mặt', value: (row) => number(row.present) },
  { label: 'Vắng', value: (row) => number(row.absent) },
  { label: 'Đã công bố', value: (row) => number(row.published) },
  { label: 'Đạt giải', value: (row) => number(row.awards) },
  { label: 'Điểm TB', value: (row) => percent(row.average) },
];

/** Cột tên của bảng: rộng cố định để chữ không bị ép dọc, và ở điện thoại vẫn thấy cột số bên cạnh. */
function NameCell({ children }: { children: React.ReactNode }) {
  return <td><div className="w-36 whitespace-normal sm:w-56">{children}</div></td>;
}
function MeasureHeads() {
  return <>{MEASURES.map((item) => <th key={item.label} className="!text-right">{item.label}</th>)}</>;
}
function MeasureCells({ row }: { row: Measure }) {
  return <>{MEASURES.map((item) => <td key={item.label} className="text-right tabular-nums">{item.value(row)}</td>)}</>;
}

function GroupTable({ head, rows, withProvince = false }: { head: string; rows: Group[]; withProvince?: boolean }) {
  const [all, setAll] = useState(false);
  const [query, setQuery] = useState('');
  const searchable = rows.length > SHOWN_ROWS;
  const wanted = normalizeSearchText(query);
  const found = wanted ? rows.filter((row) => normalizeSearchText(`${row.label} ${row.province || ''}`).includes(wanted)) : rows;
  const shown = all || wanted ? found : found.slice(0, SHOWN_ROWS);
  if (!rows.length) return <p className="text-sm text-slate-500">Chưa có đăng ký.</p>;
  return (
    <>
      {searchable && <input type="search" value={query} onChange={(event) => setQuery(event.target.value)} aria-label={`Tìm ${head.toLowerCase()}`} placeholder={`Tìm ${head.toLowerCase()}`} className="ft-input mb-3 w-full max-w-xs" />}
      <div className="overflow-x-auto">
        <table className="ft-table w-full min-w-[720px]">
          <thead><tr><th>{head}</th>{withProvince && <th>Tỉnh, thành phố</th>}<th className="!text-right">Đăng ký</th><MeasureHeads /></tr></thead>
          <tbody>
            {shown.map((row) => (
              <tr key={String(row.key)}>
                <NameCell><b className="font-semibold">{row.label}</b></NameCell>
                {withProvince && <td>{row.province || '—'}</td>}
                <td className="text-right font-semibold tabular-nums">{number(row.registrations)}</td>
                <MeasureCells row={row} />
              </tr>
            ))}
            {!shown.length && <tr><td colSpan={9} className="text-sm text-slate-500">Không có {head.toLowerCase()} nào khớp “{query}”.</td></tr>}
          </tbody>
        </table>
      </div>
      {searchable && !wanted && <button onClick={() => setAll(!all)} className="ft-btn ft-btn-secondary mt-3">{all ? `Chỉ xem ${SHOWN_ROWS} dòng đầu` : `Xem cả ${number(rows.length)} dòng`}</button>}
    </>
  );
}

function ChoiceList({ title, rows }: { title: string; rows: Choice[] }) {
  const top = Math.max(1, ...rows.map((row) => row.count));
  return (
    <div className="min-w-0">
      <h3 className="text-sm font-bold text-slate-600">{title}</h3>
      {rows.length ? (
        <ul className="mt-3 space-y-3">
          {rows.map((row) => (
            <li key={row.key} className="text-sm">
              <span className="flex justify-between gap-3"><span>{row.label}</span><b className="tabular-nums">{number(row.count)}</b></span>
              <span className="mt-1 block h-2 rounded-full bg-slate-100"><span className="block h-2 rounded-full bg-[#0055DA]" style={{ width: `${(row.count / top) * 100}%` }} /></span>
            </li>
          ))}
        </ul>
      ) : <p className="mt-3 text-sm text-slate-500">Chưa có.</p>}
    </div>
  );
}

function SeasonReport({ token, id, version, onBack }: { token: string; id: string; version: string | null; onBack: () => void }) {
  const [filters, setFilters] = useState<Filters>(NO_FILTERS);
  const [report, setReport] = useState<Report | null>(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let current = true;
    setLoading(true);
    const query = new URLSearchParams(Object.entries(filters).filter(([, value]) => value)).toString();
    call<{ report: Report }>(token, `/seasons/${encodeURIComponent(id)}${query ? `?${query}` : ''}`)
      .then((body) => { if (current) { setReport(body.report); setError(''); } })
      .catch((problem) => { if (current) setError(messageOf(problem)); })
      .finally(() => { if (current) setLoading(false); });
    return () => { current = false; };
  }, [token, id, filters, version]);

  const days = useMemo(() => fillDays(report?.byDay || []), [report]);
  const back = <button onClick={onBack} className="ft-btn ft-btn-secondary"><ArrowLeft className="h-4 w-4" />Tất cả mùa thi</button>;
  if (!report) return <div className="space-y-4">{back}{error ? <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{error}</p> : <p className="text-sm text-slate-500">Đang tải báo cáo…</p>}</div>;

  const { totals, fees } = report;
  const filtered = Object.values(filters).some(Boolean);
  const pick = (name: keyof Filters) => (event: React.ChangeEvent<HTMLSelectElement>) => setFilters({ ...filters, [name]: event.target.value });
  return (
    <div className="space-y-5" aria-busy={loading}>
      {back}
      <div>
        <h2 className="text-xl font-bold text-[#001e40]">{report.season.name}</h2>
        <p className="mt-1 text-sm text-slate-500">Năm học {report.season.academic_year}. {report.season.status_label}.</p>
      </div>
      {error && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{error}</p>}
      <div className="grid gap-3 sm:grid-cols-3">
        <FormField label="Đợt thi"><select value={filters.sitting} onChange={pick('sitting')} className="ft-input w-full"><option value="">Mọi đợt, trừ thi thử</option>{report.filters.sittings.map((row) => <option key={row.id} value={row.id}>{row.label}</option>)}</select></FormField>
        <FormField label="Khối"><select value={filters.grade} onChange={pick('grade')} className="ft-input w-full"><option value="">Mọi khối</option>{report.filters.grades.map((grade) => <option key={grade} value={grade}>Khối {grade}</option>)}</select></FormField>
        <FormField label="Tỉnh, thành phố"><select value={filters.province} onChange={pick('province')} className="ft-input w-full"><option value="">Mọi tỉnh, thành phố</option>{report.filters.provinces.map((name) => <option key={name} value={name}>{name}</option>)}</select></FormField>
      </div>
      {filtered && <button onClick={() => setFilters(NO_FILTERS)} className="ft-btn ft-btn-secondary">Bỏ lọc</button>}

      <div className="bndc-stat-grid">
        <StatCard label="Đăng ký còn hiệu lực" value={totals.registrations} icon={Users} tone="text-[#0055DA]" />
        <StatCard label="Chưa nộp lệ phí" value={totals.unpaid} icon={Banknote} tone="text-amber-600" />
        <StatCard label="Lượt dự thi" value={totals.entries} icon={CalendarCheck} tone="text-[#0055DA]" />
        <StatCard label="Có mặt" value={totals.present} icon={UserCheck} tone="text-emerald-600" />
        <StatCard label="Lượt đạt giải" value={totals.awards} icon={Award} tone="text-amber-600" />
      </div>

      <Section title="Các đợt thi" note="Điểm trung bình tính theo % điểm tối đa, chỉ gồm kết quả đã công bố và nhóm có từ 5 bài.">
        {report.sittings.length ? (
          <div className="overflow-x-auto">
            <table className="ft-table w-full min-w-[820px]">
              <thead><tr><th>Đợt thi</th><th>Ngày thi</th><th>Trạng thái</th><MeasureHeads /></tr></thead>
              <tbody>{report.sittings.map((row) => (
                <tr key={row.id}><NameCell><b>{row.name}</b><span className="block text-xs text-slate-500">{row.round}{row.isMock && ' (thi thử)'}</span></NameCell><td className="whitespace-nowrap">{formatDateVN(row.examDate)}</td><td>{row.status}</td><MeasureCells row={row} /></tr>
              ))}</tbody>
            </table>
          </div>
        ) : <p className="text-sm text-slate-500">Mùa thi chưa có đợt thi.</p>}
      </Section>

      <Section title="Đăng ký theo ngày">
        {days.length ? <Columns data={days} x="day" label={shortDay} format={number} bars={[{ key: 'count', name: 'Đăng ký', color: '#0055DA' }]} /> : <p className="text-sm text-slate-500">Chưa có đăng ký.</p>}
      </Section>

      <Section title="Đăng ký và giải">
        <div className="grid gap-6 sm:grid-cols-2 xl:grid-cols-4">
          <ChoiceList title="Trạng thái đăng ký" rows={report.byStatus} />
          <ChoiceList title="Lệ phí" rows={report.byFee} />
          <ChoiceList title="Nguồn đăng ký" rows={report.byChannel} />
          <ChoiceList title="Giải đã công nhận" rows={report.awards} />
        </div>
      </Section>

      <Section title="Theo khối"><GroupTable head="Khối" rows={report.byGrade} /></Section>
      <Section title="Theo tỉnh, thành phố"><GroupTable head="Tỉnh, thành phố" rows={report.byProvince} /></Section>
      <Section title="Theo trường"><GroupTable head="Trường" rows={report.bySchool} withProvince /></Section>

      {fees && (
        <Section title="Lệ phí" note={filtered ? 'Tiền tính cho cả mùa thi, không theo bộ lọc ở trên.' : undefined}>
          <dl className="mb-5 grid gap-x-6 gap-y-3 text-sm sm:grid-cols-3">
            {([['Phải thu', fees.expected], ['Đã thu', fees.paid], ['Chờ đối soát', fees.pending], ['Đã hoàn', fees.refunded], ['Giữ lại', fees.kept], ['Còn phải thu', fees.outstanding]] as [string, number][]).map(([label, value]) => (
              <div key={label} className="flex justify-between gap-3 border-b border-slate-100 pb-2"><dt className="text-slate-500">{label}</dt><dd className="font-bold tabular-nums">{formatVND(value)}</dd></div>
            ))}
          </dl>
          {fees.byMonth.length > 0 && (
            <>
              <p className="mb-2 flex flex-wrap gap-4 text-xs font-semibold text-slate-600"><span className="inline-flex items-center gap-2"><i className="h-3 w-3 rounded-sm bg-[#0055DA]" />Đã thu</span><span className="inline-flex items-center gap-2"><i className="h-3 w-3 rounded-sm bg-[#d97706]" />Đã hoàn</span></p>
              <Columns data={fees.byMonth} x="month" label={monthLabel} format={(value) => formatVND(value)} bars={[{ key: 'paid', name: 'Đã thu', color: '#0055DA' }, { key: 'refunded', name: 'Đã hoàn', color: '#d97706' }]} />
            </>
          )}
        </Section>
      )}
    </div>
  );
}

function SeasonList({ data, onOpen }: { data: Overview; onOpen: (id: number) => void }) {
  const years = useMemo(() => [...new Set(data.seasons.map((row) => row.year))], [data.seasons]);
  const [year, setYear] = useState('');
  const rows = year ? data.seasons.filter((row) => row.year === year) : data.seasons;
  const [all, setAll] = useState(false);
  const busy = rows.filter((row) => row.registrations || row.entries);
  const quiet = rows.length - busy.length;
  const shown = all ? rows : busy;
  const total = (pick: (row: SeasonRow) => number) => rows.reduce((sum, row) => sum + pick(row), 0);
  return (
    <div className="space-y-5">
      {years.length > 1 && <div className="max-w-xs"><FormField label="Năm học"><select value={year} onChange={(event) => setYear(event.target.value)} className="ft-input w-full"><option value="">Mọi năm học</option>{years.map((item) => <option key={item}>{item}</option>)}</select></FormField></div>}
      <div className="bndc-stat-grid">
        <StatCard label="Đăng ký còn hiệu lực" value={total((row) => row.registrations)} icon={Users} tone="text-[#0055DA]" />
        <StatCard label="Lượt dự thi" value={total((row) => row.entries)} icon={CalendarCheck} tone="text-[#0055DA]" />
        <StatCard label="Có mặt" value={total((row) => row.present)} icon={UserCheck} tone="text-emerald-600" />
        <StatCard label="Lượt đạt giải" value={total((row) => row.awards)} icon={Award} tone="text-amber-600" />
        {data.canViewFees && <StatCard label="Lệ phí đã thu" value={formatVND(total((row) => row.fees?.paid || 0))} icon={Banknote} tone="text-emerald-600" />}
      </div>
      <Section title="Các mùa thi" note="Bấm vào một mùa thi để xem theo đợt, khối, tỉnh, trường.">
        {!shown.length && <p className="text-sm text-slate-500">Chưa mùa thi nào có đăng ký.</p>}
        {shown.length > 0 && <div className="overflow-x-auto">
          <table className="ft-table w-full min-w-[860px]">
            <thead><tr><th>Mùa thi</th><th>Năm học</th><th>Trạng thái</th><th className="!text-right">Đăng ký</th><MeasureHeads />{data.canViewFees && <th className="!text-right">Đã thu</th>}</tr></thead>
            <tbody>
              {shown.map((row) => (
                <tr key={row.id}>
                  <NameCell><button onClick={() => onOpen(row.id)} className="text-left font-bold text-[#0055DA] hover:underline">{row.name}</button><span className="block text-xs text-slate-500">{row.competitionName || row.competition}</span></NameCell>
                  <td className="whitespace-nowrap">{row.year}</td>
                  <td className="whitespace-nowrap">{row.status}</td>
                  <td className="text-right font-semibold tabular-nums">{number(row.registrations)}</td>
                  <MeasureCells row={row} />
                  {data.canViewFees && <td className="whitespace-nowrap text-right tabular-nums">{formatVND(row.fees?.paid)}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>}
        {quiet > 0 && <button onClick={() => setAll(!all)} className="ft-btn ft-btn-secondary mt-3">{all ? 'Ẩn mùa chưa có đăng ký' : `Hiện thêm ${number(quiet)} mùa chưa có đăng ký`}</button>}
      </Section>
    </div>
  );
}

function ConnectDialog({ data, token, onClose, onSaved }: { data: Overview; token: string; onClose: () => void; onSaved: (next: Overview) => void }) {
  const [key, setKey] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const send = async (init: RequestInit) => {
    setBusy(true); setError('');
    try { onSaved(await call<Overview>(token, '/connection', init)); onClose(); }
    catch (problem) { setError(messageOf(problem)); setBusy(false); }
  };
  return (
    <ModalDialog title="Kết nối với khaothi.fermat.vn" onClose={onClose}>
      <form onSubmit={(event) => { event.preventDefault(); void send({ method: 'PUT', body: JSON.stringify({ key }) }); }} className="space-y-4 p-6">
        <p className="text-sm text-slate-600">Đăng nhập khaothi.fermat.vn bằng tài khoản quản trị cao nhất, mở Cài đặt, mục Khóa đọc số liệu báo cáo, bấm Tạo khóa rồi dán vào đây.</p>
        {data.connected && <p className="text-sm text-slate-600">Đang dùng khóa bắt đầu bằng <b>{data.keyHint}</b>.</p>}
        <FormField label="Khóa đọc số liệu"><input type="password" autoComplete="off" required value={key} onChange={(event) => setKey(event.target.value)} className="ft-input w-full" /></FormField>
        {error && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{error}</p>}
        <div className="flex flex-wrap gap-2">
          <button disabled={busy} className="ft-btn ft-btn-primary"><KeyRound className="h-4 w-4" />{busy ? 'Đang thử khóa và tải số liệu…' : 'Thử khóa và lưu'}</button>
          {data.connected && <button type="button" disabled={busy} onClick={() => setLeaving(true)} className="ft-btn ft-btn-secondary">Ngừng kết nối</button>}
        </div>
      </form>
      <ConfirmModal isOpen={leaving} onClose={() => setLeaving(false)} onConfirm={() => { setLeaving(false); void send({ method: 'DELETE' }); }} title="Ngừng kết nối với khảo thí" message="Số liệu đã lấy về vẫn xem được nhưng không cập nhật nữa." />
    </ModalDialog>
  );
}

export default function KhaothiReport({ idToken, seasonId, onOpen, onBack }: { idToken: string; seasonId: string; onOpen: (id: string) => void; onBack: () => void }) {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [connecting, setConnecting] = useState(false);

  const load = useCallback(async () => {
    try { setData(await call<Overview>(idToken)); setError(''); } catch (problem) { setError(messageOf(problem)); }
  }, [idToken]);
  useEffect(() => { void load(); }, [load]);

  const refresh = async () => {
    setBusy(true);
    try { setData(await call<Overview>(idToken, '/refresh', { method: 'POST' })); setError(''); }
    catch (problem) { setError(messageOf(problem)); }
    finally { setBusy(false); }
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-extrabold text-[#001e40]">Báo cáo số liệu</h1>
          <p className="mt-1 text-sm text-slate-500">Số liệu từ khaothi.fermat.vn, tự cập nhật 15 phút một lần, chỉ để xem. {data && <Freshness data={data} />}</p>
        </div>
        {data && (
          <div className="flex flex-wrap gap-2">
            {data.canRefresh && <button onClick={() => void refresh()} disabled={busy} className="ft-btn ft-btn-secondary"><RefreshCw className={`h-4 w-4 ${busy ? 'animate-spin' : ''}`} />{busy ? 'Đang tải…' : 'Tải số liệu mới'}</button>}
            {data.canConnect && data.connected && <button onClick={() => setConnecting(true)} className="ft-btn ft-btn-secondary"><Link2 className="h-4 w-4" />Kết nối</button>}
          </div>
        )}
      </div>
      {error && <p role="alert" className="rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{error}</p>}
      {data?.error && data.error !== error && <p role="alert" className="rounded-lg bg-amber-50 p-3 text-sm text-amber-900">Lần cập nhật gần nhất không thành công: {data.error} Trang đang hiện số liệu cũ.</p>}
      {!data && !error && <p className="text-sm text-slate-500">Đang tải báo cáo…</p>}
      {data && !data.seasons.length && (
        <section className="ft-surface p-8 text-center">
          <p className="font-bold text-[#001e40]">{data.connected ? 'Khảo thí chưa có mùa thi nào đã lên lịch.' : 'Chưa kết nối với khaothi.fermat.vn.'}</p>
          {!data.connected && (data.canConnect
            ? <button onClick={() => setConnecting(true)} className="ft-btn ft-btn-primary mt-4"><Link2 className="h-4 w-4" />Kết nối</button>
            : <p className="mt-2 text-sm text-slate-500">Nhờ quản trị workspace kết nối.</p>)}
        </section>
      )}
      {data && data.seasons.length > 0 && (seasonId
        ? <SeasonReport key={seasonId} token={idToken} id={seasonId} version={data.updatedAt} onBack={onBack} />
        : <SeasonList data={data} onOpen={(id) => onOpen(String(id))} />)}
      {connecting && data && <ConnectDialog data={data} token={idToken} onClose={() => setConnecting(false)} onSaved={(next) => { setData(next); setError(''); }} />}
    </div>
  );
}
