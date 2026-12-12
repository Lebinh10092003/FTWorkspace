"""Quilgo "Test Submitted" events from Zapier → "đã nộp bài" and the score.

Chốt 05/12/2026: Zapier (trigger Quilgo "Test Submitted", action Webhooks by
Zapier POST) sends each submission here with the secret key. Quilgo restricted
mode invites every candidate by e-mail, so the e-mail finds the candidate; when
siblings share a parent's e-mail the grade in the test name ("Khối 4") and the
name decide. Links created by name only (no e-mail) are found by the name.
A submission that still fits several candidates is kept as "ambiguous" and
shown on each of them, without a score.

A submission matched to exactly one result writes its score into that result
(the "Điểm" cell, then the Sheet through the normal queue) unless someone has
already typed a different score there; the invigilation page shows it.
"""
import hmac
import re
import secrets
import unicodedata
from datetime import timedelta

from django.utils import timezone
from django.utils.dateparse import parse_datetime
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from authentication.models import SystemConfig
from authentication.permissions import IsWorkspaceAuthenticated

from .models import QuilgoSubmission, RoundResult
from .sync import mailbox_key

CONFIG_KEY = 'quilgo-webhook'
EMAIL = re.compile(r'[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+')


def _norm(value):
    text = unicodedata.normalize('NFD', str(value or '').casefold().replace('đ', 'd'))
    return ' '.join(''.join(ch for ch in text if not unicodedata.combining(ch)).split())


def webhook_secret(create=True):
    config, _ = SystemConfig.objects.get_or_create(key=CONFIG_KEY, defaults={'data': {}})
    data = config.data if isinstance(config.data, dict) else {}
    if create and len(str(data.get('secret') or '')) < 32:
        data = {**data, 'secret': secrets.token_urlsafe(32)}
        config.data = data
        config.save(update_fields=['data'])
    return str(data.get('secret') or '')


def _pick(data, patterns, exclude=()):
    """The first payload value whose key matches one of the patterns (Zapier field names vary)."""
    for pattern in patterns:
        for key, value in data.items():
            name = _norm(key).replace('_', ' ')
            if re.search(pattern, name) and not any(re.search(x, name) for x in exclude) and str(value or '').strip():
                return str(value).strip()
    return ''


def parse_payload(data):
    flat = {str(k): v for k, v in (data or {}).items() if not isinstance(v, (dict, list))}
    email = _pick(flat, [r'email', r'mail'])
    match = EMAIL.search(email) or next((EMAIL.search(str(v)) for v in flat.values() if EMAIL.search(str(v))), None)
    submitted = _pick(flat, [r'submit', r'finish', r'end', r'complet'], exclude=[r'email'])
    when = None
    if submitted:
        try:
            when = parse_datetime(submitted.replace(' ', 'T', 1) if re.match(r'\d{4}-\d{2}-\d{2} ', submitted) else submitted)
        except ValueError:
            when = None
        if when and timezone.is_naive(when):
            when = timezone.make_aware(when)
    return {
        'email': (match.group(0) if match else '').lower(),
        'name': _pick(flat, [r'^(full )?name$', r'participant', r'ho ten', r'ten', r'name'], exclude=[r'test', r'quiz', r'email', r'title']),
        'test_name': _pick(flat, [r'test', r'quiz', r'title', r'exam']),
        'score': clean_score(_pick(flat, [r'^score$', r'score', r'point', r'diem'], exclude=[r'max', r'total', r'percent', r'rate', r'possible'])),
        'submitted_at': when,
    }


def _grade_in(test_name):
    match = re.search(r'(?:khoi|lop|grade|k)\s*(\d{1,2})', _norm(test_name))
    return match.group(1) if match else ''


# Practice papers (đề thi thử, mock/sample/review) never write into an exam result:
# they are taken the days around the real exam and would otherwise replace its
# score (chốt 09/12/2026).
PRACTICE_TEST = re.compile(r'\b(thi thu|de on tap|on tap|mock|sample|practice|review exam|trial)\b')


def is_practice_test(test_name):
    return bool(PRACTICE_TEST.search(_norm(test_name)))


def match_submission(submission):
    """Sets status/result/candidate_codes from the e-mail, the test's grade and the name."""
    if is_practice_test(submission.test_name):
        submission.status, submission.result, submission.candidate_codes = QuilgoSubmission.STATUS_PRACTICE, None, []
        return submission
    day = timezone.localtime(submission.submitted_at or submission.received_at or timezone.now()).date()
    window = {(day + timedelta(days=offset)).isoformat() for offset in (-1, 0, 1)}
    scope = RoundResult.objects.filter(exam_room__isnull=False, exam_date__in=window).select_related('participation__candidate')
    if submission.email:
        # A profile may hold two addresses ("a@x.com, b@y.com"); match any one of them exactly.
        results = [r for r in scope.filter(participation__candidate__email__icontains=submission.email)
                   if submission.email.lower() in {e.lower() for e in EMAIL.findall(r.participation.candidate.email or '')}]
        if not results and mailbox_key(submission.email).endswith('@gmail.com'):
            # Same Gmail inbox written another way (dots): the link keeps the address it was created with.
            key = mailbox_key(submission.email)
            results = [r for r in scope.filter(participation__candidate__email__icontains='gmail')
                       if key in {mailbox_key(e) for e in EMAIL.findall(r.participation.candidate.email or '')}]
    elif submission.name:
        # Links created by name only (pupils without an e-mail of their own).
        results = [r for r in scope if _norm(r.participation.candidate.name) == _norm(submission.name)]
    else:
        results = []
    grade = _grade_in(submission.test_name)
    if len(results) > 1 and grade:
        results = [r for r in results if str(r.participation.candidate.grade).strip() == grade] or results
    if len(results) > 1 and submission.name:
        same = [r for r in results if _norm(r.participation.candidate.name) == _norm(submission.name)]
        results = same or results
    submission.candidate_codes = sorted({r.participation.candidate.code for r in results})
    if len(results) == 1:
        submission.status, submission.result = QuilgoSubmission.STATUS_MATCHED, results[0]
    else:
        submission.status = QuilgoSubmission.STATUS_AMBIGUOUS if results else QuilgoSubmission.STATUS_UNMATCHED
        submission.result = None
    return submission


def clean_score(value):
    """"18", "18.0", "18 / 25" or "72%" as Quilgo sends it, without trailing zeros."""
    text = ' '.join(str(value or '').split())[:100]
    return re.sub(r'(\d+)\.0+\b', r'\1', text)


def _scored_fields(result, raw_score):
    """(score, rate, outcome) written for a raw Quilgo score; rate/outcome '' without round config.

    With a max score in the round config the score reads "45/100" with "45%"
    and, when the round has a pass mark, "Đã vượt qua …"/"Chưa vượt qua …"
    — the same format as scores typed into the Sheet (chốt 08/12/2026).
    """
    from .round_scoring import formatted_score, round_config
    participation = result.participation
    config = round_config(participation.session, result.round_id)
    formatted = formatted_score(raw_score, config, participation.candidate.grade, result.round_name)
    return formatted or (raw_score, '', '')


def apply_score(submission):
    """Write the Quilgo score into the matched result; returns what happened.

    Never overwrites a different score someone already entered (the earlier
    Quilgo score of the same result may be replaced, e.g. a resent submission).
    The post_save signal queues the Sheet row as for any other edit."""
    from .round_scoring import automatic_results
    result = submission.result
    raw = clean_score(submission.score)
    if submission.status != QuilgoSubmission.STATUS_MATCHED or not result or not raw:
        return 'skipped'
    score, rate, outcome = _scored_fields(result, raw)
    current = str(result.score or '').strip()
    if current == score and (not rate or result.score_rate == rate):
        return 'same'
    previous = set()
    for item in QuilgoSubmission.objects.filter(result=result).exclude(pk=submission.pk).values_list('score', flat=True):
        earlier = clean_score(item)
        previous.update({earlier, _scored_fields(result, earlier)[0]})
    if current and current != score and current not in previous:
        return 'kept'
    result.score = score
    fields = ['score', 'updated_at']
    if rate:
        result.score_rate = rate
        fields.append('score_rate')
    current_result = str(result.result or '').strip()
    if outcome and (not current_result or current_result in automatic_results(result.round_name)):
        result.result = outcome
        fields.append('result')
    result.save(update_fields=fields)
    from .views import append_audit
    candidate = result.participation.candidate
    content = f'Quilgo: {candidate.code} ({candidate.name}) nộp bài "{submission.test_name}", điểm {score}' + (
        f' ({rate})' if rate else '') + (f' (thay {current}).' if current and current != score else '.')
    append_audit(f'candidate-{candidate.code}', content, system=True, actor='Quilgo (Zapier)')
    return 'written'


def submissions_by_result(results):
    """{result id: [submission, ...]} for the given room results, matched or ambiguous."""
    results = list(results)
    by_code = {r.participation.candidate.code: r.pk for r in results}
    out = {}
    for item in QuilgoSubmission.objects.filter(result_id__in=[r.pk for r in results]):
        out.setdefault(item.result_id, []).append(item)
    recent = QuilgoSubmission.objects.filter(status=QuilgoSubmission.STATUS_AMBIGUOUS,
                                             received_at__gte=timezone.now() - timedelta(days=3))
    for item in recent:
        for code in item.candidate_codes or []:
            if code in by_code:
                out.setdefault(by_code[code], []).append(item)
    return out


def entry_fields(submissions):
    """Fields added to a roster entry: the latest submission time and whether it is certain."""
    if not submissions:
        return {'submittedAt': '', 'submissionUncertain': False}
    latest = max(submissions, key=lambda s: s.submitted_at or s.received_at)
    return {'submittedAt': (latest.submitted_at or latest.received_at).isoformat(),
            'submissionUncertain': latest.status == QuilgoSubmission.STATUS_AMBIGUOUS}


def serialize(item):
    return {'id': str(item.pk), 'receivedAt': item.received_at.isoformat(),
            'submittedAt': item.submitted_at.isoformat() if item.submitted_at else '',
            'email': item.email, 'name': item.name, 'testName': item.test_name, 'score': item.score, 'status': item.status,
            'candidateCodes': item.candidate_codes or []}


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def quilgo_webhook(request):
    secret = webhook_secret(create=False)
    supplied = request.headers.get('X-Quilgo-Webhook-Secret') or request.query_params.get('key') or ''
    if len(secret) < 32 or not hmac.compare_digest(secret.encode(), str(supplied).encode()):
        return Response({'error': 'Khóa webhook không hợp lệ.'}, status=403)
    data = request.data if isinstance(request.data, dict) else {}
    fields = parse_payload(data)
    if not fields['email'] and not fields['name']:
        return Response({'error': 'Thiếu email hoặc họ tên người làm bài.'}, status=400)
    # Zapier retries a step that timed out; the same submission is stored once.
    duplicate = QuilgoSubmission.objects.filter(email=fields['email'], name=fields['name'], test_name=fields['test_name'],
                                                score=fields['score'], submitted_at=fields['submitted_at']).first()
    if duplicate and fields['submitted_at']:
        return Response({'status': duplicate.status, 'candidateCodes': duplicate.candidate_codes, 'duplicate': True})
    submission = QuilgoSubmission(payload={str(k): v for k, v in data.items()}, **fields)
    match_submission(submission)
    submission.save()
    score = apply_score(submission)
    if submission.candidate_codes:
        # The room Sheet shows "Bài nộp" and "Điểm"; one queued rewrite covers a burst of submissions.
        from .candidate_sheet_queue import launch_candidate_sheet_worker
        from .room_sheet import mark_room_sheet_dirty
        sessions = set(RoundResult.objects.filter(participation__candidate__code__in=submission.candidate_codes,
                                                  exam_room__isnull=False).values_list('participation__session_id', flat=True))
        if any([mark_room_sheet_dirty(session_id) for session_id in sessions]):
            launch_candidate_sheet_worker()
    return Response({'status': submission.status, 'candidateCodes': submission.candidate_codes, 'score': score}, status=201)


@api_view(['GET', 'POST'])
@permission_classes([IsWorkspaceAuthenticated])
def quilgo_settings(request):
    """The webhook address for Zapier and the latest submissions, for Khảo thí managers."""
    from .invigilation import can_manage
    if not can_manage(request):
        return Response({'error': 'Chỉ quản lý khảo thí xem được nhật ký nộp bài.'}, status=403)
    if request.method == 'POST' and request.data.get('action') == 'rotate':
        config = SystemConfig.objects.filter(key=CONFIG_KEY).first()
        if config:
            config.data = {**(config.data or {}), 'secret': ''}
            config.save(update_fields=['data'])
    secret = webhook_secret()
    host = request.get_host()
    scheme = 'http' if host.split(':')[0] in ('localhost', '127.0.0.1', 'testserver') else 'https'
    url = f'{scheme}://{host}/api/public/examination/quilgo-submissions'
    items = list(QuilgoSubmission.objects.all()[:200])
    return Response({
        'url': f'{url}?key={secret}', 'secret': secret, 'header': 'X-Quilgo-Webhook-Secret',
        'total': QuilgoSubmission.objects.count(),
        'unmatched': [serialize(item) for item in items
                      if item.status not in (QuilgoSubmission.STATUS_MATCHED, QuilgoSubmission.STATUS_PRACTICE)][:50],
        'recent': [serialize(item) for item in items[:30]],
    })
