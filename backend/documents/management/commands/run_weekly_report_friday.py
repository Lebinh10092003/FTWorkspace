from django.core.management.base import BaseCommand, CommandError

from documents.weekly_report_drive import (
    _drive_service,
    archive_week_reports,
    autosave_weekly_reports,
    parent_folder_id,
    prepare_weekly_reports,
    visible_week_folders,
)


class Command(BaseCommand):
    help = (
        "Lượt báo cáo tuần 17:00 thứ Sáu (tuần báo cáo thứ Bảy–thứ Sáu): tạo sẵn bản nháp từ Lịch công tác, "
        "gửi AI viết lại và nhắc từng người bằng popup trong Workspace. KHÔNG tự lưu lên Drive; người dùng bấm nút."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--check",
            action="store_true",
            help="Chỉ kiểm tra tài khoản dịch vụ có thấy các thư mục TUAN trên Drive không; không ghi gì.",
        )
        parser.add_argument(
            "--autosave",
            action="store_true",
            help="Lượt 17:15: tự lưu lên Drive bản chưa ai duyệt/lưu (bản AI viết lại).",
        )
        parser.add_argument(
            "--week",
            type=int,
            help="Chỉ lưu lại lên Drive các báo cáo đã có của tuần này (không làm mới bản nháp, không gọi AI).",
        )

    def handle(self, *args, **options):
        if options.get("check"):
            try:
                folders = visible_week_folders(_drive_service(), parent_folder_id())
            except Exception as exc:
                raise CommandError(str(exc)) from exc
            weeks = ", ".join(str(week) for week in sorted(folders))
            self.stdout.write(self.style.SUCCESS(f"Thấy {len(folders)} thư mục tuần: {weeks}."))
            return
        try:
            if options.get("autosave"):
                result = autosave_weekly_reports()
                result["aiQueued"] = 0
            elif options.get("week"):
                result = archive_week_reports(options["week"])
                result["week"] = options["week"]
                result["aiQueued"] = 0
            else:
                result = prepare_weekly_reports()
                self.stdout.write(
                    f"Tuần {result['week']} ({result['weekStart']}): {result['reports']} bản nháp, "
                    f"gửi AI {result['aiQueued']}, nhắc {result['notified']} người."
                )
                return
        except Exception as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(
            f"Tuần {result['week']}: lưu {len(result['saved'])}, bỏ qua {len(result['skipped'])}, "
            f"lỗi {len(result['failed'])}, gửi AI {result['aiQueued']}."
        )
        for row in result["saved"]:
            self.stdout.write(f"  [Đã lưu] {row['employee']}: {row['file']}")
        for row in result["skipped"]:
            self.stdout.write(f"  [Bỏ qua] {row['employee']}: {row['reason']}")
        for row in result["failed"]:
            self.stdout.write(self.style.ERROR(f"  [Lỗi] {row['employee']}: {row['error']}"))
