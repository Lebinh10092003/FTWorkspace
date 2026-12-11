import { useMemo, useState } from 'react';
import ExamDialog from './ExamDialog';
import { batchDates, resultBatchDate } from './rounds';
import { formatBirthDate } from './ui';
import type { Candidate, CandidateExamHistory, ExaminationSession, SessionRound } from './types';

export type BulkMode = 'move' | 'transfer' | 'remove' | 'remove-batch';
export type BulkEntry = { candidate: Candidate; result?: CandidateExamHistory };

const TITLES: Record<BulkMode, string> = { move: 'Chuyển đợt cho nhiều thí sinh', transfer: 'Đổi cuộc thi cho nhiều thí sinh', remove: 'Gỡ nhiều thí sinh khỏi kỳ thi', 'remove-batch': 'Gỡ đợt thi của nhiều thí sinh' };
const ACTIONS: Record<BulkMode, string> = { move: 'Chuyển đợt', transfer: 'Đổi cuộc thi', remove: 'Gỡ khỏi kỳ thi', 'remove-batch': 'Gỡ đợt đã chọn' };

/** Một thao tác cho nhiều thí sinh đã chọn: chạy lần lượt từng em, em lỗi không chặn các em khác. */
export default function BulkRosterDialog({ mode, entries, session, sessions, round, idToken, onClose, onDone }: {
  mode: BulkMode;
  entries: BulkEntry[];
  session: ExaminationSession;
  sessions?: ExaminationSession[];
  round?: SessionRound;
  idToken?: string | null;
  onClose: () => void;
  onDone: () => void;
}) {
  const [examDate, setExamDate] = useState('');
  const [targetId, setTargetId] = useState('');
  const [confirmed, setConfirmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number; failures: { name: string; message: string }[] } | null>(null);
  const [pending, setPending] = useState<BulkEntry[]>(entries);
  const dates = batchDates(round);
  const targets = useMemo(() => (sessions || []).filter(item => item.id !== session.id && (!session.time || item.time === session.time))
    .sort((a, b) => a.code.localeCompare(b.code, 'vi')), [sessions, session]);
  const ready = mode === 'move' ? Boolean(examDate) : mode === 'transfer' ? Boolean(targetId) && confirmed : confirmed;

  const request = async (path: string, init: RequestInit) => {
    const response = await fetch(`/api/examination${path}`, { ...init, headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${idToken || ''}` } });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(body.error || 'Không thực hiện được.');
  };

  const run = async () => {
    if (!ready || busy) return;
    setBusy(true);
    const failures: { name: string; message: string }[] = [];
    const failed: BulkEntry[] = [];
    let done = 0;
    const total = pending.length;
    for (const entry of pending) {
      const { candidate, result } = entry;
      const base = `/candidates/${encodeURIComponent(candidate.code)}/sessions/${encodeURIComponent(session.id)}`;
      try {
        if (mode === 'move') {
          const from = round && result ? resultBatchDate(round, result) : '';
          if (from === examDate) {
            done += 1;
            setProgress({ done, total, failures });
            continue; // Đã ở đợt này.
          }
          await request(`${base}/batches`, { method: 'POST', body: JSON.stringify({
            roundId: round?.id, examDate, ...(result?.id ? { moveFromResultId: result.id, moveFromExamDate: from } : {}),
          }) });
        } else if (mode === 'transfer') {
          await request(`${base}/transfer`, { method: 'POST', body: JSON.stringify({ targetSessionId: targetId, examDate: '', examRoom: null }) });
        } else if (mode === 'remove-batch') {
          const day = round && result ? resultBatchDate(round, result) : '';
          if (!result?.id || !dates.includes(day)) throw new Error('Hãy chọn đúng đợt thi cần gỡ.');
          await request(`/round-results/${encodeURIComponent(result.id)}?examDate=${encodeURIComponent(day)}`, { method: 'DELETE' });
        } else {
          await request(base, { method: 'DELETE' });
        }
      } catch (error) {
        failures.push({ name: `${candidate.name} (${candidate.code})`, message: error instanceof Error ? error.message : 'Không thực hiện được.' });
        failed.push(entry);
      }
      done += 1;
      setProgress({ done, total, failures: [...failures] });
    }
    setBusy(false);
    setPending(failed);
    onDone();
    if (!failures.length) onClose();
  };

  const field = 'mt-1 min-h-11 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm focus-visible:outline-2 focus-visible:outline-blue-700';
  return <ExamDialog open title={TITLES[mode]} description={`${entries.length} thí sinh · ${session.code}`} onClose={onClose} onSubmit={run}
    busy={busy} submitLabel={progress && !busy ? `Chạy lại ${pending.length} em còn lỗi` : `${ACTIONS[mode]} (${pending.length})`} submitDisabled={!ready || !pending.length}>
    <div className="grid gap-4">
      <ul className="max-h-40 overflow-y-auto rounded-xl border border-slate-200 bg-slate-50 p-3 text-sm">
        {entries.map(({ candidate, result }) => <li key={`${candidate.code}-${result?.id || ''}`} className="py-0.5">
          <b>{candidate.name}</b> <span className="font-mono text-xs text-slate-500">{candidate.code}</span>
          {round && result && (mode === 'move' || mode === 'remove-batch') ? <span className="text-slate-500"> · đang ở {formatBirthDate(resultBatchDate(round, result))}</span> : null}
        </li>)}
      </ul>
      {mode === 'move' && <fieldset className="grid gap-2">
        <legend className="mb-1 text-sm font-bold text-[#001e40]">Chuyển sang đợt</legend>
        {dates.map((day, index) => <label key={day} className={`flex min-h-11 items-center gap-3 rounded-lg border px-3 py-2 text-sm ${examDate === day ? 'border-sky-700 bg-sky-50' : 'border-slate-200'}`}>
          <input type="radio" name="bulk-batch" checked={examDate === day} onChange={() => setExamDate(day)} />
          <span className="font-bold">Đợt {index + 1}</span><span>{formatBirthDate(day)}</span>
        </label>)}
        <p className="text-xs text-slate-500">SBD đi theo thí sinh. Em đã có phòng thi, điểm hoặc kết quả ở đợt cũ sẽ báo lỗi riêng, các em khác vẫn được chuyển.</p>
      </fieldset>}
      {mode === 'transfer' && <>
        <label className="text-sm font-bold">Cuộc thi mới
          <select className={field} value={targetId} onChange={event => setTargetId(event.target.value)}>
            <option value="">Chọn cuộc thi…</option>
            {targets.map(item => <option key={item.id} value={item.id}>{item.code} · {item.name}</option>)}
          </select>
        </label>
        <p className="rounded-xl border border-sky-100 bg-sky-50 p-3 text-sm text-slate-700">Giữ hồ sơ, đơn vị đăng ký và lệ phí. Bỏ SBD, phòng và kết quả ở {session.code}. Em đã đăng ký cuộc thi mới sẽ báo lỗi riêng.</p>
      </>}
      {mode === 'remove-batch' && <p className="rounded-xl border border-rose-100 bg-rose-50 p-3 text-sm text-rose-900">Mỗi em chỉ được gỡ khỏi đợt ghi cạnh tên. Lượt đăng ký và kết quả các đợt khác vẫn được giữ.</p>}
      {mode === 'remove' && <p className="rounded-xl border border-rose-100 bg-rose-50 p-3 text-sm text-rose-900">Gỡ các em khỏi {session.code}: bỏ lượt đăng ký và kết quả các vòng của kỳ này, dòng trên tab Sheet {session.code} được xóa. Hồ sơ chung của thí sinh vẫn giữ trên hệ thống.</p>}
      {mode !== 'move' && <label className="flex min-h-11 items-start gap-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2.5 text-sm text-amber-950">
        <input className="mt-0.5 h-4 w-4 shrink-0" type="checkbox" checked={confirmed} onChange={event => setConfirmed(event.target.checked)} />
        <span>Tôi đã kiểm tra danh sách {entries.length} thí sinh ở trên.</span>
      </label>}
      {progress && <div role="status" className="rounded-xl border border-slate-200 p-3 text-sm">
        <p className="font-bold">Đã xử lý {progress.done}/{progress.total}{progress.failures.length ? ` · ${progress.failures.length} lỗi` : ''}</p>
        {progress.failures.length > 0 && <ul className="mt-2 space-y-1 text-rose-700">{progress.failures.map(item => <li key={item.name}><b>{item.name}:</b> {item.message}</li>)}</ul>}
      </div>}
    </div>
  </ExamDialog>;
}
