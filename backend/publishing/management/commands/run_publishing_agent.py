"""Một lượt chạy trợ lý truyền thông nền: lịch định kỳ đến hạn + phiếu đang chờ.

Chủ dự án cài timer/systemd gọi lệnh này định kỳ (ví dụ mỗi phút hoặc 5 phút):
    python manage.py run_publishing_agent
"""

from __future__ import annotations

import json

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from publishing.coordinator import run_coordinator, run_due_schedules, process_pending_jobs


class Command(BaseCommand):
    help = "Chạy lịch định kỳ và xử lý phiếu nền của trợ lý truyền thông (gọi định kỳ bằng timer)."

    def add_arguments(self, parser):
        parser.add_argument("--now", dest="now", default="", help="Mốc thời gian ISO để chạy thử (mặc định: bây giờ).")
        parser.add_argument("--schedules-only", action="store_true", help="Chỉ chạy lịch định kỳ.")
        parser.add_argument("--jobs-only", action="store_true", help="Chỉ xử lý phiếu nền.")

    def handle(self, *args, **options):
        now = timezone.now()
        if options.get("now"):
            parsed = parse_datetime(options["now"])
            if parsed is None:
                raise CommandError("--now không đúng định dạng ISO 8601.")
            if timezone.is_naive(parsed):
                parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
            now = parsed

        if options.get("schedules_only"):
            results = run_due_schedules(now=now)
            payload = {"schedules_ran": len(results), "schedules": results, "jobs_processed": 0, "jobs": []}
        elif options.get("jobs_only"):
            results = process_pending_jobs(now=now)
            payload = {"schedules_ran": 0, "schedules": [], "jobs_processed": len(results), "jobs": results}
        else:
            payload = run_coordinator(now=now)
        self.stdout.write(json.dumps(payload, ensure_ascii=False, default=str))
