"""Tests for GĐ1 — Agent truyền thông (Page/Group, soạn nháp, duyệt, lịch, inbox)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from authentication.models import SystemConfig, UserProfile, WorkspaceNotification
from .agent import (
    VARIABLES_CONFIG_KEY,
    channel_schedule_status,
    check_schedule_alerts,
    get_content_variables,
    set_content_variables,
)
from .models import (
    PostPlan,
    PostVariant,
    PublishChannel,
    SocialInboxItem,
    VoiceNote,
)
from .prompts import (
    build_inbox_summary_prompt,
    build_page_draft_prompt,
    parse_inbox_summary_output,
    parse_page_draft_output,
)


class AgentGd1Base(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = UserProfile.objects.create(
            email="phuong@fermat.vn",
            name="Chi Phuong",
            role="EMPLOYEE",
        )
        self.other_user = UserProfile.objects.create(
            email="other@fermat.vn",
            name="Other",
            role="EMPLOYEE",
        )
        self.admin = UserProfile.objects.create(
            email="admin_gd1@fermat.vn",
            name="Admin",
            role="ADMIN",
        )
        self.channel = PublishChannel.objects.create(
            owner=self.user,
            name="Fanpage Fermat",
            kind=PublishChannel.KIND_FACEBOOK_PAGE,
            link_url="https://facebook.com/fermat",
            target_per_week=3,
            content_brief="Tin tuyển sinh và hoạt động học tập.",
            is_shared=False,
        )
        self.client.force_authenticate(user=self.user)


class PageGroupAndVariablesTests(AgentGd1Base):
    def test_channel_api_saves_page_group_fields(self):
        res = self.client.post("/api/publishing/channels/", {
            "name": "Nhóm One Lesson a Day",
            "kind": PublishChannel.KIND_MANUAL_FB_GROUP,
            "linkUrl": "https://facebook.com/groups/olad",
            "targetPerWeek": 5,
            "contentBrief": "Chia sẻ ngắn cho phụ huynh, giọng gần gũi.",
            "lastPostedAt": "2026-12-20T08:30:00+07:00",
            "config": {"group_url": "https://facebook.com/groups/olad"},
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        data = res.json()
        self.assertEqual(data["linkUrl"], "https://facebook.com/groups/olad")
        self.assertEqual(data["targetPerWeek"], 5)
        self.assertEqual(data["contentBrief"], "Chia sẻ ngắn cho phụ huynh, giọng gần gũi.")
        self.assertTrue(data["lastPostedAt"].startswith("2026-12-20T08:30"))

        ch = PublishChannel.objects.get(pk=data["id"])
        self.assertEqual(ch.target_per_week, 5)
        self.assertEqual(ch.content_brief, "Chia sẻ ngắn cho phụ huynh, giọng gần gũi.")
        self.assertIsNotNone(ch.last_posted_at)

        # Update fields
        res2 = self.client.put(f"/api/publishing/channels/{ch.id}/", {
            "linkUrl": "https://facebook.com/groups/new",
            "targetPerWeek": 4,
            "contentBrief": "Mô tả mới",
        }, format="json")
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        ch.refresh_from_db()
        self.assertEqual(ch.link_url, "https://facebook.com/groups/new")
        self.assertEqual(ch.target_per_week, 4)
        self.assertEqual(ch.content_brief, "Mô tả mới")

        # Existing key never leaked / password not stored
        self.assertNotIn("password", json.dumps(ch.get_config()).lower())

    def test_variables_are_read_from_system_config_and_not_hardcoded(self):
        self.client.force_authenticate(user=self.admin)
        res = self.client.put("/api/publishing/variables/", {
            "hotline": "1900 1234",
            "zalo_link": "https://zalo.me/fermat-test",
            "form_link": "https://form.fermat.vn/dang-ky-test",
            "exam_date": "15/01/2027",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(get_content_variables()["hotline"], "1900 1234")
        config = SystemConfig.objects.get(key=VARIABLES_CONFIG_KEY)
        self.assertEqual(config.data["form_link"], "https://form.fermat.vn/dang-ky-test")

        prompt = build_page_draft_prompt(
            self.channel,
            "reel",
            topic="Đăng ký FIMO",
            variables=get_content_variables(),
            voice_notes=[],
        )
        self.assertIn("1900 1234", prompt)
        self.assertIn("https://form.fermat.vn/dang-ky-test", prompt)
        self.assertIn("https://zalo.me/fermat-test", prompt)
        self.assertIn("15/01/2027", prompt)
        # Template requirements
        self.assertIn("REEL 20-30 giây", prompt)
        self.assertIn("móc câu", prompt)
        self.assertIn("kêu gọi đăng ký", prompt)
        # Do not guess fermattech voice
        self.assertIn("KHÔNG tự mô tả giọng văn của fanpage fermattech", prompt)

    def test_missing_variables_stay_as_placeholders_not_invented(self):
        set_content_variables({"hotline": "", "zalo_link": "", "form_link": "", "exam_date": ""})
        prompt = build_page_draft_prompt(
            self.channel,
            "caption",
            variables=get_content_variables(),
            voice_notes=[],
        )
        self.assertIn("{{hotline}}", prompt)
        self.assertIn("{{form_link}}", prompt)
        self.assertIn("CHƯA CẤU HÌNH", prompt)

    def test_one_lesson_template_no_registration_cta(self):
        prompt = build_page_draft_prompt(
            self.channel,
            "one_lesson_a_day",
            variables=get_content_variables(),
            voice_notes=[],
        )
        self.assertIn("One Lesson a Day", prompt)
        self.assertIn("KHÔNG kêu gọi đăng ký", prompt)
        self.assertIn("phụ huynh", prompt)


class DraftGenerationAndVoiceNoteTests(AgentGd1Base):
    @patch("publishing.agent.execute_ai_command")
    def test_generate_draft_api_creates_draft_plan_and_variant(self, mock_ai):
        mock_ai.return_value = json.dumps({
            "title": "🎯 Mẹo làm bài FIMO",
            "caption": "Câu hỏi móc câu? Hãy đăng ký ngay. Ngày thi 15/01/2027. Hotline 1900 1234. https://form.fermat.vn #FIMO",
            "reel_script": "Hook: Bạn có biết...?\nBước 1...\nBước 2...\nKêu gọi đăng ký.",
            "hashtags": ["#FIMO", "#Fermat"],
        })
        res = self.client.post(f"/api/publishing/channels/{self.channel.id}/draft/", {
            "draftType": "reel",
            "topic": "Mẹo làm bài FIMO",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        data = res.json()
        plan_data = data["plan"]
        self.assertEqual(plan_data["status"], "draft")
        self.assertEqual(plan_data["draftType"], "reel")
        self.assertIn("Hook", plan_data["reelScript"])
        self.assertEqual(len(plan_data["variants"]), 1)
        self.assertEqual(plan_data["variants"][0]["channel_id"], self.channel.id)
        self.assertEqual(plan_data["variants"][0]["status"], "draft")
        prompt_sent = mock_ai.call_args[0][0]
        self.assertIn("REEL 20-30 giây", prompt_sent)
        self.assertIn("Mẹo làm bài FIMO", prompt_sent)

    def test_parse_page_draft_appends_hashtags_and_requires_caption(self):
        parsed = parse_page_draft_output(json.dumps({
            "title": "T",
            "caption": "Nội dung caption",
            "reel_script": "Script",
            "hashtags": ["fimo", "#Fermat"],
        }), "reel")
        self.assertIn("#fimo #Fermat", parsed["caption"])
        self.assertEqual(parsed["reel_script"], "Script")
        with self.assertRaises(ValueError):
            parse_page_draft_output(json.dumps({"title": "T", "caption": ""}), "caption")

    @patch("publishing.agent.execute_ai_command")
    def test_voice_notes_are_injected_into_next_prompt_and_edit_saves_note(self, mock_ai):
        # Add a manual voice note of the approver
        res = self.client.post("/api/publishing/voice-notes/", {
            "channelId": self.channel.id,
            "content": "Không dùng từ 'siêu' nhiều, câu ngắn gọn.",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(VoiceNote.objects.count(), 1)

        mock_ai.return_value = json.dumps({
            "title": "Draft",
            "caption": "Caption ban đầu",
            "reel_script": "",
            "hashtags": [],
        })
        res = self.client.post(f"/api/publishing/channels/{self.channel.id}/draft/", {
            "draftType": "caption",
            "topic": "Chủ đề A",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        prompt_sent = mock_ai.call_args[0][0]
        self.assertIn("Không dùng từ 'siêu' nhiều, câu ngắn gọn.", prompt_sent)
        plan_id = res.json()["plan"]["id"]
        variant_id = res.json()["plan"]["variants"][0]["id"]

        # Approver edits the draft content -> auto voice note (edit)
        res_edit = self.client.put(f"/api/publishing/variants/{variant_id}/", {
            "content": "Caption đã sửa theo giọng chị Phương.",
        }, format="json")
        self.assertEqual(res_edit.status_code, status.HTTP_200_OK)
        edit_notes = VoiceNote.objects.filter(kind=VoiceNote.KIND_EDIT)
        self.assertEqual(edit_notes.count(), 1)
        self.assertEqual(edit_notes.first().original_text, "Caption ban đầu")
        self.assertEqual(edit_notes.first().edited_text, "Caption đã sửa theo giọng chị Phương.")
        self.assertEqual(edit_notes.first().channel_id, self.channel.id)

        # Next draft receives edit note in prompt
        res2 = self.client.post(f"/api/publishing/channels/{self.channel.id}/draft/", {
            "draftType": "caption",
            "topic": "Chủ đề B",
        }, format="json")
        self.assertEqual(res2.status_code, status.HTTP_201_CREATED)
        prompt_sent2 = mock_ai.call_args[0][0]
        self.assertIn("Caption đã sửa theo giọng chị Phương.", prompt_sent2)

    def test_generate_draft_rejects_invalid_type_and_other_users_private_channel(self):
        res = self.client.post(f"/api/publishing/channels/{self.channel.id}/draft/", {
            "draftType": "unknown",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        self.client.force_authenticate(user=self.other_user)
        with patch("publishing.agent.execute_ai_command") as mock_ai:
            res = self.client.post(f"/api/publishing/channels/{self.channel.id}/draft/", {
                "draftType": "reel",
            }, format="json")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        mock_ai.assert_not_called()


class DraftApprovalWorkflowTests(AgentGd1Base):
    def _make_draft(self):
        plan = PostPlan.objects.create(
            title="Bản nháp",
            base_content="Caption gốc",
            draft_type="reel",
            reel_script="Hook\nBước 1",
            creator=self.user,
            status=PostPlan.STATUS_DRAFT,
        )
        variant = PostVariant.objects.create(
            plan=plan,
            channel=self.channel,
            title="Bản nháp",
            content="Caption gốc",
            status=PostVariant.STATUS_DRAFT,
        )
        return plan, variant

    def test_hard_block_unapproved_cannot_be_marked_published(self):
        plan, variant = self._make_draft()

        res = self.client.post(f"/api/publishing/drafts/{plan.id}/mark-published/", {
            "url": "https://facebook.com/post/1",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("chưa được duyệt", res.json()["error"])

        # Existing generic mark-published endpoint also blocks unapproved variants
        res2 = self.client.post(f"/api/publishing/variants/{variant.id}/mark-published/", {}, format="json")
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        plan.refresh_from_db()
        variant.refresh_from_db()
        self.assertEqual(plan.status, PostPlan.STATUS_DRAFT)
        self.assertEqual(variant.status, PostVariant.STATUS_DRAFT)

    def test_submit_approve_edit_resets_then_approve_and_mark_published(self):
        plan, variant = self._make_draft()

        # Submit -> pending_approval
        res = self.client.post(f"/api/publishing/drafts/{plan.id}/submit/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        plan.refresh_from_db(); variant.refresh_from_db()
        self.assertEqual(plan.status, PostPlan.STATUS_PENDING_APPROVAL)
        self.assertEqual(variant.status, PostVariant.STATUS_PENDING_APPROVAL)

        # Approver approves (must not be the author; admin/manager allowed)
        self.client.force_authenticate(user=self.admin)
        res = self.client.post(f"/api/publishing/drafts/{plan.id}/approve/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        plan.refresh_from_db(); variant.refresh_from_db()
        self.assertEqual(plan.status, PostPlan.STATUS_APPROVED)
        self.assertEqual(plan.approved_by, self.admin)
        self.assertEqual(variant.status, PostVariant.STATUS_APPROVED)
        self.client.force_authenticate(user=self.user)

        # Edit after approval -> back to pending_approval
        res = self.client.put(f"/api/publishing/variants/{variant.id}/", {
            "content": "Nội dung sửa sau khi duyệt",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        plan.refresh_from_db(); variant.refresh_from_db()
        self.assertEqual(plan.status, PostPlan.STATUS_PENDING_APPROVAL)
        self.assertEqual(variant.status, PostVariant.STATUS_PENDING_APPROVAL)
        self.assertIsNone(plan.approved_by)

        # Cannot mark published while pending again
        res = self.client.post(f"/api/publishing/drafts/{plan.id}/mark-published/", {
            "url": "https://facebook.com/post/9",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        # Approve again then mark published with pasted link
        self.client.force_authenticate(user=self.admin)
        self.client.post(f"/api/publishing/drafts/{plan.id}/approve/")
        self.client.force_authenticate(user=self.user)
        res = self.client.post(f"/api/publishing/drafts/{plan.id}/mark-published/", {
            "url": "https://facebook.com/post/9",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        plan.refresh_from_db(); variant.refresh_from_db(); self.channel.refresh_from_db()
        self.assertEqual(plan.status, PostPlan.STATUS_PUBLISHED)
        self.assertEqual(variant.status, PostVariant.STATUS_PUBLISHED)
        self.assertEqual(variant.external_post_url, "https://facebook.com/post/9")
        self.assertIsNotNone(variant.published_at)
        self.assertIsNotNone(self.channel.last_posted_at)

    def test_other_user_cannot_approve_private_draft(self):
        plan, _ = self._make_draft()
        self.client.force_authenticate(user=self.other_user)
        res = self.client.post(f"/api/publishing/drafts/{plan.id}/approve/")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_gd1_draft_cannot_bypass_approval_via_publish_now(self):
        plan, _ = self._make_draft()
        res = self.client.post(f"/api/publishing/plans/{plan.id}/publish-now/", {}, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("phải được duyệt", res.json()["error"])
        plan.refresh_from_db()
        self.assertEqual(plan.status, PostPlan.STATUS_DRAFT)


class ScheduleAlertTests(AgentGd1Base):
    def _now(self, weekday_offset=0):
        # 2026-12-28 is Monday; add offset for the weekday we want.
        base = datetime(2026, 12, 28, 9, 0, tzinfo=timezone.get_current_timezone())
        return base + timedelta(days=weekday_offset)

    def test_schedule_row_flags_overdue_when_never_posted(self):
        row = channel_schedule_status(self.channel, now=self._now(0))
        self.assertEqual(row["status"], "overdue")
        self.assertEqual(row["flag"], "sót")
        self.assertEqual(row["postsThisWeek"], 0)
        self.assertEqual(row["targetPerWeek"], 3)

    def test_schedule_row_due_soon_and_ok(self):
        now = self._now(4)  # Friday -> 3 days left (Fri, Sat, Sun)
        self.channel.target_per_week = 4
        self.channel.last_posted_at = now - timedelta(days=1)  # posted this week
        self.channel.save()
        row = channel_schedule_status(self.channel, now=now)
        self.assertEqual(row["postsThisWeek"], 1)
        self.assertEqual(row["remaining"], 3)
        self.assertEqual(row["status"], "due_soon")
        self.assertEqual(row["flag"], "sắp trễ")

        self.channel.target_per_week = 1
        self.channel.save()
        row_ok = channel_schedule_status(self.channel, now=now)
        self.assertEqual(row_ok["status"], "ok")
        self.assertEqual(row_ok["flag"], "")

    def test_check_schedule_alerts_notifies_workspace_idempotently(self):
        now = self._now(0)
        alerts = check_schedule_alerts(now=now)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["channelId"], self.channel.id)
        notes = WorkspaceNotification.objects.filter(category="publishing")
        self.assertEqual(notes.count(), 1)
        self.assertIn("Sót lịch đăng", notes.first().title)
        self.assertEqual(notes.first().target_emails, [self.user.email])

        alerts_again = check_schedule_alerts(now=now)
        self.assertEqual(len(alerts_again), 1)
        self.assertFalse(alerts_again[0]["notificationCreated"])
        self.assertEqual(WorkspaceNotification.objects.filter(category="publishing").count(), 1)

    def test_schedule_api_and_action_endpoints(self):
        res = self.client.get("/api/publishing/schedule/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res.json()["rows"]), 1)
        res2 = self.client.post("/api/publishing/schedule/check-alerts/")
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        self.assertEqual(res2.json()["count"], 1)


class InboxSummaryTests(AgentGd1Base):
    @patch("publishing.agent.execute_ai_command")
    def test_inbox_create_summarizes_and_flags_without_replying(self, mock_ai):
        mock_ai.return_value = json.dumps({
            "summary": "3 phụ huynh hỏi lịch thi, 1 người khen, 1 người phàn nàn link lỗi.",
            "flags": ["needs_action", "praise", "complaint", "unknown_flag"],
        })
        res = self.client.post("/api/publishing/inbox/", {
            "channelId": self.channel.id,
            "text": "PH: Bao giờ thi?\nPH: Link không vào được\nPH: Hay quá",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        data = res.json()
        self.assertIn("3 phụ huynh", data["summary"])
        self.assertEqual(data["flags"], ["needs_action", "praise", "complaint"])
        self.assertEqual(data["status"], "open")
        self.assertEqual(data["channel_id"], self.channel.id)

        prompt = mock_ai.call_args[0][0]
        self.assertIn("KHÔNG soạn câu trả lời", prompt)
        self.assertIn("KHÔNG trả lời khách", prompt)
        self.assertIn("Bao giờ thi?", prompt)

        # Only summary + flags exist; no reply field / auto reply endpoint
        item = SocialInboxItem.objects.get(pk=data["id"])
        self.assertFalse(hasattr(item, "reply_text"))
        self.assertIn("KHÔNG soạn câu trả lời", build_inbox_summary_prompt("abc"))

        # Mark handled
        res2 = self.client.post(f"/api/publishing/inbox/{item.id}/mark-handled/")
        self.assertEqual(res2.status_code, status.HTTP_200_OK)
        item.refresh_from_db()
        self.assertEqual(item.status, SocialInboxItem.STATUS_HANDLED)
        self.assertIsNotNone(item.handled_at)

    @patch("publishing.agent.execute_ai_command")
    def test_inbox_keeps_raw_text_when_ai_fails(self, mock_ai):
        mock_ai.side_effect = RuntimeError("AI offline")
        res = self.client.post("/api/publishing/inbox/", {
            "text": "PH: Có lớp buổi tối không?",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        data = res.json()
        self.assertEqual(data["raw_text"], "PH: Có lớp buổi tối không?")
        self.assertEqual(data["summary"], "")
        self.assertEqual(data["flags"], [])
        self.assertIn("AI offline", data["analysis_error"])

    def test_inbox_requires_text_and_parses_flags(self):
        res = self.client.post("/api/publishing/inbox/", {"text": "   "}, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        summary, flags = parse_inbox_summary_output(json.dumps({
            "summary": "Tóm tắt",
            "flags": ["spam", "praise", "praise"],
        }))
        self.assertEqual(summary, "Tóm tắt")
        self.assertEqual(flags, ["praise"])

    def test_inbox_list(self):
        SocialInboxItem.objects.create(raw_text="A", summary="Sum", flags=["praise"], created_by=self.user)
        res = self.client.get("/api/publishing/inbox/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(len(res.json()), 1)
        self.assertEqual(res.json()[0]["flag_labels"], ["Khen"])


class ReviewerHardeningTests(AgentGd1Base):
    def _make_plan(
        self,
        *,
        status=PostPlan.STATUS_DRAFT,
        draft_type="reel",
        base_content="Caption gốc",
        reel_script="Hook",
        variant_status=None,
        variant_content="Caption gốc",
    ):
        plan = PostPlan.objects.create(
            title="Bản nháp",
            base_content=base_content,
            draft_type=draft_type,
            reel_script=reel_script,
            creator=self.user,
            status=status,
        )
        if variant_status is None:
            variant_status = (
                PostVariant.STATUS_PENDING_APPROVAL
                if status == PostPlan.STATUS_PENDING_APPROVAL
                else PostVariant.STATUS_DRAFT
            )
        variant = PostVariant.objects.create(
            plan=plan,
            channel=self.channel,
            title="Bản nháp",
            content=variant_content,
            status=variant_status,
        )
        return plan, variant

    @patch("publishing.views.dispatch_variant")
    def test_patch_draft_type_cannot_bypass_and_variant_publish_now_blocks(self, mock_dispatch):
        plan, variant = self._make_plan()
        res = self.client.patch(
            f"/api/publishing/plans/{plan.id}/",
            {"draftType": "", "draft_type": ""},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.json()["draftType"], "reel")
        plan.refresh_from_db()
        self.assertEqual(plan.draft_type, "reel")

        res2 = self.client.post(f"/api/publishing/variants/{variant.id}/publish-now/")
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        mock_dispatch.assert_not_called()
        variant.refresh_from_db()
        self.assertEqual(variant.status, PostVariant.STATUS_DRAFT)

    def test_write_endpoints_reject_other_user(self):
        plan, variant = self._make_plan(status=PostPlan.STATUS_DRAFT)
        self.client.force_authenticate(user=self.other_user)

        res = self.client.post(f"/api/publishing/drafts/{plan.id}/submit/")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        res = self.client.put("/api/publishing/variables/", {"hotline": "1900"}, format="json")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        with patch("publishing.agent.execute_ai_command", return_value=json.dumps({"summary": "s", "flags": []})):
            res = self.client.post(
                "/api/publishing/inbox/",
                {"channelId": self.channel.id, "text": "Bình luận"},
                format="json",
            )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        res = self.client.post(
            "/api/publishing/voice-notes/",
            {"channelId": self.channel.id, "content": "Ghi chú"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        plan.status = PostPlan.STATUS_APPROVED
        plan.save(update_fields=["status"])
        variant.status = PostVariant.STATUS_APPROVED
        variant.save(update_fields=["status"])
        res = self.client.post(
            f"/api/publishing/drafts/{plan.id}/mark-published/",
            {"url": "https://facebook.com/post/1"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        res = self.client.post(
            f"/api/publishing/variants/{variant.id}/mark-published/",
            {"url": "https://facebook.com/post/1"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_author_cannot_self_approve_and_only_pending_can_be_approved(self):
        plan, _ = self._make_plan(
            status=PostPlan.STATUS_PENDING_APPROVAL,
            variant_status=PostVariant.STATUS_PENDING_APPROVAL,
        )
        # Employee creator (even though channel owner) cannot approve own draft
        res = self.client.post(f"/api/publishing/drafts/{plan.id}/approve/")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        # Admin can approve pending
        self.client.force_authenticate(user=self.admin)
        res = self.client.post(f"/api/publishing/drafts/{plan.id}/approve/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)

        for blocked_status in (
            PostPlan.STATUS_DRAFT,
            PostPlan.STATUS_CANCELLED,
            PostPlan.STATUS_PUBLISHED,
        ):
            plan.status = blocked_status
            plan.save(update_fields=["status"])
            res = self.client.post(f"/api/publishing/drafts/{plan.id}/approve/")
            self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        # Admin/manager who is also the author may self-approve
        admin_plan = PostPlan.objects.create(
            title="Admin draft",
            base_content="Nội dung",
            draft_type="caption",
            creator=self.admin,
            status=PostPlan.STATUS_PENDING_APPROVAL,
        )
        PostVariant.objects.create(
            plan=admin_plan,
            channel=self.channel,
            title="Admin draft",
            content="Nội dung",
            status=PostVariant.STATUS_PENDING_APPROVAL,
        )
        res = self.client.post(f"/api/publishing/drafts/{admin_plan.id}/approve/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    def test_mark_published_rejects_cancelled_and_non_http_urls(self):
        plan, variant = self._make_plan(
            status=PostPlan.STATUS_APPROVED,
            variant_status=PostVariant.STATUS_CANCELLED,
        )
        res = self.client.post(
            f"/api/publishing/variants/{variant.id}/mark-published/",
            {"url": "https://facebook.com/post/1"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        res = self.client.post(
            f"/api/publishing/drafts/{plan.id}/mark-published/",
            {"url": "https://facebook.com/post/1"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        plan2, variant2 = self._make_plan(
            status=PostPlan.STATUS_APPROVED,
            variant_status=PostVariant.STATUS_APPROVED,
        )
        res = self.client.post(
            f"/api/publishing/variants/{variant2.id}/mark-published/",
            {"url": "javascript:alert(1)"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        variant2.refresh_from_db()
        self.assertEqual(variant2.status, PostVariant.STATUS_APPROVED)
        self.assertEqual(variant2.external_post_url, "")

        res = self.client.post(
            f"/api/publishing/drafts/{plan2.id}/mark-published/",
            {"url": "javascript:alert(1)"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        res = self.client.patch(
            f"/api/publishing/variants/{variant2.id}/",
            {"linkUrl": "javascript:alert(1)"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        res = self.client.patch(
            f"/api/publishing/channels/{self.channel.id}/",
            {"linkUrl": "javascript:alert(1)"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        res = self.client.post(
            "/api/publishing/channels/",
            {"name": "Kênh xấu", "kind": PublishChannel.KIND_MANUAL_OTHER, "linkUrl": "javascript:alert(1)"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        res = self.client.patch(
            f"/api/publishing/channels/{self.channel.id}/",
            {"linkUrl": "https://facebook.com/fermat"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    def test_approve_blocks_unfilled_variables_and_one_lesson_cta(self):
        self.client.force_authenticate(user=self.admin)
        plan, variant = self._make_plan(
            status=PostPlan.STATUS_PENDING_APPROVAL,
            variant_status=PostVariant.STATUS_PENDING_APPROVAL,
            base_content="Hotline {{hotline}}",
            variant_content="Hotline {{hotline}}",
        )
        res = self.client.post(f"/api/publishing/drafts/{plan.id}/approve/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("{{hotline}}", res.json()["error"])

        plan.base_content = "Nội dung ổn"
        variant.content = "Đăng ký qua {{form_link}}"
        plan.save(update_fields=["base_content"])
        variant.save(update_fields=["content"])
        res = self.client.post(f"/api/publishing/drafts/{plan.id}/approve/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("{{form_link}}", res.json()["error"])

        set_content_variables({
            "hotline": "1900 1234",
            "zalo_link": "https://zalo.me/fermat-test",
            "form_link": "https://form.fermat.vn/dk",
            "exam_date": "15/01/2027",
        })
        plan.draft_type = PostPlan.DRAFT_TYPE_ONE_LESSON
        plan.base_content = "Hãy đăng ký ngay để nhận tài liệu"
        plan.reel_script = "Hãy đăng ký ngay"
        variant.content = "Hãy đăng ký ngay"
        plan.save()
        variant.save()
        res = self.client.post(f"/api/publishing/drafts/{plan.id}/approve/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("One Lesson a Day", res.json()["error"])

        plan.base_content = "Xem https://form.fermat.vn/dk"
        plan.reel_script = ""
        variant.content = "Xem https://form.fermat.vn/dk"
        plan.save()
        variant.save()
        res = self.client.post(f"/api/publishing/drafts/{plan.id}/approve/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        plan.base_content = "Nhắc con ngủ đủ giấc và vận động mỗi ngày."
        variant.content = "Nhắc con ngủ đủ giấc và vận động mỗi ngày."
        plan.save()
        variant.save()
        res = self.client.post(f"/api/publishing/drafts/{plan.id}/approve/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)

    def test_reel_script_edit_saves_edit_voice_note(self):
        plan, _ = self._make_plan(reel_script="Hook cũ")
        res = self.client.patch(
            f"/api/publishing/plans/{plan.id}/",
            {"reelScript": "Hook mới\nBước 1"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        note = VoiceNote.objects.filter(kind=VoiceNote.KIND_EDIT).first()
        self.assertIsNotNone(note)
        self.assertEqual(note.original_text, "Hook cũ")
        self.assertEqual(note.edited_text, "Hook mới\nBước 1")
        self.assertEqual(note.channel_id, self.channel.id)

    def test_null_fields_not_none_and_invalid_last_posted_at_rejected(self):
        res = self.client.post(
            "/api/publishing/channels/",
            {
                "name": "Kênh Null",
                "kind": PublishChannel.KIND_MANUAL_OTHER,
                "linkUrl": None,
                "contentBrief": None,
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        data = res.json()
        self.assertEqual(data["linkUrl"], "")
        self.assertEqual(data["contentBrief"], "")

        ch_id = data["id"]
        res = self.client.patch(
            f"/api/publishing/channels/{ch_id}/",
            {
                "linkUrl": None,
                "contentBrief": None,
                "lastPostedAt": "2026-12-20T08:30:00+07:00",
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.json()["linkUrl"], "")
        self.assertEqual(res.json()["contentBrief"], "")
        ch = PublishChannel.objects.get(pk=ch_id)
        old_dt = ch.last_posted_at
        self.assertIsNotNone(old_dt)

        res = self.client.patch(
            f"/api/publishing/channels/{ch_id}/",
            {"lastPostedAt": "not-a-date"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        ch.refresh_from_db()
        self.assertEqual(ch.last_posted_at, old_dt)

        res = self.client.post(
            "/api/publishing/channels/",
            {
                "name": "Kênh Bad Date",
                "kind": PublishChannel.KIND_MANUAL_OTHER,
                "lastPostedAt": "không-phải-ngày",
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
