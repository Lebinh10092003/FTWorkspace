export type ChannelKind =
  | 'web_webhook'
  | 'web_wordpress'
  | 'facebook_page'
  | 'manual_facebook_group'
  | 'manual_zalo_group'
  | 'manual_other'
  | 'zalo_oa'
  | 'zalo_personal_group'
  | 'email_newsletter';

export type PlanStatus =
  | 'draft'
  | 'pending_approval'
  | 'approved'
  | 'scheduled'
  | 'published'
  | 'partial'
  | 'failed'
  | 'cancelled';

export type VariantStatus =
  | 'draft'
  | 'pending_approval'
  | 'approved'
  | 'scheduled'
  | 'publishing'
  | 'published'
  | 'awaiting_manual'
  | 'failed'
  | 'cancelled';

export interface PublishChannel {
  id: number;
  name: string;
  kind: ChannelKind;
  is_active: boolean;
  is_shared: boolean;
  link_url: string;
  target_per_week: number;
  content_brief: string;
  last_posted_at: string | null;
  created_by_email: string;
  masked_config: Record<string, string>;
  created_at: string;
  updated_at: string;
}

export interface PostVariant {
  id: number;
  plan_id: number;
  channel_id: number;
  channel_name: string;
  channel_kind: ChannelKind;
  title: string;
  content: string;
  link_url: string;
  scheduled_at: string | null;
  status: VariantStatus;
  external_post_id: string;
  external_post_url: string;
  retry_count: number;
  error_message: string;
  published_at: string | null;
  manual_action_url: string;
}

export interface TechTopicSuggestion {
  id: number;
  title: string;
  source: 'arxiv' | 'hackernews' | 'huggingface' | 'technews' | string;
  sourceDisplay: string;
  sourceUrl: string;
  externalId: string;
  author: string;
  publishedDate: string | null;
  rawSummary: string;
  category: 'ai_ml' | 'agentic' | 'edtech' | 'general_tech' | string;
  categoryDisplay: string;
  keyTakeaways: string[];
  suggestedAngle: string;
  targetAudience: string;
  isConvertedToPlan: boolean;
  createdPlanId: number | null;
  createdAt: string;
  updatedAt: string;
}

export interface PublishAiJob {
  id: number;
  status: 'pending' | 'processing' | 'completed' | 'failed' | 'cancelled';
  error_message: string;
  channels: string[];
  created_at: string;
}

export interface QualityCheckItem {
  id: string;
  group: string;
  label: string;
  required: boolean;
  passed: boolean;
  detail: string;
}

export interface QualityCheck {
  passed: boolean;
  status: 'passed' | 'failed' | string;
  summary: string;
  items: QualityCheckItem[];
  failures: string[];
  requiredTotal?: number;
  requiredPassed?: number;
  revisionAttempted?: boolean;
  revisionError?: string;
  remainingFailures?: string[];
}

export interface PostPlan {
  id: number;
  title: string;
  base_content: string;
  draft_type: string;
  reel_script: string;
  meta_notes?: string;
  quality_check?: QualityCheck | Record<string, never>;
  news_post_id: number | null;
  news_post_title?: string;
  created_by_email: string;
  approved_by_email: string | null;
  status: PlanStatus;
  scheduled_at: string | null;
  created_at: string;
  updated_at: string;
  variants: PostVariant[];
  active_job: PublishAiJob | null;
}

export interface ChannelKindInfo {
  label: string;
  description: string;
  category: 'api' | 'manual';
  color: string;
}

export const CHANNEL_KIND_MAP: Record<ChannelKind, ChannelKindInfo> = {
  facebook_page: {
    label: 'Facebook Fanpage',
    description: 'Đăng trực tiếp hoặc hẹn giờ qua Meta Pages Graph API',
    category: 'api',
    color: 'bg-blue-100 text-blue-700 dark:bg-blue-950/60 dark:text-blue-300 border-blue-200 dark:border-blue-900',
  },
  web_webhook: {
    label: 'Webhook tự động',
    description: 'Bắn payload JSON kèm chữ ký HMAC qua HTTP POST',
    category: 'api',
    color: 'bg-purple-100 text-purple-700 dark:bg-purple-950/60 dark:text-purple-300 border-purple-200 dark:border-purple-900',
  },
  web_wordpress: {
    label: 'WordPress REST API',
    description: 'Đăng bài viết hoặc tin tức lên website WordPress tự động',
    category: 'api',
    color: 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300 border-indigo-200 dark:border-indigo-900',
  },
  manual_facebook_group: {
    label: 'Nhóm Facebook (Thủ công)',
    description: 'Nhắc việc trong app + copy nội dung + mở nhóm khi đến giờ',
    category: 'manual',
    color: 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300 border-amber-200 dark:border-amber-900',
  },
  manual_zalo_group: {
    label: 'Nhóm Zalo (Thủ công)',
    description: 'Nhắc việc trong app + copy nội dung + mở link nhóm khi đến giờ',
    category: 'manual',
    color: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300 border-emerald-200 dark:border-emerald-900',
  },
  manual_other: {
    label: 'Kênh khác (Thủ công)',
    description: 'Nhắc việc và link thao tác thủ công',
    category: 'manual',
    color: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300 border-slate-200 dark:border-slate-700',
  },
  zalo_oa: {
    label: 'Zalo Official Account',
    description: 'Tích hợp tài khoản doanh nghiệp Zalo OA',
    category: 'api',
    color: 'bg-cyan-100 text-cyan-700 dark:bg-cyan-950/60 dark:text-cyan-300 border-cyan-200 dark:border-cyan-900',
  },
  zalo_personal_group: {
    label: 'Nhóm Zalo cá nhân (Tự động VPS)',
    description: 'Tự động hoá 100% qua VPS headless browser với tài khoản Zalo cá nhân',
    category: 'api',
    color: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300 border-emerald-200 dark:border-emerald-900',
  },
  email_newsletter: {
    label: 'Email Newsletter (Bản tin Email / Gmail)',
    description: 'Gửi bản tin email HTML định dạng chuyên nghiệp qua Gmail OAuth hoặc SMTP',
    category: 'api',
    color: 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300 border-rose-200 dark:border-rose-900',
  },
};

export const CHANNEL_KIND_META = CHANNEL_KIND_MAP;

export const PLAN_STATUS_MAP: Record<PlanStatus, { label: string; color: string }> = {
  draft: {
    label: 'Bản nháp',
    color: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300',
  },
  pending_approval: {
    label: 'Chờ duyệt',
    color: 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300',
  },
  approved: {
    label: 'Đã duyệt',
    color: 'bg-blue-100 text-blue-800 dark:bg-blue-950/60 dark:text-blue-300',
  },
  scheduled: {
    label: 'Đã lên lịch',
    color: 'bg-indigo-100 text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300',
  },
  published: {
    label: 'Đã đăng xong',
    color: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300',
  },
  partial: {
    label: 'Đăng một phần',
    color: 'bg-teal-100 text-teal-800 dark:bg-teal-950/60 dark:text-teal-300',
  },
  failed: {
    label: 'Thất bại',
    color: 'bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300',
  },
  cancelled: {
    label: 'Đã huỷ',
    color: 'bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-400',
  },
};

export const VARIANT_STATUS_MAP: Record<VariantStatus, { label: string; color: string }> = {
  draft: {
    label: 'Bản nháp',
    color: 'bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300',
  },
  pending_approval: {
    label: 'Chờ duyệt',
    color: 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300',
  },
  approved: {
    label: 'Đã duyệt',
    color: 'bg-blue-100 text-blue-800 dark:bg-blue-950/60 dark:text-blue-300',
  },
  scheduled: {
    label: 'Đã lên lịch',
    color: 'bg-indigo-100 text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300',
  },
  publishing: {
    label: 'Đang phát lệnh',
    color: 'bg-sky-100 text-sky-800 dark:bg-sky-950/60 dark:text-sky-300',
  },
  published: {
    label: 'Đã xuất bản',
    color: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300',
  },
  awaiting_manual: {
    label: 'Cần đăng thủ công',
    color: 'bg-orange-100 text-orange-800 dark:bg-orange-950/60 dark:text-orange-300 font-bold animate-pulse',
  },
  failed: {
    label: 'Thất bại',
    color: 'bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300',
  },
  cancelled: {
    label: 'Đã huỷ',
    color: 'bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-400',
  },
};


// ---- GĐ1 Agent truyền thông ----

export type AgentDraftType = 'reel' | 'caption' | 'one_lesson_a_day' | 'video_script';

export interface PublishingVariables {
  hotline: string;
  zalo_link: string;
  form_link: string;
  exam_date: string;
}

export interface VoiceNote {
  id: number;
  channelId: number | null;
  channelName: string | null;
  kind: 'note' | 'edit';
  kindDisplay: string;
  content: string;
  originalText: string;
  editedText: string;
  createdByEmail: string;
  createdAt: string;
}

export type InboxFlag = 'needs_action' | 'praise' | 'complaint';

export interface InboxItem {
  id: number;
  channelId: number | null;
  channelName: string | null;
  rawText: string;
  summary: string;
  flags: InboxFlag[];
  flagLabels: string[];
  analysisError: string;
  status: 'open' | 'handled';
  statusDisplay: string;
  createdByEmail: string;
  createdAt: string;
  handledAt: string | null;
}

export interface ScheduleRow {
  channelId: number;
  channelName: string;
  kind: string;
  kindDisplay: string;
  linkUrl: string;
  contentBrief: string;
  targetPerWeek: number;
  postsThisWeek: number;
  remaining: number;
  daysLeftInWeek: number;
  lastPostedAt: string | null;
  status: 'no_target' | 'ok' | 'on_track' | 'due_soon' | 'overdue';
  flag: '' | 'sắp trễ' | 'sót';
  message: string;
}

// ---- GĐ1b Trợ lý truyền thông chính ----

export interface AgentRuleItem {
  id: number;
  content: string;
  source: 'chat' | 'manual' | string;
  isActive: boolean;
  is_active: boolean;
  createdAt: string;
  updatedAt: string;
}

export interface AgentAttachmentItem {
  id: number;
  name: string;
  mimeType: string;
  size: number;
  kind: string;
  isImage?: boolean;
  hasText?: boolean;
  downloadUrl?: string;
}

export interface AgentMessageItem {
  id: number;
  role: 'user' | 'assistant';
  content: string;
  kind: string;
  conversationId?: number | null;
  jobId: number | null;
  attachments?: AgentAttachmentItem[];
  createdAt: string;
}

export interface AssistantConversationItem {
  id: number;
  title: string;
  isTitleAuto: boolean;
  preview: string;
  messageCount: number;
  createdAt: string;
  updatedAt: string;
}

export interface AgentJobStep {
  key: string;
  label: string;
  status: 'pending' | 'running' | 'done' | 'failed' | string;
  detail?: string;
  instruction?: string;
}

export interface CoordinatorJobItem {
  id: number;
  title: string;
  requestText: string;
  jobType: string;
  status: 'queued' | 'running' | 'done' | 'failed' | 'cancelled' | string;
  statusDisplay: string;
  steps: AgentJobStep[];
  result: Record<string, any>;
  resultSummary: string;
  errorMessage: string;
  startedAt: string | null;
  completedAt: string | null;
  createdAt: string;
  updatedAt: string;
  messages?: AgentMessageItem[];
}

export interface AgentScheduleItem {
  id: number;
  title: string;
  prompt: string;
  scheduleType: 'daily' | 'weekly' | string;
  weekday: number | null;
  weekdayLabel: string;
  timeOfDay: string;
  action: string;
  isActive: boolean;
  isDefault: boolean;
  lastRunAt: string | null;
  repeatLabel: string;
  createdAt: string;
  updatedAt: string;
}

export interface AssistantChatResponse {
  reply: string;
  userMessage: AgentMessageItem;
  assistantMessage: AgentMessageItem;
  conversation?: AssistantConversationItem | null;
  rule?: AgentRuleItem | null;
  schedule?: AgentScheduleItem | null;
  job?: CoordinatorJobItem | null;
  videoJob?: VideoJobItem | null;
}

// ---- Hàng chờ video ----

export type VideoStatus = 'queued' | 'rendering' | 'done' | 'failed' | 'approved' | 'rejected';

export interface VideoJobItem {
  id: number;
  title: string;
  status: VideoStatus | string;
  statusDisplay: string;
  progress: number;
  source: 'assistant' | 'manual' | string;
  sourceDisplay: string;
  creatorEmail: string;
  creatorName: string;
  errorMessage: string;
  hasVideo: boolean;
  videoUrl: string | null;
  downloadUrl: string | null;
  reviewedByEmail?: string | null;
  reviewedAt?: string | null;
  startedAt?: string | null;
  finishedAt?: string | null;
  createdAt: string;
  updatedAt: string;
}
