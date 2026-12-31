import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AuiConfig,
  AssistantRuntimeProvider,
  Suggestions,
  useExternalStoreRuntime,
  type AppendMessage,
  type AttachmentAdapter,
  type SuggestionConfig,
  type ThreadMessageLike,
} from '@assistant-ui/react';
import { Thread, type ThreadComponents } from '@/components/assistant-ui/elements/thread.aui';
import {
  AlertCircle,
  Bell,
  Bot,
  CheckCircle2,
  Edit3,
  Loader2,
  MessageSquarePlus,
  MessagesSquare,
  PanelRightClose,
  PanelRightOpen,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Save,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import type {
  AgentAttachmentItem,
  AgentMessageItem,
  AgentJobStep,
  AgentRuleItem,
  AgentScheduleItem,
  AssistantConversationItem,
  CoordinatorJobItem,
} from './publishingTypes';
import { agentService } from './publishingService';

interface AssistantPanelProps {
  idToken: string;
  onNotice?: (type: 'ok' | 'error', text: string) => void;
}

type AssistantSideTab = 'jobs' | 'rules' | 'schedules';

const JOB_STATUS_STYLE: Record<string, string> = {
  queued: 'bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200',
  running: 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300',
  done: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300',
  failed: 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300',
  cancelled: 'bg-zinc-100 text-zinc-600 dark:bg-zinc-800 dark:text-zinc-400',
};

const JOB_STATUS_LABEL: Record<string, string> = {
  queued: 'Đang chờ',
  running: 'Đang xử lý',
  done: 'Hoàn thành',
  failed: 'Thất bại',
  cancelled: 'Đã hủy',
};

const STEP_STATUS_LABEL: Record<string, string> = {
  pending: 'Chờ',
  running: 'Đang làm',
  done: 'Xong',
  failed: 'Lỗi',
};

const CHAT_SUGGESTIONS: SuggestionConfig[] = [
  { title: 'giọng nhẹ hơn', label: 'Dạy giọng văn mềm hơn', prompt: 'giọng nhẹ hơn' },
  { title: 'soạn cả tuần cho Fanpage…', label: 'Giao phiếu việc nền', prompt: 'soạn cả tuần cho Fanpage Fermat' },
  { title: '8h sáng thứ 2 nhắc tôi kế hoạch tuần', label: 'Đặt lịch nhắc việc', prompt: '8h sáng thứ 2 nhắc tôi kế hoạch tuần' },
];

const NO_SUGGESTIONS: SuggestionConfig[] = [];

const MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024;
const ATTACHMENT_EXTENSIONS = ['.png', '.jpg', '.jpeg', '.webp', '.pdf', '.docx', '.xlsx', '.csv', '.txt', '.md'];
const ATTACHMENT_ACCEPT = ATTACHMENT_EXTENSIONS.join(',');
const ATTACHMENT_INVALID_TYPE =
  'Loại tệp không được hỗ trợ. Chỉ nhận ảnh PNG/JPG/WEBP, PDF, DOCX, XLSX, CSV, TXT, MD.';
const ATTACHMENT_TOO_LARGE = 'Tệp vượt quá dung lượng cho phép (tối đa 10MB).';

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatConversationTime(value?: string | null): string {
  if (!value) return '';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return '';
  const now = new Date();
  if (date.toDateString() === now.toDateString()) {
    return date.toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit' });
  }
  return date.toLocaleDateString('vi-VN', { day: '2-digit', month: '2-digit' });
}

function readErrorMessage(err: any, fallback: string): string {
  const raw = err?.message || fallback;
  return /failed to fetch|networkerror|load failed|network request failed/i.test(raw)
    ? 'Không kết nối được tới máy chủ. Chị kiểm tra mạng rồi bấm Thử lại.'
    : raw;
}

function formatDateTime(value?: string | Date | null): string {
  if (!value) return '';
  const d = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(d.getTime())) return typeof value === 'string' ? value : '';
  return d.toLocaleString('vi-VN', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

/** Id idempotency cho một lượt gửi; giữ nguyên khi bấm "Thử lại" để server không tạo trùng. */
function newClientRequestId(): string {
  try {
    if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
      return crypto.randomUUID();
    }
  } catch {
    // Bỏ qua, dùng mã dự phòng bên dưới.
  }
  return `req-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

const JobProgress: React.FC<{ steps: AgentJobStep[]; className?: string }> = ({ steps, className = '' }) => {
  const total = steps.length;
  const done = steps.filter(step => step.status === 'done').length;
  const failed = steps.some(step => step.status === 'failed');
  const percent = total > 0 ? Math.round((done / total) * 100) : 0;
  return (
    <div className={className} data-testid="assistant-job-progress">
      <div className="flex items-center justify-between gap-2 text-xs font-semibold text-slate-600 dark:text-slate-300">
        <span data-testid="assistant-job-progress-label">{done}/{total} bước xong</span>
        <span>{percent}%</span>
      </div>
      <div
        className="mt-1 h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700"
        role="progressbar"
        aria-label={`Tiến độ phiếu ${done}/${total} bước`}
        aria-valuemin={0}
        aria-valuemax={total}
        aria-valuenow={done}
      >
        <div
          className={`h-full rounded-full transition-all ${failed ? 'bg-rose-500' : 'bg-primary'}`}
          style={{ width: `${percent}%` }}
        />
      </div>
    </div>
  );
};

// ---------------------------------------------------------------------------
// Nối runtime @assistant-ui/react với API publishing; giao diện là bộ Thread
// dựng sẵn của assistant-ui (shadcn registry). Chỉ còn adapter dữ liệu và các
// slot nhỏ (chào/đang trả lời/gợi ý).
// ---------------------------------------------------------------------------

const ChatWelcome: React.FC = () => (
  <div
    className="aui-thread-welcome-root mb-3 flex flex-col items-center gap-1.5 px-2 text-center sm:mb-6 sm:gap-2"
    data-testid="assistant-welcome"
  >
    <span className="grid size-9 place-items-center rounded-2xl bg-primary/10 text-primary sm:size-11">
      <Sparkles className="size-4 sm:size-5" />
    </span>
    <h1 className="text-xl font-bold tracking-tight text-foreground sm:text-2xl">Hôm nay em giúp gì cho chị?</h1>
    <p className="hidden max-w-md text-sm leading-relaxed text-muted-foreground sm:block">
      Dạy quy tắc bằng chat, giao việc dài cho agent nền hoặc đặt lịch nhắc việc.
      Mọi bài đăng đều qua người duyệt.
    </p>
  </div>
);

const ChatIndicator: React.FC = () => (
  <span
    className="inline-flex items-center gap-1 py-1"
    aria-label="Trợ lý đang trả lời"
    data-testid="assistant-typing"
  >
    {[0, 150, 300].map(delay => (
      <span
        key={delay}
        className="size-1.5 animate-bounce rounded-full bg-muted-foreground"
        style={{ animationDelay: `${delay}ms` }}
      />
    ))}
  </span>
);

const THREAD_COMPONENTS: ThreadComponents = {
  Welcome: ChatWelcome,
  Indicator: ChatIndicator,
};

interface PendingTurn {
  userId: string;
  userText: string;
  assistantId: string;
  clientRequestId: string;
  createdAt: number;
  baseCount: number;
  error: string | null;
  attachmentIds: number[];
  attachments: AgentAttachmentItem[];
  attachmentPreviews: Record<number, string>;
}

interface AttachmentUploadAdapter {
  adapter: AttachmentAdapter;
  getServerAttachment: (clientId: string) => AgentAttachmentItem | undefined;
  getPreviewUrl: (serverId: number) => string | undefined;
  dispose: () => void;
}

function createAttachmentUploadAdapter(idToken: string): AttachmentUploadAdapter {
  const serverByClientId = new Map<string, AgentAttachmentItem>();
  const previewByServerId = new Map<number, string>();
  const objectUrls: string[] = [];
  let seq = 0;

  const adapter: AttachmentAdapter = {
    accept: ATTACHMENT_ACCEPT,
    async *add({ file }: { file: File }) {
      const clientId = `local-att-${Date.now()}-${++seq}`;
      const lowerName = file.name.toLowerCase();
      const isImage = (file.type || '').startsWith('image/') || /\.(png|jpe?g|webp)$/.test(lowerName);
      const base = {
        id: clientId,
        type: isImage ? 'image' : 'document',
        name: file.name,
        contentType: file.type || 'application/octet-stream',
        file,
      };
      const ext = lowerName.includes('.') ? `.${lowerName.split('.').pop()}` : '';
      if (!ATTACHMENT_EXTENSIONS.includes(ext)) {
        yield { ...base, status: { type: 'incomplete', reason: 'error', message: ATTACHMENT_INVALID_TYPE } };
        return;
      }
      if (file.size > MAX_ATTACHMENT_BYTES) {
        yield { ...base, status: { type: 'incomplete', reason: 'error', message: ATTACHMENT_TOO_LARGE } };
        return;
      }
      let progress = 0;
      let settled = false;
      let uploaded: AgentAttachmentItem | undefined;
      let failure: any = null;
      const uploadPromise = agentService
        .uploadAssistantAttachment(idToken, file, value => {
          progress = value;
        })
        .then(att => {
          uploaded = att;
          settled = true;
        })
        .catch(err => {
          failure = err;
          settled = true;
        });
      while (!settled) {
        yield {
          ...base,
          status: { type: 'running', reason: 'uploading', progress },
        };
        await new Promise(resolve => window.setTimeout(resolve, 80));
      }
      await uploadPromise;
      if (!uploaded || failure) {
        yield {
          ...base,
          status: {
            type: 'incomplete',
            reason: 'error',
            message: uploadErrorMessage(failure, 'Tải tệp thất bại.'),
          },
        };
        return;
      }
      serverByClientId.set(clientId, uploaded);
      const previewUrl = typeof URL !== 'undefined' && URL.createObjectURL ? URL.createObjectURL(file) : '';
      if (previewUrl) {
        objectUrls.push(previewUrl);
        previewByServerId.set(uploaded.id, previewUrl);
      }
      yield {
        ...base,
        name: uploaded.name,
        contentType: uploaded.mimeType,
        status: { type: 'requires-action', reason: 'composer-send' },
      };
    },
    async send(attachment) {
      const server = serverByClientId.get(attachment.id);
      if (!server) throw new Error('Tệp đính kèm chưa tải xong hoặc tải lỗi.');
      return {
        ...attachment,
        name: server.name,
        contentType: server.mimeType,
        status: { type: 'complete' as const },
        content: [],
      };
    },
    async remove() {
      // Tệp đã tải lên nhưng chưa gửi sẽ dọn theo cơ chế dữ liệu định kỳ; không xóa ngay kẻo mất nếu mạng lỗi.
    },
  };

  return {
    adapter,
    getServerAttachment: clientId => serverByClientId.get(clientId),
    getPreviewUrl: serverId => previewByServerId.get(serverId),
    dispose: () => {
      objectUrls.forEach(url => {
        try {
          URL.revokeObjectURL(url);
        } catch {
          // bỏ qua
        }
      });
    },
  };
}

function uploadErrorMessage(err: any, fallback: string): string {
  const raw = err?.message || fallback;
  if (/failed to fetch|networkerror|load failed|network request failed/i.test(raw)) {
    return 'Không kết nối được tới máy chủ để tải tệp.';
  }
  return raw;
}

function attachmentMessageParts(
  attachments: AgentAttachmentItem[] | undefined,
  urls: Record<number, string>,
): any[] {
  const parts: any[] = [];
  for (const att of attachments || []) {
    const url = urls[att.id];
    const isImage = att.isImage || (att.mimeType || '').startsWith('image/');
    if (url && isImage) {
      parts.push({ type: 'image', image: url, filename: att.name });
    } else if (url) {
      parts.push({
        type: 'file',
        data: url,
        mimeType: att.mimeType || 'application/octet-stream',
        filename: att.name,
        sourceType: 'url',
      });
    } else {
      const size = att.size ? ` (${formatFileSize(att.size)})` : '';
      parts.push({ type: 'text', text: `📎 ${att.name}${size}` });
    }
  }
  return parts;
}

const toMessageLike = (
  message: AgentMessageItem,
  attachmentUrls: Record<number, string> = {},
): ThreadMessageLike => {
  const parts: any[] = [];
  if (message.content) parts.push({ type: 'text', text: message.content });
  if (message.attachments?.length) {
    parts.push(...attachmentMessageParts(message.attachments, attachmentUrls));
  }
  return {
    id: `msg-${message.id}`,
    role: message.role,
    content: parts.length ? parts : message.content,
    createdAt: new Date(message.createdAt),
  } as ThreadMessageLike;
};

function textFromAppendMessage(message: AppendMessage): string {
  return message.content
    .map(part => (part.type === 'text' ? part.text : ''))
    .filter(Boolean)
    .join('\n')
    .trim();
}

interface AssistantThreadProps {
  idToken: string;
  messages: AgentMessageItem[];
  onSend: (
    text: string,
    clientRequestId: string,
    attachmentIds: number[],
    signal?: AbortSignal,
  ) => Promise<void>;
  attachmentUrls?: Record<number, string>;
  placeholder?: string;
  inputLabel?: string;
  suggestions?: SuggestionConfig[];
  testId?: string;
  viewportTestId?: string;
  className?: string;
}

interface IncomingAttachments {
  attachmentIds: number[];
  attachments: AgentAttachmentItem[];
  attachmentPreviews: Record<number, string>;
}

/**
 * Một khung Thread dựng sẵn của assistant-ui, nối vào API publishing.
 * Giữ nguyên idempotency: lần gửi và các lần "Thử lại" dùng cùng clientRequestId.
 */
const AssistantThread: React.FC<AssistantThreadProps> = ({
  idToken,
  messages,
  onSend,
  attachmentUrls = {},
  placeholder = 'Nhắn cho trợ lý...',
  inputLabel = 'Tin nhắn cho trợ lý',
  suggestions = NO_SUGGESTIONS,
  testId,
  viewportTestId,
  className = 'h-full',
}) => {
  const [pendingTurn, setPendingTurn] = useState<PendingTurn | null>(null);
  const [sending, setSending] = useState(false);
  const seqRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const messagesCountRef = useRef(messages.length);
  messagesCountRef.current = messages.length;
  const uploadAdapter = useMemo(() => createAttachmentUploadAdapter(idToken), [idToken]);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
      uploadAdapter.dispose();
    };
  }, [uploadAdapter]);

  const collectSendAttachments = useCallback(
    (message: AppendMessage): IncomingAttachments => {
      const attachmentIds: number[] = [];
      const attachments: AgentAttachmentItem[] = [];
      const attachmentPreviews: Record<number, string> = {};
      for (const item of message.attachments || []) {
        const server = uploadAdapter.getServerAttachment(item.id);
        if (!server) throw new Error('Tệp đính kèm chưa tải xong hoặc tải lỗi.');
        if (!attachmentIds.includes(server.id)) {
          attachmentIds.push(server.id);
          attachments.push(server);
          const preview = uploadAdapter.getPreviewUrl(server.id);
          if (preview) attachmentPreviews[server.id] = preview;
        }
      }
      return { attachmentIds, attachments, attachmentPreviews };
    },
    [uploadAdapter],
  );

  const runSend = useCallback(
    async (rawText: string, incoming?: IncomingAttachments, reuse?: PendingTurn) => {
      const text = rawText.trim();
      const attachmentIds = reuse ? reuse.attachmentIds : incoming?.attachmentIds ?? [];
      if (!text && attachmentIds.length === 0) return;
      seqRef.current += 1;
      const current: PendingTurn = reuse
        ? { ...reuse, error: null, baseCount: messagesCountRef.current }
        : {
            userId: `local-user-${seqRef.current}`,
            assistantId: `local-assistant-${seqRef.current}`,
            userText: text,
            clientRequestId: newClientRequestId(),
            createdAt: Date.now(),
            baseCount: messagesCountRef.current,
            error: null,
            attachmentIds,
            attachments: incoming?.attachments ?? [],
            attachmentPreviews: incoming?.attachmentPreviews ?? {},
          };
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setPendingTurn(current);
      setSending(true);
      try {
        await onSend(text, current.clientRequestId, current.attachmentIds, controller.signal);
        if (abortRef.current === controller) {
          setPendingTurn(null);
          setSending(false);
        }
      } catch (err: any) {
        if (controller.signal.aborted || err?.name === 'AbortError') {
          return;
        }
        if (abortRef.current === controller) {
          setPendingTurn({
            ...current,
            error: readErrorMessage(err, 'Không gửi được tin nhắn.'),
          });
          setSending(false);
        }
      } finally {
        if (abortRef.current === controller) abortRef.current = null;
      }
    },
    [onSend],
  );

  const handleNew = useCallback(
    async (message: AppendMessage) => {
      const collected = collectSendAttachments(message);
      await runSend(textFromAppendMessage(message), collected);
    },
    [collectSendAttachments, runSend],
  );

  const handleReload = useCallback(
    async (parentId: string | null) => {
      if (
        pendingTurn?.error &&
        (parentId === null || parentId === pendingTurn.userId || parentId === pendingTurn.assistantId)
      ) {
        await runSend(pendingTurn.userText, undefined, pendingTurn);
        return;
      }
      // Bấm "Tạo lại" trên một câu trả lời đã lưu: gửi lại câu hỏi ngay trước đó.
      const index = parentId ? messages.findIndex(m => `msg-${m.id}` === parentId) : messages.length - 1;
      if (index < 0) return;
      let userText = '';
      if (messages[index].role === 'user') {
        userText = messages[index].content;
      } else {
        for (let i = index - 1; i >= 0; i -= 1) {
          if (messages[i].role === 'user') {
            userText = messages[i].content;
            break;
          }
        }
      }
      if (userText) await runSend(userText);
    },
    [messages, pendingTurn, runSend],
  );

  const handleEdit = useCallback(
    async (message: AppendMessage) => {
      // Backend publishing chỉ lưu lịch sử dạng thêm mới: nội dung đã sửa được gửi thành lượt mới.
      await runSend(textFromAppendMessage(message));
    },
    [runSend],
  );

  const handleCancel = useCallback(async () => {
    const controller = abortRef.current;
    abortRef.current = null;
    if (controller) controller.abort();
    setPendingTurn(null);
    setSending(false);
  }, []);

  const runtimeMessages = useMemo<ThreadMessageLike[]>(() => {
    const list: ThreadMessageLike[] = messages.map(message => toMessageLike(message, attachmentUrls));
    // Khi phản hồi đã về store (messages tăng) mà pending chưa kịp xoá ở render
    // này, không chèn thêm bản tạm để tránh runtime tạo nhánh trùng.
    const turnAlreadyStored = pendingTurn ? messages.length > pendingTurn.baseCount : false;
    if (pendingTurn && (pendingTurn.error || !turnAlreadyStored)) {
      const pendingContent: any[] = [];
      if (pendingTurn.userText) pendingContent.push({ type: 'text', text: pendingTurn.userText });
      if (pendingTurn.attachments.length) {
        pendingContent.push(
          ...attachmentMessageParts(pendingTurn.attachments, {
            ...attachmentUrls,
            ...pendingTurn.attachmentPreviews,
          }),
        );
      }
      list.push({
        id: pendingTurn.userId,
        role: 'user',
        content: pendingContent.length ? pendingContent : pendingTurn.userText,
        createdAt: new Date(pendingTurn.createdAt),
      });
      if (pendingTurn.error) {
        list.push({
          id: pendingTurn.assistantId,
          role: 'assistant',
          content: '',
          createdAt: new Date(pendingTurn.createdAt),
          status: {
            type: 'incomplete',
            reason: 'error',
            error: { code: 'send-failed', message: pendingTurn.error },
          },
        });
      } else if (sending) {
        list.push({
          id: pendingTurn.assistantId,
          role: 'assistant',
          content: '',
          createdAt: new Date(pendingTurn.createdAt),
          status: { type: 'running' },
        });
      }
    }
    return list;
  }, [messages, pendingTurn, sending, attachmentUrls]);

  const [, setFeedback] = useState<Record<string, 'positive' | 'negative'>>({});
  const handleFeedback = useCallback(
    (feedback: { message: { id: string }; type: 'positive' | 'negative' }) => {
      setFeedback(prev => ({ ...prev, [feedback.message.id]: feedback.type }));
    },
    [],
  );
  const runtime = useExternalStoreRuntime<ThreadMessageLike>({
    messages: runtimeMessages,
    convertMessage: message => message,
    isRunning: sending,
    onNew: handleNew,
    onReload: handleReload,
    onEdit: handleEdit,
    onCancel: handleCancel,
    adapters: {
      attachments: uploadAdapter.adapter,
      feedback: { submit: handleFeedback },
    },
  });

  const config = useMemo(
    () => AuiConfig({ suggestions: Suggestions(suggestions) }),
    [suggestions],
  );

  // Giữ khung chat bám đáy như ChatGPT: theo tin mới và theo đổi kích thước
  // (xoay màn hình, chuyển desktop/mobile), trừ khi người dùng đang cuộn lên xem.
  const rootRef = useRef<HTMLDivElement>(null);
  const stickToBottomRef = useRef(true);
  useEffect(() => {
    const viewport = rootRef.current?.querySelector<HTMLElement>('[data-slot="aui_thread-viewport"]');
    if (!viewport) return;
    const updateStick = () => {
      stickToBottomRef.current = viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight < 48;
    };
    updateStick();
    viewport.addEventListener('scroll', updateStick, { passive: true });
    const observer = new ResizeObserver(() => {
      if (stickToBottomRef.current) viewport.scrollTop = viewport.scrollHeight;
    });
    observer.observe(viewport);
    return () => {
      viewport.removeEventListener('scroll', updateStick);
      observer.disconnect();
    };
  }, []);
  useEffect(() => {
    const viewport = rootRef.current?.querySelector<HTMLElement>('[data-slot="aui_thread-viewport"]');
    if (!viewport) return;
    if (sending || (messages.length > 0 && stickToBottomRef.current)) {
      viewport.scrollTop = viewport.scrollHeight;
      stickToBottomRef.current = true;
    }
  }, [messages.length, sending]);

  return (
    <AssistantRuntimeProvider runtime={runtime} config={config}>
      <div ref={rootRef} className={`flex min-h-0 flex-col ${className}`} data-testid={testId}>
        <Thread
          components={THREAD_COMPONENTS}
          placeholder={placeholder}
          inputLabel={inputLabel}
          viewportTestId={viewportTestId}
        />
      </div>
    </AssistantRuntimeProvider>
  );
};

const AssistantPanel: React.FC<AssistantPanelProps> = ({ idToken, onNotice }) => {
  const [sideTab, setSideTab] = useState<AssistantSideTab>('jobs');
  const [sideOpen, setSideOpen] = useState(false);
  const [messages, setMessages] = useState<AgentMessageItem[]>([]);
  const [conversations, setConversations] = useState<AssistantConversationItem[]>([]);
  const [activeConversationId, setActiveConversationId] = useState<number | null>(null);
  const [conversationsOpen, setConversationsOpen] = useState(false);
  const [creatingConversation, setCreatingConversation] = useState(false);
  const [loadingMessages, setLoadingMessages] = useState(false);
  const [attachmentUrls, setAttachmentUrls] = useState<Record<number, string>>({});
  const [rules, setRules] = useState<AgentRuleItem[]>([]);
  const [jobs, setJobs] = useState<CoordinatorJobItem[]>([]);
  const [schedules, setSchedules] = useState<AgentScheduleItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [localNotice, setLocalNotice] = useState<{ type: 'ok' | 'error'; text: string } | null>(null);
  const activeConversationIdRef = useRef<number | null>(null);
  const loadedConversationRef = useRef<number | null>(null);
  const fetchedAttachmentsRef = useRef<Set<number>>(new Set());
  const objectUrlsRef = useRef<string[]>([]);
  const mountedRef = useRef(true);

  const [newRule, setNewRule] = useState('');
  const [addingRule, setAddingRule] = useState(false);
  const [editingRuleId, setEditingRuleId] = useState<number | null>(null);
  const [editingRuleText, setEditingRuleText] = useState('');
  const [ruleBusy, setRuleBusy] = useState(false);

  const [selectedJobId, setSelectedJobId] = useState<number | null>(null);
  const [selectedJob, setSelectedJob] = useState<CoordinatorJobItem | null>(null);
  const [jobBusy, setJobBusy] = useState(false);

  const [scheduleBusyId, setScheduleBusyId] = useState<number | null>(null);

  const notice = useCallback((type: 'ok' | 'error', text: string) => {
    setLocalNotice({ type, text });
    onNotice?.(type, text);
    window.setTimeout(() => {
      setLocalNotice(current => (current?.text === text ? null : current));
    }, 5000);
  }, [onNotice]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      objectUrlsRef.current.forEach(url => {
        try {
          URL.revokeObjectURL(url);
        } catch {
          // bỏ qua
        }
      });
      objectUrlsRef.current = [];
    };
  }, []);

  const loadAll = useCallback(async (silent = false) => {
    if (silent) setRefreshing(true);
    else setLoading(true);
    try {
      const [convRows, ruleRows, jobRows, scheduleRows] = await Promise.all([
        agentService.getAssistantConversations(idToken).catch(() => []),
        agentService.getAssistantRules(idToken).catch(() => []),
        agentService.getAssistantJobs(idToken).catch(() => []),
        agentService.getAssistantSchedules(idToken).catch(() => []),
      ]);
      setConversations(convRows);
      setActiveConversationId(current => {
        if (current !== null && convRows.some(c => c.id === current)) return current;
        const next = convRows.length ? convRows[0].id : null;
        activeConversationIdRef.current = next;
        return next;
      });
      setRules(ruleRows);
      setJobs(jobRows);
      setSchedules(scheduleRows);
      setSelectedJobId(current => {
        if (current && jobRows.some(j => j.id === current)) return current;
        return jobRows.length ? jobRows[0].id : null;
      });
    } catch (err: any) {
      notice('error', err?.message || 'Không thể tải trợ lý truyền thông.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [idToken, notice]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  // Poll nhẹ để thấy phiếu nền đổi trạng thái và danh sách hội thoại mới.
  useEffect(() => {
    const timer = window.setInterval(() => {
      loadAll(true);
    }, 5000);
    return () => window.clearInterval(timer);
  }, [loadAll]);

  const loadJobDetail = useCallback(async (jobId: number) => {
    try {
      const detail = await agentService.getAssistantJob(idToken, jobId);
      setSelectedJob(detail);
    } catch (err: any) {
      notice('error', err?.message || 'Không thể tải chi tiết phiếu.');
    }
  }, [idToken, notice]);

  useEffect(() => {
    if (selectedJobId) {
      loadJobDetail(selectedJobId);
    } else {
      setSelectedJob(null);
    }
  }, [selectedJobId, loadJobDetail, jobs]);

  // Tải tin nhắn của hội thoại đang mở (khi đổi hội thoại hoặc mở lần đầu).
  useEffect(() => {
    activeConversationIdRef.current = activeConversationId;
    if (activeConversationId === null) {
      loadedConversationRef.current = null;
      setMessages([]);
      setLoadingMessages(false);
      return;
    }
    if (loadedConversationRef.current === activeConversationId) {
      setLoadingMessages(false);
      return;
    }
    let cancelled = false;
    setLoadingMessages(true);
    agentService
      .getAssistantMessages(idToken, 100, activeConversationId)
      .then(msgs => {
        if (cancelled) return;
        loadedConversationRef.current = activeConversationId;
        setMessages(msgs);
      })
      .catch((err: any) => {
        if (cancelled) return;
        setMessages([]);
        notice('error', err?.message || 'Không tải được hội thoại.');
      })
      .finally(() => {
        if (!cancelled) setLoadingMessages(false);
      });
    return () => {
      cancelled = true;
    };
  }, [activeConversationId, idToken, notice]);

  // Tệp đính kèm cần tải qua API có xác thực nên đổi thành blob URL để hiện thumbnail/chip.
  useEffect(() => {
    const list: AgentAttachmentItem[] = [];
    const seen = new Set<number>();
    const collectFrom = (items?: AgentMessageItem[]) => {
      for (const item of items || []) {
        for (const att of item.attachments || []) {
          if (seen.has(att.id)) continue;
          seen.add(att.id);
          list.push(att);
        }
      }
    };
    collectFrom(messages);
    collectFrom(selectedJob?.messages);
    for (const att of list) {
      if (fetchedAttachmentsRef.current.has(att.id)) continue;
      fetchedAttachmentsRef.current.add(att.id);
      agentService
        .fetchAssistantAttachmentBlob(idToken, att)
        .then(blob => {
          if (!mountedRef.current) return;
          const url = URL.createObjectURL(blob);
          objectUrlsRef.current.push(url);
          setAttachmentUrls(prev => ({ ...prev, [att.id]: url }));
        })
        .catch(() => {
          fetchedAttachmentsRef.current.delete(att.id);
        });
    }
  }, [messages, selectedJob, idToken]);

  const refreshConversations = useCallback(async () => {
    const convRows = await agentService.getAssistantConversations(idToken).catch(() => []);
    setConversations(convRows);
  }, [idToken]);

  const handleSelectConversation = useCallback((conversationId: number) => {
    setConversationsOpen(false);
    if (conversationId === activeConversationIdRef.current) return;
    loadedConversationRef.current = null;
    activeConversationIdRef.current = conversationId;
    setMessages([]);
    setActiveConversationId(conversationId);
  }, []);

  const handleNewConversation = useCallback(async () => {
    setConversationsOpen(false);
    if (creatingConversation) return;
    const current = conversations.find(item => item.id === activeConversationIdRef.current);
    if (current && current.messageCount === 0 && messages.length === 0) {
      return;
    }
    setCreatingConversation(true);
    try {
      const created = await agentService.createAssistantConversation(idToken);
      setConversations(prev => [created, ...prev.filter(item => item.id !== created.id)]);
      loadedConversationRef.current = created.id;
      activeConversationIdRef.current = created.id;
      setMessages([]);
      setActiveConversationId(created.id);
      await refreshConversations();
    } catch (err: any) {
      notice('error', err?.message || 'Không tạo được cuộc trò chuyện mới.');
    } finally {
      setCreatingConversation(false);
    }
  }, [conversations, creatingConversation, idToken, messages.length, notice, refreshConversations]);

  const handleSendChatMessage = useCallback(async (
    text: string,
    clientRequestId: string,
    attachmentIds: number[] = [],
    signal?: AbortSignal,
  ) => {
    const conversationId = activeConversationIdRef.current;
    try {
      const res = await agentService.sendAssistantMessage(
        idToken,
        text,
        clientRequestId,
        signal,
        attachmentIds,
        conversationId,
      );
      setMessages(prev => {
        const merged = [...prev, res.userMessage, res.assistantMessage].filter(Boolean);
        const seen = new Set<number>();
        return merged.filter(m => (seen.has(m.id) ? false : (seen.add(m.id), true)));
      });
      if (res.conversation) {
        const conversation = res.conversation;
        setConversations(prev => [conversation, ...prev.filter(item => item.id !== conversation.id)]);
        if (conversationId === null) {
          loadedConversationRef.current = conversation.id;
          activeConversationIdRef.current = conversation.id;
          setActiveConversationId(conversation.id);
        }
      }
      if (res.rule) {
        setRules(prev => (prev.some(r => r.id === res.rule!.id) ? prev : [res.rule!, ...prev]));
        setSideTab('rules');
      }
      if (res.schedule) {
        setSchedules(prev => (prev.some(s => s.id === res.schedule!.id) ? prev : [...prev, res.schedule!]));
        setSideTab('schedules');
      }
      if (res.job) {
        setJobs(prev => [res.job!, ...prev.filter(j => j.id !== res.job!.id)]);
        setSelectedJobId(res.job.id);
        setSelectedJob(res.job);
        setSideTab('jobs');
        setSideOpen(true);
      }
      if (res.videoJob) {
        notice('ok', `Đã tạo phiếu dựng video #${res.videoJob.id} «${res.videoJob.title}». Xem trong tab Hàng chờ video.`);
      }
    } catch (err: any) {
      if (signal?.aborted || err?.name === 'AbortError') throw err;
      // Lỗi hiện ngay trong bong bóng chat kèm nút Thử lại; không rải thêm banner trùng ở đầu trang.
      throw err;
    }
  }, [idToken, notice]);

  const handleAddRule = async (event: React.FormEvent) => {
    event.preventDefault();
    const content = newRule.trim();
    if (!content) return;
    setAddingRule(true);
    try {
      const created = await agentService.createAssistantRule(idToken, content);
      setRules(prev => [created, ...prev.filter(r => r.id !== created.id)]);
      setNewRule('');
      notice('ok', 'Đã thêm quy tắc/ghi nhớ.');
    } catch (err: any) {
      notice('error', err?.message || 'Không thêm được quy tắc.');
    } finally {
      setAddingRule(false);
    }
  };

  const handleSaveRule = async (rule: AgentRuleItem) => {
    const content = editingRuleText.trim();
    if (!content) {
      notice('error', 'Nội dung quy tắc không được để trống.');
      return;
    }
    setRuleBusy(true);
    try {
      const updated = await agentService.updateAssistantRule(idToken, rule.id, { content });
      setRules(prev => prev.map(r => (r.id === updated.id ? updated : r)));
      setEditingRuleId(null);
      setEditingRuleText('');
      notice('ok', 'Đã cập nhật quy tắc.');
    } catch (err: any) {
      notice('error', err?.message || 'Không cập nhật được quy tắc.');
    } finally {
      setRuleBusy(false);
    }
  };

  const handleToggleRule = async (rule: AgentRuleItem) => {
    setRuleBusy(true);
    try {
      const updated = await agentService.updateAssistantRule(idToken, rule.id, { isActive: !rule.isActive });
      setRules(prev => prev.map(r => (r.id === updated.id ? updated : r)));
    } catch (err: any) {
      notice('error', err?.message || 'Không đổi được trạng thái quy tắc.');
    } finally {
      setRuleBusy(false);
    }
  };

  const handleDeleteRule = async (rule: AgentRuleItem) => {
    setRuleBusy(true);
    try {
      await agentService.deleteAssistantRule(idToken, rule.id);
      setRules(prev => prev.filter(r => r.id !== rule.id));
      notice('ok', 'Đã xóa quy tắc.');
    } catch (err: any) {
      notice('error', err?.message || 'Không xóa được quy tắc.');
    } finally {
      setRuleBusy(false);
    }
  };

  const handleSendJobMessage = useCallback(async (
    text: string,
    clientRequestId: string,
    attachmentIds: number[] = [],
    signal?: AbortSignal,
  ) => {
    if (!selectedJob) return;
    try {
      const res = await agentService.sendJobMessage(
        idToken,
        selectedJob.id,
        text,
        clientRequestId,
        signal,
        attachmentIds,
      );
      setSelectedJob(res.job);
      setJobs(prev => prev.map(j => (j.id === res.job.id ? res.job : j)));
      notice('ok', `Đã gửi chỉ đạo vào phiếu #${selectedJob.id}.`);
    } catch (err: any) {
      if (signal?.aborted || err?.name === 'AbortError') throw err;
      throw err;
    }
  }, [idToken, notice, selectedJob]);

  const handleCancelJob = async (job: CoordinatorJobItem) => {
    setJobBusy(true);
    try {
      const updated = await agentService.cancelAssistantJob(idToken, job.id);
      setJobs(prev => prev.map(j => (j.id === updated.id ? updated : j)));
      if (selectedJob?.id === updated.id) setSelectedJob(updated);
      notice('ok', `Đã hủy phiếu #${job.id}.`);
    } catch (err: any) {
      notice('error', err?.message || 'Không hủy được phiếu.');
    } finally {
      setJobBusy(false);
    }
  };

  const handleToggleSchedule = async (schedule: AgentScheduleItem) => {
    setScheduleBusyId(schedule.id);
    try {
      const updated = await agentService.updateAssistantSchedule(idToken, schedule.id, { isActive: !schedule.isActive });
      setSchedules(prev => prev.map(s => (s.id === updated.id ? updated : s)));
      notice('ok', updated.isActive ? 'Đã bật lại lịch.' : 'Đã tạm dừng lịch.');
    } catch (err: any) {
      notice('error', err?.message || 'Không đổi được trạng thái lịch.');
    } finally {
      setScheduleBusyId(null);
    }
  };

  const handleDeleteSchedule = async (schedule: AgentScheduleItem) => {
    setScheduleBusyId(schedule.id);
    try {
      await agentService.deleteAssistantSchedule(idToken, schedule.id);
      setSchedules(prev => prev.filter(s => s.id !== schedule.id));
      notice('ok', 'Đã xóa lịch.');
    } catch (err: any) {
      notice('error', err?.message || 'Không xóa được lịch.');
    } finally {
      setScheduleBusyId(null);
    }
  };

  const activeJobs = useMemo(() => jobs.filter(j => j.status === 'queued' || j.status === 'running').length, [jobs]);

  if (loading) {
    return (
      <div className="grid h-64 place-items-center text-xs font-semibold text-slate-500">
        Đang tải trợ lý truyền thông...
      </div>
    );
  }

  const sideTabs: Array<{ id: AssistantSideTab; label: string; count: number; icon: React.ReactNode }> = [
    { id: 'jobs', label: 'Phiếu nền', count: jobs.length, icon: <Bot className="w-3.5 h-3.5" /> },
    { id: 'rules', label: 'Quy tắc', count: rules.length, icon: <Sparkles className="w-3.5 h-3.5" /> },
    { id: 'schedules', label: 'Lịch', count: schedules.length, icon: <Bell className="w-3.5 h-3.5" /> },
  ];

  const conversationList = (
    <>
      <button
        type="button"
        onClick={handleNewConversation}
        disabled={creatingConversation}
        data-testid="assistant-new-conversation"
        className="inline-flex min-h-[40px] w-full shrink-0 items-center justify-center gap-1.5 rounded-xl border border-slate-200 dark:border-slate-700 px-3 py-2 text-xs font-bold text-slate-700 dark:text-slate-200 hover:bg-slate-50 dark:hover:bg-slate-700/60 cursor-pointer disabled:opacity-60 transition-colors"
      >
        {creatingConversation ? <Loader2 className="w-4 h-4 animate-spin" /> : <MessageSquarePlus className="w-4 h-4" />}
        <span>Cuộc trò chuyện mới</span>
      </button>
      {conversations.length === 0 ? (
        <p className="px-1 py-4 text-center text-xs text-slate-500 dark:text-slate-400">
          Chưa có cuộc trò chuyện nào.
        </p>
      ) : (
        conversations.map(conversation => {
          const isActive = conversation.id === activeConversationId;
          return (
            <button
              key={conversation.id}
              type="button"
              onClick={() => handleSelectConversation(conversation.id)}
              data-testid="assistant-conversation-item"
              data-conversation-id={conversation.id}
              aria-current={isActive ? 'true' : undefined}
              className={`flex w-full flex-col gap-1 rounded-xl border px-3 py-2.5 text-left transition cursor-pointer ${
                isActive
                  ? 'border-[#0B72CE] bg-blue-50/60 dark:bg-blue-950/30'
                  : 'border-transparent hover:border-slate-200 dark:hover:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700/40'
              }`}
            >
              <span className="flex items-center gap-2 min-w-0">
                <span className="min-w-0 flex-1 truncate text-xs font-bold text-slate-900 dark:text-slate-100">
                  {conversation.title || 'Cuộc trò chuyện mới'}
                </span>
                <span className="shrink-0 text-[11px] text-slate-400">
                  {formatConversationTime(conversation.updatedAt)}
                </span>
              </span>
              <span className="line-clamp-2 text-xs text-slate-500 dark:text-slate-400">
                {conversation.preview || `${conversation.messageCount} tin nhắn`}
              </span>
            </button>
          );
        })
      )}
    </>
  );

  return (
    <div
      className="flex flex-col gap-4 pb-[calc(8rem+env(safe-area-inset-bottom,0px))] lg:pb-0"
      data-testid="assistant-panel"
    >
      {localNotice && (
        <div
          role="status"
          className={`flex items-center justify-between gap-3 px-3 py-1.5 rounded-xl border text-xs font-semibold ${
            localNotice.type === 'ok'
              ? 'bg-emerald-50 dark:bg-emerald-950/40 border-emerald-200 dark:border-emerald-900 text-emerald-800 dark:text-emerald-300'
              : 'bg-rose-50 dark:bg-rose-950/40 border-rose-200 dark:border-rose-900 text-rose-800 dark:text-rose-300'
          }`}
        >
          <div className="flex items-center gap-2 min-w-0">
            {localNotice.type === 'ok' ? <CheckCircle2 className="w-4 h-4 shrink-0" /> : <AlertCircle className="w-4 h-4 shrink-0" />}
            <span className="truncate">{localNotice.text}</span>
          </div>
          <button
            type="button"
            aria-label="Đóng thông báo"
            onClick={() => setLocalNotice(null)}
            className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg opacity-70 hover:opacity-100 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2 min-w-0">
          <Sparkles className="w-4 h-4 shrink-0 text-[#0B72CE]" />
          <h2 className="text-base font-bold text-slate-900 dark:text-slate-100 truncate">Trợ lý truyền thông</h2>
          <span className="hidden lg:inline truncate text-xs text-slate-500 dark:text-slate-400">
            Trò chuyện để dạy quy tắc, giao việc dài và đặt lịch. Mọi bài đăng đều qua người duyệt.
          </span>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={() => setConversationsOpen(true)}
            aria-label="Danh sách hội thoại"
            title="Danh sách hội thoại"
            data-testid="assistant-conversations-toggle"
            className="inline-flex h-9 items-center gap-1.5 rounded-xl border border-slate-200 dark:border-slate-700 px-2.5 text-xs font-bold text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700 cursor-pointer lg:hidden"
          >
            <MessagesSquare className="w-4 h-4" />
            <span className="hidden sm:inline">Hội thoại</span>
          </button>
          <button
            type="button"
            onClick={() => loadAll(true)}
            disabled={refreshing}
            aria-label="Làm mới"
            title="Làm mới"
            className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 cursor-pointer"
          >
            <RefreshCw className={`w-4 h-4 ${refreshing ? 'animate-spin text-[#0B72CE]' : ''}`} />
          </button>
          <button
            type="button"
            onClick={() => setSideOpen(open => !open)}
            aria-expanded={sideOpen}
            aria-label={sideOpen ? 'Đóng bảng phụ' : 'Mở bảng phụ'}
            data-testid="assistant-side-toggle"
            className={`inline-flex h-9 items-center gap-1.5 rounded-xl border px-2.5 text-xs font-bold transition cursor-pointer ${
              sideOpen
                ? 'border-[#0B72CE] bg-[#0B72CE]/10 text-[#0B72CE] dark:text-blue-300'
                : 'border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700'
            }`}
          >
            {sideOpen ? <PanelRightClose className="w-4 h-4" /> : <PanelRightOpen className="w-4 h-4" />}
            <span className="hidden sm:inline">Bảng phụ</span>
            <span className="hidden xl:inline font-semibold text-slate-500 dark:text-slate-400">
              {rules.length} quy tắc · {schedules.length} lịch · {activeJobs} phiếu
            </span>
          </button>
        </div>
      </div>

      <div className="flex flex-col xl:flex-row gap-4 items-stretch">
        <div className="flex min-w-0 flex-1 flex-col lg:flex-row gap-4 items-stretch">
          {/* DANH SÁCH HỘI THOẠI (desktop; mobile mở bằng ngăn kéo) */}
          <aside
            className="hidden lg:flex lg:w-[250px] lg:shrink-0 bg-background text-foreground rounded-2xl border border-slate-200 dark:border-slate-700 shadow-xs flex-col overflow-hidden lg:h-[620px] xl:h-[calc(100dvh-14rem)] xl:min-h-[520px] xl:max-h-[860px] scroll-mt-16 lg:scroll-mt-4"
            data-testid="assistant-conversations"
            aria-label="Danh sách hội thoại"
          >
            <div className="flex items-center gap-2 border-b border-slate-100 dark:border-slate-700 px-3 py-2.5 shrink-0">
              <MessagesSquare className="w-4 h-4 text-[#0B72CE]" />
              <span className="text-xs font-bold text-slate-900 dark:text-slate-100">Hội thoại</span>
              <span className="ml-auto rounded-full bg-slate-100 dark:bg-slate-700 px-1.5 text-xs font-bold text-slate-600 dark:text-slate-300">
                {conversations.length}
              </span>
            </div>
            <div className="flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto p-2">
              {conversationList}
            </div>
          </aside>

          {/* CHAT — màn chính */}
          <section
            className="min-w-0 w-full shrink-0 lg:w-auto lg:flex-1 bg-background text-foreground rounded-2xl border border-slate-200 dark:border-slate-700 shadow-xs flex flex-col overflow-hidden h-[min(60dvh,520px)] sm:h-[620px] xl:h-[calc(100dvh-14rem)] xl:min-h-[520px] xl:max-h-[860px] scroll-mt-16 lg:scroll-mt-4"
            data-testid="assistant-chat-section"
            aria-label="Hội thoại"
          >
            <div className="relative min-h-0 flex-1">
              <AssistantThread
                key={activeConversationId ?? 'new'}
                idToken={idToken}
                messages={messages}
                onSend={handleSendChatMessage}
                attachmentUrls={attachmentUrls}
                placeholder="Nhắn cho trợ lý..."
                inputLabel="Tin nhắn cho trợ lý"
                suggestions={CHAT_SUGGESTIONS}
                viewportTestId="assistant-chat-messages"
                className="h-full"
              />
              {loadingMessages && (
                <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center gap-2 bg-background/70 text-xs font-semibold text-slate-500 dark:text-slate-300">
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span>Đang tải hội thoại...</span>
                </div>
              )}
            </div>
          </section>
        </div>

        {/* KHUNG PHỤ — phiếu nền / quy tắc / lịch (đóng/mở, mặc định gọn) */}
        {sideOpen && (
        <aside
          className="w-full xl:w-[380px] xl:shrink-0 bg-background text-foreground rounded-2xl border border-slate-200 dark:border-slate-700 shadow-xs flex flex-col overflow-hidden h-[min(600px,calc(100dvh-12rem))] sm:h-[640px] xl:h-[calc(100dvh-14rem)] xl:min-h-[520px] xl:max-h-[860px]"
          data-testid="assistant-side-panel"
        >
          <div className="flex items-center gap-1 p-2 border-b border-slate-100 dark:border-slate-700 shrink-0">
            {sideTabs.map(tab => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setSideTab(tab.id)}
                aria-pressed={sideTab === tab.id}
                className={`inline-flex flex-1 min-h-[40px] items-center justify-center gap-1 whitespace-nowrap rounded-xl px-1.5 py-1.5 text-xs font-bold transition cursor-pointer ${
                  sideTab === tab.id
                    ? 'bg-[#0B72CE]/10 text-[#0B72CE] dark:bg-blue-950/50 dark:text-blue-300'
                    : 'text-slate-600 dark:text-slate-300 hover:bg-slate-50 dark:hover:bg-slate-700/60'
                }`}
              >
                {tab.icon}
                <span>{tab.label}</span>
                <span className="rounded-full bg-slate-100 dark:bg-slate-700 px-1.5 text-xs font-bold">
                  {tab.count}
                </span>
              </button>
            ))}
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto p-3">
            {sideTab === 'jobs' && (
              <div className="flex flex-col gap-3" data-testid="assistant-jobs">
                {jobs.length === 0 ? (
                  <p className="text-xs text-slate-500 dark:text-slate-400 py-6 text-center">
                    Chưa có phiếu nào. Thử nhắn “soạn cả tuần cho Fanpage Fermat”.
                  </p>
                ) : (
                  <>
                    <div className="flex flex-col gap-2">
                      {jobs.map(job => (
                        <button
                          key={job.id}
                          type="button"
                          onClick={() => setSelectedJobId(job.id)}
                          className={`text-left rounded-xl border p-3 transition cursor-pointer ${
                            selectedJobId === job.id
                              ? 'border-[#0B72CE] bg-blue-50/50 dark:bg-blue-950/20'
                              : 'border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700/40'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-xs font-bold text-slate-900 dark:text-slate-100 truncate">
                              #{job.id} · {job.title}
                            </span>
                            <span className={`shrink-0 text-xs font-bold px-2 py-0.5 rounded-md ${JOB_STATUS_STYLE[job.status] || JOB_STATUS_STYLE.queued}`}>
                              {JOB_STATUS_LABEL[job.status] || job.statusDisplay || job.status}
                            </span>
                          </div>
                          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 line-clamp-2">{job.requestText}</p>
                          <JobProgress steps={job.steps} className="mt-2" />
                          <div className="mt-1.5 text-xs font-medium text-slate-500 dark:text-slate-300">
                            {formatDateTime(job.createdAt)}
                          </div>
                          {job.resultSummary && (
                            <p className="mt-1 text-xs text-slate-600 dark:text-slate-300 line-clamp-2">{job.resultSummary}</p>
                          )}
                        </button>
                      ))}
                    </div>

                    <div className="rounded-xl border border-slate-200 dark:border-slate-700 p-3 flex flex-col gap-3" data-testid="assistant-job-detail">
                      {selectedJob ? (
                        <>
                          <div className="flex flex-wrap items-start justify-between gap-2">
                            <div className="min-w-0">
                              <h4 className="text-xs font-bold text-slate-900 dark:text-slate-100">
                                Phiếu #{selectedJob.id} · {selectedJob.title}
                              </h4>
                              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">{selectedJob.requestText}</p>
                            </div>
                            <div className="flex items-center gap-2">
                              <span className={`text-xs font-bold px-2 py-0.5 rounded-md ${JOB_STATUS_STYLE[selectedJob.status] || JOB_STATUS_STYLE.queued}`}>
                                {JOB_STATUS_LABEL[selectedJob.status] || selectedJob.statusDisplay || selectedJob.status}
                              </span>
                              {(selectedJob.status === 'queued' || selectedJob.status === 'running') && (
                                <button
                                  type="button"
                                  disabled={jobBusy}
                                  onClick={() => handleCancelJob(selectedJob)}
                                  className="inline-flex min-h-[40px] items-center px-3 py-1 rounded-lg border border-rose-200 dark:border-rose-900 text-xs font-semibold text-rose-600 dark:text-rose-300 cursor-pointer disabled:opacity-50"
                                >
                                  Hủy phiếu
                                </button>
                              )}
                            </div>
                          </div>

                          <JobProgress steps={selectedJob.steps} />

                          <div className="flex flex-col gap-1.5">
                            {selectedJob.steps.map((step, index) => (
                              <div key={`${step.key}-${index}`} className="flex items-start gap-2 text-xs">
                                <span className={`mt-0.5 w-4 h-4 rounded-full grid place-items-center shrink-0 text-xs font-bold ${
                                  step.status === 'done'
                                    ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                                    : step.status === 'failed'
                                    ? 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300'
                                    : step.status === 'running'
                                    ? 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300'
                                    : 'bg-slate-100 text-slate-500 dark:bg-slate-700 dark:text-slate-300'
                                }`}>
                                  {index + 1}
                                </span>
                                <div className="min-w-0">
                                  <p className="font-semibold text-slate-700 dark:text-slate-200">
                                    {step.label}
                                    <span className="ml-1.5 text-xs font-normal text-slate-400">
                                      ({STEP_STATUS_LABEL[step.status] || step.status})
                                    </span>
                                  </p>
                                  {step.detail && (
                                    <p className={`text-xs ${step.status === 'failed' ? 'text-rose-600 dark:text-rose-300' : 'text-slate-500 dark:text-slate-400'}`}>
                                      {step.detail}
                                    </p>
                                  )}
                                </div>
                              </div>
                            ))}
                          </div>

                          {selectedJob.resultSummary && (
                            <div className="rounded-xl bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-900 px-3 py-2 text-xs text-emerald-800 dark:text-emerald-300 font-semibold">
                              {selectedJob.resultSummary}
                            </div>
                          )}

                          <div className="h-[160px] shrink-0 rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900/40 overflow-hidden sm:h-[250px]">
                            <AssistantThread
                              key={`job-${selectedJob.id}`}
                              idToken={idToken}
                              messages={selectedJob.messages || []}
                              onSend={handleSendJobMessage}
                              attachmentUrls={attachmentUrls}
                              placeholder="Hỏi lại/ra lệnh..."
                              inputLabel="Tin nhắn trong phiếu"
                              viewportTestId="assistant-job-messages"
                              className="h-full"
                            />
                          </div>
                        </>
                      ) : (
                        <p className="text-xs text-slate-500 dark:text-slate-400 py-6 text-center">
                          Chọn một phiếu để xem tiến độ và chỉ đạo.
                        </p>
                      )}
                    </div>
                  </>
                )}
              </div>
            )}

            {sideTab === 'rules' && (
              <div className="flex flex-col gap-3" data-testid="assistant-rules">
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Dạy bằng chat hoặc thêm/sửa/xóa tại đây. Quy tắc đang bật được áp vào lần soạn bài sau.
                </p>
                <form onSubmit={handleAddRule} className="flex flex-col gap-2">
                  <input
                    type="text"
                    value={newRule}
                    onChange={e => setNewRule(e.target.value)}
                    placeholder="Thêm quy tắc, vd: nhắc kiểm tra thiết bị"
                    aria-label="Thêm quy tắc"
                    className="w-full min-w-0 px-3 py-2 text-sm rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
                  />
                  <button
                    type="submit"
                    disabled={addingRule}
                    className="inline-flex min-h-[40px] w-full items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-[#0B72CE] hover:bg-[#075CA8] text-white text-sm font-bold cursor-pointer disabled:opacity-60 transition-colors"
                  >
                    {addingRule ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plus className="w-4 h-4" />}
                    <span>Thêm</span>
                  </button>
                </form>
                {rules.length === 0 ? (
                  <p className="text-xs text-slate-500 dark:text-slate-400">Chưa có quy tắc nào. Thử nhắn “giọng nhẹ hơn”.</p>
                ) : (
                  rules.map(rule => {
                    const isEditing = editingRuleId === rule.id;
                    return (
                      <div
                        key={rule.id}
                        className={`rounded-xl border px-3 py-2.5 text-xs ${
                          rule.isActive
                            ? 'border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-900/50'
                            : 'border-slate-200 dark:border-slate-700 bg-slate-100/60 dark:bg-slate-900/30 opacity-70'
                        }`}
                      >
                        {isEditing ? (
                          <div className="flex flex-col gap-2">
                            <textarea
                              rows={2}
                              value={editingRuleText}
                              onChange={e => setEditingRuleText(e.target.value)}
                              className="w-full px-3 py-2 text-sm rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100"
                            />
                            <div className="flex justify-end gap-2">
                              <button
                                type="button"
                                onClick={() => { setEditingRuleId(null); setEditingRuleText(''); }}
                                className="inline-flex min-h-[40px] items-center px-3 py-1 rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 font-semibold cursor-pointer"
                              >
                                Hủy
                              </button>
                              <button
                                type="button"
                                disabled={ruleBusy}
                                onClick={() => handleSaveRule(rule)}
                                className="inline-flex min-h-[40px] items-center gap-1 px-3 py-1 rounded-lg bg-[#0B72CE] text-white font-bold cursor-pointer disabled:opacity-50"
                              >
                                {ruleBusy ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                                Lưu
                              </button>
                            </div>
                          </div>
                        ) : (
                          <div className="flex flex-col gap-2">
                            <div className="min-w-0">
                              <p className="text-sm text-slate-800 dark:text-slate-100 font-semibold break-words">{rule.content}</p>
                              <span className="text-xs text-slate-500 dark:text-slate-400">
                                {rule.source === 'chat' ? 'Dạy qua chat' : 'Tự nhập'} · {rule.isActive ? 'Đang áp dụng' : 'Đang tắt'}
                              </span>
                            </div>
                            <div className="flex items-center justify-end gap-2">
                              <button
                                type="button"
                                title={rule.isActive ? 'Tắt quy tắc' : 'Bật quy tắc'}
                                aria-label={rule.isActive ? 'Tắt quy tắc' : 'Bật quy tắc'}
                                disabled={ruleBusy}
                                onClick={() => handleToggleRule(rule)}
                                className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-slate-700 cursor-pointer"
                              >
                                {rule.isActive ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4" />}
                              </button>
                              <button
                                type="button"
                                title="Sửa quy tắc"
                                aria-label="Sửa quy tắc"
                                onClick={() => { setEditingRuleId(rule.id); setEditingRuleText(rule.content); }}
                                className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-slate-700 cursor-pointer"
                              >
                                <Edit3 className="w-4 h-4" />
                              </button>
                              <button
                                type="button"
                                title="Xóa quy tắc"
                                aria-label="Xóa quy tắc"
                                disabled={ruleBusy}
                                onClick={() => handleDeleteRule(rule)}
                                className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-rose-200 dark:border-rose-900 text-rose-600 dark:text-rose-300 hover:bg-rose-50 dark:hover:bg-rose-950/40 cursor-pointer"
                              >
                                <Trash2 className="w-4 h-4" />
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            )}

            {sideTab === 'schedules' && (
              <div className="flex flex-col gap-2" data-testid="assistant-schedules">
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Đặt bằng câu chat, vd “8h sáng thứ 2 nhắc tôi kế hoạch tuần”. Mặc định có nhắc sót bài 8h sáng.
                </p>
                {schedules.length === 0 ? (
                  <p className="text-xs text-slate-500 dark:text-slate-400">Chưa có lịch nào.</p>
                ) : (
                  schedules.map(schedule => (
                    <div
                      key={schedule.id}
                      className="rounded-xl border border-slate-200 dark:border-slate-700 bg-slate-50/70 dark:bg-slate-900/50 px-3 py-2 flex items-center justify-between gap-2"
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="text-xs font-bold text-slate-800 dark:text-slate-100">{schedule.title}</span>
                          {schedule.isDefault && (
                            <span className="text-xs font-bold px-1.5 py-0.5 rounded bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300">
                              Mặc định
                            </span>
                          )}
                          <span
                            className={`text-xs font-bold px-1.5 py-0.5 rounded ${
                              schedule.isActive
                                ? 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300'
                                : 'bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300'
                            }`}
                          >
                            {schedule.isActive ? 'Đang bật' : 'Tạm dừng'}
                          </span>
                        </div>
                        <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                          {schedule.repeatLabel} · {schedule.prompt || schedule.title}
                        </p>
                        {schedule.lastRunAt && (
                          <p className="text-xs text-slate-400 mt-0.5">Chạy gần nhất: {formatDateTime(schedule.lastRunAt)}</p>
                        )}
                      </div>
                      <div className="flex items-center gap-2 shrink-0">
                        <button
                          type="button"
                          title={schedule.isActive ? 'Tạm dừng lịch' : 'Bật lại lịch'}
                          aria-label={schedule.isActive ? 'Tạm dừng lịch' : 'Bật lại lịch'}
                          disabled={scheduleBusyId === schedule.id}
                          onClick={() => handleToggleSchedule(schedule)}
                          className="inline-flex h-[40px] w-[40px] shrink-0 items-center justify-center rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-slate-700 cursor-pointer"
                        >
                          {scheduleBusyId === schedule.id
                            ? <Loader2 className="w-4 h-4 animate-spin" />
                            : schedule.isActive ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4" />}
                        </button>
                        <button
                          type="button"
                          title="Xóa lịch"
                          aria-label="Xóa lịch"
                          disabled={scheduleBusyId === schedule.id}
                          onClick={() => handleDeleteSchedule(schedule)}
                          className="inline-flex h-[40px] w-[40px] shrink-0 items-center justify-center rounded-lg border border-rose-200 dark:border-rose-900 text-rose-600 dark:text-rose-300 hover:bg-rose-50 dark:hover:bg-rose-950/40 cursor-pointer"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        </aside>
        )}
      </div>

      {conversationsOpen && (
        <div className="fixed inset-0 z-50 lg:hidden" data-testid="assistant-conversations-drawer">
          <div
            className="absolute inset-0 bg-slate-900/40"
            aria-hidden="true"
            onClick={() => setConversationsOpen(false)}
          />
          <div
            className="absolute inset-y-0 left-0 flex w-[min(86vw,320px)] flex-col border-r border-slate-200 dark:border-slate-700 bg-background text-foreground shadow-xl"
            role="dialog"
            aria-modal="true"
            aria-label="Danh sách hội thoại"
          >
            <div className="flex items-center justify-between gap-2 border-b border-slate-100 dark:border-slate-700 px-3 py-3 shrink-0">
              <span className="flex items-center gap-2 text-sm font-bold text-slate-900 dark:text-slate-100">
                <MessagesSquare className="w-4 h-4 text-[#0B72CE]" />
                <span>Hội thoại</span>
              </span>
              <button
                type="button"
                onClick={() => setConversationsOpen(false)}
                aria-label="Đóng danh sách hội thoại"
                className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-700 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="flex min-h-0 flex-1 flex-col gap-1.5 overflow-y-auto p-3">
              {conversationList}
            </div>
          </div>
        </div>
      )}
    </div>
  );
};

export default AssistantPanel;
