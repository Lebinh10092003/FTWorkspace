from datetime import date, time
from io import BytesIO
from unittest import mock
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rest_framework.authtoken.models import Token

from authentication.models import UserProfile, WorkspaceNotification
from work_schedule.models import WorkItem

from .models import WeeklyReport
from .weekly_report_docx import build_weekly_report_docx
from .weekly_reports import (
    build_schedule_reports,
    parse_weekly_report_tab,
    notify_staged_reports,
    report_generation_options,
    resolve_report_week_start,
    run_weekly_report_pipeline,
)


class WeeklyReportPipelineTests(TestCase):
    def setUp(self):
        self.employee = UserProfile.objects.create(
            email="phong@example.com",
            name="Mr Phong",
            role="EMPLOYEE",
            employment_status="ACTIVE",
            access_modules=[],
        )

    def _work(self, *, title, work_date, status=WorkItem.STATUS_TODO, **extra):
        return WorkItem.objects.create(
            creator=self.employee,
            executor=self.employee,
            title=title,
            work_date=work_date,
            status=status,
            **extra,
        )

    def test_builds_current_and_next_week_snapshot_from_work_schedule(self):
        self._work(
            title="Hoàn thành hồ sơ",
            work_date=date(2026, 9, 22),
            status=WorkItem.STATUS_COMPLETED,
            start_time=time(8, 30),
        )
        self._work(
            title="Chờ phản hồi khách hàng",
            work_date=date(2026, 9, 24),
            status=WorkItem.STATUS_DOING,
            progress_note="Đã gửi hồ sơ.",
        )
        self._work(title="Họp triển khai", work_date=date(2026, 9, 29))

        reports = build_schedule_reports(today=date(2026, 9, 25))

        report = next(report for report in reports if report.employee_email == self.employee.email)
        self.assertEqual((report.completed_week, report.planned_week), (39, 40))
        self.assertEqual(report.completed_items, ["Hoàn thành hồ sơ (8h30)"])
        self.assertEqual(report.difficulties, ["Chờ phản hồi khách hàng — Đã gửi hồ sơ."])
        self.assertEqual(report.planned_items, ["Họp triển khai, xong trong ngày 29/09."])
        self.assertEqual(report.completed_groups, [{"name": "Công việc", "items": ["Hoàn thành hồ sơ (8h30)"]}])
        self.assertEqual(report.planned_groups, [{"name": "Công việc", "items": ["Họp triển khai, xong trong ngày 29/09."]}])
        self.assertEqual(report.status, WeeklyReport.STATUS_SNAPSHOT)

    def test_snapshot_retry_preserves_already_published_ai_report(self):
        report = WeeklyReport.objects.create(
            report_key="39-40-phong-example-com",
            employee_email=self.employee.email,
            employee_name=self.employee.name,
            completed_week=39,
            planned_week=40,
            completed_items=["Nội dung AI đã biên tập"],
            status=WeeklyReport.STATUS_PUBLISHED,
        )
        self._work(title="Công việc lịch", work_date=date(2026, 9, 22), status=WorkItem.STATUS_COMPLETED)

        reports = build_schedule_reports(today=date(2026, 9, 25))

        matching = next(item for item in reports if item.employee_email == self.employee.email)
        self.assertEqual(matching.pk, report.pk)
        report.refresh_from_db()
        self.assertEqual(report.completed_items, ["Nội dung AI đã biên tập"])
        self.assertEqual(report.status, WeeklyReport.STATUS_PUBLISHED)

    def test_snapshot_retry_preserves_user_edited_report(self):
        report = WeeklyReport.objects.create(
            report_key="39-40-phong-example-com",
            employee_email=self.employee.email,
            employee_name=self.employee.name,
            completed_week=39,
            planned_week=40,
            completed_groups=[{"name": "Hành chính", "items": ["Nội dung người dùng đã sửa tay"]}],
            completed_items=["Nội dung người dùng đã sửa tay"],
            status=WeeklyReport.STATUS_EDITED,
        )
        self._work(title="Công việc mới trên lịch", work_date=date(2026, 9, 22), status=WorkItem.STATUS_COMPLETED)

        reports = build_schedule_reports(today=date(2026, 9, 25))

        matching = next(item for item in reports if item.employee_email == self.employee.email)
        self.assertEqual(matching.pk, report.pk)
        report.refresh_from_db()
        self.assertEqual(report.completed_items, ["Nội dung người dùng đã sửa tay"])
        self.assertEqual(report.status, WeeklyReport.STATUS_EDITED)

    def test_manual_packet_scope_includes_only_the_requesting_employee(self):
        colleague = UserProfile.objects.create(
            email="colleague@example.com", name="Colleague", role="EMPLOYEE", employment_status="ACTIVE", access_modules=[],
        )
        self._work(title="Việc của Phong", work_date=date(2026, 9, 22), status=WorkItem.STATUS_COMPLETED)
        WorkItem.objects.create(
            creator=colleague,
            executor=colleague,
            title="Việc của đồng nghiệp",
            work_date=date(2026, 9, 22),
            status=WorkItem.STATUS_COMPLETED,
        )

        reports = build_schedule_reports(
            report_week_start=date(2026, 9, 21),
            employee_email=self.employee.email,
        )

        self.assertEqual([report.employee_email for report in reports], [self.employee.email])

    def test_sheet_stage_creates_an_idempotent_workspace_notification(self):
        report = WeeklyReport.objects.create(
            report_key="39-40-phong-staged",
            employee_email=self.employee.email,
            employee_name=self.employee.name,
            completed_week=39,
            planned_week=40,
        )

        self.assertEqual(notify_staged_reports([report]), 1)
        notification = WorkspaceNotification.objects.get()
        self.assertEqual(notification.target_emails, [self.employee.email])
        self.assertEqual(notification.action_url, "/communication-tools/weekly-report")
        self.assertEqual(notify_staged_reports([report]), 0)

    def test_parses_ai_tab_with_the_three_report_sections(self):
        def paragraph(value):
            return {"paragraph": {"elements": [{"textRun": {"content": value}}]}}

        parsed = parse_weekly_report_tab({
            "tabProperties": {"tabId": "tab-phong", "title": "Mr Phong"},
            "documentTab": {"body": {"content": [
                paragraph("BÁO CÁO\n"),
                paragraph("Kết quả tuần 39, nhiệm vụ dự kiến tuần 40\n"),
                paragraph("(Mr Phong)\n"),
                paragraph("1. Công việc đã thực hiện tuần 39\n"),
                paragraph("- Đã hoàn tất hồ sơ\n"),
                paragraph("2. Tồn tại, khó khăn, vướng mắc\n"),
                paragraph("• Chờ phản hồi\n"),
                paragraph("3. Nhiệm vụ tuần 40\n"),
                paragraph("- Họp triển khai\n"),
            ]}},
        })

        self.assertEqual(parsed, {
            "employee_name": "Mr Phong",
            "completed_week": 39,
            "planned_week": 40,
            "google_tab_id": "tab-phong",
            "completed_items": ["Đã hoàn tất hồ sơ"],
            "difficulties": ["Chờ phản hồi"],
            "planned_items": ["Họp triển khai"],
        })

    def test_docx_export_contains_the_generated_report_data(self):
        report = WeeklyReport.objects.create(
            report_key="39-40-phong-docx",
            employee_name="Mr Phong",
            completed_week=39,
            planned_week=40,
            completed_groups=[
                {"name": "Hành chính", "items": ["Đã hoàn tất hồ sơ"]},
            ],
            completed_items=["Đã hoàn tất hồ sơ"],
            difficulties=["Không có"],
            planned_groups=[
                {"name": "Công nghệ thông tin", "items": ["Họp triển khai, xong trong ngày 29/09."]},
            ],
            planned_items=["Họp triển khai, xong trong ngày 29/09."],
            include_bld_task=True,
        )

        filename, content = build_weekly_report_docx(report)

        self.assertEqual(filename, "BC KQ tuần 39 NV tuần 40 (Mr Phong).docx")
        self.assertTrue(content.startswith(b"PK"))
        with ZipFile(BytesIO(content)) as archive:
            document_xml = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("BÁO CÁO", document_xml)
        self.assertIn("Kết quả tuần 39", document_xml)
        self.assertIn("(Mr Phong)", document_xml)
        self.assertIn("I. KẾT QUẢ TUẦN 39", document_xml)
        self.assertIn("1. Hành chính", document_xml)
        self.assertIn("- Đã hoàn tất hồ sơ", document_xml)
        self.assertIn("2. Khó khăn, vướng mắc", document_xml)
        self.assertIn("II. NHIỆM VỤ TUẦN 40", document_xml)
        self.assertIn("1. Công nghệ thông tin", document_xml)
        self.assertIn("- Họp triển khai, xong trong ngày 29/09.", document_xml)
        self.assertNotIn("- Thực hiện các nhiệm vụ khác theo chỉ đạo của BLĐ.", document_xml)
        self.assertNotIn("- Tích cực cập nhật các công việc liên quan phát sinh", document_xml)
        # Verify no Word automatic bullets
        self.assertNotIn("<w:numPr>", document_xml)


class WeeklyReportGenerationOptionsTests(TestCase):
    def test_monday_to_thursday_defaults_to_previous_week(self):
        options = report_generation_options(today=date(2026, 9, 22))  # Tuesday, week 39

        # Tuần báo cáo chạy Thứ Bảy – Thứ Sáu.
        self.assertEqual([option["weekStart"] for option in options], [
            "2026-09-19", "2026-09-12", "2026-09-05", "2026-08-29",
        ])
        self.assertEqual(next(option for option in options if option["isDefault"])["weekStart"], "2026-09-12")

    def test_friday_to_sunday_defaults_to_current_week(self):
        options = report_generation_options(today=date(2026, 9, 25))  # Friday: tuần đang kết thúc

        self.assertEqual(next(option for option in options if option["isDefault"])["weekStart"], "2026-09-19")
        # Thứ Bảy đã sang tuần báo cáo mới, mặc định lùi về tuần vừa xong.
        saturday = report_generation_options(today=date(2026, 9, 26))
        self.assertEqual(next(option for option in saturday if option["isDefault"])["weekStart"], "2026-09-19")

    def test_validation_rejects_a_week_more_than_three_weeks_old(self):
        self.assertEqual(resolve_report_week_start("2026-09-05", today=date(2026, 9, 25)), date(2026, 9, 5))
        with self.assertRaisesMessage(ValueError, "tối đa ba tuần trước"):
            resolve_report_week_start("2026-08-22", today=date(2026, 9, 25))
        with self.assertRaisesMessage(ValueError, "thứ Bảy"):
            resolve_report_week_start("2026-09-07", today=date(2026, 9, 25))

    @mock.patch("documents.weekly_reports.sync_reports_from_google_doc")
    @mock.patch("documents.weekly_reports.sync_reports_to_staging_sheet", return_value={"updatedTabs": 2})
    @mock.patch("documents.weekly_reports.build_schedule_reports", return_value=[])
    def test_packet_generation_stops_after_the_sheet_stage(self, build_reports, sync_sheet, sync_doc):
        result = run_weekly_report_pipeline(
            report_week_start=date(2026, 9, 12),
            sync_source=False,
        )

        self.assertEqual(result["weekStart"], "2026-09-12")
        build_reports.assert_called_once_with(report_week_start=date(2026, 9, 12), employee_email=None)
        sync_sheet.assert_called_once_with([], google_token=None)
        sync_doc.assert_not_called()


class WeeklyReportGenerationApiTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(
            username="manager@example.com", email="manager@example.com", password="StrongPassword9921",
        )
        UserProfile.objects.create(
            email="manager@example.com", name="Manager", role="MANAGER", employment_status="ACTIVE", access_modules=[],
        )
        self.token = Token.objects.create(user=user).key

    @mock.patch("documents.views.resolve_report_week_start", return_value=date(2026, 9, 12))
    @mock.patch("documents.views.run_weekly_report_pipeline", return_value={
        "completedWeek": 38, "plannedWeek": 39, "sheet": {"updatedTabs": 4},
    })
    def test_manager_can_create_the_selected_sheet_packet(self, pipeline, resolve_week):
        response = self.client.post(
            "/api/documents/weekly-reports/generate",
            {"weekStart": "2026-09-12"},
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {self.token}",
        )

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.json()["sheet"]["updatedTabs"], 4)
        resolve_week.assert_called_once_with("2026-09-12")
        pipeline.assert_called_once_with(
            report_week_start=date(2026, 9, 12),
            employee_email="manager@example.com",
        )


class WeeklyReportAccessApiTests(TestCase):
    def setUp(self):
        self.tokens = {}
        for role in ("ADMIN", "MANAGER", "EMPLOYEE"):
            email = f"{role.lower()}@example.com"
            user = get_user_model().objects.create_user(username=email, email=email)
            UserProfile.objects.create(
                email=email, name=role, role=role, employment_status="ACTIVE", access_modules=[],
            )
            self.tokens[role] = Token.objects.create(user=user).key
        self.report = WeeklyReport.objects.create(
            report_key="employee-download", employee_email="employee@example.com",
            employee_name="Nhân viên", completed_week=39, planned_week=40,
            completed_items=["Hoàn thành hồ sơ"], planned_items=["Họp triển khai"],
        )
        self.other_report = WeeklyReport.objects.create(
            report_key="other-download", employee_email="other@example.com",
            employee_name="Đồng nghiệp", completed_week=39, planned_week=40,
        )

    def _get(self, path, role):
        return self.client.get(path, HTTP_AUTHORIZATION=f"Bearer {self.tokens[role]}")

    @override_settings(WEEKLY_REPORT_SHEET_ID="custom-sheet", WEEKLY_REPORT_DOCUMENT_ID="custom-doc")
    def test_admin_gets_configured_source_links_even_without_reports(self):
        WeeklyReport.objects.all().delete()

        response = self._get("/api/documents/weekly-reports", "ADMIN")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "reports": [],
            "sources": {
                "sheetUrl": "https://docs.google.com/spreadsheets/d/custom-sheet/edit",
                "documentUrl": "https://docs.google.com/document/d/custom-doc/edit",
            },
        })

    @override_settings(WEEKLY_REPORT_SHEET_ID="", WEEKLY_REPORT_DOCUMENT_ID="")
    def test_source_links_use_the_same_defaults_as_the_pipeline(self):
        from .weekly_reports import DEFAULT_REPORT_DOCUMENT_ID, DEFAULT_REPORT_SHEET_ID

        response = self._get("/api/documents/weekly-reports", "ADMIN")

        self.assertEqual(response.json()["sources"], {
            "sheetUrl": f"https://docs.google.com/spreadsheets/d/{DEFAULT_REPORT_SHEET_ID}/edit",
            "documentUrl": f"https://docs.google.com/document/d/{DEFAULT_REPORT_DOCUMENT_ID}/edit",
        })

    def test_non_admins_do_not_receive_shared_source_links(self):
        for role in ("EMPLOYEE", "MANAGER"):
            with self.subTest(role=role):
                response = self._get("/api/documents/weekly-reports", role)
                self.assertEqual(response.status_code, 200)
                self.assertIsNone(response.json()["sources"])
        employee_reports = self._get("/api/documents/weekly-reports", "EMPLOYEE").json()["reports"]
        self.assertEqual([report["id"] for report in employee_reports], [self.report.pk])

    def test_employee_can_download_own_report_with_filename_and_content(self):
        response = self._get(f"/api/documents/weekly-reports/{self.report.pk}.docx", "EMPLOYEE")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
        self.assertIn('filename="BC KQ tuan 39 NV tuan 40 (Nhan vien).docx"', response["Content-Disposition"])
        self.assertIn("filename*=UTF-8''BC%20KQ%20tu%E1%BA%A7n%2039%20NV%20tu%E1%BA%A7n%2040%20%28Nh%C3%A2n%20vi%C3%AAn%29.docx", response["Content-Disposition"])
        with ZipFile(BytesIO(response.content)) as archive:
            document_xml = archive.read("word/document.xml").decode("utf-8")
        self.assertIn("Hoàn thành hồ sơ", document_xml)
        self.assertIn("Họp triển khai", document_xml)
        self.assertNotIn("<w:numPr>", document_xml)

    def test_employee_cannot_download_another_employees_report(self):
        response = self._get(f"/api/documents/weekly-reports/{self.other_report.pk}.docx", "EMPLOYEE")

        self.assertEqual(response.status_code, 404)

    def test_employee_can_edit_own_report_and_cannot_edit_others(self):
        url = f"/api/documents/weekly-reports/{self.report.pk}"
        edit_data = {
            "completedGroups": [{"name": "AI & Công nghệ", "items": ["Đã tối ưu pipeline"]}],
            "plannedGroups": [{"name": "AI & Công nghệ", "items": ["Tích hợp công cụ mới, xong trong ngày 02/10."]}],
            "difficulties": ["Chờ phản hồi bảo mật"],
            "includeBldTask": True,
        }
        response = self.client.put(
            url,
            edit_data,
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {self.tokens['EMPLOYEE']}",
        )
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "edited")
        self.assertEqual(payload["statusDisplay"], "Đã chỉnh sửa")
        self.assertEqual(payload["completedGroups"], [{"name": "AI & Công nghệ", "items": ["Đã tối ưu pipeline"]}])
        self.assertEqual(payload["plannedGroups"], [{"name": "AI & Công nghệ", "items": ["Tích hợp công cụ mới, xong trong ngày 02/10."]}])
        self.assertEqual(payload["difficulties"], ["Chờ phản hồi bảo mật"])
        self.assertIsNotNone(payload["editedAt"])

        # Cannot edit another employee's report
        other_url = f"/api/documents/weekly-reports/{self.other_report.pk}"
        fail_response = self.client.put(
            other_url,
            edit_data,
            content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {self.tokens['EMPLOYEE']}",
        )
        self.assertEqual(fail_response.status_code, 404)

    def test_planned_warning_for_insufficient_planned_items(self):
        response = self._get("/api/documents/weekly-reports", "EMPLOYEE")
        self.assertEqual(response.status_code, 200)
        report_data = response.json()["reports"][0]
        # self.report has 1 planned_item -> warning expected
        self.assertEqual(report_data["plannedWarning"], "Tuần 40 mới có 1 việc, cần đăng ký thêm")

        # Update with 5 planned items -> warning should disappear
        self.report.planned_items = [f"Việc {i}" for i in range(5)]
        self.report.save()

        response2 = self._get("/api/documents/weekly-reports", "EMPLOYEE")
        self.assertIsNone(response2.json()["reports"][0]["plannedWarning"])

    def test_admin_can_download_selected_employees_report(self):
        response = self._get(f"/api/documents/weekly-reports/{self.other_report.pk}.docx", "ADMIN")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.content.startswith(b"PK"))

    def test_anonymous_requests_cannot_list_or_download_reports(self):
        for path in ("/api/documents/weekly-reports", f"/api/documents/weekly-reports/{self.report.pk}.docx"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertIn(response.status_code, (401, 403))


class WeeklyReportWebhookTests(TestCase):
    @mock.patch.dict("os.environ", {"WEEKLY_REPORT_WEBHOOK_SECRET": "weekly-test-secret"})
    @mock.patch("documents.views.sync_reports_from_google_doc", return_value={"created": 1, "updated": 0})
    def test_ai_webhook_requires_secret_then_refreshes_doc(self, sync_reports):
        rejected = self.client.post("/api/documents/weekly-reports/webhook", data={}, content_type="application/json")
        self.assertEqual(rejected.status_code, 401)

        accepted = self.client.post(
            "/api/documents/weekly-reports/webhook",
            data={},
            content_type="application/json",
            HTTP_X_WEEKLY_REPORT_WEBHOOK_SECRET="weekly-test-secret",
        )
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(accepted.json(), {"created": 1, "updated": 0})
        sync_reports.assert_called_once_with()


class FilenameUtilsUnitTests(TestCase):
    def test_sanitize_removes_forbidden_chars_and_emoji(self):
        from documents.filename_utils import sanitize_docx_filename
        # Ký tự cấm \ / : * ? " < > | và emoji, ký tự điều khiển
        raw = '💻 Báo cáo: Tuần 43 / 44 * "Quan trọng"? <v1> | nháp\x00.docx'
        cleaned = sanitize_docx_filename(raw)
        self.assertEqual(cleaned, "Báo cáo Tuần 43 44 Quan trọng v1 nháp.docx")
        self.assertNotIn("💻", cleaned)
        self.assertNotIn(":", cleaned)
        self.assertNotIn("/", cleaned)
        self.assertNotIn("*", cleaned)
        self.assertNotIn("?", cleaned)
        self.assertNotIn('"', cleaned)
        self.assertNotIn("<", cleaned)
        self.assertNotIn(">", cleaned)
        self.assertNotIn("|", cleaned)
        self.assertNotIn("\x00", cleaned)

    def test_sanitize_collapses_whitespace_and_preserves_vietnamese(self):
        from documents.filename_utils import sanitize_docx_filename
        raw = "   BC   KQ   tuần   43   NV   tuần   44   (Mr Sơn)  .docx  "
        cleaned = sanitize_docx_filename(raw)
        self.assertEqual(cleaned, "BC KQ tuần 43 NV tuần 44 (Mr Sơn).docx")

    def test_sanitize_max_length_truncation_at_word_boundary(self):
        from documents.filename_utils import sanitize_docx_filename
        long_name = "Một " * 40 + ".docx"  # Rất dài > 120 ký tự
        cleaned = sanitize_docx_filename(long_name)
        self.assertLessEqual(len(cleaned), 120)
        self.assertTrue(cleaned.endswith(".docx"))
        self.assertFalse(cleaned.endswith(" .docx"))
        self.assertFalse(cleaned.endswith("..docx"))

    def test_sanitize_removes_trailing_dot_and_space(self):
        from documents.filename_utils import sanitize_docx_filename
        raw = "BC KQ tuần 43 NV tuần 44 (Mr Sơn)...   .docx"
        cleaned = sanitize_docx_filename(raw)
        self.assertEqual(cleaned, "BC KQ tuần 43 NV tuần 44 (Mr Sơn).docx")

    def test_sanitize_empty_and_fallback(self):
        from documents.filename_utils import sanitize_docx_filename
        self.assertEqual(sanitize_docx_filename(""), "tai-lieu.docx")
        self.assertEqual(sanitize_docx_filename("   "), "tai-lieu.docx")
        self.assertEqual(sanitize_docx_filename(None), "tai-lieu.docx")
        self.assertEqual(sanitize_docx_filename(":::***???///"), "tai-lieu.docx")

    def test_to_ascii_filename_converts_vietnamese(self):
        from documents.filename_utils import to_ascii_filename
        raw = "2026.10.10. Bài đăng FB tập huấn BNDC TH, THCS Lý Thường Kiệt.docx"
        ascii_name = to_ascii_filename(raw)
        self.assertEqual(
            ascii_name,
            "2026.10.10. Bai dang FB tap huan BNDC TH, THCS Ly Thuong Kiet.docx",
        )
        # Kiểm tra thuần ASCII
        ascii_name.encode("ascii")


class WeeklyReportFilenameStandardTests(TestCase):
    def test_filename_standard_format_no_comma(self):
        report = WeeklyReport(completed_week=43, planned_week=44, employee_name="Mr Sơn")
        fname, _ = build_weekly_report_docx(report)
        self.assertEqual(fname, "BC KQ tuần 43 NV tuần 44 (Mr Sơn).docx")

    def test_filename_strips_leading_order_number(self):
        # Mẫu thật có "9. " ở đầu
        report = WeeklyReport(completed_week=43, planned_week=44, employee_name="9. Mr Sơn")
        fname, _ = build_weekly_report_docx(report)
        self.assertEqual(fname, "BC KQ tuần 43 NV tuần 44 (Mr Sơn).docx")

    def test_filename_sanitizes_forbidden_characters_in_employee_name(self):
        report = WeeklyReport(completed_week=43, planned_week=44, employee_name='Sơn: Lead / "Dev" 💻')
        fname, _ = build_weekly_report_docx(report)
        self.assertEqual(fname, "BC KQ tuần 43 NV tuần 44 (Sơn Lead Dev).docx")

    def test_filename_fallback_when_employee_name_missing(self):
        report = WeeklyReport(completed_week=43, planned_week=44, employee_name="")
        fname, _ = build_weekly_report_docx(report)
        self.assertEqual(fname, "BC KQ tuần 43 NV tuần 44 (Nhân viên).docx")

