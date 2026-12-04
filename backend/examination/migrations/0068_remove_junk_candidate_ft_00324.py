"""Xóa hồ sơ rác FT-00324 và cho thí sinh mới nhận lại mã này (chủ dự án chốt 04/12/2026).

FT-00324 có họ tên là một dấu "`", không trường, không thuộc kỳ nào; được tạo
lúc 17:39 ngày 29/09/2026 từ một ô Sheet chỉ có ký tự đó, trước khi commit
13e9df57 (30/09) thêm kiểm tra họ tên ``valid_candidate_name``. Chỉ xóa khi hồ
sơ vẫn đúng là rác (họ tên không có chữ cái, không có lượt dự thi).
"""
from django.db import migrations

CODE = 'FT-00324'
REUSABLE_KEY = 'examination-reusable-candidate-codes'


def remove_junk(apps, schema_editor):
    Candidate = apps.get_model('examination', 'Candidate')
    CandidateParticipation = apps.get_model('examination', 'CandidateParticipation')
    SystemConfig = apps.get_model('authentication', 'SystemConfig')
    junk = Candidate.objects.filter(code=CODE).first()
    if junk is not None:
        if any(char.isalpha() for char in junk.name or '') or junk.session_ids or \
                CandidateParticipation.objects.filter(candidate_id=junk.pk).exists():
            return  # Not the junk profile any more: keep it and its code.
        junk.delete()
    if Candidate.objects.filter(code=CODE).exists():
        return
    config, _ = SystemConfig.objects.get_or_create(key=REUSABLE_KEY, defaults={'data': {}})
    codes = list((config.data or {}).get('codes') or [])
    if CODE not in codes:
        codes.append(CODE)
        config.data = dict(config.data or {}, codes=codes)
        config.save(update_fields=['data'])


class Migration(migrations.Migration):
    dependencies = [
        ('examination', '0067_sheet_name_change'),
        ('authentication', '0017_login_throttle'),
    ]
    operations = [migrations.RunPython(remove_junk, migrations.RunPython.noop)]
