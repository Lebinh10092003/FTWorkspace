
"""Public corrections tied to a successful lookup, reviewed in Khảo thí."""
import uuid

from django.core import signing
from django.db import transaction
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from authentication.notifications import notify_workspace
from authentication.permissions import IsAdmin, IsAuthenticated, request_role

from .candidate_lookup import _date, _digits, _limited
from .lookup_settings import mode_enabled
from .models import Candidate, CandidateLookupCorrection, CandidateParticipation
from .school_import import standard_value
from .sync import clean_txt, format_person_name, parse_dob, valid_candidate_name

TOKEN_SALT = 'examination.lookup.corrections'
FIELDS = {
    'name': 'Họ và tên',
    'birth_date': 'Ngày sinh',
    'school': 'Trường',
    'class_name': 'Lớp',
    'phone': 'Số điện thoại',
    'email': 'Email',
    'other': 'Ca thi, phòng thi hoặc thông tin khác',
}


def correction_token(participation):
    return signing.dumps(str(participation.pk), salt=TOKEN_SALT)


def _proposed_value(field, raw):
    if not isinstance(raw, str):
        return ''
    if field == 'other':
        return raw.strip() if 5 <= len(raw.strip()) <= 1200 else ''
    value = clean_txt(raw)
    if not value or len(value) > (100 if field == 'class_name' else 255):
        return ''
    if field == 'name':
        return format_person_name(value) if valid_candidate_name(value) else ''
    if field == 'birth_date':
        value = parse_dob(value) or ''
        return value if standard_value(field, value) else ''
    return value if standard_value(field, value) else ''


def _matches(field, current, proposed):
    """Hồ sơ đã mang đúng thông tin đề nghị, bất kể cách viết ngày, SĐT hay email."""
    current, proposed = clean_txt(current), clean_txt(proposed)
    if field == 'birth_date':
        current, proposed = parse_dob(current) or current, parse_dob(proposed) or proposed
    elif field == 'phone':
        current, proposed = _digits(current), _digits(proposed)
    elif field == 'email':
        current, proposed = current.lower(), proposed.lower()
    return current == proposed


def _shown(field, value):
    return _date(value) if field == 'birth_date' else str(value or '')


def _close_fulfilled():
    """Yêu cầu chờ duyệt mà hồ sơ đã được sửa đúng như đề nghị thì tự đóng (chốt 13/12/2026)."""
    from .views import append_audit
    states = CandidateLookupCorrection.State
    pending = CandidateLookupCorrection.objects.filter(state=states.PENDING).exclude(field='other')
    for item in pending.select_related('participation__candidate'):
        candidate = item.participation.candidate
        if not _matches(item.field, getattr(candidate, item.field), item.proposed_value):
            continue
        # Lọc lại theo trạng thái để hai người mở trang cùng lúc không ghi nhật ký hai lần.
        with transaction.atomic():
            if CandidateLookupCorrection.objects.filter(pk=item.pk, state=states.PENDING).update(
                    state=states.APPROVED, reviewed_at=timezone.now()):
                append_audit(f'candidate-{candidate.code}',
                             f'Tự đóng yêu cầu chỉnh sửa {FIELDS[item.field]}: hồ sơ đã đúng như đề nghị.', system=True)


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def submit_correction(request):
    limited = _limited(request)
    if limited:
        return limited
    data = request.data if isinstance(request.data, dict) else {}
    try:
        token = str(data.get('token') or '')[:512]
        participation_id = uuid.UUID(signing.loads(token, salt=TOKEN_SALT, max_age=3600))
    except (signing.BadSignature, ValueError, TypeError, AttributeError):
        return Response({'error': 'Phiên tra cứu đã hết hạn. Vui lòng tra cứu lại.'}, status=403)
    participation = CandidateParticipation.objects.select_related('candidate', 'session').filter(pk=participation_id).first()
    if not participation or not mode_enabled(participation.session_id, 'info'):
        return Response({'error': 'Vui lòng tra cứu lại thông tin thí sinh.'}, status=403)
    field = str(data.get('field') or '')
    value = _proposed_value(field, data.get('value')) if field in FIELDS else ''
    if not value:
        return Response({'error': 'Vui lòng nhập thông tin đề nghị phù hợp với mục đã chọn.'}, status=400)
    current = str(getattr(participation.candidate, field, '') or '')
    if field != 'other' and _matches(field, current, value):
        return Response({'error': 'Thông tin đề nghị trùng với hồ sơ hiện tại.'}, status=400)
    item, created = CandidateLookupCorrection.objects.get_or_create(
        participation=participation, field=field, state=CandidateLookupCorrection.State.PENDING,
        defaults={'proposed_value': value, 'previous_value': current},
    )
    if not created and item.proposed_value != value:
        return Response({'error': 'Mục này đang có một yêu cầu chờ duyệt.'}, status=409)
    if created:
        notify_workspace(
            event_key=f'examination:lookup-correction:{item.pk}',
            title='Yêu cầu chỉnh sửa thông tin dự thi',
            message=f'Có đề nghị mới trong Khảo thí. Mã yêu cầu {str(item.pk)[:8]}.',
            category='examination', action_url='/examination/lookup', target_modules=['examination'],
        )
    return Response({'state': item.state}, status=201 if created else 200)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def correction_queue(request):
    _close_fulfilled()
    pending = CandidateLookupCorrection.objects.filter(state=CandidateLookupCorrection.State.PENDING)
    rows = pending.select_related('participation__candidate', 'participation__session')[:100]
    return Response({'canReview': request_role(request) == 'ADMIN', 'pending': pending.count(), 'requests': [
        {'id': str(row.pk), 'code': row.participation.candidate.code, 'name': row.participation.candidate.name,
         'competition': row.participation.session.code, 'session': row.participation.session.name,
         'label': FIELDS[row.field], 'manual': row.field == 'other',
         'previousValue': _shown(row.field, row.previous_value),
         'currentValue': '' if row.field == 'other' else _shown(row.field, getattr(row.participation.candidate, row.field)),
         'proposedValue': _shown(row.field, row.proposed_value),
         'createdAt': timezone.localtime(row.created_at).strftime('%d/%m/%Y %H:%M')}
        for row in rows
    ]})


@api_view(['POST'])
@permission_classes([IsAdmin])
def review_correction(request, pk):
    action = (request.data or {}).get('action') if isinstance(request.data, dict) else None
    if action not in ('approve', 'reject'):
        return Response({'error': 'Vui lòng chọn duyệt hoặc từ chối yêu cầu.'}, status=400)
    states = CandidateLookupCorrection.State
    with transaction.atomic():
        item = CandidateLookupCorrection.objects.select_for_update().select_related('participation').filter(pk=pk).first()
        if not item:
            return Response({'error': 'Không tìm thấy yêu cầu.'}, status=404)
        if item.state != states.PENDING:
            return Response({'error': 'Yêu cầu đã được xử lý. Vui lòng tải lại danh sách.'}, status=409)
        candidate = Candidate.objects.select_for_update().get(pk=item.participation.candidate_id)
        approve = action == 'approve'
        # Hồ sơ đã đổi sau khi nhận yêu cầu vẫn duyệt được: đúng đề nghị thì chỉ đóng, khác thì ghi theo đề nghị.
        if approve and item.field != 'other' and not _matches(item.field, getattr(candidate, item.field), item.proposed_value):
            setattr(candidate, item.field, item.proposed_value)
            candidate.updated = timezone.localtime().strftime('%d/%m/%Y %H:%M')
            candidate.save(update_fields=[item.field, 'grade', 'updated', 'updated_at'])
        item.state = states.APPROVED if approve else states.REJECTED
        item.reviewed_by = request.user.email
        item.reviewed_at = timezone.now()
        item.save(update_fields=['state', 'reviewed_by', 'reviewed_at'])
        from .views import append_audit
        label = 'Duyệt' if approve else 'Từ chối'
        message = f'{label} yêu cầu chỉnh sửa {FIELDS[item.field]} từ trang tra cứu.'
        append_audit(f'candidate-{candidate.code}', message, request)
    return Response({'state': item.state})

