import React, { useState } from 'react';
import { Download, Search } from 'lucide-react';

/* Trang công khai /khaothi/thongtinthisinh (chốt 08/12/2026).
   Hai cổng ở menu trên cùng (Học sinh/Phụ huynh mặc định, Nhà trường), mỗi cổng hai nút:
   Tra cứu thông tin dự thi và Tra cứu điểm. Giao diện theo mẫu thư kết quả Khảo thí. */

type Portal = 'student' | 'school';
type Mode = 'info' | 'score';
type LookupRound = {
  round: string; sbd?: string; date?: string; time?: string; mode?: string; room?: string; location?: string; eligibility?: string;
  link?: string; account?: string; password?: string;
  released?: boolean; releaseDate?: string; attendance?: string; score?: string; scoreRate?: string; rank?: string; result?: string;
};
type LookupParticipation = { competition: string; competitionCode: string; session: string; registrationUnit?: string; rounds: LookupRound[] };
type LookupCandidate = { code: string; name: string; birthDate: string; grade: string; className: string; school: string; phone: string; email: string; participations: LookupParticipation[] };
type SchoolStudent = LookupParticipation & { code: string; name: string; birthDate: string; grade: string; className: string };

const NAVY = '#17385e';
const BLUE = '#0863bc';
const MUTED = '#647a99';
const input = 'mt-1.5 min-h-12 w-full rounded-xl border border-slate-300 bg-white px-4 py-3 text-base text-slate-900 outline-none transition focus:border-[#0863bc] focus:ring-4 focus:ring-blue-100 sm:text-sm';
const MODE_LABEL: Record<Mode, string> = { info: 'Tra cứu thông tin dự thi', score: 'Tra cứu điểm' };

async function postLookup<T>(path: string, body: Record<string, string>): Promise<T> {
  const response = await fetch(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || 'Không tra cứu được. Vui lòng thử lại.');
  return data as T;
}

function Field({ label, required, hint, children }: { label: string; required?: boolean; hint?: string; children: React.ReactNode }) {
  return <label className="block text-sm font-bold" style={{ color: NAVY }}>
    {label}{required && <span className="text-rose-600"> *</span>}
    {children}
    {hint && <span className="mt-1 block text-xs font-normal" style={{ color: MUTED }}>{hint}</span>}
  </label>;
}

function InfoRows({ rows }: { rows: Array<[string, string | undefined]> }) {
  const shown = rows.filter(([, value]) => value);
  return <dl className="rounded-lg border border-[#e1e9f5] bg-[#f8fbff] px-4 sm:px-5">
    {shown.map(([label, value], index) => <div key={label} className={`flex flex-wrap gap-x-2 py-2.5 text-sm ${index < shown.length - 1 ? 'border-b border-[#e1e9f5]' : ''}`}>
      <dt style={{ color: MUTED }}>{label}:</dt><dd className="min-w-0 break-words font-bold" style={{ color: NAVY }}>{value}</dd>
    </div>)}
  </dl>;
}

function RoundCard({ item, mode }: { item: LookupRound; mode: Mode }) {
  const title = [item.round, item.date].filter(Boolean).join(' · ');
  if (mode === 'score') {
    return <div className="rounded-lg border border-[#cfe0f7] bg-[#edf5ff] p-4 text-center sm:p-5">
      <p className="text-xs font-semibold uppercase tracking-wide" style={{ color: MUTED }}>{title}{item.sbd ? ` · SBD ${item.sbd}` : ''}</p>
      {item.released ? <>
        <p className="mt-3 text-[11px] font-semibold uppercase tracking-wide" style={{ color: MUTED }}>Điểm bài thi</p>
        <p className="text-3xl font-bold leading-tight" style={{ color: BLUE }}>{item.scoreRate || item.score || 'Chưa có điểm'}</p>
        {item.score && item.scoreRate && <p className="mt-1 text-sm" style={{ color: MUTED }}>{item.score} điểm</p>}
        {item.result && <><p className="mt-4 text-[11px] font-semibold uppercase tracking-wide" style={{ color: MUTED }}>Kết quả</p>
          <p className="text-lg font-bold" style={{ color: BLUE }}>{item.result}</p></>}
        {item.rank && <p className="mt-2 text-sm" style={{ color: NAVY }}>Xếp hạng: <b>{item.rank}</b></p>}
      </> : <p className="mt-3 text-sm font-semibold" style={{ color: NAVY }}>Điểm sẽ được công bố từ ngày <b>{item.releaseDate || 'sau kỳ thi'}</b>.</p>}
    </div>;
  }
  return <div>
    <p className="mb-2 text-sm font-bold" style={{ color: BLUE }}>{title || 'Vòng thi'}</p>
    <InfoRows rows={[
      ['Số báo danh', item.sbd], ['Ngày thi', item.date], ['Giờ/Ca thi', item.time], ['Hình thức', item.mode],
      ['Phòng thi', item.room || item.location], ['Tài khoản', item.account], ['Mật khẩu', item.password], ['Điều kiện tham gia', item.eligibility],
    ]} />
    {item.link && <a href={item.link} target="_blank" rel="noreferrer" className="mt-2 inline-flex min-h-11 items-center rounded-lg bg-[#0863bc] px-4 text-sm font-bold text-white hover:bg-[#0755a3]">Mở link làm bài</a>}
  </div>;
}

function CandidateResult({ person, mode }: { person: LookupCandidate; mode: Mode }) {
  return <article className="overflow-hidden rounded-xl border border-[#d7e3f5] bg-white">
    <header className="border-b-2 border-[#2875bf] bg-[#edf5ff] px-5 py-5 sm:px-7">
      <p className="text-[11px] tracking-wide" style={{ color: '#2875bf' }}>FERMATTECH · KHẢO THÍ</p>
      <h2 className="mt-1 text-xl font-bold sm:text-2xl" style={{ color: BLUE }}>{mode === 'score' ? 'Kết quả thi' : 'Thông tin dự thi'} · {person.name}</h2>
    </header>
    <div className="space-y-6 px-5 py-6 sm:px-7">
      <InfoRows rows={[['Họ và tên thí sinh', person.name], ['Mã hồ sơ', person.code], ['Ngày sinh', person.birthDate],
        ['Khối lớp', person.grade], ['Lớp', person.className], ['Trường', person.school], ['Số điện thoại', person.phone]]} />
      {person.participations.length === 0 && <p className="text-sm" style={{ color: MUTED }}>Thí sinh chưa có lịch thi nào.</p>}
      {person.participations.map(item => <section key={`${item.competitionCode}-${item.session}`}>
        <h3 className="text-lg font-bold" style={{ color: BLUE }}>{item.competition} <span className="text-sm font-semibold" style={{ color: MUTED }}>· {item.session}</span></h3>
        <div className="mt-3 grid gap-4">
          {item.rounds.length ? item.rounds.map((round, index) => <RoundCard key={index} item={round} mode={mode} />)
            : <p className="text-sm" style={{ color: MUTED }}>{mode === 'score' ? 'Chưa có vòng thi nào đã diễn ra.' : 'Ban Tổ chức chưa xếp lịch thi.'}</p>}
        </div>
      </section>)}
    </div>
  </article>;
}

function schoolColumns(mode: Mode): Array<[string, (student: SchoolStudent, round: LookupRound) => string]> {
  const base: Array<[string, (student: SchoolStudent, round: LookupRound) => string]> = [
    ['Mã hồ sơ', s => s.code], ['Họ và tên', s => s.name], ['Ngày sinh', s => s.birthDate], ['Khối', s => s.grade], ['Lớp', s => s.className],
    ['Cuộc thi', s => s.competitionCode], ['Vòng', (_, r) => r.round], ['SBD', (_, r) => r.sbd || ''], ['Ngày thi', (_, r) => r.date || ''],
  ];
  if (mode === 'info') return [...base, ['Giờ/Ca', (_, r) => r.time || ''], ['Phòng thi', (_, r) => r.room || r.location || ''], ['Link làm bài', (_, r) => r.link || '']];
  const released = (r: LookupRound, value?: string) => r.released ? value || '' : `Công bố từ ${r.releaseDate || ''}`;
  return [...base, ['Điểm', (_, r) => released(r, r.score)], ['Tỷ lệ điểm', (_, r) => r.released ? r.scoreRate || '' : ''],
    ['Kết quả/Giải', (_, r) => r.released ? r.result || '' : '']];
}

function schoolRows(students: SchoolStudent[]) {
  return students.flatMap(student => (student.rounds.length ? student.rounds : [{ round: '' } as LookupRound]).map(round => ({ student, round })));
}

async function exportSchool(school: string, mode: Mode, students: SchoolStudent[]) {
  const XLSX = await import('xlsx');
  const columns = schoolColumns(mode);
  const sheet = XLSX.utils.aoa_to_sheet([columns.map(([label]) => label), ...schoolRows(students).map(({ student, round }) => columns.map(([, value]) => value(student, round)))]);
  const book = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(book, sheet, mode === 'score' ? 'Điểm' : 'Thông tin dự thi');
  XLSX.writeFile(book, `${school} - ${MODE_LABEL[mode]}.xlsx`.replace(/[\\/:*?"<>|]/g, ' '));
}

export default function CandidateLookupPublic() {
  const [portal, setPortal] = useState<Portal>('student');
  const [mode, setMode] = useState<Mode>('info');
  const [fields, setFields] = useState({ name: '', email: '', phone: '', birthDate: '', sbd: '', key: '' });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [people, setPeople] = useState<LookupCandidate[] | null>(null);
  const [school, setSchool] = useState<{ school: string; students: SchoolStudent[] } | null>(null);
  const [shownMode, setShownMode] = useState<Mode>('info');

  const set = (key: keyof typeof fields) => (event: React.ChangeEvent<HTMLInputElement>) => setFields(current => ({ ...current, [key]: event.target.value }));
  const reset = () => { setPeople(null); setSchool(null); setError(''); };

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true); setError('');
    try {
      if (portal === 'student') {
        const data = await postLookup<{ candidates: LookupCandidate[] }>('/api/public/examination/lookup/candidate', { mode, name: fields.name, email: fields.email, phone: fields.phone, birthDate: fields.birthDate, sbd: fields.sbd });
        setPeople(data.candidates); setSchool(null);
      } else {
        const data = await postLookup<{ school: string; students: SchoolStudent[] }>('/api/public/examination/lookup/school', { mode, key: fields.key });
        setSchool(data); setPeople(null);
      }
      setShownMode(mode);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Không tra cứu được.');
      setPeople(null); setSchool(null);
    } finally { setBusy(false); }
  };

  const columns = schoolColumns(shownMode);
  return <div className="min-h-dvh bg-[#f4f7fd]" style={{ color: NAVY }}>
    <header className="border-b border-[#d7e3f5] bg-white">
      <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
        <a href="/cuoc-thi" className="flex items-center gap-3"><img src="/logo.png" alt="FermatTech" width={110} height={42} className="h-9 w-auto" /></a>
        <nav aria-label="Đối tượng tra cứu" className="flex rounded-xl bg-[#edf5ff] p-1">
          {([['student', 'Học sinh / Phụ huynh'], ['school', 'Nhà trường']] as const).map(([value, label]) =>
            <button key={value} type="button" aria-pressed={portal === value} onClick={() => { setPortal(value); reset(); }}
              className={`min-h-11 rounded-lg px-4 text-sm font-bold transition ${portal === value ? 'bg-white shadow-sm' : 'hover:bg-white/60'}`}
              style={{ color: portal === value ? BLUE : MUTED }}>{label}</button>)}
        </nav>
      </div>
    </header>

    <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6 sm:py-10">
      <section className="overflow-hidden rounded-xl border border-[#d7e3f5] bg-white">
        <div className="border-b-2 border-[#2875bf] bg-[#edf5ff] px-5 py-6 sm:px-8">
          <p className="text-[11px] tracking-wide" style={{ color: '#2875bf' }}>FERMATTECH · KHẢO THÍ · {portal === 'school' ? 'NHÀ TRƯỜNG' : 'HỌC SINH / PHỤ HUYNH'}</p>
          <h1 className="mt-2 text-2xl font-bold sm:text-3xl" style={{ color: BLUE }}>Tra cứu thông tin thí sinh</h1>
          <p className="mt-2 text-sm" style={{ color: BLUE }}>Thông tin dự thi và điểm thi các cuộc thi do FermatTech tổ chức. Điểm được công bố sau ngày thi ít nhất 03 ngày.</p>
        </div>
        <form onSubmit={submit} className="space-y-5 px-5 py-6 sm:px-8">
          <div className="grid grid-cols-2 gap-2 sm:max-w-md">
            {(['info', 'score'] as Mode[]).map(value => <button key={value} type="button" aria-pressed={mode === value} onClick={() => { setMode(value); reset(); }}
              className={`min-h-12 rounded-xl border px-3 text-sm font-bold transition ${mode === value ? 'border-[#0863bc] bg-[#0863bc] text-white' : 'border-[#cfe0f7] bg-white hover:border-[#0863bc]'}`}
              style={mode === value ? undefined : { color: BLUE }}>{MODE_LABEL[value]}</button>)}
          </div>
          {portal === 'student' ? <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Họ và tên thí sinh" required><input required autoComplete="name" value={fields.name} onChange={set('name')} className={input} /></Field>
            <Field label="Email đã đăng ký" required><input required type="email" autoComplete="email" value={fields.email} onChange={set('email')} className={input} /></Field>
            <Field label="Số điện thoại" hint="Không bắt buộc. Nếu nhập, phải trùng số đã đăng ký."><input type="tel" inputMode="tel" autoComplete="tel" value={fields.phone} onChange={set('phone')} className={input} /></Field>
            <Field label="Ngày sinh" hint="Không bắt buộc. Ví dụ: 02/05/2014."><input inputMode="numeric" placeholder="dd/mm/yyyy" value={fields.birthDate} onChange={set('birthDate')} className={input} /></Field>
            {mode === 'score' && <Field label="Số báo danh" required hint="Số báo danh trong thư hướng dẫn dự thi."><input required value={fields.sbd} onChange={set('sbd')} className={input} /></Field>}
          </div> : <div className="sm:max-w-md">
            <Field label="Mã khóa của trường" required hint="Mã do Ban Tổ chức cấp cho nhà trường, dạng XXXX-XXXX-XXXX."><input required autoComplete="off" spellCheck={false} value={fields.key} onChange={set('key')} className={`${input} uppercase tracking-widest`} /></Field>
          </div>}
          {error && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-700">{error}</p>}
          <button disabled={busy} className="inline-flex min-h-12 items-center gap-2 rounded-xl bg-[#0863bc] px-6 text-sm font-bold text-white hover:bg-[#0755a3] disabled:opacity-60">
            <Search className="h-4 w-4" aria-hidden="true" />{busy ? 'Đang tra cứu...' : MODE_LABEL[mode]}
          </button>
        </form>
      </section>

      <div aria-live="polite" className="mt-6 space-y-6">
        {people?.map(person => <CandidateResult key={person.code} person={person} mode={shownMode} />)}
        {school && <section className="overflow-hidden rounded-xl border border-[#d7e3f5] bg-white">
          <header className="flex flex-wrap items-end justify-between gap-3 border-b-2 border-[#2875bf] bg-[#edf5ff] px-5 py-5 sm:px-7">
            <div><p className="text-[11px] tracking-wide" style={{ color: '#2875bf' }}>{MODE_LABEL[shownMode].toUpperCase()}</p>
              <h2 className="mt-1 text-xl font-bold" style={{ color: BLUE }}>{school.school}</h2>
              <p className="text-sm" style={{ color: MUTED }}>{school.students.length} lượt đăng ký thi</p></div>
            {school.students.length > 0 && <button type="button" onClick={() => void exportSchool(school.school, shownMode, school.students)}
              className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-[#0863bc] bg-white px-4 text-sm font-bold" style={{ color: BLUE }}>
              <Download className="h-4 w-4" aria-hidden="true" />Xuất Excel</button>}
          </header>
          {school.students.length === 0 ? <p className="px-5 py-6 text-sm sm:px-7" style={{ color: MUTED }}>Chưa có học sinh nào trong nhóm trường đã đăng ký.</p>
            : <div className="overflow-x-auto"><table className="min-w-full text-left text-sm">
              <thead className="bg-[#f8fbff] text-xs uppercase tracking-wide" style={{ color: MUTED }}><tr>{columns.map(([label]) => <th key={label} scope="col" className="whitespace-nowrap px-3 py-3 font-semibold">{label}</th>)}</tr></thead>
              <tbody>{schoolRows(school.students).map(({ student, round }, index) => <tr key={index} className="border-t border-[#e1e9f5]">
                {columns.map(([label, value]) => <td key={label} className="whitespace-nowrap px-3 py-2.5">{label === 'Link làm bài' && value(student, round)
                  ? <a href={value(student, round)} target="_blank" rel="noreferrer" className="font-semibold underline" style={{ color: BLUE }}>Mở link</a> : value(student, round)}</td>)}
              </tr>)}</tbody>
            </table></div>}
        </section>}
      </div>

      <footer className="mt-10 text-center text-xs leading-6" style={{ color: MUTED }}>
        <b style={{ color: NAVY }}>CÔNG TY CỔ PHẦN CÔNG NGHỆ FERMAT</b><br />
        Hotline: 0969 627 162 · Email: <a href="mailto:khaothi@fermat.vn" style={{ color: BLUE }}>khaothi@fermat.vn</a> · Zalo OA: <a href="https://zalo.me/fermattech" style={{ color: BLUE }}>zalo.me/fermattech</a>
      </footer>
    </main>
  </div>;
}
