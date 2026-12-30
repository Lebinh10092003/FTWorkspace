from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from authentication.models import UserProfile

from .models import SiteArticle
from .sanitize import sanitize_html

PNG_1PX = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


class SanitizeTests(TestCase):
    def test_removes_script_and_event_handlers(self):
        dirty = '<p onclick="alert(1)">Xin chào</p><script>alert(1)</script><img src="javascript:alert(1)">'
        clean = sanitize_html(dirty)
        self.assertIn("Xin chào", clean)
        self.assertNotIn("script", clean.lower())
        self.assertNotIn("onclick", clean.lower())
        self.assertNotIn("javascript:", clean.lower())

    def test_keeps_allowed_formatting(self):
        clean = sanitize_html('<h2>Tiêu đề</h2><p><strong>đậm</strong> và <em>nghiêng</em></p>'
                              '<a href="https://fermat.vn" target="_blank">link</a>')
        self.assertIn("<h2>Tiêu đề</h2>", clean)
        self.assertIn("<strong>đậm</strong>", clean)
        self.assertIn('rel="noopener noreferrer"', clean)


class SiteArticleAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.author = UserProfile.objects.create(email="author@fermat.vn", name="Tác giả", role="EMPLOYEE")
        self.other = UserProfile.objects.create(email="other@fermat.vn", name="Người khác", role="EMPLOYEE")

    def _create(self, user=None, **extra):
        self.client.force_authenticate(user=user or self.author)
        payload = {
            "title": "Fermat ký kết hợp tác chuyển đổi số",
            "excerpt": "Sáng nay, Fermat ký kết…",
            "bodyHtml": "<p>Nội dung bài viết</p><script>bad()</script>",
            "category": "su-kien",
            "tags": ["hợp tác", "chuyển đổi số"],
        }
        payload.update(extra)
        return self.client.post("/api/publishing/articles/", payload, format="json")

    def test_create_draft_generates_slug_and_sanitizes(self):
        resp = self._create()
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp.data["status"], "draft")
        self.assertTrue(resp.data["slug"].startswith("fermat-ky-ket-hop-tac"))
        self.assertNotIn("script", resp.data["body_html"].lower())

    def test_duplicate_slug_gets_suffix(self):
        first = self._create(title="Tin A", slug="tin-a")
        second = self._create(title="Tin B", slug="tin-a")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second.status_code, status.HTTP_201_CREATED)
        self.assertNotEqual(second.data["slug"], "tin-a")

    def test_publish_sets_hash_and_revision(self):
        article_id = self._create().data["id"]
        resp = self.client.post(f"/api/publishing/articles/{article_id}/publish/")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["status"], "published")
        self.assertTrue(resp.data["content_hash"].startswith("sha256:"))
        article = SiteArticle.objects.get(pk=article_id)
        self.assertEqual(article.revisions.count(), 1)

    def test_feed_returns_only_published(self):
        drafted = self._create(title="Bài nháp").data["id"]
        published = self._create(title="Bài đã đăng").data["id"]
        self.client.post(f"/api/publishing/articles/{published}/publish/")

        self.client.force_authenticate(user=None)
        feed = self.client.get("/api/public/site-articles")
        self.assertEqual(feed.status_code, status.HTTP_200_OK)
        slugs = [a["slug"] for a in feed.data["articles"]]
        self.assertEqual(len(slugs), 1)
        self.assertEqual(feed.data["articles"][0]["title"], "Bài đã đăng")
        self.assertNotIn(str(drafted), [str(a) for a in slugs])

    def test_unpublish_changes_hash_and_hides_from_feed(self):
        article_id = self._create().data["id"]
        published = self.client.post(f"/api/publishing/articles/{article_id}/publish/").data
        unpub = self.client.post(f"/api/publishing/articles/{article_id}/unpublish/")
        self.assertEqual(unpub.status_code, status.HTTP_200_OK)
        self.assertNotEqual(published["content_hash"], unpub.data["content_hash"])
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get("/api/public/site-articles").data["count"], 0)

    def test_other_user_cannot_edit_private_article(self):
        article_id = self._create(isShared=False).data["id"]
        self.client.force_authenticate(user=self.other)
        resp = self.client.patch(f"/api/publishing/articles/{article_id}/", {"title": "Đổi trộm"}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_upload_rejects_big_file(self):
        self.client.force_authenticate(user=self.author)
        big = SimpleUploadedFile("big.png", PNG_1PX + b"0" * (9 * 1024 * 1024), content_type="image/png")
        resp = self.client.post("/api/publishing/articles/upload-image/", {"file": big}, format="multipart")
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_upload_accepts_png(self):
        self.client.force_authenticate(user=self.author)
        ok = SimpleUploadedFile("ok.png", PNG_1PX, content_type="image/png")
        resp = self.client.post("/api/publishing/articles/upload-image/", {"file": ok}, format="multipart")
        self.assertEqual(resp.status_code, status.HTTP_201_CREATED)
        self.assertIn("site_articles/", resp.data["url"])

    def test_future_publish_is_scheduled(self):
        article_id = self._create().data["id"]
        future = (timezone.now() + timezone.timedelta(days=2)).isoformat()
        resp = self.client.post(f"/api/publishing/articles/{article_id}/publish/", {"publishAt": future}, format="json")
        self.assertEqual(resp.data["status"], "scheduled")
        self.client.force_authenticate(user=None)
        self.assertEqual(self.client.get("/api/public/site-articles").data["count"], 0)

    def test_due_scheduled_article_shows_in_feed_without_cron(self):
        article_id = self._create().data["id"]
        past = (timezone.now() - timezone.timedelta(minutes=1)).isoformat()
        self.client.post(f"/api/publishing/articles/{article_id}/publish/", {"publishAt": past}, format="json")
        SiteArticle.objects.filter(pk=article_id).update(status=SiteArticle.STATUS_SCHEDULED)
        self.client.force_authenticate(user=None)
        feed = self.client.get("/api/public/site-articles")
        self.assertEqual(feed.data["count"], 1)
        self.assertEqual(feed.data["articles"][0]["slug"], SiteArticle.objects.get(pk=article_id).slug)

    def test_feed_etag_supports_304_and_disappears_on_unpublish(self):
        article_id = self._create().data["id"]
        self.client.post(f"/api/publishing/articles/{article_id}/publish/")
        self.client.force_authenticate(user=None)
        first = self.client.get("/api/public/site-articles")
        etag = first["ETag"]
        self.assertTrue(etag)
        self.assertIn("charset=utf-8", first["Content-Type"])
        self.assertTrue(first.data["updated_at"])
        again = self.client.get("/api/public/site-articles", HTTP_IF_NONE_MATCH=etag)
        self.assertEqual(again.status_code, 304)

        self.client.force_authenticate(user=self.author)
        self.client.post(f"/api/publishing/articles/{article_id}/unpublish/")
        self.client.force_authenticate(user=None)
        after = self.client.get("/api/public/site-articles")
        self.assertNotEqual(after["ETag"], etag)
        self.assertEqual(after.data["count"], 0)

    def test_shared_article_readable_by_others_but_not_editable(self):
        article_id = self._create(isShared=True).data["id"]
        self.client.force_authenticate(user=self.other)
        self.assertEqual(self.client.get(f"/api/publishing/articles/{article_id}/").status_code, 200)
        resp = self.client.patch(f"/api/publishing/articles/{article_id}/", {"title": "Đổi trộm"}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)


class ImportLegacyTests(TestCase):
    def test_import_keeps_slug_date_style_and_is_idempotent(self):
        import json, tempfile, os
        from io import StringIO
        from django.core.management import call_command
        owner = UserProfile.objects.create(email="adm@fermat.vn", name="Admin", role="ADMIN")
        slug = "bai-cu-" + "x" * 120
        item = {"slug": slug, "title": "Bài cũ — FermatTech", "h1": "Bài cũ",
                "meta": "Tin từ FT · 24/07/2026 · Ban biên tập FermatTech",
                "body": '<p style="border-left:4px solid #1e6ef3;padding-left:1.2rem">Xin chào</p><script>x</script><img src="/img/1.jpg" alt="">'}
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fh:
            json.dump([item], fh)
        try:
            for _ in range(2):
                call_command("import_legacy_articles", file=fh.name, owner=owner.email, stdout=StringIO())
        finally:
            os.unlink(fh.name)
        self.assertEqual(SiteArticle.objects.count(), 1)
        a = SiteArticle.objects.get()
        self.assertEqual(a.slug, slug)
        self.assertEqual(a.status, "published")
        self.assertEqual(a.published_at.astimezone(timezone.get_fixed_timezone(420)).strftime("%d/%m/%Y"), "24/07/2026")
        self.assertEqual(a.seo_title, "Bài cũ — FermatTech")
        self.assertIn("border-left", a.body_html)
        self.assertIn("/img/1.jpg", a.body_html)
        self.assertNotIn("script", a.body_html)
        self.assertTrue(a.content_hash)


class AttachmentAndEmbedTests(TestCase):
    def setUp(self):
        import io, zipfile
        self.io, self.zipfile = io, zipfile
        self.client = APIClient()
        self.author = UserProfile.objects.create(email="a@fermat.vn", name="A", role="EMPLOYEE")
        self.other = UserProfile.objects.create(email="b@fermat.vn", name="B", role="EMPLOYEE")
        self.client.force_authenticate(user=self.author)
        r = self.client.post("/api/publishing/articles/", {"title": "Bài có tệp", "bodyHtml": "<p>x</p>",
                                                          "category": "su-kien"}, format="json")
        self.aid = r.data["id"]
        self.url = f"/api/publishing/articles/{self.aid}/attachments/"

    def _docx(self):
        b = self.io.BytesIO()
        with self.zipfile.ZipFile(b, "w") as z:
            z.writestr("[Content_Types].xml", "<x/>")
            z.writestr("word/document.xml", "<x/>")
        return b.getvalue()

    def test_sanitize_youtube_only(self):
        ok = sanitize_html('<iframe src="https://www.youtube.com/embed/abcdefghijk"></iframe>')
        self.assertIn("youtube.com/embed/abcdefghijk", ok)
        bad = sanitize_html('<p>a</p><iframe src="https://evil.com/x">zzz</iframe><p>b</p>')
        self.assertNotIn("iframe", bad)
        self.assertNotIn("zzz", bad)
        self.assertIn("<p>b</p>", bad)
        js = sanitize_html('<iframe src="javascript:alert(1)"></iframe>')
        self.assertNotIn("iframe", js)

    def test_upload_pdf_and_public_download(self):
        f = SimpleUploadedFile("Báo cáo Quý 1.pdf", b"%PDF-1.4 hello", content_type="application/pdf")
        r = self.client.post(self.url, {"file": f}, format="multipart")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(r.data["kind"], "PDF")
        att_id = r.data["id"]
        # bài nháp: chưa tải công khai được
        self.assertEqual(APIClient().get(f"/api/public/site-attachments/{att_id}/").status_code, 404)
        self.client.post(f"/api/publishing/articles/{self.aid}/publish/")
        resp = APIClient().get(f"/api/public/site-attachments/{att_id}/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(b"".join(resp.streaming_content), b"%PDF-1.4 hello")
        self.assertIn("attachment", resp["Content-Disposition"])

    def test_docx_ok_and_fake_rejected(self):
        ok = self.client.post(self.url, {"file": SimpleUploadedFile("a.docx", self._docx())}, format="multipart")
        self.assertEqual(ok.status_code, 201, ok.data)
        fake = self.client.post(self.url, {"file": SimpleUploadedFile("b.pdf", b"MZ not pdf")}, format="multipart")
        self.assertEqual(fake.status_code, 400)
        exe = self.client.post(self.url, {"file": SimpleUploadedFile("c.exe", b"MZ")}, format="multipart")
        self.assertEqual(exe.status_code, 400)
        zipf = self.client.post(self.url, {"file": SimpleUploadedFile("d.docx", b"PK\x03\x04junk")}, format="multipart")
        self.assertEqual(zipf.status_code, 400)

    def test_size_limit_and_permissions_and_delete(self):
        big = SimpleUploadedFile("big.pdf", b"%PDF-" + b"0" * (20 * 1024 * 1024))
        self.assertEqual(self.client.post(self.url, {"file": big}, format="multipart").status_code, 400)
        r = self.client.post(self.url, {"file": SimpleUploadedFile("a.pdf", b"%PDF-1")}, format="multipart")
        att_id = r.data["id"]
        self.client.force_authenticate(user=self.other)
        self.assertEqual(self.client.post(self.url, {"file": SimpleUploadedFile("z.pdf", b"%PDF-1")},
                                          format="multipart").status_code, 403)
        self.assertEqual(self.client.delete(f"{self.url}{att_id}/").status_code, 403)
        self.client.force_authenticate(user=self.author)
        self.assertEqual(self.client.delete(f"{self.url}{att_id}/").status_code, 204)
        self.assertEqual(self.client.get(f"/api/publishing/articles/{self.aid}/").data["attachments"], [])

    def test_sanitize_endpoint(self):
        r = self.client.post("/api/publishing/articles/sanitize/", {"html": "<p>ok</p><script>x</script>"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["html"], "<p>ok</p>")


class EditorRoundTripTests(TestCase):
    def test_youtube_block_survives_sanitize(self):
        h = ('<div data-youtube-video=""><iframe width="640" height="480" '
             'src="https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ" allowfullscreen></iframe></div>')
        out = sanitize_html(h)
        self.assertIn("data-youtube-video", out)
        self.assertEqual(sanitize_html(out), out)  # lọc lần 2 không đổi

    def test_tiptap_output_stable(self):
        h = '<h2 style="text-align: center"><strong><u><mark>X</mark></u></strong></h2><table><tbody><tr><th colspan="1" rowspan="1"><p>a</p></th></tr></tbody></table>'
        self.assertEqual(sanitize_html(h), h)


class SiteArticleOrderAndEditTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = UserProfile.objects.create(email="admin.site@fermat.vn", name="Admin", role="ADMIN")
        self.other = UserProfile.objects.create(email="other.site@fermat.vn", name="Khác", role="EMPLOYEE")
        self.client.force_authenticate(user=self.admin)

    @staticmethod
    def _at(year, month, day, hour=8):
        return timezone.datetime(year, month, day, hour, 0, tzinfo=timezone.get_fixed_timezone(420))

    def _article(self, **kwargs):
        defaults = {
            "owner": self.admin,
            "title": "Bài viết",
            "body_html": "<p>Nội dung</p>",
            "category": "tin-ft",
        }
        defaults.update(kwargs)
        return SiteArticle.objects.create(**defaults)

    def test_list_newest_first_falls_back_to_created_and_breaks_ties_by_id(self):
        from .models import SiteArticle as SA
        pub_a = self._article(title="Đăng tháng 12", status=SA.STATUS_PUBLISHED,
                              published_at=self._at(2026, 12, 10))
        tie_1 = self._article(title="Trùng ngày 1", status=SA.STATUS_PUBLISHED,
                              published_at=self._at(2026, 12, 20, 10))
        tie_2 = self._article(title="Trùng ngày 2", status=SA.STATUS_PUBLISHED,
                              published_at=self._at(2026, 12, 20, 10))
        draft_new = self._article(title="Nháp mới", status=SA.STATUS_DRAFT, published_at=None)
        SA.objects.filter(pk=draft_new.pk).update(created_at=self._at(2026, 12, 25))
        old_july = self._article(title="Bài cũ tháng 7", status=SA.STATUS_PUBLISHED,
                                 published_at=self._at(2026, 7, 1))
        # Dù được nhập/tạo tháng 12, bài đăng tháng 7 vẫn xếp theo ngày đăng tháng 7.
        SA.objects.filter(pk=old_july.pk).update(created_at=self._at(2026, 12, 14))
        draft_old = self._article(title="Nháp cũ", status=SA.STATUS_DRAFT, published_at=None)
        SA.objects.filter(pk=draft_old.pk).update(created_at=self._at(2026, 6, 1))

        resp = self.client.get("/api/publishing/articles/")
        self.assertEqual(resp.status_code, 200)
        ids = [item["id"] for item in resp.data["items"]]
        self.assertEqual(ids, [draft_new.id, tie_2.id, tie_1.id, pub_a.id, old_july.id, draft_old.id])
        # Frontend cần createdAt để hiển thị ngày tạo cho bài chưa đăng.
        self.assertTrue(resp.data["items"][0]["createdAt"])

    def test_patch_editable_for_draft_scheduled_archived_but_published_needs_republish(self):
        from .models import SiteArticle as SA
        for st in (SA.STATUS_DRAFT, SA.STATUS_SCHEDULED, SA.STATUS_ARCHIVED):
            art = self._article(title=f"Bài {st}", status=st,
                                published_at=self._at(2027, 1, 1) if st == SA.STATUS_SCHEDULED else None)
            resp = self.client.patch(f"/api/publishing/articles/{art.id}/", {"title": f"Đã sửa {st}"}, format="json")
            self.assertEqual(resp.status_code, 200, resp.data)
            art.refresh_from_db()
            self.assertEqual(art.title, f"Đã sửa {st}")

        published = self._article(title="Bài đã đăng", status=SA.STATUS_PUBLISHED,
                                  published_at=self._at(2026, 12, 1))
        blocked = self.client.patch(f"/api/publishing/articles/{published.id}/", {"title": "Sửa lén"}, format="json")
        self.assertEqual(blocked.status_code, 409)
        published.refresh_from_db()
        self.assertEqual(published.title, "Bài đã đăng")

        # Gỡ bài (lưu trữ) vẫn phải hoạt động với bài đã đăng.
        self.assertEqual(self.client.delete(f"/api/publishing/articles/{published.id}/").status_code, 204)
        published.refresh_from_db()
        self.assertEqual(published.status, SA.STATUS_ARCHIVED)

    def test_republish_payload_updates_published_legacy_article_and_keeps_slug(self):
        from .models import SiteArticle as SA
        long_slug = "bai-cu-" + "x" * 120
        long_title = "Tiêu đề bài cũ " + "a" * 380
        legacy = SA(
            owner=self.admin, title=long_title, h1=long_title, slug=long_slug,
            body_html="<p>Bản cũ</p>", category="tin-ft", status=SA.STATUS_PUBLISHED,
            published_at=self._at(2026, 7, 24), first_published_at=self._at(2026, 7, 24),
        )
        # Như lệnh import_legacy_articles: giữ nguyên slug dài đúng nguyên văn.
        legacy._keep_slug = True
        legacy.save()
        new_title = "Tiêu đề cập nhật " + "b" * 400

        resp = self.client.post(
            f"/api/publishing/articles/{legacy.id}/publish/",
            {"title": new_title, "bodyHtml": "<p>Bản mới</p>", "slug": long_slug},
            format="json",
        )
        self.assertEqual(resp.status_code, 200, resp.data)
        legacy.refresh_from_db()
        self.assertEqual(legacy.slug, long_slug)
        self.assertEqual(legacy.title, new_title)
        self.assertEqual(legacy.body_html, "<p>Bản mới</p>")
        self.assertEqual(legacy.status, SA.STATUS_PUBLISHED)
        self.assertEqual(legacy.first_published_at, self._at(2026, 7, 24))
        self.assertEqual(legacy.revisions.count(), 1)

        self.client.force_authenticate(user=self.other)
        self.assertEqual(
            self.client.post(f"/api/publishing/articles/{legacy.id}/publish/", {"title": "Đổi trộm"}, format="json").status_code,
            403,
        )
