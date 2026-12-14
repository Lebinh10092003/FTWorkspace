"""Public individual registration for the 2026–2027 examination sessions."""

import hashlib
import hmac
import json
import os
import re
import uuid
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.http import HttpResponse
from django.utils import timezone
from rest_framework.decorators import api_view, authentication_classes, parser_classes, permission_classes
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from authentication.permissions import IsWorkspaceAuthenticated, request_modules, request_role
from .form_registration import TAB_CODES, matching_candidate
from .models import Candidate, CandidateParticipation, Competition, ExamSession, PublicExamRegistration, TransferProof
from .public_registration_sheet import row_for
from .sync import format_person_name, merge_contest_codes, next_code, sync_session_candidate_totals, valid_candidate_name
from .registration_page import get_page, page_content, competitions
from .registration_requirements import FERMAT_CODES, effective_fields, grade_range


MAX_PROOF_BYTES = 10 * 1024 * 1024
PHONE_PATTERN = re.compile(r'^\+?\d{9,12}$')
GRADE_PATTERN = re.compile(r'^(?:[1-9]|1[0-2])$')


def record_extra_batch(participation, registration=None, source='Trang đăng ký', today=None):
    """Thêm đợt đang mở cho lượt tham gia sẵn có, ghi vết và báo Khảo thí. Không thu thêm lệ phí."""
    from authentication.notifications import notify_workspace
    from .registration_batch import add_open_batch
    added = add_open_batch(participation, today)
    if not added or not added[2]:
        return None
    number, day, result = added
    data = dict(participation.registration_data or {})
    data['extraBatches'] = [*data.get('extraBatches', []), {
        'batch': number, 'examDate': day.isoformat(), 'source': source,
        'publicRegistrationId': str(registration.id) if registration else '',
        'at': timezone.now().isoformat(),
    }]
    participation.registration_data = data
    participation.save(update_fields=['registration_data', 'updated_at'])
    candidate = participation.candidate
    notify_workspace(
        event_key=f'examination:extra-batch:{participation.pk}:{day.isoformat()}',
        title='Thí sinh đăng ký thi thêm đợt',
        message=f'{candidate.name} · {participation.session.code} · đợt {number} (thi {day.strftime("%d/%m/%Y")}) · miễn phí',
        category='examination', action_url='/examination/candidates', target_modules=['examination'],
    )
    return result


def open_sessions(content=None):
    """[(mã, kỳ, offer)] đang nhận đăng ký; xem registration_window.py."""
    from .registration_window import open_registration_sessions
    rows = open_registration_sessions((content or {}).get('hiddenCodes'))
    return [(code, session, offer) for code, (session, offer, _name) in rows.items()]


def clean(data, key, limit):
    return re.sub(r'\s+', ' ', str(data.get(key) or '')).strip()[:limit]


def registration_payload(item):
    from .registration_payment import receipt_payload
    return receipt_payload(item)


def registration_response(item, status=200):
    response = Response(registration_payload(item), status=status)
    response['Cache-Control'] = 'private, no-store'
    response['Referrer-Policy'] = 'no-referrer'
    response['X-Robots-Tag'] = 'noindex, nofollow'
    return response


def proof_type(upload):
    if not upload:
        return '', None
    if upload.size > MAX_PROOF_BYTES:
        raise ValueError('Tệp xác nhận tối đa 10 MB.')
    content = upload.read(MAX_PROOF_BYTES + 1)
    if len(content) > MAX_PROOF_BYTES:
        raise ValueError('Tệp xác nhận tối đa 10 MB.')
    if content.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png', content
    if content.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg', content
    if content.startswith(b'RIFF') and content[8:12] == b'WEBP':
        return 'image/webp', content
    if content.startswith((b'GIF87a', b'GIF89a')):
        return 'image/gif', content
    if content.startswith(b'BM'):
        return 'image/bmp', content
    if content.startswith(b'%PDF-'):
        return 'application/pdf', content
    raise ValueError('Chỉ nhận ảnh PNG, JPEG, WebP hoặc PDF.')


def submission_values(content, data):
    from .registration_page import BUILTIN_FIELDS
    try:
        extra = json.loads(str(data.get('customAnswers') or '{}'))
    except (TypeError, ValueError):
        raise ValueError('Thông tin bổ sung không hợp lệ.')
    if not isinstance(extra, dict):
        raise ValueError('Thông tin bổ sung không hợp lệ.')
    values = {key: '' for key in BUILTIN_FIELDS}
    answers = []
    for field in content['fields']:
        if not field['enabled']:
            continue
        key = field['key']
        raw = data.get(key) if key in BUILTIN_FIELDS else extra.get(key)
        if raw is not None and not isinstance(raw, str):
            raise ValueError(f'Thông tin {field["label"]} không hợp lệ.')
        value = str(raw or '').strip()
        if len(value) > (1000 if key == 'address' else 4000 if key not in BUILTIN_FIELDS else 255):
            raise ValueError(f'{field["label"]} quá dài.')
        if field['required'] and not value:
            raise ValueError(f'Vui lòng điền {field["label"]}.')
        if value:
            try:
                if field['type'] == 'email':
                    validate_email(value)
                elif field['type'] == 'date':
                    timezone.datetime.strptime(value, '%Y-%m-%d')
                elif field['type'] == 'select' and value not in field['options']:
                    normalize_city = lambda city: re.sub(r'^(?:tp[.\s]*|thành phố\s+|tỉnh\s+)', '', city, flags=re.I).strip().casefold()
                    if key != 'city' or normalize_city(value) not in {normalize_city(item) for item in field['options']}:
                        raise ValueError()
            except (ValueError, ValidationError):
                raise ValueError(f'{field["label"]} không hợp lệ.')
        if key in BUILTIN_FIELDS:
            values[key] = value
        elif value:
            answers.append(dict(key=key, label=field['label'], value=value))
    return values, answers


@api_view(['GET', 'POST'])
@authentication_classes([])
@permission_classes([AllowAny])
@parser_classes([MultiPartParser, FormParser])
def public_registration(request):
    page = get_page()
    if not page.published:
        return Response({'error': 'Trang đăng ký đang tạm đóng. Vui lòng quay lại sau.'}, status=403)
    content = page_content(page.published_content)
    if request.method == 'GET':
        return Response({
            'content': content, 'competitions': competitions(content),
        })

    data = request.data
    if clean(data, 'website', 200):
        return Response({'error': 'Không thể gửi biểu mẫu.'}, status=400)
    try:
        request_key = uuid.UUID(clean(data, 'requestKey', 40))
    except (ValueError, AttributeError):
        return Response({'error': 'Mã lượt gửi không hợp lệ. Vui lòng tải lại trang.'}, status=400)
    existing = PublicExamRegistration.objects.select_related('candidate').filter(request_key=request_key).first()
    if existing:
        return registration_response(existing)

    try:
        codes = json.loads(str(data.get('contestCodes') or '[]'))
    except (TypeError, ValueError):
        codes = None
    open_rows = open_sessions(content)
    offers = {code: offer for code, _session, offer in open_rows}
    available = {code: session for code, session, _offer in open_rows}
    if not isinstance(codes, list) or not codes or any(not isinstance(code, str) for code in codes) or len(codes) > len(available) or len(set(codes)) != len(codes) or any(code not in available for code in codes):
        return Response({'error': 'Vui lòng chọn ít nhất một cuộc thi đang nhận đăng ký.'}, status=400)

    try:
        content = {**content, 'fields': effective_fields(content, codes)}
        values, custom_answers = submission_values(content, data)
    except ValueError as exc:
        return Response({'error': str(exc)}, status=400)
    data = {**data.dict(), **values}
    name = format_person_name(clean(data, 'name', 255))
    dob = clean(data, 'birthDate', 10)
    from .sync import format_identity, format_phone
    identity = format_identity(clean(data, 'identity', 100))
    email = clean(data, 'email', 255).casefold()
    phone = format_phone(clean(data, 'phone', 32))
    school = clean(data, 'school', 255)
    grade = clean(data, 'grade', 2)
    submitter_email = clean(data, 'submitterEmail', 255).casefold()
    class_name = clean(data, 'className', 100)
    parent_name = format_person_name(clean(data, 'parentName', 255))
    city = clean(data, 'city', 100)
    ward = clean(data, 'ward', 255)
    address = clean(data, 'address', 1000)
    try:
        birthday = timezone.datetime.strptime(dob, '%Y-%m-%d').date() if dob else None
    except (ValueError, ValidationError):
        return Response({'error': 'Ngày sinh không hợp lệ.'}, status=400)
    try:
        mime, proof = proof_type(request.FILES.get('proof') if content['paymentEnabled'] else None)
    except ValueError as error:
        return Response({'error': str(error)}, status=400)
    if not valid_candidate_name(name) or (birthday and (birthday >= timezone.localdate() or birthday.year < 1900)):
        return Response({'error': 'Vui lòng kiểm tra họ tên và ngày sinh.'}, status=400)
    if (phone and not PHONE_PATTERN.fullmatch(phone)) or (grade and not GRADE_PATTERN.fullmatch(grade)):
        return Response({'error': 'Số điện thoại hoặc khối lớp không hợp lệ.'}, status=400)
    if identity and (len(identity) < 6 or len(identity) > 100):
        return Response({'error': 'CCCD/Hộ chiếu không hợp lệ.'}, status=400)
    for code in sorted(FERMAT_CODES & set(codes)):
        low, high = grade_range(code)
        if not grade or not low <= int(grade) <= high:
            return Response({'error': f'{code} nhận đăng ký cho học sinh lớp {low} đến lớp {high}.'}, status=400)
    if class_name:
        from .sync import form_grade_and_class
        class_grade, _ = form_grade_and_class(class_name)
        if class_grade and grade and class_grade != grade:
            return Response({'error': 'Khối lớp và tên lớp chưa khớp nhau.'}, status=400)

    ip = request.META.get('HTTP_X_REAL_IP') or request.META.get('REMOTE_ADDR') or ''
    ip_hash = hashlib.sha256(f'{settings.SECRET_KEY}:{ip}'.encode()).hexdigest()
    if PublicExamRegistration.objects.filter(source_ip_hash=ip_hash, created_at__gte=timezone.now() - timedelta(hours=1)).count() >= 20:
        return Response({'error': 'Có quá nhiều lượt đăng ký. Vui lòng thử lại sau.'}, status=429)

    with transaction.atomic():
        existing = PublicExamRegistration.objects.select_related('candidate').filter(request_key=request_key).first()
        if existing:
            return registration_response(existing)
        try:
            candidate = matching_candidate(name, dob, identity, email, phone)
        except ValueError:
            return Response({'error': 'Thông tin thí sinh cần được khảo thí kiểm tra. Vui lòng liên hệ ban tổ chức.'}, status=409)
        # Thí sinh đã có lượt tham gia ở cuộc thi chia đợt (FIMO, FIEO) đăng ký
        # lại thì thi thêm đợt đang mở, miễn phí (chốt 25/11/2026). Kiểm tra hết
        # trước khi ghi: trả lỗi giữa chừng không hoàn tác các bản đã ghi.
        existing = {}
        if candidate:
            from .registration_batch import entry_round_results, open_batch, result_batch_day
            current = {item.session_id: item for item in CandidateParticipation.objects.filter(
                candidate=candidate, session_id__in=[available[code].id for code in codes])}
            for code in codes:
                participation = current.get(available[code].id)
                if not participation:
                    continue
                batch = open_batch(participation.session)
                if not batch or any(result_batch_day(result, batch[0]) == batch[2]
                                    for result in entry_round_results(participation, batch[0])):
                    return Response({'error': f'Thí sinh đã đăng ký {code}{" ở đợt này" if batch else ""}. Vui lòng liên hệ ban tổ chức để cập nhật.'}, status=409)
                existing[code] = participation
        if candidate is None:
            candidate_code = next_code(set(Candidate.objects.values_list('code', flat=True)))
            candidate = Candidate.objects.create(
                id=candidate_code, code=candidate_code, name=name, birth_date=dob,
                identity=identity, email=email, phone=phone, school=school, grade=grade,
                class_name=class_name, parent=parent_name,
                city=city, ward=ward, address=address, contests=merge_contest_codes(', '.join(codes)),
                session_ids=[available[code].id for code in codes],
                sort_key=f'{name.lower()}_{identity or candidate_code}',
                updated=timezone.localtime().strftime('%d/%m/%Y %H:%M'),
            )
        else:
            candidate.contests = merge_contest_codes(candidate.contests, ', '.join(codes))
            candidate.session_ids = list(dict.fromkeys([*(candidate.session_ids or []), *[available[code].id for code in codes]]))
            from .sync import form_grade_and_class
            if grade and form_grade_and_class(candidate.grade)[0] != grade:
                candidate.class_name = ''
            for key, value in {'identity': identity, 'email': email, 'phone': phone, 'school': school, 'grade': grade, 'class_name': class_name, 'parent': parent_name, 'city': city, 'ward': ward, 'address': address}.items():
                if value:
                    setattr(candidate, key, value)
            candidate.save()
        registration = PublicExamRegistration.objects.create(
            request_key=request_key, candidate=candidate, contest_codes=codes,
            payment_declared=content['paymentEnabled'] and str(data.get('paymentDeclared') or '').lower() == 'true',
            proof=proof, proof_type=mime, source_ip_hash=ip_hash,
        )
        for code in codes:
            if code in existing:
                record_extra_batch(existing[code], registration)
                continue
            participation = CandidateParticipation.objects.create(
                candidate=candidate, session=available[code],
                source=f'Workspace #{registration.id}',
                registration_data={
                    'publicRegistrationId': str(registration.id),
                    'paymentProof': f'Workspace #{registration.id}' if proof else '',
                    'paymentDeclared': registration.payment_declared,
                    'customAnswers': custom_answers,
                    'parentName': parent_name, 'className': class_name,
                    'submitterEmail': submitter_email,
                    # Lệ phí vòng đầu tại thời điểm đăng ký; đổi lệ phí sau này
                    # không làm đổi số tiền của hồ sơ đã lưu.
                    'registrationFee': offers[code]['fee'],
                    'registrationRound': offers[code]['entryRound'],
                    'registrationCode': code,
                },
            )
            from .registration_batch import place_new_registration
            place_new_registration(participation)
            fee = offers[code]['fee']
            if fee is not None:
                billing = participation.billing
                billing.amount = fee
                billing.save(update_fields=['amount', 'updated_at'])
            if proof:
                TransferProof.objects.create(billing=participation.billing, session=available[code], image=proof, image_type=mime,
                                            filename=f'registration-{registration.id}', created_by=email)
        sync_session_candidate_totals()
    return registration_response(registration, status=201)


@api_view(['GET'])
@permission_classes([IsWorkspaceAuthenticated])
def public_registration_proof(request, pk):
    modules = request_modules(request)
    if request_role(request) != 'ADMIN' and not ({'finance-report', 'examination'} & set(modules)):
        return Response({'error': 'Không có quyền xem chứng từ.'}, status=403)
    item = PublicExamRegistration.objects.filter(pk=pk).first()
    if not item or not item.proof:
        return Response({'error': 'Không tìm thấy chứng từ.'}, status=404)
    response = HttpResponse(bytes(item.proof), content_type=item.proof_type)
    response['Content-Disposition'] = 'inline; filename="xac-nhan-thanh-toan"'
    response['Cache-Control'] = 'private, no-store'
    return response


def signed_script_request(request):
    secret = os.environ.get('EXAMINATION_REGISTRATION_WEBHOOK_SECRET', '').strip()
    supplied = request.headers.get('X-Examination-Webhook-Secret', '')
    return bool(secret) and hmac.compare_digest(secret, supplied)


def export_tabs(item):
    return [tab for tab, allowed in TAB_CODES.items() if any(code in allowed for code in item.contest_codes)]


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def workspace_pending(request):
    """The Sheet owner's Apps Script pulls pending web registrations."""
    if not signed_script_request(request):
        return Response({'error': 'Khóa đồng bộ không hợp lệ.'}, status=403)
    rows = []
    pending = PublicExamRegistration.objects.select_related('candidate').defer('proof').exclude(sheet_status='synced').order_by('created_at')
    # Skip registrations with nothing left to write instead of letting the
    # oldest 20 of them hide every newer registration from the Sheet.
    for item in pending.iterator(chunk_size=100):
        tabs = {tab: row_for(item, tab) for tab in export_tabs(item) if tab not in (item.sheet_rows or {})}
        if tabs:
            rows.append({'registrationId': str(item.id), 'tabs': tabs})
            if len(rows) >= 20:
                break
    return Response({'registrations': rows})


@api_view(['POST'])
@authentication_classes([])
@permission_classes([AllowAny])
def workspace_ack(request):
    if not signed_script_request(request):
        return Response({'error': 'Khóa đồng bộ không hợp lệ.'}, status=403)
    try:
        pk = uuid.UUID(str(request.data.get('registrationId') or ''))
        row_number = int(request.data.get('rowNumber'))
    except (ValueError, TypeError):
        return Response({'error': 'Mã đăng ký hoặc dòng Sheet không hợp lệ.'}, status=400)
    tab = str(request.data.get('sheetTab') or '')
    with transaction.atomic():
        item = PublicExamRegistration.objects.select_for_update().filter(pk=pk).first()
        if not item or tab not in export_tabs(item) or row_number < 2:
            return Response({'error': 'Dòng đồng bộ không hợp lệ.'}, status=400)
        rows = dict(item.sheet_rows or {})
        rows[tab] = row_number
        item.sheet_rows = rows
        item.sheet_status = 'synced' if all(name in rows for name in export_tabs(item)) else 'pending'
        item.sheet_error = ''
        item.save(update_fields=['sheet_rows', 'sheet_status', 'sheet_error', 'updated_at'])
    return Response({'status': item.sheet_status})
