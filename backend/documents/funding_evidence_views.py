"""Endpoints for the supporting documents (minh chứng) of a funding proposal."""
import logging
import mimetypes
import uuid
from urllib.parse import quote

from django.db import transaction
from django.http import FileResponse, HttpResponse
from rest_framework import status as http
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from authentication.permissions import IsWorkspaceAuthenticated

from . import funding_evidence as ev
from . import funding_signing as fs
from .models import FundingEvidence, FundingProposalRecord as Record

logger = logging.getLogger(__name__)
OPEN_STATUSES = (Record.STATUS_DRAFT, Record.STATUS_REJECTED, Record.STATUS_WAIT_MANAGER, Record.STATUS_WAIT_ACCOUNTANT)


def _err(message, code=http.HTTP_400_BAD_REQUEST):
    return Response({"error": message}, status=code)


def _is_participant(record, email):
    return (email == record.owner_email.lower() or fs.has_signed(record, email) or fs.is_accountant(email)
            or email == fs.manager_email(record) or email == (record.approver_email or "").lower())


def _can_view(draft_id, request):
    email = fs.email_of(request.user)
    record = Record.objects.filter(draft_id=draft_id).first()
    if record is None:
        return True  # nothing is shared yet: the caller only ever sees their own uploads
    return fs.can_view(record, request) or _is_participant(record, email)


def _can_add(draft_id, email):
    record = Record.objects.filter(draft_id=draft_id).first()
    if record is None:
        # No proposal row yet: the draft belongs to whoever uploaded first.
        return not FundingEvidence.objects.filter(draft_id=draft_id).exclude(uploader_email__iexact=email).exists()
    if record.status not in OPEN_STATUSES:
        return False
    if record.status in (Record.STATUS_DRAFT, Record.STATUS_REJECTED):
        return email == record.owner_email.lower()
    return _is_participant(record, email)


def _visible(draft_id, request):
    email = fs.email_of(request.user)
    rows = FundingEvidence.objects.filter(draft_id=draft_id)
    record = Record.objects.filter(draft_id=draft_id).first()
    if record is None or (record.status in (Record.STATUS_DRAFT, Record.STATUS_REJECTED)
                          and email != record.owner_email.lower() and not fs.is_admin(request)):
        rows = rows.filter(uploader_email__iexact=email)
    return rows


def _row(item, email, record):
    mutable = record is None or record.status in OPEN_STATUSES
    mine = item.uploader_email.lower() == email
    return {
        "id": item.id, "name": item.name, "kind": item.kind, "mime": item.mime, "size": item.size,
        "pageCount": item.page_count, "selection": item.selection, "position": item.position,
        "uploaderEmail": item.uploader_email, "uploaderName": fs.display_name(item.uploader_email),
        "createdAt": item.created_at.isoformat(), "mine": mine,
        "canEdit": mutable and (mine or (record is not None and email == record.owner_email.lower()
                                         and record.status in (Record.STATUS_DRAFT, Record.STATUS_REJECTED))),
    }


def _list_payload(draft_id, request):
    email = fs.email_of(request.user)
    record = Record.objects.filter(draft_id=draft_id).first()
    rows = [_row(i, email, record) for i in _visible(draft_id, request)]
    return {"results": rows, "canAdd": _can_add(draft_id, email), "maxBytes": ev.MAX_BYTES, "maxFiles": ev.MAX_FILES,
            "allowed": sorted(ev.ALLOWED_EXTS)}


@api_view(["GET", "POST"])
@permission_classes([IsWorkspaceAuthenticated])
@parser_classes([MultiPartParser])
def funding_evidence_collection(request, draft_id):
    email = fs.email_of(request.user)
    if request.method == "GET":
        if not _can_view(draft_id, request):
            return _err("Bạn không có quyền xem phiếu này.", http.HTTP_403_FORBIDDEN)
        return Response(_list_payload(draft_id, request))
    if not _can_add(draft_id, email):
        return _err("Phiếu đã khóa hoặc bạn không được thêm minh chứng ở bước này.", http.HTTP_403_FORBIDDEN)
    upload = request.FILES.get("file")
    if not upload:
        return _err("Chưa chọn tệp.")
    if upload.size > ev.MAX_BYTES:
        return _err("Tệp vượt quá 50 MB.", http.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
    if upload.size == 0:
        return _err("Tệp rỗng.")
    name = (upload.name or "minh-chung").replace("\\", "/").split("/")[-1][:200]
    ext = ev.extension(name)
    if ext not in ev.ALLOWED_EXTS:
        return _err("Chỉ nhận PDF, ảnh (PNG, JPG, GIF, WebP, BMP), Word, Excel, PowerPoint, TXT, RTF, CSV.")
    data = upload.read()
    if not ev.sniff(data[:64], ext):
        return _err("Nội dung tệp không khớp với đuôi tệp.")
    if FundingEvidence.objects.filter(draft_id=draft_id).count() >= ev.MAX_FILES:
        return _err(f"Mỗi phiếu tối đa {ev.MAX_FILES} tệp minh chứng.")
    try:
        pdf = ev.to_pdf(data, ext)
        _, count = ev.read_pdf(pdf)
    except ev.EvidenceError as exc:
        return _err(str(exc))
    except Exception:
        logger.exception("Evidence conversion failed for %s", name)
        return _err("Không xử lý được tệp. Hãy thử lại hoặc đổi sang PDF/ảnh.")
    raw_name, source_name = ev.new_names(ext)
    folder = ev.storage_dir(draft_id)
    (folder / raw_name).write_bytes(data)
    (folder / source_name).write_bytes(pdf)
    with transaction.atomic():
        position = FundingEvidence.objects.filter(draft_id=draft_id).count()
        item = FundingEvidence.objects.create(
            draft_id=draft_id, uploader_email=email, name=name,
            kind="pdf" if ext == "pdf" else "image" if ext in ev.IMAGE_EXTS else "office",
            mime=(upload.content_type or "")[:100], size=len(data), page_count=count,
            raw_path=f"{draft_id}/{raw_name}", source_path=f"{draft_id}/{source_name}",
            selection=[{"page": n, "rect": None} for n in range(1, count + 1)] if count <= 20 else [],
            position=position)
    record = Record.objects.filter(draft_id=draft_id).first()
    return Response(_row(item, email, record), status=http.HTTP_201_CREATED)


def _item(draft_id, evidence_id, request):
    if not _can_view(draft_id, request):
        return None
    return _visible(draft_id, request).filter(pk=evidence_id).first()


@api_view(["PATCH", "DELETE"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_evidence_detail(request, draft_id, evidence_id):
    email = fs.email_of(request.user)
    item = _item(draft_id, evidence_id, request)
    if not item:
        return _err("Không tìm thấy tệp.", http.HTTP_404_NOT_FOUND)
    record = Record.objects.filter(draft_id=draft_id).first()
    if not _row(item, email, record)["canEdit"]:
        return _err("Bạn không sửa được tệp này (đã khóa hoặc do người khác tải lên).", http.HTTP_403_FORBIDDEN)
    if request.method == "DELETE":
        for rel in (item.raw_path, item.source_path):
            try:
                ev.abs_path(rel).unlink(missing_ok=True)
            except (OSError, ev.EvidenceError):
                logger.warning("Could not remove evidence file %s", rel)
        item.delete()
        return Response({"ok": True})
    try:
        item.selection = ev.clean_selection(request.data.get("selection", []), item.page_count)
    except ev.EvidenceError as exc:
        return _err(str(exc))
    item.save(update_fields=["selection"])
    return Response(_row(item, email, record))


@api_view(["GET"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_evidence_file(request, draft_id, evidence_id, variant):
    item = _item(draft_id, evidence_id, request)
    if not item:
        return _err("Không tìm thấy tệp.", http.HTTP_404_NOT_FOUND)
    try:
        path = ev.abs_path(item.raw_path if variant == "raw" else item.source_path)
        handle = open(path, "rb")
    except (OSError, ev.EvidenceError):
        return _err("Tệp không còn trên máy chủ.", http.HTTP_404_NOT_FOUND)
    if variant == "raw":
        content_type = mimetypes.guess_type(item.name)[0] or "application/octet-stream"
        response = FileResponse(handle, content_type=content_type)
        response["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(item.name)}"
    else:
        response = FileResponse(handle, content_type="application/pdf")
        response["Content-Disposition"] = "inline"
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, max-age=300"
    return response


def evidence_pdf(draft_id):
    """Bytes of the cropped evidence pages in order, or None."""
    items = []
    for item in FundingEvidence.objects.filter(draft_id=draft_id):
        try:
            items.append((ev.abs_path(item.source_path), item.selection))
        except ev.EvidenceError:
            continue
    return ev.build_evidence_pdf(items)


@api_view(["GET"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_evidence_combined(request, draft_id):
    if not _can_view(draft_id, request):
        return _err("Bạn không có quyền xem phiếu này.", http.HTTP_403_FORBIDDEN)
    email = fs.email_of(request.user)
    record = Record.objects.filter(draft_id=draft_id).first()
    if record is None or (record.status in (Record.STATUS_DRAFT, Record.STATUS_REJECTED) and email != record.owner_email.lower()):
        items = [(ev.abs_path(i.source_path), i.selection) for i in _visible(draft_id, request)]
        data = ev.build_evidence_pdf(items)
    else:
        data = evidence_pdf(draft_id)
    if not data:
        return HttpResponse(status=204)
    response = HttpResponse(data, content_type="application/pdf")
    response["Content-Disposition"] = "inline"
    response["Cache-Control"] = "private, no-store"
    return response


def purge_evidence(draft_id):
    for item in FundingEvidence.objects.filter(draft_id=draft_id):
        for rel in (item.raw_path, item.source_path):
            try:
                ev.abs_path(rel).unlink(missing_ok=True)
            except (OSError, ev.EvidenceError):
                logger.warning("Could not remove evidence file %s", rel)
    FundingEvidence.objects.filter(draft_id=draft_id).delete()
