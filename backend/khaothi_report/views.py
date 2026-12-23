"""Trang Khảo thí → Báo cáo số liệu. Ai có mô-đun Khảo thí thì xem được; tiền lệ phí chỉ người xem được báo cáo tài chính."""

from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from authentication.permissions import IsAdmin, IsAuthenticated, IsManagerOrAdmin, request_role
from digital_training.views import _finance_permissions

from . import feed, report
from .models import KhaothiFeed, KhaothiSeason


def _state(request):
    state = KhaothiFeed.load()
    role = request_role(request)
    return state, {
        'connected': bool(state.key_encrypted),
        'keyHint': state.key_hint,
        'updatedAt': state.last_success_at,
        'error': state.last_error,
        'canConnect': role == 'ADMIN',
        'canRefresh': role in ('ADMIN', 'MANAGER') and bool(state.key_encrypted),
        'canViewFees': _finance_permissions(request)[0],
    }


def _overview(request):
    state, payload = _state(request)
    competitions = {row['id']: row for row in state.catalog.get('competitions', [])}
    seasons = []
    for season_id, summary in KhaothiSeason.objects.values_list('season_id', 'summary'):
        info = summary.pop('season')
        if not payload['canViewFees']:
            summary.pop('fees')
        competition = competitions.get(info['competition_id'], {})
        seasons.append({
            'id': season_id,
            'code': info['code'],
            'name': info['name'],
            'competition': competition.get('code', ''),
            'competitionName': competition.get('name', ''),
            'year': info['academic_year'],
            'status': info['status_label'],
            **summary,
        })
    seasons.sort(key=lambda row: (row['competition'], row['code']))
    seasons.sort(key=lambda row: row['year'], reverse=True)
    return {**payload, 'seasons': seasons}


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def overview(request):
    return Response(_overview(request))


def _number(request, name):
    value = request.query_params.get(name, '')
    return int(value) if value.isdecimal() and len(value) < 16 else None


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def season(request, season_id):
    row = KhaothiSeason.objects.filter(season_id=season_id).first()
    if row is None:
        return Response({'error': 'Không có mùa thi này trong số liệu đã lấy về.'}, status=404)
    state, payload = _state(request)
    return Response({
        **payload,
        'report': report.build(
            row.pack,
            state.catalog['labels'],
            sitting=_number(request, 'sitting'),
            grade=_number(request, 'grade'),
            province=request.query_params.get('province') or None,
            with_fees=payload['canViewFees'],
        ),
    })


def _pull(request):
    try:
        feed.pull()
    except feed.FeedBusy as error:
        return Response({'error': str(error)}, status=409)
    except feed.FeedError as error:
        return Response({'error': str(error)}, status=502)
    return Response(_overview(request))


@api_view(['POST'])
@permission_classes([IsManagerOrAdmin])
def refresh(request):
    return _pull(request)


@api_view(['PUT', 'DELETE'])
@permission_classes([IsAdmin])
def connection(request):
    if request.method == 'DELETE':
        feed.disconnect()
        return Response(_overview(request))
    key = str(request.data.get('key') or '').strip()
    if not key.startswith('ktsl_') or len(key) > 100 or not key.isascii():
        return Response({'error': 'Khóa phải bắt đầu bằng ktsl_. Lấy khóa ở trang Cài đặt của khảo thí.'}, status=400)
    try:
        feed.connect(key)
    except (feed.FeedError, ValueError) as error:
        return Response({'error': str(error)}, status=400)
    return _pull(request)
