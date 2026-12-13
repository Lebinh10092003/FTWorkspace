
import { useCallback, useEffect, useState } from 'react';
import ConfirmModal from '../ConfirmModal';

type Correction = {
  id: string; code: string; name: string; competition: string; session: string;
  label: string; manual: boolean; previousValue: string; currentValue: string; proposedValue: string; createdAt: string;
};
type Queue = { canReview: boolean; pending: number; requests: Correction[] };

export default function LookupCorrectionQueue({ token }: { token: string }) {
  const [queue, setQueue] = useState<Queue | null>(null);
  const [error, setError] = useState('');
  const [choice, setChoice] = useState<{ item: Correction; action: 'approve' | 'reject' } | null>(null);

  const fetchQueue = useCallback(async () => {
    try {
      setError('');
      const response = await fetch('/api/examination/lookup/corrections', {
        headers: { Authorization: 'Bearer ' + token }, cache: 'no-store',
      });
      if (!response.ok) throw new Error('Không tải được yêu cầu chỉnh sửa.');
      setQueue(await response.json());
    } catch (problem) { setError(problem instanceof Error ? problem.message : 'Không tải được yêu cầu chỉnh sửa.'); }
  }, [token]);
  useEffect(() => { if (token) void fetchQueue(); }, [fetchQueue, token]);

  const review = async () => {
    if (!choice) return;
    try {
      const response = await fetch('/api/examination/lookup/corrections/' + choice.item.id, {
        method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + token },
        body: JSON.stringify({ action: choice.action }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || 'Không xử lý được yêu cầu.');
      await fetchQueue();
    } catch (problem) { setError(problem instanceof Error ? problem.message : 'Không xử lý được yêu cầu.'); }
    finally { setChoice(null); }
  };

  const rejecting = choice?.action === 'reject';
  const button = 'min-h-11 rounded-lg border border-slate-300 px-3 text-sm font-bold text-[#17385e] hover:bg-sky-50';
  return <section id="lookup-corrections" className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="text-lg font-extrabold text-[#001e40]">Yêu cầu chỉnh sửa thông tin dự thi{queue ? ' (' + queue.pending + ' chờ duyệt)' : ''}</h2>
      <button type="button" onClick={() => void fetchQueue()} className={button}>Tải lại</button>
    </div>
    {error && <p role="alert" className="mt-2 text-sm font-semibold text-rose-700">{error}</p>}
    {!queue && !error && <p role="status" className="mt-2 text-sm">Đang tải yêu cầu…</p>}
    {queue && queue.pending === 0 && <p className="mt-2 text-sm text-slate-600">Chưa có yêu cầu chờ duyệt.</p>}
    <ul className="mt-3 space-y-3">
      {queue?.requests.map(item => <li key={item.id} className="space-y-2 rounded-lg border border-slate-200 p-4">
        <a href={'/examination/candidates/' + encodeURIComponent(item.code)} className="font-bold text-[#155ca2] underline">{item.name} · {item.code}</a>
        <p className="text-sm text-slate-600">{item.competition} · {item.session} · {item.createdAt}</p>
        <p className="font-semibold">{item.label}</p>
        <dl className="grid gap-2 text-sm sm:grid-cols-2">
          {!item.manual && <div><dt className="text-slate-600">Hồ sơ hiện tại</dt><dd className="mt-1 break-words">{item.currentValue || '—'}</dd>
            {item.currentValue !== item.previousValue && <dd className="mt-1 break-words text-slate-600">Lúc gửi yêu cầu: {item.previousValue || '—'}</dd>}</div>}
          <div><dt className="text-slate-600">Đề nghị</dt><dd className="mt-1 whitespace-pre-wrap break-words font-semibold">{item.proposedValue}</dd></div>
        </dl>
        {item.manual && <p className="text-sm text-slate-600">Nếu chấp thuận, hãy cập nhật ca, phòng hoặc thông tin liên quan tại hồ sơ.</p>}
        {queue.canReview && <div className="flex flex-wrap gap-2">
          <button type="button" className={button} onClick={() => setChoice({ item, action: 'approve' })}>{item.manual ? 'Duyệt yêu cầu' : 'Duyệt và cập nhật'}</button>
          <button type="button" className={button} onClick={() => setChoice({ item, action: 'reject' })}>Từ chối</button>
        </div>}
      </li>)}
    </ul>
    <ConfirmModal isOpen={!!choice} onClose={() => setChoice(null)} onConfirm={review}
      title={rejecting ? 'Từ chối yêu cầu' : 'Duyệt yêu cầu chỉnh sửa'}
      message={rejecting ? 'Yêu cầu sẽ được đóng với trạng thái từ chối.' : choice?.item.manual
        ? 'Duyệt đề nghị để Khảo thí xử lý tại hồ sơ.'
        : 'Áp dụng thông tin đề nghị vào hồ sơ thí sinh?'}
      confirmText={rejecting ? 'Từ chối' : 'Duyệt'} type={rejecting ? 'warning' : 'info'} />
  </section>;
}

