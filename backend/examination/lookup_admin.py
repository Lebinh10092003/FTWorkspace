"""Khảo thí → Tra cứu thí sinh: cài đặt trang /khaothi/thongtinthisinh và mã của nhà trường."""
import re
from collections import Counter, defaultdict
from datetime import date, time

from django.db import transaction
from django.db.models import Count
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from authentication.models import SystemConfig
from authentication.permissions import IsAuthenticated, request_role
from integrations.google_sheets import build_sheets_service, extract_spreadsheet_id

from .candidate_lookup import _date, _partner, issue_lookup_key
from .lookup_settings import INFO_FIELDS, SCORE_FIELDS, clean_session_settings, clean_url, lookup_settings, save_lookup_settings
from .models import (CandidateParticipation, Competition, ExaminationSheet, ExamSession, PracticeTestLink, RoundResult, SchoolLookupKey,
                     SchoolRegistration)
from .round_scoring import round_config, score_release_date
from .sync import clean_txt, parse_exam_date

PUBLIC_URL = 'https://workspace.fermat.vn/khaothi/thongtinthisinh'
# Quilgo link mời riêng: https://app.quilgo.com/link/<mã>; ô chỉ chứa mã thì ghép thêm phần đầu.
QUILGO_LINK = 'https://app.quilgo.com/link/'
MAX_PRACTICE_LINKS = 4


def _can_manage(request):
    return request_role(request) in {'ADMIN', 'MANAGER'}


def _round_schedule(session):
    """Rounds of a session with each exam day, candidates, scored candidates and score release day.

    Results of one round can carry slightly different names or date formats
    ("2026-10-18" / "18/10/2026"), so days are merged by round id and parsed date.
    """
    today = timezone.localdate()
    days = defaultdict(lambda: {'candidates': 0, 'scored': 0})
    names = {}
    rows = RoundResult.objects.filter(participation__session=session).exclude(exam_date='').values_list(
        'round_id', 'round_name', 'exam_date', 'score')
    for round_id, round_name, exam_date, score in rows:
        day = parse_exam_date(exam_date) or clean_txt(exam_date)
        names.setdefault(round_id, round_name)
        entry = days[(round_id, day)]
        entry['candidates'] += 1
        # "Chưa có điểm" is a placeholder, not a score.
        entry['scored'] += 1 if re.search(r'\d', clean_txt(score)) else 0
    rounds = defaultdict(list)
    for (round_id, day), entry in days.items():
        release = score_release_date(round_config(session, round_id), day)
        rounds[round_id].append({
            'date': _date(day), 'iso': day, **entry,
            'releaseDate': release.strftime('%d/%m/%Y') if release else '', 'released': bool(release and today >= release),
        })
    return [{'roundId': key, 'round': names[key], 'days': sorted(value, key=lambda item: item['iso'])} for key, value in rounds.items()]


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
    practice = dict(PracticeTestLink.objects.values_list('participation__session_id').annotate(total=Count('participation', distinct=True)))
    sessions = []
    # Mọi kỳ thi, kể cả kỳ chưa có thí sinh: kỳ đang mở đăng ký vẫn cần bật "Quảng cáo trên trang".
    for session in ExamSession.objects.order_by('sort_key'):
        competition = competitions.get(session.competition_id)
        sessions.append({
            'sessionId': session.id, 'code': session.code, 'session': session.name,
            'name': (competition.name if competition else '') or session.code,
            'candidates': counts.get(session.id, 0),
            'settings': settings.get(session.id) or clean_session_settings({}),
            'rounds': _round_schedule(session),
            'practiceCandidates': practice.get(session.id, 0),
        })
    return Response({'publicUrl': PUBLIC_URL, 'canManage': _can_manage(request), 'sessions': sessions,
                     'fields': {'info': INFO_FIELDS, 'score': SCORE_FIELDS}})


def _school_rows():
    keys = {item.partner_id: item for item in SchoolLookupKey.objects.all()}
    # One pupil entered for FIEO and FIMO is one student but two registrations.
    pupils = defaultdict(set)
    for partner_id, candidate_id in (CandidateParticipation.objects.filter(school_registration__isnull=False)
                                     .values_list('school_registration__partner_id', 'candidate_id')):
        pupils[partner_id].add(candidate_id)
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
            'known': bool(partner), 'sessions': sorted(entry['sessions']), 'students': len(pupils[partner_id]),
            'registrations': entry['students'],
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


def _practice_url(value):
    text = str(value or '').strip()
    if not text:
        return ''
    if not text.lower().startswith('http'):
        if not re.fullmatch(r'[A-Za-z0-9_-]{6,64}(/[A-Za-z0-9_.~-]{1,120})?', text):
            return None
        text = QUILGO_LINK + text
    return clean_url(text) or None


FIEO_DRAFT = 'Nháp FIEO chính thức'
PRACTICE_CODE = re.compile(r'https://app\.quilgo\.com/link/[A-Za-z0-9_-]{6,64}(?:/[A-Za-z0-9_.~-]{1,120})?')


def _import_fieo_draft(request, session, day, until, until_time, preview):
    source = ExaminationSheet.objects.filter(session_id=session.pk, stage='session-output', sheet_tab='FT - FIEO').first()
    if not source:
        return Response({'error': 'Kỳ chưa liên kết tab FT - FIEO trong Sheet Khảo thí.'}, status=400)
    try:
        config = SystemConfig.objects.filter(key='main').first()
        service = build_sheets_service(config.last_google_access_token if config else None, (config.data or {}) if config else {})
        values = service.spreadsheets().values().get(
            spreadsheetId=extract_spreadsheet_id(source.url), range=f"'{FIEO_DRAFT}'!B1:R",
        ).execute(num_retries=2).get('values', [])
    except Exception:
        return Response({'error': 'Không đọc được tab Nháp FIEO chính thức từ Sheet Khảo thí.'}, status=502)
    head = values[0] if values else []
    required = ('Mã hồ sơ', 'Số báo danh (SBD)', 'Ngày thi', 'Link_thi_thu_1', 'Link_thi_thu_2')
    if not all(head.count(label) == 1 for label in required):
        return Response({'error': 'Các cột mã hồ sơ, SBD, ngày thi hoặc link thi thử không khớp mẫu.'}, status=400)
    columns = [head.index(label) for label in required]
    unpacked = [[clean_txt(raw[index]) if index < len(raw) else '' for index in columns] for raw in values[1:]]
    rows = [row for row in unpacked if row[0] and parse_exam_date(row[2]) == day]
    duplicates = Counter(row[0].upper() for row in rows)
    matches = defaultdict(set)
    for entry in RoundResult.objects.filter(participation__session=session).values(
        'participation_id', 'participation__candidate__code', 'exam_date', 'sbd',
    ):
        if parse_exam_date(entry['exam_date']) == day and entry['sbd']:
            matches[(entry['participation__candidate__code'].upper(), clean_txt(entry['sbd']).upper())].add(entry['participation_id'])
    wanted, unmatched, incomplete = {}, 0, 0
    for code, sbd, _date_value, *raw_links in rows:
        urls = [_practice_url(raw) for raw in raw_links]
        if not all(url and PRACTICE_CODE.fullmatch(url) for url in urls) or len(set(urls)) != 2:
            incomplete += 1
            continue
        memberships = matches[(code.upper(), sbd.upper())]
        if len(memberships) != 1 or duplicates[code.upper()] != 1:
            unmatched += 1
            continue
        wanted[next(iter(memberships))] = urls
    copied = Counter(url for urls in wanted.values() for url in urls)
    shared = {key for key, urls in wanted.items() if any(copied[url] != 1 for url in urls)}
    existing = {(link.participation_id, link.position): link for link in
                PracticeTestLink.objects.filter(participation_id__in=wanted, position__in=(1, 2))}
    conflicts, changes, updated, eligible = len(shared), [], [], 0
    for member, urls in wanted.items():
        if member in shared:
            continue
        previous = [existing.get((member, position)) for position in (1, 2)]
        if any(link and link.url != url for link, url in zip(previous, urls)):
            conflicts += 1
            continue
        eligible += 1
        for position, (link, url) in enumerate(zip(previous, urls), start=1):
            if not link:
                changes.append(PracticeTestLink(participation_id=member, position=position, url=url,
                                               available_until=until, available_until_time=until_time))
            elif (link.available_until, link.available_until_time) != (until, until_time):
                link.available_until, link.available_until_time = until, until_time
                updated.append(link)
    if not preview and (changes or updated):
        with transaction.atomic():
            if changes:
                PracticeTestLink.objects.bulk_create(changes)
            if updated:
                PracticeTestLink.objects.bulk_update(updated, ['available_until', 'available_until_time'])
            from .views import append_audit
            append_audit(f'session-{session.pk}', f'Nạp từ Nháp FIEO chính thức: {len(changes)} link thi thử mới, '
                         f'{len(updated)} link cập nhật hạn cho đợt ngày {_date(day)}.', request)
    return Response({'eligible': eligible, 'newLinks': len(changes), 'updatedLinks': len(updated),
                     'unmatched': unmatched, 'incomplete': incomplete, 'conflicts': conflicts, 'preview': preview})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def practice_links_view(request):
    """Nạp link thi thử riêng của từng thí sinh cho một kỳ (chốt 10/12/2026).

    ``rows``: [{code, links: [link hoặc mã Quilgo, ...]}]. Mỗi thí sinh trong danh
    sách được thay toàn bộ link thi thử cũ của kỳ đó; thí sinh không có trong danh
    sách giữ nguyên. Dòng có mã không thuộc kỳ hoặc link sai chỉ bỏ riêng dòng đó.
    """
    if not _can_manage(request):
        return Response({'error': 'Chỉ quản lý được nạp link thi thử.'}, status=status.HTTP_403_FORBIDDEN)
    data = request.data if isinstance(request.data, dict) else {}
    session = ExamSession.objects.filter(id=clean_txt(data.get('sessionId'))).first()
    if not session:
        return Response({'error': 'Không tìm thấy kỳ thi.'}, status=status.HTTP_404_NOT_FOUND)
    raw_until = clean_txt(data.get('availableUntil'))
    date_value = parse_exam_date(raw_until) or None
    try:
        until = date.fromisoformat(date_value) if date_value else None
        until_time = time.fromisoformat(str(data['untilTime'])) if data.get('untilTime') else None
        if (raw_until and not until) or (until_time and (not until or until_time.tzinfo is not None)):
            raise ValueError
    except ValueError:
        return Response({'error': 'Ngày hoặc giờ đóng bài thi thử không hợp lệ.'}, status=400)
    if data.get('fromFieoDraft'):
        day = parse_exam_date(clean_txt(data.get('examDate')))
        if session.code != 'FIEO' or not day or not until:
            return Response({'error': 'Chọn kỳ FIEO, ngày thi và hạn làm bài thử.'}, status=400)
        return _import_fieo_draft(request, session, day, until, until_time, data.get('preview') is not False)
    titles = [' '.join(str(item or '').split())[:255] for item in (data.get('titles') or [])][:MAX_PRACTICE_LINKS]
    rows = data.get('rows') if isinstance(data.get('rows'), list) else []
    participations = {item.candidate.code.upper(): item for item in
                      CandidateParticipation.objects.filter(session=session).select_related('candidate')}
    saved, links, unknown, invalid = 0, 0, [], []
    for row in rows:
        if not isinstance(row, dict):
            continue
        code = clean_txt(row.get('code')).upper()
        participation = participations.get(code)
        if not participation:
            unknown.append(code)
            continue
        urls = [_practice_url(item) for item in (row.get('links') or [])][:MAX_PRACTICE_LINKS]
        if any(url is None for url in urls) or not any(urls):
            invalid.append(code)
            continue
        with transaction.atomic():
            PracticeTestLink.objects.filter(participation=participation).delete()
            new = [PracticeTestLink(participation=participation, position=position, url=url, available_until=until,
                                    available_until_time=until_time,
                                    title=titles[position - 1] if position <= len(titles) else '')
                   for position, url in enumerate(urls, start=1) if url]
            PracticeTestLink.objects.bulk_create(new)
            links += len(new)
        saved += 1
    if saved:
        from .views import append_audit
        append_audit(f'session-{session.id}', f'Nạp link thi thử cho {saved} thí sinh ({links} link)'
                     + (f', hạn {until:%d/%m/%Y}' if until else '') + '.', request)
    return Response({'saved': saved, 'links': links, 'unknown': unknown[:50], 'invalid': invalid[:50],
                     'practiceCandidates': PracticeTestLink.objects.filter(participation__session=session)
                     .values('participation').distinct().count()})
