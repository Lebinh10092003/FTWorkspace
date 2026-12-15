"""Supporting documents (minh chứng) for a funding proposal.

Every upload is kept untouched (`raw`) and also stored as a PDF (`source`).
The sender then picks pages / regions of that PDF; those are the pages that
follow the signature sheet in the archived PDF and in the print preview.
"""
import os
import uuid
from io import BytesIO
from pathlib import Path

from django.conf import settings
from pypdf import PdfReader, PdfWriter
from pypdf.generic import RectangleObject

MAX_BYTES = 50 * 1024 * 1024
MAX_FILES = 20
MAX_PAGES = 300
A4 = (595.28, 841.89)

IMAGE_EXTS = {"png", "jpg", "jpeg", "gif", "webp", "bmp"}
# extension -> (Google Workspace type used for the conversion, source mime)
OFFICE = {
    "docx": ("application/vnd.google-apps.document", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "doc": ("application/vnd.google-apps.document", "application/msword"),
    "odt": ("application/vnd.google-apps.document", "application/vnd.oasis.opendocument.text"),
    "rtf": ("application/vnd.google-apps.document", "application/rtf"),
    "txt": ("application/vnd.google-apps.document", "text/plain"),
    "xlsx": ("application/vnd.google-apps.spreadsheet", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "xls": ("application/vnd.google-apps.spreadsheet", "application/vnd.ms-excel"),
    "ods": ("application/vnd.google-apps.spreadsheet", "application/vnd.oasis.opendocument.spreadsheet"),
    "csv": ("application/vnd.google-apps.spreadsheet", "text/csv"),
    "pptx": ("application/vnd.google-apps.presentation", "application/vnd.openxmlformats-officedocument.presentationml.presentation"),
    "ppt": ("application/vnd.google-apps.presentation", "application/vnd.ms-powerpoint"),
    "odp": ("application/vnd.google-apps.presentation", "application/vnd.oasis.opendocument.presentation"),
}
ALLOWED_EXTS = {"pdf"} | IMAGE_EXTS | set(OFFICE)


class EvidenceError(ValueError):
    pass


def storage_dir(draft_id):
    root = Path(getattr(settings, "FUNDING_EVIDENCE_ROOT", None) or (Path(settings.BASE_DIR) / "storage" / "funding_evidence"))
    path = root / str(draft_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def abs_path(rel):
    root = Path(getattr(settings, "FUNDING_EVIDENCE_ROOT", None) or (Path(settings.BASE_DIR) / "storage" / "funding_evidence"))
    path = (root / rel).resolve()
    if root.resolve() not in path.parents:
        raise EvidenceError("Đường dẫn tệp không hợp lệ.")
    return path


def extension(name):
    return os.path.splitext(name or "")[1].lower().lstrip(".")


def sniff(head, ext):
    """Reject files whose bytes do not match the claimed extension."""
    if ext == "pdf":
        return head.lstrip(b"\x00\r\n ")[:5] == b"%PDF-"
    if ext == "png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in ("jpg", "jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if ext == "gif":
        return head[:6] in (b"GIF87a", b"GIF89a")
    if ext == "webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if ext == "bmp":
        return head[:2] == b"BM"
    if ext in ("docx", "xlsx", "pptx", "odt", "ods", "odp"):
        return head.startswith(b"PK\x03\x04")
    if ext in ("doc", "xls", "ppt"):
        return head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    if ext == "rtf":
        return head.lstrip().startswith(b"{\\rtf")
    if ext in ("txt", "csv"):
        return b"\x00" not in head
    return False


def image_to_pdf(data):
    from PIL import Image, ImageOps

    Image.MAX_IMAGE_PIXELS = 120_000_000
    try:
        image = Image.open(BytesIO(data))
        image.load()
    except Exception as exc:
        raise EvidenceError("Không đọc được ảnh. Hãy thử ảnh khác.") from exc
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA", "P"):
        rgba = image.convert("RGBA")
        flat = Image.new("RGB", rgba.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.split()[3])
        image = flat
    elif image.mode != "RGB":
        image = image.convert("RGB")
    width, height = image.size
    # Pick a resolution that makes the page at most A4 in points.
    dpi = max(width * 72 / A4[0], height * 72 / A4[1], 72)
    out = BytesIO()
    image.save(out, "PDF", resolution=dpi, quality=90)
    return out.getvalue()


def to_pdf(data, ext):
    """Return PDF bytes for any allowed upload."""
    if ext == "pdf":
        return data
    if ext in IMAGE_EXTS:
        return image_to_pdf(data)
    if ext in OFFICE:
        from .funding_archive import convert_office_to_pdf

        try:
            return convert_office_to_pdf(data, *OFFICE[ext])
        except Exception as exc:
            raise EvidenceError("Chưa chuyển được tài liệu sang PDF. Hãy thử lại hoặc tải lên bản PDF/ảnh.") from exc
    raise EvidenceError("Định dạng này chưa được hỗ trợ.")


def read_pdf(data):
    try:
        reader = PdfReader(BytesIO(data), strict=False)
        if reader.is_encrypted:
            raise EvidenceError("PDF đang đặt mật khẩu. Hãy mở khóa rồi tải lại.")
        count = len(reader.pages)
    except EvidenceError:
        raise
    except Exception as exc:
        raise EvidenceError("Không đọc được tệp PDF (có thể bị hỏng).") from exc
    if count < 1:
        raise EvidenceError("Tệp không có trang nào.")
    if count > MAX_PAGES:
        raise EvidenceError(f"Tệp quá {MAX_PAGES} trang. Hãy tách nhỏ rồi tải lên.")
    return reader, count


def clean_selection(selection, page_count):
    """Validate [{page, rect}] coming from the browser."""
    if not isinstance(selection, list) or len(selection) > 200:
        raise EvidenceError("Danh sách trang/vùng chọn không hợp lệ.")
    cleaned = []
    for item in selection:
        if not isinstance(item, dict):
            raise EvidenceError("Danh sách trang/vùng chọn không hợp lệ.")
        try:
            page = int(item.get("page"))
        except (TypeError, ValueError):
            raise EvidenceError("Số trang không hợp lệ.")
        if not 1 <= page <= page_count:
            raise EvidenceError(f"Trang {page} không tồn tại (tệp có {page_count} trang).")
        rect = item.get("rect")
        if rect is not None:
            try:
                x0, y0, x1, y1 = (float(v) for v in rect)
            except (TypeError, ValueError):
                raise EvidenceError("Vùng cắt không hợp lệ.")
            x0, x1 = sorted((min(max(x0, 0.0), 1.0), min(max(x1, 0.0), 1.0)))
            y0, y1 = sorted((min(max(y0, 0.0), 1.0), min(max(y1, 0.0), 1.0)))
            if x1 - x0 < 0.02 or y1 - y0 < 0.02:
                raise EvidenceError("Vùng cắt quá nhỏ.")
            rect = [round(x0, 5), round(y0, 5), round(x1, 5), round(y1, 5)]
        cleaned.append({"page": page, "rect": rect})
    return cleaned


def _crop_page(writer, page, rect):
    """Append `page` to writer, cropped to `rect` (fractions, origin top-left)."""
    added = writer.add_page(page)
    added.transfer_rotation_to_content()
    box = added.mediabox
    left, bottom, right, top = float(box.left), float(box.bottom), float(box.right), float(box.top)
    width, height = right - left, top - bottom
    if rect:
        x0, y0, x1, y1 = rect
        new = RectangleObject([left + x0 * width, top - y1 * height, left + x1 * width, top - y0 * height])
        added.mediabox = new
        added.cropbox = new
        width, height = float(new.width), float(new.height)
    # Keep every evidence page within A4 (and not tiny when a small area is cut).
    scale = min((A4[0] - 40) / width, (A4[1] - 40) / height, 2.0)
    if rect and abs(scale - 1) > 0.01:
        added.scale_by(scale)
    elif not rect and (width > A4[0] + 1 or height > A4[1] + 1):
        added.scale_by(min(A4[0] / width, A4[1] / height))
    return added


def build_evidence_pdf(items):
    """items: iterable of (source_pdf_path, selection). Returns bytes or None."""
    writer = PdfWriter()
    count = 0
    for path, selection in items:
        if not selection:
            continue
        reader = PdfReader(str(path), strict=False)
        for entry in selection:
            index = entry["page"] - 1
            if index >= len(reader.pages):
                continue
            _crop_page(writer, reader.pages[index], entry.get("rect"))
            count += 1
    if not count:
        return None
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def append_pdf(base, extra):
    writer = PdfWriter()
    for blob in (base, extra):
        for page in PdfReader(BytesIO(blob), strict=False).pages:
            writer.add_page(page)
    out = BytesIO()
    writer.write(out)
    return out.getvalue()


def new_names(ext):
    token = uuid.uuid4().hex
    return f"{token}.{ext}", f"{token}.source.pdf"
