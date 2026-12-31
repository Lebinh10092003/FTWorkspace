"""GĐ1 — Agent truyền thông: soạn nháp theo Page/Group, ghi chú giọng văn,
lịch cảnh báo sớm và khu bình luận/tin nhắn (chỉ báo, không tự trả lời)."""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from datetime import datetime, time, timedelta
from typing import Any, Dict, List, Optional, Tuple

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from authentication.models import SystemConfig, UserProfile
from authentication.notifications import notify_workspace
from documents.ai_service import execute_ai_command
from video_studio.models import VideoJob, VideoScriptDraft
from video_studio.script import ScriptError, VideoScript

from .models import AgentRule, PostPlan, PostVariant, PublishChannel, SocialInboxItem, VoiceNote
from .knowledge import (
    TASK_COMMENT_REPLY,
    TASK_VIDEO_SCRIPT,
    TASK_WEEKLY_PLAN,
    infer_draft_type_from_text,
    infer_task_type_from_text,
)
from .prompts import (
    CONTENT_VARIABLE_KEYS,
    VALID_DRAFT_TYPES,
    build_comment_reply_prompt,
    build_inbox_summary_prompt,
    build_page_draft_prompt,
    build_video_script_prompt,
    build_weekly_plan_prompt,
    find_raw_template_variables,
    parse_comment_reply_output,
    parse_inbox_summary_output,
    parse_page_draft_output,
    parse_video_script_output,
    parse_weekly_plan_output,
)
from .quality import check_draft_quality, quality_revision_feedback

logger = logging.getLogger(__name__)

VARIABLES_CONFIG_KEY = "publishing_content_variables"


def get_content_variables() -> Dict[str, str]:
    """Read hotline/Zalo/form link/exam date variables from SystemConfig (never hardcoded)."""
    config = SystemConfig.objects.filter(key=VARIABLES_CONFIG_KEY).first()
    raw = config.data if config and isinstance(config.data, dict) else {}
    return {key: str(raw.get(key) or "").strip() for key in CONTENT_VARIABLE_KEYS}


def set_content_variables(payload: Dict[str, Any]) -> Dict[str, str]:
    """Persist content variables into SystemConfig under a dedicated key."""
    data = get_content_variables()
    for key in CONTENT_VARIABLE_KEYS:
        if key in payload:
            data[key] = str(payload.get(key) or "").strip()
    config, _ = SystemConfig.objects.get_or_create(key=VARIABLES_CONFIG_KEY)
    config.data = data
    config.save(update_fields=["data"])
    return data


def missing_content_variables(variables: Dict[str, str]) -> List[str]:
    return [key for key in CONTENT_VARIABLE_KEYS if not str(variables.get(key) or "").strip()]


def approval_content_issues(plan: PostPlan) -> List[str]:
    """Return reasons a GĐ1 draft must not be approved yet (unfilled variables, One Lesson CTA)."""
    texts = [plan.title or "", plan.base_content or "", plan.reel_script or ""]
    for variant in plan.variants.all():
        texts.extend([variant.title or "", variant.content or ""])
    combined = "\n".join(texts)
    lowered = combined.lower()
    issues: List[str] = []

    # Chặn MỌI biến thô còn sót: cả {{ten}} và {ten} (hotline, zalo, form_link,
    # link_dang_ky, ngay_thi, x...), không chỉ các biến cấu hình hiện có.
    raw_variables = find_raw_template_variables(combined)
    if raw_variables:
        issues.append(
            "Nội dung còn biến chưa điền: " + ", ".join(raw_variables)
            + ". Vui lòng cấu hình biến nội dung hoặc sửa bản nháp trước khi duyệt."
        )

    if plan.draft_type == PostPlan.DRAFT_TYPE_ONE_LESSON:
        form_link = str(get_content_variables().get("form_link") or "").strip().lower()
        if form_link and form_link in lowered:
            issues.append(
                "Bản nháp One Lesson a Day còn link form đăng ký. "
                "Vui lòng bỏ link/kêu gọi đăng ký trước khi duyệt."
            )
        elif any(keyword in lowered for keyword in ("đăng ký", "đăng kí", "form_link", "link form")):
            issues.append(
                "Bản nháp One Lesson a Day còn lời kêu gọi đăng ký / link form. "
                "Vui lòng bỏ nội dung đăng ký trước khi duyệt."
            )
    return issues


def get_voice_notes_for_channel(channel: Optional[PublishChannel], limit: int = 20) -> List[VoiceNote]:
    """Return recent voice notes relevant to a channel (its own + global notes), oldest first."""
    qs = VoiceNote.objects.all()
    if channel is not None:
        qs = qs.filter(Q(channel=channel) | Q(channel__isnull=True))
    notes = list(qs.select_related("channel").order_by("-created_at", "-id")[:limit])
    notes.reverse()
    return notes


def record_voice_note(
    channel: Optional[PublishChannel],
    user: Optional[UserProfile],
    *,
    content: str = "",
    kind: str = VoiceNote.KIND_NOTE,
    original_text: str = "",
    edited_text: str = "",
) -> VoiceNote:
    """Save a voice note or an edit made by the approver."""
    return VoiceNote.objects.create(
        channel=channel,
        created_by=user,
        kind=kind,
        content=str(content or "").strip(),
        original_text=str(original_text or ""),
        edited_text=str(edited_text or ""),
    )


def record_edit_voice_note(
    channel: Optional[PublishChannel],
    user: Optional[UserProfile],
    original_text: str,
    edited_text: str,
) -> Optional[VoiceNote]:
    """Record an edit only when the text actually changed."""
    if str(original_text or "") == str(edited_text or ""):
        return None
    if not str(original_text or "").strip() and not str(edited_text or "").strip():
        return None
    return record_voice_note(
        channel,
        user,
        kind=VoiceNote.KIND_EDIT,
        original_text=original_text,
        edited_text=edited_text,
    )


def get_agent_rules(
    user: Optional[UserProfile],
    channel: Optional[PublishChannel] = None,
) -> List[str]:
    """Return active learned rules with channel-owner rules first, then the composer's.

    Rules are grouped (owner first, then composer) so that when prompts include both
    sets the channel owner's rules take precedence on conflicts. Within each group
    rules are newest first; exact duplicates are kept only once (from the higher-priority group).
    """
    owner_ids: List[int] = []
    if channel is not None and channel.owner_id:
        owner_ids.append(channel.owner_id)
    user_id = getattr(user, "pk", None)
    other_ids: List[int] = []
    if user_id and user_id not in owner_ids:
        other_ids.append(user_id)
    if not owner_ids and not other_ids:
        return []

    seen = set()
    rules: List[str] = []
    for group_ids in (owner_ids, other_ids):
        if not group_ids:
            continue
        qs = AgentRule.objects.filter(user_id__in=group_ids, is_active=True).order_by("-created_at", "-id")
        for rule in qs:
            text = str(rule.content or "").strip()
            if text and text not in seen:
                seen.add(text)
                rules.append(text)
    return rules


def generate_page_draft(
    channel: Optional[PublishChannel],
    user: UserProfile,
    draft_type: str,
    *,
    topic: str = "",
    scheduled_at: Optional[datetime] = None,
    extra_context: str = "",
) -> Tuple[PostPlan, List[str]]:
    """Call the AI once to draft content for one page/group and store it as a PostPlan draft."""
    if draft_type not in VALID_DRAFT_TYPES:
        raise ValueError("Loại bản nháp không hợp lệ. Chọn reel, caption hoặc one_lesson_a_day.")
    if channel is not None and not channel.is_active:
        raise ValueError("Page/Group này đang tắt, không thể soạn nháp.")

    variables = get_content_variables()
    notes = get_voice_notes_for_channel(channel)
    rules = get_agent_rules(user, channel)
    prompt = build_page_draft_prompt(
        channel,
        draft_type,
        topic=topic,
        variables=variables,
        voice_notes=notes,
        extra_context=extra_context,
        rules=rules,
    )
    raw_output = execute_ai_command(prompt)
    parsed = parse_page_draft_output(raw_output, draft_type)

    # Tự chấm checklist BẮT BUỘC; trượt thì yêu cầu AI sửa đúng 1 lần.
    quality = check_draft_quality(
        title=parsed["title"],
        caption=parsed["caption"],
        reel_script=parsed["reel_script"],
        draft_type=draft_type,
        variables=variables,
        topic=topic,
        extra_context=extra_context,
    )
    revision_attempted = False
    if not quality["passed"]:
        revision_attempted = True
        original_failure_count = len(quality.get("failures") or [])
        feedback = quality_revision_feedback(quality)
        previous_json = json.dumps(
            {
                "title": parsed["title"],
                "caption": parsed["caption"],
                "reel_script": parsed["reel_script"],
                "hashtags": parsed["hashtags"],
            },
            ensure_ascii=False,
        )
        revision_prompt = (
            f"{prompt}\n\n{feedback}\n\nBẢN NHÁP TRƯỚC:\n{previous_json}\n"
            "Hãy trả về DUY NHẤT JSON hợp lệ với cùng cấu trúc, đã sửa các lỗi trên."
        )
        try:
            revised_raw = execute_ai_command(revision_prompt)
            revised = parse_page_draft_output(revised_raw, draft_type)
            revised_quality = check_draft_quality(
                title=revised["title"],
                caption=revised["caption"],
                reel_script=revised["reel_script"],
                draft_type=draft_type,
                variables=variables,
                topic=topic,
                extra_context=extra_context,
            )
            # Chỉ nhận bản sửa khi ít lỗi hơn bản đầu.
            if len(revised_quality.get("failures") or []) < original_failure_count:
                parsed = revised
                quality = revised_quality
        except Exception as exc:  # giữ bản nháp đầu nếu bản sửa lỗi
            logger.warning("Không sửa được bản nháp lần 1: %s", type(exc).__name__)
            # Không đưa str(exc) thô ra API; lý do an toàn cố định.
            quality["revisionError"] = "Không sửa được bản nháp tự động; giữ bản nháp đầu."

    quality["revisionAttempted"] = revision_attempted
    quality["remainingFailures"] = list(quality.get("failures") or [])
    approver_note = ""
    if not quality["passed"]:
        approver_note = (
            "Tự chấm CHƯA ĐẠT (đã thử sửa 1 lần): "
            + " | ".join(quality["remainingFailures"])
            + " — chị Phương sửa trước khi duyệt."
        )

    with transaction.atomic():
        plan = PostPlan.objects.create(
            title=parsed["title"],
            base_content=parsed["caption"],
            reel_script=parsed["reel_script"],
            draft_type=draft_type,
            creator=user,
            scheduled_at=scheduled_at,
            status=PostPlan.STATUS_DRAFT,
            quality_check=quality,
            meta_notes=approver_note,
        )
        if channel is not None:
            PostVariant.objects.create(
                plan=plan,
                channel=channel,
                title=parsed["title"],
                content=parsed["caption"],
                scheduled_at=scheduled_at,
                status=PostVariant.STATUS_DRAFT,
            )

    warnings = [
        f"Chưa cấu hình biến nội dung: {key} (bản nháp giữ nguyên {{{{{key}}}}})"
        for key in missing_content_variables(variables)
    ]
    if draft_type == "one_lesson_a_day":
        combined = f"{parsed['caption']} {parsed['reel_script']}".lower()
        if "đăng ký" in combined or "form_link" in combined or str(variables.get("form_link") or "").lower() in combined:
            warnings.append("Bản nháp One Lesson a Day có nội dung liên quan đăng ký — chị kiểm tra lại trước khi duyệt.")
    return plan, warnings


def analyze_inbox_item(
    channel: Optional[PublishChannel],
    user: Optional[UserProfile],
    raw_text: str,
) -> SocialInboxItem:
    """Summarize pasted comments/messages and flag them. Never drafts or sends replies."""
    text = str(raw_text or "").strip()
    if not text:
        raise ValueError("Vui lòng dán nội dung bình luận/tin nhắn cần xem.")
    summary = ""
    flags: List[str] = []
    error = ""
    try:
        prompt = build_inbox_summary_prompt(text, channel)
        raw_output = execute_ai_command(prompt)
        summary, flags = parse_inbox_summary_output(raw_output)
    except Exception as exc:  # keep the pasted text even if AI fails
        logger.warning("Không tóm tắt được bình luận/tin nhắn: %s", exc)
        error = str(exc)

    return SocialInboxItem.objects.create(
        channel=channel,
        raw_text=text,
        summary=summary,
        flags=flags,
        analysis_error=error,
        created_by=user,
    )


def _week_bounds(now: datetime) -> Tuple[datetime, datetime, datetime]:
    if timezone.is_naive(now):
        now = timezone.make_aware(now, timezone.get_current_timezone())
    local_now = timezone.localtime(now)
    tz = timezone.get_current_timezone()
    monday = local_now.date() - timedelta(days=local_now.weekday())
    start = timezone.make_aware(datetime.combine(monday, time.min), tz)
    end = start + timedelta(days=7)
    return start, end, local_now


def channel_schedule_status(
    channel: PublishChannel,
    *,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Compute weekly target progress and the 'sắp trễ/sót' flag for one channel."""
    now = now or timezone.now()
    if timezone.is_naive(now):
        now = timezone.make_aware(now, timezone.get_current_timezone())
    week_start, week_end, local_now = _week_bounds(now)

    published_qs = PostVariant.objects.filter(channel=channel, status=PostVariant.STATUS_PUBLISHED)
    posts_this_week = published_qs.filter(
        published_at__gte=week_start,
        published_at__lt=week_end,
    ).count()

    latest_published = (
        published_qs.filter(published_at__isnull=False)
        .order_by("-published_at")
        .values_list("published_at", flat=True)
        .first()
    )
    last_posted = channel.last_posted_at or latest_published

    if channel.last_posted_at and week_start <= channel.last_posted_at < week_end:
        posts_this_week = max(posts_this_week, 1)

    target = int(channel.target_per_week or 0)
    remaining = max(target - posts_this_week, 0)
    days_left = 7 - local_now.weekday()  # includes today (Mon=7 ... Sun=1)

    stale_before = now - timedelta(days=7)
    if target <= 0:
        status_code = "no_target"
        flag = ""
        message = "Chưa đặt tần suất đăng cho nơi này."
    elif remaining == 0:
        status_code = "ok"
        flag = ""
        message = f"Đủ chỉ tiêu tuần ({posts_this_week}/{target} bài)."
    elif last_posted is None or last_posted < stale_before:
        status_code = "overdue"
        flag = "sót"
        message = f"Sót bài: đã {posts_this_week}/{target} bài tuần này, quá 7 ngày chưa có bài mới."
    elif days_left <= 1:
        status_code = "overdue"
        flag = "sót"
        message = f"Sót bài: còn {remaining} bài nhưng tuần này chỉ còn {days_left} ngày."
    elif remaining >= days_left or days_left <= 2:
        status_code = "due_soon"
        flag = "sắp trễ"
        message = f"Sắp trễ: còn {remaining} bài trong {days_left} ngày của tuần."
    else:
        status_code = "on_track"
        flag = ""
        message = f"Đang đúng nhịp: đã {posts_this_week}/{target} bài tuần này."

    return {
        "channelId": channel.id,
        "channel_id": channel.id,
        "channelName": channel.name,
        "channel_name": channel.name,
        "kind": channel.kind,
        "kindDisplay": channel.get_kind_display(),
        "linkUrl": channel.link_url,
        "link_url": channel.link_url,
        "contentBrief": channel.content_brief,
        "content_brief": channel.content_brief,
        "targetPerWeek": target,
        "target_per_week": target,
        "postsThisWeek": posts_this_week,
        "posts_this_week": posts_this_week,
        "remaining": remaining,
        "daysLeftInWeek": days_left,
        "days_left_in_week": days_left,
        "lastPostedAt": last_posted.isoformat() if last_posted else None,
        "last_posted_at": last_posted.isoformat() if last_posted else None,
        "status": status_code,
        "flag": flag,
        "message": message,
    }


def channel_schedule_rows(*, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    channels = PublishChannel.objects.filter(is_active=True).select_related("owner").order_by("name", "id")
    return [channel_schedule_status(channel, now=now) for channel in channels]


def check_schedule_alerts(*, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Send notify_workspace reminders for channels that are due soon or overdue."""
    now = now or timezone.now()
    week_start, _, _ = _week_bounds(now)
    iso_year, iso_week, _ = week_start.date().isocalendar()
    alerts: List[Dict[str, Any]] = []
    channels = PublishChannel.objects.filter(is_active=True).select_related("owner").order_by("name", "id")
    for channel in channels:
        row = channel_schedule_status(channel, now=now)
        if row["status"] not in {"overdue", "due_soon"}:
            continue
        severity = "warning" if row["status"] == "due_soon" else "urgent"
        title = (
            f"Sắp trễ lịch đăng: {channel.name}"
            if row["status"] == "due_soon"
            else f"Sót lịch đăng: {channel.name}"
        )
        target_emails = [channel.owner.email] if channel.owner and channel.owner.email else []
        notification, created = notify_workspace(
            event_key=f"publishing_schedule_{channel.id}_{iso_year}-W{iso_week}",
            title=title,
            message=row["message"],
            severity=severity,
            category="publishing",
            action_url="/communication-tools/publishing?tab=agent&agentTab=schedule",
            target_emails=target_emails,
            target_roles=[] if target_emails else ["ADMIN", "MANAGER"],
        )
        alerts.append({
            **row,
            "notificationId": notification.id,
            "notificationCreated": created,
        })
    return alerts


def draft_comment_reply(
    channel: Optional[PublishChannel],
    user: Optional[UserProfile],
    raw_text: str,
) -> Dict[str, Any]:
    """Soạn NHÁP trả lời bình luận/tin nhắn (không bao giờ tự gửi)."""
    text = str(raw_text or "").strip()
    if not text:
        raise ValueError("Vui lòng nhập bình luận/tin nhắn cần soạn nháp trả lời.")
    variables = get_content_variables()
    prompt = build_comment_reply_prompt(text, channel, variables=variables)
    raw_output = execute_ai_command(prompt)
    parsed = parse_comment_reply_output(raw_output)
    quality = check_draft_quality(
        title="",
        caption=parsed["reply"],
        draft_type="caption",
        variables=variables,
        topic=text,
    )
    return {
        "taskType": TASK_COMMENT_REPLY,
        "reply": parsed["reply"],
        "flags": parsed["flags"],
        "escalate": parsed["escalate"],
        "reason": parsed["reason"],
        "qualityCheck": quality,
    }


def generate_weekly_plan(
    user: Optional[UserProfile],
    topic: str = "",
) -> Dict[str, Any]:
    """Lập kế hoạch nội dung tuần (nháp, không tự đăng)."""
    variables = get_content_variables()
    prompt = build_weekly_plan_prompt(topic=topic, variables=variables)
    raw_output = execute_ai_command(prompt)
    parsed = parse_weekly_plan_output(raw_output)
    quality = check_draft_quality(
        title=parsed["title"],
        caption=parsed["plan"],
        draft_type="weekly_plan",
        variables=variables,
        topic=topic,
    )
    return {
        "taskType": TASK_WEEKLY_PLAN,
        "title": parsed["title"],
        "plan": parsed["plan"],
        "notes": parsed["notes"],
        "qualityCheck": quality,
    }


def agent_chat(
    channel: Optional[PublishChannel],
    user: UserProfile,
    message: str,
    *,
    scheduled_at: Optional[datetime] = None,
):
    """Chat với agent truyền thông: chọn loại việc & kiến thức theo câu lệnh.

    - "soạn kịch bản video ..." -> tạo bản nháp video_script (Hook/Thân/CTA theo video.md)
    - "trả lời bình luận ..." -> nháp trả lời (không tự gửi)
    - "lập kế hoạch tuần ..." -> kế hoạch nội dung tuần
    - còn lại -> bản nháp caption theo page/group
    """
    text = str(message or "").strip()
    if not text:
        raise ValueError("Vui lòng nhập yêu cầu cho agent truyền thông.")
    task = infer_task_type_from_text(text)
    if task == TASK_COMMENT_REPLY:
        return {"taskType": TASK_COMMENT_REPLY, "result": draft_comment_reply(channel, user, text)}
    if task == TASK_WEEKLY_PLAN:
        return {"taskType": TASK_WEEKLY_PLAN, "result": generate_weekly_plan(user, text)}
    draft_type = infer_draft_type_from_text(text)
    if task == TASK_VIDEO_SCRIPT:
        draft_type = "video_script"
    plan, warnings = generate_page_draft(
        channel,
        user,
        draft_type,
        topic=text,
        scheduled_at=scheduled_at,
    )
    return {
        "taskType": TASK_VIDEO_SCRIPT if draft_type == "video_script" else "social_post",
        "draftType": draft_type,
        "plan": plan,
        "warnings": warnings,
        "qualityCheck": plan.quality_check,
    }


# ==============================================================================
# Video: nhận lệnh "làm video về X" -> soạn kịch bản JSON -> chờ đồng ý -> VideoJob
# ==============================================================================

_VIDEO_REQUEST_RE = re.compile(
    r"\b(?:lam|tao|dung|san\s*xuat)\s+"
    r"(?:(?:giup|ho)\s+)?"
    r"(?:(?:em|chi|anh|chi\s+oi|toi)\s+)?"
    r"(?:mot\s+|1\s+)?"
    r"(?:video|clip|reel)\b"
)
_VIDEO_NEGATIVE_RE = re.compile(r"\b(?:khong|dung|dung\s+lam|khong\s+can)\s+(?:lam|tao|dung|san\s*xuat)\b")
_VIDEO_TOPIC_PREFIX_RE = re.compile(r"^\s*(?:ve\s+chu\s+de|noi\s+ve|ve|chu\s+de)\b[\s:\-–—]*")
_VIDEO_CONFIRM_EXACT = {
    "dong y", "ok", "oke", "okie", "okay", "duyet", "chot", "yes", "y",
    "tao di", "lam di", "dung di", "lam luon", "trien khai", "duoc",
    "dong y kich ban", "dong y tao video", "dong y lam video",
}
_VIDEO_CONFIRM_RE = re.compile(
    r"^(?:dong\s*y|ok(?:e|ie|ay)?|duyet|chot|yes|tao\s+di|lam\s+di|dung\s+di|lam\s+luon|trien\s+khai)"
    r"(?:\s+(?:nhe|nha|a|di|luon|kich\s+ban|video|tao\s+video|lam\s+video))+$"
)
_VIDEO_CANCEL_EXACT = {
    "huy", "khong", "thoi", "khong dong y", "huy kich ban", "bo", "thoi khong",
    "khong can", "khong lam nua", "dung lam nua", "huy nhe", "huy video",
}


def _fold_vi(text: str) -> str:
    """Bỏ dấu tiếng Việt, giữ nguyên độ dài để cắt đúng chỉ số trên bản gốc."""
    normalized = unicodedata.normalize("NFC", str(text or ""))
    parts: List[str] = []
    for ch in normalized:
        low = ch.lower()
        if low == "đ":
            parts.append("d")
            continue
        base = unicodedata.normalize("NFD", low)
        base = "".join(c for c in base if unicodedata.category(c) != "Mn")
        parts.append(base or low)
    return "".join(parts)


def parse_video_request(text: str) -> Optional[str]:
    """Nhận lệnh 'làm video về X' (hoặc tạo/dựng video); trả chủ đề X (có thể rỗng)."""
    raw = unicodedata.normalize("NFC", str(text or "")).strip()
    if not raw:
        return None
    folded = _fold_vi(raw)
    if _VIDEO_NEGATIVE_RE.search(folded):
        return None
    match = _VIDEO_REQUEST_RE.search(folded)
    if not match:
        return None
    remainder = raw[match.end():].strip(" :,-–—.\n\t")
    remainder_folded = _fold_vi(remainder).strip()
    prefix = _VIDEO_TOPIC_PREFIX_RE.match(remainder_folded)
    if prefix:
        remainder = remainder[prefix.end():].strip(" :,-–—.\n\t")
    remainder = re.sub(r"\s+", " ", remainder).strip()
    return remainder[:280]


def is_video_confirm(text: str) -> bool:
    folded = _fold_vi(str(text or "")).strip(" .!?,;:\n\t")
    if not folded:
        return False
    if folded in _VIDEO_CONFIRM_EXACT:
        return True
    return bool(_VIDEO_CONFIRM_RE.match(folded))


def is_video_cancel(text: str) -> bool:
    folded = _fold_vi(str(text or "")).strip(" .!?,;:\n\t")
    return folded in _VIDEO_CANCEL_EXACT


def get_pending_video_draft(user: UserProfile, conversation_id: Optional[int] = None) -> Optional[VideoScriptDraft]:
    qs = VideoScriptDraft.objects.filter(user=user, conversation_id=conversation_id)
    return qs.order_by("-updated_at", "-id").first()


def discard_pending_video_draft(user: UserProfile, conversation_id: Optional[int] = None) -> int:
    deleted, _ = VideoScriptDraft.objects.filter(user=user, conversation_id=conversation_id).delete()
    return deleted


def _sanitize_ai_video_script(data: Any) -> Dict[str, Any]:
    """Chỉ giữ các trường kịch bản an toàn do AI soạn (bỏ mọi đường dẫn ảnh/nhạc/logo)."""
    if not isinstance(data, dict):
        raise ValueError("Kịch bản video phải là một đối tượng JSON.")
    out: Dict[str, Any] = {}
    for key in ("title", "aspect_ratio", "fps", "voice"):
        if key in data:
            out[key] = data[key]
    scenes = data.get("scenes")
    if not isinstance(scenes, list):
        out["scenes"] = scenes
        return out
    clean_scenes: List[Any] = []
    for item in scenes:
        if not isinstance(item, dict):
            clean_scenes.append(item)
            continue
        cleaned: Dict[str, Any] = {}
        if "text" in item:
            cleaned["text"] = item["text"]
        elif "headline" in item:
            cleaned["text"] = item["headline"]
        if "subtitle" in item:
            cleaned["subtitle"] = item["subtitle"]
        elif "sub" in item:
            cleaned["subtitle"] = item["sub"]
        if "duration" in item:
            cleaned["duration"] = item["duration"]
        if "pause_after" in item:
            cleaned["pause_after"] = item["pause_after"]
        clean_scenes.append(cleaned)
    out["scenes"] = clean_scenes
    return out


def validate_ai_video_script(data: Any, *, fallback_title: str = "") -> Tuple[Dict[str, Any], List[str]]:
    """Kiểm tra kịch bản bằng VideoScript; trả (kịch bản sạch chỉ gồm trường an toàn, cảnh báo)."""
    raw = _sanitize_ai_video_script(data)
    if fallback_title and not str(raw.get("title") or "").strip():
        raw["title"] = fallback_title[:255]
    try:
        parsed = VideoScript.from_dict(raw)
    except ScriptError as exc:
        raise ValueError(f"Kịch bản video không hợp lệ: {exc}") from exc
    scenes: List[Dict[str, Any]] = []
    for scene in parsed.scenes:
        item: Dict[str, Any] = {"text": scene.text}
        if scene.subtitle:
            item["subtitle"] = scene.subtitle
        if scene.duration is not None:
            item["duration"] = scene.duration
        if scene.pause_after != 0.35:
            item["pause_after"] = scene.pause_after
        scenes.append(item)
    clean = {
        "title": parsed.title,
        "aspect_ratio": parsed.aspect_ratio,
        "fps": parsed.fps,
        "voice": parsed.voice,
        "scenes": scenes,
    }
    return clean, list(parsed.warnings or [])


def generate_video_draft(
    user: UserProfile,
    topic: str,
    *,
    conversation_id: Optional[int] = None,
) -> Tuple[VideoScriptDraft, List[str]]:
    """Soạn kịch bản video JSON theo kien-thuc/video.md và lưu nháp chờ đồng ý.

    Không tạo VideoJob, không dựng video; người dùng phải đồng ý kịch bản trước.
    """
    clean_topic = str(topic or "").strip()
    if not clean_topic:
        raise ValueError("Chị cho em chủ đề video (ví dụ: «làm video về kỳ thi FIMO»).")
    # Lệnh mới thay bản nháp cũ của cùng cuộc trò chuyện.
    discard_pending_video_draft(user, conversation_id)
    variables = get_content_variables()
    rules = get_agent_rules(user, None)
    prompt = build_video_script_prompt(clean_topic, variables=variables, rules=rules)
    raw_output = execute_ai_command(prompt)
    parsed = parse_video_script_output(raw_output)
    clean_script, warnings = validate_ai_video_script(parsed, fallback_title=clean_topic)
    warnings.extend(
        f"Chưa cấu hình biến nội dung: {key}"
        for key in missing_content_variables(variables)
        if f"{{{key}}}" in json.dumps(clean_script, ensure_ascii=False)
    )
    title = str(clean_script.get("title") or clean_topic or "Video").strip()[:255]
    clean_script["title"] = title
    with transaction.atomic():
        VideoScriptDraft.objects.filter(user=user, conversation_id=conversation_id).delete()
        draft = VideoScriptDraft.objects.create(
            user=user,
            conversation_id=conversation_id,
            title=title,
            script=clean_script,
        )
    return draft, warnings


def describe_video_script(script: Dict[str, Any], warnings: Optional[List[str]] = None) -> str:
    """Tóm tắt kịch bản cho người dùng bằng tiếng Việt (không hiện JSON/công cụ)."""
    title = str(script.get("title") or "Video").strip()
    try:
        parsed = VideoScript.from_dict(script)
        ratio = parsed.aspect_ratio
        est = parsed.estimated_total_duration()
        scenes = [
            {"text": scene.text, "subtitle": scene.subtitle}
            for scene in parsed.scenes
        ]
    except ScriptError:
        ratio = str(script.get("aspect_ratio") or "9:16")
        est = 0.0
        scenes = [item for item in (script.get("scenes") or []) if isinstance(item, dict)]
    lines = [f"Em soạn kịch bản video «{title}» (khung {ratio}, khoảng {est:.0f} giây, {len(scenes)} cảnh):"]
    for index, scene in enumerate(scenes, start=1):
        text = str(scene.get("text") or "").strip()
        subtitle = str(scene.get("subtitle") or "").strip()
        line = f"{index}. {text}"
        if subtitle and subtitle != text:
            line += f" — phụ đề: {subtitle}"
        lines.append(line)
    for warning in warnings or []:
        if warning:
            lines.append(f"Lưu ý: {warning}")
    lines.append("Chị nhắn «đồng ý» để tạo phiếu dựng video, hoặc «hủy» để bỏ kịch bản này.")
    return "\n".join(lines)[:4000]


def create_video_job_from_draft(draft: VideoScriptDraft, user: UserProfile) -> VideoJob:
    """Tạo phiếu video queued từ kịch bản người dùng đã đồng ý (không tự đăng)."""
    with transaction.atomic():
        fresh = (
            VideoScriptDraft.objects.select_for_update()
            .filter(pk=draft.pk, user=user)
            .first()
        )
        if fresh is None:
            raise ValueError("Kịch bản video nháp này đã được xử lý hoặc không còn tồn tại.")
        clean_script, _warnings = validate_ai_video_script(
            fresh.script, fallback_title=fresh.title
        )
        job = VideoJob.objects.create(
            title=(fresh.title or clean_script.get("title") or "Video")[:255],
            created_by=user,
            source=VideoJob.SOURCE_ASSISTANT,
            script=clean_script,
            status=VideoJob.STATUS_QUEUED,
            progress=0,
        )
        fresh.delete()
    return job
