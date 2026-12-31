"""Tầng 3 — chụp từng cảnh HTML/CSS bằng Playwright (Chrome headless).

Mỗi cảnh là một trang HTML, vùng an toàn (safe zone) chừa chỗ cho thanh UI dọc
của TikTok/Reels/Shorts, chữ lớn, font DejaVu Sans nhúng sẵn (đủ dấu tiếng Việt),
logo Fermat ở góc trên trái.
"""

from __future__ import annotations

import base64
import functools
import glob
import mimetypes
import os
import shlex
import shutil
import tempfile
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

from django.template.loader import render_to_string

from .script import APP_DIR, VideoScript

FONT_DIR = os.path.join(APP_DIR, "assets", "fonts")
FONT_REGULAR = os.path.join(FONT_DIR, "DejaVuSans.ttf")
FONT_BOLD = os.path.join(FONT_DIR, "DejaVuSans-Bold.ttf")

# Chrome headless: nice + trần RAM thật.
# RLIMIT_AS không dùng được cho Chrome: Chromium/V8 đặt trước hàng chục GB không
# gian địa chỉ ảo (đã thử 1-16 GB: Chrome sập ngay khi khởi động, 64 GB vẫn crash
# khi mở trang, ~128 GB mới chạy). Vì vậy dùng cgroup v2 của user qua
# `systemd-run --user --scope -p MemoryMax=...` (RAM thật, tính chung cho cả
# tiến trình con của Chrome). Nếu máy không có systemd user/cgroup, tự lùi về
# nice + các cờ giảm RAM: --renderer-process-limit=1, --js-flags=--max-old-space-size=256.
DEFAULT_CHROME_MEM_LIMIT_MB = 1024
DEFAULT_CHROME_NICE_LEVEL = 10
CHROME_ARGS = [
    "--no-sandbox",
    "--disable-setuid-sandbox",
    "--disable-gpu",
    "--disable-dev-shm-usage",
    "--renderer-process-limit=1",
    "--js-flags=--max-old-space-size=256",
    "--disable-extensions",
    "--disable-background-networking",
    "--disable-sync",
    "--disable-translate",
    "--disable-component-update",
    "--metrics-recording-only",
    "--no-first-run",
    "--mute-audio",
]


class RendererError(RuntimeError):
    """Lỗi chụp khung hình."""


def safe_zone(script: VideoScript) -> Dict[str, int]:
    """Vùng an toàn cho UI của nền tảng + logo (px)."""
    if script.aspect_ratio == "9:16":
        return {"top": 160, "bottom": 380, "left": 72, "right": 72, "logo_height": 64}
    return {"top": 72, "bottom": 72, "left": 96, "right": 96, "logo_height": 56}


def _font_sizes(script: VideoScript, text: str) -> Tuple[int, int, int]:
    """Cỡ chữ chính / phụ đề / khoảng cách cho điện thoại."""
    length = len(text)
    if script.aspect_ratio == "9:16":
        if length <= 60:
            main = 104
        elif length <= 120:
            main = 86
        elif length <= 200:
            main = 72
        else:
            main = 60
        return main, 44, 34
    if length <= 60:
        main = 88
    elif length <= 120:
        main = 72
    elif length <= 200:
        main = 60
    else:
        main = 50
    return main, 38, 26


@functools.lru_cache(maxsize=8)
def _data_uri(path: str) -> str:
    mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
    with open(path, "rb") as handle:
        encoded = base64.b64encode(handle.read()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def build_scene_html(script: VideoScript, scene_timeline: Dict[str, Any]) -> str:
    """Sinh HTML một cảnh từ kịch bản + mốc timeline."""
    text = str(scene_timeline.get("text") or "")
    subtitle = str(scene_timeline.get("subtitle") or "")
    image_path = scene_timeline.get("image")
    zone = safe_zone(script)
    main_size, sub_size, gap = _font_sizes(script, text)
    context = {
        "title": script.title,
        "lang": "vi",
        "width": script.width,
        "height": script.height,
        "main_text": text,
        "sub_text": subtitle,
        "image_uri": _data_uri(image_path) if image_path else "",
        "logo_uri": _data_uri(script.logo),
        "font_regular": _data_uri(FONT_REGULAR),
        "font_bold": _data_uri(FONT_BOLD),
        "safe_top": zone["top"],
        "safe_bottom": zone["bottom"],
        "safe_left": zone["left"],
        "safe_right": zone["right"],
        "logo_height": zone["logo_height"],
        "content_top": zone["top"] + zone["logo_height"] + 40,
        "main_size": main_size,
        "sub_size": sub_size,
        "text_gap": gap,
    }
    return render_to_string("scene.html", context)


def chrome_mem_limit_mb() -> int:
    raw = os.environ.get("VIDEO_STUDIO_CHROME_MEM_MB", str(DEFAULT_CHROME_MEM_LIMIT_MB))
    try:
        megabytes = int(raw)
    except ValueError:
        megabytes = DEFAULT_CHROME_MEM_LIMIT_MB
    return max(128, megabytes)


def build_chrome_wrapper(
    chrome_path: str,
    *,
    mem_limit_mb: Optional[int] = None,
    nice_level: int = DEFAULT_CHROME_NICE_LEVEL,
    use_cgroup: bool = True,
    directory: Optional[str] = None,
) -> str:
    """Tạo script bọc Chrome: chạy nice và cgroup MemoryMax (hoặc fallback nice + cờ giảm RAM)."""
    target_dir = directory or tempfile.mkdtemp(prefix="ft-chrome-")
    os.makedirs(target_dir, exist_ok=True)
    wrapper_path = os.path.join(target_dir, "chrome-wrap.sh")
    megabytes = chrome_mem_limit_mb() if mem_limit_mb is None else max(128, int(mem_limit_mb))
    nice = max(0, int(nice_level))
    chrome_quoted = shlex.quote(chrome_path)
    if use_cgroup:
        content = (
            "#!/bin/sh\n"
            "# Chrome headless: nice + trần RAM thật bằng cgroup v2 (MemoryMax).\n"
            "# RLIMIT_AS làm Chrome sập vì Chromium/V8 đặt trước không gian địa chỉ ảo rất lớn.\n"
            f"exec systemd-run --user --scope --quiet -p MemoryMax={megabytes}M "
            f"-p MemorySwapMax=0 -- nice -n {nice} {chrome_quoted} \"$@\"\n"
        )
    else:
        content = (
            "#!/bin/sh\n"
            "# Fallback khi không có cgroup: nice + cờ giảm RAM của Chrome "
            "(--renderer-process-limit=1, --js-flags=--max-old-space-size=256).\n"
            f"exec nice -n {nice} {chrome_quoted} \"$@\"\n"
        )
    with open(wrapper_path, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.chmod(wrapper_path, 0o755)
    return wrapper_path


def find_chrome() -> Optional[str]:
    env_path = os.environ.get("CHROME_PATH")
    if env_path and os.path.isfile(env_path):
        return env_path
    patterns = [
        os.path.expanduser("~/.cache/ms-playwright/chromium-*/chrome-linux*/chrome"),
        os.path.expanduser("~/.cache/ms-playwright/chromium_headless_shell-*/chrome-linux*/headless_shell"),
    ]
    candidates: List[str] = []
    for pattern in patterns:
        candidates.extend(glob.glob(pattern))
    executable = [path for path in candidates if os.path.isfile(path)]
    if executable:
        executable.sort(key=lambda path: os.path.getmtime(path), reverse=True)
        return executable[0]
    # Chrome cài sẵn của hệ điều hành (VPS Workspace có Chrome).
    for binary in ("google-chrome-stable", "google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(binary)
        if found:
            return found
    for path in ("/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser"):
        if os.path.isfile(path):
            return path
    return None


def _default_launcher(script: VideoScript, timeout_ms: int) -> Tuple[Any, Callable[[], None]]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RendererError(
            "Chưa cài Playwright trong venv (pip install -r requirements.txt && playwright install chromium)."
        ) from exc

    chrome = find_chrome()
    playwright = sync_playwright().start()
    if not chrome:
        try:
            candidate = getattr(playwright.chromium, "executable_path", None)
            if candidate and os.path.isfile(candidate):
                chrome = candidate
        except Exception:
            chrome = None

    temp_dirs: List[str] = []
    launch_args = list(CHROME_ARGS)

    def cleanup() -> None:
        for directory in temp_dirs:
            shutil.rmtree(directory, ignore_errors=True)

    def launch_wrapped(use_cgroup: bool) -> Any:
        directory = tempfile.mkdtemp(prefix="ft-chrome-")
        temp_dirs.append(directory)
        wrapper = build_chrome_wrapper(chrome, use_cgroup=use_cgroup, directory=directory)
        return playwright.chromium.launch(
            headless=True,
            executable_path=wrapper,
            args=launch_args,
        )

    try:
        if chrome:
            try:
                browser = launch_wrapped(True)
            except Exception as cgroup_exc:
                # Máy không có systemd user/cgroup: lùi về nice + cờ giảm RAM.
                try:
                    browser = launch_wrapped(False)
                except Exception as fallback_exc:
                    raise RendererError(
                        "Không mở được Chrome headless: "
                        f"cgroup lỗi ({cgroup_exc}); fallback lỗi ({fallback_exc})"
                    ) from fallback_exc
        else:
            browser = playwright.chromium.launch(headless=True, args=launch_args)
    except Exception as exc:
        cleanup()
        playwright.stop()
        if isinstance(exc, RendererError):
            raise
        raise RendererError(f"Không mở được Chrome headless: {exc}") from exc

    page = browser.new_page(
        viewport={"width": script.width, "height": script.height},
        device_scale_factor=1,
    )
    page.set_default_timeout(timeout_ms)

    def close() -> None:
        try:
            browser.close()
        finally:
            cleanup()
            playwright.stop()

    return page, close


def render_scenes(
    script: VideoScript,
    timeline: Dict[str, Any],
    out_dir: str,
    *,
    launcher: Optional[Callable[[VideoScript, int], Tuple[Any, Callable[[], None]]]] = None,
    timeout_ms: int = 30000,
    deadline: Optional[float] = None,
) -> List[str]:
    """Chụp lần lượt từng cảnh thành PNG (một trang Chrome, một cảnh một lúc)."""
    os.makedirs(out_dir, exist_ok=True)
    launch = launcher or _default_launcher
    scenes = timeline.get("scenes") or []
    if not scenes:
        raise RendererError("Timeline không có cảnh nào để chụp.")

    page, close = launch(script, timeout_ms)
    outputs: List[str] = []
    try:
        for position, scene_timeline in enumerate(scenes, start=1):
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RendererError("Hết thời gian dựng video khi chụp cảnh (quá giới hạn cho phép).")
                if hasattr(page, "set_default_timeout"):
                    try:
                        page.set_default_timeout(max(1, min(timeout_ms, int(remaining * 1000))))
                    except Exception:
                        pass
            html = build_scene_html(script, scene_timeline)
            target = os.path.join(out_dir, f"scene_{position:02d}.png")
            try:
                page.set_content(html, wait_until="load")
                page.evaluate("() => document.fonts.ready")
                page.screenshot(path=target, type="png")
            except Exception as exc:
                raise RendererError(f"Cảnh {position}: chụp khung hình lỗi: {exc}") from exc
            if not os.path.isfile(target) or os.path.getsize(target) == 0:
                raise RendererError(f"Cảnh {position}: không tạo được ảnh {target}.")
            outputs.append(target)
    finally:
        close()
    return outputs


def renderer_available() -> Tuple[bool, str]:
    """Kiểm tra nhanh môi trường có Playwright + Chrome không (cho test/log)."""
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return False, "playwright chưa cài"
    if find_chrome() is None:
        # Có thể Playwright tự có trình duyệt riêng; chỉ báo chưa chắc chắn.
        return True, "không thấy CHROME_PATH/Chromium cache, thử mặc định Playwright"
    return True, ""
