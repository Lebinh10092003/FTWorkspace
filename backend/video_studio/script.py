"""Tầng 1 — đọc và kiểm tra kịch bản JSON dựng video dọc.

Kịch bản:
    {
      "title": "Tên video",
      "aspect_ratio": "9:16",          # mặc định; "16:9" tùy chọn
      "fps": 30,
      "voice": "vi-VN-HoaiMyNeural",
      "music": "nhac-nen.mp3",          # tùy chọn, đường dẫn tương đối theo file JSON
      "logo": "logo.png",               # tùy chọn; mặc định logo Fermat của app
      "scenes": [
        {"text": "Chữ chính", "subtitle": "Phụ đề", "image": "anh.jpg", "duration": 5}
      ]
    }

`text` là chữ chính (bắt buộc), `subtitle` là phụ đề (tùy chọn), `image` là ảnh
tùy chọn, `duration` là thời lượng tối thiểu của cảnh (giây, tùy chọn). Thời
lượng thật của cảnh do `audio.py` đo từ lời đọc; nếu lời đọc ngắn hơn `duration`
thì cảnh được giữ đủ `duration`, không bao giờ cắt lời đọc.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

APP_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(APP_DIR, "assets")
DEFAULT_LOGO = os.path.join(ASSETS_DIR, "fermat-logo.png")
DEFAULT_ASPECT_RATIO = "9:16"
DEFAULT_VOICE = "vi-VN-HoaiMyNeural"
DEFAULT_FPS = 30
REEL_MIN_SECONDS = 20.0
REEL_MAX_SECONDS = 30.0
# Ước lượng thô khi chưa có tiếng đọc thật (tiếng Việt ~ 14 ký tự/giây).
ESTIMATE_CHARS_PER_SECOND = 14.0
# Giới hạn độ dài để chữ không tràn khỏi vùng an toàn / đè logo (chữ dài hơn
# được cắt gọn ở ranh giới từ và ghi cảnh báo, không chặn kịch bản).
MAX_MAIN_TEXT_CHARS = 160
MAX_SUBTITLE_CHARS = 160

ASPECT_SIZES = {
    "9:16": (1080, 1920),
    "16:9": (1920, 1080),
}


class ScriptError(ValueError):
    """Kịch bản không hợp lệ."""


@dataclass
class Scene:
    index: int
    text: str
    subtitle: str = ""
    image: Optional[str] = None
    duration: Optional[float] = None
    pause_after: float = 0.35
    warnings: List[str] = field(default_factory=list)

    @property
    def minimum_duration(self) -> float:
        return float(self.duration or 0.0)

    @classmethod
    def from_dict(
        cls,
        data: Any,
        position: int,
        base_dir: Optional[str] = None,
    ) -> "Scene":
        label = f"Cảnh {position}"
        if not isinstance(data, dict):
            raise ScriptError(f"{label}: phải là một đối tượng JSON.")

        raw_text = data.get("text", data.get("headline"))
        if not isinstance(raw_text, str) or not raw_text.strip():
            raise ScriptError(f"{label}: thiếu 'text' (chữ chính) hoặc rỗng.")
        text = raw_text.strip()
        scene_warnings: List[str] = []
        text, text_warning = _clip_text(text, MAX_MAIN_TEXT_CHARS, "chữ chính", label)
        if text_warning:
            scene_warnings.append(text_warning)

        raw_sub = data.get("subtitle", data.get("sub", ""))
        if raw_sub is None:
            raw_sub = ""
        if not isinstance(raw_sub, str):
            raise ScriptError(f"{label}: 'subtitle' (phụ đề) phải là chuỗi.")
        subtitle = raw_sub.strip()
        if subtitle:
            subtitle, subtitle_warning = _clip_text(
                subtitle, MAX_SUBTITLE_CHARS, "phụ đề", label
            )
            if subtitle_warning:
                scene_warnings.append(subtitle_warning)

        raw_image = data.get("image")
        image: Optional[str] = None
        if raw_image is not None and str(raw_image).strip():
            if not isinstance(raw_image, str):
                raise ScriptError(f"{label}: 'image' phải là đường dẫn tệp.")
            image = _resolve_existing_file(raw_image, base_dir, f"{label}: ảnh")

        raw_duration = data.get("duration")
        duration: Optional[float] = None
        if raw_duration is not None:
            try:
                duration = float(raw_duration)
            except (TypeError, ValueError):
                raise ScriptError(f"{label}: 'duration' (thời lượng) phải là số giây.")
            if duration <= 0:
                raise ScriptError(f"{label}: 'duration' (thời lượng) phải lớn hơn 0.")
            if duration > 120:
                raise ScriptError(f"{label}: 'duration' (thời lượng) quá dài (> 120 giây).")

        raw_pause = data.get("pause_after", 0.35)
        try:
            pause_after = float(raw_pause)
        except (TypeError, ValueError):
            raise ScriptError(f"{label}: 'pause_after' phải là số giây.")
        if pause_after < 0:
            raise ScriptError(f"{label}: 'pause_after' không được âm.")

        return cls(
            index=position,
            text=text,
            subtitle=subtitle,
            image=image,
            duration=duration,
            pause_after=pause_after,
            warnings=scene_warnings,
        )

    def estimated_voice_seconds(self) -> float:
        return max(1.2, len(self.text) / ESTIMATE_CHARS_PER_SECOND)


@dataclass
class VideoScript:
    title: str
    scenes: List[Scene]
    aspect_ratio: str = DEFAULT_ASPECT_RATIO
    width: int = 1080
    height: int = 1920
    fps: int = DEFAULT_FPS
    voice: str = DEFAULT_VOICE
    music: Optional[str] = None
    logo: str = DEFAULT_LOGO
    base_dir: str = ""
    warnings: List[str] = field(default_factory=list)

    @property
    def is_reel(self) -> bool:
        return self.aspect_ratio == "9:16"

    def estimated_total_duration(self) -> float:
        total = 0.0
        for scene in self.scenes:
            voiced = scene.estimated_voice_seconds() + scene.pause_after
            total += max(scene.minimum_duration, voiced)
        return round(total, 3)

    @classmethod
    def from_dict(cls, data: Any, base_dir: Optional[str] = None) -> "VideoScript":
        if not isinstance(data, dict):
            raise ScriptError("Kịch bản phải là một đối tượng JSON.")

        base = os.path.abspath(base_dir) if base_dir else os.getcwd()

        title = data.get("title", "Video")
        if not isinstance(title, str) or not title.strip():
            title = "Video"

        aspect_ratio = str(data.get("aspect_ratio", DEFAULT_ASPECT_RATIO)).strip()
        if aspect_ratio not in ASPECT_SIZES:
            raise ScriptError(
                f"Tỉ lệ khung hình '{aspect_ratio}' không hỗ trợ; chỉ nhận 9:16 hoặc 16:9."
            )
        width, height = ASPECT_SIZES[aspect_ratio]

        raw_fps = data.get("fps", DEFAULT_FPS)
        try:
            fps = int(raw_fps)
        except (TypeError, ValueError):
            raise ScriptError("'fps' phải là số nguyên.")
        if fps < 10 or fps > 60:
            raise ScriptError("'fps' phải trong khoảng 10–60.")

        voice = data.get("voice", DEFAULT_VOICE)
        if not isinstance(voice, str) or not voice.strip():
            raise ScriptError("'voice' phải là tên giọng đọc.")
        voice = voice.strip()

        raw_scenes = data.get("scenes")
        if not isinstance(raw_scenes, list) or not raw_scenes:
            raise ScriptError("Kịch bản phải có danh sách 'scenes' không rỗng.")
        scenes = [
            Scene.from_dict(item, position, base_dir=base)
            for position, item in enumerate(raw_scenes, start=1)
        ]

        music: Optional[str] = None
        raw_music = data.get("music")
        if raw_music is not None and str(raw_music).strip():
            if not isinstance(raw_music, str):
                raise ScriptError("'music' phải là đường dẫn tệp nhạc nền.")
            music = _resolve_existing_file(raw_music, base, "nhạc nền 'music'")

        raw_logo = data.get("logo")
        if raw_logo is not None and str(raw_logo).strip():
            if not isinstance(raw_logo, str):
                raise ScriptError("'logo' phải là đường dẫn tệp ảnh.")
            logo = _resolve_existing_file(raw_logo, base, "logo")
        else:
            logo = DEFAULT_LOGO
        if not os.path.isfile(logo):
            raise ScriptError(f"Không tìm thấy logo mặc định: {logo}")

        script = cls(
            title=title.strip(),
            scenes=scenes,
            aspect_ratio=aspect_ratio,
            width=width,
            height=height,
            fps=fps,
            voice=voice,
            music=music,
            logo=logo,
            base_dir=base,
        )
        scene_warnings = [warning for scene in scenes for warning in scene.warnings]
        script.warnings = scene_warnings + duration_warnings(
            script.estimated_total_duration(), aspect_ratio
        )
        return script

    @classmethod
    def load_json(cls, file_path: str) -> "VideoScript":
        path = os.path.abspath(file_path)
        if not os.path.isfile(path):
            raise ScriptError(f"Không tìm thấy tệp kịch bản: {file_path}")
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
        except json.JSONDecodeError as exc:
            raise ScriptError(f"Kịch bản JSON lỗi cú pháp: {exc}") from exc
        except OSError as exc:
            raise ScriptError(f"Không đọc được kịch bản: {exc}") from exc
        return cls.from_dict(data, base_dir=os.path.dirname(path))


def duration_warnings(total_duration: float, aspect_ratio: str) -> List[str]:
    """Reel dọc (9:16) nên dài 20–30 giây; ngoài khoảng đó chỉ cảnh báo."""
    if aspect_ratio != "9:16":
        return []
    if total_duration < REEL_MIN_SECONDS:
        return [
            f"Video dọc dài {total_duration:.1f}s, ngắn hơn khuyến nghị "
            f"{REEL_MIN_SECONDS:.0f}–{REEL_MAX_SECONDS:.0f}s."
        ]
    if total_duration > REEL_MAX_SECONDS:
        return [
            f"Video dọc dài {total_duration:.1f}s, dài hơn khuyến nghị "
            f"{REEL_MIN_SECONDS:.0f}–{REEL_MAX_SECONDS:.0f}s."
        ]
    return []


def _clip_text(value: str, limit: int, field_label: str, label: str) -> tuple[str, Optional[str]]:
    """Cắt gọn văn bản quá dài ở ranh giới từ và trả cảnh báo (nếu có)."""
    if len(value) <= limit:
        return value, None
    cut = value[: max(1, limit - 1)].rstrip()
    if " " in cut:
        candidate = cut.rsplit(" ", 1)[0].rstrip(" ,;:-")
        if len(candidate) >= max(1, int(limit * 0.6)):
            cut = candidate
    cut = cut.rstrip(" ,;:-") + "…"
    warning = (
        f"{label}: {field_label} dài {len(value)} ký tự, vượt giới hạn {limit}; "
        f"đã cắt gọn còn {len(cut)} ký tự."
    )
    return cut, warning


def allowed_asset_dirs() -> List[str]:
    """Thư mục assets được phép tham chiếu ngoài thư mục kịch bản."""
    dirs = [ASSETS_DIR]
    extra = os.environ.get("VIDEO_STUDIO_ASSET_DIR", "")
    for part in extra.split(os.pathsep):
        if part.strip():
            dirs.append(part.strip())
    return [os.path.realpath(directory) for directory in dirs if os.path.isdir(directory)]


def _is_within(path: str, root: str) -> bool:
    try:
        return os.path.commonpath([path, root]) == root
    except ValueError:
        return False


def _resolve_existing_file(raw_path: str, base_dir: Optional[str], label: str) -> str:
    """Chỉ nhận tệp nằm trong thư mục kịch bản hoặc thư mục assets cho phép."""
    path = os.path.expanduser(raw_path)
    script_root = os.path.abspath(base_dir or os.getcwd())
    if not os.path.isabs(path):
        path = os.path.join(script_root, path)
    path = os.path.abspath(path)
    real_path = os.path.realpath(path)
    allowed_roots = [os.path.realpath(script_root)] + allowed_asset_dirs()
    if not any(_is_within(real_path, root) for root in allowed_roots):
        raise ScriptError(
            f"{label}: đường dẫn phải nằm trong thư mục kịch bản hoặc thư mục assets cho phép: {raw_path}"
        )
    if not os.path.isfile(real_path):
        raise ScriptError(f"Không tìm thấy {label}: {raw_path}")
    return real_path
