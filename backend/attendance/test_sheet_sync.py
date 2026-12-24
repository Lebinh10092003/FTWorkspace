from datetime import date, time
from unittest import mock

from django.test import TestCase

from authentication.models import Department, SystemConfig, UserProfile
from digital_training.models import TrainingSession

from .models import TimesheetEntry
from .sheet_sync import _date_rows, push_groups_to_attendance_sheet


SPREADSHEET_ID = "1OvmMuvQuquVyTyjZVm8yDGryWz6Lp5vIny3Ttei7SH8"


class AttendanceSheetSyncTests(TestCase):
    def setUp(self):
        self.profile = UserProfile.objects.create(
            email="phong@example.com",
            name="Nguyễn Thanh Phong",
            role="EMPLOYEE",
        )
        SystemConfig.objects.update_or_create(
            key="monthly_sheet_links",
            defaults={
                "data": {
                    "links": {
                        "attendance": {
                            "2026-09": f"https://docs.google.com/spreadsheets/d/{SPREADSHEET_ID}/edit"
                        }
                    }
                }
            },
        )

    def service(self, month="9"):
        service = mock.Mock()
        sheets = service.spreadsheets.return_value
        values = sheets.values.return_value
        sheets.get.return_value.execute.return_value = {
            "sheets": [{
                "properties": {
                    "sheetId": 1088395873,
                    "title": self.profile.name,
                    "gridProperties": {"rowCount": 1000, "columnCount": 32},
                }
            }]
        }
        values.batchGet.return_value.execute.return_value = {
            "valueRanges": [
                {"values": [[month, "2026"]]},
                {"values": [["Ba", "1"], ["Tư", "2"], ["Năm", "3"], ["Sáu", "4"]]},
            ]
        }
        values.batchUpdate.return_value.execute.return_value = {}
        sheets.batchUpdate.return_value.execute.return_value = {}
        return service

    def create_shift(self, number, start_hour=8, mode="direct"):
        return TimesheetEntry.objects.create(
            employee=self.profile,
            work_date=date(2026, 9, 3),
            shift_number=number,
            shift_start=time(start_hour, 0),
            shift_end=time(start_hour + 1, 0),
            work_mode=mode,
        )

    def test_tab_copied_from_a_30_day_month_gets_the_31st_inside_the_totals(self):
        SystemConfig.objects.filter(key="monthly_sheet_links").update(data={"links": {"attendance": {
            "2026-10": f"https://docs.google.com/spreadsheets/d/{SPREADSHEET_ID}/edit"}}})
        TimesheetEntry.objects.create(employee=self.profile, work_date=date(2026, 10, 31), shift_number=1,
            shift_start=time(8, 0), shift_end=time(9, 0), work_mode="direct")
        service = self.service(month="10")
        labels = ["Năm", "Sáu", "Bảy", "CN", "Hai", "Ba", "Tư"]
        service.spreadsheets.return_value.values.return_value.batchGet.return_value.execute.return_value = {
            "valueRanges": [{"values": [["10", "2026"]]},
                            {"values": [[labels[(day - 1) % 7], str(day)] for day in range(1, 31)] + [["Tổng"]]}]}

        result = push_groups_to_attendance_sheet(service, {(self.profile.email, date(2026, 10, 31))})

        self.assertEqual(result["skipped"], [])
        self.assertEqual(result["insertedRows"], 1)
        insert = service.spreadsheets.return_value.batchUpdate.call_args_list[0].kwargs["body"]["requests"][0]["insertDimension"]
        # Day 30 sits on row 38; the new row is inserted above it (index 37) so
        # SUM(…9:…38) grows, then the freed row 39 becomes the 31st.
        self.assertEqual((insert["range"]["startIndex"], insert["range"]["endIndex"]), (37, 38))
        writes = [call.kwargs["body"]["data"] for call in service.spreadsheets.return_value.values.return_value.batchUpdate.call_args_list]
        self.assertIn({"range": "'Nguyễn Thanh Phong'!A39:B39", "values": [["Bảy", 31]]}, writes[0])
        self.assertTrue(any(item["range"] == "'Nguyễn Thanh Phong'!C39:E39" and item["values"][0][:2] == ["08:00", "09:00"] for item in writes[-1]))

    def test_date_lookup_requires_weekday_and_uses_column_b(self):
        rows = [["Ba", "1"], ["", "2"], ["Tổng", "3"], ["Năm", "3"]]
        self.assertEqual(dict(_date_rows(rows)), {1: [9], 3: [12]})

    def test_writes_only_shift_columns_and_training_note_column(self):
        self.create_shift(1, 8)
        self.create_shift(2, 13, "online")
        TrainingSession.objects.create(
            title="B1 GCE THCS Nguyễn Du",
            session_date=date(2026, 9, 3),
            instructor_name=self.profile.name,
            status="planned",
        )
        service = self.service()

        result = push_groups_to_attendance_sheet(
            service, {(self.profile.email, date(2026, 9, 3))}
        )

        self.assertEqual(result["groups"], 1)
        data = service.spreadsheets.return_value.values.return_value.batchUpdate.call_args.kwargs["body"]["data"]
        self.assertEqual([item["range"] for item in data], [
            "'Nguyễn Thanh Phong'!C11:E11",
            "'Nguyễn Thanh Phong'!F11:H11",
            "'Nguyễn Thanh Phong'!R11",
        ])
        self.assertEqual(data[0]["values"], [["08:00", "09:00", False]])
        self.assertEqual(data[1]["values"], [["13:00", "14:00", True]])
        self.assertEqual(data[2]["values"], [["Tập huấn B1 GCE THCS Nguyễn Du"]])
        format_body = service.spreadsheets.return_value.batchUpdate.call_args.kwargs["body"]
        self.assertEqual(format_body["requests"][0]["repeatCell"]["range"]["startColumnIndex"], 17)

    def test_shift_without_web_data_is_never_blanked_on_the_sheet(self):
        self.create_shift(1, 8)
        service = self.service()

        push_groups_to_attendance_sheet(
            service, {(self.profile.email, date(2026, 9, 3))}
        )

        data = service.spreadsheets.return_value.values.return_value.batchUpdate.call_args.kwargs["body"]["data"]
        ranges = [item["range"] for item in data]
        self.assertIn("'Nguyễn Thanh Phong'!C11:E11", ranges)
        self.assertNotIn("'Nguyễn Thanh Phong'!F11:H11", ranges)
        self.assertNotIn("'Nguyễn Thanh Phong'!I11:K11", ranges)

    @mock.patch("attendance.sheet_sync.timezone.localdate", return_value=date(2026, 9, 2))
    def test_future_training_session_is_not_written_to_note_column(self, _localdate):
        self.create_shift(1, 8)
        TrainingSession.objects.create(
            title="Lịch tập huấn tương lai",
            session_date=date(2026, 9, 3),
            instructor_name=self.profile.name,
            status="planned",
        )
        service = self.service()

        push_groups_to_attendance_sheet(
            service, {(self.profile.email, date(2026, 9, 3))}
        )

        data = service.spreadsheets.return_value.values.return_value.batchUpdate.call_args.kwargs["body"]["data"]
        self.assertEqual(data[1], {
            "range": "'Nguyễn Thanh Phong'!R11",
            "values": [[""]],
        })
        format_body = service.spreadsheets.return_value.batchUpdate.call_args.kwargs["body"]
        self.assertEqual(
            format_body["requests"][0]["repeatCell"]["cell"],
            {"userEnteredFormat": {}},
        )

    def test_more_than_three_shifts_inserts_inherited_row_and_continues(self):
        for number, hour in enumerate((8, 10, 13, 16), start=1):
            self.create_shift(number, hour)
        service = self.service()

        result = push_groups_to_attendance_sheet(
            service, {(self.profile.email, date(2026, 9, 3))}
        )

        self.assertEqual(result["insertedRows"], 1)
        structural = service.spreadsheets.return_value.batchUpdate.call_args_list[0].kwargs["body"]["requests"]
        self.assertIn("insertDimension", structural[0])
        self.assertIn("copyPaste", structural[1])
        data = service.spreadsheets.return_value.values.return_value.batchUpdate.call_args.kwargs["body"]["data"]
        self.assertEqual([item["range"] for item in data], [
            "'Nguyễn Thanh Phong'!C11:E11",
            "'Nguyễn Thanh Phong'!F11:H11",
            "'Nguyễn Thanh Phong'!I11:K11",
            "'Nguyễn Thanh Phong'!R11",
            "'Nguyễn Thanh Phong'!C12:E12",
            "'Nguyễn Thanh Phong'!R12",
        ])
        self.assertEqual(data[4]["values"], [["16:00", "17:00", False]])

    def test_wrong_m4_skips_the_group_without_any_value_write(self):
        self.create_shift(1)
        service = self.service(month="8")

        result = push_groups_to_attendance_sheet(
            service, {(self.profile.email, date(2026, 9, 3))}
        )

        self.assertIn("M4 đang là tháng 8", result["skipped"][0]["reason"])
        service.spreadsheets.return_value.values.return_value.batchUpdate.assert_not_called()

    def test_missing_date_row_skips_only_that_day(self):
        self.create_shift(1)
        service = self.service()

        result = push_groups_to_attendance_sheet(
            service, {(self.profile.email, date(2026, 9, 3)), (self.profile.email, date(2026, 9, 30))}
        )

        self.assertEqual([item["date"] for item in result["skipped"]], ["2026-09-30"])
        self.assertEqual(result["groups"], 1)
        service.spreadsheets.return_value.values.return_value.batchUpdate.assert_called_once()


class AttendanceSheetInvigilationTests(TestCase):
    """Cột 200%: giờ gốc của ca trông thi Chủ nhật, chỉ team Khảo thí."""

    SUNDAY = date(2026, 9, 6)

    def setUp(self):
        self.profile = UserProfile.objects.create(email="kt@example.com", name="Người Khảo Thí", role="EMPLOYEE")
        examination = Department.objects.create(name="Khảo thí", code="EXAMINATION")
        self.profile.departments.add(examination)
        SystemConfig.objects.update_or_create(key="monthly_sheet_links", defaults={"data": {"links": {
            "attendance": {"2026-09": f"https://docs.google.com/spreadsheets/d/{SPREADSHEET_ID}/edit"}}}})

    def service(self, header=None, formulas=None):
        service = mock.Mock()
        sheets = service.spreadsheets.return_value
        values = sheets.values.return_value
        sheets.get.return_value.execute.return_value = {"sheets": [{"properties": {
            "sheetId": 7, "title": self.profile.name, "gridProperties": {"rowCount": 1000, "columnCount": 32}}}]}
        header = header if header is not None else [[], [], [], [], [], [], ["Thứ", "Ngày"] + [""] * 15 + ["Ghi chú", "Giờ làm 200%"]]
        values.batchGet.return_value.execute.return_value = {"valueRanges": [
            {"values": [["9", "2026"]]},
            {"values": [["Bảy", "5"], ["CN", "6"], ["Hai", "7"]]},
            {"values": header},
        ]}
        values.get.return_value.execute.return_value = {"values": formulas or []}
        values.batchUpdate.return_value.execute.return_value = {}
        sheets.batchUpdate.return_value.execute.return_value = {}
        return service

    def shift(self, number, start, end, invigilation=True, mode="direct"):
        entry = TimesheetEntry.objects.create(employee=self.profile, work_date=self.SUNDAY, shift_number=number,
            shift_start=start, shift_end=end, work_mode=mode, is_invigilation=invigilation)
        return entry

    def writes(self, service):
        return service.spreadsheets.return_value.values.return_value.batchUpdate.call_args.kwargs["body"]["data"]

    def test_original_hours_go_to_the_200_percent_column_of_the_sunday_row(self):
        self.shift(1, time(8, 0), time(12, 0))
        self.shift(2, time(13, 30), time(15, 0))
        self.shift(3, time(16, 0), time(17, 0), invigilation=False)
        service = self.service()

        result = push_groups_to_attendance_sheet(service, {(self.profile.email, self.SUNDAY)})

        self.assertEqual(result["skipped"], [])
        # "Giờ làm 200%" là cột S (chỉ số 18); ngày 6 ở dòng 10. Ghi giờ gốc 5.5, không nhân đôi.
        self.assertIn({"range": "'Người Khảo Thí'!S10", "values": [[5.5]]}, self.writes(service))

    def test_formula_cell_in_200_percent_column_is_never_overwritten(self):
        self.shift(1, time(8, 0), time(12, 0))
        service = self.service(formulas=[[""], ["=SUM(C10:K10)"]])

        result = push_groups_to_attendance_sheet(service, {(self.profile.email, self.SUNDAY)})

        self.assertFalse(any(item["range"].endswith("!S10") for item in self.writes(service)))
        self.assertIn("công thức", result["skipped"][0]["reason"])

    def test_tab_without_200_percent_header_writes_shifts_and_logs(self):
        self.shift(1, time(8, 0), time(12, 0))
        service = self.service(header=[["Thứ", "Ngày"]])

        result = push_groups_to_attendance_sheet(service, {(self.profile.email, self.SUNDAY)})

        ranges = [item["range"] for item in self.writes(service)]
        self.assertIn("'Người Khảo Thí'!C10:E10", ranges)
        self.assertIn("200%", result["skipped"][0]["reason"])

    def test_non_examination_member_never_touches_the_200_percent_column(self):
        self.profile.departments.clear()
        self.shift(1, time(8, 0), time(12, 0))
        service = self.service()

        push_groups_to_attendance_sheet(service, {(self.profile.email, self.SUNDAY)})

        self.assertFalse(any(item["range"].endswith("!S10") for item in self.writes(service)))
