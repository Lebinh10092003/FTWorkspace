import { useCallback, useEffect, useState } from 'react';
import { CheckCircle2, Loader2, PenLine, Send, Undo2, XCircle, Archive } from 'lucide-react';
import { appDialog } from '../AppDialog';

export type SigningState = {
  draftId: string; documentNumber: string; status: string; locked: boolean; rejectReason: string;
  signatures: { step: string; email: string; name: string; signed_at: string; proxy_by?: string }[];
  ownerName: string; managerEmail: string; managerName?: string; driveUrl: string;
  isOwner: boolean; canSign: boolean; canProxySign?: boolean; canAccountantProxySign?: boolean; proxyManagerName?: string; canReject: boolean; canRevoke: boolean; canArchive: boolean;
  canEdit?: boolean;
  suggestedNumber?: number | null;
  editLog?: { email: string; name: string; at: string; changes: string[]; old_number?: string; new_number?: string }[];
};

const STATUS_LABEL: Record<string, string> = {
  draft: 'Nháp', wait_manager: 'Chờ phụ trách bộ phận ký', wait_accountant: 'Chờ kế toán ký',
  done: 'Đã đủ chữ ký', rejected: 'Bị từ chối',
};
const STEP_LABEL: Record<string, string> = { owner: 'Người lập', manager: 'Phụ trách bộ phận', accountant: 'Kế toán' };

type Props = {
  idToken: string;
  draftId: string;
  /** Returns the payload to submit, or null when the form is invalid. */
  buildPayload: () => Record<string, unknown> | null;
  onState: (state: SigningState | null) => void;
  onPrint: () => void;
  /** Corrected payload (with number) for an in-place edit, or null when invalid. */
  buildEditPayload?: () => Record<string, unknown> | null;
};

export default function FundingSigningPanel({ idToken, draftId, buildPayload, onState, onPrint, buildEditPayload }: Props) {
  const [state, setState] = useState<SigningState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [approvers, setApprovers] = useState<{ email: string; name: string }[]>([]);
  const [approver, setApprover] = useState('');
  const base = `/api/documents/funding-proposal/${encodeURIComponent(draftId)}`;
  const headers = { 'Content-Type': 'application/json', Authorization: `Bearer ${idToken}` };

  const apply = useCallback((next: SigningState | null) => { setState(next); onState(next); }, [onState]);

  useEffect(() => {
    let cancelled = false;
    fetch(base, { headers: { Authorization: `Bearer ${idToken}` } })
      .then(async res => (res.ok ? res.json() : null))
      .then(data => { if (!cancelled) apply(data); })
      .catch(() => { /* offline: leave as draft */ });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base, idToken]);

  useEffect(() => {
    let cancelled = false;
    fetch('/api/documents/funding-proposal/approvers', { headers: { Authorization: `Bearer ${idToken}` } })
      .then(res => (res.ok ? res.json() : null))
      .then(data => {
        if (cancelled || !data) return;
        setApprovers(data.approvers || []);
        setApprover(cur => cur || data.defaultEmail || data.approvers?.[0]?.email || '');
      })
      .catch(() => { /* keep the default approver */ });
    return () => { cancelled = true; };
  }, [idToken]);

  const call = async (path: string, body?: unknown) => {
    setBusy(true); setError('');
    try {
      const res = await fetch(`${base}${path}`, { method: 'POST', headers, body: JSON.stringify(body ?? {}) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Thao tác không thành công.');
      apply(data as SigningState);
      return data as SigningState;
    } catch (cause: any) {
      setError(cause.message || 'Thao tác không thành công.');
      return null;
    } finally { setBusy(false); }
  };

  const saveEdit = async () => {
    const payload = buildEditPayload?.();
    if (!payload) return;
    if (await appDialog.confirm('Lưu chỉnh sửa phiếu? Chữ ký đã có được giữ nguyên, hệ thống ghi lại ai đã sửa và báo cho các bên liên quan.',
      { title: 'Lưu chỉnh sửa', confirmText: 'Lưu chỉnh sửa' })) await call('/edit', payload);
  };

  const submit = async () => {
    const payload = buildPayload();
    if (!payload) return;
    if (!await appDialog.confirm('Ký xác nhận và gửi phiếu đi duyệt? Sau khi ký phiếu sẽ bị khóa, không sửa được.', {
      title: 'Ký và gửi', confirmText: 'Ký và gửi',
    })) return;
    await call('/submit', approver ? { ...payload, approverEmail: approver } : payload);
  };
  const sign = async () => {
    if (await appDialog.confirm('Ký phiếu này bằng chữ ký đã lưu trong hồ sơ của bạn?', { title: 'Ký phiếu', confirmText: 'Ký' })) await call('/sign');
  };
  const proxySign = async () => {
    if (await appDialog.confirm(`Ký thay ${state?.proxyManagerName || 'phụ trách bộ phận'} bằng chữ ký đã lưu của họ? Chỉ làm khi họ đã đồng ý. Kế toán vẫn kiểm tra và ký cuối, hệ thống ghi lại bạn là người ký thay.`,
      { title: 'Ký thay phụ trách bộ phận', confirmText: 'Ký thay và gửi kế toán' })) await call('/proxy-sign');
  };
  const accountantProxySign = async () => {
    if (await appDialog.confirm('Ký thay kế toán bằng chữ ký đã lưu của kế toán? Chỉ làm khi kế toán đã nhờ bạn. Hệ thống ghi lại bạn là người ký thay.',
      { title: 'Ký thay kế toán', confirmText: 'Ký thay kế toán' })) await call('/accountant-proxy-sign');
  };
  const reject = async () => {
    const reason = await appDialog.prompt('Lý do từ chối (bắt buộc):', { title: 'Từ chối phiếu', defaultValue: '', confirmText: 'Từ chối' });
    if (reason && reason.trim()) await call('/reject', { reason: reason.trim() });
  };
  const revoke = async () => {
    if (await appDialog.confirm('Hủy toàn bộ chữ ký để sửa phiếu? Các cấp sẽ phải ký lại.', {
      title: 'Hủy chữ ký', confirmText: 'Hủy chữ ký', tone: 'danger',
    })) await call('/revoke');
  };
  const archive = async () => {
    setBusy(true); setError('');
    try {
      const res = await fetch('/api/documents/funding-proposal/drive', { method: 'POST', headers, body: JSON.stringify({ draftId }) });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || 'Không lưu được lên BNDC.');
      apply(state ? { ...state, driveUrl: data.driveUrl } : state);
    } catch (cause: any) { setError(cause.message || 'Không lưu được lên BNDC.'); } finally { setBusy(false); }
  };

  const status = state?.status || 'draft';
  const btn = 'inline-flex items-center justify-center gap-1.5 rounded-xl px-3.5 py-2 text-sm font-bold min-h-[44px] disabled:opacity-50';
  const canSubmit = !state || status === 'draft' || status === 'rejected';

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm" aria-label="Ký duyệt phiếu">
      <h2 className="text-sm font-extrabold uppercase tracking-wide text-blue-700">Ký duyệt</h2>
      <p className="mt-2 text-sm font-semibold text-slate-700">Trạng thái: {STATUS_LABEL[status] || status}</p>
      {state?.managerName && status === 'wait_manager' && <p className="mt-1 text-sm text-slate-600">Người duyệt: <b>{state.managerName}</b></p>}
      {status === 'rejected' && state?.rejectReason && (
        <p role="alert" className="mt-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-sm font-semibold text-rose-800">Lý do từ chối: {state.rejectReason}</p>
      )}
      {!!state?.signatures.length && (
        <ul className="mt-3 space-y-1 text-sm text-slate-700">
          {state.signatures.map(s => (
            <li key={s.step} className="flex items-center gap-2"><CheckCircle2 className="h-4 w-4 text-emerald-600" />
              <span><b>{STEP_LABEL[s.step] || s.step}</b>: {s.name} · {s.signed_at}{s.proxy_by ? ` (ký thay, bởi ${s.proxy_by})` : ''}</span></li>
          ))}
        </ul>
      )}
      {error && <p role="alert" className="mt-3 text-sm font-semibold text-rose-700">{error}</p>}
      {canSubmit && approvers.length > 0 && (
        <label className="mt-4 block text-sm font-semibold text-slate-700">Gửi duyệt cho (cấp trên ký)
          <select value={approver} onChange={e => setApprover(e.target.value)} disabled={busy}
            className="mt-1 block w-full min-h-[44px] rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm">
            {approvers.map(a => <option key={a.email} value={a.email}>{a.name}</option>)}
          </select>
        </label>
      )}
      <div className="mt-4 flex flex-wrap gap-2">
        {canSubmit && <button type="button" disabled={busy} onClick={() => void submit()} className={`${btn} bg-blue-600 text-white hover:bg-blue-700`}>
          {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}Ký và gửi duyệt</button>}
        {state?.canEdit && <button type="button" disabled={busy} onClick={() => void saveEdit()} className={`${btn} bg-indigo-600 text-white hover:bg-indigo-700`}>
          <PenLine className="h-4 w-4" />Lưu chỉnh sửa</button>}
        {state?.canSign && <button type="button" disabled={busy} onClick={() => void sign()} className={`${btn} bg-emerald-600 text-white hover:bg-emerald-700`}>
          <PenLine className="h-4 w-4" />Ký phiếu</button>}
        {state?.canProxySign && <button type="button" disabled={busy} onClick={() => void proxySign()} className={`${btn} bg-amber-500 text-white hover:bg-amber-600`}>
          <PenLine className="h-4 w-4" />Ký thay {state.proxyManagerName || 'phụ trách bộ phận'} và gửi kế toán</button>}
        {state?.canAccountantProxySign && <button type="button" disabled={busy} onClick={() => void accountantProxySign()} className={`${btn} bg-amber-500 text-white hover:bg-amber-600`}>
          <PenLine className="h-4 w-4" />Ký thay kế toán</button>}
        {state?.canReject && <button type="button" disabled={busy} onClick={() => void reject()} className={`${btn} border border-rose-300 text-rose-700 bg-white`}>
          <XCircle className="h-4 w-4" />Từ chối</button>}
        {state?.canRevoke && <button type="button" disabled={busy} onClick={() => void revoke()} className={`${btn} border border-slate-300 text-slate-700 bg-white`}>
          <Undo2 className="h-4 w-4" />Hủy chữ ký để sửa</button>}
        {state?.canArchive && <button type="button" disabled={busy} onClick={() => void archive()} className={`${btn} border border-emerald-300 text-emerald-800 bg-white`}>
          <Archive className="h-4 w-4" />Lưu lên BNDC</button>}
        {status === 'done' && <button type="button" disabled={busy} onClick={onPrint} className={`${btn} border border-blue-300 text-blue-700 bg-white`}>In / tải bản có chữ ký</button>}
      </div>
      {state?.driveUrl && <p className="mt-3 text-sm font-semibold text-emerald-800">Đã lưu BNDC: <a className="underline" href={state.driveUrl} target="_blank" rel="noopener noreferrer">Mở phiếu</a></p>}
      <p className="mt-3 text-xs text-slate-500">Cần có chữ ký trong Hồ sơ cá nhân. Người lập → phụ trách bộ phận → kế toán; giám đốc ký tay ngoài.</p>
    </section>
  );
}
