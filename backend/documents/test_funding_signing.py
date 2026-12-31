import base64
import struct
import uuid
import zlib
from io import BytesIO
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from docx import Document
from rest_framework.test import APIClient

from authentication.models import UserProfile, UserSignature, WorkspaceNotification
from .models import FundingProposalRecord

BASE = '/api/documents/funding-proposal'


def png_bytes():
    def chunk(kind, data):
        body = kind + data
        return struct.pack('>I', len(data)) + body + struct.pack('>I', zlib.crc32(body) & 0xffffffff)
    raw = b'\x00' + b'\xff\x00\x00\xff' * 4
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', 4, 1, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


@override_settings(FUNDING_ACCOUNTANT_EMAILS=['ketoan@example.test'])
class FundingSigningTests(TestCase):
    def make_user(self, email, name, manager=None, signature=True):
        user = get_user_model().objects.create_user(username=email, email=email)
        profile = UserProfile.objects.create(email=email, name=name, role='EMPLOYEE', manager=manager)
        if signature:
            UserSignature.objects.create(user=profile, image_png=png_bytes())
        client = APIClient()
        client.force_authenticate(user)
        return profile, client

    def setUp(self):
        self.boss, self.boss_c = self.make_user('boss@example.test', 'Sếp Tổng')
        self.head, self.head_c = self.make_user('head@example.test', 'Trưởng Ban', manager=self.boss)
        self.staff, self.staff_c = self.make_user('staff@example.test', 'Nhân Viên', manager=self.head)
        self.acc, self.acc_c = self.make_user('ketoan@example.test', 'Kế Toán')
        self.other, self.other_c = self.make_user('other@example.test', 'Người Lạ')
        self.draft = str(uuid.uuid4())
        self.payload = {'proposer': 'Nhân Viên', 'project': 'Dự án A', 'purpose': 'Mua sắm', 'items': []}

    def url(self, action=''):
        return f'{BASE}/{self.draft}' + (f'/{action}' if action else '')

    def submit(self, client=None, payload=None):
        return (client or self.staff_c).post(self.url('submit'), payload or self.payload, format='json')

    def record(self):
        return FundingProposalRecord.objects.get(draft_id=self.draft)

    def finish(self):
        self.assertEqual(self.submit().status_code, 200)
        self.assertEqual(self.head_c.post(self.url('sign')).status_code, 200)
        return self.acc_c.post(self.url('sign'))

    def test_full_flow_with_notifications(self):
        response = self.submit()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'wait_manager')
        self.assertTrue(response.data['locked'])
        self.assertEqual(WorkspaceNotification.objects.get().target_emails, ['head@example.test'])
        self.assertEqual(self.head_c.post(self.url('sign')).data['status'], 'wait_accountant')
        self.assertTrue(WorkspaceNotification.objects.filter(target_emails=['ketoan@example.test']).exists())
        done = self.acc_c.post(self.url('sign'))
        self.assertEqual(done.data['status'], 'done')
        self.assertTrue(WorkspaceNotification.objects.filter(target_emails=['staff@example.test']).exists())
        self.assertEqual([s['step'] for s in self.record().signatures], [1, 2, 3])

    def test_head_without_manager_signs_both_boxes(self):
        response = self.submit(self.boss_c, {**self.payload, 'proposer': 'Sếp Tổng'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'wait_accountant')
        record = self.record()
        self.assertEqual([s['step'] for s in record.signatures], [1, 2])
        self.assertEqual({s['email'] for s in record.signatures}, {'boss@example.test'})
        self.assertEqual(WorkspaceNotification.objects.get().target_emails, ['ketoan@example.test'])

    def test_missing_signature_blocks_submit_and_sign(self):
        UserSignature.objects.filter(user=self.staff).delete()
        response = self.submit()
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['code'], 'signature_required')
        self.assertFalse(FundingProposalRecord.objects.exists())
        UserSignature.objects.create(user=self.staff, image_png=png_bytes())
        self.submit()
        UserSignature.objects.filter(user=self.head).delete()
        response = self.head_c.post(self.url('sign'))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.data['code'], 'signature_required')
        self.assertEqual(self.record().status, 'wait_manager')

    def test_wrong_signer_is_forbidden(self):
        self.submit()
        for client in (self.staff_c, self.acc_c, self.other_c, self.boss_c):
            response = client.post(self.url('sign'))
            self.assertIn(response.status_code, (400, 403))
        self.assertEqual(self.other_c.post(self.url('sign')).status_code, 403)
        self.assertEqual(self.acc_c.post(self.url('sign')).status_code, 403)  # not yet accountant's turn
        self.assertEqual(self.record().status, 'wait_manager')
        self.head_c.post(self.url('sign'))
        self.assertEqual(self.head_c.post(self.url('sign')).status_code, 400)
        self.assertEqual(self.other_c.post(self.url('sign')).status_code, 403)  # not an accountant
        self.assertEqual(self.record().status, 'wait_accountant')

    def test_double_sign_is_rejected(self):
        self.submit()
        self.assertEqual(self.head_c.post(self.url('sign')).status_code, 200)
        self.assertEqual(self.head_c.post(self.url('sign')).status_code, 400)
        self.assertEqual(self.acc_c.post(self.url('sign')).status_code, 200)
        self.assertEqual(self.acc_c.post(self.url('sign')).status_code, 400)
        self.assertEqual(len(self.record().signatures), 3)

    def test_non_accountant_cannot_complete_step_three(self):
        self.submit()
        self.head_c.post(self.url('sign'))
        self.assertEqual(self.head_c.post(self.url('sign')).status_code, 400)
        self.assertEqual(self.other_c.post(self.url('sign')).status_code, 403)
        self.assertEqual(self.record().status, 'wait_accountant')

    def test_editing_after_signing_is_blocked_with_409(self):
        self.submit()
        changed = {**self.payload, 'draftId': self.draft, 'project': 'Đã bị sửa'}
        self.assertEqual(self.staff_c.post('/api/documents/funding-proposal.docx', changed, format='json').status_code, 409)
        self.head_c.post(self.url('sign'))
        self.acc_c.post(self.url('sign'))
        with patch('documents.views.save_proposal') as save:
            self.assertEqual(self.acc_c.post(f'{BASE}/drive', changed, format='json').status_code, 409)
            save.assert_not_called()
        self.assertEqual(self.submit(payload={**self.payload, 'project': 'Sửa'}).status_code, 409)
        self.assertEqual(self.record().project, 'Dự án A')

    def test_locked_docx_uses_stored_content_and_embeds_signatures(self):
        self.finish()
        response = self.acc_c.post('/api/documents/funding-proposal.docx', {'draftId': self.draft}, format='json')
        self.assertEqual(response.status_code, 200)
        document = Document(BytesIO(response.content))
        text = '\n'.join(p.text for t in document.tables for c in t._cells for p in c.paragraphs)
        for name in ('Nhân Viên', 'Trưởng Ban', 'Kế Toán'):
            self.assertIn(name, text)
        self.assertIn('Ký ngày', text)
        self.assertIn(f'Mã phiếu: {self.record().document_number}', text)
        self.assertEqual(len(document.inline_shapes), 3)
        self.assertEqual(self.other_c.post('/api/documents/funding-proposal.docx', {'draftId': self.draft}, format='json').status_code, 403)

    def test_unsigned_docx_has_no_signature_images(self):
        response = self.staff_c.post('/api/documents/funding-proposal.docx', {**self.payload, 'draftId': self.draft}, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(Document(BytesIO(response.content)).inline_shapes), 0)

    def test_signature_snapshot_survives_later_signature_change(self):
        self.finish()
        before = self.record().signatures[0]['image']
        UserSignature.objects.filter(user=self.staff).update(image_png=b'changed')
        self.assertEqual(self.record().signatures[0]['image'], before)

    def test_revoke_unlocks_and_clears(self):
        self.submit()
        self.head_c.post(self.url('sign'))
        self.assertEqual(self.head_c.post(self.url('revoke')).status_code, 403)
        response = self.staff_c.post(self.url('revoke'))
        self.assertEqual(response.status_code, 200)
        record = self.record()
        self.assertEqual((record.status, record.locked, record.signatures), ('draft', False, []))
        self.assertEqual(self.staff_c.post(self.url('revoke')).status_code, 400)
        edited = {**self.payload, 'draftId': self.draft, 'project': 'Đã sửa'}
        self.assertEqual(self.staff_c.post('/api/documents/funding-proposal.docx', edited, format='json').status_code, 200)
        self.assertEqual(self.submit(payload=edited).status_code, 200)

    def test_reject_requires_reason_and_right_person(self):
        self.submit()
        self.assertEqual(self.head_c.post(self.url('reject'), {}, format='json').status_code, 400)
        self.assertEqual(self.other_c.post(self.url('reject'), {'reason': 'x'}, format='json').status_code, 403)
        self.assertEqual(self.acc_c.post(self.url('reject'), {'reason': 'x'}, format='json').status_code, 403)
        response = self.head_c.post(self.url('reject'), {'reason': 'Thiếu báo giá'}, format='json')
        self.assertEqual(response.status_code, 200)
        record = self.record()
        self.assertEqual((record.status, record.locked, record.reject_reason), ('rejected', False, 'Thiếu báo giá'))
        self.assertTrue(WorkspaceNotification.objects.filter(
            target_emails=['staff@example.test'], message__contains='Thiếu báo giá').exists())
        self.assertEqual(self.submit().status_code, 200)  # owner can resubmit

    def test_detail_hides_other_people_images(self):
        self.submit()
        self.head_c.post(self.url('sign'))
        for client, own in ((self.staff_c, 1), (self.head_c, 2)):
            signatures = client.get(self.url()).data['signatures']
            for item in signatures:
                self.assertEqual('image' in item, item['step'] == own)
                self.assertTrue(item['name'] and item['signed_at'])
        self.assertEqual(self.acc_c.get(self.url()).status_code, 200)
        self.assertEqual(self.other_c.get(self.url()).status_code, 403)

    def test_save_to_drive_only_when_done_and_by_accountant(self):
        self.submit()
        body = {'draftId': self.draft}
        with patch('documents.views.save_proposal', return_value=('fid', 'https://drive.test/fid')) as save:
            self.assertEqual(self.acc_c.post(f'{BASE}/drive', body, format='json').status_code, 409)
            self.head_c.post(self.url('sign'))
            self.assertEqual(self.acc_c.post(f'{BASE}/drive', body, format='json').status_code, 409)
            self.acc_c.post(self.url('sign'))
            self.assertEqual(self.staff_c.post(f'{BASE}/drive', body, format='json').status_code, 403)
            self.assertEqual(self.other_c.post(f'{BASE}/drive', body, format='json').status_code, 403)
            save.assert_not_called()
            response = self.acc_c.post(f'{BASE}/drive', body, format='json')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['driveUrl'], 'https://drive.test/fid')
        save.assert_called_once()
        self.assertTrue(save.call_args.kwargs['as_pdf'])
        self.assertTrue(response.data['fileName'].endswith('.pdf'))
        record = self.record()
        self.assertEqual(record.drive_file_id, 'fid')
        self.assertIsNotNone(record.saved_to_drive_at)

    def test_drive_failure_keeps_done_state(self):
        self.finish()
        with patch('documents.views.save_proposal', side_effect=RuntimeError('down')):
            response = self.acc_c.post(f'{BASE}/drive', {'draftId': self.draft}, format='json')
        self.assertEqual(response.status_code, 502)
        self.assertEqual(self.record().status, 'done')
        self.assertIsNone(self.record().saved_to_drive_at)

    @override_settings(FUNDING_PROXY_SIGNER_EMAILS=['staff@example.test'])
    def test_proxy_sign_for_manager(self):
        self.submit()
        state = self.staff_c.get(self.url()).data
        self.assertTrue(state['canProxySign'])
        response = self.staff_c.post(self.url('proxy-sign'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['status'], 'wait_accountant')
        sig = self.record().signatures[1]
        self.assertEqual((sig['step'], sig['email'], sig['proxy_by']), (2, 'head@example.test', 'staff@example.test'))
        self.assertEqual(self.acc_c.post(self.url('sign')).status_code, 200)

    def test_proxy_sign_denied_when_not_allowlisted(self):
        self.submit()
        self.assertFalse(self.staff_c.get(self.url()).data['canProxySign'])
        self.assertEqual(self.staff_c.post(self.url('proxy-sign')).status_code, 403)

    @override_settings(FUNDING_PROXY_SIGNER_EMAILS=['staff@example.test', 'other@example.test'])
    def test_proxy_sign_only_owner_and_manager_needs_signature(self):
        self.submit()
        self.assertEqual(self.other_c.post(self.url('proxy-sign')).status_code, 403)
        UserSignature.objects.filter(user=self.head).delete()
        self.assertEqual(self.staff_c.post(self.url('proxy-sign')).status_code, 400)


    def edited(self, **extra):
        return {**self.payload, 'purpose': 'Mua sắm sửa', **extra}

    @override_settings(FUNDING_PROXY_SIGNER_EMAILS=['staff@example.test'])
    def test_accountant_edits_then_signs(self):
        self.submit()
        self.head_c.post(self.url('sign'))
        state = self.acc_c.get(self.url()).data
        self.assertTrue(state['canEdit'])
        body = self.edited(documentNumber='77', adjustedTotal='1.000.000')
        response = self.acc_c.post(self.url('edit'), body, format='json')
        self.assertEqual(response.status_code, 200, response.data)
        record = self.record()
        self.assertEqual(record.document_number, '77/PĐXKP-FT')
        self.assertEqual(record.payload['adjustedTotal'], '1.000.000')
        self.assertEqual(len(record.edit_log), 1)
        self.assertEqual(record.edit_log[0]['email'], 'ketoan@example.test')
        self.assertEqual(len({s['content_hash'] for s in record.signatures}), 1)
        self.assertEqual(record.status, 'wait_accountant')
        self.assertEqual(self.acc_c.post(self.url('sign')).status_code, 200)
        self.assertEqual(self.record().status, 'done')

    def test_accountant_can_override_total(self):
        self.submit()
        self.head_c.post(self.url('sign'))
        body = self.edited(totalOverride='3476390')
        self.assertEqual(self.acc_c.post(self.url('edit'), body, format='json').status_code, 200)
        self.assertEqual(self.record().payload['totalOverride'], '3476390')
        self.assertEqual(self.acc_c.post(self.url('sign')).status_code, 200)

    @patch('documents.funding_archive.next_drive_number', return_value=25)
    def test_accountant_sign_follows_bndc_number(self, _mock):
        self.submit()
        self.head_c.post(self.url('sign'))
        self.assertEqual(self.acc_c.get(self.url()).data['suggestedNumber'], 25)
        self.assertIsNone(self.staff_c.get(self.url()).data['suggestedNumber'])
        self.assertEqual(self.acc_c.post(self.url('sign')).status_code, 200)
        record = self.record()
        self.assertEqual(record.document_number, '25/PĐXKP-FT')
        self.assertEqual(record.payload['documentNumber'], '25/PĐXKP-FT')
        self.assertEqual(len({s['content_hash'] for s in record.signatures}), 1)
        self.assertEqual(record.status, 'done')

    @patch('documents.funding_archive.next_drive_number', return_value=25)
    def test_accountant_manual_number_beats_bndc(self, _mock):
        self.submit()
        self.head_c.post(self.url('sign'))
        self.acc_c.post(self.url('edit'), self.edited(documentNumber='77'), format='json')
        self.assertEqual(self.acc_c.post(self.url('sign')).status_code, 200)
        self.assertEqual(self.record().document_number, '77/PĐXKP-FT')

    @patch('documents.funding_archive.next_drive_number', return_value=None)
    def test_drive_unreachable_keeps_number(self, _mock):
        self.submit()
        before = self.record().document_number
        self.head_c.post(self.url('sign'))
        self.assertEqual(self.acc_c.post(self.url('sign')).status_code, 200)
        self.assertEqual(self.record().document_number, before)

    def test_edit_denied_for_others_and_done(self):
        self.submit()
        self.assertEqual(self.other_c.post(self.url('edit'), self.edited(), format='json').status_code, 403)
        # Accountant cannot edit while it still waits for the manager.
        self.assertEqual(self.acc_c.post(self.url('edit'), self.edited(), format='json').status_code, 403)
        self.head_c.post(self.url('sign'))
        self.acc_c.post(self.url('sign'))
        self.assertEqual(self.acc_c.post(self.url('edit'), self.edited(), format='json').status_code, 403)

    @override_settings(FUNDING_PROXY_SIGNER_EMAILS=['staff@example.test'])
    def test_owner_on_allowlist_edits_while_waiting_manager(self):
        self.submit()
        response = self.staff_c.post(self.url('edit'), self.edited(), format='json')
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.record().status, 'wait_manager')
        self.assertEqual(len(self.record().signatures), 1)

    def test_number_collision_rejected(self):
        self.submit()
        other = uuid.uuid4()
        FundingProposalRecord.objects.create(draft_id=other, owner_email='x@example.test', sequence_number=90,
                                             document_number='90/PĐXKP-FT')
        self.head_c.post(self.url('sign'))
        response = self.acc_c.post(self.url('edit'), self.edited(documentNumber='90'), format='json')
        self.assertEqual(response.status_code, 400)

    def test_server_draft_list_and_delete(self):
        d2 = str(uuid.uuid4())
        for draft, project in ((self.draft, 'A'), (d2, 'B')):
            response = self.staff_c.put(f'{BASE}/{draft}/draft', {**self.payload, 'project': project}, format='json')
            self.assertEqual(response.status_code, 200)
        rows = self.staff_c.get(f'{BASE}/list').data['results']
        self.assertEqual({r['project'] for r in rows}, {'A', 'B'})
        self.assertEqual(self.other_c.get(f'{BASE}/list').data['results'], [])
        self.assertEqual(self.other_c.put(f'{BASE}/{d2}/draft', self.payload, format='json').status_code, 403)
        self.assertEqual(self.staff_c.delete(f'{BASE}/{d2}/delete').status_code, 200)
        self.assertEqual(len(self.staff_c.get(f'{BASE}/list').data['results']), 1)

    def test_numbered_draft_can_be_deleted_but_submitted_cannot(self):
        d2 = str(uuid.uuid4())
        self.staff_c.put(f'{BASE}/{d2}/draft', self.payload, format='json')
        FundingProposalRecord.objects.filter(draft_id=d2).update(sequence_number=77)
        self.assertEqual(self.staff_c.delete(f'{BASE}/{d2}/delete').status_code, 200)
        self.submit()
        self.assertEqual(self.staff_c.delete(self.url('delete')).status_code, 409)

    def test_draft_save_refused_after_submit_and_old_proposal_kept(self):
        self.submit()
        self.assertEqual(self.staff_c.put(self.url('draft'), self.payload, format='json').status_code, 409)
        new = str(uuid.uuid4())
        self.staff_c.put(f'{BASE}/{new}/draft', self.payload, format='json')
        statuses = {r['status'] for r in self.staff_c.get(f'{BASE}/list').data['results']}
        self.assertEqual(statuses, {'wait_manager', 'draft'})
        self.assertEqual(self.acc_c.get(f'{BASE}/list').data['results'][0]['status'], 'wait_manager')


class SaveProposalPdfTests(TestCase):
    def test_pdf_upload_converts_and_cleans_temp(self):
        from unittest.mock import MagicMock
        from documents import funding_archive as fa
        svc = MagicMock()
        svc.files().create().execute.side_effect = [{'id': 'tmp'}, {'id': 'pdf1', 'webViewLink': 'u'}]
        svc.files().export().execute.return_value = b'%PDF-x'
        svc.files().list().execute.return_value = {'files': []}
        with patch.object(fa, '_service', return_value=svc):
            fid, _ = fa.save_proposal(draft_id='d', filename='a.docx', content=b'w', as_pdf=True)
        self.assertEqual(fid, 'pdf1')
        svc.files().delete.assert_not_called()
        self.assertEqual(svc.files().update.call_args_list[0].kwargs['body'], {'trashed': True})
        temp_call = svc.files().create.call_args_list[-2].kwargs
        self.assertIn(fa.FOLDER_ID, temp_call['body']['parents'])
        last = svc.files().create.call_args_list[-1].kwargs
        self.assertEqual(last['body']['name'], 'a.pdf')
        self.assertEqual(last['media_body'].mimetype(), 'application/pdf')


class FundingApproverTests(FundingSigningTests):
    # inherits the fixtures only; parent tests are skipped below
    @override_settings(FUNDING_APPROVER_EMAILS=['boss2@example.test', 'boss@example.test'])
    def test_owner_picks_approver(self):
        boss2, boss2_c = self.make_user('boss2@example.test', 'Sếp Hai')
        opts = self.staff_c.get(f'{BASE}/approvers').json()
        self.assertEqual(opts['defaultEmail'], 'head@example.test')
        self.assertEqual([a['email'] for a in opts['approvers']],
                         ['head@example.test', 'boss2@example.test', 'boss@example.test'])
        payload = {**self.payload, 'approverEmail': 'boss2@example.test'}
        self.assertEqual(self.submit(payload=payload).status_code, 200)
        self.assertEqual(self.record().status, 'wait_manager')
        self.assertEqual(self.head_c.post(self.url('sign')).status_code, 403)
        self.assertEqual(boss2_c.post(self.url('sign')).status_code, 200)
        self.assertEqual(self.record().status, 'wait_accountant')

    def test_approver_must_be_on_list(self):
        payload = {**self.payload, 'approverEmail': 'other@example.test'}
        self.assertEqual(self.submit(payload=payload).status_code, 400)
        self.assertFalse(FundingProposalRecord.objects.filter(draft_id=self.draft).exists())


@override_settings(FUNDING_ACCOUNTANT_EMAILS=['ketoan@example.test'], FUNDING_ACCOUNTANT_PROXY_EMAILS=['staff@example.test'])
class AccountantProxyRuleTests(TestCase):
    def _rec(self, status):
        from .models import FundingProposalRecord as R
        return R(status=status, owner_email='staff@example.test', signatures=[])

    def test_allowed_only_waiting_accountant_and_listed(self):
        from . import funding_signing as fs
        from .models import FundingProposalRecord as R
        self.assertTrue(fs.can_accountant_proxy_sign(self._rec(R.STATUS_WAIT_ACCOUNTANT), 'staff@example.test'))
        self.assertFalse(fs.can_accountant_proxy_sign(self._rec(R.STATUS_WAIT_MANAGER), 'staff@example.test'))
        self.assertFalse(fs.can_accountant_proxy_sign(self._rec(R.STATUS_WAIT_ACCOUNTANT), 'other@example.test'))
        self.assertFalse(fs.can_accountant_proxy_sign(self._rec(R.STATUS_WAIT_ACCOUNTANT), 'ketoan@example.test'))
        done = self._rec(R.STATUS_WAIT_ACCOUNTANT); done.signatures = [{'step': fs.STEP_ACCOUNTANT}]
        self.assertFalse(fs.can_accountant_proxy_sign(done, 'staff@example.test'))
