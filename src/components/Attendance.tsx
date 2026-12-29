import { createPortal } from "react-dom";
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { CalendarDays, ClipboardCheck, Clock, Edit3, FileText, Globe, Laptop, Loader2, MapPin, Moon, Plus, Save, Trash2, TriangleAlert, UserCheck, Users, X } from 'lucide-react';
import Time24Input from './Time24Input';
import { appDialog } from './AppDialog';
import MonthlySheetLinkEditor from './MonthlySheetLinkEditor';
import ModuleShellHeader from './layout/ModuleShellHeader';
import type { ModuleNavItem } from '../config/workspaceNavigation';
import SearchableSelect from './SearchableSelect';
import { filterModuleNav, ATTENDANCE_NAV } from '../config/workspaceNavigation';
import { pastDateVN, todayVN } from '../lib/vnDate';

/* ------------------------------------------------------------------ */
/*  Types                                                              */
/* ------------------------------------------------------------------ */
type TimesheetEntry = {
  id: number;
  workDate: string;
  shiftNumber: number;
  shiftStart: string;
  shiftEnd: string;
  crossesMidnight: boolean;
  workMode: 'direct' | 'online';
  isDayOff: boolean;
  notes: string;
  workedMinutes: number;
  isInvigilation?: boolean;
  creditedMinutes?: number;
  employee?: { email: string; name: string; department: string };
};

type EditLog = {
  id: number;
  employeeEmail: string;
  employeeName: string;
  workDate: string;
  editedBy: string;
  editedByName: string;
  note: string;
  oldData: any;
  newData: any;
  createdAt: string;
};

type Employee = { email: string; name: string; department: string };

type TimesheetData = {
  serverTime: string;
  scope: string;
  month: string;
  isPrivileged: boolean;
  isAdmin: boolean;
  summaryCutoff: string;
  entries: TimesheetEntry[];
  summary: { totalMinutes: number; onlineMinutes: number; offlineMinutes: number };
  editLogs: EditLog[];
  employees: Employee[];
  trainingSummaryByEmployee: Record<string, { instructorSessions: number; supportSessions: number }>;
  requiredTimesheetDatesByEmployee: Record<string, string[]>;
};

type PrefillData = {
  targetDate: string;
  autoFill: boolean;
  shifts: { start: string; end: string; workMode: string; notes: string }[];
  yesterdayWarning: boolean;
  yesterdayDate: string;
  defaultWorkMode: string;
  defaultDayOff: boolean;
  existing: TimesheetEntry[];
  canEdit: boolean;
  canMarkInvigilation?: boolean;
  isPrivileged: boolean;
  editLogs: EditLog[];
};

type ShiftRow = { start: string; end: string; workMode: 'direct' | 'online'; invigilation?: boolean };
type AttendanceTab = 'timesheet' | 'sheet';
type AttendanceProps = {
  idToken: string;
  userName: string;
  userEmail?: string;
  userRole?: string;
  photoURL?: string | null;
  onAccountClick: () => void;
  onLogout: () => void;
  initialEditDate?: string;
  administrationNav?: ModuleNavItem[];
  onNavSelect?: (id: string) => void;
  onInitialEditOpened?: () => void;
};

/* ------------------------------------------------------------------ */
/*  In-memory cache                                                    */
/* ------------------------------------------------------------------ */
const CACHE_TTL = 5 * 60 * 1000;
let cache: { owner: string; month: string; savedAt: number; data: TimesheetData } | null = null;

/* ------------------------------------------------------------------ */
/*  Helpers                                                            */
/* ------------------------------------------------------------------ */
const currentMonth = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}`; };
const fmtHours = (mins: number) => (mins / 60).toFixed(2).replace(/\.?0+$/, '') || '0';
const fmtDate = (v: string) => { const [y, m, d] = v.split('-'); return `${d}/${m}/${y}`; };
const fmtMonthLabel = (v: string) => { const [y, m] = v.split('-'); return `${m}/${y}`; };
const modeLabel = (m: string) => m === 'online' ? 'Online' : 'Trực tiếp';
const FIXED_HOLIDAYS = new Set(['01-01', '04-30', '05-01', '09-02']);

/** Format edit log old/new data into readable text */
const formatLogShifts = (data: any) => {
  if (!data?.shifts?.length) return 'Trống';
  const shifts = data.shifts as { shift: number; start: string; end: string; mode: string; dayOff: boolean; notes: string }[];
  if (shifts[0]?.dayOff) return 'Nghỉ';
  return shifts.map(s => `${s.mode === 'online' ? 'Online' : 'Trực tiếp'}: ${s.start} - ${s.end}`).join(', ');
};
const WEEKDAYS_VI = ['CN', 'T2', 'T3', 'T4', 'T5', 'T6', 'T7'];
const WEEKDAYS_VI_LONG = ['Chủ nhật', 'Thứ Hai', 'Thứ Ba', 'Thứ Tư', 'Thứ Năm', 'Thứ Sáu', 'Thứ Bảy'];
const weekdayName = (iso: string) => { const d = new Date(`${iso}T00:00:00`); return WEEKDAYS_VI[d.getDay()]; };
const weekdayLongName = (iso: string) => { const d = new Date(`${iso}T00:00:00`); return WEEKDAYS_VI_LONG[d.getDay()]; };
const todayIso = todayVN;
const yesterdayIso = () => pastDateVN(1);
/** Summaries cover completed days only: up to the end of yesterday, never past the shown month. */
const summaryCutoffFor = (month: string) => {
  const [y, m] = month.split('-').map(Number);
  const lastOfMonth = `${month}-${String(new Date(y, m, 0).getDate()).padStart(2, '0')}`;
  const yesterday = yesterdayIso();
  return yesterday < lastOfMonth ? yesterday : lastOfMonth;
};
const isWeekend = (iso: string) => { const d = new Date(`${iso}T00:00:00`).getDay(); return d === 0 || d === 6; };
/** Ca trông thi trực tiếp vào Chủ nhật được tính x2 giờ. */
const isSunday = (iso: string) => new Date(`${iso}T00:00:00`).getDay() === 0;
const INVIGILATION_MULTIPLIER = 2;
const creditedMinutesOf = (e: TimesheetEntry) => e.isDayOff ? 0 : (e.creditedMinutes ?? (e.isInvigilation ? e.workedMinutes * INVIGILATION_MULTIPLIER : e.workedMinutes));
const shiftMinutes = (shift: ShiftRow) => {
  const toMin = (v: string) => { const [h, m] = v.split(':').map(Number); return (h || 0) * 60 + (m || 0); };
  const start = toMin(shift.start); const end = toMin(shift.end);
  return end > start ? end - start : end < start ? 24 * 60 - start + end : 0;
};
const isFixedHoliday = (iso: string) => FIXED_HOLIDAYS.has(iso.slice(5));
const isDefaultDayOff = (iso: string) => isWeekend(iso) || isFixedHoliday(iso);
const scheduleSignature = (data: any) => (data?.shifts || []).map((shift: any) =>
  shift.dayOff ? 'off' : `${shift.start || ''}-${shift.end || ''}`,
).join('|');
const hasScheduleChange = (log: EditLog) => scheduleSignature(log.oldData) !== scheduleSignature(log.newData);

/** Get all dates in a month as YYYY-MM-DD strings */
const monthDates = (month: string) => {
  const [y, m] = month.split('-').map(Number);
  const days = new Date(y, m, 0).getDate();
  return Array.from({ length: days }, (_, i) => `${month}-${String(i + 1).padStart(2, '0')}`);
};

const editLogText = (log: EditLog) => {
  const change = `${formatLogShifts(log.oldData)} → ${formatLogShifts(log.newData)}`;
  const reason = log.note ? ` · ${log.note}` : '';
  return `${new Date(log.createdAt).toLocaleString('vi-VN')} · ${log.editedByName}: ${change}${reason}`;
};

/* ------------------------------------------------------------------ */
/*  Component                                                          */
/* ------------------------------------------------------------------ */
export default function Attendance({ idToken, userName, userEmail, userRole, photoURL, onAccountClick, onLogout, initialEditDate, onInitialEditOpened, administrationNav, onNavSelect }: AttendanceProps) {
  const initialMonth = currentMonth();
  const cached = cache?.owner === idToken && cache.month === initialMonth && Date.now() - cache.savedAt < CACHE_TTL ? cache : null;

  const [data, setData] = useState<TimesheetData | null>(cached?.data ?? null);
  const [month, setMonth] = useState(initialMonth);
  const [loading, setLoading] = useState(!cached);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  // Which employee's timesheet is shown, and which module tab is open.
  const [selectedEmployee, setSelectedEmployee] = useState<string>('');
  const [tab, setTab] = useState<AttendanceTab>('timesheet');

  // Popup
  const [popupOpen, setPopupOpen] = useState(false);
  const [popupLoading, setPopupLoading] = useState(false);
  const popupLoadSeqRef = useRef(0);
  const popupOpenKeyRef = useRef<string | null>(null);
  const closePopup = () => { popupLoadSeqRef.current += 1; popupOpenKeyRef.current = null; setPopupOpen(false); };
  const [popupDate, setPopupDate] = useState('');
  const [isDayOff, setIsDayOff] = useState(false);
  const [shifts, setShifts] = useState<ShiftRow[]>([]);
  const [prefill, setPrefill] = useState<PrefillData | null>(null);
  const [saving, setSaving] = useState(false);
  const [popupError, setPopupError] = useState('');
  const [isEdit, setIsEdit] = useState(false);
  const [showAllMissingDays, setShowAllMissingDays] = useState(false);

  /* ---------- Data loading ---------- */
  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    try {
      // The API safely reduces non-privileged users back to their own scope. Asking
      // for the full scope up front lets admins/accounting receive the employee list
      // on the very first request, including employees without timesheet entries.
      const res = await fetch(`/api/attendance/timesheet?month=${month}&scope=all`, { headers: { Authorization: `Bearer ${idToken}` } });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || 'Không thể tải dữ liệu.');
      setData(body);
      cache = { owner: idToken, month, savedAt: Date.now(), data: body };
      setError('');
    } catch (e: any) {
      setError(e.message || 'Không thể tải dữ liệu.');
    } finally {
      if (!silent) setLoading(false);
    }
  }, [month, idToken]);

  useEffect(() => {
    const reusable = cache?.owner === idToken && cache.month === month && Date.now() - cache.savedAt < CACHE_TTL;
    if (reusable) setData(cache!.data);
    void load(Boolean(reusable));
  }, [month, idToken]);

  useEffect(() => {
    const refresh = window.setInterval(() => void load(true), 30_000);
    const refreshWhenVisible = () => { if (document.visibilityState === 'visible') void load(true); };
    document.addEventListener('visibilitychange', refreshWhenVisible);
    return () => {
      window.clearInterval(refresh);
      document.removeEventListener('visibilitychange', refreshWhenVisible);
    };
  }, [load]);

  useEffect(() => { if (!notice) return; const t = setTimeout(() => setNotice(''), 3000); return () => clearTimeout(t); }, [notice]);

  /* ---------- Employee picker (privileged accounts) ---------- */
  const employeeOptions = useMemo(() => [
    { value: '', label: 'Bảng công của tôi' },
    ...(data?.employees || []).map(emp => ({ value: emp.email, label: emp.department ? `${emp.name} — ${emp.department}` : emp.name })),
  ], [data?.employees]);

  /* ---------- Entries for selected view ---------- */
  const viewEntries = useMemo(() => {
    if (!data || !Array.isArray(data.entries)) return [];
    if (data.scope === 'mine') return data.entries;
    const target = selectedEmployee || userEmail || '';
    if (!target) return data.entries;
    return data.entries.filter(e => e.employee?.email === target);
  }, [data, selectedEmployee, userEmail]);

  /* ---------- Map entries by date ---------- */
  const entriesByDate = useMemo(() => {
    const map = new Map<string, TimesheetEntry[]>();
    for (const e of viewEntries) {
      const list = map.get(e.workDate) || [];
      list.push(e);
      map.set(e.workDate, list);
    }
    return map;
  }, [viewEntries]);

  const requiredTimesheetDates = useMemo(() => {
    const target = selectedEmployee || userEmail || '';
    return new Set(data?.requiredTimesheetDatesByEmployee?.[target] || []);
  }, [data?.requiredTimesheetDatesByEmployee, selectedEmployee, userEmail]);
  const isEffectiveDayOff = (date: string) => isDefaultDayOff(date) && !requiredTimesheetDates.has(date);

  /* ---------- Summary cutoff: end of yesterday ---------- */
  const summaryCutoff = useMemo(() => summaryCutoffFor(month), [month]);

  /* ---------- Summary (completed days only) ---------- */
  const summary = useMemo(() => {
    const counted = viewEntries.filter(e => !e.isDayOff && e.workDate <= summaryCutoff);
    const total = counted.reduce((s, e) => s + creditedMinutesOf(e), 0);
    const online = counted.reduce((s, e) => s + (e.workMode === 'online' ? creditedMinutesOf(e) : 0), 0);
    const offline = counted.reduce((s, e) => s + (e.workMode === 'direct' ? creditedMinutesOf(e) : 0), 0);
    const invigilation = counted.filter(e => e.isInvigilation);
    return {
      totalMinutes: total,
      onlineMinutes: online,
      offlineMinutes: offline,
      invigilationShifts: invigilation.length,
      invigilationMinutes: invigilation.reduce((s, e) => s + e.workedMinutes, 0),
      invigilationCreditedMinutes: invigilation.reduce((s, e) => s + creditedMinutesOf(e), 0),
    };
  }, [viewEntries, summaryCutoff]);

  /* ---------- All dates in the month ---------- */
  const allDates = useMemo(() => monthDates(month), [month]);
  const today = todayIso();
  const todayMonth = today.slice(0, 7);

  /* ---------- "Hôm nay" scroll target ---------- */
  const [todayHighlighted, setTodayHighlighted] = useState(false);
  const [pendingTodayScroll, setPendingTodayScroll] = useState(false);
  const desktopTodayRowRef = useRef<HTMLTableRowElement | null>(null);
  const mobileTodayCardRef = useRef<HTMLDivElement | null>(null);
  const todayHighlightTimerRef = useRef<number | null>(null);

  const scrollToTodayRow = useCallback(() => {
    // Only one of the two layouts (desktop table / mobile cards) is visible at a time.
    const candidates: Array<HTMLElement | null> = [desktopTodayRowRef.current, mobileTodayCardRef.current];
    const target = candidates.find(el => el !== null && el.getClientRects().length > 0) || null;
    if (!target) return;
    target.scrollIntoView({ behavior: 'smooth', block: 'center' });
    setTodayHighlighted(true);
    if (todayHighlightTimerRef.current) window.clearTimeout(todayHighlightTimerRef.current);
    todayHighlightTimerRef.current = window.setTimeout(() => setTodayHighlighted(false), 2200);
  }, []);

  useEffect(() => () => {
    if (todayHighlightTimerRef.current) window.clearTimeout(todayHighlightTimerRef.current);
  }, []);

  const handleTodayClick = () => {
    if (month !== todayMonth) {
      setPendingTodayScroll(true);
      setMonth(todayMonth);
      return;
    }
    if (loading || data?.month !== month) {
      setPendingTodayScroll(true);
      return;
    }
    scrollToTodayRow();
  };

  useEffect(() => {
    if (!pendingTodayScroll) return;
    if (error) { setPendingTodayScroll(false); return; }
    if (loading || month !== todayMonth || data?.month !== month) return;
    const frame = window.requestAnimationFrame(() => {
      setPendingTodayScroll(false);
      scrollToTodayRow();
    });
    return () => window.cancelAnimationFrame(frame);
  }, [pendingTodayScroll, error, loading, month, todayMonth, data?.month, scrollToTodayRow]);

  /* ---------- Edit logs for selected person ---------- */
  const viewEditLogs = useMemo(() => {
    if (!data?.editLogs?.length) return [];
    if (data.scope === 'mine') return data.editLogs;
    const target = selectedEmployee || userEmail || '';
    if (!target) return data.editLogs;
    return data.editLogs.filter(log => log.employeeEmail === target);
  }, [data, selectedEmployee, userEmail]);

  const editLogsByDate = useMemo(() => {
    const map = new Map<string, EditLog[]>();
    for (const log of viewEditLogs.filter(hasScheduleChange)) map.set(log.workDate, [...(map.get(log.workDate) || []), log]);
    return map;
  }, [viewEditLogs]);

  /* ---------- Missing weekday dates (for warning) ---------- */
  const missingWeekdays = useMemo(() => {
    const today = todayIso();
    return allDates.filter(d => {
      if (d >= today) return false; // don't warn about future/today
      if (isEffectiveDayOff(d)) return false;
      return !entriesByDate.has(d);
    });
  }, [allDates, entriesByDate, requiredTimesheetDates]);

  /* ---------- Open popup ---------- */
  const openPopup = async (dateOverride?: string, dayOffOverride?: boolean) => {
    setPopupError('');
    const targetDate = dateOverride || todayIso();
    if (targetDate > todayIso()) {
      void appDialog.alert('Không thể cập nhật công ca cho ngày trong tương lai.', { title: 'Ngày chưa thể cập nhật', tone: 'warning' });
      return;
    }
    const openKey = `${selectedEmployee}|${targetDate}|${dayOffOverride ?? ""}`;
    if (popupOpenKeyRef.current === openKey) return;
    popupOpenKeyRef.current = openKey;
    const loadSeq = ++popupLoadSeqRef.current;
    setPopupLoading(true);
    setPopupDate(targetDate);
    setPopupOpen(true);
    setIsDayOff(false);
    setShifts([]);
    setPrefill(null);
    setIsEdit(false);

    try {
      const employee = selectedEmployee ? `&employee=${encodeURIComponent(selectedEmployee)}` : '';
      const res = await fetch(`/api/attendance/timesheet/prefill?date=${targetDate}${employee}`, { headers: { Authorization: `Bearer ${idToken}` } });
      const body: PrefillData = await res.json();
      if (!res.ok) throw new Error((body as any).error || 'Không thể tải công ca.');
      if (loadSeq !== popupLoadSeqRef.current) return;
      setPrefill(body);

      if (body.existing.length > 0) {
        setIsEdit(true);
        const first = body.existing[0];
        if (first.isDayOff && dayOffOverride === false) {
          const mode = (body.defaultWorkMode || 'direct') as 'direct' | 'online';
          setIsDayOff(false);
          setShifts([{ start: '08:00', end: '12:00', workMode: mode }]);
        } else if (first.isDayOff) {
          setIsDayOff(true);
          setShifts([]);
        } else {
          setIsDayOff(false);
          setShifts(body.existing.map(e => ({ start: e.shiftStart, end: e.shiftEnd, workMode: e.workMode, invigilation: Boolean(e.isInvigilation) })));
        }
      } else if (dayOffOverride ?? body.defaultDayOff ?? isDefaultDayOff(targetDate)) {
        setIsDayOff(true);
        setShifts([]);
      } else if (body.shifts.length > 0) {
        setShifts(body.shifts.map(s => ({ start: s.start, end: s.end, workMode: s.workMode as 'direct' | 'online' })));
      } else {
        const mode = (body.defaultWorkMode || 'direct') as 'direct' | 'online';
        setShifts([{ start: '08:00', end: '12:00', workMode: mode }]);
      }
    } catch (cause: any) {
      if (loadSeq === popupLoadSeqRef.current) setPopupError(cause.message || 'Không thể tải công ca. Vui lòng thử lại.');
    } finally {
      if (loadSeq === popupLoadSeqRef.current) setPopupLoading(false);
    }
  };

  useEffect(() => {
    if (!initialEditDate) return;
    setMonth(initialEditDate.slice(0, 7));
    void openPopup(initialEditDate).finally(() => onInitialEditOpened?.());
  }, [initialEditDate]);

  /* ---------- Quick mark day off ---------- */
  const quickDayOff = async (dateStr: string) => {
    if (dateStr > todayIso()) {
      void appDialog.alert('Không thể đánh dấu nghỉ cho ngày trong tương lai.', { title: 'Ngày chưa thể cập nhật', tone: 'warning' });
      return;
    }
    try {
      const existing = entriesByDate.get(dateStr);
      const payload: any = { workDate: dateStr, isDayOff: true };
      if (selectedEmployee) payload.employeeEmail = selectedEmployee;
      const res = await fetch('/api/attendance/timesheet/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${idToken}` },
        body: JSON.stringify(payload),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || 'Không thể ghi nhận ngày nghỉ.');
      setNotice(`Đã ghi nhận nghỉ làm ngày ${fmtDate(dateStr)}`);
      window.dispatchEvent(new CustomEvent('ft-timesheet-saved', { detail: { date: dateStr } }));
      await load(true);
    } catch (e: any) {
      setError(e.message || 'Không thể ghi nhận ngày nghỉ.');
    }
  };

  /* ---------- Delete a note (admin only) ---------- */
  const deleteNote = async (log: EditLog) => {
    const confirmed = await appDialog.confirm(
      `Xóa ghi chú ngày ${fmtDate(log.workDate)} của ${log.employeeName}?`,
      { title: 'Xóa ghi chú', tone: 'danger', confirmText: 'Xóa' },
    );
    if (!confirmed) return;
    try {
      const res = await fetch(`/api/attendance/timesheet/log/${log.id}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${idToken}` },
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || 'Không thể xóa ghi chú.');
      setData(prev => (prev ? { ...prev, editLogs: prev.editLogs.filter(item => item.id !== log.id) } : prev));
      setNotice(body.message || 'Đã xóa ghi chú.');
      await load(true);
    } catch (e: any) {
      setError(e.message || 'Không thể xóa ghi chú.');
    }
  };

  /* ---------- Save ---------- */
  const saveTimesheet = async () => {
    if (popupLoading || !prefill || saving) return;
    if (popupDate > todayIso()) {
      setPopupError('Không thể cập nhật công ca cho ngày trong tương lai.');
      return;
    }
    setSaving(true);
    setPopupError('');
    try {
      const payload: any = { workDate: popupDate, isDayOff };
      if (selectedEmployee) payload.employeeEmail = selectedEmployee;
      if (!isDayOff) {
        const allowInvigilation = invigilationAvailable;
        payload.shifts = shifts.map(s => ({ start: s.start, end: s.end, workMode: s.workMode, invigilation: allowInvigilation && s.workMode === 'direct' && Boolean(s.invigilation) }));
      }
      const res = await fetch('/api/attendance/timesheet/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${idToken}` },
        body: JSON.stringify(payload),
      });
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.error || 'Không thể lưu.');
      setNotice(body.message || 'Đã lưu công ca.');
      closePopup();
      window.dispatchEvent(new CustomEvent('ft-timesheet-saved', { detail: { date: popupDate } }));
      await load(true);
    } catch (e: any) {
      setPopupError(e.message || 'Không thể lưu.');
    } finally {
      setSaving(false);
    }
  };

  /* ---------- Shift row helpers ---------- */
  const updateShift = <K extends keyof ShiftRow>(idx: number, field: K, value: ShiftRow[K]) => {
    setShifts(prev => prev.map((s, i) => {
      if (i !== idx) return s;
      const next = { ...s, [field]: value };
      // Trông thi chỉ áp dụng cho ca trực tiếp.
      if (field === 'workMode' && value === 'online') next.invigilation = false;
      return next;
    }));
  };
  const removeShift = (idx: number) => setShifts(prev => prev.filter((_, i) => i !== idx));
  const addShift = () => {
    const mode = (prefill?.defaultWorkMode || 'direct') as 'direct' | 'online';
    setShifts(prev => [...prev, { start: '13:30', end: '17:30', workMode: mode }]);
  };

  /** Nút Ca trông thi: chỉ ngày Chủ nhật và chỉ thành viên team Khảo thí. */
  const invigilationAvailable = isSunday(popupDate) && Boolean(prefill?.canMarkInvigilation);
  const isPrivileged = data?.isPrivileged ?? false;
  const isAdmin = data?.isAdmin ?? false;
  const navItems = useMemo(() => filterModuleNav(ATTENDANCE_NAV, { admin: isAdmin }), [isAdmin]);
  const selectedEmpName = data?.employees?.find(e => e.email === selectedEmployee)?.name;
  const summaryEmployeeEmail = selectedEmployee || userEmail || '';
  const trainingSummary = data?.trainingSummaryByEmployee?.[summaryEmployeeEmail];

  return (
    <div className="ft-module-shell flex min-h-dvh flex-col font-sans text-slate-900">
      <ModuleShellHeader
        title="Công ca"
        eyebrow={selectedEmpName ? `Bảng công của ${selectedEmpName}` : undefined}
        items={administrationNav || navItems}
        activeId={administrationNav ? 'attendance' : tab}
        onSelect={id => onNavSelect ? onNavSelect(id) : setTab(id as AttendanceTab)}
        ariaLabel="Điều hướng Công ca"
        sectionNavigation={administrationNav ? (<nav className="flex min-w-0 flex-wrap gap-2" aria-label="Bảng công">{navItems.map(item => <button key={item.id} type="button" onClick={() => setTab(item.id as AttendanceTab)} aria-current={tab === item.id ? 'page' : undefined} className={`rounded-lg px-3 py-2 text-sm font-semibold ${tab === item.id ? 'bg-sky-50 text-sky-700' : 'text-slate-600'}`}>{item.label}</button>)}</nav>) : undefined}
      />

      <main className="min-w-0 flex-1">
        <div className="ft-module-content mx-auto p-5 md:p-7">
          {tab === 'sheet' ? (
            <div className="mx-auto max-w-2xl">
              <MonthlySheetLinkEditor
                idToken={idToken}
                month={month}
                module="attendance"
                title="Trang tính Công ca"
                description="Liên kết theo từng tháng; chỉ Admin nhìn thấy và chỉnh sửa."
              />
            </div>
          ) : (<>
            {isPrivileged && <section aria-label="Chọn bảng công" className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4"><span className="text-sm font-semibold text-slate-600">Bảng công cần xem</span><label className="min-w-0">
            <span className="sr-only">Bảng công cần xem</span>
            <SearchableSelect
              className="w-44 sm:w-56"
              value={selectedEmployee}
              onChange={setSelectedEmployee}
              options={employeeOptions}
              placeholder="Bảng công của tôi"
              searchPlaceholder="Tìm theo họ tên..."
            />
          </label></section>}

            {/* Title row */}
            <section className="mb-6">
              <h1 className="text-xl font-bold text-slate-900 sm:text-2xl">Xin chào, {userName}</h1>
            </section>

            {error && <div className="mb-5 flex items-start gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-800"><TriangleAlert className="mt-0.5 h-5 w-5 shrink-0" /><span>{error}</span></div>}

            {/* Missing weekday warnings (collapsible) */}
            {missingWeekdays.length > 0 && (
              <div className="mb-5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3">
                <div className="flex items-start gap-2">
                  <TriangleAlert className="mt-0.5 h-5 w-5 shrink-0 text-amber-600" />
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-bold text-amber-900">
                      Các ngày chưa có công ca trong tháng ({missingWeekdays.length} ngày):
                    </p>
                    <p className="mt-1 text-sm text-amber-800">
                      {(showAllMissingDays || missingWeekdays.length <= 5
                        ? missingWeekdays
                        : missingWeekdays.slice(0, 5)
                      ).map(d => fmtDate(d)).join(', ')}
                      {!showAllMissingDays && missingWeekdays.length > 5 && '…'}
                    </p>
                    {missingWeekdays.length > 5 && (
                      <button
                        type="button"
                        onClick={() => setShowAllMissingDays(!showAllMissingDays)}
                        className="mt-2 inline-flex items-center text-xs font-bold text-amber-900 underline hover:text-amber-700 cursor-pointer min-h-[44px]"
                      >
                        {showAllMissingDays ? 'Thu gọn danh sách' : `Xem tất cả ${missingWeekdays.length} ngày chưa có công`}
                      </button>
                    )}
                  </div>
                </div>
              </div>
            )}

            <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_300px]">
              {/* Monthly grid table */}
              <div className="min-w-0 rounded-2xl border bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <p className="text-xs font-bold uppercase text-emerald-700 dark:text-emerald-400">Bảng công{selectedEmpName ? ` — ${selectedEmpName}` : ''}</p>
                    <h2 className="mt-1 text-xl font-extrabold">Tháng {fmtMonthLabel(month)}</h2>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={handleTodayClick}
                      className="inline-flex min-h-[42px] items-center gap-1.5 rounded-xl border border-sky-200 bg-sky-50 px-3 py-2 text-sm font-bold text-sky-700 transition hover:border-sky-300 hover:bg-sky-100 cursor-pointer"
                      title="Cuộn tới ngày hôm nay"
                    >
                      <CalendarDays className="h-4 w-4" />
                      Hôm nay
                    </button>
                    <label><span className="sr-only">Chọn tháng</span><input type="month" value={month} onChange={e => setMonth(e.target.value)} className="ft-input" /></label>
                  </div>
                </div>

                <div className="mt-5 hidden md:block overflow-x-auto rounded-xl border">
                  <table className="ft-table min-w-[1160px] table-fixed text-sm">
                    <colgroup>
                      <col className="w-16" />
                      <col className="w-56" />
                      <col className="w-20" />
                      <col className="w-28" />
                      <col className="w-28" />
                      <col className="w-28" />
                      <col className="w-28" />
                      <col className="w-56" />
                    </colgroup>
                    <thead className="sticky top-0 z-10"><tr><th>Thứ</th><th>Ngày</th><th>Ca</th><th>Giờ bắt đầu</th><th>Giờ kết thúc</th><th>Số giờ làm</th><th>Hình thức</th><th>Ghi chú</th></tr></thead>
                    <tbody>
                      {loading ? (
                        <tr><td colSpan={8} className="px-5 py-14 text-center text-slate-400">Đang tải...</td></tr>
                      ) : allDates.map(dateStr => {
                        const originalEntries = entriesByDate.get(dateStr) || [];
                        const entries: Array<TimesheetEntry | null> = originalEntries.length ? originalEntries : [null];
                        const weekend = isWeekend(dateStr);
                        const hasDayOff = originalEntries.some(e => e.isDayOff);
                        const hasEntries = originalEntries.length > 0;
                        const defaultDayOff = isEffectiveDayOff(dateStr);
                        const markedDayOff = hasDayOff || (!hasEntries && defaultDayOff);
                        const dayTotal = originalEntries.reduce((total, entry) => total + creditedMinutesOf(entry), 0);
                        const isPast = dateStr < todayIso();
                        const isFuture = dateStr > todayIso();
                        const logs = editLogsByDate.get(dateStr) || [];
                        const showDailyTotal = !markedDayOff;
                        const rowSpan = entries.length + (showDailyTotal ? 1 : 0);

                        return (
                          <React.Fragment key={dateStr}>
                            {entries.map((entry, index) => (
                              <tr
                                key={`${dateStr}-${entry?.id || 'empty'}`}
                                ref={index === 0 && dateStr === today ? desktopTodayRowRef : undefined}
                                style={index === 0 && dateStr === today && todayHighlighted ? { backgroundColor: 'rgba(125, 211, 252, 0.28)' } : undefined}
                                className={`${defaultDayOff ? 'bg-slate-50' : ''} ${!hasEntries && isPast && !defaultDayOff ? 'bg-amber-50/40' : ''} hover:bg-blue-50/50 transition-colors duration-500`}
                              >
                                {index === 0 && <td rowSpan={rowSpan} className={`align-top text-base font-extrabold ${weekend ? 'text-rose-500' : ''}`}>{weekdayName(dateStr)}</td>}
                                {index === 0 && <td rowSpan={rowSpan} className="align-top">
                                  <div className="flex items-start justify-between gap-2">
                                    <span className="whitespace-nowrap text-base font-bold tabular-nums">{fmtDate(dateStr)}</span>
                                    <button type="button" disabled={isFuture} onClick={() => void openPopup(dateStr)} className="shrink-0 rounded-lg p-1.5 text-slate-400 hover:bg-blue-50 hover:text-blue-600 disabled:cursor-not-allowed disabled:opacity-30 disabled:hover:bg-transparent disabled:hover:text-slate-400" title={isFuture ? 'Không thể cập nhật công ca trong tương lai' : 'Chỉnh sửa công ca'}><Edit3 className="h-4 w-4" /></button>
                                  </div>
                                  <label className={`mt-2 flex items-start gap-2 text-xs font-semibold leading-4 text-amber-800 ${isFuture ? 'cursor-not-allowed opacity-60' : 'cursor-pointer'}`}>
                                    <input
                                      type="checkbox"
                                      checked={markedDayOff}
                                      disabled={isFuture}
                                      onChange={event => event.target.checked ? void quickDayOff(dateStr) : void openPopup(dateStr, false)}
                                      className="mt-0.5 h-4 w-4 shrink-0 rounded border-slate-300 text-amber-600 disabled:cursor-not-allowed disabled:opacity-40"
                                    />
                                    <span>Tích vào đây nếu là ngày nghỉ</span>
                                  </label>
                                </td>}
                                <td className="font-bold text-slate-700">{entry ? (entry.isDayOff ? 'Ngày nghỉ' : `Ca ${entry.shiftNumber}`) : (markedDayOff ? 'Ngày nghỉ' : '—')}</td>
                                <td className="font-semibold tabular-nums">{entry && !entry.isDayOff ? entry.shiftStart : '—'}</td>
                                <td className="font-semibold tabular-nums">{entry && !entry.isDayOff ? entry.shiftEnd : '—'}</td>
                                <td className="font-bold tabular-nums">{entry && !entry.isDayOff ? <>{fmtHours(entry.workedMinutes)} giờ{entry.isInvigilation && <span className="ml-1.5 inline-flex whitespace-nowrap rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-bold text-amber-800" title={`Ca trông thi: tính ${fmtHours(creditedMinutesOf(entry))} giờ`}>Trông thi x2</span>}</> : '—'}</td>
                                <td>{entry && !entry.isDayOff ? <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-bold ${entry.workMode === 'online' ? 'bg-violet-100 text-violet-700' : 'bg-emerald-100 text-emerald-700'}`}>{modeLabel(entry.workMode)}</span> : '—'}</td>
                                {index === 0 && <td rowSpan={rowSpan} className="align-top text-xs leading-5 text-slate-600">
                                  {logs.map(log => (
                                    <p key={log.id} className="mb-1 flex items-start gap-1 rounded-lg bg-amber-50 px-2 py-1 text-amber-800">
                                      <FileText className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                                      <span className="min-w-0 flex-1">{editLogText(log)}</span>
                                      {isAdmin && <button type="button" onClick={() => void deleteNote(log)} title="Xóa ghi chú" className="shrink-0 rounded p-0.5 text-amber-500 transition hover:bg-rose-100 hover:text-rose-600"><Trash2 className="h-3.5 w-3.5" /></button>}
                                    </p>
                                  ))}
                                  {logs.length === 0 && <span className={!hasEntries && isPast && !defaultDayOff ? 'text-amber-700 dark:text-amber-400 font-semibold' : 'text-slate-300 dark:text-slate-600'}>{!hasEntries && isPast && !defaultDayOff ? 'Chưa có công ca' : '—'}</span>}
                                </td>}
                              </tr>
                            ))}
                            {showDailyTotal && <tr className="bg-emerald-50/40 font-bold">
                              <td colSpan={3} className="text-right text-xs uppercase tracking-wide text-slate-500">Tổng giờ trong ngày</td>
                              <td className="whitespace-nowrap tabular-nums text-emerald-800">{fmtHours(dayTotal)} giờ</td>
                              <td aria-hidden="true">—</td>
                            </tr>}
                          </React.Fragment>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                {/* Mobile Cards View (<md) */}
                <div className="mt-4 md:hidden space-y-3">
                  {loading ? (
                    <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm font-semibold text-slate-400">
                      Đang tải bảng công...
                    </div>
                  ) : (
                    allDates.map(dateStr => {
                      const originalEntries = entriesByDate.get(dateStr) || [];
                      const weekend = isWeekend(dateStr);
                      const hasDayOff = originalEntries.some(e => e.isDayOff);
                      const hasEntries = originalEntries.length > 0;
                      const defaultDayOff = isEffectiveDayOff(dateStr);
                      const markedDayOff = hasDayOff || (!hasEntries && defaultDayOff);
                      const dayTotal = originalEntries.reduce((total, entry) => total + creditedMinutesOf(entry), 0);
                      const isPast = dateStr < todayIso();
                      const isFuture = dateStr > todayIso();
                      const logs = editLogsByDate.get(dateStr) || [];

                      return (
                        <div
                          key={`mobile-${dateStr}`}
                          ref={dateStr === today ? mobileTodayCardRef : undefined}
                          style={dateStr === today && todayHighlighted ? { backgroundColor: 'rgba(224, 242, 254, 0.9)', boxShadow: '0 0 0 2px rgba(56, 189, 248, 0.6)' } : undefined}
                          className={`rounded-2xl border p-4 transition-all shadow-xs ${
                            markedDayOff
                              ? 'border-slate-200 dark:border-slate-800 bg-slate-50/70 dark:bg-slate-900/50'
                              : !hasEntries && isPast && !defaultDayOff
                              ? 'border-amber-200 dark:border-amber-900/50 bg-amber-50/30 dark:bg-amber-950/20'
                              : 'border-[#DDE5EF] dark:border-slate-800 bg-white dark:bg-slate-900'
                          }`}
                        >
                          {/* Header: Date + Status Badge */}
                          <div className="flex items-start justify-between gap-2">
                            <div>
                              <div className="flex items-center gap-2">
                                <span className={`text-base font-bold ${weekend ? 'text-rose-700 dark:text-rose-400' : 'text-[#0F1F33] dark:text-slate-100'}`}>
                                  {weekdayName(dateStr)}
                                </span>
                                <span className="text-sm font-bold tabular-nums text-[#4A5B70] dark:text-slate-300">
                                  {fmtDate(dateStr)}
                                </span>
                              </div>
                            </div>

                            <div className="flex items-center gap-1.5">
                              {markedDayOff ? (
                                <span className="rounded-full bg-slate-100 dark:bg-slate-800 px-2.5 py-0.5 text-xs font-bold text-slate-600 dark:text-slate-300">
                                  Ngày nghỉ
                                </span>
                              ) : hasEntries ? (
                                <span className="rounded-full bg-emerald-100 dark:bg-emerald-950/60 px-2.5 py-0.5 text-xs font-bold text-emerald-800 dark:text-emerald-300 border border-emerald-200/60 dark:border-emerald-800/40">
                                  {fmtHours(dayTotal)} giờ
                                </span>
                              ) : isPast && !defaultDayOff ? (
                                <span className="rounded-full bg-amber-100 dark:bg-amber-950/60 px-2.5 py-0.5 text-xs font-bold text-amber-800 dark:text-amber-300 border border-amber-200/60 dark:border-amber-800/40">
                                  Chưa chấm công
                                </span>
                              ) : (
                                <span className="rounded-full bg-slate-100 dark:bg-slate-800 px-2.5 py-0.5 text-xs font-bold text-slate-400 dark:text-slate-500">
                                  —
                                </span>
                              )}
                              <button
                                type="button"
                                disabled={isFuture}
                                onClick={() => void openPopup(dateStr)}
                                className="flex h-10 w-10 items-center justify-center rounded-xl text-slate-400 hover:bg-blue-50 hover:text-blue-600 disabled:cursor-not-allowed disabled:opacity-30 transition cursor-pointer"
                                title={isFuture ? 'Không thể cập nhật công ca trong tương lai' : 'Chỉnh sửa công ca'}
                                aria-label={`Chỉnh sửa công ca ngày ${dateStr}`}
                              >
                                <Edit3 className="h-4 w-4" />
                              </button>
                            </div>
                          </div>

                          {/* Shifts list */}
                          {!markedDayOff && hasEntries && (
                            <div className="mt-3 space-y-2 border-t border-slate-100 dark:border-slate-800 pt-2.5">
                              {originalEntries.map((entry, idx) => (
                                <div key={entry.id || idx} className="flex items-center justify-between text-xs bg-slate-50 dark:bg-slate-800/60 p-2 rounded-xl border border-slate-100 dark:border-slate-800">
                                  <div>
                                    <span className="font-bold text-slate-700 dark:text-slate-300">Ca {entry.shiftNumber}:</span>{' '}
                                    <span className="tabular-nums font-semibold text-slate-900 dark:text-slate-100">{entry.shiftStart} – {entry.shiftEnd}</span>
                                    <span className="ml-2 tabular-nums text-slate-500 dark:text-slate-400 font-medium">({fmtHours(entry.workedMinutes)}h)</span>
                                    {entry.isInvigilation && <span className="ml-1.5 inline-flex rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-bold text-amber-800">Trông thi x2</span>}
                                  </div>
                                  <span className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-bold ${entry.workMode === 'online' ? 'bg-violet-100 dark:bg-violet-950/60 text-violet-700 dark:text-violet-300 border border-violet-200/60 dark:border-violet-800/40' : 'bg-emerald-100 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-300 border border-emerald-200/60 dark:border-emerald-800/40'}`}>
                                    {modeLabel(entry.workMode)}
                                  </span>
                                </div>
                              ))}
                            </div>
                          )}

                          {/* Quick Day Off Checkbox */}
                          <div className="mt-3 flex items-center justify-between border-t border-slate-100 dark:border-slate-800 pt-2 text-xs">
                            <label className={`flex items-center gap-2 font-semibold text-amber-800 dark:text-amber-300 min-h-[44px] ${isFuture ? 'cursor-not-allowed opacity-60' : 'cursor-pointer'}`}>
                              <input
                                type="checkbox"
                                checked={markedDayOff}
                                disabled={isFuture}
                                onChange={event => event.target.checked ? void quickDayOff(dateStr) : void openPopup(dateStr, false)}
                                className="h-4 w-4 shrink-0 rounded border-slate-300 dark:border-slate-700 text-amber-600 disabled:cursor-not-allowed disabled:opacity-40"
                              />
                              <span>Ngày nghỉ</span>
                            </label>

                            {logs.length > 0 && (
                              <span className="text-[11px] text-slate-400 italic">
                                {logs.length} ghi chú
                              </span>
                            )}
                          </div>

                          {/* Notes */}
                          {logs.length > 0 && (
                            <div className="mt-2 space-y-1">
                              {logs.map(log => (
                                <div key={log.id} className="flex items-start gap-1 rounded-lg bg-amber-50 px-2 py-1 text-xs text-amber-800">
                                  <FileText className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                                  <span className="min-w-0 flex-1">{editLogText(log)}</span>
                                  {isAdmin && (
                                    <button
                                      type="button"
                                      onClick={() => void deleteNote(log)}
                                      title="Xóa ghi chú"
                                      className="shrink-0 p-1 text-amber-500 hover:text-rose-600 cursor-pointer"
                                    >
                                      <Trash2 className="h-3.5 w-3.5" />
                                    </button>
                                  )}
                                </div>
                              ))}
                            </div>
                          )}
                        </div>
                      );
                    })
                  )}
                </div>
              </div>

              {/* Fixed right rail: summary and monthly Sheet link stay together. */}
              <div className="space-y-4 xl:sticky xl:top-28 xl:max-h-[calc(100dvh-8rem)] xl:overflow-y-auto">
                <aside className="rounded-2xl border bg-white p-5 shadow-sm">
                  <p className="text-xs font-bold uppercase text-emerald-700 dark:text-emerald-400">Tổng quan{selectedEmpName ? ` — ${selectedEmpName}` : ''}</p>
                  <h2 className="mt-1 text-xl font-extrabold">Tháng {fmtMonthLabel(month)}</h2>
                  <p className="mt-1 text-sm font-semibold text-slate-500">Tính đến hết {weekdayLongName(summaryCutoff)}, ngày {fmtDate(summaryCutoff)}</p>
                  <div className="mt-5 space-y-5">
                    <div className="flex items-center gap-3"><div className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-emerald-100 text-emerald-700"><Clock className="h-5 w-5" /></div><div><p className="text-2xl font-extrabold">{fmtHours(summary.totalMinutes)} giờ</p><p className="text-xs text-slate-500">Tổng giờ làm</p></div></div>
                    <div className="flex items-center gap-3"><div className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-blue-100 text-blue-700"><MapPin className="h-5 w-5" /></div><div><p className="text-2xl font-extrabold">{fmtHours(summary.offlineMinutes)} giờ</p><p className="text-xs text-slate-500">Trực tiếp</p></div></div>
                    <div className="flex items-center gap-3"><div className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-violet-100 text-violet-700"><Laptop className="h-5 w-5" /></div><div><p className="text-2xl font-extrabold">{fmtHours(summary.onlineMinutes)} giờ</p><p className="text-xs text-slate-500">Online</p></div></div>
                    {summary.invigilationShifts > 0 && <div className="flex items-center gap-3"><div className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-amber-100 text-amber-700"><ClipboardCheck className="h-5 w-5" /></div><div className="min-w-0"><p className="text-2xl font-extrabold">{fmtHours(summary.invigilationCreditedMinutes)} giờ</p><p className="text-xs text-slate-500">Trông thi Chủ nhật (x2)</p><p className="text-[11px] text-slate-400">{summary.invigilationShifts} ca · thực tế {fmtHours(summary.invigilationMinutes)} giờ · đã cộng vào Tổng giờ</p></div></div>}
                    {trainingSummary && <>
                      <div className="border-t border-slate-100 pt-5"><div className="flex items-center gap-3"><div className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-cyan-100 text-cyan-700"><Users className="h-5 w-5" /></div><div><p className="text-2xl font-extrabold">{trainingSummary.instructorSessions}</p><p className="text-xs text-slate-500">Số buổi tập huấn (Giảng viên)</p></div></div></div>
                      <div className="flex items-center gap-3"><div className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-amber-100 text-amber-700"><UserCheck className="h-5 w-5" /></div><div><p className="text-2xl font-extrabold">{trainingSummary.supportSessions}</p><p className="text-xs text-slate-500">Số buổi hỗ trợ tập huấn (Nhân viên hỗ trợ)</p></div></div>
                    </>}
                  </div>
                </aside>
              </div>
            </div>
          </>)}
        </div>
      </main>

      {/* ---------- Popup ---------- */}
      {popupOpen && createPortal(
        <div className="fixed inset-0 z-[10000] flex items-center justify-center bg-black/40 p-4 backdrop-blur-sm" onClick={e => { if (e.target === e.currentTarget) closePopup(); }}>
          <div role="dialog" aria-modal="true" aria-label="Chỉnh sửa công ca" className="w-full min-w-0 max-w-3xl rounded-2xl border bg-white shadow-2xl">
            <div className="flex items-center justify-between border-b px-6 py-4">
              <div>
                <p className="text-xs font-bold uppercase text-emerald-600">{isEdit ? 'Chỉnh sửa' : 'Thêm mới'}</p>
                <h2 className="mt-0.5 text-lg font-extrabold">Công ca ngày {fmtDate(popupDate)}</h2>
              </div>
              <button type="button" onClick={() => setPopupOpen(false)} className="grid h-8 w-8 place-items-center rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-700"><X className="h-5 w-5" /></button>
            </div>

            <div className="max-h-[70vh] overflow-y-auto px-6 py-5">
              {popupLoading ? <p role="status" className="py-8 text-center text-sm text-slate-500">Đang tải công ca…</p> : <>
              {/* Date picker + day off */}
              <div className="grid grid-cols-2 gap-4">
                <label className="block"><span className="mb-1 block text-sm font-bold">Ngày</span><input type="date" max={todayIso()} className="ft-input" value={popupDate} onChange={e => { setPopupDate(e.target.value); void openPopup(e.target.value); }} /></label>
                <div className="flex items-end pb-0.5">
                  <label className="flex items-center gap-2 text-sm font-bold">
                    <input type="checkbox" checked={isDayOff} onChange={e => {
                      const checked = e.target.checked;
                      setIsDayOff(checked);
                      if (!checked && shifts.length === 0) {
                        const mode = (prefill?.defaultWorkMode || 'direct') as 'direct' | 'online';
                        setShifts([{ start: '08:00', end: '12:00', workMode: mode }]);
                      }
                    }} className="h-4 w-4 rounded border-slate-300 text-emerald-600" />
                    <Moon className="h-4 w-4 text-amber-600" /> Tích vào đây nếu là ngày nghỉ
                  </label>
                </div>
              </div>

              {/* Shift rows */}
              {!isDayOff && (
                <div className="mt-5 space-y-3">
                  <p className="text-xs font-bold uppercase text-slate-500">Các ca làm việc</p>
                  {shifts.map((shift, idx) => (
                    <div key={idx} className="grid grid-cols-[minmax(0,1fr)_auto] sm:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_auto] items-start gap-3 rounded-xl border bg-slate-50 px-4 py-3">
                      <div className="grid min-w-0 grid-cols-2 gap-3">
                        <label><span className="mb-1 block text-xs font-bold text-slate-500">Bắt đầu (24h)</span><Time24Input label="Bắt đầu" value={shift.start} onChange={value => updateShift(idx, 'start', value)} /></label>
                        <label><span className="mb-1 block text-xs font-bold text-slate-500">Kết thúc (24h)</span><Time24Input label="Kết thúc" value={shift.end} onChange={value => updateShift(idx, 'end', value)} /></label>
                      </div>
                      <div className="col-span-2 min-w-0 sm:col-span-1">
                        <span className="mb-1 block text-xs font-bold text-slate-500">Hình thức</span>
                        <div className={`grid gap-1.5 ${invigilationAvailable ? 'grid-cols-3' : 'grid-cols-2'}`}>
                          <button type="button" onClick={() => updateShift(idx, 'workMode', 'direct')} className={`flex items-center justify-center gap-1 rounded-lg border px-2 py-2 text-xs font-bold transition ${shift.workMode === 'direct' ? 'border-emerald-300 bg-emerald-100 text-emerald-800' : 'border-slate-200 bg-white text-slate-500 hover:border-emerald-200'}`}><MapPin className="h-3 w-3" />Trực tiếp</button>
                          <button type="button" onClick={() => updateShift(idx, 'workMode', 'online')} className={`flex items-center justify-center gap-1 rounded-lg border px-2 py-2 text-xs font-bold transition ${shift.workMode === 'online' ? 'border-blue-300 bg-blue-100 text-blue-800' : 'border-slate-200 bg-white text-slate-500 hover:border-blue-200'}`}><Globe className="h-3 w-3" />Online</button>
                          {invigilationAvailable && (
                            <button
                              type="button"
                              role="checkbox"
                              aria-checked={Boolean(shift.invigilation)}
                              disabled={shift.workMode !== 'direct'}
                              onClick={() => updateShift(idx, 'invigilation', !shift.invigilation)}
                              title={shift.workMode === 'direct' ? 'Ca trông thi Chủ nhật: tính x2 giờ' : 'Chỉ áp dụng cho ca trực tiếp'}
                              className={`flex items-center justify-center gap-1 rounded-lg border px-2 py-2 text-xs font-bold transition disabled:cursor-not-allowed disabled:opacity-40 ${shift.invigilation ? 'border-amber-300 bg-amber-100 text-amber-800' : 'border-slate-200 bg-white text-slate-500 hover:border-amber-200'}`}
                            >
                              <span className={`grid h-3.5 w-3.5 shrink-0 place-items-center rounded border ${shift.invigilation ? 'border-amber-600 bg-amber-600 text-white' : 'border-slate-300 bg-white'}`} aria-hidden="true">{shift.invigilation && <svg viewBox="0 0 12 12" className="h-2.5 w-2.5"><path d="M2.5 6.5l2.2 2.2 4.8-5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" /></svg>}</span>
                              Ca trông thi
                            </button>
                          )}
                        </div>
                        {invigilationAvailable && shift.invigilation && <p className="mt-1 text-[11px] font-semibold text-amber-700">Tính x2: {fmtHours(shiftMinutes(shift) * INVIGILATION_MULTIPLIER)} giờ</p>}
                      </div>
                      <div className="flex items-end pb-1">
                        {shifts.length > 1 && <button type="button" onClick={() => removeShift(idx)} className="rounded-lg p-1.5 text-rose-400 hover:bg-rose-50 hover:text-rose-600"><Trash2 className="h-4 w-4" /></button>}
                      </div>
                    </div>
                  ))}
                  {shifts.length < 10 && (
                    <button type="button" onClick={addShift} className="flex w-full items-center justify-center gap-2 rounded-xl border-2 border-dashed border-slate-300 py-2.5 text-sm font-bold text-slate-500 transition hover:border-emerald-400 hover:text-emerald-700"><Plus className="h-4 w-4" />Thêm ca</button>
                  )}
                </div>
              )}

              {/* Edit logs for this date */}
              {prefill?.editLogs && prefill.editLogs.filter(hasScheduleChange).length > 0 && (
                <div className="mt-4">
                  <p className="text-xs font-bold text-slate-500"><FileText className="mr-1 inline h-3.5 w-3.5" />Lịch sử chỉnh sửa ngày này</p>
                  <div className="mt-1.5 max-h-28 space-y-1 overflow-y-auto">
                    {prefill.editLogs.filter(hasScheduleChange).map(log => (
                      <div key={log.id} className="rounded-lg border bg-slate-50 px-3 py-1.5 text-xs">
                        <p className="text-slate-600">{editLogText(log)}</p>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {popupError && <div className="mt-4 rounded-lg bg-rose-50 px-3 py-2 text-sm font-bold text-rose-700">{popupError}{!prefill && <button type="button" onClick={() => { popupOpenKeyRef.current = null; void openPopup(popupDate); }} className="ml-3 underline">Thử tải lại</button>}</div>}
              </>}
            </div>

            <div className="flex items-center justify-end gap-2 border-t px-6 py-4">
              <button type="button" onClick={() => setPopupOpen(false)} className="ft-btn ft-btn-secondary">Hủy</button>
              <button type="button" onClick={() => void saveTimesheet()} disabled={saving || popupLoading || !prefill || popupDate > todayIso() || (!isDayOff && shifts.length === 0)} className="ft-btn ft-btn-primary">
                {saving ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
                {saving ? 'Đang lưu...' : 'Lưu'}
              </button>
            </div>
          </div>
        </div>
      , document.body)}

      {/* Toast */}
      {notice && <div className="fixed bottom-5 left-1/2 z-50 flex -translate-x-1/2 items-center gap-2 rounded-xl bg-emerald-800 px-4 py-3 text-sm font-bold text-white shadow-2xl" role="status"><UserCheck className="h-4 w-4 text-emerald-300" />{notice}</div>}
    </div>
  );
}
