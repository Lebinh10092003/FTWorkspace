"""API for the funding proposal signing workflow."""
import logging
import uuid

from django.db import transaction
from rest_framework import status as http
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from authentication.permissions import IsWorkspaceAuthenticated

from . import funding_signing as fs
from .funding_proposal import file_title
from .funding_numbering import change_funding_number
from .models import FundingProposalRecord as Record

logger = logging.getLogger(__name__)


def _err(message, code=http.HTTP_400_BAD_REQUEST, **extra):
    return Response({"error": message, **extra}, status=code)


def _signature_required():
    return Response({"error": "Cần thêm chữ ký trước khi ký. Vào Hồ sơ cá nhân để thêm chữ ký.",
                     "code": "signature_required"}, status=http.HTTP_400_BAD_REQUEST)


def _locked_record(draft_id):
    return Record.objects.select_for_update().filter(draft_id=draft_id).first()


@api_view(["GET"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_proposal_detail(request, draft_id):
    record = Record.objects.filter(draft_id=draft_id).first()
    if not record:
        return _err("Không tìm thấy phiếu.", http.HTTP_404_NOT_FOUND)
    if not fs.can_view(record, request):
        return _err("Bạn không có quyền xem phiếu này.", http.HTTP_403_FORBIDDEN)
    return Response(fs.public_state(record, request))


@api_view(["GET"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_proposal_approvers(request):
    return Response(fs.approver_options(fs.email_of(request.user)))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_proposal_submit(request, draft_id):
    from .views import _numbered_funding_proposal  # avoid a circular import

    email = fs.email_of(request.user)
    existing = Record.objects.filter(draft_id=draft_id).first()
    if existing and (existing.locked or existing.status == Record.STATUS_DONE):
        return _err("Phiếu đã được xác nhận và đang khóa. Hủy chữ ký nếu cần sửa.", http.HTTP_409_CONFLICT)
    if existing and existing.owner_email.lower() != email:
        return _err("Bản nháp này thuộc tài khoản khác.", http.HTTP_403_FORBIDDEN)
    image = fs.signature_image(email)
    if not image:
        return _signature_required()
    payload = dict(request.data) if isinstance(request.data, dict) else {}
    payload["draftId"] = str(draft_id)
    try:
        payload["fileTitle"] = file_title(payload)
    except ValueError as exc:
        return _err(str(exc))
    payload.pop("signatures", None)
    approver = str(payload.pop("approverEmail", "") or "").strip().lower()
    if approver and approver not in {a["email"] for a in fs.approver_options(email)["approvers"]}:
        return _err("Người duyệt không hợp lệ. Hãy chọn lại trong danh sách.")
    record, error = _numbered_funding_proposal(request, payload)
    if error:
        return error
    with transaction.atomic():
        record = Record.objects.select_for_update().get(pk=record.pk)
        if record.locked:
            return _err("Phiếu đã được xác nhận và đang khóa.", http.HTTP_409_CONFLICT)
        record.signatures = [fs.make_signature(record, fs.STEP_OWNER, email, image)]
        record.reject_reason = ""
        record.locked = True
        record.approver_email = approver
        manager = fs.manager_email(record)
        if manager:
            record.status = Record.STATUS_WAIT_MANAGER
        else:  # Head of a unit: signs both boxes and goes straight to accounting.
            record.signatures.append(fs.make_signature(record, fs.STEP_MANAGER, email, image))
            record.status = Record.STATUS_WAIT_ACCOUNTANT
        record.save(update_fields=["signatures", "reject_reason", "locked", "status", "approver_email", "updated_at"])
    logger.info("Funding proposal %s submitted by %s -> %s", record.draft_id, email, record.status)
    name = fs.display_name(email)
    if record.status == Record.STATUS_WAIT_MANAGER:
        fs.notify(record, kind="wait_manager", emails=[manager], title="Phiếu đề xuất kinh phí chờ bạn ký",
                  message=f"{name} đã xác nhận {fs.label(record)}. Vui lòng kiểm tra và ký.", severity="warning")
    else:
        fs.notify(record, kind="wait_accountant", emails=sorted(fs.accountant_emails()),
                  title="Phiếu đề xuất kinh phí chờ kế toán ký",
                  message=f"{name} đã xác nhận {fs.label(record)}. Vui lòng kiểm tra và ký.", severity="warning")
    return Response(fs.public_state(record, request))


def _follow_bndc_number(record, email):
    """Accountant signing: number = newest file number in BNDC + 1.

    A number the accountant already set by hand (edit log) is kept, and an
    unreachable Drive leaves the number untouched.
    """
    if any(e.get("email") == email and e.get("new_number") != e.get("old_number")
           for e in record.edit_log or []):
        return
    from .funding_archive import next_drive_number
    from .models import FundingProposalRecord
    number = next_drive_number()
    if not number or number == record.sequence_number:
        return
    while FundingProposalRecord.objects.filter(sequence_number=number).exclude(pk=record.pk).exists():
        number += 1
    old = record.document_number
    change_funding_number(record, number)
    payload = dict(record.payload or {})
    payload["documentNumber"] = record.document_number
    record.payload = payload
    new_hash = fs.content_hash(payload)
    record.signatures = [{**sig, "content_hash": new_hash} for sig in record.signatures or []]
    record.edit_log = [*(record.edit_log or []), {
        "email": email, "name": fs.display_name(email), "at": fs.timezone.now().isoformat(),
        "changes": ["documentNumber"], "old_number": old, "new_number": record.document_number,
        "note": "Tự lấy theo số mới nhất trong BNDC + 1"}]
    record.save(update_fields=["payload", "signatures", "edit_log", "updated_at"])


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_proposal_sign(request, draft_id):
    email = fs.email_of(request.user)
    with transaction.atomic():
        record = _locked_record(draft_id)
        if not record:
            return _err("Không tìm thấy phiếu.", http.HTTP_404_NOT_FOUND)
        step = fs.expected_step(record)
        if step is None:
            if record.status == Record.STATUS_DONE and fs.has_signed(record, email):
                return _err("Phiếu đã đủ chữ ký.", http.HTTP_400_BAD_REQUEST)
            return _err("Phiếu không ở bước chờ ký.", http.HTTP_409_CONFLICT)
        if not fs.is_expected_signer(record, email):
            if fs.has_signed(record, email):
                return _err("Bạn đã ký phiếu này rồi.", http.HTTP_400_BAD_REQUEST)
            return _err("Chưa đến lượt hoặc bạn không phải người ký ở bước này.", http.HTTP_403_FORBIDDEN)
        if any(s.get("step") == step for s in record.signatures or []):
            return _err("Bước này đã được ký.", http.HTTP_400_BAD_REQUEST)
        image = fs.signature_image(email)
        if not image:
            return _signature_required()
        if step == fs.STEP_ACCOUNTANT:
            _follow_bndc_number(record, email)
        record.signatures = [*record.signatures, fs.make_signature(record, step, email, image)]
        record.status = Record.STATUS_WAIT_ACCOUNTANT if step == fs.STEP_MANAGER else Record.STATUS_DONE
        record.save(update_fields=["signatures", "status", "updated_at"])
    logger.info("Funding proposal %s signed step %s by %s -> %s", record.draft_id, step, email, record.status)
    name = fs.display_name(email)
    if record.status == Record.STATUS_WAIT_ACCOUNTANT:
        fs.notify(record, kind="wait_accountant", emails=sorted(fs.accountant_emails()),
                  title="Phiếu đề xuất kinh phí chờ kế toán ký",
                  message=f"{name} đã ký {fs.label(record)}. Vui lòng kiểm tra và ký.", severity="warning")
    else:
        fs.notify(record, kind="done", emails=[record.owner_email],
                  title="Phiếu đề xuất kinh phí đã đủ chữ ký",
                  message=f"{fs.label(record)} đã được {name} ký. Kế toán sẽ in hoặc lưu lên BNDC.", severity="success")
    return Response(fs.public_state(record, request))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_proposal_proxy_sign(request, draft_id):
    """Owner (allow-listed) signs the manager box with the manager's saved signature."""
    email = fs.email_of(request.user)
    with transaction.atomic():
        record = _locked_record(draft_id)
        if not record:
            return _err("Không tìm thấy phiếu.", http.HTTP_404_NOT_FOUND)
        if not fs.can_proxy_sign(record, email):
            return _err("Bạn không được ký thay ở bước này.", http.HTTP_403_FORBIDDEN)
        manager = fs.manager_email(record)
        image = fs.signature_image(manager)
        if not image:
            return _err("Phụ trách bộ phận chưa lưu chữ ký trong hồ sơ.")
        record.signatures = [*record.signatures, fs.make_signature(
            record, fs.STEP_MANAGER, manager, image, proxy_by=email)]
        record.status = Record.STATUS_WAIT_ACCOUNTANT
        record.save(update_fields=["signatures", "status", "updated_at"])
    logger.warning("Funding proposal %s: %s signed the manager box on behalf of %s", record.draft_id, email, manager)
    name, manager_name = fs.display_name(email), fs.display_name(manager)
    fs.notify(record, kind="wait_accountant", emails=sorted(fs.accountant_emails()),
              title="Phiếu đề xuất kinh phí chờ kế toán ký",
              message=f"{name} đã ký thay {manager_name} (đã được đồng ý) cho {fs.label(record)}. Vui lòng kiểm tra và ký.",
              severity="warning")
    fs.notify(record, kind="proxy_signed", emails=[manager], title="Phiếu của bạn đã được ký thay",
              message=f"{name} đã ký thay bạn cho {fs.label(record)}. Nếu không đồng ý, báo kế toán từ chối phiếu.",
              severity="info")
    return Response(fs.public_state(record, request))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_proposal_accountant_proxy_sign(request, draft_id):
    """Allow-listed person signs the accountant box with the accountant's saved signature."""
    email = fs.email_of(request.user)
    with transaction.atomic():
        record = _locked_record(draft_id)
        if not record:
            return _err("Không tìm thấy phiếu.", http.HTTP_404_NOT_FOUND)
        if not fs.can_accountant_proxy_sign(record, email):
            return _err("Bạn không được ký thay kế toán ở bước này.", http.HTTP_403_FORBIDDEN)
        accountant = next((a for a in sorted(fs.accountant_emails()) if fs.signature_image(a)), None)
        if not accountant:
            return _err("Kế toán chưa lưu chữ ký trong hồ sơ.")
        record.signatures = [*record.signatures, fs.make_signature(
            record, fs.STEP_ACCOUNTANT, accountant, fs.signature_image(accountant), proxy_by=email)]
        record.status = Record.STATUS_DONE
        record.save(update_fields=["signatures", "status", "updated_at"])
    logger.warning("Funding proposal %s: %s signed the accountant box on behalf of %s", record.draft_id, email, accountant)
    name, acc_name = fs.display_name(email), fs.display_name(accountant)
    fs.notify(record, kind="done", emails=[record.owner_email, accountant], title="Phiếu đề xuất kinh phí đã đủ chữ ký",
              message=f"{name} đã ký thay {acc_name} (theo nhờ của kế toán) cho {fs.label(record)}.", severity="warning")
    return Response(fs.public_state(record, request))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_proposal_reject(request, draft_id):
    email = fs.email_of(request.user)
    reason = " ".join(str((request.data or {}).get("reason") or "").split())
    if not reason:
        return _err("Vui lòng nhập lý do từ chối.")
    with transaction.atomic():
        record = _locked_record(draft_id)
        if not record:
            return _err("Không tìm thấy phiếu.", http.HTTP_404_NOT_FOUND)
        if fs.expected_step(record) is None:
            return _err("Phiếu không ở bước chờ ký.", http.HTTP_409_CONFLICT)
        if not fs.is_expected_signer(record, email):
            return _err("Bạn không phải người ký ở bước này.", http.HTTP_403_FORBIDDEN)
        record.status = Record.STATUS_REJECTED
        record.reject_reason = reason[:2000]
        record.signatures = []
        record.locked = False
        record.save(update_fields=["status", "reject_reason", "signatures", "locked", "updated_at"])
    logger.info("Funding proposal %s rejected by %s: %s", record.draft_id, email, reason)
    fs.notify(record, kind="rejected", emails=[record.owner_email], title="Phiếu đề xuất kinh phí bị từ chối",
              message=f"{fs.display_name(email)} từ chối {fs.label(record)}. Lý do: {reason}", severity="urgent")
    return Response(fs.public_state(record, request))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_proposal_revoke(request, draft_id):
    email = fs.email_of(request.user)
    with transaction.atomic():
        record = _locked_record(draft_id)
        if not record:
            return _err("Không tìm thấy phiếu.", http.HTTP_404_NOT_FOUND)
        if record.owner_email.lower() != email:
            return _err("Chỉ người lập phiếu được hủy chữ ký.", http.HTTP_403_FORBIDDEN)
        if record.status == Record.STATUS_DRAFT:
            return _err("Phiếu chưa có chữ ký.")
        removed = [s.get("email") for s in record.signatures or []]
        record.signatures = []
        record.status = Record.STATUS_DRAFT
        record.locked = False
        record.reject_reason = ""
        record.save(update_fields=["signatures", "status", "locked", "reject_reason", "updated_at"])
    logger.info("Funding proposal %s: %s revoked signatures %s", record.draft_id, email, removed)
    return Response(fs.public_state(record, request))


def _diff_summary(old, new):
    keys = sorted(k for k in set(old) | set(new) if k not in fs.NON_CONTENT_KEYS and old.get(k) != new.get(k))
    return keys[:30]


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_proposal_edit(request, draft_id):
    """Accountant / Mrs Phuong fix content and number of a proposal in signing."""
    email = fs.email_of(request.user)
    body = dict(request.data) if isinstance(request.data, dict) else {}
    number_text = str(body.pop("documentNumber", "") or "").split("/")[0].strip()
    with transaction.atomic():
        record = _locked_record(draft_id)
        if not record:
            return _err("Không tìm thấy phiếu.", http.HTTP_404_NOT_FOUND)
        if not fs.can_edit(record, email):
            return _err("Bạn không được sửa phiếu này ở bước hiện tại.", http.HTTP_403_FORBIDDEN)
        old = dict(record.payload or {})
        new = {k: v for k, v in body.items() if k not in ("signatures", "driveUrl")}
        new["draftId"] = str(draft_id)
        try:
            new["fileTitle"] = file_title(new)
        except ValueError as exc:
            return _err(str(exc))
        changed = _diff_summary(old, new)
        old_number = record.document_number
        if number_text:
            if not number_text.isdigit():
                return _err("Số phiếu phải là số nguyên dương.")
            try:
                change_funding_number(record, int(number_text))
            except ValueError as exc:
                return _err(str(exc))
        if record.document_number != old_number:
            changed.append("documentNumber")
        if not changed:
            return Response(fs.public_state(record, request))
        new["documentNumber"] = record.document_number
        record.payload = new
        record.file_title = str(new.get("fileTitle") or record.file_title)
        record.proposer = str(new.get("proposer") or record.proposer)
        record.project = str(new.get("project") or new.get("purpose") or record.project)
        record.purpose = str(new.get("purpose") or "")
        new_hash = fs.content_hash(new)
        record.signatures = [{**sig, "content_hash": new_hash} for sig in record.signatures or []]
        record.edit_log = [*(record.edit_log or []), {
            "email": email, "name": fs.display_name(email),
            "at": fs.timezone.now().isoformat(), "changes": changed,
            "old_number": old_number, "new_number": record.document_number,
        }]
        record.save(update_fields=["payload", "file_title", "proposer", "project", "purpose",
                                   "signatures", "edit_log", "updated_at"])
    logger.warning("Funding proposal %s edited by %s: %s", record.draft_id, email, changed)
    editor = fs.display_name(email)
    others = {record.owner_email.lower(), fs.manager_email(record), *fs.accountant_emails()} - {email, ""}
    fs.notify(record, kind="edited", emails=sorted(others), title="Phiếu đề xuất kinh phí được chỉnh sửa",
              message=f"{editor} đã chỉnh sửa {fs.label(record)} (mục: {', '.join(changed[:6])}).", severity="info")
    return Response(fs.public_state(record, request))


@api_view(["PUT"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_proposal_draft(request, draft_id):
    """Keep an unsigned draft on the server so several drafts can coexist."""
    email = fs.email_of(request.user)
    body = dict(request.data) if isinstance(request.data, dict) else {}
    if not fs.has_content(body):
        return _err("Bản nháp trống.")
    with transaction.atomic():
        record, _ = Record.objects.select_for_update().get_or_create(
            draft_id=draft_id, defaults={"owner_email": email})
        if record.owner_email.lower() != email:
            return _err("Bản nháp này thuộc tài khoản khác.", http.HTTP_403_FORBIDDEN)
        if record.locked or record.status not in (Record.STATUS_DRAFT, Record.STATUS_REJECTED):
            return _err("Phiếu đã gửi duyệt, không ghi đè bằng bản nháp.", http.HTTP_409_CONFLICT)
        body["draftId"] = str(draft_id)
        body.pop("signatures", None)
        body.pop("driveUrl", None)
        if record.document_number:
            body["documentNumber"] = record.document_number
        record.payload = body
        record.proposer = str(body.get("proposer") or "")[:255]
        record.project = str(body.get("project") or body.get("purpose") or "")[:255]
        record.purpose = str(body.get("purpose") or "")
        record.file_title = str(body.get("fileTitle") or "")[:255]
        record.save(update_fields=["payload", "proposer", "project", "purpose", "file_title", "updated_at"])
    return Response({"ok": True, "updatedAt": record.updated_at})


@api_view(["DELETE"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_proposal_delete(request, draft_id):
    email = fs.email_of(request.user)
    with transaction.atomic():
        record = _locked_record(draft_id)
        if not record:
            return _err("Không tìm thấy phiếu.", http.HTTP_404_NOT_FOUND)
        if record.owner_email.lower() != email:
            return _err("Chỉ người lập được xóa nháp.", http.HTTP_403_FORBIDDEN)
        if record.status not in (Record.STATUS_DRAFT, Record.STATUS_REJECTED):
            return _err("Chỉ xóa được nháp hoặc phiếu bị từ chối. Phiếu đang chờ ký thì thu hồi chữ ký trước.", http.HTTP_409_CONFLICT)
        record.delete()
        from .funding_evidence_views import purge_evidence
        purge_evidence(draft_id)
    return Response({"ok": True})


@api_view(["GET"])
@permission_classes([IsWorkspaceAuthenticated])
def funding_proposal_list(request):
    """Proposals the user may open: own, waiting for them, or (accountant/admin) all submitted."""
    email = fs.email_of(request.user)
    rows = []
    for r in Record.objects.order_by("-updated_at")[:500]:
        mine = r.owner_email.lower() == email
        if not mine and r.status == Record.STATUS_DRAFT:
            continue
        if not (mine or fs.can_view(r, request)):
            continue
        rows.append({
            "draftId": str(r.draft_id), "documentNumber": r.document_number, "status": r.status,
            "project": r.project or r.purpose[:80], "proposer": r.proposer,
            "ownerEmail": r.owner_email, "ownerName": fs.display_name(r.owner_email),
            "mine": mine, "updatedAt": r.updated_at.isoformat(),
            "total": (r.payload or {}).get("adjustedTotal") or r.total_amount,
            "actionable": bool((fs.is_expected_signer(r, email) and fs.expected_step(r)) or fs.can_edit(r, email)),
        })
    return Response({"results": rows})
