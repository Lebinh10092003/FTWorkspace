"""Đổi họ tên thí sinh từ Sheet chờ người xác nhận trên web (chốt 04/12/2026).

Sheet → web cập nhật mọi thông tin tự động, trừ họ tên của hồ sơ đã có mã FT:
dán nhầm dòng của học sinh khác hoặc một ký tự lạc vào ô họ tên không được đổi
tên hồ sơ. Dòng đó được giữ lại thành một yêu cầu xác nhận; web hiện cảnh báo
"Thí sinh … vừa bị đổi tên trong Sheet thành …". Xác nhận thì hồ sơ nhận thông
tin của dòng Sheet; không xác nhận thì web ghi lại tên cũ ra Sheet.
"""
from django.db import transaction
from django.utils import timezone
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from authentication.permissions import IsManagerOrAdmin

from .models import Candidate, CandidateParticipation, SessionSheetOutbox, SheetNameChange

PROFILE_FIELDS = ('name', 'birth_date', 'identity', 'email', 'phone', 'parent', 'school', 'class_name', 'grade',
                  'city', 'ward', 'nationality', 'address')


def sheet_profile(item):
    return {field: str(item.get(field) or '').strip() for field in PROFILE_FIELDS}


def pending_name_changes(session_id):
    """{candidate_id: SheetNameChange} still waiting in this session."""
    return {change.candidate_id: change for change in SheetNameChange.objects.filter(session_id=str(session_id or ''), status='pending')}


def hold_name_change(candidate, item, session_id, source_url, sheet_tab, sheet_row):
    """Keep (or refresh) the pending confirmation for a Sheet row that renames ``candidate``."""
    SheetNameChange.objects.update_or_create(
        candidate=candidate, session_id=str(session_id or ''), status='pending',
        defaults={'old_name': candidate.name, 'new_name': str(item.get('name') or '').strip(),
                  'sheet_profile': sheet_profile(item), 'sheet_tab': sheet_tab or '', 'source_url': source_url or '',
                  'sheet_row': sheet_row or None},
    )


def withdraw_name_change(change):
    """The Sheet shows the web name again (fixed by hand): nothing left to confirm."""
    SheetNameChange.objects.filter(pk=change.pk, status='pending').update(status='withdrawn', resolved_at=timezone.now())


def web_is_ahead(candidate_id, session_id):
    """A web edit (or a rejected rename) is still on its way to this session's Sheet."""
    return SessionSheetOutbox.objects.filter(candidate_id=str(candidate_id), session_id=str(session_id)).exists()


def serialize_change(change, include_candidate=True):
    from .views import serialize_candidate
    data = {
        'id': change.pk, 'status': change.status, 'sessionId': change.session_id, 'sheetTab': change.sheet_tab,
        'sheetRow': change.sheet_row, 'oldName': change.old_name, 'newName': change.new_name,
        'sheetProfile': change.sheet_profile, 'createdAt': change.created_at.isoformat(),
    }
    if include_candidate:
        data['candidate'] = serialize_candidate(change.candidate, include_private=True)
    return data


def apply_sheet_profile(change):
    """Confirmed: the pupil takes the Sheet row's details (a blank Sheet cell never erases the web)."""
    from .sync import format_identity, format_person_name, normalize_grade, session_is_past, should_replace_birth_date
    candidate = change.candidate
    profile = change.sheet_profile or {}
    past = session_is_past(change.session_id)
    candidate.name = format_person_name(profile.get('name')) or candidate.name
    for field in PROFILE_FIELDS[1:]:
        value = str(profile.get(field) or '').strip()
        if not value or (past and getattr(candidate, field)):
            # A past season's tab only fills empty profile fields.
            continue
        if field == 'birth_date' and not should_replace_birth_date(candidate.birth_date, value):
            continue
        if field == 'identity':
            value = format_identity(value)
        if field == 'parent':
            value = format_person_name(value)
        setattr(candidate, field, value)
    candidate.grade = normalize_grade(candidate.grade, candidate.class_name)
    candidate.updated = timezone.localtime().strftime('%d/%m/%Y %H:%M')
    candidate.sort_key = f"{candidate.name.lower()}_{candidate.identity or candidate.id}"
    candidate.save()


@api_view(['GET'])
@permission_classes([IsManagerOrAdmin])
def sheet_name_changes(request):
    changes = SheetNameChange.objects.filter(status='pending').select_related('candidate').order_by('created_at')
    return Response({'items': [serialize_change(change) for change in changes]})


@api_view(['POST'])
@permission_classes([IsManagerOrAdmin])
def resolve_sheet_name_change(request, pk):
    from .views import append_audit, serialize_candidate
    from .session_sheet_queue import enqueue_session_candidate
    action = str((request.data or {}).get('action') or '')
    if action not in {'confirm', 'reject'}:
        return Response({'error': 'Chọn xác nhận hoặc không xác nhận.'}, status=400)
    with transaction.atomic():
        change = SheetNameChange.objects.select_for_update().select_related('candidate').filter(pk=pk).first()
        if not change:
            return Response({'error': 'Không tìm thấy yêu cầu đổi tên.'}, status=404)
        if change.status != 'pending':
            return Response({'error': 'Yêu cầu này đã được xử lý.', 'change': serialize_change(change)}, status=409)
        candidate = change.candidate
        where = f'tab {change.sheet_tab}' + (f', dòng {change.sheet_row}' if change.sheet_row else '')
        if action == 'confirm':
            apply_sheet_profile(change)
            note = f'Xác nhận đổi họ tên từ Sheet ({where}): "{change.old_name}" thành "{candidate.name}".'
        else:
            # The web keeps its name and writes it back over the Sheet row (and every other tab of the pupil).
            sessions = set(CandidateParticipation.objects.filter(candidate=candidate).values_list('session_id', flat=True))
            sessions |= set(candidate.session_ids or [])
            sessions.add(change.session_id)
            for session_id in filter(None, sessions):
                enqueue_session_candidate(candidate.pk, session_id)
            note = f'Không xác nhận đổi họ tên từ Sheet ({where}) thành "{change.new_name}"; giữ "{candidate.name}" và ghi lại ra Sheet.'
        change.status = 'confirmed' if action == 'confirm' else 'rejected'
        change.resolved_at = timezone.now()
        change.resolved_by = str(getattr(request, 'user_email', '') or getattr(getattr(request, 'user', None), 'email', '') or '')
        change.save(update_fields=['status', 'resolved_at', 'resolved_by', 'updated_at'])
        append_audit(f'candidate-{candidate.code}', note, request)
        if change.session_id:
            append_audit(f'session-{change.session_id}', f'{candidate.code}: {note}', request)
    candidate.refresh_from_db()
    return Response({'change': serialize_change(change, include_candidate=False), 'candidate': serialize_candidate(candidate, include_private=True)})
