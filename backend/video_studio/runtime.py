"""Tìm ffmpeg/ffprobe và chạy lệnh media có nice + giới hạn RAM + timeout."""

from __future__ import annotations

import os
import shutil
import subprocess
from typing import Callable, List, Optional

DEFAULT_TIMEOUT_SECONDS = 600  # 10 phút
DEFAULT_NICE_LEVEL = 10
DEFAULT_FFMPEG_MEM_LIMIT_MB = 0  # 0 = không đặt RLIMIT_AS (gây EAGAIN khi ffmpeg tạo luồng); trần RAM thật do systemd MemoryMax


def find_ffmpeg() -> Optional[str]:
    env_path = os.environ.get("FFMPEG_PATH")
    if env_path and os.path.isfile(env_path) and os.access(env_path, os.X_OK):
        return env_path
    found = shutil.which("ffmpeg")
    if found:
        return found
    for candidate in (
        os.path.expanduser("~/.local/bin/ffmpeg"),
        "/usr/local/bin/ffmpeg",
        "/usr/bin/ffmpeg",
    ):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def find_ffprobe(ffmpeg_path: Optional[str] = None) -> Optional[str]:
    env_path = os.environ.get("FFPROBE_PATH")
    if env_path and os.path.isfile(env_path) and os.access(env_path, os.X_OK):
        return env_path
    found = shutil.which("ffprobe")
    if found:
        return found
    ffmpeg = ffmpeg_path or find_ffmpeg()
    if ffmpeg:
        sibling = os.path.join(os.path.dirname(ffmpeg), "ffprobe")
        if os.path.isfile(sibling) and os.access(sibling, os.X_OK):
            return sibling
    for candidate in (
        os.path.expanduser("~/.local/bin/ffprobe"),
        "/usr/local/bin/ffprobe",
        "/usr/bin/ffprobe",
    ):
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def mem_limit_bytes() -> int:
    try:
        megabytes = int(os.environ.get("VIDEO_STUDIO_FFMPEG_MEM_MB", str(DEFAULT_FFMPEG_MEM_LIMIT_MB)))
    except ValueError:
        megabytes = DEFAULT_FFMPEG_MEM_LIMIT_MB
    if megabytes <= 0:
        return 0
    return max(128, megabytes) * 1024 * 1024


def make_preexec(
    nice_level: int = DEFAULT_NICE_LEVEL,
    mem_limit: Optional[int] = None,
) -> Optional[Callable[[], None]]:
    """Hàm chạy trong tiến trình con: hạ ưu tiên (nice) và giới hạn bộ nhớ ảo."""
    if os.name == "nt":
        return None
    limit = mem_limit_bytes() if mem_limit is None else mem_limit

    def _preexec() -> None:
        if nice_level:
            try:
                os.nice(nice_level)
            except OSError:
                pass
        if limit:
            try:
                import resource

                soft, hard = resource.getrlimit(resource.RLIMIT_AS)
                target = limit if hard == resource.RLIM_INFINITY else min(limit, hard)
                resource.setrlimit(resource.RLIMIT_AS, (target, hard))
            except (ImportError, ValueError, OSError):
                pass

    return _preexec


def run_media_command(
    cmd: List[str],
    *,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    nice_level: int = DEFAULT_NICE_LEVEL,
    mem_limit: Optional[int] = None,
) -> subprocess.CompletedProcess:
    """Chạy ffmpeg với nice, trần RAM và timeout (mặc định 10 phút)."""
    if cmd and os.path.basename(str(cmd[0])).startswith("ffmpeg") and "-threads" not in cmd:
        cmd = [cmd[0], "-nostdin", "-nostats", "-threads", "2", "-filter_threads", "1", *cmd[1:]]
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=timeout,
        preexec_fn=make_preexec(nice_level=nice_level, mem_limit=mem_limit),
    )


def probe_duration(
    path: str,
    ffprobe_path: Optional[str] = None,
    timeout: float = 60,
) -> float:
    """Đọc thời lượng thật (giây) bằng ffprobe."""
    ffprobe = ffprobe_path or find_ffprobe()
    if not ffprobe:
        raise RuntimeError("Không tìm thấy ffprobe để đo thời lượng âm thanh.")
    if not os.path.isfile(path):
        raise FileNotFoundError(path)
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            path,
        ],
        capture_output=True,
        text=True,
        timeout=max(1.0, float(timeout)),
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe lỗi: {result.stderr.strip()[:300]}")
    try:
        return float(result.stdout.strip())
    except ValueError as exc:
        raise RuntimeError(f"ffprobe không trả về thời lượng: {result.stdout!r}") from exc
