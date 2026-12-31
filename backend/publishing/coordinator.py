"""GĐ1b — Trợ lý truyền thông chính (điều phối viên): chat, quy tắc, phiếu nền, lịch định kỳ.

Nguyên tắc an toàn:
- Không tự đăng bài, không tự trả lời bình luận; mọi đăng đều qua người duyệt.
- AI chỉ gọi qua lớp sẵn có `documents.ai_service.execute_ai_command` (không thêm khóa mới).
- Việc dài chạy nền bằng management command `run_publishing_agent` (timer do chủ cài sau).
"""

from __future__ import annotations

import logging
import re
import unicodedata
from datetime import datetime, time, timedelta
from typing import Any, Dict, List, Optional, Tuple

from django.db import transaction
from django.utils import timezone

from authentication.models import UserProfile
from authentication.notifications import notify_workspace
from documents.ai_service import execute_ai_command

from .agent import (
    analyze_inbox_item,
    check_schedule_alerts,
    create_video_job_from_draft,
    describe_video_script,
    discard_pending_video_draft,
    generate_page_draft,
    generate_video_draft,
    get_agent_rules,
    get_pending_video_draft,
    is_video_cancel,
    is_video_confirm,
    parse_video_request,
)
from .attachments import (
    IMAGE_NOTE_VI,
    build_attachment_context,
    attachments_have_images,
    model_supports_images,
)
from .models import (
    AgentMessage,
    AgentRule,
    AgentSchedule,
    AssistantRequestLog,
    CoordinatorJob,
    PostPlan,
    PostVariant,
    PublishChannel,
)
from .prompts import (
    build_assistant_chat_prompt,
    build_job_follow_up_prompt,
    parse_job_follow_up_output,
)

logger = logging.getLogger(__name__)

WEEKDAY_LABELS = ["Thứ 2", "Thứ 3", "Thứ 4", "Thứ 5", "Thứ 6", "Thứ 7", "Chủ nhật"]
WEEK_DAYS = list(WEEKDAY_LABELS)
STALE_RUNNING_AFTER = timedelta(minutes=10)


# ==============================================================================
# Tiện ích văn bản tiếng Việt (giữ độ dài để cắt đúng vị trí trên chuỗi gốc)
# ==============================================================================

def _fold_char(ch: str) -> str:
    low = ch.lower()
    if low == "đ":
        return "d"
    base = unicodedata.normalize("NFD", low)
    base = "".join(c for c in base if unicodedata.category(c) != "Mn")
    return base or low


def fold_text(text: str) -> str:
    """Bỏ dấu tiếng Việt, giữ nguyên độ dài chuỗi để cắt chỉ số trên bản gốc."""
    return "".join(_fold_char(c) for c in str(text or "")).lower()


def _remove_pattern(text: str, folded: str, pattern: str) -> str:
    spans = [m.span() for m in re.finditer(pattern, folded)]
    if not spans:
        return text
    parts: List[str] = []
    last = 0
    for start, end in spans:
        parts.append(text[last:start])
        last = end
    parts.append(text[last:])
    return re.sub(r"\s+", " ", "".join(parts)).strip(" ,.;:-–—")


def _strip_leading_fillers(text: str) -> str:
    current = str(text or "").strip()
    for _ in range(4):
        folded = fold_text(current)
        match = re.match(r"^(?:vao luc|vao| luc|luc|moi|hang|hang ngay|moi ngay)\s+", folded)
        if not match:
            break
        current = current[match.end():].strip(" ,.;:-–—")
    return current


def _format_time(value: time) -> str:
    return f"{value.hour:02d}:{value.minute:02d}"


def weekday_label(weekday: Optional[int]) -> str:
    if weekday is None or not (0 <= weekday <= 6):
        return ""
    return WEEKDAY_LABELS[weekday]


# ==============================================================================
# Quy tắc / ghi nhớ
# ==============================================================================

def ensure_default_schedule(user: UserProfile) -> AgentSchedule:
    """Tạo lịch mặc định nhắc sót bài 08:00 hằng ngày cho từng người dùng (kể cả đã xóa mềm)."""
    schedule = (
        AgentSchedule.objects.filter(user=user, is_default=True)
        .order_by("id")
        .first()
    )
    if schedule:
        return schedule
    return AgentSchedule.objects.create(
        user=user,
        title="Nhắc sót bài đăng",
        prompt="Kiểm tra kênh sắp trễ hoặc sót bài đăng trong tuần và nhắc chị xử lý.",
        schedule_type=AgentSchedule.TYPE_DAILY,
        time_of_day=time(8, 0),
        action=AgentSchedule.ACTION_CHECK_POSTS,
        is_default=True,
        is_active=True,
    )


def derive_conversation_title(text: str, attachments: Optional[List[Any]] = None) -> str:
    raw = re.sub(r"\s+", " ", str(text or "")).strip()
    if raw:
        title = raw[:80].strip()
        return title if len(title) <= 80 else title[:77].rstrip() + "..."
    for att in attachments or []:
        name = str(getattr(att, "original_name", "") or "").strip()
        if name:
            prefix = "Ảnh" if getattr(att, "kind", "") == "image" else "Tệp"
            return f"{prefix}: {name}"[:80]
    return "Cuộc trò chuyện mới"


def save_message(
    user: UserProfile,
    role: str,
    content: str,
    *,
    kind: str = AgentMessage.KIND_CHAT,
    job: Optional[CoordinatorJob] = None,
    conversation=None,
    attachments: Optional[List[Any]] = None,
) -> AgentMessage:
    message = AgentMessage.objects.create(
        user=user,
        role=role,
        content=str(content or "").strip(),
        kind=kind,
        job=job,
        conversation=conversation,
    )
    if attachments:
        for attachment in attachments:
            attachment.message = message
            attachment.save(update_fields=["message"])
    if conversation is not None:
        fields = ["updated_at"]
        if role == AgentMessage.ROLE_USER and getattr(conversation, "is_title_auto", True):
            prior_user = conversation.messages.filter(role=AgentMessage.ROLE_USER).exclude(pk=message.pk).exists()
            if not prior_user:
                new_title = derive_conversation_title(content, attachments)
                if new_title and conversation.title != new_title:
                    conversation.title = new_title
                    fields.append("title")
        conversation.save(update_fields=fields)
    return message


def detect_teach_rule(text: str) -> Optional[str]:
    """Nhận diện câu dạy/chỉnh (vd 'giọng nhẹ hơn', 'bài nào cũng có hotline')."""
    raw = str(text or "").strip()
    if not raw or len(raw) > 500:
        return None
    folded = fold_text(raw)
    patterns = (
        r"\btu gio\b",
        r"\btu nay\b",
        r"\bghi nho\b",
        r"\bnho la\b",
        r"\bnho rang\b",
        r"\bquy tac\b",
        r"\bbai nao cung\b",
        r"\bmoi bai\b",
        r"\btat ca (?:cac )?bai\b",
        r"\bluon (?:co|them|nho|viet|dung|chen)\b",
        r"^\s*(?:dung(?!\s+(?:roi|vay|a|nhe|nha|phai|cam on|lun))|khong duoc|khong nen)\b",
        r"\b(?:giong|van phong|cach viet|bai viet|do dai)\b.{0,40}\b(?:hon|nhe|ngan|dai|than thien|trang trong|gan gui|tre trung)\b",
        r"\b(?:viet|soan|dang)\b.{0,30}\b(?:ngan hon|dai hon|nhe hon|trang trong hon|than thien hon|gan gui hon|tre trung hon)\b",
    )
    if not any(re.search(pattern, folded) for pattern in patterns):
        return None
    cleaned = re.sub(
        r"^\s*(?:nhớ là|nhớ rằng|ghi nhớ|quy tắc|từ giờ|từ nay)\s*[:\-]?\s*",
        "",
        raw,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"^(?:từ giờ|từ nay)\s+", "", cleaned, flags=re.IGNORECASE).strip(" ,.;:-–—")
    if len(cleaned) < 2:
        cleaned = raw
    return cleaned[:500]


_RULE_ATTEMPT_PATTERNS = (
    r"\bnho\b",
    r"\bghi nho\b",
    r"\bquy tac\b",
    r"\btu (?:gio|nay)\b",
    r"\bbat buoc\b",
    r"\bmoi (?:bai|lan|khi)\b",
    r"\bbai nao\b",
    r"\bluon\b",
    r"\bkhong (?:duoc|nen)\b",
    r"\bphai\b",
    r"\bhan che\b",
    r"\btranh\b",
    r"^\s*(?:(?:dung)(?!\s+(?:roi|vay|a|nhe|nha|phai|cam on|lun))\b|khong\b)",
    r"\b(?:giong|van phong|cach viet|do dai|style)\b",
    r"\b(?:viet|soan|dang|lam)\b.{0,30}\b(?:ngan hon|dai hon|nhe hon|trang trong hon|than thien hon|gan gui hon|tre trung hon|ngan gon|don gian hon)\b",
)


def looks_like_rule_attempt(text: str) -> bool:
    """Câu có vẻ đang dặn quy tắc/ghi nhớ nhưng parser chưa nhận ra."""
    folded = fold_text(text)
    return any(re.search(pattern, folded) for pattern in _RULE_ATTEMPT_PATTERNS)


_SAVED_CLAIM_RE = re.compile(
    r"\b(?:da|se|toi se|em se|chi se)\s+(?:ghi\s*nho|nho|luu)\b"
)


def reply_claims_remembered(reply: str) -> bool:
    """AI chat không được nói như đã lưu quy tắc khi thực tế chưa lưu."""
    folded = fold_text(reply)
    if "da ghi nho" in folded or "da luu" in folded:
        return True
    return bool(_SAVED_CLAIM_RE.search(folded))


def create_or_get_rule(user: UserProfile, content: str, *, source: str = AgentRule.SOURCE_CHAT) -> Tuple[AgentRule, bool]:
    cleaned = str(content or "").strip()[:1000]
    existing = AgentRule.objects.filter(user=user, is_active=True, content__iexact=cleaned).first()
    if existing:
        return existing, False
    return AgentRule.objects.create(user=user, content=cleaned, source=source, is_active=True), True


# ==============================================================================
# Phân tích lịch định kỳ từ câu chat
# ==============================================================================

_WEEKDAY_PATTERNS = (
    (r"\bchu\s*nhat\b", 6),
    (r"\bthu\s*(?:hai|2)\b", 0),
    (r"\bthu\s*(?:ba|3)\b", 1),
    (r"\bthu\s*(?:tu|4)\b", 2),
    (r"\bthu\s*(?:nam|5)\b", 3),
    (r"\bthu\s*(?:sau|6)\b", 4),
    (r"\bthu\s*(?:bay|7)\b", 5),
)


def _find_weekday(folded: str) -> Optional[int]:
    for pattern, value in _WEEKDAY_PATTERNS:
        if re.search(pattern, folded):
            return value
    return None


def parse_schedule_command(text: str) -> Optional[Dict[str, Any]]:
    """Đọc câu đặt lịch tiếng Việt: giờ, ngày/thứ lặp lại, việc cần nhắc."""
    raw = str(text or "").strip()
    if not raw:
        return None
    folded = fold_text(raw)
    # Câu giao việc soạn hàng loạt (vd "Soạn cả tuần bài nhắc thi thứ 7") không phải đặt lịch,
    # dù có chữ "nhắc" và thứ trong tuần. Để luồng giao việc dài xử lý.
    looks_like_job = (
        ("ca tuan" in folded or "ca 7 ngay" in folded or "7 bai" in folded or "bay bai" in folded)
        and any(key in folded for key in ("soan", "len", "lap", "viet"))
    ) or bool(re.search(r"\b(?:bai|mau|noi dung|chu de)\s+nhac\b", folded))
    if looks_like_job:
        return None
    has_schedule_verb = (
        any(key in folded for key in ("dat lich", "hen gio", "lich dinh ky"))
        or bool(re.search(r"(?<![a-z0-9])nhac\s+(?:toi|minh|em|chi|anh)\b", folded))
        or bool(re.match(r"^\s*nhac\b", folded))
    )
    if not has_schedule_verb:
        return None

    weekday = _find_weekday(folded)
    daily_markers = any(
        key in folded
        for key in ("hang ngay", "moi ngay", "hang sang", "moi sang", "hang chieu", "moi chieu", "hang toi", "moi toi")
    )
    weekly_markers = any(key in folded for key in ("hang tuan", "moi tuan", "hang tuan nay", "moi thu"))
    time_match = re.search(r"(?<!\d)(\d{1,2})\s*(?:h(?![a-z])|gio(?![a-z])|:)\s*(\d{0,2})", folded)
    if not time_match and not (weekday is not None or daily_markers or weekly_markers):
        return None

    hour, minute = 8, 0
    if time_match:
        hour = int(time_match.group(1))
        minute = int(time_match.group(2) or 0)
        if len(time_match.group(2) or "") > 2:
            minute = int((time_match.group(2) or "0")[:2])
    raw_lower = raw.lower()
    if hour < 12 and ("chiều" in raw_lower or "tối" in raw_lower):
        hour += 12
    if not (0 <= hour <= 23):
        hour = 8
    if not (0 <= minute <= 59):
        minute = 0

    if weekday is not None:
        schedule_type = AgentSchedule.TYPE_WEEKLY
    elif weekly_markers:
        schedule_type = AgentSchedule.TYPE_WEEKLY
        weekday = 0
    else:
        schedule_type = AgentSchedule.TYPE_DAILY
        weekday = None

    # Tách phần việc sau "nhắc tôi"/"nhắc ..." (dùng bản bỏ dấu để bắt cả không dấu)
    marker_match = re.search(r"nhac\s+(?:toi|minh|em|chi)?\s*", folded)
    if marker_match:
        task_raw = raw[marker_match.end():]
    else:
        task_raw = raw

    token_patterns = (
        r"(?<!\d)\d{1,2}\s*(?:h(?![a-z])|gio(?![a-z])|:)\s*\d{0,2}(?:\s*(?:sang|chieu|toi|trua))?",
        r"\bchu\s*nhat\b",
        r"\bthu\s*(?:hai|ba|tu|nam|sau|bay|2|3|4|5|6|7)\b",
        r"\bhang\s*(?:ngay|tuan|sang|chieu|toi)\b",
        r"\bmoi\s*(?:ngay|tuan|sang|chieu|toi|thu)\b",
        r"\bvao luc\b",
        r"\bluc\b",
        r"\bvao\b",
    )
    task_clean = task_raw
    for pattern in token_patterns:
        task_clean = _remove_pattern(task_clean, fold_text(task_clean), pattern)
    task_clean = _strip_leading_fillers(task_clean)
    task_clean = re.sub(r"\s+", " ", task_clean).strip(" ,.;:-–—")
    if not task_clean:
        task_clean = "Nhắc việc định kỳ"
    title = task_clean[:1].upper() + task_clean[1:]
    task_folded_clean = fold_text(task_clean)

    action = AgentSchedule.ACTION_REMINDER
    if "sot bai" in task_folded_clean or (
        "kiem tra" in task_folded_clean and "lich dang" in task_folded_clean
    ) or ("nhac" in task_folded_clean and "sot" in task_folded_clean):
        action = AgentSchedule.ACTION_CHECK_POSTS

    return {
        "title": title[:255],
        "prompt": task_clean[:1000],
        "schedule_type": schedule_type,
        "weekday": weekday,
        "time_of_day": time(hour, minute),
        "action": action,
        "raw": raw,
    }


def create_schedule_from_text(user: UserProfile, text: str) -> Optional[AgentSchedule]:
    parsed = parse_schedule_command(text)
    if not parsed:
        return None
    return AgentSchedule.objects.create(
        user=user,
        title=parsed["title"],
        prompt=parsed["prompt"],
        schedule_type=parsed["schedule_type"],
        weekday=parsed["weekday"],
        time_of_day=parsed["time_of_day"],
        action=parsed["action"],
        is_default=False,
        is_active=True,
    )


def describe_schedule(schedule: AgentSchedule) -> str:
    time_text = _format_time(schedule.time_of_day)
    if schedule.schedule_type == AgentSchedule.TYPE_WEEKLY:
        repeat = f"hằng tuần vào {weekday_label(schedule.weekday) or 'Thứ 2'}"
    else:
        repeat = "hằng ngày"
    return f"{time_text} {repeat}"


# ==============================================================================
# Phát hiện việc dài (phiếu nền)
# ==============================================================================

def accessible_channels(user: UserProfile) -> List[PublishChannel]:
    qs = PublishChannel.objects.filter(is_active=True).order_by("name", "id")
    if str(getattr(user, "role", "")).upper() == "ADMIN":
        return list(qs)
    from django.db.models import Q

    return list(qs.filter(Q(is_shared=True) | Q(owner=user)))


def _extract_inbox_text(raw: str) -> str:
    for sep in ("\n", ":"):
        if sep in raw:
            after = raw.split(sep, 1)[1].strip()
            if after:
                return after
    return ""


def detect_job_request(user: UserProfile, text: str) -> Optional[Dict[str, Any]]:
    """Nhận diện yêu cầu cần phiếu nền (soạn cả tuần, phân tích bình luận...)."""
    raw = str(text or "").strip()
    if not raw:
        return None
    folded = fold_text(raw)

    weekly = (
        ("ca tuan" in folded or "ca 7 ngay" in folded or "7 bai" in folded or "bay bai" in folded
         or "tuan nay" in folded or "ke hoach tuan" in folded or "lich dang tuan" in folded)
        and any(key in folded for key in ("soan", "len", "lap", "viet"))
    )
    if weekly:
        channels = accessible_channels(user)
        matched = [ch for ch in channels if fold_text(ch.name) and fold_text(ch.name) in folded]
        if matched:
            channels = matched
        draft_type = "reel" if "reel" in folded else "caption"
        return {
            "job_type": CoordinatorJob.TYPE_WEEKLY_DRAFTS,
            "title": "Soạn nháp cả tuần",
            "payload": {
                "channel_ids": [ch.id for ch in channels],
                "draft_type": draft_type,
                "request_text": raw,
            },
            "channels": channels,
        }

    inbox = (
        any(key in folded for key in ("phan tich", "tom tat"))
        and any(key in folded for key in ("binh luan", "tin nhan", "inbox"))
    )
    if inbox:
        return {
            "job_type": CoordinatorJob.TYPE_INBOX_ANALYSIS,
            "title": "Phân tích bình luận/tin nhắn",
            "payload": {"text": _extract_inbox_text(raw), "request_text": raw},
        }
    return None


def _initial_steps_for_job(job_type: str, payload: Dict[str, Any], channels: List[PublishChannel]) -> List[Dict[str, Any]]:
    if job_type == CoordinatorJob.TYPE_WEEKLY_DRAFTS:
        steps: List[Dict[str, Any]] = []
        for channel in channels:
            for index, day in enumerate(WEEK_DAYS):
                steps.append({
                    "key": f"draft-{channel.id}-{index}",
                    "label": f"Soạn nháp {day} — {channel.name}",
                    "status": "pending",
                    "detail": "",
                })
        if not steps:
            steps.append({
                "key": "no-channel",
                "label": "Kiểm tra kênh đăng",
                "status": "pending",
                "detail": "",
            })
        return steps
    if job_type == CoordinatorJob.TYPE_INBOX_ANALYSIS:
        return [
            {"key": "split", "label": "Tách nội dung bình luận/tin nhắn", "status": "pending", "detail": ""},
            {"key": "analyze", "label": "Phân tích và gắn cờ", "status": "pending", "detail": ""},
            {"key": "summarize", "label": "Tổng hợp kết quả", "status": "pending", "detail": ""},
        ]
    return [{"key": "run", "label": "Xử lý yêu cầu", "status": "pending", "detail": ""}]


# ==============================================================================
# Xử lý tin nhắn chat
# ==============================================================================

def _assistant_context_lines(user: UserProfile) -> List[str]:
    from django.db.models import Q

    lines: List[str] = []
    channels = accessible_channels(user)
    channel_ids = [ch.id for ch in channels]
    lines.append(f"Số Page/Group đang quản lý: {len(channels)}")
    # Chỉ đếm nháp chờ duyệt nằm trên kênh người dùng được xem (hoặc do chính họ tạo).
    pending = (
        PostPlan.objects.filter(status=PostPlan.STATUS_PENDING_APPROVAL)
        .filter(Q(variants__channel_id__in=channel_ids) | Q(creator=user))
        .distinct()
        .count()
    )
    lines.append(f"Số nháp đang chờ duyệt: {pending}")
    open_jobs = CoordinatorJob.objects.filter(user=user, status__in=[CoordinatorJob.STATUS_QUEUED, CoordinatorJob.STATUS_RUNNING]).count()
    lines.append(f"Số phiếu đang chạy: {open_jobs}")
    return lines


def _assistant_turn_result(
    *,
    user_message: Optional[AgentMessage],
    assistant_message: Optional[AgentMessage] = None,
    rule: Optional[AgentRule] = None,
    job: Optional[CoordinatorJob] = None,
    schedule: Optional[AgentSchedule] = None,
    video_job=None,
) -> Dict[str, Any]:
    return {
        "userMessage": user_message,
        "assistantMessage": assistant_message,
        "rule": rule,
        "job": job,
        "schedule": schedule,
        "videoJob": video_job,
    }


def _commit_assistant_turn(request_log, mutate) -> Optional[Dict[str, Any]]:
    """Ghi các bản ghi của lượt chat + kết quả vào AssistantRequestLog trong CÙNG transaction.

    Không gọi AI trong transaction. Nếu log đã có kết quả hoặc đã bị lượt khác tiếp quản
    (quá 90 giây) thì không ghi gì để tránh sinh trùng, trả về None.
    """
    with transaction.atomic():
        if request_log is not None:
            locked = AssistantRequestLog.objects.select_for_update().filter(pk=request_log.pk).first()
            if (
                locked is None
                or locked.created_at != request_log.created_at
                or locked.response
            ):
                return None
        result = mutate()
        if request_log is not None:
            video_job = result.get("videoJob")
            refs = {
                "userMessageId": result["userMessage"].pk if result.get("userMessage") else None,
                "assistantMessageId": result["assistantMessage"].pk if result.get("assistantMessage") else None,
                "ruleId": result["rule"].pk if result.get("rule") else None,
                "scheduleId": result["schedule"].pk if result.get("schedule") else None,
                "jobId": result["job"].pk if result.get("job") else None,
                "videoJobId": video_job.pk if video_job is not None else None,
            }
            updated = AssistantRequestLog.objects.filter(
                pk=request_log.pk, created_at=request_log.created_at
            ).update(response=refs)
            if not updated:
                transaction.set_rollback(True)
                return None
        return result


def handle_assistant_message(
    user: UserProfile,
    text: str,
    *,
    request_log=None,
    conversation=None,
    attachments: Optional[List[Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Lưu tin nhắn người dùng, điều phối (dạy quy tắc / đặt lịch / tạo phiếu / trả lời).

    Các bản ghi của lượt này và `request_log.response` được ghi cùng một transaction
    (lời gọi AI nằm ngoài transaction). Trả về None nếu lượt này đã bị lượt thử lại tiếp quản.
    """
    message_text = str(text or "").strip()
    attachments = list(attachments or [])
    if not message_text and not attachments:
        raise ValueError("Tin nhắn không được để trống.")
    attachment_context = build_attachment_context(attachments)
    has_images = attachments_have_images(attachments)
    ensure_default_schedule(user)

    def save_user_message() -> AgentMessage:
        return save_message(
            user,
            AgentMessage.ROLE_USER,
            message_text,
            kind=AgentMessage.KIND_CHAT,
            conversation=conversation,
            attachments=attachments,
        )

    def save_assistant(content: str, *, kind: str = AgentMessage.KIND_CHAT, job=None) -> AgentMessage:
        return save_message(
            user,
            AgentMessage.ROLE_ASSISTANT,
            content,
            kind=kind,
            job=job,
            conversation=conversation,
        )

    conversation_id = getattr(conversation, "pk", None)

    # 0. Video: đồng ý/hủy kịch bản đang chờ, hoặc nhận lệnh "làm video về X"
    pending_video_draft = get_pending_video_draft(user, conversation_id) if message_text else None
    if pending_video_draft is not None and message_text and is_video_confirm(message_text):
        def commit_video_confirm():
            user_message = save_user_message()
            try:
                video_job = create_video_job_from_draft(pending_video_draft, user)
                reply = (
                    f"Đã tạo phiếu dựng video #{video_job.id} «{video_job.title}» và xếp vào hàng chờ. "
                    "Chị xem video trong mục Truyền thông → Hàng chờ video khi dựng xong; em không tự đăng video."
                )
                assistant = save_assistant(reply, kind=AgentMessage.KIND_CHAT)
                return _assistant_turn_result(
                    user_message=user_message, assistant_message=assistant, video_job=video_job
                )
            except ValueError as exc:
                logger.warning("Không tạo được phiếu video từ kịch bản nháp: %s", exc)
                assistant = save_assistant(
                    f"Em chưa tạo được phiếu video: {exc}",
                    kind=AgentMessage.KIND_CHAT,
                )
                return _assistant_turn_result(user_message=user_message, assistant_message=assistant)
            except Exception:
                logger.exception("Lỗi tạo phiếu video từ kịch bản nháp")
                assistant = save_assistant(
                    "Em chưa tạo được phiếu video lúc này, chị thử lại sau ít phút nhé.",
                    kind=AgentMessage.KIND_CHAT,
                )
                return _assistant_turn_result(user_message=user_message, assistant_message=assistant)

        return _commit_assistant_turn(request_log, commit_video_confirm)

    if pending_video_draft is not None and message_text and is_video_cancel(message_text):
        def commit_video_cancel():
            discard_pending_video_draft(user, conversation_id)
            user_message = save_user_message()
            assistant = save_assistant(
                "Đã bỏ kịch bản video nháp. Chị cần làm video khác thì nhắn «làm video về ...» nhé.",
                kind=AgentMessage.KIND_CHAT,
            )
            return _assistant_turn_result(user_message=user_message, assistant_message=assistant)

        return _commit_assistant_turn(request_log, commit_video_cancel)

    video_topic = parse_video_request(message_text) if message_text else None
    if video_topic is not None:
        if not str(video_topic).strip():
            def commit_video_topic():
                user_message = save_user_message()
                assistant = save_assistant(
                    "Chị cho em chủ đề video nhé, ví dụ: «làm video về kỳ thi FIMO».",
                    kind=AgentMessage.KIND_CHAT,
                )
                return _assistant_turn_result(user_message=user_message, assistant_message=assistant)

            return _commit_assistant_turn(request_log, commit_video_topic)

        try:
            draft, video_warnings = generate_video_draft(
                user, video_topic, conversation_id=conversation_id
            )
            video_reply = describe_video_script(draft.script, video_warnings)
        except Exception as exc:
            logger.warning("Chưa soạn được kịch bản video: %s", exc)
            video_reply = (
                "Em chưa soạn được kịch bản video lúc này, chị thử lại sau ít phút nhé."
            )

        def commit_video_draft():
            user_message = save_user_message()
            assistant = save_assistant(video_reply[:4000], kind=AgentMessage.KIND_CHAT)
            return _assistant_turn_result(user_message=user_message, assistant_message=assistant)

        return _commit_assistant_turn(request_log, commit_video_draft)

    # 1. Đặt lịch định kỳ
    parsed_schedule = parse_schedule_command(message_text) if message_text else None
    if parsed_schedule:
        def commit_schedule():
            user_message = save_user_message()
            schedule = AgentSchedule.objects.create(
                user=user,
                title=parsed_schedule["title"],
                prompt=parsed_schedule["prompt"],
                schedule_type=parsed_schedule["schedule_type"],
                weekday=parsed_schedule["weekday"],
                time_of_day=parsed_schedule["time_of_day"],
                action=parsed_schedule["action"],
                is_default=False,
                is_active=True,
            )
            reply = f"Đã đặt lịch: {describe_schedule(schedule)} — nhắc chị «{schedule.prompt}»."
            assistant = save_assistant(reply, kind=AgentMessage.KIND_SCHEDULE)
            return _assistant_turn_result(
                user_message=user_message, assistant_message=assistant, schedule=schedule
            )

        return _commit_assistant_turn(request_log, commit_schedule)

    # 2. Dạy quy tắc / chỉnh giọng
    rule_text = detect_teach_rule(message_text)
    if rule_text:
        def commit_rule():
            user_message = save_user_message()
            rule, created = create_or_get_rule(user, rule_text, source=AgentRule.SOURCE_CHAT)
            if created:
                reply = f"Đã ghi nhớ quy tắc: «{rule.content}». Em sẽ áp dụng khi soạn bài lần sau."
            else:
                reply = f"Quy tắc «{rule.content}» em đã ghi nhớ rồi, lần soạn sau vẫn áp dụng."
            assistant = save_assistant(reply, kind=AgentMessage.KIND_RULE)
            return _assistant_turn_result(
                user_message=user_message, assistant_message=assistant, rule=rule
            )

        return _commit_assistant_turn(request_log, commit_rule)

    if looks_like_rule_attempt(message_text):
        def commit_rule_attempt():
            user_message = save_user_message()
            reply = (
                "Em chưa lưu câu này thành quy tắc. Chị nói rõ hơn theo dạng «Từ giờ ...», "
                "«Ghi nhớ: ...» hoặc «Bài nào cũng ...» để em lưu vào mục Quy tắc nhé."
            )
            assistant = save_assistant(reply, kind=AgentMessage.KIND_RULE)
            return _assistant_turn_result(user_message=user_message, assistant_message=assistant)

        return _commit_assistant_turn(request_log, commit_rule_attempt)

    # 3. Việc dài -> tạo phiếu ẩn giao agent nền
    job_request = detect_job_request(user, message_text)
    if job_request:
        if job_request["job_type"] == CoordinatorJob.TYPE_WEEKLY_DRAFTS and not job_request["channels"]:
            def commit_no_channel():
                user_message = save_user_message()
                reply = "Chưa có Page/Group nào đang bật để soạn nháp. Chị thêm Page/Group trước hoặc nói rõ tên kênh nhé."
                assistant = save_assistant(reply, kind=AgentMessage.KIND_JOB)
                return _assistant_turn_result(user_message=user_message, assistant_message=assistant)

            return _commit_assistant_turn(request_log, commit_no_channel)
        if job_request["job_type"] == CoordinatorJob.TYPE_INBOX_ANALYSIS and not str(job_request["payload"].get("text") or "").strip():
            def commit_no_inbox_text():
                user_message = save_user_message()
                reply = "Chị dán nội dung bình luận/tin nhắn cần phân tích vào sau dấu hai chấm hoặc xuống dòng nhé."
                assistant = save_assistant(reply, kind=AgentMessage.KIND_JOB)
                return _assistant_turn_result(user_message=user_message, assistant_message=assistant)

            return _commit_assistant_turn(request_log, commit_no_inbox_text)

        def commit_job():
            user_message = save_user_message()
            steps = _initial_steps_for_job(
                job_request["job_type"], job_request["payload"], job_request.get("channels", [])
            )
            payload = dict(job_request["payload"] or {})
            if attachment_context:
                payload["attachment_context"] = attachment_context
                payload["attachment_has_image"] = has_images
            job = CoordinatorJob.objects.create(
                user=user,
                title=job_request["title"],
                request_text=message_text,
                job_type=job_request["job_type"],
                status=CoordinatorJob.STATUS_QUEUED,
                steps=steps,
                payload=payload,
            )
            reply = (
                f"Đã nhận việc «{job.title}». Em giao agent nền xử lý (phiếu #{job.id}); "
                "chị theo dõi tiến độ trong danh sách phiếu, xong em sẽ báo ngay tại đây."
            )
            assistant = save_assistant(reply, kind=AgentMessage.KIND_JOB, job=job)
            return _assistant_turn_result(
                user_message=user_message, assistant_message=assistant, job=job
            )

        return _commit_assistant_turn(request_log, commit_job)

    # 4. Trò chuyện thường -> AI trả lời qua lớp AI sẵn có (gọi AI ngoài transaction)
    history = list(
        AgentMessage.objects.filter(user=user)
        .order_by("-created_at", "-id")[:12]
    )
    history.reverse()
    rules = [r.content for r in AgentRule.objects.filter(user=user, is_active=True).order_by("created_at", "id")]
    try:
        prompt = build_assistant_chat_prompt(
            message=message_text,
            history=[{"role": m.role, "content": m.content} for m in history],
            rules=rules,
            context_lines=_assistant_context_lines(user),
            attachment_context=attachment_context,
        )
        reply = str(execute_ai_command(prompt) or "").strip()
        if not reply:
            raise ValueError("AI trả lời rỗng.")
        if reply_claims_remembered(reply):
            reply = (
                "Em chưa lưu câu này thành quy tắc. Chị nói rõ hơn theo dạng «Từ giờ ...», "
                "«Ghi nhớ: ...» hoặc «Bài nào cũng ...» để em lưu vào mục Quy tắc nhé."
            )
    except Exception as exc:
        logger.warning("Trợ lý truyền thông chưa gọi được AI: %s", exc)
        reply = "Em chưa gọi được bộ não AI lúc này, chị thử lại sau ít phút nhé. Các quy tắc và lịch chị đã dạy em vẫn giữ nguyên."
    if has_images and not model_supports_images() and "chưa xem được ảnh" not in fold_text(reply):
        reply = (reply + "\n\n" + IMAGE_NOTE_VI).strip()

    def commit_chat():
        user_message = save_user_message()
        assistant = save_assistant(reply[:4000], kind=AgentMessage.KIND_CHAT)
        return _assistant_turn_result(user_message=user_message, assistant_message=assistant)

    return _commit_assistant_turn(request_log, commit_chat)


# ==============================================================================
# Tin nhắn / chỉ đạo trong phiếu
# ==============================================================================

def add_message_to_job(
    user: UserProfile,
    job: CoordinatorJob,
    text: str,
    *,
    attachments: Optional[List[Any]] = None,
) -> AgentMessage:
    message_text = str(text or "").strip()
    attachments = list(attachments or [])
    if not message_text and not attachments:
        raise ValueError("Nội dung chỉ đạo không được để trống.")
    attachment_context = build_attachment_context(attachments)
    has_images = attachments_have_images(attachments)
    instruction = message_text or "Xem tệp đính kèm."
    with transaction.atomic():
        fresh = CoordinatorJob.objects.select_for_update().filter(pk=job.pk).first()
        if fresh is None:
            raise ValueError("Không tìm thấy phiếu này.")
        if fresh.status == CoordinatorJob.STATUS_CANCELLED:
            _copy_job_state(job, fresh)
            raise ValueError("Phiếu này đã hủy, không thể gửi thêm chỉ đạo.")
        # Đọc lại steps mới nhất (worker có thể vừa cập nhật) rồi mới gộp bước chỉ đạo.
        steps = list(fresh.steps or [])
        existing_keys = {str(step.get("key") or "") for step in steps}
        number = len(steps)
        while f"followup-{number}" in existing_keys:
            number += 1
        steps.append({
            "key": f"followup-{number}",
            "label": f"Xử lý chỉ đạo: {instruction[:80]}",
            "instruction": instruction,
            "attachment_context": attachment_context,
            "attachment_has_image": has_images,
            "status": "pending",
            "detail": "",
        })
        requeue = fresh.status in (CoordinatorJob.STATUS_DONE, CoordinatorJob.STATUS_FAILED)
        fresh.steps = steps
        if requeue:
            fresh.status = CoordinatorJob.STATUS_QUEUED
            fresh.error_message = ""
            fresh.completed_at = None
        fresh.updated_at = timezone.now()
        fresh.save(update_fields=["steps", "status", "error_message", "completed_at", "updated_at"])
        _copy_job_state(job, fresh)
        save_message(user, AgentMessage.ROLE_USER, message_text, kind=AgentMessage.KIND_JOB, job=job, attachments=attachments)
        ack = save_message(
            user,
            AgentMessage.ROLE_ASSISTANT,
            f"Đã nhận chỉ đạo trong phiếu #{job.id}, em sẽ xử lý và báo lại tại đây.",
            kind=AgentMessage.KIND_JOB_UPDATE,
            job=job,
        )
    return ack


# ==============================================================================
# Worker xử lý phiếu
# ==============================================================================

def _mark_step(job: CoordinatorJob, index: int, **fields: Any) -> None:
    steps = list(job.steps or [])
    if index < len(steps):
        steps[index] = {**steps[index], **fields}
        job.steps = steps


def _execute_weekly_step(job: CoordinatorJob, step: Dict[str, Any], user: UserProfile) -> str:
    key = str(step.get("key") or "")
    if key == "no-channel":
        raise ValueError("Chưa có Page/Group đang bật để soạn nháp.")
    match = re.match(r"draft-(\d+)-(\d+)$", key)
    if not match:
        raise ValueError("Bước soạn nháp không hợp lệ.")
    channel_id = int(match.group(1))
    day_index = int(match.group(2))
    channel = PublishChannel.objects.filter(pk=channel_id, is_active=True).first()
    if not channel:
        raise ValueError("Không tìm thấy Page/Group đang bật.")
    day = WEEK_DAYS[day_index] if 0 <= day_index < len(WEEK_DAYS) else f"Ngày {day_index + 1}"
    draft_type = str((job.payload or {}).get("draft_type") or "caption")
    topic = f"{day} trong tuần: {job.request_text}"
    extra_context = "Việc nền soạn nháp cả tuần; bản nháp chỉ để người duyệt."
    attachment_context = str((job.payload or {}).get("attachment_context") or "").strip()
    if attachment_context:
        extra_context = f"{extra_context}\n\nTỆP NGƯỜI DÙNG ĐÍNH KÈM:\n{attachment_context}"
    plan, _warnings = generate_page_draft(
        channel,
        user,
        draft_type,
        topic=topic,
        scheduled_at=None,
        extra_context=extra_context,
    )
    result = dict(job.result or {})
    plan_ids = list(result.get("plan_ids") or [])
    plan_ids.append(plan.id)
    result["plan_ids"] = plan_ids
    result["channel_id"] = channel.id
    result["channel_name"] = channel.name
    job.result = result
    return f"Nháp #{plan.id}: {plan.title}"


def _execute_inbox_step(job: CoordinatorJob, step: Dict[str, Any], user: UserProfile) -> str:
    key = str(step.get("key") or "")
    payload = job.payload or {}
    text = str(payload.get("text") or "").strip()
    if key == "split":
        if not text:
            raise ValueError("Chưa có nội dung bình luận/tin nhắn để phân tích.")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return f"Đã tách {len(lines) or 1} dòng nội dung."
    if key == "analyze":
        if not text:
            raise ValueError("Chưa có nội dung bình luận/tin nhắn để phân tích.")
        item = analyze_inbox_item(None, user, text)
        if item.analysis_error:
            raise ValueError(f"AI chưa phân tích được: {item.analysis_error}")
        result = dict(job.result or {})
        item_ids = list(result.get("inbox_item_ids") or [])
        item_ids.append(item.id)
        result["inbox_item_ids"] = item_ids
        result["summary"] = item.summary
        result["flags"] = item.flags or []
        job.result = result
        flags_text = ", ".join(item.flags or []) or "không cờ"
        return f"Đã lưu mục #{item.id} với cờ: {flags_text}."
    if key == "summarize":
        result = job.result or {}
        summary = str(result.get("summary") or "").strip()
        if not summary:
            raise ValueError("Chưa có kết quả tóm tắt.")
        flags_text = ", ".join(result.get("flags") or []) or "không cờ"
        return f"Tóm tắt: {summary} (cờ: {flags_text}). Không tự trả lời bình luận."
    raise ValueError("Bước xử lý không hợp lệ.")


def _job_draft_plans(job: CoordinatorJob) -> List[PostPlan]:
    """Các bản nháp do phiếu này tạo ra (theo đúng thứ tự plan_ids trong kết quả phiếu)."""
    raw_ids = list((job.result or {}).get("plan_ids") or [])
    ordered_ids: List[int] = []
    for raw in raw_ids:
        try:
            plan_id = int(raw)
        except (TypeError, ValueError):
            continue
        if plan_id > 0 and plan_id not in ordered_ids:
            ordered_ids.append(plan_id)
    if not ordered_ids:
        return []
    plans = PostPlan.objects.filter(pk__in=ordered_ids, creator_id=job.user_id).prefetch_related("variants__channel")
    by_id = {plan.id: plan for plan in plans}
    return [by_id[plan_id] for plan_id in ordered_ids if plan_id in by_id]


def _draft_snapshots(job: CoordinatorJob) -> List[Dict[str, Any]]:
    snapshots: List[Dict[str, Any]] = []
    for plan in _job_draft_plans(job):
        variants = list(plan.variants.all())
        channel_names = ", ".join(
            sorted({v.channel.name for v in variants if getattr(v, "channel", None)})
        )
        snapshots.append({
            "plan_id": plan.id,
            "title": plan.title,
            "caption": plan.base_content,
            "reel_script": plan.reel_script,
            "draft_type": plan.draft_type,
            "channel_name": channel_names,
        })
    return snapshots


def _apply_draft_edit(plan: PostPlan, *, title: str, caption: str, reel_script: str = "") -> bool:
    """Sửa nội dung một bản nháp đã soạn tại chỗ; không duyệt, không đăng."""
    if plan.status in (PostPlan.STATUS_PUBLISHED, PostPlan.STATUS_CANCELLED):
        return False
    new_title = str(title or "").strip()[:255]
    new_caption = str(caption or "").strip()
    if not new_caption:
        return False
    plan.title = new_title or plan.title
    plan.base_content = new_caption
    if reel_script:
        plan.reel_script = str(reel_script).strip()
    plan.save(update_fields=["title", "base_content", "reel_script", "updated_at"])
    for variant in plan.variants.all():
        if variant.status in (PostVariant.STATUS_PUBLISHED, PostVariant.STATUS_CANCELLED):
            continue
        variant.title = new_title or variant.title
        variant.content = new_caption
        variant.save(update_fields=["title", "content", "updated_at"])
    return True


def _is_edit_instruction(instruction: str) -> bool:
    folded = fold_text(instruction)
    if any(
        key in folded
        for key in ("them mot bai", "them 1 bai", "soan them", "them bai", "bai moi", "nua nhe", "nua a")
    ) and not any(key in folded for key in ("sua", "chinh", "doi ")):
        return False
    return any(
        key in folded
        for key in (
            "sua", "chinh", "dieu chinh", "doi ", "rut gon", "ngan lai", "ngan hon", "dai hon",
            "nhe hon", "trang trong hon", "gan gui hon", "viet lai", "lam lai", "bo bot",
            "thay ", "cap nhat", "xoa bot",
        )
    )


def _resolve_follow_up_targets(instruction: str, plans: List[PostPlan]) -> List[PostPlan]:
    if not plans:
        return []
    folded = fold_text(instruction)
    by_id = {plan.id: plan for plan in plans}
    id_match = re.search(r"nhap\s*#?(\d+)", folded)
    if id_match:
        plan = by_id.get(int(id_match.group(1)))
        return [plan] if plan else []
    if any(key in folded for key in ("tat ca", "moi bai", "ca tuan", "cac bai")):
        return list(plans)
    if any(key in folded for key in ("bai dau", "bai dau tien", "dau tien")):
        return [plans[0]]
    if any(key in folded for key in ("bai cuoi", "cuoi cung")):
        return [plans[-1]]
    index_match = re.search(r"bai\s+(?:so\s+|thu\s+|so thu\s+|#)?(\d+)", folded)
    if index_match:
        index = int(index_match.group(1)) - 1
        if 0 <= index < len(plans):
            return [plans[index]]
    return []


def _execute_follow_up_step(job: CoordinatorJob, step: Dict[str, Any], user: UserProfile) -> str:
    instruction = str(step.get("instruction") or step.get("detail") or "").strip()
    if not instruction:
        raise ValueError("Thiếu nội dung chỉ đạo.")
    attachment_context = str(step.get("attachment_context") or (job.payload or {}).get("attachment_context") or "").strip()
    prompt_instruction = instruction
    if attachment_context:
        prompt_instruction = f"{instruction}\n\nTỆP NGƯỜI DÙNG ĐÍNH KÈM:\n{attachment_context}"
    has_image = bool(step.get("attachment_has_image") or (job.payload or {}).get("attachment_has_image"))
    rules = [r.content for r in AgentRule.objects.filter(user=user, is_active=True).order_by("created_at", "id")]
    existing_plans = _job_draft_plans(job)
    prompt = build_job_follow_up_prompt(
        title=job.title,
        request_text=job.request_text,
        result_summary=job.result_summary or "",
        instruction=prompt_instruction,
        rules=rules,
        existing_drafts=_draft_snapshots(job),
    )
    raw_output = execute_ai_command(prompt)
    parsed = parse_job_follow_up_output(raw_output)
    reply = parsed["reply"]
    summary_parts: List[str] = []

    plans_by_id = {plan.id: plan for plan in existing_plans}
    edited_ids: List[int] = []
    for edit in parsed.get("edits") or []:
        plan = plans_by_id.get(edit.get("plan_id"))
        if plan is None:
            continue
        if _apply_draft_edit(
            plan,
            title=edit.get("title", ""),
            caption=edit.get("caption", ""),
            reel_script=edit.get("reel_script", ""),
        ):
            edited_ids.append(plan.id)
            summary_parts.append(f"Đã sửa bản nháp #{plan.id}.")
    if edited_ids:
        result = dict(job.result or {})
        result["edited_plan_ids"] = sorted(set(list(result.get("edited_plan_ids") or []) + edited_ids))
        job.result = result

    caption = parsed["caption"]
    if caption and not edited_ids:
        if existing_plans and _is_edit_instruction(instruction):
            targets = _resolve_follow_up_targets(instruction, existing_plans)
            if not targets:
                targets = [existing_plans[0]]
            for plan in targets:
                if _apply_draft_edit(
                    plan,
                    title=parsed["title"],
                    caption=caption,
                    reel_script=parsed["reel_script"],
                ):
                    edited_ids.append(plan.id)
                    summary_parts.append(f"Đã sửa bản nháp #{plan.id}.")
            if edited_ids:
                result = dict(job.result or {})
                result["edited_plan_ids"] = sorted(set(list(result.get("edited_plan_ids") or []) + edited_ids))
                job.result = result
        else:
            channel_id = (job.result or {}).get("channel_id")
            channel = PublishChannel.objects.filter(pk=channel_id, is_active=True).first() if channel_id else None
            if channel is None:
                channel = next((ch for ch in accessible_channels(user)), None)
            if channel is None:
                raise ValueError("Chưa có Page/Group đang bật để soạn nháp bổ sung.")
            draft_type = PostPlan.DRAFT_TYPE_REEL if parsed["reel_script"] else PostPlan.DRAFT_TYPE_CAPTION
            title = parsed["title"] or f"{job.title} — bổ sung"
            with transaction.atomic():
                plan = PostPlan.objects.create(
                    title=title[:255],
                    base_content=caption,
                    reel_script=parsed["reel_script"],
                    draft_type=draft_type,
                    creator=user,
                    status=PostPlan.STATUS_DRAFT,
                )
                PostVariant.objects.create(
                    plan=plan,
                    channel=channel,
                    title=plan.title,
                    content=caption,
                    status=PostVariant.STATUS_DRAFT,
                )
            result = dict(job.result or {})
            plan_ids = list(result.get("plan_ids") or [])
            plan_ids.append(plan.id)
            result["plan_ids"] = plan_ids
            result["channel_id"] = channel.id
            result["channel_name"] = channel.name
            job.result = result
            summary_parts.append(f"Đã tạo bản nháp bổ sung #{plan.id} (chờ người duyệt).")
    if not summary_parts and not caption and parsed.get("edits"):
        summary_parts.append("Không tìm thấy bản nháp cần sửa trong phiếu này.")
    if summary_parts:
        reply = (reply + " " if reply else "") + " ".join(summary_parts)
    if not reply:
        reply = "Đã ghi nhận chỉ đạo."
    if has_image and not model_supports_images() and "chưa xem được ảnh" not in fold_text(reply):
        reply = (reply + "\n\n" + IMAGE_NOTE_VI).strip()
    return reply[:2000]


def _copy_job_state(target: CoordinatorJob, source: CoordinatorJob) -> None:
    for field in (
        "status",
        "steps",
        "result",
        "result_summary",
        "error_message",
        "started_at",
        "completed_at",
        "updated_at",
    ):
        setattr(target, field, getattr(source, field))


def _save_job_if_running(job: CoordinatorJob, **fields: Any) -> bool:
    """Conditional update: chỉ ghi khi phiếu vẫn đang RUNNING (không đè cancelled/done)."""
    fields.setdefault("updated_at", timezone.now())
    return bool(
        CoordinatorJob.objects.filter(pk=job.pk, status=CoordinatorJob.STATUS_RUNNING).update(**fields)
    )


def _update_running_step(job: CoordinatorJob, step_key: str, *, result: Any = None, has_result: bool = False, **step_fields: Any) -> bool:
    """Cập nhật đúng một bước trong `steps` sau khi đọc lại dưới khóa.

    Gộp theo `key` thay vì ghi đè cả mảng `steps`, để bước chỉ đạo vừa được
    `add_message_to_job` thêm vào khi worker đang chạy không bị mất.
    """
    def mutate(fresh: CoordinatorJob) -> None:
        steps = list(fresh.steps or [])
        for index, step in enumerate(steps):
            if str(step.get("key") or "") == step_key:
                steps[index] = {**step, **step_fields}
                break
        fresh.steps = steps
        if has_result:
            fresh.result = result

    return _update_running_job(job, mutate)


def _update_running_job(job: CoordinatorJob, mutate) -> bool:
    with transaction.atomic():
        fresh = CoordinatorJob.objects.select_for_update().filter(pk=job.pk).first()
        if fresh is None or fresh.status != CoordinatorJob.STATUS_RUNNING:
            if fresh is not None:
                _copy_job_state(job, fresh)
            return False
        mutate(fresh)
        fresh.updated_at = timezone.now()
        fresh.save(
            update_fields=[
                "status",
                "steps",
                "result",
                "result_summary",
                "error_message",
                "completed_at",
                "updated_at",
            ]
        )
        _copy_job_state(job, fresh)
        return True


def _finalize_running_job(
    job: CoordinatorJob,
    *,
    now: datetime,
    done_count: int,
    failed_messages: List[str],
    had_pending: bool,
) -> str:
    """Chốt phiếu trong transaction; trả 'finished' / 'pending' (có bước mới) / 'stopped'."""
    with transaction.atomic():
        fresh = CoordinatorJob.objects.select_for_update().filter(pk=job.pk).first()
        if fresh is None:
            return "stopped"
        if fresh.status != CoordinatorJob.STATUS_RUNNING:
            _copy_job_state(job, fresh)
            return "stopped"
        steps_now = list(fresh.steps or [])
        if any(step.get("status") not in ("done", "failed") for step in steps_now):
            _copy_job_state(job, fresh)
            return "pending"
        if not had_pending and done_count == 0 and not failed_messages:
            summary = fresh.result_summary or "Phiếu đã xử lý xong."
            fresh.status = CoordinatorJob.STATUS_DONE
            fresh.completed_at = now
            fresh.result_summary = summary
        else:
            if done_count == 0 and failed_messages:
                final_status = CoordinatorJob.STATUS_FAILED
                error_message = "; ".join(failed_messages)[:2000]
                result_summary = f"Phiếu chưa hoàn tất: {error_message}"
            else:
                final_status = CoordinatorJob.STATUS_DONE
                error_message = "; ".join(failed_messages)[:2000] if failed_messages else ""
                result_summary = _build_job_summary(fresh, failed_messages)
            fresh.status = final_status
            fresh.error_message = error_message
            fresh.result_summary = result_summary
            fresh.completed_at = now
        fresh.updated_at = timezone.now()
        fresh.save(
            update_fields=[
                "status",
                "result_summary",
                "error_message",
                "completed_at",
                "updated_at",
            ]
        )
        _copy_job_state(job, fresh)
        return "finished"


def process_job(job: CoordinatorJob, *, now: Optional[datetime] = None) -> CoordinatorJob:
    """Chạy các bước còn chờ của một phiếu; không bao giờ tự đăng bài.

    Phiếu được nhận bằng conditional update `queued -> running` để hai worker không chạy trùng.
    Mỗi lần đọc/ghi tiến độ đều đọc lại phiếu dưới khóa và gộp theo `key` bước, nên bước
    chỉ đạo gửi thêm khi phiếu đang chạy không bị mất; nếu phiếu bị hủy giữa chừng thì
    worker dừng và không ghi đè `cancelled`.
    """
    now = now or timezone.now()
    old_started = job.started_at
    claimed = bool(
        CoordinatorJob.objects.filter(pk=job.pk, status=CoordinatorJob.STATUS_QUEUED).update(
            status=CoordinatorJob.STATUS_RUNNING,
            started_at=old_started or now,
            error_message="",
            updated_at=timezone.now(),
        )
    )
    if not claimed:
        job.refresh_from_db()
        return job
    user = job.user
    job.status = CoordinatorJob.STATUS_RUNNING
    job.started_at = old_started or now
    job.error_message = ""

    had_pending = any(
        step.get("status") not in ("done", "failed") for step in (job.steps or [])
    )
    done_count = 0
    failed_messages: List[str] = []

    while True:
        fresh = CoordinatorJob.objects.filter(pk=job.pk).first()
        if fresh is None:
            return job
        if fresh.status != CoordinatorJob.STATUS_RUNNING:
            _copy_job_state(job, fresh)
            return job
        steps = list(fresh.steps or [])
        next_index = next(
            (i for i, st in enumerate(steps) if st.get("status") not in ("done", "failed")),
            None,
        )
        if next_index is None:
            outcome = _finalize_running_job(
                job,
                now=now,
                done_count=done_count,
                failed_messages=failed_messages,
                had_pending=had_pending,
            )
            if outcome == "pending":
                continue
            if outcome != "finished":
                return job
            break

        step = steps[next_index]
        step_key = str(step.get("key") or "")
        if not _update_running_step(job, step_key, status="running", detail=""):
            return job
        try:
            if step_key.startswith("followup-"):
                detail = _execute_follow_up_step(job, step, user)
            elif job.job_type == CoordinatorJob.TYPE_WEEKLY_DRAFTS:
                detail = _execute_weekly_step(job, step, user)
            elif job.job_type == CoordinatorJob.TYPE_INBOX_ANALYSIS:
                detail = _execute_inbox_step(job, step, user)
            else:
                raise ValueError("Loại phiếu chưa được hỗ trợ.")
            step_result = {"status": "done", "detail": str(detail)[:1000]}
            done_count += 1
        except Exception as exc:
            logger.warning("Phiếu #%d lỗi bước %s: %s", job.id, step.get("key"), exc)
            step_result = {"status": "failed", "detail": str(exc)[:1000]}
            failed_messages.append(f"{step.get('label')}: {exc}")
        if not _update_running_step(job, step_key, result=job.result, has_result=True, **step_result):
            return job

    job.refresh_from_db()

    # Chủ động báo trong chat + Workspace (chỉ tới đúng người tạo phiếu, không lan theo mô-đun)
    report_text = job.result_summary
    save_message(
        user,
        AgentMessage.ROLE_ASSISTANT,
        f"Phiếu #{job.id} «{job.title}»: {report_text}",
        kind=AgentMessage.KIND_JOB_UPDATE,
        job=job,
    )
    is_failed = job.status == CoordinatorJob.STATUS_FAILED
    try:
        notify_workspace(
            event_key=f"publishing_agent_job_{job.id}_{int(now.timestamp())}",
            title=(
                f"Phiếu #{job.id} chưa xong: {job.title}"
                if is_failed
                else f"Phiếu #{job.id} đã xong: {job.title}"
            ),
            message=report_text,
            severity="warning" if is_failed else "success",
            category="publishing",
            action_url="/social-dashboard/publishing?tab=agent",
            target_emails=[user.email],
        )
    except Exception:
        logger.exception("Không gửi được thông báo hoàn thành phiếu #%d", job.id)
    return job


def _build_job_summary(job: CoordinatorJob, failed_messages: List[str]) -> str:
    result = job.result or {}
    parts: List[str] = []
    if job.job_type == CoordinatorJob.TYPE_WEEKLY_DRAFTS:
        plan_ids = result.get("plan_ids") or []
        channel_name = result.get("channel_name") or ""
        parts.append(f"Đã soạn {len(plan_ids)} bản nháp chờ duyệt" + (f" cho {channel_name}" if channel_name else "") + ".")
        if plan_ids:
            parts.append("Mã nháp: " + ", ".join(f"#{pid}" for pid in plan_ids) + ".")
    elif job.job_type == CoordinatorJob.TYPE_INBOX_ANALYSIS:
        summary = str(result.get("summary") or "").strip()
        flags_text = ", ".join(result.get("flags") or []) or "không cờ"
        if summary:
            parts.append(f"Tóm tắt: {summary}")
        parts.append(f"Cờ: {flags_text}. Không tự trả lời bình luận.")
    else:
        parts.append("Đã xử lý các bước trong phiếu.")
    follow_up_details = [
        str(step.get("detail") or "").strip()
        for step in (job.steps or [])
        if str(step.get("key") or "").startswith("followup-")
        and step.get("status") == "done"
        and str(step.get("detail") or "").strip()
    ]
    if follow_up_details:
        parts.append("Chỉ đạo bổ sung: " + " | ".join(follow_up_details))
    if failed_messages:
        parts.append("Một số bước lỗi: " + "; ".join(failed_messages))
    return " ".join(parts)[:2000]


def process_pending_jobs(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    now = now or timezone.now()
    # Thu hồi phiếu RUNNING bị kẹt (worker crash/restart) quá thời hạn, đưa lại QUEUED để chạy tiếp.
    stale_cutoff = now - STALE_RUNNING_AFTER
    stale_jobs = list(
        CoordinatorJob.objects.filter(status=CoordinatorJob.STATUS_RUNNING, updated_at__lt=stale_cutoff)
    )
    for stale in stale_jobs:
        steps = [
            {**step, "status": "pending", "detail": step.get("detail", "")} if step.get("status") == "running" else step
            for step in (stale.steps or [])
        ]
        CoordinatorJob.objects.filter(
            pk=stale.pk,
            status=CoordinatorJob.STATUS_RUNNING,
            updated_at__lt=stale_cutoff,
        ).update(
            status=CoordinatorJob.STATUS_QUEUED,
            steps=steps,
            error_message="",
            updated_at=now,
        )
    jobs = list(
        CoordinatorJob.objects.filter(status=CoordinatorJob.STATUS_QUEUED)
        .select_related("user")
        .order_by("created_at", "id")[:10]
    )
    results: List[Dict[str, Any]] = []
    for job in jobs:
        try:
            process_job(job, now=now)
        except Exception as exc:
            logger.exception("Lỗi xử lý phiếu #%d", job.id)
            CoordinatorJob.objects.filter(
                pk=job.pk,
                status__in=[CoordinatorJob.STATUS_QUEUED, CoordinatorJob.STATUS_RUNNING],
            ).update(
                status=CoordinatorJob.STATUS_FAILED,
                error_message=str(exc)[:2000],
                result_summary=f"Phiếu lỗi: {exc}",
                completed_at=now,
                updated_at=timezone.now(),
            )
            job.refresh_from_db()
        results.append({"id": job.id, "status": job.status, "summary": job.result_summary})
    return results


# ==============================================================================
# Lịch định kỳ
# ==============================================================================

def schedule_due(schedule: AgentSchedule, now: Optional[datetime] = None) -> bool:
    if not schedule.is_active or schedule.deleted_at is not None:
        return False
    now = now or timezone.now()
    local_now = timezone.localtime(now)
    if schedule.schedule_type == AgentSchedule.TYPE_WEEKLY:
        if schedule.weekday is None or local_now.weekday() != int(schedule.weekday):
            return False
    scheduled_today = local_now.replace(
        hour=schedule.time_of_day.hour,
        minute=schedule.time_of_day.minute,
        second=0,
        microsecond=0,
    )
    if local_now < scheduled_today:
        return False
    if schedule.last_run_at:
        last_local = timezone.localtime(schedule.last_run_at)
        if last_local.date() >= local_now.date():
            return False
    return True


def execute_schedule(schedule: AgentSchedule, *, now: Optional[datetime] = None) -> Dict[str, Any]:
    now = now or timezone.now()
    user = schedule.user
    local_now = timezone.localtime(now)
    date_key = local_now.strftime("%Y-%m-%d")
    summary = ""
    notification_id = None
    if schedule.action == AgentSchedule.ACTION_CHECK_POSTS:
        alerts = check_schedule_alerts(now=now)
        if alerts:
            lines = [
                f"{row.get('channelName') or row.get('channel_name')}: {row.get('message') or row.get('flag') or row.get('status')}"
                for row in alerts
            ]
            summary = f"{len(alerts)} kênh cần chú ý — " + "; ".join(lines)
            severity = "warning"
        else:
            summary = "Không có kênh nào sắp trễ hoặc sót bài tuần này."
            severity = "info"
        user_label = str(getattr(user, "name", "") or user.email or "").strip()
        notification, _created = notify_workspace(
            event_key=f"publishing_schedule_digest_{schedule.id}_{user.email}_{date_key}",
            title=f"{schedule.title} ({_format_time(schedule.time_of_day)}) — {user_label}",
            message=summary,
            severity=severity,
            category="publishing",
            action_url="/social-dashboard/publishing?tab=agent",
            target_emails=[user.email],
        )
        notification_id = notification.id
        chat_text = f"Nhắc định kỳ — {schedule.title}: {summary}"
    else:
        content = schedule.prompt or schedule.title
        summary = content
        user_label = str(getattr(user, "name", "") or user.email or "").strip()
        notification, _created = notify_workspace(
            event_key=f"publishing_schedule_reminder_{schedule.id}_{user.email}_{date_key}",
            title=f"Nhắc việc: {schedule.title} — {user_label}",
            message=content,
            severity="info",
            category="publishing",
            action_url="/social-dashboard/publishing?tab=agent",
            target_emails=[user.email],
        )
        notification_id = notification.id
        chat_text = f"Nhắc định kỳ — {schedule.title}: {content}"

    save_message(user, AgentMessage.ROLE_ASSISTANT, chat_text[:2000], kind=AgentMessage.KIND_SCHEDULE)
    schedule.last_run_at = now
    schedule.save(update_fields=["last_run_at", "updated_at"])
    return {
        "scheduleId": schedule.id,
        "title": schedule.title,
        "action": schedule.action,
        "summary": summary,
        "notificationId": notification_id,
    }


def run_due_schedules(now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    now = now or timezone.now()
    schedules = list(
        AgentSchedule.objects.filter(is_active=True, deleted_at__isnull=True)
        .select_related("user")
        .order_by("id")
    )
    results: List[Dict[str, Any]] = []
    for schedule in schedules:
        if not schedule_due(schedule, now=now):
            continue
        try:
            results.append(execute_schedule(schedule, now=now))
        except Exception as exc:
            logger.exception("Lịch #%d lỗi khi chạy: %s", schedule.id, exc)
            results.append({"scheduleId": schedule.id, "title": schedule.title, "error": str(exc)})
    return results


def run_coordinator(now: Optional[datetime] = None) -> Dict[str, Any]:
    """Một lượt chạy của lệnh quản lý: chạy lịch đến hạn rồi xử lý phiếu đang chờ."""
    now = now or timezone.now()
    schedule_results = run_due_schedules(now=now)
    job_results = process_pending_jobs(now=now)
    return {
        "schedules_ran": len(schedule_results),
        "schedules": schedule_results,
        "jobs_processed": len(job_results),
        "jobs": job_results,
    }
