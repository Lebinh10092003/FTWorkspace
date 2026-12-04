"""Gộp 4 hồ sơ trùng sinh ra khi nhập TH Hoàng Diệu và THCS Xuân Phương (04/12/2026).

TH Hoàng Diệu: các dòng 20, 21, 24 chỉ có họ tên (không ngày sinh, CCCD, liên
lạc) nên không ghép được hồ sơ đã có. THCS Xuân Phương: Chu Bảo Ngọc ghi năm
sinh 2024 (web đã sửa 2014). Sửa năm sinh vô lý của Lê Thu Giang theo khối
(2021 − 6 = 2015) và bổ sung lớp 1A5 cho Lê Đan Thư theo danh sách trường.
"""
import unicodedata

from django.db import migrations

PAIRS = [
    ('FT-01133', 'FT-01288', 'dòng chỉ có họ tên trong danh sách TH Hoàng Diệu'),
    ('FT-01273', 'FT-01289', 'dòng chỉ có họ tên trong danh sách TH Hoàng Diệu'),
    ('FT-01134', 'FT-01291', 'dòng chỉ có họ tên trong danh sách TH Hoàng Diệu'),
    ('FT-01242', 'FT-01279', 'danh sách THCS Xuân Phương ghi năm sinh 2024'),
]


def key(value):
    text = unicodedata.normalize('NFD', str(value or '').casefold().replace(chr(273), 'd'))
    return ' '.join(''.join(char for char in text if not unicodedata.combining(char)).split())


def fix(apps, schema_editor):
    from examination.candidate_merge import merge_candidates
    from examination.models import Candidate
    for keep_code, drop_code, note in PAIRS:
        keep = Candidate.objects.filter(code=keep_code).first()
        drop = Candidate.objects.filter(code=drop_code).first()
        if not keep or not drop or key(keep.name) != key(drop.name):
            continue
        # Same pupil: the dropped copy has no birth date, or the same day and month.
        if drop.birth_date and (drop.birth_date or '')[4:] != (keep.birth_date or '')[4:]:
            continue
        merge_candidates(keep_code, drop_code, note)
    giang = Candidate.objects.filter(code='FT-01287', birth_date='2026-02-10').first()
    if giang:
        giang.birth_date = '2015-02-10'
        giang.save()  # Signals send the corrected date to the session tabs.
    thu = Candidate.objects.filter(code='FT-01293').first()
    if thu and not thu.class_name:
        thu.class_name, thu.grade = '1A5', thu.grade or '1'
        thu.save()


class Migration(migrations.Migration):
    dependencies = [('examination', '0069_merge_duplicate_candidates')]
    operations = [migrations.RunPython(fix, migrations.RunPython.noop)]
