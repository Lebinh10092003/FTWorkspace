"""Preview and atomically import the standardized school registration workbook."""
import hashlib
import io
import itertools
import json
import re
import unicodedata
import uuid
import zipfile
from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import openpyxl
from openpyxl.utils import get_column_letter
from django.core import signing
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from authentication.models import SystemConfig
from authentication.permissions import IsAuthenticated
from .models import Candidate, CandidateParticipation, ExamRoom, ExamSession, ExaminationBillingRecord, RoundResult, SchoolRegistration
from .registration_batch import add_batch, batch_days, entry_round_results, result_batch_day
from .registration_window import clean_fee, session_rounds
from .sheet_publication import session_academic_year
from .sync import candidate_match_assessment, format_identity, format_phone, format_person_name, normalise_str, normalized_email, normalized_identity, normalized_phone, same_nonempty, merge_contest_codes, next_code, parse_dob, resolve_column_indices, sync_session_candidate_totals, valid_candidate_name


def norm(value):
    text = ''.join(c for c in unicodedata.normalize('NFD', str(value or '').casefold()) if unicodedata.category(c) != 'Mn').replace('đ', 'd')
    return re.sub(r'[^a-z0-9]+', ' ', text).strip()


def cell_text(value):
    if isinstance(value, (datetime, date)):
        return value.date().isoformat() if isinstance(value, datetime) else value.isoformat()
    return unicodedata.normalize('NFC', str(value if value is not None else '')).strip()


SCHOOL_METADATA_LABELS = (
    # (normalised label prefix, field); first match wins.
    ('ten truong', 'school'), ('dia chi nhan chung nhan', ''), ('dia chi', 'address'),
    ('chuc vu', 'position'), ('nguoi phu trach', 'representative'), ('thong tin lien he', 'contact'),
    ('so dien thoai', 'phone'), ('email', 'email'), ('ma so thue', 'taxCode'), ('loai hinh', ''),
)
PLACEHOLDER_VALUES = {'truong tieu hoc thcs trung tam to chuc khac'}


def metadata_field(value):
    label = norm(value)
    return next((field for prefix, field in SCHOOL_METADATA_LABELS if label.startswith(prefix)), None)


def read_school_metadata(row, metadata):
    """Read "label | value" pairs from the school information block.

    Official templates use labels without a colon (``Tên trường học/tổ chức``),
    sometimes put two pairs on one row (``Người phụ trách … Chức vụ …``) or free
    text such as ``Số điện thoại: 0356…`` / ``Email: a@b`` in the value cells.
    """
    cells = [cell_text(value) for value in row]
    for index, label in enumerate(cells):
        field = metadata_field(label) if label else None
        if not field:
            continue
        rest = [cell for cell in cells[index + 1:] if cell]
        inline = label.split(':', 1)[1].strip() if ':' in label else ''
        value = inline or next((cell for cell in rest if metadata_field(cell) is None), '')
        if field in {'contact', 'phone', 'email'}:
            text = ' '.join([inline, *rest]) if field == 'contact' else value
            phone = re.search(r'(?<![\w@])0?\d[\d .]{7,12}\d', text) if field != 'email' else None
            email = re.search(r'[\w.+-]+@[\w-]+(?:\.[\w-]+)+', text) if field != 'phone' else None
            if phone:
                metadata.setdefault('phone', re.sub(r'\D', '', phone.group(0)))
            if email:
                metadata.setdefault('email', email.group(0).rstrip('.'))
            continue
        if not value or norm(value) in PLACEHOLDER_VALUES:
            continue
        if field == 'representative' and ':' in value:
            name = re.search(r't[eê]n\s*:\s*([^.;]+)', value, re.IGNORECASE)
            position = re.search(r'ch[uứ]c v[uụ]\s*:\s*([^.;]+)', value, re.IGNORECASE)
            if name:
                metadata.setdefault('representative', name.group(1).strip())
            if position:
                metadata.setdefault('position', position.group(1).strip())
            continue
        metadata.setdefault(field, value)


def parse_fee(value):
    """Read "500.000VNĐ", "250,000 đ" or 500000 as an integer amount in VND."""
    text = re.sub(r'(?i)\s|vn[dđ]|đồng|đ|d', '', str(value or '').strip())
    if re.fullmatch(r'\d+(?:\.\d+)?', text):
        # An Excel number cell arrives as "250000.0": the dot is decimal.
        amount = int(float(text))
    elif re.fullmatch(r'\d{1,3}(?:[.,]\d{3})+(?:[.,]0{1,2})?', text):
        # "500.000", "250,000", "1.250.000,00": thousands separators.
        amount = int(re.sub(r'[.,]0{1,2}$', '', text).replace('.', '').replace(',', ''))
    else:
        raise InvalidOperation
    if 0 < amount < 10000:
        # Schools often write fees in thousands ("250" for 250.000 đ); no
        # contest fee is below 10.000 đ.
        amount *= 1000
    if not 0 < amount <= 999999999999:
        raise InvalidOperation
    return amount


def standard_value(field, value):
    """True when a value from the school list meets the data standard.

    The school list is the most recent source, so a standard value replaces
    what the web holds; a malformed one (bad email, short phone, CCCD with
    too few/many digits, impossible birth date) never does.
    """
    value = str(value or '').strip()
    if not value:
        return False
    if field == 'email':
        try:
            validate_email(value)
        except ValidationError:
            return False
        return not re.search(r'@(gmai|gmial|gamil)\.com$', value, re.IGNORECASE)
    if field == 'phone':
        return all(re.fullmatch(r'0\d{9}', part.strip()) for part in value.split('/'))
    if field == 'identity':
        return bool(re.fullmatch(r'\d{12}', value) or re.fullmatch(r'[A-Za-z]\d{7,8}', value))
    if field == 'birth_date':
        match = re.fullmatch(r'(\d{4})-\d{2}-\d{2}', value)
        return bool(match) and 2005 <= int(match.group(1)) <= timezone.localdate().year - 4
    return True


def name_only_row(raw):
    """A school row giving the pupil's name but no CCCD, phone, email or full birth date."""
    return not any(str(raw.get(field) or '').strip() for field in ('cccd', 'phone', 'email')) and \
        not re.fullmatch(r'\d{4}-\d{2}-\d{2}', parse_dob(raw.get('dob', '')) or '')


CLASS_IN_NOTE = re.compile(r'\s*\d{1,2}\s*[A-Za-zĐđ]{1,3}\s*\d{0,2}\s*')


def class_from_note(class_name, note):
    """Schools sometimes write the real class ("1A5") in Ghi chú and only "Lớp 1" (or nothing) in Lớp."""
    note = str(note or '').strip()
    if CLASS_IN_NOTE.fullmatch(note) and (not str(class_name or '').strip() or re.fullmatch(r'(?:l[oớ]p\s*)?\d{1,2}', str(class_name).strip(), re.IGNORECASE)):
        return re.sub(r'\s+', '', note).upper()
    return class_name


def birth_date_by_grade(birth_date, grade):
    """An impossible birth year (2024, 2026…) becomes 2021 − khối for 2026-2027, keeping day and month (chốt 30/11/2026)."""
    match = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', str(birth_date or ''))
    if not match or standard_value('birth_date', birth_date) or not str(grade or '').strip().isdigit():
        return birth_date
    return f'{2021 - int(grade)}-{match.group(2)}-{match.group(3)}'


def has_individual_accounting(participation):
    """An individual registration keeps its own billing only once money or
    accounting work exists (amount, transfer/invoice status, proof). An empty
    one belongs in the school group, otherwise the school total misses it."""
    from .models import UnmatchedTransfer
    billing = ExaminationBillingRecord.objects.filter(participation=participation).first()
    data = participation.registration_data or {}
    return bool(
        data.get('paymentProof')
        or UnmatchedTransfer.objects.filter(matched_participation=participation).exists()
        or (billing and (billing.amount is not None or billing.transfer_status != 'pending'
                         or billing.invoice_status != 'pending' or billing.transfer_reference
                         or billing.invoice_number or billing.proofs.exists()))
    )


def billing_processed(billing):
    """Accounting has acted on this bill: transfer or invoice handled, or proof attached."""
    return bool(billing and (billing.transfer_status != 'pending' or billing.invoice_status != 'pending'
                             or billing.invoice_number or billing.proofs.exists()))


def latest_school_group(partner_id, session):
    return SchoolRegistration.objects.filter(partner_id=partner_id, session=session).order_by('-sequence').first()


def open_school_group(partner, session):
    """The school's reconciliation request that new registrations join.

    The latest request while accounting has not processed its bill (its total
    grows); otherwise a new request with its own bill (chốt 01/12/2026).
    """
    latest = latest_school_group(partner['id'], session)
    if latest and not billing_processed(ExaminationBillingRecord.objects.filter(school_registration=latest).first()):
        return latest
    return SchoolRegistration.objects.create(partner_id=partner['id'], session=session, sequence=(latest.sequence + 1) if latest else 1,
                                             school=partner['school'], contact=partner)


def school_student_count(partner_id, session_id):
    return CandidateParticipation.objects.filter(session_id=session_id, school_registration__partner_id=partner_id).count()


def attach_to_school(participation, partner, fee=None):
    """Put a registration into the school's billing group (manual entry, or a
    pupil the school file could not import). Returns the group, or None when
    the registration already carries its own payment and must stay individual."""
    current = participation.school_registration if participation.school_registration_id else None
    group = current if current and current.partner_id == partner['id'] else open_school_group(partner, participation.session)
    if participation.school_registration_id == group.pk:
        if fee is not None:
            data = dict(participation.registration_data or {}) | {'schoolFee': fee}
            CandidateParticipation.objects.filter(pk=participation.pk).update(registration_data=data)
        return group
    if participation.school_registration_id:
        raise ValueError(f'{participation.candidate.name} đã thuộc nhóm đối soát của trường khác.')
    if has_individual_accounting(participation):
        return None
    ExaminationBillingRecord.objects.filter(participation=participation).delete()
    data = dict(participation.registration_data or {}) | {'schoolFee': fee, 'schoolPartnerId': partner['id']}
    # update() bypasses the signal that freezes an existing school fee.
    CandidateParticipation.objects.filter(pk=participation.pk).update(
        school_registration=group, registration_method='Trường học',
        registration_unit=partner['school'], registration_data=data)
    return group


def refresh_group_billing(group):
    """School total = sum of member fees, while accounting has not acted yet."""
    fees = [(p.registration_data or {}).get('schoolFee') for p in group.participations.all()]
    amount = sum(fees) if fees and all(fee is not None for fee in fees) else None
    billing, _ = ExaminationBillingRecord.objects.get_or_create(school_registration=group)
    processed = (billing.transfer_status != 'pending' or billing.invoice_status != 'pending'
                 or billing.invoice_number or billing.proofs.exists())
    if billing.amount != amount and not processed:
        billing.amount = amount
        billing.seen_by_accountant = False
        billing.save()
    return billing


def split_fee(total, contests, known_fees):
    """Split one fee across several contests of the same row, or return None.

    Uses per-contest fees learnt from the file: an exact match, or all but one
    known with the remainder for the last. Without fee hints an even split is
    used when it divides exactly.
    """
    known = {contest: known_fees[norm(contest)] for contest in contests if norm(contest) in known_fees}
    if len(known) == len(contests):
        return known if sum(known.values()) == total else None
    if len(known) == len(contests) - 1:
        remainder = total - sum(known.values())
        return known | {next(c for c in contests if c not in known): remainder} if remainder > 0 else None
    if not known and total % len(contests) == 0:
        return {contest: total // len(contests) for contest in contests}
    return None


# Phụ lục IV column positions. A school may rename a header but rarely moves
# a column, so a header that keeps "STT" in column A falls back to these.
TEMPLATE_COLUMNS = {'name': 1, 'dob': 2, 'cccd': 3, 'className': 4, 'contests': 5, 'amount': 6, 'parent': 7, 'phone': 8, 'email': 9, 'generalNote': 10}
COLUMN_LABELS = {'name': 'Họ tên', 'dob': 'Ngày sinh', 'cccd': 'CCCD/Hộ chiếu', 'className': 'Lớp', 'contests': 'Cuộc thi', 'amount': 'Lệ phí', 'parent': 'Phụ huynh', 'phone': 'Điện thoại', 'email': 'Email', 'generalNote': 'Ghi chú'}
REQUIRED_COLUMNS = ('name', 'dob', 'className', 'contests')
HEADER_SCAN_ROWS = 60
MAX_TAB_RECORDS = 1000


def header_mapping(row):
    """Return (mapping, notes) when ``row`` is the pupil table header, else (None, missing)."""
    cells = [cell_text(value) for value in row]
    mapping = resolve_column_indices(cells, include_defaults=False)
    for index, value in enumerate(cells):
        label = norm(value)
        # The school template uses "Cuộc thi đăng ký" or just "Cuộc thi (*)", absent in old Sheet aliases.
        if label.startswith('cuoc thi') or 'cuoc thi dang ky' in label or label.startswith('ma ky to chuc') or label.startswith('ky to chuc'):
            mapping['contests'] = index
            break
    found = [field for field in REQUIRED_COLUMNS if field in mapping]
    notes = []
    if cells and norm(cells[0]) == 'stt' and len(found) >= 2:
        used = set(mapping.values())
        for field, index in TEMPLATE_COLUMNS.items():
            if field in mapping or index in used or index >= len(cells):
                continue
            mapping[field] = index
            used.add(index)
            title = re.sub(r'\s+', ' ', cells[index]) or 'không có tiêu đề'
            notes.append(f'Cột {get_column_letter(index + 1)} ("{title}") được đọc là {COLUMN_LABELS[field]} theo vị trí mẫu. Kiểm tra lại nếu trường đã đổi thứ tự cột.')
    missing = [field for field in REQUIRED_COLUMNS if field not in mapping]
    if missing:
        return None, missing if len(found) >= 2 else []
    return mapping, notes


def _tab_records(grid, header, mapping):
    records = []
    for row_number, values in enumerate(grid[header + 1:], header + 2):
        raw = {field: cell_text(values[index]) if index < len(values) else '' for field, index in mapping.items()}
        if not raw.get('name'):
            # A partially filled numbered row is an error, rather than silently dropped.
            if str(raw.get('stt') or '').isdigit() and any(raw.get(k) for k in ('dob', 'cccd', 'className', 'contests', 'phone', 'email')):
                records.append(raw | {'row': row_number})
            continue
        if norm(raw['name']).startswith(('tong cong', 'tong so', 'ghi chu', 'xac nhan', 'dai dien')):
            continue
        if not raw.get('contests') and not raw.get('dob') and not str(raw.get('stt') or '').isdigit():
            continue
        records.append(raw | {'row': row_number})
    return records


def _scan_tab(sheet):
    """Read one tab on its own: its school block, its pupil table, or why it cannot be read."""
    # Google Sheets exports omit the dimension record (max_row is None in
    # read-only mode), so count while reading instead.
    grid = list(itertools.islice(sheet.values, 10001))
    tab = {'name': sheet.title, 'grid': grid, 'metadata': {}, 'header': None, 'mapping': None, 'notes': [], 'records': [], 'error': ''}
    if len(grid) > 10000 or any(len(row) > 200 for row in grid):
        tab['error'] = 'Tab quá lớn (tối đa 10.000 dòng và 200 cột).'
        return tab
    if not any(cell_text(value) for row in grid for value in row):
        tab['error'] = 'Tab trống.'
        return tab
    partial = None
    for index, row in enumerate(grid[:HEADER_SCAN_ROWS]):
        mapping, extra = header_mapping(row)
        if mapping:
            tab.update(header=index, mapping=mapping, notes=extra)
            break
        if extra and not partial:
            partial = (index + 1, extra)
        read_school_metadata(row, tab['metadata'])
    if tab['header'] is None:
        tab['error'] = f'Không tìm thấy dòng tiêu đề bảng (Họ tên, Ngày sinh, Lớp, Cuộc thi) trong {HEADER_SCAN_ROWS} dòng đầu.'
        if partial:
            tab['error'] += f' Dòng {partial[0]} thiếu cột: {", ".join(COLUMN_LABELS[field] for field in partial[1])}.'
        return tab
    tab['records'] = _tab_records(grid, tab['header'], tab['mapping'])
    if not tab['records']:
        tab['error'] = 'Bảng chưa có học sinh nào.'
    elif len(tab['records']) > MAX_TAB_RECORDS:
        tab['error'] = f'Quá {MAX_TAB_RECORDS} học sinh trong một tab.'
    return tab


def _scan_workbook(content):
    if len(content) > 10 * 1024 * 1024:
        raise ValueError('File Excel tối đa 10 MB.')
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 50 * 1024 * 1024:
                raise ValueError('File Excel sau giải nén quá lớn.')
        workbook = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except (zipfile.BadZipFile, OSError, KeyError) as exc:
        raise ValueError('Không đọc được file .xlsx.') from exc
    try:
        return [_scan_tab(sheet) for sheet in workbook]
    finally:
        workbook.close()


def inspect_workbook(content):
    """One line per tab: whether it holds a readable school list, and why not."""
    return [{'name': tab['name'], 'ok': not tab['error'], 'error': tab['error'], 'rows': len(tab['records']),
             'school': tab['metadata'].get('school', ''), 'notes': tab['notes']} for tab in _scan_workbook(content)]


def read_workbook_detail(content, sheet_name=''):
    tabs = _scan_workbook(content)
    tables = [tab for tab in tabs if not tab['error']]
    if sheet_name:
        selected = next((tab for tab in tabs if tab['name'] == sheet_name), None)
        if not selected:
            raise ValueError(f'Không có tab "{sheet_name}" trong file.')
        if selected['error']:
            raise ValueError(f'Tab "{sheet_name}": {selected["error"]}')
    else:
        if not tables:
            reasons = '; '.join(f'{tab["name"]}: {tab["error"]}' for tab in tabs)
            raise ValueError(f'Không tìm thấy bảng có họ tên, ngày sinh, lớp và cuộc thi đăng ký ({reasons}).')
        selected = next((tab for tab in tables if norm(tab['name']) == 'dang ky tham du'), tables[0])
    metadata = dict(selected['metadata'])
    # The school block may sit on its own tab of a single-school file. In a
    # Sheet with one school per tab, another tab's block is another school.
    if len([tab for tab in tabs if tab['header'] is not None]) == 1:
        for tab in tabs:
            if tab['header'] is None:
                for field, value in tab['metadata'].items():
                    metadata.setdefault(field, value)
    rows = [[cell_text(value) for value in row] for row in selected['grid']]
    rows = [row[:max((i + 1 for i, v in enumerate(row) if v), default=0)] for row in rows]
    while rows and not rows[-1]:
        rows.pop()
    # A digest of this tab, not of the file: each export of a Google Sheet has
    # different bytes, and edits to other schools' tabs do not concern this one.
    digest = hashlib.sha256(json.dumps({'rows': rows, 'metadata': metadata}, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    return {'records': selected['records'], 'metadata': metadata, 'sheet': selected['name'], 'sheets': [tab['name'] for tab in tables], 'notes': selected['notes'], 'digest': digest}


def read_workbook(content, sheet_name=''):
    detail = read_workbook_detail(content, sheet_name)
    return detail['records'], detail['metadata'], detail['sheet'], detail['sheets']


def partner_rows():
    from .views import PARTNER_CONFIG_KEY, normalize_partners
    config = SystemConfig.objects.filter(key=PARTNER_CONFIG_KEY).first()
    return normalize_partners((config.data or {}).get('partners', [])) if config else []


def fingerprint(plan):
    return hashlib.sha256(json.dumps(plan, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


PROFILE_FIELD_LABELS = {'birth_date': 'ngày sinh', 'identity': 'CCCD', 'class_name': 'lớp', 'grade': 'khối', 'phone': 'SĐT', 'email': 'email', 'parent': 'phụ huynh', 'gender': 'giới tính', 'city': 'tỉnh/thành', 'address': 'địa chỉ', 'school': 'trường'}


def school_match(existing, incoming):
    existing = dict(existing) | {'identity': format_identity(existing.get('identity')), 'phone': format_phone(existing.get('phone'))}
    incoming = dict(incoming) | {'identity': format_identity(incoming.get('identity')), 'phone': format_phone(incoming.get('phone'))}
    assessment = candidate_match_assessment(existing, incoming)
    if assessment and assessment['status'] == 'confirmed':
        # Same name and same CCCD/passport is the same pupil (chốt 30/11/2026),
        # even when the birth date or phone differ: the school list wins.
        if existing['identity'] and norm(existing['identity']) == norm(incoming['identity']):
            if any(existing.get(field) and incoming.get(field) and norm(existing[field]) != norm(incoming[field]) for field in ('birth_date', 'phone')):
                return {'status': 'confirmed', 'reason': 'Họ tên và CCCD/Hộ chiếu trùng; ngày sinh/SĐT cập nhật theo danh sách trường'}
            return assessment
        conflicting = any(existing.get(field) and incoming.get(field) and norm(existing[field]) != norm(incoming[field]) for field in ('identity', 'birth_date'))
        if conflicting:
            return {'status': 'possible', 'reason': 'Thông tin liên hệ trùng nhưng ngày sinh/giấy tờ khác, cần xác nhận'}
    if assessment and assessment['status'] == 'possible' and not same_nonempty(existing.get('name'), incoming.get('name')):
        identity = normalized_identity(existing['identity'])
        if not (identity and identity == normalized_identity(incoming['identity'])):
            # Pupils of a school list may share the parent's email/phone
            # (siblings): another name is another pupil (chốt 01/12/2026).
            return None
    return assessment


def match_keys(record):
    """Keys under which two records can match at all: same CCCD, email, phone or name.

    ``candidate_match_assessment`` never matches records sharing none of them,
    so comparing a row only with the profiles under its keys gives the same
    result as comparing it with every profile, without the wait.
    """
    keys = (('identity', normalized_identity(format_identity(record.get('identity')))), ('email', normalized_email(record.get('email'))),
            ('phone', normalized_phone(format_phone(record.get('phone')))), ('name', normalise_str(record.get('name'))))
    return [key for key in keys if key[1]]


PROFILE_LABELS = {
    'name': 'Họ tên', 'birth_date': 'Ngày sinh', 'identity': 'CCCD/Hộ chiếu', 'class_name': 'Lớp', 'school': 'Trường',
    'parent': 'Phụ huynh', 'phone': 'SĐT', 'email': 'Email', 'city': 'Tỉnh/TP', 'ward': 'Xã/Phường',
    'address': 'Địa chỉ', 'nationality': 'Quốc tịch', 'grade': 'Khối',
}


def swapped_birth_date(current, value):
    """The school's date is the web's with day and month swapped (10/04 read as 4 Oct by a US-locale Sheet)."""
    a = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', str(current or ''))
    b = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', str(value or ''))
    return bool(a and b and a.group(1) == b.group(1) and a.group(2) == b.group(3) and a.group(3) == b.group(2) and a.group(2) != a.group(3))


def swapped_birth_date(current, value):
    """``value`` is ``current`` with day and month exchanged (both ≤ 12)."""
    a = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', str(current or ''))
    b = re.fullmatch(r'(\d{4})-(\d{2})-(\d{2})', str(value or ''))
    return bool(a and b and a.group(1) == b.group(1) and a.group(2) == b.group(3) and a.group(3) == b.group(2) and a.group(2) != a.group(3))


def school_value_replaces(field, current, value):
    """A school-list value replaces the web's when it meets the standard (chốt 30/11/2026), except a
    bare "Lớp 1" over a real class of that grade ("1A5")."""
    if not value:
        return False
    if not current:
        return True
    if field == 'class_name':
        bare = re.fullmatch(r'(?:l[oớ]p\s*)?(\d{1,2})', str(value).strip(), re.IGNORECASE)
        if bare and re.match(rf'{bare.group(1)}\D', str(current).strip()):
            return False
    return standard_value(field, value)


def profile_changes(candidate, profile):
    """What importing this row writes on an existing profile, as commit_plan applies it:
    a standard value from the school list replaces the web's, any value fills an empty field."""
    changes = []
    current_values = {'identity': format_identity(candidate.identity), 'phone': format_phone(candidate.phone)}
    for field, value in profile.items():
        current = current_values.get(field, getattr(candidate, field, '') or '')
        if not value or norm(current) == norm(value):
            continue
        if school_value_replaces(field, current, value):
            changes.append({'field': field, 'label': PROFILE_LABELS.get(field, field), 'old': str(current), 'new': str(value)})
    return changes


def school_key(name):
    """"Trường THCS Phú La" and "THCS Phú La" are the same school."""
    key = norm(name)
    return key[len('truong '):] if key.startswith('truong ') else key


def registered_contests(value, sessions):
    """Expand combined codes while preserving an exact session name or ID."""
    value = cell_text(value)
    if not value:
        return []
    if any(norm(value) in {norm(s.pk), norm(s.code), norm(s.name)} for s in sessions):
        return [value]
    result, seen = [], set()
    # "FIMO & FIEO & SIAIO", "FIMO, FIEO và SIAIO", "FIMO - FIEO", "FIMO | FIEO"…
    for part in re.split(r'[,;&/+|\n]+|\s+[-–—]\s+|\s+(?:và|and|hoặc)\s+', value, flags=re.IGNORECASE):
        part = part.strip()
        key = norm(part)
        if key and key not in seen:
            seen.add(key)
            result.append(part)
    return result


def _build_plan(content, options, skip_rows=frozenset()):
    detail = read_workbook_detail(content, str(options.get('sheet') or ''))
    raw_rows, metadata, sheet, sheets = detail['records'], detail['metadata'], detail['sheet'], detail['sheets']
    issues = []
    def issue(level, message, row=None):
        issues.append({'level': level, 'message': message, 'row': row})
    for note in detail['notes']:
        issue('warning', note)
    partners = partner_rows()
    incoming_partner = options.get('partner') or {}
    if not isinstance(incoming_partner, dict):
        raise ValueError('Thông tin trường không hợp lệ.')
    partner = next((p for p in partners if p['id'] == str(options.get('partnerId') or '')), None)
    if options.get('partnerId') and not partner:
        issue('error', 'Đối tác đã chọn không còn tồn tại. Hãy chọn lại trường.')
    if not partner:
        school = cell_text(incoming_partner['school'] if 'school' in incoming_partner else metadata.get('school'))
        if not school and options.get('schoolFromTab'):
            # A Sheet tab without the school block is named after its school
            # (chốt 03/12/2026): find the partner by it, or name a new one.
            school = sheet
            metadata = dict(metadata) | {'school': sheet}
        matched = [p for p in partners if school and school_key(p['school']) == school_key(school)]
        if len(matched) > 1:
            issue('error', 'Có nhiều đối tác cùng tên trường. Hãy chọn đối tác cụ thể.')
        elif len(matched) == 1:
            partner = matched[0]
    new_partner = partner is None
    partner = dict(partner or (metadata | {k: cell_text(v) for k, v in incoming_partner.items()}))
    partner['phone'] = format_phone(partner.get('phone'))
    for field, label in [('school', 'tên trường'), ('representative', 'người liên lạc'), ('phone', 'số điện thoại'), ('email', 'email')]:
        if not partner.get(field):
            issue('error' if field == 'school' else 'warning', f'Thiếu {label} của trường; có thể bổ sung sau.' if field != 'school' else 'Cần nhập tên trường.')
    if partner.get('email'):
        try:
            validate_email(partner['email'])
        except ValidationError:
            # A wrong contact email never stops the pupils (chốt 03/12/2026: đủ 100%).
            issue('warning', f'Email người liên lạc của trường "{partner["email"]}" không hợp lệ; sửa ở trang Đối tác.')
    sessions = list(ExamSession.objects.all().order_by('sort_key', 'id'))
    year = str(options.get('academicYear') or '')
    session_mapping = options.get('sessionMapping') or {}
    confirmations = options.get('candidateMatches') or {}
    # Vòng loại nhiều đợt: người nhập chọn đợt cho cả danh sách (chốt 30/11/2026).
    try:
        batch = int(options.get('batch') or 0)
    except (TypeError, ValueError):
        raise ValueError('Đợt thi không hợp lệ.')
    if not isinstance(session_mapping, dict) or not isinstance(confirmations, dict):
        raise ValueError('Ánh xạ kỳ tổ chức hoặc hồ sơ không hợp lệ.')
    existing = list(Candidate.objects.all().order_by('id'))
    position = {candidate.pk: index for index, candidate in enumerate(existing)}
    candidate_index = {}
    for candidate in existing:
        for key in match_keys(candidate.__dict__):
            candidate_index.setdefault(key, []).append(candidate)
    profiles, rows, registrations, routes = [], [], {}, {}
    missing_fee_rows = []
    # Fees per contest learnt from single-contest rows of this same file; they
    # split a combined fee such as "FIMO & FIEO & SIAIO · 800.000" correctly
    # when the contests cost different amounts.
    known_fees = {}
    for raw in raw_rows:
        single = registered_contests(raw.get('contests', ''), sessions)
        if len(single) == 1 and raw.get('amount'):
            try:
                fee = parse_fee(raw['amount'])
            except InvalidOperation:
                continue
            known_fees.setdefault(norm(single[0]), Counter())[fee] += 1
    known_fees = {contest: counts.most_common(1)[0][0] for contest, counts in known_fees.items()}
    for raw in sorted(raw_rows, key=name_only_row):
        row = raw['row']
        name_only = name_only_row(raw)
        if row in skip_rows:
            continue
        profile = {
            'name': format_person_name(raw.get('name', '')), 'birth_date': parse_dob(raw.get('dob', '')),
            'identity': format_identity(raw.get('cccd', '')), 'class_name': raw.get('className', ''), 'school': partner.get('school', ''),
            'parent': format_person_name(raw.get('parent', '')), 'phone': format_phone(raw.get('phone', '')), 'email': raw.get('email', ''),
            'city': raw.get('city') or partner.get('province', ''), 'ward': raw.get('ward') or partner.get('ward', ''),
            'address': raw.get('fullAddress', ''), 'nationality': raw.get('nationality', ''),
            'grade': raw.get('grade') or (re.search(r'\d+', raw.get('className', '')) or [''])[0],
        }
        profile['class_name'] = class_from_note(profile['class_name'], raw.get('generalNote') or raw.get('note'))
        corrected = birth_date_by_grade(profile['birth_date'], profile['grade'])
        if corrected != profile['birth_date']:
            issue('warning', f'Năm sinh {profile["birth_date"][:4]} vô lý với khối {profile["grade"]}; tính theo khối thành {corrected[8:10]}/{corrected[5:7]}/{corrected[:4]}.', row)
            profile['birth_date'] = corrected
        if not valid_candidate_name(profile['name']):
            issue('error', 'Họ tên thí sinh không hợp lệ.', row)
        if raw.get('dob') and not re.fullmatch(r'\d{4}(?:-\d{2}-\d{2})?', profile['birth_date']):
            # Unreadable birth date: the pupil is still imported, the date left to fill in.
            issue('warning', f'Ngày sinh "{raw.get("dob")}" không đọc được (cần DD/MM/YYYY); để trống để bổ sung sau.', row)
            profile['birth_date'] = ''
        elif not re.fullmatch(r'\d{4}-\d{2}-\d{2}', profile['birth_date']):
            issue('warning', 'Thiếu ngày sinh đầy đủ; giữ nguyên thông tin hiện có và bổ sung sau.', row)
        if not profile['class_name']:
            issue('warning', 'Thiếu lớp đang học; để trống và bổ sung sau.', row)
        for field, label in (('identity', 'CCCD/Hộ chiếu'), ('phone', 'số điện thoại'), ('email', 'email'), ('parent', 'họ tên phụ huynh')):
            if not profile[field]:
                issue('warning', f'Thiếu {label} trong file gốc; không tự tạo thông tin.', row)
        if profile['email']:
            # Typing slips such as "name 0801@gmail.com" lose the space; an
            # email that is still invalid is left empty instead of blocking.
            profile['email'] = re.sub(r'\s+', '', profile['email'])
            try:
                validate_email(profile['email'])
            except ValidationError:
                issue('warning', f'Email "{profile["email"]}" không hợp lệ; để trống để bổ sung sau.', row)
                profile['email'] = ''
        if len(norm(profile['identity'])) >= 6 and any(
            norm(p['profile']['identity']) == norm(profile['identity']) and
            (norm(p['profile']['name']) != norm(profile['name']) or (p['profile']['birth_date'] and profile['birth_date'] and p['profile']['birth_date'] != profile['birth_date']))
            for p in profiles
        ):
            issue('error', 'Cùng giấy tờ định danh nhưng họ tên/ngày sinh khác nhau giữa các dòng. Cần sửa file trước khi nhập.', row)
        for field, limit in [('name', 255), ('birth_date', 100), ('identity', 100), ('class_name', 100), ('school', 255), ('city', 100), ('grade', 50), ('phone', 255), ('email', 255), ('parent', 255), ('ward', 255), ('address', 1000)]:
            if len(profile.get(field, '')) > limit:
                issue('error', f'Trường {field} vượt quá {limit} ký tự.', row)
        matches = []
        pool = {c.pk: c for key in match_keys(profile) for c in candidate_index.get(key, [])}
        for candidate in sorted(pool.values(), key=lambda c: position[c.pk]):
            assessment = school_match(candidate.__dict__, profile)
            if assessment:
                matches.append((candidate, assessment))
        same_name_in_file = [p for p in profiles if norm(p['profile']['name']) == norm(profile['name'])] if name_only else []
        if name_only and not matches and not same_name_in_file:
            # A row with only a name never silently becomes a second profile of a
            # pupil already on the web (chốt 04/12/2026): someone picks the profile.
            matches = [(c, {'status': 'possible', 'reason': 'Dòng chỉ có họ tên, trùng họ tên hồ sơ đã có; chọn đúng hồ sơ hoặc tạo mới.'})
                       for c in sorted(candidate_index.get(('name', normalise_str(profile['name'])), []), key=lambda c: position[c.pk])]
        coded = [c for c in existing if raw.get('code') and c.code.casefold() == raw['code'].casefold()]
        if coded and not any(c.pk == coded[0].pk for c, _ in matches):
            issue('error', 'Mã hồ sơ không khớp danh tính trong file.', row)
        confirmed = [c for c, a in matches if a['status'] == 'confirmed']
        forced = str(confirmations.get(str(row)) or '')
        candidate = next((c for c, _ in matches if c.code == forced), None) if forced else (confirmed[0] if len(confirmed) == 1 else None)
        if forced and forced != '__new__' and not candidate:
            issue('error', 'Hồ sơ được xác nhận không thuộc các kết quả đối chiếu.', row)
        elif matches and not candidate and forced != '__new__':
            issue('error', 'Cần xác nhận hồ sơ có khả năng trùng.', row)
        needs_decision = bool(matches) and not candidate and forced != '__new__'
        if candidate and re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(raw.get('dob') or '').strip()) and swapped_birth_date(candidate.birth_date, profile['birth_date']):
            # A real date cell that a US-locale Sheet read month-first (10/04 became 4 Oct):
            # the web's date stays (chốt 04/12/2026). A typed "dd/mm/yyyy" still wins.
            issue('warning', f'Ô ngày sinh {profile["birth_date"][8:10]}/{profile["birth_date"][5:7]}/{profile["birth_date"][:4]} là ngày bị Google Sheets đảo ngày/tháng; giữ ngày trên web {candidate.birth_date[8:10]}/{candidate.birth_date[5:7]}/{candidate.birth_date[:4]}.', row)
            profile['birth_date'] = candidate.birth_date
        resolved_code = candidate.code if candidate else ('__new__' if forced == '__new__' or not matches else '')
        same_profiles = [(i, p) for i, p in enumerate(profiles) if (candidate and p['candidateId'] == candidate.pk) or (school_match(p['profile'], profile) or {}).get('status') == 'confirmed']
        if name_only and not same_profiles and len(same_name_in_file) == 1:
            # The same pupil listed twice in this list, once with details: one profile.
            same_profiles = [(profiles.index(same_name_in_file[0]), same_name_in_file[0])]
            issue('warning', 'Dòng chỉ có họ tên trùng một dòng đủ thông tin trong cùng danh sách; dùng chung một hồ sơ.', row)
        if len(same_profiles) > 1:
            issue('error', 'Danh tính khớp nhiều học sinh trong file.', row)
        if same_profiles:
            profile_index, earlier = same_profiles[0]
            for field, value in profile.items():
                previous = earlier['profile'].get(field, '')
                if previous and value and norm(previous) != norm(value):
                    if field == 'name':
                        issue('error', f'Thông tin {field} khác nhau giữa các dòng của cùng thí sinh.', row)
                    else:
                        # Same pupil on two rows (two contests) with a typo: keep the first row's value.
                        issue('warning', f'Hai dòng của cùng thí sinh ghi {PROFILE_FIELD_LABELS.get(field, field)} khác nhau ("{previous}" / "{value}"); giữ theo dòng đầu.', row)
                elif value:
                    earlier['profile'][field] = value
        else:
            # Conflicting identifiers for otherwise identical school pupils must be resolved.
            if any(norm(p['profile']['name']) == norm(profile['name']) and p['profile']['birth_date'] == profile['birth_date'] and norm(p['profile']['class_name']) == norm(profile['class_name']) for p in profiles):
                issue('error', 'Các dòng cùng họ tên/ngày sinh/lớp có giấy tờ định danh mâu thuẫn.', row)
            profile_index = len(profiles)
            profiles.append({'profile': profile, 'candidateId': candidate.pk if candidate else '', 'candidateVersion': candidate.updated_at.isoformat() if candidate else ''})
        contests = registered_contests(raw.get('contests', ''), sessions)
        if not contests:
            issue('error', 'Thiếu cuộc thi đăng ký.', row)
        # The fee is the session's published fee (chốt 01/12/2026). The file's
        # column is only a fallback for a session without one; a broken cell
        # (#REF!, text, empty) never drops the pupil.
        amount = None
        if raw.get('amount'):
            try:
                amount = parse_fee(raw['amount'])
            except InvalidOperation:
                amount = None
        file_fees = {contest: amount for contest in contests}
        if len(contests) > 1 and amount is not None:
            file_fees = split_fee(amount, contests, known_fees) or {contest: None for contest in contests}
        for contest in contests or ['']:
            possible = [s for s in sessions if norm(contest) in {norm(s.pk), norm(s.code), norm(s.name)} or norm(contest).startswith(norm(s.code) + ' ')] if contest else []
            if year:
                possible = [s for s in possible if (session_academic_year(s) or '-'.join(re.findall(r'20\d{2}', s.time)[:2])) == year]
            mapped = session_mapping.get(contest)
            target = next((s for s in possible if s.pk == mapped), None) if mapped else (possible[0] if len(possible) == 1 else None)
            if not target and contest not in routes:
                if len(possible) > 1:
                    # Several sessions share the code (an old season, another
                    # year): a choice for the whole list, never a dropped row.
                    issue('error', f'{contest} khớp {len(possible)} kỳ tổ chức. Chọn năm học hoặc chọn kỳ cho {contest} ở ô bên dưới.')
                else:
                    issue('error', 'Không xác định được duy nhất kỳ tổ chức. Chọn kỳ cho ' + (contest or 'dòng này') + '.', row)
            routes[contest] = {'contest': contest, 'sessionId': target.pk if target else '', 'options': [{'id': s.pk, 'label': f'{s.code} · {s.name} · {s.time}'} for s in possible]}
            system_fee = clean_fee((session_rounds(target) or [{}])[0].get('fee')) if target else None
            entry = {'row': row, 'name': profile['name'], 'contest': contest, 'profileIndex': profile_index, 'sessionId': target.pk if target else '', 'amount': system_fee if system_fee is not None else file_fees.get(contest), 'note': raw.get('generalNote') or raw.get('note', ''), 'subject': raw.get('subject', ''), 'category': raw.get('category', ''), 'examLanguage': raw.get('examLanguage', ''), 'needsDecision': needs_decision, 'resolvedCode': resolved_code, 'changes': profile_changes(candidate, profile) if candidate else [], 'matches': [{'code': c.code, 'name': c.name, 'birthDate': c.birth_date, 'school': c.school, 'reason': a['reason']} for c, a in matches]}
            rows.append(entry)
            if target:
                key = f'{profile_index}:{target.pk}'
                previous = registrations.get(key)
                if previous:
                    if any(previous.get(field) != entry.get(field) for field in ('amount', 'subject', 'category', 'examLanguage', 'note')):
                        issue('error', 'Dòng lặp trong cùng kỳ có thông tin đăng ký khác nhau.', row)
                    else:
                        issue('warning', 'Dòng đăng ký lặp cùng kỳ được tính một lần.', row)
                else:
                    participation = CandidateParticipation.objects.filter(candidate=candidate, session=target).select_related('school_registration').first() if candidate else None
                    entry['participationVersion'] = participation.updated_at.isoformat() if participation else ''
                    individual = bool(participation and not participation.school_registration_id)
                    entry['preserveIndividual'] = individual and has_individual_accounting(participation)
                    entry['inSchoolGroup'] = bool(participation and participation.school_registration_id and participation.school_registration.partner_id == partner.get('id'))
                    if participation:
                        if entry['preserveIndividual']:
                            issue('warning', 'Giữ nguyên lượt đăng ký cá nhân và dữ liệu thanh toán đã có; không tính lại vào khoản thu của trường.', row)
                        elif individual:
                            issue('warning', 'Lượt đăng ký cá nhân chưa có thanh toán được chuyển vào nhóm đối soát của trường.', row)
                        if participation.school_registration_id and participation.school_registration.partner_id != partner.get('id'):
                            issue('error', 'Lượt đăng ký đã thuộc nhóm đối soát của trường khác.', row)
                        prior_fee = (participation.registration_data or {}).get('schoolFee')
                        if participation.school_registration_id and prior_fee is not None:
                            # Imported before: already registered, keep its fee as billed.
                            entry['amount'] = prior_fee
                    registrations[key] = entry
                    if entry['amount'] is None:
                        missing_fee_rows.append(row)
    if missing_fee_rows:
        issue('warning', f'{len(missing_fee_rows)} lượt chưa có lệ phí: kỳ chưa công bố lệ phí và ô lệ phí trong file trống hoặc lỗi. Kế toán nhập số tiền phải thu sau.')
    groups = []
    room_state = []
    batch_sessions = []
    for session_id in sorted({entry['sessionId'] for entry in registrations.values()}):
        session = next(s for s in sessions if s.pk == session_id)
        entries = [entry for entry in registrations.values() if entry['sessionId'] == session_id]
        school_entries = [entry for entry in entries if not entry['preserveIndividual']]
        group = latest_school_group(partner.get('id', ''), session) if partner.get('id') else None
        billing = ExaminationBillingRecord.objects.filter(school_registration=group).first() if group else None
        additions = sum(not e['participationVersion'] for e in entries)
        joining = [e for e in entries if not e['preserveIndividual'] and not e.get('inSchoolGroup')]
        new_request = bool(joining) and billing_processed(billing)
        if new_request:
            issue('warning', f'{session.code}: kế toán đã xử lý yêu cầu đối soát trước của trường; {len(joining)} lượt mới tạo một yêu cầu đối soát mới.')
        first_round = next((r for r in session.rounds if isinstance(r, dict) and r.get('name')), {})
        slots = [s for s in first_round.get('slots', []) if isinstance(s, dict)]
        occurrence = str(slots[0].get('id') or '') if len(slots) == 1 else ''
        # Rooms, exam date, time and mode are never assigned at registration.
        # A group registered later stays blank until Khảo thí places it; copying
        # an earlier group's room (or a round that already took place) is wrong.
        assigned, already_assigned, waiting = 0, 0, 0
        for entry in entries:
            candidate_id = profiles[entry['profileIndex']]['candidateId']
            has_room = bool(candidate_id) and RoundResult.objects.filter(participation__candidate_id=candidate_id, participation__session_id=session_id, round_id=str(first_round.get('id') or '')).exclude(exam_room=None).exists()
            already_assigned += has_room
            waiting += not has_room and not entry['preserveIndividual']
            entry['roomId'] = ''
        entry_round = (session_rounds(session) or [{}])[0]
        days = batch_days(entry_round)
        batch_info = None
        if len(days) >= 2:
            batch_sessions.append((session.code, days))
            if batch and batch <= len(days):
                batch_info = {'number': batch, 'date': days[batch - 1].isoformat(), 'roundId': str(entry_round.get('id') or '')}
                # A pupil re-registering for the next batch keeps one registration
                # in the session; what the list adds is the batch. Count it so a
                # re-import shows "Đợt 2: 5 sẽ thêm" instead of a bare 0.
                day = days[batch - 1]
                in_batch = 0
                for entry in entries:
                    candidate_id = profiles[entry['profileIndex']]['candidateId']
                    participation = CandidateParticipation.objects.filter(candidate_id=candidate_id, session=session).first() if candidate_id else None
                    has_batch = bool(participation) and any(result_batch_day(result, entry_round) == day for result in entry_round_results(participation, entry_round))
                    entry['inBatch'] = has_batch
                    in_batch += has_batch
                batch_info |= {'adding': len(entries) - in_batch, 'existing': in_batch}
            elif batch:
                issue('warning', f'{session.code} chỉ có {len(days)} đợt; các lượt {session.code} chờ Khảo thí xếp đợt.')
        elif batch:
            issue('warning', f'{session.code} không tổ chức nhiều đợt; không xếp đợt.')
        groups.append({'batch': batch_info, 'joining': len(joining), 'newRequest': new_request, 'sessionId': session_id, 'competitionCode': session.code, 'competitionName': session.name, 'label': f'{session.code} · {session.name} · {session.time}', 'registrations': len(entries), 'newCandidates': sum(not profiles[e['profileIndex']]['candidateId'] for e in entries), 'existingCandidates': sum(bool(profiles[e['profileIndex']]['candidateId']) for e in entries), 'newRegistrations': additions, 'existingRegistrations': len(entries) - additions, 'schoolRegistrations': len(school_entries), 'preservedIndividualRegistrations': len(entries) - len(school_entries), 'amount': sum(e['amount'] or 0 for e in school_entries) if all(e['amount'] is not None for e in school_entries) else None, 'assigned': assigned, 'alreadyAssigned': already_assigned, 'waiting': waiting, 'round': first_round, 'occurrenceId': occurrence, 'billingVersion': billing.updated_at.isoformat() if billing else '', 'sessionVersion': session.updated_at.isoformat()})
    plan = {'partner': partner, 'newPartner': new_partner, 'sheet': sheet, 'sheets': sheets, 'rows': rows, 'profiles': profiles, 'registrations': list(registrations.values()), 'routes': list(routes.values()), 'groups': groups, 'issues': issues, 'roomState': room_state, 'fileHash': detail['digest'], 'candidateState': fingerprint([(c.pk, c.updated_at.isoformat()) for c in existing])}
    plan['summary'] = {'rows': len(raw_rows), 'candidates': len(profiles), 'newCandidates': sum(not p['candidateId'] for p in profiles), 'existingCandidates': sum(bool(p['candidateId']) for p in profiles), 'registrations': len(registrations), 'newRegistrations': sum(g['newRegistrations'] for g in groups), 'existingRegistrations': sum(g['existingRegistrations'] for g in groups), 'sessions': len(groups)}
    plan['summary']['preservedIndividualRegistrations'] = sum(g['preservedIndividualRegistrations'] for g in groups)
    plan['summary']['batchAdditions'] = sum((g['batch'] or {}).get('adding', 0) for g in groups)
    most = max((len(days) for _, days in batch_sessions), default=0)
    plan['batchOptions'] = [{'number': number, 'label': f'Đợt {number} · ' + ' · '.join(f'{code} {days[number - 1]:%d/%m/%Y}' for code, days in batch_sessions if len(days) >= number)} for number in range(1, most + 1)]
    return plan


def build_plan(content, options):
    """Plan an import in which a faulty row only drops that row.

    Errors tied to a row (invalid name, ambiguous profile, unknown contest…)
    remove the row and are reported; the other pupils import normally. Only
    file-level errors (school, accounting state) block the import.
    """
    skipped, carried_issues, carried_rows = set(), [], []
    for _ in range(5):
        plan = _build_plan(content, options, frozenset(skipped))
        row_errors = [i for i in plan['issues'] if i['level'] == 'error' and i.get('row')]
        if not row_errors:
            break
        new_rows = {i['row'] for i in row_errors}
        carried_issues += row_errors
        carried_rows += [row | {'skipped': True} for row in plan['rows'] if row['row'] in new_rows]
        skipped |= new_rows
    plan['issues'] = carried_issues + [i for i in plan['issues'] if not (i.get('row') in skipped)]
    plan['rows'] = sorted(plan['rows'] + carried_rows, key=lambda row: row['row'])
    plan['skippedRows'] = sorted(skipped)
    plan['summary']['skippedRows'] = len(skipped)
    plan['canCommit'] = bool(plan['registrations']) and not any(i['level'] == 'error' and not i.get('row') for i in plan['issues'])
    return plan


def commit_plan(plan, request, filename):
    from .views import PARTNER_CONFIG_KEY, append_audit, serialize_candidate, serialize_session, upsert_participation_history
    partner = dict(plan['partner'])
    partners = partner_rows()
    if plan['newPartner']:
        partner['id'] = str(uuid.uuid4())
        partner.setdefault('contests', [])
        partner.setdefault('studentCounts', [])
        partners.append(partner)
        append_audit('partner-' + partner['id'], 'Tạo đối tác từ file đăng ký trường: ' + partner['school'], request)
    group_map = {}
    for item in plan['groups']:
        if item.get('joining'):
            group_map[item['sessionId']] = open_school_group(partner, ExamSession.objects.get(pk=item['sessionId']))
    codes = set(Candidate.objects.values_list('code', flat=True))
    candidates = []
    for item in plan['profiles']:
        profile = item['profile']
        if item['candidateId']:
            candidate = Candidate.objects.get(pk=item['candidateId'])
            candidate.identity = format_identity(candidate.identity)
            candidate.phone = format_phone(candidate.phone)
            for field, value in profile.items():
                # The school's current list wins for every standard value;
                # malformed ones only fill an empty field.
                if school_value_replaces(field, getattr(candidate, field), value):
                    setattr(candidate, field, value)
        else:
            code = next_code(codes)
            codes.add(code)
            candidate = Candidate(id=code, code=code, **profile, sort_key=norm(profile['name']) + '_' + code)
        candidate.updated = timezone.localtime().strftime('%d/%m/%Y %H:%M')
        candidate.save()
        candidates.append(candidate)
    for entry in plan['registrations']:
        candidate = candidates[entry['profileIndex']]
        session = ExamSession.objects.get(pk=entry['sessionId'])
        candidate.session_ids = list(dict.fromkeys([*(candidate.session_ids or []), session.pk]))
        candidate.contests = merge_contest_codes(candidate.contests, session.code)
        candidate.save()
        if entry['preserveIndividual'] or entry.get('inSchoolGroup'):
            # Imported before into this school's request: it stays there as billed.
            continue
        group = group_map[entry['sessionId']]
        participation = CandidateParticipation.objects.filter(candidate=candidate, session=session).first()
        if not participation:
            # Attach the school before the creation signal can generate individual accounting alerts.
            participation = CandidateParticipation.objects.create(candidate=candidate, session=session, school_registration=group)
        participation.school_registration = group
        # An empty individual bill would count this registration twice.
        ExaminationBillingRecord.objects.filter(participation=participation).delete()
        participation.registration_data = dict(participation.registration_data or {}) | {'schoolFee': entry['amount'], 'schoolPartnerId': partner['id']}
        participation.save()
        registration = {'registrationMethod': 'Trường học', 'registrationUnit': partner['school'], 'generalNote': entry['note'], 'subject': entry['subject'], 'category': entry['category'], 'examLanguage': entry['examLanguage']}
        participation = upsert_participation_history(candidate, session.pk, [], f'Excel trường: {filename}', registration, 'fill-empty')
    batch_added = Counter()
    for entry in plan['registrations']:
        batch = next(g for g in plan['groups'] if g['sessionId'] == entry['sessionId']).get('batch')
        if not batch:
            continue
        session = ExamSession.objects.get(pk=entry['sessionId'])
        round_config = next((r for r in session_rounds(session) if str(r.get('id') or '') == batch['roundId']), None)
        participation = CandidateParticipation.objects.filter(candidate=candidates[entry['profileIndex']], session=session).first()
        if round_config is None or participation is None:
            continue
        try:
            with transaction.atomic():
                # Same as "Thêm đợt": a pupil already in this batch is left as is.
                if add_batch(participation, round_config, date.fromisoformat(batch['date'])):
                    batch_added[entry['sessionId']] += 1
        except IntegrityError:
            plan['issues'].append({'level': 'warning', 'message': 'Không xếp được đợt do dữ liệu đợt thi bị trùng; mở hồ sơ để kiểm tra.', 'row': entry['row']})
    for item in plan['groups']:
        item['batchAdded'] = batch_added[item['sessionId']]
    for session_id, group in group_map.items():
        fees = [(p.registration_data or {}).get('schoolFee') for p in group.participations.all()]
        billing, created = ExaminationBillingRecord.objects.get_or_create(school_registration=group)
        amount = sum(fees) if fees and all(fee is not None for fee in fees) else None
        if created or billing.amount != amount:
            # An open request: its total follows its pupils until accounting acts.
            billing.amount = amount
            billing.seen_by_accountant = False
            billing.save()
            from authentication.notifications import notify_workspace
            transaction.on_commit(lambda group=group: notify_workspace(
                event_key=f'examination:school-registration:{group.pk}:{group.participations.count()}',
                title='Trường đăng ký cần đối soát', message=f'{group.school} · {group.session.code} · {group.participations.count()} học sinh',
                category='examination', action_url='/finance-report/examination-billing', target_modules=['finance-report'],
            ))
        partner['contests'] = list(dict.fromkeys([*partner.get('contests', []), group.session.code]))
        counts = [c for c in partner.get('studentCounts', []) if c.get('session') != session_id]
        partner['studentCounts'] = [*counts, {'session': session_id, 'count': school_student_count(partner['id'], session_id)}]
    for report in plan['groups']:
        append_audit('session-' + report['sessionId'], f'Báo cáo nhập Excel {filename} · trường {partner["school"]}: {report["registrations"]} học sinh đăng ký {report["competitionCode"]}; {report["newCandidates"]} hồ sơ mới, {report["existingCandidates"]} hồ sơ đã có; {report["newRegistrations"]} lượt đăng ký bổ sung, {report["existingRegistrations"]} lượt đã thuộc kỳ. Giữ nguyên {report["preservedIndividualRegistrations"]} lượt cá nhân; {report["schoolRegistrations"]} lượt đối soát theo trường. Phân phòng: {report["assigned"]} bổ sung, {report["alreadyAssigned"]} đã phân, {report["waiting"]} chờ.' + (f' Xếp đợt {report["batch"]["number"]} ({date.fromisoformat(report["batch"]["date"]):%d/%m/%Y}): {report["batchAdded"]} lượt mới, {report["registrations"] - report["batchAdded"]} lượt đã có đợt này.' if report.get('batch') else ''), request, system=True)
    config, _ = SystemConfig.objects.get_or_create(key=PARTNER_CONFIG_KEY)
    config.data = dict(config.data or {}) | {'partners': [partner if p['id'] == partner['id'] else p for p in partners]}
    config.save(update_fields=['data'])
    from .partner_contact_sync import launch_partner_contact_sync
    transaction.on_commit(launch_partner_contact_sync, robust=True)
    sync_session_candidate_totals()
    report = [{key: group[key] for key in ('sessionId', 'competitionCode', 'competitionName', 'label', 'registrations', 'newCandidates', 'existingCandidates', 'newRegistrations', 'existingRegistrations', 'schoolRegistrations', 'preservedIndividualRegistrations', 'amount', 'assigned', 'alreadyAssigned', 'waiting', 'batch', 'batchAdded')} for group in plan['groups']]
    return {'items': [serialize_candidate(c) for c in candidates], 'partners': config.data['partners'], 'sessions': [serialize_session(s) for s in ExamSession.objects.filter(pk__in=[g['sessionId'] for g in plan['groups']])], 'summary': plan['summary'], 'report': report, 'issues': plan['issues']}


@api_view(['POST'])
@parser_classes([MultiPartParser])
@permission_classes([IsAuthenticated])
def school_import(request):
    upload = request.FILES.get('file')
    if not upload or not upload.name.lower().endswith('.xlsx'):
        return Response({'error': 'Chọn file .xlsx theo mẫu trường học.'}, status=400)
    try:
        options = json.loads(request.data.get('options', '{}'))
        if not isinstance(options, dict):
            raise ValueError('Tùy chọn nhập không hợp lệ.')
        content = upload.read(10 * 1024 * 1024 + 1)
    except ValueError as exc:
        return Response({'error': str(exc)}, status=400)
    return run_school_import(lambda: content, options, request, upload.name)


def run_school_import(load_content, options, request, filename):
    """Preview or commit one school list; shared by the Excel upload and the Sheet tab import.

    ``load_content`` returns the workbook bytes. It is called once per action, so
    a source that can change (a Google Sheet) is read again for the commit.
    """
    try:
        action = str(options.get('action') or 'preview')
        if action not in {'preview', 'commit'}:
            raise ValueError('Thao tác nhập không hợp lệ.')
        if action == 'preview':
            plan = build_plan(load_content(), options)
            plan['previewToken'] = signing.dumps(fingerprint(plan), salt='school-import')
            return Response(plan)
        content = load_content()
        with transaction.atomic():
            # Serialize concurrent imports and room allocation against the same source records.
            list(SystemConfig.objects.select_for_update().filter(key='examination_partners'))
            list(ExamSession.objects.select_for_update().all())
            list(Candidate.objects.select_for_update().all())
            list(CandidateParticipation.objects.select_for_update().all())
            list(ExamRoom.objects.select_for_update().all())
            list(ExaminationBillingRecord.objects.select_for_update().all())
            plan = build_plan(content, options)
            try:
                expected = signing.loads(options.get('previewToken', ''), salt='school-import', max_age=1800)
            except signing.BadSignature:
                return Response({'error': 'Bản xem trước hết hạn hoặc không hợp lệ. Hãy kiểm tra lại file.'}, status=409)
            if expected != fingerprint(plan):
                return Response({'error': 'Dữ liệu đã thay đổi. Hãy xem trước lại để xác nhận đúng các lượt đăng ký.'}, status=409)
            if not plan['canCommit']:
                return Response({'error': 'Cần xử lý các lỗi trong popup trước khi nhập.', 'issues': plan['issues']}, status=400)
            result = commit_plan(plan, request, filename() if callable(filename) else filename)
        return Response(result, status=201)
    except (ValueError, InvalidOperation, ValidationError) as exc:
        return Response({'error': str(exc)}, status=400)
