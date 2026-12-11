
import { useEffect, useId, useRef, useState, type FormEvent } from 'react';

const fields = [
  ['name', 'Họ và tên'],
  ['birth_date', 'Ngày sinh'],
  ['school', 'Trường'],
  ['class_name', 'Lớp'],
  ['phone', 'Số điện thoại'],
  ['email', 'Email'],
  ['other', 'Ca thi, phòng thi hoặc thông tin khác'],
];

const control = 'mt-1 min-h-11 w-full rounded-lg border border-slate-300 px-3 py-2 text-base focus-visible:outline-2 focus-visible:outline-[#155ca2]';

export default function LookupCorrectionDialog({ token, name, onClose }: { token: string; name: string; onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();
  const [field, setField] = useState('');
  const [value, setValue] = useState('');
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const element = dialog.current;
    const trigger = document.activeElement;
    element?.showModal();
    return () => {
      element?.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
    };
  }, []);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      const response = await fetch('/api/public/examination/lookup/corrections', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ token, field, value }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(data.error || 'Không gửi được yêu cầu. Vui lòng thử lại.');
      setSent(true);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'Không gửi được yêu cầu.');
    } finally {
      setBusy(false);
    }
  };

  return <dialog ref={dialog} aria-labelledby={title} onCancel={event => {
    event.preventDefault();
    if (!busy) onClose();
  }} className="m-auto max-h-[90dvh] w-[calc(100%-2rem)] max-w-lg overflow-auto rounded-xl border border-slate-200 bg-white p-5 text-[#17385e] shadow-xl backdrop:bg-slate-900/50 sm:p-6">
    <h2 id={title} className="text-lg font-bold">Yêu cầu chỉnh sửa thông tin dự thi</h2>
    {sent ? <>
      <p role="status" className="mt-3 rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800">Đã gửi yêu cầu đến bộ phận Khảo thí. Yêu cầu đang chờ duyệt.</p>
      <button type="button" onClick={onClose} className="mt-4 min-h-11 rounded-lg bg-[#155ca2] px-4 text-sm font-bold text-white">Đóng</button>
    </> : <form onSubmit={submit} className="mt-3 space-y-4">
      <p className="text-sm leading-6">Thí sinh <b>{name}</b>. Bộ phận Khảo thí sẽ kiểm tra đề nghị trước khi cập nhật hồ sơ.</p>
      <label className="block text-sm font-semibold">Thông tin cần chỉnh sửa
        <select required value={field} onChange={event => {
          setField(event.target.value);
          setValue('');
          setError('');
        }} className={control}>
          <option value="">Chọn thông tin</option>
          {fields.map(([key, label]) => <option key={key} value={key}>{label}</option>)}
        </select>
      </label>
      {field && <label className="block text-sm font-semibold">{field === 'other' ? 'Mô tả yêu cầu và thông tin đề nghị' : 'Thông tin chính xác'}
        {field === 'other' ? <textarea required minLength={5} maxLength={1200} rows={4} value={value}
          onChange={event => setValue(event.target.value)} className={control} />
          : <input required maxLength={field === 'class_name' ? 100 : 255}
            type={field === 'birth_date' ? 'date' : field === 'email' ? 'email' : field === 'phone' ? 'tel' : 'text'}
            value={value} onChange={event => setValue(event.target.value)} className={control} />}
      </label>}
      {error && <p role="alert" className="text-sm font-semibold text-rose-700">{error}</p>}
      <div className="flex flex-wrap justify-end gap-2">
        <button type="button" disabled={busy} onClick={onClose} className="min-h-11 rounded-lg border border-slate-300 px-4 text-sm font-bold">Hủy</button>
        <button type="submit" disabled={busy || !field} className="min-h-11 rounded-lg bg-[#155ca2] px-4 text-sm font-bold text-white disabled:opacity-50">
          {busy ? 'Đang gửi…' : 'Gửi yêu cầu'}
        </button>
      </div>
    </form>}
  </dialog>;
}

