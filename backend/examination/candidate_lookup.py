"""Trang công khai /khaothi/thongtinthisinh (chốt 08/12/2026).

Hai cổng, mỗi cổng hai nút "Tra cứu thông tin dự thi" và "Tra cứu điểm":

* Học sinh/Phụ huynh: họ tên và ngày sinh hoặc SBD; tra cứu điểm cần cả hai định danh.
* Nhà trường: mã khóa của trường, xem học sinh thuộc nhóm trường đã đăng ký
  (``CandidateParticipation.school_registration.partner_id``), xuất Excel ở
  giao diện.

Điểm của một vòng chỉ hiện từ ngày thi + 3 ngày (hoặc ngày công bố khai
trong cấu hình vòng, nếu muộn hơn). Mọi lượt tra cứu bị giới hạn theo IP.
"""
import datetime
import hashlib
import re
import secrets

from django.core.cache import caches
from django.db.models import Prefetch
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from authentication.login_throttle import client_ip
from authentication.permissions import IsAuthenticated, request_role

from .contest_number import not_taking_part
from .models import Candidate, CandidateParticipation, Competition, RoundResult, SchoolLookupKey
from .lookup_settings import DEFAULT_INFO_FIELDS, DEFAULT_SCORE_FIELDS, clean_url, lookup_settings, session_settings
from .registration_batch import batch_days, result_batch_day
from .round_scoring import round_config, score_release_date
from .sync import clean_txt, format_sheet_date, normalise_str, parse_dob, parse_exam_date

EMAIL = re.compile(r'[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+')
KEY_ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
RATE_WINDOW = 600
MAX_REQUESTS = 60
MAX_FAILURES = 15
NOT_FOUND = ('Không tìm thấy thí sinh khớp với họ tên và ngày sinh (hoặc số báo danh) đã nhập trong cuộc thi này. '
             'Vui lòng kiểm tra lại các thông tin này.')
NOT_REGISTERED = 'Không tìm thấy thí sinh này trong danh sách của cuộc thi đã chọn. Vui lòng kiểm tra lại ô Cuộc thi.'
FIELD_LABELS = {'name': 'Họ và tên', 'birthDate': 'Ngày sinh', 'sbd': 'Số báo danh', 'phone': 'Số điện thoại', 'email': 'Email'}


def _throttle():
    # Bộ đếm dùng chung cho mọi worker gunicorn (LocMem riêng từng worker sẽ nhân giới hạn lên).
    return caches['lookup_throttle']


def _client_key(request, kind):
    return f'candidate-lookup:{kind}:' + hashlib.sha256(client_ip(request).encode('utf-8')).hexdigest()


def _bump(key):
    throttle = _throttle()
    if throttle.add(key, 1, timeout=RATE_WINDOW):
        return 1
    try:
        return throttle.incr(key)
    except ValueError:
        throttle.set(key, 1, timeout=RATE_WINDOW)
        return 1


def _limited(request):
    if (_throttle().get(_client_key(request, 'fail')) or 0) >= MAX_FAILURES or _bump(_client_key(request, 'all')) > MAX_REQUESTS:
        return Response({'error': 'Bạn đã tra cứu quá nhiều lần. Vui lòng thử lại sau 10 phút.'},
                        status=status.HTTP_429_TOO_MANY_REQUESTS)
    return None


def _failed(request, message, code=status.HTTP_404_NOT_FOUND, **extra):
    _bump(_client_key(request, 'fail'))
    return Response({'error': message, **extra}, status=code)


def _digits(value):
    """Số điện thoại về dạng 0xxxxxxxxx: nhận +84, 0084, +84 (0), thiếu số 0 đầu, dấu chấm/cách/gạch."""
    digits = re.sub(r'\D', '', str(value or ''))
    digits = re.sub(r'^00(?=84)', '', digits)
    if digits.startswith('84') and len(digits) in (11, 12):
        digits = digits[2:]
    return '0' + digits if len(digits) == 9 and not digits.startswith('0') else digits


def _phones(value):
    return {_digits(part) for part in re.split(r'[,;/\n]|\s{2,}|\s[-–]\s', str(value or '')) if len(_digits(part)) >= 9}


def _mailbox(value):
    """Địa chỉ để so sánh: Gmail bỏ qua dấu chấm và phần sau dấu "+" (ten.ho@ = tenho@)."""
    local, _, domain = str(value or '').strip().lower().partition('@')
    if domain in ('gmail.com', 'googlemail.com'):
        local, domain = local.split('+')[0].replace('.', ''), 'gmail.com'
    return f'{local}@{domain}'


def _sbd_key(value):
    """"ft 150609", "FT-150609" và "150609" là cùng một số báo danh."""
    return re.sub(r'[^a-z0-9]', '', str(value or '').casefold()).removeprefix('ft')


def _compare(candidate, entered, sbds, mode):
    """(ô đúng, ô sai, ô mà hồ sơ chưa có dữ liệu để so) của một hồ sơ với thông tin đã nhập."""
    right, wrong, unknown = [], [], []
    emails = {_mailbox(item) for item in EMAIL.findall(candidate.email or '')}
    known = {'name': {normalise_str(candidate.name)}, 'birthDate': {parse_dob(candidate.birth_date)} - {None, ''},
             'sbd': sbds, 'phone': _phones(candidate.phone), 'email': emails}
    for field, value in entered.items():
        if not value:
            continue
        # Tra cứu điểm phải khớp cả ngày sinh và SBD, hồ sơ thiếu thì không coi là khớp.
        if not known[field] and not (mode == 'score' and field in ('birthDate', 'sbd')):
            unknown.append(field)
        else:
            (right if value in known[field] else wrong).append(field)
    return right, wrong, unknown


def _identified(right):
    """Đúng hai trong ba: họ tên, ngày sinh, SBD — đủ để chỉ ra ô còn lại bị sai."""
    return len({'name', 'birthDate', 'sbd'} & set(right)) >= 2


def _field_errors(wrong):
    return {field: f'{FIELD_LABELS[field]} không khớp với hồ sơ đăng ký.' for field in wrong}


def _mismatch_message(right, wrong, mode):
    identity = ' và '.join({**FIELD_LABELS, 'name': 'Họ tên'}[field].lower() for field in ('name', 'birthDate', 'sbd') if field in right)
    labels = ', '.join(FIELD_LABELS[field] for field in wrong)
    required = {'name', 'birthDate', 'sbd'} if mode == 'score' else {'name'}
    advice = 'Vui lòng kiểm tra lại.' if required & set(wrong) else 'Vui lòng sửa lại hoặc để trống ô này.' if len(wrong) == 1 \
        else 'Vui lòng sửa lại hoặc để trống các ô này.'
    return f'{identity[:1].upper()}{identity[1:]} đã đúng, nhưng {labels} chưa khớp với hồ sơ đăng ký. {advice}'


def _date(value):
    """dd/mm/yyyy for exam days (any year) and birth dates."""
    exam_day = parse_exam_date(value)
    if exam_day:
        return f'{exam_day[8:10]}/{exam_day[5:7]}/{exam_day[:4]}'
    return format_sheet_date(value) if clean_txt(value) else ''


def _competitions():
    return {item.id: item for item in Competition.objects.all()}


def _exam_day(result):
    value = parse_exam_date(result.exam_date)
    return datetime.date.fromisoformat(value) if value else None


def batch_label(result, config):
    """"Đợt k" khi vòng thi chia nhiều đợt (FIMO, FIEO); vòng một ngày thi thì để trống."""
    days = batch_days(config)
    if len(days) < 2:
        return ''
    day = result_batch_day(result, config or {})
    return f'Đợt {days.index(day) + 1}' if day in days else ''


# Link, tài khoản, mật khẩu chỉ dùng cho đợt sắp thi; đợt đã thi không còn hiện.
EXAM_ACCESS_FIELDS = ('link', 'account', 'password', 'meet')
MEET_LINK = re.compile(r'(?:https?://)?meet\.google\.com/[a-z0-9-]+', re.I)


def meet_link(result):
    """Link Google Meet giám sát của phòng thi (link phòng, hoặc link trong "Địa điểm/Phòng thi")."""
    room = result.exam_room if result.exam_room_id else None
    for text in ((room.link if room else ''), result.location):
        match = MEET_LINK.search(str(text or ''))
        if match:
            link = match.group(0)
            return link if link.lower().startswith('http') else f'https://{link}'
    return ''


def shift_label(result, config):
    """'Ca 1' khi đợt chia nhiều ca trong ngày (FIMO, FIEO đợt 2)."""
    for slot in (config or {}).get('slots') or []:
        if isinstance(slot, dict) and str(slot.get('id') or '') == str(result.occurrence_id or ''):
            return str(slot.get('label') or '').strip()
    return ''


def _round_payload(result, session, mode, today, *, private=True, settings=None):
    """One round/batch as shown on the lookup page; only the columns enabled for the session.

    ``status``: tra cứu thông tin → ``upcoming`` (chưa thi hoặc chưa xếp ngày) / ``past``;
    tra cứu điểm → ``upcoming`` (chưa đến ngày thi) / ``pending`` (chờ công bố) / ``released``.
    """
    settings = settings or {}
    config = round_config(session, result.round_id)
    day = _exam_day(result)
    room = result.room_name or (result.exam_room.label if result.exam_room_id and result.exam_room else '') or result.location
    link = clean_url(result.link)
    if not link and result.exam_room_id:
        link = clean_url(result.exam_room.exam_link)
    values = {
        'sbd': result.sbd, 'date': _date(result.exam_date), 'time': result.time_slot, 'mode': result.mode, 'room': room,
        'link': link, 'account': result.account, 'password': result.password, 'eligibility': result.eligibility,
    }
    row = {'round': result.round_name, 'batch': batch_label(result, config), 'sbd': result.sbd, 'date': values['date']}
    if mode == 'info':
        past = bool(day and day < today)
        row['status'] = 'past' if past else 'upcoming'
        fields = settings.get('infoFields', DEFAULT_INFO_FIELDS)
        # Trường không bao giờ thấy mật khẩu làm bài của học sinh.
        row.update({field: values[field] for field in fields if field in values and (private or field != 'password')
                    and not (past and field in EXAM_ACCESS_FIELDS)})
        # Theo mẫu mail hướng dẫn dự thi: ca thi đi cùng giờ thi, phòng đi cùng link Meet giám sát.
        if 'time' in fields and shift_label(result, config):
            row['shift'] = shift_label(result, config)
        if 'room' in fields and not past and meet_link(result):
            row['meet'] = meet_link(result)
        if 'sbd' not in fields:
            row.pop('sbd', None)
        return row
    release = score_release_date(config, result.exam_date)
    released = bool(release and today >= release)
    row['status'] = 'released' if released else 'upcoming' if day and day > today else 'pending'
    row.update({'released': released, 'releaseDate': release.strftime('%d/%m/%Y') if release else ''})
    if released:
        scores = {'attendance': result.attendance, 'score': result.score, 'scoreRate': result.score_rate,
                  'rank': result.rank, 'result': result.result}
        row.update({field: scores[field] for field in settings.get('scoreFields', DEFAULT_SCORE_FIELDS) if field in scores})
    return row


def _shown(result, mode):
    if not_taking_part(result):
        return False
    if mode == 'score':
        return bool(clean_txt(result.exam_date))
    return any(clean_txt(value) for value in (result.exam_date, result.time_slot, result.sbd, result.link, result.room_name, result.location))


def _participation_payload(participation, competitions, mode, today, *, private=True):
    session = participation.session
    competition = competitions.get(session.competition_id)
    settings = session_settings(session.id) or {}
    results = sorted((item for item in participation.round_results.all() if _shown(item, mode)),
                     key=lambda r: (_exam_day(r) or datetime.date.max, r.round_name))
    rounds = [_round_payload(item, session, mode, today, private=private, settings=settings) for item in results]
    if mode == 'info':
        # Đợt sắp thi lên đầu (gần nhất trước), các đợt đã thi xếp sau, mới nhất trước.
        upcoming = [row for row in rounds if row['status'] == 'upcoming']
        rounds = upcoming + [row for row in reversed(rounds) if row['status'] == 'past']
    payload = {
        'competition': (competition.name if competition else '') or session.code,
        'competitionCode': session.code, 'session': session.name,
        'registrationUnit': participation.registration_unit, 'rounds': rounds,
    }
    if mode == 'info' and private:
        from .lookup_corrections import correction_token

        payload['correctionToken'] = correction_token(participation)
        local_time = timezone.localtime().time()
        # Trang tra cứu thông tin theo mẫu mail xác nhận: nội dung chung của kỳ và link thi thử riêng còn hạn.
        payload['page'] = settings.get('page') or {}
        payload['practice'] = [
            {'title': link.title or f'Bài thi thử số {link.position}', 'url': link.url,
             'until': link.available_until.strftime('%d/%m/%Y') if link.available_until else '',
             'untilTime': link.available_until_time.strftime('%H:%M') if link.available_until_time else ''}
            for link in participation.practice_links.all()
            if not link.available_until or link.available_until > today or (
                link.available_until == today and (not link.available_until_time or local_time < link.available_until_time)
            )]
    return payload


def _participations():
    return CandidateParticipation.objects.select_related('session', 'candidate').prefetch_related(
        Prefetch('round_results', queryset=RoundResult.objects.select_related('exam_room')), 'practice_links')


def _session_filter(data):
    return clean_txt(data.get('sessionId'))[:255]


@api_view(['GET'])
@authentication_classes([])
@permission_classes([AllowAny])
def lookup_competitions(request):
    """Các kỳ thi có thí sinh; người tra cứu bắt buộc chọn một cuộc thi (chốt 08/12/2026)."""
    from .models import ExamSession
    competitions = _competitions()
    settings = lookup_settings()
    enabled = {key for key, value in settings.items() if value['info'] or value['score']}
    items = []
    for session in ExamSession.objects.filter(id__in=enabled).order_by('sort_key'):
        competition = competitions.get(session.competition_id)
        items.append({'sessionId': session.id, 'code': session.code,
                      'name': (competition.name if competition else '') or session.code, 'session': session.name,
                      'modes': [mode for mode in ('info', 'score') if settings[session.id][mode]],
                      'note': settings[session.id]['note']})
    # Dải quảng cáo trên trang chỉ gồm các kỳ được đánh dấu (chốt 10/12/2026: FIMO, FIEO, SCO Cycle 2).
    promo = sorted(key for key, value in settings.items() if value.get('promo'))
    return Response({'competitions': items, 'promoSessions': promo})


def _mode_refused(data, mode):
    settings = session_settings(_session_filter(data))
    if not settings or not (settings['score'] if mode == 'score' else settings['info']):
        label = 'tra cứu điểm' if mode == 'score' else 'tra cứu thông tin dự thi'
        return Response({'error': f'Cuộc thi này chưa mở {label}.'}, status=status.HTTP_400_BAD_REQUEST)
    return None


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def candidate_lookup(request):
    """Cổng Học sinh/Phụ huynh."""
    limited = _limited(request)
    if limited:
        return limited
    data = request.data if isinstance(request.data, dict) else {}
    mode = 'score' if data.get('mode') == 'score' else 'info'
    name, email = clean_txt(data.get('name')), clean_txt(data.get('email')).lower()
    phone, birth, sbd = _digits(data.get('phone')), clean_txt(data.get('birthDate')), clean_txt(data.get('sbd'))
    if not _session_filter(data):
        return Response({'error': 'Vui lòng chọn cuộc thi cần tra cứu.'}, status=status.HTTP_400_BAD_REQUEST)
    refused = _mode_refused(data, mode)
    if refused:
        return refused
    if not normalise_str(name) or (not birth and (not sbd or mode == 'score')):
        message = ('Vui lòng nhập họ tên và ngày sinh để tra cứu điểm.' if mode == 'score'
                   else 'Vui lòng nhập họ tên và ngày sinh hoặc số báo danh của thí sinh.')
        return Response({'error': message}, status=status.HTTP_400_BAD_REQUEST)
    if email and not EMAIL.fullmatch(email):
        return Response({'error': 'Email chưa đúng mẫu (ví dụ ten@gmail.com).', 'fieldErrors': {'email': 'Email chưa đúng mẫu.'}},
                        status=status.HTTP_400_BAD_REQUEST)
    if mode == 'score' and not sbd:
        return Response({'error': 'Vui lòng nhập số báo danh để tra cứu điểm.'}, status=status.HTTP_400_BAD_REQUEST)
    birth_iso = parse_dob(birth) if birth else None
    if birth and (not birth_iso or len(birth_iso) != 10):
        return Response({'error': 'Ngày sinh không hợp lệ (dd/mm/yyyy).', 'fieldErrors': {'birthDate': 'Ngày sinh không hợp lệ.'}},
                        status=status.HTTP_400_BAD_REQUEST)

    session_id = _session_filter(data)
    entered = {'name': normalise_str(name), 'birthDate': birth_iso, 'sbd': _sbd_key(sbd), 'phone': phone,
               'email': _mailbox(email) if email else ''}
    sbds = {}
    if sbd:
        for candidate_id, number, eligibility in RoundResult.objects.filter(participation__session_id=session_id).exclude(
                sbd='').values_list('participation__candidate_id', 'sbd', 'eligibility'):
            if _sbd_key(number) and not not_taking_part(RoundResult(eligibility=eligibility)):
                sbds.setdefault(candidate_id, set()).add(_sbd_key(number))
    compared = [(candidate, *_compare(candidate, entered, sbds.get(candidate.pk, set()), mode))
                for candidate in Candidate.objects.filter(participations__session_id=session_id).distinct()]
    identified = [item for item in compared if _identified(item[1])]
    # Khớp hoàn toàn trước; không có thì nhận hồ sơ chưa ghi SĐT/email (không có gì để so).
    matches = ([item[0] for item in identified if not item[2] and not item[3]]
               or [item[0] for item in identified if not item[2]])
    if not matches and identified:
        _, right, wrong, _ = min(identified, key=lambda item: len(item[2]))
        return _failed(request, _mismatch_message(right, wrong, mode), fieldErrors=_field_errors(wrong))
    if not matches:
        elsewhere = birth_iso and any(
            normalise_str(candidate.name) == entered['name'] and parse_dob(candidate.birth_date) == birth_iso
            for candidate in Candidate.objects.only('id', 'name', 'birth_date'))
        if elsewhere:
            return _failed(request, NOT_REGISTERED, fieldErrors={'sessionId': 'Thí sinh không có trong danh sách của cuộc thi này.'})
        return _failed(request, NOT_FOUND)

    today = timezone.localdate()
    competitions = _competitions()
    people = []
    for candidate in matches:
        participations = list(_participations().filter(candidate=candidate, session_id=session_id).order_by('session__sort_key'))
        people.append({
            'code': candidate.code, 'name': candidate.name, 'birthDate': _date(candidate.birth_date),
            'grade': candidate.grade or '', 'className': candidate.class_name or '', 'school': candidate.school or '',
            'phone': candidate.phone or '', 'email': candidate.email or '',
            'participations': [_participation_payload(p, competitions, mode, today) for p in participations],
        })
    if len(people) > 1:
        return Response({'error': 'Có nhiều hồ sơ khớp. Vui lòng nhập thêm email, ngày sinh hoặc SBD đã đăng ký.',
                         'needEmail': True}, status=status.HTTP_409_CONFLICT)
    return Response({'mode': mode, 'candidates': people, 'today': today.strftime('%d/%m/%Y')})


def hash_lookup_key(key):
    return hashlib.sha256(re.sub(r'[^A-Z0-9]', '', str(key or '').upper()).encode('utf-8')).hexdigest()


def new_lookup_key():
    raw = ''.join(secrets.choice(KEY_ALPHABET) for _ in range(12))
    return '-'.join(raw[index:index + 4] for index in range(0, 12, 4))


def issue_lookup_key(partner_id, request):
    """Create or replace a school's key; returns (plain key, record). The key is shown once."""
    from .views import append_audit
    key = new_lookup_key()
    actor = getattr(request.user, 'email', '') or ''
    record, created = SchoolLookupKey.objects.update_or_create(
        partner_id=partner_id, defaults={'key_hash': hash_lookup_key(key), 'key_hint': key[-4:], 'created_by': actor})
    append_audit(f'partner-{partner_id}', f'{"Tạo" if created else "Đổi"} mã tra cứu thông tin thí sinh cho trường (…{key[-4:]}).', request)
    return key, record


def _partner(partner_id):
    from .views import persisted_partners
    return next((item for item in persisted_partners() if item['id'] == partner_id), None)


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def school_lookup(request):
    """Cổng Nhà trường: học sinh của nhóm trường đã đăng ký."""
    limited = _limited(request)
    if limited:
        return limited
    data = request.data if isinstance(request.data, dict) else {}
    mode = 'score' if data.get('mode') == 'score' else 'info'
    key = clean_txt(data.get('key'))
    if not _session_filter(data):
        return Response({'error': 'Vui lòng chọn cuộc thi cần tra cứu.'}, status=status.HTTP_400_BAD_REQUEST)
    refused = _mode_refused(data, mode)
    if refused:
        return refused
    if len(re.sub(r'[^A-Za-z0-9]', '', key)) < 8:
        return Response({'error': 'Vui lòng nhập mã khóa của trường.'}, status=status.HTTP_400_BAD_REQUEST)
    record = SchoolLookupKey.objects.filter(key_hash=hash_lookup_key(key)).first()
    partner = _partner(record.partner_id) if record else None
    if not record or not partner:
        return _failed(request, 'Mã khóa không đúng hoặc đã được đổi. Vui lòng liên hệ Ban Tổ chức.', status.HTTP_403_FORBIDDEN)

    today = timezone.localdate()
    competitions = _competitions()
    students = []
    rows = _participations().filter(school_registration__partner_id=record.partner_id).order_by(
        'session__sort_key', 'candidate__grade', 'candidate__class_name', 'candidate__name')
    if _session_filter(data):
        rows = rows.filter(session_id=_session_filter(data))
    for participation in rows:
        candidate = participation.candidate
        students.append({
            'code': candidate.code, 'name': candidate.name, 'birthDate': _date(candidate.birth_date),
            'grade': candidate.grade or '', 'className': candidate.class_name or '',
            **_participation_payload(participation, competitions, mode, today, private=False),
        })
    return Response({'mode': mode, 'school': partner['school'], 'students': students, 'today': today.strftime('%d/%m/%Y')})


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def partner_lookup_key(request, partner_id):
    """Khảo thí xem trạng thái hoặc tạo/đổi mã khóa tra cứu của một trường."""
    if request_role(request) not in {'ADMIN', 'MANAGER'}:
        return Response({'error': 'Chỉ quản lý được tạo mã tra cứu cho trường.'}, status=status.HTTP_403_FORBIDDEN)
    partner = _partner(partner_id)
    if not partner:
        return Response({'error': 'Không tìm thấy đối tác.'}, status=status.HTTP_404_NOT_FOUND)
    record = SchoolLookupKey.objects.filter(partner_id=partner_id).first()
    if request.method == 'GET':
        return Response({'exists': bool(record), 'hint': record.key_hint if record else '',
                         'updatedAt': record.updated_at.isoformat() if record else ''})
    key, record = issue_lookup_key(partner_id, request)
    return Response({'key': key, 'exists': True, 'hint': record.key_hint, 'updatedAt': record.updated_at.isoformat()})
