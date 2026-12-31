"""Lưu trữ video an toàn: mọi tệp MP4 phải nằm trong thư mục cấu hình."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from django.conf import settings


class VideoPathError(ValueError):
    """Đường dẫn video không hợp lệ hoặc nằm ngoài thư mục lưu video."""


def video_output_dir() -> Path:
    """Thư mục gốc lưu video (tạo nếu chưa có)."""
    raw = getattr(settings, "VIDEO_STUDIO_OUTPUT_DIR", "") or ""
    if not str(raw).strip():
        raise VideoPathError("Chưa cấu hình thư mục lưu video (VIDEO_STUDIO_OUTPUT_DIR).")
    root = Path(str(raw)).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def resolve_video_path(value: str) -> Path:
    """Chuyển đường dẫn tương đối/ tuyệt đối thành đường dẫn an toàn trong thư mục lưu video.

    Chặn mọi đường dẫn ra ngoài thư mục gốc, kể cả `../` và symlink trỏ ra ngoài.
    """
    raw = str(value or "").strip()
    if not raw:
        raise VideoPathError("Thiếu đường dẫn video.")
    if "\x00" in raw:
        raise VideoPathError("Đường dẫn video không hợp lệ.")
    root = video_output_dir()
    candidate = Path(raw)
    if not candidate.is_absolute():
        candidate = root / candidate
    try:
        resolved = candidate.resolve(strict=False)
    except OSError as exc:
        raise VideoPathError("Đường dẫn video không hợp lệ.") from exc
    try:
        within = os.path.commonpath([str(resolved), str(root)]) == str(root)
    except ValueError:
        within = False
    if not within or resolved == root:
        raise VideoPathError("Đường dẫn video nằm ngoài thư mục lưu video.")
    return resolved


def output_filename(job_id: int) -> str:
    return f"video-job-{int(job_id)}.mp4"


def job_output_paths(job_id: int) -> tuple[str, Path]:
    """Trả (đường dẫn tương đối lưu DB, đường dẫn tuyệt đối để ghi tệp)."""
    relative = output_filename(job_id)
    return relative, resolve_video_path(relative)


def delete_video_file(output_path: Optional[str]) -> bool:
    """Xóa tệp video nếu nằm trong thư mục lưu video; lỗi thì bỏ qua."""
    if not output_path:
        return False
    try:
        path = resolve_video_path(output_path)
    except VideoPathError:
        return False
    try:
        if path.is_file():
            path.unlink()
            return True
    except OSError:
        pass
    return False
