"""Room output Sheet: one tab per room, web -> Sheet only."""
from unittest.mock import MagicMock, patch

from django.test import TestCase
from django.utils import timezone

from authentication.models import UserProfile
from .models import (Candidate, CandidateParticipation, ExamInvigilationShift, ExamRoom, ExamSession, ExaminationSheet,
                     RoundResult)
from .room_sheet import HEADER, export_room_sheet, room_tabs


class RoomSheetTests(TestCase):
    def setUp(self):
        self.session = ExamSession.objects.create(id='fimo-r', competition_id='FIMO', code='FIMO', name='FIMO', parent='FT', organizer='FT',
            time='2026-2027', sort_key='1', rounds=[{'id': 'round-national', 'name': 'Vòng loại Quốc gia', 'slots': [
                {'id': 'ca-1', 'date': '2026-10-11', 'time': '09:00-10:00', 'label': 'Ca 1'},
                {'id': 'ca-2', 'date': '2026-10-11', 'time': '10:30-11:30', 'label': 'Ca 2'}]}])
        self.rooms = {}
        for occurrence in ('ca-2', 'ca-1'):
            self.rooms[occurrence] = ExamRoom.objects.create(session=self.session, round_id='round-national', occurrence_id=occurrence,
                round_name='Vòng loại Quốc gia', common_name='Room', room_number='1', label='Room 1', mode=ExamRoom.MODE_ONLINE,
                link='https://meet.google.com/aju-tvvv-kik')
        for index, (occurrence, name) in enumerate([('ca-1', 'Trần Bình'), ('ca-1', 'Lê An'), ('ca-2', 'Phạm Cường')]):
            candidate = Candidate.objects.create(id=f'FT-R{index}', code=f'FT-R{index}', name=name, birth_date='2014-02-19', class_name='7T5',
                school='THCS Cầu Giấy B', phone='0976626340', email=f'r{index}@example.test', parent='Phụ huynh', sort_key=name)
            participation = CandidateParticipation.objects.create(candidate=candidate, session=self.session)
            RoundResult.objects.create(participation=participation, round_id='round-national', round_name='Vòng loại Quốc gia',
                occurrence_id=occurrence, exam_room=self.rooms[occurrence], sbd=f'14000{index}', exam_date='2026-10-11',
                time_slot='9:00-10:00' if occurrence == 'ca-1' else '10:30-11:30', attendance='Có mặt' if index == 0 else '')
        shift = ExamInvigilationShift.objects.create(session=self.session, exam_room=self.rooms['ca-1'], occurrence_id='x', round_name='x',
            label='Ca 1', room_number='1', starts_at=timezone.now(), ends_at=timezone.now() + timezone.timedelta(hours=1))
        shift.invigilators.add(UserProfile.objects.create(email='tien@example.test', name='Trần Hoàng Minh Tiến'))
        ExaminationSheet.objects.create(id='room-out', name='Phân phòng', url='https://docs.google.com/spreadsheets/d/roomfile/edit',
            session_id=self.session.pk, stage='room-output', created_at=timezone.now(), updated_at=timezone.now())

    def test_tabs_follow_batch_order_with_room_details_and_contacts(self):
        tabs = room_tabs(self.session)
        self.assertEqual([title for title, _ in tabs], ['Danh sách phòng', 'Ca 1 - Room 1', 'Ca 2 - Room 1'])
        self.assertEqual(tabs[0][1][3], ['Ca 1', '11/10/2026', '9:00-10:00', 'Room 1', 'https://meet.google.com/aju-tvvv-kik', 'Trần Hoàng Minh Tiến', 2, 'Ca 1 - Room 1'])
        values = tabs[1][1]
        self.assertEqual(values[0][0], 'FIMO · Vòng loại Quốc gia · Ca 1 (9:00-10:00) · 11/10/2026')
        self.assertEqual(values[1], ['Phòng: Room 1', 'https://meet.google.com/aju-tvvv-kik'])
        self.assertEqual(values[2][0], 'Giám thị: Trần Hoàng Minh Tiến')
        self.assertEqual(values[5], HEADER)
        self.assertEqual(values[6], [1, '140000', 'FT-R0', 'Trần Bình', '19/02/2014', '7T5', 'THCS Cầu Giấy B', '0976626340',
                                     'r0@example.test', 'Phụ huynh', 'Có mặt', '', '', ''])
        self.assertEqual(values[7][10], 'Chưa điểm danh')

    def test_quilgo_submission_and_score_columns(self):
        from datetime import datetime
        from django.utils import timezone as tz
        from .models import QuilgoSubmission, RoundResult
        result = RoundResult.objects.filter(participation__candidate__code='FT-R0').first()
        result.score = '18'
        result.save()
        QuilgoSubmission.objects.create(email='r0@example.test', status=QuilgoSubmission.STATUS_MATCHED, result=result,
                                        submitted_at=tz.make_aware(datetime(2026, 10, 11, 9, 47)))
        values = room_tabs(self.session)[1][1]
        self.assertEqual(values[5][-2:], ['Bài nộp', 'Điểm'])
        self.assertEqual(values[6][-2:], ['Đã nộp 09:47', '18'])

    @patch('examination.invigilation.sheet_service')
    def test_export_creates_tabs_removes_gone_rooms_and_skips_when_unchanged(self, build):
        service = build.return_value
        service.spreadsheets().get().execute.return_value = {'sheets': [
            {'properties': {'title': 'Trang tính1', 'sheetId': 0}}, {'properties': {'title': 'Ca 3 - Room 9', 'sheetId': 9}}]}
        service.spreadsheets().values().get().execute.side_effect = lambda **_: {'values': [HEADER]}
        service.spreadsheets().values().get.side_effect = None
        def read(spreadsheetId, range):
            response = MagicMock()
            response.execute.return_value = {'values': [HEADER]} if 'Room 9' in range else {'values': []}
            return response
        service.spreadsheets().values().get = read
        service.spreadsheets().batchUpdate().execute.return_value = {'replies': [
            {'addSheet': {'properties': {'title': 'Danh sách phòng', 'sheetId': 10}}}, {'addSheet': {'properties': {'title': 'Ca 1 - Room 1', 'sheetId': 11}}}, {'addSheet': {'properties': {'title': 'Ca 2 - Room 1', 'sheetId': 12}}}]}
        result = export_room_sheet(self.session.pk)
        self.assertEqual(result, {'tabs': 3, 'created': 3, 'removed': 1})
        requests = service.spreadsheets().batchUpdate.call_args_list[-2].kwargs['body']['requests']
        self.assertIn({'deleteSheet': {'sheetId': 9}}, requests)
        data = service.spreadsheets().values().batchUpdate.call_args.kwargs['body']['data']
        self.assertEqual([item['range'] for item in data], ["'Danh sách phòng'!A1:N5", "'Ca 1 - Room 1'!A1:N8", "'Ca 2 - Room 1'!A1:N7"])
        service.spreadsheets().values().batchUpdate.reset_mock()
        self.assertEqual(export_room_sheet(self.session.pk), {'tabs': 3, 'unchanged': True})
        service.spreadsheets().values().batchUpdate.assert_not_called()
        # A change in Khảo thí (new email) is written again.
        Candidate.objects.filter(code='FT-R1').update(email='moi@example.test')
        self.assertEqual(export_room_sheet(self.session.pk)['tabs'], 3)
        service.spreadsheets().values().batchUpdate.assert_called()

    def _second_batch(self):
        # Đợt 2 on another day, written to its own file (chốt 04/12/2026).
        rounds = list(self.session.rounds)
        rounds[0] = {**rounds[0], 'slots': rounds[0]['slots'] + [{'id': 'd2-ca-1', 'date': '2026-12-06', 'time': '09:00-10:00', 'label': 'Ca 1'}]}
        self.session.rounds = rounds
        self.session.save(update_fields=['rounds'])
        room = ExamRoom.objects.create(session=self.session, round_id='round-national', occurrence_id='d2-ca-1', round_name='Vòng loại Quốc gia',
            common_name='Phòng thi', room_number='01', label='Phòng thi 01', mode=ExamRoom.MODE_ONLINE, link='https://meet.google.com/gxf-uoqt-trm')
        candidate = Candidate.objects.create(id='FT-R9', code='FT-R9', name='Đỗ Minh', birth_date='2019-01-02', sort_key='minh')
        participation = CandidateParticipation.objects.create(candidate=candidate, session=self.session)
        RoundResult.objects.create(participation=participation, round_id='round-national', round_name='Vòng loại Quốc gia',
            occurrence_id='d2-ca-1', exam_room=room, sbd='', exam_date='2026-12-06', time_slot='9:00-10:00')
        return ExaminationSheet.objects.create(id='room-out-2', name='Phân phòng đợt 2', url='https://docs.google.com/spreadsheets/d/roomfile2/edit',
            session_id=self.session.pk, sheet_tab='2026-12-06', stage='room-output', created_at=timezone.now(), updated_at=timezone.now())

    def test_a_batch_with_its_own_file_leaves_the_general_file(self):
        self._second_batch()
        self.assertEqual([title for title, _ in room_tabs(self.session, only_date='2026-12-06')], ['Danh sách phòng', 'Ca 1 - Phòng thi 01'])
        self.assertEqual([title for title, _ in room_tabs(self.session, skip_dates={'2026-12-06'})], ['Danh sách phòng', 'Ca 1 - Room 1', 'Ca 2 - Room 1'])
        self.assertEqual(len(room_tabs(self.session)), 4)

    @patch('examination.invigilation.sheet_service')
    def test_a_file_without_permission_does_not_stop_the_other_batch_file(self, build):
        second = self._second_batch()
        written = []

        class Denied(Exception):
            pass

        def service_for():
            service = MagicMock()
            def get(spreadsheetId, fields):
                response = MagicMock()
                if spreadsheetId == 'roomfile':
                    response.execute.side_effect = Denied('The caller does not have permission')
                else:
                    written.append(spreadsheetId)
                    response.execute.return_value = {'sheets': [{'properties': {'title': 'Trang tính1', 'sheetId': 0}}]}
                return response
            service.spreadsheets().get = get
            service.spreadsheets().values().get().execute.return_value = {'values': []}
            def batch_update(spreadsheetId, body):
                response = MagicMock()
                response.execute.return_value = {'replies': [
                    {'addSheet': {'properties': {'title': item['addSheet']['properties']['title'], 'sheetId': index + 1}}}
                    for index, item in enumerate(body['requests']) if 'addSheet' in item]}
                return response
            service.spreadsheets().batchUpdate = batch_update
            return service
        build.side_effect = service_for
        from .room_sheet import refresh_room_sheet_safely
        self.assertIsNone(refresh_room_sheet_safely(self.session.pk))
        self.assertEqual(written, ['roomfile2'])
        second.refresh_from_db()
        general = ExaminationSheet.objects.get(pk='room-out')
        self.assertEqual(second.last_error, '')
        self.assertNotEqual(second.last_content_fingerprint, '')
        self.assertIn('permission', general.last_error)
        self.assertEqual(general.last_content_fingerprint, '')  # stays queued

    def test_room_file_of_one_batch_is_attached_from_coi_thi(self):
        self._second_batch()
        ExaminationSheet.objects.filter(pk='room-out-2').delete()
        manager = UserProfile.objects.create(email='lead-room@example.test', name='Lead', role='ADMIN')
        from rest_framework.test import APIClient
        client = APIClient()
        client.force_authenticate(user=manager)
        url = f'/api/examination/invigilation/room-sheet?sessionId={self.session.pk}'
        with patch('examination.invigilation_mail.can_manage', return_value=True), \
             patch('examination.candidate_sheet_queue.launch_candidate_sheet_worker'):
            self.assertEqual(client.post(url, {'url': 'https://docs.google.com/spreadsheets/d/abc/edit', 'examDate': '2027-01-01'}, format='json').status_code, 400)
            saved = client.post(url, {'url': 'https://docs.google.com/spreadsheets/d/dot2File/edit', 'examDate': '2026-12-06'}, format='json')
        self.assertEqual(saved.status_code, 200, saved.data)
        self.assertEqual(saved.data['batches'], ['2026-10-11', '2026-12-06'])
        self.assertEqual(saved.data['url'], 'https://docs.google.com/spreadsheets/d/roomfile/edit')  # the general file is unchanged
        self.assertEqual([(item['examDate'], item['url']) for item in saved.data['files']],
                         [('', 'https://docs.google.com/spreadsheets/d/roomfile/edit'), ('2026-12-06', 'https://docs.google.com/spreadsheets/d/dot2File/edit')])

    def test_guest_invigilators_are_listed_and_rooms_follow_their_number(self):
        later = ExamRoom.objects.create(session=self.session, round_id='round-national', occurrence_id='ca-1', round_name='Vòng loại Quốc gia',
            common_name='Room', room_number='10', label='Room 10', mode=ExamRoom.MODE_ONLINE, link='https://meet.google.com/x', position=0)
        ExamRoom.objects.filter(pk=self.rooms['ca-1'].pk).update(position=5)
        candidate = Candidate.objects.create(id='FT-R8', code='FT-R8', name='Vũ Hà', birth_date='2014-01-01', sort_key='ha')
        participation = CandidateParticipation.objects.create(candidate=candidate, session=self.session)
        RoundResult.objects.create(participation=participation, round_id='round-national', round_name='Vòng loại Quốc gia',
            occurrence_id='ca-1', exam_room=later, exam_date='2026-10-11', time_slot='9:00-10:00')
        ExamInvigilationShift.objects.create(session=self.session, exam_room=later, occurrence_id='y', round_name='x', label='Ca 1',
            room_number='10', guest_name='Lê Thị Nga', starts_at=timezone.now(), ends_at=timezone.now() + timezone.timedelta(hours=1))
        tabs = room_tabs(self.session)
        self.assertEqual([title for title, _ in tabs], ['Danh sách phòng', 'Ca 1 - Room 1', 'Ca 1 - Room 10', 'Ca 2 - Room 1'])
        self.assertEqual(tabs[2][1][2][0], 'Giám thị: Lê Thị Nga')
