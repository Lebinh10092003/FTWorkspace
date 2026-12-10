"""Cài đặt trang tra cứu /khaothi/thongtinthisinh, quản trị ở Khảo thí → Tra cứu thí sinh.

Mỗi kỳ thi bật riêng "Tra cứu thông tin dự thi" và "Tra cứu điểm", kèm các
cột được hiện. Kỳ không bật thì không xuất hiện trên trang công khai.
Chưa có cài đặt thì dùng mặc định (chốt 10/12/2026): FIMO và FIEO tra cứu
thông tin và điểm. Mỗi kỳ còn có "page" (nội dung trang tra cứu thông tin theo
mẫu mail: buổi hỗ trợ, nhóm Zalo, Fanpage, tài liệu) và "promo" (hiện ở dải
quảng cáo cuộc thi đang mở đăng ký).
"""
import re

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
# Chốt 10/12/2026: tạm thời chỉ tra cứu FIMO và FIEO (thông tin và điểm); quảng cáo
# trên trang chỉ FIMO, FIEO và SCO Cycle 2 (SIFKO, SIMAO, SIGKO).
DEFAULT_SESSIONS = {
    # Tra cứu điểm tạm tắt (chốt 10/12/2026); bật lại ở Khảo thí → Tra cứu thí sinh.
    'fieo-2026-2027': {'info': True, 'score': False, 'promo': True},
    'fimo-2026-2027': {'info': True, 'score': False, 'promo': True},
    'ifko-2026-2027': {'promo': True},
    'imao-2026-2027': {'promo': True},
    'igko-2026-2027': {'promo': True},
}
# Nội dung chung của trang tra cứu thông tin, theo mẫu mail xác nhận đăng ký.
PAGE_TEXT_FIELDS = {'examNote': 600, 'practiceNote': 500, 'supportTitle': 200, 'supportTime': 200, 'supportNote': 300, 'duration': 60}
PAGE_LINK_FIELDS = ('supportLink', 'zaloLink', 'facebookLink', 'reportLink')
MAX_DOCUMENTS = 6


def _clean_fields(value, allowed, default):
    if not isinstance(value, list):
        return list(default)
    return [field for field in allowed if field in value]


def clean_url(value):
    text = str(value or '').strip()[:1000]
    return text if re.fullmatch(r'https?://[^\s<>"]+', text) else ''


def clean_page(raw):
    raw = raw if isinstance(raw, dict) else {}
    page = {key: ' '.join(str(raw.get(key) or '').split())[:limit] for key, limit in PAGE_TEXT_FIELDS.items()}
    page.update({key: clean_url(raw.get(key)) for key in PAGE_LINK_FIELDS})
    # Lưu ý thiết bị và camera: mỗi dòng một ý (như danh sách trong mail hướng dẫn).
    notes = raw.get('deviceNotes')
    lines = notes if isinstance(notes, list) else str(notes or '').splitlines()
    page['deviceNotes'] = [' '.join(str(line).split())[:400] for line in lines if str(line).strip()][:8]
    documents = []
    for item in raw.get('documents') if isinstance(raw.get('documents'), list) else []:
        if not isinstance(item, dict):
            continue
        url = clean_url(item.get('url'))
        title = ' '.join(str(item.get('title') or '').split())[:200]
        if url and title:
            documents.append({'title': title, 'url': url})
    page['documents'] = documents[:MAX_DOCUMENTS]
    return page


def clean_session_settings(raw):
    raw = raw if isinstance(raw, dict) else {}
    return {
        'info': bool(raw.get('info')),
        'score': bool(raw.get('score')),
        'promo': bool(raw.get('promo')),
        'infoFields': _clean_fields(raw.get('infoFields'), INFO_FIELDS, DEFAULT_INFO_FIELDS),
        'scoreFields': _clean_fields(raw.get('scoreFields'), SCORE_FIELDS, DEFAULT_SCORE_FIELDS),
        'note': str(raw.get('note') or '').strip()[:500],
        'page': clean_page(raw.get('page')),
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
