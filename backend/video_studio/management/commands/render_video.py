"""python manage.py render_video <kịch-bản.json> <video-ra.mp4>"""

from __future__ import annotations

import os


from django.core.management.base import BaseCommand, CommandError

from video_studio.audio import AudioError
from video_studio.compositor import CompositorError, LockTimeout
from video_studio.pipeline import render_video
from video_studio.renderer import RendererError
from video_studio.script import ScriptError


class Command(BaseCommand):
    help = "Dựng video MP4 (H.264/AAC) từ kịch bản JSON (mặc định 9:16 1080x1920)."

    def add_arguments(self, parser):
        parser.add_argument("script", help="Đường dẫn tệp kịch bản JSON.")
        parser.add_argument("output", help="Đường dẫn tệp MP4 đầu ra.")
        parser.add_argument("--workdir", default=None, help="Thư mục tạm cho âm thanh/ảnh (mặc định thư mục tạm hệ thống).")
        parser.add_argument("--keep-workdir", action="store_true", help="Giữ lại thư mục tạm sau khi dựng xong.")
        parser.add_argument("--timeout", type=int, default=600, help="Thời gian tối đa (giây), mặc định 600.")

    def handle(self, *args, **options):
        script_path = options["script"]
        output_path = options["output"]
        if not os.path.isfile(script_path):
            raise CommandError(f"Không tìm thấy tệp kịch bản: {script_path}")
        try:
            result = render_video(
                script_path,
                output_path,
                work_dir=options.get("workdir"),
                keep_workdir=bool(options.get("keep_workdir")),
                timeout=int(options.get("timeout") or 600),
            )
        except (ScriptError, AudioError, RendererError, CompositorError, LockTimeout, TimeoutError) as exc:
            raise CommandError(str(exc)) from exc
        except Exception as exc:  # lỗi môi trường khác (thiếu Chrome, ffmpeg...)
            raise CommandError(f"Không dựng được video: {exc}") from exc

        for warning in result.get("warnings") or []:
            self.stderr.write(f"CẢNH BÁO: {warning}")
        self.stdout.write(
            f"Đã dựng {result['output_path']} — {result['duration']:.1f}s, "
            f"{result['width']}x{result['height']}, {result['scenes']} cảnh."
        )
