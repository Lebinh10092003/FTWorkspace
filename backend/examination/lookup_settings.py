"""Cài đặt trang tra cứu /khaothi/thongtinthisinh, quản trị ở Khảo thí → Tra cứu thí sinh.

Mỗi kỳ thi bật riêng "Tra cứu thông tin dự thi" và "Tra cứu điểm", kèm các
cột được hiện. Kỳ không bật thì không xuất hiện trên trang công khai.
Chưa có cài đặt thì dùng mặc định chốt 08/12/2026: FIEO tra cứu thông tin
(đợt 2), FIMO và SIAIO tra cứu điểm.
"""
from authentication.models import SystemConfig

CONFIG_KEY = 'candidate_lookup_settings'
INFO_FIELDS = {
    'sbd': 'Số báo danh', 'date': 'Ngày thi', 'time': 'Giờ/Ca thi', 'mode': 'Hình thức thi', 'room': 'Phòng thi',
    'link': 'Link làm bài', 'account': 'Tài khoản', 'password': 'Mật khẩu', 'eligibility': 'Điều kiện tham gia',
}
SCORE_FIELDS = {
    'score': 'Điểm', 'scoreRate': 'Tỷ lệ điểm', 'rank': 'Xếp hạng', 'result': 'Kết quả/Giải thưởng',
    'attendance': 'Trạng thái dự thi',
}
DEFAULT_INFO_FIELDS = ['sbd', 'date', 'time', 'mode', 'room', 'link', 'account', 'password']
DEFAULT_SCORE_FIELDS = ['score', 'scoreRate', 'rank', 'result']
DEFAULT_SESSIONS = {
    'fieo-2026-2027': {'info': True, 'score': False},
    'fimo-2026-2027': {'info': False, 'score': True},
    'iaio-2026-2027': {'info': False, 'score': True},
}


def _clean_fields(value, allowed, default):
    if not isinstance(value, list):
        return list(default)
    return [field for field in allowed if field in value]


def clean_session_settings(raw):
    raw = raw if isinstance(raw, dict) else {}
    return {
        'info': bool(raw.get('info')),
        'score': bool(raw.get('score')),
        'infoFields': _clean_fields(raw.get('infoFields'), INFO_FIELDS, DEFAULT_INFO_FIELDS),
        'scoreFields': _clean_fields(raw.get('scoreFields'), SCORE_FIELDS, DEFAULT_SCORE_FIELDS),
        'note': str(raw.get('note') or '').strip()[:500],
    }


def lookup_settings():
    """{session_id: settings} for every configured session."""
    config = SystemConfig.objects.filter(key=CONFIG_KEY).first()
    data = config.data if config and isinstance(config.data, dict) else None
    sessions = (data or {}).get('sessions') if data is not None else DEFAULT_SESSIONS
    return {str(key): clean_session_settings(value) for key, value in (sessions or {}).items()}


def save_lookup_settings(sessions):
    cleaned = {str(key): clean_session_settings(value) for key, value in (sessions or {}).items() if str(key).strip()}
    SystemConfig.objects.update_or_create(key=CONFIG_KEY, defaults={'data': {'sessions': cleaned}})
    return cleaned


def session_settings(session_id):
    return lookup_settings().get(str(session_id or ''))


def mode_enabled(session_id, mode):
    settings = session_settings(session_id)
    return bool(settings and settings.get('score' if mode == 'score' else 'info'))
