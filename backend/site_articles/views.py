"""API bài viết website: soạn trong Workspace + feed công khai cho site tĩnh."""

from __future__ import annotations

import hashlib
import json
import logging
import os
from typing import Any, Dict

from django.conf import settings
from django.http import FileResponse, Http404
from django.db.models import F, Q
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from authentication.permissions import IsWorkspaceAuthenticated

import zipfile

from .models import (
    ATTACHMENT_EXTS, ATTACHMENT_MAX_BYTES, SiteArticle, SiteArticleAttachment, SiteArticleRevision,
    attachment_ext_ok, image_extension_for, random_image_name, safe_attachment_name,
)
from .sanitize import sanitize_html

logger = logging.getLogger(__name__)

MAX_COVER_BYTES = 8 * 1024 * 1024
MAX_LIST_LIMIT = 500


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _role(request) -> str:
    return str(getattr(request, "user_role", "") or getattr(request.user, "role", "") or "").upper()


def _can_manage(request, article: SiteArticle) -> bool:
    if _role(request) in {"ADMIN", "MANAGER"}:
        return True
    return article.owner_id == getattr(request.user, "pk", None)


def _pick(data: Dict[str, Any], *names, default=None):
    for name in names:
        if name in data and data[name] is not None:
            return data[name]
    return default


def _cover_url(request, article: SiteArticle) -> str:
    if not article.cover_image:
        return article.legacy_cover_path or ""
    url = article.cover_image.url
    return request.build_absolute_uri(url) if request else url


def _abs_url(request, url: str) -> str:
    return request.build_absolute_uri(url) if request else url


def _serialize_attachment(att: SiteArticleAttachment, request=None) -> Dict[str, Any]:
    return {
        "id": att.id,
        "name": att.display_name,
        "displayName": att.display_name,
        "size": att.size,
        "kind": att.kind,
        "url": f"/api/public/site-attachments/{att.id}/",
    }


def _serialize(article: SiteArticle, request=None, for_public: bool = False) -> Dict[str, Any]:
    canonical = article.canonical_override or f"https://fermat.vn/bai/{article.slug}/"
    data = {
        "id": article.id,
        "title": article.title,
        "slug": article.slug,
        "h1": article.h1 or article.title,
        "excerpt": article.excerpt,
        "bodyHtml": article.body_html,
        "body_html": article.body_html,
        "coverUrl": _cover_url(request, article),
        "cover_url": _cover_url(request, article),
        "coverCaption": article.cover_caption,
        "category": article.category,
        "tags": article.tags or [],
        "authorName": article.author_name,
        "author_name": article.author_name,
        "status": article.status,
        "publishedAt": article.published_at.isoformat() if article.published_at else None,
        "published_at": article.published_at.isoformat() if article.published_at else None,
        "updatedAt": article.updated_at.isoformat(),
        "updated_at": article.updated_at.isoformat(),
        "canonical": canonical,
        "contentHash": article.content_hash,
        "content_hash": article.content_hash,
        "liveUrl": f"https://fermat.vn/bai/{article.slug}/",
        "attachments": [_serialize_attachment(a, request) for a in article.attachments.all()],
    }
    if not for_public:
        data.update({
            "seoTitle": article.seo_title,
            "seo_title": article.seo_title,
            "seoDescription": article.seo_description,
            "seo_description": article.seo_description,
            "canonicalOverride": article.canonical_override,
            "isShared": article.is_shared,
            "is_shared": article.is_shared,
            "syncState": article.sync_state,
            "sync_state": article.sync_state,
            "syncError": article.sync_error,
            "syncedAt": article.synced_at.isoformat() if article.synced_at else None,
            "viewsCount": article.views_count,
            "ownerEmail": article.owner.email if article.owner_id else None,
            "ownerName": (article.owner.name or article.owner.email) if article.owner_id else None,
            "createdAt": article.created_at.isoformat(),
        })
    return data


def _public_queryset():
    """Bài đã đăng, kể cả bài hẹn giờ đã tới thời điểm đăng (không cần cron)."""
    now = timezone.now()
    return SiteArticle.objects.filter(
        status__in=[SiteArticle.STATUS_PUBLISHED, SiteArticle.STATUS_SCHEDULED],
        published_at__lte=now,
    )


def _etag_for(articles) -> str:
    raw = "|".join(f"{a.slug}:{a.content_hash}:{a.updated_at.isoformat()}" for a in articles)
    return '"' + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32] + '"'


def _feed_item(article: SiteArticle, request) -> Dict[str, Any]:
    published = article.published_at or article.created_at
    meta_date = timezone.localtime(published).strftime("%d/%m/%Y")
    meta_author = article.author_name or "Ban biên tập FermatTech"
    return {
        "slug": article.slug,
        "title": article.seo_title or article.title,
        "h1": article.h1 or article.title,
        "excerpt": article.excerpt or article.seo_description,
        "meta": f"{dict(SiteArticle.CATEGORY_CHOICES).get(article.category, 'Tin từ FT') if article.category != 'tin-ft' else 'Tin từ FT'} · {meta_date} · {meta_author}",
        "body_html": article.body_html,
        "cover_url": _cover_url(request, article),
        "cover_caption": article.cover_caption,
        "category": article.category,
        "tags": article.tags or [],
        "author_name": article.author_name,
        "published_at": article.published_at.isoformat() if article.published_at else None,
        "updated_at": article.updated_at.isoformat(),
        "canonical": article.canonical_override or f"https://fermat.vn/bai/{article.slug}/",
        "content_hash": article.content_hash,
        "attachments": [_serialize_attachment(a, request) for a in article.attachments.all()],
    }


def _apply_payload(article: SiteArticle, data: Dict[str, Any]) -> None:
    old_slug = article.slug
    title = _pick(data, "title")
    if title is not None:
        article.title = str(title).strip()[:500]
    slug = _pick(data, "slug")
    if slug is not None and str(slug).strip():
        article.slug = str(slug).strip()[:255]
    # Giữ nguyên đường dẫn cũ (kể cả bài cũ có slug > 80 ký tự) khi không đổi slug.
    if old_slug and article.slug == old_slug:
        article._keep_slug = True
    h1 = _pick(data, "h1")
    if h1 is not None:
        article.h1 = str(h1).strip()[:500]
    excerpt = _pick(data, "excerpt", "summary")
    if excerpt is not None:
        article.excerpt = str(excerpt)
    body = _pick(data, "bodyHtml", "body_html", "body")
    if body is not None:
        article.body_html = sanitize_html(str(body))
    category = _pick(data, "category")
    if category:
        article.category = str(category)
    tags = _pick(data, "tags")
    if tags is not None:
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]
        article.tags = [str(t)[:60] for t in tags][:20]
    author = _pick(data, "authorName", "author_name")
    if author:
        article.author_name = str(author)[:255]
    seo_title = _pick(data, "seoTitle", "seo_title")
    if seo_title is not None:
        article.seo_title = str(seo_title)[:500]
    seo_desc = _pick(data, "seoDescription", "seo_description")
    if seo_desc is not None:
        article.seo_description = str(seo_desc)[:320]
    canonical = _pick(data, "canonicalOverride", "canonical_override")
    if canonical is not None:
        article.canonical_override = str(canonical)[:500]
    cover_caption = _pick(data, "coverCaption", "cover_caption")
    if cover_caption is not None:
        article.cover_caption = str(cover_caption)[:255]


# ---------------------------------------------------------------------------
# Quản trị (đăng nhập)
# ---------------------------------------------------------------------------

@api_view(["GET", "POST"])
@permission_classes([IsWorkspaceAuthenticated])
def articles_list_create(request):
    if request.method == "GET":
        qs = (
            SiteArticle.objects.select_related("owner")
            .annotate(sort_date=Coalesce("published_at", "created_at"))
            .order_by(F("sort_date").desc(nulls_last=True), F("id").desc())
        )
        if _role(request) not in {"ADMIN", "MANAGER"}:
            qs = qs.filter(Q(is_shared=True) | Q(owner=request.user))
        status_filter = request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)
        category = request.query_params.get("category")
        if category:
            qs = qs.filter(category=category)
        keyword = (request.query_params.get("q") or "").strip()
        if keyword:
            qs = qs.filter(Q(title__icontains=keyword) | Q(slug__icontains=keyword))
        try:
            limit = min(int(request.query_params.get("limit", 20)), 100)
        except (TypeError, ValueError):
            limit = 20
        try:
            offset = max(int(request.query_params.get("offset", 0)), 0)
        except (TypeError, ValueError):
            offset = 0
        total = qs.count()
        items = [_serialize(a, request) for a in qs[offset:offset + limit]]
        return Response({"count": total, "items": items})

    payload = request.data if isinstance(request.data, dict) else {}
    article = SiteArticle(owner=request.user)
    _apply_payload(article, payload)
    if not article.title:
        return Response({"detail": "Thiếu tiêu đề bài viết."}, status=status.HTTP_400_BAD_REQUEST)
    article.save()
    article.touch_sync()
    return Response(_serialize(article, request), status=status.HTTP_201_CREATED)


@api_view(["GET", "PATCH", "PUT", "DELETE"])
@permission_classes([IsWorkspaceAuthenticated])
def article_detail(request, pk: int):
    article = get_object_or_404(SiteArticle, pk=pk)
    if request.method == "GET":
        # Bài chia sẻ: người có quyền module được xem, chỉ owner/admin được sửa.
        if not _can_manage(request, article) and not article.is_shared:
            return Response({"detail": "Không có quyền với bài viết này."}, status=status.HTTP_403_FORBIDDEN)
        return Response(_serialize(article, request))
    if not _can_manage(request, article):
        return Response({"detail": "Không có quyền với bài viết này."}, status=status.HTTP_403_FORBIDDEN)

    if request.method == "DELETE":
        if article.status == SiteArticle.STATUS_PUBLISHED:
            article.status = SiteArticle.STATUS_ARCHIVED
            article.content_hash = article.compute_content_hash()
            article.sync_state = SiteArticle.SYNC_PENDING
            article.save()
        else:
            article.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    if article.status == SiteArticle.STATUS_PUBLISHED:
        return Response(
            {"detail": "Bài đã xuất bản lên website. Hãy bấm “Cập nhật bài đã đăng” để lưu và đăng lại."},
            status=status.HTTP_409_CONFLICT,
        )

    payload = request.data if isinstance(request.data, dict) else {}
    _apply_payload(article, payload)
    article.save()
    article.touch_sync()
    return Response(_serialize(article, request))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def article_publish(request, pk: int):
    article = get_object_or_404(SiteArticle, pk=pk)
    if not _can_manage(request, article):
        return Response({"detail": "Không có quyền với bài viết này."}, status=status.HTTP_403_FORBIDDEN)
    payload = request.data if isinstance(request.data, dict) else {}
    # Bài đã xuất bản: nội dung sửa cùng lúc đăng lại trong một yêu cầu.
    if payload:
        _apply_payload(article, payload)
    if not article.title or not article.body_html:
        return Response({"detail": "Bài cần có tiêu đề và nội dung trước khi xuất bản."},
                        status=status.HTTP_400_BAD_REQUEST)

    when = timezone.now()
    raw_when = request.data.get("publishAt") or request.data.get("publish_at") if isinstance(request.data, dict) else None
    if raw_when:
        from django.utils.dateparse import parse_datetime
        parsed = parse_datetime(str(raw_when))
        if parsed is not None:
            when = parsed if timezone.is_aware(parsed) else timezone.make_aware(parsed)
    if when > timezone.now():
        article.status = SiteArticle.STATUS_SCHEDULED
        article.published_at = when
        article.content_hash = article.compute_content_hash()
        article.save()
    else:
        article.publish(when)
        SiteArticleRevision.objects.create(
            article=article, title=article.title, body_html=article.body_html,
            excerpt=article.excerpt, saved_by=request.user,
        )
    return Response(_serialize(article, request))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def article_unpublish(request, pk: int):
    article = get_object_or_404(SiteArticle, pk=pk)
    if not _can_manage(request, article):
        return Response({"detail": "Không có quyền với bài viết này."}, status=status.HTTP_403_FORBIDDEN)
    article.unpublish()
    return Response(_serialize(article, request))


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def article_upload_image(request):
    upload = request.FILES.get("file") or request.FILES.get("image")
    if upload is None:
        return Response({"detail": "Không nhận được tệp ảnh."}, status=status.HTTP_400_BAD_REQUEST)
    if upload.size > MAX_COVER_BYTES:
        return Response({"detail": "Ảnh vượt quá 8MB."}, status=status.HTTP_400_BAD_REQUEST)
    head = upload.read(16)
    upload.seek(0)
    ext = image_extension_for(head)
    if not ext:
        return Response({"detail": "Chỉ nhận ảnh JPG, PNG hoặc WEBP."}, status=status.HTTP_400_BAD_REQUEST)

    rel_dir = timezone.localtime().strftime("site_articles/%Y/%m")
    abs_dir = os.path.join(str(settings.MEDIA_ROOT), rel_dir)
    os.makedirs(abs_dir, exist_ok=True)
    name = random_image_name(ext)
    with open(os.path.join(abs_dir, name), "wb") as fh:
        for chunk in upload.chunks():
            fh.write(chunk)
    url = f"{settings.MEDIA_URL.rstrip('/')}/{rel_dir}/{name}"
    article_id = request.data.get("articleId") or request.data.get("article_id")
    if article_id:
        article = SiteArticle.objects.filter(pk=article_id).first()
        if article and _can_manage(request, article):
            article.cover_image.name = f"{rel_dir}/{name}"
            article.save(update_fields=["cover_image", "updated_at"])
            article.touch_sync()
    return Response({"url": request.build_absolute_uri(url), "path": f"{rel_dir}/{name}"},
                    status=status.HTTP_201_CREATED)


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def article_attachment_upload(request, pk: int):
    article = get_object_or_404(SiteArticle, pk=pk)
    if not _can_manage(request, article):
        return Response({"detail": "Không có quyền với bài viết này."}, status=status.HTTP_403_FORBIDDEN)
    upload = request.FILES.get("file")
    if upload is None:
        return Response({"detail": "Không nhận được tệp đính kèm."}, status=status.HTTP_400_BAD_REQUEST)
    if upload.size > ATTACHMENT_MAX_BYTES:
        return Response({"detail": "Tệp vượt quá 20MB."}, status=status.HTTP_400_BAD_REQUEST)
    original = os.path.basename(str(upload.name or ""))
    ext = original.rsplit(".", 1)[-1].lower() if "." in original else ""
    if ext not in ATTACHMENT_EXTS:
        return Response({"detail": "Chỉ nhận PDF, DOC/DOCX, XLS/XLSX, PPT/PPTX hoặc ZIP."},
                        status=status.HTTP_400_BAD_REQUEST)
    head = upload.read(16)
    upload.seek(0)
    zip_names = None
    if ext in {"docx", "xlsx", "pptx"} and head.startswith(b"PK"):
        try:
            with zipfile.ZipFile(upload) as zf:
                zip_names = zf.namelist()
        except zipfile.BadZipFile:
            zip_names = None
        upload.seek(0)
    if not attachment_ext_ok(ext, head, zip_names):
        return Response({"detail": "Nội dung tệp không khớp với đuôi tệp."}, status=status.HTTP_400_BAD_REQUEST)
    if ArticleAttachmentLimit.exceeded(article):
        return Response({"detail": "Mỗi bài tối đa 20 tệp đính kèm."}, status=status.HTTP_400_BAD_REQUEST)

    clean = safe_attachment_name(original, ext)
    att = SiteArticleAttachment(
        article=article, display_name=str(request.data.get("displayName") or original)[:255],
        size=upload.size, kind=ATTACHMENT_EXTS[ext], uploaded_by=request.user,
    )
    att.file.save(clean, upload, save=False)
    att.save()
    article.touch_sync()
    return Response(_serialize_attachment(att, request), status=status.HTTP_201_CREATED)


@api_view(["DELETE"])
@permission_classes([IsWorkspaceAuthenticated])
def article_attachment_delete(request, pk: int, att_id: int):
    article = get_object_or_404(SiteArticle, pk=pk)
    if not _can_manage(request, article):
        return Response({"detail": "Không có quyền với bài viết này."}, status=status.HTTP_403_FORBIDDEN)
    att = get_object_or_404(SiteArticleAttachment, pk=att_id, article=article)
    att.file.delete(save=False)
    att.delete()
    article.touch_sync()
    return Response(status=status.HTTP_204_NO_CONTENT)


class ArticleAttachmentLimit:
    MAX = 20

    @classmethod
    def exceeded(cls, article: SiteArticle) -> bool:
        return article.attachments.count() >= cls.MAX


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def sanitize_preview(request):
    """Lọc HTML nhập từ Word/Markdown để xem trước đúng như khi lưu."""
    raw = request.data.get("html") if isinstance(request.data, dict) else ""
    return Response({"html": sanitize_html(str(raw or "")[:2_000_000])})


@api_view(["POST"])
@permission_classes([IsWorkspaceAuthenticated])
def article_preview(request, pk: int):
    article = get_object_or_404(SiteArticle, pk=pk)
    if not _can_manage(request, article):
        return Response({"detail": "Không có quyền với bài viết này."}, status=status.HTTP_403_FORBIDDEN)
    return Response({
        "title": article.seo_title or article.title,
        "h1": article.h1 or article.title,
        "excerpt": article.excerpt,
        "bodyHtml": sanitize_html(article.body_html),
        "coverUrl": _cover_url(request, article),
        "meta": f"Tin từ FT · {timezone.localtime(article.published_at or article.created_at).strftime('%d/%m/%Y')} · {article.author_name or 'Ban biên tập FermatTech'}",
    })


# ---------------------------------------------------------------------------
# Feed công khai cho site tĩnh (không cần đăng nhập)
# ---------------------------------------------------------------------------

@api_view(["GET"])
@permission_classes([AllowAny])
def public_feed(request):
    qs = _public_queryset().order_by("-published_at", "-id")
    since = request.query_params.get("since")
    if since:
        from django.utils.dateparse import parse_datetime
        parsed = parse_datetime(since)
        if parsed:
            qs = qs.filter(updated_at__gt=parsed)
    try:
        limit = min(int(request.query_params.get("limit", MAX_LIST_LIMIT)), MAX_LIST_LIMIT)
    except (TypeError, ValueError):
        limit = MAX_LIST_LIMIT
    try:
        offset = max(int(request.query_params.get("offset", 0)), 0)
    except (TypeError, ValueError):
        offset = 0

    all_items = list(qs)  # ETag phải phủ toàn bộ tập bài đang đăng, không chỉ trang hiện tại
    etag = _etag_for(all_items)
    if request.headers.get("If-None-Match") == etag:
        resp = Response(status=304)
        resp["ETag"] = etag
        resp["Cache-Control"] = "public, max-age=60"
        return resp

    total = len(all_items)
    items = [_feed_item(a, request) for a in all_items[offset:offset + limit]]
    latest = max((a.updated_at for a in all_items), default=None)
    body = {
        "count": total,
        "returned": len(items),
        "updated_at": latest.isoformat() if latest else None,
        "generated_at": timezone.now().isoformat(),
        "articles": items,
    }
    resp = Response(body, content_type="application/json; charset=utf-8")
    resp["ETag"] = etag
    resp["Cache-Control"] = "public, max-age=60"
    return resp


@api_view(["GET"])
@permission_classes([AllowAny])
def public_article(request, slug: str):
    article = _public_queryset().filter(slug=slug).first()
    if not article:
        return Response({"detail": "Không tìm thấy bài viết."}, status=status.HTTP_404_NOT_FOUND)
    etag = _etag_for([article])
    if request.headers.get("If-None-Match") == etag:
        resp = Response(status=304)
        resp["ETag"] = etag
        resp["Cache-Control"] = "public, max-age=60"
        return resp
    resp = Response(_feed_item(article, request), content_type="application/json; charset=utf-8")
    resp["ETag"] = etag
    resp["Cache-Control"] = "public, max-age=60"
    return resp


@api_view(["GET"])
@permission_classes([AllowAny])
def public_attachment(request, att_id: int):
    """Tải tệp đính kèm: chỉ với bài đang đăng, không cần đăng nhập."""
    att = get_object_or_404(SiteArticleAttachment, pk=att_id)
    if not _public_queryset().filter(pk=att.article_id).exists():
        raise Http404()
    try:
        fh = att.file.open("rb")
    except FileNotFoundError:
        raise Http404()
    resp = FileResponse(fh, as_attachment=True, filename=safe_attachment_name(att.display_name, os.path.splitext(att.file.name)[1].lstrip(".") or "bin"))
    resp["Cache-Control"] = "public, max-age=300"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp
