"""Database models for the Publishing module (Đăng bài truyền thông đa kênh).

Includes:
- PublishChannel: Kênh xuất bản (Fanpage, Webhook, WordPress, Nhóm FB, Nhóm Zalo...)
- PostPlan: Kế hoạch bài đăng (Nội dung gốc, trạng thái duyệt, lịch đăng chung)
- PostVariant: Biến thể bài viết theo từng kênh (Nội dung riêng, giờ đăng riêng, kết quả)
- PublishAiJob: Hàng đợi AI sinh biến thể bài đăng theo từng kênh
"""

from __future__ import annotations

import uuid
from datetime import time
from typing import Any, Dict, Optional

from django.db import models
from django.utils import timezone

from authentication.models import UserProfile
from news_posts.models import NewsPost
from .security import decrypt_config, encrypt_config, mask_config_for_display


class PublishChannel(models.Model):
    """Kênh đăng bài truyền thông do người dùng tự khai báo hoặc quản trị viên chia sẻ."""

    KIND_WEB_WEBHOOK = "web_webhook"
    KIND_WEB_WORDPRESS = "web_wordpress"
    KIND_FACEBOOK_PAGE = "facebook_page"
    KIND_MANUAL_FB_GROUP = "manual_facebook_group"
    KIND_MANUAL_ZALO_GROUP = "manual_zalo_group"
    KIND_ZALO_PERSONAL_GROUP = "zalo_personal_group"
    KIND_MANUAL_OTHER = "manual_other"
    KIND_ZALO_OA = "zalo_oa"
    KIND_EMAIL_NEWSLETTER = "email_newsletter"

    KIND_CHOICES = [
        (KIND_WEB_WEBHOOK, "Web (Webhook JSON)"),
        (KIND_WEB_WORDPRESS, "WordPress REST API"),
        (KIND_FACEBOOK_PAGE, "Fanpage Facebook (API chính thức)"),
        (KIND_MANUAL_FB_GROUP, "Nhóm Facebook (Nhắc thủ công)"),
        (KIND_MANUAL_ZALO_GROUP, "Nhóm Zalo cá nhân (Nhắc thủ công)"),
        (KIND_ZALO_PERSONAL_GROUP, "Nhóm Zalo cá nhân (Tự động VPS)"),
        (KIND_MANUAL_OTHER, "Kênh thủ công khác"),
        (KIND_ZALO_OA, "Zalo Official Account (Adapter mở rộng)"),
        (KIND_EMAIL_NEWSLETTER, "Email Newsletter (Bản tin Email / Gmail)"),
    ]

    owner = models.ForeignKey(
        UserProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="publish_channels",
        help_text="Người tạo kênh; nếu là kênh dùng chung thì có thể dùng bởi toàn bộ nhân viên.",
    )
    is_shared = models.BooleanField(
        default=False,
        db_index=True,
        help_text="Kênh dùng chung toàn hệ thống do Quản trị viên/Quản lý tạo.",
    )
    name = models.CharField(max_length=255)
    kind = models.CharField(max_length=50, choices=KIND_CHOICES, db_index=True)
    link_url = models.CharField(
        max_length=1000,
        blank=True,
        default="",
        help_text="Link tới Fanpage/Nhóm để chị mở nhanh khi đăng thủ công.",
    )
    target_per_week = models.PositiveIntegerField(
        default=3,
        help_text="Số bài mong muốn mỗi tuần cho page/group này (0 = không đặt chỉ tiêu).",
    )
    content_brief = models.TextField(
        blank=True,
        default="",
        help_text="Mô tả nội dung/định hướng riêng của từng nơi đăng.",
    )
    last_posted_at = models.DateTimeField(
        null=True,
        blank=True,
        help_text="Lần đăng gần nhất được ghi nhận trên Workspace.",
    )
    encrypted_config = models.TextField(blank=True, default="")
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_shared", "name", "-created_at"]
        indexes = [
            models.Index(fields=["kind", "is_active"], name="pub_chan_kind_active"),
            models.Index(fields=["owner", "is_active"], name="pub_chan_owner_active"),
        ]

    def __str__(self) -> str:
        prefix = "[Chung] " if self.is_shared else ""
        return f"{prefix}{self.name} ({self.get_kind_display()})"

    def get_config(self) -> Dict[str, Any]:
        """Giải mã cấu hình bảo mật từ cơ sở dữ liệu."""
        return decrypt_config(self.encrypted_config)

    def set_config(self, config: Dict[str, Any]) -> None:
        """Mã hóa cấu hình an toàn bằng Fernet trước khi lưu."""
        self.encrypted_config = encrypt_config(config)

    def get_masked_config(self) -> Dict[str, Any]:
        """Trả về cấu hình đã che dấu token/mật khẩu an toàn cho API."""
        raw_cfg = self.get_config()
        return mask_config_for_display(raw_cfg, self.kind)


class PostPlan(models.Model):
    """Kế hoạch bài đăng truyền thông tổng thể, quản lý vòng đời duyệt và phát hành."""

    STATUS_DRAFT = "draft"
    STATUS_PENDING_APPROVAL = "pending_approval"
    STATUS_APPROVED = "approved"
    STATUS_SCHEDULED = "scheduled"
    STATUS_PUBLISHED = "published"
    STATUS_PARTIAL = "partial"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"

    STATUS_CHOICES = [
        (STATUS_DRAFT, "Bản nháp"),
        (STATUS_PENDING_APPROVAL, "Chờ duyệt"),
        (STATUS_APPROVED, "Đã duyệt"),
        (STATUS_SCHEDULED, "Đã lên lịch"),
        (STATUS_PUBLISHED, "Đã đăng"),
        (STATUS_PARTIAL, "Đăng một phần"),
        (STATUS_FAILED, "Thất bại"),
        (STATUS_CANCELLED, "Đã hủy"),
    ]

    DRAFT_TYPE_GENERAL = ""
    DRAFT_TYPE_REEL = "reel"
    DRAFT_TYPE_CAPTION = "caption"
    DRAFT_TYPE_ONE_LESSON = "one_lesson_a_day"
    DRAFT_TYPE_VIDEO_SCRIPT = "video_script"
    DRAFT_TYPE_WEEKLY_PLAN = "weekly_plan"

    DRAFT_TYPE_CHOICES = [
        (DRAFT_TYPE_GENERAL, "Bài thường"),
        (DRAFT_TYPE_REEL, "Reel 20-30s + caption"),
        (DRAFT_TYPE_CAPTION, "Caption"),
        (DRAFT_TYPE_ONE_LESSON, "One Lesson a Day"),
        (DRAFT_TYPE_VIDEO_SCRIPT, "Kịch bản video ngắn"),
        (DRAFT_TYPE_WEEKLY_PLAN, "Kế hoạch nội dung tuần"),
    ]

    title = models.CharField(max_length=255)
    base_content = models.TextField(
        blank=True,
        default="",
        help_text="Nội dung gốc hoặc ý chính ban đầu.",
    )
    draft_type = models.CharField(
        max_length=30,
        choices=DRAFT_TYPE_CHOICES,
        default=DRAFT_TYPE_GENERAL,
        blank=True,
        help_text="Loại bản nháp do agent truyền thông soạn (GĐ1).",
    )
    reel_script = models.TextField(
        blank=True,
        default="",
        help_text="Lời thoại/kịch bản reel do agent soạn (GĐ1).",
    )
    news_post = models.ForeignKey(
        NewsPost,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="post_plans",
        help_text="Liên kết tùy chọn tới bài viết đã soạn thảo trong NewsPost.",
    )
    creator = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="post_plans",
    )
    approved_by = models.ForeignKey(
        UserProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="approved_post_plans",
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
        db_index=True,
    )
    scheduled_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text="Thời gian dự kiến đăng bài (giờ ICT).",
    )
    meta_notes = models.TextField(blank=True, default="")
    quality_check = models.JSONField(
        blank=True,
        default=dict,
        help_text="Kết quả tự chấm checklist tiêu chí chất lượng (GĐ1).",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["status", "scheduled_at"], name="post_plan_status_sched"),
            models.Index(fields=["creator", "status"], name="post_plan_creator_status"),
        ]

    def __str__(self) -> str:
        return f"PostPlan #{self.pk} · {self.title} [{self.get_status_display()}]"

    def invalidate_approval_if_modified(self) -> bool:
        """Nếu bài đã được duyệt mà nội dung thay đổi, thu hồi phê duyệt để đảm bảo an toàn."""
        if self.status in [self.STATUS_APPROVED, self.STATUS_SCHEDULED]:
            self.status = self.STATUS_PENDING_APPROVAL
            self.approved_by = None
            self.approved_at = None
            return True
        return False


class PostVariant(models.Model):
    """Biến thể bài đăng cho một kênh cụ thể (được cá nhân hóa văn phong/độ dài)."""

    STATUS_DRAFT = "draft"
    STATUS_PENDING_APPROVAL = "pending_approval"
    STATUS_APPROVED = "approved"
    STATUS_SCHEDULED = "scheduled"
    STATUS_PUBLISHING = "publishing"
    STATUS_PUBLISHED = "published"
    STATUS_AWAITING_MANUAL = "awaiting_manual"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"

    STATUS_CHOICES = [
        (STATUS_DRAFT, "Bản nháp"),
        (STATUS_PENDING_APPROVAL, "Chờ duyệt"),
        (STATUS_APPROVED, "Đã duyệt"),
        (STATUS_SCHEDULED, "Đã lên lịch"),
        (STATUS_PUBLISHING, "Đang gửi"),
        (STATUS_PUBLISHED, "Đã đăng"),
        (STATUS_AWAITING_MANUAL, "Chờ đăng thủ công"),
        (STATUS_FAILED, "Thất bại"),
        (STATUS_CANCELLED, "Đã hủy"),
    ]

    plan = models.ForeignKey(
        PostPlan,
        on_delete=models.CASCADE,
        related_name="variants",
    )
    channel = models.ForeignKey(
        PublishChannel,
        on_delete=models.CASCADE,
        related_name="variants",
    )
    title = models.CharField(max_length=255, blank=True, default="")
    content = models.TextField(blank=True, default="")
    link_url = models.CharField(max_length=1000, blank=True, default="")
    scheduled_at = models.DateTimeField(
        null=True,
        blank=True,
        db_index=True,
        help_text="Thời gian đăng riêng của kênh (nếu để trống sẽ dùng scheduled_at của plan).",
    )
    status = models.CharField(
        max_length=30,
        choices=STATUS_CHOICES,
        default=STATUS_DRAFT,
        db_index=True,
    )
    external_post_id = models.CharField(max_length=255, blank=True, default="")
    external_post_url = models.CharField(max_length=1000, blank=True, default="")
    error_message = models.TextField(blank=True, default="")
    retry_count = models.IntegerField(default=0)
    published_at = models.DateTimeField(null=True, blank=True)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["id"]
        constraints = [
            models.UniqueConstraint(fields=["plan", "channel"], name="unique_plan_channel_variant")
        ]
        indexes = [
            models.Index(fields=["status", "scheduled_at"], name="variant_status_sched"),
            models.Index(fields=["channel", "status"], name="variant_channel_status"),
        ]

    def __str__(self) -> str:
        return f"Variant #{self.pk} · Plan #{self.plan_id} -> {self.channel.name} [{self.status}]"

    def effective_scheduled_at(self) -> Optional[timezone.datetime]:
        """Lấy mốc thời gian đăng bài hiệu lực (ưu tiên lịch riêng của variant, sau đó tới plan)."""
        return self.scheduled_at or self.plan.scheduled_at


class PublishAiJob(models.Model):
    """Hàng đợi xử lý tác vụ AI tạo biến thể bài đăng theo từng kênh."""

    STATUS_QUEUED = "queued"
    STATUS_RUNNING = "running"
    STATUS_DONE = "done"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"

    STATUS_CHOICES = [
        (STATUS_QUEUED, "Đang chờ"),
        (STATUS_RUNNING, "Đang xử lý"),
        (STATUS_DONE, "Hoàn thành"),
        (STATUS_FAILED, "Thất bại"),
        (STATUS_CANCELLED, "Đã hủy"),
    ]

    plan = models.ForeignKey(PostPlan, on_delete=models.CASCADE, related_name="ai_jobs")
    user = models.ForeignKey(UserProfile, on_delete=models.CASCADE, related_name="publish_ai_jobs")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_QUEUED, db_index=True)
    channel_ids = models.JSONField(default=list, blank=True)
    result = models.JSONField(default=dict, blank=True)
    error_message = models.TextField(blank=True, default="")
    duration_seconds = models.FloatField(blank=True, null=True)
    started_at = models.DateTimeField(blank=True, null=True)
    completed_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["status", "created_at"], name="pub_job_status_created"),
            models.Index(fields=["user", "status"], name="pub_job_user_status"),
        ]

    def __str__(self) -> str:
        return f"PublishAiJob #{self.pk} · Plan #{self.plan_id} · {self.status}"


class TechTopicSuggestion(models.Model):
    """Gợi ý chủ đề/bài nghiên cứu công nghệ thu thập tự động từ arXiv, HackerNews, HuggingFace..."""

    SOURCE_ARXIV = "arxiv"
    SOURCE_HACKERNEWS = "hackernews"
    SOURCE_HUGGINGFACE = "huggingface"
    SOURCE_TECHNEWS = "technews"

    SOURCE_CHOICES = [
        (SOURCE_ARXIV, "arXiv AI/ML"),
        (SOURCE_HACKERNEWS, "Hacker News"),
        (SOURCE_HUGGINGFACE, "Hugging Face Daily Papers"),
        (SOURCE_TECHNEWS, "Tech News / RSS"),
    ]

    CATEGORY_AI_ML = "ai_ml"
    CATEGORY_AGENTIC = "agentic"
    CATEGORY_EDTECH = "edtech"
    CATEGORY_GENERAL_TECH = "general_tech"

    CATEGORY_CHOICES = [
        (CATEGORY_AI_ML, "Trí tuệ nhân tạo & Mô hình ngôn ngữ"),
        (CATEGORY_AGENTIC, "Hệ thống Agent & Tự động hóa"),
        (CATEGORY_EDTECH, "AI trong Khảo thí & Giáo dục"),
        (CATEGORY_GENERAL_TECH, "Xu hướng công nghệ chung"),
    ]

    title = models.CharField(max_length=500)
    source = models.CharField(max_length=64, choices=SOURCE_CHOICES, default=SOURCE_ARXIV, db_index=True)
    source_url = models.URLField(max_length=1000)
    external_id = models.CharField(max_length=255, blank=True, default="", db_index=True)
    author = models.CharField(max_length=255, blank=True, default="")
    published_date = models.DateTimeField(null=True, blank=True)
    raw_summary = models.TextField(blank=True, default="")
    category = models.CharField(max_length=64, choices=CATEGORY_CHOICES, default=CATEGORY_AI_ML, db_index=True)
    key_takeaways = models.JSONField(default=list, blank=True)
    suggested_angle = models.TextField(blank=True, default="")
    target_audience = models.CharField(max_length=255, blank=True, default="Kỹ sư công nghệ, nhà quản trị và cộng đồng AI")
    is_converted_to_plan = models.BooleanField(default=False, db_index=True)
    created_plan = models.ForeignKey(
        PostPlan,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="origin_tech_topics",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-published_date", "-created_at"]
        indexes = [
            models.Index(fields=["source", "is_converted_to_plan"], name="tech_topic_src_conv"),
            models.Index(fields=["category", "created_at"], name="tech_topic_cat_created"),
        ]

    def __str__(self) -> str:
        return f"[{self.get_source_display()}] {self.title[:80]}"



class VoiceNote(models.Model):
    """Ghi chú giọng văn / chỉnh sửa của người duyệt, dùng lại trong các lần soạn sau."""

    KIND_NOTE = "note"
    KIND_EDIT = "edit"
    KIND_CHOICES = [
        (KIND_NOTE, "Ghi chú giọng văn"),
        (KIND_EDIT, "Sửa bản nháp"),
    ]

    channel = models.ForeignKey(
        PublishChannel,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="voice_notes",
    )
    created_by = models.ForeignKey(
        UserProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="publishing_voice_notes",
    )
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default=KIND_NOTE, db_index=True)
    content = models.TextField(blank=True, default="", help_text="Nội dung ghi chú (với kind=note).")
    original_text = models.TextField(blank=True, default="")
    edited_text = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["channel", "created_at"], name="pub_voice_channel_created"),
        ]

    def __str__(self) -> str:
        return f"VoiceNote #{self.pk} · {self.kind} · channel={self.channel_id}"

    def prompt_line(self) -> str:
        if self.kind == self.KIND_EDIT:
            before = (self.original_text or "").strip()
            after = (self.edited_text or "").strip()
            if before or after:
                return f"Người duyệt đã sửa bản nháp:\n- Trước: {before}\n- Sau: {after}"
        return (self.content or "").strip()


class SocialInboxItem(models.Model):
    """Bình luận/tin nhắn chị dán vào để agent tóm tắt và gắn cờ (không tự trả lời)."""

    FLAG_NEEDS_ACTION = "needs_action"
    FLAG_PRAISE = "praise"
    FLAG_COMPLAINT = "complaint"
    VALID_FLAGS = (FLAG_NEEDS_ACTION, FLAG_PRAISE, FLAG_COMPLAINT)
    FLAG_LABELS = {
        FLAG_NEEDS_ACTION: "Cần xử lý",
        FLAG_PRAISE: "Khen",
        FLAG_COMPLAINT: "Khiếu nại",
    }

    STATUS_OPEN = "open"
    STATUS_HANDLED = "handled"
    STATUS_CHOICES = [
        (STATUS_OPEN, "Chờ chị xem"),
        (STATUS_HANDLED, "Đã xem"),
    ]

    channel = models.ForeignKey(
        PublishChannel,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="inbox_items",
    )
    raw_text = models.TextField(help_text="Nội dung bình luận/tin nhắn hoặc số liệu chị dán vào.")
    summary = models.TextField(blank=True, default="")
    flags = models.JSONField(default=list, blank=True)
    analysis_error = models.TextField(blank=True, default="")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_OPEN, db_index=True)
    created_by = models.ForeignKey(
        UserProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="publishing_inbox_items",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    handled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["status", "created_at"], name="pub_inbox_status_created"),
        ]

    def __str__(self) -> str:
        return f"SocialInboxItem #{self.pk} · {self.status}"


class AgentRule(models.Model):
    """Quy tắc / ghi nhớ của trợ lý truyền thông, dạy qua chat hoặc sửa tay."""

    SOURCE_CHAT = "chat"
    SOURCE_MANUAL = "manual"
    SOURCE_CHOICES = [
        (SOURCE_CHAT, "Dạy qua chat"),
        (SOURCE_MANUAL, "Tự nhập"),
    ]

    user = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="publishing_agent_rules",
    )
    content = models.TextField(help_text="Nội dung quy tắc/ghi nhớ áp dụng khi soạn bài.")
    source = models.CharField(max_length=20, choices=SOURCE_CHOICES, default=SOURCE_MANUAL)
    is_active = models.BooleanField(default=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["user", "is_active"], name="pub_rule_user_active"),
        ]

    def __str__(self) -> str:
        return f"AgentRule #{self.pk} · {self.user_id} · {self.content[:60]}"


class AssistantConversation(models.Model):
    """Một cuộc trò chuyện của Trợ lý truyền thông, lưu riêng theo người dùng."""

    TITLE_MAX_LENGTH = 160
    DEFAULT_TITLE = "Cuộc trò chuyện mới"

    user = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="publishing_assistant_conversations",
    )
    title = models.CharField(max_length=200, default=DEFAULT_TITLE)
    is_title_auto = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        ordering = ["-updated_at", "-id"]
        indexes = [
            models.Index(fields=["user", "updated_at"], name="pub_conv_user_updated"),
        ]

    def __str__(self) -> str:
        return f"AssistantConversation #{self.pk} · {self.user_id} · {self.title[:50]}"


def assistant_attachment_upload_to(instance, filename: str) -> str:
    return f"assistant-attachments/{timezone.now():%Y/%m}/{uuid.uuid4().hex}-{filename}"


class AgentMessage(models.Model):
    """Lịch sử hội thoại giữa người dùng và trợ lý chính (theo từng người dùng)."""

    ROLE_USER = "user"
    ROLE_ASSISTANT = "assistant"
    ROLE_CHOICES = [
        (ROLE_USER, "Người dùng"),
        (ROLE_ASSISTANT, "Trợ lý"),
    ]

    KIND_CHAT = "chat"
    KIND_JOB = "job"
    KIND_JOB_UPDATE = "job_update"
    KIND_RULE = "rule"
    KIND_SCHEDULE = "schedule"
    KIND_SYSTEM = "system"
    KIND_CHOICES = [
        (KIND_CHAT, "Trò chuyện"),
        (KIND_JOB, "Việc nền"),
        (KIND_JOB_UPDATE, "Cập nhật phiếu"),
        (KIND_RULE, "Quy tắc"),
        (KIND_SCHEDULE, "Lịch định kỳ"),
        (KIND_SYSTEM, "Hệ thống"),
    ]

    user = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="publishing_agent_messages",
    )
    role = models.CharField(max_length=20, choices=ROLE_CHOICES, default=ROLE_USER)
    content = models.TextField()
    kind = models.CharField(max_length=20, choices=KIND_CHOICES, default=KIND_CHAT)
    conversation = models.ForeignKey(
        AssistantConversation,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="messages",
    )
    job = models.ForeignKey(
        "CoordinatorJob",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="messages",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["user", "created_at"], name="pub_msg_user_created"),
        ]

    def __str__(self) -> str:
        return f"AgentMessage #{self.pk} · {self.user_id} · {self.role}"


class AssistantAttachment(models.Model):
    """Tệp đính kèm trong chat Trợ lý truyền thông (lưu ngoài git trong MEDIA_ROOT)."""

    KIND_IMAGE = "image"
    KIND_PDF = "pdf"
    KIND_DOCX = "docx"
    KIND_XLSX = "xlsx"
    KIND_CSV = "csv"
    KIND_TXT = "txt"
    KIND_MD = "md"

    user = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="publishing_assistant_attachments",
    )
    message = models.ForeignKey(
        AgentMessage,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="attachments",
    )
    file = models.FileField(upload_to=assistant_attachment_upload_to, max_length=500)
    original_name = models.CharField(max_length=255)
    mime_type = models.CharField(max_length=120)
    size = models.PositiveIntegerField(default=0)
    kind = models.CharField(max_length=20, default="")
    extracted_text = models.TextField(blank=True, default="")
    extraction_error = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [
            models.Index(fields=["user", "created_at"], name="pub_attach_user_created"),
        ]

    def __str__(self) -> str:
        return f"AssistantAttachment #{self.pk} · {self.original_name}"

    @property
    def is_image(self) -> bool:
        return self.kind == self.KIND_IMAGE


class AssistantRequestLog(models.Model):
    """Khóa idempotency theo client request id cho tin nhắn trợ lý.

    Khi mạng mất phản hồi mà server đã xử lý xong, client bấm "Thử lại" với cùng
    `clientRequestId`: server trả lại đúng kết quả cũ, không tạo trùng phiếu/lịch/tin nhắn.
    """

    SCOPE_ASSISTANT = "assistant"

    user = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="publishing_agent_request_logs",
    )
    scope = models.CharField(max_length=60)
    request_id = models.CharField(max_length=120)
    response = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "scope", "request_id"],
                name="pub_agent_req_unique",
            ),
        ]

    def __str__(self) -> str:
        return f"AssistantRequestLog {self.scope}/{self.request_id}"


class CoordinatorJob(models.Model):
    """Phiếu ẩn giao agent nền xử lý việc nhiều bước; người dùng theo dõi trong danh sách phiếu."""

    STATUS_QUEUED = "queued"
    STATUS_RUNNING = "running"
    STATUS_DONE = "done"
    STATUS_FAILED = "failed"
    STATUS_CANCELLED = "cancelled"
    STATUS_CHOICES = [
        (STATUS_QUEUED, "Đang chờ"),
        (STATUS_RUNNING, "Đang xử lý"),
        (STATUS_DONE, "Hoàn thành"),
        (STATUS_FAILED, "Thất bại"),
        (STATUS_CANCELLED, "Đã hủy"),
    ]

    TYPE_WEEKLY_DRAFTS = "weekly_drafts"
    TYPE_INBOX_ANALYSIS = "inbox_analysis"
    TYPE_CHOICES = [
        (TYPE_WEEKLY_DRAFTS, "Soạn nháp cả tuần"),
        (TYPE_INBOX_ANALYSIS, "Phân tích bình luận/tin nhắn"),
    ]

    user = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="publishing_coordinator_jobs",
    )
    title = models.CharField(max_length=255)
    request_text = models.TextField(blank=True, default="")
    job_type = models.CharField(max_length=40, choices=TYPE_CHOICES, default=TYPE_WEEKLY_DRAFTS)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_QUEUED, db_index=True)
    steps = models.JSONField(default=list, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    result = models.JSONField(default=dict, blank=True)
    result_summary = models.TextField(blank=True, default="")
    error_message = models.TextField(blank=True, default="")
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["user", "status"], name="pub_job_user_status2"),
            models.Index(fields=["status", "created_at"], name="pub_job_status_created2"),
        ]

    def __str__(self) -> str:
        return f"CoordinatorJob #{self.pk} · {self.job_type} · {self.status}"


class AgentSchedule(models.Model):
    """Lịch định kỳ do trợ lý đặt từ chat hoặc lịch mặc định nhắc sót bài."""

    TYPE_DAILY = "daily"
    TYPE_WEEKLY = "weekly"
    TYPE_CHOICES = [
        (TYPE_DAILY, "Hằng ngày"),
        (TYPE_WEEKLY, "Hằng tuần"),
    ]

    ACTION_REMINDER = "reminder"
    ACTION_CHECK_POSTS = "check_missed_posts"
    ACTION_CHOICES = [
        (ACTION_REMINDER, "Nhắc việc"),
        (ACTION_CHECK_POSTS, "Kiểm tra sót bài"),
    ]

    user = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="publishing_agent_schedules",
    )
    title = models.CharField(max_length=255)
    prompt = models.TextField(blank=True, default="")
    schedule_type = models.CharField(max_length=20, choices=TYPE_CHOICES, default=TYPE_DAILY)
    weekday = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        help_text="0 = Thứ 2 ... 6 = Chủ nhật; chỉ dùng cho lịch hằng tuần.",
    )
    time_of_day = models.TimeField(default=time(8, 0), help_text="Giờ chạy theo múi giờ Việt Nam.")
    action = models.CharField(max_length=30, choices=ACTION_CHOICES, default=ACTION_REMINDER)
    is_active = models.BooleanField(default=True, db_index=True)
    is_default = models.BooleanField(default=False)
    last_run_at = models.DateTimeField(null=True, blank=True)
    deleted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-is_default", "time_of_day", "id"]
        indexes = [
            models.Index(fields=["user", "is_active"], name="pub_sched_user_active"),
        ]

    def __str__(self) -> str:
        return f"AgentSchedule #{self.pk} · {self.title} · {self.time_of_day}"


from django.db.models.signals import post_delete as _post_delete
from django.dispatch import receiver as _receiver


@_receiver(_post_delete, sender=AssistantAttachment)
def _delete_assistant_attachment_file(sender, instance, **kwargs):
    if instance.file and instance.file.name:
        try:
            instance.file.delete(save=False)
        except Exception:
            pass
