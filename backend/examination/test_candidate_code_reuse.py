from django.test import TestCase

from authentication.models import SystemConfig

from .models import Candidate
from .sync import REUSABLE_CODES_KEY, next_code


class CandidateCodeReuseTests(TestCase):
    def test_freed_code_goes_to_the_next_new_pupil_once(self):
        SystemConfig.objects.update_or_create(key=REUSABLE_CODES_KEY, defaults={'data': {'codes': ['FT-00324']}})
        existing = {'FT-00323', 'FT-01275'}
        self.assertEqual(next_code(existing), 'FT-00324')
        existing.add('FT-00324')
        self.assertEqual(next_code(existing), 'FT-01276')

    def test_freed_code_already_back_in_use_is_skipped(self):
        SystemConfig.objects.update_or_create(key=REUSABLE_CODES_KEY, defaults={'data': {'codes': ['FT-00324']}})
        Candidate.objects.create(id='FT-00324', code='FT-00324', name='Nguyễn Minh An', sort_key='an')
        self.assertEqual(next_code({'FT-01275'}), 'FT-01276')

    def test_migration_frees_ft_00324(self):
        self.assertEqual(SystemConfig.objects.get(key=REUSABLE_CODES_KEY).data['codes'], ['FT-00324'])

    def test_without_freed_codes_numbering_continues(self):
        SystemConfig.objects.filter(key=REUSABLE_CODES_KEY).delete()
        self.assertEqual(next_code({'FT-00009'}), 'FT-00010')
