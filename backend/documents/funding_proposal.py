"""Builds the "Phiếu đề xuất kinh phí" as a .docx, ready to print and sign.

The layout follows the company's Google Docs master: a two-column letterhead,
numbered sections 1-5, a cost table that carries its own CỘNG / VAT / CHI PHÍ
KHÁC / TỔNG CỘNG rows, and a two-by-two signature grid. Word renders this
directly; nothing here depends on the browser that filled the form in.
"""
import base64
import binascii
from datetime import datetime, timezone
from io import BytesIO
import re
import struct
from zoneinfo import ZoneInfo

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt

TICKED = "☒"      # ☒
UNTICKED = "☐"    # ☐
FONT = "Times New Roman"
DEFAULT_FILE_TITLE = "Phiếu đề xuất kinh phí"
INVALID_FILE_TITLE = re.compile(r'[<>:"/\\|?*\x00-\x1f]')

PAYMENT_METHODS = [("transfer", "Chuyển khoản"), ("cash", "Tiền mặt")]
PROPOSAL_KINDS = [("new", "Mới"), ("adjustment", "Điều chỉnh, bổ sung")]
ATTACHMENTS = [
    ("quote", "Báo giá đủ thuế/phí"),
    ("quantity", "Bảng/danh sách chốt số lượng"),
    ("approval", "Phê duyệt trước"),
    ("spec", "Quy cách/mẫu sản phẩm"),
]
DECISIONS = [
    ("approved", "Đồng ý"),
    ("conditional", "Đồng ý có điều kiện"),
    ("more", "Yêu cầu bổ sung"),
    ("rejected", "Không đồng ý"),
]


def _money(value):
    """1234567 -> "1.234.567". Blank stays blank so the form can be printed empty."""
    if value in (None, "", False):
        return ""
    try:
        number = float(str(value).replace(",", "").replace(" ", ""))
    except (TypeError, ValueError):
        return str(value)
    if number == int(number):
        return f"{int(number):,}".replace(",", ".")
    return f"{number:,.2f}".replace(",", "\u0000").replace(".", ",").replace("\u0000", ".")


def _currency_unit(data):
    code = str(data.get("currency") or "VND").strip().upper()
    if len(code) != 3 or not code.isascii() or not code.isalpha():
        code = "VND"
    return "đồng" if code == "VND" else code


def _dotted(value, width=30):
    text = str(value or "").strip()
    # Long runs of ellipses have no legal wrap points in Word and can force
    # table cells and paragraphs beyond the printable width.
    return text if text else "…" * min(width, 6)


def _box(checked, label):
    return f"{TICKED if checked else UNTICKED} {label}"


def _parse_date(value):
    text = str(value or "").strip()
    if not text:
        return None
    for pattern in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, pattern).date()
        except ValueError:
            continue
    return None


def _date_phrase(value, prefix="Hà Nội, ngày"):
    parsed = _parse_date(value)
    if not parsed:
        return f"{prefix} … tháng … năm …"
    return f"{prefix} {parsed.day:02d} tháng {parsed.month:02d} năm {parsed.year}"


def _short_date(value):
    parsed = _parse_date(value)
    return parsed.strftime("%d/%m/%Y") if parsed else "……/……/………"


def _style(run, *, bold=False, italic=False, size=14):
    run.bold = bold
    run.italic = italic
    run.font.size = Pt(size)
    run.font.name = FONT
    run._element.rPr.rFonts.set(qn("w:eastAsia"), FONT)


def _para(container, text="", *, bold=False, italic=False, size=14,
          align=None, space_after=2, space_before=0, indent=None):
    paragraph = container.add_paragraph()
    paragraph.paragraph_format.space_after = Pt(space_after)
    paragraph.paragraph_format.space_before = Pt(space_before)
    paragraph.paragraph_format.line_spacing = 1.15
    if indent is not None:
        paragraph.paragraph_format.left_indent = Cm(indent)
    paragraph.alignment = align if align is not None else WD_ALIGN_PARAGRAPH.JUSTIFY
    if align is None:
        paragraph.paragraph_format.first_line_indent = Cm(1.25)
    if bold and align is None:
        paragraph.paragraph_format.keep_with_next = True
    _style(paragraph.add_run(text), bold=bold, italic=italic, size=size)
    return paragraph


def _borderless(table):
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        element = OxmlElement(f"w:{edge}")
        element.set(qn("w:val"), "none")
        borders.append(element)
    table._tbl.tblPr.append(borders)


def _widths(table, centimeters):
    table.autofit = False
    for index, width in enumerate(centimeters):
        table.columns[index].width = Cm(width)
        for cell in table.columns[index].cells:
            cell.width = Cm(width)


def _centered_rule(paragraph, inset):
    """A centered line beneath the motto or organization name."""
    paragraph.paragraph_format.left_indent = Cm(inset)
    paragraph.paragraph_format.right_indent = Cm(inset)
    ppr = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for key, value in (("val", "single"), ("sz", "6"), ("space", "2"), ("color", "000000")):
        bottom.set(qn(f"w:{key}"), value)
    borders.append(bottom)
    ppr.append(borders)


def _cell_text(cell, text, *, bold=False, italic=False, size=14, align=WD_ALIGN_PARAGRAPH.JUSTIFY):
    cell.text = ""
    paragraph = cell.paragraphs[0]
    paragraph.alignment = align
    paragraph.paragraph_format.space_after = Pt(1)
    paragraph.paragraph_format.space_before = Pt(1)
    _style(paragraph.add_run(text), bold=bold, italic=italic, size=size)


def _letterhead(document, data):
    table = document.add_table(rows=2, cols=2)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    _borderless(table)
    _widths(table, [5.8, 10.7])

    _cell_text(table.cell(0, 0), "CÔNG TY CỔ PHẦN", bold=True, size=12, align=WD_ALIGN_PARAGRAPH.CENTER)
    _para(table.cell(0, 0), "CÔNG NGHỆ FERMAT", bold=True, size=12,
          align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
    organization_rule = _para(table.cell(0, 0), "", size=4,
                              align=WD_ALIGN_PARAGRAPH.CENTER, space_after=4)
    organization_rule.paragraph_format.line_spacing = 0.3
    _centered_rule(organization_rule, 1.7)
    _cell_text(table.cell(0, 1), "CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM", bold=True, size=13, align=WD_ALIGN_PARAGRAPH.CENTER)
    _para(table.cell(0, 1), "Độc lập - Tự do - Hạnh phúc", bold=True, size=14,
          align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
    # Give the text the full cell width, then draw a centered rule below it.
    # At 14 pt bold Times New Roman the text measures about 6.05 cm.
    motto_rule = _para(table.cell(0, 1), "", size=4,
                       align=WD_ALIGN_PARAGRAPH.CENTER, space_after=4)
    motto_rule.paragraph_format.line_spacing = 0.3
    _centered_rule(motto_rule, 2.32)

    number = _document_number(data)
    _cell_text(
        table.cell(1, 0),
        f"Số: {number}" if number else "Số: ……/PĐXKP-FT",
        size=14,
        align=WD_ALIGN_PARAGRAPH.CENTER,
    )
    _cell_text(
        table.cell(1, 1),
        _date_phrase(data.get("issuedOn")),
        italic=True, size=14,
        align=WD_ALIGN_PARAGRAPH.CENTER,
    )
    spacer = document.add_paragraph()
    spacer.paragraph_format.space_after = Pt(0)
    spacer.paragraph_format.line_spacing = 0.5


def _cost_table(document, data):
    items = [item for item in (data.get("items") or []) if isinstance(item, dict)]
    rows = max(len(items), 1)
    table = document.add_table(rows=rows + 5, cols=6)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    widths = [1.2, 4.8, 1.65, 1.8, 3.2, 3.85]
    headers = ["TT", "Nội dung, quy cách\nvà cấu phần chi phí", "ĐVT",
               "Số\nlượng", "Đơn giá\nchưa thuế", "Thành tiền\nchưa thuế"]
    _widths(table, widths)
    for index, label in enumerate(headers):
        _cell_text(table.cell(0, index), label, bold=True, size=14, align=WD_ALIGN_PARAGRAPH.CENTER)

    subtotal = 0.0
    for offset in range(rows):
        item = items[offset] if offset < len(items) else {}
        amount = _line_amount(item)
        subtotal += amount
        cells = [
            (str(offset + 1), WD_ALIGN_PARAGRAPH.CENTER),
            (_dotted(item.get("description"), 24), WD_ALIGN_PARAGRAPH.LEFT),
            (_dotted(item.get("unit"), 4), WD_ALIGN_PARAGRAPH.CENTER),
            (_dotted(item.get("quantity"), 4), WD_ALIGN_PARAGRAPH.CENTER),
            (_dotted(_money(item.get("unitPrice")), 6), WD_ALIGN_PARAGRAPH.RIGHT),
            (_dotted(_money(amount) if amount else "", 6), WD_ALIGN_PARAGRAPH.RIGHT),
        ]
        for index, (text, align) in enumerate(cells):
            _cell_text(table.cell(offset + 1, index), text, size=14, align=align)

    vat_rate = _number(data.get("vatRate"))
    vat_amount = subtotal * vat_rate / 100 if vat_rate else _number(data.get("vatAmount"))
    if str(data.get("vatOverride") or "").strip():
        vat_amount = _number(data.get("vatOverride"))
    other = _number(data.get("otherCost"))
    total = subtotal + vat_amount + other
    if str(data.get("totalOverride") or "").strip():
        total = _number(data.get("totalOverride"))

    summary = [("CỘNG", _money(subtotal) if subtotal else "")]
    if vat_rate or vat_amount or other or total != subtotal:
        summary += [
            (f"Thuế GTGT VAT ({_trim(vat_rate)}%)" if vat_rate else "Thuế GTGT VAT ( …%)",
             _money(vat_amount) if vat_amount else ""),
            ("CHI PHÍ KHÁC", _money(other) if other else ""),
            ("TỔNG CỘNG", _money(total) if total else ""),
        ]
    else:
        for _ in range(4 - len(summary)):
            table._tbl.remove(table.rows[-1]._tr)
    for offset, (label, value) in enumerate(summary):
        row = rows + 1 + offset
        merged = table.cell(row, 0).merge(table.cell(row, 4))
        strong = label in {"CỘNG", "TỔNG CỘNG"}
        _cell_text(merged, label, bold=strong, size=14, align=WD_ALIGN_PARAGRAPH.RIGHT)
        _cell_text(table.cell(row, 5), _dotted(value, 6), bold=strong, size=14,
                   align=WD_ALIGN_PARAGRAPH.RIGHT)
    return total


def _number(value):
    try:
        return float(str(value).replace(",", "").replace(" ", "")) if value not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


def _trim(value):
    return str(int(value)) if float(value) == int(value) else str(value)


def _line_amount(item):
    explicit = _number(item.get("amount"))
    if explicit:
        return explicit
    return _number(item.get("quantity")) * _number(item.get("unitPrice"))


SIGNATURE_LABELS = ["NGƯỜI LẬP PHIẾU", "PHỤ TRÁCH BỘ PHẬN", "KẾ TOÁN KIỂM TRA", "NGƯỜI PHÊ DUYỆT"]
APPROVER_TITLE = "Tổng Giám đốc"
APPROVER_NAME = "Lê Đức Thuận"  # in sẵn ở ô Người phê duyệt, người ký chỉ ký tay
SIGNATURE_MAX_CM = (5.0, 2.0)  # width, height of the signature image


def _signed_at(value):
    try:
        moment = datetime.fromisoformat(str(value))
    except ValueError:
        return ""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(ZoneInfo("Asia/Ho_Chi_Minh")).strftime("%d/%m/%Y %H:%M")


def _picture_size(png):
    """Fit the PNG inside SIGNATURE_MAX_CM keeping its aspect ratio."""
    width, height = struct.unpack(">II", png[16:24])
    scale = min(SIGNATURE_MAX_CM[0] / width, SIGNATURE_MAX_CM[1] / height)
    return Cm(width * scale), Cm(height * scale)


def _signature_strip(document, signatures=None, document_number=""):
    """Boxes 1-3 carry the recorded signatures; box 4 (approval) carries the printed director name, signed by hand."""
    by_step = {s.get("step"): s for s in signatures or [] if isinstance(s, dict)}
    table = document.add_table(rows=2, cols=2)
    _borderless(table)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    _widths(table, [8.25, 8.25])
    for index, label in enumerate(SIGNATURE_LABELS):
        cell = table.cell(index // 2, index % 2)
        _cell_text(cell, label, bold=True, size=13, align=WD_ALIGN_PARAGRAPH.CENTER)
        signed = by_step.get(index + 1) if index < 3 else None
        png = None
        if signed:
            try:
                png = base64.b64decode(signed.get("image") or "", validate=True)
                _picture_size(png)
            except (binascii.Error, ValueError, struct.error, ZeroDivisionError):
                png = None
        if index == 3:
            # Ô phê duyệt: chức danh và họ tên in sẵn, chừa khoảng trống để ký tay.
            _para(cell, f"({APPROVER_TITLE})", italic=True, size=13,
                  align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
            gap = _para(cell, "", size=14, align=WD_ALIGN_PARAGRAPH.CENTER,
                        space_after=0, space_before=40)
            gap.paragraph_format.keep_together = True
            _para(cell, APPROVER_NAME, bold=True, size=13,
                  align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
            continue
        if not signed or png is None:
            signature = _para(cell, "…………………", size=14,
                              align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0, space_before=30)
            signature.paragraph_format.keep_together = True
            continue
        picture = _para(cell, "", size=14, align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0, space_before=4)
        picture.paragraph_format.keep_together = True
        width, height = _picture_size(png)
        picture.add_run().add_picture(BytesIO(png), width=width, height=height)
        _para(cell, str(signed.get("name") or signed.get("email") or ""), bold=True, size=13,
              align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
        _para(cell, f"Ký ngày {_signed_at(signed.get('signed_at'))}", italic=True, size=11,
              align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
        if document_number:
            _para(cell, f"Mã phiếu: {document_number}", italic=True, size=11,
                  align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)


def build_funding_proposal(data, signatures=None):
    """Render the form and return (filename, docx bytes)."""
    data = data if isinstance(data, dict) else {}
    currency_unit = _currency_unit(data)
    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21.0), Cm(29.7)
    section.top_margin, section.bottom_margin = Cm(2.0), Cm(2.0)
    section.left_margin, section.right_margin = Cm(2.5), Cm(2.0)

    normal = document.styles["Normal"]
    normal.font.name = FONT
    normal.font.size = Pt(14)
    normal.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)

    _letterhead(document, data)

    def filled(*keys):
        return any(str(data.get(k) or "").strip() for k in keys)

    comp = data.get("comparison") if isinstance(data.get("comparison"), dict) else {}
    comp_filled = any(
        str((comp.get(k) or {}).get(f) or "").strip()
        for k in ("quantity", "total") if isinstance(comp.get(k), dict)
        for f in ("previous", "current", "delta"))
    show_comparison = (str(data.get("kind") or "new") == "adjustment" or comp_filled or filled(
        "previousApproval", "changeReason", "adjustedTotal", "committedAmount",
        "remainingAmount", "increaseAmount"))
    show_advance = filled("advanceAmount", "advanceDocument", "advanceDate")
    show_decision = filled("decision", "approvedTotal", "conditions")

    _para(document, "PHIẾU ĐỀ XUẤT KINH PHÍ", bold=True, size=13,
          align=WD_ALIGN_PARAGRAPH.CENTER, space_after=0)
    _para(document, "Dùng cho đề xuất mới và điều chỉnh kinh phí", italic=True, size=12,
          align=WD_ALIGN_PARAGRAPH.CENTER, space_after=8)
    _para(document, "Kính gửi: Tổng Giám đốc Công ty Cổ phần Công nghệ Fermat.", size=13, space_after=8)

    kind = str(data.get("kind") or "new")
    _para(document, "1. Thông tin đề xuất", bold=True, space_before=4)
    _para(document, "Loại đề xuất: "
          + "   ".join(_box(kind == value, label) for value, label in PROPOSAL_KINDS)
          + f"     Lần trình: {_dotted(data.get('submissionRound'), 4)}")
    _para(document, f"Người đề xuất: {_dotted(data.get('proposer'), 18)}"
                    f"     Bộ phận: {_dotted(data.get('department'), 16)}")
    _para(document, f"Công việc/dự án: {_dotted(data.get('project'), 40)}")
    if filled("departmentHead"):
        _para(document, f"Trưởng bộ phận: {_dotted(data.get('departmentHead'), 40)}")
    if filled("purpose"):
        _para(document, f"Mục đích, kết quả cần đạt: {_dotted(data.get('purpose'), 34)}")
    _para(document, f"Hạn cần duyệt: {_short_date(data.get('approvalDeadline'))}", space_after=8)

    _para(document, "2. Dự toán và phương án thực hiện", bold=True, space_before=4)
    _para(document, f"Đơn vị tiền: {currency_unit}.", italic=True)
    total = _cost_table(document, data)
    _para(document, f"Tổng kinh phí đề nghị (A + B + C): {_dotted(_money(total) if total else '', 20)} {currency_unit}.",
          space_before=6)
    if filled("supplier"):
        _para(document, f"Thông tin nhà cung cấp: {_dotted(data.get('supplier'), 36)}")
    payment = str(data.get("paymentMethod") or "transfer")
    _para(document, "Thanh toán: "
          + "   ".join(_box(payment == value, label) for value, label in PAYMENT_METHODS) + ";")
    if show_advance:
        _para(document,
              f"Tạm ứng (nếu có): {_dotted(_money(data.get('advanceAmount')), 14)} {currency_unit} "
              f"tại phiếu số: {_dotted(data.get('advanceDocument'), 6)} "
              f"{_date_phrase(data.get('advanceDate'), prefix='ngày')}", space_after=8)

    if show_comparison:
        _para(document, "3. Đối chiếu điều chỉnh và hồ sơ kèm theo", bold=True, space_before=4)
        note = _para(document, "Chỉ điền phần đối chiếu khi điều chỉnh; đề xuất mới ghi “Không áp dụng”.",
                     italic=True)
        note.paragraph_format.keep_with_next = True
        _para(document, f"Căn cứ lần duyệt trước (số phiếu/email, ngày, người duyệt): "
                        f"{_dotted(data.get('previousApproval'), 16)}")
        _comparison_table(document, data)
        _para(document, f"Lý do thay đổi; tác động đến tiến độ, ngân sách: {_dotted(data.get('changeReason'), 24)}",
              space_before=6)
        _para(document, f"Tổng sau điều chỉnh: {_dotted(_money(data.get('adjustedTotal')), 12)} {currency_unit}; "
                        f"đã chi/cam kết: {_dotted(_money(data.get('committedAmount')), 12)} {currency_unit}.")
        _para(document, f"Số tiền còn phải bố trí: {_dotted(_money(data.get('remainingAmount')), 12)} {currency_unit}; "
                        f"phần xin tăng: {_dotted(_money(data.get('increaseAmount')), 10)} {currency_unit}.")
    else:
        _para(document, "3. Hồ sơ kèm theo", bold=True, space_before=4)

    selected = set(data.get("attachments") or [])
    first = ATTACHMENTS[:2]
    rest = ATTACHMENTS[2:]
    _para(document, "Hồ sơ kèm theo: "
          + "   ".join(_box(value in selected, label) for value, label in first))
    other_label = str(data.get("attachmentOther") or "").strip()
    _para(document, "   ".join(_box(value in selected, label) for value, label in rest)
          + "   " + _box(bool(other_label), f"Tài liệu khác: {_dotted(other_label, 10)}"))
    if filled("bndcLink"):
        _para(document, f"Đường dẫn hồ sơ BNDC: {_dotted(data.get('bndcLink'), 30)}", space_after=8)

    _para(document, "4. Xác nhận và ý kiến kiểm tra", bold=True, space_before=4)
    _para(document, "Người lập chịu trách nhiệm về nhu cầu, số lượng, cấu phần chi phí và việc không "
                    "đề xuất trùng khoản đã được duyệt hoặc thanh toán.", space_after=8)

    if show_decision:
        decision = str(data.get("decision") or "")
        _para(document, "5. Phê duyệt của người có thẩm quyền", bold=True, space_before=4)
        _para(document, "   ".join(_box(decision == value, label) for value, label in DECISIONS))
        _para(document, f"Tổng mức được duyệt (gồm thuế, phí): {_dotted(_money(data.get('approvedTotal')), 20)} {currency_unit}.")
        _para(document, f"Điều kiện; người thực hiện; thời hạn: {_dotted(data.get('conditions'), 24)}")
    _para(document, "Ký, ghi rõ họ tên, ngày ký; người phê duyệt đã in sẵn chức vụ, họ tên, chỉ cần ký.",
          italic=True, space_after=6)

    _signature_strip(document, signatures, _document_number(data))
    _para(document, "Phiếu dùng để duyệt kinh phí; hồ sơ tạm ứng, thanh toán thực hiện riêng. "
                    "Phát sinh vượt mức/phạm vi đã duyệt phải trình lại trước khi cam kết chi.",
          italic=True, space_before=2)

    stream = BytesIO()
    document.save(stream)
    stream.seek(0)
    return _filename(data), stream.getvalue()


def _comparison_table(document, data):
    comparison = data.get("comparison") if isinstance(data.get("comparison"), dict) else {}
    table = document.add_table(rows=3, cols=4)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    headers = ["Nội dung", "Đã duyệt trước", "Đề nghị lần này", "Tăng/giảm"]
    _widths(table, [4.9, 3.9, 3.9, 3.8])
    for index, label in enumerate(headers):
        _cell_text(table.cell(0, index), label, bold=True, size=14, align=WD_ALIGN_PARAGRAPH.CENTER)
    labels = [
        ("quantity", "Số lượng/đơn giá\nhạng mục thay đổi"),
        ("total", "Tổng kinh phí\ncùng phạm vi và cơ sở thuế"),
    ]
    for offset, (key, label) in enumerate(labels):
        entry = comparison.get(key) if isinstance(comparison.get(key), dict) else {}
        _cell_text(table.cell(offset + 1, 0), label, size=14, align=WD_ALIGN_PARAGRAPH.LEFT)
        for column, field in enumerate(("previous", "current", "delta"), start=1):
            _cell_text(table.cell(offset + 1, column), _dotted(entry.get(field), 8), size=14,
                       align=WD_ALIGN_PARAGRAPH.CENTER)


def _filename(data):
    number = _document_number(data).split("/", 1)[0]
    title = file_title(data)
    return f"{int(number)}. {title}.docx" if number else f"{title}.docx"


def file_title(data):
    """Accept a human-readable title while keeping the number and extension fixed."""
    value = data.get("fileTitle", DEFAULT_FILE_TITLE)
    title = " ".join(str(value or "").split())
    if title.lower().endswith(".docx"):
        title = title[:-5].rstrip()
    if not title or len(title) > 120 or INVALID_FILE_TITLE.search(title) or title.endswith("."):
        raise ValueError("Tên phiếu phải có 1–120 ký tự và không chứa ký tự đặc biệt của tên file.")
    return title


def _document_number(data):
    prefix = str(data.get("documentNumber") or "").split("/", 1)[0]
    digits = "".join(char for char in prefix if char.isascii() and char.isdigit())
    return f"{int(digits):02d}/PĐXKP-FT" if digits else ""
