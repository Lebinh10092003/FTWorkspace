import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AuiIf,
  ActionBarPrimitive,
  AssistantRuntimeProvider,
  ComposerPrimitive,
  ErrorPrimitive,
  MessagePartPrimitive,
  MessagePrimitive,
  ThreadPrimitive,
  useAui,
  useAuiState,
  useExternalStoreRuntime,
  type AppendMessage,
  type ThreadMessageLike,
} from '@assistant-ui/react';
import { MarkdownTextPrimitive } from '@assistant-ui/react-markdown';
import remarkGfm from 'remark-gfm';
import {
  AlertCircle,
  Bell,
  Bot,
  CalendarClock,
  Check,
  CheckCircle2,
  Clock,
  Copy as CopyIcon,
  Edit3,
  Loader2,
  MessageSquare,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Save,
  Send,
  Sparkles,
  Trash2,
  User,
  X,
} from 'lucide-react';
import type {
  AgentMessageItem,
  AgentJobStep,
  AgentRuleItem,
  AgentScheduleItem,
  CoordinatorJobItem,
} from './publishingTypes';
import { agentService } from './publishingService';

interface AssistantPanelProps {
  idToken: string;
  onNotice?: (type: 'ok' | 'error', text: string) => void;
}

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

const SUGGESTIONS = [
  'giọng nhẹ hơn',
  'bài nào cũng có hotline',
  'soạn cả tuần cho Fanpage Fermat',
  '8h sáng thứ 2 nhắc tôi kế hoạch tuần',
];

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
      <div className="flex items-center justify-between gap-2 text-[11px] font-semibold text-slate-600 dark:text-slate-300">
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
          className={`h-full rounded-full transition-all ${failed ? 'bg-rose-500' : 'bg-[#0B72CE] dark:bg-[#3B93E0]'}`}
          style={{ width: `${percent}%` }}
        />
      </div>
    </div>
  );
};

// ---------------------------------------------------------------------------
// Khung chat dùng @assistant-ui/react (Thread/Message/Composer/ActionBar/
// Error + MarkdownTextPrimitive). Phần tự viết chỉ là adapter nối API backend
// publishing và dữ liệu hiển thị theo Workspace.
// ---------------------------------------------------------------------------

const ASSISTANT_REMARK_PLUGINS = [remarkGfm];

const PlainTextPart: React.FC = () => (
  <p className="whitespace-pre-wrap break-words">
    <MessagePartPrimitive.Text smooth={false} />
  </p>
);

const AssistantMarkdownPart: React.FC = () => (
  <MarkdownTextPrimitive
    remarkPlugins={ASSISTANT_REMARK_PLUGINS}
    smooth={false}
    className="assistant-markdown"
  />
);

const CopyMessageButton: React.FC<{ inverted?: boolean }> = ({ inverted = false }) => {
  const copied = useAuiState((state) => state.message.isCopied);
  return (
    <ActionBarPrimitive.Copy
      aria-label={copied ? 'Đã sao chép' : 'Sao chép tin nhắn'}
      title="Sao chép"
      className={`inline-flex h-[40px] w-[40px] items-center justify-center rounded-md cursor-pointer disabled:opacity-40 disabled:cursor-default ${
        inverted
          ? 'text-blue-50 hover:bg-[#075CA8]'
          : 'text-slate-500 hover:bg-slate-200 dark:text-slate-300 dark:hover:bg-slate-600'
      }`}
    >
      {copied ? <Check className="w-4 h-4" /> : <CopyIcon className="w-4 h-4" />}
    </ActionBarPrimitive.Copy>
  );
};

const ChatMessageItem: React.FC = () => {
  const role = useAuiState((state) => state.message.role);
  const createdAt = useAuiState((state) => state.message.createdAt);
  const isUser = role === 'user';
  return (
    <MessagePrimitive.Root className={`flex gap-2 ${isUser ? 'justify-end' : 'justify-start'}`}>
      {!isUser && (
        <span className="mt-1 w-6 h-6 rounded-full bg-indigo-100 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300 grid place-items-center shrink-0">
          <Bot className="w-3.5 h-3.5" />
        </span>
      )}
      <div
        className={`max-w-[82%] min-w-0 px-3 py-2 rounded-2xl text-xs leading-relaxed ${
          isUser
            ? 'bg-[#0B72CE] text-white rounded-br-sm'
            : 'bg-slate-100 dark:bg-slate-700 text-slate-800 dark:text-slate-100 rounded-bl-sm'
        }`}
      >
        {isUser ? (
          <MessagePrimitive.Parts components={{ Text: PlainTextPart }} />
        ) : (
          <MessagePrimitive.Parts components={{ Text: AssistantMarkdownPart }} />
        )}
        <MessagePrimitive.Error>
          <div className="mt-1 rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/40 px-2.5 py-2 text-rose-700 dark:text-rose-300">
            <ErrorPrimitive.Root className="flex items-start gap-1.5">
              <AlertCircle className="w-3.5 h-3.5 shrink-0 mt-0.5" />
              <ErrorPrimitive.Message className="text-[11px] font-semibold break-words" />
            </ErrorPrimitive.Root>
            <ActionBarPrimitive.Root className="mt-1.5 flex items-center gap-1">
              <ActionBarPrimitive.Reload
                aria-label="Thử lại"
                className="inline-flex min-h-[40px] items-center gap-1.5 px-3 py-1.5 rounded-lg border border-rose-300 dark:border-rose-800 bg-white/70 dark:bg-rose-950/60 text-xs font-bold text-rose-700 dark:text-rose-200 hover:bg-white dark:hover:bg-rose-900/60 cursor-pointer disabled:opacity-40"
              >
                <RefreshCw className="w-4 h-4" />
                <span>Thử lại</span>
              </ActionBarPrimitive.Reload>
            </ActionBarPrimitive.Root>
          </div>
        </MessagePrimitive.Error>
        <div
          className={`mt-1 flex items-center gap-1 ${
            isUser ? 'justify-end text-blue-50' : 'text-slate-600 dark:text-slate-300'
          }`}
        >
          <span className="text-[11px] font-medium" data-testid="assistant-message-time">{formatDateTime(createdAt)}</span>
          <ActionBarPrimitive.Root className="flex items-center">
            <CopyMessageButton inverted={isUser} />
          </ActionBarPrimitive.Root>
        </div>
      </div>
      {isUser && (
        <span className="mt-1 w-6 h-6 rounded-full bg-slate-200 dark:bg-slate-700 text-slate-600 dark:text-slate-300 grid place-items-center shrink-0">
          <User className="w-3.5 h-3.5" />
        </span>
      )}
    </MessagePrimitive.Root>
  );
};

const ComposerSendButton: React.FC<{ label: string; compact?: boolean }> = ({ label, compact = false }) => {
  const isRunning = useAuiState((state) => state.thread.isRunning);
  return (
    <ComposerPrimitive.Send
      aria-label={label}
      className={`inline-flex min-h-[40px] shrink-0 items-center justify-center gap-1.5 rounded-xl text-white text-xs font-bold cursor-pointer disabled:opacity-50 ${
        compact
          ? 'px-3 py-2 bg-slate-900 hover:bg-slate-800 dark:bg-slate-700 dark:hover:bg-slate-600'
          : 'px-4 py-2.5 bg-[#0B72CE] hover:bg-[#075CA8]'
      }`}
    >
      {isRunning ? <Loader2 className="w-4 h-4 animate-spin" /> : <Send className="w-4 h-4" />}
      <span>{label}</span>
    </ComposerPrimitive.Send>
  );
};

const SuggestionChips: React.FC<{ suggestions: string[] }> = ({ suggestions }) => {
  const aui = useAui();
  return (
    <div className="px-3 sm:px-4 pb-2 flex flex-wrap gap-1.5">
      {suggestions.map((text) => (
        <button
          key={text}
          type="button"
          onClick={() => aui.composer.setText(text)}
          className="px-2.5 py-1 rounded-full text-[11px] font-semibold bg-slate-100 hover:bg-slate-200 dark:bg-slate-700 dark:hover:bg-slate-600 text-slate-600 dark:text-slate-300 cursor-pointer"
        >
          {text}
        </button>
      ))}
    </div>
  );
};

interface PendingTurn {
  userId: string;
  userText: string;
  assistantId: string;
  clientRequestId: string;
  error: string | null;
}

interface ChatThreadProps {
  messages: AgentMessageItem[];
  onSend: (text: string, clientRequestId: string) => Promise<void>;
  placeholder: string;
  inputLabel: string;
  sendLabel?: string;
  suggestions?: string[];
  emptyContent?: React.ReactNode;
  testId?: string;
  compact?: boolean;
  className?: string;
}

const toMessageLike = (message: AgentMessageItem): ThreadMessageLike => ({
  id: `msg-${message.id}`,
  role: message.role,
  content: message.content,
  createdAt: new Date(message.createdAt),
});

const toErrorAssistantMessage = (turn: PendingTurn): ThreadMessageLike => ({
  id: turn.assistantId,
  role: 'assistant',
  content: '',
  createdAt: new Date(),
  status: {
    type: 'incomplete',
    reason: 'error',
    error: { code: 'send-failed', message: turn.error || 'Không gửi được tin nhắn.' },
  },
});

/**
 * Adapter nối backend publishing (agentService) vào ExternalStoreRuntime của
 * @assistant-ui/react. Thư viện lo danh sách tin nhắn, cuộn tự động, ô nhập
 * Enter/Shift+Enter, trạng thái đang trả lời, markdown, sao chép, thử lại và
 * hiển thị lỗi; ở đây chỉ giữ trạng thái lượt gửi đang chờ/lỗi.
 */
const ChatThread: React.FC<ChatThreadProps> = ({
  messages,
  onSend,
  placeholder,
  inputLabel,
  sendLabel = 'Gửi',
  suggestions,
  emptyContent,
  testId,
  compact = false,
  className = '',
}) => {
  const [pendingTurn, setPendingTurn] = useState<PendingTurn | null>(null);
  const [sending, setSending] = useState(false);
  const turnSeqRef = useRef(0);

  const runSend = useCallback(
    async (rawText: string, reuse?: { userId: string; assistantId: string; clientRequestId: string }) => {
      const text = rawText.trim();
      if (!text) return;
      turnSeqRef.current += 1;
      const userId = reuse?.userId || `local-user-${turnSeqRef.current}`;
      const assistantId = reuse?.assistantId || `local-error-${turnSeqRef.current}`;
      // Cùng một clientRequestId cho lần gửi và các lần "Thử lại" của nó.
      const clientRequestId = reuse?.clientRequestId || newClientRequestId();
      setPendingTurn({ userId, userText: text, assistantId, clientRequestId, error: null });
      setSending(true);
      try {
        await onSend(text, clientRequestId);
        setPendingTurn(null);
      } catch (err: any) {
        setPendingTurn({
          userId,
          userText: text,
          assistantId,
          clientRequestId,
          error: readErrorMessage(err, 'Không gửi được tin nhắn.'),
        });
      } finally {
        setSending(false);
      }
    },
    [onSend],
  );

  const handleNew = useCallback(
    async (message: AppendMessage) => {
      const text = message.content
        .map((part) => (part.type === 'text' ? part.text : ''))
        .filter(Boolean)
        .join('\n');
      await runSend(text);
    },
    [runSend],
  );

  const handleReload = useCallback(
    async (parentId: string | null) => {
      if (!pendingTurn?.error || parentId !== pendingTurn.userId) return;
      await runSend(pendingTurn.userText, {
        userId: pendingTurn.userId,
        assistantId: pendingTurn.assistantId,
        clientRequestId: pendingTurn.clientRequestId,
      });
    },
    [pendingTurn, runSend],
  );

  const runtimeMessages = useMemo<ThreadMessageLike[]>(() => {
    const list: ThreadMessageLike[] = messages.map(toMessageLike);
    if (pendingTurn) {
      list.push({
        id: pendingTurn.userId,
        role: 'user',
        content: pendingTurn.userText,
        createdAt: new Date(),
      });
      if (pendingTurn.error) {
        list.push(toErrorAssistantMessage(pendingTurn));
      }
    }
    return list;
  }, [messages, pendingTurn]);

  const runtime = useExternalStoreRuntime<ThreadMessageLike>({
    messages: runtimeMessages,
    convertMessage: (message) => message,
    isRunning: sending,
    onNew: handleNew,
    onReload: handleReload,
  });

  return (
    <AssistantRuntimeProvider runtime={runtime}>
      <ThreadPrimitive.Root className={`flex flex-col min-h-0 ${className}`}>
        <ThreadPrimitive.Viewport
          data-testid={testId}
          className={`overflow-y-auto px-3 sm:px-4 py-3 sm:py-4 flex flex-col gap-3 ${
            compact ? 'max-h-[135px]' : 'max-h-[30vh] sm:max-h-[440px]'
          }`}
        >
          <AuiIf condition={(state) => state.thread.isEmpty}>
            <div className="text-center text-xs text-slate-500 dark:text-slate-400 py-5">
              {emptyContent}
            </div>
          </AuiIf>
          <ThreadPrimitive.Messages>{() => <ChatMessageItem />}</ThreadPrimitive.Messages>
          <AuiIf condition={(state) => state.thread.isRunning}>
            <div className="flex gap-2 justify-start" data-testid="assistant-typing">
              <span className="mt-1 w-6 h-6 rounded-full bg-indigo-100 dark:bg-indigo-950/60 text-indigo-700 dark:text-indigo-300 grid place-items-center shrink-0">
                <Bot className="w-3.5 h-3.5" />
              </span>
              <div className="inline-flex items-center gap-1.5 px-3 py-2 rounded-2xl rounded-bl-sm bg-slate-100 dark:bg-slate-700 text-xs text-slate-500 dark:text-slate-300">
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                <span>Đang trả lời...</span>
              </div>
            </div>
          </AuiIf>
        </ThreadPrimitive.Viewport>
        {suggestions && suggestions.length > 0 && <SuggestionChips suggestions={suggestions} />}
        <ComposerPrimitive.Root
          className={`border-t border-slate-100 dark:border-slate-700 flex items-end gap-2 ${
            compact ? 'pt-3' : 'p-3 sm:p-4'
          }`}
        >
          <ComposerPrimitive.Input
            minRows={2}
            maxRows={6}
            submitMode="enter"
            placeholder={placeholder}
            aria-label={inputLabel}
            className="flex-1 min-w-0 px-3 py-2 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 placeholder:text-slate-500 dark:placeholder:text-slate-400 focus:outline-none focus:border-[#0B72CE] resize-none scroll-mb-[calc(6rem+env(safe-area-inset-bottom,0px))]"
          />
          <ComposerSendButton label={sendLabel} compact={compact} />
        </ComposerPrimitive.Root>
      </ThreadPrimitive.Root>
    </AssistantRuntimeProvider>
  );
};

const AssistantPanel: React.FC<AssistantPanelProps> = ({ idToken, onNotice }) => {
  const [messages, setMessages] = useState<AgentMessageItem[]>([]);
  const [rules, setRules] = useState<AgentRuleItem[]>([]);
  const [jobs, setJobs] = useState<CoordinatorJobItem[]>([]);
  const [schedules, setSchedules] = useState<AgentScheduleItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [localNotice, setLocalNotice] = useState<{ type: 'ok' | 'error'; text: string } | null>(null);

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

  const loadAll = useCallback(async (silent = false) => {
    if (silent) setRefreshing(true);
    else setLoading(true);
    try {
      const [msgs, ruleRows, jobRows, scheduleRows] = await Promise.all([
        agentService.getAssistantMessages(idToken).catch(() => []),
        agentService.getAssistantRules(idToken).catch(() => []),
        agentService.getAssistantJobs(idToken).catch(() => []),
        agentService.getAssistantSchedules(idToken).catch(() => []),
      ]);
      setMessages(msgs);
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

  // Poll nhẹ để thấy phiếu ẩn đổi trạng thái mà không cần tải lại trang.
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

  const handleSendChatMessage = useCallback(async (text: string, clientRequestId: string) => {
    try {
      const res = await agentService.sendAssistantMessage(idToken, text, clientRequestId);
      setMessages(prev => {
        const merged = [...prev, res.userMessage, res.assistantMessage].filter(Boolean);
        const seen = new Set<number>();
        return merged.filter(m => (seen.has(m.id) ? false : (seen.add(m.id), true)));
      });
      if (res.rule) {
        setRules(prev => (prev.some(r => r.id === res.rule!.id) ? prev : [res.rule!, ...prev]));
      }
      if (res.schedule) {
        setSchedules(prev => (prev.some(s => s.id === res.schedule!.id) ? prev : [...prev, res.schedule!]));
      }
      if (res.job) {
        setJobs(prev => [res.job!, ...prev.filter(j => j.id !== res.job!.id)]);
        setSelectedJobId(res.job.id);
        setSelectedJob(res.job);
      }
      notice('ok', 'Trợ lý đã trả lời.');
    } catch (err: any) {
      notice('error', readErrorMessage(err, 'Không gửi được tin nhắn.'));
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

  const handleSendJobMessage = useCallback(async (text: string, clientRequestId: string) => {
    if (!selectedJob) return;
    try {
      const res = await agentService.sendJobMessage(idToken, selectedJob.id, text, clientRequestId);
      setSelectedJob(res.job);
      setJobs(prev => prev.map(j => (j.id === res.job.id ? res.job : j)));
      notice('ok', `Đã gửi chỉ đạo vào phiếu #${selectedJob.id}.`);
    } catch (err: any) {
      notice('error', readErrorMessage(err, 'Không gửi được chỉ đạo trong phiếu.'));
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

  return (
    <div
      className="flex flex-col gap-4 pb-[calc(4rem+env(safe-area-inset-bottom,0px))] lg:pb-0"
      data-testid="assistant-panel"
    >
      {localNotice && (
        <div
          role="status"
          className={`flex items-start justify-between gap-3 px-4 py-3 rounded-2xl border text-xs font-semibold ${
            localNotice.type === 'ok'
              ? 'bg-emerald-50 dark:bg-emerald-950/40 border-emerald-200 dark:border-emerald-900 text-emerald-800 dark:text-emerald-300'
              : 'bg-rose-50 dark:bg-rose-950/40 border-rose-200 dark:border-rose-900 text-rose-800 dark:text-rose-300'
          }`}
        >
          <div className="flex items-center gap-2">
            {localNotice.type === 'ok' ? <CheckCircle2 className="w-4 h-4 shrink-0" /> : <AlertCircle className="w-4 h-4 shrink-0" />}
            <span>{localNotice.text}</span>
          </div>
          <button
            type="button"
            aria-label="Đóng thông báo"
            onClick={() => setLocalNotice(null)}
            className="inline-flex h-[40px] w-[40px] shrink-0 items-center justify-center rounded-lg opacity-70 hover:opacity-100 cursor-pointer"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 bg-white dark:bg-slate-800 p-4 rounded-2xl border border-slate-200 dark:border-slate-700 shadow-xs">
        <div>
          <h2 className="text-base font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-indigo-500" />
            Trợ lý truyền thông chính
          </h2>
          <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
            Chị chỉ cần nói chuyện ở đây. Trợ lý ghi nhớ quy tắc, giao việc dài cho agent nền và tự đặt lịch nhắc việc.
            Không tự đăng bài, không tự trả lời bình luận; mọi bài đăng đều qua người duyệt.
          </p>
        </div>
        <div className="flex items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400">
          <span className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-indigo-50 text-indigo-700 dark:bg-indigo-950/50 dark:text-indigo-300 font-bold">
            <Bot className="w-3.5 h-3.5" /> {rules.length} quy tắc
          </span>
          <span className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-amber-50 text-amber-700 dark:bg-amber-950/50 dark:text-amber-300 font-bold">
            <Clock className="w-3.5 h-3.5" /> {activeJobs} phiếu đang chạy
          </span>
          <span className="inline-flex items-center gap-1 px-2 py-1 rounded-lg bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300 font-bold">
            <CalendarClock className="w-3.5 h-3.5" /> {schedules.filter(s => s.isActive).length} lịch
          </span>
          <button
            type="button"
            onClick={() => loadAll(true)}
            disabled={refreshing}
            aria-label="Làm mới"
            title="Làm mới"
            className="inline-flex h-[40px] w-[40px] shrink-0 items-center justify-center rounded-xl border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-600 dark:text-slate-300 cursor-pointer"
          >
            <RefreshCw className={`w-4 h-4 ${refreshing ? 'animate-spin text-[#0B72CE]' : ''}`} />
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
        {/* CHAT */}
        <section
          className="xl:col-span-7 scroll-mt-16 lg:scroll-mt-0 bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 shadow-xs flex flex-col"
          data-testid="assistant-chat-section"
        >
          <div className="flex items-center justify-between px-4 py-3 border-b border-slate-100 dark:border-slate-700">
            <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2">
              <MessageSquare className="w-4 h-4 text-[#0B72CE]" /> Hội thoại
            </h3>
            <span className="text-[11px] text-slate-400">Nhớ theo tài khoản của chị</span>
          </div>
          <ChatThread
            messages={messages}
            onSend={handleSendChatMessage}
            placeholder="Nhắn cho trợ lý..."
            inputLabel="Tin nhắn cho trợ lý"
            sendLabel="Gửi"
            suggestions={SUGGESTIONS}
            testId="assistant-chat-messages"
            emptyContent={
              <>
                Chị nhắn để dạy quy tắc (vd “giọng nhẹ hơn”), giao việc dài (vd “soạn cả tuần cho Fanpage Fermat”)
                hoặc đặt lịch (vd “8h sáng thứ 2 nhắc tôi kế hoạch tuần”).
              </>
            }
          />
        </section>

        <div className="xl:col-span-5 flex flex-col gap-4">
          {/* RULES */}
          <section className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 p-4 shadow-xs">
            <div className="flex items-center justify-between gap-2 mb-2">
              <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-indigo-500" /> Quy tắc / ghi nhớ
              </h3>
              <span className="text-[11px] text-slate-400">{rules.filter(r => r.isActive).length} đang áp dụng</span>
            </div>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 mb-2">
              Chị có thể dạy bằng chat hoặc thêm/sửa/xóa tại đây. Quy tắc đang bật được áp vào lần soạn bài sau.
            </p>
            <form onSubmit={handleAddRule} className="flex gap-2 mb-3">
              <input
                type="text"
                value={newRule}
                onChange={e => setNewRule(e.target.value)}
                placeholder="Thêm quy tắc, vd: mỗi bài nhắc kiểm tra thiết bị"
                aria-label="Thêm quy tắc"
                className="flex-1 px-3 py-1.5 text-xs rounded-xl border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100 focus:outline-none focus:border-[#0B72CE]"
              />
              <button
                type="submit"
                disabled={addingRule || !newRule.trim()}
                className="inline-flex min-h-[40px] items-center gap-1 px-3 py-1.5 rounded-xl bg-slate-900 dark:bg-slate-700 text-white text-xs font-bold cursor-pointer disabled:opacity-50"
              >
                {addingRule ? <Loader2 className="w-4 h-4 animate-spin" /> : <Plus className="w-4 h-4" />}
                <span>Thêm</span>
              </button>
            </form>
            <div className="flex flex-col gap-2 max-h-52 overflow-y-auto" data-testid="assistant-rules">
              {rules.length === 0 ? (
                <p className="text-xs text-slate-500 dark:text-slate-400">Chưa có quy tắc nào. Thử nhắn “giọng nhẹ hơn”.</p>
              ) : (
                rules.map(rule => {
                  const isEditing = editingRuleId === rule.id;
                  return (
                    <div
                      key={rule.id}
                      className={`rounded-xl border px-3 py-2 text-xs ${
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
                            className="w-full px-2 py-1.5 text-xs rounded-lg border border-slate-200 dark:border-slate-700 bg-white dark:bg-slate-900 text-slate-800 dark:text-slate-100"
                          />
                          <div className="flex justify-end gap-1.5">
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
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <p className="text-slate-800 dark:text-slate-100 font-semibold break-words">{rule.content}</p>
                            <span className="text-[10px] text-slate-400">
                              {rule.source === 'chat' ? 'Dạy qua chat' : 'Tự nhập'} · {rule.isActive ? 'Đang áp dụng' : 'Đang tắt'}
                            </span>
                          </div>
                          <div className="flex items-center gap-1 shrink-0">
                            <button
                              type="button"
                              title={rule.isActive ? 'Tắt quy tắc' : 'Bật quy tắc'}
                              aria-label={rule.isActive ? 'Tắt quy tắc' : 'Bật quy tắc'}
                              disabled={ruleBusy}
                              onClick={() => handleToggleRule(rule)}
                              className="inline-flex h-[40px] w-[40px] shrink-0 items-center justify-center rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-slate-700 cursor-pointer"
                            >
                              {rule.isActive ? <Pause className="w-4 h-4" /> : <Play className="w-4 h-4" />}
                            </button>
                            <button
                              type="button"
                              title="Sửa quy tắc"
                              aria-label="Sửa quy tắc"
                              onClick={() => { setEditingRuleId(rule.id); setEditingRuleText(rule.content); }}
                              className="inline-flex h-[40px] w-[40px] shrink-0 items-center justify-center rounded-lg border border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300 hover:bg-white dark:hover:bg-slate-700 cursor-pointer"
                            >
                              <Edit3 className="w-4 h-4" />
                            </button>
                            <button
                              type="button"
                              title="Xóa quy tắc"
                              aria-label="Xóa quy tắc"
                              disabled={ruleBusy}
                              onClick={() => handleDeleteRule(rule)}
                              className="inline-flex h-[40px] w-[40px] shrink-0 items-center justify-center rounded-lg border border-rose-200 dark:border-rose-900 text-rose-600 dark:text-rose-300 hover:bg-rose-50 dark:hover:bg-rose-950/40 cursor-pointer"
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
          </section>

          {/* SCHEDULES */}
          <section className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 p-4 shadow-xs">
            <div className="flex items-center justify-between gap-2 mb-2">
              <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2">
                <Bell className="w-4 h-4 text-emerald-600" /> Lịch định kỳ
              </h3>
            </div>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 mb-2">
              Đặt bằng câu chat, vd “8h sáng thứ 2 nhắc tôi kế hoạch tuần”. Mặc định có nhắc sót bài 8h sáng.
            </p>
            <div className="flex flex-col gap-2" data-testid="assistant-schedules">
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
                          <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300">
                            Mặc định
                          </span>
                        )}
                        <span
                          className={`text-[10px] font-bold px-1.5 py-0.5 rounded ${
                            schedule.isActive
                              ? 'bg-indigo-100 text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300'
                              : 'bg-slate-200 text-slate-600 dark:bg-slate-700 dark:text-slate-300'
                          }`}
                        >
                          {schedule.isActive ? 'Đang bật' : 'Tạm dừng'}
                        </span>
                      </div>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
                        {schedule.repeatLabel} · {schedule.prompt || schedule.title}
                      </p>
                      {schedule.lastRunAt && (
                        <p className="text-[10px] text-slate-400 mt-0.5">Chạy gần nhất: {formatDateTime(schedule.lastRunAt)}</p>
                      )}
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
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
          </section>
        </div>
      </div>

      {/* JOBS */}
      <section className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 p-4 shadow-xs">
        <div className="flex items-center justify-between gap-2 mb-3">
          <div>
            <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2">
              <Bot className="w-4 h-4 text-amber-600" /> Phiếu việc nền ({jobs.length})
            </h3>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              Việc dài được giao agent nền; chị xem trạng thái, các bước, kết quả và hỏi lại/ra lệnh ngay trong phiếu.
            </p>
          </div>
        </div>
        {jobs.length === 0 ? (
          <p className="text-xs text-slate-500 dark:text-slate-400 py-4">
            Chưa có phiếu nào. Thử nhắn “soạn cả tuần cho Fanpage Fermat”.
          </p>
        ) : (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4">
            <div className="lg:col-span-5 flex flex-col gap-2 max-h-[420px] overflow-y-auto" data-testid="assistant-jobs">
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
                    <span className="text-xs font-bold text-slate-900 dark:text-slate-100">#{job.id} · {job.title}</span>
                    <span className={`text-[10px] font-bold px-2 py-0.5 rounded-md ${JOB_STATUS_STYLE[job.status] || JOB_STATUS_STYLE.queued}`}>
                      {JOB_STATUS_LABEL[job.status] || job.statusDisplay || job.status}
                    </span>
                  </div>
                  <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-1 line-clamp-2">{job.requestText}</p>
                  <JobProgress steps={job.steps} className="mt-2" />
                  <div className="mt-1.5 flex items-center gap-2 text-[11px] font-medium text-slate-500 dark:text-slate-300">
                    <span>{formatDateTime(job.createdAt)}</span>
                  </div>
                  {job.resultSummary && (
                    <p className="mt-1 text-[11px] text-slate-600 dark:text-slate-300 line-clamp-2">{job.resultSummary}</p>
                  )}
                </button>
              ))}
            </div>
            <div className="lg:col-span-7 rounded-xl border border-slate-200 dark:border-slate-700 p-3 flex flex-col gap-3" data-testid="assistant-job-detail">
              {selectedJob ? (
                <>
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <h4 className="text-xs font-bold text-slate-900 dark:text-slate-100">
                        Phiếu #{selectedJob.id} · {selectedJob.title}
                      </h4>
                      <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">{selectedJob.requestText}</p>
                    </div>
                    <div className="flex items-center gap-2">
                      <span className={`text-[10px] font-bold px-2 py-0.5 rounded-md ${JOB_STATUS_STYLE[selectedJob.status] || JOB_STATUS_STYLE.queued}`}>
                        {JOB_STATUS_LABEL[selectedJob.status] || selectedJob.statusDisplay || selectedJob.status}
                      </span>
                      {(selectedJob.status === 'queued' || selectedJob.status === 'running') && (
                        <button
                          type="button"
                          disabled={jobBusy}
                          onClick={() => handleCancelJob(selectedJob)}
                          className="inline-flex min-h-[40px] items-center px-3 py-1 rounded-lg border border-rose-200 dark:border-rose-900 text-[11px] font-semibold text-rose-600 dark:text-rose-300 cursor-pointer disabled:opacity-50"
                        >
                          Hủy phiếu
                        </button>
                      )}
                    </div>
                  </div>

                  <JobProgress steps={selectedJob.steps} />

                  <div className="flex flex-col gap-1.5">
                    {selectedJob.steps.map((step, index) => (
                      <div key={`${step.key}-${index}`} className="flex items-start gap-2 text-[11px]">
                        <span
                          className={`mt-0.5 w-4 h-4 rounded-full grid place-items-center shrink-0 text-[9px] font-bold ${
                            step.status === 'done'
                              ? 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300'
                              : step.status === 'failed'
                              ? 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300'
                              : step.status === 'running'
                              ? 'bg-amber-100 text-amber-700 dark:bg-amber-950/60 dark:text-amber-300'
                              : 'bg-slate-100 text-slate-500 dark:bg-slate-700 dark:text-slate-300'
                          }`}
                        >
                          {index + 1}
                        </span>
                        <div className="min-w-0">
                          <p className="font-semibold text-slate-700 dark:text-slate-200">
                            {step.label}
                            <span className="ml-1.5 text-[10px] font-normal text-slate-400">
                              ({STEP_STATUS_LABEL[step.status] || step.status})
                            </span>
                          </p>
                          {step.detail && (
                            <p className={`text-[10px] ${step.status === 'failed' ? 'text-rose-600 dark:text-rose-300' : 'text-slate-500 dark:text-slate-400'}`}>
                              {step.detail}
                            </p>
                          )}
                        </div>
                      </div>
                    ))}
                  </div>

                  {selectedJob.resultSummary && (
                    <div className="rounded-xl bg-emerald-50/70 dark:bg-emerald-950/30 border border-emerald-200 dark:border-emerald-900 px-3 py-2 text-[11px] text-emerald-800 dark:text-emerald-300 font-semibold">
                      {selectedJob.resultSummary}
                    </div>
                  )}

                  <ChatThread
                    messages={selectedJob.messages || []}
                    onSend={handleSendJobMessage}
                    placeholder="Hỏi lại/ra lệnh..."
                    inputLabel="Tin nhắn trong phiếu"
                    sendLabel="Gửi chỉ đạo"
                    compact
                    emptyContent="Chưa có trao đổi trong phiếu này."
                  />
                </>
              ) : (
                <p className="text-xs text-slate-500 dark:text-slate-400 py-8 text-center">Chọn một phiếu để xem tiến độ và chỉ đạo.</p>
              )}
            </div>
          </div>
        )}
      </section>
    </div>
  );
};

export default AssistantPanel;
