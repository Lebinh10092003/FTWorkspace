"""Gộp Phạm Khánh Ngân (THCS Giảng Võ, 8G6): 0074 bỏ qua vì CCCD hai bản khác nhau (09/12/2026).

Một bản ghi CCCD "000131…" (nhập lệch số), bản kia "001313…" đúng mẫu CCCD Hà
Nội năm sinh 2013. Cùng họ tên, lớp, SĐT và email nên là một học sinh; gộp
giữ FT-01228, ``merged_profile`` chọn CCCD hợp lệ (``plausible_identity``).
"""
from django.db import migrations

KEEP, DROP = 'FT-01228', 'FT-01229'


def fix(apps, schema_editor):
    from examination.candidate_merge import merge_candidates
    from examination.models import Candidate
    keep = Candidate.objects.filter(code=KEEP).first()
    drop = Candidate.objects.filter(code=DROP).first()
    if not keep or not drop:
        return
    same = [(keep.name or '').strip() == (drop.name or '').strip(),
            (keep.class_name or '') == (drop.class_name or ''),
            bool(keep.phone) and keep.phone == drop.phone,
            bool(keep.email) and keep.email == drop.email]
    if all(same):
        merge_candidates(KEEP, DROP, 'danh sách THCS Giảng Võ nhập hai lần (CCCD và ngày sinh ghi lệch)')


class Migration(migrations.Migration):
    dependencies = [('examination', '0074_merge_pham_khanh_ngan')]
    operations = [migrations.RunPython(fix, migrations.RunPython.noop)]
