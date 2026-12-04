"""FIMO đợt 2 (06/12/2026) tổ chức 2 ca như đợt 1 (chủ dự án chốt 04/12/2026).

Đợt 1 có hai lịch cùng ngày (Ca 1 09:00-10:00, Ca 2 10:30-11:30), mỗi ca một
bộ phòng (cùng link Meet) và mỗi ca × phòng một ca coi thi. Đợt 2 đang là một
lịch chung: tách thành Ca 1 / Ca 2, nhân bộ phòng cho Ca 2 và chuyển các em
thi 10:30-11:30 sang phòng Ca 2. Phòng, giờ và link ghi trên Sheet không đổi,
nên không ghi lại tab Sheet (dùng update, không phát tín hiệu).
"""
from django.db import migrations

SESSION = 'fimo-2026-2027'
DAY = 'round-national-day-2'
CA2 = 'round-national-day-2-ca-2'
CA2_TIMES = {'10:30-11:30', '10:30 - 11:30', '10:30–11:30'}


def split(apps, schema_editor):
    ExamSession = apps.get_model('examination', 'ExamSession')
    ExamRoom = apps.get_model('examination', 'ExamRoom')
    RoundResult = apps.get_model('examination', 'RoundResult')
    session = ExamSession.objects.filter(pk=SESSION).first()
    if not session or not session.rounds:
        return
    rounds = list(session.rounds)
    first = rounds[0]
    slots = list(first.get('slots') or [])
    if any(slot.get('id') == CA2 for slot in slots if isinstance(slot, dict)):
        return  # Already split.
    index = next((i for i, slot in enumerate(slots) if isinstance(slot, dict) and slot.get('id') == DAY), None)
    if index is None:
        return
    ca1 = dict(slots[index], label='Ca 1', time='09:00-10:00')
    ca2 = dict(slots[index], id=CA2, label='Ca 2', time='10:30-11:30')
    slots[index:index + 1] = [ca1, ca2]
    first['slots'] = slots
    rounds[0] = first
    session.rounds = rounds
    session.save(update_fields=['rounds'])

    twins = {}
    for room in ExamRoom.objects.filter(session=session, occurrence_id=DAY).order_by('position', 'room_number'):
        twin = ExamRoom.objects.create(
            session=session, round_id=room.round_id, occurrence_id=CA2, round_name=room.round_name,
            common_name=room.common_name, room_number=room.room_number, label=room.label, mode=room.mode,
            location=room.location, link=room.link, exam_link=room.exam_link,
            allocation_strategy=room.allocation_strategy, capacity=room.capacity, position=room.position,
            created_by='Tách ca 2 FIMO đợt 2')
        twins[room.pk] = twin
    results = RoundResult.objects.filter(participation__session=session, occurrence_id=DAY)
    for result in results.only('pk', 'time_slot', 'exam_room_id'):
        if str(result.time_slot or '').strip() not in CA2_TIMES:
            continue
        twin = twins.get(result.exam_room_id)
        RoundResult.objects.filter(pk=result.pk).update(occurrence_id=CA2, **({'exam_room': twin} if twin else {}))


class Migration(migrations.Migration):
    dependencies = [('examination', '0070_merge_school_import_duplicates')]
    operations = [migrations.RunPython(split, migrations.RunPython.noop)]
