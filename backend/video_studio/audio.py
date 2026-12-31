"""Tầng 2 — giọng đọc (Piper offline, dự phòng edge-tts), đo thời lượng thật và dựng timeline."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import wave
from typing import Any, Callable, Dict, List, Optional

from . import runtime
from .script import DEFAULT_VOICE, VideoScript, duration_warnings

AUDIO_SAMPLE_RATE = 24000
TTS_ENV = "VIDEO_TTS"
PIPER_VOICE_PATH_ENV = "PIPER_VOICE_PATH"
DEFAULT_PIPER_VOICE_PATH = (
    "/home/workspace/ft-workspace-data/piper/vi_VN-vais1000-medium.onnx"
)
TTS_BACKENDS = ("auto", "piper", "edge")
# Nhạc nền luôn thấp hơn lời đọc 22 dB (yêu cầu ≥ 20 dB); đo mức RMS thật của
# hai tệp rồi đặt volume cho vừa khít, không đủ đo được thì dùng -22 dB.
MUSIC_BELOW_VOICE_DB = 22
FINAL_TAIL_SECONDS = 0.6


class AudioError(RuntimeError):
    """Lỗi tạo giọng đọc / ghép âm thanh."""


def tts_backend_setting() -> str:
    """Chế độ chọn giọng đọc theo env VIDEO_TTS: auto (mặc định), piper hoặc edge."""
    raw = os.environ.get(TTS_ENV, "auto")
    value = (raw or "auto").strip().lower() or "auto"
    if value not in TTS_BACKENDS:
        raise AudioError(
            f"Giá trị VIDEO_TTS={raw!r} không hợp lệ; chọn piper, edge hoặc auto."
        )
    return value


def piper_voice_path() -> str:
    """Đường dẫn file model Piper (.onnx), đổi được bằng PIPER_VOICE_PATH."""
    raw = os.environ.get(PIPER_VOICE_PATH_ENV)
    if raw is not None and raw.strip():
        return raw.strip()
    return DEFAULT_PIPER_VOICE_PATH


def piper_model_available(path: Optional[str] = None) -> bool:
    """Có đủ file model .onnx và file cấu hình .onnx.json trên đĩa hay không."""
    model_path = path or piper_voice_path()
    config_path = f"{model_path}.json"
    return (
        bool(model_path)
        and os.path.isfile(model_path)
        and os.path.getsize(model_path) > 0
        and os.path.isfile(config_path)
        and os.path.getsize(config_path) > 0
    )


def resolve_tts_backend(voice: Optional[str] = None) -> str:
    """Backend sẽ dùng ngay bây giờ: 'piper' hoặc 'edge'.

    auto/piper dùng Piper khi có model; thiếu model thì rơi sang edge-tts.
    """
    del voice  # Piper dùng giọng của model, không dùng tên giọng edge-tts.
    setting = tts_backend_setting()
    if setting == "edge":
        return "edge"
    if piper_model_available():
        return "piper"
    return "edge"


def _synthesize_piper(
    text: str,
    out_path: str,
    *,
    timeout: Optional[float] = None,
) -> None:
    """Tạo tệp wav cho một cảnh bằng Piper (import trễ để test không cần model/gói)."""
    if timeout is not None and timeout <= 0:
        raise AudioError(
            f"Piper quá thời gian cho phép ({float(timeout):.0f}s) khi tạo giọng đọc."
        )
    try:
        from piper import PiperVoice
    except ImportError as exc:
        raise AudioError(
            "Chưa cài piper-tts trong venv (pip install -r requirements.txt)."
        ) from exc
    model_path = piper_voice_path()
    config_path = f"{model_path}.json"
    try:
        voice = PiperVoice.load(model_path, config_path=config_path)
        with wave.open(out_path, "wb") as wav_file:
            if hasattr(voice, "synthesize_wav"):
                voice.synthesize_wav(text, wav_file)
            else:
                voice.synthesize(text, wav_file)
    except AudioError:
        raise
    except Exception as exc:
        raise AudioError(f"Piper lỗi khi tạo giọng đọc: {exc}") from exc
    if not os.path.isfile(out_path) or os.path.getsize(out_path) == 0:
        raise AudioError("Piper không tạo được tệp âm thanh.")


def _synthesize_edge(
    text: str,
    voice: str,
    out_path: str,
    *,
    timeout: Optional[float] = None,
) -> None:
    """Tạo tệp mp3 cho một cảnh bằng edge-tts (import trễ để test không cần mạng/gói)."""
    try:
        import edge_tts
    except ImportError as exc:
        raise AudioError(
            "Chưa cài edge-tts trong venv (pip install -r requirements.txt)."
        ) from exc

    async def _save() -> None:
        communicate = edge_tts.Communicate(text, voice, rate="+0%", pitch="-2Hz")
        await communicate.save(out_path)

    async def _save_limited() -> None:
        if timeout is not None:
            await asyncio.wait_for(_save(), timeout=max(0.01, float(timeout)))
        else:
            await _save()

    try:
        asyncio.run(_save_limited())
    except AudioError:
        raise
    except (asyncio.TimeoutError, TimeoutError) as exc:
        raise AudioError(
            f"edge-tts quá thời gian cho phép ({float(timeout or 0):.0f}s) khi tạo giọng đọc."
        ) from exc
    except Exception as exc:  # mạng lỗi, giọng sai...
        raise AudioError(f"edge-tts lỗi khi tạo giọng đọc: {exc}") from exc
    if not os.path.isfile(out_path) or os.path.getsize(out_path) == 0:
        raise AudioError("edge-tts không tạo được tệp âm thanh.")


def synthesize_scene(
    text: str,
    voice: str,
    out_path: str,
    *,
    timeout: Optional[float] = None,
) -> None:
    """Tạo tệp âm thanh cho một cảnh.

    Thứ tự: Piper (nếu có model) → edge-tts dự phòng → AudioError tiếng Việt rõ.
    Chọn bằng env VIDEO_TTS=piper|edge|auto (mặc định auto).
    `timeout` (giây) là thời gian còn lại của deadline chung.
    """
    setting = tts_backend_setting()
    if setting == "edge":
        _synthesize_edge(text, voice, out_path, timeout=timeout)
        return

    errors: List[str] = []
    if piper_model_available():
        try:
            _synthesize_piper(text, out_path, timeout=timeout)
            return
        except AudioError as exc:
            errors.append(str(exc))
    elif setting == "piper":
        errors.append(f"Thiếu model Piper tại {piper_voice_path()} (cần .onnx và .onnx.json).")

    try:
        _synthesize_edge(text, voice, out_path, timeout=timeout)
        return
    except AudioError as exc:
        errors.append(str(exc))

    detail = " | ".join(errors)
    raise AudioError(
        "Không tạo được giọng đọc (Piper và edge-tts đều không dùng được): "
        f"{detail}"
    )


def measure_audio_duration(path: str, *, timeout: Optional[float] = None) -> float:
    """Đo thời lượng thật của tệp âm thanh (giây)."""
    if not os.path.isfile(path):
        raise AudioError(f"Không tìm thấy tệp âm thanh: {path}")
    if path.lower().endswith(".wav"):
        try:
            with wave.open(path, "rb") as handle:
                frames = handle.getnframes()
                rate = handle.getframerate()
                if rate:
                    return frames / float(rate)
        except (wave.Error, OSError):
            pass
    try:
        return runtime.probe_duration(path, timeout=timeout if timeout else 60)
    except Exception as exc:
        raise AudioError(f"Không đo được thời lượng {os.path.basename(path)}: {exc}") from exc


def compute_timeline(script: VideoScript, audio_durations: List[float]) -> Dict[str, Any]:
    """Tính mốc thời gian từ thời lượng giọng đọc thật.

    Cảnh kéo dài `max(duration kịch bản, giọng đọc + khoảng nghỉ)`; phần dư là
    khoảng lặng nối sau giọng đọc để cảnh không bị cắt lời.
    """
    if len(audio_durations) != len(script.scenes):
        raise AudioError("Số thời lượng âm thanh không khớp số cảnh.")
    timeline_scenes: List[Dict[str, Any]] = []
    cursor = 0.0
    last = len(script.scenes) - 1
    for position, (scene, voice_duration) in enumerate(zip(script.scenes, audio_durations)):
        if voice_duration <= 0:
            raise AudioError(f"Cảnh {scene.index}: thời lượng giọng đọc phải lớn hơn 0.")
        min_pause = scene.pause_after if position < last else max(scene.pause_after, FINAL_TAIL_SECONDS)
        scene_duration = max(scene.minimum_duration, voice_duration + min_pause)
        start = round(cursor, 3)
        voice_end = round(cursor + voice_duration, 3)
        end = round(cursor + scene_duration, 3)
        pad_seconds = max(0.0, scene_duration - voice_duration)
        timeline_scenes.append(
            {
                "index": scene.index,
                "text": scene.text,
                "subtitle": scene.subtitle,
                "image": scene.image,
                "start": start,
                "voice_start": start,
                "voice_end": voice_end,
                "end": end,
                "duration": round(end - start, 3),
                "voice_duration": round(voice_duration, 3),
                "pad_seconds": round(pad_seconds, 3),
            }
        )
        cursor += scene_duration
    total = round(cursor, 3)
    return {
        "title": script.title,
        "aspect_ratio": script.aspect_ratio,
        "width": script.width,
        "height": script.height,
        "fps": script.fps,
        "voice": script.voice,
        "total_duration": total,
        "scenes": timeline_scenes,
        "warnings": duration_warnings(total, script.aspect_ratio),
    }


def build_voice_filter(pad_seconds: List[float]) -> str:
    """Chuỗi filter_complex: mỗi đầu vào được resample 24k mono, pad lặng sau, rồi concat."""
    parts: List[str] = []
    labels: List[str] = []
    for position, pad in enumerate(pad_seconds):
        chain = (
            f"[{position}:a]aresample={AUDIO_SAMPLE_RATE},"
            f"aformat=sample_fmts=fltp:channel_layouts=mono"
        )
        pad_samples = int(round(max(0.0, pad) * AUDIO_SAMPLE_RATE))
        if pad_samples > 0:
            # Dùng pad_len (mẫu) thay pad_dur để chạy được cả ffmpeg cũ.
            chain += f",apad=pad_len={pad_samples}"
        chain += f"[s{position}]"
        parts.append(chain)
        labels.append(f"[s{position}]")
    parts.append("".join(labels) + f"concat=n={len(pad_seconds)}:v=0:a=1[voice]")
    return ";".join(parts)


def build_music_mix_filter(total_duration: float, gain_db: float = -MUSIC_BELOW_VOICE_DB) -> str:
    """Filter trộn nhạc nền thấp hơn lời đọc ≥20 dB.

    `gain_db` là mức hạ nhạc nền so với lời đọc (mặc định -22 dB; khi đo được
    mức RMS thật thì truyền gain chính xác để chênh đúng 22 dB). amix mặc định
    chia đều cho 2 luồng nên `volume=2` bù lại mức lời đọc.
    """
    return (
        "[0:a]anull[v];"
        f"[1:a]volume={gain_db:.2f}dB,atrim=0:{total_duration:.3f},asetpts=N/SR/TB[m];"
        "[v][m]amix=inputs=2:duration=first,volume=2[aout]"
    )


def measure_mean_volume(
    path: str,
    *,
    ffmpeg_path: Optional[str] = None,
    max_duration: Optional[float] = None,
    timeout: int = 60,
) -> Optional[float]:
    """Đo mức âm trung bình (dB RMS) của tệp bằng ffmpeg volumedetect; None nếu không đo được."""
    ffmpeg = ffmpeg_path or runtime.find_ffmpeg()
    if not ffmpeg:
        return None
    cmd = [ffmpeg, "-hide_banner", "-nostats", "-i", path]
    if max_duration and max_duration > 0:
        cmd.extend(["-t", f"{max_duration:.3f}"])
    cmd.extend(["-af", "volumedetect", "-f", "null", "-"])
    try:
        result = runtime.run_media_command(cmd, timeout=timeout)
    except Exception:
        return None
    output = f"{getattr(result, 'stderr', '') or ''}\n{getattr(result, 'stdout', '') or ''}"
    match = re.search(r"mean_volume:\s*(-?[0-9.]+)\s*dB", output)
    if not match:
        return None
    try:
        return float(match.group(1))
    except ValueError:
        return None


def _check_deadline(deadline: Optional[float], label: str = "dựng video") -> Optional[float]:
    """Trả thời gian còn lại (giây) hoặc None nếu không có deadline chung."""
    if deadline is None:
        return None
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise AudioError(f"Hết thời gian dựng video khi {label} (quá giới hạn cho phép).")
    return remaining


def _remaining_timeout(
    deadline: Optional[float],
    max_timeout: float,
    label: str,
) -> float:
    """Ghép timeout của một lệnh với deadline chung: không bao giờ vượt thời gian còn lại."""
    remaining = _check_deadline(deadline, label)
    if remaining is None:
        return max_timeout
    return max(1.0, min(float(max_timeout), remaining))


def build_audio_and_timeline(
    script: VideoScript,
    work_dir: str,
    *,
    synthesize_scene: Optional[Callable[[str, str, str], None]] = None,
    measure_duration: Optional[Callable[[str], float]] = None,
    run_command: Optional[Callable[..., Any]] = None,
    measure_level: Optional[Callable[[str, Optional[float]], Optional[float]]] = None,
    ffmpeg_path: Optional[str] = None,
    timeout: int = runtime.DEFAULT_TIMEOUT_SECONDS,
    deadline: Optional[float] = None,
) -> Dict[str, Any]:
    """Tạo giọng đọc từng cảnh, đo thời lượng thật, trộn nhạc nền (nếu có) và trả timeline.

    Nếu đã tiêm `run_command` (test/mock) thì không bắt buộc máy phải có ffmpeg.
    `deadline` là mốc monotonic chung cho cả pipeline; mọi bước edge-tts/ffmpeg
    chỉ được dùng thời gian còn lại tới deadline (`timeout` là trần mỗi bước).
    """
    os.makedirs(work_dir, exist_ok=True)
    synth = synthesize_scene or _default_synthesize
    measure = measure_duration or _default_measure_duration
    runner = run_command or _default_run_command
    if ffmpeg_path:
        ffmpeg = ffmpeg_path
    elif run_command is None:
        ffmpeg = runtime.find_ffmpeg()
        if not ffmpeg:
            raise AudioError("Không tìm thấy ffmpeg. Cần cài ffmpeg trước khi dựng video.")
    else:
        # Runner tiêm vào trong test: không cần ffmpeg thật, không gọi find_ffmpeg.
        ffmpeg = "ffmpeg"

    raw_paths: List[str] = []
    durations: List[float] = []
    for position, scene in enumerate(script.scenes, start=1):
        remaining = _check_deadline(deadline, f"tạo giọng đọc cảnh {scene.index}")
        extension = ".wav" if synthesize_scene is None and resolve_tts_backend() == "piper" else ".mp3"
        raw_path = os.path.join(work_dir, f"scene_{position:02d}{extension}")
        if synthesize_scene is None:
            synth(scene.text, script.voice or DEFAULT_VOICE, raw_path, timeout=remaining)
        else:
            synth(scene.text, script.voice or DEFAULT_VOICE, raw_path)
        _check_deadline(deadline, f"tạo giọng đọc cảnh {scene.index}")
        if not os.path.isfile(raw_path):
            raise AudioError(f"Cảnh {scene.index}: không thấy tệp giọng đọc sau khi tạo.")
        if measure_duration is None:
            duration = float(
                measure(
                    raw_path,
                    timeout=_remaining_timeout(deadline, timeout, "đo thời lượng giọng đọc"),
                )
            )
        else:
            duration = float(measure(raw_path))
        if duration <= 0:
            raise AudioError(f"Cảnh {scene.index}: thời lượng giọng đọc không hợp lệ.")
        raw_paths.append(raw_path)
        durations.append(duration)
        _check_deadline(deadline, f"xử lý cảnh {scene.index}")

    timeline = compute_timeline(script, durations)
    pads = [scene["pad_seconds"] for scene in timeline["scenes"]]

    # Ghép các cảnh giọng đọc + khoảng lặng thành một luồng lời đọc.
    voice_path = os.path.join(work_dir, "voice.wav")
    voice_cmd = [ffmpeg, "-y"]
    for raw_path in raw_paths:
        voice_cmd.extend(["-i", raw_path])
    voice_cmd.extend(
        [
            "-filter_complex",
            build_voice_filter(pads),
            "-map",
            "[voice]",
            "-ar",
            str(AUDIO_SAMPLE_RATE),
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            voice_path,
        ]
    )
    _run(
        runner,
        voice_cmd,
        timeout=_remaining_timeout(deadline, timeout, "ghép lời đọc"),
        label="ghép lời đọc",
    )

    final_audio_path = voice_path
    if script.music:
        final_audio_path = os.path.join(work_dir, "final_audio.wav")
        total = timeline["total_duration"]
        gain_db = -float(MUSIC_BELOW_VOICE_DB)
        # Chỉ đo mức thật khi chạy ffmpeg thật (test tiêm run_command/measure_level thì không gọi mạng/tiến trình).
        if measure_level is not None:
            voice_level = measure_level(voice_path, total)
            music_level = measure_level(script.music, total)
            if voice_level is not None and music_level is not None:
                gain_db = (voice_level - MUSIC_BELOW_VOICE_DB) - music_level
        elif run_command is None:
            level_timeout = _remaining_timeout(deadline, timeout, "đo mức âm")
            voice_level = _default_measure_level(
                voice_path, total, ffmpeg_path=ffmpeg, timeout=level_timeout
            )
            music_level = _default_measure_level(
                script.music, total, ffmpeg_path=ffmpeg, timeout=level_timeout
            )
            if voice_level is not None and music_level is not None:
                gain_db = (voice_level - MUSIC_BELOW_VOICE_DB) - music_level
        music_cmd = [
            ffmpeg,
            "-y",
            "-i",
            voice_path,
            "-stream_loop",
            "-1",
            "-i",
            script.music,
            "-filter_complex",
            build_music_mix_filter(total, gain_db),
            "-map",
            "[aout]",
            "-t",
            f"{total:.3f}",
            "-ar",
            str(AUDIO_SAMPLE_RATE),
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            final_audio_path,
        ]
        _run(
            runner,
            music_cmd,
            timeout=_remaining_timeout(deadline, timeout, "trộn nhạc nền"),
            label="trộn nhạc nền",
        )

    timeline["audio_path"] = final_audio_path
    timeline["has_music"] = bool(script.music)
    if script.music:
        timeline["music_below_voice_db"] = MUSIC_BELOW_VOICE_DB
        timeline["music_gain_db"] = round(gain_db, 2)
    timeline_path = os.path.join(work_dir, "timeline.json")
    with open(timeline_path, "w", encoding="utf-8") as handle:
        json.dump(timeline, handle, ensure_ascii=False, indent=2)
    timeline["timeline_path"] = timeline_path
    return timeline


def _default_synthesize(
    text: str, voice: str, out_path: str, *, timeout: Optional[float] = None
) -> None:
    synthesize_scene(text, voice, out_path, timeout=timeout)


def _default_measure_duration(path: str, *, timeout: Optional[float] = None) -> float:
    return measure_audio_duration(path, timeout=timeout)


def _default_measure_level(
    path: str,
    max_duration: Optional[float],
    *,
    ffmpeg_path: Optional[str] = None,
    timeout: Optional[float] = None,
) -> Optional[float]:
    return measure_mean_volume(
        path, ffmpeg_path=ffmpeg_path, max_duration=max_duration, timeout=timeout or 60
    )


def _default_run_command(cmd: List[str], *, timeout: int, label: str = "") -> Any:
    try:
        result = runtime.run_media_command(cmd, timeout=timeout)
    except FileNotFoundError as exc:
        raise AudioError(f"Không chạy được ffmpeg ({label}): {exc}") from exc
    except Exception as exc:
        raise AudioError(f"ffmpeg lỗi khi {label}: {exc}") from exc
    if getattr(result, "returncode", 0) != 0:
        raise AudioError(
            f"ffmpeg lỗi khi {label}: {str(getattr(result, 'stderr', ''))[-400:]}"
        )
    return result


def _run(runner: Callable[..., Any], cmd: List[str], *, timeout: float, label: str) -> Any:
    if runner is _default_run_command:
        return runner(cmd, timeout=timeout, label=label)
    # Runner tiêm vào trong test: thử chữ ký (cmd, timeout, label), rồi (cmd, timeout), rồi (cmd).
    try:
        return runner(cmd, timeout=timeout, label=label)
    except TypeError:
        try:
            return runner(cmd, timeout=timeout)
        except TypeError:
            return runner(cmd)
