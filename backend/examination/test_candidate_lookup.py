"""Trang tra cứu công khai /khaothi/thongtinthisinh (chốt 08/12/2026)."""
import datetime
from unittest.mock import patch

from django.core.cache import cache, caches
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from authentication.models import SystemConfig, UserProfile
from .candidate_lookup import hash_lookup_key
from .sync import normalise_str
from .lookup_settings import save_lookup_settings
from .models import Candidate, CandidateParticipation, Competition, ExamSession, LogNote, RoundResult, SchoolLookupKey, SchoolRegistration
from .round_scoring import clean_round_scoring, formatted_score, score_release_date

TODAY = datetime.date(2026, 12, 8)


class RoundScoringTests(TestCase):
    def test_clean_round_scoring_keeps_valid_values_only(self):
        self.assertEqual(clean_round_scoring({'maxScore': ' 6: 105 ; 7-9: 150 ', 'passPercent': '50', 'scoreReleaseDate': '2026-12-20'}),
                         {'maxScore': '6: 105 ; 7-9: 150', 'passPercent': 50.0, 'scoreReleaseDate': '2026-12-20'})
        self.assertEqual(clean_round_scoring({'maxScore': 'một trăm', 'passPercent': 150, 'scoreReleaseDate': '20/12'}),
                         {'maxScore': '', 'passPercent': None, 'scoreReleaseDate': ''})

    def test_formatted_score_uses_grade_specific_maximum(self):
        config = {'maxScore': '6: 105; 7-9: 150; 100', 'passPercent': 50}
        self.assertEqual(formatted_score('87', config, '6', 'VCK'), ('87/105', '82,86%', 'Đã vượt qua VCK'))
        self.assertEqual(formatted_score('60', config, '8', 'VCK'), ('60/150', '40%', 'Chưa vượt qua VCK'))
        self.assertEqual(formatted_score('60', config, '3', 'VCK')[0], '60/100')
        self.assertIsNone(formatted_score('60', {}, '6', 'VCK'))

    def test_scores_are_released_three_days_after_the_exam_or_later_if_configured(self):
        self.assertEqual(score_release_date({}, '06/12/2026'), datetime.date(2026, 12, 9))
        self.assertEqual(score_release_date({'scoreReleaseDate': '2026-12-15'}, '2026-12-06'), datetime.date(2026, 12, 15))
        # A configured date earlier than exam + 3 days never releases sooner.
        self.assertEqual(score_release_date({'scoreReleaseDate': '2026-12-07'}, '2026-12-06'), datetime.date(2026, 12, 9))
        self.assertIsNone(score_release_date({}, ''))


class CandidateLookupTests(TestCase):
    def setUp(self):
        cache.clear()
        caches['lookup_throttle'].clear()
        Competition.objects.create(id='comp-fimo', code='FIMO', name='Olympic Toán học FermatTech', parent='FT', organizer='FT', sort_key='1')
        self.session = ExamSession.objects.create(id='fimo-l', competition_id='comp-fimo', code='FIMO', name='Năm học 2026-2027',
                                                  parent='FT', organizer='FT', time='2026-2027', sort_key='1')
        self.candidate = Candidate.objects.create(id='FT-L1', code='FT-L1', name='Nguyễn Minh Khôi', grade='6', class_name='6A1',
                                                  school='THCS Cầu Giấy', email='me@example.test, bo@example.test', phone='0912 345 678',
                                                  birth_date='2014-05-02', sort_key='a')
        self.sibling = Candidate.objects.create(id='FT-L2', code='FT-L2', name='Nguyễn Tuấn Anh', grade='4',
                                                email='me@example.test', birth_date='2016-03-01', sort_key='b')
        SystemConfig.objects.update_or_create(key='examination_partners', defaults={'data': {'partners': [
            {'id': 'p-cg', 'school': 'THCS Cầu Giấy'}, {'id': 'p-other', 'school': 'THCS Khác'}]}})
        self.registration = SchoolRegistration.objects.create(partner_id='p-cg', session=self.session, school='THCS Cầu Giấy')
        participation = CandidateParticipation.objects.create(candidate=self.candidate, session=self.session,
                                                              school_registration=self.registration)
        self.old = RoundResult.objects.create(participation=participation, round_id='r1', round_name='Vòng loại Quốc gia',
                                              occurrence_id='d1', sbd='130035', exam_date='2026-10-11', time_slot='9:00-10:00',
                                              link='https://quilgo.test/1', password='secret', score='62/100',
                                              score_rate='62%', result='Đã vượt qua Vòng loại Quốc gia')
        self.recent = RoundResult.objects.create(participation=participation, round_id='r1', round_name='Vòng loại Quốc gia',
                                                 occurrence_id='d2', sbd='FT150003', exam_date='2026-12-06', score='51/100')
        other = CandidateParticipation.objects.create(candidate=self.sibling, session=self.session)
        RoundResult.objects.create(participation=other, round_id='r1', round_name='Vòng loại Quốc gia', occurrence_id='d1',
                                   sbd='130099', exam_date='2026-10-11', score='90/100')
        save_lookup_settings({'fimo-l': {'info': True, 'score': True}, 'fieo-l': {'info': True, 'score': True}})
        self.client = APIClient()
        self.today = patch('examination.candidate_lookup.timezone.localdate', return_value=TODAY)
        self.today.start()
        self.addCleanup(self.today.stop)

    BIRTHS = {'khoi': '02/05/2014', 'tuananh': '01/03/2016'}

    def lookup(self, **data):
        data.setdefault('sessionId', 'fimo-l')
        # Ngày sinh bắt buộc (chốt 10/12/2026): test nào không ghi thì dùng ngày sinh đúng của thí sinh.
        if 'birthDate' not in data and data.get('name'):
            folded = normalise_str(data['name']).replace(' ', '')
            data['birthDate'] = next((day for key, day in self.BIRTHS.items() if folded.endswith(key)), '')
        return self.client.post('/api/public/examination/lookup/candidate', data, format='json')

    def test_competition_name_and_birth_date_are_required(self):
        self.assertEqual(self.lookup(name='Nguyễn Minh Khôi', email='me@example.test', sessionId='').status_code, 400)
        self.assertEqual(self.lookup(name='Nguyễn Minh Khôi', email='me@example.test', birthDate='').status_code, 400)
        self.assertEqual(self.lookup(email='me@example.test', birthDate='02/05/2014').status_code, 400)
        self.assertEqual(self.lookup(name='Nguyễn Minh Khôi', birthDate='02/05/2014', email='sai-email').status_code, 400)

    def test_name_with_birth_date_alone_is_enough(self):
        # Họ tên + ngày sinh (không email) tra được; sai ngày sinh thì không thấy.
        response = self.lookup(name='nguyen minh khoi', birthDate='02/05/2014')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual([p['code'] for p in response.data['candidates']], ['FT-L1'])
        self.assertEqual(self.lookup(name='Nguyễn Minh Khôi', birthDate='03/05/2014').status_code, 404)
        self.assertEqual(self.lookup(name='Nguyễn Tuấn Anh', birthDate='02/05/2014').status_code, 404)
        # Tra cứu điểm vẫn cần số báo danh.
        self.assertEqual(self.lookup(name='Nguyễn Minh Khôi', birthDate='02/05/2014', mode='score').status_code, 400)

    def test_info_lookup_can_use_sbd_but_score_still_requires_date_of_birth(self):
        name = self.candidate.name
        response = self.lookup(name=name, birthDate='', sbd='ft150003')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['candidates'][0]['code'], self.candidate.code)
        self.assertEqual(self.lookup(name=name, birthDate='', sbd='130099').status_code, 404)
        self.assertEqual(self.lookup(name=name, birthDate='03/05/2014', sbd='FT150003').status_code, 404)
        self.assertEqual(self.lookup(name=name, birthDate='', sbd='FT150003', mode='score').status_code, 400)

    def test_public_request_waits_for_admin_review_and_applies_once(self):
        public_url = '/api/public/examination/lookup/corrections'
        internal_url = '/api/examination/lookup/corrections'
        participant = self.lookup(name=self.candidate.name).data['candidates'][0]['participations'][0]
        payload = {'token': participant['correctionToken'], 'field': 'school', 'value': 'THCS Kiểm thử'}
        self.assertEqual(self.client.post(public_url, {**payload, 'token': 'invalid'}, format='json').status_code, 403)
        self.assertEqual(self.client.post(public_url, payload, format='json').status_code, 201)
        self.assertEqual(self.client.post(public_url, payload, format='json').status_code, 200)
        self.candidate.refresh_from_db()
        self.assertEqual(self.candidate.school, 'THCS Cầu Giấy')

        staff = UserProfile.objects.create(email='staff-correction@example.test', name='Khảo thí',
                                           role='MANAGER', access_modules=['examination'])
        self.client.force_authenticate(staff)
        queue = self.client.get(internal_url).data
        self.assertEqual(queue['pending'], 1)
        self.assertFalse(queue['canReview'])
        review_url = f"{internal_url}/{queue['requests'][0]['id']}"
        self.assertEqual(self.client.post(review_url, {'action': 'approve'}, format='json').status_code, 403)
        admin = UserProfile.objects.create(email='admin-correction@example.test', name='Quản trị', role='ADMIN')
        self.client.force_authenticate(admin)
        self.assertEqual(self.client.post(review_url, {'action': 'approve'}, format='json').status_code, 200)
        self.assertEqual(self.client.post(review_url, {'action': 'approve'}, format='json').status_code, 409)
        self.candidate.refresh_from_db()
        self.assertEqual(self.candidate.school, 'THCS Kiểm thử')

    def test_request_after_the_profile_changed_is_closed_or_still_applied(self):
        from .models import CandidateLookupCorrection, LogNote
        internal_url = '/api/examination/lookup/corrections'
        participation = CandidateParticipation.objects.get(candidate=self.candidate, session=self.session)
        birth = CandidateLookupCorrection.objects.create(participation=participation, field='birth_date',
                                                         previous_value='2014-05-02', proposed_value='2014-06-02')
        school = CandidateLookupCorrection.objects.create(participation=participation, field='school',
                                                          previous_value='THCS Cầu Giấy', proposed_value='THCS Kiểm thử')
        # Khảo thí sửa ngày sinh đúng như đề nghị (khác cách viết), còn trường thì sửa thành giá trị khác.
        Candidate.objects.filter(pk=self.candidate.pk).update(birth_date='02/06/2014', school='THCS Khác')
        admin = UserProfile.objects.create(email='admin-changed@example.test', name='Quản trị', role='ADMIN')
        self.client.force_authenticate(admin)
        queue = self.client.get(internal_url).data
        self.assertEqual(self.client.get(internal_url).data['pending'], 1)
        self.assertEqual([row['id'] for row in queue['requests']], [str(school.pk)])
        self.assertEqual(queue['requests'][0]['currentValue'], 'THCS Khác')
        birth.refresh_from_db()
        self.assertEqual((birth.state, birth.reviewed_by), ('approved', ''))
        self.assertEqual(LogNote.objects.filter(content__startswith='Tự đóng yêu cầu chỉnh sửa Ngày sinh').count(), 1)
        self.assertEqual(self.client.post(f'{internal_url}/{school.pk}', {'action': 'approve'}, format='json').status_code, 200)
        self.candidate.refresh_from_db()
        self.assertEqual((self.candidate.school, self.candidate.birth_date), ('THCS Kiểm thử', '02/06/2014'))

    def test_fieo_draft_preview_and_apply_match_sbd_and_day_and_close_at_noon(self):
        from .models import ExaminationSheet, PracticeTestLink
        self.session.code = 'FIEO'
        self.session.save(update_fields=['code'])
        ExaminationSheet.objects.create(id='fieo-draft-source', session_id=self.session.pk, name='FIEO',
                                        stage='session-output', sheet_tab='FT - FIEO', created_at=timezone.now(),
                                        updated_at=timezone.now(), url='https://docs.google.com/spreadsheets/d/fake_sheet_id/edit')
        raw = [
            ['Mã hồ sơ', 'Số báo danh (SBD)', 'Ngày thi', 'Link_thi_thu_1', 'Link_thi_thu_2'],
            [self.candidate.code, self.recent.sbd, '06/12/2026', 'examplePracticeOne', 'examplePracticeTwo'],
            [self.sibling.code, 'incorrect', '06/12/2026', 'examplePracticeAaa', 'examplePracticeBbb'],
        ]
        manager = UserProfile.objects.create(email='draft-manager@example.test', name='Khảo thí',
                                             role='MANAGER', access_modules=['examination'])
        self.client.force_authenticate(manager)
        endpoint = '/api/examination/lookup/practice-links'
        options = {'sessionId': self.session.pk, 'fromFieoDraft': True, 'examDate': '2026-12-06',
                   'availableUntil': '2026-12-08', 'untilTime': '12:00'}
        with patch('examination.lookup_admin.build_sheets_service') as service:
            service.return_value.spreadsheets.return_value.values.return_value.get.return_value.execute.return_value = {'values': raw}
            preview = self.client.post(endpoint, options, format='json')
            self.assertEqual(preview.status_code, 200, preview.data)
            self.assertEqual((preview.data['eligible'], preview.data['unmatched']), (1, 1))
            self.assertFalse(PracticeTestLink.objects.exists())
            applied = self.client.post(endpoint, {**options, 'preview': False}, format='json')
            self.assertEqual(applied.data['newLinks'], 2)
            retried = self.client.post(endpoint, {**options, 'preview': False}, format='json')
            self.assertEqual(retried.data['newLinks'], 0)
        self.client.force_authenticate(None)
        for hour, minute, expected in [(11, 59, 2), (12, 0, 0)]:
            now = datetime.datetime(2026, 12, 8, hour, minute)
            with patch('examination.candidate_lookup.timezone.localtime', return_value=now):
                result = self.lookup(name=self.candidate.name).data['candidates'][0]['participations'][0]
            self.assertEqual(len(result['practice']), expected)

    def test_two_candidates_with_the_same_name_and_birth_date_need_the_email(self):
        twin = Candidate.objects.create(id='FT-L9', code='FT-L9', name='Nguyễn Minh Khôi', grade='6', birth_date='2014-05-02',
                                        email='khac@example.test', sort_key='c')
        participation = CandidateParticipation.objects.create(candidate=twin, session=self.session)
        RoundResult.objects.create(participation=participation, round_id='r1', round_name='Vòng loại Quốc gia', occurrence_id='d2',
                                   sbd='FT150099', exam_date='2026-12-06')
        response = self.lookup(name='Nguyễn Minh Khôi', birthDate='02/05/2014')
        self.assertEqual(response.status_code, 409)
        self.assertTrue(response.data['needEmail'])
        chosen = self.lookup(name='Nguyễn Minh Khôi', birthDate='02/05/2014', email='khac@example.test')
        self.assertEqual([p['code'] for p in chosen.data['candidates']], ['FT-L9'])

    def test_info_lookup_matches_name_without_accents_and_any_registered_email(self):
        response = self.lookup(name='nguyen minh khoi', email='BO@example.test')
        self.assertEqual(response.status_code, 200, response.data)
        person = response.data['candidates'][0]
        self.assertEqual((person['code'], person['birthDate']), ('FT-L1', '02/05/2014'))
        rounds = person['participations'][0]['rounds']
        # Cả hai đợt đã thi (hôm nay 08/12): mới nhất trước, không còn link/mật khẩu.
        self.assertEqual([item['date'] for item in rounds], ['06/12/2026', '11/10/2026'])
        self.assertEqual({item['status'] for item in rounds}, {'past'})
        self.assertNotIn('password', rounds[1])
        self.assertNotIn('link', rounds[1])
        self.assertNotIn('score', rounds[0])
        self.assertEqual(person['participations'][0]['competition'], 'Olympic Toán học FermatTech')

    def test_sibling_sharing_the_email_is_not_returned(self):
        response = self.lookup(name='Nguyễn Minh Khôi', email='me@example.test')
        self.assertEqual([item['code'] for item in response.data['candidates']], ['FT-L1'])

    def test_optional_phone_and_birth_date_must_match_when_given(self):
        self.assertEqual(self.lookup(name='Nguyễn Minh Khôi', email='me@example.test', phone='+84 912345678', birthDate='02/05/2014').status_code, 200)
        self.assertEqual(self.lookup(name='Nguyễn Minh Khôi', email='me@example.test', phone='0999999999').status_code, 404)
        self.assertEqual(self.lookup(name='Nguyễn Minh Khôi', email='me@example.test', birthDate='03/05/2014').status_code, 404)

    def test_other_ways_of_writing_the_same_phone_email_and_sbd_match(self):
        self.candidate.email = 'nguyenhien93xm@gmail.com'
        self.candidate.save()
        for phone in ('0912.345.678', '+0912345678', '+84 (0) 912 345 678', '0084912345678', '912345678', '84912345678'):
            self.assertEqual(self.lookup(name='nguyễn minh khôi', sbd='FT150003', birthDate='', phone=phone).status_code, 200, phone)
        for email in ('nguyenhien93.xm@gmail.com', 'Nguyen.Hien93xm+thi@googlemail.com'):
            self.assertEqual(self.lookup(name='nguyễn minh khôi', sbd='FT150003', birthDate='', email=email).status_code, 200, email)
        for sbd in ('ft 150003', 'FT-150003', '150003', ' FT150003 '):
            self.assertEqual(self.lookup(name='nguyễn minh khôi', sbd=sbd, birthDate='').status_code, 200, sbd)

    def test_a_wrong_field_is_named_when_the_candidate_is_identified(self):
        right = {'name': 'Nguyễn Minh Khôi', 'sbd': 'FT150003', 'birthDate': '02/05/2014'}
        cases = [({'email': 'nham@example.test'}, ['email']), ({'phone': '0999999999'}, ['phone']),
                 ({'birthDate': '03/05/2014'}, ['birthDate']), ({'sbd': 'FT159999'}, ['sbd']), ({'name': 'Nguyễn Minh Khoa'}, ['name']),
                 ({'phone': '0999999999', 'email': 'nham@example.test'}, ['phone', 'email'])]
        for mode in ('info', 'score'):
            for change, wrong in cases:
                caches['lookup_throttle'].clear()
                response = self.lookup(mode=mode, **{**right, **change})
                self.assertEqual((response.status_code, list(response.data.get('fieldErrors') or [])), (404, wrong), (mode, change))
        response = self.lookup(**{**right, 'email': 'nham@example.test'})
        self.assertIn('Email chưa khớp', response.data['error'])
        self.assertIn('để trống', response.data['error'])
        self.assertEqual(response.data['fieldErrors'], {'email': 'Email không khớp với hồ sơ đăng ký.'})
        # Không lộ giá trị đúng của hồ sơ.
        self.assertNotIn('me@example.test', str(response.data))
        # Chỉ đúng họ tên thì không chỉ ra ô sai.
        self.assertNotIn('fieldErrors', self.lookup(name='Nguyễn Minh Khôi', birthDate='03/05/2014').data)

    def test_contact_missing_from_the_profile_does_not_block_the_lookup(self):
        response = self.lookup(name='Nguyễn Tuấn Anh', birthDate='01/03/2016', phone='0912345678')
        self.assertEqual(response.status_code, 200, response.data)
        self.candidate.birth_date = ''
        self.candidate.save()
        self.assertEqual(self.lookup(name='Nguyễn Minh Khôi', sbd='FT150003', birthDate='02/05/2014', mode='score').status_code, 404)

    def test_candidate_of_another_competition_is_told_to_check_the_competition(self):
        self.add_second_competition()
        response = self.lookup(name='Nguyễn Tuấn Anh', birthDate='01/03/2016', sessionId='fieo-l')
        self.assertEqual((response.status_code, list(response.data['fieldErrors'])), (404, ['sessionId']))

    def test_score_lookup_needs_the_candidate_sbd_and_hides_unreleased_scores(self):
        self.assertEqual(self.lookup(mode='score', name='Nguyễn Minh Khôi', email='me@example.test').status_code, 400)
        self.assertEqual(self.lookup(mode='score', name='Nguyễn Minh Khôi', email='me@example.test', sbd='130099').status_code, 404)
        response = self.lookup(mode='score', name='Nguyễn Minh Khôi', email='me@example.test', sbd='ft150003')
        self.assertEqual(response.status_code, 200)
        released, pending = response.data['candidates'][0]['participations'][0]['rounds']
        self.assertEqual((released['released'], released['score'], released['result']), (True, '62/100', 'Đã vượt qua Vòng loại Quốc gia'))
        # Exam on 06/12: the score is shown from 09/12, not on 08/12.
        self.assertEqual((pending['released'], pending['releaseDate']), (False, '09/12/2026'))
        self.assertNotIn('score', pending)
        self.assertNotIn('password', released)

    def use_three_batches(self):
        self.session.rounds = [{'id': 'r1', 'name': 'Vòng loại Quốc gia', 'slots': [
            {'id': 'd1', 'date': '2026-10-11'}, {'id': 'd2', 'date': '2026-12-06'}, {'id': 'd3', 'date': '2027-02-28'}]}]
        self.session.save()
        return RoundResult.objects.create(participation=self.old.participation, round_id='r1', round_name='Vòng loại Quốc gia',
                                          occurrence_id='d3', sbd='FT150003', exam_date='2027-02-28',
                                          link='https://quilgo.test/3', password='next')

    def test_info_lookup_labels_batches_and_puts_the_next_batch_first(self):
        self.use_three_batches()
        rounds = self.lookup(name='Nguyễn Minh Khôi', email='me@example.test').data['candidates'][0]['participations'][0]['rounds']
        self.assertEqual([(item['batch'], item['status']) for item in rounds], [('Đợt 3', 'upcoming'), ('Đợt 2', 'past'), ('Đợt 1', 'past')])
        self.assertEqual((rounds[0]['link'], rounds[0]['password']), ('https://quilgo.test/3', 'next'))

    def test_score_lookup_marks_each_batch(self):
        self.use_three_batches()
        rounds = self.lookup(mode='score', name='Nguyễn Minh Khôi', email='me@example.test', sbd='FT150003').data['candidates'][0]['participations'][0]['rounds']
        self.assertEqual([(item['batch'], item['status']) for item in rounds], [('Đợt 1', 'released'), ('Đợt 2', 'pending'), ('Đợt 3', 'upcoming')])
        self.assertNotIn('score', rounds[2])

    def test_batch_marked_not_taking_part_is_hidden(self):
        self.recent.eligibility = 'Không tham gia'
        self.recent.save()
        rounds = self.lookup(name='Nguyễn Minh Khôi', email='me@example.test').data['candidates'][0]['participations'][0]['rounds']
        self.assertEqual([item['date'] for item in rounds], ['11/10/2026'])

    def add_second_competition(self):
        Competition.objects.create(id='comp-fieo', code='FIEO', name='Olympic Tiếng Anh FermatTech', parent='FT', organizer='FT', sort_key='2')
        session = ExamSession.objects.create(id='fieo-l', competition_id='comp-fieo', code='FIEO', name='Năm học 2026-2027',
                                             parent='FT', organizer='FT', time='2026-2027', sort_key='2')
        participation = CandidateParticipation.objects.create(candidate=self.candidate, session=session, school_registration=None)
        RoundResult.objects.create(participation=participation, round_id='r1', round_name='Vòng loại Quốc gia', occurrence_id='e1',
                                   sbd='FT190001', exam_date='2026-12-13')
        return session

    def test_competition_list_and_filter_for_a_candidate_with_several_competitions(self):
        self.add_second_competition()
        listed = self.client.get('/api/public/examination/lookup/competitions').data['competitions']
        self.assertEqual([(item['code'], item['modes']) for item in listed], [('FIMO', ['info', 'score']), ('FIEO', ['info', 'score'])])
        self.assertEqual(self.lookup(name='Nguyễn Minh Khôi', email='me@example.test', sessionId='').status_code, 400)
        fimo = self.lookup(name='Nguyễn Minh Khôi', email='me@example.test').data['candidates'][0]['participations']
        self.assertEqual([item['competitionCode'] for item in fimo], ['FIMO'])
        only = self.lookup(name='Nguyễn Minh Khôi', email='me@example.test', sessionId='fieo-l').data['candidates'][0]['participations']
        self.assertEqual([item['competitionCode'] for item in only], ['FIEO'])
        self.assertEqual(self.lookup(name='Nguyễn Tuấn Anh', email='me@example.test', sessionId='fieo-l').status_code, 404)

    def test_settings_hide_sessions_refuse_closed_modes_and_filter_columns(self):
        save_lookup_settings({'fimo-l': {'info': False, 'score': True, 'scoreFields': ['scoreRate', 'result']}})
        listed = self.client.get('/api/public/examination/lookup/competitions').data['competitions']
        self.assertEqual([(item['sessionId'], item['modes']) for item in listed], [('fimo-l', ['score'])])
        refused = self.lookup(name='Nguyễn Minh Khôi', email='me@example.test')
        self.assertEqual(refused.status_code, 400)
        self.assertIn('chưa mở tra cứu thông tin', refused.data['error'])
        released = self.lookup(mode='score', name='Nguyễn Minh Khôi', email='me@example.test', sbd='130035').data['candidates'][0]['participations'][0]['rounds'][0]
        self.assertEqual((released.get('score'), released['scoreRate'], released['result']), (None, '62%', 'Đã vượt qua Vòng loại Quốc gia'))

    def test_info_columns_follow_settings(self):
        save_lookup_settings({'fimo-l': {'info': True, 'infoFields': ['date', 'time']}})
        first = self.lookup(name='Nguyễn Minh Khôi', email='me@example.test').data['candidates'][0]['participations'][0]['rounds'][0]
        # Nhãn đợt và trạng thái luôn có; các cột còn lại theo cài đặt.
        self.assertEqual(sorted(first), ['batch', 'date', 'round', 'status', 'time'])

    def test_manager_saves_settings_and_employee_cannot(self):
        manager = UserProfile.objects.create(email='kt2@example.test', name='KT', role='MANAGER', access_modules=['examination'])
        self.client.force_authenticate(manager)
        data = self.client.get('/api/examination/lookup/settings').data
        fimo = next(item for item in data['sessions'] if item['sessionId'] == 'fimo-l')
        self.assertEqual(fimo['candidates'], 2)
        self.assertEqual(fimo['rounds'][0]['days'][0]['releaseDate'], '14/10/2026')
        response = self.client.put('/api/examination/lookup/settings', {'sessions': {'fimo-l': {'info': True, 'score': False}, 'nope': {'info': True}}}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual([item['code'] for item in self.client.get('/api/public/examination/lookup/competitions').data['competitions']], ['FIMO'])
        self.client.force_authenticate(UserProfile.objects.create(email='nv2@example.test', name='NV', role='EMPLOYEE', access_modules=['examination']))
        self.assertEqual(self.client.put('/api/examination/lookup/settings', {'sessions': {}}, format='json').status_code, 403)

    def test_info_page_follows_the_confirmation_mail_with_personal_practice_links(self):
        save_lookup_settings({'fimo-l': {'info': True, 'score': True, 'promo': True, 'page': {
            'supportTime': '19:00–20:00 thứ Sáu, 11/12/2026', 'supportLink': 'https://meet.google.com/abc-defg-hij',
            'zaloLink': 'https://zalo.me/g/abc', 'facebookLink': 'javascript:alert(1)',
            'documents': [{'title': 'Hướng dẫn dự thi', 'url': 'https://drive.test/huong-dan'}, {'title': 'Không link', 'url': ''}]}},
            'sco-x': {'promo': True}})
        manager = UserProfile.objects.create(email='kt3@example.test', name='KT', role='MANAGER', access_modules=['examination'])
        self.client.force_authenticate(manager)
        response = self.client.post('/api/examination/lookup/practice-links', {
            'sessionId': 'fimo-l', 'availableUntil': '2026-12-13', 'titles': ['Bài thi thử số 1', 'Bài thi thử số 2'],
            'rows': [{'code': 'ft-l1', 'links': ['jGosprsf3LybM0yh', 'https://app.quilgo.com/link/TgflWGccyNdFyghv']},
                     {'code': 'FT-NOPE', 'links': ['abcdefgh']}, {'code': 'FT-L2', 'links': ['<script>']}]}, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual((response.data['saved'], response.data['links'], response.data['unknown'], response.data['invalid']),
                         (1, 2, ['FT-NOPE'], ['FT-L2']))
        self.client.force_authenticate(None)
        item = self.lookup(name='Nguyễn Minh Khôi', email='me@example.test', mode='info').data['candidates'][0]['participations'][0]
        self.assertEqual(item['page']['supportTime'], '19:00–20:00 thứ Sáu, 11/12/2026')
        self.assertEqual(item['page']['facebookLink'], '')
        self.assertEqual(item['page']['documents'], [{'title': 'Hướng dẫn dự thi', 'url': 'https://drive.test/huong-dan'}])
        self.assertEqual([link['url'] for link in item['practice']],
                         ['https://app.quilgo.com/link/jGosprsf3LybM0yh', 'https://app.quilgo.com/link/TgflWGccyNdFyghv'])
        self.assertEqual(item['practice'][0]['until'], '13/12/2026')
        # Score lookup and the school portal never carry the practice links.
        score = self.lookup(name='Nguyễn Minh Khôi', email='me@example.test', mode='score', sbd='FT150003').data
        self.assertNotIn('practice', score['candidates'][0]['participations'][0])
        self.assertEqual(self.client.get('/api/public/examination/lookup/competitions').data['promoSessions'], ['fimo-l', 'sco-x'])
        # Expired links disappear from the page.
        self.today.stop()
        with patch('examination.candidate_lookup.timezone.localdate', return_value=datetime.date(2026, 12, 14)):
            later = self.lookup(name='Nguyễn Minh Khôi', email='me@example.test', mode='info').data['candidates'][0]['participations'][0]
        self.today.start()
        self.assertEqual(later['practice'], [])

    def test_info_round_shows_the_shift_and_the_room_meet_link_like_the_exam_mail(self):
        from .models import ExamRoom
        self.session.rounds = [{'id': 'r1', 'name': 'Vòng loại Quốc gia', 'slots': [
            {'id': 'd1', 'date': '2026-10-11'}, {'id': 'd2', 'date': '2026-12-13', 'label': 'Ca 1', 'time': '09:00-10:00'},
            {'id': 'd2-ca-2', 'date': '2026-12-13', 'label': 'Ca 2', 'time': '10:30-11:30'}]}]
        self.session.save()
        room = ExamRoom.objects.create(session=self.session, round_id='r1', occurrence_id='d2-ca-2', round_name='Vòng loại Quốc gia',
                                       common_name='Phòng thi', room_number='Phòng thi 04', label='Phòng thi 04',
                                       mode=ExamRoom.MODE_ONLINE, link='https://meet.google.com/abc-defg-hij')
        RoundResult.objects.filter(pk=self.recent.pk).update(occurrence_id='d2-ca-2', exam_room=room, room_name='Phòng thi 04',
                                                             time_slot='10:30-11:30', exam_date='2026-12-13', link='https://app.quilgo.com/link/XyZ123abc')
        item = self.lookup(name='Nguyễn Minh Khôi', email='me@example.test', mode='info').data['candidates'][0]['participations'][0]
        batch = next(r for r in item['rounds'] if r['date'] == '13/12/2026')
        self.assertEqual((batch['shift'], batch['time'], batch['room'], batch['meet']),
                         ('Ca 2', '10:30-11:30', 'Phòng thi 04', 'https://meet.google.com/abc-defg-hij'))
        # Đợt đã thi: không còn link Meet.
        past = next(r for r in item['rounds'] if r['date'] == '11/10/2026')
        self.assertNotIn('meet', past)

    def test_employees_cannot_load_practice_links(self):
        self.client.force_authenticate(UserProfile.objects.create(email='nv3@example.test', name='NV', role='EMPLOYEE', access_modules=['examination']))
        response = self.client.post('/api/examination/lookup/practice-links', {'sessionId': 'fimo-l', 'rows': []}, format='json')
        self.assertEqual(response.status_code, 403)

    def test_schedule_merges_one_round_day_stored_in_two_formats(self):
        other = CandidateParticipation.objects.get(candidate=self.sibling)
        RoundResult.objects.filter(participation=other).update(exam_date='11/10/2026', round_name='Vòng loại Quốc gia ')
        self.client.force_authenticate(UserProfile.objects.create(email='kt4@example.test', name='KT', role='MANAGER', access_modules=['examination']))
        fimo = next(item for item in self.client.get('/api/examination/lookup/settings').data['sessions'] if item['sessionId'] == 'fimo-l')
        RoundResult.objects.create(participation=CandidateParticipation.objects.get(candidate=self.candidate), round_id='r1',
                                   round_name='Vòng loại Quốc gia', occurrence_id='d3', exam_date='2027-02-28', score='Chưa có điểm')
        fimo = next(item for item in self.client.get('/api/examination/lookup/settings').data['sessions'] if item['sessionId'] == 'fimo-l')
        days = fimo['rounds'][0]['days']
        self.assertEqual((days[-1]['date'], days[-1]['scored'], days[-1]['releaseDate']), ('28/02/2027', 0, '03/03/2027'))
        days = days[:-1]
        self.assertEqual([(day['date'], day['candidates'], day['scored']) for day in days], [('11/10/2026', 2, 2), ('06/12/2026', 1, 1)])

    def test_spoofed_forwarded_for_does_not_reset_the_limit(self):
        # nginx nối IP thật vào cuối X-Forwarded-For; phần đầu do người gọi tự đặt.
        for index in range(15):
            self.client.post('/api/public/examination/lookup/candidate',
                             {'sessionId': 'fimo-l', 'name': 'Nguyễn Minh Khôi', 'email': 'sai@example.test', 'birthDate': '02/05/2014'}, format='json',
                             HTTP_X_FORWARDED_FOR=f'10.0.0.{index}, 203.0.113.9', HTTP_X_REAL_IP='203.0.113.9')
        response = self.client.post('/api/public/examination/lookup/candidate',
                                    {'sessionId': 'fimo-l', 'name': 'Nguyễn Minh Khôi', 'email': 'me@example.test', 'birthDate': '02/05/2014'}, format='json',
                                    HTTP_X_FORWARDED_FOR='10.9.9.9, 203.0.113.9', HTTP_X_REAL_IP='203.0.113.9')
        self.assertEqual(response.status_code, 429)

    def test_repeated_failures_are_rate_limited(self):
        for _ in range(15):
            self.lookup(name='Không Có', email='none@example.test', birthDate='01/01/2014')
        self.assertEqual(self.lookup(name='Nguyễn Minh Khôi', email='me@example.test').status_code, 429)


class SchoolLookupTests(CandidateLookupTests):
    def school(self, key, mode='info'):
        return self.client.post('/api/public/examination/lookup/school', {'key': key, 'mode': mode, 'sessionId': 'fimo-l'}, format='json')

    def test_staff_creates_a_key_and_the_school_sees_only_its_registered_students(self):
        manager = UserProfile.objects.create(email='kt@example.test', name='Khảo thí', role='MANAGER', access_modules=['examination'])
        self.client.force_authenticate(manager)
        self.assertFalse(self.client.get('/api/examination/partners/p-cg/lookup-key').data['exists'])
        key = self.client.post('/api/examination/partners/p-cg/lookup-key').data['key']
        self.assertRegex(key, r'^[A-Z2-9]{4}-[A-Z2-9]{4}-[A-Z2-9]{4}$')
        self.assertEqual(SchoolLookupKey.objects.get().key_hash, hash_lookup_key(key))
        self.assertTrue(LogNote.objects.filter(entity_key='partner-p-cg').exists())
        self.client.force_authenticate(None)

        response = self.school(key.lower().replace('-', ' '))
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data['school'], 'THCS Cầu Giấy')
        self.assertEqual([item['code'] for item in response.data['students']], ['FT-L1'])
        self.assertNotIn('password', response.data['students'][0]['rounds'][0])

        scores = self.school(key, mode='score').data['students'][0]['rounds']
        self.assertEqual([item['released'] for item in scores], [True, False])

    def test_regenerated_key_replaces_the_old_one(self):
        manager = UserProfile.objects.create(email='kt@example.test', name='Khảo thí', role='MANAGER', access_modules=['examination'])
        self.client.force_authenticate(manager)
        first = self.client.post('/api/examination/partners/p-cg/lookup-key').data['key']
        second = self.client.post('/api/examination/partners/p-cg/lookup-key').data['key']
        self.client.force_authenticate(None)
        self.assertEqual(self.school(first).status_code, 403)
        self.assertEqual(self.school(second).status_code, 200)

    def test_school_list_and_bulk_keys_for_schools_without_one(self):
        manager = UserProfile.objects.create(email='kt3@example.test', name='KT', role='MANAGER', access_modules=['examination'])
        self.client.force_authenticate(manager)
        schools = self.client.get('/api/examination/lookup/schools').data['schools']
        self.assertEqual([(row['partnerId'], row['students'], row['registrations'], row['hasKey']) for row in schools], [('p-cg', 1, 1, False)])
        issued = self.client.post('/api/examination/lookup/schools', {'missingOnly': True}, format='json').data['issued']
        self.assertEqual([row['partnerId'] for row in issued], ['p-cg'])
        self.assertEqual(self.client.post('/api/examination/lookup/schools', {'missingOnly': True}, format='json').status_code, 400)
        self.client.force_authenticate(None)
        self.assertEqual(self.school(issued[0]['key']).status_code, 200)

    def test_guests_do_not_see_partner_contacts(self):
        SystemConfig.objects.update_or_create(key='examination_partners', defaults={'data': {'partners': [
            {'id': 'p-cg', 'school': 'THCS Cầu Giấy', 'representative': 'Cô Lan', 'phone': '0912000000', 'email': 'lan@school.test'}]}})
        guest = self.client.get('/api/examination/partners').data['partners'][0]
        self.assertEqual((guest['school'], guest['phone'], guest['email'], guest['representative']), ('THCS Cầu Giấy', '', '', ''))
        self.client.force_authenticate(UserProfile.objects.create(email='kt5@example.test', name='KT', role='MANAGER', access_modules=['examination']))
        self.assertEqual(self.client.get('/api/examination/partners').data['partners'][0]['phone'], '0912000000')

    def test_employees_cannot_create_school_keys(self):
        self.client.force_authenticate(UserProfile.objects.create(email='nv@example.test', name='NV', role='EMPLOYEE', access_modules=['examination']))
        self.assertEqual(self.client.post('/api/examination/partners/p-cg/lookup-key').status_code, 403)


class FieoLookupPageMigrationTests(TestCase):
    def test_fills_the_mail_sections_without_touching_edited_fields(self):
        import importlib
        from django.apps import apps
        migration = importlib.import_module('examination.migrations.0078_fieo_lookup_page_like_mail')
        save_lookup_settings({'fieo-2026-2027': {'info': True, 'page': {
            'examNote': migration.OLD_NOTE_START + ', link bài thi…', 'zaloLink': 'https://zalo.me/g/abc',
            'documents': [{'title': 'Tài liệu riêng', 'url': 'https://drive.test/x'}]}}})
        migration.fill(apps, None)
        page = SystemConfig.objects.get(key='candidate_lookup_settings').data['sessions']['fieo-2026-2027']['page']
        self.assertEqual(page['duration'], '60 phút')
        self.assertEqual(len(page['deviceNotes']), 4)
        self.assertTrue(page['examNote'].startswith('Thi trực tuyến trên hệ thống Quilgo, có giám sát'))
        self.assertEqual(page['documents'], [{'title': 'Tài liệu riêng', 'url': 'https://drive.test/x'}])
        self.assertEqual(page['zaloLink'], 'https://zalo.me/g/abc')
