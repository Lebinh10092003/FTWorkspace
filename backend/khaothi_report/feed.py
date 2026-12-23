"""Lấy số liệu từ cổng chỉ đọc của khaothi.fermat.vn. Tải xong hết rồi mới ghi, vì SQLite giữ khóa ghi suốt giao dịch."""

import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import requests
from django.db import transaction
from django.utils import timezone

from examination.paper_services import decrypt_secret, encrypt_secret

from .models import KhaothiFeed, KhaothiSeason
from .report import summarize

DEFAULT_URL = 'https://khaothi.fermat.vn/api/v1/feed/'
VERSION = 1
TIMEOUT = (10, 60)


class FeedError(Exception):
    """Không lấy được số liệu; nội dung là câu tiếng Việt cho người dùng."""


class FeedBusy(FeedError):
    pass


def base_url():
    url = os.getenv('KHAOTHI_FEED_URL', '').strip() or DEFAULT_URL
    parts = urlsplit(url)
    if parts.scheme != 'https' and parts.hostname not in ('localhost', '127.0.0.1'):
        raise FeedError('KHAOTHI_FEED_URL phải bắt đầu bằng https://.')
    return url.rstrip('/') + '/'


@contextmanager
def single_run():
    """Mỗi lúc một lượt cập nhật; lượt đến sau thoát ngay thay vì chờ."""
    if os.name == 'nt':
        yield
        return
    import fcntl

    with (Path(tempfile.gettempdir()) / 'ft-workspace-khaothi-report.lock').open('w') as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise FeedBusy('Đang có một lượt cập nhật khác. Chờ ít phút rồi tải lại trang.') from None
        yield


def _get(key, path='', digest=''):
    headers = {'Authorization': f'Bearer {key}', 'Accept': 'application/json'}
    if digest:
        headers['If-None-Match'] = f'"{digest}"'
    try:
        # Không theo chuyển hướng: khóa chỉ được gửi tới đúng địa chỉ đã khai.
        response = requests.get(base_url() + path, headers=headers, timeout=TIMEOUT, allow_redirects=False)
    except requests.RequestException:
        raise FeedError('Không nối được tới khaothi.fermat.vn.') from None
    if response.status_code == 401:
        raise FeedError('Khóa đọc số liệu không đúng hoặc đã bị thu hồi. Tạo khóa mới ở trang Cài đặt của khảo thí.')
    if response.status_code == 429:
        raise FeedError('Khảo thí báo đọc quá nhanh. Lượt cập nhật sau sẽ tự thử lại.')
    if response.status_code not in (200, 304, 404):
        raise FeedError(f'Khảo thí trả lỗi {response.status_code}.')
    return response


def _catalog(key):
    response = _get(key)
    try:
        catalog = response.json() if response.status_code == 200 else None
    except ValueError:
        catalog = None
    if not isinstance(catalog, dict) or 'seasons' not in catalog:
        raise FeedError('Địa chỉ này không phải cổng số liệu của khảo thí.')
    if catalog.get('version') != VERSION:
        raise FeedError('Khảo thí đã đổi dạng số liệu. Workspace cần được cập nhật theo.')
    return catalog


def _season(key, season_id, known):
    """`None` nếu chưa đổi, `False` nếu vừa bị xóa, ngược lại `(dấu vân tay, gói số liệu)`."""
    response = _get(key, f'seasons/{season_id}/', known)
    if response.status_code == 304:
        return None
    if response.status_code == 404:
        return False
    digest = response.headers.get('ETag', '').removeprefix('W/').strip('"')
    if hashlib.sha256(response.content).hexdigest() != digest:
        raise FeedError('Số liệu tải về không trọn vẹn. Lượt cập nhật sau sẽ tự thử lại.')
    return digest, json.loads(response.content)


def connect(key):
    """Thử khóa, được mới lưu."""
    _catalog(key)
    KhaothiFeed.load()
    KhaothiFeed.objects.filter(pk=1).update(key_encrypted=encrypt_secret(key), key_hint=key[:11], last_error='')


def disconnect():
    KhaothiFeed.objects.filter(pk=1).update(key_encrypted='', key_hint='', last_error='')


def pull():
    """Cập nhật các mùa thi có thay đổi. Trả `{changed, removed, total}`, hoặc None khi chưa kết nối."""
    with single_run():
        feed = KhaothiFeed.load()
        if not feed.key_encrypted:
            return None
        try:
            try:
                key = decrypt_secret(feed.key_encrypted)
            except ValueError:
                raise FeedError('Không đọc được khóa đã lưu. Bấm Kết nối và dán lại khóa.') from None
            return _pull(key)
        except FeedError as error:
            KhaothiFeed.objects.filter(pk=1).update(last_error=str(error)[:300])
            raise


def _pull(key):
    catalog = _catalog(key)
    known = dict(KhaothiSeason.objects.values_list('season_id', 'digest'))
    fresh, present = {}, set()
    for season_id in (row['id'] for row in catalog['seasons']):
        found = _season(key, season_id, known.get(season_id, ''))
        if found is False:
            continue
        present.add(season_id)
        if found:
            fresh[season_id] = (*found, summarize(found[1]))

    now = timezone.now()
    with transaction.atomic():
        for season_id, (digest, pack, summary) in fresh.items():
            KhaothiSeason.objects.update_or_create(
                season_id=season_id, defaults={'digest': digest, 'pack': pack, 'summary': summary, 'changed_at': now}
            )
        removed = KhaothiSeason.objects.exclude(season_id__in=present).delete()[0]
        KhaothiFeed.objects.filter(pk=1).update(catalog=catalog, last_success_at=now, last_error='')
    return {'changed': len(fresh), 'removed': removed, 'total': len(present)}
