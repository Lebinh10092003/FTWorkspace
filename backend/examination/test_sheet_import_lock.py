"""The Sheet download happens before the import transaction (chốt 05/12/2026).

Inside the transaction SQLite holds the writer lock; downloading there made
attendance and score saves wait for Google or fail with "database is locked"."""
from unittest.mock import patch

from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone

from .models import ExaminationSheet, ExamSession
from .sheet_scheduler import import_registration_sheet


class SheetImportLockTests(TransactionTestCase):
    def test_csv_is_downloaded_outside_the_transaction(self):
        session = ExamSession.objects.create(id='fimo-lock', competition_id='FIMO', code='FIMO', name='FIMO', parent='FT',
                                             organizer='FT', time='2026-2027', sort_key='1')
        sheet = ExaminationSheet.objects.create(id='sheet-lock', name='FT - FIMO', session_id=session.pk, stage='session-output',
                                                sheet_tab='FT - FIMO', url='https://docs.google.com/spreadsheets/d/abc/edit',
                                                created_at=timezone.now(), updated_at=timezone.now())
        seen = {}

        def fetch(url, tab=''):
            seen['fetch_in_transaction'] = connection.in_atomic_block
            return 'STT,Họ và tên\n'

        def sync(*args, **kwargs):
            seen['sync_in_transaction'] = connection.in_atomic_block
            seen['raw'] = kwargs.get('raw_csv')
            return {'success': True}

        with patch('examination.sheet_scheduler.fetch_sheet_csv', side_effect=fetch), \
                patch('examination.sheet_scheduler.sync_single_sheet', side_effect=sync):
            import_registration_sheet(sheet, timezone.now())
        self.assertFalse(seen['fetch_in_transaction'])
        self.assertTrue(seen['sync_in_transaction'])
        self.assertEqual(seen['raw'], 'STT,Họ và tên\n')
