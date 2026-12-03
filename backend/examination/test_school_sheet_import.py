import io
from unittest.mock import patch

import openpyxl
from django.core.cache import caches
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from authentication.models import UserProfile
from .models import ExamSession, ExaminationSheet, SchoolRegistration
from .school_import import inspect_workbook, read_workbook, read_workbook_detail
from .school_import import partner_rows

HEADER = ['STT', 'Họ và tên\nthí sinh (*)', 'Ngày sinh (*)\n(dd/mm/yyyy)', 'CCCD/Hộ chiếu/\nSố định danh', 'Lớp (*)', 'Cuộc thi (*)\n(chọn danh sách)', 'Lệ phí\n(đồng)', 'Họ tên phụ huynh/\nngười giám hộ (*)', 'Điện thoại (*)\n(nhận Zalo/SMS)', 'Email (*)\n(nhận tài khoản/kết quả)', 'Ghi chú']


def pupil(index, name, identity, contest='TESTA'):
    return [index, name, '12/07/2015', identity, 'Lớp 6', contest, 250000, 'Phụ huynh ' + name, '09' + identity[-8:], f'p{identity}@example.test', '']


def add_tab(workbook, title, school=None, header=HEADER, rows=()):
    sheet = workbook.create_sheet(title)
    if school:
        sheet.append(['BAN TỔ CHỨC CUỘC THI'])
        sheet.append(['I. THÔNG TIN TRƯỜNG HỌC / TỔ CHỨC ĐĂNG KÝ'])
        sheet.append(['Tên trường / đơn vị (*):', None, school, None, None, None, 'Người phụ trách', 'Cô ' + school])
        sheet.append(['Email nhận thông tin (*):', None, f'{len(school)}@school.test', None, None, None, 'Số điện thoại (*)', '0965092681'])
        sheet.append([])
        # The summary block of the template must not be taken for the pupil table.
        sheet.append(['STT', 'Tên Cuộc Thi', None, None, 'Giai Đoạn Đăng Ký', None, 'Đơn giá (đồng)', 'Số Lượng Đăng Ký', None, 'Thành Tiền (VNĐ)'])
        sheet.append([1, 'Olympic Toán Quốc tế FIMO', None, None, 'Vòng loại Quốc gia', None, '250.000', 2, None, '500.000 VNĐ'])
        sheet.append([])
    if header:
        sheet.append(header)
    for row in rows:
        sheet.append(row)
    return sheet


def save(workbook):
    if 'Sheet' in workbook.sheetnames and len(workbook.sheetnames) > 1:
        del workbook['Sheet']
    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue()


class WorkbookReadingTests(TestCase):
    def test_contest_header_and_template_positions(self):
        workbook = openpyxl.Workbook()
        header = HEADER[:]
        header[8] = 'Liên lạc'  # renamed by the school, still in column I
        add_tab(workbook, 'THCS Ba Đình', header=header, rows=[pupil(1, 'Đào Anh Tuyết', '001314018226')])
        detail = read_workbook_detail(save(workbook))
        record = detail['records'][0]
        self.assertEqual(record['contests'], 'TESTA')
        self.assertEqual(record['phone'], '0914018226')
        self.assertTrue(any('theo vị trí mẫu' in note for note in detail['notes']))

    def test_template_positions_are_not_guessed_without_stt_column(self):
        workbook = openpyxl.Workbook()
        add_tab(workbook, 'Khác', header=['Họ và tên thí sinh', 'Ngày sinh', 'Lớp', 'Cuộc thi đăng ký', 'Liên lạc'], rows=[['Đào Anh Tuyết', '12/07/2015', '6A', 'TESTA', '0901234567']])
        detail = read_workbook_detail(save(workbook))
        self.assertNotIn('phone', detail['records'][0])
        self.assertEqual(detail['notes'], [])

    def test_metadata_stays_in_its_tab(self):
        workbook = openpyxl.Workbook()
        add_tab(workbook, 'A', school='Trường A', rows=[pupil(1, 'Nguyễn Minh An', '001215012345')])
        add_tab(workbook, 'B', school='Trường B', rows=[pupil(1, 'Trần Minh Bình', '002214012345')])
        add_tab(workbook, 'C', rows=[pupil(1, 'Lê Minh Châu', '003214012345')])
        content = save(workbook)
        self.assertEqual(read_workbook(content, 'B')[1]['school'], 'Trường B')
        self.assertEqual(read_workbook(content, 'A')[1]['school'], 'Trường A')
        self.assertNotIn('school', read_workbook(content, 'C')[1])

    def test_info_only_tab_still_completes_a_single_school_file(self):
        workbook = openpyxl.Workbook()
        info = workbook.create_sheet('Thông tin trường')
        info.append(['Tên trường / đơn vị (*):', None, 'Trường A'])
        add_tab(workbook, 'Đăng ký tham dự', rows=[pupil(1, 'Nguyễn Minh An', '001215012345')])
        self.assertEqual(read_workbook(save(workbook))[1]['school'], 'Trường A')

    def test_inspect_reports_unreadable_tab(self):
        workbook = openpyxl.Workbook()
        add_tab(workbook, 'A', school='Trường A', rows=[pupil(1, 'Nguyễn Minh An', '001215012345')])
        add_tab(workbook, 'Tổng hợp', header=['Trường', 'Số lượng'], rows=[['A', 1]])
        add_tab(workbook, 'Trống', header=None)
        tabs = {tab['name']: tab for tab in inspect_workbook(save(workbook))}
        self.assertTrue(tabs['A']['ok'])
        self.assertEqual(tabs['A']['rows'], 1)
        self.assertEqual(tabs['A']['school'], 'Trường A')
        self.assertFalse(tabs['Tổng hợp']['ok'])
        self.assertIn('Không tìm thấy dòng tiêu đề', tabs['Tổng hợp']['error'])
        self.assertFalse(tabs['Trống']['ok'])

    def test_digest_ignores_other_tabs(self):
        first, second = openpyxl.Workbook(), openpyxl.Workbook()
        add_tab(first, 'A', school='Trường A', rows=[pupil(1, 'Nguyễn Minh An', '001215012345')])
        add_tab(second, 'A', school='Trường A', rows=[pupil(1, 'Nguyễn Minh An', '001215012345')])
        add_tab(second, 'B', school='Trường B', rows=[pupil(1, 'Trần Minh Bình', '002214012345')])
        self.assertEqual(read_workbook_detail(save(first), 'A')['digest'], read_workbook_detail(save(second), 'A')['digest'])


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}, 'school_sheet': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'school-sheet-tests'}})
class SheetImportEndpointTests(TestCase):
    URL = 'https://docs.google.com/spreadsheets/d/1rFiNnpSpGhbt_Cmu-qMGOIh_fLvdE2rebil7cZfRh3w/edit#gid=0'

    def setUp(self):
        caches['school_sheet'].clear()
        self.client = APIClient()
        self.client.force_authenticate(UserProfile.objects.create(email='sheet-import@example.test', role='EMPLOYEE', access_modules=['examination']))
        ExamSession.objects.create(id='TESTA-2026', competition_id='TESTA', code='TESTA', name='TESTA', parent='TESTA', organizer='Test', time='2026–2027', sort_key='TESTA',
            rounds=[{'id': 'round-1', 'name': 'Vòng 1', 'date': '2026-10-25'}])
        ExaminationSheet.objects.create(id='sheet-TESTA', name='TESTA', session_id='TESTA-2026', url='https://docs.google.com/spreadsheets/d/test', sheet_tab='TESTA', stage='session-output', created_at=timezone.now(), updated_at=timezone.now())
        workbook = openpyxl.Workbook()
        add_tab(workbook, 'THCS A', school='Trường A', rows=[pupil(1, 'Nguyễn Minh An', '001215012345'), pupil(2, 'Phạm Minh Đức', '001215012399')])
        add_tab(workbook, 'THCS B', school='Trường B', rows=[pupil(1, 'Trần Minh Bình', '002214012345')])
        add_tab(workbook, 'Ghi chú', header=['Nội dung'], rows=[['Không phải danh sách']])
        self.content = save(workbook)
        patcher = patch('examination.school_sheet_import.download_spreadsheet', side_effect=lambda spreadsheet_id: ('Danh sách đợt 2', self.content))
        self.download = patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, payload):
        return self.client.post('/api/examination/import/school-sheet', payload, format='json')

    def import_tab(self, tab):
        options = {'url': self.URL, 'sheet': tab, 'academicYear': '2026-2027'}
        preview = self.post(options | {'action': 'preview'})
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual(preview.data['sheet'], tab)
        self.assertTrue(preview.data['canCommit'], preview.data['issues'])
        with patch('examination.partner_contact_sync.launch_partner_contact_sync'):
            result = self.post(options | {'action': 'commit', 'previewToken': preview.data['previewToken']})
        self.assertEqual(result.status_code, 201, result.data)
        return preview, result

    def test_sheet_import_lists_tabs_and_imports_each_school(self):
        listing = self.post({'action': 'tabs', 'url': self.URL})
        self.assertEqual(listing.status_code, 200, listing.data)
        self.assertEqual(listing.data['title'], 'Danh sách đợt 2')
        tabs = {tab['name']: tab for tab in listing.data['tabs']}
        self.assertEqual([tabs['THCS A']['ok'], tabs['THCS B']['ok'], tabs['Ghi chú']['ok']], [True, True, False])
        self.assertEqual(tabs['THCS A']['school'], 'Trường A')
        preview_a, result_a = self.import_tab('THCS A')
        self.assertEqual(preview_a.data['partner']['school'], 'Trường A')
        self.assertEqual(result_a.data['summary']['newCandidates'], 2)
        # The first school changed the candidate list; the second is checked again and still imports.
        preview_b, _ = self.import_tab('THCS B')
        self.assertEqual(preview_b.data['partner']['school'], 'Trường B')
        self.assertEqual(sorted(p['school'] for p in partner_rows()), ['Trường A', 'Trường B'])
        self.assertEqual(SchoolRegistration.objects.count(), 2)

    def test_same_name_and_identity_is_the_same_pupil_and_school_values_win(self):
        from .models import Candidate
        # The old profile read the birth date month-first and holds an older phone.
        old = Candidate.objects.create(id='FT-00830', code='FT-00830', name='Nguyễn Minh An', birth_date='2015-12-07', identity='001215012345', phone='0911111111', email='old@example.test', sort_key='a')
        options = {'url': self.URL, 'sheet': 'THCS A', 'academicYear': '2026-2027'}
        preview = self.post(options | {'action': 'preview'})
        row = next(r for r in preview.data['rows'] if r['name'] == 'Nguyễn Minh An')
        self.assertFalse(row['needsDecision'])
        self.assertEqual(row['resolvedCode'], 'FT-00830')
        self.assertTrue(preview.data['canCommit'], preview.data['issues'])
        with patch('examination.partner_contact_sync.launch_partner_contact_sync'):
            self.assertEqual(self.post(options | {'action': 'commit', 'previewToken': preview.data['previewToken']}).status_code, 201)
        old.refresh_from_db()
        self.assertEqual(old.birth_date, '2015-07-12')
        self.assertEqual(old.phone, '0915012345')
        self.assertEqual(Candidate.objects.filter(identity='001215012345').count(), 1)

    def test_shared_contact_with_another_identity_still_asks(self):
        from .models import Candidate
        Candidate.objects.create(id='FT-1', code='FT-1', name='Nguyễn Minh An', birth_date='2015-12-07', identity='001215099999', phone='0915012345', sort_key='a')
        preview = self.post({'url': self.URL, 'sheet': 'THCS A', 'academicYear': '2026-2027', 'action': 'preview'})
        row = next(r for r in preview.data['rows'] if r['name'] == 'Nguyễn Minh An')
        self.assertTrue(row['needsDecision'])

    def test_tab_without_school_block_finds_its_partner_by_tab_name(self):
        from authentication.models import SystemConfig
        SystemConfig.objects.create(key='examination_partners', data={'partners': [
            {'id': 'p-phu-la', 'school': 'Trường THCS Phú La', 'province': 'Hà Nội', 'representative': 'Thầy Hiếu', 'phone': '0912345678', 'email': 'phula@school.test'}]})
        workbook = openpyxl.Workbook()
        add_tab(workbook, 'THCS Phú La', rows=[pupil(1, 'Nguyễn Gia Bảo', '003321500038')])
        self.content = save(workbook)
        preview = self.post({'url': self.URL, 'sheet': 'THCS Phú La', 'academicYear': '2026-2027', 'action': 'preview'})
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertFalse(preview.data['newPartner'])
        self.assertEqual(preview.data['partner']['id'], 'p-phu-la')
        self.assertTrue(preview.data['canCommit'], preview.data['issues'])

    def test_tab_without_school_block_names_a_new_school_after_the_tab(self):
        workbook = openpyxl.Workbook()
        add_tab(workbook, 'THCS Mới', rows=[pupil(1, 'Nguyễn Gia Bảo', '003321500038')])
        self.content = save(workbook)
        preview = self.post({'url': self.URL, 'sheet': 'THCS Mới', 'academicYear': '2026-2027', 'action': 'preview'})
        self.assertTrue(preview.data['newPartner'])
        self.assertEqual(preview.data['partner']['school'], 'THCS Mới')
        self.assertFalse(any(issue['message'] == 'Cần nhập tên trường.' for issue in preview.data['issues']))

    def test_commit_is_rejected_when_the_tab_changed_after_preview(self):
        options = {'url': self.URL, 'sheet': 'THCS B', 'academicYear': '2026-2027'}
        preview = self.post(options | {'action': 'preview'})
        workbook = openpyxl.load_workbook(io.BytesIO(self.content))
        workbook['THCS B'].append(pupil(2, 'Hoàng Minh Em', '002214012399'))
        self.content = save(workbook)
        result = self.post(options | {'action': 'commit', 'previewToken': preview.data['previewToken']})
        self.assertEqual(result.status_code, 409, result.data)

    def test_invalid_link_is_rejected(self):
        response = self.post({'action': 'tabs', 'url': 'không phải link'})
        self.assertEqual(response.status_code, 400)
        self.assertIn('link', response.data['error'].lower())


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}, 'school_sheet': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'school-sheet-tests'}})
class SchoolImportSessionAndBatchTests(TestCase):
    """Danh sách trường cho kỳ nhiều đợt: chọn kỳ theo năm học, chọn đợt cho cả danh sách."""

    def setUp(self):
        caches['school_sheet'].clear()
        self.client = APIClient()
        self.client.force_authenticate(UserProfile.objects.create(email='batch-import@example.test', role='EMPLOYEE', access_modules=['examination']))
        # Seed migrations hold the real FIEO seasons; isolate this fixture.
        ExamSession.objects.filter(code='FIEO').delete()
        rounds = [{'id': 'qualifying', 'name': 'Vòng loại', 'date': '', 'slots': [
            {'id': 'b1', 'date': '2026-10-18'}, {'id': 'b2', 'date': '2026-12-13'}, {'id': 'b3', 'date': '2027-03-07'}]}]
        self.session = ExamSession.objects.create(id='FIEO-2026', competition_id='FIEO', code='FIEO', name='Năm học 2026-2027', parent='FIEO', organizer='Test', time='2026–2027', sort_key='FIEO', rounds=rounds)
        ExamSession.objects.create(id='FIEO-OLD', competition_id='FIEO', code='FIEO', name='FermatTech International English Olympiad', parent='FIEO', organizer='Test', time='', sort_key='FIEO0', rounds=[{'id': 'r1', 'name': 'Vòng 1'}])
        workbook = openpyxl.Workbook()
        add_tab(workbook, 'THCS B', school='Trường B', rows=[pupil(i, f'Học Sinh Số{chr(64 + i)}', f'00221401234{i}', 'FIEO') for i in range(1, 7)])
        self.content = save(workbook)
        patcher = patch('examination.school_sheet_import.download_spreadsheet', side_effect=lambda spreadsheet_id: ('Đợt 2', self.content))
        patcher.start()
        self.addCleanup(patcher.stop)

    def post(self, payload):
        return self.client.post('/api/examination/import/school-sheet', {'url': SheetImportEndpointTests.URL, 'sheet': 'THCS B'} | payload, format='json')

    def test_contest_matching_two_sessions_is_one_list_error_and_drops_no_row(self):
        preview = self.post({'action': 'preview'})
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertFalse(preview.data['canCommit'])
        self.assertEqual(preview.data['skippedRows'], [])
        errors = [i for i in preview.data['issues'] if i['level'] == 'error']
        self.assertEqual(len(errors), 1)
        self.assertIsNone(errors[0]['row'])
        self.assertIn('FIEO khớp 2 kỳ', errors[0]['message'])
        chosen = self.post({'action': 'preview', 'academicYear': '2026-2027'})
        self.assertTrue(chosen.data['canCommit'], chosen.data['issues'])
        self.assertEqual(chosen.data['summary']['registrations'], 6)

    def test_chosen_batch_is_added_to_every_registration(self):
        from .models import Candidate, CandidateParticipation, RoundResult
        # A pupil who sat batch 1 keeps it and gets batch 2 as well.
        candidate = Candidate.objects.create(id='FT-1', code='FT-1', name='Học Sinh SốA', birth_date='2015-07-12', identity='002214012341', phone='0914012341', email='p002214012341@example.test', sort_key='a')
        participation = CandidateParticipation.objects.create(candidate=candidate, session=self.session)
        RoundResult.objects.create(participation=participation, round_id='qualifying', round_name='Vòng loại', occurrence_id='b1', exam_date='2026-10-18', score='42')
        options = {'academicYear': '2026-2027', 'batch': 2}
        preview = self.post({'action': 'preview'} | options)
        self.assertEqual([o['number'] for o in preview.data['batchOptions']], [1, 2, 3])
        self.assertIn('FIEO 13/12/2026', preview.data['batchOptions'][1]['label'])
        self.assertEqual(preview.data['groups'][0]['batch']['date'], '2026-12-13')
        self.assertEqual((preview.data['groups'][0]['batch']['adding'], preview.data['groups'][0]['batch']['existing']), (6, 0))
        self.assertEqual(preview.data['summary']['batchAdditions'], 6)
        with patch('examination.partner_contact_sync.launch_partner_contact_sync'):
            result = self.post({'action': 'commit', 'previewToken': preview.data['previewToken']} | options)
        self.assertEqual(result.status_code, 201, result.data)
        self.assertEqual(result.data['report'][0]['batchAdded'], 6)
        batch_two = RoundResult.objects.filter(participation__session=self.session, exam_date='2026-12-13')
        self.assertEqual(batch_two.count(), 6)
        self.assertEqual(set(batch_two.values_list('occurrence_id', flat=True)), {'b2'})
        self.assertTrue(RoundResult.objects.filter(participation=participation, exam_date='2026-10-18', score='42').exists())
        self.assertFalse(batch_two.exclude(exam_room=None).exists())
        self.assertEqual(set(batch_two.values_list('link', flat=True)), {''})
        # Imported again: every pupil already has batch 2, nothing more to add.
        again = self.post({'action': 'preview'} | options)
        self.assertEqual((again.data['groups'][0]['batch']['adding'], again.data['groups'][0]['batch']['existing']), (0, 6))

    def test_no_batch_chosen_leaves_batches_to_examination_staff(self):
        from .models import RoundResult
        options = {'academicYear': '2026-2027'}
        preview = self.post({'action': 'preview'} | options)
        self.assertIsNone(preview.data['groups'][0]['batch'])
        with patch('examination.partner_contact_sync.launch_partner_contact_sync'):
            self.post({'action': 'commit', 'previewToken': preview.data['previewToken']} | options)
        self.assertFalse(RoundResult.objects.exclude(exam_date='').exists())


@override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}, 'school_sheet': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'school-sheet-reimport'}})
class SchoolListReimportTests(TestCase):
    """Danh sách trường được cập nhật rồi nhập lại (chốt 01/12/2026)."""

    def setUp(self):
        caches['school_sheet'].clear()
        self.client = APIClient()
        self.client.force_authenticate(UserProfile.objects.create(email='reimport@example.test', role='EMPLOYEE', access_modules=['examination']))
        ExamSession.objects.filter(code__in=['FIMO', 'FIEO']).delete()
        for code in ('FIMO', 'FIEO'):
            ExamSession.objects.create(id=f'{code}-2026', competition_id=code, code=code, name='Năm học 2026-2027', parent=code, organizer='Test', time='2026–2027', sort_key=code,
                                       rounds=[{'id': 'qualifying', 'name': 'Vòng loại', 'fee': 250000, 'slots': []}])
        self.rows = [pupil(1, 'Nguyễn Minh An', '001215012345', 'FIMO'), pupil(2, 'Trần Minh Bình', '002214012345', 'FIEO'),
                     pupil(3, 'Lê Minh Châu', '003214012345', 'FIMO & FIEO')]
        self.rows[2][6] = 500000
        self.content = self.sheet(self.rows)
        patcher = patch('examination.school_sheet_import.download_spreadsheet', side_effect=lambda spreadsheet_id: ('Đợt 2', self.content))
        patcher.start()
        self.addCleanup(patcher.stop)

    def sheet(self, rows):
        workbook = openpyxl.Workbook()
        add_tab(workbook, 'THCS A', school='Trường A', rows=rows)
        return save(workbook)

    def options(self, **extra):
        return {'url': SheetImportEndpointTests.URL, 'sheet': 'THCS A', 'academicYear': '2026-2027'} | extra

    def run_import(self):
        # As on the web: "Đọc Sheet" reads the current Sheet, then each school is checked.
        self.assertEqual(self.client.post('/api/examination/import/school-sheet', {'url': SheetImportEndpointTests.URL, 'action': 'tabs'}, format='json').status_code, 200)
        preview = self.client.post('/api/examination/import/school-sheet', self.options(action='preview'), format='json')
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertTrue(preview.data['canCommit'], preview.data['issues'])
        with patch('examination.partner_contact_sync.launch_partner_contact_sync'):
            result = self.client.post('/api/examination/import/school-sheet', self.options(action='commit', previewToken=preview.data['previewToken']), format='json')
        self.assertEqual(result.status_code, 201, result.data)
        return preview, result

    def bills(self):
        from .models import ExaminationBillingRecord
        return {(b.school_registration.session.code, b.school_registration.sequence): (b.amount, b.school_registration.participations.count())
                for b in ExaminationBillingRecord.objects.filter(school_registration__isnull=False).select_related('school_registration__session')}

    def test_broken_fee_cells_use_the_session_fee_and_drop_nobody(self):
        for row in self.rows:
            row[6] = '#REF!'
        self.content = self.sheet(self.rows)
        preview, _ = self.run_import()
        self.assertEqual(preview.data['skippedRows'], [])
        self.assertEqual(preview.data['summary']['registrations'], 4)
        self.assertEqual(self.bills(), {('FIMO', 1): (500000, 2), ('FIEO', 1): (500000, 2)})

    def test_reimport_adds_only_new_pupils_and_grows_an_unprocessed_bill(self):
        self.run_import()
        self.content = self.sheet(self.rows + [pupil(4, 'Phạm Minh Dũng', '004215098765', 'FIMO')])
        preview, result = self.run_import()
        self.assertEqual(preview.data['skippedRows'], [], [i for i in preview.data['issues'] if i['level'] == 'error'])
        self.assertEqual(result.data['summary']['newCandidates'], 1)
        self.assertEqual(result.data['summary']['newRegistrations'], 1)
        self.assertEqual(result.data['summary']['existingRegistrations'], 4)
        self.assertEqual(self.bills(), {('FIMO', 1): (750000, 3), ('FIEO', 1): (500000, 2)})

    def test_processed_bill_keeps_its_pupils_and_new_ones_open_a_new_request(self):
        from .models import ExaminationBillingRecord
        self.run_import()
        bill = ExaminationBillingRecord.objects.get(school_registration__session__code='FIMO')
        bill.transfer_status = 'confirmed'
        bill.save()
        self.content = self.sheet(self.rows + [pupil(4, 'Phạm Minh Dũng', '004215098765', 'FIMO')])
        preview, _ = self.run_import()
        self.assertTrue(any('yêu cầu đối soát mới' in issue['message'] for issue in preview.data['issues']))
        self.assertEqual(self.bills(), {('FIMO', 1): (500000, 2), ('FIMO', 2): (250000, 1), ('FIEO', 1): (500000, 2)})
        # Importing the same list again adds nothing anywhere.
        self.run_import()
        self.assertEqual(self.bills(), {('FIMO', 1): (500000, 2), ('FIMO', 2): (250000, 1), ('FIEO', 1): (500000, 2)})

    def test_changed_contact_is_previewed_then_written(self):
        from .models import Candidate
        self.run_import()
        pupil_row = next(r for r in self.rows if r[1] == 'Trần Minh Bình')
        candidate = Candidate.objects.get(identity='002214012345')
        candidate.phone, candidate.email, candidate.parent = '0911111111', 'old@example.test', ''
        candidate.save()
        # The school sends a new phone and email, and now gives the parent's name.
        pupil_row[7], pupil_row[8], pupil_row[9] = 'Trần Văn Ba', '0988777666', 'new@example.test'
        self.content = self.sheet(self.rows)
        self.client.post('/api/examination/import/school-sheet', {'url': SheetImportEndpointTests.URL, 'action': 'tabs'}, format='json')
        preview = self.client.post('/api/examination/import/school-sheet', self.options(action='preview'), format='json').data
        row = next(r for r in preview['rows'] if r['name'] == 'Trần Minh Bình')
        changes = {c['field']: (c['old'], c['new']) for c in row['changes']}
        self.assertEqual(changes['phone'], ('0911111111', '0988777666'))
        self.assertEqual(changes['email'], ('old@example.test', 'new@example.test'))
        self.assertEqual(changes['parent'], ('', 'Trần Văn Ba'))
        unchanged = next(r for r in preview['rows'] if r['name'] == 'Nguyễn Minh An')
        self.assertEqual(unchanged['changes'], [])
        self.run_import()
        candidate.refresh_from_db()
        self.assertEqual((candidate.phone, candidate.email, candidate.parent), ('0988777666', 'new@example.test', 'Trần Văn Ba'))

    def test_sibling_sharing_parent_contact_can_be_a_new_profile(self):
        from .models import Candidate
        Candidate.objects.create(id='FT-00461', code='FT-00461', name='Nguyễn Thùy Lâm', birth_date='2014-01-26', phone='0947042552', email='ngoclan87@example.test', sort_key='a')
        rows = [[2, 'Nguyễn Minh Hạnh', '23/12/2015', '', '6A', 'FIMO', 250000, '', '0947042552', 'ngoclan87@example.test', ''],
                [18, 'Nguyễn Thùy Lâm', '26/01/2014', '', '7A', 'FIEO', 250000, '', '0947042552', 'ngoclan87@example.test', '']]
        self.content = self.sheet(rows)
        # Sharing the parent's email/phone is allowed in a school list: another
        # name is another pupil, no question asked (chốt 01/12/2026).
        preview = self.client.post('/api/examination/import/school-sheet', self.options(action='preview'), format='json').data
        self.assertTrue(preview['canCommit'], preview['issues'])
        self.assertEqual(preview['skippedRows'], [])
        hanh = next(r for r in preview['rows'] if r['name'] == 'Nguyễn Minh Hạnh')
        self.assertFalse(hanh['needsDecision'])
        self.assertEqual(hanh['matches'], [])
        lam = next(r for r in preview['rows'] if r['name'] == 'Nguyễn Thùy Lâm')
        self.assertEqual(lam['resolvedCode'], 'FT-00461')

