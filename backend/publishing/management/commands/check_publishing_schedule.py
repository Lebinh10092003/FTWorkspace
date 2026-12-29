"""Kiểm tra lịch đăng theo Page/Group và gửi nhắc qua notify_workspace."""

from django.core.management.base import BaseCommand
from publishing.agent import check_schedule_alerts


class Command(BaseCommand):
    help = "Quét lịch đăng Page/Group, gửi nhắc 'sắp trễ/sót' qua notify_workspace."

    def handle(self, *args, **options):
        alerts = check_schedule_alerts()
        self.stdout.write(self.style.SUCCESS(f"Đã kiểm tra lịch đăng, gửi {len(alerts)} cảnh báo."))
