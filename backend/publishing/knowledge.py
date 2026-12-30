"""Kho kiến thức Agent truyền thông Fermat Tech (bản trong repo: backend/publishing/knowledge/).

- Nguồn gốc: ~/hermes-workspace/projects/ft-workspace/kien-thuc/*.md (trừ YEU-CAU-TRO-LY.md).
- Mục "CHỜ CHỦ" giữ nguyên, không tự điền số liệu.
- Mỗi loại việc chỉ nạp các file liên quan và chọn đoạn có giới hạn độ dài để prompt không quá lớn.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

KNOWLEDGE_DIR = Path(__file__).resolve().parent / "knowledge"

TASK_SOCIAL_POST = "social_post"
TASK_VIDEO_SCRIPT = "video_script"
TASK_COMMENT_REPLY = "comment_reply"
TASK_WEEKLY_PLAN = "weekly_plan"

VALID_TASKS = (
    TASK_SOCIAL_POST,
    TASK_VIDEO_SCRIPT,
    TASK_COMMENT_REPLY,
    TASK_WEEKLY_PLAN,
)

# Ghép file kiến thức theo loại việc (phiếu 30/12/2026).
TASK_FILES: Dict[str, Tuple[str, ...]] = {
    # bài mạng xã hội = thương hiệu + theo kênh + an toàn + tiêu chí
    TASK_SOCIAL_POST: ("thuong-hieu", "noi-dung-theo-kenh", "an-toan-phap-ly", "tieu-chi-chat-luong"),
    # kịch bản video = bài mạng xã hội + video
    TASK_VIDEO_SCRIPT: ("thuong-hieu", "noi-dung-theo-kenh", "an-toan-phap-ly", "tieu-chi-chat-luong", "video"),
    # trả lời bình luận = thương hiệu + an toàn + mẫu trả lời + tiêu chí
    TASK_COMMENT_REPLY: ("thuong-hieu", "an-toan-phap-ly", "tra-loi-binh-luan", "tieu-chi-chat-luong"),
    # lập kế hoạch tuần = lịch nội dung + theo kênh + thương hiệu + an toàn + tiêu chí
    TASK_WEEKLY_PLAN: (
        "thuong-hieu",
        "noi-dung-theo-kenh",
        "lich-noi-dung",
        "an-toan-phap-ly",
        "tieu-chi-chat-luong",
    ),
}

# Ưu tiên chọn mục (theo tiêu đề ##) khi file dài hơn ngân sách chữ.
_SECTION_PRIORITY_BY_FILE: Dict[str, Tuple[str, ...]] = {
    "thuong-hieu": (
        "Giọng văn",
        "Từ nên",
        "Kênh chính thức",
        "Cuộc thi",
        "Xưng hô",
        "Fermat Tech là ai",
        "Sản phẩm",
        "Khách hàng",
        "Logo",
    ),
    "noi-dung-theo-kenh": (
        "Khung chung",
        "Facebook",
        "Zalo",
        "Website",
        "Tần suất",
        "Ví dụ tạm",
    ),
    "an-toan-phap-ly": (
        "Dữ liệu cá nhân",
        "Không hứa kết quả",
        "Quy định quảng cáo",
        "Bản quyền",
        "Đính chính",
    ),
    "tieu-chi-chat-luong": (
        "A. Đúng sự thật",
        "B. Đúng giọng",
        "C. Đủ cấu trúc",
        "D. An toàn",
        "F. Cách ghi",
        "E. Chất lượng",
        "5 ví dụ",
    ),
    "video": (
        "Cấu trúc kịch bản",
        "Thông số",
        "Chuẩn hiện có",
        "Ai làm phần nào",
        "Danh sách kiểm",
        "Nhạc, giọng",
    ),
    "tra-loi-binh-luan": (
        "Mẫu theo chủ đề",
        "Nguyên tắc",
        "Khi nào CHUYỂN",
        "Khuôn nháp",
    ),
    "lich-noi-dung": (
        "Mốc cuộc thi",
        "Dạng bài lặp lại",
        "Dịp trong năm",
        "Lịch mẫu",
        "Nguyên tắc",
    ),
}

# Chọn mục của noi-dung-theo-kenh theo loại kênh (không để Facebook chiếm hết).
_CHANNEL_SECTION_BY_KIND: Dict[str, str] = {
    "facebook_page": "Facebook",
    "manual_facebook_group": "Facebook",
    "manual_zalo_group": "Zalo",
    "zalo_personal_group": "Zalo",
    "zalo_oa": "Zalo",
    "web_webhook": "Website",
    "web_wordpress": "Website",
    "email_newsletter": "Website",
    # bí danh ngắn dùng trong test/cấu hình
    "facebook": "Facebook",
    "zalo": "Zalo",
    "website": "Website",
    "web": "Website",
}
_CHANNEL_SECTION_KEYWORDS = ("Facebook", "Zalo", "Website")

# Ngân sách chữ theo mục (đủ trọn quy tắc, không nhồi cả 67KB).
DEFAULT_FILE_BUDGET = 5600
_FILE_BUDGET_OVERRIDES = {
    "thuong-hieu": 5800,
    "noi-dung-theo-kenh": 4700,
    "an-toan-phap-ly": 6400,
    "tieu-chi-chat-luong": 3600,
    "video": 5400,
    "tra-loi-binh-luan": 8200,
    "lich-noi-dung": 5800,
}
DEFAULT_TOTAL_BUDGET = 30000

# Hotline còn để trong file gốc (chưa chốt) và số liệu CHỜ CHỦ không được đi vào prompt.
_HOTLINE_PATTERN = re.compile(
    r"0[\s.\-]?9[\s.\-]?6[\s.\-]?9[\s.\-]?6[\s.\-]?2[\s.\-]?7[\s.\-]?1[\s.\-]?6[\s.\-]?2"
)
_PENDING_FIGURE_PATTERNS: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b20\s+cuộc thi(?:\s+ở\s+14\s+môn|\s*/\s*14\s+môn)?", re.IGNORECASE), "[số liệu CHỜ CHỦ]"),
    (re.compile(r"\b14\s+môn\b", re.IGNORECASE), "[số liệu CHỜ CHỦ]"),
    (re.compile(r"\b107\s+huy chương(?:\s+Vàng)?", re.IGNORECASE), "[số liệu CHỜ CHỦ]"),
    (re.compile(r"\b97[.,]5\s*%"), "[số liệu CHỜ CHỦ]"),
    (re.compile(r"\b273\s*/\s*280\b"), "[số liệu CHỜ CHỦ]"),
)
_SINGLE_BRACE_VAR = re.compile(r"(?<!\{)\{([A-Za-z_][A-Za-z0-9_]*)\}(?!\})")


@lru_cache(maxsize=32)
def load_knowledge(name: str) -> str:
    """Đọc nội dung một file kiến thức trong repo (name không có .md)."""
    filename = name if name.endswith(".md") else f"{name}.md"
    path = KNOWLEDGE_DIR / filename
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


def knowledge_files_for_task(task_type: str) -> Tuple[str, ...]:
    """Danh sách file kiến thức cần nạp cho một loại việc."""
    return TASK_FILES.get(str(task_type or "").strip(), TASK_FILES[TASK_SOCIAL_POST])


@lru_cache(maxsize=32)
def _split_sections(name: str) -> Tuple[str, Tuple[Tuple[str, str], ...]]:
    text = load_knowledge(name)
    if not text:
        return "", ()
    lines = text.splitlines()
    header_lines: List[str] = []
    sections: List[Tuple[str, List[str]]] = []
    current_title: str | None = None
    current_body: List[str] = []
    for line in lines:
        if line.startswith("## "):
            if current_title is not None:
                sections.append((current_title, current_body))
            elif header_lines:
                # giữ phần mở đầu trước mục ## đầu tiên trong header
                pass
            current_title = line[3:].strip()
            current_body = []
        elif current_title is not None:
            current_body.append(line)
        else:
            header_lines.append(line)
    if current_title is not None:
        sections.append((current_title, current_body))
    return "\n".join(header_lines).strip(), tuple(
        (title, "\n".join(body).strip()) for title, body in sections
    )


def _is_pending_section(title: str) -> bool:
    return title.strip().upper().startswith("CHỜ CHỦ")


def _is_source_section(title: str) -> bool:
    return title.strip().lower().startswith("nguồn")


def _channel_section_keyword(channel_kind: str) -> str:
    kind = str(channel_kind or "").strip().lower()
    if not kind:
        return ""
    return _CHANNEL_SECTION_BY_KIND.get(kind, "")


def _ordered_sections(name: str, *, channel_kind: str = "") -> List[Tuple[str, str]]:
    _, sections = _split_sections(name)
    allowed_idx = set(range(len(sections)))
    if name == "noi-dung-theo-kenh" and str(channel_kind or "").strip():
        keyword = _channel_section_keyword(channel_kind)
        filtered = set()
        for idx, (title, _body) in enumerate(sections):
            lowered = title.lower()
            if "khung chung" in lowered or "tần suất" in lowered or "ví dụ tạm" in lowered:
                filtered.add(idx)
            elif any(k.lower() in lowered for k in _CHANNEL_SECTION_KEYWORDS):
                if keyword and keyword.lower() in lowered:
                    filtered.add(idx)
        allowed_idx = filtered
    priority = _SECTION_PRIORITY_BY_FILE.get(name, ())
    ordered: List[Tuple[str, str]] = []
    used = set()
    for keyword in priority:
        for idx, (title, body) in enumerate(sections):
            if idx in used or idx not in allowed_idx:
                continue
            if keyword.lower() in title.lower():
                ordered.append((title, body))
                used.add(idx)
                break
    for idx, (title, body) in enumerate(sections):
        if idx in used or idx not in allowed_idx:
            continue
        if _is_source_section(title):
            continue
        ordered.append((title, body))
    # CHỜ CHỦ luôn đi cuối để không bị trộn với nội dung chính
    ordered.sort(key=lambda item: 1 if _is_pending_section(item[0]) else 0)
    return ordered


def _sanitize_knowledge_text(text: str) -> str:
    """Che bí mật/số liệu CHỜ CHỦ khi ghép prompt; không sửa file gốc."""
    cleaned = _HOTLINE_PATTERN.sub("{{hotline}}", text)
    for pattern, replacement in _PENDING_FIGURE_PATTERNS:
        cleaned = pattern.sub(replacement, cleaned)
    # Thống nhất mọi biến dạng một ngoặc {ten} thành {{ten}}.
    cleaned = _SINGLE_BRACE_VAR.sub(lambda m: "{{" + m.group(1) + "}}", cleaned)
    return cleaned


def get_file_excerpt(name: str, *, budget: int | None = None, channel_kind: str = "") -> str:
    """Trích một file kiến thức theo mục ## ưu tiên, KHÔNG cắt giữa một mục."""
    header, _ = _split_sections(name)
    if not header and not load_knowledge(name):
        return ""
    max_chars = int(budget or _FILE_BUDGET_OVERRIDES.get(name, DEFAULT_FILE_BUDGET))
    parts: List[str] = []
    if header:
        parts.append(_sanitize_knowledge_text(header))
    used = len(parts[0]) + 2 if parts else 0
    for title, body in _ordered_sections(name, channel_kind=channel_kind):
        if _is_pending_section(title) or _is_source_section(title):
            continue
        block = _sanitize_knowledge_text(f"## {title}\n{body}".strip())
        remaining = max_chars - used
        # Chỉ nhận trọn mục; mục không đủ chỗ thì bỏ qua, không cắt giữa quy tắc.
        if len(block) > remaining:
            continue
        parts.append(block)
        used += len(block) + 2
    return "\n\n".join(parts).strip()


def pending_items_for_task(task_type: str) -> List[str]:
    """Các dòng "CHỜ CHỦ" của những file thuộc loại việc (để nhắc agent không tự điền)."""
    items: List[str] = []
    for name in knowledge_files_for_task(task_type):
        _, sections = _split_sections(name)
        for title, body in sections:
            if not _is_pending_section(title):
                continue
            for line in body.splitlines():
                clean = line.strip()
                if clean.startswith("- "):
                    clean = _sanitize_knowledge_text(clean[2:].strip())
                    if clean and clean not in items:
                        items.append(clean)
    return items


def build_knowledge_prompt_block(
    task_type: str,
    *,
    total_budget: int = DEFAULT_TOTAL_BUDGET,
    channel_kind: str = "",
    channel: Any = None,
) -> str:
    """Ghép khối kiến thức cho prompt theo loại việc, có giới hạn tổng độ dài."""
    if not str(channel_kind or "").strip() and channel is not None:
        channel_kind = str(getattr(channel, "kind", "") or "")
    names = knowledge_files_for_task(task_type)
    chunks: List[str] = []
    used = 0
    for name in names:
        file_budget = _FILE_BUDGET_OVERRIDES.get(name, DEFAULT_FILE_BUDGET)
        if name == "noi-dung-theo-kenh" and not str(channel_kind or "").strip():
            # Không biết loại kênh: nạp cả ba mục kênh, không ưu tiên riêng Facebook.
            file_budget = 7600
        excerpt = get_file_excerpt(name, budget=file_budget, channel_kind=channel_kind)
        if not excerpt:
            continue
        block = f"### Nguồn: {name}.md\n{excerpt}"
        if used + len(block) > total_budget and chunks:
            break
        chunks.append(block)
        used += len(block) + 2
    if not chunks:
        return ""

    pending = pending_items_for_task(task_type)
    pending_lines = []
    for item in pending[:20]:
        pending_lines.append(f"- {_sanitize_knowledge_text(item)}")
    pending_block = ""
    if pending_lines:
        pending_block = (
            "\n\n### CHỜ CHỦ — KHÔNG ĐƯỢC TỰ ĐIỀN\n"
            "Những thông tin dưới đây chưa có dữ liệu chốt từ chủ dự án. Tuyệt đối không tự bịa "
            "hotline, lệ phí, ngày thi, địa chỉ, số liệu; nếu cần thì giữ nguyên dấu {{biến}} "
            "(ví dụ {{hotline}}, {{form_link}}, {{exam_date}}, {{zalo_link}}) hoặc hỏi lại người soạn.\n"
            + "\n".join(pending_lines)
        )
    return "KHO KIẾN THỨC BẮT BUỘC (nguồn trong repo backend/publishing/knowledge):\n\n" + "\n\n".join(chunks) + pending_block


def knowledge_task_for_draft_type(draft_type: str) -> str:
    """Ánh xạ loại bản nháp GĐ1 sang loại việc để chọn kiến thức."""
    mapping = {
        "reel": TASK_VIDEO_SCRIPT,
        "video_script": TASK_VIDEO_SCRIPT,
        "caption": TASK_SOCIAL_POST,
        "one_lesson_a_day": TASK_SOCIAL_POST,
        "weekly_plan": TASK_WEEKLY_PLAN,
        "comment_reply": TASK_COMMENT_REPLY,
    }
    return mapping.get(str(draft_type or "").strip(), TASK_SOCIAL_POST)


def infer_task_type_from_text(text: str) -> str:
    """Nhận dạng loại việc từ câu người dùng nhập (chat), để chọn kiến thức phù hợp."""
    lowered = str(text or "").lower()
    # Ý định trả lời bình luận / kế hoạch tuần xét TRƯỚC video/reel
    # (vd "trả lời bình luận về video", "kế hoạch tuần có 2 reel").
    if any(k in lowered for k in ("trả lời bình luận", "trả lời tin nhắn", "soạn trả lời", "phản hồi bình luận")):
        return TASK_COMMENT_REPLY
    if any(k in lowered for k in ("kế hoạch tuần", "lịch nội dung", "lịch đăng", "lên lịch tuần")):
        return TASK_WEEKLY_PLAN
    if any(k in lowered for k in ("kịch bản video", "video 30", "video ngắn", "reel", "video")):
        return TASK_VIDEO_SCRIPT
    return TASK_SOCIAL_POST


def infer_draft_type_from_text(text: str) -> str:
    """Nếu câu nhập trong chat là yêu cầu kịch bản video thì dùng draft_type video_script."""
    task = infer_task_type_from_text(text)
    if task == TASK_VIDEO_SCRIPT:
        return "video_script"
    if task == TASK_WEEKLY_PLAN:
        return "weekly_plan"
    return "caption"


def max_prompt_chars() -> int:
    """Giới hạn mềm để test kiểm tra prompt không nhồi toàn bộ 67KB."""
    return DEFAULT_TOTAL_BUDGET + 9000
