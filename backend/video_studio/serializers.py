"""Chuyển VideoJob thành JSON cho API (không bao giờ trả kịch bản/đường dẫn thô)."""

from __future__ import annotations

from typing import Any, Dict, Optional

from .models import VideoJob


def video_available(job: VideoJob) -> bool:
    """Video có tệp để xem/tải không (chỉ trạng thái đã dựng xong)."""
    return bool(
        job.output_path
        and job.status
        in {
            VideoJob.STATUS_DONE,
            VideoJob.STATUS_APPROVED,
            VideoJob.STATUS_REJECTED,
        }
    )


def serialize_video_job(job: VideoJob) -> Dict[str, Any]:
    creator = getattr(job, "created_by", None)
    reviewer = getattr(job, "reviewed_by", None)
    has_video = video_available(job)
    base = f"/api/video-studio/jobs/{job.id}"
    return {
        "id": job.id,
        "title": job.title,
        "status": job.status,
        "statusDisplay": job.get_status_display(),
        "progress": int(job.progress or 0),
        "source": job.source,
        "sourceDisplay": job.get_source_display(),
        "creatorEmail": creator.email if creator else "",
        "creatorName": (creator.name or creator.email) if creator else "",
        "errorMessage": job.error_message or "",
        "hasVideo": has_video,
        "videoUrl": f"{base}/stream/" if has_video else None,
        "downloadUrl": f"{base}/download/" if has_video else None,
        "reviewedByEmail": reviewer.email if reviewer else None,
        "reviewedAt": job.reviewed_at.isoformat() if job.reviewed_at else None,
        "startedAt": job.started_at.isoformat() if job.started_at else None,
        "finishedAt": job.finished_at.isoformat() if job.finished_at else None,
        "createdAt": job.created_at.isoformat(),
        "updatedAt": job.updated_at.isoformat(),
    }


def serialize_video_job_brief(job: Optional[VideoJob]) -> Optional[Dict[str, Any]]:
    """Bản gọn để ghép vào phản hồi chat của trợ lý."""
    if job is None:
        return None
    data = serialize_video_job(job)
    return {
        "id": data["id"],
        "title": data["title"],
        "status": data["status"],
        "statusDisplay": data["statusDisplay"],
        "progress": data["progress"],
        "source": data["source"],
        "errorMessage": data["errorMessage"],
        "hasVideo": data["hasVideo"],
        "videoUrl": data["videoUrl"],
        "downloadUrl": data["downloadUrl"],
        "createdAt": data["createdAt"],
    }
