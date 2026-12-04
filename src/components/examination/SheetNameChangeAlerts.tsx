import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle } from 'lucide-react';
import ModalDialog from '../ui/ModalDialog';
import type { Candidate } from './types';

type SheetProfile = Partial<Record<'name' | 'birth_date' | 'identity' | 'email' | 'phone' | 'parent' | 'school' | 'class_name' | 'grade' | 'city' | 'ward' | 'nationality' | 'address', string>>;
type NameChange = { id: number; sessionId: string; sheetTab: string; sheetRow: number | null; oldName: string; newName: string; sheetProfile: SheetProfile; createdAt: string; candidate: Candidate };

const FIELDS: { key: keyof SheetProfile; label: string; web: keyof Candidate; wide?: boolean }[] = [
  { key: 'birth_date', label: 'Ngày sinh', web: 'birthDate' },
  { key: 'identity', label: 'Số CCCD/Hộ chiếu', web: 'identity' },
  { key: 'phone', label: 'Số điện thoại', web: 'phone' },
  { key: 'email', label: 'Email', web: 'email' },
  { key: 'parent', label: 'Họ tên phụ huynh', web: 'parent' },
  { key: 'school', label: 'Trường', web: 'school' },
  { key: 'class_name', label: 'Lớp', web: 'className' },
  { key: 'grade', label: 'Khối', web: 'grade' },
  { key: 'address', label: 'Địa chỉ', web: 'address', wide: true },
];

const displayDate = (value?: string) => {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value || '');
  return match ? `${match[3]}/${match[2]}/${match[1]}` : value || '';
};
const shown = (key: keyof SheetProfile, value?: string) => (key === 'birth_date' ? displayDate(value) : value || '');
const same = (a?: string, b?: string) => (a || '').trim().replace(/\s+/g, ' ').toLowerCase() === (b || '').trim().replace(/\s+/g, ' ').toLowerCase();

const fieldClass = 'mt-1 w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-sm font-semibold text-slate-800';

function ChangeForm({ change, busy, error, onResolve, onClose }: { change: NameChange; busy: boolean; error: string; onResolve: (action: 'confirm' | 'reject') => void; onClose: () => void }) {
  const candidate = change.candidate;
  const where = `tab ${change.sheetTab || 'khảo thí'}${change.sheetRow ? `, dòng ${change.sheetRow}` : ''}`;
  const contests = candidate.participations || [];
  return (
    <ModalDialog title="Xác nhận đổi họ tên thí sinh" onClose={onClose} wide wideClassName="max-w-3xl">
      <form className="space-y-5 px-6 py-5" onSubmit={(event) => { event.preventDefault(); onResolve('confirm'); }}>
        <p className="text-sm text-slate-600">
          Hồ sơ <b className="text-slate-900">{candidate.code}</b> vừa bị đổi họ tên trên Sheet ({where}). Kiểm tra thông tin bên dưới trước khi xác nhận.
        </p>
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block text-xs font-bold uppercase tracking-wide text-slate-500">Họ tên trước khi đổi (trên web)
            <input readOnly className={fieldClass} value={change.oldName} />
          </label>
          <label className="block text-xs font-bold uppercase tracking-wide text-amber-700">Họ tên mới trên Sheet
            <input readOnly className={`${fieldClass} border-amber-300 bg-amber-50 text-amber-950`} value={change.newName} />
          </label>
        </div>
        <fieldset className="rounded-xl border border-slate-200 p-4">
          <legend className="px-1 text-xs font-bold uppercase tracking-wide text-slate-500">Thông tin của thí sinh</legend>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block text-xs font-bold text-slate-500">Mã hồ sơ
              <input readOnly className={fieldClass} value={candidate.code} />
            </label>
            {FIELDS.map((field) => {
              const before = shown(field.key, String(candidate[field.web] || ''));
              const after = shown(field.key, change.sheetProfile[field.key]);
              const differs = Boolean(after) && !same(before, after);
              return (
                <label key={field.key} className={`block text-xs font-bold text-slate-500 ${field.wide ? 'sm:col-span-2' : ''}`}>{field.label}
                  <input readOnly className={`${fieldClass} ${differs ? 'border-amber-300 bg-amber-50' : ''}`} value={differs ? after : before || after} />
                  {differs && <span className="mt-1 block text-xs font-medium text-slate-500">Trên web hiện là: {before || 'chưa có'}</span>}
                </label>
              );
            })}
          </div>
        </fieldset>
        <div>
          <p className="text-xs font-bold uppercase tracking-wide text-slate-500">Cuộc thi đang tham gia</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {contests.length ? contests.map((item) => (
              <span key={item.sessionId} className="rounded-full bg-slate-100 px-3 py-1 text-xs font-bold text-slate-700">{item.sessionName || item.sessionCode}{item.sessionTime ? ` · ${item.sessionTime}` : ''}</span>
            )) : <span className="text-sm text-slate-500">Chưa tham gia kỳ nào.</span>}
          </div>
        </div>
        {error && <p role="alert" className="rounded-lg bg-red-50 px-3 py-2 text-sm font-semibold text-red-700">{error}</p>}
        <div className="flex flex-col-reverse gap-2 border-t pt-4 sm:flex-row sm:justify-end">
          <button type="button" disabled={busy} onClick={() => onResolve('reject')} className="rounded-xl border border-slate-300 px-4 py-2.5 text-sm font-bold text-slate-700 hover:bg-slate-50 disabled:opacity-50">
            Không xác nhận, giữ “{change.oldName}”
          </button>
          <button type="submit" disabled={busy} className="rounded-xl bg-[#001e40] px-4 py-2.5 text-sm font-bold text-white hover:bg-[#0a2d57] disabled:opacity-50">
            {busy ? 'Đang lưu…' : `Xác nhận đổi thành “${change.newName}”`}
          </button>
        </div>
        <p className="text-xs text-slate-500">Không xác nhận thì web giữ họ tên cũ và ghi lại lên Sheet.</p>
      </form>
    </ModalDialog>
  );
}

/** Cảnh báo họ tên thí sinh bị đổi trên Sheet, chờ xác nhận (chốt 04/12/2026). */
export default function SheetNameChangeAlerts({ idToken, onResolved }: { idToken?: string | null; onResolved?: (candidate: Candidate) => void }) {
  const [changes, setChanges] = useState<NameChange[]>([]);
  const [open, setOpen] = useState<NameChange | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    if (!idToken) return;
    try {
      const response = await fetch('/api/examination/sheet-name-changes', { headers: { Authorization: `Bearer ${idToken}` } });
      if (!response.ok) return;
      const data = await response.json();
      setChanges(Array.isArray(data.items) ? data.items : []);
    } catch {
      // Cảnh báo phụ: lỗi mạng không chặn trang.
    }
  }, [idToken]);

  useEffect(() => {
    load();
    const timer = window.setInterval(load, 120000);
    window.addEventListener('focus', load);
    return () => { window.clearInterval(timer); window.removeEventListener('focus', load); };
  }, [load]);

  const resolve = async (action: 'confirm' | 'reject') => {
    if (!open || !idToken) return;
    setBusy(true);
    setError('');
    try {
      const response = await fetch(`/api/examination/sheet-name-changes/${open.id}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${idToken}` }, body: JSON.stringify({ action }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok && response.status !== 409) throw new Error(data.error || 'Không lưu được, thử lại.');
      if (data.candidate) onResolved?.(data.candidate);
      setChanges((list) => list.filter((item) => item.id !== open.id));
      setOpen(null);
    } catch (exc) {
      setError(exc instanceof Error ? exc.message : 'Không lưu được, thử lại.');
    } finally {
      setBusy(false);
    }
  };

  if (!changes.length) return null;
  return (
    <>
      <div className="mb-5 space-y-2" role="status">
        {changes.map((change) => (
          <button key={change.id} type="button" onClick={() => { setError(''); setOpen(change); }}
            className="flex w-full items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-left text-sm text-amber-950 hover:bg-amber-100 focus-visible:outline focus-visible:outline-2 focus-visible:outline-amber-500">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" aria-hidden />
            <span>
              Thí sinh <b>{change.oldName}</b> ({change.candidate.code}) vừa bị đổi tên trong Sheet thành <b>{change.newName}</b>, vui lòng kiểm tra và xác nhận.
            </span>
          </button>
        ))}
      </div>
      {open && <ChangeForm change={open} busy={busy} error={error} onResolve={resolve} onClose={() => setOpen(null)} />}
    </>
  );
}
