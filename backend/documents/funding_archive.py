"""Store a generated Word/PDF file directly in the funding proposal Drive folder."""
import os
import re
import time
from io import BytesIO

from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseUpload

from authentication.models import SystemConfig
from integrations.google_sheets import build_google_credentials

FOLDER_ID = "19lI4Pb31gQodj0yyZjV3g8Md_OePgffv"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _service():
    main = SystemConfig.objects.filter(key="main").first()
    data = main.data if main and isinstance(main.data, dict) else {}
    credentials = build_google_credentials(
        main.last_google_access_token if main else None,
        data,
        scopes=["https://www.googleapis.com/auth/drive.file"],
    )
    return build("drive", "v3", credentials=credentials, cache_discovery=False)


PDF_TYPE = "application/pdf"
GDOC_TYPE = "application/vnd.google-apps.document"


def docx_to_pdf(service, content, folder_id=""):
    """Convert Word bytes to PDF through a temporary Google Doc (deleted after)."""
    temp = service.files().create(
        body={"name": "tmp-funding-convert", "mimeType": GDOC_TYPE,
              **({"parents": [folder_id]} if folder_id else {})},
        media_body=MediaIoBaseUpload(BytesIO(content), mimetype=DOCX_TYPE, resumable=False),
        fields="id", supportsAllDrives=True,
    ).execute()
    try:
        return service.files().export(fileId=temp["id"], mimeType=PDF_TYPE).execute()
    finally:
        try:
            # Service account không có quyền xóa vĩnh viễn trong BNDC, chỉ bỏ vào thùng rác.
            service.files().update(
                fileId=temp["id"], body={"trashed": True}, supportsAllDrives=True,
            ).execute()
        except Exception:
            pass


def convert_office_to_pdf(content, google_type, source_mime):
    """Word/Excel/PowerPoint/... bytes -> PDF through a temporary Google file (trashed after)."""
    service = _service()
    folder_id = os.getenv("FUNDING_PROPOSAL_DRIVE_FOLDER_ID", FOLDER_ID).strip() or FOLDER_ID
    temp = service.files().create(
        body={"name": "tmp-evidence-convert", "mimeType": google_type, "parents": [folder_id]},
        media_body=MediaIoBaseUpload(BytesIO(content), mimetype=source_mime, resumable=False),
        fields="id", supportsAllDrives=True,
    ).execute()
    try:
        return service.files().export(fileId=temp["id"], mimeType=PDF_TYPE).execute()
    finally:
        try:
            service.files().update(fileId=temp["id"], body={"trashed": True}, supportsAllDrives=True).execute()
        except Exception:
            pass


def save_proposal(*, draft_id, filename, content, file_id="", as_pdf=False, extra_pdf=None):
    service = _service()
    mimetype = DOCX_TYPE
    folder_id = os.getenv("FUNDING_PROPOSAL_DRIVE_FOLDER_ID", FOLDER_ID).strip() or FOLDER_ID
    if as_pdf:
        # File tạm phải nằm trong thư mục BNDC: service account không có dung lượng riêng.
        content = docx_to_pdf(service, content, folder_id)
        if extra_pdf:
            from .funding_evidence import append_pdf
            content = append_pdf(content, extra_pdf)
        mimetype = PDF_TYPE
        filename = os.path.splitext(filename)[0] + ".pdf"
    media = MediaIoBaseUpload(BytesIO(content), mimetype=mimetype, resumable=False)
    fields = "id,webViewLink"
    if file_id:
        result = service.files().update(
            fileId=file_id, body={"name": filename, "mimeType": mimetype}, media_body=media,
            fields=fields, supportsAllDrives=True,
        ).execute()
    else:
        # A retry after a successful Drive upload but failed database response
        # reuses the file rather than creating another copy.
        found = service.files().list(
            q=(f"appProperties has {{ key='fundingDraftId' and value='{draft_id}' }} "
               f"and '{folder_id}' in parents and trashed = false"),
            fields="files(id)", supportsAllDrives=True, includeItemsFromAllDrives=True,
        ).execute().get("files", [])
        existing = found[0]["id"] if found else ""
        if existing:
            result = service.files().update(
                fileId=existing, body={"name": filename, "mimeType": mimetype}, media_body=media,
                fields=fields, supportsAllDrives=True,
            ).execute()
        else:
            result = service.files().create(
                body={"name": filename, "parents": [folder_id],
                      "appProperties": {"fundingDraftId": str(draft_id)}},
                media_body=media, fields=fields, supportsAllDrives=True,
            ).execute()
    saved_id = result["id"]
    return saved_id, result.get("webViewLink") or f"https://drive.google.com/file/d/{saved_id}/view"


_NUMBER_RE = re.compile(r"^\s*(\d{1,5})\s*[.\-_)]")
_latest_cache = {"at": 0.0, "value": None}


def _folder_id():
    return os.getenv("FUNDING_PROPOSAL_DRIVE_FOLDER_ID", FOLDER_ID).strip() or FOLDER_ID


def latest_drive_number(*, max_age=30):
    """Largest leading number ("21. ...") among files in the BNDC proposal folder.

    Returns None when the folder cannot be read or holds no numbered file; the
    caller then keeps the number the proposal already has.
    """
    now = time.monotonic()
    if _latest_cache["value"] is not None and now - _latest_cache["at"] < max_age:
        return _latest_cache["value"]
    try:
        main = SystemConfig.objects.filter(key="main").first()
        data = main.data if main and isinstance(main.data, dict) else {}
        credentials = build_google_credentials(
            main.last_google_access_token if main else None, data,
            scopes=["https://www.googleapis.com/auth/drive.readonly"],
        )
        service = build("drive", "v3", credentials=credentials, cache_discovery=False)
        best, token = None, None
        while True:
            page = service.files().list(
                q=f"'{_folder_id()}' in parents and trashed = false",
                fields="nextPageToken,files(name)", pageSize=1000, pageToken=token,
                supportsAllDrives=True, includeItemsFromAllDrives=True,
            ).execute()
            for item in page.get("files", []):
                match = _NUMBER_RE.match(item.get("name") or "")
                if match:
                    best = max(best or 0, int(match.group(1)))
            token = page.get("nextPageToken")
            if not token:
                break
    except Exception:  # noqa: BLE001 - Drive being unreachable must not block signing
        return None
    _latest_cache.update(at=now, value=best)
    return best


def next_drive_number():
    latest = latest_drive_number()
    return latest + 1 if latest else None
