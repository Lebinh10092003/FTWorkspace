import type { VideoJobItem, VideoStatus } from './publishingTypes';

const API_BASE = '/api/video-studio';

async function request<T>(url: string, idToken: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers || {});
  headers.set('Authorization', `Bearer ${idToken}`);
  if (!headers.has('Content-Type') && !(options.body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }
  const res = await fetch(url, { ...options, headers });
  if (res.status === 204) return {} as T;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const message = data.message || data.error || data.detail || `Yêu cầu thất bại (${res.status})`;
    throw new Error(message);
  }
  return data as T;
}

export function normalizeVideoJob(item: any): VideoJobItem {
  const status = (item.status || 'queued') as VideoStatus;
  return {
    id: Number(item.id),
    title: item.title ?? '',
    status,
    statusDisplay: item.statusDisplay ?? item.status_display ?? '',
    progress: Math.max(0, Math.min(100, Number(item.progress ?? 0))),
    source: item.source ?? 'manual',
    sourceDisplay: item.sourceDisplay ?? item.source_display ?? '',
    creatorEmail: item.creatorEmail ?? item.creator_email ?? '',
    creatorName: item.creatorName ?? item.creator_name ?? '',
    errorMessage: item.errorMessage ?? item.error_message ?? '',
    hasVideo: Boolean(item.hasVideo ?? item.has_video),
    videoUrl: item.videoUrl ?? item.video_url ?? (item.hasVideo ? `${API_BASE}/jobs/${item.id}/stream/` : null),
    downloadUrl: item.downloadUrl ?? item.download_url ?? (item.hasVideo ? `${API_BASE}/jobs/${item.id}/download/` : null),
    reviewedByEmail: item.reviewedByEmail ?? item.reviewed_by_email ?? null,
    reviewedAt: item.reviewedAt ?? item.reviewed_at ?? null,
    startedAt: item.startedAt ?? item.started_at ?? null,
    finishedAt: item.finishedAt ?? item.finished_at ?? null,
    createdAt: item.createdAt ?? item.created_at ?? '',
    updatedAt: item.updatedAt ?? item.updated_at ?? '',
  };
}

function filenameFromDisposition(header: string | null, fallback: string): string {
  if (!header) return fallback;
  const utfMatch = /filename\*=UTF-8''([^;]+)/i.exec(header);
  if (utfMatch) {
    try {
      return decodeURIComponent(utfMatch[1]);
    } catch {
      // bỏ qua, dùng fallback
    }
  }
  const match = /filename="?([^";]+)"?/i.exec(header);
  return match ? match[1] : fallback;
}

export const videoService = {
  async listJobs(idToken: string): Promise<VideoJobItem[]> {
    const data = await request<any[]>(`${API_BASE}/jobs/`, idToken);
    const list: any[] = Array.isArray(data) ? data : [];
    return list.map(normalizeVideoJob);
  },

  async getJob(idToken: string, id: number): Promise<VideoJobItem> {
    const data = await request<any>(`${API_BASE}/jobs/${id}/`, idToken);
    return normalizeVideoJob(data);
  },

  async createJob(idToken: string, payload: { title?: string; script: Record<string, any> }): Promise<VideoJobItem> {
    const data = await request<any>(`${API_BASE}/jobs/`, idToken, {
      method: 'POST',
      body: JSON.stringify(payload),
    });
    return normalizeVideoJob(data);
  },

  async approveJob(idToken: string, id: number): Promise<VideoJobItem> {
    const data = await request<any>(`${API_BASE}/jobs/${id}/approve/`, idToken, { method: 'POST' });
    return normalizeVideoJob(data);
  },

  async rejectJob(idToken: string, id: number): Promise<VideoJobItem> {
    const data = await request<any>(`${API_BASE}/jobs/${id}/reject/`, idToken, { method: 'POST' });
    return normalizeVideoJob(data);
  },

  async rerenderJob(idToken: string, id: number): Promise<VideoJobItem> {
    const data = await request<any>(`${API_BASE}/jobs/${id}/rerender/`, idToken, { method: 'POST' });
    return normalizeVideoJob(data);
  },

  async fetchVideoBlob(idToken: string, url: string): Promise<Blob> {
    const res = await fetch(url, { headers: { Authorization: `Bearer ${idToken}` } });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.error || data.message || `Không tải được video (${res.status})`);
    }
    return res.blob();
  },

  async downloadVideo(idToken: string, job: VideoJobItem): Promise<void> {
    const url = job.downloadUrl || `${API_BASE}/jobs/${job.id}/download/`;
    const res = await fetch(url, { headers: { Authorization: `Bearer ${idToken}` } });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.error || data.message || `Không tải được video (${res.status})`);
    }
    const blob = await res.blob();
    const fallbackName = `video-${job.id}.mp4`;
    const filename = filenameFromDisposition(res.headers.get('Content-Disposition'), fallbackName);
    const blobUrl = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = blobUrl;
    anchor.download = filename;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    setTimeout(() => URL.revokeObjectURL(blobUrl), 30000);
  },
};
