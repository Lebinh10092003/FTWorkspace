"""REST API endpoints for the Publishing module."""

from __future__ import annotations

import io
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse
import zipfile

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import IntegrityError, transaction
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from authentication.models import WorkspaceNotification
from authentication.notifications import notify_workspace
from authentication.permissions import IsWorkspaceAuthenticated
from news_posts.models import NewsPost
from video_studio.models import VideoJob
from video_studio.serializers import serialize_video_job_brief
from .adapters import dispatch_variant, test_channel_connection
from .agent import (
    agent_chat as run_agent_chat,
    analyze_inbox_item,
    approval_content_issues,
    channel_schedule_rows,
    check_schedule_alerts,
    generate_page_draft,
    get_content_variables,
    record_edit_voice_note,
    record_voice_note,
    set_content_variables,
)
from .models import (
    AgentMessage,
    AgentRule,
    AgentSchedule,
    AssistantAttachment,
    AssistantConversation,
    AssistantRequestLog,
    CoordinatorJob,
    PostPlan,
    PostVariant,
    PublishAiJob,
    PublishChannel,
    SocialInboxItem,
    TechTopicSuggestion,
    VoiceNote,
)
from .coordinator import (
    add_message_to_job,
    create_or_get_rule,
    create_schedule_from_text,
    describe_schedule,
    ensure_default_schedule,
    handle_assistant_message,
    parse_schedule_command,
)
from .attachments import (
    ALLOWED_ATTACHMENTS,
    AttachmentError,
    MAX_ATTACHMENT_BYTES,
    MAX_FILES_PER_MESSAGE,
    extract_attachment_text,
    filename_extension,
    sanitize_filename,
    sniff_and_validate,
)
from .knowledge import infer_draft_type_from_text
from .prompts import CONTENT_VARIABLE_KEYS, VALID_DRAFT_TYPES
from .security import mask_config_for_display
from .service import (
    cancel_publish_ai_job,
    enqueue_publish_ai_job,
    get_publish_job_queue_position,
    update_plan_overall_status,
)

logger = logging.getLogger(__name__)


def _is_manager_or_admin(request) -> bool:
    role = str(getattr(request, "user_role", "") or getattr(request.user, "role", "") or "").upper()
    return role in {"ADMIN", "MANAGER"}


def _can_access_channel(request, channel) -> bool:
    """Channel owner, manager/admin, or any employee for shared channels (module convention)."""
    if _is_manager_or_admin(request):
        return True
    if channel is None:
        return False
    return channel.owner_id == getattr(request.user, "pk", None) or bool(channel.is_shared)


def _owns_channel_for_approval(request, channel) -> bool:
    """Strict owner check used for approvals (shared is not enough to approve)."""
    return channel is not None and channel.owner_id == getattr(request.user, "pk", None)


def _can_manage_plan(request, plan) -> bool:
    if _is_manager_or_admin(request):
        return True
    if plan.creator_id == getattr(request.user, "pk", None):
        return True
    return any(_can_access_channel(request, v.channel) for v in plan.variants.all())


def _payload_text(payload: Dict[str, Any], camel: str, snake: str) -> Optional[str]:
    """Extract a text field, treating JSON null as empty string (never 'None')."""
    if camel in payload:
        value = payload.get(camel)
    elif snake in payload:
        value = payload.get(snake)
    else:
        return None
    if value is None:
        return ""
    return str(value).strip()


_BOOL_TRUE = {"1", "true", "yes", "y", "on", "co", "có", "bat", "bật"}
_BOOL_FALSE = {"0", "false", "no", "n", "off", "khong", "không", "tat", "tắt"}


def _coerce_bool(value: Any, default: bool = False) -> bool:
    """Parse bool thật: chuỗi 'false'/'0'/'off'... phải thành False, không dùng bool('false')."""
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in _BOOL_TRUE:
            return True
        if normalized in _BOOL_FALSE or normalized == "":
            return False
    return default


def _payload_bool(payload: Dict[str, Any], camel: str, snake: str, default: bool = False) -> bool:
    if camel in payload:
        return _coerce_bool(payload.get(camel), default)
    if snake in payload:
        return _coerce_bool(payload.get(snake), default)
    return default


def _is_valid_http_url(value: str) -> bool:
    parsed = urlparse(str(value or "").strip())
    return parsed.scheme.lower() in {"http", "https"} and bool(parsed.netloc)


def _url_error(value: str, field_label: str = "link") -> Optional[str]:
    if value and not _is_valid_http_url(value):
        return f"{field_label} không hợp lệ: chỉ chấp nhận link http:// hoặc https://."
    return None


def _parse_datetime_strict(value):
    """Return (datetime_or_None, error_message_or_None); invalid input never clears old data."""
    if value is None or str(value).strip() == "":
        return None, None
    if isinstance(value, timezone.datetime):
        parsed = value
    else:
        try:
            parsed = timezone.datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
        except (ValueError, TypeError):
            return None, "Thời gian 'lastPostedAt' không đúng định dạng ISO 8601."
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed, None


def _serialize_channel(channel: PublishChannel) -> Dict[str, Any]:
    return {
        "id": channel.id,
        "name": channel.name,
        "kind": channel.kind,
        "kindDisplay": channel.get_kind_display(),
        "isShared": channel.is_shared,
        "is_shared": channel.is_shared,
        "isActive": channel.is_active,
        "is_active": channel.is_active,
        "ownerEmail": channel.owner.email if channel.owner else None,
        "created_by_email": channel.owner.email if channel.owner else None,
        "ownerName": channel.owner.name if channel.owner else None,
        "linkUrl": channel.link_url,
        "link_url": channel.link_url,
        "targetPerWeek": channel.target_per_week,
        "target_per_week": channel.target_per_week,
        "contentBrief": channel.content_brief,
        "content_brief": channel.content_brief,
        "lastPostedAt": channel.last_posted_at.isoformat() if channel.last_posted_at else None,
        "last_posted_at": channel.last_posted_at.isoformat() if channel.last_posted_at else None,
        "config": channel.get_masked_config(),
        "masked_config": channel.get_masked_config(),
        "createdAt": channel.created_at.isoformat(),
        "created_at": channel.created_at.isoformat(),
        "updatedAt": channel.updated_at.isoformat(),
        "updated_at": channel.updated_at.isoformat(),
    }


def _serialize_variant(variant: PostVariant) -> Dict[str, Any]:
    channel = variant.channel
    return {
        "id": variant.id,
        "planId": variant.plan_id,
        "plan_id": variant.plan_id,
        "channelId": variant.channel_id,
        "channel_id": variant.channel_id,
        "channelName": channel.name if channel else "",
        "channel_name": channel.name if channel else "",
        "channelKind": channel.kind if channel else "manual_other",
        "channel_kind": channel.kind if channel else "manual_other",
        "channelKindDisplay": channel.get_kind_display() if channel else "",
        "channel_kind_display": channel.get_kind_display() if channel else "",
        "title": variant.title,
        "content": variant.content,
        "linkUrl": variant.link_url,
        "link_url": variant.link_url,
        "scheduledAt": variant.scheduled_at.isoformat() if variant.scheduled_at else None,
        "scheduled_at": variant.scheduled_at.isoformat() if variant.scheduled_at else None,
        "status": variant.status,
        "statusDisplay": variant.get_status_display(),
        "status_display": variant.get_status_display(),
        "externalPostId": variant.external_post_id,
        "external_post_id": variant.external_post_id,
        "externalPostUrl": variant.external_post_url,
        "external_post_url": variant.external_post_url,
        "errorMessage": variant.error_message,
        "error_message": variant.error_message,
        "retryCount": variant.retry_count,
        "retry_count": variant.retry_count,
        "publishedAt": variant.published_at.isoformat() if variant.published_at else None,
        "published_at": variant.published_at.isoformat() if variant.published_at else None,
        "lastAttemptAt": variant.last_attempt_at.isoformat() if variant.last_attempt_at else None,
        "last_attempt_at": variant.last_attempt_at.isoformat() if variant.last_attempt_at else None,
        "createdAt": variant.created_at.isoformat(),
        "created_at": variant.created_at.isoformat(),
        "updatedAt": variant.updated_at.isoformat(),
        "updated_at": variant.updated_at.isoformat(),
    }


def _serialize_plan(plan: PostPlan) -> Dict[str, Any]:
    active_job_obj = (
        plan.ai_jobs.filter(status__in=[PublishAiJob.STATUS_QUEUED, PublishAiJob.STATUS_RUNNING]).first()
        or plan.ai_jobs.order_by("-id").first()
    )
    active_job_dict = None
    if active_job_obj:
        active_job_dict = {
            "id": active_job_obj.id,
            "status": "pending" if active_job_obj.status == "queued" else ("processing" if active_job_obj.status == "running" else active_job_obj.status),
            "errorMessage": active_job_obj.error_message,
            "error_message": active_job_obj.error_message,
            "channelIds": active_job_obj.channel_ids,
            "channel_ids": active_job_obj.channel_ids,
            "createdAt": active_job_obj.created_at.isoformat(),
            "created_at": active_job_obj.created_at.isoformat(),
        }

    creator = plan.creator
    approved_by = plan.approved_by
    news_post = getattr(plan, "news_post", None)
    return {
        "id": plan.id,
        "title": plan.title,
        "baseContent": plan.base_content,
        "base_content": plan.base_content,
        "draftType": plan.draft_type,
        "draft_type": plan.draft_type,
        "reelScript": plan.reel_script,
        "reel_script": plan.reel_script,
        "newsPostId": plan.news_post_id,
        "news_post_id": plan.news_post_id,
        "newsPostTitle": news_post.title if news_post else None,
        "news_post_title": news_post.title if news_post else None,
        "creatorEmail": creator.email if creator else "",
        "created_by_email": creator.email if creator else "",
        "creatorName": (creator.name or creator.email) if creator else "",
        "created_by_name": (creator.name or creator.email) if creator else "",
        "approvedByEmail": approved_by.email if approved_by else None,
        "approved_by_email": approved_by.email if approved_by else None,
        "approvedByName": (approved_by.name or approved_by.email) if approved_by else None,
        "approved_by_name": (approved_by.name or approved_by.email) if approved_by else None,
        "approvedAt": plan.approved_at.isoformat() if plan.approved_at else None,
        "approved_at": plan.approved_at.isoformat() if plan.approved_at else None,
        "status": plan.status,
        "statusDisplay": plan.get_status_display(),
        "status_display": plan.get_status_display(),
        "scheduledAt": plan.scheduled_at.isoformat() if plan.scheduled_at else None,
        "scheduled_at": plan.scheduled_at.isoformat() if plan.scheduled_at else None,
        "metaNotes": plan.meta_notes,
        "meta_notes": plan.meta_notes,
        "qualityCheck": plan.quality_check or {},
        "quality_check": plan.quality_check or {},
        "variants": [_serialize_variant(v) for v in plan.variants.select_related("channel").all()],
        "activeJob": active_job_dict,
        "active_job": active_job_dict,
        "createdAt": plan.created_at.isoformat(),
        "created_at": plan.created_at.isoformat(),
        "updatedAt": plan.updated_at.isoformat(),
        "updated_at": plan.updated_at.isoformat(),
    }


# ==============================================================================
# CHANNELS API
# ==============================================================================

@api_view(["GET", "POST"])
@permission_classes([IsWorkspaceAuthenticated])
def channels_list_create(request):
    """List visible channels or create a new channel."""
    is_admin = _is_manager_or_admin(request)

    if request.method == "GET":
        qs = PublishChannel.objects.filter(is_active=True)
        if not is_admin:
            # Non-admins see shared channels or channels they own
            qs = qs.filter(models_Q(is_shared=True) | models_Q(owner=request.user))
        channels = list(qs)
        return Response([_serialize_channel(ch) for ch in channels])

    # POST create
    payload = request.data or {}
    name = str(payload.get("name") or "").strip()
    kind = str(payload.get("kind") or "").strip()
    raw_config = payload.get("config") or {}
    is_shared = _payload_bool(payload, "isShared", "is_shared", default=False)

    if not name or not kind:
        return Response({"error": "Vui lòng nhập tên kênh và loại kênh."}, status=status.HTTP_400_BAD_REQUEST)

    # Only managers/admins can mark a channel as shared workspace-wide
    if is_shared and not is_admin:
        is_shared = False

    link_url_value = (_payload_text(payload, "linkUrl", "link_url") or "")[:1000]
    url_err = _url_error(link_url_value, "Link kênh")
    if url_err:
        return Response({"error": url_err}, status=status.HTTP_400_BAD_REQUEST)
    last_posted_raw = payload.get("lastPostedAt") if "lastPostedAt" in payload else payload.get("last_posted_at")
    last_posted_at, dt_err = _parse_datetime_strict(last_posted_raw)
    if dt_err:
        return Response({"error": dt_err}, status=status.HTTP_400_BAD_REQUEST)

    channel = PublishChannel(
        name=name,
        kind=kind,
        owner=request.user,
        is_shared=is_shared,
        is_active=_payload_bool(payload, "isActive", "is_active", default=True),
        link_url=link_url_value,
        target_per_week=_parse_int(payload.get("targetPerWeek") if "targetPerWeek" in payload else payload.get("target_per_week"), default=3),
        content_brief=_payload_text(payload, "contentBrief", "content_brief") or "",
        last_posted_at=last_posted_at,
    )
    if isinstance(raw_config, dict):
        channel.set_config(raw_config)
    channel.save()

    return Response(_serialize_channel(channel), status=status.HTTP_201_CREATED)


@api_view(["GET", "PUT", "PATCH", "DELETE"])
@permission_classes([IsWorkspaceAuthenticated])
def channel_detail(request, pk: int):
    """Retrieve, update, or deactivate a publish channel."""
    channel = get_object_or_404(PublishChannel, pk=pk)
    is_admin = _is_manager_or_admin(request)

    # Permission check: channel owner or admin
    if channel.owner != request.user and not is_admin:
        return Response({"error": "Bạn không có quyền chỉnh sửa kênh này."}, status=status.HTTP_403_FORBIDDEN)

    if request.method == "GET":
        return Response(_serialize_channel(channel))

    if request.method == "DELETE":
        channel.is_active = False
        channel.save(update_fields=["is_active", "updated_at"])
        return Response({"success": True, "message": "Đã ngừng kích hoạt kênh."})

    # PUT/PATCH update
    payload = request.data or {}
    new_link_url = None
    if "linkUrl" in payload or "link_url" in payload:
        new_link_url = (_payload_text(payload, "linkUrl", "link_url") or "")[:1000]
        url_err = _url_error(new_link_url, "Link kênh")
        if url_err:
            return Response({"error": url_err}, status=status.HTTP_400_BAD_REQUEST)
    new_last_posted_at = None
    has_last_posted = "lastPostedAt" in payload or "last_posted_at" in payload
    if has_last_posted:
        last_posted_raw = payload.get("lastPostedAt") if "lastPostedAt" in payload else payload.get("last_posted_at")
        new_last_posted_at, dt_err = _parse_datetime_strict(last_posted_raw)
        if dt_err:
            return Response({"error": dt_err}, status=status.HTTP_400_BAD_REQUEST)
    if "name" in payload:
        channel.name = str(payload["name"]).strip()
    if "kind" in payload:
        channel.kind = str(payload["kind"]).strip()
    if "isShared" in payload or "is_shared" in payload:
        if is_admin:
            channel.is_shared = _payload_bool(payload, "isShared", "is_shared", default=channel.is_shared)
    if "isActive" in payload or "is_active" in payload:
        channel.is_active = _payload_bool(payload, "isActive", "is_active", default=channel.is_active)
    if new_link_url is not None:
        channel.link_url = new_link_url
    if "targetPerWeek" in payload or "target_per_week" in payload:
        channel.target_per_week = _parse_int(
            payload.get("targetPerWeek") if "targetPerWeek" in payload else payload.get("target_per_week"),
            default=channel.target_per_week,
        )
    if "contentBrief" in payload or "content_brief" in payload:
        channel.content_brief = _payload_text(payload, "contentBrief", "content_brief") or ""
    if has_last_posted:
        channel.last_posted_at = new_last_posted_at

    # Config update with mask protection
    if "config" in payload and isinstance(payload["config"], dict):
        new_config = dict(payload["config"])
        old_config = channel.get_config()

        # If a secret was submitted as masked (e.g. ••••1234), preserve the existing real value
        for key in ["access_token", "secret", "app_password", "password"]:
            if key in new_config and str(new_config[key]).startswith("••••"):
                new_config[key] = old_config.get(key, "")

        channel.set_config(new_config)

    channel.save()
    return Response(_serialize_channel(channel))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def channel_test_connection(request, pk: int):
    """Test channel connectivity and verify credentials."""
    channel = get_object_or_404(PublishChannel, pk=pk)
    res = test_channel_connection(channel)
    if not res.get("success"):
        res.setdefault("error", res.get("message"))
    code = status.HTTP_200_OK if res.get("success") else status.HTTP_400_BAD_REQUEST
    return Response(res, status=code)


# ==============================================================================
# POST PLANS API
# ==============================================================================

@api_view(["GET", "POST"])
@permission_classes([IsWorkspaceAuthenticated])
def post_plans_list_create(request):
    """List post plans or create a new plan."""
    if request.method == "GET":
        qs = PostPlan.objects.select_related("creator", "approved_by").prefetch_related("variants__channel")

        # Optional filters
        start_date = request.query_params.get("start_date") or request.query_params.get("startDate")
        end_date = request.query_params.get("end_date") or request.query_params.get("endDate")
        plan_status = request.query_params.get("status")

        if start_date:
            qs = qs.filter(scheduled_at__gte=start_date)
        if end_date:
            qs = qs.filter(scheduled_at__lte=end_date)
        if plan_status:
            qs = qs.filter(status=plan_status)

        plans = list(qs[:100])
        return Response([_serialize_plan(p) for p in plans])

    # POST create
    payload = request.data or {}
    title = str(payload.get("title") or "").strip()
    base_content = str(payload.get("baseContent") or payload.get("base_content") or "").strip()
    news_post_id = payload.get("newsPostId") or payload.get("news_post_id")
    scheduled_at_str = payload.get("scheduledAt") or payload.get("scheduled_at")
    channel_ids = payload.get("channelIds") or payload.get("channel_ids") or []

    news_post = None
    if news_post_id:
        news_post = get_object_or_404(NewsPost, pk=news_post_id)
        if not title:
            title = news_post.title
        if not base_content:
            # Try to populate base content from NewsPost content_payload or raw_text
            cp = news_post.content_payload if isinstance(news_post.content_payload, dict) else {}
            sections_text = "\n\n".join([f"{s.get('heading', '')}\n{s.get('body', '')}" for s in cp.get("sections", []) if isinstance(s, dict)])
            base_content = sections_text or str(cp.get("raw_text") or cp.get("lead_in") or "")

    if not title:
        return Response({"error": "Vui lòng nhập tiêu đề bài đăng."}, status=status.HTTP_400_BAD_REQUEST)

    scheduled_at = None
    if scheduled_at_str:
        try:
            scheduled_at = timezone.datetime.fromisoformat(str(scheduled_at_str).replace("Z", "+00:00"))
        except (ValueError, TypeError):
            pass

    with transaction.atomic():
        plan = PostPlan.objects.create(
            title=title,
            base_content=base_content,
            news_post=news_post,
            creator=request.user,
            scheduled_at=scheduled_at,
            status=PostPlan.STATUS_DRAFT,
            meta_notes=str(payload.get("metaNotes") or payload.get("meta_notes") or ""),
        )

        # Attach initial channels
        if isinstance(channel_ids, list) and channel_ids:
            channels = PublishChannel.objects.filter(id__in=channel_ids, is_active=True)
            for ch in channels:
                PostVariant.objects.create(
                    plan=plan,
                    channel=ch,
                    title=title,
                    content=base_content,
                    scheduled_at=scheduled_at,
                    status=PostVariant.STATUS_DRAFT,
                )

    return Response(_serialize_plan(plan), status=status.HTTP_201_CREATED)


@api_view(["GET", "PUT", "PATCH", "DELETE"])
@permission_classes([IsWorkspaceAuthenticated])
def post_plan_detail(request, pk: int):
    """Retrieve, update, or cancel a post plan."""
    plan = get_object_or_404(
        PostPlan.objects.select_related("creator", "approved_by").prefetch_related("variants__channel"),
        pk=pk,
    )
    is_admin = _is_manager_or_admin(request)

    if request.method == "GET":
        return Response(_serialize_plan(plan))

    if request.method == "DELETE":
        plan.status = PostPlan.STATUS_CANCELLED
        plan.save(update_fields=["status", "updated_at"])
        plan.variants.update(status=PostVariant.STATUS_CANCELLED)
        return Response({"success": True, "message": "Đã hủy kế hoạch bài đăng."})

    # PUT/PATCH update
    payload = request.data or {}
    modified_content = False

    if "title" in payload:
        new_title = str(payload["title"]).strip()
        if new_title != plan.title:
            plan.title = new_title
            modified_content = True

    if "baseContent" in payload or "base_content" in payload:
        new_content = str(payload.get("baseContent") if "baseContent" in payload else payload.get("base_content")).strip()
        if new_content != plan.base_content:
            plan.base_content = new_content
            modified_content = True

    if "scheduledAt" in payload or "scheduled_at" in payload:
        sched_val = payload.get("scheduledAt") if "scheduledAt" in payload else payload.get("scheduled_at")
        if sched_val:
            try:
                plan.scheduled_at = timezone.datetime.fromisoformat(str(sched_val).replace("Z", "+00:00"))
            except (ValueError, TypeError):
                pass
        else:
            plan.scheduled_at = None

    if "metaNotes" in payload or "meta_notes" in payload:
        plan.meta_notes = str(payload.get("metaNotes") or payload.get("meta_notes") or "")

    old_reel_script = plan.reel_script
    reel_changed = False
    if "reelScript" in payload or "reel_script" in payload:
        new_reel = str(payload.get("reelScript") if "reelScript" in payload else payload.get("reel_script") or "").strip()
        if new_reel != plan.reel_script:
            plan.reel_script = new_reel
            modified_content = True
            reel_changed = True

    # draft_type/draftType is server-controlled (set when generating a GĐ1 draft);
    # clients must not be able to clear it to bypass the approval guard.

    # Status transitions: user requesting approval
    if "status" in payload:
        req_status = str(payload["status"]).strip()
        if req_status == PostPlan.STATUS_PENDING_APPROVAL:
            plan.status = PostPlan.STATUS_PENDING_APPROVAL
            plan.variants.filter(status=PostVariant.STATUS_DRAFT).update(status=PostVariant.STATUS_PENDING_APPROVAL)
        elif req_status == PostPlan.STATUS_DRAFT:
            plan.status = PostPlan.STATUS_DRAFT

    # Safety: Editing content resets approval
    if modified_content and plan.invalidate_approval_if_modified():
        plan.variants.filter(status__in=[PostVariant.STATUS_APPROVED, PostVariant.STATUS_SCHEDULED]).update(
            status=PostVariant.STATUS_PENDING_APPROVAL
        )

    plan.save()
    if reel_changed:
        channels = {
            v.channel_id: v.channel for v in plan.variants.select_related("channel").all() if v.channel
        }
        if channels:
            for channel in channels.values():
                record_edit_voice_note(channel, request.user, old_reel_script, plan.reel_script)
        else:
            record_edit_voice_note(None, request.user, old_reel_script, plan.reel_script)
    return Response(_serialize_plan(plan))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def post_plan_approve(request, pk: int):
    """Approve a post plan for publishing or scheduling (Manager or Admin required)."""
    if not _is_manager_or_admin(request):
        return Response(
            {"error": "Chỉ Quản lý hoặc Quản trị viên mới có thẩm quyền phê duyệt bài đăng."},
            status=status.HTTP_403_FORBIDDEN,
        )

    plan = get_object_or_404(PostPlan, pk=pk)

    # Bản nháp Agent truyền thông (GĐ1) chỉ duyệt từ trạng thái Chờ duyệt và không còn
    # biến chưa điền / nội dung cấm của One Lesson a Day.
    if plan.draft_type in VALID_DRAFT_TYPES:
        if plan.status != PostPlan.STATUS_PENDING_APPROVAL:
            return Response(
                {"error": "Chỉ duyệt được bản nháp đang ở trạng thái Chờ duyệt."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        issues = approval_content_issues(plan)
        if issues:
            return Response({"error": " ".join(issues)}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        new_status = PostPlan.STATUS_SCHEDULED if plan.scheduled_at else PostPlan.STATUS_APPROVED
        plan.status = new_status
        plan.approved_by = request.user
        plan.approved_at = timezone.now()
        plan.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])

        # Update variants
        var_new_status = PostVariant.STATUS_SCHEDULED if plan.scheduled_at else PostVariant.STATUS_APPROVED
        plan.variants.exclude(status=PostVariant.STATUS_PUBLISHED).update(
            status=var_new_status,
            updated_at=timezone.now(),
        )

    return Response(_serialize_plan(plan))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def post_plan_generate_variants(request, pk: int):
    """Trigger background AI job to generate tailored content for each channel."""
    plan = get_object_or_404(PostPlan, pk=pk)
    payload = request.data or {}
    channel_ids = payload.get("channelIds") or payload.get("channel_ids") or []

    job = enqueue_publish_ai_job(plan, request.user, channel_ids=channel_ids)
    pos = get_publish_job_queue_position(job)

    return Response(
        {
            "jobId": job.id,
            "status": job.status,
            "queuePosition": pos,
            "message": "Đã đưa yêu cầu AI soạn bài theo kênh vào hàng đợi.",
        },
        status=status.HTTP_202_ACCEPTED,
    )


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def post_plan_publish_now(request, pk: int):
    """Immediately dispatch all variants of an approved plan (or direct publish for draft)."""
    plan = get_object_or_404(PostPlan.objects.prefetch_related("variants__channel"), pk=pk)

    republish = bool(request.data.get('republish') or request.data.get('force') or request.query_params.get('republish') in ['true', '1', True])

    # GĐ1 Agent truyền thông: bản nháp phải được duyệt tường minh, không tự duyệt khi bấm đăng.
    if plan.draft_type in VALID_DRAFT_TYPES and plan.status in [PostPlan.STATUS_DRAFT, PostPlan.STATUS_PENDING_APPROVAL]:
        return Response(
            {"error": "Bản nháp Agent truyền thông phải được duyệt trước khi xuất bản."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    # Auto-approve draft or pending plans when direct publish is triggered by creator or manager/admin
    if plan.status in [PostPlan.STATUS_DRAFT, PostPlan.STATUS_PENDING_APPROVAL]:
        role = str(getattr(request, "user_role", "") or getattr(request.user, "role", "") or "").upper()
        is_admin_or_mgr = role in {"ADMIN", "MANAGER", "LEADER"} or getattr(request.user, "is_superuser", False) or getattr(request.user, "is_staff", False)
        if is_admin_or_mgr or plan.creator_id == request.user.id or not plan.creator:
            plan.status = PostPlan.STATUS_APPROVED
            plan.approved_by = request.user
            plan.approved_at = timezone.now()
            plan.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
            plan.variants.update(status=PostVariant.STATUS_APPROVED)
        else:
            return Response(
                {"error": "Bài đăng phải được phê duyệt trước khi xuất bản."},
                status=status.HTTP_400_BAD_REQUEST,
            )

    allowed_statuses = [
        PostPlan.STATUS_APPROVED,
        PostPlan.STATUS_SCHEDULED,
        PostPlan.STATUS_PARTIAL,
        PostPlan.STATUS_FAILED,
    ]
    if republish:
        allowed_statuses.append(PostPlan.STATUS_PUBLISHED)
    if plan.status not in allowed_statuses:
        return Response(
            {"error": "Bài đăng phải được phê duyệt trước khi xuất bản."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    results = []
    variants_to_dispatch = plan.variants.all() if republish else plan.variants.exclude(status=PostVariant.STATUS_PUBLISHED)
    with transaction.atomic():
        for variant in variants_to_dispatch:
            try:
                res = dispatch_variant(variant)
                variant.status = res["status"]
                variant.external_post_id = res.get("external_post_id", "")
                variant.external_post_url = res.get("external_post_url", "")
                variant.published_at = timezone.now() if res["status"] == PostVariant.STATUS_PUBLISHED else None
                variant.error_message = ""
                variant.save()
                results.append({"variantId": variant.id, "success": True, "status": variant.status})
            except Exception as exc:
                variant.status = PostVariant.STATUS_FAILED
                variant.error_message = str(exc)
                variant.save()
                results.append({"variantId": variant.id, "success": False, "error": str(exc)})

        plan.refresh_from_db()
        update_plan_overall_status(plan)

    success_count = sum(1 for r in results if r.get("success"))
    fail_count = len(results) - success_count
    overall_success = (fail_count == 0) and (len(results) > 0 or plan.status == PostPlan.STATUS_PUBLISHED)
    if len(results) == 0:
        msg = "Tất cả các kênh đã được xuất bản trước đó." if plan.status == PostPlan.STATUS_PUBLISHED else "Không có kênh nào cần xuất bản."
    elif fail_count == 0:
        msg = f"Đã xuất bản thành công lên {success_count}/{len(results)} kênh."
    else:
        first_err = next((r.get("error") for r in results if not r.get("success")), "Lỗi khi xuất bản.")
        msg = f"Xuất bản thành công {success_count}/{len(results)} kênh. Lỗi: {first_err}"

    return Response({
        "success": overall_success,
        "message": msg,
        "plan": _serialize_plan(plan),
        "dispatched": results,
        "success_count": success_count,
        "fail_count": fail_count,
    })


@api_view(['POST'])
@permission_classes([IsWorkspaceAuthenticated])
def post_variant_publish_now(request, pk: int):
    variant = get_object_or_404(PostVariant.objects.select_related('plan', 'channel'), pk=pk)
    plan = variant.plan
    if plan.draft_type in VALID_DRAFT_TYPES and (
        plan.status in [PostPlan.STATUS_DRAFT, PostPlan.STATUS_PENDING_APPROVAL]
        or variant.status in [PostVariant.STATUS_DRAFT, PostVariant.STATUS_PENDING_APPROVAL]
    ):
        return Response(
            {"error": "Bản nháp Agent truyền thông phải được duyệt trước khi xuất bản."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    if variant.status == PostVariant.STATUS_CANCELLED:
        return Response(
            {"error": "Kênh đã hủy, không thể xuất bản."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        res = dispatch_variant(variant)
        variant.status = res['status']
        variant.external_post_id = res.get('external_post_id', '')
        variant.external_post_url = res.get('external_post_url', '')
        variant.published_at = timezone.now() if res['status'] == PostVariant.STATUS_PUBLISHED else None
        variant.error_message = ''
        variant.save()
        update_plan_overall_status(variant.plan)
        return Response({'success': True, 'variant': _serialize_variant(variant)})
    except Exception as exc:
        variant.status = PostVariant.STATUS_FAILED
        variant.error_message = str(exc)
        variant.save()
        update_plan_overall_status(variant.plan)
        return Response({'success': False, 'error': str(exc), 'variant': _serialize_variant(variant)}, status=status.HTTP_400_BAD_REQUEST)


# ==============================================================================
# VARIANTS API
# ==============================================================================

@api_view(["GET", "PUT", "PATCH", "DELETE"])
@permission_classes([IsWorkspaceAuthenticated])
def post_variant_detail(request, pk: int):
    """Retrieve or update a specific channel variant."""
    variant = get_object_or_404(PostVariant.objects.select_related("plan", "channel"), pk=pk)

    if request.method == "GET":
        return Response(_serialize_variant(variant))

    if request.method == "DELETE":
        plan = variant.plan
        variant.delete()
        update_plan_overall_status(plan)
        return Response({"success": True, "message": "Đã xóa biến thể bài đăng."})

    payload = request.data or {}
    modified = False
    old_content = variant.content

    if "title" in payload:
        variant.title = str(payload["title"]).strip()
        modified = True
    if "content" in payload:
        variant.content = str(payload["content"]).strip()
        modified = True
    if "linkUrl" in payload or "link_url" in payload:
        new_link_url = (_payload_text(payload, "linkUrl", "link_url") or "")[:1000]
        url_err = _url_error(new_link_url, "Link bài đăng")
        if url_err:
            return Response({"error": url_err}, status=status.HTTP_400_BAD_REQUEST)
        variant.link_url = new_link_url
        modified = True
    if "scheduledAt" in payload or "scheduled_at" in payload:
        sched_val = payload.get("scheduledAt") if "scheduledAt" in payload else payload.get("scheduled_at")
        if sched_val:
            try:
                variant.scheduled_at = timezone.datetime.fromisoformat(str(sched_val).replace("Z", "+00:00"))
            except (ValueError, TypeError):
                pass
        else:
            variant.scheduled_at = None

    # Safety: Editing variant resets its approval and parent plan's approval
    if modified:
        if variant.status in [PostVariant.STATUS_APPROVED, PostVariant.STATUS_SCHEDULED]:
            variant.status = PostVariant.STATUS_PENDING_APPROVAL
        if variant.plan.invalidate_approval_if_modified():
            variant.plan.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])

    variant.save()
    if "content" in payload and variant.content != old_content:
        record_edit_voice_note(variant.channel, request.user, old_content, variant.content)
    return Response(_serialize_variant(variant))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def post_variant_mark_published(request, pk: int):
    """Mark a manual variant (e.g. Facebook group / Zalo group) as published by the user.

    Hard rule: never mark an unapproved draft as published.
    """
    variant = get_object_or_404(PostVariant.objects.select_related("plan", "channel"), pk=pk)
    plan = variant.plan

    if not _can_manage_plan(request, plan):
        return Response(
            {"error": "Bạn không có quyền đánh dấu bài đăng của kênh này."},
            status=status.HTTP_403_FORBIDDEN,
        )

    if plan.status not in [
        PostPlan.STATUS_APPROVED,
        PostPlan.STATUS_SCHEDULED,
        PostPlan.STATUS_PARTIAL,
        PostPlan.STATUS_PUBLISHED,
    ] or variant.status in [
        PostVariant.STATUS_DRAFT,
        PostVariant.STATUS_PENDING_APPROVAL,
        PostVariant.STATUS_CANCELLED,
    ]:
        if variant.status == PostVariant.STATUS_CANCELLED:
            return Response(
                {"error": "Kênh đã hủy, không thể đánh dấu đã đăng."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response(
            {"error": "Bài chưa được duyệt, không thể đánh dấu đã đăng."},
            status=status.HTTP_400_BAD_REQUEST,
        )

    payload = request.data or {}
    posted_url = _payload_text(payload, "externalPostUrl", "external_post_url")
    if posted_url is None:
        posted_url = _payload_text(payload, "url", "url") or ""
    url_err = _url_error(posted_url, "Link bài đăng")
    if url_err:
        return Response({"error": url_err}, status=status.HTTP_400_BAD_REQUEST)
    now = timezone.now()
    variant.status = PostVariant.STATUS_PUBLISHED
    variant.published_at = now
    variant.error_message = ""
    if posted_url:
        variant.external_post_url = posted_url[:1000]
    variant.save(update_fields=["status", "published_at", "error_message", "external_post_url", "updated_at"])

    if variant.channel:
        variant.channel.last_posted_at = now
        variant.channel.save(update_fields=["last_posted_at", "updated_at"])

    update_plan_overall_status(plan)
    return Response({"success": True, "variant": _serialize_variant(variant)})


# ==============================================================================
# AI JOBS API
# ==============================================================================

@api_view(["GET", "DELETE"])
@permission_classes([IsWorkspaceAuthenticated])
def publish_job_status(request, pk: int):
    """Check AI variant generation job status or cancel."""
    job = get_object_or_404(PublishAiJob.objects.select_related("user", "plan"), pk=pk)

    if request.method == "DELETE":
        cancelled = cancel_publish_ai_job(job, user=request.user)
        return Response({"success": cancelled, "message": "Đã hủy tác vụ AI."})

    pos = get_publish_job_queue_position(job)
    return Response({
        "id": job.id,
        "planId": job.plan_id,
        "status": job.status,
        "queuePosition": pos,
        "result": job.result if job.status == PublishAiJob.STATUS_DONE else None,
        "errorMessage": job.error_message if job.status == PublishAiJob.STATUS_FAILED else "",
        "durationSeconds": job.duration_seconds,
        "completedAt": job.completed_at.isoformat() if job.completed_at else None,
    })


# Helper import for Q lookup
from django.db.models import Q, Q as models_Q


@api_view(['GET'])
@permission_classes([IsWorkspaceAuthenticated])
def zalo_automation_status(request):
    """Lấy trạng thái phiên kết nối Zalo Web trên Server VPS."""
    channel_id = str(request.query_params.get('channel_id') or 'default')
    if channel_id != 'default' and channel_id.isdigit():
        ch = PublishChannel.objects.filter(id=int(channel_id)).first()
        if ch and not ch.is_shared and ch.owner != request.user and not _is_manager_or_admin(request):
            return Response({'error': 'Không có quyền truy cập kênh này.'}, status=status.HTTP_403_FORBIDDEN)
    try:
        from .zalo_automation import get_zalo_session_status
        return Response(get_zalo_session_status(session_id=channel_id))
    except Exception as exc:
        logger.exception("Lỗi khi lấy trạng thái phiên Zalo: %s", exc)
        return Response({'status': 'error', 'is_authenticated': False, 'message': str(exc)}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(['GET', 'POST'])
@permission_classes([IsWorkspaceAuthenticated])
def zalo_automation_qr(request):
    """Sinh hoặc làm mới mã QR để quét đăng nhập Zalo Web trên VPS."""
    channel_id = str(request.query_params.get('channel_id') or (request.data.get('channel_id') if isinstance(request.data, dict) else None) or 'default')
    if channel_id != 'default' and channel_id.isdigit():
        ch = PublishChannel.objects.filter(id=int(channel_id)).first()
        if ch and not ch.is_shared and ch.owner != request.user and not _is_manager_or_admin(request):
            return Response({'error': 'Không có quyền truy cập kênh này.'}, status=status.HTTP_403_FORBIDDEN)
    try:
        from .zalo_automation import generate_zalo_qr_login
        force_refresh = request.method == 'POST' or request.query_params.get('refresh') == 'true'
        res = generate_zalo_qr_login(session_id=channel_id, force_refresh=force_refresh)
        return Response(res)
    except Exception as exc:
        logger.exception("Lỗi khi sinh mã QR Zalo: %s", exc)
        return Response({'status': 'error', 'message': f'Lỗi khi sinh mã QR: {exc}'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


def _serialize_tech_topic(topic: TechTopicSuggestion) -> Dict[str, Any]:
    return {
        "id": topic.id,
        "title": topic.title,
        "source": topic.source,
        "sourceDisplay": topic.get_source_display(),
        "sourceUrl": topic.source_url,
        "externalId": topic.external_id,
        "author": topic.author,
        "publishedDate": topic.published_date.isoformat() if topic.published_date else None,
        "rawSummary": topic.raw_summary,
        "category": topic.category,
        "categoryDisplay": topic.get_category_display(),
        "keyTakeaways": topic.key_takeaways or [],
        "suggestedAngle": topic.suggested_angle,
        "targetAudience": topic.target_audience,
        "isConvertedToPlan": topic.is_converted_to_plan,
        "createdPlanId": topic.created_plan_id,
        "createdAt": topic.created_at.isoformat(),
        "updatedAt": topic.updated_at.isoformat(),
    }


@api_view(["GET"])
@permission_classes([IsWorkspaceAuthenticated])
def tech_discovery_topics(request):
    """Lấy danh sách các chủ đề/nghiên cứu công nghệ đã được thu thập & phân tích."""
    category = request.query_params.get("category")
    source = request.query_params.get("source")
    converted = request.query_params.get("converted")
    limit = min(int(request.query_params.get("limit") or 30), 100)

    qs = TechTopicSuggestion.objects.all()
    if category:
        qs = qs.filter(category=category)
    if source:
        qs = qs.filter(source=source)
    if converted is not None:
        is_conv = converted.lower() in ("true", "1", "yes")
        qs = qs.filter(is_converted_to_plan=is_conv)

    topics = list(qs[:limit])
    return Response([_serialize_tech_topic(t) for t in topics])


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def tech_discovery_trigger(request):
    """Kích hoạt crawler & AI phân tích chủ đề công nghệ mới theo yêu cầu."""
    from .tech_discovery import crawl_and_suggest_daily_topics

    limit_per_source = min(int(request.data.get("limit_per_source") or 3), 10)
    try:
        topics = crawl_and_suggest_daily_topics(limit_per_source=limit_per_source)
        return Response({
            "message": f"Thu thập và phân tích thành công {len(topics)} chủ đề công nghệ.",
            "topics": [_serialize_tech_topic(t) for t in topics[:20]],
        })
    except Exception as exc:
        logger.exception("Lỗi khi crawl & gợi ý chủ đề công nghệ: %s", exc)
        return Response({"error": f"Không thể thu thập chủ đề: {exc}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def tech_discovery_create_plan(request, topic_id: int):
    """Chuyển đổi một chủ đề công nghệ đã phân tích thành PostPlan (kế hoạch đăng bài)."""
    from .tech_discovery import convert_topic_to_post_plan

    topic = get_object_or_404(TechTopicSuggestion, id=topic_id)
    auto_generate_variants = _coerce_bool(request.data.get("auto_generate_variants", True), True)
    custom_instructions = str(request.data.get("custom_instructions") or "").strip()

    try:
        plan = convert_topic_to_post_plan(
            topic=topic,
            user=request.user,
            auto_generate_variants=auto_generate_variants,
            custom_instructions=custom_instructions,
        )
        return Response(_serialize_plan(plan), status=status.HTTP_201_CREATED)
    except Exception as exc:
        logger.exception("Lỗi khi tạo PostPlan từ chủ đề #%d: %s", topic_id, exc)
        return Response({"error": f"Không thể tạo kế hoạch bài viết: {exc}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)




# ==============================================================================
# GĐ1 — Agent truyền thông
# ==============================================================================

def _parse_int(value, default: int = 0) -> int:
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return parsed if parsed >= 0 else default


def _parse_datetime(value) -> Optional[timezone.datetime]:
    if not value:
        return None
    if isinstance(value, timezone.datetime):
        return value if not timezone.is_naive(value) else timezone.make_aware(value, timezone.get_current_timezone())
    try:
        parsed = timezone.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None
    if timezone.is_naive(parsed):
        parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
    return parsed


def _serialize_voice_note(note: VoiceNote) -> Dict[str, Any]:
    return {
        "id": note.id,
        "channelId": note.channel_id,
        "channel_id": note.channel_id,
        "channelName": note.channel.name if note.channel else None,
        "channel_name": note.channel.name if note.channel else None,
        "kind": note.kind,
        "kindDisplay": note.get_kind_display(),
        "content": note.content,
        "originalText": note.original_text,
        "original_text": note.original_text,
        "editedText": note.edited_text,
        "edited_text": note.edited_text,
        "createdByEmail": note.created_by.email if note.created_by else "",
        "created_by_email": note.created_by.email if note.created_by else "",
        "createdAt": note.created_at.isoformat(),
        "created_at": note.created_at.isoformat(),
    }


def _serialize_inbox_item(item: SocialInboxItem) -> Dict[str, Any]:
    flag_labels = SocialInboxItem.FLAG_LABELS
    return {
        "id": item.id,
        "channelId": item.channel_id,
        "channel_id": item.channel_id,
        "channelName": item.channel.name if item.channel else None,
        "channel_name": item.channel.name if item.channel else None,
        "rawText": item.raw_text,
        "raw_text": item.raw_text,
        "summary": item.summary,
        "flags": item.flags or [],
        "flagLabels": [flag_labels.get(f, f) for f in (item.flags or [])],
        "flag_labels": [flag_labels.get(f, f) for f in (item.flags or [])],
        "analysisError": item.analysis_error,
        "analysis_error": item.analysis_error,
        "status": item.status,
        "statusDisplay": item.get_status_display(),
        "createdByEmail": item.created_by.email if item.created_by else "",
        "createdAt": item.created_at.isoformat(),
        "created_at": item.created_at.isoformat(),
        "handledAt": item.handled_at.isoformat() if item.handled_at else None,
        "handled_at": item.handled_at.isoformat() if item.handled_at else None,
    }


@api_view(["GET", "PUT", "PATCH"])
@permission_classes([IsWorkspaceAuthenticated])
def publishing_variables(request):
    """Read or update content variables (hotline, Zalo, form link, exam date) in SystemConfig."""
    if request.method == "GET":
        return Response({"variables": get_content_variables(), "keys": list(CONTENT_VARIABLE_KEYS)})
    if not _is_manager_or_admin(request):
        return Response(
            {"error": "Chỉ Quản lý hoặc Quản trị viên mới có quyền sửa biến nội dung."},
            status=status.HTTP_403_FORBIDDEN,
        )
    payload = request.data if isinstance(request.data, dict) else {}
    if "variables" in payload and isinstance(payload["variables"], dict):
        payload = payload["variables"]
    saved = set_content_variables(payload)
    return Response({"variables": saved, "keys": list(CONTENT_VARIABLE_KEYS)})


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def channel_generate_draft(request, pk: int):
    """Generate a draft (reel+caption / caption / One Lesson a Day) for one page/group."""
    channel = get_object_or_404(PublishChannel.objects.select_related("owner"), pk=pk)
    is_admin = _is_manager_or_admin(request)
    if not is_admin and not channel.is_shared and channel.owner_id != request.user.pk:
        return Response({"error": "Bạn không có quyền soạn nháp cho kênh này."}, status=status.HTTP_403_FORBIDDEN)

    payload = request.data or {}
    raw_draft_type = payload.get("draftType") or payload.get("draft_type") or payload.get("format")
    topic_for_infer = str(payload.get("topic") or payload.get("message") or "").strip()
    if raw_draft_type:
        draft_type = str(raw_draft_type).strip()
    elif topic_for_infer and "kịch bản video" in topic_for_infer.lower():
        draft_type = infer_draft_type_from_text(topic_for_infer)
    else:
        draft_type = "reel"
    if draft_type not in VALID_DRAFT_TYPES:
        return Response(
            {"error": "Loại bản nháp không hợp lệ (reel, caption, one_lesson_a_day)."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    topic = str(payload.get("topic") or "").strip()
    extra_context = str(payload.get("extraContext") or payload.get("extra_context") or "").strip()
    scheduled_at = _parse_datetime(payload.get("scheduledAt") or payload.get("scheduled_at"))

    try:
        plan, warnings = generate_page_draft(
            channel,
            request.user,
            draft_type,
            topic=topic,
            scheduled_at=scheduled_at,
            extra_context=extra_context,
        )
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    except Exception as exc:
        logger.exception("Lỗi khi soạn nháp cho kênh #%d: %s", channel.id, exc)
        return Response({"error": f"Không thể soạn nháp: {exc}"}, status=status.HTTP_502_BAD_GATEWAY)

    plan = PostPlan.objects.select_related("creator", "approved_by").prefetch_related("variants__channel").get(pk=plan.pk)
    return Response(
        {
            "plan": _serialize_plan(plan),
            "warnings": warnings,
            "qualityCheck": plan.quality_check or {},
            "quality_check": plan.quality_check or {},
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def draft_submit(request, pk: int):
    """Chuyển bản nháp sang trạng thái chờ duyệt."""
    plan = get_object_or_404(PostPlan, pk=pk)
    if not _can_manage_plan(request, plan):
        return Response(
            {"error": "Bạn không có quyền gửi duyệt bản nháp này."},
            status=status.HTTP_403_FORBIDDEN,
        )
    if plan.status in [PostPlan.STATUS_PUBLISHED, PostPlan.STATUS_CANCELLED]:
        return Response({"error": "Bài này không thể gửi duyệt nữa."}, status=status.HTTP_400_BAD_REQUEST)
    plan.status = PostPlan.STATUS_PENDING_APPROVAL
    plan.save(update_fields=["status", "updated_at"])
    plan.variants.exclude(status=PostVariant.STATUS_PUBLISHED).update(
        status=PostVariant.STATUS_PENDING_APPROVAL,
        updated_at=timezone.now(),
    )
    try:
        targets = [
            v.channel.owner.email
            for v in plan.variants.select_related("channel").all()
            if v.channel and v.channel.owner and v.channel.owner.email
        ]
        if not targets and plan.creator and plan.creator.email:
            targets = [plan.creator.email]
        base_key = f"publishing_pending_draft_{plan.id}_pending"
        prior_count = WorkspaceNotification.objects.filter(
            event_key__startswith=base_key
        ).count()
        submission_no = prior_count + 1
        notify_workspace(
            event_key=f"{base_key}_{submission_no}",
            title=f"Có nháp chờ duyệt: {plan.title}",
            message=(
                f"Nháp #{plan.id} «{plan.title}» đang chờ người phụ trách duyệt trước khi đăng "
                f"(lần gửi duyệt {submission_no})."
            ),
            severity="info",
            category="publishing",
            action_url="/social-dashboard/publishing?tab=agent",
            target_emails=targets,
        )
    except Exception:
        logger.exception("Không gửi được thông báo nháp chờ duyệt cho plan #%d", plan.id)
    plan = PostPlan.objects.select_related("creator", "approved_by").prefetch_related("variants__channel").get(pk=plan.pk)
    return Response(_serialize_plan(plan))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def draft_approve(request, pk: int):
    """Người phụ trách duyệt bản nháp (creator của bản nháp, chủ kênh hoặc quản lý/admin)."""
    plan = get_object_or_404(
        PostPlan.objects.select_related("creator").prefetch_related("variants__channel__owner"),
        pk=pk,
    )
    is_admin = _is_manager_or_admin(request)
    owns_channel = any(
        _owns_channel_for_approval(request, v.channel)
        for v in plan.variants.all()
    )
    # Người soạn không tự duyệt bản của mình (trừ ADMIN/MANAGER);
    # người duyệt phải là chủ kênh.
    if not is_admin and (plan.creator_id == request.user.pk or not owns_channel):
        return Response(
            {"error": "Chỉ chủ kênh hoặc Quản lý/Quản trị viên (không phải người soạn) mới có quyền duyệt bản nháp này."},
            status=status.HTTP_403_FORBIDDEN,
        )
    if plan.status != PostPlan.STATUS_PENDING_APPROVAL:
        return Response(
            {"error": "Chỉ duyệt được bản nháp đang ở trạng thái Chờ duyệt."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    issues = approval_content_issues(plan)
    if issues:
        return Response({"error": " ".join(issues)}, status=status.HTTP_400_BAD_REQUEST)

    with transaction.atomic():
        plan.status = PostPlan.STATUS_APPROVED
        plan.approved_by = request.user
        plan.approved_at = timezone.now()
        plan.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
        plan.variants.exclude(status=PostVariant.STATUS_PUBLISHED).update(
            status=PostVariant.STATUS_APPROVED,
            updated_at=timezone.now(),
        )
    plan = PostPlan.objects.select_related("creator", "approved_by").prefetch_related("variants__channel").get(pk=plan.pk)
    return Response(_serialize_plan(plan))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def draft_mark_published(request, pk: int):
    """Chị tự đánh dấu đã đăng kèm link bài đăng. Chặn cứng bản chưa duyệt."""
    plan = get_object_or_404(
        PostPlan.objects.select_related("creator", "approved_by").prefetch_related("variants__channel"),
        pk=pk,
    )
    if not _can_manage_plan(request, plan):
        return Response(
            {"error": "Bạn không có quyền đánh dấu bài đăng của kênh này."},
            status=status.HTTP_403_FORBIDDEN,
        )
    if plan.status not in [PostPlan.STATUS_APPROVED, PostPlan.STATUS_SCHEDULED]:
        return Response(
            {"error": "Bản nháp chưa được duyệt, không thể đánh dấu đã đăng."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    payload = request.data or {}
    posted_url = _payload_text(payload, "externalPostUrl", "external_post_url")
    if posted_url is None:
        posted_url = _payload_text(payload, "url", "url") or ""
    url_err = _url_error(posted_url, "Link bài đăng")
    if url_err:
        return Response({"error": url_err}, status=status.HTTP_400_BAD_REQUEST)
    now = timezone.now()
    variants = list(plan.variants.all())
    if not variants:
        return Response({"error": "Bài không có kênh nào để ghi nhận."}, status=status.HTTP_400_BAD_REQUEST)
    if any(v.status == PostVariant.STATUS_CANCELLED for v in variants):
        return Response(
            {"error": "Bài đăng có kênh đã hủy, không thể đánh dấu đã đăng."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    with transaction.atomic():
        for variant in variants:
            if variant.status == PostVariant.STATUS_PUBLISHED:
                continue
            variant.status = PostVariant.STATUS_PUBLISHED
            variant.published_at = now
            variant.error_message = ""
            if posted_url:
                variant.external_post_url = posted_url[:1000]
            variant.save(update_fields=["status", "published_at", "error_message", "external_post_url", "updated_at"])
            if variant.channel:
                variant.channel.last_posted_at = now
                variant.channel.save(update_fields=["last_posted_at", "updated_at"])
        plan.status = PostPlan.STATUS_PUBLISHED
        plan.save(update_fields=["status", "updated_at"])
    plan = PostPlan.objects.select_related("creator", "approved_by").prefetch_related("variants__channel").get(pk=plan.pk)
    return Response({"success": True, "plan": _serialize_plan(plan)})


@api_view(["GET", "POST"])
@permission_classes([IsWorkspaceAuthenticated])
def voice_notes_list_create(request):
    """Danh sách / thêm ghi chú giọng văn để dùng lại trong prompt."""
    if request.method == "GET":
        qs = VoiceNote.objects.select_related("channel", "created_by")
        channel_id = request.query_params.get("channel_id") or request.query_params.get("channelId")
        if channel_id and str(channel_id).isdigit():
            channel = PublishChannel.objects.filter(pk=int(channel_id)).first()
            if channel and not _can_access_channel(request, channel):
                return Response(
                    {"error": "Bạn không có quyền xem ghi chú của kênh này."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            qs = qs.filter(Q(channel_id=int(channel_id)) | Q(channel__isnull=True))
        elif not _is_manager_or_admin(request):
            qs = qs.filter(
                Q(channel__isnull=True)
                | Q(channel__is_shared=True)
                | Q(channel__owner=request.user)
                | Q(created_by=request.user)
            )
        notes = list(qs[:100])
        return Response([_serialize_voice_note(n) for n in notes])

    payload = request.data or {}
    content = str(payload.get("content") or payload.get("note") or "").strip()
    edited_text = str(payload.get("editedText") or payload.get("edited_text") or "").strip()
    original_text = str(payload.get("originalText") or payload.get("original_text") or "").strip()
    if not content and not edited_text:
        return Response({"error": "Vui lòng nhập ghi chú giọng văn."}, status=status.HTTP_400_BAD_REQUEST)
    channel = None
    channel_id = payload.get("channelId") or payload.get("channel_id")
    if channel_id:
        channel = PublishChannel.objects.filter(pk=channel_id).first()
        if not channel:
            return Response({"error": "Không tìm thấy kênh."}, status=status.HTTP_400_BAD_REQUEST)
        if not _can_access_channel(request, channel):
            return Response(
                {"error": "Bạn không có quyền ghi chú giọng văn cho kênh này."},
                status=status.HTTP_403_FORBIDDEN,
            )
    kind = VoiceNote.KIND_EDIT if edited_text else VoiceNote.KIND_NOTE
    note = record_voice_note(
        channel,
        request.user,
        content=content,
        kind=kind,
        original_text=original_text,
        edited_text=edited_text,
    )
    return Response(_serialize_voice_note(note), status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes([IsWorkspaceAuthenticated])
def publishing_schedule(request):
    """Bảng lịch theo page: bài cuối, mục tiêu tuần, cờ sắp trễ/sót."""
    return Response({"rows": channel_schedule_rows()})


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def publishing_schedule_check_alerts(request):
    """Chạy kiểm tra lịch và gửi nhắc qua notify_workspace."""
    alerts = check_schedule_alerts()
    return Response({"alerts": alerts, "count": len(alerts)})


@api_view(["GET", "POST"])
@permission_classes([IsWorkspaceAuthenticated])
def inbox_list_create(request):
    """Khu ghi nhận bình luận/tin nhắn: dán vào để agent tóm tắt + gắn cờ."""
    if request.method == "GET":
        qs = SocialInboxItem.objects.select_related("channel", "created_by")
        status_filter = request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)
        channel_id = request.query_params.get("channel_id") or request.query_params.get("channelId")
        if channel_id and str(channel_id).isdigit():
            channel = PublishChannel.objects.filter(pk=int(channel_id)).first()
            if channel and not _can_access_channel(request, channel):
                return Response(
                    {"error": "Bạn không có quyền xem hộp thư của kênh này."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            qs = qs.filter(channel_id=int(channel_id))
        elif not _is_manager_or_admin(request):
            qs = qs.filter(
                Q(channel__isnull=True)
                | Q(channel__is_shared=True)
                | Q(channel__owner=request.user)
                | Q(created_by=request.user)
            )
        return Response([_serialize_inbox_item(item) for item in qs[:100]])

    payload = request.data or {}
    raw_text = str(payload.get("text") or payload.get("rawText") or payload.get("raw_text") or payload.get("content") or "").strip()
    if not raw_text:
        return Response({"error": "Vui lòng dán nội dung bình luận/tin nhắn."}, status=status.HTTP_400_BAD_REQUEST)
    channel = None
    channel_id = payload.get("channelId") or payload.get("channel_id")
    if channel_id:
        channel = PublishChannel.objects.filter(pk=channel_id).first()
        if not channel:
            return Response({"error": "Không tìm thấy kênh."}, status=status.HTTP_400_BAD_REQUEST)
        if not _can_access_channel(request, channel):
            return Response(
                {"error": "Bạn không có quyền ghi nhận bình luận/tin nhắn cho kênh này."},
                status=status.HTTP_403_FORBIDDEN,
            )
    try:
        item = analyze_inbox_item(channel, request.user, raw_text)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(_serialize_inbox_item(item), status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def inbox_mark_handled(request, pk: int):
    item = get_object_or_404(SocialInboxItem, pk=pk)
    if not (
        _is_manager_or_admin(request)
        or item.created_by_id == request.user.pk
        or (item.channel_id and _can_access_channel(request, item.channel))
    ):
        return Response(
            {"error": "Bạn không có quyền đánh dấu mục này."},
            status=status.HTTP_403_FORBIDDEN,
        )
    item.status = SocialInboxItem.STATUS_HANDLED
    item.handled_at = timezone.now()
    item.save(update_fields=["status", "handled_at"])
    return Response(_serialize_inbox_item(item))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def agent_chat(request):
    """Chat với agent truyền thông: soạn kịch bản video / trả lời bình luận / kế hoạch tuần / caption."""
    payload = request.data if isinstance(request.data, dict) else {}
    message = str(payload.get("message") or payload.get("text") or "").strip()
    if not message:
        return Response({"error": "Vui lòng nhập yêu cầu cho agent truyền thông."}, status=status.HTTP_400_BAD_REQUEST)

    channel = None
    channel_id = payload.get("channelId") or payload.get("channel_id")
    if channel_id not in (None, ""):
        if not str(channel_id).isdigit():
            return Response({"error": "channelId không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)
        channel = get_object_or_404(PublishChannel.objects.select_related("owner"), pk=int(channel_id))
        is_admin = _is_manager_or_admin(request)
        if not is_admin and not channel.is_shared and channel.owner_id != request.user.pk:
            return Response({"error": "Bạn không có quyền soạn nháp cho kênh này."}, status=status.HTTP_403_FORBIDDEN)

    scheduled_at = _parse_datetime(payload.get("scheduledAt") or payload.get("scheduled_at"))
    try:
        res = run_agent_chat(channel, request.user, message, scheduled_at=scheduled_at)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    except Exception as exc:
        logger.exception("Lỗi chat agent truyền thông: %s", exc)
        return Response({"error": f"Không thể soạn nháp: {exc}"}, status=status.HTTP_502_BAD_GATEWAY)

    if res.get("plan") is not None:
        plan = PostPlan.objects.select_related("creator", "approved_by").prefetch_related("variants__channel").get(pk=res["plan"].pk)
        res["plan"] = _serialize_plan(plan)
        res["qualityCheck"] = plan.quality_check or {}
        res["quality_check"] = plan.quality_check or {}
        return Response(res, status=status.HTTP_201_CREATED)
    return Response(res, status=status.HTTP_200_OK)


@api_view(["GET"])
@permission_classes([IsWorkspaceAuthenticated])
def download_fb_extension(request):
    """Đóng gói và cho phép tải về tiện ích Chrome FT FB Group Poster (.zip)."""
    ext_dir = Path(settings.BASE_DIR).parent / "extensions" / "ft-fb-group-poster"
    if not ext_dir.exists() or not ext_dir.is_dir():
        return Response(
            {"error": "Không tìm thấy thư mục tiện ích ft-fb-group-poster."},
            status=status.HTTP_404_NOT_FOUND,
        )

    excluded_dirs = {"node_modules", ".git", "__pycache__"}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(ext_dir.rglob("*")):
            if file_path.is_symlink() or not file_path.is_file():
                continue
            rel_path = file_path.relative_to(ext_dir)
            if any(part in excluded_dirs for part in rel_path.parts) or file_path.name == ".DS_Store":
                continue
            zf.write(file_path, arcname=f"ft-fb-group-poster/{rel_path.as_posix()}")

    response = HttpResponse(buf.getvalue(), content_type="application/zip")
    response["Content-Disposition"] = 'attachment; filename="ft-fb-group-poster.zip"'
    return response





# ==============================================================================
# GĐ1b — Trợ lý truyền thông chính (chat, quy tắc, phiếu nền, lịch định kỳ)
# ==============================================================================

def _request_role(request) -> str:
    return str(getattr(request, "user_role", "") or getattr(request.user, "role", "") or "").upper()


def _can_use_assistant(request) -> bool:
    """Chỉ người có quyền Truyền thông (mô-đun social-dashboard) hoặc ADMIN."""
    if _request_role(request) == "ADMIN":
        return True
    modules = getattr(request, "access_modules", None)
    if modules is None:
        modules = getattr(request.user, "access_modules", []) or []
    return "social-dashboard" in set(modules or [])


def _assistant_forbidden():
    return Response(
        {"error": "Chỉ người có quyền Truyền thông mới được dùng trợ lý này."},
        status=status.HTTP_403_FORBIDDEN,
    )


def _serialize_rule(rule: AgentRule) -> Dict[str, Any]:
    return {
        "id": rule.id,
        "content": rule.content,
        "source": rule.source,
        "isActive": rule.is_active,
        "is_active": rule.is_active,
        "createdAt": rule.created_at.isoformat(),
        "created_at": rule.created_at.isoformat(),
        "updatedAt": rule.updated_at.isoformat(),
        "updated_at": rule.updated_at.isoformat(),
    }


def _serialize_attachment(attachment: AssistantAttachment) -> Dict[str, Any]:
    return {
        "id": attachment.id,
        "name": attachment.original_name,
        "originalName": attachment.original_name,
        "mimeType": attachment.mime_type,
        "mime_type": attachment.mime_type,
        "size": attachment.size,
        "kind": attachment.kind,
        "isImage": attachment.kind == AssistantAttachment.KIND_IMAGE,
        "hasText": bool(attachment.extracted_text),
        "downloadUrl": f"/api/publishing/assistant/attachments/{attachment.id}/download/",
        "download_url": f"/api/publishing/assistant/attachments/{attachment.id}/download/",
    }


def _serialize_agent_message(message: AgentMessage) -> Dict[str, Any]:
    return {
        "id": message.id,
        "role": message.role,
        "content": message.content,
        "kind": message.kind,
        "conversationId": message.conversation_id,
        "conversation_id": message.conversation_id,
        "jobId": message.job_id,
        "job_id": message.job_id,
        "attachments": [_serialize_attachment(a) for a in message.attachments.all().order_by("created_at", "id")],
        "createdAt": message.created_at.isoformat(),
        "created_at": message.created_at.isoformat(),
    }


def _serialize_conversation(conversation: AssistantConversation) -> Dict[str, Any]:
    messages = list(conversation.messages.all())
    preview = ""
    for message in reversed(messages):
        if message.content:
            preview = str(message.content).strip().replace("\n", " ")[:120]
            break
        attachments = list(message.attachments.all())
        if attachments:
            preview = f"[Tệp] {attachments[0].original_name}"
            break
    return {
        "id": conversation.id,
        "title": conversation.title,
        "isTitleAuto": conversation.is_title_auto,
        "is_title_auto": conversation.is_title_auto,
        "preview": preview,
        "messageCount": len(messages),
        "message_count": len(messages),
        "createdAt": conversation.created_at.isoformat(),
        "created_at": conversation.created_at.isoformat(),
        "updatedAt": conversation.updated_at.isoformat(),
        "updated_at": conversation.updated_at.isoformat(),
    }


def _collect_message_attachments(user, payload: Dict[str, Any]) -> List[AssistantAttachment]:
    raw = payload.get("attachmentIds")
    if raw is None:
        raw = payload.get("attachment_ids")
    if raw is None:
        raw = payload.get("attachments")
    if raw in (None, ""):
        return []
    if isinstance(raw, str):
        raw = [part.strip() for part in raw.split(",") if part.strip()]
    if not isinstance(raw, (list, tuple)):
        raise ValueError("Danh sách tệp đính kèm không hợp lệ.")
    ids: List[int] = []
    for item in raw:
        if isinstance(item, dict):
            item = item.get("id")
        try:
            pk = int(item)
        except (TypeError, ValueError):
            raise ValueError("Danh sách tệp đính kèm không hợp lệ.")
        if pk not in ids:
            ids.append(pk)
    if not ids:
        return []
    if len(ids) > MAX_FILES_PER_MESSAGE:
        raise ValueError(f"Mỗi tin nhắn chỉ đính kèm tối đa {MAX_FILES_PER_MESSAGE} tệp.")
    found = {
        att.pk: att
        for att in AssistantAttachment.objects.filter(pk__in=ids, user=user, message__isnull=True)
    }
    if len(found) != len(ids):
        raise ValueError("Tệp đính kèm không hợp lệ hoặc đã được gửi ở tin khác.")
    return [found[pk] for pk in ids]


def _serialize_job(job: CoordinatorJob, *, include_messages: bool = False) -> Dict[str, Any]:
    data: Dict[str, Any] = {
        "id": job.id,
        "title": job.title,
        "requestText": job.request_text,
        "request_text": job.request_text,
        "jobType": job.job_type,
        "job_type": job.job_type,
        "status": job.status,
        "statusDisplay": job.get_status_display(),
        "status_display": job.get_status_display(),
        "steps": job.steps or [],
        "result": job.result or {},
        "resultSummary": job.result_summary,
        "result_summary": job.result_summary,
        "errorMessage": job.error_message,
        "error_message": job.error_message,
        "startedAt": job.started_at.isoformat() if job.started_at else None,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "completedAt": job.completed_at.isoformat() if job.completed_at else None,
        "completed_at": job.completed_at.isoformat() if job.completed_at else None,
        "createdAt": job.created_at.isoformat(),
        "created_at": job.created_at.isoformat(),
        "updatedAt": job.updated_at.isoformat(),
        "updated_at": job.updated_at.isoformat(),
    }
    if include_messages:
        messages = list(job.messages.all().order_by("created_at", "id"))
        data["messages"] = [_serialize_agent_message(m) for m in messages]
    return data


def _serialize_schedule(schedule: AgentSchedule) -> Dict[str, Any]:
    return {
        "id": schedule.id,
        "title": schedule.title,
        "prompt": schedule.prompt,
        "scheduleType": schedule.schedule_type,
        "schedule_type": schedule.schedule_type,
        "weekday": schedule.weekday,
        "weekdayLabel": describe_schedule(schedule).split(" ", 1)[1] if schedule.schedule_type == AgentSchedule.TYPE_WEEKLY else "",
        "timeOfDay": schedule.time_of_day.strftime("%H:%M"),
        "time_of_day": schedule.time_of_day.strftime("%H:%M"),
        "action": schedule.action,
        "isActive": schedule.is_active,
        "is_active": schedule.is_active,
        "isDefault": schedule.is_default,
        "is_default": schedule.is_default,
        "lastRunAt": schedule.last_run_at.isoformat() if schedule.last_run_at else None,
        "last_run_at": schedule.last_run_at.isoformat() if schedule.last_run_at else None,
        "repeatLabel": describe_schedule(schedule),
        "createdAt": schedule.created_at.isoformat(),
        "created_at": schedule.created_at.isoformat(),
        "updatedAt": schedule.updated_at.isoformat(),
        "updated_at": schedule.updated_at.isoformat(),
    }


ASSISTANT_REQUEST_STALE_SECONDS = 90


def _client_request_id(payload: Dict[str, Any]) -> str:
    """Lấy id thử lại do client tạo (camelCase hoặc snake_case); rỗng nếu không gửi."""
    raw = (
        payload.get("clientRequestId")
        or payload.get("client_request_id")
        or payload.get("requestId")
        or payload.get("request_id")
        or ""
    )
    return str(raw).strip()[:120]


def _claim_assistant_request(user, scope: str, request_id: str):
    """Giành quyền xử lý một client request id (không giữ transaction khi gọi AI).

    Trả về (log, state):
    - state=True: vừa giành được, được phép xử lý và lưu kết quả vào log.
    - state=False: đã có kết quả trước đó, trả lại đúng kết quả (replay).
    - state=None: một yêu cầu cùng id đang xử lý dở (chưa quá hạn), không tạo trùng.
    """
    from datetime import timedelta

    for _ in range(3):
        try:
            with transaction.atomic():
                log = AssistantRequestLog.objects.create(
                    user=user,
                    scope=scope,
                    request_id=request_id,
                    response={},
                )
            return log, True
        except IntegrityError:
            now = timezone.now()
            with transaction.atomic():
                existing = AssistantRequestLog.objects.select_for_update().filter(
                    user=user, scope=scope, request_id=request_id
                ).first()
                if existing is None:
                    continue
                if existing.response:
                    return existing, False
                if existing.created_at <= now - timedelta(seconds=ASSISTANT_REQUEST_STALE_SECONDS):
                    # Tiếp quản nguyên tử (đổi created_at làm token) thay vì xóa rồi tạo lại:
                    # tiến trình chậm cũ sẽ không ghi đè kết quả của lượt mới.
                    existing.created_at = now
                    existing.save(update_fields=["created_at"])
                    return existing, True
                return existing, None
    return None, None


def _assistant_chat_payload(
    user_message: Optional[AgentMessage],
    assistant_message: Optional[AgentMessage],
    rule: Optional[AgentRule],
    schedule: Optional[AgentSchedule],
    job: Optional[CoordinatorJob],
    conversation: Optional[AssistantConversation] = None,
    video_job: Optional[VideoJob] = None,
) -> Dict[str, Any]:
    if conversation is None and user_message is not None:
        conversation = user_message.conversation
    return {
        "userMessage": _serialize_agent_message(user_message) if user_message else None,
        "assistantMessage": _serialize_agent_message(assistant_message) if assistant_message else None,
        "reply": assistant_message.content if assistant_message else "",
        "rule": _serialize_rule(rule) if rule else None,
        "schedule": _serialize_schedule(schedule) if schedule else None,
        "job": _serialize_job(job, include_messages=True) if job else None,
        "videoJob": serialize_video_job_brief(video_job) if video_job else None,
        "conversation": _serialize_conversation(conversation) if conversation else None,
    }


def _assistant_response_from_refs(user, refs: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Dựng lại phản hồi cũ từ các id đã lưu (replay). None nếu thiếu bản ghi."""
    user_message = AgentMessage.objects.filter(pk=refs.get("userMessageId"), user=user).first()
    assistant_message = AgentMessage.objects.filter(
        pk=refs.get("assistantMessageId"), user=user
    ).first()
    if not user_message or not assistant_message:
        return None
    rule = None
    if refs.get("ruleId"):
        rule = AgentRule.objects.filter(pk=refs["ruleId"], user=user).first()
    schedule = None
    if refs.get("scheduleId"):
        schedule = AgentSchedule.objects.filter(pk=refs["scheduleId"], user=user).first()
    job = None
    if refs.get("jobId"):
        job = CoordinatorJob.objects.filter(pk=refs["jobId"], user=user).first()
    video_job = None
    if refs.get("videoJobId"):
        video_job = VideoJob.objects.filter(pk=refs["videoJobId"], created_by=user).first()
    return _assistant_chat_payload(
        user_message,
        assistant_message,
        rule,
        schedule,
        job,
        conversation=user_message.conversation,
        video_job=video_job,
    )


@api_view(["GET", "POST"])
@permission_classes([IsWorkspaceAuthenticated])
def assistant_messages(request):
    """Lịch sử chat của trợ lý theo người dùng / gửi tin nhắn mới."""
    if not _can_use_assistant(request):
        return _assistant_forbidden()
    if request.method == "GET":
        try:
            limit = min(max(int(request.query_params.get("limit") or 100), 1), 300)
        except (TypeError, ValueError):
            limit = 100
        conversation_id = request.query_params.get("conversationId") or request.query_params.get("conversation_id")
        qs_filter = {"user": request.user}
        if conversation_id:
            conversation = get_object_or_404(AssistantConversation, pk=conversation_id, user=request.user)
            qs_filter["conversation"] = conversation
        qs = list(
            AgentMessage.objects.filter(**qs_filter)
            .select_related("job", "conversation")
            .prefetch_related("attachments")
            .order_by("-created_at", "-id")[:limit]
        )
        qs.reverse()
        return Response([_serialize_agent_message(m) for m in qs])

    payload = request.data if isinstance(request.data, dict) else {}
    text = str(payload.get("message") or payload.get("text") or payload.get("content") or "").strip()
    try:
        attachments = _collect_message_attachments(request.user, payload)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    if not text and not attachments:
        return Response({"error": "Vui lòng nhập tin nhắn."}, status=status.HTTP_400_BAD_REQUEST)

    conversation = None
    raw_conversation_id = payload.get("conversationId") or payload.get("conversation_id")
    if raw_conversation_id not in (None, ""):
        conversation = AssistantConversation.objects.filter(
            pk=raw_conversation_id, user=request.user
        ).first() if str(raw_conversation_id).isdigit() else None
        if conversation is None:
            return Response(
                {"error": "Không tìm thấy cuộc trò chuyện này."},
                status=status.HTTP_404_NOT_FOUND,
            )
    else:
        conversation = (
            AssistantConversation.objects.filter(user=request.user)
            .order_by("-updated_at", "-id")
            .first()
        )
        if conversation is None:
            conversation = AssistantConversation.objects.create(user=request.user)

    client_request_id = _client_request_id(payload)
    request_log = None
    if client_request_id:
        request_log, claim_state = _claim_assistant_request(
            request.user, AssistantRequestLog.SCOPE_ASSISTANT, client_request_id
        )
        if claim_state is False:
            replayed = _assistant_response_from_refs(request.user, request_log.response or {})
            if replayed is not None:
                return Response(replayed, status=status.HTTP_201_CREATED)
            # Bản ghi cũ đã bị xóa: nhả khóa và xử lý lại như tin mới.
            AssistantRequestLog.objects.filter(pk=request_log.pk).delete()
            request_log, claim_state = _claim_assistant_request(
                request.user, AssistantRequestLog.SCOPE_ASSISTANT, client_request_id
            )
        if claim_state is None:
            return Response(
                {"error": "Tin nhắn này đang được xử lý, chị chờ một chút rồi bấm Thử lại nhé."},
                status=status.HTTP_409_CONFLICT,
            )

    try:
        result = handle_assistant_message(
            request.user,
            text,
            request_log=request_log,
            conversation=conversation,
            attachments=attachments,
        )
    except ValueError as exc:
        if request_log is not None:
            AssistantRequestLog.objects.filter(
                pk=request_log.pk, created_at=request_log.created_at
            ).delete()
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    except Exception as exc:
        if request_log is not None:
            AssistantRequestLog.objects.filter(
                pk=request_log.pk, created_at=request_log.created_at
            ).delete()
        logger.exception("Lỗi xử lý tin nhắn trợ lý truyền thông: %s", exc)
        return Response(
            {"error": "Không xử lý được tin nhắn lúc này, chị thử lại sau."},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
    if result is None:
        return Response(
            {"error": "Tin nhắn này đang được xử lý ở một lượt khác, chị chờ một chút rồi thử lại nhé."},
            status=status.HTTP_409_CONFLICT,
        )

    data = _assistant_chat_payload(
        result.get("userMessage"),
        result.get("assistantMessage"),
        result.get("rule"),
        result.get("schedule"),
        result.get("job"),
        conversation=conversation,
        video_job=result.get("videoJob"),
    )
    return Response(data, status=status.HTTP_201_CREATED)


@api_view(["GET", "POST"])
@permission_classes([IsWorkspaceAuthenticated])
def assistant_conversations(request):
    """Danh sách / tạo cuộc trò chuyện của trợ lý (theo người dùng)."""
    if not _can_use_assistant(request):
        return _assistant_forbidden()
    if request.method == "GET":
        conversations = list(
            AssistantConversation.objects.filter(user=request.user)
            .prefetch_related("messages__attachments")
            .order_by("-updated_at", "-id")[:200]
        )
        return Response([_serialize_conversation(c) for c in conversations])
    payload = request.data if isinstance(request.data, dict) else {}
    title = str(payload.get("title") or "").strip()[:200]
    conversation = AssistantConversation.objects.create(
        user=request.user,
        title=title or AssistantConversation.DEFAULT_TITLE,
        is_title_auto=not bool(title),
    )
    return Response(_serialize_conversation(conversation), status=status.HTTP_201_CREATED)


@api_view(["GET", "PUT", "PATCH", "DELETE"])
@permission_classes([IsWorkspaceAuthenticated])
def assistant_conversation_detail(request, pk: int):
    if not _can_use_assistant(request):
        return _assistant_forbidden()
    conversation = get_object_or_404(AssistantConversation, pk=pk, user=request.user)
    if request.method == "GET":
        return Response(_serialize_conversation(conversation))
    if request.method == "DELETE":
        conversation.delete()
        return Response({"success": True})
    payload = request.data if isinstance(request.data, dict) else {}
    if "title" in payload:
        title = str(payload.get("title") or "").strip()[:200]
        if not title:
            return Response({"error": "Tên cuộc trò chuyện không được để trống."}, status=status.HTTP_400_BAD_REQUEST)
        conversation.title = title
        conversation.is_title_auto = False
        conversation.save(update_fields=["title", "is_title_auto", "updated_at"])
    return Response(_serialize_conversation(conversation))


@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser])
@permission_classes([IsWorkspaceAuthenticated])
def assistant_attachment_upload(request):
    """Tải một tệp đính kèm lên kho tạm; gắn vào tin nhắn khi gửi kèm attachmentIds."""
    if not _can_use_assistant(request):
        return _assistant_forbidden()
    uploaded = request.FILES.get("file") or request.FILES.get("attachment")
    if uploaded is None:
        return Response({"error": "Chưa chọn tệp để tải lên."}, status=status.HTTP_400_BAD_REQUEST)
    if uploaded.size is not None and uploaded.size > MAX_ATTACHMENT_BYTES:
        return Response(
            {"error": "Tệp vượt quá dung lượng cho phép (tối đa 10MB)."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    raw_name = str(uploaded.name or "")
    ext = filename_extension(raw_name)
    if ext not in ALLOWED_ATTACHMENTS:
        return Response(
            {"error": "Loại tệp không được hỗ trợ. Chỉ nhận ảnh PNG/JPG/WEBP, PDF, DOCX, XLSX, CSV, TXT, MD."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    data = uploaded.read(MAX_ATTACHMENT_BYTES + 1)
    if len(data) > MAX_ATTACHMENT_BYTES:
        return Response(
            {"error": "Tệp vượt quá dung lượng cho phép (tối đa 10MB)."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        sniff_and_validate(data, ext)
    except AttachmentError as exc:
        return Response({"error": str(exc)}, status=exc.status_code)
    kind, mime_type = ALLOWED_ATTACHMENTS[ext]
    clean_name = sanitize_filename(raw_name)
    extracted_text, extraction_error = extract_attachment_text(data, ext)
    attachment = AssistantAttachment(
        user=request.user,
        original_name=clean_name,
        mime_type=mime_type,
        size=len(data),
        kind=kind,
        extracted_text=extracted_text,
        extraction_error=extraction_error,
    )
    attachment.file.save(f"upload.{ext}", ContentFile(data), save=False)
    attachment.save()
    return Response(_serialize_attachment(attachment), status=status.HTTP_201_CREATED)


@api_view(["GET"])
@permission_classes([IsWorkspaceAuthenticated])
def assistant_attachment_download(request, pk: int):
    """Tải tệp đính kèm: chỉ chủ tệp mới tải được."""
    if not _can_use_assistant(request):
        return _assistant_forbidden()
    attachment = get_object_or_404(AssistantAttachment, pk=pk, user=request.user)
    if not attachment.file or not attachment.file.name:
        return Response({"error": "Không tìm thấy tệp đính kèm."}, status=status.HTTP_404_NOT_FOUND)
    try:
        handle = attachment.file.open("rb")
    except FileNotFoundError:
        return Response({"error": "Tệp đính kèm không còn trên máy chủ."}, status=status.HTTP_404_NOT_FOUND)
    response = FileResponse(
        handle,
        content_type=attachment.mime_type or "application/octet-stream",
        as_attachment=True,
        filename=attachment.original_name or "tep-dinh-kem",
    )
    response["X-Content-Type-Options"] = "nosniff"
    return response


@api_view(["GET", "POST"])
@permission_classes([IsWorkspaceAuthenticated])
def assistant_rules(request):
    """Danh sách / thêm quy tắc ghi nhớ của agent."""
    if not _can_use_assistant(request):
        return _assistant_forbidden()
    if request.method == "GET":
        rules = AgentRule.objects.filter(user=request.user).order_by("-created_at", "-id")
        return Response([_serialize_rule(r) for r in rules])
    payload = request.data if isinstance(request.data, dict) else {}
    content = str(payload.get("content") or payload.get("text") or "").strip()
    if not content:
        return Response({"error": "Vui lòng nhập nội dung quy tắc/ghi nhớ."}, status=status.HTTP_400_BAD_REQUEST)
    rule, _created = create_or_get_rule(request.user, content[:1000], source=AgentRule.SOURCE_MANUAL)
    return Response(_serialize_rule(rule), status=status.HTTP_201_CREATED)


@api_view(["GET", "PUT", "PATCH", "DELETE"])
@permission_classes([IsWorkspaceAuthenticated])
def assistant_rule_detail(request, pk: int):
    if not _can_use_assistant(request):
        return _assistant_forbidden()
    rule = get_object_or_404(AgentRule, pk=pk, user=request.user)
    if request.method == "GET":
        return Response(_serialize_rule(rule))
    if request.method == "DELETE":
        rule.delete()
        return Response({"success": True})
    payload = request.data if isinstance(request.data, dict) else {}
    if "content" in payload or "text" in payload:
        content = str(payload.get("content") if "content" in payload else payload.get("text") or "").strip()
        if not content:
            return Response({"error": "Nội dung quy tắc không được để trống."}, status=status.HTTP_400_BAD_REQUEST)
        rule.content = content[:1000]
    if "isActive" in payload or "is_active" in payload:
        rule.is_active = _payload_bool(payload, "isActive", "is_active", default=rule.is_active)
    rule.save()
    return Response(_serialize_rule(rule))


@api_view(["GET"])
@permission_classes([IsWorkspaceAuthenticated])
def assistant_jobs(request):
    """Danh sách phiếu ẩn của người dùng (mới nhất trước)."""
    if not _can_use_assistant(request):
        return _assistant_forbidden()
    jobs = list(
        CoordinatorJob.objects.filter(user=request.user)
        .select_related("user")
        .order_by("-created_at", "-id")[:50]
    )
    return Response([_serialize_job(j) for j in jobs])


@api_view(["GET"])
@permission_classes([IsWorkspaceAuthenticated])
def assistant_job_detail(request, pk: int):
    if not _can_use_assistant(request):
        return _assistant_forbidden()
    job = get_object_or_404(CoordinatorJob, pk=pk, user=request.user)
    return Response(_serialize_job(job, include_messages=True))


@api_view(["GET", "POST"])
@permission_classes([IsWorkspaceAuthenticated])
def assistant_job_messages(request, pk: int):
    """Xem / gửi chỉ đạo trong một phiếu (hỏi lại hoặc ra lệnh thêm)."""
    if not _can_use_assistant(request):
        return _assistant_forbidden()
    job = get_object_or_404(CoordinatorJob, pk=pk, user=request.user)
    if request.method == "GET":
        messages = list(job.messages.all().order_by("created_at", "id"))
        return Response([_serialize_agent_message(m) for m in messages])
    payload = request.data if isinstance(request.data, dict) else {}
    text = str(payload.get("message") or payload.get("text") or payload.get("content") or "").strip()
    try:
        attachments = _collect_message_attachments(request.user, payload)
    except ValueError as exc:
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    if not text and not attachments:
        return Response({"error": "Vui lòng nhập nội dung chỉ đạo."}, status=status.HTTP_400_BAD_REQUEST)

    scope = f"job:{job.pk}"
    client_request_id = _client_request_id(payload)
    request_log = None
    if client_request_id:
        request_log, claim_state = _claim_assistant_request(request.user, scope, client_request_id)
        if claim_state is False:
            refs = request_log.response or {}
            ack = AgentMessage.objects.filter(
                pk=refs.get("ackId"), user=request.user, job=job
            ).first()
            if ack is not None:
                job.refresh_from_db()
                return Response(
                    {
                        "ack": _serialize_agent_message(ack),
                        "job": _serialize_job(job, include_messages=True),
                    },
                    status=status.HTTP_201_CREATED,
                )
            AssistantRequestLog.objects.filter(pk=request_log.pk).delete()
            request_log, claim_state = _claim_assistant_request(request.user, scope, client_request_id)
        if claim_state is None:
            return Response(
                {"error": "Chỉ đạo này đang được xử lý, chị chờ một chút rồi bấm Thử lại nhé."},
                status=status.HTTP_409_CONFLICT,
            )

    try:
        if request_log is not None:
            with transaction.atomic():
                locked = AssistantRequestLog.objects.select_for_update().filter(pk=request_log.pk).first()
                if (
                    locked is None
                    or locked.created_at != request_log.created_at
                    or locked.response
                ):
                    return Response(
                        {"error": "Chỉ đạo này đang được xử lý ở một lượt khác, chị chờ một chút rồi thử lại nhé."},
                        status=status.HTTP_409_CONFLICT,
                    )
                ack = add_message_to_job(request.user, job, text, attachments=attachments)
                job.refresh_from_db()
                locked.response = {"ackId": ack.pk, "jobId": job.pk}
                locked.save(update_fields=["response"])
        else:
            with transaction.atomic():
                ack = add_message_to_job(request.user, job, text, attachments=attachments)
            job.refresh_from_db()
    except ValueError as exc:
        if request_log is not None:
            AssistantRequestLog.objects.filter(
                pk=request_log.pk, created_at=request_log.created_at
            ).delete()
        return Response({"error": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
    except Exception:
        if request_log is not None:
            AssistantRequestLog.objects.filter(
                pk=request_log.pk, created_at=request_log.created_at
            ).delete()
        raise
    return Response(
        {
            "ack": _serialize_agent_message(ack),
            "job": _serialize_job(job, include_messages=True),
        },
        status=status.HTTP_201_CREATED,
    )


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def assistant_job_cancel(request, pk: int):
    if not _can_use_assistant(request):
        return _assistant_forbidden()
    job = get_object_or_404(CoordinatorJob, pk=pk, user=request.user)
    now = timezone.now()
    updated = CoordinatorJob.objects.filter(
        pk=job.pk,
        user=request.user,
        status__in=(CoordinatorJob.STATUS_QUEUED, CoordinatorJob.STATUS_RUNNING),
    ).update(
        status=CoordinatorJob.STATUS_CANCELLED,
        completed_at=now,
        result_summary="Phiếu đã hủy.",
        updated_at=now,
    )
    job.refresh_from_db()
    if not updated:
        return Response(
            {"error": "Chỉ hủy được phiếu đang chờ hoặc đang xử lý."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(_serialize_job(job, include_messages=True))


def _parse_schedule_time(value) -> Optional[timezone.datetime]:
    """Parse HH:MM (hoặc HH:MM:SS) to datetime.time; None nếu sai."""
    raw = str(value or "").strip()
    if not raw:
        return None
    from datetime import time as dt_time

    parts = raw.split(":")
    if len(parts) < 2:
        return None
    try:
        hour = int(parts[0])
        minute = int(parts[1])
        second = int(parts[2]) if len(parts) > 2 else 0
    except ValueError:
        return None
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 59):
        return None
    return dt_time(hour, minute, second)


@api_view(["GET", "POST"])
@permission_classes([IsWorkspaceAuthenticated])
def assistant_schedules(request):
    """Danh sách lịch định kỳ (kèm lịch mặc định nhắc sót bài 08:00) / thêm lịch."""
    if not _can_use_assistant(request):
        return _assistant_forbidden()
    if request.method == "GET":
        ensure_default_schedule(request.user)
        schedules = AgentSchedule.objects.filter(user=request.user, deleted_at__isnull=True).order_by("-is_default", "time_of_day", "id")
        return Response([_serialize_schedule(s) for s in schedules])

    payload = request.data if isinstance(request.data, dict) else {}
    text = str(payload.get("text") or payload.get("message") or "").strip()
    if text:
        parsed = parse_schedule_command(text)
        if not parsed:
            return Response(
                {"error": "Chưa hiểu câu đặt lịch. Ví dụ: '8h sáng thứ 2 nhắc tôi kế hoạch tuần'."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        schedule = create_schedule_from_text(request.user, text)
        return Response(_serialize_schedule(schedule), status=status.HTTP_201_CREATED)

    title = str(payload.get("title") or payload.get("prompt") or "").strip()
    if not title:
        return Response({"error": "Vui lòng nhập tên lịch nhắc."}, status=status.HTTP_400_BAD_REQUEST)
    schedule_type = str(payload.get("scheduleType") or payload.get("schedule_type") or AgentSchedule.TYPE_DAILY).strip()
    if schedule_type not in (AgentSchedule.TYPE_DAILY, AgentSchedule.TYPE_WEEKLY):
        return Response({"error": "Loại lịch không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)
    weekday = payload.get("weekday")
    if schedule_type == AgentSchedule.TYPE_WEEKLY:
        try:
            weekday = int(weekday)
        except (TypeError, ValueError):
            return Response({"error": "Lịch hằng tuần cần chọn thứ (0 = Thứ 2 ... 6 = Chủ nhật)."}, status=status.HTTP_400_BAD_REQUEST)
        if not (0 <= weekday <= 6):
            return Response({"error": "Thứ không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)
    else:
        weekday = None
    time_value = _parse_schedule_time(payload.get("timeOfDay") or payload.get("time_of_day") or "08:00")
    if time_value is None:
        return Response({"error": "Giờ không hợp lệ, dùng định dạng HH:MM."}, status=status.HTTP_400_BAD_REQUEST)
    action = str(payload.get("action") or AgentSchedule.ACTION_REMINDER).strip()
    if action not in (AgentSchedule.ACTION_REMINDER, AgentSchedule.ACTION_CHECK_POSTS):
        action = AgentSchedule.ACTION_REMINDER
    schedule = AgentSchedule.objects.create(
        user=request.user,
        title=title[:255],
        prompt=str(payload.get("prompt") or title)[:1000],
        schedule_type=schedule_type,
        weekday=weekday,
        time_of_day=time_value,
        action=action,
        is_active=_payload_bool(payload, "isActive", "is_active", default=True),
        is_default=False,
    )
    return Response(_serialize_schedule(schedule), status=status.HTTP_201_CREATED)


@api_view(["GET", "PUT", "PATCH", "DELETE"])
@permission_classes([IsWorkspaceAuthenticated])
def assistant_schedule_detail(request, pk: int):
    if not _can_use_assistant(request):
        return _assistant_forbidden()
    schedule = get_object_or_404(AgentSchedule, pk=pk, user=request.user, deleted_at__isnull=True)
    if request.method == "GET":
        return Response(_serialize_schedule(schedule))
    if request.method == "DELETE":
        schedule.deleted_at = timezone.now()
        schedule.is_active = False
        schedule.save(update_fields=["deleted_at", "is_active", "updated_at"])
        return Response({"success": True})
    payload = request.data if isinstance(request.data, dict) else {}
    if "title" in payload:
        title = str(payload.get("title") or "").strip()
        if not title:
            return Response({"error": "Tên lịch không được để trống."}, status=status.HTTP_400_BAD_REQUEST)
        schedule.title = title[:255]
    if "prompt" in payload:
        schedule.prompt = str(payload.get("prompt") or "")[:1000]
    if "scheduleType" in payload or "schedule_type" in payload:
        schedule_type = str(payload.get("scheduleType") or payload.get("schedule_type") or "").strip()
        if schedule_type not in (AgentSchedule.TYPE_DAILY, AgentSchedule.TYPE_WEEKLY):
            return Response({"error": "Loại lịch không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)
        schedule.schedule_type = schedule_type
        if schedule_type == AgentSchedule.TYPE_DAILY:
            schedule.weekday = None
    if "weekday" in payload:
        raw_weekday = payload.get("weekday")
        if raw_weekday in (None, ""):
            schedule.weekday = None
        else:
            try:
                weekday = int(raw_weekday)
            except (TypeError, ValueError):
                return Response({"error": "Thứ không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)
            if not (0 <= weekday <= 6):
                return Response({"error": "Thứ không hợp lệ."}, status=status.HTTP_400_BAD_REQUEST)
            schedule.weekday = weekday
    if "timeOfDay" in payload or "time_of_day" in payload:
        time_value = _parse_schedule_time(payload.get("timeOfDay") if "timeOfDay" in payload else payload.get("time_of_day"))
        if time_value is None:
            return Response({"error": "Giờ không hợp lệ, dùng định dạng HH:MM."}, status=status.HTTP_400_BAD_REQUEST)
        schedule.time_of_day = time_value
    if "action" in payload:
        action = str(payload.get("action") or "").strip()
        if action in (AgentSchedule.ACTION_REMINDER, AgentSchedule.ACTION_CHECK_POSTS):
            schedule.action = action
    if "isActive" in payload or "is_active" in payload:
        schedule.is_active = _payload_bool(payload, "isActive", "is_active", default=schedule.is_active)
    if schedule.schedule_type == AgentSchedule.TYPE_WEEKLY and schedule.weekday is None:
        schedule.weekday = 0
    schedule.save()
    return Response(_serialize_schedule(schedule))
