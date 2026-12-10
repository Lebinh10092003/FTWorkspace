"""Tạm tắt tra cứu điểm trên trang /khaothi/thongtinthisinh (chốt 10/12/2026).

Chỉ đổi cờ "score" của các kỳ đang bật; tra cứu thông tin, cột hiển thị và nội
dung trang giữ nguyên. Bật lại ở Khảo thí → Tra cứu thí sinh.
"""
from django.db import migrations


def pause(apps, schema_editor):
    SystemConfig = apps.get_model('authentication', 'SystemConfig')
    config = SystemConfig.objects.filter(key='candidate_lookup_settings').first()
    if not config or not isinstance(config.data, dict):
        return
    sessions = dict((config.data or {}).get('sessions') or {})
    changed = False
    for key, value in sessions.items():
        if isinstance(value, dict) and value.get('score'):
            sessions[key] = {**value, 'score': False}
            changed = True
    if changed:
        config.data = {**config.data, 'sessions': sessions}
        config.save(update_fields=['data'])


class Migration(migrations.Migration):
    dependencies = [('examination', '0078_fieo_lookup_page_like_mail')]
    operations = [migrations.RunPython(pause, migrations.RunPython.noop)]
