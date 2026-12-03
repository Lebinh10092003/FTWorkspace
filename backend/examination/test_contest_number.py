from django.test import TestCase
from rest_framework.test import APIClient

from authentication.models import UserProfile
from .contest_number import apply_numbers, birth_year_digits, parse_sbd, plan_numbers
from .models import Candidate, CandidateParticipation, ContestNumber, ExamSession, RoundResult

YEAR = '2026-2027'


class ContestNumberTests(TestCase):
    """SBD FermatTech: một số cho cả năm học, 'FT' + năm sinh + thứ tự (chốt 03/12/2026)."""

    def setUp(self):
        ExamSession.objects.filter(code__in=['FIMO', 'FIEO', 'SIBO']).delete()
        rounds = [{'id': 'q', 'name': 'Vòng loại Quốc gia', 'date': '2026-10-11', 'slots': [{'id': 'b1', 'date': '2026-10-11'}, {'id': 'b2', 'date': '2026-12-06'}]},
                  {'id': 'n', 'name': 'Vòng Chung kết Quốc gia', 'date': '2027-04-25', 'slots': []}]
        self.fimo = self.session('FIMO', 'FT', rounds)
        self.fieo = self.session('FIEO', 'FT', rounds)
        self.sibo = self.session('SIBO', 'SCO', rounds)

    def session(self, code, organizer, rounds):
        return ExamSession.objects.create(id=f'{code.lower()}-2026-2027', competition_id=code, code=code, name='Năm học 2026-2027', parent=code,
                                          organizer=organizer, time='2026–2027', sort_key=code, rounds=rounds)

    def pupil(self, code, birth='2015-03-02', grade=''):
        return Candidate.objects.create(id=code, code=code, name=f'Học sinh {code}', birth_date=birth, grade=grade, sort_key=code)

    def register(self, candidate, session, sbd=''):
        with self.captureOnCommitCallbacks(execute=True):
            participation = CandidateParticipation.objects.create(candidate=candidate, session=session)
        if sbd is not None:
            RoundResult.objects.create(participation=participation, round_id='q', round_name='Vòng loại Quốc gia', occurrence_id='b1', exam_date='2026-10-11', sbd=sbd)
        return participation

    def sbds(self, candidate):
        return set(RoundResult.objects.filter(participation__candidate=candidate).values_list('sbd', flat=True))

    def test_new_pupil_gets_one_number_for_every_ft_contest_and_round(self):
        a = self.pupil('FT-1', '2015-05-01')
        self.register(a, self.fimo)
        self.assertEqual(ContestNumber.objects.get(candidate=a).sbd, 'FT150001')
        participation = self.register(a, self.fieo)
        # A later round (đợt 2) gets the same SBD.
        RoundResult.objects.create(participation=participation, round_id='q', round_name='Vòng loại Quốc gia', occurrence_id='b2', exam_date='2026-12-06')
        # A final the pupil is not scheduled for stays blank; once dated, it gets the SBD.
        final = RoundResult.objects.create(participation=participation, round_id='n', round_name='Vòng Chung kết Quốc gia')
        self.assertEqual(ContestNumber.objects.filter(candidate=a).count(), 1)
        self.assertEqual(self.sbds(a), {'FT150001', ''})
        final.exam_date = '2027-04-25'
        final.save()
        self.assertEqual(self.sbds(a), {'FT150001'})
        b = self.pupil('FT-2', '2014-09-09')
        self.register(b, self.fieo)
        self.assertEqual(ContestNumber.objects.get(candidate=b).sbd, 'FT140002')

    def test_pupil_added_and_placed_in_batch_in_one_save_gets_the_sbd_in_that_batch(self):
        """As the school import does: registration and đợt 2 in one transaction."""
        from datetime import date
        from django.db import transaction
        from .registration_batch import add_batch
        a = self.pupil('FT-9', '2018-02-02')
        with self.captureOnCommitCallbacks(execute=True):
            with transaction.atomic():
                participation = CandidateParticipation.objects.create(candidate=a, session=self.fimo)
                add_batch(participation, self.fimo.rounds[0], date(2026, 12, 6))
        result = RoundResult.objects.get(participation__candidate=a)
        self.assertEqual((result.occurrence_id, result.exam_date, result.sbd), ('b2', '2026-12-06', 'FT180001'))

    def test_batch_marked_not_taking_part_carries_no_sbd(self):
        a = self.pupil('FT-1', '2015-05-01')
        participation = self.register(a, self.fimo)
        batch_two = RoundResult.objects.create(participation=participation, round_id='q', round_name='Vòng loại Quốc gia', occurrence_id='b2', exam_date='2026-12-06')
        self.assertEqual(RoundResult.objects.get(pk=batch_two.pk).sbd, 'FT150001')
        batch_two.refresh_from_db()
        batch_two.eligibility = 'Không tham gia'
        batch_two.save()
        self.assertEqual(RoundResult.objects.get(pk=batch_two.pk).sbd, '')
        from .contest_number import fill_rounds
        fill_rounds(a.pk, YEAR, 'FT150001')
        self.assertEqual(RoundResult.objects.get(pk=batch_two.pk).sbd, '')
        # Batch 1 is untouched.
        self.assertEqual(RoundResult.objects.get(participation=participation, occurrence_id='b1').sbd, 'FT150001')

    def test_moving_a_pupil_to_another_batch_keeps_the_sbd(self):
        """Đợt 3 → đợt 2 when batch 2 registration was extended (03/12/2026)."""
        from datetime import date
        from .registration_batch import move_batch
        rounds = [{'id': 'q', 'name': 'Vòng loại Quốc gia', 'date': '2026-10-11', 'slots': [{'id': 'b1', 'date': '2026-10-11'}, {'id': 'b2', 'date': '2026-12-06'}, {'id': 'b3', 'date': '2027-02-28'}]}]
        self.fimo.rounds = rounds
        self.fimo.save()
        a = self.pupil('FT-1', '2018-11-24')
        participation = self.register(a, self.fimo, sbd=None)
        batch_three = RoundResult.objects.create(participation=participation, round_id='q', round_name='Vòng loại Quốc gia', occurrence_id='b3', exam_date='2027-02-28')
        self.assertEqual(RoundResult.objects.get(pk=batch_three.pk).sbd, 'FT180001')
        move_batch(participation, rounds[0], str(batch_three.pk), date(2026, 12, 6))
        moved = RoundResult.objects.get(pk=batch_three.pk)
        self.assertEqual((moved.occurrence_id, moved.exam_date, moved.sbd), ('b2', '2026-12-06', 'FT180001'))

    def test_non_ft_contest_gets_no_number(self):
        a = self.pupil('FT-1')
        self.register(a, self.sibo)
        self.assertFalse(ContestNumber.objects.exists())
        self.assertEqual(self.sbds(a), {''})

    def test_birth_year_from_grade_when_birth_date_is_missing(self):
        self.assertEqual(birth_year_digits(Candidate(birth_date='', grade='6'), YEAR), '15')
        self.assertEqual(birth_year_digits(Candidate(birth_date='', grade='9'), YEAR), '12')
        self.assertEqual(birth_year_digits(Candidate(birth_date='2016', grade='6'), YEAR), '16')
        self.assertEqual(birth_year_digits(Candidate(birth_date='', grade=''), YEAR), '')
        a = self.pupil('FT-1', birth='', grade='7')
        self.register(a, self.fimo)
        self.assertEqual(ContestNumber.objects.get(candidate=a).sbd, 'FT140001')

    def test_sheet_numbers_are_kept_and_new_ones_continue_after_them(self):
        a, b, c = self.pupil('FT-1', '2020-07-12'), self.pupil('FT-2', '2017-09-28'), self.pupil('FT-3', '2015-01-01')
        # Typed on the Sheet before the web gave numbers: bare in đợt 1, "FT" later.
        self.register(a, self.fimo, sbd='200001')
        ContestNumber.objects.all().delete()
        RoundResult.objects.filter(participation__candidate=a).update(sbd='200001')
        participation = CandidateParticipation.objects.get(candidate=a, session=self.fimo)
        RoundResult.objects.create(participation=participation, round_id='q', round_name='Vòng loại Quốc gia', occurrence_id='b2', exam_date='2026-12-06', sbd='FT200001')
        self.register(b, self.fieo, sbd='FT170721')
        ContestNumber.objects.all().delete()
        RoundResult.objects.filter(participation__candidate=b).update(sbd='FT170721')
        CandidateParticipation.objects.create(candidate=c, session=self.fimo)
        ContestNumber.objects.all().delete()
        RoundResult.objects.create(participation=CandidateParticipation.objects.get(candidate=c), round_id='q', round_name='Vòng loại Quốc gia', occurrence_id='b2', exam_date='2026-12-06')
        plan = plan_numbers(YEAR)
        self.assertEqual(sorted(item['sbd'] for item in plan['adopt']), ['FT170721', 'FT200001'])
        self.assertEqual([item['sbd'] for item in plan['assign']], ['FT150722'])
        self.assertEqual(ContestNumber.objects.count(), 0)  # a preview writes nothing
        result = apply_numbers(YEAR)
        self.assertEqual(result['filled'], 1)
        self.assertEqual(ContestNumber.objects.get(candidate=a).sbd, 'FT200001')
        # Existing cells keep exactly what the Sheet holds; only the empty one is filled.
        self.assertEqual(self.sbds(a), {'200001', 'FT200001'})
        self.assertEqual(self.sbds(c), {'FT150722'})
        self.assertEqual(apply_numbers(YEAR)['assign'], [])

    def test_changed_birth_date_keeps_the_number(self):
        a = self.pupil('FT-1', '2015-05-01')
        self.register(a, self.fimo)
        a.birth_date = '2014-05-01'
        a.save()
        self.register(a, self.fieo)
        self.assertEqual(ContestNumber.objects.get(candidate=a).sbd, 'FT150001')

    def test_numbers_of_cancelled_or_deleted_pupils_are_never_reused(self):
        a, b = self.pupil('FT-1'), self.pupil('FT-2')
        self.register(a, self.fimo)
        self.register(b, self.fimo)
        CandidateParticipation.objects.filter(candidate=a).delete()
        b.delete()
        c = self.pupil('FT-3')
        self.register(c, self.fimo)
        self.assertEqual(ContestNumber.objects.get(candidate=c).sequence, 3)
        # Re-registering keeps the number given before the cancellation.
        self.register(a, self.fieo)
        self.assertEqual(ContestNumber.objects.get(candidate=a).sbd, 'FT150001')

    def test_two_different_sheet_numbers_for_one_pupil_are_reported(self):
        a = self.pupil('FT-1', '2015-01-01')
        participation = CandidateParticipation.objects.create(candidate=a, session=self.fimo)
        RoundResult.objects.create(participation=participation, round_id='q', round_name='Vòng loại Quốc gia', occurrence_id='b1', exam_date='2026-10-11', sbd='FT150010')
        RoundResult.objects.create(participation=participation, round_id='q', round_name='Vòng loại Quốc gia', occurrence_id='b2', exam_date='2026-12-06', sbd='FT150011')
        ContestNumber.objects.all().delete()
        plan = plan_numbers(YEAR)
        self.assertEqual(len(plan['conflicts']), 1)
        self.assertIn('Nhiều SBD khác nhau', plan['conflicts'][0]['reason'])

    def test_parse_sbd(self):
        self.assertEqual(parse_sbd('FT150478'), ('15', 478))
        self.assertEqual(parse_sbd('150478'), ('15', 478))
        self.assertEqual(parse_sbd('150478.0'), ('15', 478))
        self.assertIsNone(parse_sbd('FT-00618'))

    def test_api_preview_then_apply_for_managers(self):
        a = self.pupil('FT-1')
        CandidateParticipation.objects.create(candidate=a, session=self.fimo)
        client = APIClient()
        client.force_authenticate(UserProfile.objects.create(email='staff@example.test', role='EMPLOYEE', access_modules=['examination']))
        self.assertEqual(client.get('/api/examination/contest-numbers', {'sessionId': self.fimo.pk}).status_code, 403)
        client.force_authenticate(UserProfile.objects.create(email='manager@example.test', role='MANAGER', access_modules=['examination']))
        self.assertEqual(client.get('/api/examination/contest-numbers', {'sessionId': self.sibo.pk}).status_code, 400)
        preview = client.get('/api/examination/contest-numbers', {'sessionId': self.fimo.pk})
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual(preview.data['assignCount'], 1)
        applied = client.post('/api/examination/contest-numbers', {'sessionId': self.fimo.pk}, format='json')
        self.assertEqual(applied.status_code, 200, applied.data)
        self.assertEqual(ContestNumber.objects.get(candidate=a).sbd, 'FT150001')
