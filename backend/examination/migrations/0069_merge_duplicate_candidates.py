"""Gộp 13 cặp hồ sơ trùng (chủ dự án chốt 04/12/2026: "gộp hết, thông tin lấy theo hợp lý hơn").

Giữ mã đang dùng năm học 2026-2027; chỉ gộp khi hai hồ sơ vẫn trùng họ tên và
ngày sinh. Nguyên nhân từng nhóm ghi trong AGENTS.md.
"""
import unicodedata

from django.db import migrations

PAIRS = [
    # (giữ, gộp vào, ghi chú)
    ('FT-00284', 'FT-00998', 'đăng ký FIEO hai lần qua danh sách THCS Thành Công'),
    ('FT-00399', 'FT-00173', 'hồ sơ năm trước Trương Công Giai 6A4'),
    ('FT-00412', 'FT-00277', 'hồ sơ năm trước Trương Công Giai 6A4'),
    ('FT-00397', 'FT-00275', 'hồ sơ năm trước Trương Công Giai 6A4'),
    ('FT-00402', 'FT-00273', 'hồ sơ năm trước Trương Công Giai 6A4'),
    ('FT-00400', 'FT-00168', 'hồ sơ năm trước Trương Công Giai 6A4'),
    ('FT-00997', 'FT-00458', 'danh sách Thành Công ghi số không phải CCCD'),
    ('FT-00996', 'FT-00459', 'danh sách Thành Công ghi số không phải CCCD'),
    ('FT-00988', 'FT-00001', 'danh sách Thành Công ghi số không phải CCCD'),
    ('FT-00804', 'FT-00451', 'cùng CCCD, hồ sơ năm trước'),
    ('FT-00792', 'FT-00452', 'hồ sơ năm nay ghi CCCD của phụ huynh'),
    ('FT-00199', 'FT-00292', 'SIMO/SIEO năm trước nhập thành hai hồ sơ'),
    ('FT-00167', 'FT-00268', 'SIMO/SIEO năm trước nhập thành hai hồ sơ'),
]


def key(value):
    text = unicodedata.normalize('NFD', str(value or '').casefold().replace(chr(273), 'd'))
    return ' '.join(''.join(char for char in text if not unicodedata.combining(char)).split())


def merge(apps, schema_editor):
    from examination.candidate_merge import merge_candidates
    from examination.models import Candidate
    for keep_code, drop_code, note in PAIRS:
        keep = Candidate.objects.filter(code=keep_code).first()
        drop = Candidate.objects.filter(code=drop_code).first()
        if not keep or not drop:
            continue
        if key(keep.name) != key(drop.name) or (keep.birth_date or '') != (drop.birth_date or ''):
            continue  # No longer the same pupil on the record: leave both.
        merge_candidates(keep_code, drop_code, note)


class Migration(migrations.Migration):
    dependencies = [('examination', '0068_remove_junk_candidate_ft_00324')]
    operations = [migrations.RunPython(merge, migrations.RunPython.noop)]
