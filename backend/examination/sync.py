import io
import csv
import hashlib
import json
import logging
import re
import requests
import datetime
import uuid
import unicodedata
import urllib.parse
from django.utils import timezone
from .models import Candidate, CandidateParticipation, RoundResult, ExamSession, Competition, ExaminationSheet, LogNote
from .eligibility import normalize_eligibility
from .registration_batch import batch_days
from .registration_window import parse_date
from authentication.models import SystemConfig
from integrations.google_sheets import build_sheets_service, extract_spreadsheet_id

logger = logging.getLogger(__name__)

DEFAULT_SHEET_URL = 'https://docs.google.com/spreadsheets/d/1kqztN_iCeZ9uR1mO7gz9j1TcUt8ZmCdpEv0TagTf4VA/edit?usp=sharing'

def clean_txt(value):
    if value is None:
        return ''
    return str(value).strip()


def clean_profile_text(value):
    text = clean_txt(value)
    return '' if text.casefold() in {'.', '-', '--', '—', '–', 'n/a', 'na', 'null', 'none'} else text

def valid_candidate_name(value):
    """Ignore template cells containing only punctuation, numbers or placeholders."""
    text = clean_txt(value)
    return any(char.isalpha() for char in text) and text.casefold() not in {'n/a', 'na', 'null', 'none'}

def mailbox_key(value):
    """Địa chỉ để so sánh: Gmail bỏ qua dấu chấm và phần sau dấu "+" (ten.ho@ = tenho@)."""
    local, _, domain = str(value or '').strip().lower().partition('@')
    if domain in ('gmail.com', 'googlemail.com'):
        local, domain = local.split('+')[0].replace('.', ''), 'gmail.com'
    return f'{local}@{domain}'


def normalise_str(value):
    text = clean_txt(value).casefold().replace(chr(273), 'd')
    text = unicodedata.normalize('NFD', text)
    text = ''.join(char for char in text if not unicodedata.combining(char))
    return re.sub(r'[^a-z0-9]+', '', text)

def get_contest_codes(value):
    val = clean_txt(value)
    if not val:
        return []
    parts = re.split(r'[,;]', val)
    return [p.strip().upper() for p in parts if p.strip()]

def merge_contest_codes(*values):
    codes = []
    for v in values:
        codes.extend(get_contest_codes(v))
    # Remove duplicates preserving order
    seen = set()
    result = []
    for c in codes:
        if c not in seen:
            seen.add(c)
            result.append(c)
    return ', '.join(result)

def format_person_name(value):
    """Normalize a person's name to title case while preserving Vietnamese accents."""
    words = re.sub(r'\s+', ' ', clean_txt(value)).split(' ')
    return ' '.join('-'.join(part[:1].upper() + part[1:].lower() for part in word.split('-') if part) for word in words if word)

def normalized_identity(value):
    compact = re.sub(r'[^A-Z0-9]', '', format_identity(value).upper())
    return compact if len(compact) >= 6 and (not compact.isdigit() or len(set(compact)) > 1) else ''


def normalize_grade(grade, class_name=''):
    """Grade is a bare number ("6"), taken from the class when it names one.

    "Khối 6" becomes "6"; a class such as "7H", "8A2" or "Lớp 6" decides the
    grade, so a stale grade from last year cannot contradict the class.
    """
    class_match = re.match(r'\s*(?:l[oớ]p\s*)?(\d{1,2})(?!\d)', str(class_name or ''), flags=re.IGNORECASE)
    if class_match and 1 <= int(class_match.group(1)) <= 12:
        return str(int(class_match.group(1)))
    grade_match = re.search(r'\d{1,2}', str(grade or ''))
    if grade_match and 1 <= int(grade_match.group()) <= 12:
        return str(int(grade_match.group()))
    return clean_txt(grade)


def format_identity(value):
    """Restore leading zeros lost by Excel; retain alphanumeric passports."""
    text = clean_txt(value)
    if re.fullmatch(r'\d+\.0+', text):
        text = text.split('.')[0]
    compact = re.sub(r"[\s.,\-'*]", '', text)
    if not compact or compact.casefold() in {'na', 'n/a', 'none', 'null'} or (compact.isdigit() and len(set(compact)) == 1 and compact[0] == '0'):
        return ''
    return compact.zfill(12) if compact.isdigit() and 6 <= len(compact) <= 12 else compact


def format_phone(value):
    text = clean_txt(value)
    # A cell may contain two real contacts. Never concatenate their digits.
    parts = re.split(r'\s*[/;|\n]\s*', text)
    if len(parts) > 1:
        return ' / '.join(filter(None, (format_phone(part) for part in parts)))
    if re.fullmatch(r'\d+\.0+', text):
        text = text.split('.')[0]
    if not text or not re.fullmatch(r'[\d\s+(),.\-]+', text):
        return text
    digits = re.sub(r'\D', '', text)
    if digits.startswith('0084') and len(digits) == 13:
        digits = '0' + digits[4:]
    elif digits.startswith('84') and len(digits) == 11:
        digits = '0' + digits[2:]
    if len(digits) == 20 and all(re.fullmatch(r'0[35789]\d{8}', digits[i:i + 10]) for i in (0, 10)):
        return ' / '.join((digits[:10], digits[10:]))
    if not digits or set(digits) == {'0'}:
        return ''
    return digits.zfill(10) if 9 <= len(digits) <= 10 else text


def normalized_phone(value):
    digits = re.sub(r'\D', '', clean_txt(value))
    if digits.startswith('84') and len(digits) in {11, 12}:
        digits = '0' + digits[2:]
    return digits if len(digits) >= 9 and len(set(digits)) > 1 else ''


def normalized_email(value):
    email = clean_txt(value).casefold()
    return email if '@' in email and '.' in email.rsplit('@', 1)[-1] else ''


def birth_date_parts(value):
    raw = clean_txt(value)
    full = raw if re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw) else ''
    year = raw[:4] if re.fullmatch(r'\d{4}(?:-\d{2}-\d{2})?', raw) else ''
    return year, full


def same_nonempty(a, b):
    left, right = normalise_str(a), normalise_str(b)
    return bool(left and right and left == right)


def should_replace_birth_date(existing_value, incoming_value):
    """Keep a known DD/MM/YYYY-equivalent ISO date when a later import has only its year."""
    _, existing_full = birth_date_parts(existing_value)
    _, incoming_full = birth_date_parts(incoming_value)
    return bool(clean_txt(incoming_value)) and not (existing_full and not incoming_full)


def candidate_match_assessment(a, b):
    """Classify matches using only reliable identifiers, then a strict fallback.

    CCCD, email and phone are the primary keys. Matching one of those plus the
    same name is safe to link automatically; the same identifier with a
    different name is surfaced for an operator to confirm. When at least one
    record is missing an identifier, a full name + full DOB + school + class is
    the only automatic fallback.
    """
    identity_a, identity_b = normalized_identity(a.get('identity')), normalized_identity(b.get('identity'))
    email_a, email_b = normalized_email(a.get('email')), normalized_email(b.get('email'))
    phone_a, phone_b = normalized_phone(a.get('phone')), normalized_phone(b.get('phone'))
    identifier_pairs = [
        ('CCCD/Hộ chiếu', identity_a, identity_b),
        ('email', email_a, email_b),
        ('số điện thoại', phone_a, phone_b),
    ]
    shared_identifiers = [label for label, left, right in identifier_pairs if left and right and left == right]
    name_matches = same_nonempty(a.get('name'), b.get('name'))

    if shared_identifiers:
        reason = ', '.join(shared_identifiers)
        if name_matches:
            return {'status': 'confirmed', 'reason': f'Họ tên và {reason} trùng'}
        return {'status': 'possible', 'reason': f'{reason} trùng nhưng họ tên khác, cần xác nhận'}

    # Do not use descriptive fields when both records already have a complete
    # but different identity footprint. It is very likely two people.
    identifiers_missing = any(not value for _, left, right in identifier_pairs for value in (left, right))
    if not identifiers_missing or not name_matches:
        return None

    year_a, full_a = birth_date_parts(a.get('birth_date'))
    year_b, full_b = birth_date_parts(b.get('birth_date'))
    if full_a and full_b and full_a != full_b:
        return None
    if year_a and year_b and year_a != year_b:
        return None

    school_matches = same_nonempty(a.get('school'), b.get('school'))
    class_matches = same_nonempty(a.get('class_name') or a.get('className'), b.get('class_name') or b.get('className'))
    full_birth_matches = bool(full_a and full_b and full_a == full_b)
    compatible_birth = bool(year_a and year_b and year_a == year_b)

    if full_birth_matches and school_matches and class_matches:
        return {'status': 'confirmed', 'reason': 'Họ tên, ngày sinh đầy đủ, trường và lớp trùng'}
    if compatible_birth and (school_matches or class_matches):
        return {'status': 'possible', 'reason': 'Họ tên, năm/ngày sinh và trường hoặc lớp trùng, cần xác nhận'}
    if school_matches and class_matches:
        return {'status': 'possible', 'reason': 'Họ tên, trường và lớp trùng nhưng thiếu ngày sinh, cần xác nhận'}
    return None


def same_candidate(a, b):
    assessment = candidate_match_assessment(a, b)
    return bool(assessment and assessment['status'] == 'confirmed')


def code_matches_candidate(incoming, existing):
    """Trust a Sheet's profile code only when the row still describes that person.

    Rows exported by the web carry the FT code, so the code is the primary key
    on re-import. A different identity, or a different name without the same
    identity, means the code was copied onto another pupil.
    """
    if not existing:
        return False
    incoming_identity = normalized_identity(incoming.get('identity'))
    existing_identity = normalized_identity(existing.identity)
    if incoming_identity and existing_identity:
        return incoming_identity == existing_identity
    return normalise_str(incoming.get('name')) == normalise_str(existing.name)


def name_words(value):
    """Accent-free lowercase words of a person's name ("Nguyễn Tiến Đạt" -> ["nguyen", "tien", "dat"])."""
    text = clean_txt(value).casefold().replace(chr(273), 'd')
    text = ''.join(char for char in unicodedata.normalize('NFD', text) if not unicodedata.combining(char))
    return re.findall(r'[^\W_]+', text)


def plausible_person_name(value):
    """A full name: at least two words, letters only. A stray "F" or "`" pasted into the cell is not one."""
    words = name_words(value)
    return len(words) >= 2 and all(word.isalpha() for word in words)


def identity_conflict(incoming, existing):
    """Both the Sheet row and the profile carry a CCCD/passport, and they differ."""
    incoming_identity = normalized_identity(incoming.get('identity'))
    existing_identity = normalized_identity(existing.identity)
    return bool(incoming_identity and existing_identity and incoming_identity != existing_identity)


def person_name_changed(old, new):
    """The Sheet spells a different name (case and spacing aside)."""
    return format_person_name(old) != format_person_name(new)


def duplicated_code_rows(incoming):
    """Codes written on several rows of the tab with different pupil details ({code: [names]})."""
    fields = ('name', 'birth_date', 'identity', 'phone', 'email', 'school', 'class_name')
    seen = {}
    for item in incoming:
        code = clean_txt(item.get('code')).upper()
        if code:
            seen.setdefault(code, set()).add(tuple(normalise_str(item.get(field)) for field in fields))
    return {code for code, versions in seen.items() if len(versions) > 1}


REUSABLE_CODES_KEY = 'examination-reusable-candidate-codes'


def reusable_candidate_codes():
    """Codes freed by a removed junk profile (FT-00324, chốt 04/12/2026); new pupils take them first."""
    config = SystemConfig.objects.filter(key=REUSABLE_CODES_KEY).first()
    codes = (config.data or {}).get('codes') if config else None
    return [str(code).strip().upper() for code in (codes or []) if str(code).strip()]


def next_code(existing_codes_set, offset=0):
    """Return the next stable, human-readable FermatTech candidate code.

    A freed code (see ``reusable_candidate_codes``) is handed out first, once.
    """
    if offset <= 0:
        taken = {str(code).strip().upper() for code in existing_codes_set}
        for code in reusable_candidate_codes():
            if code not in taken and not Candidate.objects.filter(code__iexact=code).exists():
                return code
    numbers = [int(match.group(1)) for code in existing_codes_set if (match := re.fullmatch(r'FT-(\d+)', str(code).strip().upper()))]
    seq = max(numbers, default=0) + 1 + max(offset, 0)
    candidate = f"FT-{seq:05d}"
    while candidate in existing_codes_set:
        seq += 1
        candidate = f"FT-{seq:05d}"
    return candidate

def parse_dob(raw):
    """Return a valid ISO date or a four-digit birth year from spreadsheet input."""
    cleaned = clean_txt(raw).replace(' ', '')
    cleaned = re.sub(r'[^0-9/\-.]', '', cleaned)
    if re.fullmatch(r'\d{4}', cleaned):
        return cleaned
    parts = [part for part in re.split(r'[/\-.]', cleaned) if part]
    if len(parts) != 3:
        return ''

    try:
        if len(parts[0]) == 4:
            year, month, day = int(parts[0]), int(parts[1]), int(parts[2])
        else:
            first, second, last = int(parts[0]), int(parts[1]), parts[2]
            year = int(last)
            if len(last) == 2:
                year += 2000
            # Vietnamese templates use DD/MM/YYYY. When one part exceeds 12,
            # unambiguously accept the spreadsheet's US-style MM/DD/YY too.
            if first > 12:
                day, month = first, second
            elif second > 12:
                month, day = first, second
            else:
                day, month = first, second
        date_value = datetime.date(year, month, day)
        current_year = timezone.localdate().year
        if date_value.year < 1900 or date_value.year > current_year:
            return ''
        return date_value.isoformat()
    except (TypeError, ValueError):
        return ''


def parse_exam_date(raw):
    """Exam schedules can be in a future year; birth-date bounds do not apply."""
    text = clean_txt(raw)
    for pattern in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y'):
        try:
            return datetime.datetime.strptime(text, pattern).date().isoformat()
        except ValueError:
            pass
    return ''


def form_grade_and_class(raw):
    text = clean_txt(raw)
    class_match = re.search(r'(?<!\d)(1[0-2]|[1-9])\s*([A-Za-z]+\d*)(?!\w)', text)
    class_name = re.sub(r'\s+', '', class_match.group()) if class_match else ''
    grade_match = re.search(r'(?<!\d)(1[0-2]|[1-9])(?!\d)', text)
    return (grade_match.group() if grade_match else text, class_name)
def resolve_column_indices(header, include_defaults=True):
    """Resolve both legacy sheets and the official two-row candidate template."""
    idx = {}
    for i, title in enumerate(header):
        nh = normalise_str(title)
        if 'code' not in idx and ('mahoso' in nh or 'maft' in nh):
            idx['code'] = i
        elif 'timestamp' not in idx and ('thoigian' in nh or 'timestamp' in nh):
            idx['timestamp'] = i
        elif 'stt' not in idx and (nh == 'stt' or nh.startswith('sott') or nh.endswith('stt')):
            idx['stt'] = i
        elif 'name' not in idx and ('hovantenthisinh' in nh or 'hovaten' in nh or 'thisinh' in nh or nh == 'ten'):
            idx['name'] = i
        elif 'amount' not in idx and ('sotiendanop' in nh or ('lephi' in nh and 'noplephi' not in nh) or nh == 'tien'):
            idx['amount'] = i
        elif 'invoice' not in idx and ('hoadon' in nh or 'hoadien' in nh):
            idx['invoice'] = i
        elif 'contests' not in idx and ('kythidangky' in nh or 'dangkythi' in nh or 'dangthi' in nh or 'contest' in nh or 'kythi' in nh):
            idx['contests'] = i
        elif 'subject' not in idx and ('monthi' in nh or 'linhvuc' in nh):
            idx['subject'] = i
        elif 'category' not in idx and ('bangthi' in nh or 'category' in nh):
            idx['category'] = i
        elif 'registrationMethod' not in idx and ('hinhthucdangky' in nh or 'registrationmethod' in nh):
            idx['registrationMethod'] = i
        elif 'registrationUnit' not in idx and ('donvidangky' in nh or 'registrationunit' in nh):
            idx['registrationUnit'] = i
        elif 'teamName' not in idx and ('tendoinhom' in nh or 'doinhom' in nh or 'teamname' in nh):
            idx['teamName'] = i
        elif 'examLanguage' not in idx and ('ngonnguthi' in nh or 'examlanguage' in nh):
            idx['examLanguage'] = i
        elif 'generalNote' not in idx and ('ghichuchung' in nh or nh.endswith('ghichu') or 'generalnote' in nh):
            idx['generalNote'] = i
        elif 'certificateLink' not in idx and ('linkchungnhan' in nh or 'certificatelink' in nh):
            idx['certificateLink'] = i
        elif 'highestRound' not in idx and ('vongcaonhatdadat' in nh or 'highestround' in nh):
            idx['highestRound'] = i
        elif 'achievement' not in idx and ('ketquacaonhat' in nh or 'ketquathanhthich' in nh or 'achievement' in nh):
            idx['achievement'] = i
        elif 'updated' not in idx and ('ngaycapnhatgannhat' in nh or nh == 'updated'):
            idx['updated'] = i
        elif 'className' not in idx and ('hocsinhlop' in nh or ('lop' in nh and 'khoi' not in nh)):
            idx['className'] = i
        elif 'dob' not in idx and ('ngaythangnamsinh' in nh or 'namsinh' in nh or 'ngaysinh' in nh or 'dob' in nh or 'birthday' in nh):
            idx['dob'] = i
        elif 'grade' not in idx and ('khoithi' in nh or 'khoilop' in nh or nh == 'khoi'):
            idx['grade'] = i
        elif 'school' not in idx and ('truong' in nh and 'email' not in nh):
            idx['school'] = i
        elif 'cccd' not in idx and ('cccd' in nh or 'cancuoc' in nh or 'hochieu' in nh or 'canchuan' in nh or 'dinhdanh' in nh or 'identity' in nh or 'cmnd' in nh):
            idx['cccd'] = i
        elif 'nationality' not in idx and ('quoctich' in nh or 'nationality' in nh):
            idx['nationality'] = i
        elif 'parent' not in idx and ('hotenphuhuynh' in nh or 'phuhuynh' in nh or 'parent' in nh):
            idx['parent'] = i
        elif 'streetAddress' not in idx and ('diachinh' in nh or 'diachinharieng' in nh):
            idx['streetAddress'] = i
        elif 'ward' not in idx and ('xaphuong' in nh or 'phuongxa' in nh or nh == 'phuong' or nh == 'xa'):
            idx['ward'] = i
        elif 'city' not in idx and ('tinhthanhpho' in nh or 'tinh' in nh or 'thanhpho' in nh or 'city' in nh):
            idx['city'] = i
        elif 'fullAddress' not in idx and ('diachilienhe' in nh or nh == 'diachi' or 'diachidaydu' in nh or 'address' in nh):
            idx['fullAddress'] = i
        elif 'email' not in idx and 'email' in nh:
            idx['email'] = i
        elif 'emailStatus' not in idx and ('tinhtranggui' in nh or 'guiemail' in nh):
            idx['emailStatus'] = i
        elif 'phone' not in idx and ('dienthoai' in nh or 'sdt' in nh or 'phone' in nh or 'giamho' in nh):
            idx['phone'] = i
        elif 'paymentStatus' not in idx and ('chuyenkhoan' in nh or 'noplephi' in nh or 'tinhtrangnop' in nh or 'thanhtoan' in nh):
            idx['paymentStatus'] = i
        elif 'note' not in idx and ('ghichusuco' in nh or nh == 'note' or 'ghichu' in nh):
            idx['note'] = i

    if not include_defaults or len(header) < 13:
        return idx
    is_am_format = len(header) <= 15 or idx.get('contests') == 12
    if is_am_format:
        defaults = {'timestamp': 0, 'name': 1, 'dob': 2, 'className': 3, 'school': 4, 'city': 5, 'phone': 6, 'email': 7, 'cccd': 8, 'fullAddress': 9, 'paymentStatus': 10, 'note': 11, 'contests': 12}
    elif len(header) <= 25:
        defaults = {'timestamp': 0, 'stt': 1, 'name': 2, 'amount': 3, 'invoice': 4, 'contests': 5, 'className': 6, 'dob': 7, 'grade': 8, 'school': 9, 'cccd': 10, 'streetAddress': 11, 'ward': 12, 'city': 13, 'fullAddress': 14, 'email': 15, 'emailStatus': 16, 'phone': 17, 'paymentStatus': 18, 'note': 19}
    else:
        defaults = {}
    for key, value in defaults.items():
        idx.setdefault(key, value)
    return idx
ROUND_HISTORY_FIELD_MAP = {
    'occurrenceId': 'occurrence_id',
    'eligibility': 'eligibility',
    'sbd': 'sbd',
    'date': 'exam_date',
    'time': 'time_slot',
    'mode': 'mode',
    'location': 'location',
    'link': 'link',
    'account': 'account',
    'password': 'password',
    # "Trạng thái dự thi" (điểm danh) is kept by invigilators on the web and
    # written only to the room Sheet. A stale value in the session tab must not
    # overwrite it, so the session tab no longer imports this column.
    'score': 'score',
    'scoreRate': 'score_rate',
    'rank': 'rank',
    'result': 'result',
    'note': 'note',
}


def occurrence_id_from_history(round_config, occurrence_id='', exam_date='', time_slot=''):
    from .views import occurrence_id_from_round
    return occurrence_id_from_round(round_config, occurrence_id, exam_date, time_slot)


def exam_day(value):
    """The calendar day of an exam date cell (DD/MM/YYYY or ISO), or None."""
    text = clean_txt(value)
    iso = parse_exam_date(text) or parse_exam_date(text[:10]) or parse_dob(text)
    return parse_date(iso) if re.fullmatch(r'\d{4}-\d{2}-\d{2}', iso or '') else None


def _history_template_number(item, key):
    value = str((item or {}).get(key) or '').strip()
    return int(value) if value.isdigit() else 0


def resolve_history_round(configured_rounds, item, position):
    """Which configured round, round id and batch one Sheet history block belongs to.

    Shared by the import preview and the import itself. A block of a batched
    round ("VÒNG 1 · ĐỢT 2", ``templateBatch``) belongs to that batch's exam day;
    ``problem`` is set when the block cannot be placed safely (unknown batch,
    or a "Ngày thi" of another batch of the same round) and the block is skipped.
    """
    round_name = clean_txt(item.get('round'))
    template_slot = _history_template_number(item, 'templateSlot')
    if 1 <= template_slot <= len(configured_rounds):
        round_config = configured_rounds[template_slot - 1]
    else:
        round_config = next(
            (config for config in configured_rounds if clean_txt(config.get('name')).casefold() == round_name.casefold()),
            configured_rounds[position] if position < len(configured_rounds) else {},
        )
    round_id = clean_txt(item.get('roundId')) or clean_txt(round_config.get('id'))
    raw_date = clean_txt(item.get('date'))
    date_value = parse_dob(raw_date) or raw_date if raw_date else ''
    time_slot = clean_txt(item.get('time'))
    resolved = {'config': round_config, 'round_id': round_id, 'batch': 0, 'day': None, 'slot_ids': [], 'label': '',
                'occurrence_id': '', 'timed': False, 'place': False, 'problem': ''}
    batch = _history_template_number(item, 'templateBatch')
    if not batch:
        resolved['occurrence_id'] = occurrence_id_from_history(round_config, clean_txt(item.get('occurrenceId')), date_value, time_slot)
        return resolved
    days = batch_days(round_config) if 1 <= template_slot <= len(configured_rounds) else []
    label = f'Vòng {template_slot} · Đợt {batch}'
    if not 1 <= batch <= len(days):
        resolved['problem'] = f'{label}: kỳ không có đợt này trong cấu hình vòng thi.'
        return resolved
    day = days[batch - 1]
    resolved['label'] = label
    label_day = exam_day(item.get('templateBatchDay'))
    if label_day and label_day != day:
        # The block was labelled for another date: batches were renumbered.
        resolved['problem'] = (f'{label}: khối trên Sheet ghi ngày {label_day.strftime("%d/%m/%Y")} nhưng đợt {batch} '
                               f'của kỳ là ngày {day.strftime("%d/%m/%Y")}; cần sửa tiêu đề khối.')
        return resolved
    row_day = exam_day(raw_date)
    if row_day and row_day != day and row_day in days:
        resolved['problem'] = (f'{label}: Ngày thi {raw_date} thuộc đợt {days.index(row_day) + 1}, '
                               f'không phải đợt {batch} ({day.strftime("%d/%m/%Y")}).')
        return resolved
    slots = [slot for slot in round_config.get('slots') or [] if isinstance(slot, dict)]
    slot_ids = [clean_txt(slot.get('id')) for slot in slots if clean_txt(slot.get('id')) and parse_date(slot.get('date')) == day]
    explicit = clean_txt(item.get('occurrenceId'))
    if explicit and explicit in slot_ids:
        occurrence_id, timed = explicit, True
    elif len(slot_ids) == 1:
        occurrence_id, timed = slot_ids[0], True
    elif slot_ids:
        from .views import _time_key
        same_day = [slot for slot in slots if clean_txt(slot.get('id')) in slot_ids]
        timed_slot = next((slot for slot in same_day if _time_key(time_slot) and _time_key(slot.get('time')) == _time_key(time_slot)), None)
        occurrence_id = clean_txt((timed_slot or same_day[0]).get('id'))
        timed = bool(timed_slot)
    else:
        occurrence_id, timed = '', False
    resolved.update({'batch': batch, 'day': day, 'slot_ids': slot_ids, 'occurrence_id': occurrence_id,
                     # Block 1 is where an unplaced registration is shown: without a
                     # date it must not be placed in batch 1 by a round trip.
                     'timed': timed, 'place': bool(raw_date) or batch > 1})
    return resolved


def find_batch_result(results, resolved):
    """The stored result a batch block updates: same batch, else an unplaced one.

    Never the result of another batch: a candidate may sit several batches.
    """
    same_round = [result for result in results if result.round_id == resolved['round_id']]
    occurrence_id, slot_ids, day = resolved['occurrence_id'], resolved['slot_ids'], resolved['day']
    exact = [result for result in same_round if occurrence_id and result.occurrence_id == occurrence_id]
    if exact:
        return exact[0]
    in_batch = [result for result in same_round if (result.occurrence_id and result.occurrence_id in slot_ids)
                or (not result.occurrence_id and exam_day(result.exam_date) == day)]
    if in_batch:
        return in_batch[0]
    return next((result for result in same_round if not result.occurrence_id and not clean_txt(result.exam_date)), None)


def batch_result_occurrence(existing, resolved):
    """Occurrence a batch block leaves on the result it updates."""
    if existing is None:
        return resolved['occurrence_id']
    if existing.occurrence_id and existing.occurrence_id in resolved['slot_ids'] and not resolved['timed']:
        # Several shifts that day and no time on the Sheet: keep the shift.
        return existing.occurrence_id
    if not existing.occurrence_id and not resolved['place']:
        return ''
    return resolved['occurrence_id'] or existing.occurrence_id


def _history_has_result_data(item):
    """A block holding more than an eligibility mark (eligibility alone never creates a batch)."""
    return any(clean_txt(item.get(field)) for field in ROUND_HISTORY_FIELD_MAP if field not in ('eligibility', 'occurrenceId'))


def batch_block_target(results, resolved, item):
    """(action, stored result, problem) for one batch block: 'update', 'create' or 'skip'.

    From the Sheet a batch block only updates the result of its own batch or
    fills an unplaced one. It never creates a result when the candidate already
    has a result of that round in any batch: an old block left on the Sheet
    after the web moved or removed a batch would otherwise come back as a
    phantom second result. New batches are added on the web ("Thêm đợt").
    """
    existing = find_batch_result(results, resolved)
    if existing:
        return 'update', existing, ''
    if not _history_has_result_data(item) or not resolved['occurrence_id']:
        return 'skip', None, ''
    if any(result.round_id == resolved['round_id'] for result in results):
        return 'skip', None, (f'{resolved["label"]}: thí sinh đã có kết quả vòng này ở đợt khác; không tạo đợt mới từ Sheet '
                              f'(Thêm đợt mới bằng nút Thêm đợt trên web).')
    return 'create', None, ''


def history_block_problems(configured_rounds, history, results=None):
    """Reasons for the history blocks of one Sheet row that the import skips.

    ``results``: the candidate's stored results in this session, when known.
    """
    problems = []
    for position, item in enumerate(history or []):
        if isinstance(item, dict) and clean_txt(item.get('round')):
            resolved = resolve_history_round(configured_rounds, item, position)
            problem = resolved['problem']
            if not problem and resolved['batch'] and results is not None:
                problem = batch_block_target(results, resolved, item)[2]
            if problem:
                problems.append(problem)
    return problems


def merged_headers(grid, header_index):
    group_row = grid[header_index - 1] if header_index > 0 else []
    current_group = ''
    inline_round_group = ''
    headers = []
    for index, label in enumerate(grid[header_index]):
        group = clean_txt(group_row[index]) if index < len(group_row) else ''
        if group:
            current_group = group
        title = clean_txt(label)
        normalized_title = normalise_str(title)
        if any(normalized_title.startswith(f'vong{number}') for number in (1, 2, 3)):
            inline_round_group = round_group_from_header(title)
        elif normalized_title.startswith('tonghop'):
            inline_round_group = ''
        if inline_round_group and title and not any(normalized_title.startswith(f'vong{number}') for number in (1, 2, 3)):
            title = f"{inline_round_group}: {title}"
        headers.append(f"{current_group}: {title}" if current_group and title else title)
    return headers


def round_group_from_header(header):
    raw = clean_txt(header)
    if ':' in raw:
        return raw.split(':', 1)[0].strip()
    field_labels = (
        'Điều kiện tham gia', 'Số báo danh (SBD)', 'Số báo danh', 'Ngày thi', 'Giờ/Ca thi',
        'Hình thức thi', 'Địa điểm/Phòng thi', 'Link thi', 'Tài khoản/Mã truy cập',
        'Mật khẩu', 'Trạng thái dự thi', 'Điểm', 'Tỷ lệ điểm', 'Xếp hạng',
        'Kết quả/Giải thưởng', 'Ghi chú/Sự cố',
    )
    for label in field_labels:
        match = re.search(rf'\s+{re.escape(label)}\s*$', raw, flags=re.IGNORECASE)
        if match:
            return raw[:match.start()].strip()
    return raw


ROUND_TEMPLATE_FIELD_ORDER = (
    'eligibility', 'sbd', 'date', 'time', 'mode', 'location', 'link', 'account',
    'password', 'attendance', 'score', 'scoreRate', 'rank', 'result', 'note',
)
ROUND_FIELD_ALIASES = {
    'eligibility': ['dieukienduthi', 'dieukien'], 'sbd': ['sobaodanh', 'sbd'],
    'date': ['ngaythi'], 'time': ['giocathi', 'giothi'], 'mode': ['hinhthucthi'],
    'location': ['diadiemphongthi', 'diadiemthi'], 'link': ['linkthi'],
    'account': ['taikhoanmatruycap', 'taikhoan'], 'password': ['matkhau', 'password'],
    'attendance': ['trangthaiduthi', 'trangthaithamgia'], 'scoreRate': ['tylediem'],
    'score': ['diem'], 'rank': ['xephang'], 'result': ['ketquagiaithuong', 'ketqua'],
    'note': ['ghichusuco', 'ghichu'],
}


def _round_name_from_group(source_group, number):
    # "VÒNG 1 · ĐỢT 2 (08/11/2026)" names the round; the batch is carried by templateBatch.
    detailed_name = re.sub(r'\s*[·•,\-–—]?\s*(?:đợt|dot)\s*\d+\s*$', '', split_group_day(source_group)[0], flags=re.IGNORECASE)
    parts = re.split(r'\s*[-\u2013\u2014]\s*', detailed_name, maxsplit=1)
    if len(parts) == 2 and normalise_str(parts[0]).startswith(f'vong{number}'):
        detailed_name = parts[1].strip()
    elif normalise_str(detailed_name) == f'vong{number}':
        detailed_name = ''
    return detailed_name or ('V\u00f2ng ' + str(number))


def _is_official_round_layout(headers):
    """Official template columns are fixed: V:AJ, AK:AY, AZ:BN.

    Repeated labels such as Ng\u00e0y thi or \u0110i\u1ec3m are therefore resolved by their
    A1 position, not by the first matching label.
    """
    if len(headers) < 66:
        return False
    starts = (21, 36, 51)
    return all(
        index < len(headers) and normalise_str(headers[index]).endswith('dieukienthamgia')
        # A batch block ("VÒNG 1 · ĐỢT 2") shifts every later block.
        and not _group_round_batch(round_group_from_header(headers[index]))[1]
        for index in starts
    )


# Group label of one round block in row 1: "VÒNG 2" or "VÒNG 1 · ĐỢT 3".
ROUND_GROUP_PATTERN = re.compile(r'^vong(\d+)(?:dot(\d+))?$')
ROUND_FIELD_BY_LABEL = {
    **{normalise_str(label): key for label, key in zip(
        ('Điều kiện tham gia', 'Số báo danh (SBD)', 'Ngày thi', 'Giờ/Ca thi', 'Hình thức thi', 'Địa điểm/Phòng thi',
         'Link thi', 'Tài khoản/Mã truy cập', 'Mật khẩu', 'Trạng thái dự thi', 'Điểm', 'Tỷ lệ điểm', 'Xếp hạng',
         'Kết quả/Giải thưởng', 'Ghi chú/Sự cố'), ROUND_TEMPLATE_FIELD_ORDER)},
    'sobaodanh': 'sbd', 'sbd': 'sbd', 'dieukienduthi': 'eligibility',
}


GROUP_DAY_PATTERN = re.compile(r'^(.*?)\s*\(\s*(\d{1,2}/\d{1,2}/\d{4})\s*\)\s*$')


def split_group_day(group):
    """("VÒNG 1 · ĐỢT 2", date) from "VÒNG 1 · ĐỢT 2 (08/11/2026)"; the date is optional."""
    text = clean_txt(group)
    match = GROUP_DAY_PATTERN.match(text)
    if not match:
        return text, None
    return match.group(1).strip(), exam_day(match.group(2))


def _group_round_batch(group):
    """(round number, batch number or None) of a block label; (None, None) otherwise."""
    match = ROUND_GROUP_PATTERN.match(normalise_str(split_group_day(group)[0]))
    if not match:
        return None, None
    return int(match.group(1)), (int(match.group(2)) if match.group(2) else None)


def header_round_blocks(headers):
    """Round blocks found by their labels: [(round, batch, group label, {field: column index}, day)].

    ``headers`` are merged two-row headers ("VÒNG 1 · ĐỢT 2 (08/11/2026): Ngày thi").
    ``day`` is the batch date written in the label (None for an undated label).
    Columns the web does not know (inserted on the Sheet) are ignored.
    """
    # Group consecutive round-field columns by their group label first; a
    # repeated field starts a new block (an unlabelled block inherits the
    # previous label through the merged header).
    groups = []
    for index, header in enumerate(headers):
        raw = clean_txt(header)
        if ':' not in raw:
            continue
        group, title = raw.split(':', 1)
        field = ROUND_FIELD_BY_LABEL.get(normalise_str(title))
        if not field:
            continue
        group = group.strip()
        if groups and groups[-1][0] == group and field not in groups[-1][1]:
            groups[-1][1][field] = index
        else:
            groups.append((group, {field: index}))
    # Staff rename round labels on real tabs (FIMO 2026-2027: "LOẠI QUỐC GIA
    # (3 ĐỢT)"). A complete 15-field block whose label is not "VÒNG n" takes
    # the next round number in column order, after any labelled block.
    blocks, order, last_number = {}, [], 0
    for group, fields in groups:
        number, batch = _group_round_batch(group)
        if number is None:
            if len(fields) != len(ROUND_TEMPLATE_FIELD_ORDER):
                continue
            number, batch = last_number + 1, None
        if not 1 <= number <= 3:
            continue
        last_number = number
        key = (number, batch)
        if key not in blocks:
            blocks[key] = (group, {}, split_group_day(group)[1])
            order.append(key)
        for field, index in fields.items():
            blocks[key][1].setdefault(field, index)
    return [(number, batch, *blocks[(number, batch)]) for number, batch in order]


def history_from_sheet_row(headers, row):
    rounds = []
    blocks = header_round_blocks(headers)
    if any(block[1] for block in blocks):
        # A tab with batch blocks: every block is read by its own labels, so the
        # position of a block never decides which round or batch it belongs to.
        for number, batch, group, fields, day in blocks:
            values, columns = {}, {}
            for key in ROUND_TEMPLATE_FIELD_ORDER:
                index = fields.get(key)
                value = clean_txt(row[index]) if index is not None and index < len(row) else ''
                if value:
                    values[key] = value
                    columns[key] = _column_name(index)
            if values:
                values['eligibility'] = normalize_eligibility(values.get('eligibility'))
                values['round'] = _round_name_from_group(group, number)
                values['templateSlot'] = number
                if batch:
                    values['templateBatch'] = batch
                    if day:
                        # Checked against the session's batch day (a renumbered batch is skipped).
                        values['templateBatchDay'] = day.isoformat()
                values['templateColumns'] = columns
                rounds.append(values)
        return rounds
    if _is_official_round_layout(headers):
        for number, start in enumerate((21, 36, 51), start=1):
            values, columns = {}, {}
            source_group = round_group_from_header(headers[start])
            for offset, key in enumerate(ROUND_TEMPLATE_FIELD_ORDER):
                index = start + offset
                value = clean_txt(row[index]) if index < len(row) else ''
                if value:
                    values[key] = value
                    columns[key] = _column_name(index)
            if values:
                values['eligibility'] = normalize_eligibility(values.get('eligibility'))
                values['round'] = _round_name_from_group(source_group, number)
                values['templateSlot'] = number
                values['templateColumns'] = columns
                rounds.append(values)
        return rounds

    # Legacy/custom Sheet: retain header parsing, but remember the exact A1
    # columns that were selected so a later review can explain every mapping.
    for number in (1, 2, 3):
        prefix = f"vong{number}"
        values, columns = {}, {}
        source_group = ''
        for index, header in enumerate(headers):
            if index >= len(row):
                continue
            normalized = normalise_str(header)
            if not normalized.startswith(prefix):
                continue
            if not source_group:
                source_group = round_group_from_header(header)
            value = clean_txt(row[index])
            if not value:
                continue
            for key, aliases in ROUND_FIELD_ALIASES.items():
                matches = (
                    normalized.endswith('diem') and 'diadiem' not in normalized and 'tylediem' not in normalized
                    if key == 'score'
                    else any(alias in normalized for alias in aliases)
                )
                if matches:
                    values[key] = value
                    columns[key] = _column_name(index)
                    break
        if values:
            values['eligibility'] = normalize_eligibility(values.get('eligibility'))
            values['round'] = _round_name_from_group(source_group, number)
            values['templateSlot'] = number
            values['templateColumns'] = columns
            rounds.append(values)
    return rounds

def sync_candidate_payload(candidate):
    """Return the same record shape accepted by the reviewed import endpoint."""
    return {
        'code': candidate.get('code', ''), 'name': candidate.get('name', ''),
        'birthDate': candidate.get('birth_date', ''), 'identity': candidate.get('identity', ''),
        'email': candidate.get('email', ''), 'phone': candidate.get('phone', ''),
        'school': candidate.get('school', ''), 'className': candidate.get('class_name', ''),
        'city': candidate.get('city', ''), 'ward': candidate.get('ward', ''),
        'nationality': candidate.get('nationality', ''), 'grade': candidate.get('grade', ''),
        'address': candidate.get('address', ''), 'contests': candidate.get('contests', ''),
        'achievement': candidate.get('achievement', ''), 'highestRound': candidate.get('highest_round', ''),
        'parent': candidate.get('parent', ''), 'updated': candidate.get('updated', ''),
        'subject': candidate.get('registration', {}).get('subject', ''),
        'category': candidate.get('registration', {}).get('category', ''),
        'registrationMethod': candidate.get('registration', {}).get('registrationMethod', ''),
        'registrationUnit': candidate.get('registration', {}).get('registrationUnit', ''),
        'teamName': candidate.get('registration', {}).get('teamName', ''),
        'examLanguage': candidate.get('registration', {}).get('examLanguage', ''),
        'generalNote': candidate.get('registration', {}).get('generalNote', ''),
        'certificateLink': candidate.get('registration', {}).get('certificateLink', ''),
        'examHistory': candidate.get('exam_history', []),
    }


def session_is_past(session_id):
    """A finished session or one of an earlier school year.

    Its tab records the pupil as they were then (last year's class, that
    season's award). It may fill an empty profile field but never overwrites
    the shared profile used by this year's contests.
    """
    from .sheet_publication import academic_year_for_date, session_academic_year
    session = ExamSession.objects.filter(pk=session_id).first() if session_id else None
    if not session:
        return False
    if normalise_str(session.phase) == 'hoanthanh':
        return True
    year = session_academic_year(session)
    return bool(year) and year < academic_year_for_date(timezone.localdate())


def build_sheet_preview(incoming, headers, columns, raw, session_id, source_url, sheet_tab='', source_row_offset=1, update_mode='replace-nonempty', import_empty_values=True):
    past_session = session_is_past(session_id)
    preview_session = ExamSession.objects.filter(id=session_id).first() if session_id else None
    session_rounds = [config for config in ((preview_session.rounds if preview_session else []) or []) if isinstance(config, dict)]
    existing = list(Candidate.objects.all())
    # Compare against memberships in this session, not every historic profile.
    session_candidates = list(Candidate.objects.filter(participations__session_id=session_id).distinct()) if session_id else []
    session_candidate_ids = {candidate.id for candidate in session_candidates}
    matched_session_candidate_ids = set()
    created = matched = conflicts = changed = unchanged = 0
    rows = []
    profile_fields = (
        ('name', 'name', 'Họ và tên'), ('birth_date', 'birth_date', 'Ngày sinh'), ('identity', 'identity', 'CCCD/Hộ chiếu'), ('email', 'email', 'Email'),
        ('phone', 'phone', 'Số điện thoại'), ('school', 'school', 'Trường'), ('class_name', 'class_name', 'Lớp'), ('city', 'city', 'Tỉnh/Thành phố'),
        ('ward', 'ward', 'Xã/Phường'), ('nationality', 'nationality', 'Quốc tịch'), ('grade', 'grade', 'Khối lớp'), ('address', 'address', 'Địa chỉ'),
        ('achievement', 'achievement', 'Kết quả cao nhất'), ('highest_round', 'highest_round', 'Vòng cao nhất đã đạt'), ('parent', 'parent', 'Phụ huynh'),
    )
    for source_index, item in enumerate(incoming, start=source_row_offset):
        assessments = []
        for candidate in existing:
            assessment = candidate_match_assessment({
                'name': candidate.name, 'birth_date': candidate.birth_date, 'identity': candidate.identity,
                'email': candidate.email, 'phone': candidate.phone, 'school': candidate.school,
                'class_name': candidate.class_name, 'city': candidate.city, 'ward': candidate.ward,
                'address': candidate.address,
            }, item)
            if assessment:
                assessments.append((candidate, assessment))
        confirmed = [(candidate, assessment) for candidate, assessment in assessments if assessment['status'] == 'confirmed']
        same_code = next((candidate for candidate in existing if item.get('code') and candidate.code.upper() == item['code'].upper()), None)
        trusted_code = same_code if code_matches_candidate(item, same_code) else None
        base = trusted_code or (confirmed[0][0] if len(confirmed) == 1 else same_code)
        possible = [(candidate, assessment) for candidate, assessment in assessments if assessment['status'] == 'possible']
        # Mirror the selected import policy. The old implementation always
        # previewed fill-empty changes, even though the default policy replaces
        # non-empty source values.
        changed_fields = []
        changes = []

        def add_change(field, label, current, incoming_value, profile=False):
            current_value = clean_txt(current)
            next_value = clean_txt(incoming_value)
            can_write = next_value and (
                not current_value if update_mode == 'fill-empty' or (profile and past_session)
                else (import_empty_values or bool(current_value))
            )
            same_percentage = field.endswith('.scoreRate') and format_sheet_percentage(current_value) == format_sheet_percentage(next_value)
            if can_write and current_value != next_value and not same_percentage:
                changed_fields.append(field)
                changes.append({'field': field, 'label': label, 'current': current_value, 'next': next_value})

        block_results = None
        if base:
            matched += 1
            if base.id in session_candidate_ids:
                matched_session_candidate_ids.add(base.id)
            for model_field, incoming_field, label in profile_fields:
                incoming_value = clean_txt(item.get(incoming_field))
                add_change(model_field, label, getattr(base, model_field), incoming_value, profile=True)
            participation = CandidateParticipation.objects.filter(candidate=base, session_id=session_id).select_related('session').prefetch_related('round_results').first() if session_id else None
            if not participation:
                add_change('session', 'Kỳ tổ chức', '', 'Thêm vào kỳ tổ chức')
            else:
                registration_fields = {
                    'subject': 'subject', 'category': 'category', 'registrationMethod': 'registration_method',
                    'registrationUnit': 'registration_unit', 'teamName': 'team_name', 'examLanguage': 'exam_language',
                    'generalNote': 'general_note', 'certificateLink': 'certificate_link',
                }
                for incoming_field, model_field in registration_fields.items():
                    incoming_value = clean_txt((item.get('registration') or {}).get(incoming_field))
                    add_change(f'registration.{incoming_field}', incoming_field, getattr(participation, model_field), incoming_value)
                existing_rounds = list(participation.round_results.all())
                block_results = existing_rounds
                configured_rounds = [config for config in (participation.session.rounds or []) if isinstance(config, dict)]
                for history_index, history_item in enumerate(item.get('exam_history') or []):
                    incoming_round = clean_txt(history_item.get('round'))
                    # Same round resolution as the import itself (the Sheet's group
                    # label, e.g. "LOẠI QUỐC GIA (3 ĐỢT)", maps by position to the
                    # session's round), so a stale result of another round is never
                    # compared and the row is not reported as changed forever.
                    resolved = resolve_history_round(configured_rounds, history_item, history_index)
                    if resolved['problem']:
                        continue
                    round_id = resolved['round_id']
                    if resolved['batch']:
                        # One result per round and batch: compare only with that batch.
                        incoming_round = f'{incoming_round} · Đợt {resolved["batch"]}'
                        action, existing_round, _ = batch_block_target(existing_rounds, resolved, history_item)
                        if action == 'skip':
                            continue
                    else:
                        same_id = [round_item for round_item in existing_rounds if round_id and round_item.round_id == round_id]
                        existing_round = (same_id[0] if len(same_id) == 1 else next((round_item for round_item in same_id if round_item.occurrence_id), None)) if same_id else None
                        existing_round = existing_round or next((round_item for round_item in existing_rounds if clean_txt(round_item.round_name).casefold() == incoming_round.casefold()), None)
                        if not existing_round and not round_id and history_index < len(existing_rounds):
                            existing_round = existing_rounds[history_index]
                    if not existing_round:
                        add_change(f'round.{incoming_round}', incoming_round or 'Vòng thi', '', 'Thêm dữ liệu vòng')
                        continue
                    for payload_field, model_field in ROUND_HISTORY_FIELD_MAP.items():
                        incoming_value = clean_txt(history_item.get(payload_field))
                        if payload_field == 'date' and incoming_value:
                            incoming_value = parse_dob(incoming_value) or incoming_value
                        add_change(
                            f'round.{incoming_round}.{payload_field}',
                            f'{incoming_round or "V?ng thi"} · {payload_field}',
                            getattr(existing_round, model_field), incoming_value,
                        )
            if changed_fields:
                changed += 1
            else:
                unchanged += 1
        # A trusted code wins over look-alike duplicate profiles already on web.
        is_conflict = not trusted_code and (len(confirmed) > 1 or (not base and bool(possible)))
        if is_conflict:
            conflicts += 1
            if base:
                matched -= 1
                if changed_fields:
                    changed -= 1
                else:
                    unchanged -= 1
        elif not base:
            created += 1
        payload = sync_candidate_payload(item)
        payload['_preview'] = {
            'sourceRow': source_index,
            'status': 'conflict' if is_conflict else ('new' if not base else ('changed' if changed_fields else 'unchanged')),
            'matchedCode': base.code if base else '',
            'changedFields': changed_fields,
            'changes': changes,
            # Blocks the import skips (e.g. a date of another batch); logged, never applied.
            'skippedBlocks': history_block_problems(session_rounds, item.get('exam_history'), block_results),
        }
        rows.append(payload)

    # Do not hide the other side of a count mismatch. These people are already
    # in the selected session on Fermat but have no safe counterpart in Sheet.
    # Import does not remove them automatically.
    web_only_records = [
        {
            'code': candidate.code,
            'name': candidate.name,
            'birthDate': candidate.birth_date or '',
            'identity': candidate.identity or '',
            'email': candidate.email or '',
            'phone': candidate.phone or '',
            'school': candidate.school or '',
            'className': candidate.class_name or '',
        }
        for candidate in session_candidates
        if candidate.id not in matched_session_candidate_ids
    ]

    mapped = []
    used_indices = set()
    for field, index in columns.items():
        if isinstance(index, int) and 0 <= index < len(headers):
            mapped.append({'field': field, 'column': headers[index], 'index': index + 1})
            used_indices.add(index)
    for index, header in enumerate(headers):
        normalized = normalise_str(header)
        if index not in used_indices and any(normalized.startswith(f'vong{number}') for number in (1, 2, 3)):
            mapped.append({'field': 'examHistory', 'column': header, 'index': index + 1})
            used_indices.add(index)
    round_groups = []
    for header in headers:
        group = round_group_from_header(header)
        if normalise_str(group).startswith('vong') and group not in round_groups:
            round_groups.append(group)
    warnings = []
    if 'name' not in columns:
        warnings.append('Không nhận diện được cột Họ và tên thí sinh.')
    if not any(field in columns for field in ('cccd', 'email', 'phone')):
        warnings.append('Không có CCCD, email hoặc số điện thoại; việc đối chiếu hồ sơ trùng sẽ kém chính xác.')
    if conflicts:
        warnings.append(f'Có {conflicts} hồ sơ cần người dùng xác nhận trước khi nhập.')
    return {
        'success': True,
        'records': rows,
        'summary': {
            'total': len(rows), 'new': created, 'matched': matched, 'changed': changed,
            'unchanged': unchanged, 'conflicts': conflicts,
            'webOnly': len(web_only_records),
        },
        'webOnlyRecords': web_only_records,
        'mapping': {
            'headerCount': len(headers), 'mapped': mapped,
            'unmapped': [header for index, header in enumerate(headers) if header and index not in used_indices],
            'roundGroups': round_groups,
        },
        'warnings': warnings,
        'source': {
            'url': source_url, 'sheetTab': sheet_tab,
            'fingerprint': hashlib.sha256(raw.encode('utf-8')).hexdigest(),
        },
    }


def merge_registration_data(existing, incoming, *, clear_empty=False):
    """Merge incoming registration fields into the stored dict.

    Keys only the web knows (payment proof, public registration id, form row,
    school fee...) are kept. A blank incoming value never erases stored data,
    except with ``clear_empty`` (a person emptied that field on the web).
    """
    merged = dict(existing or {})
    for key, value in (incoming or {}).items():
        key = str(key)
        if value in (None, '') or (isinstance(value, str) and not value.strip()):
            if clear_empty:
                merged.pop(key, None)
            continue
        merged[key] = value
    return merged


def history_for_session(history, session):
    """Keep only round data that belongs to this session.

    A candidate's history spans every competition they ever sat. Adding them
    to a new session must never copy rounds of another session (IMO 2026
    results into FIMO 2026-2027) or rounds the session does not have.
    """
    round_ids = {str(item.get('id')) for item in (session.rounds or []) if isinstance(item, dict) and item.get('id')}
    kept = []
    for item in history or []:
        if not isinstance(item, dict):
            continue
        source_session = str(item.get('sessionId') or '').strip()
        round_id = str(item.get('roundId') or '').strip()
        if source_session and source_session != str(session.pk):
            continue
        if round_id and round_ids and round_id not in round_ids:
            continue
        kept.append(item)
    return kept


def upsert_participation_history(candidate, session_id, history, source='', registration=None,
                                 update_mode='replace-nonempty', import_empty_values=True, historical_import=False,
                                 skipped_blocks=None):
    """Store one session membership and each populated round of it.

    Single implementation for every path (Sheet scan, manual Sheet import,
    school Excel). Rules follow the Sheet import:
    - a blank incoming cell never erases web data;
    - a round result is merged into the existing one of the same round
      (including the one with a blank occurrence), never duplicated; in a
      round held in several batches ("đợt") each batch is its own result;
    - new results take the session's configured round name;
    - "Trạng thái dự thi" is not imported (ROUND_HISTORY_FIELD_MAP);
    - a new membership with no round data enters the first configured round,
      so it shows in that round's roster (no room/date/slot is assigned).

    ``update_mode='fill-empty'`` only fills empty fields (school Excel).
    ``import_empty_values=False`` only updates fields that already have a value
    and does not create new rounds for an existing membership.
    ``skipped_blocks``: a list that receives the reason of every skipped block.
    """
    if not session_id:
        return None
    session = ExamSession.objects.filter(id=session_id).first()
    if not session:
        return None
    participation, participation_created = CandidateParticipation.objects.get_or_create(
        candidate=candidate,
        session=session,
        defaults={'source': source or '', 'registration_data': {'historicalImport': True} if historical_import else {}},
    )
    fill_empty = update_mode == 'fill-empty'
    updates = []
    if source and participation.source != source:
        participation.source = source
        updates.append('source')
    registration = registration or {}
    registration_fields = {
        'subject': 'subject', 'category': 'category', 'registrationMethod': 'registration_method',
        'registrationUnit': 'registration_unit', 'teamName': 'team_name', 'examLanguage': 'exam_language',
        'generalNote': 'general_note', 'certificateLink': 'certificate_link',
    }
    for payload_field, model_field in registration_fields.items():
        value = clean_txt(registration.get(payload_field))
        current = clean_txt(getattr(participation, model_field))
        if not value or value == current:
            continue
        if fill_empty and current:
            continue
        if not fill_empty and not import_empty_values and not participation_created and not current:
            continue
        setattr(participation, model_field, value)
        updates.append(model_field)
    if registration:
        stored = participation.registration_data or {}
        if fill_empty:
            merged_registration = dict(stored)
            for key, value in registration.items():
                if value not in (None, '') and not clean_txt(merged_registration.get(key)):
                    merged_registration[str(key)] = value
        elif not import_empty_values and not participation_created:
            merged_registration = dict(stored)
            for key, value in registration.items():
                if value not in (None, '') and clean_txt(merged_registration.get(key)):
                    merged_registration[str(key)] = value
        else:
            merged_registration = merge_registration_data(stored, registration)
        if merged_registration != stored:
            participation.registration_data = merged_registration
            updates.append('registration_data')
    if updates:
        participation.save(update_fields=list(set(updates)) + ['updated_at'])

    from .views import ensure_sheet_room_assignment
    configured_rounds = [item for item in (session.rounds or []) if isinstance(item, dict)]
    history = history_for_session(history, session)
    for position, item in enumerate(history or []):
        if not isinstance(item, dict):
            continue
        round_name = clean_txt(item.get('round'))
        if not round_name:
            continue
        values = {
            model_field: clean_txt(item.get(payload_field))
            for payload_field, model_field in ROUND_HISTORY_FIELD_MAP.items()
        }
        if values.get('eligibility'):
            values['eligibility'] = normalize_eligibility(values['eligibility'])
        if values.get('exam_date'):
            values['exam_date'] = parse_dob(values['exam_date']) or values['exam_date']
        resolved = resolve_history_round(configured_rounds, item, position)
        if resolved['problem']:
            # Reported to the caller; the row's other blocks still import.
            if skipped_blocks is not None:
                skipped_blocks.append(resolved['problem'])
            continue
        round_config = resolved['config']
        values['round_id'] = resolved['round_id']
        values['raw_data'] = {str(key): value for key, value in item.items() if value not in (None, '')}
        if resolved['batch']:
            # One result per round and batch. A batch block only fills that
            # batch's result or an unplaced one, never another batch's result.
            action, existing_result, problem = batch_block_target(
                list(RoundResult.objects.filter(participation=participation)), resolved, item)
            if action == 'skip':
                if problem and skipped_blocks is not None:
                    skipped_blocks.append(problem)
                continue
            values['occurrence_id'] = batch_result_occurrence(existing_result, resolved)
        else:
            values['occurrence_id'] = resolved['occurrence_id']
            existing_result = RoundResult.objects.filter(participation=participation, round_id=values['round_id'], occurrence_id=values['occurrence_id']).first() if values['round_id'] and values['occurrence_id'] else RoundResult.objects.filter(participation=participation, round_name=round_name, occurrence_id=values['occurrence_id']).first()
            if not existing_result and values['round_id']:
                # A registration made before the slot was known has a blank
                # occurrence. Fill that row instead of creating a second result for
                # the same round (the Sheet would then be rewritten from the empty one).
                same_round = RoundResult.objects.filter(participation=participation, round_id=values['round_id'])
                existing_result = same_round.filter(occurrence_id='').first() or (same_round.first() if same_round.count() == 1 else None)
        if existing_result:
            if not values.get('round_id'):
                values['round_id'] = existing_result.round_id
            for model_field in ROUND_HISTORY_FIELD_MAP.values():
                current = clean_txt(getattr(existing_result, model_field))
                if (
                    not values.get(model_field)
                    or (fill_empty and current)
                    or (not fill_empty and not import_empty_values and not current)
                ):
                    values[model_field] = getattr(existing_result, model_field)
            for key, value in values.items():
                setattr(existing_result, key, value)
            existing_result.save()
            ensure_sheet_room_assignment(existing_result)
        elif import_empty_values or participation_created:
            # Use the session's own round name, not the Sheet's upper-case group label.
            saved = RoundResult.objects.create(participation=participation, round_name=clean_txt(round_config.get('name')) or round_name, **values)
            ensure_sheet_room_assignment(saved)
    # A new registration enters the first configured round so it is visible in that roster.
    if not participation.round_results.exists():
        first_round_config = next((item for item in configured_rounds if clean_txt(item.get('name'))), None)
        first_round = clean_txt((first_round_config or {}).get('name')) or 'Vòng 1'
        RoundResult.objects.get_or_create(
            participation=participation,
            round_name=first_round,
            defaults={'round_id': clean_txt((first_round_config or {}).get('id'))},
        )
    return participation


def append_existing_candidate_link_note(candidate, session_id, previous_session_ids):
    """Leave a readable trace when an import reuses a profile in another session."""
    session = ExamSession.objects.filter(id=session_id).first()
    if not session:
        return
    previous_sessions = list(ExamSession.objects.filter(id__in=previous_session_ids).exclude(id=session_id).values_list('code', 'name'))
    previous_label = ', '.join(f'{code} · {name}' for code, name in previous_sessions) or 'chưa có kỳ tổ chức khác được ghi nhận'
    LogNote.objects.create(
        key=f'candidate-{candidate.code}:import-link:{uuid.uuid4().hex}',
        entity_key=f'candidate-{candidate.code}',
        content=f'Hệ thống nhận diện hồ sơ đã có. Đã bổ sung dữ liệu vào kỳ tổ chức {session.code} · {session.name}. Thí sinh đã từng thi: {previous_label}.',
        updated_by='Hệ thống FT Workspace',
        system=True,
    )
def sync_session_candidate_totals():
    sessions = ExamSession.objects.all()
    totals = {}
    for candidate_id, session_id in CandidateParticipation.objects.values_list('candidate_id', 'session_id'):
        totals.setdefault(session_id, set()).add(candidate_id)

    # Include explicit legacy memberships; a contest label alone is not a
    # registration and must never re-add a removed candidate to a session.
    # Only the three columns needed: loading whole rows decodes every
    # candidate's exam history and slowed every form webhook call.
    for candidate_id, name, session_ids in Candidate.objects.values_list('pk', 'name', 'session_ids'):
        if valid_candidate_name(name):
            for session_id in session_ids or []:
                totals.setdefault(session_id, set()).add(candidate_id)

    for session in sessions:
        next_count = len(totals.get(session.id, set()))
        if session.candidates_count == next_count:
            continue
        session.candidates_count = next_count
        session.save(update_fields=['candidates_count', 'updated_at'])

PROFILE_EXPORT_HEADERS = [
    'STT', 'Mã hồ sơ', 'Họ và tên thí sinh', 'Ngày sinh', 'Số CCCD/Hộ chiếu', 'Quốc tịch',
    'Họ tên phụ huynh', 'Số điện thoại', 'Email', 'Tỉnh/Thành phố', 'Xã/phường', 'Địa chỉ liên hệ',
    'Trường', 'Lớp đang học (ví dụ: 6A1)', 'Khối lớp',
]
REGISTRATION_EXPORT_HEADERS = ['Môn thi/Lĩnh vực', 'Bảng thi/Category', 'Hình thức đăng ký', 'Tên đội/Nhóm', 'Ngôn ngữ thi', 'Ghi chú']
ROUND_EXPORT_HEADERS = [
    'Điều kiện tham gia', 'Số báo danh (SBD)', 'Ngày thi', 'Giờ/Ca thi', 'Hình thức thi', 'Địa điểm/Phòng thi',
    'Link thi', 'Tài khoản/Mã truy cập', 'Mật khẩu', 'Trạng thái dự thi', 'Điểm', 'Tỷ lệ điểm', 'Xếp hạng',
    'Kết quả/Giải thưởng', 'Ghi chú/Sự cố',
]
SUMMARY_EXPORT_HEADERS = ['Vòng cao nhất đã đạt', 'Kết quả cao nhất', 'Link chứng nhận', 'Ngày cập nhật gần nhất']
EXPORT_HEADERS = PROFILE_EXPORT_HEADERS + REGISTRATION_EXPORT_HEADERS + ROUND_EXPORT_HEADERS * 3 + SUMMARY_EXPORT_HEADERS
EXPORT_GROUP_HEADERS = (
    ['HỒ SƠ THÍ SINH'] + [''] * (len(PROFILE_EXPORT_HEADERS) - 1)
    + ['THÔNG TIN ĐĂNG KÝ'] + [''] * (len(REGISTRATION_EXPORT_HEADERS) - 1)
    + ['VÒNG 1'] + [''] * (len(ROUND_EXPORT_HEADERS) - 1)
    + ['VÒNG 2'] + [''] * (len(ROUND_EXPORT_HEADERS) - 1)
    + ['VÒNG 3'] + [''] * (len(ROUND_EXPORT_HEADERS) - 1)
    + ['TỔNG HỢP'] + [''] * (len(SUMMARY_EXPORT_HEADERS) - 1)
)


def session_sheet_layout(session, compact=False):
    """Ordered round blocks of the session tab, 15 columns each.

    Chốt 25/11/2026: a round held in several batches ("đợt": slots on two or
    more exam days) gets one block per batch, labelled "VÒNG n · ĐỢT k", in
    that round's position. Other rounds keep one "VÒNG n" block, so a
    single-batch session has exactly the 70-column template.
    ``compact`` gives the old one-block-per-round layout (tabs not migrated);
    ``scored`` then marks a batched round, shown by its best batch.
    """
    configured = [item for item in (((session.rounds if session else None) or [])) if isinstance(item, dict)]
    blocks = []
    for position in (1, 2, 3):
        config = configured[position - 1] if position <= len(configured) else {}
        slots = [slot for slot in config.get('slots') or [] if isinstance(slot, dict)]
        days = batch_days(config)
        base = {'round_pos': position, 'round_id': clean_txt(config.get('id'))}
        if len(days) >= 2 and not compact:
            for number, day in enumerate(days, start=1):
                blocks.append({**base, 'batch': number, 'day': day, 'scored': True,
                               'slot_ids': [clean_txt(slot.get('id')) for slot in slots if clean_txt(slot.get('id')) and parse_date(slot.get('date')) == day],
                               # The date pins the block: a renumbered batch is never written into it.
                               'label': f'VÒNG {position} · ĐỢT {number} ({day.strftime("%d/%m/%Y")})'})
        else:
            blocks.append({**base, 'batch': None, 'day': None, 'scored': len(days) >= 2,
                           'slot_ids': [clean_txt(slot.get('id')) for slot in slots if clean_txt(slot.get('id'))],
                           'label': f'VÒNG {position}'})
    return blocks


def session_sheet_headers(session, compact=False):
    """(group row, header row) of the session tab for its round layout."""
    layout = session_sheet_layout(session, compact)
    groups = ['HỒ SƠ THÍ SINH'] + [''] * (len(PROFILE_EXPORT_HEADERS) - 1) + ['THÔNG TIN ĐĂNG KÝ'] + [''] * (len(REGISTRATION_EXPORT_HEADERS) - 1)
    for block in layout:
        groups += [block['label']] + [''] * (len(ROUND_EXPORT_HEADERS) - 1)
    groups += ['TỔNG HỢP'] + [''] * (len(SUMMARY_EXPORT_HEADERS) - 1)
    headers = PROFILE_EXPORT_HEADERS + REGISTRATION_EXPORT_HEADERS + ROUND_EXPORT_HEADERS * len(layout) + SUMMARY_EXPORT_HEADERS
    return groups, headers


SCORE_PATTERN = re.compile(r'^\s*(\d+(?:[.,]\d+)?)\s*(?:/\s*(\d+(?:[.,]\d+)?))?\s*(?:điểm|đ)?\s*$', re.IGNORECASE)


def score_value(result):
    """Comparable score of a result: the percentage rate, else the score cell.

    "86,7%" -> 86.7; "34/50" -> 68.0 (as a percentage, comparable with a rate);
    "45,5 điểm" -> 45.5. Anything else is None (ranked lowest).
    """
    rate = re.fullmatch(r'\s*(\d+(?:[.,]\d+)?)\s*%\s*', clean_txt(getattr(result, 'score_rate', '')))
    if rate:
        return float(rate.group(1).replace(',', '.'))
    match = SCORE_PATTERN.match(clean_txt(getattr(result, 'score', '')))
    if not match:
        return None
    value = float(match.group(1).replace(',', '.'))
    if match.group(2):
        total = float(match.group(2).replace(',', '.'))
        return value / total * 100 if total else None
    return value


def _score_key(result):
    value = score_value(result)
    return (value is not None, value if value is not None else 0.0)


def _round_key(result):
    return (_award_rank(result), parse_exam_date(result.exam_date), str(result.pk))


def _batch_key(result):
    """Best batch of one round: award, then the highest score, then the latest date."""
    return (_award_rank(result), _score_key(result), parse_exam_date(result.exam_date), str(result.pk))


def _round_positions(round_results, configured_rounds):
    """{template position: [results]} and results with no position (no configured rounds)."""
    groups, leftovers = {}, []
    by_id = {clean_txt(item.get('id')): index for index, item in enumerate(configured_rounds, start=1) if clean_txt(item.get('id'))}
    by_name = {normalise_str(item.get('name')): index for index, item in enumerate(configured_rounds, start=1) if normalise_str(item.get('name'))}
    for item in round_results:
        slot = by_id.get(clean_txt(item.round_id)) or by_name.get(normalise_str(item.round_name))
        if not slot:
            match = re.search(r'(?<!\d)([1-3])(?!\d)', clean_txt(item.round_name))
            slot = int(match.group(1)) if match else None
        if slot and slot <= 3:
            groups.setdefault(slot, []).append(item)
        elif not configured_rounds:
            leftovers.append(item)
    return groups, leftovers


def _round_slots(round_results, configured_rounds):
    """Place a result in the configured template slot, never by DB ordering."""
    groups, leftovers = _round_positions(round_results, configured_rounds)
    slots = {slot: max(items, key=_round_key) for slot, items in groups.items()}
    for number in (1, 2, 3):
        if number not in slots and leftovers:
            slots[number] = leftovers.pop(0)
    return slots


def _layout_slots(round_results, configured_rounds, layout):
    """({block index: result shown there}, {round position: result counted for the round}).

    A batch result goes to the block of its slot, else of its exam date; an
    unplaced result goes to the round's first batch block. A batched round
    counts its best batch (highest award, then score).
    """
    groups, leftovers = _round_positions(round_results, configured_rounds)
    placed, counted = {}, {}
    # Rounds in order of first appearance, as before, so ties in the summary resolve identically.
    for position in list(groups):
        indexes = [index for index, block in enumerate(layout) if block['round_pos'] == position]
        items = groups.get(position) or []
        if not indexes or not items:
            continue
        if layout[indexes[0]]['batch'] is None:
            best = max(items, key=_batch_key if layout[indexes[0]].get('scored') else _round_key)
            placed[indexes[0]] = counted[position] = best
            continue
        by_block = {}
        for item in items:
            target = next((index for index in indexes if item.occurrence_id and item.occurrence_id in layout[index]['slot_ids']), None)
            if target is None:
                day = exam_day(item.exam_date)
                target = next((index for index in indexes if day and layout[index]['day'] == day), indexes[0])
            by_block.setdefault(target, []).append(item)
        for index, block_items in by_block.items():
            placed[index] = max(block_items, key=_batch_key)
        counted[position] = max((placed[index] for index in by_block), key=_batch_key)
    for position in (1, 2, 3):
        if position not in counted and leftovers:
            indexes = [index for index, block in enumerate(layout) if block['round_pos'] == position]
            placed[indexes[0]] = counted[position] = leftovers.pop(0)
    return placed, counted


def _session_highest_round(slots, configured_rounds):
    awarded_slots = [slot for slot, result in slots.items() if _award_rank(result)]
    if not awarded_slots:
        return ''
    slot = max(awarded_slots)
    config = configured_rounds[slot - 1] if slot <= len(configured_rounds) else {}
    name = clean_txt(config.get('name')) or clean_txt(slots[slot].round_name)
    return f'V\u00f2ng {slot} \u2013 {name}' if name else f'V\u00f2ng {slot}'


def _award_rank(result):
    """A registration, eligibility or non-award outcome is never an achievement."""
    award = normalise_str(result.result)
    if not award or any(word in award for word in ('khongcogiai', 'khongdat', 'nogiai', 'noaward', 'noresult', 'chuathi', 'pending', 'eligible', 'dudieukien', 'thamgia', 'participation')) or award in {'0', 'na', 'none', 'null', 'vangmat', 'absent'}:
        return 0
    if normalise_str(result.attendance) in {'vang', 'vangmat', 'absent', 'khongduthi', 'chuathi', 'chuaduthi'}:
        return 0
    exam_date = parse_exam_date(result.exam_date)
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', exam_date) and datetime.date.fromisoformat(exam_date) > timezone.localdate():
        return 0
    for rank, words in ((5, ('vang', 'gold', 'champion', 'giainhat', 'firstprize')), (4, ('bac', 'silver', 'sliver', 'giainhi', 'secondprize')), (3, ('dong', 'bronze', 'giaiba', 'thirdprize')), (2, ('khuyenkhich', 'merit', 'honour', 'honor', 'distinction'))):
        if any(word in award for word in words):
            return rank
    return 1 if award.startswith(('giai', 'prize', 'award')) else 0


def session_registration_time(participation):
    """The first membership in this session; never a shared profile's update."""
    from django.utils.dateparse import parse_datetime
    raw = (participation.registration_data or {}).get('registeredAt')
    value = parse_datetime(str(raw)) if raw else None
    value = value or participation.created_at
    if timezone.is_naive(value):
        value = timezone.make_aware(value)
    return timezone.localtime(value).strftime('%d/%m/%Y %H:%M')


def candidate_body_format_requests(sheet_id, start_row, end_row, column_count=None):
    """Data formatting is independent of the colored two-row template header."""
    if end_row <= start_row:
        return []
    body = {'sheetId': sheet_id, 'startRowIndex': start_row, 'endRowIndex': end_row,
            'startColumnIndex': 0, 'endColumnIndex': column_count or len(EXPORT_HEADERS)}
    requests = [{'repeatCell': {'range': body, 'cell': {'userEnteredFormat': {
        'backgroundColor': {'red': 1, 'green': 1, 'blue': 1},
        'backgroundColorStyle': {'rgbColor': {'red': 1, 'green': 1, 'blue': 1}},
        'horizontalAlignment': 'LEFT', 'wrapStrategy': 'CLIP',
        'textFormat': {'bold': False, 'foregroundColor': {'red': 0, 'green': 0, 'blue': 0},
                       'foregroundColorStyle': {'rgbColor': {'red': 0, 'green': 0, 'blue': 0}}},
    }}, 'fields': 'userEnteredFormat(backgroundColor,backgroundColorStyle,horizontalAlignment,wrapStrategy,textFormat.bold,textFormat.foregroundColor,textFormat.foregroundColorStyle)'}}]
    for column in (1, 4, 7):
        requests.append({'repeatCell': {'range': dict(body, startColumnIndex=column, endColumnIndex=column + 1),
            'cell': {'userEnteredFormat': {'numberFormat': {'type': 'TEXT'}}},
            'fields': 'userEnteredFormat.numberFormat'}})
    return requests

def session_candidate_sort_key(candidate):
    """Sort a session roster by grade, then the culturally appropriate given name."""
    grade_source = clean_txt(candidate.grade) or clean_txt(candidate.class_name)
    grade_match = re.search(r'\d+', grade_source)
    grade = int(grade_match.group()) if grade_match else 999
    words = [word for word in re.split(r'\s+', clean_txt(candidate.name)) if word]
    nationality = normalise_str(candidate.nationality)
    # Empty nationality remains Vietnamese for the existing SCO data. For an
    # overseas record, use its first name instead of applying Vietnamese order.
    is_vietnamese = not nationality or nationality in {'vietnam', 'viet nam'}
    given_name = words[-1] if is_vietnamese and words else (words[0] if words else '')
    return (grade, normalise_str(given_name), normalise_str(candidate.name), normalise_str(candidate.code))

def format_sheet_date(value):
    """Write dates in the Vietnamese template's stable DD/MM/YYYY display format."""
    parsed = parse_dob(value)
    if re.fullmatch(r'\d{4}-\d{2}-\d{2}', parsed):
        return datetime.date.fromisoformat(parsed).strftime('%d/%m/%Y')
    return clean_txt(value)


def format_sheet_percentage(value):
    """Use a decimal comma for a simple percentage in Vietnamese Google Sheets."""
    raw = clean_txt(value)
    match = re.fullmatch(r'([+-]?\d+)[\.,](\d+)(\s*%)?', raw)
    if not match:
        return raw
    return f'{match.group(1)},{match.group(2)}{match.group(3) or ""}'


def _round_export_values(result):
    if not result:
        return [''] * len(ROUND_EXPORT_HEADERS)
    return [
        result.eligibility, result.sbd, format_sheet_date(result.exam_date), result.time_slot, result.mode, result.location,
        # Attendance goes to the room Sheet only; a blank here keeps whatever the tab already shows.
        result.link, result.account, result.password, '', result.score, format_sheet_percentage(result.score_rate),
        result.rank, result.result, result.note,
    ]


def session_export_rows(session_id, compact=False):
    """Build a re-importable export matching the official candidate template.

    Columns follow ``session_sheet_layout``: one block per batch of a batched
    round. ``compact`` keeps the old 70-column layout for a tab not migrated yet.
    """
    session = ExamSession.objects.filter(id=session_id).first()
    configured_rounds = [item for item in ((session.rounds if session else []) or []) if isinstance(item, dict)]
    layout = session_sheet_layout(session, compact)
    rows = [list(row) for row in session_sheet_headers(session, compact)]
    participations = list(
        CandidateParticipation.objects.filter(session_id=session_id)
        .select_related('candidate')
        .prefetch_related('round_results')
    )
    participations.sort(key=lambda item: session_candidate_sort_key(item.candidate))
    for sequence, participation in enumerate(participations, start=1):
        candidate = participation.candidate
        row = [
            sequence, candidate.code, candidate.name, format_sheet_date(candidate.birth_date), format_identity(candidate.identity), candidate.nationality or '',
            candidate.parent or '', format_phone(candidate.phone), candidate.email or '', candidate.city or '', candidate.ward or '', candidate.address or '',
            candidate.school or '', candidate.class_name or '', candidate.grade or '',
            participation.subject or '', participation.category or '', participation.registration_method or '', participation.team_name or '',
            participation.exam_language or '', participation.general_note or '',
        ]
        placed, slots = _layout_slots(list(participation.round_results.all()), configured_rounds, layout)
        for index in range(len(layout)):
            row.extend(_round_export_values(placed.get(index)))
        awarded = [result for result in slots.values() if _award_rank(result)]
        best = max(awarded, key=lambda result: (_award_rank(result), parse_exam_date(result.exam_date)), default=None)
        row.extend([_session_highest_round(slots, configured_rounds), clean_txt(best.result) if best else '', participation.certificate_link or '', session_registration_time(participation)])
        rows.append(row)
    return rows

def _sheet_range_title(title):
    return "'" + title.replace("'", "''") + "'"


def _column_name(index):
    """Return the familiar A1 column name for a zero-based index."""
    name = ''
    number = index + 1
    while number:
        number, remainder = divmod(number - 1, 26)
        name = chr(65 + remainder) + name
    return name


def _output_sheet_target(sheet, service):
    """Resolve the existing output tab, never creating a new tab."""
    spreadsheet_id = extract_spreadsheet_id(sheet.url)
    metadata = service.spreadsheets().get(
        spreadsheetId=spreadsheet_id,
        fields='sheets(properties(sheetId,title,gridProperties))',
    ).execute(num_retries=6)
    tabs = [item.get('properties', {}) for item in metadata.get('sheets', [])]
    parsed_url = urllib.parse.urlparse(clean_txt(sheet.url))
    query = urllib.parse.parse_qs(parsed_url.query)
    fragment = urllib.parse.parse_qs(parsed_url.fragment)
    gid = (query.get('gid') or fragment.get('gid') or [''])[0]
    if gid:
        for tab in tabs:
            if str(tab.get('sheetId')) == str(gid):
                requested_title = clean_txt(sheet.sheet_tab)
                if requested_title and tab.get('title') != requested_title:
                    raise ValueError(
                        f'Link \u0111ang tr\u1ecf \u0111\u1ebfn tab \u201c{tab.get("title")}\u201d (gid={gid}) nh\u01b0ng t\u00ean tab \u0111\u00e3 khai b\u00e1o l\u00e0 '
                        f'\u201c{requested_title}\u201d. H\u00e3y s\u1eeda t\u00ean tab ho\u1eb7c d\u00e1n \u0111\u00fang li\u00ean k\u1ebft c\u1ee7a tab c\u1ea7n xu\u1ea5t.'
                    )
                return tab
        raise ValueError('Li\u00ean k\u1ebft Google Sheet c\u00f3 gid nh\u01b0ng kh\u00f4ng t\u00ecm th\u1ea5y tab t\u01b0\u01a1ng \u1ee9ng.')
    requested_title = clean_txt(sheet.sheet_tab)
    if requested_title:
        for tab in tabs:
            if tab.get('title') == requested_title:
                return tab
        raise ValueError(f'Kh\u00f4ng t\u00ecm th\u1ea5y tab \u201c{requested_title}\u201d trong Google Sheet \u0111\u00e3 li\u00ean k\u1ebft.')
    raise ValueError('Sheet t\u1ed5ng h\u1ee3p ch\u01b0a khai b\u00e1o tab. H\u00e3y ch\u1ecdn \u0111\u00fang tab c\u1ea7n xu\u1ea5t; h\u1ec7 th\u1ed1ng s\u1ebd kh\u00f4ng t\u1ef1 t\u1ea1o tab m\u1edbi.')


def _export_row_record(row):
    """Return only identity fields needed to align a Sheet row with a candidate."""
    def value(index):
        return clean_txt(row[index]) if index < len(row) else ''
    return {
        'code': value(1),
        'name': value(2),
        'birth_date': parse_dob(value(3)) or value(3),
        'identity': value(4),
        'phone': value(7),
        'email': value(8),
    }


def _row_identity_description(record):
    labels = (
        ('code', 'M\u00e3 h\u1ed3 s\u01a1'), ('name', 'H\u1ecd t\u00ean'), ('birth_date', 'Ng\u00e0y sinh'),
        ('identity', 'CCCD/H\u1ed9 chi\u1ebfu'), ('email', 'Email'), ('phone', 'S\u1ed1 \u0111i\u1ec7n tho\u1ea1i'),
    )
    return ' \u00b7 '.join(f'{label}: {record[key]}' for key, label in labels if clean_txt(record.get(key))) or 'Kh\u00f4ng c\u00f3 th\u00f4ng tin \u0111\u1ecbnh danh'


def _candidate_options_for_sheet_row(sheet_record, proposed_rows):
    options = []
    for candidate_row in proposed_rows:
        candidate_record = _export_row_record(candidate_row)
        same_name = same_nonempty(sheet_record['name'], candidate_record['name'])
        same_contact = any((
            normalized_identity(sheet_record['identity']) and normalized_identity(sheet_record['identity']) == normalized_identity(candidate_record['identity']),
            normalized_email(sheet_record['email']) and normalized_email(sheet_record['email']) == normalized_email(candidate_record['email']),
            normalized_phone(sheet_record['phone']) and normalized_phone(sheet_record['phone']) == normalized_phone(candidate_record['phone']),
        ))
        if same_name or same_contact:
            options.append(_row_identity_description(candidate_record))
    return options[:5]


def _match_conflict(row, sheet_record, reason, proposed_rows):
    return {
        'row': row,
        'rowLabel': sheet_record['name'] or f'H\u00e0ng d\u1eef li\u1ec7u {row}',
        'reason': reason,
        'sheetIdentity': _row_identity_description(sheet_record),
        'candidateOptions': _candidate_options_for_sheet_row(sheet_record, proposed_rows),
    }


def _export_row_match(sheet_row, candidate_row, allow_birth_conflicts=False):
    """Return a safe, deterministic row match without relying on sort order."""
    sheet_record = _export_row_record(sheet_row)
    candidate_record = _export_row_record(candidate_row)
    sheet_code, candidate_code = clean_txt(sheet_record['code']).upper(), clean_txt(candidate_record['code']).upper()
    if sheet_code and candidate_code:
        if sheet_code == candidate_code:
            return 100, 'm\u00e3 h\u1ed3 s\u01a1'
        return None

    name_matches = same_nonempty(sheet_record['name'], candidate_record['name'])
    if not name_matches:
        return None
    sheet_birth = parse_dob(sheet_record['birth_date']) or clean_txt(sheet_record['birth_date'])
    candidate_birth = parse_dob(candidate_record['birth_date']) or clean_txt(candidate_record['birth_date'])
    identity_matches = normalized_identity(sheet_record['identity']) and normalized_identity(sheet_record['identity']) == normalized_identity(candidate_record['identity'])
    email_matches = normalized_email(sheet_record['email']) and normalized_email(sheet_record['email']) == normalized_email(candidate_record['email'])
    phone_matches = normalized_phone(sheet_record['phone']) and normalized_phone(sheet_record['phone']) == normalized_phone(candidate_record['phone'])
    if sheet_birth and candidate_birth and sheet_birth != candidate_birth:
        if not allow_birth_conflicts or not (identity_matches or phone_matches):
            return None
    if identity_matches:
        return 95, 'h\u1ecd t\u00ean v\u00e0 CCCD/H\u1ed9 chi\u1ebfu'
    if email_matches:
        return 90, 'h\u1ecd t\u00ean v\u00e0 email'
    if phone_matches:
        return 88, 'h\u1ecd t\u00ean v\u00e0 s\u1ed1 \u0111i\u1ec7n tho\u1ea1i'
    if sheet_birth and candidate_birth and sheet_birth == candidate_birth:
        return 80, 'h\u1ecd t\u00ean v\u00e0 ng\u00e0y sinh'
    return 50, 'h\u1ecd t\u00ean duy nh\u1ea5t'


def _aligned_export_rows(current_rows, session_id, allow_duplicate_profiles=False, allow_birth_conflicts=False, compact=False):
    """Align output to existing Sheet people; never use the Sheet row order as identity.

    Row 1 is the group label and row 2 is the immutable column header. This
    function receives data rows only (starting at row 3). Existing unmatched
    Sheet rows are retained. System candidates that have no Sheet counterpart
    are appended, while ambiguous or missing matches block an overwrite.
    """
    proposed_rows = session_export_rows(session_id, compact=compact)[2:]
    remaining = set(range(len(proposed_rows)))
    aligned_rows = [list(row) for row in current_rows]
    matched_rows = 0
    appended_rows = 0
    appended_values = []
    unmatched_sheet_rows = []
    conflicts = []
    matched_indexes = set()

    for row_index, sheet_row in enumerate(current_rows):
        if not any(clean_txt(value) for value in sheet_row):
            continue
        sheet_record = _export_row_record(sheet_row)
        candidates = []
        for candidate_index in (range(len(proposed_rows)) if allow_duplicate_profiles else remaining):
            match = _export_row_match(sheet_row, proposed_rows[candidate_index], allow_birth_conflicts=allow_birth_conflicts)
            if match:
                score, reason = match
                candidates.append((score, candidate_index, reason))
        if not candidates:
            row = row_index + 3
            unmatched_sheet_rows.append(row)
            conflicts.append(_match_conflict(
                row, sheet_record,
                'Kh\u00f4ng t\u00ecm th\u1ea5y h\u1ed3 s\u01a1 trong h\u1ec7 th\u1ed1ng kh\u1edbp an to\u00e0n v\u1edbi d\u00f2ng Sheet n\u00e0y. D\u00f2ng s\u1ebd kh\u00f4ng b\u1ecb ghi \u0111\u00e8.',
                proposed_rows,
            ))
            continue
        highest = max(score for score, _, _ in candidates)
        best = [(candidate_index, reason) for score, candidate_index, reason in candidates if score == highest]
        if len(best) != 1:
            conflicts.append(_match_conflict(
                row_index + 3, sheet_record,
                'C\u00f3 nhi\u1ec1u th\u00ed sinh c\u00f9ng kh\u1edbp; c\u1ea7n m\u00e3 h\u1ed3 s\u01a1 ho\u1eb7c th\u00f4ng tin \u0111\u1ecbnh danh \u0111\u1ec3 ph\u00e2n bi\u1ec7t.',
                [proposed_rows[index] for index, _ in best],
            ))
            continue
        candidate_index, reason = best[0]
        if highest == 50:
            same_name_count = sum(1 for candidate_row in proposed_rows if same_nonempty(_export_row_record(sheet_row)['name'], _export_row_record(candidate_row)['name']))
            if same_name_count != 1:
                conflicts.append(_match_conflict(
                    row_index + 3, sheet_record,
                    'Tr\u00f9ng h\u1ecd t\u00ean nh\u01b0ng thi\u1ebfu ng\u00e0y sinh ho\u1eb7c th\u00f4ng tin \u0111\u1ecbnh danh \u0111\u1ec3 gh\u00e9p an to\u00e0n.',
                    proposed_rows,
                ))
                continue
        replacement = list(proposed_rows[candidate_index])
        # The Sheet owns its display order, so its STT stays with the existing row.
        if sheet_row and clean_txt(sheet_row[0]):
            replacement[0] = sheet_row[0]
        aligned_rows[row_index] = replacement
        matched_indexes.add(row_index)
        remaining.discard(candidate_index)
        matched_rows += 1

    # New rows continue the running number of the STT formula.
    next_stt = sum(1 for row in current_rows if row and len(row) > 1 and clean_txt(row[1])) + 1

    # Do not append a possible duplicate. It is safer to pause and ask for a
    # stable identifier than to create a second record for the same person.
    for candidate_index in sorted(remaining):
        candidate_row = proposed_rows[candidate_index]
        candidate_record = _export_row_record(candidate_row)
        # A same-name Sheet row that already carries a different FT code is
        # another person (codes never match across people); only a code-less
        # row could be this candidate typed by hand.
        possible_rows = [
            index + 3 for index, sheet_row in enumerate(current_rows)
            if same_nonempty(_export_row_record(sheet_row)['name'], candidate_record['name'])
            and not (clean_txt(_export_row_record(sheet_row)['code']) and clean_txt(candidate_record['code']))
        ]
        if possible_rows:
            row = possible_rows[0]
            conflicts.append(_match_conflict(
                row, _export_row_record(current_rows[row - 3]),
                'C\u00f3 c\u00f9ng h\u1ecd t\u00ean tr\u00ean Sheet nh\u01b0ng kh\u00f4ng \u0111\u1ee7 th\u00f4ng tin \u0111\u1ec3 gh\u00e9p an to\u00e0n.',
                [candidate_row],
            ))
            continue
        appended = list(candidate_row)
        appended[0] = next_stt
        next_stt += 1
        aligned_rows.append(appended)
        appended_values.append(appended)
        appended_rows += 1

    return {
        'values': aligned_rows,
        'matchedRows': matched_rows,
        'appendedRows': appended_rows,
        'appendedValues': appended_values,
        'unmatchedSheetRows': unmatched_sheet_rows,
        'matchConflicts': conflicts,
        'systemRows': len(proposed_rows),
        # Rows replaced by a web row; the others are still the Sheet's own row.
        'matchedIndexes': matched_indexes,
    }

def sheet_values_fingerprint(values):
    """Stable fingerprint used to detect edits made in an output Sheet."""
    payload = json.dumps(values or [], ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


AUTO_OVERWRITE_EXPORT_HEADERS = {'Ng\u00e0y c\u1eadp nh\u1eadt g\u1ea7n nh\u1ea5t'}
DATE_EXPORT_HEADERS = {'Ng\u00e0y sinh', 'Ng\u00e0y thi'}
PERCENT_EXPORT_HEADERS = {'T\u1ef7 l\u1ec7 \u0111i\u1ec3m'}


def _sheet_values_equivalent(before, after, field):
    if clean_txt(before) == clean_txt(after):
        return True
    if field in DATE_EXPORT_HEADERS:
        before_date, after_date = parse_dob(before), parse_dob(after)
        return bool(before_date and after_date and before_date == after_date)
    if field in PERCENT_EXPORT_HEADERS:
        return format_sheet_percentage(before) == format_sheet_percentage(after)
    return False


def _tab_column_positions(group_row, header_row, session):
    """Map each web export column to the tab column with the same block and label.

    Returns ({web column: tab column}, web blocks the tab has no columns for),
    or (None, []) when the tab has no batch blocks yet (old 70-column layout).
    """
    tab_blocks = {(number, batch): (fields, day) for number, batch, _, fields, day in header_round_blocks(merged_headers([group_row, header_row], 1))}
    if not any(batch for _, batch in tab_blocks):
        return None, []
    positions = {index: index for index in range(len(PROFILE_EXPORT_HEADERS) + len(REGISTRATION_EXPORT_HEADERS))}
    start, missing = len(positions), []
    layout = session_sheet_layout(session)
    for block in layout:
        fields, day = tab_blocks.get((block['round_pos'], block['batch']), (None, None))
        if fields and day and block['day'] and day != block['day']:
            # Batches were renumbered: never write a batch into a block labelled for another date.
            missing.append(f'{block["label"]} (tab ghi ngày {day.strftime("%d/%m/%Y")})')
            fields = None
        elif not fields:
            missing.append(block['label'])
        for offset, key in enumerate(ROUND_TEMPLATE_FIELD_ORDER):
            if fields and key in fields:
                positions[start + offset] = fields[key]
        start += len(ROUND_EXPORT_HEADERS)
    labels = [normalise_str(value) for value in header_row]
    for offset, label in enumerate(SUMMARY_EXPORT_HEADERS):
        if normalise_str(label) in labels:
            positions[start + offset] = labels.index(normalise_str(label))
    return positions, missing


def _session_sheet_layout(service, spreadsheet_id, target, range_title, session=None):
    """How the web writes this tab; the background writer never restructures it.

    ``positions`` maps web columns to the tab's own columns (tab already has
    batch blocks); ``compact`` writes the old one-block-per-round layout.
    """
    grid_columns = target.get('gridProperties', {}).get('columnCount', 70)
    column_count = min(grid_columns, 70)
    end_column = _column_name(column_count - 1)
    batched = bool(session) and any(block['batch'] for block in session_sheet_layout(session))
    layout = {'column_count': column_count, 'end_column': end_column, 'legacy_headers': None,
              'headers': EXPORT_HEADERS, 'positions': None, 'compact': batched}
    if column_count < 70:
        legacy_headers = service.spreadsheets().values().get(spreadsheetId=spreadsheet_id,
            range=f'{range_title}!A2:{end_column}2').execute(num_retries=6).get('values', [[]])[0]
        if len(legacy_headers) < 55 or normalise_str(legacy_headers[51]) != normalise_str(SUMMARY_EXPORT_HEADERS[0]):
            raise ValueError('Mẫu ít hơn 70 cột chưa có ánh xạ tổng hợp an toàn; giữ nguyên dữ liệu.')
        layout.update(legacy_headers=legacy_headers, headers=legacy_headers)
        return layout
    if not batched:
        return layout
    rows = service.spreadsheets().values().get(spreadsheetId=spreadsheet_id,
        range=f'{range_title}!A1:ZZ2').execute(num_retries=6).get('values', [])
    group_row = list(rows[0]) if rows else []
    header_row = list(rows[1]) if len(rows) > 1 else []
    positions, missing = _tab_column_positions(group_row, header_row, session)
    if positions is None:
        # Deployed before the tab was expanded (expand_session_sheet_batches):
        # keep writing the old layout, one result per round (its best batch).
        logger.warning('Tab %s của kỳ %s chưa có cột theo đợt; ghi theo mẫu 70 cột cũ (đợt có điểm cao nhất).', range_title, session.pk)
        return layout
    if missing:
        logger.warning('Tab %s của kỳ %s chưa có cột khớp cho %s; các khối này không được ghi.', range_title, session.pk, ', '.join(missing))
    width = max(len(group_row), len(header_row), max(positions.values()) + 1)
    layout.update(column_count=width, end_column=_column_name(width - 1), compact=False, positions=positions,
                  headers=header_row + [''] * (width - len(header_row)))
    return layout


def _project_session_sheet_row(row, previous, legacy_headers, session, positions=None, width=None):
    row = list(row)
    if previous and (legacy_headers or normalise_str(session.phase) == 'hoanthanh'):
        # An unresolved historical date/identifier disagreement must not be
        # silently decided by exporting a shared profile from another period.
        for index, formatter in ((3, parse_dob), (4, format_identity)):
            if index < len(previous) and formatter(previous[index]) and formatter(previous[index]) != formatter(row[index]):
                row[index] = previous[index]
        if len(previous) > 4 and not format_identity(previous[4]) and row[4] and Candidate.objects.filter(
                identity=row[4]).exclude(code=row[1]).exclude(name__iexact=row[2]).exists():
            # A shared household identifier is not evidence of this child's
            # missing CCCD. Keep the historical blank until it is verified.
            row[4] = ''
    if previous and (normalise_str(session.phase) == 'hoanthanh' or session_is_past(session.pk)):
        # A shared profile may already be in the next school year. Preserve
        # the school/class/grade actually recorded for a completed session.
        for index in (12, 13, 14):
            if index < len(previous) and clean_txt(previous[index]):
                row[index] = previous[index]
    if positions is not None:
        # The tab's own columns: '' where the web owns nothing (Sheet-only
        # columns), so the caller keeps whatever the Sheet holds there.
        projected = [''] * (width or (max(positions.values(), default=-1) + 1))
        for web_index, tab_index in positions.items():
            projected[tab_index] = row[web_index] if web_index < len(row) else ''
        return projected
    if not legacy_headers or len(row) < 70:
        return row
    # Historical two-round sheets keep distinct subjects for the same profile.
    if previous is not None:
        from types import SimpleNamespace
        projected = list(row[:15]) + (list(previous) + [''] * 51)[15:51]
        slots = {number: SimpleNamespace(result=projected[21 + (number - 1) * 15 + 13],
            attendance=projected[21 + (number - 1) * 15 + 9],
            exam_date=projected[21 + (number - 1) * 15 + 2], round_name='') for number in (1, 2)}
        best = max((r for r in slots.values() if _award_rank(r)), key=_award_rank, default=None)
        rounds = [item for item in (session.rounds or []) if isinstance(item, dict)]
        projected += [_session_highest_round(slots, rounds), best.result if best else '', row[68], row[69]]
    else:
        projected = list(row[:51]) + list(row[66:70])
    for index in range(55, len(legacy_headers)):
        projected.append(row[69] if normalise_str(legacy_headers[index]) == normalise_str(SUMMARY_EXPORT_HEADERS[3])
            else (previous[index] if previous and index < len(previous) else ''))
    return projected


def output_sheet_export_preview(sheet, google_access_token=None, max_changes=250):
    """Compare data rows only; Sheet rows 1 and 2 are never overwritten.

    Empty Sheet cells filled from the system and the automatic update timestamp
    are written without appearing as a conflict. Existing non-empty values that
    would change are the only cells requiring explicit confirmation.
    """
    session = ExamSession.objects.filter(id=sheet.session_id).first()
    if not session:
        raise ValueError('Kh\u00f4ng t\u00ecm th\u1ea5y k\u1ef3 t\u1ed5 ch\u1ee9c \u0111\u01b0\u1ee3c g\u1eafn v\u1edbi ngu\u1ed3n Google Sheets.')
    spreadsheet_id = extract_spreadsheet_id(sheet.url)
    if not spreadsheet_id:
        raise ValueError('Li\u00ean k\u1ebft Google Sheets kh\u00f4ng h\u1ee3p l\u1ec7.')
    config = SystemConfig.objects.filter(key='main').first()
    config_data = config.data if config else {}
    saved_token = config.last_google_access_token if config else None
    service = build_sheets_service(google_access_token or saved_token, config_data or {})
    target = _output_sheet_target(sheet, service)
    tab_name = target.get('title')
    range_title = _sheet_range_title(tab_name)
    layout = _session_sheet_layout(service, spreadsheet_id, target, range_title, session)
    column_count, end_column, legacy_headers, positions = (layout['column_count'], layout['end_column'],
                                                           layout['legacy_headers'], layout['positions'])
    current = service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id, range=f'{range_title}!A3:ZZ',
    ).execute(num_retries=6).get('values', [])
    alignment = _aligned_export_rows(current, session.id, allow_duplicate_profiles=bool(legacy_headers),
                                     allow_birth_conflicts=bool(legacy_headers), compact=layout['compact'])
    proposed = []
    for i, row in enumerate(alignment['values']):
        previous = current[i] if i < len(current) else None
        if positions is not None and previous is not None and i not in alignment['matchedIndexes']:
            proposed.append(list(previous))
            continue
        row = _project_session_sheet_row(row, previous, legacy_headers, session, positions, column_count)
        if positions is not None and previous:
            # As the writer does: a blank web cell keeps the Sheet's value.
            row = [value if clean_txt(value) or index >= len(previous) else previous[index] for index, value in enumerate(row)]
        proposed.append(row)
    format_changes = False
    if current:
        formatting = service.spreadsheets().get(spreadsheetId=spreadsheet_id,
            ranges=[f'{range_title}!A3:{end_column}{len(current) + 2}'],
            fields='sheets(data(rowData(values(userEnteredFormat(backgroundColorStyle,horizontalAlignment,wrapStrategy)))))').execute(num_retries=6)
        for item in formatting.get('sheets', []):
            for block in item.get('data', []):
                for row in block.get('rowData', []):
                    for cell in row.get('values', []):
                        fmt = cell.get('userEnteredFormat', {})
                        bg = fmt.get('backgroundColorStyle', {}).get('rgbColor', {})
                        if fmt.get('horizontalAlignment') != 'LEFT' or fmt.get('wrapStrategy') != 'CLIP' or any(bg.get(channel, 0) != 1 for channel in ('red', 'green', 'blue')):
                            format_changes = True
    changes, changed_rows = [], set()
    write_changed_cells = 0
    review_changed_cells = 0
    for row_index in range(max(len(current), len(proposed))):
        before_row = current[row_index] if row_index < len(current) else []
        after_row = proposed[row_index] if row_index < len(proposed) else []
        sheet_row = row_index + 3
        record_row = after_row or before_row
        profile_code = str(record_row[1]) if len(record_row) > 1 and record_row[1] else ''
        candidate_name = str(record_row[2]) if len(record_row) > 2 and record_row[2] else ''
        record_label = ' \u00b7 '.join(item for item in [profile_code, candidate_name] if item) or f'H\u00e0ng d\u1eef li\u1ec7u {sheet_row}'
        for column_index in range(max(len(before_row), len(after_row))):
            before = str(before_row[column_index]) if column_index < len(before_row) else ''
            after = str(after_row[column_index]) if column_index < len(after_row) else ''
            if before == after:
                continue
            write_changed_cells += 1
            field_headers = layout['headers']
            field = str(field_headers[column_index]) if len(field_headers) > column_index else _column_name(column_index)
            # New values, formatting-equivalent values, and the timestamp do
            # not need operator review; they are still included in the write.
            needs_review = bool(clean_txt(before)) and field not in AUTO_OVERWRITE_EXPORT_HEADERS and not _sheet_values_equivalent(before, after, field)
            if not needs_review:
                continue
            review_changed_cells += 1
            changed_rows.add(sheet_row)
            if len(changes) < max_changes:
                column = _column_name(column_index)
                changes.append({
                    'row': sheet_row,
                    'rowLabel': record_label,
                    'column': column,
                    'field': field or column,
                    'cell': f'{column}{sheet_row}',
                    'current': before,
                    'next': after,
                })
    return {
        'currentFingerprint': sheet_values_fingerprint(current), 'sheetTab': tab_name,
        'currentRows': len(current), 'proposedRows': len(proposed),
        'changedCells': review_changed_cells, 'changedRows': len(changed_rows),
        'writeChangedCells': write_changed_cells,
        'changes': changes, 'changesTruncated': review_changed_cells > len(changes),
        'hasExistingData': bool(current), 'hasChanges': bool(write_changed_cells or alignment['unmatchedSheetRows'] or format_changes),
        'hasFormatChanges': format_changes,
        'hasReviewChanges': bool(review_changed_cells),
        **{key: alignment[key] for key in ('matchedRows', 'appendedRows', 'unmatchedSheetRows', 'matchConflicts', 'systemRows')},
        'appendedCandidates': [_export_row_record(row) for row in alignment['appendedValues']],
    }

def remote_sheet_fingerprint(sheet, google_access_token=None):
    spreadsheet_id = extract_spreadsheet_id(sheet.url)
    if not spreadsheet_id:
        raise ValueError('Li?n k?t Google Sheets kh?ng h?p l?.')
    session = ExamSession.objects.filter(id=sheet.session_id).first()
    if not session:
        raise ValueError('Kh?ng t?m th?y k? t? ch?c ???c g?n v?i Google Sheets.')
    config = SystemConfig.objects.filter(key='main').first()
    config_data = config.data if config else {}
    saved_token = config.last_google_access_token if config else None
    try:
        service = build_sheets_service(google_access_token or saved_token, config_data or {})
        tab_name = _output_sheet_target(sheet, service).get('title')
        values = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id,
            range=f'{_sheet_range_title(tab_name)}!A3:ZZ',
        ).execute(num_retries=6).get('values', [])
        return sheet_values_fingerprint(values)
    except Exception as api_error:
        # A publicly shared Sheet can be safely reviewed/imported even when
        # this server has no Google API credential. Use its exported CSV as a
        # stable stale-preview guard; writes still require the Sheets API.
        try:
            return public_sheet_fingerprint(sheet.url, sheet.sheet_tab)
        except Exception as public_error:
            raise ValueError(
                f'Kh?ng th? ki?m tra phi?n b?n hi?n t?i c?a Google Sheet. '
                f'Google Sheets API: {api_error}; ??c c?ng khai: {public_error}'
            ) from public_error


def tab_content_fingerprint(sheet, google_access_token=None):
    """Fingerprint every populated cell of the configured tab, including headers."""
    spreadsheet_id = extract_spreadsheet_id(sheet.url)
    if not spreadsheet_id:
        raise ValueError('Liên kết Google Sheets không hợp lệ.')
    try:
        return 'csv:' + public_sheet_fingerprint(sheet.url, sheet.sheet_tab)
    except Exception as exc:
        public_failure = exc
    config = SystemConfig.objects.filter(key='main').first()
    config_data = config.data if config else {}
    saved_token = config.last_google_access_token if config else None
    try:
        service = build_sheets_service(google_access_token or saved_token, config_data or {})
        metadata = service.spreadsheets().get(
            spreadsheetId=spreadsheet_id, fields='sheets(properties(title))',
        ).execute(num_retries=6)
        names = [item.get('properties', {}).get('title') for item in metadata.get('sheets', [])]
        tab_name = sheet.sheet_tab or next((name for name in names if name), '')
        if tab_name not in names:
            raise ValueError(f'Không tìm thấy tab {tab_name}.')
        values = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id, range=f'{_sheet_range_title(tab_name)}!A1:ZZ',
        ).execute(num_retries=6).get('values', [])
        return 'api:' + sheet_values_fingerprint(values)
    except Exception as api_error:
        raise ValueError(
            f'Không đọc được tab {sheet.sheet_tab or "đầu tiên"}: '
            f'CSV công khai: {public_failure}; Google API: {api_error}'
        ) from api_error

# Column A (STT) is owned by one formula in A3 that numbers every row with a
# code in column B, so deleted, inserted or sorted rows never leave gaps. The
# web writes from column B only.
STT_FORMULA = '=ARRAYFORMULA(IF(B3:B="","",COUNTIFS(B3:B,"<>",ROW(B3:B),"<="&ROW(B3:B))))'


def stt_values(rows):
    """What the STT formula shows for these data rows (row 3 onwards)."""
    number, result = 0, []
    for row in rows:
        if row and len(row) > 1 and clean_txt(row[1]):
            number += 1
            result.append(str(number))
        else:
            result.append('')
    return result


def ensure_stt_formula(service, spreadsheet_id, range_title):
    """Install the STT formula once; returns True when it had to be written.

    Formulas are parsed in the spreadsheet's locale: Vietnamese files need
    ';' between arguments, so the ',' form is retried with ';' on #ERROR!.
    """
    def read(option):
        values = service.spreadsheets().values().get(spreadsheetId=spreadsheet_id, range=f'{range_title}!A3',
            valueRenderOption=option).execute(num_retries=6).get('values', [])
        return str(values[0][0]) if values and values[0] else ''
    normal = lambda text: text.replace(' ', '').replace(';', ',').upper()
    if normal(read('FORMULA')) == normal(STT_FORMULA) and not read('FORMATTED_VALUE').startswith('#'):
        return False
    # Typed numbers below A3 would block the array formula (#REF!).
    service.spreadsheets().values().clear(spreadsheetId=spreadsheet_id, range=f'{range_title}!A3:A', body={}).execute(num_retries=6)
    for formula in (STT_FORMULA, STT_FORMULA.replace(',', ';')):
        service.spreadsheets().values().update(spreadsheetId=spreadsheet_id, range=f'{range_title}!A3',
            valueInputOption='USER_ENTERED', body={'values': [[formula]]}).execute(num_retries=6)
        if not read('FORMATTED_VALUE').startswith('#'):
            break
    return True


def ensure_sheet_stt(sheet, google_access_token=None):
    spreadsheet_id = extract_spreadsheet_id(sheet.url)
    if not spreadsheet_id:
        return False
    config = SystemConfig.objects.filter(key='main').first()
    service = build_sheets_service(google_access_token or (config.last_google_access_token if config else None), (config.data if config else {}) or {})
    target = _output_sheet_target(sheet, service)
    return ensure_stt_formula(service, spreadsheet_id, _sheet_range_title(target['title']))


def remove_session_sheet_rows(sheet, codes, google_access_token=None):
    """Delete the rows of candidates who no longer belong to this session.

    Otherwise a removed registration stays on the tab and the Sheet-to-web
    sync would add the candidate back. Rows are matched by FT code only.
    """
    codes = {clean_txt(code).upper() for code in codes if clean_txt(code)}
    spreadsheet_id = extract_spreadsheet_id(sheet.url)
    if not codes or not spreadsheet_id:
        return 0
    config = SystemConfig.objects.filter(key='main').first()
    service = build_sheets_service(google_access_token or (config.last_google_access_token if config else None), (config.data if config else {}) or {})
    target = _output_sheet_target(sheet, service)
    current = service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id, range=f"{_sheet_range_title(target['title'])}!A3:B",
    ).execute(num_retries=6).get('values', [])
    rows = [index + 3 for index, row in enumerate(current) if len(row) > 1 and clean_txt(row[1]).upper() in codes]
    if rows:
        service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={'requests': [
            {'deleteDimension': {'range': {'sheetId': target['sheetId'], 'dimension': 'ROWS',
                                           'startIndex': row - 1, 'endIndex': row}}}
            for row in sorted(rows, reverse=True)
        ]}).execute(num_retries=6)
    return len(rows)


def export_session_to_google_sheet(sheet, google_access_token=None, export_mode='merge', append_candidate_codes=None, validate_template=False):
    session = ExamSession.objects.filter(id=sheet.session_id).first()
    if not session:
        raise ValueError('Không tìm thấy kỳ tổ chức được gắn với nguồn Google Sheets.')
    spreadsheet_id = extract_spreadsheet_id(sheet.url)
    if not spreadsheet_id:
        raise ValueError('Liên kết Google Sheets không hợp lệ.')

    config = SystemConfig.objects.filter(key='main').first()
    config_data = config.data if config else {}
    saved_token = config.last_google_access_token if config else None
    service = build_sheets_service(google_access_token or saved_token, config_data or {})
    target = _output_sheet_target(sheet, service)
    tab_name = target.get('title')

    range_title = _sheet_range_title(tab_name)
    layout = _session_sheet_layout(service, spreadsheet_id, target, range_title, session)
    column_count, end_column, legacy_headers, positions = (layout['column_count'], layout['end_column'],
                                                           layout['legacy_headers'], layout['positions'])
    compact = layout['compact']
    if validate_template:
        headers = service.spreadsheets().values().get(
            spreadsheetId=spreadsheet_id, range=f'{range_title}!A2:O2',
        ).execute(num_retries=6).get('values', [])
        # Older official templates include usage hints such as
        # "Ngày sinh (DD/MM/YYYY hoặc YYYY)" and "Lớp đang học (ví dụ: 6A1)".
        # Compare the field labels while retaining the exact column order.
        def profile_header(value):
            return normalise_str(re.sub(r'\([^)]*\)', '', str(value or '')))
        if not headers or [profile_header(value) for value in headers[0]] != [profile_header(value) for value in PROFILE_EXPORT_HEADERS]:
            raise ValueError(f'Tab {tab_name} chưa đúng mẫu hồ sơ thí sinh để tự động ghi thêm; cần kiểm tra hàng tiêu đề 2.')
    current = service.spreadsheets().values().get(
        spreadsheetId=spreadsheet_id,
        range=f'{range_title}!A3:ZZ',
    ).execute(num_retries=6).get('values', [])
    alignment = _aligned_export_rows(current, session.id, allow_duplicate_profiles=bool(legacy_headers),
                                     allow_birth_conflicts=bool(legacy_headers), compact=compact)
    def project(row, previous=None):
        return _project_session_sheet_row(row, previous, legacy_headers, session, positions, column_count)
    if (legacy_headers or positions is not None) and export_mode == 'merge':
        # Never clear a tab whose columns the web maps by label: update in place.
        export_mode = 'refresh-selected'
        append_candidate_codes = [row[1] for row in session_export_rows(session.id, compact=compact)[2:]]
    if export_mode not in {'merge', 'append-only', 'refresh-selected'}:
        raise ValueError('Invalid export mode.')
    selected_codes = {clean_txt(code).upper() for code in (append_candidate_codes or []) if clean_txt(code)}
    appended_codes = {clean_txt(_export_row_record(row)['code']).upper() for row in alignment['appendedValues']}
    # An omitted selection means all new candidates. A supplied selection is
    # authoritative: unticked web-only candidates are not added to Sheet.
    skipped_appended_codes = appended_codes - selected_codes if append_candidate_codes is not None else set()
    values = [
        project(row) for row in session_export_rows(session.id, compact=compact)[2:]
        if clean_txt(_export_row_record(row)['code']).upper() not in skipped_appended_codes
    ]
    values_to_write = [
        project(row) for row in alignment['appendedValues']
        if clean_txt(_export_row_record(row)['code']).upper() not in skipped_appended_codes
    ] if export_mode == 'append-only' else values
    start_row = len(current) + 3 if export_mode == 'append-only' else 3
    refreshed_rows = 0
    if export_mode == 'refresh-selected':
        if append_candidate_codes is None:
            raise ValueError('Chế độ cập nhật theo hồ sơ cần danh sách mã hồ sơ cụ thể.')
        selected_names = {normalise_str(_export_row_record(row)['name']) for row in values
                          if clean_txt(_export_row_record(row)['code']).upper() in selected_codes}
        relevant_conflicts = [conflict for conflict in alignment['matchConflicts']
                              if clean_txt(_export_row_record(current[conflict['row'] - 3])['code']).upper() in selected_codes
                              or normalise_str(_export_row_record(current[conflict['row'] - 3])['name']) in selected_names]
        # An ambiguous Sheet row holds back only the candidates it may belong
        # to; every other selected row is still written.
        skipped_codes = set()
        for conflict in relevant_conflicts:
            record = _export_row_record(current[conflict['row'] - 3])
            row_code, row_name = clean_txt(record['code']).upper(), normalise_str(record['name'])
            if row_code in selected_codes:
                skipped_codes.add(row_code)
            skipped_codes |= {clean_txt(_export_row_record(row)['code']).upper() for row in values
                              if normalise_str(_export_row_record(row)['name']) == row_name
                              and clean_txt(_export_row_record(row)['code']).upper() in selected_codes}
        selected_codes -= skipped_codes
        resulting_values = [list(row) for row in current]
        updates = []
        for index, row in enumerate(alignment['values'][:len(current)]):
            if positions is not None and index not in alignment['matchedIndexes']:
                continue  # the Sheet's own row (no web counterpart) is never rewritten
            row = project(row, current[index])
            # An empty web value never erases what someone typed on the Sheet
            # (e.g. a birth year the web could not read yet).
            for cell, value in enumerate(current[index][:len(row)]):
                if clean_txt(value) and not clean_txt(row[cell]):
                    row[cell] = value
            code = clean_txt(_export_row_record(row)['code']).upper()
            differs = [clean_txt(v) for v in current[index]] != [clean_txt(v) for v in row[:len(current[index])]] or any(clean_txt(v) for v in row[len(current[index]):])
            if code in selected_codes and differs:
                updates.append({'range': f'{range_title}!B{index + 3}:{end_column}{index + 3}', 'values': [row[1:]]})
                resulting_values[index] = list(row)
        new_rows = [project(row) for row in alignment['appendedValues']
                    if clean_txt(_export_row_record(row)['code']).upper() in selected_codes]
        if new_rows:
            updates.append({'range': f'{range_title}!B{len(current) + 3}:{end_column}{len(current) + len(new_rows) + 2}', 'values': [row[1:] for row in new_rows]})
            resulting_values.extend(new_rows)
        refreshed_rows = len(updates) - bool(new_rows)
        # Column A shows the STT formula's numbers.
        for row, number in zip(resulting_values, stt_values(resulting_values)):
            if row:
                row[0] = number
        if updates:
            service.spreadsheets().values().batchUpdate(spreadsheetId=spreadsheet_id,
                body={'valueInputOption': 'RAW', 'data': updates}).execute(num_retries=6)
        requests = candidate_body_format_requests(target['sheetId'], 2, len(resulting_values) + 2, column_count)
        if requests:
            service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={'requests': requests}).execute(num_retries=6)
        if updates:
            verified = service.spreadsheets().values().get(spreadsheetId=spreadsheet_id,
                range=f'{range_title}!A3:{end_column}{len(resulting_values) + 2}').execute(num_retries=6).get('values', [])
            def comparable(rows):
                result = []
                for row in rows:
                    # Column A is the Sheet's STT formula, not written by the web.
                    values = [clean_txt(value) for value in row[1:]]
                    while values and not values[-1]:
                        values.pop()
                    result.append(values)
                return result
            if comparable(verified) != comparable(resulting_values):
                raise ValueError('Sheet chưa khớp sau khi cập nhật; giữ hàng đợi để thử lại.')
        return {'success': True, 'sessionId': session.id, 'sheetTab': tab_name,
                'exported': len(new_rows), 'updated': refreshed_rows, 'skippedCodes': sorted(skipped_codes),
                'currentFingerprint': sheet_values_fingerprint(current),
                'fingerprint': sheet_values_fingerprint(resulting_values)}
    if export_mode == 'merge':
        # A normal export is authoritative for the output tab: rows only in
        # Sheet disappear when the web roster is smaller.
        service.spreadsheets().values().clear(
            spreadsheetId=spreadsheet_id,
            range=f'{range_title}!A3:ZZ',
            body={},
        ).execute(num_retries=6)
    if values_to_write and export_mode == 'append-only' and validate_template:
        service.spreadsheets().values().append(
            spreadsheetId=spreadsheet_id, range=f'{range_title}!A3:{end_column}',
            valueInputOption='RAW', insertDataOption='INSERT_ROWS',
            body={'values': values_to_write},
        ).execute()
    elif values_to_write:
        service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f'{range_title}!A{start_row}',
            valueInputOption='RAW',
            body={'values': values_to_write},
        ).execute(num_retries=6)
    exported_count = len(values_to_write) if export_mode == 'append-only' else len(values)
    resulting_values = [*current, *values_to_write] if export_mode == 'append-only' else values
    requests = candidate_body_format_requests(target['sheetId'], 2, len(resulting_values) + 2, column_count)
    if requests:
        service.spreadsheets().batchUpdate(spreadsheetId=spreadsheet_id, body={'requests': requests}).execute(num_retries=6)
    return {
        'success': True,
        'sessionId': session.id,
        'sheetTab': tab_name,
        'exported': exported_count,
        'currentFingerprint': sheet_values_fingerprint(current),
        'fingerprint': sheet_values_fingerprint(resulting_values),
        'message': '\u0110\u00e3 xu\u1ea5t {} h\u1ed3 s\u01a1 sang Google Sheets.'.format(exported_count),
    }


def canonical_import_sheet_url(spreadsheet_url, sheet_tab=''):
    """Point a tab-selected import at that tab's stable gid before CSV export.

    The Google Visualization endpoint with ``sheet=...`` can return a pivoted
    result for some complex tabs.  Reading the tab by gid through the regular
    export endpoint always preserves the spreadsheet grid (rows stay rows).
    """
    requested_tab = clean_txt(sheet_tab)
    spreadsheet_id = extract_spreadsheet_id(spreadsheet_url)
    if not requested_tab or not spreadsheet_id:
        return spreadsheet_url
    try:
        config = SystemConfig.objects.filter(key='main').first()
        config_data = config.data if config else {}
        saved_token = config.last_google_access_token if config else None
        service = build_sheets_service(saved_token, config_data or {})
        metadata = service.spreadsheets().get(
            spreadsheetId=spreadsheet_id,
            fields='sheets(properties(sheetId,title))',
        ).execute()
        target = next(
            (
                item.get('properties', {})
                for item in metadata.get('sheets', [])
                if clean_txt(item.get('properties', {}).get('title')) == requested_tab
            ),
            None,
        )
        if target and target.get('sheetId') is not None:
            return f'https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit?gid={target["sheetId"]}'
    except Exception:
        # Keep the configured URL as a fallback for public-only sheets.
        pass
    return spreadsheet_url


def get_google_sheet_csv_urls(spreadsheet_url, sheet_tab=''):
    parsed_source = urllib.parse.urlparse(clean_txt(spreadsheet_url))
    if parsed_source.scheme != 'https' or parsed_source.hostname != 'docs.google.com' or not parsed_source.path.startswith('/spreadsheets/'):
        return []
    urls = []
    if '/d/e/' in spreadsheet_url:
        pub_url = spreadsheet_url
        if pub_url.endswith('/pubhtml') or pub_url.endswith('/pub'):
            pub_url = re.sub(r'/pub(html)?$', '/pub?output=csv', pub_url)
        elif 'output=csv' not in pub_url:
            pub_url = pub_url.split('?')[0] + '/pub?output=csv'
        urls.append(pub_url)
        
    sheet_id = ''
    id_match = re.search(r'/spreadsheets/d/([a-zA-Z0-9-_]+)', spreadsheet_url)
    if not id_match:
        id_match = re.search(r'[?&]id=([a-zA-Z0-9-_]+)', spreadsheet_url)
    if id_match:
        sheet_id = id_match.group(1)
        
    if sheet_id and sheet_id != 'e':
        gid_match = re.search(r'[?&#]gid=([0-9]+)', spreadsheet_url)
        gid_param = f"&gid={gid_match.group(1)}" if gid_match else ''

        if clean_txt(sheet_tab) and gid_match:
            # Prefer the grid export. Unlike gviz?sheet=..., this does not
            # pivot a tab whose headers/merged cells are complex.
            urls.append(f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv{gid_param}")
            urls.append(f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv{gid_param}")
        elif clean_txt(sheet_tab):
            encoded_tab = urllib.parse.quote(clean_txt(sheet_tab), safe='')
            urls.append(f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv&sheet={encoded_tab}")
        else:
            urls.append(f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv{gid_param}")
            urls.append(f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq?tqx=out:csv{gid_param}")
            urls.append(f"https://docs.google.com/spreadsheets/d/{sheet_id}/pub?output=csv{gid_param}")
        
    return urls



def public_sheet_fingerprint(spreadsheet_url, sheet_tab=''):
    """Fingerprint the exact public CSV used by the import preview."""
    spreadsheet_url = canonical_import_sheet_url(spreadsheet_url, sheet_tab)
    last_error = None
    for csv_url in get_google_sheet_csv_urls(spreadsheet_url, sheet_tab):
        try:
            response = requests.get(csv_url, headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            }, timeout=15)
            if response.status_code in [401, 403]:
                raise ValueError('Sheet ch?a m? quy?n xem c?ng khai.')
            response.raise_for_status()
            response.encoding = 'utf-8'
            content = response.text.strip()
            if not content or 'accounts.google.com' in response.url or content.startswith('<!DOCTYPE html') or content.startswith('<html'):
                raise ValueError('Sheet y?u c?u ??ng nh?p Google ho?c kh?ng c? d? li?u c?ng khai.')
            return hashlib.sha256(response.text.encode('utf-8')).hexdigest()
        except Exception as exc:
            last_error = exc
    raise ValueError(str(last_error or 'Kh?ng ??c ???c CSV c?ng khai c?a Google Sheet.'))


def automatic_import_rows(incoming, headers, columns, raw, session_id, source_url, sheet_tab, source_row_offset):
    """Pick the Sheet rows that can be applied without a person deciding.

    Only new or changed rows are returned, so an unrelated edit does not
    rewrite every profile. Ambiguous rows are skipped individually instead of
    blocking the whole tab; the caller records them in the session log.
    """
    from .models import SessionSheetOutbox
    comparison = build_sheet_preview(incoming, headers, columns, raw, session_id, source_url, sheet_tab, source_row_offset)
    existing_by_code = {candidate.code.upper(): candidate for candidate in Candidate.objects.all()}
    # A web edit still on its way to the Sheet must not be reverted by the older
    # value the Sheet holds. Jobs the worker already failed (e.g. a legacy tab
    # layout) do not block Sheet edits indefinitely.
    pending_ids = set(SessionSheetOutbox.objects.filter(
        session_id=str(session_id), attempts=0,
        enqueued_at__gte=timezone.now() - datetime.timedelta(minutes=10),
    ).values_list('candidate_id', flat=True)) if session_id else set()
    session_names = {
        normalise_str(name) for name in Candidate.objects.filter(participations__session_id=session_id).values_list('name', flat=True)
    } if session_id else set()
    from .sheet_name_changes import hold_name_change, pending_name_changes, web_is_ahead, withdraw_name_change
    names_by_code = {}
    clashing_codes = duplicated_code_rows(incoming)
    name_waits = pending_name_changes(session_id) if session_id else {}
    held_by_web = pending_ids
    selected, skipped, skipped_blocks = [], [], []
    for item, record in zip(incoming, comparison['records']):
        preview = record['_preview']
        status = preview['status']
        # Every row's unplaceable blocks are reported (deduplicated by the log), changed or not.
        skipped_blocks.extend({'row': item.get('_sheetRow', preview['sourceRow']), 'name': item['name'],
                               'code': item.get('code', ''), 'reason': reason} for reason in preview.get('skippedBlocks') or [])
        code = clean_txt(item.get('code')).upper()
        reason = ''
        existing_candidate = existing_by_code.get(code) if code else None
        if code:
            previous_name = names_by_code.setdefault(code, item['name'])
            if normalise_str(previous_name) != normalise_str(item['name']):
                reason = f'Mã hồ sơ {code} đang dùng cho nhiều học sinh khác nhau trên Sheet.'
            elif code in clashing_codes:
                reason = f'Mã hồ sơ {code} nằm ở nhiều dòng với thông tin khác nhau; nghi dán trùng dòng, không cập nhật.'
            elif existing_candidate and identity_conflict(item, existing_candidate):
                reason = f'Mã hồ sơ {code} trên Sheet không khớp CCCD của hồ sơ {existing_candidate.name} trên web.'
            elif existing_candidate and person_name_changed(existing_candidate.name, item['name']):
                # A name is never changed from the Sheet alone: the row waits for a
                # person to confirm it on the web (chốt 04/12/2026).
                if existing_candidate.pk not in held_by_web and not web_is_ahead(existing_candidate.pk, session_id):
                    hold_name_change(existing_candidate, item, session_id, source_url, sheet_tab,
                                     item.get('_sheetRow', preview['sourceRow']))
                continue
            elif existing_candidate and existing_candidate.pk in name_waits:
                withdraw_name_change(name_waits[existing_candidate.pk])
        elif not plausible_person_name(item.get('name')):
            # A stray character pasted into the name cell never becomes a pupil.
            reason = f'Họ tên "{clean_txt(item.get("name"))}" không hợp lệ (cần đủ họ và tên).'
        if not reason and status == 'conflict':
            reason = 'Có hồ sơ trên web gần giống học sinh này; cần chọn đúng hồ sơ trước khi ghép.'
        if not reason and status == 'new' and normalise_str(item['name']) in session_names:
            reason = 'Trùng họ tên với thí sinh đã có trong kỳ nhưng thiếu mã hồ sơ/CCCD để ghép chắc chắn.'
        if reason:
            skipped.append({'row': preview['sourceRow'], 'name': item['name'], 'reason': reason})
            continue
        matched_candidate = existing_by_code.get(clean_txt(preview.get('matchedCode')).upper())
        if matched_candidate and matched_candidate.pk in pending_ids:
            continue
        if status in ('new', 'changed'):
            selected.append(item)
    return selected, skipped, skipped_blocks


def fetch_sheet_csv(spreadsheet_url, sheet_tab=''):
    """Download one tab as CSV (raises with a readable message).

    Kept apart so callers can fetch before opening a database transaction:
    the import takes SQLite's writer lock, and holding it during this HTTP call
    made attendance and score saves wait or fail ("database is locked")."""
    spreadsheet_url = canonical_import_sheet_url(spreadsheet_url, sheet_tab)
    candidate_urls = get_google_sheet_csv_urls(spreadsheet_url, sheet_tab)
    if not candidate_urls:
        raise Exception('Đường dẫn Google Sheets không hợp lệ.')
        
    raw = ''
    last_error = None
    
    for csv_url in candidate_urls:
        try:
            res = requests.get(csv_url, headers={
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            }, timeout=15)
            
            if res.status_code in [401, 403]:
                raise Exception('Sheet chưa mở quyền truy cập công khai. Vui lòng chia sẻ công khai.')
            res.raise_for_status()
            
            res.encoding = 'utf-8'
            trimmed = res.text.strip()
            if 'accounts.google.com' in res.url or 'ServiceLogin' in res.url or trimmed.startswith('<!DOCTYPE html') or trimmed.startswith('<html'):
                raise Exception('Sheet yêu cầu đăng nhập Google (Chưa mở quyền công khai).')
            if not trimmed:
                raise Exception('Google Sheets trả về nội dung trống.')
                
            raw = res.text
            last_error = None
            break
        except Exception as err:
            last_error = err
            if 'quyền truy cập' in str(err) or 'đăng nhập' in str(err):
                break
                
    if not raw and last_error:
        raise last_error
    return raw


def sync_single_sheet(spreadsheet_url, ts_vn, sheet_doc_id=None, session_id=None, preview=False, sheet_tab='', preview_update_mode='replace-nonempty', preview_import_empty_values=True, automatic=False, raw_csv=None):
    def update_state(data):
        if sheet_doc_id:
            try:
                sheet = ExaminationSheet.objects.get(id=sheet_doc_id)
                sheet.status = data.get('status', sheet.status)
                if 'error' in data:
                    pass  # ExaminationSheet has no note field
                sheet.updated_at = timezone.now()
                sheet.save()
            except Exception:
                pass

    try:
        spreadsheet_url = canonical_import_sheet_url(spreadsheet_url, sheet_tab)
        raw = raw_csv if raw_csv else fetch_sheet_csv(spreadsheet_url, sheet_tab)
            
        # Parse CSV
        f = io.StringIO(raw)
        reader = csv.reader(f)
        grid = list(reader)
        
        if not grid:
            raise Exception('Không tìm thấy dòng tiêu đề trong tệp.')
            
        header_candidates = []
        for index in range(min(len(grid), 20)):
            # Inspect labels in the row itself. Adding defaults or inheriting
            # the preceding header would misclassify data rows as new headers.
            candidate_columns = resolve_column_indices(grid[index], include_defaults=False)
            if 'name' in candidate_columns:
                header_candidates.append((len(candidate_columns), index))
        header_index = max(header_candidates, default=(0, 0))[1]
        header_row = merged_headers(grid, header_index)
        col = resolve_column_indices(header_row)
        if not header_candidates or 'name' not in col:
            raise Exception('Không tìm thấy cột họ tên thí sinh trong tab đã chọn. Kiểm tra lại tab và dòng tiêu đề.')
        
        incoming = []
        target_session = ExamSession.objects.filter(id=session_id).first() if session_id else None
        session_code = clean_txt(target_session.code) if target_session else ''
        # Round blocks that cannot be placed (a date of another batch...) are
        # skipped one by one and reported in the session log.
        skipped_blocks = []
        for row_number, row in enumerate(grid[header_index + 1:], start=header_index + 2):
            if not row:
                continue

            def value(field):
                index = col.get(field)
                return clean_txt(row[index]) if index is not None and index < len(row) else ''

            name = format_person_name(value('name'))
            if not valid_candidate_name(name):
                continue
            raw_contests = value('contests')
            contests = merge_contest_codes(raw_contests, session_code)
            amount, invoice, payment_status = value('amount'), value('invoice'), value('paymentStatus')
            legacy_achievement = []
            if amount:
                legacy_achievement.append(f"Lệ phí: {amount}")
            if payment_status and payment_status != '—':
                legacy_achievement.append(payment_status)
            if invoice and invoice != 'x':
                legacy_achievement.append(f"HĐ: {invoice}")
            registration = {
                'subject': value('subject'), 'category': value('category'), 'registrationMethod': value('registrationMethod'),
                'registrationUnit': value('registrationUnit'), 'teamName': value('teamName'), 'examLanguage': value('examLanguage'),
                'generalNote': value('generalNote'), 'certificateLink': value('certificateLink'),
            }
            cand = {
                'code': value('code'), 'name': name, 'birth_date': parse_dob(value('dob')), 'identity': format_identity(value('cccd')),
                'email': value('email'), 'phone': format_phone(value('phone')), 'school': value('school'),
                'class_name': value('className'), 'city': value('city'), 'ward': value('ward'), 'nationality': value('nationality'),
                'grade': value('grade'), 'address': value('fullAddress') or ', '.join(filter(None, [value('streetAddress'), value('ward'), value('city')])),
                'contests': contests, 'achievement': value('achievement') or ' | '.join(legacy_achievement), 'highest_round': value('highestRound'),
                'parent': format_person_name(value('parent')), 'updated': value('updated') or ts_vn, 'registration': registration,
                'exam_history': history_from_sheet_row(header_row, row),
            }
            cand['_sheetRow'] = row_number
            incoming.append(cand)
            if len(incoming) > 1000:
                raise Exception('Mỗi lần chỉ được xử lý tối đa 1.000 hồ sơ. Hãy chia tab nguồn thành nhiều đợt nhỏ hơn.')
        from .candidate_merge import merged_code_aliases
        aliases = merged_code_aliases()
        for cand in incoming:
            # A code merged into another profile (chốt 04/12/2026) reads as the kept code.
            merged_into = aliases.get(clean_txt(cand.get('code')).upper())
            if merged_into:
                cand['code'] = merged_into
        fingerprint = 'csv:' + hashlib.sha256(raw.encode('utf-8')).hexdigest()
        skipped = []
        if automatic and not preview:
            incoming, skipped, skipped_blocks = automatic_import_rows(incoming, header_row, col, raw, session_id, spreadsheet_url, sheet_tab, header_index + 2)
            if not incoming:
                return {'success': True, 'unchanged': not skipped, 'created': 0, 'updated': 0,
                        'total': 0, 'skipped': skipped, 'skippedBlocks': skipped_blocks,
                        'fingerprint': fingerprint, 'timestamp': ts_vn}
        if not incoming:
            if preview:
                result = build_sheet_preview([], header_row, col, raw, session_id, spreadsheet_url, sheet_tab, header_index + 2, preview_update_mode, preview_import_empty_values)
                result['sessionId'] = session_id or ''
                result['timestamp'] = ts_vn
                result['warnings'].append('Không có hồ sơ hợp lệ nào trong tab đã chọn.')
                return result
            if not preview:
                update_state({'status': 'success', 'error': None})
            return {
                'success': True,
                'message': 'Không có hồ sơ hợp lệ nào trong tệp.',
                'created': 0,
                'updated': 0,
                'total': 0,
                'fingerprint': fingerprint,
                'timestamp': ts_vn
            }

        if preview:
            result = build_sheet_preview(incoming, header_row, col, raw, session_id, spreadsheet_url, sheet_tab, header_index + 2, preview_update_mode, preview_import_empty_values)
            result['sessionId'] = session_id or ''
            result['timestamp'] = ts_vn
            return result
            
        # Perform Sync
        past_session = session_is_past(session_id)
        manual_block_problems = []

        def row_blocks(cand):
            # Collects this row's skipped blocks (the automatic path takes them from its preview).
            problems = []
            manual_block_problems.append((cand, problems))
            return problems
        existing = list(Candidate.objects.all())
        existing_codes_set = {candidate.code for candidate in existing}
        created = 0
        updated = 0
        updated_ids = []
        linked_existing = 0
        for cand in incoming:
            candidate_assessments = []
            for candidate in existing:
                assessment = candidate_match_assessment({
                    'name': candidate.name, 'birth_date': candidate.birth_date, 'identity': candidate.identity,
                    'email': candidate.email, 'phone': candidate.phone, 'school': candidate.school,
                    'class_name': candidate.class_name, 'city': candidate.city, 'ward': candidate.ward, 'address': candidate.address,
                }, cand)
                if assessment:
                    candidate_assessments.append((candidate, assessment))
            confirmed = [(candidate, assessment) for candidate, assessment in candidate_assessments if assessment['status'] == 'confirmed']
            matched, matched_assessment = confirmed[0] if len(confirmed) == 1 else (None, None)
            same_code = next((candidate for candidate in existing if cand['code'] and candidate.code.upper() == cand['code'].upper()), None)
            if code_matches_candidate(cand, same_code):
                # Rows written by the web keep their FT code; never re-route
                # them to a look-alike profile.
                matched, matched_assessment = None, None
                base = same_code
            else:
                base = matched or same_code
            if base:
                before_values = {field: getattr(base, field) for field in ('name', 'birth_date', 'identity', 'email', 'phone', 'school', 'class_name', 'city', 'ward', 'nationality', 'grade', 'address', 'achievement', 'highest_round', 'parent')}
                previous_session_ids = list(base.session_ids or [])
                already_in_target_session = session_id in previous_session_ids or CandidateParticipation.objects.filter(candidate=base, session_id=session_id).exists()
                # A past season's tab only fills empty profile fields.
                keep_profile = past_session
                if not keep_profile or not base.name:
                    base.name = cand['name']
                for field, key in [('birth_date', 'birth_date'), ('identity', 'identity'), ('email', 'email'), ('phone', 'phone'), ('school', 'school'), ('class_name', 'class_name'), ('city', 'city'), ('ward', 'ward'), ('nationality', 'nationality'), ('grade', 'grade'), ('address', 'address'), ('achievement', 'achievement'), ('highest_round', 'highest_round')]:
                    if keep_profile and getattr(base, field):
                        continue
                    if cand[key] and (field != 'birth_date' or should_replace_birth_date(base.birth_date, cand[key])):
                        setattr(base, field, cand[key])
                if cand['parent'] and not (keep_profile and base.parent):
                    base.parent = cand['parent']
                base.contests = merge_contest_codes(base.contests, cand['contests'])
                linked_sessions = list(base.session_ids or [])
                if session_id and session_id not in linked_sessions:
                    linked_sessions.append(session_id)
                base.session_ids = linked_sessions
                base.updated = ts_vn
                base.sort_key = f"{base.name.lower()}_{base.identity or base.id}"
                base.save()
                upsert_participation_history(base, session_id, cand['exam_history'], spreadsheet_url, cand['registration'],
                                             skipped_blocks=None if automatic else row_blocks(cand))
                if matched:
                    labels = {
                        'name': 'họ tên', 'birth_date': 'ngày sinh', 'identity': 'CCCD/Hộ chiếu', 'email': 'email',
                        'phone': 'số điện thoại', 'school': 'trường', 'class_name': 'lớp', 'city': 'tỉnh/thành phố',
                        'ward': 'xã/phường', 'nationality': 'quốc tịch', 'grade': 'khối lớp', 'address': 'địa chỉ',
                        'achievement': 'thành tích', 'highest_round': 'vòng cao nhất', 'parent': 'phụ huynh',
                    }
                    changes = [
                        f'Đã cập nhật {labels[field]} từ "{before_values[field] or "chưa có thông tin"}" thành "{getattr(base, field) or "chưa có thông tin"}".'
                        for field in labels if before_values[field] != getattr(base, field)
                    ]
                    if changes:
                        LogNote.objects.create(
                            key=f'candidate-{base.code}:import-update:{uuid.uuid4().hex}',
                            entity_key=f'candidate-{base.code}',
                            content=f'Hệ thống tự nhận diện hồ sơ trùng theo {matched_assessment["reason"]}.\n' + '\n'.join(changes),
                            updated_by='Hệ thống FT Workspace', system=True,
                        )
                if not already_in_target_session:
                    linked_existing += 1
                    append_existing_candidate_link_note(base, session_id, previous_session_ids)
                updated += 1
                updated_ids.append(str(base.pk))
                continue

            code = cand['code'].replace('/', '-').replace('?', '-').replace('#', '-').strip().upper() if cand['code'] else ''
            if not code or code in existing_codes_set:
                code = next_code(existing_codes_set)
            new_candidate = Candidate.objects.create(
                id=code, code=code, name=cand['name'], school=cand['school'], class_name=cand['class_name'], city=cand['city'], ward=cand['ward'],
                nationality=cand['nationality'], grade=cand['grade'], contests=cand['contests'], achievement=cand['achievement'], highest_round=cand['highest_round'],
                email=cand['email'], parent=cand['parent'], phone=cand['phone'], identity=cand['identity'], address=cand['address'], birth_date=cand['birth_date'],
                session_ids=[session_id] if session_id else [], updated=ts_vn, sort_key=f"{cand['name'].lower()}_{cand['identity'] or code}",
            )
            upsert_participation_history(new_candidate, session_id, cand['exam_history'], spreadsheet_url, cand['registration'],
                                         skipped_blocks=None if automatic else row_blocks(cand))
            existing.append(new_candidate)
            existing_codes_set.add(code)
            created += 1
        sync_session_candidate_totals()
        update_state({'status': 'success', 'error': None})
        skipped_blocks.extend({'row': cand.get('_sheetRow'), 'name': cand['name'], 'code': cand.get('code', ''), 'reason': reason}
                              for cand, problems in manual_block_problems for reason in problems)
        
        return {
            'success': True,
            'message': f"Đồng bộ thành công – Thêm mới: {created}, Cập nhật: {updated}, Hồ sơ đã có được bổ sung kỳ tổ chức: {linked_existing}, Tổng: {len(incoming)}",
            'created': created,
            'updated': updated,
            'linkedExisting': linked_existing,
            'total': len(incoming),
            'skipped': skipped,
            'skippedBlocks': skipped_blocks,
            'updatedIds': updated_ids,
            'fingerprint': fingerprint,
            'timestamp': ts_vn
        }
    except Exception as e:
        msg = str(e)
        if not preview:
            update_state({'status': 'failed', 'error': msg})
        return {
            'success': False,
            'message': f"Lỗi: {msg}",
            'created': 0,
            'updated': 0,
            'total': 0,
            'timestamp': ts_vn
        }

def sync_examination_from_google_sheet(spreadsheet_url=None, session_id=None, sheet_doc_id=None, sheet_tab=''):
    ts_vn = timezone.localtime().strftime('%d/%m/%Y %H:%M:%S')
    
    # helper to update system config state
    def update_global_state(data):
        try:
            config, _ = SystemConfig.objects.get_or_create(key='examination_sync_state')
            current = config.data or {}
            current.update(data)
            config.data = current
            config.save()
        except Exception:
            pass

    if spreadsheet_url:
        result = sync_single_sheet(spreadsheet_url, ts_vn, sheet_doc_id, session_id, sheet_tab=sheet_tab)
        update_global_state({
            'status': 'success' if result['success'] else 'failed',
            'lastSyncDate': ts_vn.split(' ')[0],
            'lastSyncTime': ts_vn,
            'lastSheetUrl': spreadsheet_url,
            'created': result['created'],
            'updated': result['updated'],
            'total': result['total'],
            'message': result['message'],
            'error': None if result['success'] else result['message']
        })
        return result
        
    # Else sync all configured sheets
    try:
        # The global sync is an input operation. Output/summary Sheets are
        # imported only through the explicit manual review flow.
        sheets = list(ExaminationSheet.objects.filter(stage='registration-source'))
        if not sheets:
            return {
                'success': False,
                'message': 'Chưa có tab nguồn nào được cấu hình.',
                'created': 0,
                'updated': 0,
                'total': 0,
                'timestamp': ts_vn,
            }

        unassigned = [sheet.name for sheet in sheets if not sheet.session_id]
        if unassigned:
            return {
                'success': False,
                'message': 'Có tab nguồn chưa được gắn với kỳ tổ chức: ' + ', '.join(unassigned),
                'created': 0,
                'updated': 0,
                'total': 0,
                'timestamp': ts_vn,
            }

        total_created = 0
        total_updated = 0
        total_candidates = 0
        success_count = 0
        error_messages = []
        
        for sheet in sheets:
            sheet.status = 'running'
            sheet.save()
            
            res = sync_single_sheet(sheet.url, ts_vn, sheet.id, sheet.session_id or None, sheet_tab=sheet.sheet_tab)
            if res['success']:
                total_created += res['created']
                total_updated += res['updated']
                total_candidates += res['total']
                success_count += 1
            else:
                error_messages.append(f"{sheet.name}: {res['message']}")
                
        status_text = f"Đã đồng bộ {success_count}/{len(sheets)} nguồn dữ liệu. (Tổng thêm mới: {total_created}, Cập nhật: {total_updated})"
        status = 'failed' if len(error_messages) == len(sheets) else 'success'
        
        update_global_state({
            'status': status,
            'lastSyncDate': ts_vn.split(' ')[0],
            'lastSyncTime': ts_vn,
            'created': total_created,
            'updated': total_updated,
            'total': total_candidates,
            'message': status_text,
            'error': '; '.join(error_messages) if error_messages else None
        })
        
        return {
            'success': status == 'success',
            'message': status_text,
            'created': total_created,
            'updated': total_updated,
            'total': total_candidates,
            'timestamp': ts_vn
        }
    except Exception as e:
        msg = str(e)
        update_global_state({
            'status': 'failed',
            'error': msg,
            'lastSyncTime': ts_vn
        })
        return {
            'success': False,
            'message': f"Lỗi: {msg}",
            'created': 0,
            'updated': 0,
            'total': 0,
            'timestamp': ts_vn
        }
