import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, Download, ExternalLink, Facebook, FileText, Mail, MessageCircle, Phone, RotateCcw, Search, Video } from 'lucide-react';
import { competitionIdentity } from './competitionIdentity';
import { daysLeft, deadlineText, feeLabel, fitsGrade } from './registrationOffers';
import type { CompetitionOption } from './registrationConfig';

/* Trang công khai /khaothi/thongtinthisinh (chốt 08/12/2026).
   Hai cổng ở menu trên cùng (Học sinh/Phụ huynh mặc định, Nhà trường), mỗi cổng hai nút:
   Tra cứu thông tin dự thi và Tra cứu điểm. Giao diện theo mẫu thư kết quả Khảo thí. */

type Portal = 'student' | 'school';
type Mode = 'info' | 'score';
/** status: info → upcoming | past; score → upcoming | pending | released (theo từng đợt). */
type LookupRound = {
  round: string; batch?: string; status?: 'upcoming' | 'past' | 'pending' | 'released'; sbd?: string; date?: string; time?: string; mode?: string; room?: string; location?: string; eligibility?: string;
  link?: string; account?: string; password?: string; meet?: string; shift?: string;
  released?: boolean; releaseDate?: string; attendance?: string; score?: string; scoreRate?: string; rank?: string; result?: string;
};
type PageDocument = { title: string; url: string };
/** Nội dung chung của kỳ trên trang tra cứu thông tin, theo mẫu mail xác nhận (Khảo thí cài ở Tra cứu thí sinh). */
type LookupPage = { duration?: string; deviceNotes?: string[]; reportLink?: string; examNote?: string; practiceNote?: string; supportTitle?: string; supportTime?: string; supportNote?: string; supportLink?: string; zaloLink?: string; facebookLink?: string; documents?: PageDocument[] };
type PracticeLink = { title: string; url: string; until?: string };
type LookupParticipation = { competition: string; competitionCode: string; session: string; registrationUnit?: string; rounds: LookupRound[]; page?: LookupPage; practice?: PracticeLink[] };
type LookupCandidate = { code: string; name: string; birthDate: string; grade: string; className: string; school: string; phone: string; email: string; participations: LookupParticipation[] };
type SchoolStudent = LookupParticipation & { code: string; name: string; birthDate: string; grade: string; className: string };
type LookupCompetition = { sessionId: string; code: string; name: string; session: string; modes: Mode[]; note?: string };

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
  // Hai cột trên màn rộng; dòng cuối mỗi cột không kẻ viền dưới.
  const lastRowStart = shown.length - (shown.length % 2 || 2);
  return <dl className="grid rounded-lg border border-[#e1e9f5] bg-[#f8fbff] px-4 sm:px-5 md:grid-cols-2 md:gap-x-8">
    {shown.map(([label, value], index) => <div key={label} className={`flex flex-wrap gap-x-2 py-2.5 text-sm ${index < shown.length - 1 ? 'border-b border-[#e1e9f5]' : ''} ${index >= lastRowStart ? 'md:border-b-0' : ''} ${shown.length % 2 && index === shown.length - 1 ? 'md:col-span-2' : ''}`}>
      <dt style={{ color: MUTED }}>{label}:</dt><dd className="min-w-0 break-words font-bold" style={{ color: NAVY }}>{value}</dd>
    </div>)}
  </dl>;
}

const roundTitle = (item: LookupRound) => [item.round || 'Vòng thi', item.batch].filter(Boolean).join(' · ');
/** "06/12/2026" -> 20261206 để xếp đợt mới nhất lên đầu; ngày trống xếp cuối. */
const dayKey = (date?: string) => {
  const match = String(date || '').match(/(\d{1,2})\/(\d{1,2})\/(\d{4})/);
  return match ? Number(match[3]) * 10000 + Number(match[2]) * 100 + Number(match[1]) : 0;
};
const newestFirst = (rounds: LookupRound[]) => [...rounds].sort((a, b) => dayKey(b.date) - dayKey(a.date));
const PASSED = /^đã vượt qua/i;

function StatusBadge({ item }: { item: LookupRound }) {
  const label = item.status === 'upcoming' ? 'Sắp thi' : item.status === 'pending' ? 'Đang cập nhật' : item.status === 'past' ? 'Đã thi' : '';
  if (!label) return null;
  const tone = item.status === 'upcoming' ? 'bg-emerald-50 text-emerald-700 ring-emerald-200' : item.status === 'pending' ? 'bg-amber-50 text-amber-800 ring-amber-200' : 'bg-slate-100 text-slate-600 ring-slate-200';
  return <span className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-bold ring-1 ${tone}`}>{label}</span>;
}

function RoundCard({ item, mode, duration, latest }: { item: LookupRound; mode: Mode; duration?: string; latest?: boolean }) {
  if (mode === 'score') {
    if (!item.released) {
      // Đợt chưa thi hoặc chưa đến ngày công bố: một dòng gọn, không chiếm chỗ của đợt đã có điểm.
      return <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#e1e9f5] bg-white px-4 py-3 text-sm">
        <span><b style={{ color: NAVY }}>{roundTitle(item)}</b><span style={{ color: MUTED }}>{item.date ? ` · ${item.date}` : ''}</span></span>
        <span className="flex items-center gap-2"><StatusBadge item={item} />
          <span style={{ color: MUTED }}>Thông tin đang cập nhật</span></span>
      </div>;
    }
    // Mỗi đợt một thẻ, đợt mới nhất lên đầu và ghi rõ "Đợt n · Ngày thi" (10/12/2026).
    return <div className={`rounded-lg border p-4 text-center sm:p-5 ${latest ? 'border-[#0863bc] bg-[#edf5ff] ring-1 ring-[#0863bc]/30' : 'border-[#cfe0f7] bg-[#f6f9fe]'}`}>
      <div className="flex flex-wrap items-center justify-center gap-2">
        {item.batch && <span className="rounded-full bg-[#0863bc] px-3 py-1 text-sm font-bold text-white">{item.batch}</span>}
        {item.date && <span className="text-sm font-bold" style={{ color: NAVY }}>Ngày thi {item.date}</span>}
        {latest && <span className="rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-bold text-emerald-700 ring-1 ring-emerald-200">Mới nhất</span>}
      </div>
      <p className="mt-1 text-xs font-semibold uppercase tracking-wide" style={{ color: MUTED }}>{item.round || 'Vòng thi'}{item.sbd ? ` · SBD ${item.sbd}` : ''}</p>
      {('scoreRate' in item || 'score' in item) && <><p className="mt-3 text-[11px] font-semibold uppercase tracking-wide" style={{ color: MUTED }}>Điểm bài thi</p>
      <p className="text-3xl font-bold leading-tight" style={{ color: BLUE }}>{item.scoreRate || item.score || 'Thông tin đang cập nhật'}</p></>}
      {item.attendance && <p className="mt-1 text-sm" style={{ color: MUTED }}>Trạng thái dự thi: <b style={{ color: NAVY }}>{item.attendance}</b></p>}
      {item.score && item.scoreRate && <p className="mt-1 text-sm" style={{ color: MUTED }}>{item.score} điểm</p>}
      {item.result && <><p className="mt-4 text-[11px] font-semibold uppercase tracking-wide" style={{ color: MUTED }}>Kết quả</p>
        <p className="text-lg font-bold" style={{ color: BLUE }}>{item.result}</p></>}
      {item.rank && <p className="mt-2 text-sm" style={{ color: NAVY }}>Xếp hạng: <b>{item.rank}</b></p>}
    </div>;
  }
  // Tra cứu thông tin theo mẫu mail hướng dẫn dự thi: ca thi, phòng, rồi hai nút Meet giám sát / bài thi.
  const room = (item.room || item.location || '').split(/:\s*https?:\/\//)[0];
  return <div>
    <p className="mb-2 flex flex-wrap items-center gap-2 text-sm font-bold" style={{ color: BLUE }}>{roundTitle(item)}<StatusBadge item={item} /></p>
    <InfoRows rows={[
      ['Số báo danh', item.sbd], ['Ngày thi', item.date], [item.shift ? 'Ca thi' : 'Giờ thi', [item.shift, item.time].filter(Boolean).join(' · ')], ['Thời lượng', duration],
      ['Hình thức', item.mode], ['Phòng thi', room], ['Tài khoản', item.account], ['Mật khẩu', item.password], ['Điều kiện tham gia', item.eligibility],
    ]} />
    {item.status === 'upcoming' && (item.link || item.meet || room) && <div className="mt-3 grid gap-3 sm:grid-cols-2">
      <div className="flex flex-col rounded-lg border border-[#d7e3f5] bg-white p-3">
        {item.meet
          ? <a href={item.meet} target="_blank" rel="noreferrer" className="inline-flex min-h-11 items-center justify-center rounded-lg bg-[#1f8a4c] px-4 text-center text-sm font-bold text-white hover:bg-[#19713e]">Vào phòng Google Meet giám sát</a>
          : <span className="inline-flex min-h-11 items-center justify-center rounded-lg border border-dashed border-[#cfe0f7] px-4 text-center text-sm font-semibold" style={{ color: MUTED }}>Link phòng Google Meet sẽ cập nhật trước ngày thi</span>}
        <p className="mt-2 text-xs leading-5" style={{ color: MUTED }}><b style={{ color: NAVY }}>Thiết bị 2 (điện thoại/iPad):</b> vào phòng trước giờ thi 15 phút và giữ kết nối suốt ca thi.</p>
      </div>
      <div className="flex flex-col rounded-lg border border-[#d7e3f5] bg-white p-3">
        {item.link
          ? <a href={item.link} target="_blank" rel="noreferrer" className="inline-flex min-h-11 items-center justify-center rounded-lg bg-[#0863bc] px-4 text-center text-sm font-bold text-white hover:bg-[#0755a3]">Mở bài kiểm tra</a>
          : <span className="inline-flex min-h-11 items-center justify-center rounded-lg border border-dashed border-[#cfe0f7] px-4 text-center text-sm font-semibold" style={{ color: MUTED }}>Link bài thi sẽ cập nhật trước ngày thi</span>}
        <p className="mt-2 text-xs leading-5" style={{ color: MUTED }}><b style={{ color: NAVY }}>Thiết bị 1 (máy tính):</b> mở bài trong đúng ca thi, nhập đúng email đã đăng ký; không dùng điện thoại hoặc iPad để làm bài.</p>
      </div>
    </div>}
  </div>;
}

function SectionTitle({ children }: { children: React.ReactNode }) {
  return <h4 className="mb-3 text-base font-bold" style={{ color: BLUE }}>{children}</h4>;
}

const shortLink = (url: string) => url.replace(/^https?:\/\/(www\.)?/, '').replace(/\/$/, '');

/** Hai nút làm bài thi thử riêng của thí sinh, đặt cạnh nhau như trong mail. */
function PracticeBlock({ links, note }: { links: PracticeLink[]; note?: string }) {
  const until = links.find(link => link.until)?.until;
  return <section className="rounded-xl border border-[#cfe0f7] bg-[#f5f9ff] p-4 text-center sm:p-5">
    <SectionTitle>Làm quen với hệ thống qua bài thi thử</SectionTitle>
    <p className="text-sm leading-6" style={{ color: NAVY }}>{note || 'Thí sinh nên làm bài thi thử trước ngày thi chính thức để làm quen với hệ thống và cách làm bài.'}</p>
    {until && <p className="mt-1 text-sm font-bold" style={{ color: NAVY }}>Mở đến ngày {until}</p>}
    <div className={`mx-auto mt-4 grid max-w-lg gap-3 ${links.length > 1 ? 'sm:grid-cols-2' : ''}`}>
      {links.map(link => <a key={link.url} href={link.url} target="_blank" rel="noreferrer"
        className="inline-flex min-h-12 items-center justify-center rounded-lg bg-[#155ca2] px-4 text-sm font-bold text-white hover:bg-[#0f4c88] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2">Làm {link.title.charAt(0).toLowerCase() + link.title.slice(1)}</a>)}
    </div>
    <p className="mt-3 text-xs" style={{ color: MUTED }}>Bài thi thử hiển thị điểm ngay sau khi hoàn thành; điểm bài thi chính thức được Ban Tổ chức công bố sau.</p>
  </section>;
}

function DocumentsBlock({ documents }: { documents: PageDocument[] }) {
  return <section>
    <p className="mb-2 text-sm font-bold" style={{ color: NAVY }}>Vui lòng đọc kỹ hướng dẫn và quy chế trước ngày thi</p>
    <ul className="grid gap-2 sm:grid-cols-2">
      {documents.map(doc => <li key={doc.url}><a href={doc.url} target="_blank" rel="noreferrer"
        className="flex min-h-12 items-center gap-3 rounded-lg border border-[#d7e3f5] bg-white px-4 text-sm font-bold hover:border-[#0863bc]" style={{ color: NAVY }}>
        <FileText className="h-5 w-5 shrink-0" style={{ color: BLUE }} aria-hidden="true" /><span className="min-w-0 flex-1">{doc.title}</span><ExternalLink className="h-4 w-4 shrink-0" style={{ color: MUTED }} aria-hidden="true" /></a></li>)}
    </ul>
  </section>;
}

/** Các kênh hỗ trợ như phần cuối mail: buổi hỗ trợ có nút, nhóm Zalo và Fanpage là link chữ. */
function SupportBlock({ page, title = 'Các kênh hỗ trợ' }: { page: LookupPage; title?: string }) {
  const hasMeet = Boolean(page.supportTime || page.supportLink);
  if (!hasMeet && !page.zaloLink && !page.facebookLink && !page.reportLink) return null;
  return <section>
    <SectionTitle>{title}</SectionTitle>
    <div className="divide-y divide-[#e1e9f5] rounded-xl border border-[#d7e3f5] bg-white">
      {hasMeet && <div className="flex flex-wrap items-center justify-between gap-3 p-4">
        <div className="min-w-0">
          <p className="flex items-center gap-2 text-sm font-bold" style={{ color: NAVY }}><Video className="h-4 w-4" style={{ color: BLUE }} aria-hidden="true" />{page.supportTitle || 'Buổi hỗ trợ trực tuyến qua Google Meet'}</p>
          {page.supportTime && <p className="mt-1 text-base font-bold" style={{ color: BLUE }}>{page.supportTime}</p>}
          <p className="mt-0.5 text-sm" style={{ color: MUTED }}>{page.supportNote || 'Hướng dẫn và giải đáp thắc mắc trước ngày thi. Giờ Việt Nam.'}</p>
        </div>
        {page.supportLink && <a href={page.supportLink} target="_blank" rel="noreferrer" className="inline-flex min-h-11 items-center rounded-lg bg-[#d72026] px-4 text-sm font-bold text-white hover:bg-[#b91c1c]">Tham gia buổi hỗ trợ</a>}
      </div>}
      {(page.zaloLink || page.facebookLink) && <div className="space-y-1.5 p-4 text-sm" style={{ color: NAVY }}>
        {page.zaloLink && <p className="flex flex-wrap items-center gap-x-2"><MessageCircle className="h-4 w-4" style={{ color: BLUE }} aria-hidden="true" />Nhóm Zalo chung: <a href={page.zaloLink} target="_blank" rel="noreferrer" className="font-bold underline" style={{ color: BLUE }}>{shortLink(page.zaloLink)}</a></p>}
        {page.facebookLink && <p className="flex flex-wrap items-center gap-x-2"><MessageCircle className="h-4 w-4" style={{ color: BLUE }} aria-hidden="true" />Fanpage: <a href={page.facebookLink} target="_blank" rel="noreferrer" className="font-bold underline" style={{ color: BLUE }}>{shortLink(page.facebookLink)}</a></p>}
      </div>}
    </div>
    <p className="mt-3 text-sm leading-6" style={{ color: NAVY }}>Nếu gặp sự cố trong giờ thi, báo ngay cho cán bộ giám sát hoặc Ban Tổ chức{page.reportLink ? <> và gửi <a href={page.reportLink} target="_blank" rel="noreferrer" className="font-bold underline" style={{ color: BLUE }}>Phiếu khiếu nại/báo lỗi</a></> : ''}, ghi rõ thông tin thí sinh, thời điểm, mô tả sự cố và ảnh chụp màn hình nếu có.</p>
  </section>;
}

/** Lưu ý bắt buộc về thiết bị và camera, mỗi dòng một ý như trong mail hướng dẫn. */
function DeviceNotes({ notes }: { notes: string[] }) {
  return <div className="rounded-lg border border-[#f3d9a4] bg-[#fffaf0] p-4">
    <p className="text-sm font-bold" style={{ color: NAVY }}>Lưu ý bắt buộc về thiết bị và camera</p>
    <ul className="mt-2 list-disc space-y-1.5 pl-5 text-sm leading-6" style={{ color: NAVY }}>{notes.map(note => <li key={note}>{note}</li>)}</ul>
  </div>;
}

function ParticipationBlock({ item, mode }: { item: LookupParticipation; mode: Mode }) {
  // Tra cứu thông tin: đợt sắp thi hiện đầy đủ; các đợt đã thi thu gọn (không còn link/mật khẩu).
  const upcoming = mode === 'info' ? item.rounds.filter(round => round.status !== 'past') : newestFirst(item.rounds);
  // Tra cứu điểm: vòng đã vượt qua ở đợt nào (đợt sau chưa đạt vẫn giữ kết quả đợt trước).
  const passedBy = mode === 'score' ? newestFirst(item.rounds).reverse().filter(round => round.released && PASSED.test(round.result || '')).reduce<Record<string, string[]>>((acc, round) => {
    const key = round.round || 'Vòng thi';
    acc[key] = [...(acc[key] || []), round.batch || round.date || ''].filter(Boolean);
    return acc;
  }, {}) : {};
  const releasedCount = upcoming.filter(round => round.released).length;
  const past = mode === 'info' ? item.rounds.filter(round => round.status === 'past') : [];
  const page = mode === 'info' ? item.page : undefined;
  return <section className="space-y-6">
    <div>
    {mode === 'info' && <SectionTitle>02. Thông tin và hướng dẫn dự thi</SectionTitle>}
    <h3 className="text-base font-bold" style={{ color: BLUE }}>{item.competition} <span className="text-sm font-semibold" style={{ color: MUTED }}>· {item.session}</span></h3>
    {page?.examNote && <p className="mt-2 text-sm leading-6" style={{ color: NAVY }}>{page.examNote}</p>}
    <div className="mt-3 grid gap-4">
      {Object.entries(passedBy).map(([name, batches]) => <p key={name} className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-semibold text-emerald-800">
        Kết quả {name}: <b>Đã vượt qua</b>{batches.length ? ` (${batches.join(', ').toLowerCase()})` : ''}
      </p>)}
      {upcoming.map((round, index) => <RoundCard key={index} item={round} mode={mode} duration={page?.duration} latest={mode === 'score' && releasedCount > 1 && index === 0 && !!round.released} />)}
      {!item.rounds.length && <p className="text-sm" style={{ color: MUTED }}>{mode === 'score' ? 'Chưa có vòng thi nào đã diễn ra.' : 'Ban Tổ chức chưa xếp lịch thi.'}</p>}
      {mode === 'info' && !upcoming.length && past.length > 0 && <p className="text-sm" style={{ color: MUTED }}>Thí sinh chưa có lịch thi sắp tới.</p>}
      {page?.deviceNotes && page.deviceNotes.length > 0 && upcoming.length > 0 && <DeviceNotes notes={page.deviceNotes} />}
      {page?.documents && page.documents.length > 0 && <DocumentsBlock documents={page.documents} />}
      {past.length > 0 && <details className="rounded-lg border border-[#e1e9f5] bg-white">
        <summary className="min-h-11 cursor-pointer px-4 py-3 text-sm font-bold" style={{ color: NAVY }}>Các đợt đã thi ({past.length})</summary>
        <ul className="divide-y divide-[#e1e9f5] border-t border-[#e1e9f5]">
          {past.map((round, index) => <li key={index} className="flex flex-wrap justify-between gap-2 px-4 py-2.5 text-sm">
            <span style={{ color: NAVY }}>{roundTitle(round)}</span>
            <span style={{ color: MUTED }}>{[round.date, round.sbd && `SBD ${round.sbd}`].filter(Boolean).join(' · ')}</span>
          </li>)}
        </ul>
      </details>}
    </div>
    </div>
    {page && <SupportBlock page={page} title="03. Hỗ trợ thí sinh" />}
    {mode === 'info' && item.practice && item.practice.length > 0 && <PracticeBlock links={item.practice} note={page?.practiceNote} />}
  </section>;
}

function CompetitionTabs({ items, active, onPick }: { items: Array<{ key: string; code: string }>; active: string; onPick: (key: string) => void }) {
  return <div role="tablist" aria-label="Cuộc thi" className="flex flex-wrap gap-2">
    {items.map(item => {
      const identity = competitionIdentity(item.code);
      const on = item.key === active;
      return <button key={item.key} type="button" role="tab" aria-selected={on} onClick={() => onPick(item.key)}
        className="inline-flex min-h-11 items-center gap-2 rounded-full border px-4 text-sm font-bold transition"
        style={on ? { borderColor: identity.accent, background: identity.accent, color: '#fff' } : { borderColor: '#cfe0f7', background: '#fff', color: NAVY }}>
        {identity.logo && <img src={identity.logo} alt="" width={18} height={18} className="h-[18px] w-[18px] rounded-sm bg-white object-contain" />}{item.code}
      </button>;
    })}
  </div>;
}

function CandidateResult({ person, mode }: { person: LookupCandidate; mode: Mode }) {
  const tabs = person.participations.map((item, index) => ({ key: String(index), code: item.competitionCode }));
  const [active, setActive] = useState('0');
  const shown = person.participations.length > 1 ? person.participations.filter((_, index) => String(index) === active) : person.participations;
  return <article className="overflow-hidden rounded-xl border border-[#d7e3f5] bg-white">
    <header className="border-b-2 border-[#2875bf] bg-[#edf5ff] px-5 py-5 sm:px-7">
      <p className="text-[11px] tracking-wide" style={{ color: '#2875bf' }}>FERMATTECH · KHẢO THÍ</p>
      <h2 className="mt-1 text-xl font-bold sm:text-2xl" style={{ color: BLUE }}>{mode === 'score' ? 'Kết quả thi' : 'Thông tin dự thi'} · {person.name}</h2>
    </header>
    <div className="space-y-6 px-5 py-6 sm:px-7">
      {mode === 'info' && <SectionTitle>01. Thông tin thí sinh</SectionTitle>}
      <InfoRows rows={[['Họ và tên thí sinh', person.name], ['Số báo danh', newestFirst(person.participations.flatMap(item => item.rounds)).find(round => round.sbd)?.sbd], ['Mã hồ sơ', person.code], ['Ngày sinh', person.birthDate],
        ['Khối lớp', person.grade], ['Lớp', person.className], ['Trường', person.school], ['Số điện thoại', person.phone]]} />
      {mode === 'info' && <p className="text-sm leading-6" style={{ color: NAVY }}>Quý Phụ huynh và thí sinh vui lòng đối chiếu các thông tin trên với thông tin đã đăng ký. Nếu phát hiện sai lệch, vui lòng liên hệ Ban Tổ chức qua email <a href="mailto:khaothi@fermat.vn" className="font-bold underline" style={{ color: BLUE }}>khaothi@fermat.vn</a> trước giờ thi.</p>}
      {person.participations.length === 0 && <p className="text-sm" style={{ color: MUTED }}>Thí sinh chưa có lịch thi nào.</p>}
      {person.participations.length > 1 && <div>
        <p className="mb-2 text-sm font-semibold" style={{ color: MUTED }}>Thí sinh tham dự {person.participations.length} cuộc thi. Chọn cuộc thi để xem:</p>
        <CompetitionTabs items={tabs} active={active} onPick={setActive} />
      </div>}
      {shown.map(item => <ParticipationBlock key={`${item.competitionCode}-${item.session}`} item={item} mode={mode} />)}
    </div>
  </article>;
}

function schoolColumns(mode: Mode): Array<[string, (student: SchoolStudent, round: LookupRound) => string]> {
  const base: Array<[string, (student: SchoolStudent, round: LookupRound) => string]> = [
    ['Mã hồ sơ', s => s.code], ['Họ và tên', s => s.name], ['Ngày sinh', s => s.birthDate], ['Khối', s => s.grade], ['Lớp', s => s.className],
    ['Cuộc thi', s => s.competitionCode], ['Vòng', (_, r) => r.round], ['Đợt', (_, r) => r.batch || ''], ['SBD', (_, r) => r.sbd || ''], ['Ngày thi', (_, r) => r.date || ''],
  ];
  if (mode === 'info') return [...base, ['Giờ/Ca', (_, r) => r.time || ''], ['Phòng thi', (_, r) => r.room || r.location || ''], ['Link làm bài', (_, r) => r.link || '']];
  const released = (r: LookupRound, value?: string) => r.released ? value || '' : 'Thông tin đang cập nhật';
  return [...base, ['Điểm', (_, r) => released(r, r.score)], ['Tỷ lệ điểm', (_, r) => r.released ? r.scoreRate || '' : ''],
    ['Kết quả/Giải', (_, r) => r.released ? r.result || '' : '']];
}

function schoolRows(students: SchoolStudent[]) {
  return students.flatMap(student => (student.rounds.length ? student.rounds : [{ round: '' } as LookupRound]).map(round => ({ student, round })));
}

function visibleColumns(mode: Mode, students: SchoolStudent[]) {
  const rows = schoolRows(students);
  return schoolColumns(mode).filter(([, value], index) => index < 7 || rows.some(({ student, round }) => value(student, round)));
}

async function exportSchool(school: string, mode: Mode, students: SchoolStudent[]) {
  const XLSX = await import('xlsx');
  const columns = visibleColumns(mode, students);
  const sheet = XLSX.utils.aoa_to_sheet([columns.map(([label]) => label), ...schoolRows(students).map(({ student, round }) => columns.map(([, value]) => value(student, round)))]);
  const book = XLSX.utils.book_new();
  XLSX.utils.book_append_sheet(book, sheet, mode === 'score' ? 'Điểm' : 'Thông tin dự thi');
  XLSX.writeFile(book, `${school} - ${MODE_LABEL[mode]}.xlsx`.replace(/[\\/:*?"<>|]/g, ' '));
}

const registerLink = (code: string) => `/dang-ky-du-thi?cuoc-thi=${encodeURIComponent(code)}`;

/** Hạn còn dưới 2 tuần mới tô đỏ; hạn xa để màu thường cho đỡ rối mắt. */
function Deadline({ deadline }: { deadline?: string }) {
  const text = deadlineText(deadline);
  if (!text) return null;
  const days = daysLeft(deadline);
  return <span className={`block text-xs font-bold ${days !== null && days <= 14 ? 'text-rose-700' : ''}`} style={days !== null && days <= 14 ? undefined : { color: MUTED }}>{text}</span>;
}

/** Thẻ gọn ở cột trái: logo, mã, tên, vòng · lệ phí, hạn; cả thẻ là link đăng ký. */
function SidebarCard({ item, fit }: { item: CompetitionOption; fit?: string }) {
  const identity = competitionIdentity(item.code, item.name);
  return <a href={registerLink(item.code)} className="group flex gap-3 rounded-xl border border-[#d7e3f5] border-l-[3px] bg-white p-3 transition hover:shadow-md focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 motion-reduce:transition-none"
    style={{ borderLeftColor: identity.accent }}>
    <span className="grid h-10 w-10 shrink-0 place-items-center rounded-lg bg-white p-1 ring-1 ring-[#e1e9f5]">
      <img src={identity.logo || '/competition-logos/sco.png'} alt="" width={32} height={32} className="max-h-full w-full object-contain" />
    </span>
    <span className="min-w-0 flex-1">
      <span className="flex items-center justify-between gap-2">
        <b className="text-[15px] leading-tight" style={{ color: identity.accent }}>{item.displayCode || item.code}</b>
        {fit && <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-bold text-emerald-700 ring-1 ring-emerald-200">{fit}</span>}
      </span>
      <span className="block truncate text-xs font-semibold" style={{ color: NAVY }} title={identity.name}>{identity.name}</span>
      <span className="mt-1 block text-xs" style={{ color: MUTED }}>{[item.entryRound, feeLabel(item.fee)].filter(Boolean).join(' · ')}</span>
      <span className="mt-0.5 flex items-end justify-between gap-2"><Deadline deadline={item.deadline} />
        <span className="inline-flex shrink-0 items-center gap-1 text-xs font-bold" style={{ color: identity.accent }}>Đăng ký<ArrowRight className="h-3.5 w-3.5 transition group-hover:translate-x-0.5 motion-reduce:transition-none" aria-hidden="true" /></span></span>
    </span>
  </a>;
}

/** Cột trái: mọi cuộc thi đang mở đăng ký (chốt 10/12/2026). Có kết quả tra cứu thì cuộc thi hợp khối,
    thí sinh chưa đăng ký lên đầu và có nhãn "Phù hợp". Màn hình nhỏ: cột này xuống dưới phần tra cứu. */
function PromoSidebar({ items, fits, grade }: { items: CompetitionOption[]; fits: Set<string>; grade?: string }) {
  if (!items.length) return null;
  const ordered = fits.size ? [...items.filter(item => fits.has(item.code)), ...items.filter(item => !fits.has(item.code))] : items;
  return <aside aria-labelledby="promo-title" className="order-last min-w-0 lg:order-first">
    <div className="mb-3 flex items-baseline justify-between gap-3">
      <h2 id="promo-title" className="text-sm font-bold" style={{ color: NAVY }}>Cuộc thi đang mở đăng ký</h2>
      <a href="/dang-ky-du-thi" className="inline-flex min-h-9 items-center gap-1 text-sm font-bold" style={{ color: BLUE }}>Xem tất cả<ArrowRight className="h-4 w-4" aria-hidden="true" /></a>
    </div>
    <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-1">
      {ordered.map(item => <SidebarCard key={item.code} item={item} fit={fits.has(item.code) ? `Phù hợp${grade ? ` lớp ${grade}` : ''}` : undefined} />)}
    </div>
  </aside>;
}

const CONTACTS = [
  { icon: Phone, label: 'Hotline', text: '0969 627 162', href: 'tel:0969627162' },
  { icon: Mail, label: 'Email', text: 'khaothi@fermat.vn', href: 'mailto:khaothi@fermat.vn' },
  { icon: MessageCircle, label: 'Zalo OA', text: 'zalo.me/fermattech', href: 'https://zalo.me/fermattech' },
  { icon: Facebook, label: 'Facebook', text: 'facebook.com/fermattech', href: 'https://facebook.com/fermattech' },
];
const FOOTER_LINKS = [
  { text: 'Tra cứu thông tin dự thi', href: '/khaothi/thongtinthisinh' },
  { text: 'Đăng ký dự thi', href: '/dang-ky-du-thi' },
  { text: 'Các cuộc thi', href: '/cuoc-thi' },
];

/** Chân trang: nội dung theo mẫu chữ ký thư Khảo thí (công ty, khẩu hiệu, Hotline, Email, Zalo OA, Facebook). */
function SiteFooter() {
  const heading = 'text-xs font-bold uppercase tracking-[0.12em] text-[#8fb3df]';
  return <footer className="bg-[#0d2747] text-[#c9d8ec]">
    <div className="mx-auto grid max-w-[1400px] gap-10 px-4 py-12 sm:px-6 md:grid-cols-[1.3fr_1fr_1.2fr] md:gap-12">
      <div>
        <span className="inline-flex rounded-lg bg-white px-3 py-2"><img src="/logo.png" alt="FermatTech" width={110} height={42} className="h-9 w-auto" /></span>
        <p className="mt-5 text-[15px] font-bold leading-snug text-white">CÔNG TY CỔ PHẦN CÔNG NGHỆ FERMAT</p>
        <p className="mt-1 text-sm italic text-[#8fb3df]">Kiến tạo năng lực – Đồng hành phát triển</p>
      </div>
      <nav aria-labelledby="footer-links">
        <h2 id="footer-links" className={heading}>Thí sinh & phụ huynh</h2>
        <ul className="mt-4 space-y-1">
          {FOOTER_LINKS.map(item => <li key={item.href}><a href={item.href} className="inline-flex min-h-9 items-center text-sm hover:text-white hover:underline">{item.text}</a></li>)}
        </ul>
      </nav>
      <div>
        <h2 className={heading}>Liên hệ Ban Tổ chức</h2>
        <ul className="mt-4 space-y-3">
          {CONTACTS.map(({ icon: Icon, label, text, href }) => <li key={label}>
            <a href={href} {...(href.startsWith('http') ? { target: '_blank', rel: 'noreferrer' } : {})} className="group flex items-center gap-3 text-sm">
              <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-white/10 transition group-hover:bg-white/20 motion-reduce:transition-none"><Icon className="h-4 w-4 text-white" aria-hidden="true" /></span>
              <span className="min-w-0"><span className="block text-[11px] uppercase tracking-wide text-[#8fb3df]">{label}</span><span className="block font-semibold text-white group-hover:underline">{text}</span></span>
            </a>
          </li>)}
        </ul>
      </div>
    </div>
    <div className="border-t border-white/10">
      <div className="mx-auto flex max-w-[1400px] flex-col gap-1 px-4 py-5 text-xs text-[#8fb3df] sm:flex-row sm:items-center sm:justify-between sm:px-6">
        <span>© {new Date().getFullYear()} Công ty Cổ phần Công nghệ Fermat. Bảo lưu mọi quyền.</span>
        <span>Khảo thí FermatTech</span>
      </div>
    </div>
  </footer>;
}

export default function CandidateLookupPublic() {
  const [portal, setPortal] = useState<Portal>('student');
  const [mode, setMode] = useState<Mode>('info');
  const [fields, setFields] = useState({ name: '', email: '', phone: '', birthDate: '', sbd: '', key: '', sessionId: '' });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  // Kỳ chưa mở tra cứu điểm (tạm tắt 10/12/2026): báo "Thông tin đang cập nhật" thay vì lỗi.
  const [notice, setNotice] = useState('');
  const [people, setPeople] = useState<LookupCandidate[] | null>(null);
  const [school, setSchool] = useState<{ school: string; students: SchoolStudent[] } | null>(null);
  const [shownMode, setShownMode] = useState<Mode>('info');
  const [competitions, setCompetitions] = useState<LookupCompetition[]>([]);
  const [promos, setPromos] = useState<CompetitionOption[]>([]);
  const [promoSessions, setPromoSessions] = useState<string[] | null>(null);
  const [schoolFilter, setSchoolFilter] = useState('');
  const resultRef = useRef<HTMLDivElement>(null);
  const hasResult = Boolean(people?.length || school);
  // Có kết quả thì đưa kết quả lên đầu màn hình; form thu lại thành một dòng.
  useEffect(() => { if (hasResult) resultRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }); }, [hasResult, people, school]);

  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/public/examination/lookup/competitions', { signal: controller.signal })
      .then(response => response.ok ? response.json() : { competitions: [] }).then(data => { setCompetitions(data.competitions || []); setPromoSessions(data.promoSessions || []); }).catch(() => undefined);
    // Dải quảng cáo: cuộc thi đang mở đăng ký (cùng dữ liệu với /dang-ky-du-thi), chỉ các kỳ Khảo thí đánh dấu quảng cáo.
    fetch('/api/public/examination/registration', { signal: controller.signal })
      .then(response => response.ok ? response.json() : { competitions: [] }).then(data => setPromos(data.competitions || [])).catch(() => undefined);
    return () => controller.abort();
  }, []);

  const set = (key: keyof typeof fields) => (event: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setFields(current => ({ ...current, [key]: event.target.value }));
  const reset = () => { setPeople(null); setSchool(null); setError(''); setNotice(''); setSchoolFilter(''); };

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(''); setNotice('');
    if (mode === 'score' && chosen && !chosen.modes.includes('score')) {
      setPeople(null); setSchool(null);
      setNotice('Kết quả thi: Thông tin đang cập nhật.');
      return;
    }
    setBusy(true);
    try {
      if (portal === 'student') {
        const data = await postLookup<{ candidates: LookupCandidate[] }>('/api/public/examination/lookup/candidate', { mode, name: fields.name, email: fields.email, phone: fields.phone, birthDate: fields.birthDate, sbd: fields.sbd, sessionId: fields.sessionId });
        setPeople(data.candidates); setSchool(null);
      } else {
        const data = await postLookup<{ school: string; students: SchoolStudent[] }>('/api/public/examination/lookup/school', { mode, key: fields.key, sessionId: fields.sessionId });
        setSchool(data); setPeople(null); setSchoolFilter('');
      }
      setShownMode(mode);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Không tra cứu được.');
      setPeople(null); setSchool(null);
    } finally { setBusy(false); }
  };

  const chosen = competitions.find(item => item.sessionId === fields.sessionId);
  const modeOpen = (value: Mode) => value === 'score' || !chosen || chosen.modes.includes(value);
  const pickCompetition = (event: React.ChangeEvent<HTMLSelectElement>) => {
    const next = competitions.find(item => item.sessionId === event.target.value);
    setFields(current => ({ ...current, sessionId: event.target.value }));
    if (next && mode === 'info' && !next.modes.includes('info') && next.modes.length) { setMode(next.modes[0]); reset(); }
  };
  const schoolCodes = useMemo(() => [...new Set((school?.students || []).map(item => item.competitionCode))], [school]);
  const schoolShown = (school?.students || []).filter(item => !schoolFilter || item.competitionCode === schoolFilter);
  // Bảng và file Excel chỉ giữ các cột có dữ liệu (cột bị tắt trong cài đặt không hiện).
  const columns = visibleColumns(shownMode, schoolShown);
  // Hạn gần trước; cuộc thi chưa có hạn xếp cuối.
  const byDeadline = useMemo(() => promos.filter(item => promoSessions !== null && promoSessions.includes(item.sessionId || ''))
    .sort((a, b) => (daysLeft(a.deadline) ?? 9999) - (daysLeft(b.deadline) ?? 9999)), [promos, promoSessions]);
  // Có kết quả: cuộc thi hợp khối của thí sinh mà thí sinh chưa đăng ký được đánh dấu "Phù hợp" ở cột trái.
  const fits = useMemo(() => {
    const person = people?.[0];
    if (!person) return new Set<string>();
    const joined = new Set(person.participations.map(item => item.competitionCode.toUpperCase()));
    return new Set(byDeadline.filter(item => !joined.has(item.code.toUpperCase()) && fitsGrade(item, person.grade)).map(item => item.code));
  }, [people, byDeadline]);
  const chosenLabel = chosen ? `${chosen.code} · ${chosen.session}` : '';
  const competitionField = <Field label="Cuộc thi" required hint={chosen?.note || (chosen ? `Đang mở: ${chosen.modes.map(item => MODE_LABEL[item].toLowerCase()).join(', ')}.` : undefined)}>
    <select required value={fields.sessionId} onChange={pickCompetition} className={input}>
      <option value="">--</option>
      {competitions.map(item => <option key={item.sessionId} value={item.sessionId}>{item.code} · {item.name} ({item.session})</option>)}
    </select>
  </Field>;

  return <div className="flex min-h-dvh flex-col bg-[#f4f7fd]" style={{ color: NAVY }}>
    <header className="border-b border-[#d7e3f5] bg-white">
      <div className="mx-auto flex max-w-[1400px] items-center justify-between gap-3 px-4 py-2.5 sm:px-6 sm:py-3">
        <a href="/cuoc-thi" className="flex shrink-0 items-center gap-3"><img src="/logo.png" alt="FermatTech" width={110} height={42} className="h-8 w-auto sm:h-9" /></a>
        <nav aria-label="Đối tượng tra cứu" className="flex rounded-xl bg-[#edf5ff] p-1">
          {([['student', 'Học sinh / Phụ huynh'], ['school', 'Nhà trường']] as const).map(([value, label]) =>
            <button key={value} type="button" aria-pressed={portal === value} onClick={() => { setPortal(value); reset(); }}
              className={`min-h-11 whitespace-nowrap rounded-lg px-2.5 text-[13px] font-bold transition sm:px-4 sm:text-sm ${portal === value ? 'bg-white shadow-sm' : 'hover:bg-white/60'}`}
              style={{ color: portal === value ? BLUE : MUTED }}>{label}</button>)}
        </nav>
      </div>
    </header>

    <div className={`mx-auto grid w-full flex-1 gap-8 px-4 py-6 sm:px-6 sm:py-10 ${byDeadline.length ? 'max-w-[1400px] lg:grid-cols-[300px_minmax(0,1fr)]' : 'max-w-[1100px]'}`}>
      <PromoSidebar items={byDeadline} fits={fits} grade={people?.[0]?.grade} />
      <main className="min-w-0">
        {hasResult ? <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[#d7e3f5] bg-white px-4 py-3 sm:px-5">
          <p className="min-w-0 text-sm" style={{ color: MUTED }}>{MODE_LABEL[shownMode]} · <b style={{ color: NAVY }}>{[chosenLabel, portal === 'school' ? school?.school : fields.name].filter(Boolean).join(' · ')}</b></p>
          <button type="button" onClick={reset} className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-[#cfe0f7] bg-white px-4 text-sm font-bold hover:border-[#0863bc]" style={{ color: BLUE }}>
            <RotateCcw className="h-4 w-4" aria-hidden="true" />Tra cứu khác</button>
        </section> : <section className="overflow-hidden rounded-xl border border-[#d7e3f5] bg-white">
          <div className="border-b-2 border-[#2875bf] bg-[#edf5ff] px-5 py-6 sm:px-8">
            <p className="text-[11px] tracking-wide" style={{ color: '#2875bf' }}>FERMATTECH · KHẢO THÍ · {portal === 'school' ? 'NHÀ TRƯỜNG' : 'HỌC SINH / PHỤ HUYNH'}</p>
            <h1 className="mt-2 text-2xl font-bold sm:text-3xl" style={{ color: BLUE }}>Tra cứu thông tin thí sinh</h1>
          </div>
          <form onSubmit={submit} className="space-y-5 px-5 py-6 sm:px-8">
            <div className="grid grid-cols-2 gap-2 sm:max-w-md">
              {(['info', 'score'] as Mode[]).map(value => <button key={value} type="button" aria-pressed={mode === value} disabled={!modeOpen(value)}
                title={modeOpen(value) ? undefined : 'Cuộc thi đã chọn chưa mở mục này'} onClick={() => { setMode(value); reset(); }}
                className={`min-h-12 rounded-xl border px-2 text-[13px] font-bold leading-tight transition disabled:cursor-not-allowed disabled:opacity-40 sm:px-3 sm:text-sm ${mode === value ? 'border-[#0863bc] bg-[#0863bc] text-white' : 'border-[#cfe0f7] bg-white hover:border-[#0863bc]'}`}
                style={mode === value ? undefined : { color: BLUE }}>{MODE_LABEL[value]}</button>)}
            </div>
            {portal === 'student' ? <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <div className="sm:col-span-2 xl:col-span-4">{competitionField}</div>
              <Field label="Họ và tên thí sinh" required><input required autoComplete="name" value={fields.name} onChange={set('name')} className={input} /></Field>
              <Field label="Ngày sinh" required><input required inputMode="numeric" placeholder="dd/mm/yyyy" value={fields.birthDate} onChange={set('birthDate')} className={input} /></Field>
              <Field label="Số điện thoại"><input type="tel" inputMode="tel" autoComplete="tel" value={fields.phone} onChange={set('phone')} className={input} /></Field>
              <Field label="Email đã đăng ký"><input type="email" autoComplete="email" value={fields.email} onChange={set('email')} className={input} /></Field>
              {mode === 'score' && <Field label="Số báo danh" required hint="Số báo danh trong thư hướng dẫn dự thi."><input required value={fields.sbd} onChange={set('sbd')} className={input} /></Field>}
            </div> : <div className="grid gap-4 sm:grid-cols-2">
              <div className="sm:col-span-2">{competitionField}</div>
              <Field label="Mã khóa của trường" required hint="Mã do Ban Tổ chức cấp cho nhà trường, dạng XXXX-XXXX-XXXX."><input required autoComplete="off" spellCheck={false} placeholder="XXXX-XXXX-XXXX" value={fields.key} onChange={set('key')} className={`${input} uppercase tracking-widest`} /></Field>
            </div>}
            <p className="text-xs" style={{ color: MUTED }}><span className="font-bold text-rose-600">*</span> Thông tin bắt buộc</p>
            {error && <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-700">{error}</p>}
            {notice && <p role="status" className="rounded-lg border border-[#cfe0f7] bg-[#edf5ff] px-4 py-3 text-sm font-semibold" style={{ color: BLUE }}>{notice}</p>}
            <button disabled={busy} className="inline-flex min-h-12 items-center gap-2 rounded-xl bg-[#0863bc] px-6 text-sm font-bold text-white hover:bg-[#0755a3] disabled:opacity-60">
              <Search className="h-4 w-4" aria-hidden="true" />{busy ? 'Đang tra cứu...' : MODE_LABEL[mode]}
            </button>
          </form>
        </section>}

        <div ref={resultRef} aria-live="polite" className="mt-6 scroll-mt-4 space-y-6">
          {people?.map(person => <CandidateResult key={person.code} person={person} mode={shownMode} />)}
          {school && <section className="overflow-hidden rounded-xl border border-[#d7e3f5] bg-white">
            <header className="flex flex-wrap items-end justify-between gap-3 border-b-2 border-[#2875bf] bg-[#edf5ff] px-5 py-5 sm:px-7">
              <div><p className="text-[11px] tracking-wide" style={{ color: '#2875bf' }}>{MODE_LABEL[shownMode].toUpperCase()}</p>
                <h2 className="mt-1 text-xl font-bold" style={{ color: BLUE }}>{school.school}</h2>
                <p className="text-sm" style={{ color: MUTED }}>{schoolShown.length} lượt đăng ký thi</p></div>
              {schoolShown.length > 0 && <button type="button" onClick={() => void exportSchool(school.school, shownMode, schoolShown)}
                className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-[#0863bc] bg-white px-4 text-sm font-bold" style={{ color: BLUE }}>
                <Download className="h-4 w-4" aria-hidden="true" />Xuất Excel</button>}
            </header>
            {schoolCodes.length > 1 && <div className="border-b border-[#e1e9f5] px-5 py-3 sm:px-7">
              <CompetitionTabs items={[{ key: '', code: 'Tất cả' }, ...schoolCodes.map(code => ({ key: code, code }))]} active={schoolFilter} onPick={setSchoolFilter} />
            </div>}
            {schoolShown.length === 0 ? <p className="px-5 py-6 text-sm sm:px-7" style={{ color: MUTED }}>Chưa có học sinh nào trong nhóm trường đã đăng ký.</p>
              : <div className="overflow-x-auto"><table className="min-w-full text-left text-sm">
                <thead className="bg-[#f8fbff] text-xs uppercase tracking-wide" style={{ color: MUTED }}><tr>{columns.map(([label]) => <th key={label} scope="col" className="whitespace-nowrap px-3 py-3 font-semibold">{label}</th>)}</tr></thead>
                <tbody>{schoolRows(schoolShown).map(({ student, round }, index) => <tr key={index} className="border-t border-[#e1e9f5]">
                  {columns.map(([label, value]) => <td key={label} className="whitespace-nowrap px-3 py-2.5">{label === 'Link làm bài' && value(student, round)
                    ? <a href={value(student, round)} target="_blank" rel="noreferrer" className="font-semibold underline" style={{ color: BLUE }}>Mở link</a> : value(student, round)}</td>)}
                </tr>)}</tbody>
              </table></div>}
          </section>}
        </div>

      </main>
    </div>

    <SiteFooter />
  </div>;
}
