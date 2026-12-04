import importlib

from django.apps import apps
from django.test import TestCase

from .models import Candidate, CandidateParticipation, ExamRoom, ExamSession, RoundResult

split = importlib.import_module('examination.migrations.0071_fimo_batch_two_two_shifts').split


class FimoBatchTwoShiftsTests(TestCase):
    def test_batch_two_becomes_two_shifts_with_a_room_set_each(self):
        session, _ = ExamSession.objects.update_or_create(id='fimo-2026-2027', defaults=dict(
            competition_id='fimo', code='FIMO', name='FIMO', parent='FT', organizer='FT', time='2026 - 2027', sort_key='f',
            rounds=[{'id': 'round-national', 'name': 'Vòng loại Quốc gia', 'slots': [
                {'id': 'round-national-day-2', 'date': '2026-12-06', 'registrationDeadline': '2026-12-03'}]}]))
        room = ExamRoom.objects.create(session=session, round_id='round-national', occurrence_id='round-national-day-2',
                                       round_name='Vòng loại Quốc gia', common_name='Phòng', room_number='Phòng thi 01',
                                       label='Phòng thi 01', mode=ExamRoom.MODE_ONLINE, link='https://meet.google.com/x')
        results = {}
        for code, time in (('FT-1', '9:00-10:00'), ('FT-2', '10:30-11:30')):
            candidate = Candidate.objects.create(id=code, code=code, name=f'Thí sinh {code}', sort_key=code)
            participation = CandidateParticipation.objects.create(candidate=candidate, session=session)
            RoundResult.objects.filter(participation=participation).delete()
            results[code] = RoundResult.objects.create(participation=participation, round_id='round-national', round_name='Vòng loại Quốc gia',
                                                       occurrence_id='round-national-day-2', exam_date='2026-12-06', time_slot=time,
                                                       exam_room=room, room_name=room.label, location='Phòng thi 01: https://meet.google.com/x')
        split(apps, None)
        split(apps, None)  # Idempotent.
        session.refresh_from_db()
        slots = session.rounds[0]['slots']
        self.assertEqual([(s['id'], s['label'], s['time']) for s in slots],
                         [('round-national-day-2', 'Ca 1', '09:00-10:00'), ('round-national-day-2-ca-2', 'Ca 2', '10:30-11:30')])
        twin = ExamRoom.objects.get(occurrence_id='round-national-day-2-ca-2')
        self.assertEqual((twin.label, twin.link), ('Phòng thi 01', 'https://meet.google.com/x'))
        for result in results.values():
            result.refresh_from_db()
        self.assertEqual((results['FT-1'].occurrence_id, results['FT-1'].exam_room_id), ('round-national-day-2', room.pk))
        self.assertEqual((results['FT-2'].occurrence_id, results['FT-2'].exam_room_id), ('round-national-day-2-ca-2', twin.pk))
        self.assertEqual(results['FT-2'].location, 'Phòng thi 01: https://meet.google.com/x')
