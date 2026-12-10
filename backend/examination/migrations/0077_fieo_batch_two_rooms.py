"""FIEO đợt 2 (13/12/2026): hai ca và chia phòng theo phương án Khảo thí (chốt 10/12/2026).

Ca 1 (09:00-10:00) 8 phòng, Ca 2 (10:30-11:30) 9 phòng, theo cụm khối:
Ca 1 P01 K2+K3 · P02 K3 · P03–P07 K6+K7+K8 · P08 K8+K9;
Ca 2 P01 K1 · P02–P03 K4+K5 · P04–P09 K6+K7. Chỉ khối 6, 7 thi cả hai ca; nhóm
trường K6/K7 thi cùng một ca. Danh sách thí sinh từng phòng (mã kết quả vòng
thi) nằm trong 0077_fieo_batch_two_rooms.json.

Tách lịch đợt 2 thành Ca 1 / Ca 2 như FIMO (0071), tạo phòng (link Meet lấy từ
phòng 01–08 của đợt 1; phòng 09 Ca 2 chưa có link), mở một ca coi thi cho mỗi
phòng, xếp thí sinh và đưa các hồ sơ vào hàng đợi ghi Sheet. Chỉ xếp lượt còn ở
đợt 2 và chưa có phòng; chạy lại không làm gì thêm.
"""
import json
import re
import secrets
import uuid
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from django.db import migrations

SESSION = 'fieo-2026-2027'
DAY = 'round-national-day-2'
CA2 = 'round-national-day-2-ca-2'
DATE = (2026, 12, 13)
CA = {
    1: {'occurrence': DAY, 'label': 'Ca 1', 'slot_time': '09:00-10:00', 'time': '9:00-10:00', 'start': (9, 0), 'end': (10, 0)},
    2: {'occurrence': CA2, 'label': 'Ca 2', 'slot_time': '10:30-11:30', 'time': '10:30-11:30', 'start': (10, 30), 'end': (11, 30)},
}
PLAN_FILE = Path(__file__).with_suffix('.json')
VN = ZoneInfo('Asia/Ho_Chi_Minh')


def load_plan():
    data = json.loads(PLAN_FILE.read_text(encoding='utf-8'))
    return {int(ca): {int(num): ids for num, ids in rooms.items()} for ca, rooms in data.items()}


def apply(apps, plan):
    ExamSession = apps.get_model('examination', 'ExamSession')
    ExamRoom = apps.get_model('examination', 'ExamRoom')
    RoundResult = apps.get_model('examination', 'RoundResult')
    Shift = apps.get_model('examination', 'ExamInvigilationShift')
    Outbox = apps.get_model('examination', 'SessionSheetOutbox')
    Sheet = apps.get_model('examination', 'ExaminationSheet')
    session = ExamSession.objects.filter(pk=SESSION).first()
    if not session or not session.rounds:
        return
    rounds = list(session.rounds)
    position = next((i for i, item in enumerate(rounds) if isinstance(item, dict)
                     and any(isinstance(s, dict) and s.get('id') == DAY for s in item.get('slots') or [])), None)
    if position is None:
        return
    entry = dict(rounds[position])
    slots = list(entry.get('slots') or [])
    if any(isinstance(s, dict) and s.get('id') == CA2 for s in slots):
        return  # Đã tách ca.
    if ExamRoom.objects.filter(session=session, occurrence_id__in=[DAY, CA2]).exists():
        return  # Đã có phòng do người khác tạo: không ghi đè.
    planned = [rid for rooms in plan.values() for ids in rooms.values() for rid in ids]
    if not RoundResult.objects.filter(pk__in=planned, participation__session=session, occurrence_id=DAY).exists():
        return  # Không phải dữ liệu thật của kỳ (DB mới, DB test): không tách ca, không tạo phòng.
    index = next(i for i, s in enumerate(slots) if isinstance(s, dict) and s.get('id') == DAY)
    slots[index:index + 1] = [dict(slots[index], label=CA[1]['label'], time=CA[1]['slot_time']),
                              dict(slots[index], id=CA2, label=CA[2]['label'], time=CA[2]['slot_time'])]
    entry['slots'] = slots
    rounds[position] = entry
    session.rounds = rounds
    session.save(update_fields=['rounds'])

    round_id, round_name = str(entry.get('id') or ''), str(entry.get('name') or '')
    links = {}
    for room in ExamRoom.objects.filter(session=session, occurrence_id='round-national-day-1').exclude(link=''):
        match = re.search(r'Room\s*0*(\d+)\s*$', room.room_number or '')
        if match:
            links.setdefault(int(match.group(1)), room.link)

    seated, candidates = 0, set()
    for ca, rooms in sorted(plan.items()):
        info = CA[ca]
        starts = datetime(*DATE, *info['start'], tzinfo=VN)
        ends = datetime(*DATE, *info['end'], tzinfo=VN)
        for number, result_ids in sorted(rooms.items()):
            name = f'Phòng thi {number:02d}'
            link = links.get(number, '')
            room = ExamRoom.objects.create(
                session=session, round_id=round_id, occurrence_id=info['occurrence'], round_name=round_name,
                common_name='Phòng thi', room_number=name, label=name, mode='ONLINE', link=link,
                allocation_strategy='BALANCED', position=number, created_by='Chia phòng FIEO đợt 2 (10/12/2026)')
            Shift.objects.create(
                session=session, exam_room=room, occurrence_id=info['occurrence'], round_name=round_name,
                label=info['label'], room_number=name, room_link=link, starts_at=starts, ends_at=ends,
                guest_token=secrets.token_urlsafe(24), enabled=True)
            pending = RoundResult.objects.filter(pk__in=result_ids, participation__session=session,
                                                 occurrence_id=DAY, exam_room__isnull=True)
            candidates.update(pending.values_list('participation__candidate_id', flat=True))
            seated += pending.update(
                exam_room=room, occurrence_id=info['occurrence'], time_slot=info['time'], room_name=name,
                mode='Trực tuyến', location=f'{name}: {link}' if link else name)

    # Web → Sheet: giờ, phòng của từng hồ sơ ra tab khảo thí; file phân phòng viết lại.
    if Sheet.objects.filter(session_id=SESSION, stage__in=['session-output', 'registration-source']).exclude(url='').exists():
        for candidate_id in candidates:
            Outbox.objects.update_or_create(candidate_id=str(candidate_id), session_id=SESSION,
                                            defaults={'revision': uuid.uuid4(), 'attempts': 0, 'last_error': ''})
    Sheet.objects.filter(session_id=SESSION, stage='room-output').exclude(url='').update(last_content_fingerprint='')
    return seated


def seat(apps, schema_editor):
    apply(apps, load_plan())


class Migration(migrations.Migration):
    dependencies = [('examination', '0076_practice_test_link')]
    operations = [migrations.RunPython(seat, migrations.RunPython.noop)]
