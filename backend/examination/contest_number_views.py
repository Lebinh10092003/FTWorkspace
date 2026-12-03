"""Xem trước và cấp SBD FermatTech cho một năm học."""
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from authentication.permissions import IsManagerOrAdmin
from .contest_number import apply_numbers, is_ft_session, plan_numbers
from .models import ExamSession
from .sheet_publication import session_academic_year


def _year(request):
    session = ExamSession.objects.filter(pk=str(request.query_params.get('sessionId') or request.data.get('sessionId') or '')).first()
    if not session or not is_ft_session(session):
        raise ValueError('Chỉ cấp SBD cho kỳ của cuộc thi do FermatTech sáng lập.')
    year = session_academic_year(session)
    if not year:
        raise ValueError('Kỳ chưa có lịch vòng thi nên chưa xác định được năm học.')
    return session, year


def _summary(plan):
    return {key: plan[key] for key in ('academicYear', 'sessions', 'existing', 'roundsToFill', 'nextSequence')} | {
        'adopt': len(plan['adopt']), 'assign': plan['assign'][:200], 'assignCount': len(plan['assign']),
        'missing': plan['missing'], 'conflicts': plan['conflicts'], 'filled': plan.get('filled', 0)}


@api_view(['GET', 'POST'])
@permission_classes([IsManagerOrAdmin])
def contest_numbers(request):
    try:
        session, year = _year(request)
    except ValueError as exc:
        return Response({'error': str(exc)}, status=400)
    if request.method == 'GET':
        return Response(_summary(plan_numbers(year)))
    from .views import append_audit
    result = apply_numbers(year)
    count = len(result['adopt']) + len(result['assign'])
    if count or result['filled']:
        append_audit(f'session-{session.pk}', f'Cấp SBD năm học {year}: giữ {len(result["adopt"])} SBD đã có trên Sheet, cấp mới {len(result["assign"])}; điền SBD vào {result["filled"]} ô vòng thi.', request)
    return Response(_summary(result))
