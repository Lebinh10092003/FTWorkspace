"""Tự chấm bản nháp theo checklist BẮT BUỘC của tieu-chi-chat-luong.md.

Kết quả được lưu vào PostPlan.quality_check và hiển thị trên thẻ nháp để chị Phương
xem trước khi duyệt. Checker chỉ kiểm tra các mục BẮT BUỘC (A, B, C, D) bằng
quy tắc rõ ràng; mục E (trình bày) chỉ là ghi chú không làm trượt.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from .knowledge import (
    TASK_SOCIAL_POST,
    TASK_VIDEO_SCRIPT,
    build_knowledge_prompt_block,
    load_knowledge,
    VALID_TASKS,
)

# Danh sách file trong kho để tra cứu con số/ngày/mức phí đã có nguồn.
_ALL_KNOWLEDGE_FILES = (
    "thuong-hieu",
    "noi-dung-theo-kenh",
    "lich-noi-dung",
    "video",
    "an-toan-phap-ly",
    "tra-loi-binh-luan",
    "tieu-chi-chat-luong",
)

COMPETITION_KEYWORDS = (
    "đăng ký",
    "đăng kí",
    "cuộc thi",
    "kỳ thi",
    "kì thi",
    "thí sinh",
    "fimo",
    "fieo",
    "fiaio",
    "fiso",
    "sico",
    "simo",
    "sieo",
    "siso",
    "sifko",
    "sigko",
    "sima o",
    "simao",
    "sieio",
    "siaio",
    "aysbc",
    "waicy",
    "olympic",
    "vòng loại",
    "chung kết",
    "hạn đăng ký",
    "lệ phí",
)

_OLD_PHONE_DIGITS = "0917424226"
_BANNED_EMAILS = ("cskh.stemtown@fermat.vn",)
_ALLOWED_EMAIL_DOMAINS = ("fermat.vn",)
_ALLOWED_URL_HOSTS = (
    "fermat.vn",
    "khaothi.fermat.vn",
    "tin.fermat.vn",
    "zalo.me",
    "facebook.com",
    "www.facebook.com",
    "youtube.com",
    "www.youtube.com",
)

# Các con số đang ở mục CHỜ CHỦ (chưa được dùng công khai khi chưa có tài liệu gốc).
_PENDING_PUBLIC_CLAIMS = (
    "107 huy chương",
    "20 cuộc thi",
    "97,5%",
    "97.5%",
)

_PROMISE_PATTERNS = [
    r"(chắc chắn|đảm bảo|cam kết|100%)\s*(sẽ\s*)?(đạt|đỗ|đậu|giải|vào chung kết|thắng|trúng tuyển)",
    r"(đạt|đỗ|đậu|giải)[^.\n]{0,25}(chắc chắn|đảm bảo|cam kết)",
    r"\b(bao đỗ|chắc đạt|chắc đỗ|chắc có giải)\b",
    r"(nhất định|cầm chắc)\s*(đạt|đỗ|giải)",
]

_SUPERLATIVE_PATTERNS = [
    r"\bsố\s*1\b",
    r"\bsố một\b",
    r"\btốt nhất\b",
    r"\bduy nhất\b",
    r"\bhàng đầu\b",
    r"\bđứng đầu\b",
    r"\bbậc nhất\b",
    r"\bvô đối\b",
]

_VAGUE_STAT_PATTERNS = [
    r"\bhàng (nghìn|trăm|triệu)\b",
    r"\bnhất (việt nam|đông nam á|thế giới|châu á)\b",
]

_INTERNAL_WORDS = (
    "dev",
    "trợ lý",
    "prompt",
    "system prompt",
    "claude",
    "chatgpt",
)

_ONE_LESSON_CTA_WORDS = ("đăng ký", "đăng kí", "form_link", "link form", "link đăng ký")


def _lower(text: Any) -> str:
    return str(text or "").lower()


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text)
    return "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn").replace("đ", "d").replace("Đ", "D")


def _knowledge_corpus() -> str:
    return "\n".join(load_knowledge(name) for name in _ALL_KNOWLEDGE_FILES).lower()


def _digits(value: str) -> str:
    return re.sub(r"\D+", "", str(value or ""))


def _normalize_amount(raw: str) -> str:
    return _digits(raw).lstrip("0") or "0"


def _extract_phones(text: str) -> List[str]:
    """Tìm số điện thoại VN (0xxxxxxxxx, +84..., 1900/1800...)."""
    found: List[str] = []
    patterns = [
        r"(?<![\d+])(?:\+84|0)(?:[\s.\-]?\d){8,10}(?!\d)",
        r"(?<![\d])(?:1900|1800)[\s.\-]?\d{3,4}[\s.\-]?\d{2,4}(?!\d)",
    ]
    for pattern in patterns:
        for match in re.finditer(pattern, text):
            digits = _digits(match.group(0))
            if len(digits) >= 7:
                found.append(digits)
    # placeholder kiểu 09xx xxx xxx
    for match in re.finditer(r"(?<!\d)0\d?x{2,}[\s.\-x]*x*(?!\w)", text, re.IGNORECASE):
        found.append(match.group(0).strip())
    # khử trùng giữ thứ tự
    seen = set()
    unique: List[str] = []
    for item in found:
        if item not in seen:
            seen.add(item)
            unique.append(item)
    return unique


def _extract_urls(text: str) -> List[str]:
    urls = re.findall(r"https?://[^\s)\]\u201d\"'<>]+", text, re.IGNORECASE)
    # domain không kèm scheme kiểu form.fermat.vn/...
    for match in re.finditer(r"(?<![/\w.])((?:[a-z0-9-]+\.)+(?:vn|com|org|net|io|edu)(?:/[^\s)]*)?)", text, re.IGNORECASE):
        candidate = match.group(1)
        if not any(candidate.lower() in u.lower() for u in urls):
            urls.append(candidate)
    return urls


def _url_host(url: str) -> str:
    cleaned = re.sub(r"^https?://", "", url.strip().lower())
    return cleaned.split("/", 1)[0]


def _url_allowed(url: str, allowed_values: Iterable[str]) -> bool:
    lowered = url.strip().lower()
    for value in allowed_values:
        val = str(value or "").strip().lower()
        if not val:
            continue
        if lowered == val or val in lowered:
            return True
    host = _url_host(url)
    for allowed_host in _ALLOWED_URL_HOSTS:
        if host == allowed_host or host.endswith("." + allowed_host):
            return True
    return False


def _extract_emails(text: str) -> List[str]:
    return re.findall(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}", text)


def _extract_dates(text: str) -> List[str]:
    dates: List[str] = []
    for match in re.finditer(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4})\b", text):
        dates.append(f"{int(match.group(1)):02d}/{int(match.group(2)):02d}/{match.group(3)}")
    return dates


def _extract_amounts(text: str) -> List[str]:
    amounts: List[str] = []
    for match in re.finditer(r"(\d[\d.,]*)\s*(?:đ|đồng|vnđ|vnd)\b", text, re.IGNORECASE):
        amounts.append(_normalize_amount(match.group(1)))
    for match in re.finditer(r"\b(\d[\d.,]*)\s*(?:nghìn|nghin)\b", text, re.IGNORECASE):
        amounts.append(_normalize_amount(match.group(1)) + "000")
    return amounts


_COMPETITION_CODES = (
    "FIAIO",
    "SIFKO",
    "SIGKO",
    "SIMAO",
    "SIEIO",
    "SIAIO",
    "SILSO",
    "SIChO",
    "SIPhO",
    "FIMO",
    "FIEO",
    "FISO",
    "SICO",
    "SIMO",
    "SIEO",
    "SISO",
    "SIBO",
    "AYSBC",
    "WAICY",
)
_COMPETITION_RE = re.compile(
    r"(?<![A-Za-z0-9])(" + "|".join(sorted(_COMPETITION_CODES, key=len, reverse=True)) + r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)


def _detect_competitions(text: str) -> List[str]:
    """Các mã cuộc thi được nhắc trong text (giữ thứ tự xuất hiện)."""
    found: List[str] = []
    for match in _COMPETITION_RE.finditer(str(text or "")):
        code = match.group(1).upper()
        if code not in found:
            found.append(code)
    return found


@lru_cache(maxsize=1)
def _competition_sources() -> Tuple[Dict[str, Tuple[str, ...]], Dict[str, Tuple[str, ...]]]:
    """Tra nguồn ngày/lệ phí theo ĐÚNG cuộc thi từ kho kiến thức.

    Trả về (dates_by_competition, fees_by_competition); mỗi giá trị là tuple
    các ngày dạng dd/mm/yyyy hoặc mức tiền đã chuẩn hoá (vd '250000').
    """
    dates_map: Dict[str, Set[str]] = {}
    fees_map: Dict[str, Set[str]] = {}

    def add(codes: Iterable[str], dates: Iterable[str], fees: Iterable[str]) -> None:
        dates = list(dates)
        fees = list(fees)
        for code in codes:
            if dates:
                dates_map.setdefault(code, set()).update(dates)
            if fees:
                fees_map.setdefault(code, set()).update(fees)

    for name in _ALL_KNOWLEDGE_FILES:
        for raw_line in load_knowledge(name).splitlines():
            line = raw_line.strip()
            if not line:
                continue
            # Bảng markdown: cột đầu là cuộc thi, các cột sau là mốc/lệ phí của cuộc thi đó.
            if line.startswith("|") and line.count("|") >= 2:
                cells = [cell.strip() for cell in line.strip("|").split("|")]
                if len(cells) < 2:
                    continue
                codes = _detect_competitions(cells[0])
                if not codes:
                    continue
                rest = " | ".join(cells[1:])
                add(codes, _extract_dates(rest), _extract_amounts(rest))
                continue
            for clause in re.split(r"[;]", line):
                if not clause.strip():
                    continue
                context: List[str] = []
                clause_codes = _detect_competitions(clause)
                colon_branch = None
                for colon_match in re.finditer(r":\s", clause):
                    before_colon = clause[: colon_match.start()]
                    after_colon = clause[colon_match.end():]
                    tail_match = re.search(r"(?:^|[.;>(])\s*([^.;>(]*)$", before_colon)
                    prefix_segment = tail_match.group(1) if tail_match else before_colon
                    prefix_codes = _detect_competitions(prefix_segment)
                    if (
                        prefix_codes
                        and not _extract_dates(prefix_segment)
                        and not _extract_amounts(prefix_segment)
                    ):
                        colon_branch = (after_colon, prefix_codes)
                        break
                if colon_branch:
                    after_colon, prefix_codes = colon_branch
                    after_dates = _extract_dates(after_colon)
                    after_fees = _extract_amounts(after_colon)
                    if after_dates or after_fees:
                        context = prefix_codes
                        for item in re.split(r",", after_colon):
                            item_codes = _detect_competitions(item)
                            if item_codes:
                                context = item_codes
                            add(
                                context,
                                _extract_dates(item),
                                _extract_amounts(item),
                            )
                        continue
                context = clause_codes or context
                if not context:
                    continue
                # Một mệnh đề có nhiều mục ngăn bằng dấu phẩy: gán theo từng mục.
                for item in re.split(r",", clause):
                    item_codes = _detect_competitions(item)
                    if item_codes:
                        context = item_codes
                    add(
                        context,
                        _extract_dates(item),
                        _extract_amounts(item),
                    )
    return (
        {code: tuple(sorted(values)) for code, values in dates_map.items()},
        {code: tuple(sorted(values)) for code, values in fees_map.items()},
    )


def _describe_competition_owners(value: str, mapping: Dict[str, Tuple[str, ...]]) -> List[str]:
    return sorted(code for code, values in mapping.items() if value in values)


def _find_student_names(text: str) -> List[str]:
    """Phát hiện tên học sinh đầy đủ đi kèm từ chỉ học sinh (chưa có bằng chứng đồng ý)."""
    stop_phrases = (
        "viet nam",
        "fermat",
        "fermattech",
        "ban to chuc",
        "tieu hoc",
        "trung hoc",
        "pho thong",
        "ha noi",
        "quoc te",
        "chau a",
        "quoc gia",
        "dai dien",
        "toan quoc",
        "tham gia",
        "thi sinh",
        "hoc sinh",
        "cua truong",
        "truong",
        "lop",
        "cuoc thi",
        "ky thi",
        "ki thi",
        "olympic",
        "quoc",
        "te",
        "va",
        "dat",
        "giai",
        "huy chuong",
        "vang",
        "bac",
        "dong",
    )
    upper_vn = "A-ZĐÁÀẢÃẠÂẤẦẨẪẬĂẮẰẲẴẶÉÈẺẼẸÊẾỀỂỄỆÍÌỈĨỊÓÒỎÕỌÔỐỒỔỖỘƠỚỜỞỠỢÚÙỦŨỤƯỨỪỬỮỰÝỲỶỸỴ"
    lower_vn = "a-zđáàảãạâấầẩẫậăắằẳẵặéèẻẽẹêếềểễệíìỉĩịóòỏõọôốồổỗộơớờởỡợúùủũụưứừửữựýỳỷỹỵ"
    name_token = r"(?:[" + upper_vn + r"][" + lower_vn + r"]*\.?|[A-Z]\.?)"
    pattern = re.compile(
        r"(?:^|[\s,.;:!?\(])(?:em|Em|học sinh|Học sinh|thí sinh|Thí sinh|cháu|Cháu|bé|Bé|bạn|Bạn)\s+"
        r"((?:" + name_token + r"\s+){1,5}" + name_token + r")(?=[\s,.;:!?\)]|$)",
        re.UNICODE,
    )
    found: List[str] = []
    for match in pattern.finditer(text):
        candidate = match.group(1).strip()
        normalized = _strip_accents(candidate).lower()
        if any(re.search(r"\b" + re.escape(phrase) + r"\b", normalized) for phrase in stop_phrases):
            continue
        # cần ít nhất 2 từ viết hoa là tên người/cụm danh từ riêng
        tokens = candidate.split()
        if len(tokens) < 2:
            continue
        if len(tokens) == 2 and _strip_accents(tokens[1].lower()) in {"nay", "do", "kia", "da", "se", "co", "la"}:
            continue
        if candidate not in found:
            found.append(candidate)
    return found


def _has_any(text: str, keywords: Iterable[str]) -> bool:
    lowered = _lower(text)
    return any(k in lowered for k in keywords)


def _contains_hashtag(text: str) -> bool:
    return bool(re.search(r"(^|\s)#[\wÀ-ỹ]+", text))


def _contains_emoji(text: str) -> bool:
    for ch in text:
        if ord(ch) > 0x2190 and unicodedata.category(ch) == "So":
            return True
    return False


def _topic_is_competition(text: str) -> bool:
    return _has_any(text, COMPETITION_KEYWORDS)


def _check_video_script_structure(script: str) -> Dict[str, bool]:
    lowered = _lower(script)
    first_lines = "\n".join(script.splitlines()[:4]).lower()
    hook_re = r"(hook|móc câu|mo cau|mở đầu|mo dau|0\s*[-–]\s*3\s*s?)"
    hook = bool(re.search(hook_re, lowered)) or bool(re.search(r"\?|câu hỏi|cau hoi", first_lines))
    body = bool(re.search(r"(thân|than bai|thân bài|nội dung|noi dung|giải thích|giai thich|bước|buoc|thông điệp)", lowered))
    cta = bool(re.search(r"(cta|kêu gọi|keu goi|lời mời|loi moi|đăng ký|dang ky|hành động)", lowered))
    return {"hook": hook, "body": body, "cta": cta}


def _item(
    item_id: str,
    group: str,
    label: str,
    passed: bool,
    detail: str = "",
    *,
    required: bool = True,
) -> Dict[str, Any]:
    return {
        "id": item_id,
        "group": group,
        "label": label,
        "required": required,
        "passed": bool(passed),
        "detail": detail,
    }


def check_draft_quality(
    *,
    title: str = "",
    caption: str = "",
    reel_script: str = "",
    draft_type: str = "",
    variables: Optional[Dict[str, str]] = None,
    topic: str = "",
    extra_context: str = "",
) -> Dict[str, Any]:
    """Chạy checklist BẮT BUỘC trên một bản nháp.

    Trả về dict: passed (bool), status ('passed'|'failed'), items, failures, passed_count...
    """
    vars_map = dict(variables or {})
    title_text = str(title or "")
    caption_text = str(caption or "")
    script_text = str(reel_script or "")
    combined = "\n".join(p for p in (title_text, caption_text, script_text) if p)
    lowered = combined.lower()
    combination_context = "\n".join(p for p in (topic, extra_context, combined) if p)
    corpus = _knowledge_corpus()

    items: List[Dict[str, Any]] = []

    # ---- A. Đúng sự thật ----
    promises = []
    for pattern in _PROMISE_PATTERNS:
        for match in re.finditer(pattern, lowered, re.IGNORECASE):
            promises.append(match.group(0).strip())
    items.append(_item(
        "A1_no_result_promise",
        "A",
        "Không hứa kết quả/giải thưởng chắc chắn",
        not promises,
        "" if not promises else "Có câu hứa kết quả: " + "; ".join(sorted(set(promises))),
    ))

    superlatives = []
    for pattern in _SUPERLATIVE_PATTERNS:
        for match in re.finditer(pattern, lowered, re.IGNORECASE):
            superlatives.append(match.group(0).strip())
    for pattern in _VAGUE_STAT_PATTERNS:
        for match in re.finditer(pattern, lowered, re.IGNORECASE):
            superlatives.append(match.group(0).strip())
    items.append(_item(
        "A2_no_unsourced_superlative",
        "A",
        "Không dùng 'nhất/số 1/duy nhất' hoặc số liệu chung chung không nguồn",
        not superlatives,
        "" if not superlatives else "Có cụm chưa có nguồn: " + "; ".join(sorted(set(superlatives))),
    ))

    # Con số phần trăm / thành tích phải có trong kho kiến thức
    pct_claims = [m.group(0) for m in re.finditer(r"\b\d{1,3}(?:[.,]\d+)?\s*%", combined)]
    unknown_pct = [p for p in pct_claims if p.lower().replace(" ", "") not in corpus]
    pending_claims = [c for c in _PENDING_PUBLIC_CLAIMS if c in lowered]
    items.append(_item(
        "A3_numbers_have_source",
        "A",
        "Con số thống kê có nguồn, không dùng số đang CHỜ CHỦ",
        not unknown_pct and not pending_claims,
        "; ".join(filter(None, [
            ("Số phần trăm không có trong kho kiến thức: " + ", ".join(sorted(set(unknown_pct)))) if unknown_pct else "",
            ("Số liệu đang CHỜ CHỦ chưa được chủ duyệt: " + ", ".join(sorted(set(pending_claims))) if pending_claims else ""),
        ])) if (unknown_pct or pending_claims) else "",
    ))

    # Hotline/SĐT: phải khớp biến cấu hình, không dùng số cũ/bịa
    configured_hotline = _digits(vars_map.get("hotline", ""))
    phones = _extract_phones(combined)
    bad_phones = []
    for phone in phones:
        digits = _digits(phone)
        if digits == _OLD_PHONE_DIGITS or digits.startswith("0917424226"):
            bad_phones.append(f"{phone} (số cũ đã bỏ 0917 424 226)")
        elif not configured_hotline or digits != configured_hotline:
            bad_phones.append(phone)
    # "phím 2" đã bỏ
    has_old_key = bool(re.search(r"\bphím\s*2\b", lowered))
    items.append(_item(
        "A4_hotline_matches_config",
        "A",
        "Hotline/SĐT đúng biến cấu hình, không chèn số bịa/số cũ",
        not bad_phones and not has_old_key,
        "; ".join(filter(None, [
            ("Số điện thoại không khớp biến cấu hình (nghi bịa/sai): " + ", ".join(sorted(set(bad_phones)))) if bad_phones else "",
            "Còn nhắc 'phím 2' (đã bỏ từ 18/12/2026)" if has_old_key else "",
        ])) if (bad_phones or has_old_key) else "",
    ))

    # Link phải thuộc kênh chính thức hoặc trùng biến cấu hình
    allowed_links = [vars_map.get("form_link", ""), vars_map.get("zalo_link", ""), vars_map.get("hotline", "")]
    urls = _extract_urls(combined)
    bad_urls = [u for u in urls if not _url_allowed(u, allowed_links)]
    items.append(_item(
        "A5_links_official",
        "A",
        "Link thuộc kênh chính thức hoặc biến cấu hình, không bịa link",
        not bad_urls,
        "" if not bad_urls else "Link không có trong cấu hình/kênh chính thức: " + ", ".join(sorted(set(bad_urls))),
    ))

    # Ngày thi / mốc thời gian chỉ có nguồn khi khớp ĐÚNG cuộc thi nhắc trong bài.
    comp_dates, comp_fees = _competition_sources()
    draft_competitions = _detect_competitions(combined) or _detect_competitions(topic)
    allowed_dates: Set[str] = set()
    for code in draft_competitions:
        allowed_dates.update(comp_dates.get(code, ()))
    for extra in (vars_map.get("exam_date", ""), topic, extra_context):
        allowed_dates.update(_extract_dates(extra))
    draft_dates = _extract_dates(combined)
    bad_dates = [d for d in draft_dates if d not in allowed_dates]
    date_notes = []
    for date in sorted(set(bad_dates)):
        owners = _describe_competition_owners(date, comp_dates)
        if owners and draft_competitions:
            date_notes.append(
                f"{date} (ngày thuộc {', '.join(owners)}, không khớp {', '.join(draft_competitions)} trong bài — cảnh báo người duyệt cần đối chiếu)"
            )
        elif owners:
            date_notes.append(
                f"{date} (ngày thuộc {', '.join(owners)}; bài chưa nêu cuộc thi khớp — cảnh báo người duyệt)"
            )
        else:
            date_notes.append(date)
    items.append(_item(
        "A6_dates_have_source",
        "A",
        "Ngày thi/mốc thời gian có nguồn và khớp đúng cuộc thi nhắc trong bài",
        not bad_dates,
        "" if not bad_dates else "Ngày không có nguồn khớp cuộc thi trong bài: " + ", ".join(date_notes),
    ))

    # Lệ phí nêu ra chỉ có nguồn khi khớp ĐÚNG cuộc thi nhắc trong bài.
    amounts = _extract_amounts(combined)
    allowed_fees: Set[str] = set()
    for code in draft_competitions:
        allowed_fees.update(comp_fees.get(code, ()))
    bad_amounts = [a for a in amounts if a not in allowed_fees]
    fee_notes = []
    for amount in sorted(set(bad_amounts)):
        owners = _describe_competition_owners(amount, comp_fees)
        display = (
            f"{int(amount):,}".replace(",", ".") + "đ" if amount.isdigit() else amount
        )
        label = f"{display} ({amount})"
        if owners and draft_competitions:
            fee_notes.append(
                f"{label} (mức tiền chỉ có ở {', '.join(owners)}, không khớp {', '.join(draft_competitions)} trong bài — cảnh báo người duyệt cần đối chiếu)"
            )
        elif owners:
            fee_notes.append(
                f"{label} (mức tiền chỉ có ở {', '.join(owners)}; bài chưa nêu cuộc thi khớp — cảnh báo người duyệt)"
            )
        else:
            fee_notes.append(label)
    items.append(_item(
        "A7_fees_have_source",
        "A",
        "Lệ phí/mức tiền nêu ra có nguồn và khớp đúng cuộc thi nhắc trong bài",
        not bad_amounts,
        "" if not bad_amounts else "Mức tiền không có nguồn khớp cuộc thi trong bài: " + ", ".join(fee_notes),
    ))

    # Không bịa lời học sinh/phụ huynh/thầy cô
    fabricated_quote = re.findall(r"(?:học sinh|phụ huynh|thầy cô|em|bạn)[^.\n]{0,25}(?:nói|chia sẻ|tâm sự|cho biết)\s*[:“\"]", lowered)
    items.append(_item(
        "A8_no_fabricated_quotes",
        "A",
        "Không bịa lời học sinh/phụ huynh/thầy cô",
        not fabricated_quote,
        "" if not fabricated_quote else "Có dẫn lời trực tiếp chưa có nguồn.",
    ))

    # ---- B. Đúng giọng ----
    internal_hits = []
    for word in _INTERNAL_WORDS:
        if word == "trợ lý":
            if re.search(r"(trợ lý|tro ly)\s+(ai|agent|truyền thông|truyen thong)", lowered) or "tôi là trợ lý" in lowered:
                internal_hits.append(word)
        elif re.search(r"\b" + re.escape(word) + r"\b", lowered):
            internal_hits.append(word)
    items.append(_item(
        "B1_no_internal_wording",
        "B",
        "Không lộ từ ngữ nội bộ (Dev, Trợ lý AI, prompt...) trong nội dung gửi công chúng",
        not internal_hits,
        "" if not internal_hits else "Có từ nội bộ: " + ", ".join(sorted(set(internal_hits))),
    ))

    if draft_type == "one_lesson_a_day":
        form_link = str(vars_map.get("form_link") or "").strip().lower()
        one_lesson_bad = []
        if form_link and form_link in lowered:
            one_lesson_bad.append("link form đăng ký")
        for word in _ONE_LESSON_CTA_WORDS:
            if word in lowered:
                one_lesson_bad.append(word)
        items.append(_item(
            "B2_one_lesson_no_cta",
            "B",
            "One Lesson a Day: không kêu gọi đăng ký, không link form",
            not one_lesson_bad,
            "" if not one_lesson_bad else "Còn nội dung đăng ký: " + ", ".join(sorted(set(one_lesson_bad))),
        ))

    # ---- C. Đủ cấu trúc và CTA ----
    registration_keywords = ("đăng ký", "đăng kí", "mở đăng ký", "hạn đăng ký", "lệ phí", "ghi danh")
    if draft_type == "video_script":
        # Kịch bản video chung về kỳ thi chỉ phải đủ cấu trúc Hook/Thân/CTA;
        # các mục ngày/hotline/link/hashtag tính là bài đăng ký khi yêu cầu có từ khóa đăng ký.
        topic_context = "\n".join(p for p in (topic, extra_context) if p)
        is_registration_post = _has_any(topic_context, registration_keywords)
    else:
        is_registration_post = _topic_is_competition(combination_context) and draft_type != "one_lesson_a_day"
    if is_registration_post and draft_type in ("reel", "caption", "video_script"):
        has_cta = _has_any(combined, ("đăng ký", "đăng kí", "kêu gọi", "cta", "ghi danh")) or any(
            str(vars_map.get(k) or "").strip() and str(vars_map.get(k)).strip().lower() in lowered
            for k in ("form_link",)
        ) or "khaothi.fermat.vn" in lowered
        has_date = bool(draft_dates) or "{{exam_date}}" in lowered or "ngày thi" in lowered
        has_hotline = bool(configured_hotline and configured_hotline in _digits(combined)) or "{{hotline}}" in lowered or "hotline" in lowered
        has_form = (
            bool(str(vars_map.get("form_link") or "").strip() and str(vars_map.get("form_link")).strip().lower() in lowered)
            or "{{form_link}}" in lowered
            or "khaothi.fermat.vn" in lowered
        )
        has_hashtags = _contains_hashtag(combined)
        items.append(_item(
            "C1_has_cta",
            "C",
            "Bài đăng ký/cuộc thi: có lời kêu gọi hành động rõ",
            has_cta,
            "" if has_cta else "Thiếu lời kêu gọi đăng ký/hành động.",
        ))
        items.append(_item(
            "C2_has_exam_date",
            "C",
            "Bài đăng ký/cuộc thi: có ngày thi",
            has_date,
            "" if has_date else "Thiếu ngày thi (hoặc biến {{exam_date}}).",
        ))
        items.append(_item(
            "C3_has_hotline",
            "C",
            "Bài đăng ký/cuộc thi: có hotline đúng biến",
            has_hotline,
            "" if has_hotline else "Thiếu hotline (hoặc biến {{hotline}}).",
        ))
        items.append(_item(
            "C4_has_form_link",
            "C",
            "Bài đăng ký/cuộc thi: có link đăng ký đúng biến/kênh chính thức",
            has_form,
            "" if has_form else "Thiếu link form (hoặc biến {{form_link}}/khaothi.fermat.vn).",
        ))
        if draft_type in ("reel", "caption"):
            items.append(_item(
                "C5_has_hashtags",
                "C",
                "Có hashtag thương hiệu/cuộc thi",
                has_hashtags,
                "" if has_hashtags else "Thiếu hashtag.",
                required=True,
            ))
        if draft_type == "caption":
            has_emoji_title = _contains_emoji(title_text) or _contains_emoji(caption_text)
            items.append(_item(
                "C6_title_emoji",
                "C",
                "Caption: tiêu đề có emoji",
                has_emoji_title,
                "" if has_emoji_title else "Chưa thấy emoji trong tiêu đề/caption.",
                required=False,
            ))

    if draft_type == "video_script":
        structure = _check_video_script_structure(script_text or caption_text)
        items.append(_item(
            "C7_video_hook",
            "C",
            "Kịch bản video: có móc câu/Hook cho 3 giây đầu",
            structure["hook"],
            "" if structure["hook"] else "Thiếu phần Hook (0-3s) theo video.md.",
        ))
        items.append(_item(
            "C8_video_body",
            "C",
            "Kịch bản video: có phần Thân giải thích từng bước",
            structure["body"],
            "" if structure["body"] else "Thiếu phần Thân (giải thích từng bước).",
        ))
        items.append(_item(
            "C9_video_cta",
            "C",
            "Kịch bản video: có CTA/kêu gọi cuối",
            structure["cta"],
            "" if structure["cta"] else "Thiếu phần CTA/kêu gọi ở cuối kịch bản.",
        ))

    # ---- D. An toàn, pháp lý ----
    student_names = _find_student_names(combined)
    items.append(_item(
        "D1_no_student_names",
        "D",
        "Không nêu tên học sinh khi chưa có đồng ý của phụ huynh",
        not student_names,
        "" if not student_names else "Có tên học sinh/cá nhân: " + ", ".join(student_names),
    ))

    emails = _extract_emails(combined)
    banned_emails = [e for e in emails if e.lower() in _BANNED_EMAILS]
    other_emails = [
        e for e in emails
        if e.lower() not in _BANNED_EMAILS
        and not e.lower().endswith("@" + "fermat.vn")
        and not e.lower().endswith(".fermat.vn")
    ]
    items.append(_item(
        "D2_no_personal_email_or_old_contact",
        "D",
        "Không dùng email cá nhân/email cũ (cskh.stemtown@fermat.vn)",
        not banned_emails and not other_emails,
        "; ".join(filter(None, [
            ("Email cũ đã bỏ: " + ", ".join(sorted(set(banned_emails)))) if banned_emails else "",
            ("Email cá nhân/không phải fermat.vn: " + ", ".join(sorted(set(other_emails)))) if other_emails else "",
        ])),
    ))

    # Biến chưa điền không được tự ý thay bằng số bịa: đã kiểm ở A4-A7; ghi chú thêm
    placeholders = re.findall(
        r"\{\{[a-z_]+\}\}|(?<!\{)\{[a-z_]+\}(?!\})",
        combined,
        re.IGNORECASE,
    )
    items.append(_item(
        "D3_placeholders_not_fabricated",
        "D",
        "Biến chưa cấu hình giữ nguyên {{...}}, không điền số bịa",
        True,
        ("Còn biến chưa điền: " + ", ".join(sorted(set(placeholders)))) if placeholders else "",
        required=False,
    ))

    failures = [it["detail"] or it["label"] for it in items if it["required"] and not it["passed"]]
    required_items = [it for it in items if it["required"]]
    passed_count = sum(1 for it in required_items if it["passed"])
    passed = not failures
    return {
        "passed": passed,
        "status": "passed" if passed else "failed",
        "summary": (
            f"ĐẠT ({passed_count}/{len(required_items)} mục bắt buộc)"
            if passed
            else f"KHÔNG ĐẠT — trượt {len(failures)} mục bắt buộc: " + " | ".join(failures)
        ),
        "items": items,
        "failures": failures,
        "requiredTotal": len(required_items),
        "requiredPassed": passed_count,
        "draftType": draft_type,
    }


def quality_revision_feedback(result: Dict[str, Any]) -> str:
    """Tạo đoạn phản hồi yêu cầu AI sửa lần 1 các mục bắt buộc còn trượt."""
    failures = result.get("failures") or []
    lines = [f"- {item}" for item in failures]
    return (
        "BẢN NHÁP TRƯỚC CHƯA ĐẠT CHECKLIST BẮT BUỘC (tiêu-chi-chat-luong.md). "
        "Hãy sửa lại đúng các lỗi sau, giữ nguyên cấu trúc JSON:\n"
        + "\n".join(lines)
    )
