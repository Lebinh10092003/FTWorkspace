"""Signing workflow rules for funding proposals (no HTTP here)."""
import base64
import hashlib
import json
import logging

from django.conf import settings
from django.utils import timezone

from authentication.models import UserProfile, UserSignature
from authentication.notifications import notify_workspace
from authentication.permissions import request_role

from .models import FundingProposalRecord as Record

logger = logging.getLogger(__name__)

STEP_OWNER, STEP_MANAGER, STEP_ACCOUNTANT = 1, 2, 3
LOCKED_STATUSES = (Record.STATUS_WAIT_MANAGER, Record.STATUS_WAIT_ACCOUNTANT, Record.STATUS_DONE)
# Keys that do not change what the form says.
NON_CONTENT_KEYS = {"draftId", "numberingMode", "documentNumber", "fileTitle", "driveUrl"}


def accountant_emails():
    return {str(e).strip().lower() for e in getattr(settings, "FUNDING_ACCOUNTANT_EMAILS", []) if str(e).strip()}


def email_of(user):
    return str(getattr(user, "email", "") or "").strip().lower()


def is_accountant(email):
    return str(email or "").strip().lower() in accountant_emails()


def proxy_signer_emails():
    return {str(e).strip().lower() for e in getattr(settings, "FUNDING_PROXY_SIGNER_EMAILS", []) if str(e).strip()}


def can_proxy_sign(record, email):
    """Owner on the proxy list may sign the manager box while the manager is away."""
    manager = manager_email(record)
    return (record.status == Record.STATUS_WAIT_MANAGER and bool(manager) and email in proxy_signer_emails()
            and email == record.owner_email.lower() and email != manager
            and not any(s.get("step") == STEP_MANAGER for s in record.signatures or []))


def accountant_proxy_emails():
    return {str(e).strip().lower() for e in getattr(settings, "FUNDING_ACCOUNTANT_PROXY_EMAILS", []) if str(e).strip()}


def can_accountant_proxy_sign(record, email):
    """Allow-listed person signs the accountant box with the accountant's saved signature (at her request)."""
    return (record.status == Record.STATUS_WAIT_ACCOUNTANT and email in accountant_proxy_emails()
            and not is_accountant(email)
            and not any(s.get("step") == STEP_ACCOUNTANT for s in record.signatures or []))


EDITABLE_STATUSES = (Record.STATUS_WAIT_MANAGER, Record.STATUS_WAIT_ACCOUNTANT)


def can_edit(record, email):
    """Fix a proposal in place (amounts, number) without revoking signatures.

    Accountants while it waits for them; the allow-listed owner (Mrs Phuong)
    while it waits for the manager or the accountant. Every edit is logged.
    """
    if record.status not in EDITABLE_STATUSES:
        return False
    if is_accountant(email) and record.status == Record.STATUS_WAIT_ACCOUNTANT:
        return True
    return email in proxy_signer_emails() and email == record.owner_email.lower()


def is_admin(request):
    return request_role(request) == "ADMIN"


def content_hash(payload):
    data = {k: v for k, v in (payload or {}).items() if k not in NON_CONTENT_KEYS}
    text = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def has_content(payload):
    return any(k not in NON_CONTENT_KEYS for k in (payload or {}))


def owner_profile(record):
    return UserProfile.objects.filter(email__iexact=record.owner_email).select_related("manager").first()


def approver_emails():
    return [str(e).strip().lower() for e in getattr(settings, "FUNDING_APPROVER_EMAILS", []) if str(e).strip()]


def own_manager_email(owner_email):
    profile = UserProfile.objects.filter(email__iexact=owner_email).select_related("manager").first()
    manager = profile.manager if profile else None
    return str(manager.email).strip().lower() if manager else ""


def approver_options(owner_email):
    """Who the owner may pick: configured leaders plus their own manager, never themselves."""
    owner = str(owner_email or "").strip().lower()
    default = own_manager_email(owner)
    emails = [e for e in dict.fromkeys([default, *approver_emails()]) if e and e != owner]
    return {"defaultEmail": default, "approvers": [{"email": e, "name": display_name(e)} for e in emails]}


def manager_email(record):
    if record.approver_email:
        return record.approver_email.strip().lower()
    profile = owner_profile(record)
    manager = profile.manager if profile else None
    return str(manager.email).strip().lower() if manager else ""


def expected_step(record):
    return {Record.STATUS_WAIT_MANAGER: STEP_MANAGER, Record.STATUS_WAIT_ACCOUNTANT: STEP_ACCOUNTANT}.get(record.status)


def is_expected_signer(record, email):
    step = expected_step(record)
    if step == STEP_MANAGER:
        return bool(email) and email == manager_email(record)
    if step == STEP_ACCOUNTANT:
        return is_accountant(email)
    return False


def has_signed(record, email):
    return any(s.get("email") == email for s in record.signatures or [])


def can_view(record, request):
    email = email_of(request.user)
    return (is_admin(request) or email == record.owner_email.lower() or has_signed(record, email)
            or is_accountant(email) or email == manager_email(record))


def display_name(email):
    sig = UserSignature.objects.filter(user__email__iexact=email).first()
    if sig and sig.full_name:
        return sig.full_name
    profile = UserProfile.objects.filter(email__iexact=email).first()
    return (profile.name if profile and profile.name else email)


def make_signature(record, step, email, image_png, name=None, proxy_by=None):
    data = {
        "step": step, "email": email, "name": name or display_name(email),
        "signed_at": timezone.now().isoformat(),
        "content_hash": content_hash(record.payload),
        "image": base64.b64encode(image_png).decode("ascii"),
    }
    if proxy_by:
        data["proxy_by"] = proxy_by
    return data


def signature_image(email):
    sig = UserSignature.objects.filter(user__email__iexact=email).first()
    return bytes(sig.image_png) if sig else None


def action_url(record):
    return f"/administration/funding-proposal?draft={record.draft_id}"


def notify(record, *, kind, emails, title, message, severity="info"):
    emails = [e for e in emails if e]
    if not emails:
        return
    stamp = timezone.localtime().strftime("%H:%M %d/%m/%Y")
    notify_workspace(
        event_key=f"funding-proposal:{record.draft_id}:{kind}:{timezone.now().timestamp()}",
        title=title, message=f"{message} ({stamp})", severity=severity,
        category="funding-proposal", action_url=action_url(record), target_emails=emails,
    )


def label(record):
    number = record.document_number or "chưa có số"
    return f"Phiếu đề xuất kinh phí {number} — {record.project or record.proposer}"


def public_signatures(record, viewer_email):
    """Name and time for everyone; the image only to its own signer."""
    out = []
    for s in record.signatures or []:
        item = {k: s.get(k, "") for k in ("step", "email", "name", "signed_at", "proxy_by")}
        if s.get("email") == viewer_email:
            item["image"] = "data:image/png;base64," + s.get("image", "")
        out.append(item)
    return out


def suggested_number(record, email):
    """Accountant only: newest number in the BNDC folder plus one."""
    if not (is_accountant(email) and record.status == Record.STATUS_WAIT_ACCOUNTANT):
        return None
    from .funding_archive import next_drive_number
    return next_drive_number()


def public_state(record, request):
    email = email_of(request.user)
    owner = email == record.owner_email.lower()
    expected = is_expected_signer(record, email) and not any(
        s.get("step") == expected_step(record) for s in record.signatures or [])
    return {
        "draftId": str(record.draft_id), "documentNumber": record.document_number,
        "status": record.status, "locked": record.locked, "rejectReason": record.reject_reason,
        "signatures": public_signatures(record, email),
        "ownerEmail": record.owner_email, "ownerName": display_name(record.owner_email),
        "managerEmail": manager_email(record), "managerName": display_name(manager_email(record)) if manager_email(record) else "",
        "driveUrl": record.drive_url, "savedToDriveAt": record.saved_to_drive_at,
        "payload": record.payload, "fileTitle": record.file_title,
        "isOwner": owner,
        "canSign": expected, "canReject": expected,
        "canProxySign": can_proxy_sign(record, email),
        "canAccountantProxySign": can_accountant_proxy_sign(record, email),
        "canEdit": can_edit(record, email), "suggestedNumber": suggested_number(record, email),
        "editLog": record.edit_log or [],
        "canDelete": owner and record.status in (Record.STATUS_DRAFT, Record.STATUS_REJECTED),
        "proxyManagerName": display_name(manager_email(record)) if manager_email(record) else "",
        "canRevoke": owner and record.status != Record.STATUS_DRAFT,
        "canArchive": record.status == Record.STATUS_DONE and (is_accountant(email) or is_admin(request)),
        "canPrint": can_view(record, request),
    }
