"""Vòng loại FIEO 2026-2027 chấm trên thang 100 (chốt 10/12/2026).

Đề Quilgo của đợt 2 được chia điểm tổng 100 (khối 1–5: 2,5 điểm/câu; khối 6–9:
câu 1–38 một điểm, 39–42 1,5 điểm, 43–70 hai điểm), cùng thang với điểm đợt 1
("87,5/100"). Khai "Điểm tối đa" = 100 để bài nộp Quilgo qua Zapier ghi "x/100"
và "x%". Chỉ điền khi vòng còn trống, không đụng mốc đạt hay ngày công bố.
"""
from django.db import migrations

SESSION = 'fieo-2026-2027'
ROUND = 'round-national'


def fill(apps, schema_editor):
    ExamSession = apps.get_model('examination', 'ExamSession')
    session = ExamSession.objects.filter(id=SESSION).first()
    if not session or not isinstance(session.rounds, list):
        return
    changed = False
    rounds = []
    for item in session.rounds:
        if isinstance(item, dict) and item.get('id') == ROUND and not str(item.get('maxScore') or '').strip():
            item = {**item, 'maxScore': '100'}
            changed = True
        rounds.append(item)
    if changed:
        session.rounds = rounds
        session.save(update_fields=['rounds'])


class Migration(migrations.Migration):
    dependencies = [('examination', '0079_pause_score_lookup')]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
