import { useEffect, useMemo, useRef, useState } from 'react';
import { Download, Loader2, Plus, RotateCcw, Trash2, TriangleAlert, ZoomIn, ZoomOut } from 'lucide-react';
import { appDialog } from '../AppDialog';
import ModuleShellHeader from '../layout/ModuleShellHeader';
import { ADMINISTRATION_NAV, type ModuleNavItem } from '../../config/workspaceNavigation';
import FundingProposalPreview from './FundingProposalPreview';
import FundingEvidencePanel, { EvidencePreview } from './FundingEvidence';
import FundingProposalList from './FundingProposalList';
import FundingSigningPanel, { type SigningState } from './FundingSigningPanel';
import {
  ATTACHMENT_OPTIONS, CURRENCIES, DECISION_OPTIONS, FundingProposal, ProposalItem,
  blankProposal, currencyUnit, lineAmount, money, moneySymbolMismatch, newItem,
  formatProposalNumber, fromPayload, toPayload, totalsOf, validMoneyInput,
} from './fundingProposal';

type Props = {
  idToken: string;
  userName: string;
  userRole?: string;
  photoURL?: string | null;
  onAccountClick: () => void;
  onLogout: () => void;
  onNavSelect: (id: string) => void;
  navItems?: ModuleNavItem[];
};

const FIELD = 'ft-input';
const LABEL = 'mb-1.5 block text-xs font-bold uppercase tracking-wide text-slate-500';
const DRAFT_VERSION = 1;

function draftKey(idToken: string, userName: string) {
  try {
    const claim = idToken.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
    const subject = JSON.parse(atob(claim)).sub;
    if (typeof subject === 'string' && subject) return `funding-proposal-draft:v${DRAFT_VERSION}:${subject}`;
  } catch { /* Fall back to the visible account name. */ }
  return `funding-proposal-draft:v${DRAFT_VERSION}:${userName.trim().toLowerCase()}`;
}

function readDraft(key: string): FundingProposal {
  const fallback = blankProposal();
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return fallback;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object' || !Array.isArray(parsed.items)) return fallback;
    return {
      ...fallback, ...parsed,
      draftId: typeof parsed.draftId === 'string' && parsed.draftId ? parsed.draftId : fallback.draftId,
      // These values are owned by the server; an older local draft may still
      // contain the former shared-register number (for example 47).
      documentNumber: parsed.numberingMode === 'manual' ? String(parsed.documentNumber || '') : '', driveUrl: '',
      numberingMode: parsed.numberingMode === 'manual' ? 'manual' : 'automatic',
      fileTitle: typeof parsed.fileTitle === 'string' && parsed.fileTitle ? parsed.fileTitle : fallback.fileTitle,
      currency: typeof parsed.currency === 'string' ? parsed.currency : 'VND',
      items: parsed.items.filter((item: unknown) => item && typeof item === 'object' && typeof (item as ProposalItem).id === 'string'),
      comparison: {
        quantity: { ...fallback.comparison.quantity, ...parsed.comparison?.quantity },
        total: { ...fallback.comparison.total, ...parsed.comparison?.total },
      },
      attachments: Array.isArray(parsed.attachments) ? parsed.attachments : [],
    };
  } catch { return fallback; }
}

export default function FundingProposalBuilder({
  idToken, userName, userRole, photoURL, onAccountClick, onLogout, navItems = ADMINISTRATION_NAV, onNavSelect,
}: Props) {
  const storageKey = useMemo(() => draftKey(idToken, userName), [idToken, userName]);
  const currentStorageKey = useRef(storageKey);
  const [value, setValue] = useState<FundingProposal>(() => readDraft(storageKey));
  const [evidenceVersion, setEvidenceVersion] = useState(0);
  const [zoom, setZoom] = useState(() => (typeof window !== 'undefined' && window.innerWidth < 640 ? 0.44 : 0.72));
  const [downloading, setDownloading] = useState(false);
  const [savingToDrive, setSavingToDrive] = useState(false);
  const [saveNotice, setSaveNotice] = useState('');
  const [error, setError] = useState('');
  const [savedAt, setSavedAt] = useState<Date | null>(null);
  const [draftError, setDraftError] = useState(false);
  const [completed, setCompleted] = useState(false);
  const [signState, setSignState] = useState<SigningState | null>(null);
  const signLocked = !!signState?.locked;
  const [completedDriveUrl, setCompletedDriveUrl] = useState('');
  const completedDraftId = useRef('');
  const [remote, setRemote] = useState(false);
  const [remoteError, setRemoteError] = useState('');

  const [listKey, setListKey] = useState('');
  const openProposal = (id: string) => {
    setRemoteError(''); setError(''); setSaveNotice('');
    return fetch(`/api/documents/funding-proposal/${encodeURIComponent(id)}`, {
      headers: { Authorization: `Bearer ${idToken}` },
    }).then(async response => {
      const data = await response.json().catch(() => ({}));
      if (!response.ok) { setRemoteError(data.error || 'Không mở được phiếu.'); return; }
      completedDraftId.current = '';
      setCompleted(false);
      setValue({ ...fromPayload(data.payload, id), documentNumber: data.documentNumber || '' });
      setRemote(!data.isOwner);
      setSavedAt(null);
      window.history.replaceState(null, '', `${window.location.pathname}?draft=${encodeURIComponent(id)}`);
    }).catch(() => setRemoteError('Không mở được phiếu. Kiểm tra kết nối rồi thử lại.'));
  };

  // Opened from a notification (?draft=<id>): load that proposal from the server.
  useEffect(() => {
    const linked = new URLSearchParams(window.location.search).get('draft');
    if (!linked || !/^[0-9a-fA-F-]{36}$/.test(linked)) return;
    void openProposal(linked);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [idToken]);

  // Unsigned drafts are also kept on the server so several can coexist and
  // "Làm lại" never destroys the previous one.
  useEffect(() => {
    if (completed || remote || signLocked) return;
    if (!value.proposer.trim() && !value.project.trim() && !value.purpose.trim()) return;
    const timer = window.setTimeout(() => {
      fetch(`/api/documents/funding-proposal/${encodeURIComponent(value.draftId)}/draft`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${idToken}` },
        body: JSON.stringify(toPayload(value)),
      }).then(res => { if (res.ok) setListKey(`${value.draftId}:${Date.now()}`); }).catch(() => { /* local copy remains */ });
    }, 2500);
    return () => window.clearTimeout(timer);
  }, [value, completed, remote, signLocked, idToken]);

  // Accountant / Mrs Phuong correcting a proposal in signing: number becomes editable.
  const canEditNow = !!signState?.canEdit;
  useEffect(() => {
    if (canEditNow) setValue(c => (c.numberingMode === 'manual' ? c : { ...c, numberingMode: 'manual' }));
  }, [canEditNow]);
  // Accountant: number follows the newest file in BNDC + 1 (server applies it when signing).
  const suggestedNumber = signState?.suggestedNumber ?? null;
  useEffect(() => {
    if (canEditNow && suggestedNumber) setValue(c => ({ ...c, numberingMode: 'manual', documentNumber: String(suggestedNumber) }));
  }, [canEditNow, suggestedNumber]);

  useEffect(() => {
    if (currentStorageKey.current !== storageKey) {
      currentStorageKey.current = storageKey;
      setValue(readDraft(storageKey));
      setSavedAt(null);
      setCompleted(false);
      return;
    }
    if (completed || remote) return;
    try {
      localStorage.setItem(storageKey, JSON.stringify(value));
      setSavedAt(new Date());
      setDraftError(false);
    } catch {
      setDraftError(true);
    }
  }, [storageKey, value, completed, remote]);

  useEffect(() => {
    const draftId = value.draftId;
    let cancelled = false;
    fetch(`/api/documents/funding-proposal/status?draftId=${encodeURIComponent(draftId)}`, {
      headers: { Authorization: `Bearer ${idToken}` },
    }).then(async response => {
      if (!response.ok) return;
      const state = await response.json();
      if (!cancelled && completedDraftId.current !== draftId) setValue(current => current.draftId === draftId ? {
        ...current,
        documentNumber: state.documentNumber || (current.numberingMode === 'manual' ? current.documentNumber : ''),
        driveUrl: state.driveUrl || '',
      } : current);
    }).catch(() => { /* The draft remains available offline. */ });
    return () => { cancelled = true; };
  }, [idToken, value.draftId]);

  const monetaryInputs = [
    ...value.items.map((item, index) => [`Đơn giá hạng mục ${index + 1}`, item.unitPrice] as const),
    ['Chi phí khác', value.otherCost], ['Tạm ứng', value.advanceAmount],
    ['Tổng sau điều chỉnh', value.adjustedTotal], ['Đã chi / cam kết', value.committedAmount],
    ['Còn phải bố trí', value.remainingAmount], ['Phần xin tăng', value.increaseAmount],
    ['Tổng mức được duyệt', value.approvedTotal],
  ] as const;
  const mismatch = monetaryInputs.find(([, amount]) => moneySymbolMismatch(amount, value.currency));
  const invalidAmount = monetaryInputs.find(([, amount]) => !validMoneyInput(amount, value.currency));
  const currencyValid = /^[A-Z]{3}$/.test(value.currency);

  const totals = useMemo(() => totalsOf(value), [value]);
  const hasExtra = Boolean(totals.vat || totals.other || Number(value.vatRate) || totals.overridden);
  const set = <K extends keyof FundingProposal>(key: K, next: FundingProposal[K]) =>
    setValue(current => ({ ...current, [key]: next }));

  const setItem = (id: string, patch: Partial<ProposalItem>) =>
    setValue(current => ({
      ...current,
      items: current.items.map(item => (item.id === id ? { ...item, ...patch } : item)),
    }));

  const toggleAttachment = (option: string, checked: boolean) =>
    setValue(current => ({
      ...current,
      attachments: checked
        ? [...current.attachments, option]
        : current.attachments.filter(item => item !== option),
    }));

  const validate = () => {
    if (value.numberingMode === 'manual' && (!/^[0-9]{1,9}$/.test(value.documentNumber.split('/')[0]) || Number(value.documentNumber.split('/')[0]) < 1)) {
      setError('Nhập số phiếu nguyên dương, tối đa 9 chữ số.'); return false;
    }
    if (!currencyValid || invalidAmount) {
      setError(mismatch
        ? `${mismatch[0]} có ký hiệu tiền khác ${currencyUnit(value.currency)}. Hãy chọn đúng tiền tệ cho toàn phiếu.`
        : invalidAmount ? `${invalidAmount[0]} không phải số tiền hợp lệ.`
          : 'Mã tiền tệ phải gồm đúng 3 chữ cái, ví dụ USD.');
      return false;
    }
    return true;
  };

  const finishDraft = (notice: string, driveUrl = '') => {
    completedDraftId.current = value.draftId;
    // Keep the generated document visible, but never restore it as a draft.
    setCompleted(true); setSavedAt(null); setCompletedDriveUrl(driveUrl);
    try { localStorage.removeItem(storageKey); setDraftError(false); }
    catch { setDraftError(true); }
    setSaveNotice(notice);
  };

  const startNew = () => {
    setValue(blankProposal()); setCompleted(false); setRemote(false); setRemoteError('');
    window.history.replaceState(null, '', window.location.pathname);
    setSavedAt(null);
    setError(''); setSaveNotice(''); setCompletedDriveUrl('');
  };

  const chooseFileTitle = async () => {
    const entered = await appDialog.prompt(
      'Nhập phần tên của phiếu. Hệ thống sẽ tự thêm số phiếu ở đầu và đuôi .docx. Ví dụ: 3. Phiếu đề xuất kinh phí TK AI TH Đại Mỗ.docx',
      { title: 'Đặt tên file Word', defaultValue: value.fileTitle, confirmText: 'Tiếp tục' },
    );
    if (entered === null) return null;
    const title = entered.replace(/\.docx$/i, '').trim().replace(/\s+/g, ' ');
    if (!title || title.length > 120 || /[<>:"/\\|?*\x00-\x1f]/.test(title) || title.endsWith('.')) {
      await appDialog.alert('Tên phiếu cần có 1–120 ký tự và không chứa các ký tự \\ / : * ? " < > |.',
        { title: 'Tên file không hợp lệ', tone: 'warning' });
      return null;
    }
    setValue(current => ({ ...current, fileTitle: title }));
    return title;
  };

  const download = async () => {
    if (!validate()) return;
    const fileTitle = await chooseFileTitle();
    if (fileTitle === null) return;
    setDownloading(true);
    setError('');
    setSaveNotice('');
    try {
      const response = await fetch('/api/documents/funding-proposal.docx', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${idToken}` },
        body: JSON.stringify(toPayload({ ...value, fileTitle })),
      });
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}));
        throw new Error(payload.error || 'Không tạo được file Word.');
      }
      const documentNumber = response.headers.get('X-Document-Number') || '';
      if (documentNumber) setValue(current => ({
        ...current,
        documentNumber,
      }));
      const blob = await response.blob();
      const name = filenameFrom(response.headers.get('Content-Disposition'))
        || (documentNumber ? `${Number(documentNumber)}. ${fileTitle}.docx` : `${fileTitle}.docx`);
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = name;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      URL.revokeObjectURL(url);
      finishDraft(`Đã tạo file ${name}. Bản nháp đã được xóa; lần sau mở sẽ là phiếu mới.`);
    } catch (cause: any) {
      setError(cause.message || 'Không tạo được file Word.');
    } finally {
      setDownloading(false);
    }
  };

  const adjusting = value.kind === 'adjustment';

  return (
    <div className="ft-module-shell flex min-h-dvh flex-col font-sans text-slate-900">
      <ModuleShellHeader
        eyebrow="Hành chính"
        title="Phiếu đề xuất kinh phí"
        items={navItems}
        activeId="funding-proposal"
        onSelect={onNavSelect}
        ariaLabel="Điều hướng Hành chính"
        actions={(
          <>
            <button type="button" disabled={downloading || savingToDrive} onClick={async () => {
              if (completed) { startNew(); return; }
              if (await appDialog.confirm('Xóa nội dung bản nháp hiện tại và bắt đầu phiếu mới?', {
                title: 'Làm lại phiếu', confirmText: 'Làm lại', tone: 'danger',
              })) startNew();
            }}
              className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-xs sm:text-sm font-bold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700 min-h-[44px] shrink-0">
              <RotateCcw className="h-4 w-4" /><span>{completed ? 'Tạo phiếu mới' : 'Làm lại'}</span>
            </button>
            <button type="button" onClick={() => void download()} disabled={downloading || savingToDrive}
              className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-blue-600 px-3.5 py-2 text-xs sm:text-sm font-bold text-white shadow-sm hover:bg-blue-700 disabled:opacity-50 min-h-[44px] shrink-0">
              {downloading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Download className="h-4 w-4" />}
              {downloading ? 'Đang tạo…' : 'Tải file Word'}
            </button>
          </>
        )}
      />

      <main className="min-w-0 flex-1">
        <div className="ft-module-content mx-auto p-5 md:p-7">
          <p role="status" className={`mb-4 text-xs font-semibold ${draftError ? 'text-rose-700' : 'text-slate-600 dark:text-slate-300'}`}>
            {remote ? 'Bạn đang xem phiếu do người khác lập. Nội dung chỉ để kiểm tra và ký ở khung phía trên.'
              : draftError ? 'Không thể tự lưu bản nháp trên trình duyệt này.'
              : completed ? 'Phiếu đã hoàn tất. Nội dung bên dưới chỉ để xem lại; hãy tạo phiếu mới để tiếp tục.' : `Bản nháp tự lưu trên trình duyệt này${savedAt ? ` lúc ${savedAt.toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' })}` : ''}.`}
          </p>
          {remoteError && <div role="alert" className="mb-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-800">{remoteError}</div>}
          {mismatch && <div role="alert" className="mb-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm font-semibold text-amber-900">
            {mismatch[0]} có ký hiệu tiền khác {currencyUnit(value.currency)}. Chọn đúng tiền tệ cho toàn phiếu để tính và xuất Word.
          </div>}
          {!mismatch && invalidAmount && <div role="alert" className="mb-4 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm font-semibold text-amber-900">
            {invalidAmount[0]} không phải số tiền hợp lệ. Hãy nhập số, có thể kèm ký hiệu đúng với tiền tệ đã chọn.
          </div>}
          {error && (
            <div role="alert" className="mb-5 flex items-start gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-semibold text-rose-800">
              <TriangleAlert className="mt-0.5 h-5 w-5 shrink-0" /><span>{error}</span>
            </div>
          )}
          {saveNotice && <p role="status" className="mb-4 text-sm font-semibold text-emerald-800">{saveNotice}</p>}
          {(completedDriveUrl || value.driveUrl) && <p className="mb-4 text-sm font-semibold text-emerald-800">
            Bản đã lưu trên Drive: <a href={completedDriveUrl || value.driveUrl} target="_blank" rel="noopener noreferrer" className="underline">Mở phiếu</a>.
          </p>}

          <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <div className="min-w-0 space-y-5 xl:col-span-2">
              <FundingSigningPanel idToken={idToken} draftId={value.draftId}
                buildPayload={() => (validate() ? toPayload(value) as Record<string, unknown> : null)}
                onState={state => {
                  setSignState(state);
                  // Fully signed: it is finished, not a draft any more. Drop the local copy.
                  if (state?.status === 'done') {
                    completedDraftId.current = state.draftId;
                    setCompleted(true); setSavedAt(null);
                    try { localStorage.removeItem(storageKey); setDraftError(false); } catch { /* ignore */ }
                    setListKey(`${state.draftId}:done`);
                  }
                  if (state?.documentNumber) setValue(c => ({ ...c, documentNumber: state.documentNumber, driveUrl: state.driveUrl || c.driveUrl }));
                }}
                onPrint={() => void download()}
                buildEditPayload={() => (validate() ? toPayload(value) as Record<string, unknown> : null)} />
              <FundingEvidencePanel key={`${value.draftId}:${signState?.status || ''}`} auth={idToken} draftId={value.draftId} onChanged={() => setEvidenceVersion(v => v + 1)} />
              <FundingProposalList authHeader={`Bearer ${idToken}`} currentDraftId={value.draftId} refreshKey={listKey} onOpen={id => void openProposal(id)} />
            </div>
            {/* ---------- Form ---------- */}
            <fieldset disabled={completed || (remote && !canEditNow) || (signLocked && !canEditNow) || downloading || savingToDrive} className="min-w-0 space-y-5">
              <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <h2 className="text-sm font-extrabold uppercase tracking-wide text-blue-700">1. Thông tin đề xuất</h2>
                <div className="mt-4 grid gap-4 sm:grid-cols-2">
                  <div><label className="block"><span className={LABEL}>Số phiếu</span>
                    <input value={value.numberingMode === 'manual' ? value.documentNumber.split('/')[0] : formatProposalNumber(value.documentNumber) || 'Cấp khi tải hoặc lưu'}
                      type="text" inputMode={value.numberingMode === 'manual' ? 'numeric' : undefined} aria-label="Số phiếu" readOnly={value.numberingMode !== 'manual'} maxLength={9} onChange={event => set('documentNumber', event.target.value)} className={FIELD} />
                  </label><label className="mt-2 flex min-h-11 items-center gap-2 text-sm text-slate-600"><input type="checkbox" checked={value.numberingMode === 'manual'} onChange={event => setValue(current => ({ ...current, numberingMode: event.target.checked ? 'manual' : 'automatic', documentNumber: '' }))} />Tự nhập số phiếu</label><p className="text-xs text-slate-500">Hậu tố /PĐXKP-FT được thêm tự động.</p>{suggestedNumber ? <p className="text-xs text-indigo-600">Số mới nhất trong BNDC là {suggestedNumber - 1}, phiếu này lấy {suggestedNumber}. Có thể sửa tay trước khi ký.</p> : null}</div>
                  <label className="block"><span className={LABEL}>Ngày lập</span>
                    <input type="date" value={value.issuedOn} onChange={e => set('issuedOn', e.target.value)} className={FIELD} />
                  </label>
                  <label className="block"><span className={LABEL}>Loại đề xuất</span>
                    <select value={value.kind} onChange={e => set('kind', e.target.value as FundingProposal['kind'])} className={FIELD}>
                      <option value="new">Mới</option>
                      <option value="adjustment">Điều chỉnh, bổ sung</option>
                    </select>
                  </label>
                  <label className="block"><span className={LABEL}>Lần trình</span>
                    <input value={value.submissionRound} onChange={e => set('submissionRound', e.target.value)} placeholder="1" className={FIELD} />
                  </label>
                  <label className="block"><span className={LABEL}>Người đề xuất</span>
                    <input value={value.proposer} onChange={e => set('proposer', e.target.value)} className={FIELD} />
                  </label>
                  <label className="block"><span className={LABEL}>Bộ phận</span>
                    <input value={value.department} onChange={e => set('department', e.target.value)} className={FIELD} />
                  </label>
                  <label className="block sm:col-span-2"><span className={LABEL}>Công việc / dự án</span>
                    <input value={value.project} onChange={e => set('project', e.target.value)} className={FIELD} />
                  </label>
                  <label className="block"><span className={LABEL}>Trưởng bộ phận</span>
                    <input value={value.departmentHead} onChange={e => set('departmentHead', e.target.value)} className={FIELD} />
                  </label>
                  <label className="block"><span className={LABEL}>Hạn cần duyệt</span>
                    <input type="date" value={value.approvalDeadline} onChange={e => set('approvalDeadline', e.target.value)} className={FIELD} />
                  </label>
                  <label className="block sm:col-span-2"><span className={LABEL}>Mục đích, kết quả cần đạt</span>
                    <textarea rows={2} value={value.purpose} onChange={e => set('purpose', e.target.value)} className={FIELD} />
                  </label>
                </div>
              </section>

              <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <h2 className="text-sm font-extrabold uppercase tracking-wide text-blue-700">2. Dự toán</h2>
                  <button type="button" onClick={() => setValue(c => ({ ...c, items: [...c.items, newItem()] }))}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 text-xs font-bold text-slate-700 hover:bg-slate-50 min-h-[44px]">
                    <Plus className="h-4 w-4" />Thêm hạng mục
                  </button>
                </div>

                <div className="mt-4 grid gap-3 sm:grid-cols-2">
                  <label className="block"><span className={LABEL}>Tiền tệ của toàn phiếu</span>
                    <select value={CURRENCIES.some(option => option.code === value.currency) ? value.currency : 'OTHER'}
                      onChange={e => set('currency', e.target.value === 'OTHER' ? '' : e.target.value)} className={FIELD}>
                      {CURRENCIES.map(option => <option key={option.code} value={option.code}>{option.label}</option>)}
                      <option value="OTHER">Tiền tệ khác…</option>
                    </select>
                  </label>
                  {!CURRENCIES.some(option => option.code === value.currency) && (
                    <label className="block"><span className={LABEL}>Mã tiền tệ (3 chữ cái)</span>
                      <input value={value.currency} onChange={e => set('currency', e.target.value.toUpperCase().replace(/[^A-Z]/g, '').slice(0, 3))}
                        maxLength={3} placeholder="THB" className={FIELD} />
                    </label>
                  )}
                </div>
                {!currencyValid && <p role="alert" className="mt-2 text-xs font-semibold text-rose-700">Nhập mã tiền tệ gồm 3 chữ cái, ví dụ THB.</p>}
                <p className="mt-2 text-xs text-slate-500">Nhập số tiền theo tiền tệ đã chọn; ví dụ chọn USD rồi nhập 145 hoặc 145$. Hệ thống không tự quy đổi tỷ giá.</p>

                <div className="mt-4 space-y-3">
                  {value.items.map((item, index) => (
                    <div key={item.id} className="rounded-xl border border-slate-200 bg-slate-50 p-3 sm:p-4 shadow-2xs">
                      <div className="flex items-center justify-between gap-2">
                        <span className="text-xs font-bold text-slate-500">Hạng mục {index + 1}</span>
                        <div className="flex items-center gap-2">
                          <b className="text-xs font-extrabold text-slate-700">{money(lineAmount(item, value.currency)) || '—'} {currencyUnit(value.currency)}</b>
                          {value.items.length > 1 && (
                            <button type="button" aria-label={`Xóa hạng mục ${index + 1}`}
                              onClick={() => setValue(c => ({ ...c, items: c.items.filter(row => row.id !== item.id) }))}
                              className="inline-flex items-center justify-center rounded-lg p-2 text-rose-500 hover:bg-rose-50 min-h-[44px] min-w-[44px]"><Trash2 className="h-4 w-4" /></button>
                          )}
                        </div>
                      </div>
                      <input value={item.description} onChange={e => setItem(item.id, { description: e.target.value })}
                        placeholder="Nội dung, quy cách" className={`${FIELD} mt-2`} />
                      <div className="mt-2 grid grid-cols-1 sm:grid-cols-3 gap-2">
                        <div>
                          <span className="block text-xs font-semibold text-slate-500 sm:hidden mb-0.5">ĐVT</span>
                          <input value={item.unit} onChange={e => setItem(item.id, { unit: e.target.value })} placeholder="ĐVT" className={FIELD} />
                        </div>
                        <div>
                          <span className="block text-xs font-semibold text-slate-500 sm:hidden mb-0.5">Số lượng</span>
                          <input value={item.quantity} onChange={e => setItem(item.id, { quantity: e.target.value })} placeholder="Số lượng" inputMode="decimal" className={FIELD} />
                        </div>
                        <div>
                          <span className="block text-xs font-semibold text-slate-500 sm:hidden mb-0.5">Đơn giá</span>
                          <input value={item.unitPrice} onChange={e => setItem(item.id, { unitPrice: e.target.value })} placeholder="Đơn giá" inputMode="decimal" className={FIELD} />
                        </div>
                      </div>
                    </div>
                  ))}
                </div>

                <div className="mt-4 grid gap-4 sm:grid-cols-2">
                  <label className="block"><span className={LABEL}>Thuế GTGT (%)</span>
                    <input value={value.vatRate} onChange={e => set('vatRate', e.target.value)} placeholder="10" inputMode="decimal" className={FIELD} />
                  </label>
                  <label className="block sm:col-span-2"><span className={LABEL}>Tiền thuế GTGT (tự tính; nhập số khác để sửa tay, xóa để tự tính lại)</span>
                    <input value={value.vatOverride} onChange={e => set('vatOverride', e.target.value)} placeholder={money(totals.subtotal * (Number(value.vatRate) || 0) / 100) || 'Để trống = tự tính'} inputMode="decimal" className={FIELD} />
                  </label>
                  <label className="block"><span className={LABEL}>Chi phí khác</span>
                    <input value={value.otherCost} onChange={e => set('otherCost', e.target.value)} inputMode="decimal" className={FIELD} />
                  </label>
                  <label className="block sm:col-span-2"><span className={LABEL}>Tổng cộng (tự tính {money(totals.subtotal + totals.vat + totals.other) || '0'}; nhập số khác để sửa tay, xóa để tự tính lại)</span>
                    <input value={value.totalOverride} onChange={e => set('totalOverride', e.target.value)} placeholder="Để trống = tự tính" inputMode="decimal" className={FIELD} />
                  </label>
                </div>

                <dl className="mt-4 space-y-1 rounded-xl border border-blue-100 bg-blue-50 p-4 text-sm">
                  {[['Cộng', totals.subtotal], ...(hasExtra ? [['Thuế GTGT', totals.vat], ['Chi phí khác', totals.other]] : [])].map(([text, amount]) => (
                    <div key={text as string} className="flex justify-between"><dt className="text-slate-600">{text}</dt><dd className="font-semibold tabular-nums">{money(amount as number) || '0'} {currencyUnit(value.currency)}</dd></div>
                  ))}
                  {hasExtra ? <div className="flex justify-between border-t border-blue-200 pt-1.5"><dt className="font-extrabold text-blue-900">Tổng cộng</dt><dd className="font-extrabold tabular-nums text-blue-900">{money(totals.total) || '0'} {currencyUnit(value.currency)}</dd></div> : null}
                </dl>

                <div className="mt-4 grid gap-4 sm:grid-cols-2">
                  <label className="block sm:col-span-2"><span className={LABEL}>Thông tin nhà cung cấp</span>
                    <input value={value.supplier} onChange={e => set('supplier', e.target.value)} className={FIELD} />
                  </label>
                  <label className="block"><span className={LABEL}>Hình thức thanh toán</span>
                    <select value={value.paymentMethod} onChange={e => set('paymentMethod', e.target.value as FundingProposal['paymentMethod'])} className={FIELD}>
                      <option value="transfer">Chuyển khoản</option>
                      <option value="cash">Tiền mặt</option>
                    </select>
                  </label>
                  <label className="block"><span className={LABEL}>Tạm ứng (nếu có)</span>
                    <input value={value.advanceAmount} onChange={e => set('advanceAmount', e.target.value)} inputMode="decimal" className={FIELD} />
                  </label>
                  <label className="block"><span className={LABEL}>Tại phiếu số</span>
                    <input value={value.advanceDocument} onChange={e => set('advanceDocument', e.target.value)} className={FIELD} />
                  </label>
                  <label className="block"><span className={LABEL}>Ngày phiếu tạm ứng</span>
                    <input type="date" value={value.advanceDate} onChange={e => set('advanceDate', e.target.value)} className={FIELD} />
                  </label>
                </div>
              </section>

              <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <h2 className="text-sm font-extrabold uppercase tracking-wide text-blue-700">3. Đối chiếu và hồ sơ</h2>
                {!adjusting && (
                  <p className="mt-2 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
                    Đề xuất mới thì phần đối chiếu ghi “Không áp dụng” — để trống là được.
                  </p>
                )}
                <div className="mt-4 grid gap-4">
                  <label className="block"><span className={LABEL}>Căn cứ lần duyệt trước</span>
                    <input value={value.previousApproval} onChange={e => set('previousApproval', e.target.value)} className={FIELD} />
                  </label>
                  {([['quantity', 'Số lượng / đơn giá'], ['total', 'Tổng kinh phí']] as const).map(([key, title]) => (
                    <fieldset key={key} className="rounded-xl border border-slate-200 p-3">
                      <legend className="px-1 text-xs font-bold text-slate-600">{title}</legend>
                      <div className="grid grid-cols-3 gap-2">
                        {([['previous', 'Đã duyệt'], ['current', 'Lần này'], ['delta', 'Tăng/giảm']] as const).map(([field, placeholder]) => (
                          <input key={field} placeholder={placeholder} value={value.comparison[key][field]}
                            onChange={e => setValue(c => ({ ...c, comparison: { ...c.comparison, [key]: { ...c.comparison[key], [field]: e.target.value } } }))}
                            className={FIELD} />
                        ))}
                      </div>
                    </fieldset>
                  ))}
                  <label className="block"><span className={LABEL}>Lý do thay đổi; tác động</span>
                    <textarea rows={2} value={value.changeReason} onChange={e => set('changeReason', e.target.value)} className={FIELD} />
                  </label>
                  <div className="grid gap-4 sm:grid-cols-2">
                    <label className="block"><span className={LABEL}>Tổng sau điều chỉnh</span>
                      <input value={value.adjustedTotal} onChange={e => set('adjustedTotal', e.target.value)} inputMode="decimal" className={FIELD} /></label>
                    <label className="block"><span className={LABEL}>Đã chi / cam kết</span>
                      <input value={value.committedAmount} onChange={e => set('committedAmount', e.target.value)} inputMode="decimal" className={FIELD} /></label>
                    <label className="block"><span className={LABEL}>Còn phải bố trí</span>
                      <input value={value.remainingAmount} onChange={e => set('remainingAmount', e.target.value)} inputMode="decimal" className={FIELD} /></label>
                    <label className="block"><span className={LABEL}>Phần xin tăng</span>
                      <input value={value.increaseAmount} onChange={e => set('increaseAmount', e.target.value)} inputMode="decimal" className={FIELD} /></label>
                  </div>

                  <fieldset className="rounded-xl border border-slate-200 p-3">
                    <legend className="px-1 text-xs font-bold text-slate-600">Hồ sơ kèm theo</legend>
                    <div className="grid gap-2 sm:grid-cols-2">
                      {ATTACHMENT_OPTIONS.map(option => (
                        <label key={option.value} className="flex items-center gap-2.5 text-sm text-slate-700 min-h-[44px] cursor-pointer">
                          <input type="checkbox" checked={value.attachments.includes(option.value)}
                            onChange={e => toggleAttachment(option.value, e.target.checked)} className="h-5 w-5 rounded border-slate-300" />
                          <span>{option.label}</span>
                        </label>
                      ))}
                    </div>
                    <input value={value.attachmentOther} onChange={e => set('attachmentOther', e.target.value)}
                      placeholder="Tài liệu khác…" className={`${FIELD} mt-2`} />
                  </fieldset>

                  <label className="block"><span className={LABEL}>Đường dẫn hồ sơ BNDC</span>
                    <input value={value.bndcLink} onChange={e => set('bndcLink', e.target.value)} className={FIELD} />
                  </label>
                </div>
              </section>

              <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
                <h2 className="text-sm font-extrabold uppercase tracking-wide text-blue-700">5. Phê duyệt</h2>
                <p className="mt-2 text-xs text-slate-500">Thường để trống khi trình; điền nếu cần in kèm kết luận.</p>
                <div className="mt-4 grid gap-4">
                  <label className="block"><span className={LABEL}>Ý kiến phê duyệt</span>
                    <select value={value.decision} onChange={e => set('decision', e.target.value)} className={FIELD}>
                      <option value="">— Chưa phê duyệt —</option>
                      {DECISION_OPTIONS.map(option => <option key={option.value} value={option.value}>{option.label}</option>)}
                    </select>
                  </label>
                  <label className="block"><span className={LABEL}>Tổng mức được duyệt</span>
                    <input value={value.approvedTotal} onChange={e => set('approvedTotal', e.target.value)} inputMode="decimal" className={FIELD} />
                  </label>
                  <label className="block"><span className={LABEL}>Điều kiện; người thực hiện; thời hạn</span>
                    <textarea rows={2} value={value.conditions} onChange={e => set('conditions', e.target.value)} className={FIELD} />
                  </label>
                </div>
              </section>
            </fieldset>

            {/* ---------- Preview ---------- */}
            <div className="min-w-0 xl:sticky xl:top-28">
              <div className="mb-3 flex items-center justify-between gap-3">
                <p className="text-xs font-bold uppercase tracking-wide text-slate-600 dark:text-slate-300">Xem trước bản in (A4)</p>
                <div className="flex items-center gap-1.5">
                  <button type="button" aria-label="Thu nhỏ" onClick={() => setZoom(z => Math.max(0.3, +(z - 0.08).toFixed(2)))}
                    className="inline-flex items-center justify-center rounded-lg border border-slate-200 bg-white p-2 text-slate-600 hover:bg-slate-50 min-h-[44px] min-w-[44px]"><ZoomOut className="h-4 w-4" /></button>
                  <span className="w-12 text-center text-xs font-bold tabular-nums text-slate-600">{Math.round(zoom * 100)}%</span>
                  <button type="button" aria-label="Phóng to" onClick={() => setZoom(z => Math.min(1.4, +(z + 0.08).toFixed(2)))}
                    className="inline-flex items-center justify-center rounded-lg border border-slate-200 bg-white p-2 text-slate-600 hover:bg-slate-50 min-h-[44px] min-w-[44px]"><ZoomIn className="h-4 w-4" /></button>
                </div>
              </div>
              <div className="fp-viewport">
                <div className="fp-scale" style={{ transform: `scale(${zoom})`, width: `${100 / zoom}%` }}>
                  <FundingProposalPreview value={value} signed={signState?.signatures} />
                  <EvidencePreview auth={idToken} draftId={value.draftId} version={evidenceVersion} />
                </div>
              </div>
            </div>
          </div>
        </div>
      </main>
    </div>
  );
}

function filenameFrom(disposition: string | null) {
  if (!disposition) return '';
  const utf8 = disposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8) {
    try { return decodeURIComponent(utf8[1]); } catch { /* fall through */ }
  }
  const plain = disposition.match(/filename="([^"]+)"/i);
  return plain ? plain[1] : '';
}
