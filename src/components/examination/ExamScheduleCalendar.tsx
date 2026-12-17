import { useMemo, useRef, useState, type DragEvent } from 'react';
import { CalendarDays, ChevronLeft, ChevronRight, Clock3, MapPin } from 'lucide-react';
import type { ExaminationSession } from './types';
import { competitionIdentity } from './competitionIdentity';
import { sessionDisplayName } from './ui';
import { appDialog } from '../AppDialog';
import { SPECIAL_DAY_KIND_LABEL, specialDayMap, type SpecialDay } from '../../lib/vnSpecialDays';

/* Lịch thi Khảo thí (chốt 08/12/2026): lịch tháng như Đào tạo số, mỗi ngày hiện các lịch thi.
   Một lịch thi = một vòng có ngày thi, hoặc một đợt của vòng chia nhiều đợt (FIMO, FIEO).
   Dải 12 tháng của năm học cho biết tháng nào có bao nhiêu lịch thi.
   Chốt 17/12/2026: lịch hiện ngày lễ quốc gia và mốc chung của ngành giáo dục (vnSpecialDays.ts)
   để chọn ngày tổ chức, tuyển sinh; đổi ngày thi vào ngày đặc biệt thì hộp xác nhận nhắc. */

export type ExamEvent = {
  key: string;
  date: string;
  sessionId: string;
  roundId: string;
  code: string;
  session: string;
  round: string;
  batch: string;
  time: string;
  mode: string;
  location: string;
};

const WEEKDAYS = ['T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN'];
const SHORT_WEEKDAYS = ['CN', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7'];
const WEEKDAY_NAMES = ['Chủ nhật', 'Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy'];
const pad = (value: number) => String(value).padStart(2, '0');
const keyOf = (value: Date) => `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}`;
const monthKey = (year: number, month: number) => `${year}-${pad(month + 1)}`;
const asDate = (value: string) => new Date(`${value}T12:00:00`);
const shortDate = (value: string) => `${value.slice(8, 10)}/${value.slice(5, 7)}`;
const SPECIAL_TONE: Record<SpecialDay['kind'], string> = {
  holiday: 'text-rose-600',
  observance: 'text-fuchsia-700',
  school: 'text-emerald-700',
};
const specialNames = (list: SpecialDay[]) => list.map(item => item.name).join(' · ');

/** Ngày ISO hoặc dd/mm/yyyy → YYYY-MM-DD; ngày không đủ (chỉ tháng/năm, "dự kiến") bỏ qua. */
export function isoDate(value?: string) {
  const text = String(value || '').trim();
  const iso = text.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (iso) return `${iso[1]}-${iso[2]}-${iso[3]}`;
  const vn = text.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
  return vn ? `${vn[3]}-${pad(Number(vn[2]))}-${pad(Number(vn[1]))}` : '';
}

export function examEvents(sessions: ExaminationSession[]): ExamEvent[] {
  const events: ExamEvent[] = [];
  for (const session of sessions) {
    const before = events.length;
    const label = sessionDisplayName(session);
    const add = (date: string, round: string, batch = '', extra: { time?: string; mode?: string; location?: string } = {}, roundId = '') => {
      if (!date) return;
      events.push({ key: `${session.id}:${roundId || round}:${date}`, date, sessionId: session.id, roundId, code: session.code, session: label, round, batch, time: extra.time || '', mode: extra.mode || '', location: extra.location || '' });
    };
    for (const round of session.rounds || []) {
      const name = round.name || round.label || 'Vòng thi';
      const slots = (round.slots || []).map(slot => ({ slot, date: isoDate(slot.date) })).filter(item => item.date).sort((a, b) => a.date.localeCompare(b.date));
      if (slots.length) {
        // Các ca cùng ngày là một đợt thi: gộp thành một lịch, ghi giờ từng ca.
        const days = [...new Set(slots.map(item => item.date))];
        days.forEach((date, index) => {
          const same = slots.filter(item => item.date === date).map(item => item.slot);
          const time = same.map(slot => slot.time).filter(Boolean).join(', ');
          const mode = [...new Set(same.map(slot => slot.mode).filter(Boolean))].join(', ');
          const location = [...new Set(same.map(slot => slot.location).filter(Boolean))].join(', ');
          const batch = days.length > 1 ? `Đợt ${index + 1}` : '';
          add(date, name, batch, { time, mode, location }, round.id);
        });
      } else {
        add(isoDate(round.date), name, '', {}, round.id);
      }
    }
    // Kỳ cũ chưa cấu hình vòng: dùng ngày vòng quốc gia/quốc tế ghi ở thông tin kỳ.
    if (events.length === before) {
      add(isoDate(session.nationalDate), 'Vòng Quốc gia', '', {}, 'legacy-national');
      add(isoDate(session.internationalDate), 'Vòng Quốc tế', '', {}, 'legacy-international');
    }
  }
  return events.sort((a, b) => a.date.localeCompare(b.date) || a.code.localeCompare(b.code));
}

/** Năm học bắt đầu từ tháng 8: tháng 8/2026 – tháng 7/2027 là năm học 2026-2027. */
const academicStart = (value: Date) => value.getMonth() >= 7 ? value.getFullYear() : value.getFullYear() - 1;

type CalendarProps = {
  sessions: ExaminationSession[];
  onOpenSession: (sessionId: string) => void;
  onMove?: (event: ExamEvent, date: string) => Promise<void>;
};

function EventChip({ event, onOpen, onDragStart, onDragEnd, moving }: {
  event: ExamEvent;
  onOpen: () => void;
  onDragStart?: (event: DragEvent<HTMLButtonElement>) => void;
  onDragEnd: () => void;
  moving: boolean;
}) {
  const identity = competitionIdentity(event.code);
  const title = [event.code, event.round, event.batch, event.time].filter(Boolean).join(' · ');
  return <button type="button" onClick={onOpen} draggable={Boolean(onDragStart)} onDragStart={onDragStart} onDragEnd={onDragEnd}
    title={`${title}\n${event.session}`}
    className={`block w-full truncate rounded-md border-l-[3px] px-1.5 py-1 text-left text-[11px] font-semibold leading-4 hover:brightness-95 focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 ${onDragStart ? 'cursor-grab active:cursor-grabbing' : ''} ${moving ? 'opacity-50' : ''}`}
    style={{ borderLeftColor: identity.accent, background: identity.tint, color: identity.accent }}>
    <b>{event.code}</b><span className="font-medium text-slate-700"> · {event.batch || event.round}</span>
  </button>;
}

export default function ExamScheduleCalendar({ sessions, onOpenSession, onMove }: CalendarProps) {
  const events = useMemo(() => examEvents(sessions), [sessions]);
  const [cursor, setCursor] = useState(() => { const now = new Date(); return new Date(now.getFullYear(), now.getMonth(), 1); });
  const [hidden, setHidden] = useState<string[]>([]);
  const [picked, setPicked] = useState('');
  const [moving, setMoving] = useState<ExamEvent | null>(null);
  const [dropDate, setDropDate] = useState('');
  const [saving, setSaving] = useState(false);
  const movingRef = useRef<ExamEvent | null>(null);
  const draggedRef = useRef(false);
  const agendaHeading = useRef<HTMLHeadingElement>(null);
  const today = keyOf(new Date());
  const specials = useMemo(() => specialDayMap([cursor.getFullYear() - 1, cursor.getFullYear(), cursor.getFullYear() + 1]), [cursor]);

  const codes = useMemo(() => [...new Set(events.map(item => item.code))].sort(), [events]);
  const shown = events.filter(item => !hidden.includes(item.code));
  const byDay = useMemo(() => {
    const map = new Map<string, ExamEvent[]>();
    shown.forEach(item => map.set(item.date, [...(map.get(item.date) || []), item]));
    return map;
  }, [shown]);

  const startYear = academicStart(cursor);
  const months = Array.from({ length: 12 }, (_, index) => new Date(startYear, 7 + index, 1));
  const countIn = (value: Date) => shown.filter(item => item.date.startsWith(monthKey(value.getFullYear(), value.getMonth()))).length;
  const yearTotal = months.reduce((sum, value) => sum + countIn(value), 0);

  const first = new Date(cursor.getFullYear(), cursor.getMonth(), 1);
  const gridStart = new Date(first); gridStart.setDate(1 - ((first.getDay() + 6) % 7));
  const cells = Array.from({ length: 42 }, (_, index) => { const value = new Date(gridStart); value.setDate(gridStart.getDate() + index); return value; });
  const weeks = cells.slice(35).every(value => value.getMonth() !== cursor.getMonth()) ? cells.slice(0, 35) : cells;
  const monthEvents = shown.filter(item => item.date.startsWith(monthKey(cursor.getFullYear(), cursor.getMonth())));
  const monthDays = [...new Set(monthEvents.map(item => item.date))];
  const agenda = picked ? monthEvents.filter(item => item.date === picked) : monthEvents;
  const monthPrefix = monthKey(cursor.getFullYear(), cursor.getMonth());
  const agendaSpecials = [...specials.entries()]
    .filter(([date]) => picked ? date === picked : date.startsWith(monthPrefix))
    .sort(([a], [b]) => a.localeCompare(b))
    .flatMap(([, list]) => list);
  const holidaysIn = (value: Date) => [...specials.values()].flat()
    .filter(item => item.kind === 'holiday' && item.date.startsWith(monthKey(value.getFullYear(), value.getMonth())));

  const go = (value: Date) => { setCursor(new Date(value.getFullYear(), value.getMonth(), 1)); setPicked(''); };
  const step = (amount: number) => go(new Date(cursor.getFullYear(), cursor.getMonth() + amount, 1));
  const toggleCode = (code: string) => setHidden(current => current.includes(code) ? current.filter(item => item !== code) : [...current, code]);

  const beginMove = (event: DragEvent, item: ExamEvent) => {
    draggedRef.current = true;
    movingRef.current = item;
    setMoving(item);
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', item.key);
  };
  const clearMove = () => {
    movingRef.current = null;
    setMoving(null);
    setDropDate('');
    window.setTimeout(() => { draggedRef.current = false; }, 0);
  };
  const move = async (item: ExamEvent, date: string) => {
    if (!onMove || saving || !date || date === item.date) return;
    const label = [item.code, item.round, item.batch].filter(Boolean).join(' · ');
    const format = (value: string) => `${shortDate(value)}/${value.slice(0, 4)}`;
    const special = specials.get(date) || [];
    const warning = special.length ? `\nLưu ý: ngày mới trùng ${specialNames(special)}.` : '';
    setSaving(true);
    try {
      const confirmed = await appDialog.confirm(`${label}\nNgày cũ: ${format(item.date)}\nNgày mới: ${format(date)}${warning}\nThí sinh đã xếp vào lịch này và tab Sheet của kỳ được đổi theo ngày mới.`, {
        title: 'Xác nhận đổi ngày thi', confirmText: 'Đổi ngày', cancelText: 'Giữ ngày cũ',
      });
      if (!confirmed) return;
      await onMove(item, date);
      go(asDate(date));
      agendaHeading.current?.focus();
    } catch (error) {
      await appDialog.alert(error instanceof Error ? error.message : 'Không thể cập nhật ngày thi.', {
        title: 'Đổi ngày thi chưa thành công', tone: 'danger',
      });
    } finally {
      setSaving(false);
    }
  };
  const chooseDate = async (item: ExamEvent) => {
    const date = await appDialog.prompt('Chọn ngày mới cho vòng hoặc đợt thi này.', {
      title: 'Đổi ngày thi', inputType: 'date', defaultValue: item.date, confirmText: 'Tiếp tục',
    });
    if (date) await move(item, date);
  };
  const dropMove = (event: DragEvent, date: string) => {
    const item = movingRef.current;
    if (!item) return;
    event.preventDefault();
    clearMove();
    void move(item, date);
  };

  return <div className="space-y-5" aria-busy={saving}>
    <section className="ft-surface p-4 sm:p-5" aria-label="Số lịch thi theo tháng">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-bold text-slate-900">Năm học {startYear}-{startYear + 1}</h2>
          <p className="text-sm text-slate-500">{yearTotal} lịch thi{hidden.length ? ' (đang lọc)' : ''}</p>
        </div>
        <div className="flex items-center gap-1">
          <button type="button" onClick={() => go(new Date(startYear - 1, cursor.getMonth(), 1))} className="grid h-10 w-10 place-items-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-50" aria-label="Năm học trước"><ChevronLeft className="h-4 w-4" /></button>
          <button type="button" onClick={() => go(new Date(startYear + 1, cursor.getMonth(), 1))} className="grid h-10 w-10 place-items-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-50" aria-label="Năm học sau"><ChevronRight className="h-4 w-4" /></button>
        </div>
      </div>
      <div className="mt-4 grid grid-cols-4 gap-2 sm:grid-cols-6 xl:grid-cols-12">
        {months.map(value => {
          const count = countIn(value);
          const active = value.getFullYear() === cursor.getFullYear() && value.getMonth() === cursor.getMonth();
          const codesIn = [...new Set(shown.filter(item => item.date.startsWith(monthKey(value.getFullYear(), value.getMonth()))).map(item => item.code))];
          const holidays = holidaysIn(value);
          return <button key={value.toISOString()} type="button" aria-pressed={active} onClick={() => go(value)}
            title={holidays.length ? `Nghỉ lễ: ${[...new Set(holidays.map(item => item.name))].join(', ')}` : undefined}
            className={`relative min-h-[72px] rounded-xl border p-2.5 text-left transition ${active ? 'border-sky-500 bg-sky-50 ring-2 ring-sky-100' : 'border-slate-200 bg-white hover:border-sky-300'}`}>
            {holidays.length > 0 && <span className="absolute right-2 top-2 rounded bg-rose-50 px-1 text-[10px] font-bold leading-4 text-rose-600">Lễ<span className="sr-only">: {holidays.length} ngày nghỉ lễ</span></span>}
            <span className="block whitespace-nowrap text-xs font-semibold text-slate-500"><span className="sm:hidden">T{value.getMonth() + 1}</span><span className="hidden sm:inline">Tháng {value.getMonth() + 1}{value.getMonth() === 0 || value.getMonth() === 7 ? `/${value.getFullYear()}` : ''}</span></span>
            <span className={`mt-0.5 block text-xl font-bold leading-6 ${count ? 'text-slate-900' : 'text-slate-300'}`}>{count}</span>
            <span className="mt-1 flex flex-wrap gap-1">{codesIn.slice(0, 4).map(code => <span key={code} aria-hidden="true" title={code} className="h-1.5 w-3 rounded-full" style={{ background: competitionIdentity(code).accent }} />)}</span>
          </button>;
        })}
      </div>
      {codes.length > 1 && <div className="mt-4 flex flex-wrap items-center gap-2" role="group" aria-label="Lọc theo cuộc thi">
        <span className="text-xs font-semibold text-slate-500">Cuộc thi:</span>
        {codes.map(code => { const identity = competitionIdentity(code); const on = !hidden.includes(code); return <button key={code} type="button" aria-pressed={on} onClick={() => toggleCode(code)}
          className="inline-flex min-h-9 items-center gap-1.5 rounded-full border px-3 text-xs font-bold transition"
          style={on ? { borderColor: identity.accent, background: identity.tint, color: identity.accent } : { borderColor: '#e2e8f0', background: '#fff', color: '#94a3b8' }}>
          <span aria-hidden="true" className="h-2 w-2 rounded-full" style={{ background: on ? identity.accent : '#cbd5e1' }} />{code}</button>; })}
        {hidden.length > 0 && <button type="button" onClick={() => setHidden([])} className="min-h-9 px-2 text-xs font-bold text-sky-700 underline">Hiện tất cả</button>}
      </div>}
    </section>

    <div className="grid gap-5 xl:grid-cols-[minmax(0,1fr)_340px]">
      <section className="ft-surface overflow-hidden" aria-label={`Lịch thi tháng ${cursor.getMonth() + 1}/${cursor.getFullYear()}`}>
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 px-4 py-3 sm:px-5">
          <div className="flex items-center gap-2">
            <CalendarDays className="h-5 w-5 text-sky-700" aria-hidden="true" />
            <h2 className="whitespace-nowrap text-lg font-bold text-slate-900">Tháng {cursor.getMonth() + 1}/{cursor.getFullYear()}</h2>
            <span className="whitespace-nowrap rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-bold text-slate-600">{monthEvents.length} lịch thi · {monthDays.length} ngày</span>
          </div>
          <div className="flex items-center gap-1">
            <button type="button" onClick={() => step(-1)} className="grid h-10 w-10 place-items-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-50" aria-label="Tháng trước"><ChevronLeft className="h-4 w-4" /></button>
            <button type="button" onClick={() => go(new Date())} className="h-10 rounded-lg border border-slate-200 bg-white px-3 text-sm font-semibold text-slate-700 hover:bg-slate-50">Hôm nay</button>
            <button type="button" onClick={() => step(1)} className="grid h-10 w-10 place-items-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-50" aria-label="Tháng sau"><ChevronRight className="h-4 w-4" /></button>
          </div>
        </header>
        {/* Lưới tháng cho màn hình vừa trở lên; điện thoại xem danh sách bên dưới. */}
        <div className="hidden md:block">
          <div className="grid grid-cols-7 border-b border-slate-100 bg-slate-50 text-center text-xs font-bold text-slate-500">{WEEKDAYS.map(day => <span key={day} className="py-2">{day}</span>)}</div>
          <div className="grid grid-cols-7">
            {weeks.map(value => {
              const key = keyOf(value);
              const inMonth = value.getMonth() === cursor.getMonth();
              const list = byDay.get(key) || [];
              const special = specials.get(key) || [];
              const holiday = special.some(item => item.kind === 'holiday');
              const selected = picked === key;
              return <div key={key}
                data-exam-calendar-date={key}
                onDragOver={event => {
                  if (!movingRef.current || movingRef.current.date === key) return;
                  event.preventDefault();
                  event.dataTransfer.dropEffect = 'move';
                  setDropDate(key);
                }}
                onDragLeave={event => {
                  if (!event.currentTarget.contains(event.relatedTarget as Node)) {
                    setDropDate(current => current === key ? '' : current);
                  }
                }}
                onDrop={event => dropMove(event, key)}
                title={special.length ? specialNames(special) : undefined}
                className={`min-h-[108px] border-b border-r border-slate-100 p-1.5 ${holiday && inMonth ? 'bg-rose-50/70' : inMonth ? 'bg-white' : 'bg-slate-50/70'} ${selected || dropDate === key ? 'ring-2 ring-inset ring-sky-400' : ''}`}>
                <div className="mb-1 flex min-w-0 items-start gap-1">
                  <button type="button" onClick={() => setPicked(selected ? '' : key)} disabled={!list.length && !special.length}
                    className={`grid h-7 min-w-7 shrink-0 place-items-center rounded-full px-1.5 text-xs font-bold ${key === today ? 'bg-sky-600 text-white' : !inMonth ? 'text-slate-300' : holiday ? 'text-rose-600' : 'text-slate-700'} ${list.length || special.length ? 'hover:bg-sky-100' : 'cursor-default'}`}
                    aria-label={list.length || special.length ? `Xem ngày ${shortDate(key)}${list.length ? `, ${list.length} lịch thi` : ''}${special.length ? `, ${specialNames(special)}` : ''}` : undefined}>{value.getDate()}</button>
                  {special.length > 0 && <span className={`min-w-0 break-words pt-1 text-[10px] font-semibold leading-[13px] ${inMonth ? SPECIAL_TONE[special[0].kind] : 'text-slate-400'}`}>{specialNames(special)}</span>}
                </div>
                <div className="space-y-1">
                  {list.slice(0, 3).map(item => <EventChip key={item.key} event={item}
                    moving={moving?.key === item.key}
                    onOpen={() => { if (!draggedRef.current) onOpenSession(item.sessionId); }}
                    onDragStart={onMove && item.roundId && !saving ? event => beginMove(event, item) : undefined}
                    onDragEnd={clearMove} />)}
                  {list.length > 3 && <button type="button" onClick={() => setPicked(key)} className="w-full rounded px-1.5 text-left text-[11px] font-bold text-sky-700 hover:bg-sky-50">+{list.length - 3} lịch khác</button>}
                </div>
              </div>;
            })}
          </div>
        </div>
        {!monthEvents.length && <p className="px-5 py-10 text-center text-sm text-slate-500 md:hidden">Tháng này chưa có lịch thi.</p>}
      </section>

      <section className="ft-surface self-start overflow-hidden" aria-label="Danh sách lịch thi">
        <header className="flex items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
          <h3 ref={agendaHeading} tabIndex={-1} className="font-bold text-slate-900">{picked ? `Ngày ${shortDate(picked)}` : `Các lịch thi tháng ${cursor.getMonth() + 1}`}</h3>
          {picked && <button type="button" onClick={() => setPicked('')} className="min-h-9 px-1 text-xs font-bold text-sky-700 underline">Cả tháng</button>}
        </header>
        {agendaSpecials.length > 0 && <ul className="space-y-1 border-b border-slate-100 px-4 py-3" aria-label="Ngày lễ và mốc năm học">
          {agendaSpecials.map(item => <li key={`${item.date}:${item.name}`} className="flex items-baseline gap-2 text-xs">
            <span className="w-16 shrink-0 font-semibold text-slate-500">{SHORT_WEEKDAYS[asDate(item.date).getDay()]}, {shortDate(item.date)}</span>
            <span className={`font-semibold ${SPECIAL_TONE[item.kind]}`}>{item.name}</span>
            <span className="ml-auto shrink-0 text-[11px] text-slate-400">{SPECIAL_DAY_KIND_LABEL[item.kind]}</span>
          </li>)}
        </ul>}
        {agenda.length ? <ol className="divide-y divide-slate-100">
          {agenda.map((item, index) => {
            const identity = competitionIdentity(item.code);
            const showDay = index === 0 || agenda[index - 1].date !== item.date;
            const day = asDate(item.date);
            return <li key={item.key}>
              {showDay && <p className={`px-4 pt-3 text-xs font-bold uppercase tracking-wide ${item.date === today ? 'text-sky-700' : 'text-slate-500'}`}>{WEEKDAY_NAMES[day.getDay()]}, {shortDate(item.date)}{item.date < today ? ' · đã thi' : item.date === today ? ' · hôm nay' : ''}</p>}
              <button type="button" onClick={() => onOpenSession(item.sessionId)} className="flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-slate-50">
                <span aria-hidden="true" className="mt-1 h-9 w-1 shrink-0 rounded-full" style={{ background: identity.accent }} />
                <span className="min-w-0">
                  <span className="block text-sm font-bold" style={{ color: identity.accent }}>{item.code} · {item.round}{item.batch ? ` · ${item.batch}` : ''}</span>
                  <span className="block truncate text-xs text-slate-500">{item.session}</span>
                  {(item.time || item.mode || item.location) && <span className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-slate-600">
                    {item.time && <span className="inline-flex items-center gap-1"><Clock3 className="h-3.5 w-3.5" aria-hidden="true" />{item.time}</span>}
                    {(item.mode || item.location) && <span className="inline-flex items-center gap-1"><MapPin className="h-3.5 w-3.5" aria-hidden="true" />{[item.mode, item.location].filter(Boolean).join(' · ')}</span>}
                  </span>}
                </span>
              </button>
              {onMove && item.roundId && <button type="button" disabled={saving} onClick={() => void chooseDate(item)}
                aria-label={`Đổi ngày ${item.code} ${item.round} ${item.batch}`}
                className="mb-2 ml-8 min-h-11 rounded-md px-3 text-xs font-semibold text-sky-700 hover:bg-sky-50 focus-visible:outline focus-visible:outline-2 disabled:opacity-50">Đổi ngày</button>}
            </li>;
          })}
        </ol> : <p className="px-4 py-8 text-center text-sm text-slate-500">Không có lịch thi{picked ? ' ngày này' : ' trong tháng này'}.</p>}
      </section>
    </div>
  </div>;
}
