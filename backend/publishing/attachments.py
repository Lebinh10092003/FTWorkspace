"""Tệp đính kèm của Trợ lý truyền thông: kiểm loại, trích văn bản, dựng ngữ cảnh cho AI."""

from __future__ import annotations

import csv
import io
import logging
import re
import unicodedata
import zipfile
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from django.conf import settings

logger = logging.getLogger(__name__)

MAX_ATTACHMENT_BYTES = 10 * 1024 * 1024  # 10 MB / tệp
MAX_FILES_PER_MESSAGE = 10
MAX_EXTRACTED_CHARS = 20_000
PROMPT_PER_FILE_CHARS = 6_000
PROMPT_TOTAL_CHARS = 12_000

# ext -> (kind, canonical mime type) — chỉ nhận đúng các loại trong phiếu giao việc.
ALLOWED_ATTACHMENTS = {
    "png": ("image", "image/png"),
    "jpg": ("image", "image/jpeg"),
    "jpeg": ("image", "image/jpeg"),
    "webp": ("image", "image/webp"),
    "pdf": ("pdf", "application/pdf"),
    "docx": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    "xlsx": ("xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    "csv": ("csv", "text/csv"),
    "txt": ("txt", "text/plain"),
    "md": ("md", "text/markdown"),
}
ALLOWED_EXTENSIONS = tuple(ALLOWED_ATTACHMENTS.keys())
ATTACHMENT_ACCEPT = ",".join(f".{ext}" for ext in ALLOWED_EXTENSIONS)

IMAGE_NOTE_VI = (
    "Em chưa xem được ảnh, anh/chị mô tả giúp em nội dung ảnh nhé. "
    "Ảnh đã được lưu kèm tin nhắn để đính vào bài đăng khi cần."
)
IMAGE_CONTEXT_NOTE = (
    "Người dùng có gửi ảnh đính kèm nhưng mô hình hiện tại chỉ nhận văn bản nên không xem được ảnh. "
    "Không được bịa nội dung ảnh; hãy nói rõ em chưa xem được ảnh và nhờ người dùng mô tả."
)


class AttachmentError(ValueError):
    """Lỗi dữ liệu tệp đính kèm, message hiển thị được trực tiếp cho người dùng."""

    def __init__(self, message: str, *, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def model_supports_images() -> bool:
    """Mô hình AI hiện tại (execute_ai_command) chỉ nhận văn bản.

    Nếu sau này lớp AI chuyển sang mô hình nhận ảnh, bật cấu hình này và nối
    ảnh vào lời gọi AI ở coordinator. Mặc định tắt để luôn nói thật với người dùng.
    """
    return False


def sanitize_filename(raw: str, fallback: str = "tep-dinh-kem") -> str:
    """Tên hiển thị an toàn: bỏ đường dẫn, ký tự điều khiển, ký tự cấm, cắt đuôi dài."""
    name = str(raw or "").replace("\\", "/").split("/")[-1]
    name = unicodedata.normalize("NFC", name)
    name = re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", name)
    name = re.sub(r'[<>:"/\\|?*]', " ", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        name = fallback
    if len(name) > 160:
        stem, dot, ext = name.rpartition(".")
        if dot and len(ext) <= 10:
            name = f"{stem[:150]}.{ext}"
        else:
            name = name[:160]
    return name


def filename_extension(raw: str) -> str:
    name = str(raw or "").replace("\\", "/").split("/")[-1]
    if "." not in name:
        return ""
    return name.rsplit(".", 1)[-1].strip().lower()


def _decode_plain(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1258", "utf-16", "latin-1"):
        try:
            return data.decode(enc).strip()
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace").strip()


def _extract_docx(data: bytes) -> str:
    try:
        from docx import Document
        doc = Document(io.BytesIO(data))
        lines: List[str] = []
        for para in doc.paragraphs:
            text = str(para.text or "").strip()
            if text:
                lines.append(text)
        for table in doc.tables:
            for row in table.rows:
                cells = [str(cell.text or "").strip() for cell in row.cells]
                if any(cells):
                    lines.append(" | ".join(cells))
        return "\n".join(lines).strip()
    except Exception as exc:
        raise ValueError(f"Không đọc được nội dung DOCX: {exc}") from exc


def _extract_xlsx(data: bytes) -> str:
    try:
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise ValueError(f"Không đọc được nội dung XLSX: {exc}") from exc
    lines: List[str] = []
    try:
        for sheet in wb.worksheets:
            rows = []
            for row in sheet.iter_rows(values_only=True):
                cells = ["" if value is None else str(value).strip() for value in row]
                while cells and not cells[-1]:
                    cells.pop()
                if any(cells):
                    rows.append(" | ".join(cells))
                if sum(len(line) for line in rows) > MAX_EXTRACTED_CHARS:
                    break
            if rows:
                lines.append(f"[{sheet.title}]")
                lines.extend(rows)
            if sum(len(line) for line in lines) > MAX_EXTRACTED_CHARS:
                break
    finally:
        wb.close()
    return "\n".join(lines).strip()


def _extract_pdf(data: bytes) -> str:
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise ValueError(f"Không đọc được nội dung PDF: {exc}") from exc
    pages: List[str] = []
    total = 0
    for index, page in enumerate(reader.pages):
        try:
            text = str(page.extract_text() or "").strip()
        except Exception:
            text = ""
        if text:
            pages.append(text)
            total += len(text)
        if total >= MAX_EXTRACTED_CHARS:
            break
        if index >= 80:
            break
    return "\n\n".join(pages).strip()


def _extract_csv(data: bytes) -> str:
    plain = _decode_plain(data)
    if not plain:
        return ""
    try:
        reader = csv.reader(io.StringIO(plain))
        lines = []
        for row in reader:
            cells = [cell.strip() for cell in row]
            if any(cells):
                lines.append(" | ".join(cells))
        return "\n".join(lines).strip()
    except Exception:
        return plain


def sniff_and_validate(data: bytes, ext: str) -> None:
    """Kiểm nội dung khớp đuôi tệp, tránh giả mạo đuôi."""
    ext = ext.lower()
    if ext not in ALLOWED_ATTACHMENTS:
        raise AttachmentError(
            "Loại tệp không được hỗ trợ. Chỉ nhận ảnh PNG/JPG/WEBP, PDF, DOCX, XLSX, CSV, TXT, MD."
        )
    if not data:
        raise AttachmentError("Tệp rỗng, không thể tải lên.")
    head = data[:64]
    if ext == "png":
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise AttachmentError("Nội dung tệp không khớp định dạng ảnh PNG.")
    elif ext in {"jpg", "jpeg"}:
        if not data.startswith(b"\xff\xd8\xff"):
            raise AttachmentError("Nội dung tệp không khớp định dạng ảnh JPG.")
    elif ext == "webp":
        if not (data.startswith(b"RIFF") and data[8:12] == b"WEBP"):
            raise AttachmentError("Nội dung tệp không khớp định dạng ảnh WEBP.")
    elif ext == "pdf":
        if not head.startswith(b"%PDF-"):
            raise AttachmentError("Nội dung tệp không khớp định dạng PDF.")
    elif ext in {"docx", "xlsx"}:
        if not (head.startswith(b"PK\x03\x04") or head.startswith(b"PK\x05\x06")):
            raise AttachmentError(f"Nội dung tệp không khớp định dạng {ext.upper()}.")
        required_dir = "word/" if ext == "docx" else "xl/"
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                names = zf.namelist()
        except zipfile.BadZipFile as exc:
            raise AttachmentError(f"Tệp {ext.upper()} bị hỏng hoặc không đúng định dạng.") from exc
        if "[Content_Types].xml" not in names or not any(name.startswith(required_dir) for name in names):
            raise AttachmentError(f"Nội dung tệp không khớp định dạng {ext.upper()}.")
    else:  # csv, txt, md
        if b"\x00" in head:
            raise AttachmentError(f"Tệp {ext.upper()} không phải văn bản hợp lệ.")


def extract_attachment_text(data: bytes, ext: str) -> Tuple[str, str]:
    """Trả về (văn bản đã cắt, lỗi trích xuất nếu có)."""
    ext = ext.lower()
    try:
        if ext == "pdf":
            text = _extract_pdf(data)
        elif ext == "docx":
            text = _extract_docx(data)
        elif ext == "xlsx":
            text = _extract_xlsx(data)
        elif ext == "csv":
            text = _extract_csv(data)
        elif ext in {"txt", "md"}:
            text = _decode_plain(data)
        else:
            return "", ""
    except Exception as exc:
        logger.info("Không trích được văn bản từ tệp %s: %s", ext, exc)
        return "", str(exc)[:250]
    if len(text) > MAX_EXTRACTED_CHARS:
        text = text[:MAX_EXTRACTED_CHARS].rstrip() + "\n[...đã cắt bớt văn bản...]"
    return text, ""


def build_attachment_context(attachments: Iterable) -> str:
    """Dựng khối ngữ cảnh tệp đính kèm cho prompt AI (đã cắt tổng độ dài)."""
    lines: List[str] = []
    used = 0
    has_image = False
    for att in attachments or []:
        name = getattr(att, "original_name", "") or "tệp đính kèm"
        kind = getattr(att, "kind", "") or ""
        if kind == "image":
            has_image = True
            lines.append(f"- Ảnh «{name}» (đã lưu để đính kèm; mô hình không xem được ảnh).")
            continue
        text = str(getattr(att, "extracted_text", "") or "").strip()
        if not text:
            err = str(getattr(att, "extraction_error", "") or "").strip()
            note = f" (không trích được văn bản: {err})" if err else " (tệp không có văn bản trích xuất)."
            lines.append(f"- Tệp «{name}» ({kind}):{note}")
            continue
        remaining = PROMPT_TOTAL_CHARS - used
        if remaining <= 0:
            lines.append(f"- Tệp «{name}» ({kind}): bỏ qua vì tổng văn bản đính kèm đã đủ dài.")
            continue
        snippet = text[: min(PROMPT_PER_FILE_CHARS, remaining)]
        used += len(snippet)
        if len(snippet) < len(text):
            snippet += "\n[...đã cắt bớt...]"
        lines.append(f"- Tệp «{name}» ({kind}):\n<<<\n{snippet}\n>>>")
    if has_image and not model_supports_images():
        lines.insert(0, IMAGE_CONTEXT_NOTE)
    return "\n".join(lines).strip()


def attachments_have_images(attachments: Iterable) -> bool:
    return any(getattr(att, "kind", "") == "image" for att in (attachments or []))
