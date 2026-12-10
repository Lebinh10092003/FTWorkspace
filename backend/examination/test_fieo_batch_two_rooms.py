import importlib

from django.apps import apps
from django.test import TestCase
from django.utils import timezone

from .models import (Candidate, CandidateParticipation, ExaminationSheet, ExamInvigilationShift, ExamRoom, ExamSession,
                     RoundResult, SessionSheetOutbox)

migration = importlib.import_module('examination.migrations.0077_fieo_batch_two_rooms')


class FieoBatchTwoRoomsTests(TestCase):
    """FIEO đợt 2: hai ca, phòng theo cụm khối (chốt 10/12/2026)."""

    def setUp(self):
        self.session, _ = ExamSession.objects.update_or_create(id='fieo-2026-2027', defaults=dict(
            competition_id='fieo', code='FIEO', name='FIEO', parent='FT', organizer='FT', time='2026 - 2027', sort_key='f',
            rounds=[{'id': 'round-national', 'name': 'Vòng loại Quốc gia', 'slots': [
                {'id': 'round-national-day-1', 'date': '2026-10-18'},
                {'id': 'round-national-day-2', 'date': '2026-12-13', 'registrationDeadline': '2026-12-10'},
                {'id': 'round-national-day-3', 'date': '2027-03-07'}]}]))
        for n in (1, 2):
            ExamRoom.objects.create(session=self.session, round_id='round-national', occurrence_id='round-national-day-1',
                                    round_name='Vòng loại Quốc gia', common_name='Room', room_number=f'[FIEO-2026] Exam Room 0{n}',
                                    label=f'[FIEO-2026] Exam Room 0{n}', mode=ExamRoom.MODE_ONLINE, link=f'https://meet.google.com/room-{n}')
        ExaminationSheet.objects.create(name='FIEO', url='https://docs.google.com/spreadsheets/d/x', session_id='fieo-2026-2027',
                                        stage='session-output', sheet_tab='FT - FIEO', created_at=timezone.now(), updated_at=timezone.now())
        self.results = {}
        for code in ('FT-1', 'FT-2', 'FT-3', 'FT-4'):
            candidate = Candidate.objects.create(id=code, code=code, name=f'Thí sinh {code}', sort_key=code)
            participation = CandidateParticipation.objects.create(candidate=candidate, session=self.session)
            RoundResult.objects.filter(participation=participation).delete()
            self.results[code] = RoundResult.objects.create(
                participation=participation, round_id='round-national', round_name='Vòng loại Quốc gia',
                occurrence_id='round-national-day-2', exam_date='2026-12-13', sbd=f'SBD-{code}')
        SessionSheetOutbox.objects.all().delete()

    def plan(self):
        r = self.results
        return {1: {1: [str(r['FT-1'].pk)], 2: [str(r['FT-2'].pk)]}, 2: {9: [str(r['FT-3'].pk), str(r['FT-4'].pk)]}}

    def test_batch_two_splits_into_two_shifts_and_seats_each_room(self):
        self.assertEqual(migration.apply(apps, self.plan()), 4)
        self.assertIsNone(migration.apply(apps, self.plan()))  # Chạy lại: không tạo thêm.
        self.session.refresh_from_db()
        slots = self.session.rounds[0]['slots']
        self.assertEqual([(s['id'], s.get('label'), s.get('time')) for s in slots], [
            ('round-national-day-1', None, None),
            ('round-national-day-2', 'Ca 1', '09:00-10:00'),
            ('round-national-day-2-ca-2', 'Ca 2', '10:30-11:30'),
            ('round-national-day-3', None, None)])
        for result in self.results.values():
            result.refresh_from_db()
        one, three = self.results['FT-1'], self.results['FT-3']
        self.assertEqual((one.occurrence_id, one.room_name, one.time_slot, one.location, one.mode),
                         ('round-national-day-2', 'Phòng thi 01', '9:00-10:00', 'Phòng thi 01: https://meet.google.com/room-1', 'Trực tuyến'))
        # Phòng 09 Ca 2 chưa có link Meet đợt 1: chỉ ghi tên phòng.
        self.assertEqual((three.occurrence_id, three.room_name, three.time_slot, three.location),
                         ('round-national-day-2-ca-2', 'Phòng thi 09', '10:30-11:30', 'Phòng thi 09'))
        self.assertEqual(three.sbd, 'SBD-FT-3')
        self.assertEqual(ExamRoom.objects.filter(occurrence_id__in=['round-national-day-2', 'round-national-day-2-ca-2']).count(), 3)
        shifts = ExamInvigilationShift.objects.filter(session=self.session).order_by('starts_at', 'room_number')
        self.assertEqual([(s.label, s.room_number, s.starts_at.hour, bool(s.guest_token)) for s in shifts],
                         [('Ca 1', 'Phòng thi 01', 2, True), ('Ca 1', 'Phòng thi 02', 2, True), ('Ca 2', 'Phòng thi 09', 3, True)])
        self.assertEqual(SessionSheetOutbox.objects.filter(session_id='fieo-2026-2027').count(), 4)

    def test_nothing_happens_without_the_planned_results(self):
        self.assertIsNone(migration.apply(apps, {1: {1: ['00000000-0000-0000-0000-000000000000']}}))
        self.session.refresh_from_db()
        self.assertEqual(len(self.session.rounds[0]['slots']), 3)
        self.assertFalse(ExamRoom.objects.filter(occurrence_id='round-national-day-2').exists())

    def test_existing_rooms_are_never_overwritten(self):
        ExamRoom.objects.create(session=self.session, round_id='round-national', occurrence_id='round-national-day-2',
                                round_name='Vòng loại Quốc gia', common_name='P', room_number='P1', label='P1', mode=ExamRoom.MODE_ONLINE)
        self.assertIsNone(migration.apply(apps, self.plan()))
        self.session.refresh_from_db()
        self.assertEqual(len(self.session.rounds[0]['slots']), 3)
        self.assertFalse(RoundResult.objects.exclude(exam_room=None).exists())
