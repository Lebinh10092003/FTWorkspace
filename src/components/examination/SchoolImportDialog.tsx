import { useRef, useState } from 'react';
import { FileSpreadsheet, LoaderCircle, X } from 'lucide-react';
import type { ExaminationSession } from './types';
import SchoolImportPanel, { usePartners, type ImportResult, type PanelStatus, type SchoolImportPanelHandle } from './SchoolImportPanel';

export default function SchoolImportDialog({ idToken, sessions, initialFile = null, onClose, onImported }: {
  idToken?: string | null; sessions: ExaminationSession[]; initialFile?: File | null; onClose: () => void;
  onImported: (result: ImportResult) => void;
}) {
  const { partners, loaded, error } = usePartners(idToken);
  const panel = useRef<SchoolImportPanelHandle>(null);
  const [status, setStatus] = useState<PanelStatus | null>(null);
  const [committing, setCommitting] = useState(false);
  const busy = committing || Boolean(status?.checking && status.hasSource);
  const commit = async () => { setCommitting(true); try { await panel.current?.commit(); } finally { setCommitting(false); } };

  return <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/50 p-4" role="dialog" aria-modal="true" aria-labelledby="school-import-title">
    <div className="flex max-h-[calc(100vh-2rem)] w-full max-w-6xl flex-col overflow-hidden rounded-2xl bg-white shadow-2xl">
      <div className="flex items-start justify-between gap-4 border-b border-slate-200 px-6 py-4"><div><h2 id="school-import-title" className="flex items-center gap-2 text-xl font-extrabold text-[#001e40]"><FileSpreadsheet className="h-6 w-6" />Nhập Excel theo trường</h2><p className="mt-1 text-sm text-slate-600">Nhập một lần cho nhiều cuộc thi. Học sinh dùng chung hồ sơ; chỉ các lượt đăng ký qua trường được gộp đối soát. Lượt cá nhân đã có được giữ nguyên.</p></div><button type="button" aria-label="Đóng" disabled={committing} onClick={onClose} className="rounded-lg p-2 hover:bg-slate-100 disabled:opacity-50"><X /></button></div>
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
        <SchoolImportPanel ref={panel} idToken={idToken} sessions={sessions} source={{ kind: 'file', initialFile }} partners={partners} partnersLoaded={loaded} partnersError={error} onStatus={setStatus} onImported={onImported} />
      </div>
      <div className="flex flex-wrap items-center justify-end gap-3 border-t border-slate-200 bg-slate-50 px-6 py-3">
        {status?.done ? <button type="button" onClick={onClose} className="ft-primary">Hoàn tất</button> : <>
          <p className="mr-auto text-sm font-semibold" aria-live="polite">{!status?.hasSource ? <span className="text-slate-500">Chọn file đăng ký của trường để bắt đầu.</span> : status.checking ? <span className="inline-flex items-center gap-2 text-slate-600"><LoaderCircle className="h-4 w-4 animate-spin" />Đang kiểm tra file…</span> : status.canCommit ? <span className="text-emerald-700">Sẵn sàng nhập {status.registrations} lượt đăng ký{status.skipped ? ` · bỏ qua ${status.skipped} dòng lỗi` : ''}.</span> : status.previewed ? <span className="text-rose-700">Chưa nhập được: {status.blockers.join(' · ') || 'không còn dòng hợp lệ để nhập'}.</span> : null}</p>
          <button type="button" onClick={onClose} disabled={committing} className="rounded-lg border bg-white px-4 py-2 text-sm font-bold">Đóng</button>
          {!status?.previewed && <button type="button" disabled={busy || !loaded || !status?.hasSource} onClick={() => panel.current?.check()} className="rounded-lg border border-blue-300 bg-white px-4 py-2 text-sm font-bold text-[#001e40] disabled:opacity-50">Kiểm tra file</button>}
          <button type="button" disabled={busy || !status?.canCommit} onClick={() => void commit()} className="ft-primary disabled:opacity-50">{status?.canCommit ? `Nhập ${status.registrations} lượt đăng ký` : 'Xác nhận nhập'}</button>
        </>}
      </div>
    </div>
  </div>;
}
