"""Gộp hai hồ sơ của cùng một học sinh (chủ dự án chốt 04/12/2026).

Hồ sơ giữ lại là mã đang dùng trong năm học hiện tại (mã trên tab FIMO/FIEO/
SIAIO và trong mail SBD đã gửi). Hồ sơ bị gộp chuyển hết lượt dự thi, kết quả,
SBD, lognote sang mã giữ lại rồi bị xóa. Thông tin lấy theo giá trị hợp lý hơn:
CCCD đúng cấu trúc và khớp năm sinh, email/SĐT đúng mẫu, ngày sinh đầy đủ,
trường/lớp của năm học hiện tại; ô trống thì bù từ hồ sơ kia.

Mã bị gộp được ghi nhớ (``merged_code_aliases``): Sheet của kỳ cũ còn dòng mang
mã đó thì Sheet → web hiểu là mã giữ lại, không tạo lại hồ sơ trùng.
"""
import re

from django.db import transaction
from django.utils import timezone

from authentication.models import SystemConfig

from .models import (Candidate, CandidateParticipation, ContestNumber, ExamInvigilationAudit, ExaminationBillingRecord,
                     FormRegistrationLink, LogNote, PublicExamRegistration, RoundResult, SessionSheetOutbox, SheetNameChange)

MERGED_CODES_KEY = 'examination-merged-candidate-codes'

# Mã tỉnh/thành phố của CCCD 12 số (3 số đầu).
CCCD_PROVINCES = {
    '001', '002', '004', '006', '008', '010', '011', '012', '014', '015', '017', '019', '020', '022', '024', '025', '026',
    '027', '030', '031', '033', '034', '035', '036', '037', '038', '040', '042', '044', '045', '046', '048', '049', '051',
    '052', '054', '056', '058', '060', '062', '064', '066', '067', '068', '070', '072', '074', '075', '077', '079', '080',
    '082', '083', '084', '086', '087', '089', '091', '092', '093', '094', '095', '096',
}


def plausible_identity(identity, birth_date=''):
    """A CCCD that can belong to this pupil: known province code, and century/year digits matching the birth year.

    "000150480600" (no province 000) or a parent's "001183…" on a pupil born in
    2015 are not the pupil's CCCD. Passports and other formats are kept as given.
    """
    digits = re.sub(r'\D', '', str(identity or ''))
    if not digits:
        return False
    if len(digits) != 12:
        return len(re.sub(r'\s', '', str(identity))) >= 6
    if digits[:3] not in CCCD_PROVINCES:
        return False
    year = str(birth_date or '')[:4]
    if not year.isdigit():
        return True
    century = {'0': '19', '1': '19', '2': '20', '3': '20', '4': '21', '5': '21'}.get(digits[3])
    return century is not None and century + digits[4:6] == year


def _valid_email(value):
    return bool(re.fullmatch(r'[^@\s,;]+@[^@\s,;]+\.[A-Za-z]{2,}', str(value or '').strip()))


def _valid_phone(value):
    return bool(re.fullmatch(r'0\d{9}', re.sub(r'[\s.]', '', str(value or ''))))


def _has_accents(value):
    return any(ord(char) > 127 for char in str(value or ''))


def merged_profile(keep, drop):
    """{field: value} for the kept profile: the more plausible value of the two, the kept (current) one first."""
    def first(*values, valid=lambda value: bool(str(value or '').strip())):
        return next((value for value in values if valid(value)), next((value for value in values if str(value or '').strip()), ''))

    birth_date = first(keep.birth_date, drop.birth_date, valid=lambda value: bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}', str(value or ''))))
    profile = {
        'name': drop.name if _has_accents(drop.name) and not _has_accents(keep.name) else keep.name,
        'birth_date': birth_date,
        'identity': first(keep.identity, drop.identity, valid=lambda value: plausible_identity(value, birth_date)),
        'email': first(keep.email, drop.email, valid=_valid_email),
        'phone': first(keep.phone, drop.phone, valid=_valid_phone),
    }
    # School, class and grade travel together from this year's profile: last year's class
    # ("5B") never lands next to this year's school.
    source = keep if str(keep.school or '').strip() else drop
    for field in ('school', 'class_name', 'grade'):
        profile[field] = getattr(source, field) or ''
    for field in ('city', 'ward', 'address', 'nationality', 'parent', 'achievement', 'highest_round'):
        profile[field] = first(getattr(keep, field), getattr(drop, field))
    return profile


def merged_code_aliases():
    config = SystemConfig.objects.filter(key=MERGED_CODES_KEY).first()
    return {str(old).upper(): str(new).upper() for old, new in ((config.data or {}).get('aliases') or {}).items()} if config else {}


def _remember_alias(drop_code, keep_code):
    config, _ = SystemConfig.objects.get_or_create(key=MERGED_CODES_KEY, defaults={'data': {}})
    aliases = dict((config.data or {}).get('aliases') or {})
    # A code merged earlier into the dropped one now points to the kept one too.
    aliases = {old: (keep_code if new == drop_code else new) for old, new in aliases.items()}
    aliases[drop_code] = keep_code
    config.data = dict(config.data or {}, aliases=aliases)
    config.save(update_fields=['data'])


def _round_key(result):
    return (result.round_id or result.round_name or '', result.occurrence_id or '', str(result.exam_date or '')[:10])


@transaction.atomic
def merge_candidates(keep_code, drop_code, note=''):
    """Merge ``drop_code`` into ``keep_code``; returns a summary list of what moved."""
    from .contest_number import fill_rounds
    from .transfer import refresh_school_group
    keep = Candidate.objects.select_for_update().get(code=keep_code)
    drop = Candidate.objects.select_for_update().get(code=drop_code)
    summary = []
    before = {field: getattr(keep, field) for field in ('name', 'birth_date', 'identity', 'email', 'phone', 'school', 'class_name')}

    groups = set()
    moved_sessions = []
    for participation in CandidateParticipation.objects.filter(candidate=drop).select_related('session'):
        kept = CandidateParticipation.objects.filter(candidate=keep, session=participation.session).first()
        if kept is None:
            # .update() keeps the participation (results, fee, school group) as it is, without Sheet signals.
            CandidateParticipation.objects.filter(pk=participation.pk).update(candidate=keep)
            moved_sessions.append(participation.session_id)
            summary.append(f'chuyển lượt {participation.session.code} ({participation.session.time})')
            continue
        # Both profiles in the same session: one registration remains.
        existing = {_round_key(result) for result in kept.round_results.all()}
        moved = [result.pk for result in participation.round_results.all() if _round_key(result) not in existing]
        if moved:
            RoundResult.objects.filter(pk__in=moved).update(participation=kept)
        billing = ExaminationBillingRecord.objects.filter(participation=participation).first()
        if billing and not ExaminationBillingRecord.objects.filter(participation=kept).exists() and (
                billing.transfer_status != 'pending' or billing.invoice_status != 'pending' or billing.transfer_reference):
            ExaminationBillingRecord.objects.filter(pk=billing.pk).update(participation=kept)
            summary.append(f'chuyển khoản lệ phí đã xử lý của lượt {participation.session.code}')
        if participation.school_registration_id:
            groups.add(participation.school_registration)
            from .school_import import has_individual_accounting
            if not kept.school_registration_id and not has_individual_accounting(kept):
                # The school listed this pupil: an unpaid individual registration joins
                # the school group so the school's total stays whole (chốt 01/12/2026).
                CandidateParticipation.objects.filter(pk=kept.pk).update(
                    school_registration=participation.school_registration,
                    registration_method=participation.registration_method or kept.registration_method,
                    registration_unit=participation.registration_unit or kept.registration_unit)
                summary.append(f'lượt {participation.session.code} vào nhóm trường {participation.school_registration.school}')
        participation.delete()  # Signals queue the removal of the dropped code's row from this session's tab.
        summary.append(f'bỏ lượt trùng {participation.session.code} ({participation.session.time})')

    year_numbers = {number.academic_year for number in ContestNumber.objects.filter(candidate=keep)}
    for number in ContestNumber.objects.filter(candidate=drop):
        if number.academic_year in year_numbers:
            summary.append(f'bỏ SBD trùng {number.sbd} (giữ SBD của {keep.code})')
            number.delete()
        else:
            ContestNumber.objects.filter(pk=number.pk).update(candidate=keep)
    FormRegistrationLink.objects.filter(candidate=drop).update(candidate=keep)
    PublicExamRegistration.objects.filter(candidate=drop).update(candidate=keep)
    SheetNameChange.objects.filter(candidate=drop).delete()
    ExamInvigilationAudit.objects.filter(candidate_code=drop.code).update(candidate_code=keep.code)
    LogNote.objects.filter(entity_key=f'candidate-{drop.code}').update(entity_key=f'candidate-{keep.code}')

    profile = merged_profile(keep, drop)
    for field, value in profile.items():
        setattr(keep, field, value)
    from .sync import merge_contest_codes
    keep.contests = merge_contest_codes(keep.contests, drop.contests)
    keep.session_ids = sorted(set(keep.session_ids or []) | set(drop.session_ids or []) |
                              set(CandidateParticipation.objects.filter(candidate=keep).values_list('session_id', flat=True)))
    keep.updated = timezone.localtime().strftime('%d/%m/%Y %H:%M')
    keep.sort_key = f"{keep.name.lower()}_{keep.identity or keep.id}"
    Candidate.objects.filter(pk=keep.pk).update(**{field: getattr(keep, field) for field in (
        *profile, 'contests', 'session_ids', 'updated', 'sort_key')}, updated_at=timezone.now())

    SessionSheetOutbox.objects.filter(candidate_id=drop.pk).exclude(
        session_id__in=CandidateParticipation.objects.filter(candidate=keep).values('session_id')).delete()
    drop.delete()
    for group in groups:
        refresh_school_group(group)
    _remember_alias(drop.code.upper(), keep.code.upper())
    for number in ContestNumber.objects.filter(candidate=keep):
        fill_rounds(keep.pk, number.academic_year, number.sbd)
    from .session_sheet_queue import enqueue_session_candidate
    from .sync import session_is_past
    for session_id in CandidateParticipation.objects.filter(candidate=keep).values_list('session_id', flat=True):
        if not session_is_past(session_id):
            # Past seasons' tabs keep their rows (and the old code, read through the alias).
            enqueue_session_candidate(keep.pk, session_id)
            if session_id in moved_sessions:
                # This season's tab swaps the old code's row for the kept code.
                enqueue_session_candidate(drop.pk, session_id)

    changed = [f'{field}: "{before[field] or "trống"}" → "{getattr(keep, field) or "trống"}"' for field in before if before[field] != getattr(keep, field)]
    text = (f'Gộp hồ sơ {drop.code} vào {keep.code}' + (f' ({note})' if note else '') + ': ' + '; '.join(summary or ['không có lượt cần chuyển'])
            + ('. Thông tin: ' + '; '.join(changed) if changed else '') + '.')
    LogNote.objects.create(key=f'candidate-{keep.code}:merge:{drop.code}', entity_key=f'candidate-{keep.code}', content=text,
                           updated_by='Hệ thống FT Workspace', system=True)
    return text
