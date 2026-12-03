"""Số báo danh (SBD) của các cuộc thi do FermatTech sáng lập (chốt 03/12/2026).

- Chỉ áp dụng cho kỳ có BTC quốc tế là FT (FIMO, FIEO; sau này FIAIO, FISO).
- Mỗi học sinh một SBD cho cả năm học, dùng cho mọi vòng và mọi cuộc thi FT
  của năm đó; đăng ký thêm cuộc thi vẫn dùng lại SBD đã có.
- SBD = "FT" + 2 số cuối năm sinh + 4 số thứ tự đăng ký trong năm học
  (FT150478). Chưa có ngày sinh thì năm sinh = năm bắt đầu năm học − 5 − khối.
- Sửa ngày sinh sau khi đã cấp không đổi SBD. Lượt bị hủy để trống số đó;
  số thứ tự không bao giờ cấp lại.
- SBD đã có trên Sheet (đã nhập vào web theo từng vòng) được giữ nguyên;
  web chỉ điền vào ô SBD còn trống của vòng/đợt đã có ngày thi (học sinh đã
  được xếp thi); dòng giữ chỗ của vòng chưa xếp (chung kết…) để trống.
"""
import re
import unicodedata
from collections import Counter

from django.db import transaction

from authentication.models import SystemConfig
from .models import CandidateParticipation, ContestNumber, ExamSession, RoundResult
from .sheet_publication import session_academic_year

PREFIX = 'FT'
SBD_PATTERN = re.compile(r'^(?:FT|F)?(\d{2})(\d{4})$')
LOCK_KEY = 'contest-number-lock'


def is_ft_session(session):
    return str(session.organizer or '').strip().upper() == 'FT'


def ft_sessions(academic_year):
    return [s for s in ExamSession.objects.all() if is_ft_session(s) and session_academic_year(s) == academic_year]


def parse_sbd(value):
    """(năm sinh 2 số, số thứ tự) of an SBD written by hand or by the web."""
    match = SBD_PATTERN.match(re.sub(r'\s+', '', str(value or '')).upper().removesuffix('.0'))
    return (match.group(1), int(match.group(2))) if match else None


def format_sbd(birth_yy, sequence):
    return f'{PREFIX}{birth_yy}{sequence:04d}'


def birth_year_digits(candidate, academic_year):
    """2 số cuối năm sinh; không có ngày sinh thì tính theo khối lớp."""
    match = re.match(r'^(\d{4})', str(candidate.birth_date or '').strip())
    if match:
        return match.group(1)[2:]
    grade = re.match(r'^\d{1,2}$', str(candidate.grade or '').strip())
    start = re.match(r'^(\d{4})', academic_year or '')
    if grade and start:
        return str(int(start.group(1)) - 5 - int(grade.group(0)))[2:]
    return ''


def sheet_numbers(session_ids):
    """{candidate_id: Counter(core)} of SBDs already written in the rounds (mostly from the Sheet)."""
    found = {}
    rows = RoundResult.objects.filter(participation__session_id__in=session_ids).exclude(sbd='').values_list('participation__candidate_id', 'sbd')
    for candidate_id, sbd in rows:
        parsed = parse_sbd(sbd)
        if parsed:
            found.setdefault(candidate_id, Counter())[parsed] += 1
    return found


NOT_TAKING_PART = 'khong tham gia'


def not_taking_part(result):
    """"Không tham gia" in the round's eligibility: the pupil does not sit that round/batch."""
    text = ''.join(c for c in unicodedata.normalize('NFD', str(result.eligibility or '').casefold()) if unicodedata.category(c) != 'Mn').replace('đ', 'd')
    return re.sub(r'[^a-z]+', ' ', text).strip() == NOT_TAKING_PART


def high_water(academic_year):
    """Highest sequence ever given that year: a deleted pupil's number is never reused."""
    config = SystemConfig.objects.filter(key=LOCK_KEY).first()
    return int(((config.data or {}) if config else {}).get(academic_year, 0) or 0)


def remember_sequence(config, academic_year, sequence):
    data = dict(config.data or {})
    if sequence > int(data.get(academic_year, 0) or 0):
        config.data = data | {academic_year: sequence}
        config.save(update_fields=['data'])


def plan_numbers(academic_year):
    """What "Cấp SBD" would do for the year, without writing anything."""
    sessions = ft_sessions(academic_year)
    session_ids = [s.pk for s in sessions]
    existing = {n.candidate_id: n for n in ContestNumber.objects.filter(academic_year=academic_year)}
    used = {n.sequence: n.candidate_id for n in existing.values()}
    written = sheet_numbers(session_ids)
    participations = (CandidateParticipation.objects.filter(session_id__in=session_ids)
                      .select_related('candidate').order_by('created_at', 'pk'))
    order, candidates = [], {}
    for item in participations:
        if item.candidate_id not in candidates:
            candidates[item.candidate_id] = item.candidate
            order.append(item.candidate_id)
    adopt, conflicts, assign, missing = [], [], [], []
    taken = dict(used)
    for candidate_id, counts in written.items():
        if candidate_id in existing or candidate_id not in candidates:
            continue
        (yy, sequence), _ = counts.most_common(1)[0]
        if len(counts) > 1:
            conflicts.append({'code': candidates[candidate_id].code, 'name': candidates[candidate_id].name,
                              'reason': 'Nhiều SBD khác nhau trong các vòng: ' + ', '.join(format_sbd(*key) for key in counts)})
        if sequence in taken and taken[sequence] != candidate_id:
            conflicts.append({'code': candidates[candidate_id].code, 'name': candidates[candidate_id].name,
                              'reason': f'Số thứ tự {sequence:04d} đã thuộc học sinh khác; sẽ cấp số mới.'})
            continue
        taken[sequence] = candidate_id
        adopt.append({'candidateId': candidate_id, 'code': candidates[candidate_id].code, 'name': candidates[candidate_id].name,
                      'sbd': format_sbd(yy, sequence), 'sequence': sequence, 'birthYY': yy})
    adopted = {item['candidateId'] for item in adopt}
    next_sequence = max([high_water(academic_year), *taken, *(key[1] for counts in written.values() for key in counts)]) + 1
    for candidate_id in order:
        if candidate_id in existing or candidate_id in adopted:
            continue
        candidate = candidates[candidate_id]
        yy = birth_year_digits(candidate, academic_year)
        if not yy:
            missing.append({'code': candidate.code, 'name': candidate.name, 'reason': 'Chưa có ngày sinh và khối lớp.'})
            continue
        assign.append({'candidateId': candidate_id, 'code': candidate.code, 'name': candidate.name,
                       'sbd': format_sbd(yy, next_sequence), 'sequence': next_sequence, 'birthYY': yy})
        next_sequence += 1
    numbers = {n.candidate_id: n.sbd for n in existing.values()} | {i['candidateId']: i['sbd'] for i in adopt + assign}
    blanks = RoundResult.objects.filter(participation__session_id__in=session_ids, sbd='', participation__candidate_id__in=numbers).exclude(exam_date='').count()
    return {
        'academicYear': academic_year, 'sessions': [f'{s.code} · {s.name}' for s in sessions],
        'existing': len(existing), 'adopt': adopt, 'assign': assign, 'missing': missing, 'conflicts': conflicts,
        'roundsToFill': blanks, 'nextSequence': next_sequence,
    }


def _lock():
    SystemConfig.objects.get_or_create(key=LOCK_KEY, defaults={'data': {}})
    return SystemConfig.objects.select_for_update().get(key=LOCK_KEY)


def fill_new_round(result):
    """A round the pupil is scheduled for (đợt 2, chung kết…) gets their SBD if the cell is empty."""
    if result.sbd or not str(result.exam_date or '').strip() or not_taking_part(result):
        return
    participation = CandidateParticipation.objects.select_related('session').filter(pk=result.participation_id).first()
    if not participation or not is_ft_session(participation.session):
        return
    number = ContestNumber.objects.filter(academic_year=session_academic_year(participation.session), candidate_id=participation.candidate_id).first()
    if number:
        result.sbd = number.sbd
        result.save(update_fields=['sbd', 'updated_at'])


def fill_rounds(candidate_id, academic_year, sbd, session_ids=None):
    """Write the SBD into every empty SBD cell of the pupil's FT rounds that year."""
    session_ids = session_ids if session_ids is not None else [s.pk for s in ft_sessions(academic_year)]
    filled = 0
    for result in RoundResult.objects.filter(participation__candidate_id=candidate_id, participation__session_id__in=session_ids, sbd='').exclude(exam_date=''):
        if not_taking_part(result):
            continue
        result.sbd = sbd
        result.save(update_fields=['sbd', 'updated_at'])
        filled += 1
    return filled


def apply_numbers(academic_year):
    """Give every pupil of the year's FT sessions their SBD, then fill the rounds."""
    with transaction.atomic():
        config = _lock()
        plan = plan_numbers(academic_year)
        for item in plan['adopt'] + plan['assign']:
            ContestNumber.objects.create(academic_year=academic_year, candidate_id=item['candidateId'], sbd=item['sbd'],
                                         sequence=item['sequence'], birth_yy=item['birthYY'])
            remember_sequence(config, academic_year, item['sequence'])
        session_ids = [s.pk for s in ft_sessions(academic_year)]
        filled = sum(fill_rounds(n.candidate_id, academic_year, n.sbd, session_ids)
                     for n in ContestNumber.objects.filter(academic_year=academic_year))
    return plan | {'filled': filled}


def ensure_number(candidate, session):
    """SBD of a pupil registering for an FT session; created on the first registration of the year."""
    if not is_ft_session(session):
        return None
    academic_year = session_academic_year(session)
    if not academic_year:
        return None
    with transaction.atomic():
        config = _lock()
        number = ContestNumber.objects.filter(academic_year=academic_year, candidate=candidate).first()
        if not number:
            session_ids = [s.pk for s in ft_sessions(academic_year)]
            taken = set(ContestNumber.objects.filter(academic_year=academic_year).values_list('sequence', flat=True))
            written = sheet_numbers(session_ids)
            own = written.get(candidate.pk)
            if own:
                (yy, sequence), _ = own.most_common(1)[0]
                if sequence not in taken:
                    number = ContestNumber.objects.create(academic_year=academic_year, candidate=candidate, sbd=format_sbd(yy, sequence), sequence=sequence, birth_yy=yy)
                    remember_sequence(config, academic_year, sequence)
            if not number:
                yy = birth_year_digits(candidate, academic_year)
                if not yy:
                    return None
                sequence = max([high_water(academic_year), *taken, *(key[1] for counts in written.values() for key in counts)]) + 1
                number = ContestNumber.objects.create(academic_year=academic_year, candidate=candidate, sbd=format_sbd(yy, sequence), sequence=sequence, birth_yy=yy)
                remember_sequence(config, academic_year, sequence)
        fill_rounds(candidate.pk, academic_year, number.sbd)
    return number
