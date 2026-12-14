import os
from datetime import date, time, timedelta
from io import StringIO
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.authtoken.models import Token

from authentication.models import UserProfile

from .models import WorkItem, WorkScheduleSheetChange, WorkScheduleSheetInboundEvent, WorkScheduleSheetSyncLease
from .sheet_parser import leader_assessment_notes, parse_leader_review, assessment_notes, parse_sheet_tasks, status_from_note, training_end
from .retention import notification_from, retained_from
from .sheet_sync import (
    EMPLOYEE_EMAILS,
    WEEKDAYS,
    _build_content_format_runs,
    _attendance_value,
    _canonical_row,
    _formula_content_rows,
    _find_row,
    _group_values,
    _insert_missing_rows_by_date,
    _row_hash,
    _row_employee_email,
    _sheet_staff_labels,
    _task_format_runs_from_cell,
    _row_task_emphasis,
    _reorder_misplaced_web_rows,
    _sheet_columns,
    _unique_sheet_tasks,
    deterministic_sheet_uid,
    ensure_sheet_row_capacity,
    pull_from_sheet,
    sync_lease,
)
from .training_sync import sync_work_item_from_training


class StartDateGuardTests(TestCase):
    def test_groups_before_start_date_are_dropped(self):
        from datetime import date
        from authentication.models import UserProfile
        from work_schedule.sheet_sync import _drop_dates_before_start
        UserProfile.objects.create(email="new@fermat.vn", name="Nhân sự mới", role="EMPLOYEE",
                                   employment_status="ACTIVE", start_date=date(2026, 12, 10))
        UserProfile.objects.create(email="old@fermat.vn", name="Nhân sự cũ", role="EMPLOYEE",
                                   employment_status="ACTIVE")
        groups = {
            ("new@fermat.vn", date(2026, 12, 6)),
            ("new@fermat.vn", date(2026, 12, 10)),
            ("new@fermat.vn", date(2026, 12, 14)),
            ("old@fermat.vn", date(2026, 12, 1)),
            ("missing@fermat.vn", date(2026, 12, 1)),
        }
        self.assertEqual(
            _drop_dates_before_start(groups),
            {("new@fermat.vn", date(2026, 12, 10)), ("new@fermat.vn", date(2026, 12, 14)),
             ("old@fermat.vn", date(2026, 12, 1)), ("missing@fermat.vn", date(2026, 12, 1))},
        )


class WorkScheduleSheetParserTests(TestCase):
    def test_generated_rows_use_calendar_weekday_and_roster_staff_label(self):
        service = mock.MagicMock()
        service.spreadsheets().values().get().execute.return_value = {
            "values": [["EMP-AA0FCF6E", "6. Phong", "phongnt@fermat.edu.vn"]]
        }
        with mock.patch("work_schedule.sheet_sync._spreadsheet_id", return_value="sheet-id"):
            labels = _sheet_staff_labels(service)
        self.assertEqual(WEEKDAYS[date(2026, 9, 27).weekday()], "CN")
        self.assertEqual(labels["phongnt@fermat.edu.vn"], "6. Phong")
        self.assertEqual(service.spreadsheets().values().get.call_args.kwargs["range"], "'Danh mục'!A2:C")

    def test_task_uid_finds_existing_row_when_staff_label_cannot_be_resolved(self):
        task_uid = deterministic_sheet_uid(77, 1)
        row = ["Ba", "15/09/2026", "38", "Tên cũ", "1. Việc", "", "", "", "REC-WEB-X", f"1. {task_uid}", ""]
        matched = _find_row(
            [row], "person@example.com", date(2026, 9, 15),
            [SimpleNamespace(sync_uid=task_uid)], {}, 77, {task_uid: (77, row)},
        )
        self.assertEqual(matched, (77, row))

    def test_web_rows_appended_after_year_end_are_moved_back_by_date(self):
        service = mock.MagicMock()
        service.spreadsheets().get().execute.return_value = {
            "sheets": [{"properties": {"title": "Lịch công tác", "sheetId": 42}}]
        }
        rows = [
            ["Hai", "31/08/2026", "36", "A", "", "", "", "", "REC-OLD"],
            ["Năm", "31/12/2026", "53", "A", "", "", "", "", "REC-OLD-2"],
            ["", "", "", ""],
            ["Ba", "01/09/2026", "36", "A", "1. Việc", "", "", "", "REC-WEB-X"],
        ]
        moved = _reorder_misplaced_web_rows(service, 2200, rows)
        self.assertEqual(moved, 1)
        request = service.spreadsheets().batchUpdate.call_args.kwargs["body"]["requests"][0]["moveDimension"]
        self.assertEqual(request["source"]["startIndex"], 2202)
        self.assertEqual(request["destinationIndex"], 2200)

    def test_missing_historical_group_reserves_row_inside_date_block(self):
        service = mock.MagicMock()
        service.spreadsheets().get().execute.return_value = {
            "sheets": [{"properties": {"title": "Lịch công tác", "sheetId": 42}}]
        }
        group = ("person@example.com", date(2026, 9, 1))
        reserved = _insert_missing_rows_by_date(service, 100, [
            ["Hai", "31/08/2026"], ["Năm", "31/12/2026"],
        ], [group])
        self.assertEqual(reserved[group], 101)
        request = service.spreadsheets().batchUpdate.call_args.kwargs["body"]["requests"][0]["insertDimension"]
        self.assertEqual(request["range"]["startIndex"], 100)

    def test_sheet_headers_are_read_once_per_sync_service(self):
        service = mock.MagicMock()
        service.spreadsheets().values().get().execute.return_value = {"values": [["Thứ", "Ngày", "Tuần", "Nhân sự", "Nội dung công việc", "Tự đánh giá", "Lãnh đạo đánh giá"]]}
        first = _sheet_columns(service)
        second = _sheet_columns(service)
        self.assertEqual(first, second)
        self.assertEqual(service.spreadsheets().values().get().execute.call_count, 1)
        self.assertIsNot(first[0], second[0])

    def test_personal_tags_preserve_times_and_authored_title(self):
        for title in ["[Lịch cá nhân] 17h00: Đón con", "[Hỗ trợ] [Lịch cá nhân] 17h00: Đón con", "[LỊCH CÁ NHÂN] [Hỗ trợ] 17h00: Đón con", "17h00: Lịch riêng đón con"]:
            with self.subTest(title=title):
                task = parse_sheet_tasks("1. " + title)[0]
                self.assertEqual(task.title, title)
                self.assertEqual(task.start_time, time(17))
                self.assertTrue(task.has_time_prefix)
                self.assertFalse(any(run["format"].get("italic") for run in _build_content_format_runs("1. " + title)))
        task = parse_sheet_tasks("1. [Lịch cá nhân] Đón con")[0]
        self.assertIsNone(task.start_time)
        self.assertFalse(task.has_time_prefix)

    def test_leader_notes_use_only_explicit_task_numbers(self):
        self.assertEqual(leader_assessment_notes("2. Tốt\nChi tiết\n9. Ngoài phạm vi", 3), ["", "Tốt\nChi tiết", ""])
        self.assertEqual(leader_assessment_notes("3: Đạt\n1 Hoàn thành", 3), ["Hoàn thành", "", "Đạt"])
        self.assertEqual(leader_assessment_notes("Hoàn thành", 3), ["Hoàn thành"] * 3)
        self.assertEqual(parse_leader_review("80% · Cần bổ sung"), (80, "Cần bổ sung"))
        with self.assertRaises(ValueError):
            parse_leader_review("101%")

    def test_support_tag_preserves_authored_times_and_sheet_formatting(self):
        raw = "1. [Hỗ trợ] 17h00: Hỗ trợ tập huấn buổi 3 MN Từ Liêm 2\n2. [Hỗ trợ] 8h00 - 10h30: Hỗ trợ tập huấn TH & THCS Lý Thường Kiệt, Buổi 1"
        tasks = parse_sheet_tasks(raw)
        self.assertEqual(tasks[0].start_time, time(17))
        self.assertEqual(tasks[1].start_time, time(8))
        self.assertEqual(tasks[1].end_time, time(10, 30))
        self.assertTrue(all(task.has_time_prefix for task in tasks))
        self.assertTrue(tasks[0].title.startswith("[Hỗ trợ]"))
        self.assertTrue(_build_content_format_runs(raw)[0]["format"]["bold"])

    def test_rolling_history_and_notification_windows(self):
        today = date(2026, 9, 10)
        self.assertEqual(retained_from(today), date(2026, 7, 1))
        self.assertEqual(notification_from(today), date(2026, 7, 1))
        self.assertEqual(notification_from(date(2026, 10, 1)), date(2026, 8, 1))
        self.assertLess(notification_from(date(2027, 1, 1)), date(2026, 12, 31))

    def test_attendance_value_uses_the_visible_multiline_format(self):
        class Shift:
            def __init__(self, mode, start, end, day_off=False):
                self.work_mode = mode
                self.shift_start = start
                self.shift_end = end
                self.is_day_off = day_off

        self.assertEqual(
            _attendance_value([
                Shift("direct", time(9, 30), time(12, 0)),
                Shift("direct", time(13, 30), time(18, 0)),
                Shift("online", time(20, 0), time(23, 0)),
            ]),
            "Off: 09h30-12h00.\nOff: 13h30-18h00.\nOnl: 20h00-23h00.",
        )
        self.assertEqual(_attendance_value([Shift("direct", time(0), time(0), True)]), "")

    def test_attendance_column_does_not_shift_assessment_or_hidden_metadata(self):
        columns = {
            "weekday": 0, "date": 1, "week": 2, "staff": 3,
            "content": 4, "self_notes": 5, "attendance": 6,
            "leader_notes": 7, "employee_id": 8, "task_ids": 9,
            "sync_hash": 10, "record_id": 11,
        }
        physical = [
            "Tư", "09/09/2026", "37", "1. Thuận", "1. Công việc",
            "Hoàn thành", "Có mặt", "Lãnh đạo duyệt", "EMP-1",
            "1. task-id", "hash", "REC-WEB-1",
        ]

        canonical = _canonical_row(physical, columns)

        self.assertEqual(canonical[4], "1. Công việc")
        self.assertEqual(canonical[5], "Hoàn thành")
        self.assertEqual(canonical[6], "Lãnh đạo duyệt")
        self.assertEqual(canonical[7:11], ["EMP-1", "REC-WEB-1", "1. task-id", "hash"])
        # The visible attendance cell is kept after the canonical columns.
        self.assertEqual(canonical[11:], ["Có mặt"])

    def test_abbreviated_leader_header_and_moved_attendance_column_are_supported(self):
        service = mock.MagicMock()
        service.spreadsheets.return_value.values.return_value.get.return_value.execute.return_value = {
            "values": [[
                "Thứ", "Ngày", "Tuần", "Chủ trì", "Nội dung công việc",
                "Chấm công", "Tự đánh giá", "LĐ đánh giá", "EmployeeID",
                "WEB_TASK_IDS", "WEB_SYNC_HASH", "WEB_SYNC_HASH", "WEB_RECORD_ID",
            ]]
        }

        columns, _ = _sheet_columns(service)

        self.assertEqual(columns["attendance"], 5)
        self.assertEqual(columns["self_notes"], 6)
        self.assertEqual(columns["leader_notes"], 7)
        self.assertEqual(columns["task_ids"], 9)
        self.assertEqual(columns["sync_hash"], 10)
        self.assertEqual(columns["record_id"], 12)

    def test_sheet_mapping_includes_director_thuan(self):
        self.assertEqual(EMPLOYEE_EMAILS["EMP-E6557326"], "thuanld@fermat.edu.vn")
        self.assertEqual(
            _row_employee_email(["", "09/09/2026", "37", "1. Thuận", "Nội dung", "", "", "#REF!"]),
            "thuanld@fermat.edu.vn",
        )

    def test_staff_name_takes_priority_over_legacy_employee_id(self):
        self.assertEqual(
            _row_employee_email([
                "", "09/09/2026", "37", "9. Sơn", "Nội dung", "", "",
                "EMP-E6557326",
            ]),
            "sondc@fermat.edu.vn",
        )

    def test_ambiguous_short_name_requires_disambiguated_full_name(self):
        UserProfile.objects.create(
            email="liennt@fermat.edu.vn", name="Ngô Thị Liên",
            role="EMPLOYEE", employment_status="ACTIVE", access_modules=[],
        )
        UserProfile.objects.create(
            email="lien.other@example.com", name="Trần Mỹ Liên",
            role="EMPLOYEE", employment_status="ACTIVE", access_modules=[],
        )

        self.assertIsNone(_row_employee_email([
            "", "09/09/2026", "37", "Liên", "Nội dung", "", "", "",
        ]))
        self.assertEqual(
            _row_employee_email([
                "", "09/09/2026", "37", "Ngô Thị Liên", "Nội dung", "", "", "",
            ]),
            "liennt@fermat.edu.vn",
        )

    def test_sheet_identity_and_hash_are_stable_when_title_is_not_the_identity(self):
        self.assertEqual(str(deterministic_sheet_uid(1094, 1)), "6ae71379-0000-5000-8000-000446000001")
        self.assertEqual(_row_hash("a", "b", "c", "d"), "eb564109")

    def test_sheet_output_omits_open_statuses_and_empty_leader_reviews(self):
        class Item:
            def __init__(self, status, note="", review_percent=None):
                self.title = status
                self.start_time = None
                self.status = status
                self.progress_note = note
                self.review_percent = review_percent
                self.review_note = ""
                self.sync_uid = deterministic_sheet_uid(1094, 1 if status == "todo" else 2)

        _, self_notes, leader_notes, _ = _group_values([
            Item("todo"), Item("doing"), Item("completed"), Item("doing", "Đang chờ khách phản hồi")
        ])
        self.assertEqual(self_notes, "3. Hoàn thành\n4. Đang chờ khách phản hồi")
        self.assertEqual(leader_notes, "")

        _, completed_notes, leader_notes, _ = _group_values([
            Item("completed"), Item("reviewed")
        ])
        self.assertEqual(completed_notes, "Hoàn thành")
        self.assertEqual(leader_notes, "2. Hoàn thành")

        _, _, all_reviewed_notes, _ = _group_values([
            Item("reviewed"), Item("reviewed", review_percent=90)
        ])
        self.assertEqual(all_reviewed_notes, "1. Hoàn thành\n2. 90%")

    def test_sheet_output_keeps_web_grid_title_verbatim(self):
        class Item:
            title = "7h30 - 12h30 Tham gia tập huấn TH Kim Đồng"
            start_time = time(7, 30)
            status = "todo"
            progress_note = ""
            review_percent = None
            review_note = ""
            sync_uid = deterministic_sheet_uid(1148, 1)

        content, _, _, _ = _group_values([Item()])

        self.assertEqual(content, "1. 7h30 - 12h30 Tham gia tập huấn TH Kim Đồng")

    def test_star_lines_are_personal_notes_not_tasks_or_reviews(self):
        cell = "* Nhắc: đón con 16h\nphần xuống dòng\n1. Họp\n* Ghi chú riêng\n2. Soạn đề"
        self.assertEqual([task.title for task in parse_sheet_tasks(cell)], ["Họp", "Soạn đề"])
        self.assertEqual(assessment_notes("* ghi chú\n1. Hoàn thành\n2. Đang làm", 2), ["Hoàn thành", "Đang làm"])
        self.assertEqual(leader_assessment_notes("* ghi chú\n1. 90%\n2. Tốt", 2), ["90%", "Tốt"])
        # A wrapped line after a * line is part of that note, not the previous task.
        self.assertEqual([task.title for task in parse_sheet_tasks("1. Họp\n* Ghi chú\nxuống dòng")], ["Họp"])

    def test_star_lines_survive_a_web_rebuild_and_stay_plain(self):
        from .sheet_sync import _merge_star_lines

        class Item:
            def __init__(self, index):
                self.sync_uid = deterministic_sheet_uid(3000, index)

        a, b, c = Item(1), Item(2), Item(3)
        current = [""] * 12
        current[4] = "1. Họp\n* Ghi chú riêng\nxuống dòng\n2. Soạn đề"
        current[9] = f"1. {a.sync_uid}\n2. {b.sync_uid}"
        self.assertEqual(
            _merge_star_lines("1. Họp\n2. Soạn đề\n3. Gọi", current, [a, b, c]),
            "1. Họp\n* Ghi chú riêng\nxuống dòng\n2. Soạn đề\n3. Gọi",
        )
        # The task the note followed was deleted on the web: keep it at the same place.
        self.assertEqual(_merge_star_lines("1. Soạn đề", current, [b]), "1. Soạn đề\n* Ghi chú riêng\nxuống dòng")
        # All tasks gone: the notes stay.
        self.assertEqual(_merge_star_lines("", current, []), "* Ghi chú riêng\nxuống dòng")
        self.assertEqual(_merge_star_lines("1. Họp", [""] * 12, [a]), "1. Họp")

        class Styled(Item):
            title_format_runs = None
            sheet_emphasis = None
            priority = "high"

        runs = _build_content_format_runs("1. [Hỗ trợ] 8h Họp\n* Ghi chú\n2. Việc", [Styled(1), Styled(2)])
        star_start = len("1. [Hỗ trợ] 8h Họp\n")
        self.assertTrue(any(run["startIndex"] == star_start and not run["format"]["bold"] for run in runs))

    def test_numbered_cell_keeps_wrapped_lines_and_accepts_duplicate_numbers(self):
        tasks = parse_sheet_tasks(
            "1. Nhiệm vụ đầu\nphần mô tả xuống dòng\n2. Nhiệm vụ hai\n2. 17h30: Tập huấn GCE1"
        )
        self.assertEqual([task.title for task in tasks], [
            "Nhiệm vụ đầu\nphần mô tả xuống dòng",
            "Nhiệm vụ hai",
            "17h30: Tập huấn GCE1",
        ])
        self.assertEqual(tasks[-1].start_time.isoformat(timespec="minutes"), "17:30")
        self.assertEqual(training_end(tasks[-1].start_time).isoformat(timespec="minutes"), "20:30")

    def test_time_prefix_accepts_vietnamese_hour_notation_and_plain_hour(self):
        tasks = parse_sheet_tasks(
            "1. 8h30: Việc một\n2. 8h Việc hai\n3. 7h00 - Việc ba\n4. 7:00 Việc bốn"
        )
        self.assertEqual(
            [task.start_time.isoformat(timespec="minutes") for task in tasks],
            ["08:30", "08:00", "07:00", "07:00"],
        )
        self.assertTrue(all(task.has_time_prefix for task in tasks))

    def test_time_range_is_preserved_verbatim_and_parsed_as_metadata(self):
        task = parse_sheet_tasks("1. 7h30 - 12h30 Tham gia tập huấn TH Kim Đồng")[0]

        self.assertEqual(task.title, "7h30 - 12h30 Tham gia tập huấn TH Kim Đồng")
        self.assertEqual(task.start_time.isoformat(timespec="minutes"), "07:30")
        self.assertEqual(task.end_time.isoformat(timespec="minutes"), "12:30")

    def test_only_high_priority_support_tasks_get_automatic_bold_italic(self):
        self.assertEqual(_build_content_format_runs(""), [])

        content = "1. Việc có giờ hệ thống\n2. [Hỗ trợ] 8h30: Việc ghi giờ trong tên\n3. 7:00 Việc khác"
        runs = _build_content_format_runs(content)
        emphasized = [run for run in runs if run["format"].get("bold")]
        self.assertEqual(len(emphasized), 1)
        self.assertEqual(
            emphasized[0]["format"]["foregroundColorStyle"]["rgbColor"],
            {"red": 0.0, "green": 0.0, "blue": 0.0},
        )

        class Item:
            def __init__(self, priority):
                self.priority = priority

        priority_runs = _build_content_format_runs(
            "1. [Hỗ trợ] Việc ưu tiên cao\n2. Việc ưu tiên cao khác\n3. [Lịch cá nhân] Việc cá nhân",
            [Item("high"), Item("high"), Item("high")],
        )
        self.assertTrue(priority_runs[0]["format"]["bold"])
        self.assertFalse(priority_runs[1]["format"]["bold"])
        self.assertFalse(priority_runs[1]["format"]["italic"])

    def test_web_support_task_with_empty_runs_uses_priority_until_explicit_unbold(self):
        from types import SimpleNamespace

        title = "[Hỗ trợ] 7h30 Tham dự tập huấn"
        content = f"1. {title}"
        item = SimpleNamespace(title=title, priority="high", title_format_runs=[], sheet_emphasis=None)
        automatic_runs = _build_content_format_runs(content, [item])
        self.assertTrue(any(run["format"]["bold"] for run in automatic_runs))

        item.sheet_emphasis = False
        manual_unbold_runs = _build_content_format_runs(content, [item])
        self.assertFalse(any(run["format"]["bold"] for run in manual_unbold_runs))

    @mock.patch("work_schedule.management.commands.refresh_priority_task_format.sync_to_sheet")
    def test_refresh_priority_format_queues_automatic_high_tasks(self, sync_mock):
        from django.core.management import call_command
        from .signals import suppress_sheet_queue

        profile = UserProfile.objects.create(
            email="support-format@example.com", name="Support Format",
            role="EMPLOYEE", access_modules=[],
        )
        work_date = timezone.localdate()
        with suppress_sheet_queue():
            for offset, (title, priority, runs, emphasis) in enumerate((
                ("[Hỗ trợ] 7h30 Tập huấn", "high", [], None),
                ("Việc khác", "high", [], None),
                ("[Hỗ trợ] Việc thường", "medium", [], None),
                ("[Hỗ trợ] Đã bỏ đậm", "high", [], False),
            )):
                WorkItem.objects.create(
                    creator=profile, executor=profile,
                    work_date=work_date + timedelta(days=offset),
                    title=title, priority=priority, title_format_runs=runs,
                    sheet_emphasis=emphasis,
                )
        sync_mock.return_value = {"groups": 2, "conflicts": []}

        call_command("refresh_priority_task_format", "--apply", stdout=StringIO())

        self.assertEqual(
            list(WorkScheduleSheetChange.objects.filter(
                executor_email=profile.email,
            ).values_list("executor_email", "work_date")),
            [(profile.email, work_date), (profile.email, work_date + timedelta(days=1))],
        )
        sync_mock.assert_called_once_with()

    def test_manual_rich_text_does_not_leak_into_the_following_tasks(self):
        class Item:
            def __init__(self, priority="medium", runs=None):
                self.priority = priority
                self.title_format_runs = runs
                self.sheet_emphasis = None

        content = "\n".join([
            "1. Việc thường một",
            "2. Việc thường hai",
            "3. Việc bôi đậm thủ công",
            "4. Việc thường bốn",
            "5. Việc thường năm",
        ])
        runs = _build_content_format_runs(content, [
            Item(),
            Item(),
            Item("high", [{"startIndex": 0, "bold": True, "italic": True}]),
            Item(),
            Item(),
        ])

        fourth_line = content.index("4. Việc thường bốn")
        reset = [run for run in runs if run["startIndex"] == fourth_line]
        self.assertEqual(len(reset), 1, runs)
        self.assertFalse(reset[0]["format"]["bold"])
        self.assertFalse(reset[0]["format"]["italic"])
        self.assertEqual(
            [run["startIndex"] for run in runs if run["format"]["bold"]],
            [content.index("Việc bôi đậm thủ công")],
        )

    def test_sheet_rich_text_reads_bold_state_for_each_task(self):
        first_line = "1. 17h00: Nhiệm vụ quan trọng"
        content = first_line + "\n2. Nhiệm vụ thường"
        service = mock.Mock()
        service.spreadsheets.return_value.get.return_value.execute.return_value = {
            "sheets": [{"data": [{"startRow": 5000, "rowData": [{"values": [{
                "formattedValue": content,
                "userEnteredFormat": {"textFormat": {"bold": True}},
                "textFormatRuns": [
                    {"startIndex": 0, "format": {"bold": True}},
                    {"startIndex": len(first_line) + 1, "format": {"bold": False}},
                ],
            }]}]}]}]
        }

        self.assertEqual(
            _row_task_emphasis(service, 5001, {"content": 4}),
            [True, False],
        )

    def test_cell_level_emphasis_is_read_as_displayed_on_every_task(self):
        # The web no longer formats the Sheet, so Ctrl+B on the whole cell is
        # the editor's choice and every task in it is shown bold.
        content = "1. 17h00: Nhiệm vụ có giờ\n2. Nhiệm vụ thường\n3. Nhiệm vụ khác"
        capture = _task_format_runs_from_cell({
            "formattedValue": content,
            "effectiveFormat": {"textFormat": {"bold": True, "italic": True}},
            "textFormatRuns": [],
        })

        self.assertEqual(capture, [[{"startIndex": 0, "bold": True, "italic": True}]] * 3)
        self.assertFalse(capture.cell_style_ambiguous)

    def test_runs_without_bold_keep_the_cell_style(self):
        content = "1. Việc một\n2. Việc hai"
        capture = _task_format_runs_from_cell({
            "formattedValue": content,
            "userEnteredFormat": {"textFormat": {"bold": True}},
            "textFormatRuns": [
                {"startIndex": 0, "format": {}},
                {"startIndex": len("1. Việc một\n"), "format": {"bold": False}},
            ],
        })

        self.assertEqual(capture, [[{"startIndex": 0, "bold": True, "italic": False}], []])

    def test_unbolding_the_whole_cell_on_the_sheet_unbolds_the_web_tasks(self):
        # 20/10/2026, chị Liên: bỏ đậm cả ô trên Sheet mà web vẫn giữ đậm.
        from .sheet_sync import _ingest_row

        profile = UserProfile.objects.create(
            email="cell-unbold@example.com", name="Cell Unbold", role="EMPLOYEE", access_modules=[]
        )
        item = WorkItem.objects.create(
            creator=profile, executor=profile, title="Gửi quy chế vận hành",
            work_date=date(2026, 10, 20), daily_order=1, priority="high", sheet_emphasis=True,
            title_format_runs=[{"startIndex": 0, "bold": True, "italic": True}],
            source_sheet_row=5001,
        )
        row = ["Ba", "20/10/2026", "43", "Cell Unbold", "1. Gửi quy chế vận hành", "", "", "", "REC-CELL-UNBOLD", "", ""]
        capture = _task_format_runs_from_cell({
            "formattedValue": row[4],
            "userEnteredFormat": {"textFormat": {"bold": False, "italic": False}},
        })

        _ingest_row(5001, row, date(2026, 10, 20), task_format_runs=capture)

        item.refresh_from_db()
        self.assertEqual((item.priority, item.sheet_emphasis, item.title_format_runs), ("medium", False, []))

    def test_whole_cell_bold_on_the_sheet_is_taken_by_every_task(self):
        from .sheet_sync import _ingest_row

        profile = UserProfile.objects.create(
            email="cell-style@example.com", name="Cell Style", role="EMPLOYEE", access_modules=[]
        )
        first = WorkItem.objects.create(
            creator=profile,
            executor=profile,
            title="17h00: Nhiệm vụ có giờ",
            work_date=date(2026, 9, 15),
            daily_order=1,
            start_time=time(17),
            priority="high",
            time_prefix_in_title=True,
            sheet_emphasis=True,
            title_format_runs=[{"startIndex": 0, "bold": True, "italic": True}],
            source_sheet_row=5001,
        )
        second = WorkItem.objects.create(
            creator=profile,
            executor=profile,
            title="Nhiệm vụ thường",
            work_date=date(2026, 9, 15),
            daily_order=2,
            priority="high",
            sheet_emphasis=True,
            title_format_runs=[{"startIndex": 0, "bold": True, "italic": True}],
            source_sheet_row=5001,
        )
        row = [
            "Ba", "15/09/2026", "38", "Cell Style",
            "1. 17h00: Nhiệm vụ có giờ\n2. Nhiệm vụ thường", "", "", "",
            "REC-CELL-STYLE", "", "",
        ]
        capture = _task_format_runs_from_cell({
            "formattedValue": row[4],
            "effectiveFormat": {"textFormat": {"bold": True, "italic": True}},
            "textFormatRuns": [],
        })

        _ingest_row(5001, row, date(2026, 9, 15), task_format_runs=capture)

        first.refresh_from_db()
        second.refresh_from_db()
        bold = [{"startIndex": 0, "bold": True, "italic": True}]
        self.assertEqual((first.priority, first.sheet_emphasis, first.title_format_runs), ("high", True, bold))
        self.assertEqual((second.priority, second.sheet_emphasis, second.title_format_runs), ("high", True, bold))

    def test_sheet_rich_text_captures_italic_and_title_local_runs(self):
        content = "1. Nhiệm vụ đậm\n2. Nhiệm vụ nghiêng\n3. Nhiệm vụ thường"
        second_title = len("1. Nhiệm vụ đậm\n2. ")
        second_italic_end = second_title + len("Nhiệm vụ nghiêng")
        formats = _task_format_runs_from_cell({
            "formattedValue": content,
            "userEnteredFormat": {"textFormat": {"bold": False, "italic": False}},
            "textFormatRuns": [
                {"startIndex": len("1. "), "format": {"bold": True}},
                {"startIndex": len("1. Nhiệm vụ đậm\n2. "), "format": {"bold": False}},
                {"startIndex": second_title, "format": {"italic": True}},
                {"startIndex": second_italic_end, "format": {"italic": False}},
                {"startIndex": len("1. Nhiệm vụ đậm\n2. Nhiệm vụ nghiêng\n3. "), "format": {"bold": False, "italic": False}},
            ],
        })

        self.assertEqual(formats[0], [{"startIndex": 0, "bold": True, "italic": False}])
        self.assertEqual(formats[1][0], {"startIndex": 0, "bold": False, "italic": True})
        self.assertEqual(formats[2], [])

    def test_explicit_web_runs_reset_each_task_after_a_bold_first_task(self):
        class Item:
            def __init__(self, title, runs):
                self.title = title
                self.title_format_runs = runs

        content = "1. 8h00: Nhiệm vụ đầu\n2. Nhiệm vụ hai\n3. Nhiệm vụ ba"
        runs = _build_content_format_runs(content, [
            Item("8h00: Nhiệm vụ đầu", [{"startIndex": 0, "bold": True, "italic": True}]),
            Item("Nhiệm vụ hai", []),
            Item("Nhiệm vụ ba", []),
        ])

        by_index = {run["startIndex"]: run["format"] for run in runs}
        self.assertEqual(by_index[0], {"bold": False, "italic": False})
        self.assertEqual(by_index[len("1. ")], {"bold": True, "italic": True})
        self.assertEqual(by_index[len("1. 8h00: Nhiệm vụ đầu\n")], {"bold": False, "italic": False})
        self.assertEqual(by_index[len("1. 8h00: Nhiệm vụ đầu\n2. Nhiệm vụ hai\n")], {"bold": False, "italic": False})

    def test_sheet_format_runs_are_persisted_per_task_and_drive_priority(self):
        from .sheet_sync import _ingest_row

        UserProfile.objects.create(
            email="rich-sheet@example.com", name="Rich Sheet", role="EMPLOYEE", access_modules=[]
        )
        row = [
            "Ba", "15/09/2026", "38", "Rich Sheet",
            "1. 8h00: Việc đậm\n2. Việc thường", "", "", "",
            "REC-RICH-SHEET", "", "",
        ]
        _ingest_row(5001, row, date(2026, 9, 15), task_format_runs=[
            [{"startIndex": 0, "bold": True, "italic": True}],
            [],
        ])

        items = list(WorkItem.objects.filter(source_sheet_row=5001).order_by("daily_order"))
        self.assertEqual(len(items), 2)
        self.assertEqual((items[0].priority, items[0].title_format_runs), (
            "high", [{"startIndex": 0, "bold": True, "italic": True}]
        ))
        self.assertEqual((items[1].priority, items[1].title_format_runs), ("medium", []))

    def test_sheet_emphasis_overrides_time_priority_and_survives_reingest(self):
        from .sheet_sync import _ingest_row

        UserProfile.objects.create(
            email="sheet-priority@example.com", name="Sheet Priority", role="EMPLOYEE", access_modules=[]
        )
        row = [
            "Ba", "15/09/2026", "38", "Sheet Priority", "1. 8h00: Việc đã bỏ đậm",
            "", "", "", "REC-SHEET-PRIORITY", "", "",
        ]

        _ingest_row(5001, row, date(2026, 9, 15), task_emphasis=[True])
        item = WorkItem.objects.get(source_sheet_row=5001)
        self.assertEqual((item.priority, item.sheet_emphasis), ("high", True))

        _ingest_row(5001, row, date(2026, 9, 15), task_emphasis=[False])
        item.refresh_from_db()
        self.assertEqual((item.priority, item.sheet_emphasis), ("medium", False))

        _ingest_row(5001, row, date(2026, 9, 15))
        item.refresh_from_db()
        self.assertEqual((item.priority, item.sheet_emphasis), ("medium", False))

    def test_future_roster_row_resolves_employee_without_hidden_id(self):
        from work_schedule.sheet_sync import _row_employee_email

        self.assertEqual(
            _row_employee_email(["Hai", "14/09/2026", "38", "6. Phong"]),
            "phongnt@fermat.edu.vn",
        )

    def test_new_employee_resolves_dynamically_by_code_or_unique_roster_name(self):
        from work_schedule.sheet_sync import _row_employee_email, _sheet_employee_code

        profile = UserProfile.objects.create(
            email="new.an@fermat.edu.vn",
            name="Nguyễn Văn An",
            employee_code="FT-NEW-AN",
            employment_status="ACTIVE",
        )
        self.assertEqual(
            _row_employee_email(["Hai", "14/09/2026", "38", "11. An"]),
            profile.email,
        )
        self.assertEqual(
            _row_employee_email(["Hai", "14/09/2026", "38", "11. An", "", "", "", "FT-NEW-AN"]),
            profile.email,
        )
        self.assertEqual(_sheet_employee_code(profile.email), "FT-NEW-AN")

        no_code = UserProfile.objects.create(
            email="new.no-code@fermat.edu.vn",
            name="Nhân sự chưa có mã",
            employment_status="ACTIVE",
        )
        self.assertEqual(_sheet_employee_code(no_code.email), no_code.email)

    def test_identical_tasks_in_one_sheet_cell_are_collapsed(self):
        tasks = _unique_sheet_tasks(parse_sheet_tasks(
            "1. Tập huấn B3, B4 TH Kim Đồng\n"
            "2. 08:30: Tập huấn B3, B4 TH Kim Đồng\n"
            "3. Chuẩn bị tài liệu"
        ))

        self.assertEqual([task.title for task in tasks], [
            "08:30: Tập huấn B3, B4 TH Kim Đồng",
            "Chuẩn bị tài liệu",
        ])
        self.assertEqual(tasks[0].start_time.isoformat(timespec="minutes"), "08:30")

    def test_apps_script_utc_date_is_converted_to_the_local_sheet_date(self):
        from .sheet_sync import _parse_date

        self.assertEqual(_parse_date("2026-09-08T17:00:00.000Z").isoformat(), "2026-09-09")

    def test_assessment_is_aligned_by_occurrence_and_custom_note_does_not_complete(self):
        notes = assessment_notes("1. Đang chờ ký\n2. Hoàn thành", 3)
        self.assertEqual(notes, ["Đang chờ ký", "Hoàn thành", ""])
        self.assertEqual(status_from_note(notes[0], False), "doing")
        self.assertEqual(status_from_note(notes[1], False), "completed")
        self.assertEqual(status_from_note("", True), "todo")
        self.assertEqual(assessment_notes("2. Hoàn thành", 3), ["", "Hoàn thành", ""])


# These classes use September 2026 dates. The web keeps three months
# (RETENTION_MONTHS), so from December 2026 their items fell outside the window
# and the tests broke with the calendar. Pin the retention "today" to the month
# the fixtures describe; the code under test is untouched.
fixed_retention_today = mock.patch('work_schedule.retention.timezone', SimpleNamespace(localdate=lambda: date(2026, 9, 30)))


@fixed_retention_today
class WorkScheduleApiTests(TestCase):
    def profile(self, email, role="EMPLOYEE"):
        user = get_user_model().objects.create_user(username=email, email=email, password="StrongPassword9921")
        profile = UserProfile.objects.create(email=email, name=email.split("@", 1)[0], role=role, access_modules=[])
        return profile, Token.objects.create(user=user).key

    def request(self, token, method, path, payload=None):
        return getattr(self.client, method)(
            path, payload or {}, content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {token}"
        )

    def setUp(self):
        self.executor, self.executor_token = self.profile("executor@example.com")
        self.supporter, self.supporter_token = self.profile("supporter@example.com")
        self.manager, self.manager_token = self.profile("manager@example.com", "MANAGER")

    def create_item(self):
        response = self.request(self.manager_token, "post", "/api/work-schedule/items", {
            "title": "Hoàn thiện báo cáo",
            "date": "2026-09-07",
            "executorEmail": self.executor.email,
            "supporterEmails": [self.supporter.email],
            "managerEmails": [self.manager.email],
            "priority": "high",
        })
        self.assertEqual(response.status_code, 201, response.data)
        return response.json()["item"]

    def test_item_is_visible_with_relationship_specific_titles(self):
        item = self.create_item()
        executor = self.request(self.executor_token, "get", "/api/work-schedule/items").json()["items"][0]
        supporter = self.request(self.supporter_token, "get", "/api/work-schedule/items").json()["items"][0]
        manager = self.request(self.manager_token, "get", "/api/work-schedule/items").json()["items"][0]
        self.assertEqual(executor["displayTitle"], "Hoàn thiện báo cáo")
        self.assertEqual(supporter["displayTitle"], "Hỗ trợ/theo dõi: Hoàn thiện báo cáo")
        self.assertEqual(manager["displayTitle"], "Quản lý: Hoàn thiện báo cáo")
        self.assertEqual(item["executor"]["email"], self.executor.email)

    def test_manager_revision_keeps_completed_item_and_creates_next_day_item(self):
        item = self.create_item()
        completed = self.request(self.executor_token, "patch", f"/api/work-schedule/items/{item['id']}", {
            "title": item["title"], "date": item["date"], "executorEmail": self.executor.email,
            "supporterEmails": [self.supporter.email], "managerEmails": [self.manager.email], "status": "completed",
        })
        self.assertEqual(completed.status_code, 200, completed.data)
        manager_view = self.request(self.manager_token, "get", "/api/work-schedule/items").json()["items"][0]
        self.assertEqual(manager_view["displayStatus"], "todo")
        self.assertTrue(manager_view["displayTitle"].startswith("Kiểm tra kết quả công việc:"))

        revise = self.request(self.manager_token, "post", f"/api/work-schedule/items/{item['id']}/review", {
            "action": "request_revision", "reviewPercent": 70, "reviewNote": "Bổ sung số liệu",
        })
        self.assertEqual(revise.status_code, 200, revise.data)
        rows = self.request(self.executor_token, "get", "/api/work-schedule/items").json()["items"]
        original = next(row for row in rows if row["id"] == item["id"])
        revision = next(row for row in rows if row["id"] != item["id"])
        self.assertEqual(original["status"], "completed")
        self.assertEqual(original["date"], "2026-09-07")
        self.assertFalse(original["canEdit"])
        self.assertFalse(original["canReview"])
        self.assertEqual(revision["status"], "doing")
        self.assertEqual(revision["date"], "2026-09-08")
        self.assertEqual(revision["revisionOfId"], item["id"])
        self.assertTrue(revision["displayTitle"].startswith("Bổ sung:"))

        WorkItem.objects.filter(pk=revision["id"]).update(status="completed")
        confirm = self.request(self.manager_token, "post", f"/api/work-schedule/items/{revision['id']}/review", {
            "action": "confirm", "reviewPercent": 100,
        })
        self.assertEqual(confirm.status_code, 200, confirm.data)
        self.assertEqual(confirm.json()["item"]["status"], "reviewed")

    def test_items_are_numbered_per_executor_and_date_and_renumber_after_move(self):
        first = self.create_item()
        second = self.request(self.executor_token, "post", "/api/work-schedule/items", {
            "title": "Việc thứ hai", "date": "2026-09-07", "executorEmail": self.executor.email,
            "supporterEmails": [], "managerEmails": [],
        }).json()["item"]
        self.assertEqual(first["dailyOrder"], 1)
        self.assertEqual(second["dailyOrder"], 2)

        moved = self.request(self.executor_token, "patch", f"/api/work-schedule/items/{first['id']}", {
            "title": first["title"], "date": "2026-09-08", "executorEmail": self.executor.email,
            "supporterEmails": [self.supporter.email], "managerEmails": [self.manager.email], "status": "todo",
        })
        self.assertEqual(moved.status_code, 200, moved.data)
        self.assertEqual(moved.json()["item"]["dailyOrder"], 1)
        self.assertEqual(WorkItem.objects.get(pk=second["id"]).daily_order, 1)

    def test_web_changes_are_added_to_sheet_outbox(self):
        self.create_item()
        self.assertTrue(WorkScheduleSheetChange.objects.filter(
            executor_email=self.executor.email,
            work_date="2026-09-07",
            status=WorkScheduleSheetChange.STATUS_PENDING,
        ).exists())

    def test_web_grid_persists_and_returns_title_format_runs(self):
        response = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": "2026-09-07",
            "items": [{
                "title": "Nhiệm vụ đầu",
                "progressNote": "",
                "dailyOrder": 1,
                "formatRuns": [{"startIndex": 0, "bold": True, "italic": False}],
            }],
        })
        self.assertEqual(response.status_code, 200, response.data)
        item = WorkItem.objects.get(executor=self.executor, work_date="2026-09-07")
        self.assertEqual(item.title_format_runs, [{"startIndex": 0, "bold": True, "italic": False}])
        self.assertEqual(response.json()["items"][0]["formatRuns"], item.title_format_runs)

        cleared = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": "2026-09-07",
            "items": [{"id": item.pk, "title": item.title, "dailyOrder": 1, "formatRuns": []}],
        })
        self.assertEqual(cleared.status_code, 200, cleared.data)
        item.refresh_from_db()
        self.assertEqual(item.title_format_runs, [])

    def test_web_grid_can_clear_bold_that_originated_in_the_sheet(self):
        item = WorkItem.objects.create(
            creator=self.executor,
            executor=self.executor,
            title="Việc bị in đậm lây từ nhiệm vụ trước",
            work_date="2026-09-07",
            daily_order=1,
            priority="high",
            sheet_emphasis=True,
            title_format_runs=[{"startIndex": 0, "bold": True, "italic": True}],
        )

        cleared = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": "2026-09-07",
            "items": [{"id": item.pk, "title": item.title, "dailyOrder": 1, "formatRuns": []}],
        })

        self.assertEqual(cleared.status_code, 200, cleared.data)
        item.refresh_from_db()
        self.assertEqual(item.title_format_runs, [])
        self.assertEqual((item.sheet_emphasis, item.priority), (False, "medium"))
        self.assertEqual(cleared.json()["items"][0]["formatRuns"], [])

    def test_repair_command_clears_emphasis_inherited_from_the_previous_task(self):
        from django.core.management import call_command

        timed = WorkItem.objects.create(
            creator=self.executor, executor=self.executor, title="8h00: Họp giao ban",
            work_date="2026-09-14", daily_order=1, priority="high", start_time="08:00",
            time_prefix_in_title=True, sheet_emphasis=True,
            title_format_runs=[{"startIndex": 0, "bold": True, "italic": True}],
        )
        leaked = WorkItem.objects.create(
            creator=self.executor, executor=self.executor, title="Soạn tài liệu",
            work_date="2026-09-14", daily_order=2, priority="high", sheet_emphasis=True,
            title_format_runs=[{"startIndex": 0, "bold": True, "italic": True}],
        )
        also_leaked = WorkItem.objects.create(
            creator=self.executor, executor=self.executor, title="Gửi báo cáo",
            work_date="2026-09-14", daily_order=3, priority="high", sheet_emphasis=True,
            title_format_runs=[{"startIndex": 0, "bold": True, "italic": True}],
        )

        call_command("repair_leaked_task_emphasis", "--apply", stdout=StringIO())

        for item in (timed, leaked, also_leaked):
            item.refresh_from_db()
        self.assertEqual(
            (timed.priority, timed.sheet_emphasis, timed.title_format_runs),
            ("high", True, [{"startIndex": 0, "bold": True, "italic": True}]),
        )
        for item in (leaked, also_leaked):
            self.assertEqual(
                (item.priority, item.sheet_emphasis, item.title_format_runs),
                ("medium", None, []),
            )

    def test_repair_command_keeps_a_standalone_bold_task(self):
        from django.core.management import call_command

        plain = WorkItem.objects.create(
            creator=self.executor, executor=self.executor, title="Việc thường",
            work_date="2026-09-14", daily_order=1, priority="medium", title_format_runs=[],
        )
        bold = WorkItem.objects.create(
            creator=self.executor, executor=self.executor, title="Việc quan trọng",
            work_date="2026-09-14", daily_order=2, priority="high", sheet_emphasis=True,
            title_format_runs=[{"startIndex": 0, "bold": True, "italic": True}],
        )

        call_command("repair_leaked_task_emphasis", "--apply", stdout=StringIO())

        plain.refresh_from_db()
        bold.refresh_from_db()
        self.assertEqual(plain.priority, "medium")
        self.assertEqual(
            (bold.priority, bold.sheet_emphasis, bold.title_format_runs),
            ("high", True, [{"startIndex": 0, "bold": True, "italic": True}]),
        )

    def test_delete_requires_no_password_and_batch_status_is_supported(self):
        first = self.create_item()
        second = self.request(self.executor_token, "post", "/api/work-schedule/items", {
            "title": "Việc cá nhân", "date": "2026-09-07", "executorEmail": self.executor.email,
            "supporterEmails": [], "managerEmails": [],
        }).json()["item"]
        batch = self.request(self.executor_token, "post", "/api/work-schedule/items/batch", {
            "ids": [second["id"]], "action": "status", "status": "doing",
        })
        self.assertEqual(batch.status_code, 200, batch.data)
        self.assertEqual(WorkItem.objects.get(pk=second["id"]).status, "doing")
        deleted = self.request(self.manager_token, "delete", f"/api/work-schedule/items/{first['id']}")
        self.assertEqual(deleted.status_code, 200, deleted.data)
        self.assertFalse(WorkItem.objects.filter(pk=first["id"]).exists())

    def test_executor_can_delete_work_assigned_by_manager(self):
        item = self.create_item()
        executor_view = self.request(
            self.executor_token, "get", f"/api/work-schedule/items/{item['id']}"
        ).json()
        self.assertTrue(executor_view["canDelete"])

        deleted = self.request(
            self.executor_token, "delete", f"/api/work-schedule/items/{item['id']}"
        )
        self.assertEqual(deleted.status_code, 200, deleted.data)
        self.assertFalse(WorkItem.objects.filter(pk=item["id"]).exists())

    def test_executor_can_delete_manager_assigned_work_from_day_table(self):
        item = self.create_item()

        deleted = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": item["date"],
            "items": [],
            "deleteIds": [item["id"]],
        })

        self.assertEqual(deleted.status_code, 200, deleted.data)
        self.assertFalse(WorkItem.objects.filter(pk=item["id"]).exists())

    def test_executor_can_delete_manager_assigned_training_work_from_day_table(self):
        from digital_training.models import TrainingSession

        session = TrainingSession.objects.create(
            title="Tập huấn B3 TH Kim Đồng",
            session_date="2026-09-12",
            start_time=time(7, 30),
            end_time=time(12, 30),
            source=TrainingSession.SOURCE_WORK_SCHEDULE,
        )
        item = WorkItem.objects.create(
            creator=self.manager,
            executor=self.executor,
            title=session.title,
            work_date=session.session_date,
            training_session=session,
            daily_order=1,
        )
        item.managers.add(self.manager)

        deleted = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": str(item.work_date),
            "items": [],
            "deleteIds": [item.id],
        })

        self.assertEqual(deleted.status_code, 200, deleted.data)
        self.assertFalse(WorkItem.objects.filter(pk=item.id).exists())
        self.assertTrue(TrainingSession.objects.filter(pk=session.id).exists())

    def test_progress_note_can_be_updated_independently_in_any_status(self):
        item = self.create_item()
        WorkItem.objects.filter(pk=item["id"]).update(status="reviewed", reviewed_at=timezone.now())
        response = self.request(self.executor_token, "patch", f"/api/work-schedule/items/{item['id']}", {
            "progressNote": "Đang chờ Ms Phương xác nhận bản in",
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.json()["item"]["progressNote"], "Đang chờ Ms Phương xác nhận bản in")

    def test_day_table_edit_keeps_status_and_creates_numbered_new_task(self):
        first = self.create_item()
        second = self.request(self.executor_token, "post", "/api/work-schedule/items", {
            "title": "Nhiệm vụ đã hoàn thành", "date": "2026-09-07",
            "executorEmail": self.executor.email, "supporterEmails": [], "managerEmails": [],
            "status": "completed",
        }).json()["item"]

        response = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": "2026-09-07",
            "items": [
                {"id": first["id"], "title": "Hoàn thiện báo cáo đã sửa", "progressNote": "Đang chờ duyệt"},
                {"id": second["id"], "title": second["title"], "progressNote": "Đã gửi bản chính"},
                {"title": "Nhiệm vụ nhập từ dòng số 3", "progressNote": ""},
            ],
        })
        self.assertEqual(response.status_code, 200, response.data)
        first_row = WorkItem.objects.get(pk=first["id"])
        second_row = WorkItem.objects.get(pk=second["id"])
        new_row = WorkItem.objects.get(title="Nhiệm vụ nhập từ dòng số 3", executor=self.executor)
        self.assertEqual(first_row.status, "todo")
        self.assertEqual(first_row.progress_note, "Đang chờ duyệt")
        self.assertEqual(second_row.status, "completed")
        self.assertEqual(second_row.progress_note, "Đã gửi bản chính")
        self.assertEqual(new_row.status, "todo")
        self.assertEqual(new_row.executor, self.executor)
        self.assertEqual(new_row.daily_order, 3)

    def test_day_table_edit_can_confirm_completion_directly(self):
        item = self.create_item()
        response = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": item["date"],
            "items": [{
                "id": item["id"],
                "title": item["title"],
                "progressNote": "Hoàn thành",
                "status": "completed",
            }],
        })
        self.assertEqual(response.status_code, 200, response.data)
        updated = WorkItem.objects.get(pk=item["id"])
        self.assertEqual(updated.status, "completed")
        self.assertEqual(updated.progress_note, "Hoàn thành")

    def test_manager_can_review_all_completed_tasks_once_for_the_day(self):
        self.executor.manager = self.manager
        self.executor.save(update_fields=["manager"])
        first = self.create_item()
        second = self.request(self.manager_token, "post", "/api/work-schedule/items", {
            "title": "Nhiệm vụ thứ hai", "date": first["date"],
            "executorEmail": self.executor.email, "supporterEmails": [],
            "managerEmails": [self.manager.email], "status": "completed",
        }).json()["item"]
        WorkItem.objects.filter(pk=first["id"]).update(status="completed")

        response = self.request(self.manager_token, "post", "/api/work-schedule/day", {
            "date": first["date"],
            "executorEmail": self.executor.email,
            "leaderAssessment": "Hoàn thành",
            "assessmentContext": "team",
            "items": [
                {"id": first["id"], "title": first["title"], "progressNote": "Hoàn thành", "status": "completed", "dailyOrder": 1},
                {"id": second["id"], "title": second["title"], "progressNote": "Hoàn thành", "status": "completed", "dailyOrder": 2},
            ],
        })

        self.assertEqual(response.status_code, 200, response.data)
        reviewed = WorkItem.objects.filter(pk__in=[first["id"], second["id"]])
        self.assertEqual(reviewed.filter(status="reviewed", review_percent=100, reviewed_by=self.manager).count(), 2)

    def test_manager_reviews_only_the_numbered_task_and_preserves_note(self):
        self.executor.manager = self.manager
        self.executor.save(update_fields=["manager"])
        first = self.create_item()
        second = self.request(self.manager_token, "post", "/api/work-schedule/items", {
            "title": "Nhiệm vụ thứ hai", "date": first["date"],
            "executorEmail": self.executor.email, "managerEmails": [self.manager.email],
        }).json()["item"]
        response = self.request(self.manager_token, "post", "/api/work-schedule/day", {
            "date": first["date"], "executorEmail": self.executor.email,
            "leaderAssessment": "2. Kết quả tốt",
            "assessmentContext": "team",
            "items": [
                {"id": first["id"], "title": first["title"], "dailyOrder": 1},
                {"id": second["id"], "title": second["title"], "dailyOrder": 2},
            ],
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(WorkItem.objects.get(pk=first["id"]).status, "todo")
        reviewed = WorkItem.objects.get(pk=second["id"])
        self.assertEqual(reviewed.status, "reviewed")
        self.assertEqual(reviewed.review_note, "Kết quả tốt")
        self.assertEqual(_group_values(list(WorkItem.objects.filter(pk__in=[first["id"], second["id"]]).order_by("daily_order")))[2], "2. Kết quả tốt")

    def test_day_review_completion_confirms_unfinished_tasks(self):
        self.executor.manager = self.manager
        self.executor.save(update_fields=["manager"])
        item = self.create_item()
        response = self.request(self.manager_token, "post", "/api/work-schedule/day", {
            "date": item["date"],
            "executorEmail": self.executor.email,
            "leaderAssessment": "Hoàn thành",
            "assessmentContext": "team",
            "items": [{"id": item["id"], "title": item["title"], "progressNote": "", "status": "todo", "dailyOrder": 1}],
        })

        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(WorkItem.objects.get(pk=item["id"]).status, "reviewed")

    def test_personal_tasks_always_medium_but_keep_times(self):
        item = self.create_item()
        for title in ["[Lịch cá nhân] 7h00 - 9h30: Vắng mặt do có lịch học", "8h00: LỊCH RIÊNG đi học", "[Hỗ trợ] [Lịch cá nhân] 17h00: Việc riêng", "Lịch cá nhân không có giờ"]:
            response = self.request(self.manager_token, "post", "/api/work-schedule/day", {
                "date": item["date"], "executorEmail": self.executor.email,
                "items": [{"id": item["id"], "title": title, "dailyOrder": 1}],
            })
            self.assertEqual(response.status_code, 200, response.data)
            saved = WorkItem.objects.get(pk=item["id"])
            self.assertEqual(saved.priority, "medium")
            self.assertEqual(saved.title, title)
            if title.startswith("[Lịch cá nhân]"):
                self.assertEqual(saved.start_time, time(7))
                self.assertEqual(saved.end_time, time(9, 30))
            response = self.request(self.manager_token, "patch", f"/api/work-schedule/items/{item['id']}", {"priority": "high"})
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(WorkItem.objects.get(pk=item["id"]).priority, "medium")
        response = self.request(self.manager_token, "post", "/api/work-schedule/day", {
            "date": item["date"], "executorEmail": self.executor.email,
            "items": [{"id": item["id"], "title": "[Hỗ trợ] 8h00: Tập huấn", "dailyOrder": 1}],
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(WorkItem.objects.get(pk=item["id"]).priority, "high")

    def test_invalid_new_review_does_not_partially_save_other_tasks(self):
        item = self.create_item()
        response = self.request(self.manager_token, "post", "/api/work-schedule/day", {
            "date": item["date"], "executorEmail": self.executor.email,
            "items": [
                {"id": item["id"], "title": "Không được lưu một phần", "dailyOrder": 1},
                {"title": "Nhiệm vụ mới sai trạng thái", "status": "reviewed", "dailyOrder": 2},
            ],
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(WorkItem.objects.get(pk=item["id"]).title, item["title"])

    def test_manager_can_edit_reviewed_employee_content(self):
        item = self.create_item()
        WorkItem.objects.filter(pk=item["id"]).update(status="reviewed", review_percent=100, reviewed_at=timezone.now())
        response = self.request(self.manager_token, "post", "/api/work-schedule/day", {
            "date": item["date"], "executorEmail": self.executor.email,
            "items": [{"id": item["id"], "title": "Nội dung quản lý chỉnh sửa", "status": "reviewed", "dailyOrder": 1}],
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(WorkItem.objects.get(pk=item["id"]).title, "Nội dung quản lý chỉnh sửa")
        response = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": item["date"], "items": [{"id": item["id"], "title": "Nhân viên sửa sau review"}],
        })
        self.assertEqual(response.status_code, 403)

    def test_personal_table_cannot_submit_reviews_even_for_admin(self):
        item = self.create_item()
        admin, admin_token = self.profile("review-admin@example.com", "ADMIN")
        for token in [self.executor_token, self.manager_token, admin_token]:
            for context in [None, "personal"]:
                with self.subTest(context=context):
                    response = self.request(token, "post", "/api/work-schedule/day", {
                        "date": item["date"], "executorEmail": self.executor.email,
                        "leaderAssessment": "Hoàn thành", "assessmentContext": context,
                        "items": [{"id": item["id"], "title": "Không được thay đổi"}],
                    })
                    self.assertEqual(response.status_code, 403)
        response = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": item["date"], "assessmentContext": "team", "leaderAssessment": "",
            "items": [{"id": item["id"], "title": item["title"]}],
        })
        self.assertEqual(response.status_code, 403)
        self.assertEqual(WorkItem.objects.get(pk=item["id"]).title, item["title"])

    def test_team_table_clears_review_and_reload_stays_empty(self):
        self.executor.manager = self.manager
        self.executor.save(update_fields=["manager"])
        item = self.create_item()
        for text in ["Hoàn thành", ""]:
            response = self.request(self.manager_token, "post", "/api/work-schedule/day", {
                "date": item["date"], "executorEmail": self.executor.email,
                "assessmentContext": "team", "leaderAssessment": text,
                "items": [{"id": item["id"], "title": item["title"], "dailyOrder": 1}],
            })
            self.assertEqual(response.status_code, 200, response.data)
        saved = WorkItem.objects.get(pk=item["id"])
        self.assertEqual(saved.status, "completed")
        self.assertIsNone(saved.review_percent)
        self.assertEqual(saved.review_note, "")
        self.assertIsNone(saved.reviewed_at)
        self.assertIsNone(saved.reviewed_by)
        self.assertEqual(_group_values([saved])[2], "")
        reloaded = self.request(self.manager_token, "get", f"/api/work-schedule/items/{item['id']}").json()
        self.assertIsNone(reloaded["reviewPercent"])
        self.assertEqual(reloaded["reviewNote"], "")

    def test_removing_one_numbered_review_preserves_the_other(self):
        first, second = self.create_item(), self.create_item()
        for text in ["Hoàn thành", "2. Tốt"]:
            response = self.request(self.manager_token, "post", "/api/work-schedule/day", {
                "date": first["date"], "executorEmail": self.executor.email,
                "assessmentContext": "team", "leaderAssessment": text,
                "items": [{"id": item["id"], "title": item["title"], "dailyOrder": order}
                          for order, item in enumerate([first, second], 1)],
            })
            self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(WorkItem.objects.get(pk=first["id"]).review_percent)
        self.assertEqual(WorkItem.objects.get(pk=first["id"]).status, "completed")
        self.assertEqual(WorkItem.objects.get(pk=second["id"]).review_note, "Tốt")

    def test_day_table_edit_can_delete_a_removed_numbered_task(self):
        first = self.create_item()
        second = self.request(self.executor_token, "post", "/api/work-schedule/items", {
            "title": "Nhiệm vụ cần xóa", "date": first["date"],
            "executorEmail": self.executor.email, "supporterEmails": [], "managerEmails": [],
        }).json()["item"]
        response = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": first["date"],
            "items": [{"id": first["id"], "title": first["title"], "progressNote": ""}],
            "deleteIds": [second["id"]],
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertFalse(WorkItem.objects.filter(pk=second["id"]).exists())
        self.assertEqual(WorkItem.objects.get(pk=first["id"]).daily_order, 1)

    def test_day_table_edit_updates_number_order_for_drag_views(self):
        first = self.create_item()
        second = self.request(self.executor_token, "post", "/api/work-schedule/items", {
            "title": "Nhiệm vụ thứ hai", "date": first["date"],
            "executorEmail": self.executor.email, "supporterEmails": [], "managerEmails": [],
        }).json()["item"]
        response = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": first["date"],
            "executorEmail": self.executor.email,
            "items": [
                {"id": first["id"], "title": first["title"], "progressNote": "", "dailyOrder": 2},
                {"id": second["id"], "title": second["title"], "progressNote": "", "dailyOrder": 1},
            ],
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(WorkItem.objects.get(pk=first["id"]).daily_order, 2)
        self.assertEqual(WorkItem.objects.get(pk=second["id"]).daily_order, 1)

    def test_direct_manager_can_edit_report_schedule_and_create_for_report(self):
        self.executor.manager = self.manager
        self.executor.save(update_fields=["manager"])
        existing = self.request(self.executor_token, "post", "/api/work-schedule/items", {
            "title": "Việc nhân viên tự tạo", "date": "2026-09-07",
            "executorEmail": self.executor.email, "supporterEmails": [], "managerEmails": [],
        }).json()["item"]
        response = self.request(self.manager_token, "post", "/api/work-schedule/day", {
            "date": "2026-09-07", "executorEmail": self.executor.email,
            "items": [
                {"id": existing["id"], "title": "Việc đã được quản lý sửa", "progressNote": "", "dailyOrder": 1},
                {"title": "Việc quản lý giao thêm", "progressNote": "", "dailyOrder": 2},
            ],
        })
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(WorkItem.objects.filter(executor=self.executor, title="Việc đã được quản lý sửa").exists())
        created = WorkItem.objects.get(executor=self.executor, title="Việc quản lý giao thêm")
        self.assertTrue(created.managers.filter(pk=self.manager.pk).exists())

    def test_day_table_rejects_duplicate_or_out_of_range_numbers(self):
        first = self.create_item()
        duplicate = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": first["date"], "executorEmail": self.executor.email,
            "items": [
                {"id": first["id"], "title": first["title"], "progressNote": "", "dailyOrder": 1},
                {"title": "Trùng số", "progressNote": "", "dailyOrder": 1},
            ],
        })
        self.assertEqual(duplicate.status_code, 400, duplicate.data)
        invalid = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": first["date"], "executorEmail": self.executor.email,
            "items": [{"id": first["id"], "title": first["title"], "progressNote": "", "dailyOrder": 101}],
        })
        self.assertEqual(invalid.status_code, 400, invalid.data)


    def test_batch_date_and_people_assignment_are_supported(self):
        first = self.create_item()
        second = self.request(self.manager_token, "post", "/api/work-schedule/items", {
            "title": "Việc thứ hai", "date": "2026-09-07", "executorEmail": self.executor.email,
            "supporterEmails": [], "managerEmails": [self.manager.email],
        }).json()["item"]
        moved = self.request(self.manager_token, "post", "/api/work-schedule/items/batch", {
            "ids": [first["id"], second["id"]], "action": "date", "date": "2026-09-09",
        })
        self.assertEqual(moved.status_code, 200, moved.data)
        self.assertFalse(WorkItem.objects.filter(id__in=[first["id"], second["id"]]).exclude(work_date="2026-09-09").exists())

        observer, _ = self.profile("observer@example.com")
        assigned = self.request(self.manager_token, "post", "/api/work-schedule/items/batch", {
            "ids": [first["id"], second["id"]], "action": "add_supporters", "emails": [observer.email],
        })
        self.assertEqual(assigned.status_code, 200, assigned.data)
        self.assertEqual(WorkItem.objects.filter(id__in=[first["id"], second["id"]], supporters=observer).count(), 2)

        added_manager = self.request(self.executor_token, "post", "/api/work-schedule/items/batch", {
            "ids": [first["id"], second["id"]], "action": "add_managers", "emails": [observer.email],
        })
        self.assertEqual(added_manager.status_code, 200, added_manager.data)
        self.assertEqual(WorkItem.objects.filter(id__in=[first["id"], second["id"]], managers=observer).count(), 2)

    def test_manager_can_assign_one_task_to_multiple_direct_reports_atomically(self):
        second_executor, _ = self.profile("second-executor@example.com")
        self.executor.manager = self.manager
        self.executor.save(update_fields=["manager"])
        second_executor.manager = self.manager
        second_executor.save(update_fields=["manager"])

        response = self.request(self.manager_token, "post", "/api/work-schedule/items", {
            "title": "Chuẩn bị tài liệu chung",
            "date": "2026-09-10",
            "executorEmails": [self.executor.email, second_executor.email],
            "supporterEmails": [],
            "managerEmails": [],
        })

        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(len(response.json()["items"]), 2)
        created = WorkItem.objects.filter(title="Chuẩn bị tài liệu chung").order_by("executor_id")
        self.assertEqual(created.count(), 2)
        self.assertTrue(all(not item.managers.exists() for item in created))
        employee_rows = self.request(self.executor_token, "get", "/api/work-schedule/items").json()["items"]
        self.assertIn(self.executor.email, [row["executor"]["email"] for row in employee_rows if row["title"] == "Chuẩn bị tài liệu chung"])

        defaulted = self.request(self.manager_token, "post", "/api/work-schedule/items", {
            "title": "Việc dùng người giao mặc định", "date": "2026-09-10",
            "executorEmails": [self.executor.email], "supporterEmails": [],
        })
        self.assertEqual(defaulted.status_code, 201, defaulted.data)
        self.assertTrue(WorkItem.objects.get(title="Việc dùng người giao mặc định").managers.filter(email=self.manager.email).exists())

        outsider, _ = self.profile("outsider@example.com")
        rejected = self.request(self.manager_token, "post", "/api/work-schedule/items", {
            "title": "Không được tạo dở dang",
            "date": "2026-09-10",
            "executorEmails": [self.executor.email, outsider.email],
            "supporterEmails": [],
            "managerEmails": [],
        })
        self.assertEqual(rejected.status_code, 403, rejected.data)
        self.assertFalse(WorkItem.objects.filter(title="Không được tạo dở dang").exists())

    @override_settings(WORK_SCHEDULE_TRAINING_PROJECTION_ENABLED=True, TRAINING_WORK_SCHEDULE_PROJECTION_ENABLED=True)
    def test_training_schedule_syncs_both_ways_with_three_hour_duration(self):
        response = self.request(self.manager_token, "post", "/api/work-schedule/items", {
            "title": "Tập huấn B1 TH Trung Văn", "date": "2026-09-15",
            "startTime": "17:00", "executorEmail": self.executor.email,
            "supporterEmails": [self.supporter.email], "managerEmails": [self.manager.email],
            "label": "Tập huấn",
        })
        self.assertEqual(response.status_code, 201, response.data)
        item = WorkItem.objects.select_related("training_session").get(pk=response.json()["item"]["id"])
        self.assertIsNotNone(item.training_session_id)
        self.assertEqual(item.training_session.source, "work_schedule")
        self.assertEqual(item.end_time.isoformat(timespec="minutes"), "20:00")
        self.assertEqual(item.training_session.end_time.isoformat(timespec="minutes"), "20:00")

        session = item.training_session
        session.session_date = "2026-09-16"
        session.status = "completed"
        session.save()
        sync_work_item_from_training(session, self.manager)
        item.refresh_from_db()
        self.assertEqual(item.work_date.isoformat(), "2026-09-16")
        self.assertEqual(item.status, "completed")

    @override_settings(WORK_SCHEDULE_TRAINING_PROJECTION_ENABLED=True, TRAINING_WORK_SCHEDULE_PROJECTION_ENABLED=True)
    def test_training_schedule_preserves_an_explicit_end_time_when_edited(self):
        from digital_training.models import TrainingSession

        session = TrainingSession.objects.create(
            title="Buổi 3 · TH Kim Đồng",
            session_date="2026-09-12",
            start_time=time(7, 30),
            end_time=time(10, 30),
            instructor_name=self.executor.name,
        )
        sync_work_item_from_training(session, self.manager)

        session.start_time = time(8, 15)
        session.end_time = time(11, 45)
        session.save(update_fields=["start_time", "end_time"])
        sync_work_item_from_training(session, self.manager)

        session.refresh_from_db()
        item = WorkItem.objects.get(training_session=session)
        self.assertEqual(session.start_time.isoformat(timespec="minutes"), "08:15")
        self.assertEqual(session.end_time.isoformat(timespec="minutes"), "11:45")
        self.assertEqual(item.start_time.isoformat(timespec="minutes"), "08:15")
        self.assertEqual(item.end_time.isoformat(timespec="minutes"), "11:45")

    def test_digital_training_session_does_not_appear_on_the_personal_schedule(self):
        """Đào tạo số and Lịch làm việc are separate calendars.

        Creating a "buổi tập huấn" in Đào tạo số used to mirror itself onto the
        instructor's personal schedule, which filled Lịch cá nhân with rows the
        owner never wrote and could not tell apart.
        """
        from digital_training.models import TrainingSession

        trainer, trainer_token = self.profile("trainer@example.com", "ADMIN")
        trainer.access_modules = ["digital-training", "work-schedule"]
        trainer.save(update_fields=["access_modules"])
        response = self.request(trainer_token, "post", "/api/digital-training/sessions", {
            "title": "Tập huấn TH Kim Đồng",
            "date": "2026-09-18",
            "start_time": "08:00",
            "end_time": "11:00",
            "instructor_name": self.executor.name,
        })
        self.assertEqual(response.status_code, 201, response.data)
        session = TrainingSession.objects.get(pk=response.json()["id"])
        # Guard against the payload silently not persisting, which would make
        # the assertion below pass for the wrong reason.
        self.assertEqual(session.session_date.isoformat(), "2026-09-18")
        self.assertFalse(
            WorkItem.objects.filter(training_session=session).exists(),
            "a Đào tạo số session must not create a row on the personal schedule",
        )

    @override_settings(TRAINING_WORK_SCHEDULE_PROJECTION_ENABLED=True)
    def test_deleting_a_mirrored_row_keeps_the_digital_training_session(self):
        """Removing the stray row must not delete the real Đào tạo số session."""
        from digital_training.models import TrainingSession

        session = TrainingSession.objects.create(
            title="Tập huấn TH Trung Văn",
            session_date="2026-09-19",
            start_time=time(8, 0),
            end_time=time(11, 0),
            instructor_name=self.executor.name,
        )
        item = sync_work_item_from_training(session, self.manager)
        self.assertIsNotNone(item)

        deleted = self.request(self.manager_token, "delete", f"/api/work-schedule/items/{item.pk}")
        self.assertEqual(deleted.status_code, 200, deleted.data)
        self.assertFalse(WorkItem.objects.filter(pk=item.pk).exists())
        self.assertTrue(
            TrainingSession.objects.filter(pk=session.pk).exists(),
            "deleting the work item must not delete a session owned by Đào tạo số",
        )

    @override_settings(WORK_SCHEDULE_TRAINING_PROJECTION_ENABLED=True)
    def test_deleting_a_work_schedule_owned_session_still_removes_it(self):
        """A session the work schedule itself created is still its to delete."""
        from digital_training.models import TrainingSession

        response = self.request(self.manager_token, "post", "/api/work-schedule/items", {
            "title": "Tập huấn B2 TH Cầu Giấy", "date": "2026-09-20",
            "startTime": "14:00", "executorEmail": self.executor.email,
            "supporterEmails": [], "managerEmails": [],
            "label": "Tập huấn",
        })
        self.assertEqual(response.status_code, 201, response.data)
        item = WorkItem.objects.get(pk=response.json()["item"]["id"])
        session_id = item.training_session_id
        self.assertIsNotNone(session_id)

        deleted = self.request(self.manager_token, "delete", f"/api/work-schedule/items/{item.pk}")
        self.assertEqual(deleted.status_code, 200, deleted.data)
        self.assertFalse(TrainingSession.objects.filter(pk=session_id).exists())

    def test_training_reference_inside_normal_task_does_not_create_session(self):
        response = self.request(self.executor_token, "post", "/api/work-schedule/items", {
            "title": "Gửi tài liệu sau tập huấn", "date": "2026-09-07",
            "executorEmail": self.executor.email, "supporterEmails": [], "managerEmails": [],
            "label": "Công việc",
        })
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIsNone(WorkItem.objects.get(pk=response.json()["item"]["id"]).training_session_id)

    def test_title_with_time_notation_is_preserved_verbatim(self):
        # The system must never reformat or strip text that users write as task titles.
        # Authored time remains verbatim in the title while also becoming
        # scheduling metadata and high priority.
        for raw_title, expected_start in [
            ("8h30: Họp triển khai", "08:30"),
            ("7:30 - 12:30", "07:30"),
            ("7h Họp nhóm", "07:00"),
        ]:
            with self.subTest(title=raw_title):
                response = self.request(self.executor_token, "post", "/api/work-schedule/items", {
                    "title": raw_title, "date": "2026-09-07",
                    "executorEmail": self.executor.email, "supporterEmails": [], "managerEmails": [],
                    "priority": "medium",
                })
                self.assertEqual(response.status_code, 201, response.data)
                item = WorkItem.objects.get(pk=response.json()["item"]["id"])
                self.assertEqual(item.title, raw_title)
                self.assertEqual(item.start_time.isoformat(timespec="minutes"), expected_start)
                self.assertEqual(item.priority, "high")
                self.assertTrue(item.time_prefix_in_title)
                item.delete()

    def test_direct_manager_can_edit_and_review_employee_authored_tasks(self):
        self.executor.manager = self.manager
        self.executor.save(update_fields=["manager"])
        item = WorkItem.objects.create(creator=self.executor, executor=self.executor,
                                      work_date=date(2026, 9, 15), title="Việc nhân viên nhập")
        response = self.request(self.manager_token, "get", "/api/work-schedule/team")
        task = next(row for row in response.data["items"] if row["id"] == item.pk)
        self.assertEqual(task["viewerRelation"], "team_viewer")
        self.assertTrue(task["canAssess"])
        response = self.request(self.manager_token, "post", "/api/work-schedule/day", {
            "date": "2026-09-15", "executorEmail": self.executor.email,
            "items": [{"id": item.pk, "title": "[Hỗ trợ] 8h00 - 10h30: Hỗ trợ tập huấn", "dailyOrder": 1}],
        })
        self.assertEqual(response.status_code, 200, response.data)
        item.refresh_from_db()
        self.assertEqual((item.start_time, item.end_time, item.priority), (time(8), time(10, 30), "high"))
        response = self.request(self.manager_token, "post", "/api/work-schedule/day", {
            "date": "2026-09-15", "executorEmail": self.executor.email,
            "items": [{"id": item.pk, "title": "[Hỗ trợ] Hỗ trợ tập huấn", "dailyOrder": 1}],
        })
        self.assertEqual(response.status_code, 200, response.data)
        item.refresh_from_db()
        self.assertEqual((item.start_time, item.end_time, item.priority, item.time_prefix_in_title), (None, None, "medium", False))

    def test_removing_authored_time_in_detail_clears_auto_priority(self):
        item = WorkItem.objects.create(creator=self.executor, executor=self.executor, work_date=date(2026, 9, 15),
                                      title="17h00: Việc quan trọng", start_time=time(17), priority="high", time_prefix_in_title=True)
        response = self.request(self.executor_token, "patch", f"/api/work-schedule/items/{item.pk}", {"title": "Việc không giờ"})
        self.assertEqual(response.status_code, 200, response.data)
        item.refresh_from_db()
        self.assertEqual((item.start_time, item.priority), (None, "medium"))

    def test_sheet_unbold_override_survives_later_web_edits(self):
        item = WorkItem.objects.create(
            creator=self.executor,
            executor=self.executor,
            work_date=date(2026, 9, 15),
            title="8h00: Việc đã bỏ đậm",
            start_time=time(8),
            priority="medium",
            priority_before_time="medium",
            time_prefix_in_title=True,
            sheet_emphasis=False,
        )

        response = self.request(self.executor_token, "patch", f"/api/work-schedule/items/{item.pk}", {
            "title": item.title,
            "date": "2026-09-15",
            "executorEmail": self.executor.email,
            "supporterEmails": [],
            "managerEmails": [],
            "priority": "medium",
        })
        self.assertEqual(response.status_code, 200, response.data)
        item.refresh_from_db()
        self.assertEqual((item.priority, item.sheet_emphasis), ("medium", False))

        response = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": "2026-09-15",
            "items": [{"id": item.pk, "title": "9h00: Việc vẫn bỏ đậm", "dailyOrder": 1}],
        })
        self.assertEqual(response.status_code, 200, response.data)
        item.refresh_from_db()
        self.assertEqual((item.priority, item.sheet_emphasis), ("medium", False))

        response = self.request(self.executor_token, "patch", f"/api/work-schedule/items/{item.pk}", {
            "title": item.title,
            "date": "2026-09-15",
            "executorEmail": self.executor.email,
            "supporterEmails": [],
            "managerEmails": [],
            "priority": "high",
        })
        self.assertEqual(response.status_code, 200, response.data)
        item.refresh_from_db()
        self.assertEqual((item.priority, item.sheet_emphasis), ("medium", False))

    def test_manual_high_priority_without_time_is_preserved(self):
        item = WorkItem.objects.create(creator=self.executor, executor=self.executor,
                                      work_date=date(2026, 9, 15), title="Quan trọng thủ công", priority="high")
        response = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": "2026-09-15", "items": [{"id": item.pk, "title": "[Hỗ trợ] Quan trọng thủ công", "dailyOrder": 1}],
        })
        self.assertEqual(response.status_code, 200, response.data)
        item.refresh_from_db()
        self.assertEqual(item.priority, "high")

    def test_manual_priority_is_restored_after_adding_and_removing_time(self):
        for priority in ["low", "medium", "high"]:
            item = WorkItem.objects.create(creator=self.executor, executor=self.executor,
                                          work_date=date(2026, 9, 15), title="Việc không giờ", priority=priority)
            for title, expected in [("[Hỗ trợ] 8h00: Việc có giờ", "high"), ("[Hỗ trợ] Việc không giờ", priority)]:
                response = self.request(self.executor_token, "post", "/api/work-schedule/day", {
                    "date": "2026-09-15", "items": [{"id": item.pk, "title": title, "dailyOrder": 1}],
                })
                self.assertEqual(response.status_code, 200, response.data)
                item.refresh_from_db()
                self.assertEqual(item.priority, expected)
            self.assertIsNone(item.priority_before_time)
            item.delete()

    def test_day_response_failure_rolls_back_saved_changes(self):
        item = WorkItem.objects.create(creator=self.executor, executor=self.executor,
                                      work_date=date(2026, 9, 15), title="Nội dung cũ")
        with mock.patch("work_schedule.views._payload", side_effect=[{"canEdit": True}, RuntimeError("response failed")]):
            response = self.request(self.executor_token, "post", "/api/work-schedule/day", {
                "date": "2026-09-15", "items": [{"id": item.pk, "title": "Nội dung mới", "dailyOrder": 1}],
            })
            self.assertEqual(response.status_code, 500)
        item.refresh_from_db()
        self.assertEqual(item.title, "Nội dung cũ")

    def test_unchanged_sheet_does_not_overwrite_unsent_manager_edit(self):
        from collections import defaultdict
        from .sheet_sync import _ingest_row
        item = WorkItem.objects.create(creator=self.executor, executor=self.executor,
                                      work_date=date(2026, 9, 15), title="Nội dung quản lý vừa sửa", source_sheet_row=5001)
        row = ["", "15/09/2026", "38", self.executor.email, "1. Nội dung cũ", "", "", self.executor.email, "REC-WEB-TEST", f"1. {item.sync_uid}"]
        row.append(_row_hash(row[4], row[5], row[6], row[9]))
        retained = defaultdict(set)
        with mock.patch("work_schedule.sheet_sync._row_employee_email", return_value=self.executor.email):
            counts = _ingest_row(5001, row, date(2026, 9, 15), retained_by_group=retained)
        self.assertEqual(counts[:3], (0, 0, 0))
        item.refresh_from_db()
        self.assertEqual(item.title, "Nội dung quản lý vừa sửa")
        self.assertIn(item.pk, retained[(self.executor.email, item.work_date)])
        # A pending web deletion must not be undone by the stale Sheet row.
        item.delete()
        with mock.patch("work_schedule.sheet_sync._row_employee_email", return_value=self.executor.email):
            _ingest_row(5001, row, date(2026, 9, 15))
        self.assertFalse(WorkItem.objects.filter(executor=self.executor, work_date="2026-09-15").exists())

    def test_sheet_authoritative_edit_applies_even_when_snapshot_hash_is_unchanged(self):
        from .sheet_sync import _ingest_row

        item = WorkItem.objects.create(
            creator=self.executor,
            executor=self.executor,
            work_date=date(2026, 9, 15),
            title="Nội dung cũ",
            source_sheet_row=5001,
        )
        WorkScheduleSheetChange.objects.create(
            executor_email=self.executor.email,
            work_date=item.work_date,
            status=WorkScheduleSheetChange.STATUS_PENDING,
        )
        row = [
            "", "15/09/2026", "38", self.executor.email, "1. Nội dung mới", "", "",
            self.executor.email, "REC-WEB-TEST", f"1. {item.sync_uid}", "",
        ]
        row[10] = _row_hash(row[4], row[5], row[6], row[9])

        _ingest_row(
            5001,
            row,
            date(2026, 9, 15),
            task_format_runs=[[]],
            sheet_authoritative=True,
        )

        item.refresh_from_db()
        self.assertEqual(item.title, "Nội dung mới")
        self.assertEqual(item.title_format_runs, [])
        self.assertEqual(item.sheet_emphasis, False)

    def test_grid_title_with_time_range_is_preserved_verbatim(self):
        # Users often write "7:30 - 12:30" (start–end) in the schedule grid. The
        # system must store this exactly; it must NOT split it into a start_time and
        # a stripped title ("12:30").
        response = self.request(self.executor_token, "post", "/api/work-schedule/day", {
            "date": "2026-09-07",
            "items": [{"title": "7:30 - 12:30", "progressNote": "", "dailyOrder": 1}],
        })
        self.assertEqual(response.status_code, 200, response.data)
        item = WorkItem.objects.get(executor=self.executor, work_date="2026-09-07", title="7:30 - 12:30")
        self.assertEqual(item.start_time.isoformat(timespec="minutes"), "07:30")
        self.assertEqual(item.end_time.isoformat(timespec="minutes"), "12:30")
        self.assertEqual(item.priority, "high")
        self.assertTrue(item.time_prefix_in_title)

    @override_settings(WORK_SCHEDULE_TRAINING_PROJECTION_ENABLED=True)
    def test_untimed_native_sheet_training_reference_does_not_create_calendar_session(self):
        item = WorkItem.objects.create(
            creator=self.executor,
            executor=self.executor,
            title="Dự kiến nhân sự và chương trình tập huấn STEM AI",
            work_date="2026-09-08",
            label="Tập huấn",
            source_sheet_row=5002,
            source_record_id="REC-SHEET-001",
            time_prefix_in_title=False,
        )

        from .training_sync import sync_training_from_work_item
        self.assertIsNone(sync_training_from_work_item(item))
        item.refresh_from_db()
        self.assertIsNone(item.training_session_id)

        item.title = "Tập huấn STEM AI"
        item.start_time = time(8, 30)
        item.time_prefix_in_title = True
        item.save()
        self.assertIsNotNone(sync_training_from_work_item(item))

    def test_training_work_item_is_only_a_suggestion_while_projection_is_paused(self):
        from .training_sync import sync_training_from_work_item

        item = WorkItem.objects.create(
            creator=self.executor,
            executor=self.executor,
            title="Tập huấn B3 TH Kim Đồng",
            work_date="2026-09-12",
            start_time=time(8, 30),
            label="Tập huấn",
            time_prefix_in_title=True,
        )

        self.assertIsNone(sync_training_from_work_item(item))
        item.refresh_from_db()
        self.assertIsNone(item.training_session_id)

    def test_internal_training_session_is_never_deleted_by_sheet_projection(self):
        from digital_training.models import TrainingSession
        from .training_sync import sync_training_from_work_item

        session = TrainingSession.objects.create(
            title="Buổi 7 · Khách hàng nội bộ",
            session_date="2026-09-08",
            start_time=time(17, 30),
            end_time=time(20, 30),
            source=TrainingSession.SOURCE_INTERNAL,
        )
        item = WorkItem.objects.create(
            creator=self.executor,
            executor=self.executor,
            title=session.title,
            work_date=session.session_date,
            training_session=session,
            source_sheet_row=5003,
            source_record_id="REC-SHEET-OLD",
            time_prefix_in_title=False,
        )

        self.assertIsNone(sync_training_from_work_item(item))
        self.assertTrue(TrainingSession.objects.filter(pk=session.pk).exists())
        item.refresh_from_db()
        self.assertEqual(item.training_session_id, session.pk)

    def test_detach_training_calendars_covers_all_staff_and_preserves_originals(self):
        from digital_training.models import TrainingSession
        sessions = [TrainingSession.objects.create(title=f'Tập huấn {index}', session_date='2026-09-18') for index in range(2)]
        mirrors = [WorkItem.objects.create(creator=self.manager, executor=person, title=session.title,
            work_date=session.session_date, training_session=session) for person, session in zip([self.executor, self.supporter], sessions)]
        projected = TrainingSession.objects.create(title='Lịch từ công tác cũ', source='work_schedule', session_date='2026-09-18')
        original = WorkItem.objects.create(creator=self.executor, executor=self.executor, title='Chuẩn bị tập huấn',
            work_date='2026-09-18', training_session=projected)
        call_command('detach_training_calendars', '--apply', stdout=StringIO())
        self.assertEqual(WorkItem.objects.filter(pk__in=[item.pk for item in mirrors]).count(), 2)
        self.assertFalse(WorkItem.objects.filter(training_session__isnull=False).exists())
        original.refresh_from_db()
        self.assertIsNone(original.training_session_id)
        self.assertEqual(TrainingSession.objects.filter(pk__in=[session.pk for session in sessions] + [projected.pk]).count(), 3)

    def test_legacy_training_link_does_not_update_work_item_completion(self):
        from digital_training.models import TrainingSession
        from digital_training.completion_service import complete_past_training_schedules
        session = TrainingSession.objects.create(title='Tập huấn cũ', session_date=timezone.localdate() - timedelta(days=1))
        item = WorkItem.objects.create(creator=self.executor, executor=self.executor, title=session.title,
            work_date=session.session_date, training_session=session)
        complete_past_training_schedules()
        item.refresh_from_db()
        self.assertEqual(item.status, WorkItem.STATUS_TODO)

    def test_organisational_manager_views_report_only_in_team_schedule(self):
        self.executor.manager = self.manager
        self.executor.save(update_fields=["manager"])
        response = self.request(self.executor_token, "post", "/api/work-schedule/items", {
            "title": "Việc của nhân viên", "date": "2026-09-17",
            "executorEmail": self.executor.email, "supporterEmails": [], "managerEmails": [],
        })
        self.assertEqual(response.status_code, 201, response.data)
        manager_rows = self.request(self.manager_token, "get", "/api/work-schedule/items").json()["items"]
        self.assertNotIn(response.json()["item"]["id"], [row["id"] for row in manager_rows])
        team_rows = self.request(self.manager_token, "get", "/api/work-schedule/team").json()["items"]
        row = next(item for item in team_rows if item["id"] == response.json()["item"]["id"])
        self.assertEqual(row["viewerRelation"], "team_viewer")
        self.assertEqual(row["displayTitle"], "Việc của nhân viên")
        self.assertTrue(row["canDelete"])
        self.assertFalse(row["canReview"])

    def test_team_endpoint_lists_only_direct_reports_for_manager(self):
        self.executor.manager = self.manager
        self.executor.employee_code = "FT-09"
        self.executor.save(update_fields=["manager", "employee_code"])
        response = self.request(self.manager_token, "get", "/api/work-schedule/team")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([member["email"] for member in response.json()["members"]], [self.executor.email])
        self.assertEqual(response.json()["members"][0]["employeeCode"], "FT-09")

    def test_admin_can_manage_every_employee_without_adding_manager_title(self):
        admin, admin_token = self.profile("admin@example.com", "ADMIN")
        item = self.request(self.executor_token, "post", "/api/work-schedule/items", {
            "title": "Lịch riêng của nhân viên", "date": "2026-09-18",
            "executorEmail": self.executor.email, "supporterEmails": [], "managerEmails": [],
        }).json()["item"]
        admin_items = self.request(admin_token, "get", "/api/work-schedule/items").json()["items"]
        self.assertNotIn(item["id"], [row["id"] for row in admin_items])
        team = self.request(admin_token, "get", "/api/work-schedule/team").json()
        self.assertIn(self.executor.email, [member["email"] for member in team["members"]])
        admin_row = next(row for row in team["items"] if row["id"] == item["id"])
        self.assertEqual(admin_row["displayTitle"], "Lịch riêng của nhân viên")
        self.assertTrue(admin_row["canEdit"])
        self.assertTrue(admin_row["canDelete"])
        self.assertTrue(admin_row["canManagePeople"])
        self.assertEqual(self.request(admin_token, "get", f"/api/work-schedule/items/{item['id']}").status_code, 200)

        updated = self.request(admin_token, "patch", f"/api/work-schedule/items/{item['id']}", {
            "title": item["title"], "date": "2026-09-19", "executorEmail": self.executor.email,
            "supporterEmails": [], "managerEmails": [], "status": "completed",
        })
        self.assertEqual(updated.status_code, 200, updated.data)
        self.assertEqual(updated.json()["item"]["date"], "2026-09-19")
        self.assertTrue(updated.json()["item"]["canReview"])
        reviewed = self.request(admin_token, "post", f"/api/work-schedule/items/{item['id']}/review", {
            "action": "confirm", "reviewPercent": 100,
        })
        self.assertEqual(reviewed.status_code, 200, reviewed.data)
        self.assertEqual(reviewed.json()["item"]["status"], "reviewed")

        created = self.request(admin_token, "post", "/api/work-schedule/items", {
            "title": "Admin giao việc không chỉ định quản lý", "date": "2026-09-20",
            "executorEmail": self.executor.email, "supporterEmails": [], "managerEmails": [],
        })
        self.assertEqual(created.status_code, 201, created.data)
        self.assertEqual(created.json()["item"]["displayTitle"], "Admin giao việc không chỉ định quản lý")

    def test_executor_never_sees_manager_review_controls_or_details(self):
        item = self.create_item()
        WorkItem.objects.filter(pk=item["id"]).update(
            status="completed", review_percent=85, review_note="Cần rà soát"
        )
        executor_row = self.request(
            self.executor_token, "get", f"/api/work-schedule/items/{item['id']}"
        ).json()
        self.assertFalse(executor_row["canReview"])
        self.assertIsNone(executor_row["reviewPercent"])
        self.assertEqual(executor_row["reviewNote"], "")

        manager_row = self.request(
            self.manager_token, "get", f"/api/work-schedule/items/{item['id']}"
        ).json()
        self.assertTrue(manager_row["canReview"])
        self.assertEqual(manager_row["reviewPercent"], 85)


@fixed_retention_today
class WorkScheduleSheetRetryTests(TestCase):
    def test_failed_sheet_changes_retry_after_cooldown(self):
        from .sheet_sync import sync_to_sheet
        old = WorkScheduleSheetChange.objects.create(executor_email="retry@example.com", work_date=date(2026, 9, 14), status="failed", attempts=1, processed_at=timezone.now() - timedelta(minutes=2))
        recent = WorkScheduleSheetChange.objects.create(executor_email="recent@example.com", work_date=date(2026, 9, 14), status="failed", attempts=1, processed_at=timezone.now())
        stalled = WorkScheduleSheetChange.objects.create(executor_email="stalled@example.com", work_date=date(2026, 9, 14), status="processing", processed_at=timezone.now() - timedelta(minutes=40))
        with mock.patch("work_schedule.sheet_sync._service"), mock.patch("work_schedule.sheet_sync.ensure_sync_columns"), mock.patch("work_schedule.sheet_sync.push_groups_to_sheet", return_value={"conflicts": []}) as pushed, mock.patch("work_schedule.sheet_sync.push_groups_to_attendance_sheet", return_value={}):
            sync_to_sheet()
        old.refresh_from_db()
        recent.refresh_from_db()
        self.assertEqual(old.status, "done")
        self.assertEqual(old.attempts, 2)
        self.assertEqual(recent.status, "failed")
        stalled.refresh_from_db()
        self.assertEqual(stalled.status, "done")
        self.assertIn(("retry@example.com", old.work_date), pushed.call_args.args[1])
        self.assertNotIn(("recent@example.com", recent.work_date), pushed.call_args.args[1])

class WorkScheduleSheetLeaseTests(TestCase):
    def test_lease_is_released_when_sync_raises(self):
        with self.assertRaises(RuntimeError):
            with sync_lease(seconds=60) as acquired:
                self.assertTrue(acquired)
                raise RuntimeError("sync failed")

        lease = WorkScheduleSheetSyncLease.objects.get(key="ft-work-schedule")
        self.assertIsNone(lease.locked_until)

    def test_active_lease_rejects_a_second_sync(self):
        with sync_lease(seconds=60) as first_acquired:
            self.assertTrue(first_acquired)
            with sync_lease(seconds=60) as second_acquired:
                self.assertFalse(second_acquired)

    def test_stale_lease_can_be_reacquired(self):
        WorkScheduleSheetSyncLease.objects.create(
            key="ft-work-schedule",
            locked_until=timezone.now() - timedelta(seconds=1),
        )
        with sync_lease(seconds=60) as acquired:
            self.assertTrue(acquired)

    def test_expired_owner_cannot_release_a_newer_lease(self):
        replacement_expiry = timezone.now() + timedelta(minutes=10)
        with sync_lease(seconds=60) as acquired:
            self.assertTrue(acquired)
            WorkScheduleSheetSyncLease.objects.filter(key="ft-work-schedule").update(
                locked_until=replacement_expiry
            )

        lease = WorkScheduleSheetSyncLease.objects.get(key="ft-work-schedule")
        self.assertEqual(lease.locked_until, replacement_expiry)


class WorkScheduleSheetCapacityTests(TestCase):
    def test_formula_content_rows_are_excluded_from_rich_text_formatting(self):
        service = mock.Mock()
        service.spreadsheets.return_value.get.return_value.execute.return_value = {
            "sheets": [{"data": [{
                "startRow": 1,
                "rowData": [
                    {"values": [{"userEnteredValue": {"stringValue": "Văn bản"}}]},
                    {"values": [{"userEnteredValue": {"formulaValue": "=QUERY(A:K)"}}]},
                    {},
                ],
            }]}]
        }

        self.assertEqual(_formula_content_rows(service), {3})

    def test_sheet_is_extended_before_writing_beyond_grid(self):
        service = mock.Mock()
        service.spreadsheets.return_value.get.return_value.execute.return_value = {
            "sheets": [{"properties": {"sheetId": 1443841670, "gridProperties": {"rowCount": 6109}}}]
        }

        resulting_rows = ensure_sheet_row_capacity(service, 6110)

        self.assertEqual(resulting_rows, 6609)
        body = service.spreadsheets.return_value.batchUpdate.call_args.kwargs["body"]
        self.assertEqual(body["requests"][0]["appendDimension"]["length"], 500)

    def test_sheet_is_not_extended_when_target_row_already_fits(self):
        service = mock.Mock()
        service.spreadsheets.return_value.get.return_value.execute.return_value = {
            "sheets": [{"properties": {"sheetId": 1443841670, "gridProperties": {"rowCount": 7000}}}]
        }

        resulting_rows = ensure_sheet_row_capacity(service, 6110)

        self.assertEqual(resulting_rows, 7000)
        service.spreadsheets.return_value.batchUpdate.assert_not_called()


@mock.patch.dict(os.environ, {"SHEET_WEBHOOK_SECRET": "test-webhook-secret"})
class WorkScheduleSheetWebhookTests(TestCase):
    """NOTE: migrations 0004/0006/0009/0010 seed real historical WorkItem/WorkScheduleSheetChange
    rows (incl. for sondc@fermat.edu.vn) into every fresh test DB, so assertions here always
    scope by `source_sheet_row=ROW_NUMBER` / count deltas instead of bare exists()/get()."""

    WEBHOOK_PATH = "/api/work-schedule/sheet-webhook"
    EMPLOYEE_EMAIL = "sondc@fermat.edu.vn"
    EMPLOYEE_ID = "EMP-ABD98A8B"
    ROW_NUMBER = 5001

    def setUp(self):
        self.assertEqual(EMPLOYEE_EMAILS[self.EMPLOYEE_ID], self.EMPLOYEE_EMAIL)
        UserProfile.objects.filter(email=self.EMPLOYEE_EMAIL).delete()
        UserProfile.objects.create(email=self.EMPLOYEE_EMAIL, name="Đặng Chí Sơn", role="EMPLOYEE", access_modules=[])
        WorkItem.objects.filter(source_sheet_row=self.ROW_NUMBER).delete()

    def post(self, payload, secret="test-webhook-secret"):
        headers = {"HTTP_X_SHEET_WEBHOOK_SECRET": secret} if secret is not None else {}
        return self.client.post(self.WEBHOOK_PATH, payload, content_type="application/json", **headers)

    def row_values(self, event_marker="Việc test webhook"):
        return ["Ba", "08/09/2026", "37", "Đặng Chí Sơn", f"1. {event_marker}", "", "", self.EMPLOYEE_ID, "REC-TEST-001", "", ""]

    def test_iso_date_from_legacy_get_values_is_ingested_in_local_timezone(self):
        values = self.row_values("Việc từ ngày ISO")
        values[1] = "2026-09-07T17:00:00.000Z"
        with mock.patch("work_schedule.sheet_sync._service"), \
             mock.patch("work_schedule.sheet_sync.ensure_sync_columns"), \
             mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True}):
            response = self.post({"event_id": "evt-iso-date", "row": self.ROW_NUMBER, "values": values})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["createdCount"], 1)
        item = WorkItem.objects.get(source_sheet_row=self.ROW_NUMBER, source_task_index=1)
        self.assertEqual(item.work_date.isoformat(), "2026-09-08")

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_repeated_task_lines_in_one_row_create_only_one_item(self, mock_service, mock_ensure, mock_push):
        values = self.row_values()
        values[4] = "1. Nhiệm vụ bị lặp\n2. Nhiệm vụ bị lặp"

        response = self.post({"event_id": "evt-duplicate-lines", "row": self.ROW_NUMBER, "values": values})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["createdCount"], 1)
        self.assertEqual(WorkItem.objects.filter(source_sheet_row=self.ROW_NUMBER).count(), 1)

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_clearing_row_content_deletes_tasks_previously_sourced_from_that_row(self, mock_service, mock_ensure, mock_push):
        first = self.post({"event_id": "evt-row-create", "row": self.ROW_NUMBER, "values": self.row_values("Việc sẽ xóa")})
        self.assertEqual(first.status_code, 200, first.content)
        self.assertTrue(WorkItem.objects.filter(source_sheet_row=self.ROW_NUMBER).exists())
        cleared_values = self.row_values("")
        cleared_values[4] = ""

        cleared = self.post({"event_id": "evt-row-clear", "row": self.ROW_NUMBER, "values": cleared_values})

        self.assertEqual(cleared.status_code, 200, cleared.content)
        self.assertEqual(cleared.json()["deletedCount"], 1)
        self.assertFalse(WorkItem.objects.filter(source_sheet_row=self.ROW_NUMBER).exists())
        self.assertEqual(cleared.json()["groups"], [[self.EMPLOYEE_EMAIL, "2026-09-08"]])

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_rejects_request_without_correct_secret(self, mock_service, mock_ensure, mock_push):
        response = self.post({"event_id": "evt-1", "row": self.ROW_NUMBER, "values": self.row_values()}, secret="wrong-secret")
        self.assertEqual(response.status_code, 401, response.content)
        response = self.post({"event_id": "evt-1", "row": self.ROW_NUMBER, "values": self.row_values()}, secret=None)
        self.assertEqual(response.status_code, 401, response.content)
        self.assertFalse(WorkItem.objects.filter(source_sheet_row=self.ROW_NUMBER).exists())
        mock_service.assert_not_called()

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_valid_edit_creates_work_item_and_writes_task_id_back_to_sheet(self, mock_service, mock_ensure, mock_push):
        mock_push.return_value = {"updated": True}
        response = self.post({"event_id": "evt-2", "row": self.ROW_NUMBER, "values": self.row_values()})
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["createdCount"], 1)
        self.assertEqual(body["updatedCount"], 0)
        item = WorkItem.objects.get(source_sheet_row=self.ROW_NUMBER, source_task_index=1)
        self.assertEqual(item.executor_id, self.EMPLOYEE_EMAIL)
        self.assertEqual(item.title, "Việc test webhook")
        self.assertEqual(item.work_date.isoformat(), "2026-09-08")
        mock_push.assert_called_once()
        self.assertEqual(mock_push.call_args.args[1], self.ROW_NUMBER)
        self.assertEqual([row.pk for row in mock_push.call_args.args[3]], [item.pk])

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_row_move_without_task_id_keeps_the_same_work_item(self, mock_service, mock_ensure, mock_push):
        values = self.row_values("Việc được di chuyển")
        values[7] = ""  # EmployeeID is optional; staff name + date identify the row.
        first = self.post({"event_id": "evt-move-create", "row": self.ROW_NUMBER, "values": values})
        self.assertEqual(first.status_code, 200, first.content)
        item = WorkItem.objects.get(source_sheet_row=self.ROW_NUMBER)
        original_pk = item.pk
        original_uid = item.sync_uid

        moved = self.post({"event_id": "evt-move-destination", "row": self.ROW_NUMBER + 25, "values": values})

        self.assertEqual(moved.status_code, 200, moved.content)
        item.refresh_from_db()
        self.assertEqual(item.pk, original_pk)
        self.assertEqual(item.sync_uid, original_uid)
        self.assertEqual(item.source_sheet_row, self.ROW_NUMBER + 25)
        self.assertEqual(WorkItem.objects.filter(executor_id=self.EMPLOYEE_EMAIL, work_date="2026-09-08").count(), 1)

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_copied_task_id_cannot_move_work_to_another_person(self, mock_service, mock_ensure, mock_push):
        original = WorkItem.objects.create(
            creator_id=self.EMPLOYEE_EMAIL, executor_id=self.EMPLOYEE_EMAIL,
            title="Việc của Sơn", work_date="2026-09-08", source_sheet_row=self.ROW_NUMBER,
            source_task_index=1,
        )
        other = UserProfile.objects.create(
            email="other-sheet-user@example.com", name="Nguyễn Văn Khác",
            role="EMPLOYEE", access_modules=[],
        )
        values = [
            "Ba", "08/09/2026", "37", other.name, "1. Việc được sao chép", "", "",
            "", "", f"1. {original.sync_uid}", "",
        ]

        response = self.post({"event_id": "evt-cross-person-copy", "row": self.ROW_NUMBER + 40, "values": values})

        self.assertEqual(response.status_code, 200, response.content)
        original.refresh_from_db()
        self.assertEqual(original.executor_id, self.EMPLOYEE_EMAIL)
        self.assertFalse(WorkItem.objects.filter(executor=other, work_date="2026-09-08").exists())
        self.assertEqual(response.json()["createdCount"], 0)
        mock_push.assert_not_called()

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_hidden_employee_identity_mismatch_rejects_entire_row(self, mock_service, mock_ensure, mock_push):
        other = UserProfile.objects.create(
            email="hidden-sheet-user@example.com", name="Nguyễn Văn Ẩn",
            employee_code="EMP-HIDDEN", role="EMPLOYEE", access_modules=[],
        )
        values = self.row_values("Nội dung bị lệch cột ẩn")
        values[7] = other.employee_code

        response = self.post({"event_id": "evt-hidden-person-conflict", "row": self.ROW_NUMBER, "values": values})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["createdCount"], 0)
        self.assertFalse(WorkItem.objects.filter(title="Nội dung bị lệch cột ẩn").exists())
        mock_push.assert_not_called()

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_competing_duplicate_row_without_group_ids_cannot_overwrite_canonical_tasks(
        self, mock_service, mock_ensure, mock_push
    ):
        original = WorkItem.objects.create(
            creator_id=self.EMPLOYEE_EMAIL, executor_id=self.EMPLOYEE_EMAIL,
            title="Nhiệm vụ đầy đủ", work_date="2026-09-08",
            source_sheet_row=self.ROW_NUMBER, source_task_index=1,
        )
        duplicate_values = self.row_values("Bản cũ bị thiếu")
        duplicate_values[9] = ""

        response = self.post({
            "event_id": "evt-competing-duplicate",
            "row": self.ROW_NUMBER + 1,
            "values": duplicate_values,
        })

        self.assertEqual(response.status_code, 200, response.content)
        original.refresh_from_db()
        self.assertEqual(original.title, "Nhiệm vụ đầy đủ")
        self.assertEqual(original.source_sheet_row, self.ROW_NUMBER)
        self.assertEqual(
            WorkItem.objects.filter(executor_id=self.EMPLOYEE_EMAIL, work_date="2026-09-08").count(),
            1,
        )

    def test_two_phase_pull_rejects_task_ids_moved_to_other_dates(self):
        first = WorkItem.objects.create(
            creator_id=self.EMPLOYEE_EMAIL, executor_id=self.EMPLOYEE_EMAIL,
            title="Việc ngày 08", work_date="2026-09-08", source_sheet_row=self.ROW_NUMBER,
            source_task_index=1,
        )
        second = WorkItem.objects.create(
            creator_id=self.EMPLOYEE_EMAIL, executor_id=self.EMPLOYEE_EMAIL,
            title="Việc ngày 09", work_date="2026-09-09", source_sheet_row=self.ROW_NUMBER + 1,
            source_task_index=1,
        )
        rows = [
            ["Ba", "08/09/2026", "37", "Sơn", "1. Việc ngày 09", "", "", "", "", f"1. {second.sync_uid}", ""],
            ["Tư", "09/09/2026", "37", "Sơn", "1. Việc ngày 08", "", "", "", "", f"1. {first.sync_uid}", ""],
        ]
        with mock.patch("work_schedule.sheet_sync._retained_sheet_start_row", return_value=self.ROW_NUMBER), \
             mock.patch("work_schedule.sheet_sync._rows", return_value=rows):
            result = pull_from_sheet(mock.MagicMock(), date(2026, 9, 1), date(2026, 9, 30))

        first.refresh_from_db()
        second.refresh_from_db()
        self.assertEqual(first.work_date.isoformat(), "2026-09-08")
        self.assertEqual(second.work_date.isoformat(), "2026-09-09")
        self.assertEqual(first.source_sheet_row, self.ROW_NUMBER)
        self.assertEqual(second.source_sheet_row, self.ROW_NUMBER + 1)
        self.assertEqual(WorkItem.objects.filter(pk__in=[first.pk, second.pk]).count(), 2)
        self.assertEqual(result["created"], 0)
        self.assertEqual(result["updated"], 0)
        self.assertEqual(result["deleted"], 0)

    def test_full_pull_prefers_duplicate_name_date_row_with_valid_task_ids(self):
        item = WorkItem.objects.create(
            creator_id=self.EMPLOYEE_EMAIL, executor_id=self.EMPLOYEE_EMAIL,
            title="Việc đầy đủ", work_date="2026-09-08", source_sheet_row=self.ROW_NUMBER,
            source_task_index=1,
        )
        rows = [
            ["Ba", "08/09/2026", "37", "Sơn", "1. Việc đầy đủ", "", "", "", "", f"1. {item.sync_uid}", ""],
            ["Ba", "08/09/2026", "37", "Sơn", "1. Bản cũ thiếu ID", "", "", "", "", "REC-LEGACY", ""],
        ]
        with mock.patch("work_schedule.sheet_sync._retained_sheet_start_row", return_value=self.ROW_NUMBER), \
             mock.patch("work_schedule.sheet_sync._rows", return_value=rows):
            result = pull_from_sheet(mock.MagicMock(), date(2026, 9, 1), date(2026, 9, 30))

        item.refresh_from_db()
        self.assertEqual(item.title, "Việc đầy đủ")
        self.assertEqual(item.source_sheet_row, self.ROW_NUMBER)
        self.assertEqual(result["duplicateGroups"][0]["selectedRow"], self.ROW_NUMBER)
        self.assertEqual(result["duplicateGroups"][0]["rows"], [self.ROW_NUMBER, self.ROW_NUMBER + 1])

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_time_prefixed_sheet_row_is_high_priority(self, mock_service, mock_ensure, mock_push):
        values = self.row_values("8h: Gửi báo cáo")
        response = self.post({"event_id": "evt-time-priority", "row": self.ROW_NUMBER, "values": values})
        self.assertEqual(response.status_code, 200, response.content)
        item = WorkItem.objects.get(source_sheet_row=self.ROW_NUMBER)
        self.assertEqual(item.title, "8h: Gửi báo cáo")
        self.assertEqual(item.start_time.isoformat(timespec="minutes"), "08:00")
        self.assertEqual(item.priority, "high")
        self.assertTrue(item.time_prefix_in_title)

    @mock.patch("work_schedule.sheet_sync._row_task_format_runs", return_value=[[]])
    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_unbold_sheet_row_clears_time_auto_priority(self, mock_service, mock_ensure, mock_push, mock_format_runs):
        values = self.row_values("8h: Gửi báo cáo")
        response = self.post({"event_id": "evt-unbold-priority", "row": self.ROW_NUMBER, "values": values})

        self.assertEqual(response.status_code, 200, response.content)
        item = WorkItem.objects.get(source_sheet_row=self.ROW_NUMBER)
        self.assertEqual((item.priority, item.sheet_emphasis), ("medium", False))
        mock_format_runs.assert_called_once()

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_ingesting_from_sheet_does_not_queue_a_web_to_sheet_push_back(self, mock_service, mock_ensure, mock_push):
        before = WorkScheduleSheetChange.objects.count()
        self.post({"event_id": "evt-3", "row": self.ROW_NUMBER, "values": self.row_values()})
        self.assertEqual(WorkScheduleSheetChange.objects.count(), before)

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_duplicate_event_id_is_not_reprocessed(self, mock_service, mock_ensure, mock_push):
        first = self.post({"event_id": "evt-4", "row": self.ROW_NUMBER, "values": self.row_values("Việc gốc")})
        self.assertEqual(first.status_code, 200, first.content)
        self.assertEqual(mock_push.call_count, 1)

        retry = self.post({"event_id": "evt-4", "row": self.ROW_NUMBER, "values": self.row_values("Việc đã đổi khác (không nên áp dụng)")})
        self.assertEqual(retry.status_code, 200, retry.content)
        self.assertEqual(retry.json()["message"], "Sự kiện đã được xử lý trước đó (bỏ qua để tránh trùng lặp).")
        self.assertEqual(mock_push.call_count, 1)
        self.assertEqual(WorkItem.objects.get(source_sheet_row=self.ROW_NUMBER, source_task_index=1).title, "Việc gốc")
        self.assertEqual(WorkScheduleSheetInboundEvent.objects.filter(event_id="evt-4").count(), 1)

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_rejects_payload_missing_required_fields(self, mock_service, mock_ensure, mock_push):
        response = self.post({"event_id": "evt-5", "values": self.row_values()})
        self.assertEqual(response.status_code, 400, response.content)
        mock_service.assert_not_called()

    @mock.patch("work_schedule.sheet_sync.full_two_way_sync")
    def test_full_sync_does_not_require_row_values_and_is_deduplicated(self, mock_full_sync):
        mock_full_sync.return_value = {
            "start": "1900-01-01",
            "end": "9999-12-31",
            "pulled": {"created": 2, "updated": 5, "groups": 3},
            "pushed": {"groups": 3, "tasks": 7, "conflicts": []},
        }
        payload = {
            "event_id": "evt-full-1",
            "event_type": "full_sync",
            "sheet_name": "Lịch công tác",
            "reason": "manual_test",
        }

        response = self.post(payload)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["eventType"], "full_sync")
        self.assertEqual(response.json()["createdCount"], 2)
        self.assertEqual(response.json()["updatedCount"], 5)
        mock_full_sync.assert_called_once_with(None)

        duplicate = self.post(payload)
        self.assertEqual(duplicate.status_code, 200, duplicate.content)
        self.assertIn("đã được xử lý trước đó", duplicate.json()["message"])
        mock_full_sync.assert_called_once_with(None)

    @mock.patch("work_schedule.sheet_sync.full_two_way_sync")
    def test_full_sync_rejects_an_unexpected_sheet_name(self, mock_full_sync):
        response = self.post({
            "event_id": "evt-full-wrong-sheet",
            "event_type": "full_sync",
            "sheet_name": "Tab khác",
        })
        self.assertEqual(response.status_code, 400, response.content)
        mock_full_sync.assert_not_called()

    @mock.patch("work_schedule.sheet_sync.full_two_way_sync")
    def test_other_change_event_does_not_start_a_quota_heavy_full_sync(self, mock_full_sync):
        response = self.post({
            "event_id": "evt-full-other",
            "event_type": "full_sync",
            "sheet_name": "Lịch công tác",
            "reason": "OTHER",
        })
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["status"], "ignored_non_structural")
        mock_full_sync.assert_not_called()
        self.assertFalse(WorkScheduleSheetInboundEvent.objects.filter(event_id="evt-full-other").exists())

    @mock.patch("work_schedule.sheet_sync.full_two_way_sync")
    def test_full_sync_busy_is_acknowledged_without_a_gateway_error(self, mock_full_sync):
        mock_full_sync.return_value = {"busy": True, "message": "Một lượt đồng bộ khác đang chạy."}
        response = self.post({
            "event_id": "evt-full-busy",
            "event_type": "full_sync",
            "sheet_name": "Lịch công tác",
            "reason": "watchdog",
        })

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["status"], "skipped_busy")
        event = WorkScheduleSheetInboundEvent.objects.get(event_id="evt-full-busy")
        self.assertEqual(event.status, WorkScheduleSheetInboundEvent.STATUS_SKIPPED)

    @mock.patch("work_schedule.sheet_sync.full_two_way_sync")
    def test_duplicate_in_flight_full_sync_returns_accepted(self, mock_full_sync):
        payload = {
            "event_type": "full_sync",
            "sheet_name": "Lịch công tác",
            "reason": "watchdog",
        }
        WorkScheduleSheetInboundEvent.objects.create(
            event_id="evt-full-in-flight",
            row_number=1,
            payload=payload,
            status=WorkScheduleSheetInboundEvent.STATUS_PROCESSING,
        )

        response = self.post({"event_id": "evt-full-in-flight", **payload})

        self.assertEqual(response.status_code, 202, response.content)
        self.assertEqual(response.json()["status"], WorkScheduleSheetInboundEvent.STATUS_PROCESSING)
        mock_full_sync.assert_not_called()

    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_push_back_failure_does_not_fail_the_webhook_or_lose_the_ingested_item(self, mock_service, mock_ensure):
        with mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", side_effect=RuntimeError("Sheets API quota")):
            response = self.post({"event_id": "evt-6", "row": self.ROW_NUMBER, "values": self.row_values()})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["pushBackError"], "Sheets API quota")
        self.assertTrue(WorkItem.objects.filter(source_sheet_row=self.ROW_NUMBER).exists())
        event = WorkScheduleSheetInboundEvent.objects.get(event_id="evt-6")
        self.assertEqual(event.status, WorkScheduleSheetInboundEvent.STATUS_PROCESSED)
        self.assertIn("Sheets API quota", event.error)

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_retrying_a_failed_event_id_actually_reprocesses_instead_of_no_opping(self, mock_service, mock_ensure, mock_push):
        from .sheet_sync import _ingest_row as real_ingest_row

        call_count = {"n": 0}

        def flaky_ingest_row(*args, **kwargs):
            call_count["n"] += 1
            if call_count["n"] == 1:
                raise RuntimeError("Sheets API tạm lỗi")
            return real_ingest_row(*args, **kwargs)

        with mock.patch("work_schedule.sheet_sync._ingest_row", side_effect=flaky_ingest_row):
            first = self.post({"event_id": "evt-7", "row": self.ROW_NUMBER, "values": self.row_values()})
            self.assertEqual(first.status_code, 502, first.content)
            event = WorkScheduleSheetInboundEvent.objects.get(event_id="evt-7")
            self.assertEqual(event.status, WorkScheduleSheetInboundEvent.STATUS_FAILED)
            self.assertFalse(WorkItem.objects.filter(source_sheet_row=self.ROW_NUMBER).exists())

            retry = self.post({"event_id": "evt-7", "row": self.ROW_NUMBER, "values": self.row_values()})
            self.assertEqual(retry.status_code, 200, retry.content)

        self.assertEqual(call_count["n"], 2)
        event.refresh_from_db()
        self.assertEqual(event.status, WorkScheduleSheetInboundEvent.STATUS_PROCESSED)
        self.assertTrue(WorkItem.objects.filter(source_sheet_row=self.ROW_NUMBER).exists())
        self.assertEqual(WorkScheduleSheetInboundEvent.objects.filter(event_id="evt-7").count(), 1)

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_sheet_editor_and_timestamp_are_recorded_on_each_item(self, mock_service, mock_ensure, mock_push):
        mock_push.return_value = {"updated": True}
        edited_at = "2026-09-17T09:10:11+07:00"

        response = self.post({
            "event_id": "evt-thuanld-edit",
            "row": self.ROW_NUMBER,
            "values": self.row_values("Nhiệm vụ do ThuanLD sửa"),
            "edited_at": edited_at,
            "editor_email": "ThuanLD@fermat.edu.vn",
        })

        self.assertEqual(response.status_code, 200, response.content)
        item = WorkItem.objects.get(source_sheet_row=self.ROW_NUMBER, source_task_index=1)
        event = WorkScheduleSheetInboundEvent.objects.get(event_id="evt-thuanld-edit")
        self.assertEqual(item.sheet_last_editor_email, "thuanld@fermat.edu.vn")
        self.assertEqual(item.sheet_last_event_id, "evt-thuanld-edit")
        self.assertEqual(timezone.localtime(item.sheet_last_edited_at).isoformat(), edited_at)
        self.assertEqual(event.editor_email, "thuanld@fermat.edu.vn")
        self.assertEqual(timezone.localtime(event.edited_at).isoformat(), edited_at)

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_newer_sheet_event_wins_when_webhook_delivery_is_out_of_order(self, mock_service, mock_ensure, mock_push):
        mock_push.return_value = {"updated": True}
        newer_values = self.row_values("Nội dung mới nhất")
        older_values = self.row_values("Nội dung cũ đến muộn")

        first = self.post({
            "event_id": "evt-newer",
            "row": self.ROW_NUMBER,
            "values": newer_values,
            "edited_at": "2026-09-17T10:00:00+07:00",
            "editor_email": "thuanld@fermat.edu.vn",
        })
        self.assertEqual(first.status_code, 200, first.content)

        late = self.post({
            "event_id": "evt-older",
            "row": self.ROW_NUMBER,
            "values": older_values,
            "edited_at": "2026-09-17T09:59:00+07:00",
            "editor_email": "thuanld@fermat.edu.vn",
        })
        self.assertEqual(late.status_code, 200, late.content)
        self.assertEqual(late.json()["updatedCount"], 0)
        self.assertEqual(late.json()["createdCount"], 0)
        self.assertEqual(late.json()["deletedCount"], 0)

        item = WorkItem.objects.get(source_sheet_row=self.ROW_NUMBER, source_task_index=1)
        self.assertEqual(item.title, "Nội dung mới nhất")
        self.assertEqual(item.sheet_last_event_id, "evt-newer")
        self.assertEqual(WorkScheduleSheetInboundEvent.objects.get(event_id="evt-older").status, "processed")

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_older_sheet_event_cannot_recreate_tasks_after_a_newer_clear(self, mock_service, mock_ensure, mock_push):
        mock_push.return_value = {"updated": True}
        created = self.post({
            "event_id": "evt-before-clear",
            "row": self.ROW_NUMBER,
            "values": self.row_values("Nhiệm vụ sẽ bị xóa"),
            "edited_at": "2026-09-17T10:00:00+07:00",
        })
        self.assertEqual(created.status_code, 200, created.content)

        cleared_values = self.row_values("")
        cleared_values[4] = ""
        cleared = self.post({
            "event_id": "evt-clear-newer",
            "row": self.ROW_NUMBER,
            "values": cleared_values,
            "edited_at": "2026-09-17T10:02:00+07:00",
        })
        self.assertEqual(cleared.status_code, 200, cleared.content)
        self.assertFalse(WorkItem.objects.filter(source_sheet_row=self.ROW_NUMBER).exists())

        late = self.post({
            "event_id": "evt-recreate-old",
            "row": self.ROW_NUMBER,
            "values": self.row_values("Không được khôi phục"),
            "edited_at": "2026-09-17T10:01:00+07:00",
        })
        self.assertEqual(late.status_code, 200, late.content)
        self.assertEqual(late.json()["createdCount"], 0)
        self.assertEqual(late.json()["deletedCount"], 0)
        self.assertFalse(WorkItem.objects.filter(source_sheet_row=self.ROW_NUMBER).exists())

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_repeated_task_uuid_is_rejected_without_mutating_the_row(self, mock_service, mock_ensure, mock_push):
        canonical = WorkItem.objects.create(
            creator_id=self.EMPLOYEE_EMAIL,
            executor_id=self.EMPLOYEE_EMAIL,
            title="Nhiệm vụ chuẩn",
            work_date="2026-09-08",
            source_sheet_row=self.ROW_NUMBER,
            source_task_index=1,
        )
        values = self.row_values()
        values[4] = "1. Nhiệm vụ sao chép\n2. Nhiệm vụ khác"
        values[9] = f"1. {canonical.sync_uid}\n2. {canonical.sync_uid}"

        response = self.post({"event_id": "evt-duplicate-uuid", "row": self.ROW_NUMBER, "values": values})

        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["createdCount"], 0)
        self.assertEqual(response.json()["updatedCount"], 0)
        self.assertEqual(response.json()["deletedCount"], 0)
        canonical.refresh_from_db()
        self.assertEqual(canonical.title, "Nhiệm vụ chuẩn")
        self.assertEqual(WorkItem.objects.filter(source_sheet_row=self.ROW_NUMBER).count(), 1)
        mock_push.assert_not_called()

    @mock.patch("work_schedule.sheet_sync.push_groups_to_sheet")
    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_sheet_webhook_writes_only_metadata_and_never_full_rewrites_visible_content(
        self, mock_service, mock_ensure, mock_metadata, mock_full_push
    ):
        mock_metadata.return_value = {"updated": True}

        response = self.post({
            "event_id": "evt-metadata-only",
            "row": self.ROW_NUMBER,
            "values": self.row_values("Sheet là bản chuẩn"),
            "edited_at": "2026-09-17T10:05:00+07:00",
            "editor_email": "thuanld@fermat.edu.vn",
        })

        self.assertEqual(response.status_code, 200, response.content)
        mock_full_push.assert_not_called()
        mock_metadata.assert_called_once()
        self.assertEqual(mock_metadata.call_args.args[1], self.ROW_NUMBER)


@mock.patch.dict(os.environ, {"SHEET_WEBHOOK_SECRET": "test-webhook-secret"})
@fixed_retention_today
class WorkScheduleMoveToTodaySyncTests(TestCase):
    """Moving unfinished tasks to today must reach the Sheet exactly as on the Web."""

    EMPLOYEE_EMAIL = "sondc@fermat.edu.vn"
    EMPLOYEE_ID = "EMP-ABD98A8B"
    OLD_DATE = date(2026, 9, 17)
    NEW_DATE = date(2026, 9, 18)
    OLD_ROW = 5101
    NEW_ROW = 5102

    def setUp(self):
        UserProfile.objects.filter(email=self.EMPLOYEE_EMAIL).delete()
        self.executor = UserProfile.objects.create(
            email=self.EMPLOYEE_EMAIL, name="Đặng Chí Sơn", role="EMPLOYEE", access_modules=[]
        )
        WorkItem.objects.filter(executor=self.executor).delete()
        WorkScheduleSheetChange.objects.all().delete()

    def sheet_row(self, work_date, items, sync_hash):
        content, self_notes, leader_notes, task_ids = _group_values(items)
        return [
            "Năm", work_date.strftime("%d/%m/%Y"), "38", "Đặng Chí Sơn",
            content, self_notes, leader_notes, self.EMPLOYEE_ID, "", task_ids, sync_hash,
        ]

    def live_hash(self, row):
        return _row_hash(*(row[index] for index in (4, 5, 6, 9)))

    def synced_item(self, title, work_date, row, order, status="todo"):
        return WorkItem.objects.create(
            creator=self.executor, executor=self.executor, title=title, work_date=work_date,
            daily_order=order, status=status, source_sheet_row=row, source_task_index=order,
        )

    def push(self, rows_by_number, groups, columns=None, attendance_only_groups=None, resolve_conflict_groups=None):
        from .sheet_sync import push_groups_to_sheet

        first = min(rows_by_number)
        rows = [rows_by_number.get(number, []) for number in range(first, max(rows_by_number) + 1)]
        service = mock.MagicMock()
        columns = columns or dict(
            weekday=0, date=1, week=2, staff=3, content=4, self_notes=5, leader_notes=6,
            employee_id=7, record_id=8, task_ids=9, sync_hash=10,
        )
        with mock.patch("work_schedule.sheet_sync.ensure_sync_columns", return_value=columns), \
             mock.patch("work_schedule.sheet_sync._retained_sheet_start_row", return_value=first), \
             mock.patch("work_schedule.sheet_sync._rows", return_value=rows), \
             mock.patch("work_schedule.sheet_sync._reorder_misplaced_web_rows", return_value=0), \
             mock.patch("work_schedule.sheet_sync._sheet_name_email_map", return_value={}), \
             mock.patch("work_schedule.sheet_sync.ensure_sheet_row_capacity"), \
             mock.patch("work_schedule.sheet_sync._formula_content_rows", return_value=set()), \
             mock.patch("work_schedule.sheet_sync._sheet_properties", return_value={"sheetId": 1}), \
             mock.patch("work_schedule.sheet_sync.retained_from", return_value=date(2026, 1, 1)):
            result = push_groups_to_sheet(
                service, groups, attendance_only_groups=attendance_only_groups,
                resolve_conflict_groups=resolve_conflict_groups,
            )
        writes = {}
        for call in service.spreadsheets.return_value.values.return_value.batchUpdate.call_args_list:
            body = call.kwargs["body"]
            for entry in body["data"]:
                writes[entry["range"]] = (body["valueInputOption"], entry["values"][0][0])
        return result, writes

    def test_move_reaches_sheet_even_when_stored_hash_was_turned_into_a_number(self):
        done = self.synced_item("Đã xong", self.OLD_DATE, self.OLD_ROW, 1, status="completed")
        moved = self.synced_item("Dự thảo hồ sơ thanh toán", self.OLD_DATE, self.OLD_ROW, 2)
        # The real Sheet showed "6,23E+07" in WEB_SYNC_HASH for this row.
        old_row = self.sheet_row(self.OLD_DATE, [done, moved], "6,23E+07")
        WorkItem.objects.filter(pk__in=[done.pk, moved.pk]).update(source_sync_hash=self.live_hash(old_row))
        today = self.synced_item("Việc hôm nay", self.NEW_DATE, self.NEW_ROW, 1)
        new_row = self.sheet_row(self.NEW_DATE, [today], "")
        new_row[10] = self.live_hash(new_row)
        WorkItem.objects.filter(pk=today.pk).update(source_sync_hash=new_row[10])

        from .views import _detach_from_sheet_row
        moved.refresh_from_db()
        moved.work_date = self.NEW_DATE
        moved.daily_order = 2
        _detach_from_sheet_row(moved)
        moved.save()

        result, writes = self.push(
            {self.OLD_ROW: old_row, self.NEW_ROW: new_row},
            {(self.EMPLOYEE_EMAIL, self.OLD_DATE), (self.EMPLOYEE_EMAIL, self.NEW_DATE)},
        )

        self.assertEqual(result["conflicts"], [])
        self.assertEqual(writes[f"'Lịch công tác'!E{self.OLD_ROW}"][1], "1. Đã xong")
        self.assertEqual(
            writes[f"'Lịch công tác'!E{self.NEW_ROW}"][1],
            "1. Việc hôm nay\n2. Dự thảo hồ sơ thanh toán",
        )
        # Hidden metadata is written verbatim so Sheets cannot turn it into a number.
        self.assertEqual(writes[f"'Lịch công tác'!K{self.OLD_ROW}"][0], "RAW")
        self.assertEqual(writes[f"'Lịch công tác'!J{self.NEW_ROW}"][0], "RAW")

    def test_row_edited_in_sheet_but_not_yet_ingested_is_still_a_conflict(self):
        item = self.synced_item("Việc cũ", self.OLD_DATE, self.OLD_ROW, 1)
        row = self.sheet_row(self.OLD_DATE, [item], "")
        row[10] = self.live_hash(row)
        WorkItem.objects.filter(pk=item.pk).update(source_sync_hash=row[10])
        row[4] = "1. Việc cũ\n2. Việc vừa gõ trên Sheet"

        result, writes = self.push({self.OLD_ROW: row}, {(self.EMPLOYEE_EMAIL, self.OLD_DATE)})

        self.assertEqual(len(result["conflicts"]), 1)
        self.assertNotIn(f"'Lịch công tác'!E{self.OLD_ROW}", writes)

    def test_retried_conflict_imports_the_sheet_edit_whose_webhook_was_lost(self):
        # 20-21/10/2026: webhook lỗi 403/429 nên sửa trên Sheet không về web,
        # rồi mọi thay đổi trên web của người–ngày đó bị bỏ qua là xung đột.
        kept = self.synced_item("Việc giữ lại", self.OLD_DATE, self.OLD_ROW, 1)
        removed = self.synced_item("Việc đã xóa trên Sheet", self.OLD_DATE, self.OLD_ROW, 2)
        row = self.sheet_row(self.OLD_DATE, [kept, removed], "")
        row[10] = self.live_hash(row)
        WorkItem.objects.filter(pk__in=[kept.pk, removed.pk]).update(source_sync_hash=row[10])
        kept_uid = str(WorkItem.objects.get(pk=kept.pk).sync_uid)
        # The lost Sheet edit: line 2 deleted, a new line typed.
        row[4] = "1. Việc giữ lại\n2. Việc gõ trên Sheet"
        row[5] = "1. Hoàn thành"
        row[9] = kept_uid
        moved_in = WorkItem.objects.create(
            creator=self.executor, executor=self.executor, title="Việc vừa chuyển sang",
            work_date=self.OLD_DATE, daily_order=1, source_sheet_row=None,
        )
        group = (self.EMPLOYEE_EMAIL, self.OLD_DATE)

        result, writes = self.push({self.OLD_ROW: row}, {group}, resolve_conflict_groups={group})

        self.assertEqual(result["conflicts"], [])
        titles = list(
            WorkItem.objects.filter(executor=self.executor, work_date=self.OLD_DATE)
            .order_by("daily_order").values_list("title", flat=True)
        )
        self.assertEqual(titles, ["Việc giữ lại", "Việc gõ trên Sheet", "Việc vừa chuyển sang"])
        self.assertFalse(WorkItem.objects.filter(pk=removed.pk).exists())
        self.assertTrue(WorkItem.objects.filter(pk=moved_in.pk).exists())
        self.assertEqual(WorkItem.objects.get(pk=kept.pk).status, WorkItem.STATUS_COMPLETED)
        self.assertEqual(
            writes[f"'Lịch công tác'!E{self.OLD_ROW}"][1],
            "1. Việc giữ lại\n2. Việc gõ trên Sheet\n3. Việc vừa chuyển sang",
        )

    def test_recovered_sheet_row_is_not_rewritten_when_the_web_has_nothing_to_add(self):
        item = self.synced_item("Việc cũ", self.OLD_DATE, self.OLD_ROW, 1)
        row = self.sheet_row(self.OLD_DATE, [item], "")
        row[10] = self.live_hash(row)
        WorkItem.objects.filter(pk=item.pk).update(source_sync_hash=row[10])
        row[4] = "1. Việc cũ\n2. Việc gõ trên Sheet"
        group = (self.EMPLOYEE_EMAIL, self.OLD_DATE)

        result, writes = self.push({self.OLD_ROW: row}, {group}, resolve_conflict_groups={group})

        self.assertEqual(result["conflicts"], [])
        self.assertEqual(
            WorkItem.objects.filter(executor=self.executor, work_date=self.OLD_DATE).count(), 2
        )
        self.assertNotIn(f"'Lịch công tác'!E{self.OLD_ROW}", writes)
        self.assertIn(f"'Lịch công tác'!K{self.OLD_ROW}", writes)
        row[9] = writes[f"'Lịch công tác'!J{self.OLD_ROW}"][1]
        row[10] = writes[f"'Lịch công tác'!K{self.OLD_ROW}"][1]
        # The next Web change of this day is no longer a conflict.
        WorkItem.objects.filter(executor=self.executor, work_date=self.OLD_DATE, daily_order=1).update(
            status=WorkItem.STATUS_COMPLETED
        )
        result, writes = self.push({self.OLD_ROW: row}, {group})
        self.assertEqual(result["conflicts"], [])
        self.assertEqual(writes[f"'Lịch công tác'!F{self.OLD_ROW}"][1], "1. Hoàn thành")

    def test_recovery_drops_stale_lines_of_tasks_moved_to_another_synced_day(self):
        # Chị Hà 20/10/2026: việc đã chuyển sang 21/10 và đã lên dòng 21/10,
        # nhưng dòng 20/10 vẫn còn mã ẩn của chúng nên cả dòng bị bỏ qua.
        stays = self.synced_item("Việc ở lại", self.OLD_DATE, self.OLD_ROW, 1)
        moved = self.synced_item("Việc đã chuyển", self.OLD_DATE, self.OLD_ROW, 2)
        old_row = self.sheet_row(self.OLD_DATE, [stays, moved], "")
        old_row[5] = "1. Đang thực hiện"
        WorkItem.objects.filter(pk=moved.pk).update(
            work_date=self.NEW_DATE, source_sheet_row=self.NEW_ROW, daily_order=1
        )
        group = (self.EMPLOYEE_EMAIL, self.OLD_DATE)

        result, writes = self.push({self.OLD_ROW: old_row}, {group}, resolve_conflict_groups={group})

        self.assertEqual(result["conflicts"], [])
        moved.refresh_from_db()
        self.assertEqual(moved.work_date, self.NEW_DATE)
        self.assertEqual(
            list(WorkItem.objects.filter(executor=self.executor, work_date=self.OLD_DATE).values_list("title", flat=True)),
            ["Việc ở lại"],
        )
        self.assertEqual(writes[f"'Lịch công tác'!E{self.OLD_ROW}"][1], "1. Việc ở lại")

    def test_recovery_merges_a_copied_line_that_carries_the_id_of_a_deleted_task(self):
        import uuid

        item = self.synced_item("Nhập thu chi hàng ngày", self.OLD_DATE, self.OLD_ROW, 1)
        row = self.sheet_row(self.OLD_DATE, [item], "")
        row[4] = "1. Nhập thu chi hàng ngày\n2. Nhập thu chi hàng ngày\n3. In báo cáo tháng 9"
        row[9] = f"{item.sync_uid}\n{uuid.uuid4()}\n"
        group = (self.EMPLOYEE_EMAIL, self.OLD_DATE)

        result, _ = self.push({self.OLD_ROW: row}, {group}, resolve_conflict_groups={group})

        self.assertEqual(result["conflicts"], [])
        self.assertEqual(
            list(WorkItem.objects.filter(executor=self.executor, work_date=self.OLD_DATE)
                 .order_by("daily_order").values_list("title", flat=True)),
            ["Nhập thu chi hàng ngày", "In báo cáo tháng 9"],
        )

    def test_pending_conflicts_are_retried_with_row_recovery(self):
        from .sheet_sync import _push_pending_changes

        fresh = WorkScheduleSheetChange.objects.create(executor_email=self.EMPLOYEE_EMAIL, work_date=self.NEW_DATE)
        retried = WorkScheduleSheetChange.objects.create(
            executor_email=self.EMPLOYEE_EMAIL, work_date=self.OLD_DATE,
            status=WorkScheduleSheetChange.STATUS_CONFLICT, attempts=1,
        )
        with mock.patch("work_schedule.sheet_sync.ensure_sync_columns"), \
             mock.patch("work_schedule.sheet_sync.push_groups_to_sheet", return_value={"conflicts": []}) as pushed, \
             mock.patch("work_schedule.sheet_sync.push_attendance_safely", return_value={}):
            _push_pending_changes(mock.MagicMock(), [fresh, retried], False)
        self.assertEqual(pushed.call_args.kwargs["resolve_conflict_groups"], {(self.EMPLOYEE_EMAIL, self.OLD_DATE)})

    def test_batch_move_detaches_tasks_until_they_are_written_to_the_new_row(self):
        user = get_user_model().objects.create_user(
            username=self.EMPLOYEE_EMAIL, email=self.EMPLOYEE_EMAIL, password="StrongPassword9921"
        )
        token = Token.objects.create(user=user).key
        moved = self.synced_item("Việc chưa xong", self.OLD_DATE, self.OLD_ROW, 1)

        response = self.client.post(
            "/api/work-schedule/items/batch",
            {"ids": [moved.pk], "action": "date", "date": self.NEW_DATE.isoformat()},
            content_type="application/json", HTTP_AUTHORIZATION=f"Bearer {token}",
        )

        self.assertEqual(response.status_code, 200, response.content)
        moved.refresh_from_db()
        self.assertEqual(moved.work_date, self.NEW_DATE)
        self.assertIsNone(moved.source_sheet_row)
        self.assertEqual(
            set(WorkScheduleSheetChange.objects.values_list("work_date", flat=True)),
            {self.OLD_DATE, self.NEW_DATE},
        )

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_sheet_edit_of_the_new_day_does_not_delete_a_task_not_yet_exported(self, *_):
        today = self.synced_item("Việc hôm nay", self.NEW_DATE, self.NEW_ROW, 1)
        moved = WorkItem.objects.create(
            creator=self.executor, executor=self.executor, title="Việc chuyển sang",
            work_date=self.NEW_DATE, daily_order=2, source_sheet_row=None,
        )
        values = self.sheet_row(self.NEW_DATE, [today], "")
        values[5] = "1. Hoàn thành"

        response = self.client.post(
            "/api/work-schedule/sheet-webhook",
            {"event_id": "evt-new-day-edit", "row": self.NEW_ROW, "values": values},
            content_type="application/json", HTTP_X_SHEET_WEBHOOK_SECRET="test-webhook-secret",
        )

        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(WorkItem.objects.filter(pk=moved.pk).exists())

    @mock.patch("work_schedule.sheet_sync.push_sheet_row_metadata", return_value={"updated": True})
    @mock.patch("work_schedule.sheet_sync.ensure_sync_columns")
    @mock.patch("work_schedule.sheet_sync._service")
    def test_editing_old_row_that_still_lists_moved_tasks_keeps_the_edit(self, *_):
        moved = self.synced_item("Việc đã chuyển", self.OLD_DATE, self.OLD_ROW, 1)
        remaining = self.synced_item("Việc ở lại", self.OLD_DATE, self.OLD_ROW, 2)
        values = self.sheet_row(self.OLD_DATE, [moved, remaining], "")
        values[5] = "2. Hoàn thành"
        from .views import _detach_from_sheet_row
        moved.work_date = self.NEW_DATE
        _detach_from_sheet_row(moved)
        moved.save()
        WorkScheduleSheetChange.objects.all().delete()

        response = self.client.post(
            "/api/work-schedule/sheet-webhook",
            {"event_id": "evt-old-row-edit", "row": self.OLD_ROW, "values": values},
            content_type="application/json", HTTP_X_SHEET_WEBHOOK_SECRET="test-webhook-secret",
        )

        self.assertEqual(response.status_code, 200, response.content)
        moved.refresh_from_db()
        remaining.refresh_from_db()
        self.assertEqual(moved.work_date, self.NEW_DATE)
        self.assertEqual(remaining.status, WorkItem.STATUS_COMPLETED)
        self.assertEqual(
            WorkItem.objects.filter(executor=self.executor, work_date=self.OLD_DATE).count(), 1
        )
        # The old row is queued for a rewrite that drops the moved line and id.
        self.assertTrue(WorkScheduleSheetChange.objects.filter(
            executor_email=self.EMPLOYEE_EMAIL, work_date=self.OLD_DATE,
        ).exists())

    def test_full_sync_keeps_a_web_move_queued_until_it_reaches_the_sheet(self):
        # Reported 12/10/2026 (Nguyễn Hải Hà): tasks moved to today on the Web
        # stayed on the old day in the Sheet. A full sync (row inserted on the
        # Sheet) kept both Sheet rows as they were and then marked the queued
        # move as done, so no later export ever rewrote them.
        from .sheet_sync import _two_way_sync
        from .views import _detach_from_sheet_row

        done = self.synced_item("Đã xong", self.OLD_DATE, self.OLD_ROW, 1, status="completed")
        moved = self.synced_item("Việc chuyển sang hôm nay", self.OLD_DATE, self.OLD_ROW, 2)
        # The hidden hash cell does not match the visible row: an old push let
        # Sheets turn it into a number, and today's row was typed by hand.
        old_row = self.sheet_row(self.OLD_DATE, [done, moved], "6,23E+07")
        WorkItem.objects.filter(pk__in=[done.pk, moved.pk]).update(source_sync_hash=self.live_hash(old_row))
        today = self.synced_item("Việc hôm nay", self.NEW_DATE, self.NEW_ROW, 1)
        new_row = self.sheet_row(self.NEW_DATE, [today], "")
        WorkItem.objects.filter(pk=today.pk).update(source_sync_hash=self.live_hash(new_row))
        WorkScheduleSheetChange.objects.all().delete()

        moved.refresh_from_db()
        moved.work_date = self.NEW_DATE
        moved.daily_order = 2
        _detach_from_sheet_row(moved)
        moved.save()
        self.assertEqual(WorkScheduleSheetChange.objects.filter(status="pending").count(), 2)

        rows = {self.OLD_ROW: old_row, self.NEW_ROW: new_row}
        columns = dict(
            weekday=0, date=1, week=2, staff=3, content=4, self_notes=5, leader_notes=6,
            employee_id=7, record_id=8, task_ids=9, sync_hash=10,
        )
        service = mock.MagicMock()
        with mock.patch("work_schedule.sheet_sync._service", return_value=service), \
             mock.patch("work_schedule.sheet_sync.ensure_sync_columns", return_value=columns), \
             mock.patch("work_schedule.sheet_sync._retained_sheet_start_row", return_value=self.OLD_ROW), \
             mock.patch("work_schedule.sheet_sync._rows", return_value=[rows[self.OLD_ROW], rows[self.NEW_ROW]]), \
             mock.patch("work_schedule.sheet_sync._row_task_format_runs_map", return_value={}), \
             mock.patch("work_schedule.sheet_sync._reorder_misplaced_web_rows", return_value=0), \
             mock.patch("work_schedule.sheet_sync._sheet_name_email_map", return_value={}), \
             mock.patch("work_schedule.sheet_sync.ensure_sheet_row_capacity"), \
             mock.patch("work_schedule.sheet_sync._formula_content_rows", return_value=set()), \
             mock.patch("work_schedule.sheet_sync._sheet_properties", return_value={"sheetId": 1}), \
             mock.patch("work_schedule.sheet_sync.push_attendance_safely", return_value={}), \
             mock.patch("work_schedule.sheet_sync.purge_expired_work_schedule"), \
             mock.patch("work_schedule.sheet_sync.retained_from", return_value=date(2026, 1, 1)):
            _two_way_sync(None, self.OLD_DATE, self.NEW_DATE)

        moved.refresh_from_db()
        self.assertEqual(moved.work_date, self.NEW_DATE)
        pending = set(WorkScheduleSheetChange.objects.filter(status="pending").values_list("work_date", flat=True))
        self.assertEqual(pending, {self.OLD_DATE, self.NEW_DATE})

        result, writes = self.push(rows, {(self.EMPLOYEE_EMAIL, self.OLD_DATE), (self.EMPLOYEE_EMAIL, self.NEW_DATE)})

        self.assertEqual(result["conflicts"], [])
        self.assertEqual(writes[f"'Lịch công tác'!E{self.OLD_ROW}"][1], "1. Đã xong")
        self.assertEqual(
            writes[f"'Lịch công tác'!E{self.NEW_ROW}"][1],
            "1. Việc hôm nay\n2. Việc chuyển sang hôm nay",
        )

    def test_push_keeps_hours_typed_in_the_sheet_when_the_web_has_no_timesheet(self):
        # Reported 13/10/2026: Mr Thuận types "Onl: 19h00-22h00." straight into
        # "Chấm công"; he has no Công ca entries, so every push blanked the cell.
        item = self.synced_item("Việc hôm nay", self.NEW_DATE, self.NEW_ROW, 1)
        row = self.sheet_row(self.NEW_DATE, [item], "")
        row[10] = self.live_hash(row)
        WorkItem.objects.filter(pk=item.pk).update(source_sync_hash=row[10])
        row.append("Onl: 19h00-22h00.")  # the visible "Chấm công" cell
        WorkItem.objects.filter(pk=item.pk).update(title="Việc hôm nay (đã sửa)")

        columns = dict(
            weekday=0, date=1, week=2, staff=3, content=4, self_notes=5, leader_notes=6,
            employee_id=7, record_id=8, task_ids=9, sync_hash=10, attendance=11,
        )
        result, writes = self.push({self.NEW_ROW: row}, {(self.EMPLOYEE_EMAIL, self.NEW_DATE)}, columns)

        self.assertEqual(result["conflicts"], [])
        self.assertIn(f"'Lịch công tác'!E{self.NEW_ROW}", writes)
        self.assertNotIn(f"'Lịch công tác'!L{self.NEW_ROW}", writes)

    def test_attendance_only_push_writes_the_attendance_cell_and_leaves_typed_content_alone(self):
        # Lưu chấm công trên web từng ghi lại cả ô nội dung (đánh số lại, rút gọn).
        from attendance.models import TimesheetEntry

        item = self.synced_item("Việc hôm nay", self.NEW_DATE, self.NEW_ROW, 1)
        row = self.sheet_row(self.NEW_DATE, [item], "")
        row[10] = self.live_hash(row)
        WorkItem.objects.filter(pk=item.pk).update(source_sync_hash=row[10])
        row.append("")
        TimesheetEntry.objects.create(
            employee=item.executor, work_date=self.NEW_DATE, shift_number=1,
            shift_start=time(8, 0), shift_end=time(17, 0), work_mode="direct",
        )
        columns = dict(
            weekday=0, date=1, week=2, staff=3, content=4, self_notes=5, leader_notes=6,
            employee_id=7, record_id=8, task_ids=9, sync_hash=10, attendance=11,
        )
        group = (self.EMPLOYEE_EMAIL, self.NEW_DATE)
        _, writes = self.push({self.NEW_ROW: row}, {group}, columns, attendance_only_groups={group})
        self.assertEqual(writes[f"'Lịch công tác'!L{self.NEW_ROW}"][1], "Off: 08h00-17h00.")
        for column in "EFGJK":
            self.assertNotIn(f"'Lịch công tác'!{column}{self.NEW_ROW}", writes)

        WorkItem.objects.filter(pk=item.pk).update(title="Việc hôm nay (đã sửa)")
        _, writes = self.push({self.NEW_ROW: row}, {group}, columns)
        self.assertIn(f"'Lịch công tác'!E{self.NEW_ROW}", writes)

    def test_day_off_without_tasks_never_recreates_a_deleted_sheet_row(self):
        # Báo lỗi 14/12/2026: chị Anh xóa hai dòng trống CN 06/12 và Thứ Hai
        # 07/12 (chỉ có chấm công "Nghỉ", không có việc). Mỗi lượt đồng bộ đầy
        # đủ, web lại chèn hai dòng trống đó vào giữa lịch cũ.
        from attendance.models import TimesheetEntry

        TimesheetEntry.objects.create(
            employee=self.executor, work_date=self.OLD_DATE, shift_number=1,
            shift_start=time(8, 0), shift_end=time(17, 0), is_day_off=True,
        )
        item = self.synced_item("Việc hôm nay", self.NEW_DATE, self.NEW_ROW, 1)
        row = self.sheet_row(self.NEW_DATE, [item], "")
        row[10] = self.live_hash(row)
        WorkItem.objects.filter(pk=item.pk).update(source_sync_hash=row[10])

        from .sheet_sync import push_groups_to_sheet
        service = mock.MagicMock()
        columns = dict(
            weekday=0, date=1, week=2, staff=3, content=4, self_notes=5, leader_notes=6,
            employee_id=7, record_id=8, task_ids=9, sync_hash=10,
        )
        with mock.patch("work_schedule.sheet_sync.ensure_sync_columns", return_value=columns), \
             mock.patch("work_schedule.sheet_sync._retained_sheet_start_row", return_value=self.NEW_ROW), \
             mock.patch("work_schedule.sheet_sync._rows", return_value=[row]), \
             mock.patch("work_schedule.sheet_sync._reorder_misplaced_web_rows", return_value=0), \
             mock.patch("work_schedule.sheet_sync._sheet_name_email_map", return_value={}), \
             mock.patch("work_schedule.sheet_sync.ensure_sheet_row_capacity"), \
             mock.patch("work_schedule.sheet_sync._sheet_properties", return_value={"sheetId": 1}), \
             mock.patch("work_schedule.sheet_sync.retained_from", return_value=date(2026, 1, 1)):
            push_groups_to_sheet(service, {(self.EMPLOYEE_EMAIL, self.OLD_DATE), (self.EMPLOYEE_EMAIL, self.NEW_DATE)})

        service.spreadsheets.return_value.batchUpdate.assert_not_called()
        written = [
            entry["values"][0][0]
            for call in service.spreadsheets.return_value.values.return_value.batchUpdate.call_args_list
            for entry in call.kwargs["body"]["data"]
        ]
        self.assertNotIn(self.OLD_DATE.strftime("%d/%m/%Y"), written)

    def test_push_leaves_an_unchanged_content_cell_alone_to_keep_its_sheet_formatting(self):
        # Ghi lại một giá trị xóa định dạng chữ trong ô: 20/10/2026 chị Liên bỏ
        # đậm trên Sheet, một lần lưu đánh giá trên web làm ô đậm lại.
        item = self.synced_item("Việc hôm nay", self.NEW_DATE, self.NEW_ROW, 1)
        row = self.sheet_row(self.NEW_DATE, [item], "")
        row[10] = self.live_hash(row)
        WorkItem.objects.filter(pk=item.pk).update(source_sync_hash=row[10])
        WorkItem.objects.filter(pk=item.pk).update(status=WorkItem.STATUS_COMPLETED)

        result, writes = self.push({self.NEW_ROW: row}, {(self.EMPLOYEE_EMAIL, self.NEW_DATE)})

        self.assertEqual(result["conflicts"], [])
        self.assertNotIn(f"'Lịch công tác'!E{self.NEW_ROW}", writes)
        self.assertEqual(writes[f"'Lịch công tác'!F{self.NEW_ROW}"][1], "Hoàn thành")

    def test_attendance_only_flag_is_dropped_when_the_same_day_also_has_a_content_change(self):
        from .sheet_sync import _push_pending_changes

        a = WorkScheduleSheetChange.objects.create(executor_email=self.EMPLOYEE_EMAIL, work_date=self.OLD_DATE, attendance_only=True)
        b = WorkScheduleSheetChange.objects.create(executor_email=self.EMPLOYEE_EMAIL, work_date=self.OLD_DATE)
        c = WorkScheduleSheetChange.objects.create(executor_email=self.EMPLOYEE_EMAIL, work_date=self.NEW_DATE, attendance_only=True)
        with mock.patch("work_schedule.sheet_sync.ensure_sync_columns"),              mock.patch("work_schedule.sheet_sync.push_groups_to_sheet", return_value={"conflicts": []}) as pushed,              mock.patch("work_schedule.sheet_sync.push_attendance_safely", return_value={}):
            _push_pending_changes(mock.MagicMock(), [a, b, c], False)
        self.assertEqual(pushed.call_args.kwargs["attendance_only_groups"], {(self.EMPLOYEE_EMAIL, self.NEW_DATE)})

    def test_one_run_also_exports_changes_saved_while_it_was_writing(self):
        # A change saved during an export used to wait for the 2-minute timer,
        # because the worker started for it found the lease busy and exited.
        from .sheet_sync import sync_to_sheet

        WorkScheduleSheetChange.objects.create(executor_email=self.EMPLOYEE_EMAIL, work_date=self.OLD_DATE)
        calls = []

        def push(service, groups, force=False, attendance_only_groups=None, resolve_conflict_groups=None):
            calls.append(set(groups))
            if len(calls) == 1:
                WorkScheduleSheetChange.objects.create(executor_email=self.EMPLOYEE_EMAIL, work_date=self.NEW_DATE)
            return {"groups": len(groups), "tasks": 0, "conflicts": []}

        with mock.patch("work_schedule.sheet_sync._service"), \
             mock.patch("work_schedule.sheet_sync.ensure_sync_columns"), \
             mock.patch("work_schedule.sheet_sync.push_groups_to_sheet", side_effect=push), \
             mock.patch("work_schedule.sheet_sync.push_attendance_safely", return_value={}):
            result = sync_to_sheet()

        self.assertEqual(calls, [{(self.EMPLOYEE_EMAIL, self.OLD_DATE)}, {(self.EMPLOYEE_EMAIL, self.NEW_DATE)}])
        self.assertEqual(result["rounds"], 2)
        self.assertFalse(WorkScheduleSheetChange.objects.exclude(status=WorkScheduleSheetChange.STATUS_DONE).exists())

    def test_sync_columns_are_checked_once_per_run(self):
        from .sheet_sync import ensure_sync_columns

        service = mock.MagicMock()
        spreadsheets = service.spreadsheets.return_value
        spreadsheets.get.return_value.execute.return_value = {
            "sheets": [{"properties": {"title": "Lịch công tác", "sheetId": 7, "gridProperties": {"columnCount": 20}}}],
        }
        spreadsheets.values.return_value.get.return_value.execute.return_value = {"values": [[
            "Thứ", "Ngày", "Tuần", "Chủ trì", "Nội dung công việc", "Tự đánh giá", "LĐ đánh giá",
            "EmployeeID", "WEB_RECORD_ID", "WEB_TASK_IDS", "WEB_SYNC_HASH",
        ]]}
        first = ensure_sync_columns(service)
        writes = spreadsheets.batchUpdate.call_count
        reads = spreadsheets.get.call_count + spreadsheets.values.return_value.get.call_count

        self.assertEqual(ensure_sync_columns(service), first)
        self.assertEqual(spreadsheets.batchUpdate.call_count, writes)
        self.assertEqual(spreadsheets.get.call_count + spreadsheets.values.return_value.get.call_count, reads)

    def test_sync_columns_are_hidden_rarely_and_a_refusal_does_not_stop_the_sync(self):
        # 19-20/10/2026: Google trả 403 cho lệnh ẩn cột, mọi webhook hỏng theo.
        # 21/10/2026: mỗi webhook đọc lại thông tin tab, vượt hạn mức đọc (429).
        from authentication.models import SystemConfig
        from .sheet_sync import HIDDEN_COLUMNS_CONFIG_KEY, ensure_sync_columns

        SystemConfig.objects.filter(key=HIDDEN_COLUMNS_CONFIG_KEY).delete()

        def service_mock(hide_error=None):
            service = mock.MagicMock()
            spreadsheets = service.spreadsheets.return_value
            spreadsheets.get.return_value.execute.return_value = {
                "sheets": [{"properties": {"title": "Lịch công tác", "sheetId": 7, "gridProperties": {"columnCount": 20}}}],
            }
            spreadsheets.values.return_value.get.return_value.execute.return_value = {"values": [[
                "Thứ", "Ngày", "Tuần", "Chủ trì", "Nội dung công việc", "Tự đánh giá", "LĐ đánh giá",
                "EmployeeID", "WEB_RECORD_ID", "WEB_TASK_IDS", "WEB_SYNC_HASH",
            ]]}
            if hide_error:
                spreadsheets.batchUpdate.return_value.execute.side_effect = hide_error
            return service, spreadsheets

        refused, spreadsheets = service_mock(hide_error=RuntimeError("403 The caller does not have permission"))
        self.assertEqual(ensure_sync_columns(refused)["sync_hash"], 10)
        self.assertEqual(spreadsheets.batchUpdate.call_count, 1)

        first, spreadsheets = service_mock()
        ensure_sync_columns(first)
        self.assertEqual(spreadsheets.batchUpdate.call_count, 1)

        later, spreadsheets = service_mock()
        self.assertEqual(ensure_sync_columns(later)["task_ids"], 9)
        self.assertEqual(spreadsheets.batchUpdate.call_count, 0)
        self.assertEqual(spreadsheets.get.call_count, 0)

    def test_conflicts_are_retried_instead_of_being_dropped_forever(self):
        from .sheet_sync import sync_to_sheet

        change = WorkScheduleSheetChange.objects.create(
            executor_email=self.EMPLOYEE_EMAIL, work_date=self.OLD_DATE,
            status=WorkScheduleSheetChange.STATUS_CONFLICT, attempts=1,
        )
        WorkScheduleSheetChange.objects.filter(pk=change.pk).update(
            processed_at=timezone.now() - timedelta(minutes=10)
        )
        with mock.patch("work_schedule.sheet_sync._service"), \
             mock.patch("work_schedule.sheet_sync.ensure_sync_columns"), \
             mock.patch("work_schedule.sheet_sync.push_groups_to_sheet", return_value={"conflicts": []}) as pushed, \
             mock.patch("work_schedule.sheet_sync.push_groups_to_attendance_sheet", return_value={}):
            sync_to_sheet()

        self.assertIn((self.EMPLOYEE_EMAIL, self.OLD_DATE), pushed.call_args.args[1])
        change.refresh_from_db()
        self.assertEqual(change.status, WorkScheduleSheetChange.STATUS_DONE)


class WorkSchedulePersonalTaskEmphasisTests(TestCase):
    def test_viec_ca_nhan_is_a_personal_task_in_any_unicode_form(self):
        import unicodedata

        from .sheet_parser import is_personal_task

        for title in (
            "(Việc cá nhân) Đi dạy cả ngày",
            "Đi công tác cả ngày (việc cá nhân);",
            "[Việc cá nhân] 8h00: Đi dạy",
            unicodedata.normalize("NFD", "(Việc cá nhân) Đi dạy cả ngày"),
        ):
            with self.subTest(title=title):
                self.assertTrue(is_personal_task(title))
        self.assertFalse(is_personal_task("Phân công việc cho cá nhân phụ trách"))

    def test_personal_task_is_never_bold_in_the_sheet_even_with_bold_runs(self):
        items = [
            SimpleNamespace(title="Phối hợp đề thi", priority="medium", sheet_emphasis=None, title_format_runs=[]),
            SimpleNamespace(
                title="(Việc cá nhân) Đi dạy cả ngày", priority="high", sheet_emphasis=None,
                title_format_runs=[{"startIndex": 0, "bold": True, "italic": True}],
            ),
        ]
        content = "1. Phối hợp đề thi\n2. (Việc cá nhân) Đi dạy cả ngày"
        runs = _build_content_format_runs(content, items)
        second_line = len("1. Phối hợp đề thi\n")
        self.assertFalse([run for run in runs if run["startIndex"] <= second_line][-1]["format"]["bold"])
        self.assertFalse(any(run["format"].get("bold") for run in runs))

    def test_saving_a_personal_task_drops_stored_emphasis(self):
        profile = UserProfile.objects.create(email="dung@example.com", name="Dũng", role="EMPLOYEE", access_modules=[])
        item = WorkItem.objects.create(
            creator=profile, executor=profile, title="(Việc cá nhân) Đi dạy cả ngày",
            work_date=date(2026, 9, 18), priority="high",
            title_format_runs=[{"startIndex": 0, "bold": True}],
        )
        item.refresh_from_db()
        self.assertEqual(item.priority, "medium")
        self.assertEqual(item.title_format_runs, [])
