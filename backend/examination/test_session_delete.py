"""Xóa kỳ tổ chức (nút "Xóa kỳ thi", chỉ admin) — lỗi 500 trên SQLite 14/12/2026."""
from django.test import TestCase
from rest_framework.test import APIClient

from authentication.models import SystemConfig, UserProfile
from .models import Candidate, CandidateParticipation, ExamSession
from .school_import import attach_to_school


class SessionDeleteTests(TestCase):
    def setUp(self):
        self.empty = ExamSession.objects.create(id='old-x', competition_id='FIEO', code='FIEO', name='FIEO cũ', parent='FT', organizer='FT', time='', sort_key='1')
        self.current = ExamSession.objects.create(id='cur-x', competition_id='FIEO', code='FIEO', name='Năm học 2026-2027', parent='FT', organizer='FT', time='', sort_key='2')
        self.client = APIClient()
        self.client.force_authenticate(UserProfile.objects.create(email='admin@example.test', role='ADMIN'))

    def test_admin_deletes_session_and_its_code_leaves_candidates(self):
        kept = Candidate.objects.create(id='FT-D1', code='FT-D1', name='Nguyễn An', session_ids=['old-x', 'cur-x'], sort_key='1')
        other = Candidate.objects.create(id='FT-D2', code='FT-D2', name='Trần Bình', session_ids=['cur-x'], sort_key='2')

        response = self.client.delete('/api/examination/sessions/old-x')

        self.assertEqual(response.status_code, 200, getattr(response, 'data', response.content))
        self.assertFalse(ExamSession.objects.filter(id='old-x').exists())
        kept.refresh_from_db(); other.refresh_from_db()
        self.assertEqual(kept.session_ids, ['cur-x'])
        self.assertEqual(other.session_ids, ['cur-x'])

    def test_session_with_school_requests_is_kept_with_a_clear_message(self):
        SystemConfig.objects.update_or_create(key='examination_partners', defaults={'data': {'partners': [
            {'id': 'pl', 'school': 'Trường THCS Phú La', 'representative': 'A', 'phone': '0900000000', 'email': 'pl@example.test'}]}})
        pupil = Candidate.objects.create(id='FT-D3', code='FT-D3', name='Lê Chi', session_ids=['old-x'], sort_key='3')
        attach_to_school(CandidateParticipation.objects.create(candidate=pupil, session=self.empty), {'id': 'pl', 'school': 'Trường THCS Phú La'}, 250000)

        response = self.client.delete('/api/examination/sessions/old-x')

        self.assertEqual(response.status_code, 409)
        self.assertIn('đối soát', response.data['error'])
        self.assertTrue(ExamSession.objects.filter(id='old-x').exists())
        pupil.refresh_from_db()
        self.assertEqual(pupil.session_ids, ['old-x'])
