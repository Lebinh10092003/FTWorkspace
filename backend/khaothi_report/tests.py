import copy
import hashlib
import json
from io import StringIO
from unittest import mock

import requests
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import connection as db
from django.test import TestCase
from rest_framework.authtoken.models import Token

from authentication.models import UserProfile

from . import feed
from .models import KhaothiFeed, KhaothiSeason

KEY = 'ktsl_' + 'k' * 43
URL = '/api/examination/khaothi-report'
LABELS = {
    'registration_status': {'PENDING_PAYMENT': 'Chờ lệ phí', 'CONFIRMED': 'Đã xác nhận', 'WITHDRAWN': 'Đã rút'},
    'fee_status': {'UNPAID': 'Chưa nộp', 'PAID': 'Đã nộp'},
    'channel': {'WEB': 'Đăng ký qua website', 'SCHOOL': 'Trường đăng ký'},
    'entry_status': {},
    'result': {},
    'award': {'GOLD': 'Huy chương Vàng', 'SILVER': 'Huy chương Bạc'},
}


def make_pack(season_id=7):
    registrations = [
        # id, code, division, grade, school, province, channel, status, fee, registered_on
        [1, 'TS1', 1, 3, 'S1', 'Hà Nội', 'WEB', 'CONFIRMED', 'PAID', '2026-11-01'],
        [2, 'TS2', 1, 3, 'S1', 'Hà Nội', 'SCHOOL', 'CONFIRMED', 'PAID', '2026-11-01'],
        [3, 'TS3', 1, 4, None, 'Đà Nẵng', 'WEB', 'PENDING_PAYMENT', 'UNPAID', '2026-11-02'],
        [4, 'TS4', 1, 4, None, None, 'WEB', 'WITHDRAWN', 'UNPAID', '2026-11-03'],
    ]
    entries = [
        # id, registration, sitting, status, present, result, official, points, max_points, award
        [1, 1, 10, 'SUBMITTED', True, 'SCORED', True, 80, 100, 'GOLD'],
        [2, 2, 10, 'ABSENT', False, 'ABSENT', True, None, None, None],
        [3, 3, 11, 'ROSTERED', False, None, False, None, None, None],
        [4, 4, 11, 'WITHDRAWN', False, None, False, None, None, None],
        [5, 1, 12, 'SUBMITTED', True, None, False, None, None, None],  # thi thử
    ]
    return {
        'version': 1,
        'season': {'id': season_id, 'code': f'FIMO-{season_id}', 'name': 'FIMO 2026-2027', 'competition_id': 1,
                   'academic_year': '2026-2027', 'status': 'OPEN', 'status_label': 'Đang mở'},
        'divisions': [],
        'rounds': [{'id': 1, 'seq': 1, 'code': 'V1', 'name': 'Vòng 1', 'is_mock': False},
                   {'id': 2, 'seq': 2, 'code': 'TT', 'name': 'Thi thử', 'is_mock': True}],
        'sittings': [{'id': sid, 'round_id': rid, 'name': f'Đợt {sid}', 'exam_date': '2026-12-01', 'status_label': 'Đang thi'}
                     for sid, rid in ((10, 1), (11, 1), (12, 2))],
        'schools': [{'code': 'S1', 'name': 'Tiểu học A', 'province': 'Hà Nội'}],
        'registrations': {'columns': ['id', 'code', 'division_id', 'grade', 'school_code', 'province', 'channel',
                                      'status', 'fee_status', 'registered_on'], 'rows': registrations},
        'entries': {'columns': ['id', 'registration_id', 'sitting_id', 'status', 'present', 'result', 'official',
                                'points', 'max_points', 'award'], 'rows': entries},
        'fees': {'expected': 600000, 'paid': 400000, 'pending': 0, 'refunded': 50000, 'outstanding': 200000,
                 'by_day': [['2026-11-01', 300000, 0], ['2026-11-20', 100000, 0], ['2026-12-02', 0, 50000]]},
    }


class FakeKhaothi:
    """Cổng số liệu giả của khảo thí, thay cho `requests.get`."""

    def __init__(self, *packs):
        self.packs = {pack['season']['id']: pack for pack in packs}
        self.calls, self.status, self.cut = [], None, False

    def __call__(self, url, *, headers, timeout, allow_redirects):
        assert not db.in_atomic_block or len(db.savepoint_ids) <= 1, 'gọi mạng trong giao dịch'
        assert allow_redirects is False
        path = url.split('/feed/', 1)[1]
        self.calls.append(path)
        response = requests.Response()
        if self.status or headers['Authorization'] != f'Bearer {KEY}':
            response.status_code = self.status or 401
            return response
        if not path:
            body = {'version': 1, 'labels': LABELS, 'competitions': [{'id': 1, 'code': 'FIMO', 'name': 'Toán'}],
                    'seasons': [{'id': key, 'competition_id': 1} for key in self.packs]}
            response.status_code, response._content = 200, json.dumps(body).encode()
            return response
        content = json.dumps(self.packs[int(path.split('/')[1])]).encode()
        tag = '"' + hashlib.sha256(content).hexdigest() + '"'
        same = headers.get('If-None-Match') == tag
        response.status_code = 304 if same else 200
        response._content = b'' if same else content[:-5] if self.cut else content
        response.headers['ETag'] = 'W/' + tag
        return response


class KhaothiReportTests(TestCase):
    def setUp(self):
        self.khaothi = FakeKhaothi(make_pack())
        for patcher in (
            mock.patch('khaothi_report.feed.requests.get', self.khaothi),
            mock.patch.dict('os.environ', {'AI_CONFIG_ENCRYPTION_KEY': Fernet.generate_key().decode()}),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def headers(self, role='ADMIN', modules=('examination',)):
        name = f'{role}{len(modules)}'.lower()
        user = get_user_model().objects.create_user(username=name, email=f'{name}@test.vn', password='x')
        UserProfile.objects.create(email=user.email, name=name, role=role, access_modules=list(modules))
        return {'HTTP_AUTHORIZATION': f'Bearer {Token.objects.create(user=user).key}'}

    def connected(self):
        feed.connect(KEY)
        feed.pull()
        self.khaothi.calls.clear()

    # --- Kết nối và lấy số liệu

    def test_only_admin_connects_and_the_key_is_stored_encrypted(self):
        manager = self.headers('MANAGER')
        body = json.dumps({'key': KEY})
        put = lambda who, data: self.client.put(f'{URL}/connection', data, content_type='application/json', **who)
        self.assertEqual(put(manager, body).status_code, 403)
        admin = self.headers()
        self.assertEqual(put(admin, json.dumps({'key': 'khac'})).status_code, 400)
        wrong = put(admin, json.dumps({'key': 'ktsl_sai'}))
        self.assertEqual(wrong.status_code, 400)
        self.assertEqual(KhaothiFeed.load().key_encrypted, '')
        done = put(admin, body)
        self.assertEqual(done.status_code, 200, done.content)
        self.assertEqual([row['code'] for row in done.json()['seasons']], ['FIMO-7'])
        self.assertNotIn(KEY, done.content.decode())
        self.assertNotIn(KEY, KhaothiFeed.load().key_encrypted)

    def test_unchanged_seasons_are_not_downloaded_again_and_changes_replace_everything(self):
        self.connected()
        self.assertEqual(feed.pull(), {'changed': 0, 'removed': 0, 'total': 1})
        self.khaothi.packs[7]['registrations']['rows'].pop(0)
        self.khaothi.packs[7]['entries']['rows'] = []
        self.assertEqual(feed.pull()['changed'], 1)
        self.assertEqual(KhaothiSeason.objects.get().summary['registrations'], 2)

    def test_season_deleted_at_khaothi_disappears_here(self):
        self.khaothi.packs[8] = make_pack(8)
        self.connected()
        del self.khaothi.packs[8]
        self.assertEqual(feed.pull(), {'changed': 0, 'removed': 1, 'total': 1})

    def test_failure_keeps_old_numbers_and_says_why(self):
        self.connected()
        before = KhaothiFeed.load().last_success_at
        self.khaothi.status = 401
        with self.assertRaises(CommandError):
            call_command('pull_khaothi_report')
        page = self.client.get(URL, **self.headers()).json()
        self.assertIn('thu hồi', page['error'])
        self.assertEqual(len(page['seasons']), 1)
        self.assertEqual(KhaothiFeed.load().last_success_at, before)
        self.khaothi.status = None
        feed.pull()
        self.assertEqual(KhaothiFeed.load().last_error, '')

    def test_truncated_download_is_refused(self):
        feed.connect(KEY)
        self.khaothi.cut = True
        with self.assertRaises(feed.FeedError):
            feed.pull()
        self.assertFalse(KhaothiSeason.objects.exists())

    def test_command_is_quiet_without_a_connection_and_key_never_goes_over_plain_http(self):
        out = StringIO()
        call_command('pull_khaothi_report', stdout=out)
        self.assertIn('Chưa kết nối', out.getvalue())
        with mock.patch.dict('os.environ', {'KHAOTHI_FEED_URL': 'http://khaothi.fermat.vn/feed/'}):
            with self.assertRaises(feed.FeedError):
                feed.connect(KEY)
        self.assertEqual(self.khaothi.calls, [])

    # --- Quyền

    def test_access_follows_the_examination_module_and_fees_follow_finance(self):
        self.connected()
        self.assertIn(self.client.get(URL).status_code, (401, 403))
        self.assertEqual(self.client.get(URL, **self.headers('EMPLOYEE', ())).status_code, 403)
        staff = self.headers('EMPLOYEE')
        page = self.client.get(URL, **staff).json()
        self.assertNotIn('fees', page['seasons'][0])
        self.assertFalse(page['canRefresh'] or page['canConnect'] or page['canViewFees'])
        self.assertIsNone(self.client.get(f'{URL}/seasons/7', **staff).json()['report']['fees'])
        self.assertEqual(self.client.post(f'{URL}/refresh', **staff).status_code, 403)
        boss = self.headers('MANAGER', ('examination', 'finance-report'))
        self.assertEqual(self.client.get(f'{URL}/seasons/7', **boss).json()['report']['fees']['kept'], 350000)
        self.assertEqual(self.client.post(f'{URL}/refresh', **boss).status_code, 200)

    # --- Con số

    def report(self, **query):
        response = self.client.get(f'{URL}/seasons/7', query, **self.admin)
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()['report']

    def test_numbers_leave_out_withdrawn_and_mock(self):
        self.connected()
        self.admin = self.headers()
        report = self.report()
        totals = report['totals']
        self.assertEqual(
            {k: totals[k] for k in ('registrations', 'confirmed', 'unpaid', 'entries', 'present', 'absent', 'published', 'awards')},
            {'registrations': 3, 'confirmed': 2, 'unpaid': 1, 'entries': 3, 'present': 1, 'absent': 1, 'published': 2, 'awards': 1},
        )
        self.assertIsNone(totals['average'])  # mới có một bài có điểm
        self.assertEqual([row['id'] for row in report['sittings']], [10, 11])
        self.assertEqual(report['byDay'], [{'day': '2026-11-01', 'count': 2}, {'day': '2026-11-02', 'count': 1}])
        self.assertEqual([(r['label'], r['registrations']) for r in report['byGrade']], [('Khối 3', 2), ('Khối 4', 1)])
        self.assertEqual([r['label'] for r in report['bySchool']], ['Tiểu học A', 'Chưa gắn trường trong danh mục'])
        self.assertEqual(report['awards'], [{'key': 'GOLD', 'label': 'Huy chương Vàng', 'count': 1}])
        self.assertEqual(report['fees']['byMonth'][0], {'month': '2026-11', 'paid': 400000, 'refunded': 0})
        self.assertEqual(sum(r['registrations'] for r in report['byProvince']), totals['registrations'])

    def test_filters(self):
        self.connected()
        self.admin = self.headers()
        self.assertEqual(self.report(grade=4)['totals']['registrations'], 1)
        self.assertEqual(self.report(province='Hà Nội')['totals']['entries'], 2)
        self.assertEqual(self.report(sitting=11)['totals']['registrations'], 1)
        mock_sitting = self.report(sitting=12)
        self.assertEqual((mock_sitting['totals']['entries'], mock_sitting['sittings'][0]['isMock']), (1, True))
        self.assertEqual(self.report(grade='x')['totals']['registrations'], 3)

    def test_average_needs_five_scored_papers(self):
        pack = copy.deepcopy(make_pack())
        pack['entries']['rows'] = [
            [n, 1 + n % 2, 10, 'SUBMITTED', True, 'SCORED', True, 60 + n, 100, None] for n in range(5)
        ]
        self.khaothi.packs[7] = pack
        self.connected()
        self.admin = self.headers()
        self.assertEqual(self.report()['totals']['average'], 62.0)
