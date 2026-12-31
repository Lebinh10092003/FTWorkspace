"""Worker dựng video: mỗi lượt nhận phiếu queued cũ nhất và dựng một video.

Không chạy thường trực; `python manage.py run_video_worker` được gọi bởi systemd
timer (hướng dẫn cài timer cho root nằm trong docs/VIDEO_HANG_CHO.md).
Pipeline sẵn có tự giữ `render_lock` nên mỗi lúc chỉ một video được dựng.
"""

from __future__ import annotations

import inspect
import json
import logging
import os
import tempfile
import uuid
from datetime import datetime
from typing import Any, Callable, Dict, Optional

from django.db import transaction
from django.utils import timezone

from .models import VideoJob
from .pipeline import render_video
from .storage import delete_video_file, job_output_paths

logger = logging.getLogger(__name__)


def friendly_error(exc: BaseException) -> str:
    """Đổi lỗi kỹ thuật thành thông báo tiếng Việt dễ hiểu cho người dùng."""
    raw = str(exc) or exc.__class__.__name__
    lowered = raw.lower()
    if "đang có video khác dựng" in lowered or exc.__class__.__name__ == "LockTimeout":
        return "Đang có video khác được dựng. Chị bấm Dựng lại sau khi video kia xong nhé."
    if "không tìm thấy ffmpeg" in lowered or ("ffmpeg" in lowered and "không tìm thấy" in lowered):
        return "Máy chủ chưa có ffmpeg nên chưa dựng được video. Nhờ quản trị viên cài ffmpeg rồi bấm Dựng lại."
    if "edge-tts" in lowered or "giọng đọc" in lowered:
        return f"Chưa tạo được giọng đọc: {raw}"[:500]
    if "playwright" in lowered or "chrome" in lowered or "chụp cảnh" in lowered:
        return f"Chưa chụp được cảnh video (Chrome/Playwright): {raw}"[:500]
    if "kịch bản" in lowered or "script" in lowered:
        return f"Kịch bản video không hợp lệ: {raw}"[:500]
    return f"Không dựng được video: {raw}"[:500]


def claim_next_job(now: Optional[datetime] = None) -> Optional[VideoJob]:
    """Nhận phiếu queued cũ nhất; không nhận nếu đang có phiếu rendering (một video một lúc)."""
    now = now or timezone.now()
    with transaction.atomic():
        if VideoJob.objects.filter(status=VideoJob.STATUS_RENDERING).exists():
            return None
        job = (
            VideoJob.objects.select_related("created_by")
            .filter(status=VideoJob.STATUS_QUEUED)
            .order_by("created_at", "id")
            .first()
        )
        if job is None:
            return None
        claimed = VideoJob.objects.filter(pk=job.pk, status=VideoJob.STATUS_QUEUED).update(
            status=VideoJob.STATUS_RENDERING,
            progress=5,
            error_message="",
            started_at=now,
            finished_at=None,
            updated_at=now,
        )
        if not claimed:
            return None
        job.refresh_from_db()
        return job


def _accepted_kwargs(func: Callable[..., Any], values: Dict[str, Any]) -> Dict[str, Any]:
    """Chỉ truyền kwarg mà pipeline (thật hoặc giả trong test) nhận."""
    try:
        signature = inspect.signature(func)
    except (TypeError, ValueError):
        return dict(values)
    params = signature.parameters
    if any(param.kind == inspect.Parameter.VAR_KEYWORD for param in params.values()):
        return dict(values)
    return {key: value for key, value in values.items() if key in params}


def _set_progress(job_id: int, percent: int) -> None:
    value = max(5, min(99, int(percent)))
    VideoJob.objects.filter(pk=job_id, status=VideoJob.STATUS_RENDERING).update(
        progress=value,
        updated_at=timezone.now(),
    )


def process_next_job(
    *,
    timeout: Optional[int] = None,
    now: Optional[datetime] = None,
) -> Optional[VideoJob]:
    """Dựng phiếu queued cũ nhất (nếu có). Trả phiếu đã xử lý hoặc None."""
    job = claim_next_job(now=now)
    if job is None:
        return None

    relative_path, output_abs = job_output_paths(job.pk)
    last_progress = {"value": int(job.progress or 5)}

    def on_progress(percent: int) -> None:
        value = max(last_progress["value"], int(percent))
        last_progress["value"] = value
        _set_progress(job.pk, value)

    # Đặt file kịch bản ngay trong thư mục lưu video để ảnh/nhạc tương đối (nếu có)
    # được kiểm tra cùng gốc với lúc tạo phiếu; xóa sau khi dựng xong.
    script_path = output_abs.parent / f".script-job-{job.pk}-{uuid.uuid4().hex}.json"
    try:
        with open(script_path, "w", encoding="utf-8") as handle:
            json.dump(job.script or {}, handle, ensure_ascii=False)
        with tempfile.TemporaryDirectory(prefix=f"video-job-{job.pk}-") as tmp_dir:
            call_kwargs: Dict[str, Any] = {
                "work_dir": os.path.join(tmp_dir, "work"),
                "use_lock": True,
                "progress": on_progress,
            }
            if timeout is not None:
                call_kwargs["timeout"] = int(timeout)
            result = render_video(
                str(script_path),
                str(output_abs),
                **_accepted_kwargs(render_video, call_kwargs),
            )
        if not output_abs.is_file():
            raise RuntimeError("Pipeline báo xong nhưng không có tệp MP4 đầu ra.")
        VideoJob.objects.filter(pk=job.pk).update(
            status=VideoJob.STATUS_DONE,
            progress=100,
            output_path=relative_path,
            error_message="",
            finished_at=timezone.now(),
            updated_at=timezone.now(),
        )
        job.refresh_from_db()
        logger.info("Đã dựng video #%d: %s", job.pk, result.get("output_path") if isinstance(result, dict) else relative_path)
        return job
    except Exception as exc:
        logger.exception("Lỗi dựng video #%d", job.pk)
        delete_video_file(relative_path)
        VideoJob.objects.filter(pk=job.pk).update(
            status=VideoJob.STATUS_FAILED,
            progress=0,
            output_path="",
            error_message=friendly_error(exc),
            finished_at=timezone.now(),
            updated_at=timezone.now(),
        )
        job.refresh_from_db()
        return job
    finally:
        try:
            script_path.unlink(missing_ok=True)
        except OSError:
            pass
