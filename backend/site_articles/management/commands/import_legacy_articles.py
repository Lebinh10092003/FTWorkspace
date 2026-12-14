"""Nhập các bài cũ của tin.fermat.vn (bai.json) vào SiteArticle để quản lý trong Workspace.

Giữ nguyên slug (URL không đổi), ngày đăng, tác giả. Chạy lại an toàn: bài đã có slug thì bỏ qua.
    python manage.py import_legacy_articles --file bai.json --owner email@... [--dry-run]
"""

import json
import re
from datetime import datetime, timedelta, timezone as dt_tz

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from authentication.models import UserProfile
from site_articles.models import SiteArticle
from site_articles.sanitize import sanitize_html

ICT = dt_tz(timedelta(hours=7))
DATE_RE = re.compile(r"(\d{2})/(\d{2})/(\d{4})")
CATEGORY_MAP = {"Tin từ FT": "tin-ft", "Cuộc thi": "cuoc-thi", "Công nghệ": "cong-nghe"}
CARD_RE = re.compile(r'<a class="fz-card" href="/bai/([^"]+)/"><img src="([^"]+)"')


class Command(BaseCommand):
    help = "Nhập bài cũ từ bai.json vào SiteArticle (giữ slug, ngày đăng)."

    def add_arguments(self, parser):
        parser.add_argument("--file", required=True)
        parser.add_argument("--owner", required=True, help="Email người sở hữu các bài nhập (admin)")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **opts):
        try:
            owner = UserProfile.objects.get(email=opts["owner"])
        except UserProfile.DoesNotExist:
            raise CommandError("Không tìm thấy owner")
        with open(opts["file"], encoding="utf-8") as fh:
            items = json.load(fh)
        # Ảnh bìa của mỗi bài lấy từ thẻ "bài liên quan" của các bài khác.
        covers = {}
        for it in items:
            for sl, img in CARD_RE.findall(it.get("cards") or ""):
                covers.setdefault(sl, img)
        created = skipped = 0
        for it in items:
            slug = str(it["slug"]).strip()
            if SiteArticle.objects.filter(slug=slug).exists():
                skipped += 1
                continue
            m = DATE_RE.search(it.get("meta", ""))
            if not m:
                raise CommandError(f"Bài {slug} không có ngày trong meta")
            d, mo, y = (int(x) for x in m.groups())
            when = datetime(y, mo, d, 8, 0, tzinfo=ICT)
            page_title = str(it.get("title") or "").strip()
            h1 = str(it.get("h1") or page_title).strip()
            label = (it.get("meta", "").split(" · ")[0]).strip()
            cover = covers.get(slug, "")
            author = (it.get("meta", "").split(" · ")[-1] or "Ban biên tập FermatTech").strip()
            art = SiteArticle(
                owner=owner, is_shared=True, slug=slug,
                title=h1[:500], h1=h1[:500],
                seo_title=page_title[:500] if page_title != h1 else "",
                body_html=sanitize_html(it.get("body") or ""),
                category=CATEGORY_MAP.get(label, "tin-ft"), tags=[], author_name=author[:255],
                legacy_cover_path=cover[:255],
            )
            art._keep_slug = True
            if not opts["dry_run"]:
                art.status = SiteArticle.STATUS_PUBLISHED
                art.published_at = when
                art.first_published_at = when
                art.sync_state = SiteArticle.SYNC_SYNCED
                art.synced_at = timezone.now()
                art.save()
                art.content_hash = art.compute_content_hash()
                art.save(update_fields=["content_hash"])
            created += 1
        self.stdout.write(f"{'[dry-run] ' if opts['dry_run'] else ''}nhập {created}, bỏ qua {skipped}, tổng file {len(items)}")
