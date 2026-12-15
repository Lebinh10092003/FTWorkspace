from django.db import models
from django.utils import timezone

from authentication.models import UserProfile


class FundingProposalRecord(models.Model):
    """Stable number and Drive file for one browser draft."""

    draft_id = models.UUIDField(unique=True)
    owner_email = models.EmailField()
    document_number = models.CharField(max_length=64, blank=True, default="")
    sequence_number = models.PositiveIntegerField(blank=True, null=True)
    drive_file_id = models.CharField(max_length=180, blank=True, default="")
    drive_url = models.URLField(max_length=500, blank=True, default="")
    file_title = models.CharField(max_length=255, blank=True, default="")
    proposer = models.CharField(max_length=255, blank=True, default="")
    project = models.CharField(max_length=255, blank=True, default="")
    purpose = models.TextField(blank=True, default="")
    total_amount = models.CharField(max_length=64, blank=True, default="")
    payload = models.JSONField(default=dict, blank=True)
    # Signing workflow. Old records default to an unlocked draft.
    STATUS_DRAFT = "draft"
    STATUS_WAIT_MANAGER = "wait_manager"
    STATUS_WAIT_ACCOUNTANT = "wait_accountant"
    STATUS_DONE = "done"
    STATUS_REJECTED = "rejected"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Nháp"), (STATUS_WAIT_MANAGER, "Chờ phụ trách bộ phận"),
        (STATUS_WAIT_ACCOUNTANT, "Chờ kế toán"), (STATUS_DONE, "Đã đủ chữ ký"),
        (STATUS_REJECTED, "Bị từ chối"),
    ]
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT)
    # [{step, email, name, signed_at, content_hash, image}] — image is a PNG
    # snapshot taken when signing, so later signature edits never alter old forms.
    signatures = models.JSONField(default=list, blank=True)
    locked = models.BooleanField(default=False)
    reject_reason = models.TextField(blank=True, default="")
    # [{email, name, at, changes}] — corrections made after signing started.
    edit_log = models.JSONField(default=list, blank=True)
    # Leader the owner picked to sign the manager box; empty = the owner's own manager.
    approver_email = models.EmailField(blank=True, default="")
    saved_to_drive_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["sequence_number"],
            name="unique_funding_proposal_number",
        )]


class FundingProposalNumberCounter(models.Model):
    last_number = models.PositiveIntegerField(default=0)


class WeeklyReport(models.Model):
    """The structured report that powers the web preview and Word download.

    Google Docs remains the human/AI authoring surface.  Keeping a structured
    copy locally lets Workspace render the report reliably without scraping a
    document in the browser or exposing Google credentials to users.
    """

    STATUS_SNAPSHOT = "snapshot"
    STATUS_PUBLISHED = "published"
    STATUS_EDITED = "edited"
    STATUS_CHOICES = [
        (STATUS_SNAPSHOT, "Đã lấy từ lịch công tác"),
        (STATUS_PUBLISHED, "Đã cập nhật từ báo cáo AI"),
        (STATUS_EDITED, "Đã chỉnh sửa"),
    ]

    report_key = models.CharField(max_length=180, unique=True)
    employee_email = models.EmailField(blank=True, default="", db_index=True)
    employee_name = models.CharField(max_length=255)
    completed_week = models.PositiveSmallIntegerField(db_index=True)
    planned_week = models.PositiveSmallIntegerField(db_index=True)
    completed_items = models.JSONField(default=list, blank=True)
    difficulties = models.JSONField(default=list, blank=True)
    planned_items = models.JSONField(default=list, blank=True)
    completed_groups = models.JSONField(default=list, blank=True)
    planned_groups = models.JSONField(default=list, blank=True)
    include_bld_task = models.BooleanField(default=True)
    edited_by_name = models.CharField(max_length=255, blank=True, default="")
    edited_by_email = models.EmailField(blank=True, default="")
    edited_at = models.DateTimeField(blank=True, null=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_SNAPSHOT)
    google_document_id = models.CharField(max_length=180, blank=True, default="")
    google_tab_id = models.CharField(max_length=180, blank=True, default="")
    source_revision = models.CharField(max_length=500, blank=True, default="")
    document_synced_at = models.DateTimeField(blank=True, null=True)
    # Bản Word hệ thống đã lưu vào thư mục "TUAN NN" trên Google Drive.
    drive_file_id = models.CharField(max_length=180, blank=True, default="")
    drive_file_url = models.CharField(max_length=500, blank=True, default="")
    drive_file_name = models.CharField(max_length=255, blank=True, default="")
    drive_saved_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-completed_week", "employee_name"]
        indexes = [
            models.Index(fields=["completed_week", "planned_week", "employee_email"], name="weekly_report_period_email"),
        ]

    def __str__(self):
        return f"Tuần {self.completed_week}/{self.planned_week} · {self.employee_name}"

    def get_completed_groups(self):
        if self.completed_groups and isinstance(self.completed_groups, list):
            return self.completed_groups
        if self.completed_items and isinstance(self.completed_items, list):
            return [{"name": "Công việc", "items": list(self.completed_items)}]
        return [{"name": "Công việc", "items": []}]

    def get_planned_groups(self):
        if self.planned_groups and isinstance(self.planned_groups, list):
            return self.planned_groups
        if self.planned_items and isinstance(self.planned_items, list):
            return [{"name": "Công việc", "items": list(self.planned_items)}]
        return [{"name": "Công việc", "items": []}]


class AiReportJob(models.Model):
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

    user = models.ForeignKey(UserProfile, on_delete=models.CASCADE, related_name="ai_report_jobs")
    report = models.ForeignKey(WeeklyReport, on_delete=models.CASCADE, related_name="ai_report_jobs")
    supplement_snapshot = models.JSONField(default=dict, blank=True)
    # Lượt tự động thứ Sáu: AI viết xong thì cập nhật luôn file trên Google Drive.
    save_to_drive = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_QUEUED, db_index=True)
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
            models.Index(fields=["status", "created_at"], name="ai_job_status_created"),
            models.Index(fields=["user", "status"], name="ai_job_user_status"),
        ]

    def __str__(self):
        return f"AI Job #{self.pk} · {self.user.email} · {self.status}"


class AiServiceHealth(models.Model):
    STATUS_READY = "ready"
    STATUS_AUTH_ERROR = "auth_error"
    STATUS_ERROR = "error"

    STATUS_CHOICES = [
        (STATUS_READY, "Sẵn sàng"),
        (STATUS_AUTH_ERROR, "Lỗi đăng nhập"),
        (STATUS_ERROR, "Lỗi hệ thống"),
    ]

    key = models.CharField(max_length=50, default="default", unique=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_READY)
    last_checked_at = models.DateTimeField(blank=True, null=True)
    last_ready_at = models.DateTimeField(blank=True, null=True)
    last_error_at = models.DateTimeField(blank=True, null=True)
    first_ready_at = models.DateTimeField(blank=True, null=True)
    error_message = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def get_current(cls):
        health, _ = cls.objects.get_or_create(key="default")
        return health

    def is_ready(self):
        return self.status == self.STATUS_READY

    def session_days_alive(self):
        if not self.first_ready_at:
            return 0
        end_time = self.last_error_at if self.status == self.STATUS_AUTH_ERROR and self.last_error_at else timezone.now()
        diff = end_time - self.first_ready_at
        return max(0, diff.days)


class WeeklyReportSupplement(models.Model):
    """User-provided notes and parsed document attachments for a specific reporting week."""

    user = models.ForeignKey(UserProfile, on_delete=models.CASCADE, related_name="weekly_report_supplements")
    week_start = models.DateField(db_index=True)  # Monday of the reporting week
    note = models.TextField(blank=True, default="")
    attachments = models.JSONField(default=list, blank=True)  # [{"name": str, "size": int, "text": str, "uploaded_at": str}]
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-week_start"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "week_start"],
                name="unique_user_week_supplement",
            ),
        ]

    def __str__(self):
        return f"Supplement: {self.user.email} · Tuần {self.week_start}"

    def total_text_chars(self) -> int:
        return sum(len(str(att.get("text", ""))) for att in (self.attachments or []))


class WeeklyReportSchedule(models.Model):
    """Weekly auto-run schedule and reminder settings for a single user."""

    user = models.OneToOneField(UserProfile, on_delete=models.CASCADE, related_name="weekly_report_schedule")
    enabled = models.BooleanField(default=False)
    weekday = models.PositiveSmallIntegerField(default=4)  # 0=Monday .. 4=Friday .. 6=Sunday
    run_time = models.TimeField(default="16:00")
    remind_minutes = models.PositiveIntegerField(default=60)
    last_reminded_week = models.PositiveIntegerField(blank=True, null=True)  # e.g. 202643
    last_run_week = models.PositiveIntegerField(blank=True, null=True)  # e.g. 202643
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["user"]

    def __str__(self):
        status_str = "Bật" if self.enabled else "Tắt"
        return f"Schedule: {self.user.email} · Thứ {self.weekday + 2} {self.run_time} ({status_str})"


class ShortLink(models.Model):
    """Internal and public URL shortener with custom or random codes."""

    code = models.CharField(max_length=80, unique=True, db_index=True)
    target_url = models.TextField()
    title = models.CharField(max_length=255, blank=True, default="")
    note = models.TextField(blank=True, default="")
    is_custom = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    clicks = models.PositiveIntegerField(default=0)
    last_clicked_at = models.DateTimeField(blank=True, null=True)
    expires_at = models.DateTimeField(blank=True, null=True)
    created_by = models.ForeignKey(
        UserProfile,
        blank=True,
        null=True,
        on_delete=models.SET_NULL,
        related_name="short_links",
    )
    created_by_name = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"/s/{self.code} -> {self.target_url[:60]}"





class FundingEvidence(models.Model):
    """Supporting document (minh chứng) attached to a funding proposal draft.

    The untouched upload is kept for download; `source` is its PDF form and
    `selection` says which pages / regions of it go behind the signed sheet.
    Files live in private storage, never under the public /uploads/ alias.
    """

    draft_id = models.UUIDField(db_index=True)
    uploader_email = models.EmailField()
    name = models.CharField(max_length=255)
    kind = models.CharField(max_length=12, default="pdf")  # pdf | image | office
    mime = models.CharField(max_length=100, blank=True, default="")
    size = models.PositiveBigIntegerField(default=0)
    page_count = models.PositiveIntegerField(default=1)
    raw_path = models.CharField(max_length=255)
    source_path = models.CharField(max_length=255)
    # [{"page": 1, "rect": null | [x0, y0, x1, y1]}] — fractions of the page, origin top-left.
    selection = models.JSONField(default=list, blank=True)
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["position", "id"]
