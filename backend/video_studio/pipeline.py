"""Nối 4 tầng: kịch bản → giọng đọc/timeline → ảnh cảnh → MP4.

Toàn bộ một lần dựng nằm trong `render_lock` để mỗi lúc chỉ một video chạy.
"""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from typing import Any, Callable, Dict, Optional

from .audio import build_audio_and_timeline
from .compositor import (
    TOTAL_TIMEOUT_SECONDS,
    compose_video,
    render_lock,
)
from .renderer import render_scenes
from .script import VideoScript


def render_video(
    script_path: str,
    output_path: str,
    *,
    work_dir: Optional[str] = None,
    keep_workdir: bool = False,
    synth: Optional[Callable[[str, str, str], None]] = None,
    measure: Optional[Callable[[str], float]] = None,
    audio_run_command: Optional[Callable[..., Any]] = None,
    launcher: Optional[Callable[..., Any]] = None,
    compose_run_command: Optional[Callable[..., Any]] = None,
    ffmpeg_path: Optional[str] = None,
    use_lock: bool = True,
    lock_path: Optional[str] = None,
    lock_timeout: Optional[float] = None,
    timeout: int = TOTAL_TIMEOUT_SECONDS,
    progress: Optional[Callable[[int], None]] = None,
) -> Dict[str, Any]:
    """Dựng video từ kịch bản JSON và trả kết quả (timeline, cảnh báo, đường dẫn MP4)."""
    script = VideoScript.load_json(script_path)
    deadline = time.monotonic() + timeout
    out_dir = os.path.dirname(os.path.abspath(output_path))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    auto_work_dir = not work_dir
    if auto_work_dir:
        work_dir = tempfile.mkdtemp(prefix="ft-video-studio-")
    else:
        os.makedirs(work_dir, exist_ok=True)

    def remaining() -> float:
        return deadline - time.monotonic()

    def ensure_time() -> float:
        left = remaining()
        if left <= 0:
            raise TimeoutError(f"Dựng video quá thời gian cho phép ({timeout}s).")
        return left

    def report(percent: int) -> None:
        if progress is None:
            return
        try:
            progress(int(percent))
        except Exception:  # tiến độ chỉ để báo, không được làm hỏng lần dựng
            pass

    def _run() -> Dict[str, Any]:
        report(5)
        left = ensure_time()
        timeline = build_audio_and_timeline(
            script,
            work_dir,
            synthesize_scene=synth,
            measure_duration=measure,
            run_command=audio_run_command,
            ffmpeg_path=ffmpeg_path,
            timeout=timeout,
            deadline=deadline,
        )
        report(35)
        left = ensure_time()
        images = render_scenes(
            script,
            timeline,
            work_dir,
            launcher=launcher,
            timeout_ms=int(min(30000, max(1.0, left) * 1000)),
            deadline=deadline,
        )
        report(70)
        left = ensure_time()
        compose_video(
            timeline,
            images,
            output_path,
            ffmpeg_path=ffmpeg_path,
            run_command=compose_run_command,
            timeout=max(1, int(left)),
            use_lock=False,
        )
        report(95)
        warnings = list(timeline.get("warnings") or [])
        for warning in script.warnings:
            if "đã cắt gọn" in warning and warning not in warnings:
                warnings.append(warning)
        return {
            "output_path": os.path.abspath(output_path),
            "timeline": timeline,
            "warnings": warnings,
            "script_warnings": script.warnings,
            "work_dir": work_dir,
            "title": script.title,
            "duration": timeline["total_duration"],
            "width": timeline["width"],
            "height": timeline["height"],
            "aspect_ratio": script.aspect_ratio,
            "scenes": len(timeline["scenes"]),
        }

    try:
        if use_lock:
            wait = timeout if lock_timeout is None else lock_timeout
            with render_lock(lock_path=lock_path, timeout=wait):
                result = _run()
        else:
            result = _run()
        report(100)
        return result
    finally:
        if auto_work_dir and not keep_workdir:
            shutil.rmtree(work_dir, ignore_errors=True)
