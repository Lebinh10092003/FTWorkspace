import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ArrowLeft, BellRing, CheckCircle2, Copy, DoorOpen, ExternalLink, Link2, Loader2, Mail, Phone, Plus, RefreshCw, Search, Send, Settings2, X } from 'lucide-react';
import type { Duty } from './InvigilationReminders';
import { dutyDate, dutyTime, roomTitle } from './invigilationTiming';
import { NotifyDialog, RoomSheetBar } from './InvigilationTools';
import { candidateSearchText, matchesSearch, sameFullName } from '../../lib/searchText';

export type Entry = { code: string; sbd?: string; name: string; school: string; grade: string; className?: string; birthDate?: string; email?: string; phone?: string; parent?: string; attendance: string; score: string; note: string; revision: string; updatedBy?: string; updatedAt?: string; autoAbsent?: boolean; examLink?: string; submittedAt?: string; submissionUncertain?: boolean };
export type Shift = Duty & { roster: Entry[]; pendingSheetCount: number; sheetError: boolean; revision: string; occurrenceId: string; sheetTab?: string; examRoomId?: string; guestUrl?: string; guestName?: string; guestEmail?: string; guestOpenedAt?: string; guestSeenAt?: string };
type Room = { id: string; label: string; roomNumber: string; roundName: string; occurrenceId: string; link: string; candidateCount: number };
type Employee = { email: string; name: string; employeeCode: string };
type Form = { id?: string; revision?: string; examRoomId: string; label: string; roundName: string; occurrenceId: string; roomNumber: string; startsAt: string; endsAt: string; roomLink: string; invigilatorEmails: string[]; enabled: boolean; guestName: string; guestEmail: string };
type PlanRoom = { key: string; link: string; label: string; roomNumber: string; existingRoomId: string; candidates: number; moving: number; alreadySeated: number; missingDate: number; firstSbd: string; hasShift: boolean };
/** A batch needs work while a room is missing, a candidate is not seated there or a duty is missing. */
const planPending = (plan: RoomPlan) => plan.rooms.some(room => !room.existingRoomId || room.alreadySeated < room.candidates || (!room.hasShift && Boolean(plan.startsAt)));
type RoomPlan = { roundId: string; roundName: string; occurrenceId: string; occurrenceLabel: string; date: string; time: string; startsAt: string; endsAt: string; rooms: PlanRoom[]; unresolved: number };
type SessionOption = { id: string; code: string; name: string };

const inputClass = 'w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-[var(--ft-navy)] focus:outline-none';
const ATTENDANCE = [
  { value: 'Có mặt', short: 'Có mặt', active: 'border-[var(--ft-status-done-text)] bg-[var(--ft-status-done-bg)] text-[var(--ft-status-done-text)]' },
  { value: 'Đến muộn', short: 'Muộn', active: 'border-[var(--ft-status-due-text)] bg-[var(--ft-status-due-bg)] text-[var(--ft-status-due-text)]' },
  { value: 'Vắng', short: 'Vắng', active: 'border-[var(--ft-status-error-text)] bg-[var(--ft-status-error-bg)] text-[var(--ft-status-error-text)]' },
];
const localInput = (iso: string) => {
  const parts = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Ho_Chi_Minh', year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).formatToParts(new Date(iso));
  const p = (type: string) => parts.find(i => i.type === type)?.value;
  return `${p('year')}-${p('month')}-${p('day')}T${p('hour')}:${p('minute')}`;
};
const birth = (value?: string) => { const m = String(value || '').match(/^(\d{4})-(\d{2})-(\d{2})$/); return m ? `${m[3]}/${m[2]}/${m[1]}` : value || '—'; };
/** Mọi ô tìm thí sinh của Coi thi dùng chung một cách so khớp với các danh sách khác (13/12/2026). */
export const entryMatches = (entry: Entry, query: string) => matchesSearch(candidateSearchText(entry.sbd, entry.code, entry.name, entry.birthDate, entry.className, entry.grade ? `Khối ${entry.grade}` : '', entry.school, entry.phone, entry.email, entry.parent), query);
export type ElsewhereHit = { key: string; name: string; sbd?: string; place: string; open: () => void };
const openedTime = (iso: string) => new Intl.DateTimeFormat('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh', hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit' }).format(new Date(iso));
const present = (e: Entry) => e.attendance === 'Có mặt' || e.attendance === 'Đến muộn';

type Field = 'attendance' | 'score' | 'note';

/** Saves one candidate. Each save sends the value the screen last confirmed for the
 *  fields it changes, so the server only refuses when that same cell was changed by
 *  someone else. Clicks made while a save is running are sent right after it. */
export type RosterApi = { url: (code: string) => string; headers: Record<string, string> };

export async function saveRosterEntry(api: RosterApi, code: string, patch: Partial<Record<Field, string>>, confirmed: Entry) {
  const base = Object.fromEntries(Object.keys(patch).map(key => [key, confirmed[key as Field] ?? '']));
  const response = await fetch(api.url(code), {
    method: 'PATCH', headers: { ...api.headers, 'Content-Type': 'application/json' },
    body: JSON.stringify({ ...patch, base, revision: confirmed.revision }),
  });
  const data = await response.json().catch(() => ({}));
  return { ok: response.ok, status: response.status, entry: data.entry as Entry | undefined, error: String(data.error || '') };
}

function RosterRow({ index, entry, api, onBegin, onEnd, onSaved }: { index: number; entry: Entry; api: RosterApi; onBegin: () => void; onEnd: () => void; onSaved: (entry: Entry) => void }) {
  const [draft, setDraft] = useState(entry);
  const [saving, setSaving] = useState(false), [error, setError] = useState(''), [notice, setNotice] = useState('');
  const confirmed = useRef(entry);
  const queued = useRef<Partial<Record<Field, string>> | null>(null);
  const busy = useRef(false);
  const typing = useRef(false);
  useEffect(() => {
    // A refresh from the server replaces the row unless the invigilator is mid-edit.
    if (busy.current || typing.current) return;
    confirmed.current = entry; setDraft(entry);
  }, [entry]);

  const flush = async () => {
    if (busy.current || !queued.current) return;
    const patch = queued.current; queued.current = null;
    busy.current = true; setSaving(true); setError(''); setNotice(''); onBegin();
    let failed = false;
    try {
      const result = await saveRosterEntry(api, entry.code, patch, confirmed.current);
      if (result.entry) { confirmed.current = result.entry; onSaved(result.entry); }
      if (result.status === 409 && result.entry) {
        queued.current = null;
        setDraft(result.entry);
        setNotice(result.error || 'Giám thị khác vừa cập nhật thí sinh này. Đã hiện giá trị mới.');
      } else if (!result.ok) {
        queued.current = { ...patch, ...(queued.current || {}) }; failed = true;
        setError(result.error || 'Chưa lưu được. Bấm "Lưu lại" để thử lại.');
      } else if (!queued.current) {
        setDraft(current => ({ ...current, ...result.entry }));
      }
    } catch {
      queued.current = { ...patch, ...(queued.current || {}) }; failed = true;
      setError('Mất kết nối, chưa lưu được. Bấm "Lưu lại" để thử lại.');
    } finally {
      busy.current = false; setSaving(false); onEnd();
      if (queued.current && !failed) void flush();
    }
  };
  const change = (patch: Partial<Record<Field, string>>, now = true) => {
    setDraft(current => ({ ...current, ...patch }));
    queued.current = { ...(queued.current || {}), ...patch };
    if (now) void flush();
  };
  const [copied, setCopied] = useState('');
  const copyLink = async () => {
    try { await navigator.clipboard.writeText(entry.examLink || ''); setCopied('Đã chép link thi'); }
    catch { setCopied('Không chép được, bấm nút mở link bên cạnh'); }
    window.setTimeout(() => setCopied(''), 2500);
  };
  const commitText = (key: 'score' | 'note') => {
    typing.current = false;
    if ((draft[key] ?? '') !== (confirmed.current[key] ?? '')) change({ [key]: draft[key] ?? '' });
  };

  const tone = draft.attendance === 'Vắng' ? 'border-[#F4C7C3] bg-[var(--ft-status-error-bg)]/40' : 'border-[var(--ft-card-border)] bg-white';
  const clock = (iso: string) => new Intl.DateTimeFormat('vi-VN', { timeZone: 'Asia/Ho_Chi_Minh', hour: '2-digit', minute: '2-digit' }).format(new Date(iso));
  const status = saving ? <span className="flex items-center gap-1 text-blue-700"><Loader2 size={12} className="animate-spin" />Đang lưu</span>
    : error ? <button type="button" onClick={() => { setError(''); void flush(); }} className="rounded-md bg-[var(--ft-blue)] px-2 py-0.5 font-bold text-white">Lưu lại</button>
    : entry.updatedAt ? <span title={entry.updatedBy} className={`flex items-center gap-1 ${entry.autoAbsent ? 'text-[var(--ft-status-error-text)]' : 'text-slate-400'}`}><CheckCircle2 size={12} />{entry.autoAbsent ? 'Tự động vắng' : 'Đã lưu'} {clock(entry.updatedAt)}</span> : null;
  const details = [entry.code, birth(entry.birthDate), entry.className || (entry.grade ? `Khối ${entry.grade}` : ''), entry.school].filter(Boolean).join(' · ');
  return <li className={`rounded-xl border px-3 py-2 transition-colors lg:grid lg:grid-cols-[1.5rem_minmax(0,1.3fr)_minmax(0,0.85fr)_auto_minmax(23rem,1.7fr)] lg:items-center lg:gap-3 ${tone}`}>
    <span className="hidden text-xs text-slate-400 lg:block">{index}</span>
    <div className="min-w-0">
      <p className="truncate font-semibold text-slate-900" title={entry.name}><span className="mr-1.5 font-mono text-[13px] font-bold text-[var(--ft-navy)]">{entry.sbd || '—'}</span>{entry.name}</p>
      <p className="truncate text-xs text-slate-500" title={details}>{details}</p>
    </div>
    <div className="mt-1 flex min-w-0 flex-wrap items-center gap-x-3 text-sm lg:mt-0 lg:block" title={entry.parent ? `Phụ huynh: ${entry.parent}` : undefined}>
      {entry.phone ? <a href={`tel:${entry.phone.split(/[ /]/)[0]}`} className="inline-flex items-center gap-1 font-semibold text-[var(--ft-navy)] hover:underline"><Phone size={12} />{entry.phone}</a> : <span className="text-xs text-[var(--ft-status-error-text)]">Chưa có SĐT</span>}
      {entry.email && <a href={`mailto:${entry.email}`} className="flex min-w-0 items-center gap-1 text-xs text-slate-500 hover:underline"><Mail size={11} className="shrink-0" /><span className="truncate">{entry.email}</span></a>}
    </div>
    <div className="mt-2 lg:mt-0 lg:w-[13.5rem]">
      <div role="group" aria-label={`Điểm danh ${entry.name}`} className="grid grid-cols-3 gap-1">{ATTENDANCE.map(option => {
        const active = draft.attendance === option.value;
        return <button key={option.value} type="button" aria-pressed={active} onClick={() => change({ attendance: active ? 'Chưa điểm danh' : option.value })} className={`min-h-10 whitespace-nowrap rounded-lg border px-2.5 text-sm font-bold transition active:scale-95 lg:min-h-9 ${active ? option.active : 'border-slate-200 bg-white text-slate-600 hover:border-slate-400'}`}>{option.short}</button>;
      })}</div>
      {status && <div className="mt-0.5 text-[11px] leading-4">{status}</div>}
    </div>
    <div className="mt-1 min-w-0 lg:mt-0">
      <div className="flex flex-wrap items-center gap-1.5">
        {entry.examLink
          ? <span className="inline-flex"><button type="button" onClick={() => void copyLink()} className="inline-flex min-h-8 items-center gap-1 rounded-l-lg border border-[var(--ft-card-border)] bg-white px-2 text-xs font-bold text-[var(--ft-blue)] hover:bg-[var(--ft-status-doing-bg)]"><Copy size={12} />{copied || 'Lấy link thi'}</button><a href={entry.examLink} target="_blank" rel="noreferrer" aria-label={`Mở link thi của ${entry.name}`} className="inline-flex min-h-8 items-center rounded-r-lg border border-l-0 border-[var(--ft-card-border)] bg-white px-1.5 text-[var(--ft-blue)] hover:bg-[var(--ft-status-doing-bg)]"><ExternalLink size={12} /></a></span>
          : <span className="text-xs text-slate-400">Chưa có link thi</span>}
        {entry.submittedAt
          ? <span title={entry.submissionUncertain ? 'Bài nộp từ email dùng chung cho nhiều thí sinh; chưa rõ của em nào.' : 'Quilgo báo đã nhận bài'} className={`inline-flex min-h-8 items-center gap-1 rounded-lg px-2 text-xs font-bold ${entry.submissionUncertain ? 'bg-[var(--ft-status-due-bg)] text-[var(--ft-status-due-text)]' : 'bg-[var(--ft-status-done-bg)] text-[var(--ft-status-done-text)]'}`}><CheckCircle2 size={12} />{entry.submissionUncertain ? 'Có bài (email chung)' : 'Đã nộp'} {clock(entry.submittedAt)}</span>
          : entry.examLink ? <span className="inline-flex min-h-8 items-center rounded-lg bg-[var(--ft-status-todo-bg)] text-[var(--ft-status-todo-text)] px-2 text-xs font-semibold">Chưa nộp</span> : null}
        {entry.score && <span title="Điểm Quilgo, đã ghi vào kết quả vòng thi" className="inline-flex min-h-8 items-center rounded-lg bg-[var(--ft-status-doing-bg)] text-[var(--ft-status-doing-text)] px-2 text-xs font-bold">Điểm {entry.score}</span>}
        <input aria-label={`Ghi chú ${entry.name}`} className="min-h-8 min-w-[9rem] flex-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-sm text-slate-900 focus:border-[var(--ft-navy)] focus:outline-none" value={draft.note ?? ''} placeholder="Ghi chú sự cố" onFocus={() => { typing.current = true; }} onChange={e => setDraft({ ...draft, note: e.target.value })} onBlur={() => commitText('note')} onKeyDown={e => { if (e.key === 'Enter') (e.target as HTMLInputElement).blur(); }} />
      </div>
      {error && <p role="alert" className="mt-1 text-xs text-[var(--ft-status-error-text)]">{error}</p>}
      {notice && <p role="status" className="mt-1 text-xs text-[var(--ft-status-due-text)]">{notice}</p>}
    </div>
  </li>;
}

/** The room's candidates with counters, search and "everyone not yet marked is present".
 *  Used by staff in Workspace and by guest invigilators on their link. */
export function RosterBoard({ shift, api, onEntrySaved, onBegin, onEnd, onBulkEnd, initialSearch = '', findElsewhere }: { shift: Shift; api: RosterApi; onEntrySaved: (entry: Entry) => void; onBegin: () => void; onEnd: () => void; onBulkEnd?: () => void; initialSearch?: string; findElsewhere?: (query: string) => ElsewhereHit[] }) {
  const [search, setSearch] = useState(initialSearch), [filter, setFilter] = useState('all');
  const [bulkArmed, setBulkArmed] = useState(false), [bulk, setBulk] = useState<{ done: number; total: number; failed: number } | null>(null);
  const roster = shift.roster || [];
  const query = search.trim();
  // Các ô đếm đếm trong kết quả đang tìm; gõ trọn họ tên mà có người trùng đúng thì chỉ hiện những người đó.
  const found = roster.filter(e => !query || entryMatches(e, query));
  const searched = query.split(/\s+/).length >= 2 && found.some(e => sameFullName(e.name, query)) ? found.filter(e => sameFullName(e.name, query)) : found;
  const counts = { total: searched.length, present: searched.filter(e => e.attendance === 'Có mặt').length, late: searched.filter(e => e.attendance === 'Đến muộn').length, absent: searched.filter(e => e.attendance === 'Vắng').length };
  const waiting = counts.total - counts.present - counts.late - counts.absent;
  const roomWaiting = roster.filter(e => !['Có mặt', 'Đến muộn', 'Vắng'].includes(e.attendance)).length;
  const submitted = searched.filter(e => e.submittedAt && !e.submissionUncertain).length;
  const hasLinks = roster.some(e => e.examLink);
  const elsewhere = query.length >= 2 && !searched.length && findElsewhere ? findElsewhere(query) : [];
  const filtered = searched.filter(e => (filter === 'all' || (filter === 'waiting' ? !['Có mặt', 'Đến muộn', 'Vắng'].includes(e.attendance)
      : filter === 'submitted' ? Boolean(e.submittedAt) : filter === 'notSubmitted' ? !e.submittedAt && e.attendance !== 'Vắng' : e.attendance === filter)));
  const markRestPresent = async () => {
    if (!bulkArmed) { setBulkArmed(true); window.setTimeout(() => setBulkArmed(false), 4000); return; }
    setBulkArmed(false);
    const targets = roster.filter(e => !['Có mặt', 'Đến muộn', 'Vắng'].includes(e.attendance));
    let done = 0, failed = 0;
    setBulk({ done, total: targets.length, failed });
    onBegin();
    for (let i = 0; i < targets.length; i += 4) {
      await Promise.all(targets.slice(i, i + 4).map(async target => {
        try {
          const result = await saveRosterEntry(api, target.code, { attendance: 'Có mặt' }, target);
          if (result.entry) onEntrySaved(result.entry);
          if (!result.ok) failed++;
        } catch { failed++; }
        done++; setBulk({ done, total: targets.length, failed });
      }));
    }
    onEnd();
    window.setTimeout(() => setBulk(null), failed ? 8000 : 3000);
    onBulkEnd?.();
  };
  const chip = (key: string, label: string, value: number, tone: string) => <button key={key} type="button" onClick={() => setFilter(filter === key ? 'all' : key)} className={`rounded-lg border bg-white px-3 py-1.5 text-sm font-semibold text-[var(--ft-text-main)] ${filter === key ? 'border-[var(--ft-blue)] ring-1 ring-[var(--ft-blue)]' : 'border-[var(--ft-card-border)] hover:border-[var(--ft-blue)]'}`}>{label} <span className={`ml-1 rounded-md px-1.5 py-0.5 text-xs font-bold ${tone}`}>{value}</span></button>;
  return <>
    <p className="border-b bg-[var(--ft-status-due-bg)] text-[var(--ft-status-due-text)] px-4 py-2 text-sm">Đến {dutyTime(new Date(new Date(shift.startsAt).getTime() + 15 * 60_000).toISOString())}, thí sinh chưa được điểm danh sẽ tự chuyển sang <b>Vắng</b>. Em vào muộn sau đó: bấm <b>Muộn</b> để sửa lại.</p>
    <div className="flex flex-wrap items-center gap-2 border-b p-4">
      <label className="flex w-full items-center gap-2 rounded-lg border-2 border-slate-300 bg-white px-3 py-2 focus-within:border-[var(--ft-navy)] lg:w-[28rem]"><Search size={16} className="text-slate-500" /><input aria-label="Tìm thí sinh trong phòng" className="w-full text-sm outline-none" value={search} onChange={e => setSearch(e.target.value)} placeholder="Tìm SBD, tên, SĐT, email…" />{search && <button type="button" onClick={() => setSearch('')} aria-label="Xóa tìm kiếm"><X size={14} /></button>}</label>
      {chip('all', 'Tất cả', counts.total, 'bg-[var(--ft-status-todo-bg)] text-[var(--ft-status-todo-text)]')}
      {chip('Có mặt', 'Có mặt', counts.present, 'bg-[var(--ft-status-done-bg)] text-[var(--ft-status-done-text)]')}
      {chip('Đến muộn', 'Muộn', counts.late, 'bg-[var(--ft-status-due-bg)] text-[var(--ft-status-due-text)]')}
      {chip('Vắng', 'Vắng', counts.absent, 'bg-[var(--ft-status-error-bg)] text-[var(--ft-status-error-text)]')}
      {chip('waiting', 'Chưa điểm danh', waiting, 'bg-[var(--ft-status-todo-bg)] text-[var(--ft-status-todo-text)]')}
      {hasLinks && chip('submitted', 'Đã nộp', submitted, 'bg-[var(--ft-status-done-bg)] text-[var(--ft-status-done-text)]')}
      {hasLinks && chip('notSubmitted', 'Chưa nộp', searched.filter(e => !e.submittedAt && e.attendance !== 'Vắng').length, 'bg-[var(--ft-status-todo-bg)] text-[var(--ft-status-todo-text)]')}
      {!query && roomWaiting > 0 && <button type="button" disabled={Boolean(bulk)} onClick={() => void markRestPresent()} className={`rounded-lg border px-3 py-1.5 text-sm font-bold transition ${bulkArmed ? 'border-[var(--ft-blue)] bg-[var(--ft-blue)] text-white' : 'border-[var(--ft-card-border)] bg-white text-[var(--ft-blue)] hover:bg-[var(--ft-status-doing-bg)]'}`}>{bulkArmed ? `Bấm lần nữa để đánh Có mặt ${roomWaiting} em` : `Có mặt tất cả ${roomWaiting} em chưa điểm danh`}</button>}
      {bulk && <span role="status" className="text-sm font-semibold text-slate-600">{bulk.done < bulk.total ? 'Đang lưu' : 'Đã lưu'} {bulk.done - bulk.failed}/{bulk.total}{bulk.failed ? ` · ${bulk.failed} em chưa lưu được, hãy bấm lại ở từng dòng` : ''}</span>}
    </div>
    <div className="p-3 sm:p-4">
      <div className="mb-1.5 hidden grid-cols-[1.5rem_minmax(0,1.3fr)_minmax(0,0.85fr)_auto_minmax(23rem,1.7fr)] gap-3 px-3 text-xs font-bold uppercase text-slate-500 lg:grid"><span>#</span><span>SBD · Thí sinh · Trường</span><span>Liên hệ</span><span className="w-[13.5rem]">Điểm danh</span><span>Link thi · Bài nộp · Ghi chú</span></div>
      <ol className="space-y-1.5">{filtered.map((e, i) => <RosterRow key={`${shift.id}:${e.code}`} index={i + 1} entry={e} api={api} onBegin={onBegin} onEnd={onEnd} onSaved={onEntrySaved} />)}</ol>
      {!filtered.length && <div className="p-8 text-center text-sm text-slate-500">
        <p>{query ? `Không có thí sinh nào khớp “${query}” trong phòng này.` : 'Không có thí sinh phù hợp.'}</p>
        {elsewhere.length > 0 && <div className="mx-auto mt-3 max-w-xl text-left"><p className="mb-1 font-semibold text-slate-700">Có ở phòng khác:</p><ul className="space-y-1">{elsewhere.map(hit => <li key={hit.key}><button type="button" onClick={hit.open} className="flex w-full items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-2 text-left hover:border-[var(--ft-blue)]"><span className="min-w-0 truncate"><b className="font-mono text-[var(--ft-navy)]">{hit.sbd}</b> {hit.name}</span><span className="shrink-0 text-xs font-semibold text-[var(--ft-blue)]">{hit.place} →</span></button></li>)}</ul></div>}
        {query && <button type="button" onClick={() => setSearch('')} className="mt-3 text-sm font-semibold text-[var(--ft-blue)] hover:underline">Xóa tìm kiếm</button>}
      </div>}
    </div>
  </>;
}

/** Turns the Meet links Khảo thí typed in the session tab into rooms and duties. Preview first. */
function RoomsFromLinksDialog({ token, sessionId, onClose, onDone }: { token: string; sessionId: string; onClose: () => void; onDone: (summary: string) => void }) {
  const [plans, setPlans] = useState<RoomPlan[] | null>(null), [chosen, setChosen] = useState<string[]>([]);
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const url = `/api/examination/sessions/${encodeURIComponent(sessionId)}/rooms-from-links`;
  useEffect(() => {
    let active = true;
    fetch(url, { headers: { Authorization: `Bearer ${token}` }, cache: 'no-store' })
      .then(async response => { const data = await response.json(); if (!response.ok) throw new Error(data.error || 'Chưa đọc được phân phòng.'); return data; })
      .then(data => { if (!active) return; setPlans(data.plans); setChosen(data.plans.filter(planPending).map((plan: RoomPlan) => `${plan.roundId}|${plan.occurrenceId}`)); })
      .catch(e => { if (active) setError(e instanceof Error ? e.message : 'Chưa đọc được phân phòng.'); });
    return () => { active = false; };
  }, [url, token]);
  const apply = async () => {
    setBusy(true); setError('');
    try {
      const response = await fetch(url, { method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ plans: chosen.map(key => { const [roundId, occurrenceId] = key.split('|'); return { roundId, occurrenceId }; }) }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Chưa tạo được phòng.');
      // Done: close and report on the page, so nothing invites a second click.
      onDone(`Đã tạo ${data.roomsCreated} phòng, xếp ${data.seated} thí sinh, mở ${data.shiftsCreated} ca coi thi.${data.backup ? ' Dữ liệu đã được sao lưu trước khi ghi.' : ''}${data.warnings?.length ? ` Lưu ý: ${data.warnings.join(' ')}` : ''}`);
      onClose();
    } catch (e) { setError(e instanceof Error ? e.message : 'Chưa tạo được phòng.'); }
    finally { setBusy(false); }
  };
  const date = (value: string) => { const m = value.match(/^(\d{4})-(\d{2})-(\d{2})$/); return m ? `${m[3]}/${m[2]}/${m[1]}` : value; };
  return <div className="fixed inset-0 z-[11000] grid place-items-center overflow-y-auto bg-slate-950/50 p-4">
    <div role="dialog" aria-modal="true" aria-labelledby="rooms-from-links-title" className="my-4 w-full max-w-3xl rounded-2xl bg-white p-5 shadow-xl">
      <div className="mb-2 flex justify-between gap-3"><h2 id="rooms-from-links-title" className="text-lg font-bold">Tạo phòng thi từ phân phòng trên Sheet</h2><button type="button" onClick={onClose} aria-label="Đóng"><X size={20} /></button></div>
      <p className="text-sm text-slate-600">Mỗi link phòng (cột "Địa điểm/Phòng thi") thành một phòng, đặt tên theo thứ tự SBD. Chỉ ghi việc xếp thí sinh vào phòng; ngày giờ, link, SBD và Sheet giữ nguyên. Mỗi phòng có sẵn ca coi thi và link cho giám thị ngoài.</p>
      {error && <p role="alert" className="mt-3 rounded-lg bg-[var(--ft-status-error-bg)] p-3 text-sm text-[var(--ft-status-error-text)]">{error}</p>}
      {plans && plans.length > 0 && !plans.some(planPending) && <p role="status" className="mt-3 rounded-lg bg-[var(--ft-status-done-bg)] p-3 text-sm text-[var(--ft-status-done-text)]">Các đợt dưới đây đã đủ phòng, đã xếp đủ thí sinh và đã có ca coi thi. Không cần tạo thêm.</p>}
      {!plans && !error && <p className="py-8 text-center text-sm text-slate-500">Đang đọc phân phòng…</p>}
      {plans && !plans.length && <p className="py-8 text-center text-sm text-slate-500">Chưa có thí sinh nào có link phòng trong kỳ này.</p>}
      <div className="mt-4 space-y-4">{(plans || []).map(plan => {
        const key = `${plan.roundId}|${plan.occurrenceId}`;
        return <section key={key} className="rounded-xl border border-slate-200 p-3">
          <label className="flex items-center gap-2 font-bold text-[var(--ft-navy)]">{planPending(plan) ? <input type="checkbox" checked={chosen.includes(key)} onChange={e => setChosen(e.target.checked ? [...chosen, key] : chosen.filter(item => item !== key))} /> : <CheckCircle2 size={16} className="text-[var(--ft-status-done-text)]" />}{plan.roundName}{plan.occurrenceLabel ? ` · ${plan.occurrenceLabel}` : ''} · {date(plan.date) || 'chưa có ngày'} · {plan.time || 'chưa có giờ'}{!planPending(plan) && <span className="ml-1 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-bold text-[var(--ft-status-done-text)]">Đã xong</span>}</label>
          {!plan.startsAt && <p className="mt-1 text-xs text-[var(--ft-status-due-text)]">Chưa đọc được ngày giờ thi nên sẽ chưa tạo ca coi thi cho đợt này.</p>}
          {plan.unresolved > 0 && <p className="mt-1 text-xs text-[var(--ft-status-due-text)]">{plan.unresolved} thí sinh có link nhưng chưa rõ thuộc đợt nào: chưa xếp.</p>}
          <table className="mt-2 w-full text-left text-sm"><thead className="text-xs uppercase text-slate-500"><tr><th className="py-1">Phòng</th><th>Link</th><th>Thí sinh</th><th>Ghi chú</th></tr></thead><tbody>{plan.rooms.map(room => <tr key={room.key} className="border-t border-slate-100"><td className="py-1.5 font-semibold">{room.label}{room.existingRoomId ? ' (đã có)' : ''}</td><td className="max-w-56 truncate text-xs text-slate-600">{room.link}</td><td>{room.candidates}</td><td className="text-xs text-slate-500">từ SBD {room.firstSbd}{room.missingDate ? ` · ${room.missingDate} em thiếu ngày thi trên Sheet` : ''}{room.moving ? ` · ${room.moving} em chuyển từ phòng khác` : ''}{room.alreadySeated === room.candidates ? ' · đã xếp đủ' : ''}{room.existingRoomId && !room.hasShift ? ' · chưa có ca coi thi' : ''}</td></tr>)}</tbody></table>
        </section>;
      })}</div>
      <div className="mt-5 flex justify-end gap-2"><button type="button" onClick={onClose} className="rounded-lg border px-4 py-2 font-bold">Đóng</button>{(plans || []).some(planPending) && <button type="button" disabled={busy || !chosen.length} onClick={() => void apply()} className="rounded-lg bg-[var(--ft-navy)] px-4 py-2 font-bold text-white disabled:opacity-50">{busy ? 'Đang tạo…' : 'Tạo phòng & ca coi thi'}</button>}</div>
    </div>
  </div>;
}

export default function InvigilationWorkspace({ token, userName, onBack, embedded = false, sessions = [] }: { token: string; userName: string; onBack?: () => void; embedded?: boolean; sessions?: SessionOption[] }) {
  const [sessionId, setSessionId] = useState(() => decodeURIComponent(window.location.pathname.split('/')[3] || ''));
  const initialShift = new URLSearchParams(window.location.search).get('shift') || '';
  const [shifts, setShifts] = useState<Shift[]>([]), [staff, setStaff] = useState<Employee[]>([]), [rooms, setRooms] = useState<Room[]>([]);
  const [canManage, setCanManage] = useState(false), [loading, setLoading] = useState(true), [error, setError] = useState('');
  const [selectedId, setSelectedId] = useState(initialShift);
  const [form, setForm] = useState<Form | null>(null), [configSaving, setConfigSaving] = useState(false);
  const [roomsDialog, setRoomsDialog] = useState(false), [notifyDialog, setNotifyDialog] = useState(false), [copied, setCopied] = useState(''), [notice, setNotice] = useState('');
  const sequence = useRef(0), edits = useRef(0);
  const load = useCallback(async () => {
    if (edits.current) return;
    const serial = ++sequence.current;
    try {
      const response = await fetch(`/api/examination/invigilation/shifts${sessionId ? `?sessionId=${encodeURIComponent(sessionId)}` : ''}`, { headers: { Authorization: `Bearer ${token}` }, cache: 'no-store' });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Chưa tải được ca thi.');
      if (serial !== sequence.current) return;
      setShifts(data.shifts); setStaff(data.staff); setRooms(data.rooms || []); setCanManage(data.canManage); setError('');
    } catch (e) { if (serial === sequence.current) setError(e instanceof Error ? e.message : 'Chưa tải được ca thi.'); }
    finally { if (serial === sequence.current) setLoading(false); }
  }, [token, sessionId]);
  useEffect(() => { void load(); const poll = setInterval(() => { if (document.visibilityState === 'visible') void load(); }, 60_000); window.addEventListener('focus', load); return () => { clearInterval(poll); window.removeEventListener('focus', load); sequence.current++; }; }, [load]);
  const chooseSession = (id: string) => {
    setSessionId(id); setSelectedId(''); setLoading(true);
    window.history.replaceState(null, '', `/examination/invigilation${id ? `/${encodeURIComponent(id)}` : ''}`);
  };
  // "Gửi thông tin cho giám thị" also works on the "Các ca sắp tới" view: use the
  // only session on screen, or the session of the room being viewed.
  const sessionIds = new Set(shifts.map(s => s.sessionId));
  const notifySessionId = sessionId || (sessionIds.size === 1 ? shifts[0].sessionId : '');
  // Shifts of the same time slot form one "ca"; its rooms sit side by side.
  const groupKey = (s: Shift) => `${s.sessionId}|${s.startsAt}|${s.label}`;
  const groups = useMemo(() => {
    const map = new Map<string, Shift[]>();
    shifts.forEach(s => map.set(groupKey(s), [...(map.get(groupKey(s)) || []), s]));
    return [...map.values()].map(list => list.sort((a, b) => a.roomNumber.localeCompare(b.roomNumber, 'vi', { numeric: true })))
      .sort((a, b) => a[0].startsAt.localeCompare(b[0].startsAt));
  }, [shifts]);
  // One ca at a time: the one running now or the next one, unless the manager picks another or "Tất cả".
  const [caChoice, setCaChoice] = useState('');
  const currentCa = useMemo(() => {
    const now = Date.now();
    const next = groups.find(g => new Date(g[0].endsAt).getTime() > now) || groups[groups.length - 1];
    return next ? groupKey(next[0]) : '';
  }, [groups]);
  const caKey = caChoice || (initialShift && shifts.find(s => s.id === initialShift) ? groupKey(shifts.find(s => s.id === initialShift) as Shift) : currentCa);
  const shownGroups = caKey === 'all' ? groups : groups.filter(g => groupKey(g[0]) === caKey);
  const shown = shownGroups.flat();
  const selected = shown.find(s => s.id === selectedId) || shown[0] || shifts.find(s => s.id === selectedId) || shifts[0];
  // Find a candidate in any room of the session.
  const [globalQuery, setGlobalQuery] = useState(''), [focus, setFocus] = useState('');
  const findAll = useCallback((text: string) => {
    const query = text.trim();
    if (query.length < 2) return [];
    const hits = shifts.flatMap(s => s.roster.filter(e => entryMatches(e, query)).map(e => ({ shift: s, entry: e })));
    // Gõ trọn họ tên: người trùng đúng họ tên lên đầu.
    return hits.sort((a, b) => Number(sameFullName(b.entry.name, query)) - Number(sameFullName(a.entry.name, query)));
  }, [shifts]);
  const matches = useMemo(() => findAll(globalQuery).slice(0, 12), [findAll, globalQuery]);
  const rosterPanel = useRef<HTMLElement>(null);
  const jumpTo = (shift: Shift, entry: Entry) => {
    setCaChoice(groupKey(shift)); setSelectedId(shift.id); setFocus(entry.code); setGlobalQuery('');
    const smooth = !window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    window.setTimeout(() => rosterPanel.current?.scrollIntoView({ behavior: smooth ? 'smooth' : 'auto', block: 'start' }), 80);
  };
  const edit = (shift: Shift) => setForm({ id: shift.id, revision: shift.revision, examRoomId: shift.examRoomId || '', label: shift.label, roundName: shift.roundName, occurrenceId: shift.occurrenceId, roomNumber: shift.roomNumber, startsAt: localInput(shift.startsAt), endsAt: localInput(shift.endsAt), roomLink: shift.roomLink, invigilatorEmails: shift.invigilators.map(u => u.email), enabled: shift.enabled, guestName: shift.guestName || '', guestEmail: shift.guestEmail || '' });
  const saveConfig = async (event: React.FormEvent) => {
    event.preventDefault(); if (!form) return; setConfigSaving(true); setError('');
    try {
      const response = await fetch(`/api/examination/invigilation/shifts${form.id ? `/${form.id}` : ''}`, {
        method: form.id ? 'PATCH' : 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...form, sessionId, startsAt: `${form.startsAt}:00+07:00`, endsAt: `${form.endsAt}:00+07:00` }),
      });
      const data = await response.json(); if (!response.ok) throw new Error(data.error || 'Chưa lưu được lịch.');
      setSelectedId(data.id); setForm(null); void load(); window.dispatchEvent(new Event('ft-exam-duties-changed'));
    } catch (e) { setError(e instanceof Error ? e.message : 'Chưa lưu được lịch.'); }
    finally { setConfigSaving(false); }
  };
  const fullGuestUrl = (shift: Shift) => (shift.guestUrl ? `${window.location.origin}${shift.guestUrl}` : '');
  const guestAction = async (shift: Shift, action: 'create' | 'rotate' | 'revoke') => {
    setError('');
    try {
      const response = await fetch(`/api/examination/invigilation/shifts/${shift.id}/guest-link`, { method: 'POST', headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' }, body: JSON.stringify({ action }) });
      const data = await response.json(); if (!response.ok) throw new Error(data.error || 'Chưa đổi được link.');
      setShifts(prev => prev.map(s => s.id === shift.id ? { ...s, guestUrl: data.guestUrl } : s));
    } catch (e) { setError(e instanceof Error ? e.message : 'Chưa đổi được link.'); }
  };
  const copyGuestUrl = async (shift: Shift) => {
    try { await navigator.clipboard.writeText(fullGuestUrl(shift)); setCopied(shift.id); window.setTimeout(() => setCopied(''), 2000); } catch { setCopied(''); }
  };
  const onEntrySaved = (entry: Entry) => setShifts(prev => prev.map(s => s.id === selected?.id ? { ...s, roster: s.roster.map(item => item.code === entry.code ? { ...item, ...entry } : item) } : s));

  return <div className={embedded ? 'space-y-5' : 'min-h-dvh bg-[var(--ft-page-bg)] p-4 text-[var(--ft-text-main)] sm:p-6'}>
    <div className={embedded ? 'space-y-5' : 'mx-auto max-w-7xl space-y-5'}>
      <header className="flex flex-wrap items-end justify-between gap-3">
        <div>
          {!embedded && onBack && <button type="button" onClick={onBack} className="mb-2 flex items-center gap-1 text-sm font-semibold text-slate-600"><ArrowLeft size={16} />Workspace</button>}
          <h1 className="text-2xl font-extrabold text-[var(--ft-navy)]">Coi thi</h1>
          <p className="mt-1 text-sm text-slate-500">{canManage ? 'Tất cả phòng thi' : `Phòng được phân công cho ${userName}`} · giờ Việt Nam · danh sách lấy trực tiếp từ phân phòng của Khảo thí</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {canManage && sessions.length > 0 && <select aria-label="Chọn kỳ thi" className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm font-semibold" value={sessionId} onChange={e => chooseSession(e.target.value)}><option value="">Các ca sắp tới</option>{sessions.map(s => <option key={s.id} value={s.id}>{s.code} · {s.name}</option>)}</select>}
          <button type="button" onClick={() => void load()} className="flex items-center gap-2 rounded-lg border bg-white px-3 py-2 text-sm font-bold"><RefreshCw size={15} />Tải lại</button>
          {canManage && selected && <button type="button" onClick={() => window.dispatchEvent(new CustomEvent('ft-exam-reminder-preview', { detail: selected }))} className="flex items-center gap-2 rounded-lg border bg-white px-3 py-2 text-sm font-bold"><BellRing size={15} />Thử nhắc ca</button>}
          {canManage && (notifySessionId || selected?.sessionId) && shifts.length > 0 && <button type="button" onClick={() => setNotifyDialog(true)} className="flex items-center gap-1 rounded-lg border bg-white px-3 py-2 text-sm font-bold"><Send size={15} />Gửi thông tin cho giám thị</button>}
          {canManage && sessionId && <button type="button" onClick={() => setRoomsDialog(true)} className="flex items-center gap-1 rounded-lg border bg-white px-3 py-2 text-sm font-bold"><DoorOpen size={15} />Tạo phòng từ link Meet</button>}
          {canManage && sessionId && <button type="button" onClick={() => setForm({ examRoomId: '', label: '', roundName: '', occurrenceId: '', roomNumber: '', startsAt: '', endsAt: '', roomLink: '', invigilatorEmails: [], enabled: true, guestName: '', guestEmail: '' })} className="flex items-center gap-1 rounded-lg bg-[var(--ft-navy)] px-3 py-2 text-sm font-bold text-white"><Plus size={15} />Thêm ca/phòng</button>}
        </div>
      </header>
      {error && <p role="alert" className="rounded-xl border border-[#F4C7C3] bg-[var(--ft-status-error-bg)] text-[var(--ft-status-error-text)] p-3 text-sm">{error}</p>}
      {notice && <p role="status" className="flex items-start justify-between gap-3 rounded-xl border border-[#BFE3CF] bg-[var(--ft-status-done-bg)] text-[var(--ft-status-done-text)] p-3 text-sm"><span>{notice}</span><button type="button" onClick={() => setNotice('')} aria-label="Ẩn thông báo"><X size={16} /></button></p>}
      {canManage && sessionId && <RoomSheetBar key={sessionId} token={token} sessionId={sessionId} />}
      {loading && <p className="py-12 text-center text-slate-500">Đang tải ca thi…</p>}
      {!loading && !shifts.length && <p className="rounded-2xl border bg-white p-8 text-center text-slate-500">{canManage ? 'Chưa có ca coi thi nào trong thời gian này.' : 'Bạn chưa được phân công ca coi thi nào.'}</p>}

      {groups.length > 0 && <div className="flex flex-wrap items-center gap-2 rounded-2xl border border-slate-200 bg-white p-3">
        <span className="text-sm font-bold text-slate-600">Ca thi:</span>
        {groups.map(g => { const key = groupKey(g[0]); const active = caKey === key; return <button key={key} type="button" aria-pressed={active} onClick={() => { setCaChoice(key); setFocus(''); }} className={`rounded-lg border px-3 py-1.5 text-sm font-bold ${active ? 'border-[var(--ft-blue)] bg-[var(--ft-status-doing-bg)] text-[var(--ft-status-doing-text)] ring-1 ring-[var(--ft-blue)]' : 'border-[var(--ft-card-border)] bg-white text-[var(--ft-text-sub)] hover:border-[var(--ft-blue)]'}`}>{g[0].competitionCode} · {g[0].label} · {dutyTime(g[0].startsAt)} {dutyDate(g[0].startsAt)}{key === currentCa && <span className={`ml-1.5 rounded px-1.5 py-0.5 text-[11px] ${'bg-[var(--ft-status-done-bg)] text-[var(--ft-status-done-text)]'}`}>{new Date(g[0].startsAt).getTime() <= Date.now() ? 'đang thi' : 'sắp tới'}</span>}</button>; })}
        {groups.length > 1 && <button type="button" aria-pressed={caKey === 'all'} onClick={() => setCaChoice('all')} className={`rounded-lg border px-3 py-1.5 text-sm font-bold ${caKey === 'all' ? 'border-[var(--ft-blue)] bg-[var(--ft-status-doing-bg)] text-[var(--ft-status-doing-text)] ring-1 ring-[var(--ft-blue)]' : 'border-[var(--ft-card-border)] bg-white text-[var(--ft-text-sub)] hover:border-[var(--ft-blue)]'}`}>Tất cả ca</button>}
        <div className="relative ml-auto w-full md:w-[28rem]">
          <label className="flex items-center gap-2 rounded-lg border-2 border-slate-300 bg-white px-3 py-1.5 focus-within:border-[var(--ft-navy)]"><Search size={16} className="text-slate-500" /><input aria-label="Tìm thí sinh ở mọi phòng" className="w-full text-sm outline-none" value={globalQuery} onChange={e => setGlobalQuery(e.target.value)} placeholder="Tìm thí sinh ở mọi phòng…" />{globalQuery && <button type="button" onClick={() => setGlobalQuery('')} aria-label="Xóa tìm kiếm"><X size={14} /></button>}</label>
          {globalQuery.trim().length >= 2 && <ul className="absolute right-0 z-20 mt-1 max-h-80 w-full overflow-auto rounded-xl border border-slate-200 bg-white p-1 shadow-lg">
            {matches.map(({ shift: s, entry: e }) => <li key={`${s.id}:${e.code}`}><button type="button" onClick={() => jumpTo(s, e)} className="flex w-full items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-left text-sm hover:bg-slate-100"><span className="min-w-0 truncate"><b className="font-mono text-[var(--ft-navy)]">{e.sbd}</b> {e.name}</span><span className="shrink-0 text-xs text-slate-500">{s.label} · {roomTitle(s.roomNumber)}</span></button></li>)}
            {!matches.length && <li className="px-2 py-2 text-sm text-slate-500">Không thấy thí sinh nào.</li>}
          </ul>}
        </div>
      </div>}

      {shownGroups.map(group => <section key={group[0].id} aria-label={group[0].label} className="rounded-2xl border border-slate-200 bg-white p-4">
        <p className="text-sm font-extrabold text-[var(--ft-navy)]">{group[0].competitionCode} · {group[0].label} <span className="font-semibold text-slate-500">· {dutyTime(group[0].startsAt)}–{dutyTime(group[0].endsAt)} · {dutyDate(group[0].startsAt)}</span></p>
        <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">{group.map(s => {
          const here = s.roster.filter(present).length;
          const active = selected?.id === s.id;
          return <button key={s.id} type="button" onClick={() => { setSelectedId(s.id); setFocus(''); }} className={`rounded-xl border p-3 text-left transition ${active ? 'border-[var(--ft-blue)] bg-[var(--ft-status-doing-bg)] ring-1 ring-[var(--ft-blue)]' : 'border-[var(--ft-card-border)] bg-white hover:border-[var(--ft-blue)]'}`}>
            <div className="flex items-baseline justify-between gap-2"><strong className="text-[var(--ft-navy)]">{roomTitle(s.roomNumber)}</strong><span className="text-xs font-semibold text-[var(--ft-text-sub)]">{here}/{s.roster.length} có mặt</span></div>
            <div className={`mt-2 h-1.5 overflow-hidden rounded-full bg-[var(--ft-card-border)]`}><div className="h-full bg-[var(--ft-blue)]" style={{ width: `${s.roster.length ? (here / s.roster.length) * 100 : 0}%` }} /></div>
            <p className="mt-2 truncate text-xs text-[var(--ft-text-sub)]">{[...s.invigilators.map(u => u.name), ...(s.guestName ? [`${s.guestName} (ngoài)`] : [])].join(', ') || 'Chưa phân công giám thị'}{!s.enabled && ' · Đã tắt'}</p>
            {s.guestUrl && s.guestEmail && <p className={`mt-1 text-xs font-semibold ${s.guestOpenedAt ? 'text-[var(--ft-status-done-text)]' : 'text-[var(--ft-status-due-text)]'}`}>{s.guestOpenedAt ? `Giám thị đã mở link ${openedTime(s.guestOpenedAt)}` : 'Giám thị chưa mở link'}</p>}
          </button>;
        })}</div>
      </section>)}

      {selected && <section ref={rosterPanel} className="scroll-mt-4 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b p-4">
          <div><h2 className="text-lg font-extrabold text-[var(--ft-navy)]">{selected.competitionCode} · {selected.label} · {roomTitle(selected.roomNumber)}</h2><p className="mt-1 text-sm text-slate-500">{selected.roundName} · {dutyTime(selected.startsAt)}–{dutyTime(selected.endsAt)} {dutyDate(selected.startsAt)} · Giám thị: {[...selected.invigilators.map(u => u.name), ...(selected.guestName ? [`${selected.guestName} (giám thị ngoài)`] : [])].join(', ') || 'chưa phân công'}</p></div>
          <div className="flex flex-wrap gap-2">{selected.roomLink && <a href={selected.roomLink} target="_blank" rel="noreferrer" className="flex items-center gap-1 rounded-lg bg-[var(--ft-blue)] px-3 py-2 text-sm font-bold text-white hover:bg-[var(--ft-blue-hover)]"><ExternalLink size={15} />Vào phòng thi</a>}{canManage && <button type="button" onClick={() => edit(selected)} className="flex items-center gap-1 rounded-lg border px-3 py-2 text-sm font-bold"><Settings2 size={15} />Lịch & giám thị</button>}</div>
        </div>
        {canManage && selected.examRoomId && <div className="flex flex-wrap items-center gap-2 border-b bg-slate-50 px-4 py-3 text-sm">
          <Link2 size={15} className="text-slate-500" /><span className="font-bold text-slate-700">Link giám thị ngoài{selected.guestEmail ? ` (${selected.guestName} · ${selected.guestEmail})` : ''}:</span>
          {selected.guestUrl ? <>
            <input readOnly aria-label="Link giám thị ngoài" value={fullGuestUrl(selected)} onFocus={e => e.currentTarget.select()} className="min-w-0 flex-1 rounded-lg border border-slate-200 bg-white px-2 py-1.5 font-mono text-xs" />
            <button type="button" onClick={() => void copyGuestUrl(selected)} className="flex items-center gap-1 rounded-lg bg-[var(--ft-navy)] px-3 py-1.5 font-bold text-white"><Copy size={14} />{copied === selected.id ? 'Đã chép' : 'Sao chép'}</button>
            <button type="button" onClick={() => void guestAction(selected, 'rotate')} className="rounded-lg border px-3 py-1.5 font-bold">Đổi link</button>
            <button type="button" onClick={() => void guestAction(selected, 'revoke')} className="rounded-lg border border-[#F4C7C3] px-3 py-1.5 font-bold text-[var(--ft-status-error-text)]">Thu hồi</button>
          </> : <button type="button" onClick={() => void guestAction(selected, 'create')} className="rounded-lg border px-3 py-1.5 font-bold">Tạo link</button>}
          {selected.guestUrl && selected.guestEmail && <span className={`w-full text-xs font-semibold ${selected.guestOpenedAt ? 'text-[var(--ft-status-done-text)]' : 'text-[var(--ft-status-due-text)]'}`}>{selected.guestOpenedAt ? `Giám thị mở link lần đầu ${openedTime(selected.guestOpenedAt)}${selected.guestSeenAt ? `, gần nhất ${openedTime(selected.guestSeenAt)}` : ''}.` : 'Giám thị chưa mở link.'}</span>}
          {selected.guestUrl && !selected.guestEmail && <span className="w-full text-xs text-[var(--ft-status-due-text)]">Chưa gắn email giám thị: ai có link cũng mở được. Bấm "Lịch & giám thị" để nhập tên và email.</span>}
        </div>}
        {selected.pendingSheetCount > 0 && <p className="border-b bg-blue-50 px-4 py-2 text-sm text-blue-800">{selected.pendingSheetCount} thí sinh đã lưu trên web, đang ghi sang Sheet phân phòng.{selected.sheetError && ' Một số dòng chưa ghi được; hệ thống tự thử lại riêng các dòng đó.'}</p>}
        <RosterBoard key={`${selected.id}:${focus}`} initialSearch={focus} shift={selected} findElsewhere={text => findAll(text).filter(hit => hit.shift.id !== selected.id).slice(0, 6).map(hit => ({ key: `${hit.shift.id}:${hit.entry.code}`, name: hit.entry.name, sbd: hit.entry.sbd, place: `${hit.shift.label} · ${roomTitle(hit.shift.roomNumber)}`, open: () => jumpTo(hit.shift, hit.entry) }))} api={{ url: code => `/api/examination/invigilation/shifts/${selected.id}/roster/${encodeURIComponent(code)}`, headers: { Authorization: `Bearer ${token}` } }} onEntrySaved={onEntrySaved} onBegin={() => { edits.current++; sequence.current++; }} onEnd={() => { edits.current--; if (!edits.current) window.setTimeout(() => { if (!edits.current) void load(); }, 1500); }} />
      </section>}

      {form && <div className="fixed inset-0 z-[11000] grid place-items-center overflow-y-auto bg-slate-950/50 p-4"><form onSubmit={saveConfig} role="dialog" aria-modal="true" aria-labelledby="duty-config-title" className="my-4 w-full max-w-2xl rounded-2xl bg-white p-5 shadow-xl"><div className="mb-4 flex justify-between"><h2 id="duty-config-title" className="text-lg font-bold">Lịch ca & phân công giám thị</h2><button type="button" onClick={() => setForm(null)} aria-label="Đóng"><X size={20} /></button></div><div className="grid gap-3 sm:grid-cols-2"><label className="text-sm font-semibold sm:col-span-2">Phòng thi trong Khảo thí<select className={`${inputClass} mt-1`} value={form.examRoomId} onChange={e => { const room = rooms.find(r => r.id === e.target.value); setForm(room ? { ...form, examRoomId: room.id, roundName: room.roundName, occurrenceId: room.occurrenceId, roomNumber: room.roomNumber, roomLink: form.roomLink || room.link } : { ...form, examRoomId: '' }); }}><option value="">Không gắn phòng (nhập tay)</option>{rooms.map(r => <option key={r.id} value={r.id}>{r.roundName} · {r.label} · {r.candidateCount} thí sinh</option>)}</select><span className="mt-1 block text-xs font-normal text-slate-500">Gắn phòng thì danh sách thí sinh lấy trực tiếp từ phân phòng của Khảo thí; điểm danh và điểm ghi vào kết quả vòng thi.</span></label>{([['roundName', 'Vòng thi'], ['label', 'Tên ca'], ['occurrenceId', 'Mã ca/vòng'], ['roomNumber', 'Phòng thi']] as const).map(([key, label]) => <label key={key} className="text-sm font-semibold">{label}<input required disabled={Boolean(form.examRoomId) && key !== 'label'} className={`${inputClass} mt-1 disabled:bg-slate-100`} value={form[key]} onChange={e => setForm({ ...form, [key]: e.target.value })} /></label>)}<label className="text-sm font-semibold">Bắt đầu<input required type="datetime-local" className={`${inputClass} mt-1`} value={form.startsAt} onChange={e => setForm({ ...form, startsAt: e.target.value })} /></label><label className="text-sm font-semibold">Kết thúc<input required type="datetime-local" className={`${inputClass} mt-1`} value={form.endsAt} onChange={e => setForm({ ...form, endsAt: e.target.value })} /></label><label className="text-sm font-semibold sm:col-span-2">Link phòng thi<input type="url" className={`${inputClass} mt-1`} value={form.roomLink} onChange={e => setForm({ ...form, roomLink: e.target.value })} placeholder="Có thể để trống" /></label><fieldset className="sm:col-span-2"><legend className="mb-2 text-sm font-bold">Giám thị</legend><div className="grid max-h-48 gap-2 overflow-auto rounded-xl border p-3 sm:grid-cols-2">{staff.map(u => <label key={u.email} className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.invigilatorEmails.includes(u.email)} onChange={e => setForm({ ...form, invigilatorEmails: e.target.checked ? [...form.invigilatorEmails, u.email] : form.invigilatorEmails.filter(email => email !== u.email) })} />{u.name}</label>)}</div></fieldset><fieldset className="grid gap-3 rounded-xl border p-3 sm:col-span-2 sm:grid-cols-2"><legend className="px-1 text-sm font-bold">Giám thị ngoài (không có tài khoản)</legend><label className="text-sm font-semibold">Họ tên<input className={`${inputClass} mt-1`} value={form.guestName} onChange={e => setForm({ ...form, guestName: e.target.value })} placeholder="Ví dụ: Lê Thu Hà" /></label><label className="text-sm font-semibold">Email<input type="email" className={`${inputClass} mt-1`} value={form.guestEmail} onChange={e => setForm({ ...form, guestEmail: e.target.value })} placeholder="email@gmail.com" /></label><span className="text-xs text-slate-500 sm:col-span-2">Có email thì hệ thống tạo link riêng cho phòng; giám thị phải nhập đúng email này mới mở được.</span></fieldset><label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={form.enabled} onChange={e => setForm({ ...form, enabled: e.target.checked })} />Bật ca thi và nhắc trước 15 phút</label></div>{error && <p className="mt-3 text-sm text-[var(--ft-status-error-text)]">{error}</p>}<button disabled={configSaving} type="submit" className="mt-5 rounded-lg bg-[var(--ft-navy)] px-5 py-3 font-bold text-white">{configSaving ? 'Đang lưu…' : 'Lưu lịch & phân công'}</button></form></div>}
      {notifyDialog && (notifySessionId || selected?.sessionId) && <NotifyDialog token={token} sessionId={notifySessionId || selected?.sessionId || ''} onClose={() => setNotifyDialog(false)} onDone={summary => { setNotice(summary); void load(); }} />}
      {roomsDialog && sessionId && <RoomsFromLinksDialog token={token} sessionId={sessionId} onClose={() => setRoomsDialog(false)} onDone={summary => { setNotice(summary); void load(); }} />}
    </div>
  </div>;
}
