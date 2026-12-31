"""Tầng 4 — ghép ảnh cảnh + âm thanh thành MP4 H.264/AAC bằng ffmpeg.

Khóa toàn máy (flock) để mỗi lúc chỉ một video được dựng, chạy nice, giới hạn
RAM tiến trình ffmpeg (VIDEO_STUDIO_FFMPEG_MEM_MB, mặc định 1024 MB) và timeout
mặc định 10 phút.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from contextlib import contextmanager
from typing import Any, Callable, Dict, List, Optional

from . import runtime

TOTAL_TIMEOUT_SECONDS = runtime.DEFAULT_TIMEOUT_SECONDS
LOCK_FILENAME = "ft-video-studio.lock"


class CompositorError(RuntimeError):
    """Lỗi ghép video."""


class LockTimeout(CompositorError):
    """Hết thời gian chờ khóa dựng video."""


def default_lock_path() -> str:
    return os.environ.get("VIDEO_STUDIO_LOCK_FILE") or os.path.join(
        tempfile.gettempdir(), LOCK_FILENAME
    )


@contextmanager
def render_lock(
    lock_path: Optional[str] = None,
    timeout: float = TOTAL_TIMEOUT_SECONDS,
    poll: float = 0.25,
):
    """Giữ khóa độc quyền dựng video (flock). Hết `timeout` giây thì báo LockTimeout."""
    path = lock_path or default_lock_path()
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    handle = open(path, "a+", encoding="utf-8")
    deadline = time.monotonic() + max(0.0, timeout)
    acquired = False
    try:
        if os.name == "nt":
            while True:
                try:
                    handle.seek(0)
                    if handle.read(1) != "L":
                        handle.seek(0)
                        handle.truncate()
                        handle.write("L")
                        handle.flush()
                        acquired = True
                        break
                except OSError:
                    pass
                if time.monotonic() >= deadline:
                    raise LockTimeout(f"Đang có video khác dựng (khóa {path}); chờ quá {timeout}s.")
                time.sleep(min(poll, max(0.01, deadline - time.monotonic())))
        else:
            import fcntl

            while True:
                try:
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    acquired = True
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise LockTimeout(
                            f"Đang có video khác dựng (khóa {path}); chờ quá {timeout}s."
                        )
                    time.sleep(min(poll, max(0.01, deadline - time.monotonic())))
        try:
            handle.seek(0)
            handle.truncate()
            handle.write(str(os.getpid()))
            handle.flush()
        except OSError:
            pass
        yield path
    finally:
        if acquired:
            try:
                if os.name == "nt":
                    handle.seek(0)
                    handle.truncate()
                    handle.flush()
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        handle.close()


def _ffconcat_quote(path: str) -> str:
    return "'" + os.path.abspath(path).replace("'", "'\\''") + "'"


def write_concat_file(
    images: List[str],
    timeline: Dict[str, Any],
    concat_path: str,
) -> str:
    """Ghi danh sách ảnh + thời lượng mỗi cảnh cho ffmpeg concat demuxer."""
    scenes = timeline.get("scenes") or []
    if not scenes:
        raise CompositorError("Timeline không có cảnh nào.")
    if len(images) != len(scenes):
        raise CompositorError(
            f"Số ảnh ({len(images)}) không khớp số cảnh trong timeline ({len(scenes)})."
        )
    lines = ["ffconcat version 1.0"]
    last_line = None
    for image, scene in zip(images, scenes):
        if not os.path.isfile(image):
            raise CompositorError(f"Không tìm thấy ảnh cảnh: {image}")
        duration = float(scene.get("duration") or 0.0)
        if duration <= 0:
            raise CompositorError(f"Cảnh {scene.get('index')}: thời lượng không hợp lệ.")
        quote = _ffconcat_quote(image)
        lines.append(f"file {quote}")
        lines.append(f"duration {duration:.3f}")
        last_line = f"file {quote}"
    # concat demuxer bỏ duration của tệp cuối nếu không lặp lại tệp đó.
    if last_line:
        lines.append(last_line)
    with open(concat_path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    return concat_path


def build_ffmpeg_command(
    concat_path: str,
    audio_path: str,
    output_path: str,
    timeline: Dict[str, Any],
    ffmpeg_path: str,
) -> List[str]:
    width = int(timeline["width"])
    height = int(timeline["height"])
    fps = int(timeline.get("fps") or 30)
    total = float(timeline["total_duration"])
    return [
        ffmpeg_path,
        "-y",
        "-filter_threads",
        "1",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        concat_path,
        "-i",
        audio_path,
        "-vf",
        (
            f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,fps={fps}"
        ),
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "21",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-threads",
        "2",
        "-t",
        f"{total:.3f}",
        "-movflags",
        "+faststart",
        output_path,
    ]


def compose_video(
    timeline: Dict[str, Any],
    images: List[str],
    output_path: str,
    *,
    ffmpeg_path: Optional[str] = None,
    run_command: Optional[Callable[..., Any]] = None,
    timeout: int = TOTAL_TIMEOUT_SECONDS,
    nice_level: int = runtime.DEFAULT_NICE_LEVEL,
    mem_limit: Optional[int] = None,
    use_lock: bool = True,
    lock_path: Optional[str] = None,
    lock_timeout: Optional[float] = None,
) -> str:
    """Ghép ảnh các cảnh + tệp âm thanh thành MP4 H.264/AAC.

    Mặc định tự giữ `render_lock` để một lúc chỉ một video ghép xong; pipeline
    đã giữ khóa toàn phần nên truyền `use_lock=False`.
    """
    if use_lock:
        with render_lock(lock_path=lock_path, timeout=timeout if lock_timeout is None else lock_timeout):
            return _compose_video_unlocked(
                timeline, images, output_path, ffmpeg_path=ffmpeg_path,
                run_command=run_command, timeout=timeout, nice_level=nice_level, mem_limit=mem_limit,
            )
    return _compose_video_unlocked(
        timeline, images, output_path, ffmpeg_path=ffmpeg_path,
        run_command=run_command, timeout=timeout, nice_level=nice_level, mem_limit=mem_limit,
    )


def _compose_video_unlocked(
    timeline: Dict[str, Any],
    images: List[str],
    output_path: str,
    *,
    ffmpeg_path: Optional[str] = None,
    run_command: Optional[Callable[..., Any]] = None,
    timeout: int = TOTAL_TIMEOUT_SECONDS,
    nice_level: int = runtime.DEFAULT_NICE_LEVEL,
    mem_limit: Optional[int] = None,
) -> str:
    if ffmpeg_path:
        ffmpeg = ffmpeg_path
    elif run_command is None:
        ffmpeg = runtime.find_ffmpeg()
        if not ffmpeg:
            raise CompositorError("Không tìm thấy ffmpeg. Cần cài ffmpeg trước khi dựng video.")
    else:
        # Runner tiêm vào trong test/mock: không bắt buộc máy có ffmpeg.
        ffmpeg = "ffmpeg"
    audio_path = timeline.get("audio_path")
    if not audio_path or not os.path.isfile(audio_path):
        raise CompositorError(f"Không tìm thấy tệp âm thanh: {audio_path}")
    total = float(timeline.get("total_duration") or 0.0)
    if total <= 0:
        raise CompositorError("Timeline có tổng thời lượng không hợp lệ.")

    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    work_dir = os.path.dirname(os.path.abspath(images[0])) if images else out_dir
    concat_path = os.path.join(work_dir, "concat.txt")
    write_concat_file(images, timeline, concat_path)
    cmd = build_ffmpeg_command(concat_path, audio_path, output_path, timeline, ffmpeg)

    runner = run_command or _default_run_command
    try:
        result = _call_runner(
            runner,
            cmd,
            timeout=timeout,
            nice_level=nice_level,
            mem_limit=mem_limit,
        )
    except subprocess.TimeoutExpired as exc:
        _remove_output(output_path)
        raise CompositorError(f"ffmpeg quá thời gian {timeout}s, đã dừng.") from exc
    except FileNotFoundError as exc:
        _remove_output(output_path)
        raise CompositorError(f"Không chạy được ffmpeg: {exc}") from exc
    returncode = getattr(result, "returncode", 0)
    if returncode != 0:
        _remove_output(output_path)
        stderr = str(getattr(result, "stderr", "") or "")
        raise CompositorError(f"ffmpeg thất bại (mã {returncode}): {stderr[-500:]}")
    if run_command is None:
        if not os.path.isfile(output_path) or os.path.getsize(output_path) == 0:
            raise CompositorError("ffmpeg báo xong nhưng không có tệp MP4 đầu ra.")
    return output_path


def _remove_output(path: str) -> None:
    try:
        if path and os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass


def _default_run_command(
    cmd: List[str],
    *,
    timeout: int,
    nice_level: int,
    mem_limit: Optional[int],
) -> subprocess.CompletedProcess:
    return runtime.run_media_command(
        cmd, timeout=timeout, nice_level=nice_level, mem_limit=mem_limit
    )


def _call_runner(handler: Callable[..., Any], cmd: List[str], **kwargs: Any) -> Any:
    if handler is _default_run_command:
        return handler(cmd, **kwargs)
    try:
        return handler(cmd, **kwargs)
    except TypeError:
        try:
            return handler(cmd, timeout=kwargs["timeout"])
        except TypeError:
            return handler(cmd)


def probe_video_info(video_path: str, ffprobe_path: Optional[str] = None) -> Dict[str, Any]:
    """Đọc thông tin video/âm thanh đầu ra bằng ffprobe (dùng kiểm chứng/test)."""
    if not os.path.isfile(video_path):
        raise FileNotFoundError(video_path)
    ffprobe = ffprobe_path or runtime.find_ffprobe()
    if not ffprobe:
        raise CompositorError("Không tìm thấy ffprobe.")
    result = subprocess.run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,codec_name,width,height,avg_frame_rate",
            "-of",
            "json",
            video_path,
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        raise CompositorError(f"ffprobe lỗi: {result.stderr.strip()[:300]}")
    data = json.loads(result.stdout or "{}")
    info: Dict[str, Any] = {"duration": float((data.get("format") or {}).get("duration") or 0.0)}
    for stream in data.get("streams") or []:
        if stream.get("codec_type") == "video":
            info["video_codec"] = stream.get("codec_name")
            info["width"] = int(stream.get("width") or 0)
            info["height"] = int(stream.get("height") or 0)
            info["frame_rate"] = stream.get("avg_frame_rate")
        elif stream.get("codec_type") == "audio":
            info["audio_codec"] = stream.get("codec_name")
    return info
