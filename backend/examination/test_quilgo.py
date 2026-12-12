"""Quilgo submissions from Zapier show as "đã nộp bài" and write the score (chốt 05/12/2026)."""
import os
import unittest
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .invigilation import live_entry
from .models import Candidate, CandidateParticipation, ExamRoom, ExamSession, QuilgoSubmission, RoundResult
from .quilgo import parse_payload, webhook_secret


class QuilgoWebhookTests(TestCase):
    def setUp(self):
        self.session = ExamSession.objects.create(id='fimo-q', competition_id='FIMO', code='FIMO', name='FIMO', parent='FT',
                                                  organizer='FT', time='2026-2027', sort_key='1')
        self.room = ExamRoom.objects.create(session=self.session, round_id='round-national', occurrence_id='d2', round_name='VLQG',
                                            common_name='Phòng thi', room_number='01', label='Phòng thi 01', mode=ExamRoom.MODE_ONLINE)
        self.today = timezone.localdate().isoformat()
        self.results = {}
        # Two siblings share their parent's e-mail; a third pupil has their own.
        for code, name, grade, email in [('FT-Q1', 'Nguyễn Minh Khôi', '2', 'me@example.test'),
                                         ('FT-Q2', 'Nguyễn Tuấn Anh', '4', 'me@example.test'),
                                         ('FT-Q3', 'Lê An', '6', 'an@example.test')]:
            candidate = Candidate.objects.create(id=code, code=code, name=name, grade=grade, email=email, sort_key=name)
            participation = CandidateParticipation.objects.create(candidate=candidate, session=self.session)
            self.results[code] = RoundResult.objects.create(participation=participation, round_id='round-national', round_name='VLQG',
                                                            occurrence_id='d2', exam_room=self.room, exam_date=self.today,
                                                            link=f'https://quilgo.com/link/{code}')
        self.client = APIClient()
        self.secret = webhook_secret()
        self.url = '/api/public/examination/quilgo-submissions'

    def post(self, data, key=None):
        return self.client.post(f'{self.url}?key={key if key is not None else self.secret}', data, format='json')

    def test_practice_paper_never_writes_the_exam_score(self):
        for name in ['FIEO – Đề thi thử 1 – Khối 6', 'SIAIO MOCK TEST – GRADE 6', 'FERMATTECH ENGLISH OLYMPIAD - Sample Exam – Grade 6']:
            response = self.post({'email': 'an@example.test', 'name': 'Lê An', 'test': name, 'score': '40'})
            self.assertEqual(response.status_code, 201, response.data)
            self.assertEqual(response.data['status'], QuilgoSubmission.STATUS_PRACTICE)
        self.results['FT-Q3'].refresh_from_db()
        self.assertEqual(self.results['FT-Q3'].score, '')
        self.assertEqual(live_entry(self.results['FT-Q3'])['submittedAt'], '')
        self.post({'email': 'an@example.test', 'name': 'Lê An', 'test': 'FIEO Preliminary Round 2 – Official Exam – Khối 6', 'score': '70'})
        self.results['FT-Q3'].refresh_from_db()
        self.assertEqual(self.results['FT-Q3'].score, '70')

    def test_wrong_key_is_refused(self):
        self.assertEqual(self.post({'email': 'an@example.test'}, key='sai').status_code, 403)
        self.assertFalse(QuilgoSubmission.objects.exists())

    def test_own_email_marks_the_candidate_as_submitted(self):
        response = self.post({'Respondent Email': 'AN@example.test', 'Respondent Name': 'Le An', 'Test Name': 'FIMO - Khối 6',
                              'Score': '18', 'Submitted At': f'{self.today}T09:45:00+07:00'})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['candidateCodes'], ['FT-Q3'])
        self.results['FT-Q3'].refresh_from_db()
        entry = live_entry(self.results['FT-Q3'])
        self.assertTrue(entry['submittedAt'].startswith(self.today))
        self.assertFalse(entry['submissionUncertain'])
        self.assertEqual(entry['examLink'], 'https://quilgo.com/link/FT-Q3')
        self.assertEqual(entry['score'], '18')

    def test_shared_email_uses_the_grade_in_the_test_name(self):
        self.post({'email': 'me@example.test', 'name': 'Bé Bi', 'test': 'FIMO 2026 - Khối 4'})
        item = QuilgoSubmission.objects.get()
        self.assertEqual((item.status, item.result_id), (QuilgoSubmission.STATUS_MATCHED, self.results['FT-Q2'].pk))
        self.assertEqual(live_entry(self.results['FT-Q1'])['submittedAt'], '')

    def test_shared_email_without_grade_or_name_is_shown_as_uncertain_on_each_sibling(self):
        self.post({'email': 'me@example.test', 'test': 'FIMO', 'score': '9'})
        item = QuilgoSubmission.objects.get()
        self.assertEqual((item.status, item.candidate_codes), (QuilgoSubmission.STATUS_AMBIGUOUS, ['FT-Q1', 'FT-Q2']))
        for code in ('FT-Q1', 'FT-Q2'):
            entry = live_entry(self.results[code])
            self.assertTrue(entry['submittedAt'] and entry['submissionUncertain'])
            self.assertEqual(entry['score'], '')  # an uncertain submission never writes a score

    def test_gmail_address_with_other_dots_is_the_same_candidate(self):
        candidate = self.results['FT-Q1'].participation.candidate
        candidate.email = 'nguyenhien93.xm@gmail.com'
        candidate.save()
        self.post({'email': 'nguyenhien93xm@gmail.com', 'name': 'x', 'test': 'FIMO'})
        item = QuilgoSubmission.objects.get()
        self.assertEqual((item.status, item.result_id), (QuilgoSubmission.STATUS_MATCHED, self.results['FT-Q1'].pk))

    def test_unknown_email_is_kept_for_the_manager(self):
        self.assertEqual(self.post({'email': 'la@example.test'}).data['status'], QuilgoSubmission.STATUS_UNMATCHED)

    def test_payload_field_names_from_zapier(self):
        fields = parse_payload({'participant__email': 'x@y.vn', 'participant__name': 'An', 'test__title': 'FIMO K3', 'result__score': '7'})
        self.assertEqual((fields['email'], fields['name'], fields['test_name'], fields['score']), ('x@y.vn', 'An', 'FIMO K3', '7'))

    def test_profile_with_two_addresses_matches_either(self):
        candidate = self.results['FT-Q3'].participation.candidate
        candidate.email = 'me2@example.test, an@example.test'
        candidate.save()
        self.assertEqual(self.post({'email': 'an@example.test', 'score': '5'}).data['candidateCodes'], ['FT-Q3'])
        self.assertEqual(self.post({'email': 'me2@example.test', 'score': '5'}).data['candidateCodes'], ['FT-Q3'])

    def test_similar_address_is_not_a_match(self):
        self.assertEqual(self.post({'email': 'n@example.test'}).data['status'], QuilgoSubmission.STATUS_UNMATCHED)

    def test_link_made_by_name_only_matches_by_name(self):
        response = self.post({'name': 'Le An', 'test': 'FIMO - Khối 6', 'score': '20.0'})
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data['candidateCodes'], ['FT-Q3'])
        self.results['FT-Q3'].refresh_from_db()
        self.assertEqual(self.results['FT-Q3'].score, '20')

    def test_score_typed_by_hand_is_not_overwritten(self):
        result = self.results['FT-Q3']
        result.score = '15'
        result.save()
        self.assertEqual(self.post({'email': 'an@example.test', 'score': '18'}).data['score'], 'kept')
        result.refresh_from_db()
        self.assertEqual(result.score, '15')

    def test_resent_submission_is_stored_once(self):
        data = {'email': 'an@example.test', 'score': '18', 'submitted': f'{self.today}T09:45:00+07:00'}
        self.assertEqual(self.post(data).status_code, 201)
        self.assertTrue(self.post(data).data['duplicate'])
        self.assertEqual(QuilgoSubmission.objects.count(), 1)

    def test_new_score_from_quilgo_replaces_its_own_earlier_score(self):
        self.post({'email': 'an@example.test', 'score': '18'})
        self.assertEqual(self.post({'email': 'an@example.test', 'score': '19'}).data['score'], 'written')
        self.results['FT-Q3'].refresh_from_db()
        self.assertEqual(self.results['FT-Q3'].score, '19')


    def configure_round(self, **config):
        self.session.rounds = [{'id': 'round-national', 'name': 'Vòng loại Quốc gia', **config}]
        self.session.save()

    def test_round_config_formats_score_rate_and_pass_result(self):
        self.configure_round(maxScore='100', passPercent=50)
        self.post({'email': 'an@example.test', 'score': '45'})
        result = self.results['FT-Q3']; result.refresh_from_db()
        self.assertEqual((result.score, result.score_rate, result.result), ('45/100', '45%', 'Chưa vượt qua VLQG'))
        self.assertEqual(self.post({'email': 'an@example.test', 'score': '51'}).data['score'], 'written')
        result.refresh_from_db()
        self.assertEqual((result.score, result.score_rate, result.result), ('51/100', '51%', 'Đã vượt qua VLQG'))

    def test_max_score_by_grade_and_award_round_without_pass_mark(self):
        self.configure_round(maxScore='6: 105; 7-9: 150')
        self.post({'email': 'an@example.test', 'score': '87'})
        result = self.results['FT-Q3']; result.refresh_from_db()
        self.assertEqual((result.score, result.score_rate, result.result), ('87/105', '82,86%', ''))

    def test_typed_result_is_kept_when_quilgo_writes_the_score(self):
        self.configure_round(maxScore='100', passPercent=50)
        result = self.results['FT-Q3']
        result.result = 'Giải Vàng'
        result.save()
        self.post({'email': 'an@example.test', 'score': '45'})
        result.refresh_from_db()
        self.assertEqual((result.score, result.result), ('45/100', 'Giải Vàng'))

class QueueCommandLockTests(TestCase):
    @unittest.skipIf(os.name == 'nt', 'flock is POSIX only')
    def test_second_queue_run_exits_while_one_is_running(self):
        from io import StringIO
        from django.core.management import call_command
        from .management.commands.sync_examination_candidate_queue import queue_command_lock
        with queue_command_lock() as first:
            self.assertTrue(first)
            out = StringIO()
            call_command('sync_examination_candidate_queue', stdout=out)
            self.assertIn('"busy"', out.getvalue())
