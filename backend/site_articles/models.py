"""Bài viết đăng lên website công khai (fermat.vn / tin.fermat.vn)."""

from __future__ import annotations

import hashlib
import json
import uuid

from django.db import models
from django.utils import timezone
from django.utils.text import slugify

from authentication.models import UserProfile


def unique_slug(model, base: str, instance_id: int | None = None) -> str:
    base = slugify(base or "bai-viet")[:80].strip("-") or "bai-viet"
    slug = base
    qs = model.objects.exclude(pk=instance_id) if instance_id else model.objects
    i = 2
    while qs.filter(slug=slug).exists():
        slug = f"{base}-{i}"
        i += 1
    return slug


class SiteArticle(models.Model):
    """Bài viết website: soạn trong Workspace, xuất bản sang site công khai."""

    STATUS_DRAFT = "draft"
    STATUS_SCHEDULED = "scheduled"
    STATUS_PUBLISHED = "published"
    STATUS_ARCHIVED = "archived"
    STATUS_CHOICES = [
        (STATUS_DRAFT, "Bản nháp"),
        (STATUS_SCHEDULED, "Hẹn giờ đăng"),
        (STATUS_PUBLISHED, "Đã xuất bản"),
        (STATUS_ARCHIVED, "Đã lưu trữ"),
    ]

    CATEGORY_CHOICES = [
        ("tin-ft", "Tin Fermat"),
        ("su-kien", "Sự kiện"),
        ("san-pham", "Sản phẩm - Dịch vụ"),
        ("tuyen-sinh", "Tuyển sinh - Đào tạo"),
        ("bao-chi", "Báo chí"),
        ("cuoc-thi", "Cuộc thi"),
        ("cong-nghe", "Công nghệ"),
        ("khac", "Khác"),
    ]

    SYNC_PENDING = "pending"
    SYNC_SYNCED = "synced"
    SYNC_ERROR = "error"
    SYNC_CHOICES = [
        (SYNC_PENDING, "Chờ đồng bộ"),
        (SYNC_SYNCED, "Đã đồng bộ"),
        (SYNC_ERROR, "Lỗi đồng bộ"),
    ]

    owner = models.ForeignKey(UserProfile, on_delete=models.CASCADE, related_name="site_articles")
    is_shared = models.BooleanField(default=True, db_index=True)

    title = models.CharField(max_length=500)
    slug = models.SlugField(max_length=255, unique=True, blank=True)
    h1 = models.CharField(max_length=500, blank=True, default="")
    excerpt = models.TextField(blank=True, default="")
    body_html = models.TextField(blank=True, default="")

    cover_image = models.FileField(upload_to="site_articles/%Y/%m/", blank=True, null=True)
    # Bài cũ nhập từ site tĩnh: ảnh bìa là file /img/... trên tin.fermat.vn (không nằm trong uploads).
    legacy_cover_path = models.CharField(max_length=255, blank=True, default="")
    cover_caption = models.CharField(max_length=255, blank=True, default="")

    category = models.CharField(max_length=50, choices=CATEGORY_CHOICES, default="tin-ft", db_index=True)
    tags = models.JSONField(default=list, blank=True)
    author_name = models.CharField(max_length=255, blank=True, default="")

    seo_title = models.CharField(max_length=500, blank=True, default="")
    seo_description = models.CharField(max_length=320, blank=True, default="")
    canonical_override = models.URLField(blank=True, default="")

    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_DRAFT, db_index=True)
    published_at = models.DateTimeField(null=True, blank=True, db_index=True)
    first_published_at = models.DateTimeField(null=True, blank=True)

    sync_state = models.CharField(max_length=20, choices=SYNC_CHOICES, default=SYNC_PENDING, db_index=True)
    sync_error = models.TextField(blank=True, default="")
    synced_at = models.DateTimeField(null=True, blank=True)
    content_hash = models.CharField(max_length=80, blank=True, default="")

    views_count = models.PositiveIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-published_at", "-created_at"]
        indexes = [
            models.Index(fields=["status", "-published_at"], name="site_art_status_pub"),
            models.Index(fields=["owner", "status"], name="site_art_owner_status"),
        ]

    def __str__(self) -> str:
        return f"SiteArticle #{self.pk} · {self.slug} · {self.status}"

    def save(self, *args, **kwargs):
        # Nhập bài cũ: giữ nguyên slug (có thể dài hơn 80 ký tự) để không đổi URL đang chạy.
        if getattr(self, "_keep_slug", False) and self.slug:
            pass
        elif not self.slug:
            self.slug = unique_slug(SiteArticle, self.title, self.pk)
        else:
            self.slug = unique_slug(SiteArticle, self.slug, self.pk)
        if not self.h1:
            self.h1 = self.title
        if not self.author_name and self.owner_id:
            self.author_name = getattr(self.owner, "name", "") or self.owner.email
        super().save(*args, **kwargs)

    # --- hash & trạng thái đồng bộ -------------------------------------------------

    def _public_payload_fields(self) -> dict:
        return {
            "slug": self.slug,
            "title": self.title,
            "h1": self.h1 or self.title,
            "excerpt": self.excerpt,
            "body_html": self.body_html,
            "cover": self.cover_image.name if self.cover_image else "",
            "cover_caption": self.cover_caption,
            "category": self.category,
            "tags": self.tags or [],
            "author_name": self.author_name,
            "seo_title": self.seo_title,
            "seo_description": self.seo_description,
            "published_at": self.published_at.isoformat() if self.published_at else "",
            "attachments": (
                [[a.id, a.display_name, a.size] for a in self.attachments.all()] if self.pk else []
            ),
        }

    def compute_content_hash(self) -> str:
        raw = json.dumps(self._public_payload_fields(), ensure_ascii=False, sort_keys=True)
        return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def publish(self, when=None) -> None:
        when = when or timezone.now()
        self.status = self.STATUS_PUBLISHED
        self.published_at = when
        if not self.first_published_at:
            self.first_published_at = when
        self.content_hash = self.compute_content_hash()
        self.sync_state = self.SYNC_PENDING
        self.save()

    def unpublish(self) -> None:
        self.status = self.STATUS_DRAFT
        self.published_at = None
        self.content_hash = self.compute_content_hash()
        self.sync_state = self.SYNC_PENDING
        self.save()

    def touch_sync(self) -> None:
        """Đánh dấu cần đồng bộ lại khi nội dung bài đã xuất bản bị sửa."""
        if self.status == self.STATUS_PUBLISHED:
            new_hash = self.compute_content_hash()
            if new_hash != self.content_hash:
                self.content_hash = new_hash
                self.sync_state = self.SYNC_PENDING
                self.save(update_fields=["content_hash", "sync_state", "updated_at"])


class SiteArticleRevision(models.Model):
    """Bản lưu nội dung mỗi lần xuất bản, để khôi phục khi cần."""

    article = models.ForeignKey(SiteArticle, on_delete=models.CASCADE, related_name="revisions")
    title = models.CharField(max_length=255, blank=True, default="")
    body_html = models.TextField(blank=True, default="")
    excerpt = models.TextField(blank=True, default="")
    saved_by = models.ForeignKey(UserProfile, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Revision #{self.pk} · article {self.article_id}"


def image_extension_for(header: bytes) -> str:
    """Đoán đuôi ảnh từ magic bytes; trả '' nếu không phải ảnh cho phép."""
    if header.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
        return "webp"
    return ""


def random_image_name(ext: str) -> str:
    return f"{uuid.uuid4().hex}.{ext}"


# --- Tệp đính kèm (PDF/Office/ZIP) -------------------------------------------

ATTACHMENT_MAX_BYTES = 20 * 1024 * 1024
ATTACHMENT_EXTS = {
    "pdf": "PDF", "doc": "DOC", "docx": "DOC", "xls": "XLS", "xlsx": "XLS",
    "ppt": "PPT", "pptx": "PPT", "zip": "ZIP",
}
_OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_MAGICS = (b"PK\x03\x04", b"PK\x05\x06")
_OOXML_DIR = {"docx": "word/", "xlsx": "xl/", "pptx": "ppt/"}


def attachment_ext_ok(ext: str, head: bytes, zip_names: list[str] | None = None) -> bool:
    """Kiểm đuôi khớp magic bytes. Với docx/xlsx/pptx còn kiểm cấu trúc bên trong gói zip."""
    ext = (ext or "").lower().lstrip(".")
    if ext not in ATTACHMENT_EXTS:
        return False
    if ext == "pdf":
        return head.startswith(b"%PDF-")
    if ext in {"doc", "xls", "ppt"}:
        return head.startswith(_OLE_MAGIC)
    if not head.startswith(_ZIP_MAGICS):
        return False
    if ext == "zip":
        return True
    names = zip_names or []
    return "[Content_Types].xml" in names and any(n.startswith(_OOXML_DIR[ext]) for n in names)


def safe_attachment_name(original: str, ext: str) -> str:
    """Tên file chuẩn hóa: không dấu, chữ thường, gạch nối, tối đa 80 ký tự + đuôi."""
    stem = original.rsplit(".", 1)[0] if "." in original else original
    base = slugify(stem)[:80].strip("-") or "tai-lieu"
    return f"{base}.{ext.lower()}"


def attachment_upload_to(instance, filename: str) -> str:
    return f"site_articles/files/{uuid.uuid4().hex[:12]}-{filename}"


class SiteArticleAttachment(models.Model):
    """Tệp đính kèm của bài (tải về công khai khi bài đã đăng)."""

    article = models.ForeignKey(SiteArticle, on_delete=models.CASCADE, related_name="attachments")
    file = models.FileField(upload_to=attachment_upload_to, max_length=255)
    display_name = models.CharField(max_length=255)
    size = models.PositiveIntegerField(default=0)
    kind = models.CharField(max_length=10, default="")
    uploaded_by = models.ForeignKey(UserProfile, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self) -> str:
        return f"Attachment #{self.pk} · article {self.article_id} · {self.display_name}"
