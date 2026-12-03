import { useCallback, useEffect, useState } from 'react';
import { BadgeCheck, LoaderCircle } from 'lucide-react';
import type { ExaminationSession } from './types';

type Item = { code: string; name: string; sbd?: string; reason?: string };
type Plan = {
  academicYear: string; sessions: string[]; existing: number; adopt: number; assign: Item[]; assignCount: number;
  missing: Item[]; conflicts: Item[]; roundsToFill: number; nextSequence: number; filled?: number;
};

/** SBD FermatTech của năm học: "FT" + năm sinh + số thứ tự; một số cho mọi vòng, mọi cuộc thi FT. */
export default function ContestNumberPanel({ session, idToken, onApplied }: { session: ExaminationSession; idToken?: string | null; onApplied?: () => void }) {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [done, setDone] = useState('');
  const headers = useCallback((): Record<string, string> => ({ 'Content-Type': 'application/json', ...(idToken ? { Authorization: `Bearer ${idToken}` } : {}) }), [idToken]);
  const load = useCallback(async () => {
    setBusy(true); setError('');
    try {
      const response = await fetch(`/api/examination/contest-numbers?sessionId=${encodeURIComponent(session.id)}`, { headers: headers() });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Không tải được số báo danh.');
      setPlan(data);
    } catch (cause) {
      setError((cause instanceof Error && cause.message) || 'Không tải được số báo danh.');
    } finally { setBusy(false); }
  }, [session.id, headers]);
  useEffect(() => { void load(); }, [load]);
  const apply = async () => {
    setBusy(true); setError(''); setDone('');
    try {
      const response = await fetch('/api/examination/contest-numbers', { method: 'POST', body: JSON.stringify({ sessionId: session.id }), headers: headers() });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || 'Không cấp được số báo danh.');
      setDone(`Đã giữ ${data.adopt} SBD có sẵn, cấp mới ${data.assignCount} SBD và điền ${data.filled} ô SBD trong các vòng thi. Sheet khảo thí sẽ được cập nhật theo.`);
      onApplied?.();
      await load();
    } catch (cause) {
      setError((cause instanceof Error && cause.message) || 'Không cấp được số báo danh.');
      setBusy(false);
    }
  };
  const pending = plan ? plan.adopt + plan.assignCount + plan.roundsToFill : 0;

  return <section className="rounded-xl border border-slate-200 bg-white p-5 sm:col-span-2 lg:col-span-4" aria-labelledby={`sbd-${session.id}`}>
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <h3 id={`sbd-${session.id}`} className="flex items-center gap-2 text-base font-extrabold text-[#001e40]"><BadgeCheck className="h-5 w-5 text-emerald-600" />Số báo danh FermatTech{plan ? ` · năm học ${plan.academicYear}` : ''}</h3>
        <p className="mt-1 text-sm text-slate-600">Mỗi học sinh một SBD cho mọi vòng và mọi cuộc thi FT trong năm: <b>FT</b> + 2 số cuối năm sinh + 4 số thứ tự đăng ký (ví dụ FT150478). Học sinh mới đăng ký được cấp tự động; SBD đã có trên Sheet được giữ nguyên.</p>
      </div>
      <button type="button" disabled={busy || !plan || pending === 0} onClick={() => void apply()} className="ft-primary disabled:opacity-50">{busy ? <LoaderCircle className="h-4 w-4 animate-spin" /> : null}{pending ? 'Cấp SBD' : 'Đã đủ SBD'}</button>
    </div>
    {error && <p role="alert" className="mt-3 rounded-lg bg-rose-50 p-3 text-sm text-rose-700">{error}</p>}
    {done && <p role="status" className="mt-3 rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">{done}</p>}
    {plan && <>
      <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{[
        ['Đã có SBD trên web', plan.existing],
        ['SBD có sẵn trên Sheet sẽ giữ', plan.adopt],
        ['Học sinh sẽ cấp mới', plan.assignCount],
        ['Ô SBD trong vòng thi sẽ điền', plan.roundsToFill],
      ].map(([label, value]) => <div key={label} className="rounded-lg bg-slate-50 p-3"><p className="text-xs font-bold text-slate-600">{label}</p><b className="mt-1 block text-2xl text-[#001e40]">{Number(value).toLocaleString('vi-VN')}</b></div>)}</div>
      <p className="mt-2 text-xs text-slate-500">Áp dụng cho: {plan.sessions.join(' · ') || '—'}. Số thứ tự tiếp theo: {String(plan.nextSequence).padStart(4, '0')}.</p>
      {plan.assignCount > 0 && <details className="mt-3 text-sm"><summary className="cursor-pointer font-bold text-[#001e40]">Xem SBD sẽ cấp mới ({plan.assignCount})</summary><ul className="mt-2 grid gap-1 sm:grid-cols-2 lg:grid-cols-3">{plan.assign.map(item => <li key={item.code}><b>{item.sbd}</b> · {item.code} · {item.name}</li>)}</ul></details>}
      {plan.conflicts.length > 0 && <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900"><b>Cần xem lại ({plan.conflicts.length})</b><ul className="mt-1 space-y-0.5">{plan.conflicts.map((item, index) => <li key={`${item.code}-${index}`}>{item.code} · {item.name}: {item.reason}</li>)}</ul></div>}
      {plan.missing.length > 0 && <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-800"><b>Chưa cấp được ({plan.missing.length})</b> — bổ sung ngày sinh hoặc khối lớp rồi bấm lại.<ul className="mt-1 space-y-0.5">{plan.missing.map(item => <li key={item.code}>{item.code} · {item.name}</li>)}</ul></div>}
    </>}
  </section>;
}
