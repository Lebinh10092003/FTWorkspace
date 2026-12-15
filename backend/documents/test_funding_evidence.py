import tempfile
import uuid
from io import BytesIO
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from pypdf import PdfReader, PdfWriter

from . import funding_evidence as ev
from .models import FundingEvidence
from .test_funding_signing import BASE, FundingSigningTests as Base, png_bytes


def pdf_pages(n, size=(600, 800)):
    writer = PdfWriter()
    for _ in range(n):
        writer.add_blank_page(*size)
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def real_png():
    from PIL import Image
    out = BytesIO()
    Image.new("RGB", (300, 200), (200, 30, 30)).save(out, "PNG")
    return out.getvalue()


class EvidenceTests(Base):
    # Reuse the fixtures; the inherited signing tests are skipped here.

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        override = override_settings(FUNDING_EVIDENCE_ROOT=self.tmp.name)
        override.enable()
        self.addCleanup(override.disable)

    def ev_url(self, suffix=''):
        return f'{BASE}/{self.draft}/evidence' + suffix

    def upload(self, client=None, name='a.pdf', data=None, expect=201):
        data = data if data is not None else pdf_pages(3)
        res = (client or self.staff_c).post(self.ev_url(), {'file': SimpleUploadedFile(name, data)}, format='multipart')
        self.assertEqual(res.status_code, expect, getattr(res, 'data', None))
        return res

    def test_upload_pdf_defaults_to_all_pages(self):
        row = self.upload().data
        self.assertEqual(row['pageCount'], 3)
        self.assertEqual([s['page'] for s in row['selection']], [1, 2, 3])

    def test_upload_image_becomes_one_pdf_page(self):
        row = self.upload(name='anh.png', data=real_png()).data
        self.assertEqual(row['kind'], 'image')
        self.assertEqual(row['pageCount'], 1)

    def test_rejects_wrong_bytes_and_unknown_type(self):
        self.upload(name='x.pdf', data=b'MZ not a pdf', expect=400)
        self.upload(name='x.exe', data=b'MZ....', expect=400)
        self.assertEqual(FundingEvidence.objects.count(), 0)

    def test_office_goes_through_converter(self):
        with mock.patch('documents.funding_archive.convert_office_to_pdf', return_value=pdf_pages(2)) as conv:
            row = self.upload(name='bao-gia.docx', data=b'PK\x03\x04zzzz').data
        self.assertEqual(conv.call_count, 1)
        self.assertEqual(row['pageCount'], 2)

    def test_conversion_failure_is_reported_not_stored(self):
        with mock.patch('documents.funding_archive.convert_office_to_pdf', side_effect=RuntimeError('boom')):
            res = self.upload(name='a.docx', data=b'PK\x03\x04zz', expect=400)
        self.assertIn('PDF', res.data['error'])
        self.assertEqual(FundingEvidence.objects.count(), 0)

    def test_limit_of_files(self):
        with mock.patch.object(ev, 'MAX_FILES', 2):
            self.upload(); self.upload(); self.upload(expect=400)

    def test_save_selection_validates(self):
        row = self.upload().data
        url = self.ev_url(f"/{row['id']}")
        ok = self.staff_c.patch(url, {'selection': [{'page': 2, 'rect': [0.1, 0.2, 0.9, 0.5]}]}, format='json')
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.data['selection'], [{'page': 2, 'rect': [0.1, 0.2, 0.9, 0.5]}])
        for bad in ([{'page': 9, 'rect': None}], [{'page': 1, 'rect': [0, 0, 0.001, 0.001]}], 'x'):
            self.assertEqual(self.staff_c.patch(url, {'selection': bad}, format='json').status_code, 400)

    def test_combined_pdf_has_selected_pages_only(self):
        row = self.upload().data
        self.staff_c.patch(self.ev_url(f"/{row['id']}"),
                           {'selection': [{'page': 1, 'rect': None}, {'page': 3, 'rect': [0, 0, 0.5, 0.5]}]}, format='json')
        res = self.staff_c.get(self.ev_url('/combined'))
        self.assertEqual(res.status_code, 200)
        pages = PdfReader(BytesIO(res.content)).pages
        self.assertEqual(len(pages), 2)
        self.assertLess(float(pages[1].mediabox.width), float(pages[0].mediabox.width) + 1)

    def test_raw_download_is_untouched(self):
        data = pdf_pages(3)
        row = self.upload(data=data).data
        res = self.staff_c.get(self.ev_url(f"/{row['id']}/raw"))
        self.assertEqual(b''.join(res.streaming_content), data)

    def test_other_users_cannot_see_draft_evidence(self):
        row = self.upload().data
        self.assertIn(self.other_c.get(self.ev_url(f"/{row['id']}/raw")).status_code, (403, 404))
        self.assertEqual(self.other_c.post(self.ev_url(), {'file': SimpleUploadedFile('a.pdf', pdf_pages(1))}, format='multipart').status_code, 403)

    def test_after_submit_signers_can_add_and_see(self):
        row = self.upload().data
        self.assertEqual(self.submit().status_code, 200)
        # owner is locked out of editing? no: the sender may still manage own files while it is open
        added = self.upload(client=self.head_c, name='b.pdf', data=pdf_pages(1)).data
        listing = self.acc_c.get(self.ev_url()).data
        self.assertEqual({r['id'] for r in listing['results']}, {row['id'], added['id']})
        self.assertEqual(self.acc_c.get(self.ev_url(f"/{row['id']}/raw")).status_code, 200)
        # head cannot edit the staff member's file
        res = self.head_c.patch(self.ev_url(f"/{row['id']}"), {'selection': []}, format='json')
        self.assertEqual(res.status_code, 403)
        self.assertEqual(self.other_c.get(self.ev_url()).status_code, 403)

    def test_locked_after_done(self):
        row = self.upload().data
        self.finish()
        self.upload(client=self.acc_c, expect=403)
        self.assertEqual(self.staff_c.delete(self.ev_url(f"/{row['id']}")).status_code, 403)
        self.assertEqual(self.staff_c.get(self.ev_url(f"/{row['id']}/raw")).status_code, 200)

    def test_archive_appends_evidence_pages(self):
        self.upload()
        self.finish()
        captured = {}

        def fake_save(**kwargs):
            captured.update(kwargs)
            return 'fid', 'https://drive/x'
        with mock.patch('documents.views.save_proposal', side_effect=fake_save):
            res = self.acc_c.post(f'{BASE}/drive', {'draftId': self.draft}, format='json')
        self.assertEqual(res.status_code, 200, res.data)
        self.assertEqual(len(PdfReader(BytesIO(captured['extra_pdf'])).pages), 3)

    def test_delete_draft_removes_files(self):
        row = self.upload().data
        path = ev.abs_path(FundingEvidence.objects.get(pk=row['id']).raw_path)
        self.assertTrue(path.exists())
        self.submit()  # creates the record
        self.staff_c.post(self.url('revoke'))
        self.assertEqual(self.staff_c.delete(self.url('delete')).status_code, 200)
        self.assertFalse(path.exists())
        self.assertEqual(FundingEvidence.objects.count(), 0)

    def test_crop_scales_up_small_area(self):
        path = f'{self.tmp.name}/s.pdf'
        open(path, 'wb').write(pdf_pages(1))
        out = ev.build_evidence_pdf([(path, [{'page': 1, 'rect': [0, 0, 0.25, 0.1]}])])
        page = PdfReader(BytesIO(out)).pages[0]
        self.assertGreater(float(page.mediabox.width), 150)
