"""Tests tệp đính kèm, cuộc trò chuyện, và đính kèm trong chỉ đạo phiếu."""

from __future__ import annotations

import io
import zlib
from unittest.mock import patch

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

from authentication.models import UserProfile
from .models import AgentMessage, AssistantAttachment, AssistantConversation, CoordinatorJob


def make_png_bytes() -> bytes:
    # PNG 1x1 trong suốt
    import base64
    return base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
    )


def make_pdf_bytes(text: str = "PDF_NOI_DUNG_TEST") -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objects = []
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>")
    objects.append(
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>"
    )
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    objects.append(
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream"
    )
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for index, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{index} 0 obj\n".encode())
        out.extend(body)
        out.extend(b"\nendobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode())
    out.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode())
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode()
    )
    return bytes(out)


def make_docx_bytes(text: str = "DOCX_NOI_DUNG_TEST") -> bytes:
    from docx import Document
    doc = Document()
    doc.add_paragraph(text)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


@override_settings(MEDIA_ROOT="/tmp/ft-assistant-test-media")
class AssistantAttachmentConversationTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = UserProfile.objects.create(
            email="att@fermat.vn", name="Att User", role="EMPLOYEE",
            access_modules=["social-dashboard"],
        )
        self.other = UserProfile.objects.create(
            email="other-att@fermat.vn", name="Other", role="EMPLOYEE",
            access_modules=["social-dashboard"],
        )
        self.no_module = UserProfile.objects.create(
            email="nomodule-att@fermat.vn", name="No Mod", role="EMPLOYEE",
            access_modules=[],
        )
        self.client.force_authenticate(user=self.user)

    def upload(self, name: str, data: bytes, content_type: str = "application/octet-stream", client=None):
        upload = SimpleUploadedFile(name, data, content_type=content_type)
        return (client or self.client).post(
            "/api/publishing/assistant/attachments/", {"file": upload}, format="multipart"
        )

    def test_upload_valid_pdf_extracts_text_and_download_owner_only(self):
        res = self.upload("bao-cao.pdf", make_pdf_bytes(), "application/pdf")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        data = res.json()
        self.assertEqual(data["name"], "bao-cao.pdf")
        self.assertEqual(data["kind"], "pdf")
        self.assertTrue(data["hasText"])
        attachment = AssistantAttachment.objects.get(pk=data["id"])
        self.assertIn("PDF_NOI_DUNG_TEST", attachment.extracted_text)
        self.assertTrue(attachment.file.name.startswith("assistant-attachments/"))

        download = self.client.get(f"/api/publishing/assistant/attachments/{data['id']}/download/")
        self.assertEqual(download.status_code, 200)
        body = b"".join(download.streaming_content)
        self.assertTrue(body.startswith(b"%PDF-"))

        self.client.force_authenticate(user=self.other)
        self.assertEqual(
            self.client.get(f"/api/publishing/assistant/attachments/{data['id']}/download/").status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.client.force_authenticate(user=self.no_module)
        self.assertEqual(
            self.client.get(f"/api/publishing/assistant/attachments/{data['id']}/download/").status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_upload_accepts_images_docx_xlsx_csv_txt_md(self):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Bang"
        ws.append(["Ten", "Diem"])
        ws.append(["Lan", 9])
        xlsx = io.BytesIO()
        wb.save(xlsx)
        cases = [
            ("anh.png", make_png_bytes(), "image/png", "image"),
            ("tai.docx", make_docx_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx"),
            ("bang.xlsx", xlsx.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "xlsx"),
            ("ds.csv", "Ten,Diem\nLan,9\n".encode(), "text/csv", "csv"),
            ("ghi.txt", "XIN_CHAO_GHI_CHU".encode(), "text/plain", "txt"),
            ("doc.md", "# Tieu de\nNoi dung MD".encode(), "text/markdown", "md"),
        ]
        for name, data, mime, kind in cases:
            res = self.upload(name, data, mime)
            self.assertEqual(res.status_code, status.HTTP_201_CREATED, f"{name}: {res.content}")
            self.assertEqual(res.json()["kind"], kind)
            att = AssistantAttachment.objects.get(pk=res.json()["id"])
            if kind != "image":
                self.assertTrue(att.extracted_text, f"{name} không trích được văn bản")
        self.assertIn("XIN_CHAO_GHI_CHU", AssistantAttachment.objects.get(original_name="ghi.txt").extracted_text)
        self.assertIn("DOCX_NOI_DUNG_TEST", AssistantAttachment.objects.get(original_name="tai.docx").extracted_text)
        self.assertIn("Lan", AssistantAttachment.objects.get(original_name="bang.xlsx").extracted_text)

    def test_upload_rejects_wrong_type_fake_content_empty_and_too_large(self):
        for name, data in [
            ("virus.exe", b"MZ\x90\x00" + b"0" * 100),
            ("anh.svg", b"<svg xmlns='http://www.w3.org/2000/svg'></svg>"),
            ("gia.pdf", b"khong phai pdf"),
            ("gia.png", b"khong phai png"),
            ("gia.docx", b"PK\x03\x04khong phai zip"),
            ("rong.txt", b""),
        ]:
            res = self.upload(name, data)
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST, name)
            self.assertTrue(res.json().get("error"), name)
        too_big = b"a" * (10 * 1024 * 1024 + 1)
        res = self.upload("to.txt", too_big, "text/plain")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("10MB", res.json()["error"])
        sanitized = self.upload("../../etc/passwd.txt", "noi dung".encode(), "text/plain")
        self.assertEqual(sanitized.status_code, status.HTTP_201_CREATED)
        self.assertEqual(sanitized.json()["name"], "passwd.txt")

    def test_send_message_with_pdf_attachment_injects_text_into_ai_prompt(self):
        att = self.upload("ke-hoach.pdf", make_pdf_bytes("NOI_DUNG_KE_HOACH_ABC"), "application/pdf").json()
        with patch("publishing.coordinator.execute_ai_command") as mock_ai:
            mock_ai.return_value = "Em đã đọc tệp, nội dung là NOI_DUNG_KE_HOACH_ABC."
            res = self.client.post(
                "/api/publishing/assistant/messages/",
                {"message": "Tóm tắt tệp này giúp em", "attachmentIds": [att["id"]]},
                format="json",
            )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        prompt = mock_ai.call_args.args[0]
        self.assertIn("NOI_DUNG_KE_HOACH_ABC", prompt)
        self.assertIn("ke-hoach.pdf", prompt)
        data = res.json()
        self.assertEqual(len(data["userMessage"]["attachments"]), 1)
        self.assertEqual(data["userMessage"]["attachments"][0]["name"], "ke-hoach.pdf")
        message = AgentMessage.objects.get(pk=data["userMessage"]["id"])
        self.assertEqual(message.attachments.count(), 1)
        self.assertIsNotNone(message.conversation_id)
        # Không dùng lại tệp đã gửi cho tin khác.
        again = self.client.post(
            "/api/publishing/assistant/messages/",
            {"message": "lần hai", "attachmentIds": [att["id"]], "conversationId": message.conversation_id},
            format="json",
        )
        self.assertEqual(again.status_code, status.HTTP_400_BAD_REQUEST)

    def test_image_attachment_saved_and_clear_fallback_message(self):
        att = self.upload("anh-minh-hoa.png", make_png_bytes(), "image/png").json()
        with patch("publishing.coordinator.execute_ai_command") as mock_ai:
            mock_ai.return_value = "Em nhận được tệp ảnh."
            res = self.client.post(
                "/api/publishing/assistant/messages/",
                {"message": "Xem ảnh này", "attachmentIds": [att["id"]]},
                format="json",
            )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        reply = res.json()["reply"]
        self.assertIn("chưa xem được ảnh", reply.lower())
        self.assertIn("mô tả giúp", reply.lower())
        self.assertEqual(res.json()["userMessage"]["attachments"][0]["kind"], "image")
        self.assertTrue(AssistantAttachment.objects.filter(pk=att["id"], message__isnull=False).exists())

    def test_conversation_crud_auto_title_reopen_and_isolation(self):
        with patch("publishing.coordinator.execute_ai_command", return_value="Trả lời 1"):
            first = self.client.post(
                "/api/publishing/assistant/messages/",
                {"message": "Kế hoạch tuần này thế nào?"},
                format="json",
            )
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        conv_id = first.json()["conversation"]["id"]
        self.assertEqual(first.json()["conversation"]["title"], "Kế hoạch tuần này thế nào?")
        # Thêm tin nữa vào cùng hội thoại, tên không đổi.
        with patch("publishing.coordinator.execute_ai_command", return_value="Trả lời 2"):
            second = self.client.post(
                "/api/publishing/assistant/messages/",
                {"message": "Tin thứ hai", "conversationId": conv_id},
                format="json",
            )
        self.assertEqual(second.json()["conversation"]["title"], "Kế hoạch tuần này thế nào?")
        # Tạo hội thoại mới rồi gửi.
        created = self.client.post("/api/publishing/assistant/conversations/", {"title": "Hội thoại mới"}, format="json")
        self.assertEqual(created.status_code, status.HTTP_201_CREATED)
        new_id = created.json()["id"]
        convs = self.client.get("/api/publishing/assistant/conversations/").json()
        self.assertEqual({c["id"] for c in convs}, {conv_id, new_id})
        # Đổi tên.
        rename = self.client.patch(
            f"/api/publishing/assistant/conversations/{new_id}/",
            {"title": "Tên tự đặt"},
            format="json",
        )
        self.assertEqual(rename.status_code, 200)
        self.assertEqual(rename.json()["title"], "Tên tự đặt")
        self.assertFalse(rename.json()["isTitleAuto"])
        # Xem lại tin cũ.
        old_messages = self.client.get(
            f"/api/publishing/assistant/messages/?conversationId={conv_id}"
        ).json()
        self.assertEqual(len(old_messages), 4)
        self.assertEqual(old_messages[0]["content"], "Kế hoạch tuần này thế nào?")
        # Người khác không thấy/không sửa được.
        self.client.force_authenticate(user=self.other)
        self.assertEqual(self.client.get("/api/publishing/assistant/conversations/").json(), [])
        self.assertEqual(
            self.client.get(f"/api/publishing/assistant/messages/?conversationId={conv_id}").status_code,
            404,
        )
        self.assertEqual(
            self.client.patch(f"/api/publishing/assistant/conversations/{new_id}/", {"title": "x"}, format="json").status_code,
            404,
        )
        self.assertEqual(self.client.delete(f"/api/publishing/assistant/conversations/{new_id}/").status_code, 404)
        # Xóa hội thoại của chính mình.
        self.client.force_authenticate(user=self.user)
        deleted = self.client.delete(f"/api/publishing/assistant/conversations/{new_id}/")
        self.assertEqual(deleted.status_code, 200)
        self.assertFalse(AssistantConversation.objects.filter(pk=new_id).exists())

    def test_job_followup_attachment_goes_into_step_context(self):
        job = CoordinatorJob.objects.create(
            user=self.user, title="Việc nền", request_text="soạn tuần",
            job_type=CoordinatorJob.TYPE_WEEKLY_DRAFTS,
            status=CoordinatorJob.STATUS_DONE,
        )
        att = self.upload("chinh-sua.txt", "SUA_CAPTION_NGAN_HON".encode(), "text/plain").json()
        res = self.client.post(
            f"/api/publishing/assistant/jobs/{job.id}/messages/",
            {"text": "Làm theo tệp đính kèm", "attachmentIds": [att["id"]]},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        job.refresh_from_db()
        last_step = job.steps[-1]
        self.assertIn("SUA_CAPTION_NGAN_HON", last_step["attachment_context"])
        user_messages = [m for m in res.json()["job"]["messages"] if m["role"] == "user"]
        self.assertEqual(user_messages[-1]["attachments"][0]["name"], "chinh-sua.txt")
        self.assertEqual(job.status, CoordinatorJob.STATUS_QUEUED)

    def test_attachment_to_chat_without_text_sends(self):
        att = self.upload("ghichu.txt", "NOI_DUNG_KHONG_TEXT".encode(), "text/plain").json()
        with patch("publishing.coordinator.execute_ai_command") as mock_ai:
            mock_ai.return_value = "Đã đọc ghi chú."
            res = self.client.post(
                "/api/publishing/assistant/messages/",
                {"message": "", "attachmentIds": [att["id"]]},
                format="json",
            )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        self.assertIn("NOI_DUNG_KHONG_TEXT", mock_ai.call_args.args[0])
        self.assertEqual(res.json()["userMessage"]["content"], "")
