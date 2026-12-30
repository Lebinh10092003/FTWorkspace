import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Plus, RotateCw, Search, ExternalLink, Save, Send, EyeOff, Trash2, ArrowLeft,
  CheckCircle2, AlertCircle, Clock, Image as ImageIcon, FileUp, Paperclip, FileText, X,
} from 'lucide-react';
import { siteArticleService, type SiteArticle, type SiteArticleAttachment } from './publishingService';
import { RichEditor, type RichEditorHandle } from './RichEditor';
import { importDocumentToHtml } from './importDoc';
import { appDialog } from '../AppDialog';

interface Props { idToken: string; userRole?: string; }

const STATUS_MAP: Record<string, { label: string; cls: string }> = {
  draft: { label: 'Bản nháp', cls: 'bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200' },
  scheduled: { label: 'Hẹn giờ đăng', cls: 'bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300' },
  published: { label: 'Đã xuất bản', cls: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-900/40 dark:text-emerald-300' },
  archived: { label: 'Đã lưu trữ', cls: 'bg-rose-100 text-rose-700 dark:bg-rose-900/40 dark:text-rose-300' },
};

const CATEGORIES: Array<[string, string]> = [
  ['tin-ft', 'Tin Fermat'], ['su-kien', 'Sự kiện'], ['san-pham', 'Sản phẩm - Dịch vụ'],
  ['tuyen-sinh', 'Tuyển sinh - Đào tạo'], ['bao-chi', 'Báo chí'], ['cuoc-thi', 'Cuộc thi'], ['cong-nghe', 'Công nghệ'], ['khac', 'Khác'],
];

const ICT_TIME_ZONE = 'Asia/Ho_Chi_Minh';
const fmt = (iso?: string | null) => (iso ? new Date(iso).toLocaleString('vi-VN', { timeZone: ICT_TIME_ZONE }) : '—');

/** Ngày dd/MM/yyyy theo múi giờ Asia/Ho_Chi_Minh. */
const fmtDate = (iso?: string | null): string => {
  if (!iso) return '—';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '—';
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: ICT_TIME_ZONE, day: '2-digit', month: '2-digit', year: 'numeric',
  }).formatToParts(d);
  const part = (type: string) => parts.find(p => p.type === type)?.value || '';
  return `${part('day')}/${part('month')}/${part('year')}`;
};

/** Bài mới nhất lên đầu theo ngày đăng (hoặc ngày tạo nếu chưa đăng), ngày rỗng cuối, phụ id giảm dần. */
const articleDate = (a: SiteArticle): string | null => a.publishedAt || a.createdAt || null;
const sortArticles = (list: SiteArticle[]): SiteArticle[] => [...list].sort((a, b) => {
  const ta = articleDate(a) ? Date.parse(articleDate(a) as string) : NaN;
  const tb = articleDate(b) ? Date.parse(articleDate(b) as string) : NaN;
  const ha = Number.isNaN(ta), hb = Number.isNaN(tb);
  if (ha !== hb) return ha ? 1 : -1;
  if (!ha && ta !== tb) return tb - ta;
  return b.id - a.id;
});

interface FormState {
  title: string; slug: string; excerpt: string; category: string; tags: string; authorName: string;
  seoTitle: string; seoDescription: string; coverCaption: string; isShared: boolean;
}
const EMPTY: FormState = {
  title: '', slug: '', excerpt: '', category: 'tin-ft', tags: '', authorName: '',
  seoTitle: '', seoDescription: '', coverCaption: '', isShared: false,
};

const inputCls = 'w-full rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 px-3 py-2 text-sm text-slate-800 dark:text-slate-100 outline-none focus:border-[#0B72CE]';
const labelCls = 'block text-xs font-bold text-slate-600 dark:text-slate-300 mb-1';

export function SiteArticleStudio({ idToken }: Props) {
  const [items, setItems] = useState<SiteArticle[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [q, setQ] = useState('');
  const [editing, setEditing] = useState<SiteArticle | 'new' | null>(null);

  const load = useCallback(async () => {
    setLoading(true); setError('');
    try {
      const data = await siteArticleService.list(idToken, {
        status: statusFilter === 'all' ? '' : statusFilter, q: q.trim(), limit: 100,
      });
      setItems(sortArticles(data.items || [])); setTotal(data.count || 0);
    } catch (e: any) {
      setError(e?.message || 'Không tải được danh sách bài viết.');
    } finally { setLoading(false); }
  }, [idToken, statusFilter, q]);

  useEffect(() => { if (editing === null) load(); }, [load, editing]);

  if (editing !== null) {
    return <ArticleEditor idToken={idToken} article={editing === 'new' ? null : editing} onBack={() => setEditing(null)} />;
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-bold text-slate-900 dark:text-white">Bài viết website (tin.fermat.vn)</h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">Xuất bản xong, trang tin.fermat.vn tự cập nhật trong khoảng 5 phút.</p>
        </div>
        <div className="flex items-center gap-2">
          <button type="button" onClick={load} className="p-2 rounded-xl bg-slate-100 dark:bg-slate-700 text-slate-600 dark:text-slate-200 cursor-pointer" title="Tải lại">
            <RotateCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
          </button>
          <button type="button" onClick={() => setEditing('new')} className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-[#0B72CE] text-white text-xs font-bold cursor-pointer">
            <Plus className="w-4 h-4" /> Viết bài mới
          </button>
        </div>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="relative flex-1 min-w-[180px]">
          <Search className="w-4 h-4 absolute left-3 top-2.5 text-slate-400" />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="Tìm theo tiêu đề, slug..." className={`${inputCls} pl-9`} />
        </div>
        <select value={statusFilter} onChange={e => setStatusFilter(e.target.value)} className={`${inputCls} !w-auto`}>
          <option value="all">Mọi trạng thái</option>
          {Object.entries(STATUS_MAP).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
        </select>
      </div>

      {error && <div className="flex items-center gap-2 rounded-xl bg-rose-50 dark:bg-rose-900/20 text-rose-700 dark:text-rose-300 text-xs font-semibold p-3"><AlertCircle className="w-4 h-4" />{error}</div>}

      {loading ? (
        <div className="grid h-40 place-items-center text-xs font-semibold text-slate-500">Đang tải...</div>
      ) : items.length === 0 ? (
        <div className="grid h-40 place-items-center text-xs font-semibold text-slate-500">Chưa có bài viết nào.</div>
      ) : (
        <div className="space-y-2">
          <div className="text-[11px] text-slate-500">{total} bài</div>
          {items.map(a => {
            const st = STATUS_MAP[a.status] || STATUS_MAP.draft;
            return (
              <button key={a.id} type="button" onClick={() => setEditing(a)}
                className="w-full text-left flex items-center gap-3 rounded-2xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800/60 p-3 hover:border-[#0B72CE] transition cursor-pointer">
                {a.coverUrl ? <img src={a.coverUrl} alt="" className="w-16 h-12 rounded-lg object-cover shrink-0" /> :
                  <div className="w-16 h-12 rounded-lg bg-slate-100 dark:bg-slate-700 grid place-items-center shrink-0"><ImageIcon className="w-5 h-5 text-slate-400" /></div>}
                <div className="min-w-0 flex-1">
                  <div className="text-sm font-bold text-slate-900 dark:text-white truncate">{a.title}</div>
                  <div className="text-[11px] text-slate-500 truncate">
                    {a.publishedAt ? 'Đăng' : 'Tạo'} {fmtDate(articleDate(a))} · /bai/{a.slug}/ · {a.ownerName || ''}
                  </div>
                </div>
                <div className="flex flex-col items-end gap-1 shrink-0">
                  <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${st.cls}`}>{st.label}</span>
                  {a.status === 'published' && (
                    <span className="text-[10px] text-slate-500 flex items-center gap-1">
                      {a.syncState === 'error' ? <AlertCircle className="w-3 h-3 text-rose-500" /> : a.syncState === 'synced' ? <CheckCircle2 className="w-3 h-3 text-emerald-500" /> : <Clock className="w-3 h-3" />}
                      {a.syncState === 'synced' ? 'Đã lên web' : a.syncState === 'error' ? 'Lỗi đồng bộ' : 'Chờ lên web'}
                    </span>
                  )}
                </div>
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}

function ArticleEditor({ idToken, article, onBack }: { idToken: string; article: SiteArticle | null; onBack: () => void }) {
  const [current, setCurrent] = useState<SiteArticle | null>(article);
  const [form, setForm] = useState<FormState>(() => article ? {
    title: article.title, slug: article.slug, excerpt: article.excerpt || '', category: article.category || 'tin-ft',
    tags: (article.tags || []).join(', '), authorName: article.authorName || '', seoTitle: article.seoTitle || '',
    seoDescription: article.seoDescription || '', coverCaption: article.coverCaption || '', isShared: !!article.isShared,
  } : EMPTY);
  const [busy, setBusy] = useState('');
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');
  const [publishAt, setPublishAt] = useState('');
  const [attachments, setAttachments] = useState<SiteArticleAttachment[]>(article?.attachments || []);
  const [dirty, setDirty] = useState(false);
  const editorRef = useRef<RichEditorHandle>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const inlineImgRef = useRef<HTMLInputElement>(null);
  const docRef = useRef<HTMLInputElement>(null);
  const attRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!dirty) return;
    const h = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ''; };
    window.addEventListener('beforeunload', h);
    return () => window.removeEventListener('beforeunload', h);
  }, [dirty]);

  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => { setDirty(true); setForm(p => ({ ...p, [k]: v })); };

  const payload = useMemo(() => () => ({
    title: form.title.trim(), slug: form.slug.trim() || undefined, excerpt: form.excerpt, category: form.category,
    tags: form.tags.split(',').map(t => t.trim()).filter(Boolean), authorName: form.authorName,
    seoTitle: form.seoTitle, seoDescription: form.seoDescription, coverCaption: form.coverCaption,
    bodyHtml: editorRef.current?.getHtml() || '',
  }), [form]);

  const save = async (silent = false): Promise<SiteArticle | null> => {
    if (!form.title.trim()) { setError('Cần nhập tiêu đề.'); return null; }
    setBusy('save'); setError(''); setNotice('');
    try {
      const p: any = { ...payload(), isShared: form.isShared };
      const saved = current ? await siteArticleService.update(idToken, current.id, p) : await siteArticleService.create(idToken, p);
      setCurrent(saved);
      setAttachments(saved.attachments || []);
      setDirty(false);
      setForm(f => ({ ...f, slug: saved.slug }));
      if (!silent) setNotice('Đã lưu.');
      return saved;
    } catch (e: any) {
      setError(e?.message || 'Không lưu được bài.'); return null;
    } finally { setBusy(''); }
  };

  const publish = async () => {
    if (!form.title.trim()) { setError('Cần nhập tiêu đề.'); return; }
    setError(''); setNotice('');
    let target: SiteArticle | null = current;
    if (current?.status !== 'published') {
      target = await save(true);
      if (!target) return;
    }
    setBusy('publish');
    try {
      const when = publishAt ? new Date(publishAt).toISOString() : undefined;
      // Bài đã đăng: gửi kèm nội dung để backend lưu và đăng lại trong một bước.
      const res = current?.status === 'published'
        ? await siteArticleService.publish(idToken, current.id, when, { ...payload(), isShared: form.isShared } as Partial<SiteArticle>)
        : await siteArticleService.publish(idToken, target!.id, when);
      setCurrent(res);
      setDirty(false);
      setForm(f => ({ ...f, slug: res.slug }));
      setNotice(res.status === 'scheduled' ? `Đã hẹn giờ đăng lúc ${fmt(res.publishedAt)}.` : 'Đã xuất bản. Trang tin.fermat.vn sẽ cập nhật trong khoảng 5 phút.');
    } catch (e: any) { setError(e?.message || 'Không xuất bản được.'); }
    finally { setBusy(''); }
  };

  const unpublish = async () => {
    if (!current) return;
    const ok = await appDialog.confirm('Gỡ bài khỏi tin.fermat.vn? Bài chuyển về bản nháp, trang bài sẽ biến mất sau khoảng 5 phút.', { tone: 'danger', confirmText: 'Gỡ bài' });
    if (!ok) return;
    setBusy('unpublish');
    try { setCurrent(await siteArticleService.unpublish(idToken, current.id)); setNotice('Đã gỡ bài.'); }
    catch (e: any) { setError(e?.message || 'Không gỡ được bài.'); }
    finally { setBusy(''); }
  };

  const remove = async () => {
    if (!current) return;
    const ok = await appDialog.confirm(current.status === 'published' ? 'Bài đang xuất bản sẽ được lưu trữ và gỡ khỏi website. Tiếp tục?' : 'Xoá bản nháp này?', { tone: 'danger', confirmText: 'Xoá' });
    if (!ok) return;
    try { await siteArticleService.remove(idToken, current.id); onBack(); }
    catch (e: any) { setError(e?.message || 'Không xoá được bài.'); }
  };

  const uploadImage = async (file: File, asCover: boolean) => {
    setBusy('upload'); setError('');
    try {
      let target = current;
      if (asCover && !target) target = await save(true);
      if (asCover && !target) return;
      const res = await siteArticleService.uploadImage(idToken, file, asCover ? target!.id : undefined);
      if (asCover) {
        setCurrent(await siteArticleService.get(idToken, target!.id));
        setNotice('Đã đặt ảnh bìa.');
      } else {
        editorRef.current?.insertImage(res.url);
      }
    } catch (e: any) { setError(e?.message || 'Không tải được ảnh.'); }
    finally { setBusy(''); }
  };

  const importDoc = async (file: File) => {
    setBusy('import'); setError(''); setNotice('');
    try {
      const { html, warnings } = await importDocumentToHtml(file);
      // Ảnh nhúng trong Word (data:) → tải lên máy chủ, thay bằng URL thật
      const doc = new DOMParser().parseFromString(html, 'text/html');
      const imgs = Array.from(doc.querySelectorAll('img')).filter(i => (i.getAttribute('src') || '').startsWith('data:'));
      let failed = 0;
      for (const img of imgs) {
        try {
          const blob = await (await fetch(img.getAttribute('src')!)).blob();
          const ext = blob.type === 'image/png' ? 'png' : blob.type === 'image/webp' ? 'webp' : 'jpg';
          const up = await siteArticleService.uploadImage(idToken, new File([blob], `word.${ext}`, { type: blob.type }));
          img.setAttribute('src', up.url);
        } catch { img.remove(); failed += 1; }
      }
      const clean = await siteArticleService.sanitize(idToken, doc.body.innerHTML);
      if (!clean.html.trim()) { setError('Tệp không có nội dung đọc được.'); return; }
      const hasBody = !!editorRef.current?.getHtml().trim();
      if (hasBody && !(await appDialog.confirm('Thay toàn bộ nội dung đang soạn bằng nội dung từ tệp?', { confirmText: 'Thay nội dung' }))) return;
      editorRef.current?.setHtml(clean.html);
      if (!form.title.trim()) {
        const h = doc.querySelector('h1,h2,h3');
        const t = (h?.textContent || '').trim();
        if (t) set('title', t.slice(0, 300));
      }
      setDirty(true);
      const extra = [failed ? `${failed} ảnh không tải được` : '', ...warnings].filter(Boolean).slice(0, 3).join('; ');
      setNotice(`Đã nhập "${file.name}"${extra ? ` (${extra})` : ''}. Xem lại rồi bấm Lưu nháp.`);
    } catch (e: any) { setError(e?.message || 'Không nhập được tệp.'); }
    finally { setBusy(''); }
  };

  const addAttachment = async (file: File) => {
    setError('');
    const target = current || await save(true);
    if (!target) return;
    setBusy('attach');
    try {
      const att = await siteArticleService.uploadAttachment(idToken, target.id, file);
      setAttachments(a => [...a, att]);
      setNotice(`Đã đính kèm ${att.displayName}.`);
    } catch (e: any) { setError(e?.message || 'Không đính kèm được tệp.'); }
    finally { setBusy(''); }
  };

  const removeAttachment = async (att: SiteArticleAttachment) => {
    if (!current) return;
    if (!(await appDialog.confirm(`Gỡ tệp "${att.displayName}" khỏi bài?`, { tone: 'danger', confirmText: 'Gỡ tệp' }))) return;
    try {
      await siteArticleService.removeAttachment(idToken, current.id, att.id);
      setAttachments(a => a.filter(x => x.id !== att.id));
    } catch (e: any) { setError(e?.message || 'Không gỡ được tệp.'); }
  };

  const back = async () => {
    if (dirty && !(await appDialog.confirm('Bài có thay đổi chưa lưu. Thoát và bỏ thay đổi?', { tone: 'danger', confirmText: 'Thoát' }))) return;
    onBack();
  };

  const st = STATUS_MAP[current?.status || 'draft'];
  
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button type="button" onClick={back} className="flex items-center gap-1.5 text-xs font-bold text-slate-600 dark:text-slate-300 cursor-pointer">
          <ArrowLeft className="w-4 h-4" /> Danh sách bài
        </button>
        <div className="flex items-center gap-2">
          <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${st.cls}`}>{st.label}</span>
          {current?.status === 'published' && (
            <a href={`https://tin.fermat.vn/bai/${current.slug}/`} target="_blank" rel="noreferrer" className="flex items-center gap-1 text-xs font-bold text-[#0B72CE]">
              Xem trên web <ExternalLink className="w-3.5 h-3.5" />
            </a>
          )}
        </div>
      </div>

      {error && <div className="flex items-center gap-2 rounded-xl bg-rose-50 dark:bg-rose-900/20 text-rose-700 dark:text-rose-300 text-xs font-semibold p-3"><AlertCircle className="w-4 h-4" />{error}</div>}
      {notice && <div className="flex items-center gap-2 rounded-xl bg-emerald-50 dark:bg-emerald-900/20 text-emerald-700 dark:text-emerald-300 text-xs font-semibold p-3"><CheckCircle2 className="w-4 h-4" />{notice}</div>}
      {current?.syncState === 'error' && current.syncError && <div className="rounded-xl bg-amber-50 dark:bg-amber-900/20 text-amber-700 text-xs font-semibold p-3">Lỗi đồng bộ: {current.syncError}</div>}

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="space-y-3">
          <div>
            <label className={labelCls}>Tiêu đề *</label>
            <input value={form.title} onChange={e => set('title', e.target.value)} className={inputCls} placeholder="Tiêu đề bài viết" />
          </div>
          <div>
            <label className={labelCls}>Mô tả ngắn</label>
            <textarea value={form.excerpt} onChange={e => set('excerpt', e.target.value)} rows={2} className={inputCls} />
          </div>
          <div>
            <div className="flex items-center justify-between mb-1">
              <label className={labelCls + ' mb-0'}>Nội dung</label>
              <input ref={docRef} type="file" accept=".docx,.md,.markdown,.txt" className="hidden"
                onChange={e => { const f = e.target.files?.[0]; if (f) importDoc(f); e.target.value = ''; }} />
              <button type="button" onClick={() => docRef.current?.click()} disabled={!!busy}
                className="flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-700 text-[11px] font-bold text-slate-700 dark:text-slate-100 cursor-pointer disabled:opacity-60">
                <FileUp className="w-3.5 h-3.5" /> {busy === 'import' ? 'Đang nhập...' : 'Nhập từ Word / Markdown'}
              </button>
            </div>
            <input ref={inlineImgRef} type="file" accept="image/jpeg,image/png,image/webp" className="hidden"
              onChange={e => { const f = e.target.files?.[0]; if (f) uploadImage(f, false); e.target.value = ''; }} />
            <RichEditor ref={editorRef} initialHtml={article?.bodyHtml || ''} onChange={() => setDirty(true)}
              onPickImage={() => inlineImgRef.current?.click()} />
            <p className="text-[11px] text-slate-500 mt-1">Nội dung được lọc an toàn phía máy chủ khi lưu (bỏ script; chỉ cho nhúng video YouTube).</p>
          </div>

          <div className="rounded-xl border border-slate-200 dark:border-slate-700 p-3">
            <div className="flex items-center justify-between mb-2">
              <span className="flex items-center gap-1.5 text-xs font-bold text-slate-700 dark:text-slate-200"><Paperclip className="w-4 h-4" /> Tệp đính kèm</span>
              <input ref={attRef} type="file" accept=".pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.zip" className="hidden"
                onChange={e => { const f = e.target.files?.[0]; if (f) addAttachment(f); e.target.value = ''; }} />
              <button type="button" onClick={() => attRef.current?.click()} disabled={!!busy}
                className="px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-700 text-[11px] font-bold text-slate-700 dark:text-slate-100 cursor-pointer disabled:opacity-60">
                {busy === 'attach' ? 'Đang tải lên...' : '+ Thêm tệp'}
              </button>
            </div>
            {attachments.length === 0
              ? <p className="text-[11px] text-slate-500">PDF, Word, Excel, PowerPoint hoặc ZIP, tối đa 20MB/tệp. Hiện ở cuối bài để người đọc tải về.</p>
              : <ul className="space-y-1.5">{attachments.map(a => (
                <li key={a.id} className="flex items-center gap-2 text-xs rounded-lg bg-slate-50 dark:bg-slate-800 px-2 py-1.5">
                  <FileText className="w-4 h-4 text-[#0B72CE] shrink-0" />
                  <a href={a.url} target="_blank" rel="noreferrer" className="flex-1 min-w-0 truncate font-semibold text-slate-800 dark:text-slate-100">{a.displayName}</a>
                  <span className="text-[10px] text-slate-500 shrink-0">{a.kind} · {(a.size / 1048576).toFixed(a.size > 1048576 ? 1 : 2)} MB</span>
                  <button type="button" onClick={() => removeAttachment(a)} aria-label="Gỡ tệp" className="p-1 text-rose-600 cursor-pointer"><X className="w-3.5 h-3.5" /></button>
                </li>))}</ul>}
          </div>
        </div>

        <div className="space-y-3">
          <div className="rounded-2xl border border-slate-200 dark:border-slate-700 p-3 space-y-3">
            <div>
              <label className={labelCls}>Ảnh bìa</label>
              {current?.coverUrl && <img src={current.coverUrl} alt="" className="w-full rounded-xl mb-2 object-cover max-h-40" />}
              <input ref={fileRef} type="file" accept="image/jpeg,image/png,image/webp" className="hidden"
                onChange={e => { const f = e.target.files?.[0]; if (f) uploadImage(f, true); e.target.value = ''; }} />
              <button type="button" onClick={() => fileRef.current?.click()} disabled={busy === 'upload'} className="w-full px-3 py-2 rounded-xl bg-slate-100 dark:bg-slate-700 text-xs font-bold text-slate-700 dark:text-slate-100 cursor-pointer disabled:opacity-60">
                {busy === 'upload' ? 'Đang tải ảnh...' : current?.coverUrl ? 'Đổi ảnh bìa' : 'Chọn ảnh bìa'}
              </button>
              <input value={form.coverCaption} onChange={e => set('coverCaption', e.target.value)} placeholder="Chú thích ảnh" className={`${inputCls} mt-2`} />
            </div>
            <div>
              <label className={labelCls}>Chuyên mục</label>
              <select value={form.category} onChange={e => set('category', e.target.value)} className={inputCls}>
                {CATEGORIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </div>
            <div>
              <label className={labelCls}>Thẻ (cách nhau bằng dấu phẩy)</label>
              <input value={form.tags} onChange={e => set('tags', e.target.value)} className={inputCls} />
            </div>
            <div>
              <label className={labelCls}>Tác giả</label>
              <input value={form.authorName} onChange={e => set('authorName', e.target.value)} placeholder="Ban biên tập FermatTech" className={inputCls} />
            </div>
            <div>
              <label className={labelCls}>Đường dẫn (slug)</label>
              <input value={form.slug} onChange={e => set('slug', e.target.value)} placeholder="tự tạo từ tiêu đề" className={inputCls} disabled={current?.status === 'published'} />
            </div>
            <label className="flex items-center gap-2 text-xs font-semibold text-slate-700 dark:text-slate-200 cursor-pointer">
              <input type="checkbox" checked={form.isShared} onChange={e => set('isShared', e.target.checked)} /> Cho đồng nghiệp xem bài này
            </label>
          </div>

          <details className="rounded-2xl border border-slate-200 dark:border-slate-700 p-3">
            <summary className="text-xs font-bold text-slate-700 dark:text-slate-200 cursor-pointer">SEO</summary>
            <div className="space-y-2 mt-2">
              <input value={form.seoTitle} onChange={e => set('seoTitle', e.target.value)} placeholder="Tiêu đề SEO" className={inputCls} />
              <textarea value={form.seoDescription} onChange={e => set('seoDescription', e.target.value)} rows={2} placeholder="Mô tả SEO (≤ 320 ký tự)" className={inputCls} />
            </div>
          </details>

          <div className="rounded-2xl border border-slate-200 dark:border-slate-700 p-3 space-y-2">
            <label className={labelCls}>Hẹn giờ đăng (để trống = đăng ngay)</label>
            <input type="datetime-local" value={publishAt} onChange={e => setPublishAt(e.target.value)} className={inputCls} />
            <div className="flex flex-wrap gap-2 pt-1">
              {current?.status !== 'published' && (
                <button type="button" onClick={() => save()} disabled={!!busy} className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-slate-100 dark:bg-slate-700 text-xs font-bold text-slate-700 dark:text-slate-100 cursor-pointer disabled:opacity-60">
                  <Save className="w-4 h-4" /> {busy === 'save' ? 'Đang lưu...' : 'Lưu nháp'}
                </button>
              )}
              <button type="button" onClick={publish} disabled={!!busy} className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-[#0B72CE] text-white text-xs font-bold cursor-pointer disabled:opacity-60">
                <Send className="w-4 h-4" /> {busy === 'publish' ? 'Đang xuất bản...' : current?.status === 'published' ? 'Cập nhật bài đã đăng' : 'Xuất bản'}
              </button>
              {current && (current.status === 'published' || current.status === 'scheduled') && (
                <button type="button" onClick={unpublish} disabled={!!busy} className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-amber-100 text-amber-800 text-xs font-bold cursor-pointer disabled:opacity-60">
                  <EyeOff className="w-4 h-4" /> Gỡ bài
                </button>
              )}
              {current && (
                <button type="button" onClick={remove} disabled={!!busy} className="flex items-center gap-1.5 px-3 py-2 rounded-xl bg-rose-100 text-rose-700 text-xs font-bold cursor-pointer disabled:opacity-60">
                  <Trash2 className="w-4 h-4" /> Xoá
                </button>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export default SiteArticleStudio;
