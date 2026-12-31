import type {
  PostPlan, PublishChannel, PostVariant, TechTopicSuggestion, AgentDraftType, PublishingVariables,
  VoiceNote, InboxItem, ScheduleRow, AgentRuleItem, AgentMessageItem, AgentAttachmentItem, CoordinatorJobItem,
  AgentScheduleItem, AssistantChatResponse, AssistantConversationItem,
} from './publishingTypes';
import { normalizeVideoJob } from './videoService';

const API_BASE = '/api/publishing';

async function request<T>(url: string, idToken: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers || {});
  headers.set('Authorization', `Bearer ${idToken}`);
  if (!headers.has('Content-Type') && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }

  const res = await fetch(url, { ...options, headers });
  if (res.status === 204) {
    return {} as T;
  }

  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const errorMsg = data.message || data.error || data.detail || `Yêu cầu thất bại (${res.status})`;
    throw new Error(errorMsg);
  }
  return data as T;
}

const normalizeChannel = (item: any): PublishChannel => ({
  ...item,
  is_active: item.is_active !== undefined ? Boolean(item.is_active) : (item.isActive !== undefined ? Boolean(item.isActive) : true),
  is_shared: item.is_shared !== undefined ? Boolean(item.is_shared) : (item.isShared !== undefined ? Boolean(item.isShared) : false),
  link_url: item.link_url ?? item.linkUrl ?? '',
  target_per_week: item.target_per_week ?? item.targetPerWeek ?? 3,
  content_brief: item.content_brief ?? item.contentBrief ?? '',
  last_posted_at: item.last_posted_at ?? item.lastPostedAt ?? null,
  masked_config: item.masked_config || item.config || {},
  config: item.config || item.masked_config || {},
});

const normalizeVariant = (item: any): PostVariant => ({
  ...item,
  id: item.id,
  plan_id: item.plan_id ?? item.planId,
  channel_id: item.channel_id ?? item.channelId,
  channel_name: item.channel_name ?? item.channelName ?? '',
  channel_kind: item.channel_kind ?? item.channelKind ?? 'manual_other',
  title: item.title ?? '',
  content: item.content ?? '',
  link_url: item.link_url ?? item.linkUrl ?? '',
  scheduled_at: item.scheduled_at ?? item.scheduledAt ?? null,
  status: item.status ?? 'draft',
  external_post_id: item.external_post_id ?? item.externalPostId ?? '',
  external_post_url: item.external_post_url ?? item.externalPostUrl ?? '',
  retry_count: item.retry_count ?? item.retryCount ?? 0,
  error_message: item.error_message ?? item.errorMessage ?? '',
  published_at: item.published_at ?? item.publishedAt ?? null,
  manual_action_url: item.manual_action_url ?? item.manualActionUrl ?? '',
});

const normalizePlan = (item: any): PostPlan => ({
  ...item,
  id: item.id,
  title: item.title ?? '',
  base_content: item.base_content ?? item.baseContent ?? '',
  draft_type: item.draft_type ?? item.draftType ?? '',
  reel_script: item.reel_script ?? item.reelScript ?? '',
  meta_notes: item.meta_notes ?? item.metaNotes ?? '',
  quality_check: item.quality_check ?? item.qualityCheck ?? {},
  news_post_id: item.news_post_id ?? item.newsPostId ?? null,
  news_post_title: item.news_post_title ?? item.newsPostTitle,
  created_by_email: item.created_by_email ?? item.creatorEmail ?? '',
  approved_by_email: item.approved_by_email ?? item.approvedByEmail ?? null,
  status: item.status ?? 'draft',
  scheduled_at: item.scheduled_at ?? item.scheduledAt ?? null,
  created_at: item.created_at ?? item.createdAt ?? '',
  updated_at: item.updated_at ?? item.updatedAt ?? '',
  variants: Array.isArray(item.variants) ? item.variants.map(normalizeVariant) : [],
  active_job: item.active_job ?? item.activeJob ?? null,
});

export const publishingService = {
  // Channels
  async getChannels(idToken: string): Promise<PublishChannel[]> {
    const data = await request<any>(`${API_BASE}/channels/`, idToken);
    const list: any[] = Array.isArray(data) ? data : (data?.channels || []);
    return list.map(normalizeChannel);
  },

  async createChannel(idToken: string, payload: {
    name: string;
    kind: string;
    is_shared?: boolean;
    is_active?: boolean;
    link_url?: string;
    target_per_week?: number;
    content_brief?: string;
    last_posted_at?: string | null;
    config: Record<string, any>;
  }): Promise<PublishChannel> {
    const data = await request<any>(`${API_BASE}/channels/`, idToken, {
      method: 'POST',
      body: JSON.stringify({
        ...payload,
        isActive: payload.is_active,
        isShared: payload.is_shared,
      }),
    });
    return normalizeChannel(data?.channel || data);
  },

  async updateChannel(idToken: string, id: number, payload: {
    name?: string;
    is_shared?: boolean;
    is_active?: boolean;
    link_url?: string;
    target_per_week?: number;
    content_brief?: string;
    last_posted_at?: string | null;
    config?: Record<string, any>;
  }): Promise<PublishChannel> {
    const data = await request<any>(`${API_BASE}/channels/${id}/`, idToken, {
      method: 'PUT',
      body: JSON.stringify({
        ...payload,
        isActive: payload.is_active,
        isShared: payload.is_shared,
      }),
    });
    return normalizeChannel(data?.channel || data);
  },

  async deleteChannel(idToken: string, id: number): Promise<void> {
    await request<void>(`${API_BASE}/channels/${id}/`, idToken, {
      method: 'DELETE',
    });
  },

  async testChannel(idToken: string, id: number): Promise<{ success: boolean; message: string }> {
    return await request<{ success: boolean; message: string }>(`${API_BASE}/channels/${id}/test-connection/`, idToken, {
      method: 'POST',
    });
  },

  // Plans
  async getPlans(idToken: string, params?: { status?: string; start?: string; end?: string }): Promise<PostPlan[]> {
    const query = new URLSearchParams();
    if (params?.status) query.set('status', params.status);
    if (params?.start) query.set('start', params.start);
    if (params?.end) query.set('end', params.end);
    const qs = query.toString() ? `?${query.toString()}` : '';
    const data = await request<any>(`${API_BASE}/plans/${qs}`, idToken);
    const list: any[] = Array.isArray(data) ? data : (data?.plans || []);
    return list.map(normalizePlan);
  },

  async getPlanDetail(idToken: string, id: number): Promise<PostPlan> {
    const data = await request<any>(`${API_BASE}/plans/${id}/`, idToken);
    return normalizePlan(data?.plan || data);
  },

  async createPlan(idToken: string, payload: {
    title: string;
    base_content: string;
    news_post_id?: number | null;
    scheduled_at?: string | null;
    channel_ids?: number[];
  }): Promise<PostPlan> {
    const data = await request<any>(`${API_BASE}/plans/`, idToken, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return normalizePlan(data?.plan || data);
  },

  async updatePlan(idToken: string, id: number, payload: {
    title?: string;
    base_content?: string;
    reel_script?: string;
    draft_type?: string;
    scheduled_at?: string | null;
    channel_ids?: number[];
    submit_for_approval?: boolean;
  }): Promise<PostPlan> {
    const data = await request<any>(`${API_BASE}/plans/${id}/`, idToken, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
    return normalizePlan(data?.plan || data);
  },

  async deletePlan(idToken: string, id: number): Promise<void> {
    await request<void>(`${API_BASE}/plans/${id}/`, idToken, {
      method: 'DELETE',
    });
  },

  async approvePlan(idToken: string, id: number, action: 'approve' | 'reject', reject_reason?: string): Promise<PostPlan> {
    const data = await request<any>(`${API_BASE}/plans/${id}/approve/`, idToken, {
      method: 'POST',
      body: JSON.stringify({ action, reject_reason }),
    });
    return normalizePlan(data?.plan || data);
  },

  async generateAiVariants(idToken: string, id: number, channel_ids: number[]): Promise<{ job_id: number; message: string }> {
    return await request<{ job_id: number; message: string }>(`${API_BASE}/plans/${id}/generate-variants/`, idToken, {
      method: 'POST',
      body: JSON.stringify({ channel_ids }),
    });
  },

  // Variants
  async updateVariant(idToken: string, id: number, payload: {
    title?: string;
    content?: string;
    link_url?: string;
    scheduled_at?: string | null;
  }): Promise<PostVariant> {
    const data = await request<any>(`${API_BASE}/variants/${id}/`, idToken, {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
    return normalizeVariant(data?.variant || data);
  },

  async markVariantManualDone(idToken: string, id: number, external_post_url?: string): Promise<PostVariant> {
    const data = await request<any>(`${API_BASE}/variants/${id}/manual-done/`, idToken, {
      method: 'POST',
      body: JSON.stringify({ external_post_url }),
    });
    return normalizeVariant(data?.variant || data);
  },

  async publishPlanNow(
    idToken: string,
    id: number,
    options?: { republish?: boolean; variant_ids?: number[] }
  ): Promise<{
    success: boolean;
    dispatched_count?: number;
    results?: any[];
    message?: string;
  }> {
    return await request<any>(`${API_BASE}/plans/${id}/publish-now/`, idToken, {
      method: 'POST',
      body: JSON.stringify(options || {}),
    });
  },

  async publishVariantNow(
    idToken: string,
    id: number
  ): Promise<{
    success: boolean;
    variant: PostVariant;
    error?: string;
  }> {
    const res = await request<any>(`${API_BASE}/variants/${id}/publish-now/`, idToken, {
      method: 'POST',
    });
    return {
      success: Boolean(res?.success),
      variant: normalizeVariant(res?.variant || res),
      error: res?.error,
    };
  },

  // Zalo Automation VPS API
  async getZaloAutomationStatus(idToken: string, channelId?: number): Promise<{
    status: string;
    is_authenticated: boolean;
    browser_available: boolean;
    message: string;
  }> {
    const qs = channelId ? `?channel_id=${channelId}` : '';
    return await request<any>(`${API_BASE}/zalo-automation/status/${qs}`, idToken);
  },

  async getZaloAutomationQr(idToken: string, channelId?: number, refresh: boolean = false): Promise<{
    status: string;
    qr_data?: string | null;
    message: string;
  }> {
    const params = new URLSearchParams();
    if (channelId) params.set('channel_id', String(channelId));
    if (refresh) params.set('refresh', 'true');
    const qs = params.toString() ? `?${params.toString()}` : '';
    return await request<any>(`${API_BASE}/zalo-automation/qr/${qs}`, idToken);
  },

  // Fetch NewsPosts for quick link/selection
  async getNewsPosts(idToken: string): Promise<Array<{ id: number; title: string; post_type: string; excerpt?: string }>> {
    try {
      const res = await fetch('/api/news-posts/', {
        headers: { Authorization: `Bearer ${idToken}` },
      });
      if (!res.ok) return [];
      const data = await res.json();
      return (data.posts || data || []).map((p: any) => ({
        id: p.id,
        title: p.title || 'Không tiêu đề',
        post_type: p.post_type || p.postType || 'tin_tuc',
        excerpt: p.content_payload?.meta_description || p.contentPayload?.metaDescription || '',
      }));
    } catch {
      return [];
    }
  },

  // Tech Discovery & Daily AI Topic Suggestions
  async getTechDiscoveryTopics(
    idToken: string,
    params?: { category?: string; source?: string; converted?: boolean; limit?: number }
  ): Promise<TechTopicSuggestion[]> {
    const sp = new URLSearchParams();
    if (params?.category) sp.set('category', params.category);
    if (params?.source) sp.set('source', params.source);
    if (params?.converted !== undefined) sp.set('converted', String(params.converted));
    if (params?.limit) sp.set('limit', String(params.limit));
    const qs = sp.toString() ? `?${sp.toString()}` : '';
    return await request<TechTopicSuggestion[]>(`${API_BASE}/tech-discovery/topics/${qs}`, idToken);
  },

  async triggerTechDiscovery(
    idToken: string,
    params?: { limit_per_source?: number }
  ): Promise<{ message: string; topics: TechTopicSuggestion[] }> {
    return await request<{ message: string; topics: TechTopicSuggestion[] }>(
      `${API_BASE}/tech-discovery/trigger/`,
      idToken,
      {
        method: 'POST',
        body: JSON.stringify(params || {}),
      }
    );
  },

  async convertTechTopicToPlan(
    idToken: string,
    topicId: number,
    data?: { auto_generate_variants?: boolean; custom_instructions?: string }
  ): Promise<PostPlan> {
    return await request<PostPlan>(
      `${API_BASE}/tech-discovery/${topicId}/create-plan/`,
      idToken,
      {
        method: 'POST',
        body: JSON.stringify(data || {}),
      }
    );
  },
};


const normalizeRule = (item: any): AgentRuleItem => ({
  id: item.id,
  content: item.content ?? '',
  source: item.source ?? 'chat',
  isActive: item.isActive ?? item.is_active ?? true,
  is_active: item.is_active ?? item.isActive ?? true,
  createdAt: item.createdAt ?? item.created_at ?? '',
  updatedAt: item.updatedAt ?? item.updated_at ?? '',
});

const normalizeAttachment = (item: any): AgentAttachmentItem => ({
  id: item.id,
  name: item.name ?? item.originalName ?? item.original_name ?? 'tệp đính kèm',
  mimeType: item.mimeType ?? item.mime_type ?? 'application/octet-stream',
  size: Number(item.size ?? 0),
  kind: item.kind ?? 'file',
  isImage: item.isImage ?? item.is_image ?? (String(item.kind || '').toLowerCase() === 'image'),
  hasText: Boolean(item.hasText ?? item.has_text),
  downloadUrl: item.downloadUrl ?? item.download_url ?? `/api/publishing/assistant/attachments/${item.id}/download/`,
});

const normalizeMessage = (item: any): AgentMessageItem => ({
  id: item.id,
  role: item.role === 'assistant' ? 'assistant' : 'user',
  content: item.content ?? '',
  kind: item.kind ?? 'chat',
  conversationId: item.conversationId ?? item.conversation_id ?? null,
  jobId: item.jobId ?? item.job_id ?? null,
  attachments: Array.isArray(item.attachments) ? item.attachments.map(normalizeAttachment) : [],
  createdAt: item.createdAt ?? item.created_at ?? '',
});

const normalizeConversation = (item: any): AssistantConversationItem => ({
  id: item.id,
  title: item.title ?? 'Cuộc trò chuyện mới',
  isTitleAuto: item.isTitleAuto ?? item.is_title_auto ?? true,
  preview: item.preview ?? '',
  messageCount: Number(item.messageCount ?? item.message_count ?? 0),
  createdAt: item.createdAt ?? item.created_at ?? '',
  updatedAt: item.updatedAt ?? item.updated_at ?? '',
});

const normalizeJob = (item: any): CoordinatorJobItem => ({
  id: item.id,
  title: item.title ?? '',
  requestText: item.requestText ?? item.request_text ?? '',
  jobType: item.jobType ?? item.job_type ?? '',
  status: item.status ?? 'queued',
  statusDisplay: item.statusDisplay ?? item.status_display ?? '',
  steps: Array.isArray(item.steps) ? item.steps : [],
  result: item.result || {},
  resultSummary: item.resultSummary ?? item.result_summary ?? '',
  errorMessage: item.errorMessage ?? item.error_message ?? '',
  startedAt: item.startedAt ?? item.started_at ?? null,
  completedAt: item.completedAt ?? item.completed_at ?? null,
  createdAt: item.createdAt ?? item.created_at ?? '',
  updatedAt: item.updatedAt ?? item.updated_at ?? '',
  messages: Array.isArray(item.messages) ? item.messages.map(normalizeMessage) : undefined,
});

const normalizeSchedule = (item: any): AgentScheduleItem => ({
  id: item.id,
  title: item.title ?? '',
  prompt: item.prompt ?? '',
  scheduleType: item.scheduleType ?? item.schedule_type ?? 'daily',
  weekday: item.weekday ?? null,
  weekdayLabel: item.weekdayLabel ?? item.weekday_label ?? '',
  timeOfDay: item.timeOfDay ?? item.time_of_day ?? '08:00',
  action: item.action ?? 'reminder',
  isActive: item.isActive ?? item.is_active ?? true,
  isDefault: item.isDefault ?? item.is_default ?? false,
  lastRunAt: item.lastRunAt ?? item.last_run_at ?? null,
  repeatLabel: item.repeatLabel ?? item.repeat_label ?? '',
  createdAt: item.createdAt ?? item.created_at ?? '',
  updatedAt: item.updatedAt ?? item.updated_at ?? '',
});

// ---- GĐ1 Agent truyền thông ----

export const agentService = {
  async getVariables(idToken: string): Promise<PublishingVariables> {
    const data = await request<any>(`${API_BASE}/variables/`, idToken);
    const v = data?.variables || {};
    return {
      hotline: v.hotline || '',
      zalo_link: v.zalo_link || '',
      form_link: v.form_link || '',
      exam_date: v.exam_date || '',
    };
  },

  async updateVariables(idToken: string, variables: Partial<PublishingVariables>): Promise<PublishingVariables> {
    const data = await request<any>(`${API_BASE}/variables/`, idToken, {
      method: 'PUT',
      body: JSON.stringify({ variables }),
    });
    return data?.variables || {};
  },

  async generateDraft(
    idToken: string,
    channelId: number,
    payload: { draftType: AgentDraftType; topic?: string; scheduledAt?: string | null },
  ): Promise<{ plan: PostPlan; warnings: string[] }> {
    const data = await request<any>(`${API_BASE}/channels/${channelId}/draft/`, idToken, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return {
      plan: normalizePlan(data.plan),
      warnings: Array.isArray(data.warnings) ? data.warnings : [],
    };
  },

  async chat(
    idToken: string,
    payload: { message: string; channelId?: number | null },
  ): Promise<any> {
    const data = await request<any>(`${API_BASE}/agent/chat/`, idToken, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    if (data?.plan && typeof data.plan === 'object') {
      data.plan = normalizePlan(data.plan);
    }
    return data;
  },

  async submitDraft(idToken: string, planId: number): Promise<PostPlan> {
    const data = await request<any>(`${API_BASE}/drafts/${planId}/submit/`, idToken, { method: 'POST' });
    return normalizePlan(data?.plan || data);
  },

  async approveDraft(idToken: string, planId: number): Promise<PostPlan> {
    const data = await request<any>(`${API_BASE}/drafts/${planId}/approve/`, idToken, { method: 'POST' });
    return normalizePlan(data?.plan || data);
  },

  async markDraftPublished(idToken: string, planId: number, url: string): Promise<PostPlan> {
    const data = await request<any>(`${API_BASE}/drafts/${planId}/mark-published/`, idToken, {
      method: 'POST',
      body: JSON.stringify({ url }),
    });
    return normalizePlan(data?.plan || data);
  },

  async getVoiceNotes(idToken: string, channelId?: number): Promise<VoiceNote[]> {
    const qs = channelId ? `?channel_id=${channelId}` : '';
    return await request<VoiceNote[]>(`${API_BASE}/voice-notes/${qs}`, idToken);
  },

  async createVoiceNote(idToken: string, payload: { channelId?: number | null; content: string }): Promise<VoiceNote> {
    return await request<VoiceNote>(`${API_BASE}/voice-notes/`, idToken, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async getSchedule(idToken: string): Promise<ScheduleRow[]> {
    const data = await request<any>(`${API_BASE}/schedule/`, idToken);
    return Array.isArray(data?.rows) ? data.rows : [];
  },

  async checkScheduleAlerts(idToken: string): Promise<{ alerts: any[]; count: number }> {
    return await request<any>(`${API_BASE}/schedule/check-alerts/`, idToken, { method: 'POST' });
  },

  async getInboxItems(idToken: string): Promise<InboxItem[]> {
    return await request<InboxItem[]>(`${API_BASE}/inbox/`, idToken);
  },

  async createInboxItem(idToken: string, payload: { channelId?: number | null; text: string }): Promise<InboxItem> {
    return await request<InboxItem>(`${API_BASE}/inbox/`, idToken, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async markInboxHandled(idToken: string, id: number): Promise<InboxItem> {
    return await request<InboxItem>(`${API_BASE}/inbox/${id}/mark-handled/`, idToken, { method: 'POST' });
  },

  // ---- GĐ1b Trợ lý truyền thông chính ----
  async getAssistantMessages(idToken: string, limit = 100, conversationId?: number | null): Promise<AgentMessageItem[]> {
    const conv = conversationId ? `&conversationId=${conversationId}` : '';
    const data = await request<any[]>(`${API_BASE}/assistant/messages/?limit=${limit}${conv}`, idToken);
    return (Array.isArray(data) ? data : []).map(normalizeMessage);
  },

  async sendAssistantMessage(
    idToken: string,
    message: string,
    clientRequestId?: string,
    signal?: AbortSignal,
    attachmentIds: number[] = [],
    conversationId?: number | null,
  ): Promise<AssistantChatResponse> {
    const payload: Record<string, any> = { message };
    if (clientRequestId) payload.clientRequestId = clientRequestId;
    if (attachmentIds.length) payload.attachmentIds = attachmentIds;
    if (conversationId) payload.conversationId = conversationId;
    const data = await request<any>(`${API_BASE}/assistant/messages/`, idToken, {
      method: 'POST',
      body: JSON.stringify(payload),
      signal,
    });
    return {
      reply: data.reply ?? data.assistantMessage?.content ?? '',
      userMessage: normalizeMessage(data.userMessage),
      assistantMessage: normalizeMessage(data.assistantMessage),
      conversation: data.conversation ? normalizeConversation(data.conversation) : null,
      rule: data.rule ? normalizeRule(data.rule) : null,
      schedule: data.schedule ? normalizeSchedule(data.schedule) : null,
      job: data.job ? normalizeJob(data.job) : null,
      videoJob: data.videoJob ? normalizeVideoJob(data.videoJob) : null,
    };
  },

  async getAssistantConversations(idToken: string): Promise<AssistantConversationItem[]> {
    const data = await request<any[]>(`${API_BASE}/assistant/conversations/`, idToken);
    return (Array.isArray(data) ? data : []).map(normalizeConversation);
  },

  async createAssistantConversation(idToken: string, title?: string): Promise<AssistantConversationItem> {
    const data = await request<any>(`${API_BASE}/assistant/conversations/`, idToken, {
      method: 'POST',
      body: JSON.stringify(title ? { title } : {}),
    });
    return normalizeConversation(data);
  },

  async renameAssistantConversation(idToken: string, id: number, title: string): Promise<AssistantConversationItem> {
    const data = await request<any>(`${API_BASE}/assistant/conversations/${id}/`, idToken, {
      method: 'PATCH',
      body: JSON.stringify({ title }),
    });
    return normalizeConversation(data);
  },

  async deleteAssistantConversation(idToken: string, id: number): Promise<void> {
    await request<void>(`${API_BASE}/assistant/conversations/${id}/`, idToken, { method: 'DELETE' });
  },

  async uploadAssistantAttachment(
    idToken: string,
    file: File,
    onProgress?: (progress: number) => void,
    signal?: AbortSignal,
  ): Promise<AgentAttachmentItem> {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', `${API_BASE}/assistant/attachments/`);
      xhr.setRequestHeader('Authorization', `Bearer ${idToken}`);
      xhr.upload.onprogress = event => {
        if (event.lengthComputable && event.total > 0) {
          onProgress?.(Math.max(0, Math.min(1, event.loaded / event.total)));
        }
      };
      xhr.onerror = () => reject(new Error('Không kết nối được tới máy chủ để tải tệp.'));
      xhr.onabort = () => {
        const err = new Error('Đã hủy tải tệp.');
        err.name = 'AbortError';
        reject(err);
      };
      xhr.onload = () => {
        let data: any = {};
        try {
          data = JSON.parse(xhr.responseText || '{}');
        } catch {
          data = {};
        }
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(normalizeAttachment(data));
        } else {
          reject(new Error(data.error || data.detail || data.message || `Tải tệp thất bại (${xhr.status})`));
        }
      };
      if (signal) {
        if (signal.aborted) {
          xhr.abort();
          return;
        }
        signal.addEventListener('abort', () => xhr.abort(), { once: true });
      }
      const form = new FormData();
      form.append('file', file);
      xhr.send(form);
    });
  },

  async fetchAssistantAttachmentBlob(idToken: string, attachment: AgentAttachmentItem): Promise<Blob> {
    const url = attachment.downloadUrl || `${API_BASE}/assistant/attachments/${attachment.id}/download/`;
    const res = await fetch(url, { headers: { Authorization: `Bearer ${idToken}` } });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.error || data.detail || `Không tải được tệp (${res.status})`);
    }
    return res.blob();
  },

  async getAssistantRules(idToken: string): Promise<AgentRuleItem[]> {
    const data = await request<any[]>(`${API_BASE}/assistant/rules/`, idToken);
    return (Array.isArray(data) ? data : []).map(normalizeRule);
  },

  async createAssistantRule(idToken: string, content: string): Promise<AgentRuleItem> {
    const data = await request<any>(`${API_BASE}/assistant/rules/`, idToken, {
      method: 'POST',
      body: JSON.stringify({ content }),
    });
    return normalizeRule(data);
  },

  async updateAssistantRule(idToken: string, id: number, payload: { content?: string; isActive?: boolean }): Promise<AgentRuleItem> {
    const data = await request<any>(`${API_BASE}/assistant/rules/${id}/`, idToken, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
    return normalizeRule(data);
  },

  async deleteAssistantRule(idToken: string, id: number): Promise<void> {
    await request<void>(`${API_BASE}/assistant/rules/${id}/`, idToken, { method: 'DELETE' });
  },

  async getAssistantJobs(idToken: string): Promise<CoordinatorJobItem[]> {
    const data = await request<any[]>(`${API_BASE}/assistant/jobs/`, idToken);
    return (Array.isArray(data) ? data : []).map(normalizeJob);
  },

  async getAssistantJob(idToken: string, id: number): Promise<CoordinatorJobItem> {
    const data = await request<any>(`${API_BASE}/assistant/jobs/${id}/`, idToken);
    return normalizeJob(data);
  },

  async sendJobMessage(
    idToken: string,
    id: number,
    text: string,
    clientRequestId?: string,
    signal?: AbortSignal,
    attachmentIds: number[] = [],
  ): Promise<{ job: CoordinatorJobItem; ack: AgentMessageItem }> {
    const payload: Record<string, any> = { text };
    if (clientRequestId) payload.clientRequestId = clientRequestId;
    if (attachmentIds.length) payload.attachmentIds = attachmentIds;
    const data = await request<any>(`${API_BASE}/assistant/jobs/${id}/messages/`, idToken, {
      method: 'POST',
      body: JSON.stringify(payload),
      signal,
    });
    return { job: normalizeJob(data.job), ack: normalizeMessage(data.ack) };
  },

  async cancelAssistantJob(idToken: string, id: number): Promise<CoordinatorJobItem> {
    const data = await request<any>(`${API_BASE}/assistant/jobs/${id}/cancel/`, idToken, { method: 'POST' });
    return normalizeJob(data);
  },

  async getAssistantSchedules(idToken: string): Promise<AgentScheduleItem[]> {
    const data = await request<any[]>(`${API_BASE}/assistant/schedules/`, idToken);
    return (Array.isArray(data) ? data : []).map(normalizeSchedule);
  },

  async createAssistantSchedule(idToken: string, payload: {
    title?: string; prompt?: string; scheduleType?: string; weekday?: number | null;
    timeOfDay?: string; action?: string; text?: string;
  }): Promise<AgentScheduleItem> {
    const data = await request<any>(`${API_BASE}/assistant/schedules/`, idToken, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return normalizeSchedule(data);
  },

  async updateAssistantSchedule(idToken: string, id: number, payload: {
    title?: string; prompt?: string; isActive?: boolean; timeOfDay?: string;
    scheduleType?: string; weekday?: number | null; action?: string;
  }): Promise<AgentScheduleItem> {
    const data = await request<any>(`${API_BASE}/assistant/schedules/${id}/`, idToken, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
    return normalizeSchedule(data);
  },

  async deleteAssistantSchedule(idToken: string, id: number): Promise<void> {
    await request<void>(`${API_BASE}/assistant/schedules/${id}/`, idToken, { method: 'DELETE' });
  },
};

// ---- Bài viết website (tin.fermat.vn) ----
export interface SiteArticle {
  id: number; title: string; slug: string; h1: string; excerpt: string; bodyHtml: string;
  coverUrl: string; coverCaption: string; category: string; tags: string[]; authorName: string;
  status: 'draft' | 'scheduled' | 'published' | 'archived'; publishedAt: string | null; updatedAt: string;
  createdAt?: string;
  seoTitle: string; seoDescription: string; isShared: boolean; syncState: 'pending' | 'synced' | 'error';
  syncError: string; ownerName?: string | null; liveUrl: string;
  attachments?: SiteArticleAttachment[];
}

export interface SiteArticleAttachment {
  id: number; name: string; displayName: string; size: number; kind: string; url: string;
}

export const siteArticleService = {
  async list(idToken: string, params: { status?: string; q?: string; limit?: number; offset?: number } = {}) {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== '') qs.set(k, String(v)); });
    return request<{ count: number; items: SiteArticle[] }>(`${API_BASE}/articles/?${qs.toString()}`, idToken);
  },
  async get(idToken: string, id: number) {
    return request<SiteArticle>(`${API_BASE}/articles/${id}/`, idToken);
  },
  async create(idToken: string, payload: Partial<SiteArticle>) {
    return request<SiteArticle>(`${API_BASE}/articles/`, idToken, { method: 'POST', body: JSON.stringify(payload) });
  },
  async update(idToken: string, id: number, payload: Partial<SiteArticle>) {
    return request<SiteArticle>(`${API_BASE}/articles/${id}/`, idToken, { method: 'PATCH', body: JSON.stringify(payload) });
  },
  async remove(idToken: string, id: number) {
    return request<Record<string, never>>(`${API_BASE}/articles/${id}/`, idToken, { method: 'DELETE' });
  },
  async publish(idToken: string, id: number, publishAt?: string, payload?: Partial<SiteArticle>) {
    const body: Record<string, unknown> = { ...(payload || {}) };
    if (publishAt) body.publishAt = publishAt;
    return request<SiteArticle>(`${API_BASE}/articles/${id}/publish/`, idToken, {
      method: 'POST', body: JSON.stringify(body),
    });
  },
  async unpublish(idToken: string, id: number) {
    return request<SiteArticle>(`${API_BASE}/articles/${id}/unpublish/`, idToken, { method: 'POST', body: '{}' });
  },
  async uploadImage(idToken: string, file: File, articleId?: number) {
    const form = new FormData();
    form.append('file', file);
    if (articleId) form.append('articleId', String(articleId));
    return request<{ url: string; path: string }>(`${API_BASE}/articles/upload-image/`, idToken, { method: 'POST', body: form });
  },
  async uploadAttachment(idToken: string, articleId: number, file: File) {
    const form = new FormData();
    form.append('file', file);
    return request<SiteArticleAttachment>(`${API_BASE}/articles/${articleId}/attachments/`, idToken, { method: 'POST', body: form });
  },
  async removeAttachment(idToken: string, articleId: number, attId: number) {
    return request<Record<string, never>>(`${API_BASE}/articles/${articleId}/attachments/${attId}/`, idToken, { method: 'DELETE' });
  },
  async sanitize(idToken: string, html: string) {
    return request<{ html: string }>(`${API_BASE}/articles/sanitize/`, idToken, { method: 'POST', body: JSON.stringify({ html }) });
  },
};
