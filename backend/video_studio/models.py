"""Model cho hàng chờ dựng video.

Người dùng chỉ thấy sản phẩm đầu ra (MP4); kịch bản JSON được lưu kín trong DB
và không trả ra API.
"""

from __future__ import annotations

from django.db import models

from authentication.models import UserProfile


class VideoJob(models.Model):
    """Một phiếu dựng video trong hàng chờ."""

    STATUS_QUEUED = "queued"
    STATUS_RENDERING = "rendering"
    STATUS_DONE = "done"
    STATUS_FAILED = "failed"
    STATUS_APPROVED = "approved"
    STATUS_REJECTED = "rejected"

    STATUS_CHOICES = [
        (STATUS_QUEUED, "Đang chờ dựng"),
        (STATUS_RENDERING, "Đang dựng"),
        (STATUS_DONE, "Đã dựng xong"),
        (STATUS_FAILED, "Dựng lỗi"),
        (STATUS_APPROVED, "Đã duyệt"),
        (STATUS_REJECTED, "Từ chối"),
    ]

    SOURCE_ASSISTANT = "assistant"
    SOURCE_MANUAL = "manual"

    SOURCE_CHOICES = [
        (SOURCE_ASSISTANT, "Chat trợ lý"),
        (SOURCE_MANUAL, "Tạo tay"),
    ]

    title = models.CharField(max_length=255)
    created_by = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="video_jobs",
    )
    source = models.CharField(
        max_length=20,
        choices=SOURCE_CHOICES,
        default=SOURCE_MANUAL,
        db_index=True,
    )
    script = models.JSONField(
        default=dict,
        help_text="Kịch bản video (ẩn với người dùng, không trả ra API).",
    )
    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default=STATUS_QUEUED,
        db_index=True,
    )
    progress = models.PositiveSmallIntegerField(default=0)
    output_path = models.CharField(
        max_length=500,
        blank=True,
        default="",
        help_text="Đường dẫn MP4 tương đối trong thư mục lưu video.",
    )
    error_message = models.TextField(blank=True, default="")
    reviewed_by = models.ForeignKey(
        UserProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reviewed_video_jobs",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["status", "created_at"], name="video_job_status_created"),
            models.Index(fields=["created_by", "created_at"], name="video_job_creator_created"),
        ]

    def __str__(self) -> str:
        return f"VideoJob #{self.pk} · {self.title[:60]} [{self.status}]"


class VideoScriptDraft(models.Model):
    """Kịch bản video đang chờ người dùng đồng ý trong tab Trợ lý (chưa phải phiếu)."""

    user = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name="video_script_drafts",
    )
    conversation_id = models.IntegerField(null=True, blank=True, db_index=True)
    title = models.CharField(max_length=255)
    script = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at", "-id"]
        indexes = [
            models.Index(fields=["user", "conversation_id"], name="video_draft_user_conv"),
        ]

    def __str__(self) -> str:
        return f"VideoScriptDraft #{self.pk} · {self.user_id} · {self.title[:60]}"
