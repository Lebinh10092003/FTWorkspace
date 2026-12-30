import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  Calendar,
  CheckCircle2,
  Clock,
  Edit3,
  ExternalLink,
  FileText,
  Globe,
  Link as LinkIcon,
  Loader2,
  MessageSquare,
  Plus,
  RefreshCw,
  Send,
  Sparkles,
  X,
} from 'lucide-react';
import type {
  AgentDraftType,
  InboxItem,
  PostPlan,
  PostVariant,
  PublishChannel,
  PublishingVariables,
  ScheduleRow,
  VoiceNote,
} from './publishingTypes';
import { publishingService, agentService } from './publishingService';
import AssistantPanel from './AssistantPanel';

interface CommunicationAgentPanelProps {
  idToken: string;
  userRole?: string;
  canUseAssistant?: boolean;
}

type AgentTab = 'assistant' | 'pages' | 'queue' | 'schedule' | 'inbox' | 'voice';

const PAGE_KIND_OPTIONS: Array<{ value: string; label: string; hint: string }> = [
  { value: 'facebook_page', label: 'Fanpage Facebook', hint: 'Trang/Fanpage chính thức' },
  { value: 'manual_facebook_group', label: 'Nhóm Facebook', hint: 'Nhóm cộng đồng, chị tự đăng tay' },
  { value: 'manual_zalo_group', label: 'Nhóm Zalo', hint: 'Nhóm Zalo, chị tự đăng tay' },
  { value: 'manual_other', label: 'Kênh khác', hint: 'Nơi đăng khác (website, diễn đàn...)' },
];

const DRAFT_TYPE_OPTIONS: Array<{ value: AgentDraftType; label: string; hint: string }> = [
  {
    value: 'reel',
    label: 'Reel 20-30s + caption',
    hint: 'Khung dọc, móc câu hỏi, giải thích từng bước, kêu gọi đăng ký; caption đủ ngày thi/hotline/link form/hashtag.',
  },
  {
    value: 'caption',
    label: 'Caption',
    hint: 'Tiêu đề emoji, 2-3 câu, kêu gọi đăng ký, ngày thi, hotline, link form, hashtag.',
  },
  {
    value: 'one_lesson_a_day',
    label: 'One Lesson a Day',
    hint: 'Giọng nói với phụ huynh, nhắc an toàn, KHÔNG kêu gọi đăng ký.',
  },
  {
    value: 'video_script',
    label: 'Kịch bản video ngắn 30s',
    hint: 'Hook 0-3 giây, Thân giải thích từng bước, CTA cuối; theo video.md (9:16, phụ đề, logo Fermat).',
  },
];

const DRAFT_TYPE_LABEL: Record<string, string> = {
  reel: 'Reel 20-30s + caption',
  caption: 'Caption',
  one_lesson_a_day: 'One Lesson a Day',
  video_script: 'Kịch bản video ngắn',
  weekly_plan: 'Kế hoạch nội dung tuần',
};

const QUEUE_STATUS_LABEL: Record<string, string> = {
  draft: 'Nháp',
  pending_approval: 'Chờ chị duyệt/sửa',
  approved: 'Đã duyệt',
  scheduled: 'Đã duyệt',
  published: 'Đã đăng',
  partial: 'Đã đăng một phần',
  failed: 'Lỗi',
  cancelled: 'Đã hủy',
};

const QUEUE_STATUS_STYLE: Record<string, string> = {
  draft: 'bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200',
  pending_approval: 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300',
  approved: 'bg-blue-100 text-blue-800 dark:bg-blue-950/60 dark:text-blue-300',
  scheduled: 'bg-indigo-100 text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300',
  published: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300',
  partial: 'bg-teal-100 text-teal-800',
  failed: 'bg-rose-100 text-rose-700',
  cancelled: 'bg-zinc-100 text-zinc-600',
};

const FLAG_STYLE: Record<string, string> = {
  needs_action: 'bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-900',
  praise: 'bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-900',
  complaint: 'bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-950/60 dark:text-rose-300 dark:border-rose-900',
};

const FLAG_LABEL: Record<string, string> = {
  needs_action: 'Cần xử lý',
  praise: 'Khen',
  complaint: 'Khiếu nại',
};

function formatDateTime(value?: string | null): string {
  if (!value) return 'Chưa có';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString('vi-VN', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function toLocalInput(value?: string | null): string {
  if (!value) return '';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return '';
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function pageKindLabel(kind: string): string {
  return PAGE_KIND_OPTIONS.find(o => o.value === kind)?.label || kind;
}

interface QueueCardProps {
  idToken: string;
  plan: PostPlan;
  onRefresh: () => void;
  onNotice: (type: 'ok' | 'error', text: string) => void;
}

const QueueCard: React.FC<QueueCardProps> = ({ idToken, plan, onRefresh, onNotice }) => {
  const variant: PostVariant | undefined = plan.variants[0];
  const [title, setTitle] = useState(plan.title);
  const [caption, setCaption] = useState(variant?.content || plan.base_content || '');
  const [reelScript, setReelScript] = useState(plan.reel_script || '');
  const [postUrl, setPostUrl] = useState(variant?.external_post_url || '');
  const [saving, setSaving] = useState(false);
  const [working, setWorking] = useState<string | null>(null);

  useEffect(() => {
    setTitle(plan.title);
    setCaption(variant?.content || plan.base_content || '');
    setReelScript(plan.reel_script || '');
    setPostUrl(variant?.external_post_url || '');
  }, [plan.id, plan.updated_at, plan.title, plan.base_content, plan.reel_script, variant?.content, variant?.external_post_url]);

  const statusLabel = QUEUE_STATUS_LABEL[plan.status] || plan.status;
  const statusStyle = QUEUE_STATUS_STYLE[plan.status] || QUEUE_STATUS_STYLE.draft;
  const isApproved = plan.status === 'approved' || plan.status === 'scheduled';
  const isPublished = plan.status === 'published';
  const canEdit = !isPublished && plan.status !== 'cancelled';
  const quality = (
    plan.quality_check && typeof plan.quality_check === 'object' && 'items' in plan.quality_check
      ? plan.quality_check
      : null
  ) as {
    passed: boolean;
    summary: string;
    items: Array<{ id: string; group: string; label: string; required: boolean; passed: boolean; detail: string }>;
    requiredPassed?: number;
    requiredTotal?: number;
    revisionAttempted?: boolean;
    revisionError?: string;
  } | null;

  const handleSave = async () => {
    if (!variant) return;
    setSaving(true);
    try {
      await publishingService.updatePlan(idToken, plan.id, {
        title,
        base_content: caption,
        reel_script: reelScript,
        draft_type: plan.draft_type || undefined,
      });
      await publishingService.updateVariant(idToken, variant.id, { title, content: caption });
      onNotice('ok', 'Đã lưu bản nháp. Chỉnh sửa được ghi nhận vào ghi chú giọng văn.');
      onRefresh();
    } catch (err: any) {
      onNotice('error', err?.message || 'Không thể lưu bản nháp.');
    } finally {
      setSaving(false);
    }
  };

  const handleAction = async (action: 'submit' | 'approve' | 'publish') => {
    setWorking(action);
    try {
      if (action === 'submit') {
        await agentService.submitDraft(idToken, plan.id);
        onNotice('ok', 'Đã gửi duyệt.');
      } else if (action === 'approve') {
        await agentService.approveDraft(idToken, plan.id);
        onNotice('ok', 'Đã duyệt bản nháp.');
      } else {
        await agentService.markDraftPublished(idToken, plan.id, postUrl.trim());
        onNotice('ok', 'Đã ghi nhận bài đã đăng.');
      }
      onRefresh();
    } catch (err: any) {
      onNotice('error', err?.message || 'Thao tác thất bại.');
    } finally {
      setWorking(null);
    }
  };

  return (
    <div className="rounded-2xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-800 p-4 flex flex-col gap-3 shadow-xs">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-1.5 mb-1">
            <span className={`text-[10px] font-bold px-2 py-0.5 rounded-md ${statusStyle}`}>{statusLabel}</span>
            <span className="text-[10px] font-semibold px-2 py-0.5 rounded-md bg-indigo-50 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300">
              {DRAFT_TYPE_LABEL[plan.draft_type] || plan.draft_type || 'Bài thường'}
            </span>
            {variant && (
              <span className="text-[10px] font-semibold px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200">
                {variant.channel_name}
              </span>
            )}
          </div>
          <input
            type="text"
            value={title}
            disabled={!canEdit}
            onChange={e => setTitle(e.target.value)}
            className="w-full text-sm font-bold text-slate-900 dark:text-slate-100 bg-transparent border-b border-transparent focus:border-[#0B72CE] focus:outline-none disabled:opacity-70"
          />
        </div>
        <time className="text-[11px] text-slate-400 font-mono shrink-0">{formatDateTime(plan.updated_at)}</time>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3">
        <div>
          <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300 mb-1">
            Caption để đăng
          </label>
          <textarea
            rows={6}
            value={caption}
            disabled={!canEdit}
            onChange={e => setCaption(e.target.value)}
            className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE] disabled:opacity-70"
          />
        </div>
        <div>
          <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300 mb-1">
            Kịch bản / ý reel
          </label>
          <textarea
            rows={6}
            value={reelScript}
            disabled={!canEdit}
            onChange={e => setReelScript(e.target.value)}
            placeholder="Chưa có kịch bản reel (chọn Reel hoặc One Lesson a Day khi soạn nháp)."
            className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE] disabled:opacity-70"
          />
        </div>
      </div>

      {quality && Array.isArray(quality.items) && quality.items.length > 0 && (
        <div
          className={`rounded-xl border p-3 text-[11px] ${
            quality.passed
              ? 'bg-emerald-50/70 dark:bg-emerald-950/30 border-emerald-200 dark:border-emerald-900'
              : 'bg-amber-50/80 dark:bg-amber-950/30 border-amber-200 dark:border-amber-900'
          }`}
        >
          <div className="flex flex-wrap items-center gap-2 mb-1.5">
            <span className={`text-[10px] font-bold px-2 py-0.5 rounded-md ${
              quality.passed
                ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-900/60 dark:text-emerald-200'
                : 'bg-amber-100 text-amber-800 dark:bg-amber-900/60 dark:text-amber-200'
            }`}>
              Tự chấm checklist: {quality.passed ? 'ĐẠT' : 'KHÔNG ĐẠT'}
            </span>
            {quality.revisionAttempted && (
              <span className="text-[10px] text-slate-500 dark:text-slate-400">đã thử sửa 1 lần</span>
            )}
            {typeof quality.requiredPassed === 'number' && typeof quality.requiredTotal === 'number' && (
              <span className="text-[10px] text-slate-500 dark:text-slate-400">
                {quality.requiredPassed}/{quality.requiredTotal} mục bắt buộc
              </span>
            )}
          </div>
          <p className={`font-semibold mb-1.5 ${quality.passed ? 'text-emerald-800 dark:text-emerald-300' : 'text-amber-800 dark:text-amber-300'}`}>
            {quality.summary}
          </p>
          {quality.revisionError && (
            <p className="text-rose-600 dark:text-rose-400 mb-1.5">Lỗi khi sửa lần 1: {quality.revisionError}</p>
          )}
          <ul className="grid grid-cols-1 md:grid-cols-2 gap-1">
            {quality.items.filter(item => item.required).map(item => (
              <li key={item.id} className="flex items-start gap-1.5">
                <span className={item.passed ? 'text-emerald-600' : 'text-rose-600'}>{item.passed ? '✓' : '✗'}</span>
                <span className="text-slate-700 dark:text-slate-300">
                  <span className="font-semibold">[{item.group}] {item.label}</span>
                  {!item.passed && item.detail ? <span className="block text-rose-600 dark:text-rose-400">{item.detail}</span> : null}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {isApproved && !isPublished && (
        <div className="flex flex-col sm:flex-row gap-2 p-3 rounded-xl bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-900">
          <div className="flex-1">
            <label className="block text-[11px] font-bold text-emerald-800 dark:text-emerald-300 mb-1">
              Link bài đã đăng (chị dán sau khi đăng xong)
            </label>
            <input
              type="url"
              value={postUrl}
              onChange={e => setPostUrl(e.target.value)}
              placeholder="https://facebook.com/..."
              className="w-full px-3 py-2 text-xs rounded-xl border border-emerald-200 dark:border-emerald-800 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-emerald-500"
            />
          </div>
          <div className="flex items-end">
            <button
              type="button"
              disabled={working === 'publish'}
              onClick={() => handleAction('publish')}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-bold rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white cursor-pointer disabled:opacity-50"
            >
              {working === 'publish' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
              <span>Đã đăng</span>
            </button>
          </div>
        </div>
      )}

      {isPublished && variant?.external_post_url && (
        <a
          href={variant.external_post_url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#0B72CE] hover:underline break-all"
        >
          <ExternalLink className="w-3.5 h-3.5 shrink-0" />
          <span>{variant.external_post_url}</span>
        </a>
      )}

      {!isApproved && !isPublished && (
        <div className="flex items-center gap-1.5 text-[11px] font-semibold text-amber-700 dark:text-amber-300">
          <AlertCircle className="w-3.5 h-3.5 shrink-0" />
          <span>Chưa được duyệt — hệ thống chặn cứng việc đánh dấu đã đăng.</span>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100 dark:border-slate-700/60">
        <div className="flex flex-wrap items-center gap-2">
          {canEdit && (
            <button
              type="button"
              onClick={handleSave}
              disabled={saving}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-700 dark:hover:bg-slate-600 text-slate-700 dark:text-slate-100 cursor-pointer disabled:opacity-50"
            >
              {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Edit3 className="w-3.5 h-3.5" />}
              <span>Lưu chỉnh sửa</span>
            </button>
          )}
          {plan.status === 'draft' && (
            <button
              type="button"
              onClick={() => handleAction('submit')}
              disabled={working === 'submit'}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-bold rounded-lg bg-amber-500 hover:bg-amber-600 text-white cursor-pointer disabled:opacity-50"
            >
              {working === 'submit' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
              <span>Gửi duyệt</span>
            </button>
          )}
          {plan.status === 'pending_approval' && (
            <button
              type="button"
              onClick={() => handleAction('approve')}
              disabled={working === 'approve'}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-bold rounded-lg bg-[#0B72CE] hover:bg-[#075CA8] text-white cursor-pointer disabled:opacity-50"
            >
              {working === 'approve' ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
              <span>Duyệt bài</span>
            </button>
          )}
        </div>
        <span className="text-[11px] text-slate-400">
          {isPublished ? `Đã đăng lúc ${formatDateTime(variant?.published_at)}` : `Cập nhật ${formatDateTime(plan.updated_at)}`}
        </span>
      </div>
    </div>
  );
};

const CommunicationAgentPanel: React.FC<CommunicationAgentPanelProps> = ({ idToken, userRole, canUseAssistant = true }) => {
  const [activeTab, setActiveTab] = useState<AgentTab>(canUseAssistant ? 'assistant' : 'pages');
  const [channels, setChannels] = useState<PublishChannel[]>([]);
  const [plans, setPlans] = useState<PostPlan[]>([]);
  const [variables, setVariables] = useState<PublishingVariables>({
    hotline: '',
    zalo_link: '',
    form_link: '',
    exam_date: '',
  });
  const [schedule, setSchedule] = useState<ScheduleRow[]>([]);
  const [inbox, setInbox] = useState<InboxItem[]>([]);
  const [voiceNotes, setVoiceNotes] = useState<VoiceNote[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [notice, setNotice] = useState<{ type: 'ok' | 'error'; text: string } | null>(null);

  // Variables saving
  const [savingVariables, setSavingVariables] = useState(false);

  // Page modal
  const [pageModalOpen, setPageModalOpen] = useState(false);
  const [editingPage, setEditingPage] = useState<PublishChannel | null>(null);
  const [pageName, setPageName] = useState('');
  const [pageKind, setPageKind] = useState('facebook_page');
  const [pageLink, setPageLink] = useState('');
  const [pageTarget, setPageTarget] = useState('3');
  const [pageBrief, setPageBrief] = useState('');
  const [pageLastPosted, setPageLastPosted] = useState('');
  const [pageActive, setPageActive] = useState(true);
  const [savingPage, setSavingPage] = useState(false);

  // Chat với agent
  const [chatMessage, setChatMessage] = useState('');
  const [chatChannelId, setChatChannelId] = useState('');
  const [chatBusy, setChatBusy] = useState(false);
  const [chatResult, setChatResult] = useState<string | null>(null);

  // Draft modal
  const [draftPage, setDraftPage] = useState<PublishChannel | null>(null);
  const [draftType, setDraftType] = useState<AgentDraftType>('reel');
  const [draftTopic, setDraftTopic] = useState('');
  const [generatingDraft, setGeneratingDraft] = useState(false);

  // Voice note form
  const [voiceChannelId, setVoiceChannelId] = useState('');
  const [voiceContent, setVoiceContent] = useState('');
  const [savingVoice, setSavingVoice] = useState(false);
  const [voiceFilterChannel, setVoiceFilterChannel] = useState('');

  // Inbox form
  const [inboxChannelId, setInboxChannelId] = useState('');
  const [inboxText, setInboxText] = useState('');
  const [savingInbox, setSavingInbox] = useState(false);

  const showNotice = useCallback((type: 'ok' | 'error', text: string) => {
    setNotice({ type, text });
    window.setTimeout(() => setNotice(current => (current?.text === text ? null : current)), 4500);
  }, []);

  const loadData = useCallback(async (silent = false) => {
    if (silent) setRefreshing(true);
    else setLoading(true);
    try {
      const [channelsRes, plansRes, varsRes, scheduleRes, inboxRes, notesRes] = await Promise.all([
        publishingService.getChannels(idToken).catch(() => []),
        publishingService.getPlans(idToken).catch(() => []),
        agentService.getVariables(idToken).catch(() => ({ hotline: '', zalo_link: '', form_link: '', exam_date: '' })),
        agentService.getSchedule(idToken).catch(() => []),
        agentService.getInboxItems(idToken).catch(() => []),
        agentService.getVoiceNotes(idToken).catch(() => []),
      ]);
      setChannels(channelsRes);
      setPlans(plansRes);
      setVariables(varsRes);
      setSchedule(scheduleRes);
      setInbox(inboxRes);
      setVoiceNotes(notesRes);
    } catch (err: any) {
      showNotice('error', err?.message || 'Không thể tải dữ liệu agent truyền thông.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [idToken, showNotice]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const scheduleByChannel = useMemo(() => {
    const map = new Map<number, ScheduleRow>();
    schedule.forEach(row => map.set(row.channelId, row));
    return map;
  }, [schedule]);

  const agentPlans = useMemo(() => {
    // Show all plans that have a draft_type or a channel variant (GĐ1 queue)
    return plans.filter(p => Boolean(p.draft_type) || p.variants.some(v => Boolean(v.channel_id)));
  }, [plans]);

  const filteredVoiceNotes = useMemo(() => {
    if (!voiceFilterChannel) return voiceNotes;
    return voiceNotes.filter(n => String(n.channelId || '') === voiceFilterChannel);
  }, [voiceNotes, voiceFilterChannel]);

  const openAddPage = () => {
    setEditingPage(null);
    setPageName('');
    setPageKind('facebook_page');
    setPageLink('');
    setPageTarget('3');
    setPageBrief('');
    setPageLastPosted('');
    setPageActive(true);
    setPageModalOpen(true);
  };

  const openEditPage = (channel: PublishChannel) => {
    setEditingPage(channel);
    setPageName(channel.name);
    setPageKind(channel.kind);
    setPageLink(channel.link_url || '');
    setPageTarget(String(channel.target_per_week ?? 3));
    setPageBrief(channel.content_brief || '');
    setPageLastPosted(toLocalInput(channel.last_posted_at));
    setPageActive(channel.is_active);
    setPageModalOpen(true);
  };

  const handleSavePage = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!pageName.trim()) {
      showNotice('error', 'Vui lòng nhập tên Page/Group.');
      return;
    }
    setSavingPage(true);
    try {
      const payload = {
        name: pageName.trim(),
        kind: pageKind,
        link_url: pageLink.trim(),
        target_per_week: Math.max(0, parseInt(pageTarget, 10) || 0),
        content_brief: pageBrief.trim(),
        last_posted_at: pageLastPosted ? new Date(pageLastPosted).toISOString() : null,
        is_active: pageActive,
        is_shared: editingPage ? editingPage.is_shared : false,
      };
      if (editingPage) {
        await publishingService.updateChannel(idToken, editingPage.id, {
          name: payload.name,
          link_url: payload.link_url,
          target_per_week: payload.target_per_week,
          content_brief: payload.content_brief,
          last_posted_at: payload.last_posted_at,
          is_active: payload.is_active,
        });
        showNotice('ok', 'Đã cập nhật Page/Group.');
      } else {
        await publishingService.createChannel(idToken, {
          ...payload,
          config: pageKind === 'manual_facebook_group' || pageKind === 'manual_zalo_group'
            ? { group_url: payload.link_url }
            : {},
        });
        showNotice('ok', 'Đã thêm Page/Group.');
      }
      setPageModalOpen(false);
      await loadData(true);
    } catch (err: any) {
      showNotice('error', err?.message || 'Không thể lưu Page/Group.');
    } finally {
      setSavingPage(false);
    }
  };

  const openDraftModal = (channel: PublishChannel) => {
    setDraftPage(channel);
    setDraftType('reel');
    setDraftTopic('');
  };

  const handleGenerateDraft = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!draftPage) return;
    setGeneratingDraft(true);
    try {
      const res = await agentService.generateDraft(idToken, draftPage.id, {
        draftType,
        topic: draftTopic.trim(),
      });
      setDraftPage(null);
      showNotice(
        res.warnings.length ? 'error' : 'ok',
        res.warnings.length
          ? `Đã soạn nháp nhưng còn thiếu biến: ${res.warnings.join('; ')}`
          : `Đã soạn nháp cho ${draftPage.name}. Vào Hàng chờ duyệt để xem/sửa.`,
      );
      setActiveTab('queue');
      await loadData(true);
    } catch (err: any) {
      showNotice('error', err?.message || 'Không thể soạn nháp.');
    } finally {
      setGeneratingDraft(false);
    }
  };

  const handleAgentChat = async (e: React.FormEvent) => {
    e.preventDefault();
    const message = chatMessage.trim();
    if (!message) return;
    setChatBusy(true);
    setChatResult(null);
    try {
      const res = await agentService.chat(idToken, {
        message,
        channelId: chatChannelId ? Number(chatChannelId) : null,
      });
      if (res?.plan && typeof res.plan === 'object') {
        const qc = res.qualityCheck || res.plan.quality_check;
        setChatResult(
          `Đã soạn nháp "${res.plan.title}" (${DRAFT_TYPE_LABEL[res.plan.draft_type] || res.plan.draft_type}).` +
          (qc?.summary ? ` Tự chấm: ${qc.summary}` : ''),
        );
        setActiveTab('queue');
        await loadData(true);
      } else if (res?.result?.reply) {
        setChatResult(res.result.reply);
      } else if (res?.result?.plan) {
        setChatResult(`${res.result.title}:\n${res.result.plan}`);
      } else {
        setChatResult('Đã xử lý yêu cầu.');
      }
      setChatMessage('');
    } catch (err: any) {
      showNotice('error', err?.message || 'Không thể gửi yêu cầu cho agent.');
    } finally {
      setChatBusy(false);
    }
  };

  const handleSaveVariables = async () => {
    setSavingVariables(true);
    try {
      const saved = await agentService.updateVariables(idToken, variables);
      setVariables({
        hotline: saved.hotline || '',
        zalo_link: saved.zalo_link || '',
        form_link: saved.form_link || '',
        exam_date: saved.exam_date || '',
      });
      showNotice('ok', 'Đã lưu biến nội dung vào SystemConfig.');
    } catch (err: any) {
      showNotice('error', err?.message || 'Không thể lưu biến nội dung.');
    } finally {
      setSavingVariables(false);
    }
  };

  const handleCheckAlerts = async () => {
    try {
      const res = await agentService.checkScheduleAlerts(idToken);
      const rows = await agentService.getSchedule(idToken);
      setSchedule(rows);
      showNotice('ok', `Đã kiểm tra lịch và gửi ${res.count} nhắc về Workspace.`);
    } catch (err: any) {
      showNotice('error', err?.message || 'Không thể kiểm tra lịch.');
    }
  };

  const handleCreateVoiceNote = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!voiceContent.trim()) {
      showNotice('error', 'Vui lòng nhập ghi chú giọng văn.');
      return;
    }
    setSavingVoice(true);
    try {
      await agentService.createVoiceNote(idToken, {
        channelId: voiceChannelId ? Number(voiceChannelId) : null,
        content: voiceContent.trim(),
      });
      setVoiceContent('');
      showNotice('ok', 'Đã lưu ghi chú giọng văn. Lần soạn nháp sau sẽ dùng lại.');
      const notes = await agentService.getVoiceNotes(idToken);
      setVoiceNotes(notes);
    } catch (err: any) {
      showNotice('error', err?.message || 'Không thể lưu ghi chú.');
    } finally {
      setSavingVoice(false);
    }
  };

  const handleCreateInbox = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inboxText.trim()) {
      showNotice('error', 'Vui lòng dán nội dung bình luận/tin nhắn.');
      return;
    }
    setSavingInbox(true);
    try {
      const item = await agentService.createInboxItem(idToken, {
        channelId: inboxChannelId ? Number(inboxChannelId) : null,
        text: inboxText.trim(),
      });
      setInbox(prev => [item, ...prev]);
      setInboxText('');
      if (item.analysisError) {
        showNotice('error', 'Đã lưu nội dung nhưng chưa tóm tắt được (dịch vụ AI lỗi).');
      } else {
        showNotice('ok', 'Đã tóm tắt và gắn cờ bình luận/tin nhắn.');
      }
    } catch (err: any) {
      showNotice('error', err?.message || 'Không thể phân tích nội dung.');
    } finally {
      setSavingInbox(false);
    }
  };

  const handleInboxHandled = async (id: number) => {
    try {
      const updated = await agentService.markInboxHandled(idToken, id);
      setInbox(prev => prev.map(item => (item.id === id ? updated : item)));
    } catch (err: any) {
      showNotice('error', err?.message || 'Không thể cập nhật trạng thái.');
    }
  };

  const tabButton = (tab: AgentTab, label: string, icon: React.ReactNode, badge?: number) => (
    <button
      type="button"
      onClick={() => setActiveTab(tab)}
      className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-bold transition cursor-pointer ${
        activeTab === tab
          ? 'bg-white dark:bg-slate-800 text-[#0B72CE] shadow-xs'
          : 'text-slate-600 dark:text-slate-300 hover:text-slate-900 dark:hover:text-white'
      }`}
    >
      {icon}
      <span>{label}</span>
      {typeof badge === 'number' && badge > 0 && (
        <span className="ml-0.5 px-1.5 py-0.5 rounded-full bg-rose-500 text-white text-[10px] leading-none">{badge}</span>
      )}
    </button>
  );

  if (loading) {
    return (
      <div className="grid h-64 place-items-center text-xs font-semibold text-slate-500">
        Đang tải Agent truyền thông...
      </div>
    );
  }

  const pendingQueueCount = agentPlans.filter(p => p.status === 'draft' || p.status === 'pending_approval').length;
  const scheduleAlertCount = schedule.filter(r => r.status === 'overdue' || r.status === 'due_soon').length;
  const openInboxCount = inbox.filter(i => i.status === 'open').length;

  return (
    <div className="flex flex-col gap-4">
      {notice && (
        <div
          className={`flex items-start justify-between gap-3 px-4 py-3 rounded-2xl border text-xs font-semibold ${
            notice.type === 'ok'
              ? 'bg-emerald-50 dark:bg-emerald-950/40 border-emerald-200 dark:border-emerald-900 text-emerald-800 dark:text-emerald-300'
              : 'bg-rose-50 dark:bg-rose-950/40 border-rose-200 dark:border-rose-900 text-rose-800 dark:text-rose-300'
          }`}
        >
          <div className="flex items-center gap-2">
            {notice.type === 'ok' ? <CheckCircle2 className="w-4 h-4 shrink-0" /> : <AlertCircle className="w-4 h-4 shrink-0" />}
            <span>{notice.text}</span>
          </div>
          <button type="button" onClick={() => setNotice(null)} className="opacity-60 hover:opacity-100 cursor-pointer">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 bg-white dark:bg-slate-800 p-4 rounded-2xl border border-slate-200 dark:border-slate-700 shadow-xs">
        <div>
          <h2 className="text-base font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-indigo-500" />
            Agent truyền thông (chạy thử GĐ1)
          </h2>
          <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
            Chị Phương duyệt mọi bài. Agent chỉ soạn nháp và báo bình luận/tin nhắn, không tự đăng và không tự trả lời.
            {userRole ? ` · Vai trò: ${userRole}` : ''}
          </p>
        </div>
        <div className="flex items-center gap-2">
          <div className="flex flex-wrap items-center gap-1 p-1 bg-slate-100 dark:bg-slate-700/60 rounded-2xl">
            {canUseAssistant && tabButton('assistant', 'Trợ lý', <Sparkles className="w-3.5 h-3.5" />)}
            {tabButton('pages', 'Page/Group', <Globe className="w-3.5 h-3.5" />)}
            {tabButton('queue', 'Hàng chờ duyệt', <FileText className="w-3.5 h-3.5" />, pendingQueueCount)}
            {tabButton('schedule', 'Lịch & cảnh báo', <Calendar className="w-3.5 h-3.5" />, scheduleAlertCount)}
            {tabButton('inbox', 'Bình luận/Tin nhắn', <MessageSquare className="w-3.5 h-3.5" />, openInboxCount)}
            {tabButton('voice', 'Ghi chú giọng văn', <Edit3 className="w-3.5 h-3.5" />)}
          </div>
          <button
            type="button"
            onClick={() => loadData(true)}
            disabled={refreshing}
            className="p-2 rounded-xl border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 cursor-pointer"
            title="Làm mới"
          >
            <RefreshCw className={`w-4 h-4 ${refreshing ? 'animate-spin text-[#0B72CE]' : ''}`} />
          </button>
        </div>
      </div>

      {/* ---------------- TRỢ LÝ CHÍNH (GĐ1b) ---------------- */}
      {activeTab === 'assistant' && canUseAssistant && (
        <AssistantPanel idToken={idToken} />
      )}

      {/* ---------------- CHAT VỚI AGENT ---------------- */}
      <form
        onSubmit={handleAgentChat}
        className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 p-4 shadow-xs flex flex-col gap-2"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">Chat với agent truyền thông</h3>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              VD: "soạn kịch bản video 30s về kỳ thi", "lập kế hoạch nội dung tuần", "trả lời bình luận ...". Agent chỉ soạn nháp.
            </p>
          </div>
          <select
            value={chatChannelId}
            onChange={e => setChatChannelId(e.target.value)}
            className="px-2.5 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-700 dark:text-slate-200 focus:outline-none focus:border-[#0B72CE]"
          >
            <option value="">(Chọn Page/Group cho bài/kịch bản)</option>
            {channels.map(ch => (
              <option key={ch.id} value={ch.id}>{ch.name}</option>
            ))}
          </select>
        </div>
        <div className="flex flex-col sm:flex-row gap-2">
          <input
            type="text"
            value={chatMessage}
            onChange={e => setChatMessage(e.target.value)}
            placeholder="soạn kịch bản video 30s về kỳ thi"
            className="flex-1 px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
          />
          <button
            type="submit"
            disabled={chatBusy || !chatMessage.trim()}
            className="inline-flex items-center justify-center gap-1.5 px-3.5 py-2 text-xs font-bold rounded-xl bg-[#0B72CE] hover:bg-[#075CA8] text-white cursor-pointer disabled:opacity-50"
          >
            {chatBusy ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Send className="w-3.5 h-3.5" />}
            <span>Gửi agent</span>
          </button>
        </div>
        {chatResult && (
          <pre className="whitespace-pre-wrap text-[11px] text-slate-700 dark:text-slate-200 bg-slate-50 dark:bg-slate-900 rounded-xl p-3 border border-slate-200 dark:border-slate-700">
            {chatResult}
          </pre>
        )}
      </form>

      {/* ---------------- PAGE / GROUP ---------------- */}
      {activeTab === 'pages' && (
        <div className="flex flex-col gap-4">
          <div className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 p-4 shadow-xs">
            <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
              <div>
                <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">Biến nội dung dùng chung</h3>
                <p className="text-[11px] text-slate-500 dark:text-slate-400">
                  Hotline, Zalo, link form, ngày thi lưu trong SystemConfig và được chèn vào prompt, không viết cứng trong mã.
                </p>
              </div>
              <button
                type="button"
                onClick={handleSaveVariables}
                disabled={savingVariables}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-bold rounded-xl bg-slate-900 dark:bg-slate-700 hover:bg-slate-800 text-white cursor-pointer disabled:opacity-50"
              >
                {savingVariables ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
                <span>Lưu biến</span>
              </button>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              <div>
                <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300 mb-1">Hotline</label>
                <input
                  type="text"
                  value={variables.hotline}
                  onChange={e => setVariables(v => ({ ...v, hotline: e.target.value }))}
                  placeholder="VD: 1900 xxxx"
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                />
              </div>
              <div>
                <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300 mb-1">Link Zalo</label>
                <input
                  type="text"
                  value={variables.zalo_link}
                  onChange={e => setVariables(v => ({ ...v, zalo_link: e.target.value }))}
                  placeholder="https://zalo.me/..."
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                />
              </div>
              <div>
                <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300 mb-1">Link form đăng ký</label>
                <input
                  type="text"
                  value={variables.form_link}
                  onChange={e => setVariables(v => ({ ...v, form_link: e.target.value }))}
                  placeholder="https://form..."
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                />
              </div>
              <div>
                <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300 mb-1">Ngày thi</label>
                <input
                  type="text"
                  value={variables.exam_date}
                  onChange={e => setVariables(v => ({ ...v, exam_date: e.target.value }))}
                  placeholder="VD: 15/01/2027"
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                />
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">Page / Group chị muốn đăng ({channels.length})</h3>
            <button
              type="button"
              onClick={openAddPage}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 text-xs font-bold rounded-xl bg-[#0B72CE] hover:bg-[#075CA8] text-white cursor-pointer"
            >
              <Plus className="w-4 h-4" />
              <span>Thêm Page/Group</span>
            </button>
          </div>

          {channels.length === 0 ? (
            <div className="p-10 rounded-2xl border border-dashed border-slate-300 dark:border-slate-700 text-center bg-white dark:bg-slate-800">
              <Globe className="w-10 h-10 mx-auto text-slate-300 dark:text-slate-600 mb-2" />
              <p className="text-sm font-bold text-slate-700 dark:text-slate-200">Chưa có Page/Group nào</p>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 mb-4">
                Chị tự nhập tên, link, loại và tần suất đăng. Không cần nhập mật khẩu Facebook.
              </p>
              <button
                type="button"
                onClick={openAddPage}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#0B72CE] text-white text-xs font-bold cursor-pointer"
              >
                <Plus className="w-4 h-4" />
                <span>Thêm Page/Group đầu tiên</span>
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
              {channels.map(channel => {
                const row = scheduleByChannel.get(channel.id);
                const flag = row?.flag || '';
                return (
                  <div
                    key={channel.id}
                    className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 p-4 flex flex-col gap-3 shadow-xs"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <span className="text-[10px] font-bold px-2 py-0.5 rounded-md bg-blue-50 text-blue-700 dark:bg-blue-950/50 dark:text-blue-300">
                          {pageKindLabel(channel.kind)}
                        </span>
                        <h4 className="text-sm font-bold text-slate-900 dark:text-slate-100 mt-1.5 truncate">{channel.name}</h4>
                        {channel.link_url ? (
                          <a
                            href={channel.link_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="inline-flex items-center gap-1 text-[11px] text-[#0B72CE] hover:underline break-all mt-0.5"
                          >
                            <LinkIcon className="w-3 h-3 shrink-0" />
                            <span>{channel.link_url}</span>
                          </a>
                        ) : (
                          <p className="text-[11px] text-slate-400 mt-0.5">Chưa có link</p>
                        )}
                      </div>
                      <span
                        className={`shrink-0 text-[10px] font-bold px-2 py-0.5 rounded-full ${
                          channel.is_active
                            ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                            : 'bg-slate-100 text-slate-500 dark:bg-slate-700 dark:text-slate-300'
                        }`}
                      >
                        {channel.is_active ? 'Đang bật' : 'Đang tắt'}
                      </span>
                    </div>

                    <div className="grid grid-cols-2 gap-2 text-[11px]">
                      <div className="p-2 rounded-xl bg-slate-50 dark:bg-slate-900/60">
                        <div className="text-slate-400">Tần suất</div>
                        <div className="font-bold text-slate-800 dark:text-slate-100">{channel.target_per_week} bài/tuần</div>
                      </div>
                      <div className="p-2 rounded-xl bg-slate-50 dark:bg-slate-900/60">
                        <div className="text-slate-400">Bài cuối</div>
                        <div className="font-bold text-slate-800 dark:text-slate-100">{formatDateTime(channel.last_posted_at)}</div>
                      </div>
                    </div>

                    {channel.content_brief && (
                      <p className="text-[11px] text-slate-600 dark:text-slate-300 bg-slate-50 dark:bg-slate-900/60 rounded-xl p-2.5 whitespace-pre-line">
                        {channel.content_brief}
                      </p>
                    )}

                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        disabled={!channel.is_active}
                        onClick={() => openDraftModal(channel)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-bold rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white cursor-pointer disabled:opacity-50"
                      >
                        <Sparkles className="w-3.5 h-3.5" />
                        <span>Soạn nháp</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => openEditPage(channel)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-xl bg-slate-100 hover:bg-slate-200 dark:bg-slate-700 dark:hover:bg-slate-600 text-slate-700 dark:text-slate-200 cursor-pointer"
                      >
                        <Edit3 className="w-3.5 h-3.5" />
                        <span>Sửa</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setVoiceChannelId(String(channel.id));
                          setVoiceFilterChannel(String(channel.id));
                          setActiveTab('voice');
                        }}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold rounded-xl text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700 cursor-pointer"
                      >
                        <Edit3 className="w-3.5 h-3.5" />
                        <span>Giọng văn</span>
                      </button>
                      {flag && (
                        <span
                          className={`ml-auto text-[10px] font-bold px-2 py-0.5 rounded-full ${
                            flag === 'sót'
                              ? 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300'
                              : 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300'
                          }`}
                        >
                          {flag}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* ---------------- QUEUE ---------------- */}
      {activeTab === 'queue' && (
        <div className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">Hàng chờ duyệt bài</h3>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">
                Nháp → Chờ chị duyệt/sửa → Đã duyệt → Đã đăng. Chỉ bản Đã duyệt mới đánh dấu được Đã đăng.
              </p>
            </div>
            <div className="flex gap-1 text-[10px] font-semibold text-slate-500 dark:text-slate-400">
              <span className="px-2 py-1 rounded-md bg-slate-100 dark:bg-slate-700">Nháp</span>
              <span className="px-2 py-1 rounded-md bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">Chờ duyệt</span>
              <span className="px-2 py-1 rounded-md bg-blue-100 text-blue-800 dark:bg-blue-950/60 dark:text-blue-300">Đã duyệt</span>
              <span className="px-2 py-1 rounded-md bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300">Đã đăng</span>
            </div>
          </div>

          {agentPlans.length === 0 ? (
            <div className="p-10 rounded-2xl border border-dashed border-slate-300 dark:border-slate-700 text-center bg-white dark:bg-slate-800 text-xs text-slate-500 dark:text-slate-400">
              Chưa có bản nháp nào. Sang tab Page/Group và bấm “Soạn nháp”.
            </div>
          ) : (
            <div className="flex flex-col gap-3">
              {agentPlans.map(plan => (
                <QueueCard
                  key={plan.id}
                  idToken={idToken}
                  plan={plan}
                  onRefresh={() => loadData(true)}
                  onNotice={showNotice}
                />
              ))}
            </div>
          )}
        </div>
      )}

      {/* ---------------- SCHEDULE ---------------- */}
      {activeTab === 'schedule' && (
        <div className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 p-4 shadow-xs flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">Lịch đăng theo Page/Group</h3>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">
                Theo dõi bài cuối, mục tiêu tuần và cảnh báo “sắp trễ/sót”; gửi nhắc qua thông báo Workspace.
              </p>
            </div>
            <button
              type="button"
              onClick={handleCheckAlerts}
              className="inline-flex items-center gap-1.5 px-3 py-2 text-xs font-bold rounded-xl bg-amber-500 hover:bg-amber-600 text-white cursor-pointer"
            >
              <Clock className="w-3.5 h-3.5" />
              <span>Kiểm tra & gửi nhắc</span>
            </button>
          </div>

          {schedule.length === 0 ? (
            <p className="py-8 text-center text-xs text-slate-400">Chưa có Page/Group nào đang bật.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="border-b border-slate-200 dark:border-slate-700 text-slate-500 dark:text-slate-400">
                    <th className="py-2.5 px-2 font-semibold">Page/Group</th>
                    <th className="py-2.5 px-2 font-semibold">Bài cuối</th>
                    <th className="py-2.5 px-2 font-semibold text-center">Chỉ tiêu/tuần</th>
                    <th className="py-2.5 px-2 font-semibold text-center">Tuần này</th>
                    <th className="py-2.5 px-2 font-semibold text-center">Còn thiếu</th>
                    <th className="py-2.5 px-2 font-semibold">Cờ</th>
                    <th className="py-2.5 px-2 font-semibold">Ghi chú</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {schedule.map(row => (
                    <tr key={row.channelId} className="align-top">
                      <td className="py-2.5 px-2">
                        <div className="font-bold text-slate-900 dark:text-slate-100">{row.channelName}</div>
                        <div className="text-[10px] text-slate-400">{row.kindDisplay}</div>
                      </td>
                      <td className="py-2.5 px-2 font-mono text-slate-600 dark:text-slate-300">{formatDateTime(row.lastPostedAt)}</td>
                      <td className="py-2.5 px-2 text-center font-bold">{row.targetPerWeek}</td>
                      <td className="py-2.5 px-2 text-center font-bold text-emerald-700 dark:text-emerald-300">{row.postsThisWeek}</td>
                      <td className="py-2.5 px-2 text-center font-bold">{row.remaining}</td>
                      <td className="py-2.5 px-2">
                        {row.flag ? (
                          <span
                            className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                              row.flag === 'sót'
                                ? 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300'
                                : 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300'
                            }`}
                          >
                            {row.flag}
                          </span>
                        ) : (
                          <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300">
                            Ổn
                          </span>
                        )}
                      </td>
                      <td className="py-2.5 px-2 text-slate-600 dark:text-slate-300 max-w-md">{row.message}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* ---------------- INBOX ---------------- */}
      {activeTab === 'inbox' && (
        <div className="flex flex-col gap-4">
          <form
            onSubmit={handleCreateInbox}
            className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 p-4 shadow-xs flex flex-col gap-3"
          >
            <div>
              <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">Khu ghi nhận bình luận / tin nhắn</h3>
              <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                Chị dán bình luận, tin nhắn hoặc số liệu vào đây. Agent chỉ tóm tắt và gắn cờ — <b>không tự trả lời</b>.
              </p>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <div>
                <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300 mb-1">Gắn với Page/Group (tùy chọn)</label>
                <select
                  value={inboxChannelId}
                  onChange={e => setInboxChannelId(e.target.value)}
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                >
                  <option value="">Không gắn page cụ thể</option>
                  {channels.map(ch => (
                    <option key={ch.id} value={ch.id}>{ch.name}</option>
                  ))}
                </select>
              </div>
              <div className="md:col-span-2">
                <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300 mb-1">Nội dung chị dán vào</label>
                <textarea
                  rows={4}
                  value={inboxText}
                  onChange={e => setInboxText(e.target.value)}
                  placeholder={'Ví dụ:\nPH Ngọc Anh: Bao giờ có lịch thi?\nPH Minh: Link đăng ký báo lỗi\nPH Lan: Bé nhà mình học rất thích'}
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                />
              </div>
            </div>
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={savingInbox}
                className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-bold rounded-xl bg-[#0B72CE] hover:bg-[#075CA8] text-white cursor-pointer disabled:opacity-50"
              >
                {savingInbox ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
                <span>Tóm tắt & gắn cờ</span>
              </button>
            </div>
          </form>

          {inbox.length === 0 ? (
            <div className="p-10 rounded-2xl border border-dashed border-slate-300 dark:border-slate-700 text-center bg-white dark:bg-slate-800 text-xs text-slate-500 dark:text-slate-400">
              Chưa có mục nào. Chị dán bình luận/tin nhắn ở trên để agent tóm tắt.
            </div>
          ) : (
            <div className="flex flex-col gap-3">
              {inbox.map(item => (
                <div
                  key={item.id}
                  className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 p-4 shadow-xs flex flex-col gap-2.5"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span
                        className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                          item.status === 'handled'
                            ? 'bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300'
                            : 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300'
                        }`}
                      >
                        {item.status === 'handled' ? 'Đã xem' : 'Chờ chị xem'}
                      </span>
                      {item.channelName && (
                        <span className="text-[10px] font-semibold px-2 py-0.5 rounded-md bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300">
                          {item.channelName}
                        </span>
                      )}
                      {item.flags.map(flag => (
                        <span
                          key={flag}
                          className={`text-[10px] font-bold px-2 py-0.5 rounded-full border ${FLAG_STYLE[flag] || 'bg-slate-100 text-slate-600'}`}
                        >
                          {FLAG_LABEL[flag] || flag}
                        </span>
                      ))}
                    </div>
                    <div className="flex items-center gap-2">
                      <span className="text-[10px] text-slate-400 font-mono">{formatDateTime(item.createdAt)}</span>
                      {item.status === 'open' && (
                        <button
                          type="button"
                          onClick={() => handleInboxHandled(item.id)}
                          className="inline-flex items-center gap-1 px-2.5 py-1 text-[11px] font-semibold rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-700 dark:hover:bg-slate-600 text-slate-700 dark:text-slate-200 cursor-pointer"
                        >
                          <CheckCircle2 className="w-3 h-3" />
                          <span>Đã xem</span>
                        </button>
                      )}
                    </div>
                  </div>
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                    <div className="p-2.5 rounded-xl bg-slate-50 dark:bg-slate-900/60 text-[11px] text-slate-600 dark:text-slate-300 whitespace-pre-line">
                      <div className="text-[10px] font-bold text-slate-400 uppercase mb-1">Nội dung gốc</div>
                      {item.rawText}
                    </div>
                    <div className="p-2.5 rounded-xl bg-blue-50/60 dark:bg-blue-950/30 text-[11px] text-slate-700 dark:text-slate-200 whitespace-pre-line">
                      <div className="text-[10px] font-bold text-blue-500 uppercase mb-1">Agent tóm tắt</div>
                      {item.summary || `Chưa tóm tắt được: ${item.analysisError || 'AI không phản hồi'}`}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* ---------------- VOICE NOTES ---------------- */}
      {activeTab === 'voice' && (
        <div className="flex flex-col gap-4">
          <form
            onSubmit={handleCreateVoiceNote}
            className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 p-4 shadow-xs flex flex-col gap-3"
          >
            <div>
              <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100">Ghi chú giọng văn</h3>
              <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                Chị ghi điều chị muốn agent nhớ (từ ngữ nên/không nên dùng, cách xưng hô, độ dài...). Khi chị sửa bản nháp, hệ thống cũng tự lưu lại.
              </p>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              <div>
                <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300 mb-1">Áp dụng cho</label>
                <select
                  value={voiceChannelId}
                  onChange={e => setVoiceChannelId(e.target.value)}
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                >
                  <option value="">Tất cả Page/Group</option>
                  {channels.map(ch => (
                    <option key={ch.id} value={ch.id}>{ch.name}</option>
                  ))}
                </select>
              </div>
              <div className="md:col-span-2">
                <label className="block text-[11px] font-bold text-slate-600 dark:text-slate-300 mb-1">Ghi chú</label>
                <textarea
                  rows={3}
                  value={voiceContent}
                  onChange={e => setVoiceContent(e.target.value)}
                  placeholder="Ví dụ: Câu ngắn gọn, xưng 'mình' với phụ huynh, tránh từ 'siêu', không dùng quá 2 emoji."
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                />
              </div>
            </div>
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={savingVoice}
                className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-bold rounded-xl bg-[#0B72CE] hover:bg-[#075CA8] text-white cursor-pointer disabled:opacity-50"
              >
                {savingVoice ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Edit3 className="w-3.5 h-3.5" />}
                <span>Lưu ghi chú</span>
              </button>
            </div>
          </form>

          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-bold text-slate-700 dark:text-slate-200">Đã học ({filteredVoiceNotes.length})</span>
            <select
              value={voiceFilterChannel}
              onChange={e => setVoiceFilterChannel(e.target.value)}
              className="px-3 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100"
            >
              <option value="">Tất cả</option>
              {channels.map(ch => (
                <option key={ch.id} value={ch.id}>{ch.name}</option>
              ))}
            </select>
          </div>

          {filteredVoiceNotes.length === 0 ? (
            <div className="p-10 rounded-2xl border border-dashed border-slate-300 dark:border-slate-700 text-center bg-white dark:bg-slate-800 text-xs text-slate-500 dark:text-slate-400">
              Chưa có ghi chú nào. Chị thêm ghi chú hoặc sửa bản nháp để agent học giọng văn.
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              {filteredVoiceNotes.map(note => (
                <div
                  key={note.id}
                  className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 p-4 shadow-xs flex flex-col gap-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-1.5">
                      <span
                        className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                          note.kind === 'edit'
                            ? 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300'
                            : 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                        }`}
                      >
                        {note.kind === 'edit' ? 'Sửa bản nháp' : 'Ghi chú'}
                      </span>
                      <span className="text-[10px] text-slate-500 dark:text-slate-400">
                        {note.channelName || 'Tất cả Page/Group'}
                      </span>
                    </div>
                    <span className="text-[10px] text-slate-400 font-mono">{formatDateTime(note.createdAt)}</span>
                  </div>
                  {note.kind === 'edit' ? (
                    <div className="text-[11px] flex flex-col gap-1.5">
                      <div className="p-2 rounded-xl bg-rose-50/60 dark:bg-rose-950/20 text-slate-600 dark:text-slate-300 whitespace-pre-line line-through">
                        {note.originalText || '(trống)'}
                      </div>
                      <div className="p-2 rounded-xl bg-emerald-50/60 dark:bg-emerald-950/20 text-slate-700 dark:text-slate-200 whitespace-pre-line">
                        {note.editedText || '(trống)'}
                      </div>
                    </div>
                  ) : (
                    <p className="text-xs text-slate-700 dark:text-slate-200 whitespace-pre-line">{note.content}</p>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* ---------------- PAGE MODAL ---------------- */}
      {pageModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-xs">
          <div className="w-full max-w-lg bg-white dark:bg-slate-800 rounded-2xl shadow-2xl border border-slate-200 dark:border-slate-700 overflow-hidden max-h-[90vh] flex flex-col">
            <div className="flex items-center justify-between px-5 py-4 border-b border-slate-100 dark:border-slate-700">
              <h3 className="text-base font-bold text-slate-900 dark:text-slate-100">
                {editingPage ? 'Sửa Page/Group' : 'Thêm Page/Group'}
              </h3>
              <button type="button" onClick={() => setPageModalOpen(false)} className="text-slate-400 hover:text-slate-600 cursor-pointer">
                <X className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={handleSavePage} className="p-5 flex flex-col gap-3 overflow-y-auto">
              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">Tên Page/Group *</label>
                <input
                  type="text"
                  required
                  value={pageName}
                  onChange={e => setPageName(e.target.value)}
                  placeholder="Ví dụ: Fanpage Fermat, Nhóm One Lesson a Day..."
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                />
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">Loại</label>
                <select
                  value={pageKind}
                  onChange={e => setPageKind(e.target.value)}
                  disabled={!!editingPage}
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE] disabled:opacity-60"
                >
                  {PAGE_KIND_OPTIONS.map(opt => (
                    <option key={opt.value} value={opt.value}>{opt.label} — {opt.hint}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">Link</label>
                <input
                  type="url"
                  value={pageLink}
                  onChange={e => setPageLink(e.target.value)}
                  placeholder="https://facebook.com/..."
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">Tần suất (bài/tuần)</label>
                  <input
                    type="number"
                    min={0}
                    max={50}
                    value={pageTarget}
                    onChange={e => setPageTarget(e.target.value)}
                    className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                  />
                </div>
                <div>
                  <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">Bài đăng gần nhất</label>
                  <input
                    type="datetime-local"
                    value={pageLastPosted}
                    onChange={e => setPageLastPosted(e.target.value)}
                    className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                  />
                </div>
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                  Mô tả nội dung từng nơi
                </label>
                <textarea
                  rows={3}
                  value={pageBrief}
                  onChange={e => setPageBrief(e.target.value)}
                  placeholder="Nơi này đăng nội dung gì, dành cho ai, lưu ý gì..."
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                />
              </div>
              <label className="flex items-center gap-2 text-xs text-slate-700 dark:text-slate-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={pageActive}
                  onChange={e => setPageActive(e.target.checked)}
                  className="w-4 h-4 rounded text-[#0B72CE]"
                />
                <span>Kích hoạt Page/Group này</span>
              </label>
              <p className="text-[11px] text-slate-500 dark:text-slate-400 bg-slate-50 dark:bg-slate-900/60 rounded-xl p-2.5">
                Không nhập mật khẩu Facebook ở đây hay bất kỳ đâu. Giai đoạn 1 chị tự đăng bài và đánh dấu trên Workspace.
              </p>
              <div className="flex justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-700">
                <button
                  type="button"
                  onClick={() => setPageModalOpen(false)}
                  className="px-4 py-2 text-xs font-semibold rounded-xl border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300 cursor-pointer"
                >
                  Đóng
                </button>
                <button
                  type="submit"
                  disabled={savingPage}
                  className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-bold rounded-xl bg-[#0B72CE] hover:bg-[#075CA8] text-white cursor-pointer disabled:opacity-50"
                >
                  {savingPage && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                  <span>{editingPage ? 'Cập nhật' : 'Thêm Page/Group'}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ---------------- DRAFT MODAL ---------------- */}
      {draftPage && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/60 backdrop-blur-xs">
          <div className="w-full max-w-lg bg-white dark:bg-slate-800 rounded-2xl shadow-2xl border border-slate-200 dark:border-slate-700 overflow-hidden">
            <div className="flex items-center justify-between px-5 py-4 border-b border-slate-100 dark:border-slate-700">
              <div>
                <h3 className="text-base font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2">
                  <Sparkles className="w-4 h-4 text-indigo-500" />
                  Soạn nháp cho {draftPage.name}
                </h3>
                <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                  Agent dùng biến nội dung, mô tả nơi đăng và ghi chú giọng văn đã học. Không tự đoán giọng fermattech.
                </p>
              </div>
              <button type="button" onClick={() => setDraftPage(null)} className="text-slate-400 hover:text-slate-600 cursor-pointer">
                <X className="w-5 h-5" />
              </button>
            </div>
            <form onSubmit={handleGenerateDraft} className="p-5 flex flex-col gap-4">
              <div className="flex flex-col gap-2">
                {DRAFT_TYPE_OPTIONS.map(opt => (
                  <label
                    key={opt.value}
                    className={`flex items-start gap-2.5 p-3 rounded-xl border cursor-pointer transition ${
                      draftType === opt.value
                        ? 'border-indigo-400 bg-indigo-50/70 dark:bg-indigo-950/30'
                        : 'border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700/40'
                    }`}
                  >
                    <input
                      type="radio"
                      name="draft_type"
                      value={opt.value}
                      checked={draftType === opt.value}
                      onChange={() => setDraftType(opt.value)}
                      className="mt-0.5"
                    />
                    <span>
                      <span className="block text-xs font-bold text-slate-900 dark:text-slate-100">{opt.label}</span>
                      <span className="block text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">{opt.hint}</span>
                    </span>
                  </label>
                ))}
              </div>
              <div>
                <label className="block text-xs font-bold text-slate-700 dark:text-slate-300 mb-1">
                  Chủ đề / yêu cầu cho bài này
                </label>
                <textarea
                  rows={3}
                  value={draftTopic}
                  onChange={e => setDraftTopic(e.target.value)}
                  placeholder="Ví dụ: Nhắc phụ huynh kiểm tra thiết bị trước ngày thi FIMO; hoặc giới thiệu FIMO đợt 2..."
                  className="w-full px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                />
              </div>
              <div className="flex justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-700">
                <button
                  type="button"
                  onClick={() => setDraftPage(null)}
                  className="px-4 py-2 text-xs font-semibold rounded-xl border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-300 cursor-pointer"
                >
                  Hủy
                </button>
                <button
                  type="submit"
                  disabled={generatingDraft}
                  className="inline-flex items-center gap-1.5 px-4 py-2 text-xs font-bold rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white cursor-pointer disabled:opacity-50"
                >
                  {generatingDraft ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Sparkles className="w-3.5 h-3.5" />}
                  <span>{generatingDraft ? 'Đang soạn nháp...' : 'Soạn nháp'}</span>
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};

export default CommunicationAgentPanel;
