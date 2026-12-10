"""Trang tra cứu FIEO theo mẫu mail hướng dẫn dự thi đợt 2 (chốt 10/12/2026).

Điền các mục mới của trang (thời lượng, lưu ý thiết bị và camera, phiếu báo lỗi,
tài liệu) khi còn trống; ghi chú dự thi chỉ thay khi vẫn là đoạn đặt ngày 10/12
trước khi có mail hướng dẫn. Không đụng tới kỳ khác hay các mục người dùng đã sửa.
"""
from django.db import migrations

KEY = 'candidate_lookup_settings'
SESSION = 'fieo-2026-2027'
OLD_NOTE_START = 'Thi trực tuyến trên hệ thống Quilgo, giám sát qua Google Meet. Giờ/ca thi cụ thể'
EXAM_NOTE = ('Thi trực tuyến trên hệ thống Quilgo, có giám sát qua Google Meet. Thí sinh chuẩn bị đủ 02 thiết bị và tham gia '
             'phòng Google Meet giám sát trước giờ bắt đầu ca thi 15 phút để điểm danh và kiểm tra thiết bị theo hướng dẫn '
             'của cán bộ giám sát. Bài thi chỉ mở trong ca thi; thí sinh cần hoàn thành và nộp bài trước khi hết giờ.')
DEVICE_NOTES = [
    'Thí sinh phải sử dụng đồng thời 02 thiết bị trong suốt ca thi.',
    'Thiết bị 1 – Máy tính làm bài: máy tính xách tay hoặc để bàn có camera, micro, loa hoặc tai nghe và Internet ổn định; '
    'đặt cố định trước mặt, camera ngang ngực, thấy rõ khuôn mặt, vai và phần thân trên.',
    'Thiết bị 2 – Camera giám sát: điện thoại hoặc máy tính bảng đặt cố định chếch bên hông, hơi phía sau thí sinh, '
    'thấy rõ màn hình máy tính, hai tay, giấy nháp và khu vực làm bài.',
    'Thí sinh chỉ làm bài trên máy tính; thiết bị 2 chỉ dùng để giám sát qua Google Meet.',
]
DOCUMENTS = [
    {'title': 'Hướng dẫn dự thi VLQG FIEO 2026–2027 (PDF)', 'url': 'https://drive.google.com/file/d/1XyITxrzK7Uj6qbElON-AHWKgfyqCkmp2/view'},
    {'title': 'Quy chế dự thi VLQG FIEO 2026–2027', 'url': 'https://drive.google.com/file/d/1jvCiSvjIoh9GIS4gsvuYQrB40I7lTBHh/view'},
]


def fill(apps, schema_editor):
    SystemConfig = apps.get_model('authentication', 'SystemConfig')
    config = SystemConfig.objects.filter(key=KEY).first()
    if not config or not isinstance(config.data, dict):
        return
    sessions = dict((config.data or {}).get('sessions') or {})
    fieo = sessions.get(SESSION)
    if not isinstance(fieo, dict):
        return
    page = dict(fieo.get('page') or {})
    if not page.get('duration'):
        page['duration'] = '60 phút'
    if not page.get('deviceNotes'):
        page['deviceNotes'] = DEVICE_NOTES
    if not page.get('reportLink'):
        page['reportLink'] = 'https://forms.gle/E5D5nkUCTmfKuWWh8'
    if not page.get('documents'):
        page['documents'] = DOCUMENTS
    if not page.get('examNote') or str(page.get('examNote')).startswith(OLD_NOTE_START):
        page['examNote'] = EXAM_NOTE
    sessions[SESSION] = {**fieo, 'page': page}
    config.data = {**config.data, 'sessions': sessions}
    config.save(update_fields=['data'])


class Migration(migrations.Migration):
    dependencies = [('examination', '0077_fieo_batch_two_rooms'), ('authentication', '0019_usersignature_full_name')]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
