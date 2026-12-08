import { useEffect, useState } from 'react';
import { Copy, KeyRound } from 'lucide-react';
import ConfirmModal from '../ConfirmModal';

/* Mã khóa để trường tra cứu học sinh của nhóm trường đã đăng ký tại /khaothi/thongtinthisinh.
   Web chỉ lưu bản băm: mã đầy đủ hiện một lần ngay khi tạo hoặc đổi. */
type KeyState = { exists: boolean; hint: string; updatedAt: string; key?: string };

const LOOKUP_URL = 'https://workspace.fermat.vn/khaothi/thongtinthisinh';

export default function PartnerLookupKey({ partnerId, school, idToken }: { partnerId: string; school: string; idToken?: string | null }) {
  const [state, setState] = useState<KeyState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [copied, setCopied] = useState(false);
  const url = `/api/examination/partners/${encodeURIComponent(partnerId)}/lookup-key`;
  const headers = idToken ? { Authorization: `Bearer ${idToken}` } : undefined;

  useEffect(() => {
    let active = true;
    setState(null); setError('');
    fetch(url, { headers }).then(async response => {
      const data = await response.json().catch(() => ({}));
      if (!active) return;
      if (response.ok) setState(data); else setError(data.error || 'Không tải được mã tra cứu.');
    }).catch(() => active && setError('Không tải được mã tra cứu.'));
    return () => { active = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [partnerId, idToken]);

  const generate = async () => {
    setConfirming(false); setBusy(true); setError(''); setCopied(false);
    try {
      const response = await fetch(url, { method: 'POST', headers });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || 'Không tạo được mã.');
      setState(data);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Không tạo được mã.');
    } finally { setBusy(false); }
  };

  const copy = async () => {
    if (!state?.key) return;
    await navigator.clipboard.writeText(`Trang tra cứu: ${LOOKUP_URL}\nMã khóa của ${school}: ${state.key}`).catch(() => undefined);
    setCopied(true);
  };

  return <section className="ft-surface mt-6">
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div>
        <h2 className="flex items-center gap-2 text-xl font-bold text-[#001e40]"><KeyRound className="h-5 w-5 text-[#aa3000]" aria-hidden="true" />Mã tra cứu của trường</h2>
        <p className="mt-1 max-w-2xl text-sm text-slate-500">Trường dùng mã này ở cổng Nhà trường trên trang <a href={LOOKUP_URL} target="_blank" rel="noreferrer" className="font-semibold text-[#0863bc] underline">tra cứu thông tin thí sinh</a> để xem và xuất Excel danh sách học sinh trường đã đăng ký. Mã chỉ hiện một lần khi tạo; đổi mã thì mã cũ hết hiệu lực.</p>
      </div>
      <button type="button" disabled={busy || !state} onClick={() => state?.exists ? setConfirming(true) : void generate()}
        className="inline-flex min-h-11 items-center gap-2 rounded-lg bg-[#0863bc] px-4 text-sm font-bold text-white disabled:opacity-50">
        {busy ? 'Đang tạo...' : state?.exists ? 'Đổi mã mới' : 'Tạo mã tra cứu'}
      </button>
    </div>
    {error && <p role="alert" className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm font-semibold text-rose-700">{error}</p>}
    {state && !state.key && <p className="mt-3 text-sm text-slate-600">{state.exists ? <>Đã có mã (kết thúc bằng <b>…{state.hint}</b>), tạo lúc {new Date(state.updatedAt).toLocaleString('vi-VN')}.</> : 'Trường chưa có mã tra cứu.'}</p>}
    {state?.key && <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-4">
      <p className="text-sm font-semibold text-emerald-900">Mã mới cho {school}. Hãy sao chép và gửi cho trường ngay; sau khi rời trang sẽ không xem lại được.</p>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <code className="rounded-lg bg-white px-4 py-2 text-xl font-bold tracking-widest text-[#001e40] ring-1 ring-emerald-200">{state.key}</code>
        <button type="button" onClick={() => void copy()} className="inline-flex min-h-11 items-center gap-2 rounded-lg border border-emerald-300 bg-white px-4 text-sm font-bold text-emerald-800">
          <Copy className="h-4 w-4" aria-hidden="true" />{copied ? 'Đã sao chép' : 'Sao chép mã và link'}
        </button>
      </div>
    </div>}
    <ConfirmModal isOpen={confirming} onClose={() => setConfirming(false)} onConfirm={() => void generate()} title="Đổi mã tra cứu"
      message={`Mã cũ của ${school} sẽ hết hiệu lực ngay. Bạn cần gửi mã mới cho trường. Tiếp tục?`} confirmText="Đổi mã mới" type="warning" />
  </section>;
}
