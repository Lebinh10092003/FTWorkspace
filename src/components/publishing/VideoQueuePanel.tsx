import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Download,
  Loader2,
  Play,
  RefreshCw,
  RotateCw,
  Sparkles,
  User,
  Video,
  X,
  XCircle,
} from 'lucide-react';
import type { VideoJobItem } from './publishingTypes';
import { videoService } from './videoService';

interface VideoQueuePanelProps {
  idToken: string;
  userName?: string;
}

const STATUS_STYLE: Record<string, string> = {
  queued: 'bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200',
  rendering: 'bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300',
  done: 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300',
  failed: 'bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300',
  approved: 'bg-blue-100 text-blue-800 dark:bg-blue-950/60 dark:text-blue-300',
  rejected: 'bg-zinc-200 text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300',
};

const STATUS_LABEL: Record<string, string> = {
  queued: 'Đang chờ dựng',
  rendering: 'Đang dựng',
  done: 'Đã dựng xong',
  failed: 'Dựng lỗi',
  approved: 'Đã duyệt',
  rejected: 'Từ chối',
};

function formatDateTime(value?: string | null): string {
  if (!value) return '';
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString('vi-VN', {
    day: '2-digit',
    month: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function isActiveStatus(status: string): boolean {
  return status === 'queued' || status === 'rendering';
}

export default function VideoQueuePanel({ idToken, userName }: VideoQueuePanelProps) {
  const [jobs, setJobs] = useState<VideoJobItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [notice, setNotice] = useState<{ type: 'ok' | 'error'; text: string } | null>(null);
  const [actionId, setActionId] = useState<string | null>(null);
  const [previewJobId, setPreviewJobId] = useState<number | null>(null);
  const [videoUrl, setVideoUrl] = useState<string | null>(null);
  const [videoLoading, setVideoLoading] = useState(false);
  const [videoError, setVideoError] = useState('');
  const objectUrlRef = useRef<string | null>(null);

  const showNotice = useCallback((type: 'ok' | 'error', text: string) => {
    setNotice({ type, text });
  }, []);

  const loadJobs = useCallback(async (silent = false) => {
    if (!idToken) return;
    if (silent) setRefreshing(true);
    else setLoading(true);
    try {
      const rows = await videoService.listJobs(idToken);
      setJobs(rows);
    } catch (err: any) {
      if (!silent) showNotice('error', err?.message || 'Không tải được hàng chờ video.');
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }, [idToken, showNotice]);

  useEffect(() => {
    loadJobs();
  }, [loadJobs]);

  const hasActiveJobs = useMemo(() => jobs.some(job => isActiveStatus(job.status)), [jobs]);

  useEffect(() => {
    if (!hasActiveJobs) return undefined;
    const timer = window.setInterval(() => {
      loadJobs(true);
    }, 5000);
    return () => window.clearInterval(timer);
  }, [hasActiveJobs, loadJobs]);

  const releaseVideoUrl = useCallback(() => {
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current);
      objectUrlRef.current = null;
    }
    setVideoUrl(null);
  }, []);

  useEffect(() => () => {
    if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current);
  }, []);

  const replaceJob = useCallback((updated: VideoJobItem) => {
    setJobs(prev => prev.map(item => (item.id === updated.id ? updated : item)));
  }, []);

  const handleOpenVideo = useCallback(async (job: VideoJobItem) => {
    if (!job.hasVideo) return;
    setPreviewJobId(job.id);
    setVideoError('');
    releaseVideoUrl();
    setVideoLoading(true);
    try {
      const url = job.videoUrl || `/api/video-studio/jobs/${job.id}/stream/`;
      const blob = await videoService.fetchVideoBlob(idToken, url);
      const objectUrl = URL.createObjectURL(blob);
      objectUrlRef.current = objectUrl;
      setVideoUrl(objectUrl);
    } catch (err: any) {
      setVideoError(err?.message || 'Không mở được video.');
    } finally {
      setVideoLoading(false);
    }
  }, [idToken, releaseVideoUrl]);

  const handleClosePreview = useCallback(() => {
    setPreviewJobId(null);
    setVideoError('');
    releaseVideoUrl();
  }, [releaseVideoUrl]);

  const handleAction = useCallback(async (job: VideoJobItem, action: 'approve' | 'reject' | 'rerender') => {
    setActionId(`${action}-${job.id}`);
    try {
      const updated = action === 'approve'
        ? await videoService.approveJob(idToken, job.id)
        : action === 'reject'
          ? await videoService.rejectJob(idToken, job.id)
          : await videoService.rerenderJob(idToken, job.id);
      replaceJob(updated);
      if (action === 'approve') showNotice('ok', `Đã duyệt video «${job.title}».`);
      else if (action === 'reject') showNotice('ok', `Đã từ chối video «${job.title}».`);
      else showNotice('ok', `Đã đưa video «${job.title}» vào hàng chờ dựng lại.`);
    } catch (err: any) {
      showNotice('error', err?.message || 'Không thực hiện được thao tác.');
    } finally {
      setActionId(null);
    }
  }, [idToken, replaceJob, showNotice]);

  const handleDownload = useCallback(async (job: VideoJobItem) => {
    setActionId(`download-${job.id}`);
    try {
      await videoService.downloadVideo(idToken, job);
      showNotice('ok', `Đã tải video «${job.title}».`);
    } catch (err: any) {
      showNotice('error', err?.message || 'Không tải được video.');
    } finally {
      setActionId(null);
    }
  }, [idToken, showNotice]);

  const previewJob = useMemo(
    () => jobs.find(job => job.id === previewJobId) || null,
    [jobs, previewJobId],
  );

  return (
    <div className="flex flex-col gap-4" data-testid="video-queue-panel">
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
          <button type="button" onClick={() => setNotice(null)} className="opacity-60 hover:opacity-100 cursor-pointer" aria-label="Đóng thông báo">
            <X className="w-4 h-4" />
          </button>
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 bg-white dark:bg-slate-800 p-4 rounded-2xl border border-slate-200 dark:border-slate-700 shadow-xs">
        <div>
          <h2 className="text-base font-bold text-slate-900 dark:text-slate-100 flex items-center gap-2">
            <Video className="w-4 h-4 text-[#0B72CE]" />
            Hàng chờ video
          </h2>
          <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
            Video do trợ lý soạn kịch bản hoặc tạo tay sẽ được dựng lần lượt từng video trên máy chủ.
            Chị xem video, bấm Duyệt/Từ chối hoặc Dựng lại — hệ thống không tự đăng.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-[11px] font-semibold text-slate-500 dark:text-slate-400">
            {jobs.length} phiếu{userName ? ` · ${userName}` : ''}
          </span>
          <button
            type="button"
            onClick={() => loadJobs(true)}
            disabled={refreshing}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-200 dark:border-slate-700 hover:bg-slate-50 dark:hover:bg-slate-700 text-xs font-bold text-slate-600 dark:text-slate-300 cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin text-[#0B72CE]' : ''}`} />
            <span>Làm mới</span>
          </button>
        </div>
      </div>

      {loading ? (
        <div className="grid h-48 place-items-center text-xs font-semibold text-slate-500">
          Đang tải hàng chờ video...
        </div>
      ) : jobs.length === 0 ? (
        <div className="p-10 rounded-2xl border border-dashed border-slate-300 dark:border-slate-700 text-center bg-white dark:bg-slate-800 text-xs text-slate-500 dark:text-slate-400 flex flex-col items-center gap-2">
          <Sparkles className="w-5 h-5 text-[#0B72CE]" />
          <p>Chưa có phiếu video nào.</p>
          <p>Vào tab Trợ lý và nhắn «làm video về ...» để trợ lý soạn kịch bản và tạo phiếu khi chị đồng ý.</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-4">
          {jobs.map(job => {
            const active = isActiveStatus(job.status);
            const busyApprove = actionId === `approve-${job.id}`;
            const busyReject = actionId === `reject-${job.id}`;
            const busyRerender = actionId === `rerender-${job.id}`;
            const busyDownload = actionId === `download-${job.id}`;
            return (
              <article
                key={job.id}
                data-testid={`video-job-${job.id}`}
                className="bg-white dark:bg-slate-800 rounded-2xl border border-slate-200 dark:border-slate-700 p-4 shadow-xs flex flex-col gap-3"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <h3 className="text-sm font-bold text-slate-900 dark:text-slate-100 line-clamp-2 break-words">
                      {job.title || `Video #${job.id}`}
                    </h3>
                    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                      <span className="inline-flex items-center gap-1">
                        <User className="w-3 h-3" />
                        {job.creatorName || job.creatorEmail || 'Không rõ'}
                      </span>
                      {job.createdAt && (
                        <span className="inline-flex items-center gap-1">
                          <Clock className="w-3 h-3" />
                          {formatDateTime(job.createdAt)}
                        </span>
                      )}
                    </div>
                  </div>
                  <span className={`shrink-0 text-[10px] font-bold px-2 py-0.5 rounded-full ${STATUS_STYLE[job.status] || STATUS_STYLE.queued}`}>
                    {job.statusDisplay || STATUS_LABEL[job.status] || job.status}
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-1.5 text-[10px]">
                  <span className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300 font-semibold">
                    {job.source === 'assistant' ? 'Chat trợ lý' : (job.sourceDisplay || 'Tạo tay')}
                  </span>
                  <span className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-600 dark:bg-slate-700 dark:text-slate-300 font-mono">
                    #{job.id}
                  </span>
                </div>

                {active && (
                  <div>
                    <div className="flex items-center justify-between text-[11px] font-semibold text-slate-600 dark:text-slate-300">
                      <span>{job.status === 'queued' ? 'Đang chờ tới lượt dựng' : 'Đang dựng video...'}</span>
                      <span>{job.progress}%</span>
                    </div>
                    <div className="mt-1 h-2 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700">
                      <div
                        className={`h-full rounded-full transition-all ${job.status === 'rendering' ? 'bg-[#0B72CE]' : 'bg-slate-400'}`}
                        style={{ width: `${Math.max(job.progress, job.status === 'rendering' ? 5 : 0)}%` }}
                      />
                    </div>
                  </div>
                )}

                {job.status === 'failed' && job.errorMessage && (
                  <div className="rounded-xl border border-rose-200 dark:border-rose-900 bg-rose-50 dark:bg-rose-950/40 px-3 py-2 text-[11px] text-rose-700 dark:text-rose-300 font-medium break-words">
                    {job.errorMessage}
                  </div>
                )}

                {job.hasVideo && !active && (
                  <button
                    type="button"
                    onClick={() => handleOpenVideo(job)}
                    className="group relative w-full overflow-hidden rounded-xl bg-slate-900 text-white aspect-video flex items-center justify-center cursor-pointer"
                    aria-label={`Xem video ${job.title}`}
                  >
                    <Play className="w-9 h-9 text-white/90 group-hover:scale-110 transition" />
                    <span className="absolute bottom-2 left-2 right-2 text-left text-[11px] font-semibold text-white/90 truncate">
                      Mở xem video
                    </span>
                  </button>
                )}

                {!active && (
                  <div className="flex flex-wrap items-center gap-2 pt-1">
                    {job.hasVideo && (
                      <>
                        <button
                          type="button"
                          onClick={() => handleOpenVideo(job)}
                          className="inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[40px] text-xs font-bold rounded-xl bg-slate-100 hover:bg-slate-200 dark:bg-slate-700 dark:hover:bg-slate-600 text-slate-700 dark:text-slate-200 cursor-pointer"
                        >
                          <Play className="w-3.5 h-3.5" />
                          <span>Xem video</span>
                        </button>
                        <button
                          type="button"
                          disabled={busyDownload}
                          onClick={() => handleDownload(job)}
                          className="inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[40px] text-xs font-bold rounded-xl border border-slate-200 dark:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 cursor-pointer disabled:opacity-50"
                        >
                          {busyDownload ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Download className="w-3.5 h-3.5" />}
                          <span>Tải về</span>
                        </button>
                      </>
                    )}
                    {job.status === 'done' && (
                      <>
                        <button
                          type="button"
                          disabled={busyApprove}
                          onClick={() => handleAction(job, 'approve')}
                          className="inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[40px] text-xs font-bold rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white cursor-pointer disabled:opacity-50"
                        >
                          {busyApprove ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
                          <span>Duyệt</span>
                        </button>
                        <button
                          type="button"
                          disabled={busyReject}
                          onClick={() => handleAction(job, 'reject')}
                          className="inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[40px] text-xs font-bold rounded-xl border border-rose-200 dark:border-rose-900 text-rose-700 dark:text-rose-300 hover:bg-rose-50 dark:hover:bg-rose-950/40 cursor-pointer disabled:opacity-50"
                        >
                          {busyReject ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <XCircle className="w-3.5 h-3.5" />}
                          <span>Từ chối</span>
                        </button>
                      </>
                    )}
                    <button
                      type="button"
                      disabled={busyRerender}
                      onClick={() => handleAction(job, 'rerender')}
                      className="inline-flex items-center justify-center gap-1.5 px-3 py-2 min-h-[40px] text-xs font-bold rounded-xl border border-slate-200 dark:border-slate-600 hover:bg-slate-50 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 cursor-pointer disabled:opacity-50"
                    >
                      {busyRerender ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <RotateCw className="w-3.5 h-3.5" />}
                      <span>Dựng lại</span>
                    </button>
                  </div>
                )}
              </article>
            );
          })}
        </div>
      )}

      {previewJob && (
        <div
          className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-slate-950/70 p-3 sm:p-6"
          role="dialog"
          aria-modal="true"
          aria-label={`Xem video ${previewJob.title}`}
          onClick={handleClosePreview}
        >
          <div
            className="w-full max-w-sm sm:max-w-md bg-slate-900 rounded-3xl overflow-hidden shadow-2xl border border-slate-700"
            onClick={event => event.stopPropagation()}
          >
            <div className="flex items-center justify-between gap-2 px-4 py-3">
              <div className="min-w-0">
                <h3 className="text-sm font-bold text-white truncate">{previewJob.title || `Video #${previewJob.id}`}</h3>
                <p className="text-[11px] text-slate-400">
                  {previewJob.statusDisplay || STATUS_LABEL[previewJob.status] || previewJob.status}
                </p>
              </div>
              <button
                type="button"
                onClick={handleClosePreview}
                className="p-2 rounded-xl text-slate-300 hover:bg-slate-800 cursor-pointer"
                aria-label="Đóng xem video"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="bg-black aspect-[9/16] max-h-[70dvh] w-full flex items-center justify-center">
              {videoLoading ? (
                <div className="flex flex-col items-center gap-2 text-xs font-semibold text-slate-300">
                  <Loader2 className="w-5 h-5 animate-spin" />
                  <span>Đang tải video...</span>
                </div>
              ) : videoError ? (
                <div className="px-4 text-center text-xs font-semibold text-rose-300">{videoError}</div>
              ) : videoUrl ? (
                <video
                  src={videoUrl}
                  controls
                  playsInline
                  autoPlay
                  className="w-full h-full object-contain"
                />
              ) : null}
            </div>
            <div className="flex flex-wrap items-center gap-2 p-3">
              {previewJob.hasVideo && (
                <button
                  type="button"
                  disabled={actionId === `download-${previewJob.id}`}
                  onClick={() => handleDownload(previewJob)}
                  className="inline-flex flex-1 items-center justify-center gap-1.5 px-3 py-2 min-h-[40px] text-xs font-bold rounded-xl bg-slate-800 hover:bg-slate-700 text-white cursor-pointer disabled:opacity-50"
                >
                  <Download className="w-3.5 h-3.5" />
                  <span>Tải về</span>
                </button>
              )}
              {previewJob.status === 'done' && (
                <>
                  <button
                    type="button"
                    disabled={actionId === `approve-${previewJob.id}`}
                    onClick={() => handleAction(previewJob, 'approve')}
                    className="inline-flex flex-1 items-center justify-center gap-1.5 px-3 py-2 min-h-[40px] text-xs font-bold rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white cursor-pointer disabled:opacity-50"
                  >
                    <CheckCircle2 className="w-3.5 h-3.5" />
                    <span>Duyệt</span>
                  </button>
                  <button
                    type="button"
                    disabled={actionId === `reject-${previewJob.id}`}
                    onClick={() => handleAction(previewJob, 'reject')}
                    className="inline-flex flex-1 items-center justify-center gap-1.5 px-3 py-2 min-h-[40px] text-xs font-bold rounded-xl border border-rose-400/60 text-rose-300 hover:bg-rose-950/50 cursor-pointer disabled:opacity-50"
                  >
                    <XCircle className="w-3.5 h-3.5" />
                    <span>Từ chối</span>
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
