"""Gộp hồ sơ trùng Phạm Khánh Ngân (THCS Giảng Võ, 8G6) sinh ra khi nhập danh sách trường (09/12/2026).

FT-01228 và FT-01229 cùng họ tên, lớp, CCCD và SĐT; ngày sinh chỉ khác vì
Google Sheets đảo ngày/tháng (16/12/2013 và 16/01/2013). Giữ FT-01228.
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
    if keep.name.strip() != drop.name.strip() or (keep.identity or '') != (drop.identity or '') or not keep.identity:
        return
    merge_candidates(KEEP, DROP, 'danh sách THCS Giảng Võ nhập hai lần (ngày sinh bị đảo ngày/tháng)')


class Migration(migrations.Migration):
    dependencies = [('examination', '0073_school_lookup_key')]
    operations = [migrations.RunPython(fix, migrations.RunPython.noop)]
