"""python manage.py run_video_worker

Lượt chạy một lần: lấy phiếu video queued cũ nhất, dựng bằng pipeline sẵn có
(qua khóa render_lock), cập nhật trạng thái. Dùng với systemd timer mỗi phút
(xem docs/VIDEO_HANG_CHO.md); không chạy thường trực.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand

from video_studio.models import VideoJob
from video_studio.worker import process_next_job


class Command(BaseCommand):
    help = "Dựng phiếu video queued cũ nhất trong hàng chờ (gọi định kỳ bằng systemd timer)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--timeout",
            type=int,
            default=None,
            help="Thời gian tối đa (giây) cho một video (mặc định theo pipeline).",
        )

    def handle(self, *args, **options):
        timeout = options.get("timeout")
        job = process_next_job(timeout=timeout)
        if job is None:
            self.stdout.write("Không có phiếu video nào đang chờ dựng.")
            return
        if job.status == VideoJob.STATUS_DONE:
            self.stdout.write(f"Đã dựng video #{job.id} — {job.title}.")
        else:
            self.stderr.write(f"Phiếu video #{job.id} chưa dựng được: {job.error_message}")
