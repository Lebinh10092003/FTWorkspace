import { useCallback, useEffect, useState } from 'react';
import { FileText, Loader2, Trash2 } from 'lucide-react';
import { appDialog } from '../AppDialog';

export type ProposalRow = {
  draftId: string; documentNumber: string; status: string; project: string; proposer: string;
  ownerName: string; mine: boolean; updatedAt: string; total: string | number; actionable: boolean;
};

const STATUS_LABEL: Record<string, string> = {
  draft: 'Nháp', wait_manager: 'Chờ phụ trách ký', wait_accountant: 'Chờ kế toán ký',
  done: 'Đã đủ chữ ký', rejected: 'Bị từ chối',
};
const STATUS_TONE: Record<string, string> = {
  draft: 'bg-slate-100 text-slate-700', wait_manager: 'bg-amber-100 text-amber-800',
  wait_accountant: 'bg-amber-100 text-amber-800', done: 'bg-emerald-100 text-emerald-800',
  rejected: 'bg-rose-100 text-rose-800',
};

type Props = {
  authHeader: string;
  currentDraftId: string;
  /** Changes whenever the open proposal is saved, so the list refreshes. */
  refreshKey: string;
  onOpen: (draftId: string) => void;
};

export default function FundingProposalList({ authHeader, currentDraftId, refreshKey, onOpen }: Props) {
  const [rows, setRows] = useState<ProposalRow[] | null>(null);
  const [error, setError] = useState('');
  const [filter, setFilter] = useState<'all' | 'mine' | 'todo'>('all');

  const load = useCallback(async () => {
    try {
      const res = await fetch('/api/documents/funding-proposal/list', { headers: { Authorization: authHeader } });
      if (!res.ok) throw new Error('Không tải được danh sách phiếu.');
      setRows((await res.json()).results as ProposalRow[]);
      setError('');
    } catch (cause: any) { setError(cause.message || 'Không tải được danh sách phiếu.'); }
  }, [authHeader]);

  useEffect(() => { void load(); }, [load, refreshKey]);

  const remove = async (row: ProposalRow) => {
    if (!await appDialog.confirm('Xóa bản nháp này? Không khôi phục được.', { title: 'Xóa nháp', confirmText: 'Xóa', tone: 'danger' })) return;
    const res = await fetch(`/api/documents/funding-proposal/${row.draftId}/delete`, { method: 'DELETE', headers: { Authorization: authHeader } });
    if (res.ok) void load(); else setError((await res.json().catch(() => ({}))).error || 'Không xóa được.');
  };

  const shown = (rows || []).filter(r => filter === 'all' || (filter === 'mine' ? r.mine : r.actionable));
  const tab = (id: typeof filter, text: string) => (
    <button type="button" onClick={() => setFilter(id)}
      className={`min-h-[36px] rounded-full px-3 py-1.5 text-xs font-bold ${filter === id ? 'bg-blue-600 text-white' : 'bg-slate-100 text-slate-700'}`}>{text}</button>
  );

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm" aria-label="Danh sách phiếu">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-2 text-sm font-extrabold uppercase tracking-wide text-blue-700">Danh sách phiếu</h2>
        {tab('all', 'Tất cả')}{tab('mine', 'Của tôi')}{tab('todo', 'Cần tôi xử lý')}
      </div>
      {error && <p role="alert" className="mt-3 text-sm font-semibold text-rose-700">{error}</p>}
      {!rows && !error && <p className="mt-3 text-sm text-slate-500"><Loader2 className="mr-1 inline h-4 w-4 animate-spin" />Đang tải…</p>}
      {rows && !shown.length && <p className="mt-3 text-sm text-slate-500">Chưa có phiếu nào.</p>}
      <ul className="mt-3 max-h-80 space-y-2 overflow-y-auto">
        {shown.map(row => (
          <li key={row.draftId} className={`flex items-center gap-2 rounded-xl border px-3 py-2 ${row.draftId === currentDraftId ? 'border-blue-400 bg-blue-50' : 'border-slate-200'}`}>
            <button type="button" onClick={() => onOpen(row.draftId)} className="flex min-h-[44px] min-w-0 flex-1 items-center gap-2 text-left">
              <FileText className="h-4 w-4 shrink-0 text-slate-500" />
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-bold text-slate-800">
                  {row.documentNumber ? `${row.documentNumber.split('/')[0]}. ` : ''}{row.project || row.proposer || 'Phiếu chưa đặt tên'}
                </span>
                <span className="block truncate text-xs text-slate-500">
                  {row.mine ? 'Của tôi' : row.ownerName} · {new Date(row.updatedAt).toLocaleString('vi-VN', { hour: '2-digit', minute: '2-digit', day: '2-digit', month: '2-digit' })}
                </span>
              </span>
              <span className={`shrink-0 rounded-full px-2 py-0.5 text-xs font-bold ${STATUS_TONE[row.status] || ''}`}>{STATUS_LABEL[row.status] || row.status}</span>
              {row.actionable && <span className="shrink-0 rounded-full bg-rose-600 px-2 py-0.5 text-xs font-bold text-white">Cần xử lý</span>}
            </button>
            {row.mine && (row.status === 'draft' || row.status === 'rejected') && !row.documentNumber && (
              <button type="button" aria-label="Xóa nháp" onClick={() => void remove(row)} className="min-h-[44px] rounded-lg p-2 text-slate-500 hover:bg-rose-50 hover:text-rose-700"><Trash2 className="h-4 w-4" /></button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
