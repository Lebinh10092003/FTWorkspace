"""Gia hạn đăng ký vòng loại đợt 2 năm học 2026-2027 (chủ dự án chốt 03/12/2026).

FIMO đợt 2 (thi 06/12/2026) nhận đăng ký đến hết 03/12/2026; FIEO đợt 2 (thi
13/12/2026) đến hết thứ Ba 08/12/2026. Form đăng ký và việc xếp đợt tự động
đọc hạn này, nên học sinh đăng ký trong hạn được xếp đợt 2 thay vì đợt 3.
"""
from django.db import migrations

DEADLINES = {
    'fimo-2026-2027': ('2026-12-06', '2026-12-03'),
    'fieo-2026-2027': ('2026-12-13', '2026-12-08'),
}


def extend(apps, schema_editor):
    ExamSession = apps.get_model('examination', 'ExamSession')
    for session_id, (exam_day, deadline) in DEADLINES.items():
        session = ExamSession.objects.filter(pk=session_id).first()
        if not session or not session.rounds:
            continue
        rounds = list(session.rounds)
        changed = False
        first = rounds[0] if rounds and isinstance(rounds[0], dict) else None
        for slot in (first or {}).get('slots') or []:
            if isinstance(slot, dict) and str(slot.get('date') or '')[:10] == exam_day and slot.get('registrationDeadline') != deadline:
                slot['registrationDeadline'] = deadline
                changed = True
        if changed:
            session.rounds = rounds
            session.save(update_fields=['rounds'])


class Migration(migrations.Migration):
    dependencies = [('examination', '0065_contestnumber')]
    operations = [migrations.RunPython(extend, migrations.RunPython.noop)]
