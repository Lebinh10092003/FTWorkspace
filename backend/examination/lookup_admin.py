"""Khảo thí → Tra cứu thí sinh: cài đặt trang /khaothi/thongtinthisinh và mã của nhà trường."""
from collections import defaultdict

from django.db.models import Count
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from authentication.permissions import IsAuthenticated, request_role

from .candidate_lookup import _partner, issue_lookup_key
from .lookup_settings import INFO_FIELDS, SCORE_FIELDS, clean_session_settings, lookup_settings, save_lookup_settings
from .models import CandidateParticipation, Competition, ExamSession, RoundResult, SchoolLookupKey, SchoolRegistration
from .round_scoring import round_config, score_release_date
from .sync import clean_txt, format_sheet_date

PUBLIC_URL = 'https://workspace.fermat.vn/khaothi/thongtinthisinh'


def _can_manage(request):
    return request_role(request) in {'ADMIN', 'MANAGER'}


def _round_schedule(session):
    """Rounds of a session with each exam day, candidates, scored candidates and score release day."""
    rows = (RoundResult.objects.filter(participation__session=session).exclude(exam_date='')
            .values('round_id', 'round_name', 'exam_date').annotate(total=Count('id')))
    scored = {(row['round_id'], row['exam_date']): row['total'] for row in
              RoundResult.objects.filter(participation__session=session).exclude(exam_date='').exclude(score='')
              .values('round_id', 'exam_date').annotate(total=Count('id'))}
    today = timezone.localdate()
    days = defaultdict(list)
    names = {}
    for row in rows:
        release = score_release_date(round_config(session, row['round_id']), row['exam_date'])
        names[row['round_id']] = row['round_name']
        days[row['round_id']].append({
            'date': format_sheet_date(row['exam_date']), 'iso': clean_txt(row['exam_date']), 'candidates': row['total'],
            'scored': scored.get((row['round_id'], row['exam_date']), 0),
            'releaseDate': release.strftime('%d/%m/%Y') if release else '', 'released': bool(release and today >= release),
        })
    return [{'roundId': key, 'round': names[key], 'days': sorted(value, key=lambda item: item['iso'])} for key, value in days.items()]


@api_view(['GET', 'PUT'])
@permission_classes([IsAuthenticated])
def lookup_settings_view(request):
    if request.method == 'PUT':
        if not _can_manage(request):
            return Response({'error': 'Chỉ quản lý được thay đổi cài đặt tra cứu.'}, status=status.HTTP_403_FORBIDDEN)
        from .views import append_audit
        sessions = (request.data or {}).get('sessions')
        if not isinstance(sessions, dict):
            return Response({'error': 'Dữ liệu cài đặt không hợp lệ.'}, status=status.HTTP_400_BAD_REQUEST)
        known = set(ExamSession.objects.values_list('id', flat=True))
        saved = save_lookup_settings({key: value for key, value in sessions.items() if key in known})
        enabled = [key for key, value in saved.items() if value['info'] or value['score']]
        append_audit('candidate-lookup', 'Cập nhật cài đặt trang tra cứu thí sinh. Đang mở: ' + (', '.join(sorted(enabled)) or 'không kỳ nào') + '.', request)
    settings = lookup_settings()
    competitions = {item.id: item for item in Competition.objects.all()}
    counts = dict(CandidateParticipation.objects.values_list('session_id').annotate(total=Count('id')))
    sessions = []
    for session in ExamSession.objects.filter(id__in=counts).order_by('sort_key'):
        competition = competitions.get(session.competition_id)
        sessions.append({
            'sessionId': session.id, 'code': session.code, 'session': session.name,
            'name': (competition.name if competition else '') or session.code,
            'candidates': counts.get(session.id, 0),
            'settings': settings.get(session.id) or clean_session_settings({}),
            'rounds': _round_schedule(session),
        })
    return Response({'publicUrl': PUBLIC_URL, 'canManage': _can_manage(request), 'sessions': sessions,
                     'fields': {'info': INFO_FIELDS, 'score': SCORE_FIELDS}})


def _school_rows():
    keys = {item.partner_id: item for item in SchoolLookupKey.objects.all()}
    by_partner = defaultdict(lambda: {'sessions': set(), 'students': 0, 'school': ''})
    for registration in SchoolRegistration.objects.select_related('session').annotate(students=Count('participations')):
        entry = by_partner[registration.partner_id]
        entry['sessions'].add(registration.session.code)
        entry['students'] += registration.students
        entry['school'] = entry['school'] or registration.school
    rows = []
    for partner_id, entry in by_partner.items():
        partner = _partner(partner_id)
        key = keys.get(partner_id)
        rows.append({
            'partnerId': partner_id, 'school': (partner or {}).get('school') or entry['school'],
            'known': bool(partner), 'sessions': sorted(entry['sessions']), 'students': entry['students'],
            'hasKey': bool(key), 'hint': key.key_hint if key else '',
            'updatedAt': key.updated_at.isoformat() if key else '',
        })
    return sorted(rows, key=lambda row: row['school'].casefold())


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def lookup_schools_view(request):
    """GET: trường có nhóm đăng ký và trạng thái mã. POST: tạo mã cho các trường được chọn."""
    if request.method == 'GET':
        return Response({'schools': _school_rows(), 'canManage': _can_manage(request), 'publicUrl': PUBLIC_URL})
    if not _can_manage(request):
        return Response({'error': 'Chỉ quản lý được tạo mã tra cứu cho trường.'}, status=status.HTTP_403_FORBIDDEN)
    data = request.data or {}
    rows = {row['partnerId']: row for row in _school_rows()}
    wanted = [str(item) for item in data.get('partnerIds') or [] if str(item) in rows]
    if data.get('missingOnly'):
        wanted = [partner_id for partner_id, row in rows.items() if not row['hasKey']]
    wanted = [partner_id for partner_id in wanted if rows[partner_id]['known']]
    if not wanted:
        return Response({'error': 'Không có trường nào cần tạo mã.'}, status=status.HTTP_400_BAD_REQUEST)
    issued = []
    for partner_id in wanted:
        key, _ = issue_lookup_key(partner_id, request)
        issued.append({'partnerId': partner_id, 'school': rows[partner_id]['school'], 'key': key})
    return Response({'issued': issued, 'schools': _school_rows(), 'publicUrl': PUBLIC_URL})
