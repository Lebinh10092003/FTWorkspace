import hashlib
from unittest.mock import MagicMock, patch

from django.test import TestCase
from django.utils import timezone

from authentication.models import SystemConfig

from .candidate_merge import MERGED_CODES_KEY, merge_candidates, merged_code_aliases, plausible_identity
from .models import (Candidate, CandidateParticipation, ContestNumber, ExaminationSheet, ExamSession, LogNote, RoundResult,
                     SessionSheetOutbox)


def session(pk, code, time='2026 - 2027'):
    return ExamSession.objects.update_or_create(id=pk, defaults=dict(competition_id=code.lower(), code=code, name=code, parent='FT',
                                                                     organizer='FT', time=time, sort_key=pk))[0]


class PlausibleIdentityTests(TestCase):
    def test_cccd_must_match_province_and_birth_year(self):
        self.assertTrue(plausible_identity('001214065171', '2014-08-01'))
        self.assertTrue(plausible_identity('036314016924', '2014-04-09'))
        self.assertFalse(plausible_identity('000150480600', '2014-08-01'))  # no province 000
        self.assertFalse(plausible_identity('001183023764', '2015-05-19'))  # a parent born in 1983
        self.assertFalse(plausible_identity('', '2015-05-19'))
        self.assertTrue(plausible_identity('C1234567', '2015-05-19'))  # passport kept


class MergeCandidatesTests(TestCase):
    def setUp(self):
        SystemConfig.objects.filter(key=MERGED_CODES_KEY).delete()
        self.old = session('imo', 'SIMO', '2025 - 2026')
        self.fimo = session('fimo-2026-2027', 'FIMO')

    def test_old_profile_moves_into_this_years_code_with_the_more_plausible_details(self):
        keep = Candidate.objects.create(id='FT-00997', code='FT-00997', name='Nguyễn Tuấn Quang', birth_date='2014-08-01',
                                        identity='000150480600', phone='0916510480', email='thanhan8306@gmail.com',
                                        school='THCS Thành Công', class_name='7A', grade='7', sort_key='q')
        drop = Candidate.objects.create(id='FT-00458', code='FT-00458', name='Nguyễn Tuấn Quang', birth_date='2014-08-01',
                                        identity='001214065171', phone='0916510480', parent='Nguyễn Văn A',
                                        school='Trường THCS Thành Công', class_name='Lớp 6', grade='6', sort_key='q2')
        CandidateParticipation.objects.create(candidate=keep, session=self.fimo)
        old = CandidateParticipation.objects.create(candidate=drop, session=self.old)
        RoundResult.objects.create(participation=old, round_id='round-1', round_name='Vòng 1', result='Bạc')
        LogNote.objects.create(key='n1', entity_key='candidate-FT-00458', content='ghi chú cũ')
        merge_candidates('FT-00997', 'FT-00458')
        self.assertFalse(Candidate.objects.filter(code='FT-00458').exists())
        keep.refresh_from_db()
        self.assertEqual(keep.identity, '001214065171')
        self.assertEqual((keep.school, keep.class_name, keep.parent), ('THCS Thành Công', '7A', 'Nguyễn Văn A'))
        self.assertEqual(set(CandidateParticipation.objects.filter(candidate=keep).values_list('session_id', flat=True)), {'imo', 'fimo-2026-2027'})
        self.assertTrue(RoundResult.objects.filter(participation__candidate=keep, result='Bạc').exists())
        self.assertTrue(LogNote.objects.filter(key='n1', entity_key='candidate-FT-00997').exists())
        self.assertEqual(merged_code_aliases(), {'FT-00458': 'FT-00997'})

    def test_same_session_twice_keeps_one_registration_and_one_sbd(self):
        keep = Candidate.objects.create(id='FT-00284', code='FT-00284', name='Lê Quang Hiệu', birth_date='2014-07-24', sort_key='h')
        drop = Candidate.objects.create(id='FT-00998', code='FT-00998', name='Lê Quang Hiệu', birth_date='2014-07-24', sort_key='h2')
        fieo = session('fieo-2026-2027', 'FIEO')
        kept = CandidateParticipation.objects.create(candidate=keep, session=fieo)
        dup = CandidateParticipation.objects.create(candidate=drop, session=fieo)
        RoundResult.objects.filter(participation__in=[kept, dup]).delete()
        RoundResult.objects.create(participation=kept, round_id='round-national', round_name='Vòng 1', exam_date='2026-12-13', sbd='FT140729')
        RoundResult.objects.create(participation=dup, round_id='round-national', round_name='Vòng 1', exam_date='2026-12-13', sbd='FT140662')
        ContestNumber.objects.all().delete()
        ContestNumber.objects.create(academic_year='2026-2027', candidate=keep, sbd='FT140729', sequence=729, birth_yy='14')
        ContestNumber.objects.create(academic_year='2026-2027', candidate=drop, sbd='FT140662', sequence=662, birth_yy='14')
        merge_candidates('FT-00284', 'FT-00998')
        self.assertEqual(CandidateParticipation.objects.filter(session=fieo).count(), 1)
        self.assertEqual(list(RoundResult.objects.filter(participation__session=fieo).values_list('sbd', flat=True)), ['FT140729'])
        self.assertEqual(list(ContestNumber.objects.values_list('sbd', flat=True)), ['FT140729'])
        self.assertFalse(Candidate.objects.filter(code='FT-00998').exists())

    def test_past_tab_row_with_a_merged_code_reads_as_the_kept_profile(self):
        keep = Candidate.objects.create(id='FT-00399', code='FT-00399', name='Cồ Mai Hương', birth_date='2014-04-09', sort_key='m')
        Candidate.objects.create(id='FT-00173', code='FT-00173', name='Cồ Mai Hương', birth_date='2014-04-09',
                                 school='THCS Trương Công Giai', class_name='6A4', sort_key='m2')
        merge_candidates('FT-00399', 'FT-00173')
        ExaminationSheet.objects.create(id='auto-old', name='SCO - IMO', url='https://docs.google.com/spreadsheets/d/old/edit',
                                        session_id=self.old.pk, sheet_tab='SCO - IMO', stage='registration-source',
                                        automation_enabled=True, created_at=timezone.now(), updated_at=timezone.now())
        raw = 'Mã hồ sơ,Họ và tên,Ngày sinh,Email\nFT-00173,Cồ Mai Hương,09/04/2014,huong@example.test\n'
        from .sheet_scheduler import scan_sheet_changes
        response = MagicMock(status_code=200, text=raw, url='https://docs.google.com/spreadsheets/d/old/export')
        with patch('examination.sheet_scheduler.tab_content_fingerprint', return_value='csv:' + hashlib.sha256(raw.encode()).hexdigest()), \
             patch('examination.sync.requests.get', return_value=response):
            scan_sheet_changes()
        self.assertFalse(Candidate.objects.filter(code='FT-00173').exists())
        self.assertEqual(Candidate.objects.filter(name='Cồ Mai Hương').count(), 1)
        keep.refresh_from_db()
        self.assertEqual(keep.email, 'huong@example.test')

    def test_queue_removes_the_merged_codes_row_from_this_years_tab(self):
        keep = Candidate.objects.create(id='FT-00284', code='FT-00284', name='Lê Quang Hiệu', sort_key='h')
        drop = Candidate.objects.create(id='FT-00998', code='FT-00998', name='Lê Quang Hiệu', sort_key='h2')
        fieo = session('fieo-2026-2027', 'FIEO')
        CandidateParticipation.objects.create(candidate=keep, session=fieo)
        CandidateParticipation.objects.create(candidate=drop, session=fieo)
        SessionSheetOutbox.objects.all().delete()
        with patch('examination.session_sheet_queue.destinations') as destinations:
            destinations.return_value.exists.return_value = True
            merge_candidates('FT-00284', 'FT-00998')
        self.assertTrue(SessionSheetOutbox.objects.filter(candidate_id='FT-00998', session_id=fieo.pk).exists())
        sheet = MagicMock(stage='registration-source', pk='s1', sheet_tab='FT - FIEO')
        sheet.name = 'FT - FIEO'
        removed = []
        with patch('examination.session_sheet_queue.destinations', return_value=[sheet]), \
             patch('examination.session_sheet_queue.remove_session_sheet_rows', side_effect=lambda s, codes: removed.extend(codes) or 0), \
             patch('examination.session_sheet_queue.export_session_to_google_sheet', return_value={'exported': 0, 'updated': 0}), \
             patch('examination.room_sheet.refresh_room_sheet_safely'):
            from .session_sheet_queue import drain_session_sheet_queue
            drain_session_sheet_queue()
        self.assertIn('FT-00998', removed)
