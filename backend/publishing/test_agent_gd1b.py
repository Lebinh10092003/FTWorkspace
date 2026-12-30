"""Tests for GĐ1b — Trợ lý truyền thông chính (chat, quy tắc, phiếu nền, lịch định kỳ)."""

from __future__ import annotations

import io
import json
from datetime import datetime, time, timedelta
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from authentication.models import UserProfile, WorkspaceNotification
from authentication.notifications import notification_visible_to
from .models import (
    AgentMessage,
    AgentRule,
    AgentSchedule,
    AssistantRequestLog,
    CoordinatorJob,
    PostPlan,
    PostVariant,
    PublishChannel,
    SocialInboxItem,
)
from .prompts import build_page_draft_prompt
from .agent import generate_page_draft, get_agent_rules
from . import coordinator

DRAFT_AI_OUTPUT = json.dumps({
    "title": "Bài nháp tuần",
    "caption": "Nội dung nháp có hotline 1900. Đăng ký ngay hôm nay!",
    "reel_script": "Hook: Bạn đã biết?",
    "hashtags": ["#FIMO"],
}, ensure_ascii=False)

INBOX_AI_OUTPUT = json.dumps({
    "summary": "Phụ huynh khen và hỏi lịch thi.",
    "flags": ["praise", "needs_action"],
}, ensure_ascii=False)

FOLLOW_UP_AI_OUTPUT = json.dumps({
    "reply": "Em soạn thêm một bản nháp nhắc lịch thi.",
    "title": "Nhắc lịch thi",
    "caption": "Sắp đến ngày thi rồi, chị nhớ nhắc các em kiểm tra thiết bị nhé!",
    "reel_script": "",
}, ensure_ascii=False)


class AssistantGd1bBase(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = UserProfile.objects.create(
            email="phuong@fermat.vn",
            name="Chi Phuong",
            role="EMPLOYEE",
            access_modules=["social-dashboard"],
        )
        self.other_user = UserProfile.objects.create(
            email="other@fermat.vn",
            name="Other",
            role="EMPLOYEE",
            access_modules=["social-dashboard"],
        )
        self.no_module_user = UserProfile.objects.create(
            email="nomodule@fermat.vn",
            name="No Module",
            role="EMPLOYEE",
            access_modules=[],
        )
        self.admin = UserProfile.objects.create(
            email="admin_gd1b@fermat.vn",
            name="Admin",
            role="ADMIN",
            access_modules=[],
        )
        self.channel = PublishChannel.objects.create(
            owner=self.user,
            name="Fanpage Fermat",
            kind=PublishChannel.KIND_MANUAL_FB_GROUP,
            link_url="https://facebook.com/fermat",
            target_per_week=3,
            content_brief="Tin tuyển sinh và hoạt động học tập.",
            is_shared=False,
        )
        self.client.force_authenticate(user=self.user)

    def post_chat(self, text, client=None):
        return (client or self.client).post(
            "/api/publishing/assistant/messages/",
            {"message": text},
            format="json",
        )

    def run_agent(self, *args):
        out = io.StringIO()
        call_command("run_publishing_agent", *args, stdout=out)
        return out.getvalue()


class AssistantPermissionAndChatTests(AssistantGd1bBase):
    def test_permission_requires_communication_module_and_isolates_users(self):
        self.client.force_authenticate(user=self.no_module_user)
        for url in [
            "/api/publishing/assistant/messages/",
            "/api/publishing/assistant/rules/",
            "/api/publishing/assistant/jobs/",
            "/api/publishing/assistant/schedules/",
        ]:
            res = self.client.get(url)
            self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN, url)
        res = self.post_chat("giọng nhẹ hơn")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

        # Admin has access even without explicit module.
        self.client.force_authenticate(user=self.admin)
        self.assertEqual(self.client.get("/api/publishing/assistant/schedules/").status_code, status.HTTP_200_OK)

        self.client.force_authenticate(user=self.user)
        self.assertEqual(self.post_chat("giọng nhẹ hơn").status_code, status.HTTP_201_CREATED)
        rule_id = AgentRule.objects.get(user=self.user).id
        job = CoordinatorJob.objects.create(user=self.user, title="Việc của Phương", job_type=CoordinatorJob.TYPE_INBOX_ANALYSIS)
        AgentMessage.objects.create(user=self.user, role="user", content="tin của Phương")

        self.client.force_authenticate(user=self.other_user)
        self.assertEqual(self.client.get("/api/publishing/assistant/rules/").json(), [])
        self.assertEqual(self.client.patch(f"/api/publishing/assistant/rules/{rule_id}/", {"content": "x"}, format="json").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/publishing/assistant/rules/{rule_id}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/publishing/assistant/jobs/{job.id}/").status_code, 404)
        self.assertEqual(self.client.post(f"/api/publishing/assistant/jobs/{job.id}/messages/", {"text": "x"}, format="json").status_code, 404)
        self.assertEqual(self.client.get("/api/publishing/assistant/jobs/").json(), [])
        self.assertEqual(self.client.get("/api/publishing/assistant/messages/").json(), [])

    def test_chat_memory_teach_rules_crud_and_applied_to_next_draft(self):
        with patch("publishing.coordinator.execute_ai_command") as mock_chat_ai:
            mock_chat_ai.return_value = "Chào chị, em sẵn sàng hỗ trợ."
            res = self.post_chat("Tư vấn giúp em tuần này nên đăng gì?")
            self.assertEqual(res.status_code, status.HTTP_201_CREATED)
            self.assertEqual(res.json()["reply"], "Chào chị, em sẵn sàng hỗ trợ.")
            self.assertIn("Tư vấn giúp em tuần này nên đăng gì?", mock_chat_ai.call_args.args[0])

        res = self.post_chat("giọng nhẹ hơn")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.json()["rule"]["content"], "giọng nhẹ hơn")
        res = self.post_chat("bài nào cũng có hotline")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.json()["rule"]["content"], "bài nào cũng có hotline")
        self.assertEqual(AgentRule.objects.filter(user=self.user).count(), 2)

        messages = self.client.get("/api/publishing/assistant/messages/").json()
        self.assertEqual(len(messages), 6)
        self.assertEqual([m["role"] for m in messages], ["user", "assistant", "user", "assistant", "user", "assistant"])
        # Per-user memory.
        self.client.force_authenticate(user=self.other_user)
        self.assertEqual(self.client.get("/api/publishing/assistant/messages/").json(), [])

        self.client.force_authenticate(user=self.user)
        notes = self.client.get("/api/publishing/assistant/rules/").json()
        self.assertEqual(len(notes), 2)
        light_rule = next(r for r in notes if r["content"] == "giọng nhẹ hơn")
        res = self.client.patch(
            f"/api/publishing/assistant/rules/{light_rule['id']}/",
            {"content": "giọng thật nhẹ hơn"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.json()["content"], "giọng thật nhẹ hơn")

        # Manual rule + toggle active.
        res = self.client.post("/api/publishing/assistant/rules/", {"content": "Luôn ghi rõ ngày thi"}, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        manual_id = res.json()["id"]
        res = self.client.patch(f"/api/publishing/assistant/rules/{manual_id}/", {"isActive": False}, format="json")
        self.assertFalse(res.json()["isActive"])

        with patch("publishing.agent.execute_ai_command") as mock_draft_ai:
            mock_draft_ai.return_value = DRAFT_AI_OUTPUT
            res = self.client.post(
                f"/api/publishing/channels/{self.channel.id}/draft/",
                {"draftType": "caption", "topic": "Giới thiệu FIMO"},
                format="json",
            )
            self.assertEqual(res.status_code, status.HTTP_201_CREATED)
            prompt = mock_draft_ai.call_args.args[0]
            self.assertIn("giọng thật nhẹ hơn", prompt)
            self.assertIn("bài nào cũng có hotline", prompt)
            self.assertNotIn("Luôn ghi rõ ngày thi", prompt)

        # Delete a rule; it must disappear and stop applying.
        hotline_rule = next(r for r in notes if r["content"] == "bài nào cũng có hotline")
        self.assertEqual(self.client.delete(f"/api/publishing/assistant/rules/{hotline_rule['id']}/").status_code, 200)
        self.assertFalse(AgentRule.objects.filter(pk=hotline_rule["id"]).exists())

        prompt = build_page_draft_prompt(self.channel, "caption", rules=["giọng thật nhẹ hơn"])
        self.assertIn("QUY TẮC / GHI NHỚ", prompt)
        self.assertIn("giọng thật nhẹ hơn", prompt)


class AssistantJobTests(AssistantGd1bBase):
    def test_long_job_weekly_created_immediately_processed_in_background(self):
        with patch("publishing.agent.execute_ai_command", return_value=DRAFT_AI_OUTPUT) as mock_ai:
            res = self.post_chat("soạn cả tuần cho Fanpage Fermat")
            self.assertEqual(res.status_code, status.HTTP_201_CREATED)
            data = res.json()
            self.assertIn("Đã nhận", data["reply"])
            job_id = data["job"]["id"]
            self.assertEqual(data["job"]["status"], "queued")
            self.assertEqual(len(data["job"]["steps"]), 7)
            self.assertTrue(all(step["status"] == "pending" for step in data["job"]["steps"]))
            # Nothing is generated synchronously and nothing is auto-published.
            self.assertEqual(mock_ai.call_count, 0)
            self.assertEqual(PostPlan.objects.count(), 0)

        with patch("publishing.agent.execute_ai_command", return_value=DRAFT_AI_OUTPUT) as mock_ai:
            out = self.run_agent("--jobs-only")
            # 7 bản nháp, mỗi bản trượt tự chấm checklist (thiếu ngày thi/link form) nên sửa thêm 1 lần.
            self.assertEqual(mock_ai.call_count, 14)
            self.assertIn("jobs_processed", out)

        job = CoordinatorJob.objects.get(pk=job_id)
        self.assertEqual(job.status, CoordinatorJob.STATUS_DONE)
        self.assertTrue(all(step["status"] == "done" for step in job.steps))
        self.assertEqual(PostPlan.objects.count(), 7)
        self.assertTrue(all(p.status == PostPlan.STATUS_DRAFT for p in PostPlan.objects.all()))
        self.assertTrue(all(v.status == PostVariant.STATUS_DRAFT for v in PostVariant.objects.all()))
        self.assertFalse(PostVariant.objects.filter(status=PostVariant.STATUS_PUBLISHED).exists())
        self.assertIn("7 bản nháp", job.result_summary)

        self.assertTrue(
            AgentMessage.objects.filter(user=self.user, role="assistant", kind=AgentMessage.KIND_JOB_UPDATE, job=job).exists()
        )
        notification = WorkspaceNotification.objects.filter(event_key__startswith=f"publishing_agent_job_{job.id}_").first()
        self.assertIsNotNone(notification)
        self.assertIn(f"Phiếu #{job.id}", notification.title)
        self.assertIn(self.user.email, notification.target_emails)
        self.assertFalse(notification.target_modules)
        self.assertFalse(notification_visible_to(notification, self.other_user))

    def test_job_follow_up_adds_instruction_and_creates_draft_without_publishing(self):
        with patch("publishing.agent.execute_ai_command", return_value=DRAFT_AI_OUTPUT):
            res = self.post_chat("soạn cả tuần cho Fanpage Fermat")
            job_id = res.json()["job"]["id"]
            self.run_agent("--jobs-only")
        self.assertEqual(CoordinatorJob.objects.get(pk=job_id).status, CoordinatorJob.STATUS_DONE)
        before_plans = PostPlan.objects.count()

        res = self.client.post(
            f"/api/publishing/assistant/jobs/{job_id}/messages/",
            {"text": "Thêm một bài nhắc lịch thi nữa nhé"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        job = CoordinatorJob.objects.get(pk=job_id)
        self.assertEqual(job.status, CoordinatorJob.STATUS_QUEUED)
        follow_steps = [s for s in job.steps if str(s.get("key", "")).startswith("followup-")]
        self.assertEqual(len(follow_steps), 1)
        self.assertEqual(follow_steps[0]["status"], "pending")
        self.assertIn("Thêm một bài nhắc lịch thi", follow_steps[0]["instruction"])

        with patch("publishing.coordinator.execute_ai_command", return_value=FOLLOW_UP_AI_OUTPUT) as mock_follow_ai:
            self.run_agent("--jobs-only")
            self.assertEqual(mock_follow_ai.call_count, 1)
            self.assertIn("Thêm một bài nhắc lịch thi", mock_follow_ai.call_args.args[0])

        job.refresh_from_db()
        self.assertEqual(job.status, CoordinatorJob.STATUS_DONE)
        self.assertEqual(PostPlan.objects.count(), before_plans + 1)
        new_plan = PostPlan.objects.order_by("-id").first()
        self.assertEqual(new_plan.title, "Nhắc lịch thi")
        self.assertEqual(new_plan.status, PostPlan.STATUS_DRAFT)
        self.assertEqual(new_plan.variants.first().status, PostVariant.STATUS_DRAFT)
        self.assertIn("Đã tạo bản nháp bổ sung", job.steps[-1]["detail"])
        job_messages = self.client.get(f"/api/publishing/assistant/jobs/{job_id}/messages/").json()
        self.assertTrue(any("bản nháp bổ sung" in m["content"] for m in job_messages))

    def test_inbox_job_analyzes_without_replying(self):
        with patch("publishing.agent.execute_ai_command", return_value=INBOX_AI_OUTPUT) as mock_ai:
            res = self.post_chat("phân tích bình luận: Hay quá! Cho hỏi lịch thi thế nào?")
            self.assertEqual(res.status_code, status.HTTP_201_CREATED)
            job_id = res.json()["job"]["id"]
            self.assertEqual(res.json()["job"]["jobType"], "inbox_analysis")
            self.assertEqual(mock_ai.call_count, 0)
            self.assertEqual(SocialInboxItem.objects.count(), 0)

            self.run_agent("--jobs-only")
            self.assertEqual(mock_ai.call_count, 1)

        job = CoordinatorJob.objects.get(pk=job_id)
        self.assertEqual(job.status, CoordinatorJob.STATUS_DONE)
        self.assertEqual(SocialInboxItem.objects.count(), 1)
        item = SocialInboxItem.objects.first()
        self.assertEqual(item.summary, "Phụ huynh khen và hỏi lịch thi.")
        self.assertEqual(item.flags, ["praise", "needs_action"])
        self.assertEqual(item.status, SocialInboxItem.STATUS_OPEN)
        self.assertIn("Không tự trả lời bình luận", job.result_summary)
        self.assertEqual(PostPlan.objects.count(), 0)

        # Missing pasted content -> no job, asks user to paste text.
        before_jobs = CoordinatorJob.objects.count()
        res = self.post_chat("phân tích bình luận")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertIsNone(res.json()["job"])
        self.assertEqual(CoordinatorJob.objects.count(), before_jobs)


class AssistantScheduleTests(AssistantGd1bBase):
    def test_schedule_from_chat_default_and_crud(self):
        res = self.client.get("/api/publishing/assistant/schedules/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        rows = res.json()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]["isDefault"])
        self.assertEqual(rows[0]["timeOfDay"], "08:00")
        self.assertEqual(rows[0]["scheduleType"], "daily")
        self.assertEqual(rows[0]["action"], "check_missed_posts")

        res = self.post_chat("8h sáng thứ 2 nhắc tôi kế hoạch tuần")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertIn("Đã đặt lịch", res.json()["reply"])
        schedule = AgentSchedule.objects.get(pk=res.json()["schedule"]["id"])
        self.assertEqual(schedule.title, "Kế hoạch tuần")
        self.assertEqual(schedule.schedule_type, AgentSchedule.TYPE_WEEKLY)
        self.assertEqual(schedule.weekday, 0)
        self.assertEqual(schedule.time_of_day, time(8, 0))
        self.assertEqual(schedule.action, AgentSchedule.ACTION_REMINDER)
        self.assertFalse(schedule.is_default)

        rows = self.client.get("/api/publishing/assistant/schedules/").json()
        self.assertEqual(len(rows), 2)
        custom = next(r for r in rows if not r["isDefault"])
        self.assertEqual(custom["weekdayLabel"], "hằng tuần vào Thứ 2")

        # Pause.
        res = self.client.patch(
            f"/api/publishing/assistant/schedules/{custom['id']}/",
            {"isActive": False},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(res.json()["isActive"])
        self.assertFalse(AgentSchedule.objects.get(pk=custom["id"]).is_active)
        # Edit time.
        res = self.client.patch(
            f"/api/publishing/assistant/schedules/{custom['id']}/",
            {"timeOfDay": "09:30", "isActive": True},
            format="json",
        )
        self.assertEqual(res.json()["timeOfDay"], "09:30")
        self.assertTrue(res.json()["isActive"])
        # Delete (soft) -> hidden from list.
        self.assertEqual(self.client.delete(f"/api/publishing/assistant/schedules/{custom['id']}/").status_code, 200)
        self.assertEqual(len(self.client.get("/api/publishing/assistant/schedules/").json()), 1)
        self.assertIsNotNone(AgentSchedule.objects.get(pk=custom["id"]).deleted_at)

        # Deleting the default is not undone by ensure_default_schedule.
        default_id = rows[0]["id"]
        self.assertEqual(self.client.delete(f"/api/publishing/assistant/schedules/{default_id}/").status_code, 200)
        self.assertEqual(self.client.get("/api/publishing/assistant/schedules/").json(), [])
        self.assertEqual(AgentSchedule.objects.filter(user=self.user, is_default=True).count(), 1)

        # Invalid time is rejected.
        res = self.client.post("/api/publishing/assistant/schedules/", {"title": "X", "timeOfDay": "25:99"}, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

    def test_management_command_runs_due_reminder_and_missed_posts_once_per_day(self):
        res = self.post_chat("8h sáng thứ 2 nhắc tôi kế hoạch tuần")
        custom_id = res.json()["schedule"]["id"]
        default_id = AgentSchedule.objects.get(user=self.user, is_default=True).id
        tz = timezone.get_current_timezone()
        today = timezone.localdate()
        monday = today - timedelta(days=today.weekday())
        monday_early = timezone.make_aware(datetime.combine(monday, time(7, 59)), tz)
        monday_due = timezone.make_aware(datetime.combine(monday, time(8, 5)), tz)

        # Before 08:00 nothing runs.
        self.run_agent("--now", monday_early.isoformat())
        self.assertIsNone(AgentSchedule.objects.get(pk=custom_id).last_run_at)
        self.assertIsNone(AgentSchedule.objects.get(pk=default_id).last_run_at)

        self.run_agent("--now", monday_due.isoformat())
        self.assertIsNotNone(AgentSchedule.objects.get(pk=custom_id).last_run_at)
        self.assertIsNotNone(AgentSchedule.objects.get(pk=default_id).last_run_at)

        reminder = WorkspaceNotification.objects.filter(event_key__startswith=f"publishing_schedule_reminder_{custom_id}_").first()
        self.assertIsNotNone(reminder)
        self.assertIn("Kế hoạch tuần", reminder.title)
        self.assertIn("kế hoạch tuần", reminder.message)
        self.assertIn(self.user.email, reminder.target_emails)

        digest = WorkspaceNotification.objects.filter(event_key__startswith=f"publishing_schedule_digest_{default_id}_").first()
        self.assertIsNotNone(digest)
        self.assertIn("Nhắc sót bài đăng", digest.title)
        # Existing schedule alerts also notify the channel owner about overdue posts.
        overdue_notice = WorkspaceNotification.objects.filter(
            event_key__startswith=f"publishing_schedule_{self.channel.id}_"
        ).first()
        self.assertIsNotNone(overdue_notice)
        self.assertIn("Sót", overdue_notice.title)

        chat_messages = list(
            AgentMessage.objects.filter(user=self.user, kind=AgentMessage.KIND_SCHEDULE).values_list("content", flat=True)
        )
        self.assertTrue(any("Nhắc định kỳ — Nhắc sót bài đăng" in m for m in chat_messages))
        self.assertTrue(any("Kế hoạch tuần" in m for m in chat_messages))

        # Running again the same day does not duplicate.
        message_count = AgentMessage.objects.filter(user=self.user, kind=AgentMessage.KIND_SCHEDULE).count()
        digest_count = WorkspaceNotification.objects.filter(event_key__startswith=f"publishing_schedule_digest_{default_id}_").count()
        self.run_agent("--now", monday_due.isoformat())
        self.assertEqual(AgentMessage.objects.filter(user=self.user, kind=AgentMessage.KIND_SCHEDULE).count(), message_count)
        self.assertEqual(
            WorkspaceNotification.objects.filter(event_key__startswith=f"publishing_schedule_digest_{default_id}_").count(),
            digest_count,
        )


class PendingDraftNotificationTests(AssistantGd1bBase):
    def test_draft_submit_notifies_workspace_pending_draft(self):
        plan = PostPlan.objects.create(
            title="Bài chờ duyệt",
            base_content="Nội dung bài",
            creator=self.user,
            status=PostPlan.STATUS_DRAFT,
        )
        PostVariant.objects.create(
            plan=plan,
            channel=self.channel,
            title="Bài chờ duyệt",
            content="Nội dung bài",
            status=PostVariant.STATUS_DRAFT,
        )
        res = self.client.post(f"/api/publishing/drafts/{plan.id}/submit/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        notification = WorkspaceNotification.objects.filter(
            event_key__startswith=f"publishing_pending_draft_{plan.id}_pending_"
        ).first()
        self.assertIsNotNone(notification)
        self.assertIn("nháp chờ duyệt", notification.title.lower())
        self.assertIn(self.user.email, notification.target_emails)
        self.assertFalse(notification.target_modules)


class ReviewFixTests(AssistantGd1bBase):
    def test_rule_attempt_not_saved_and_ai_claim_guard(self):
        before = AgentRule.objects.count()
        with patch("publishing.coordinator.execute_ai_command") as mock_ai:
            res = self.post_chat("Nhớ kiểm tra lại tên trường giúp em")
            self.assertEqual(res.status_code, status.HTTP_201_CREATED)
            self.assertIn("chưa lưu", res.json()["reply"].lower())
            self.assertEqual(mock_ai.call_count, 0)
        self.assertEqual(AgentRule.objects.count(), before)

        # Dù AI trả lời như đã nhớ, hệ thống không được để tin là đã lưu.
        with patch(
            "publishing.coordinator.execute_ai_command",
            return_value="Dạ em đã ghi nhớ quy tắc này rồi ạ.",
        ):
            res = self.post_chat("Em tư vấn giúp chị hôm nay nên đăng gì?")
            self.assertEqual(res.status_code, status.HTTP_201_CREATED)
            self.assertIn("chưa lưu", res.json()["reply"].lower())
            self.assertNotIn("đã ghi nhớ", res.json()["reply"].lower())
        self.assertEqual(AgentRule.objects.count(), before)

    def test_follow_up_edits_existing_draft_in_place(self):
        with patch("publishing.agent.execute_ai_command", return_value=DRAFT_AI_OUTPUT):
            res = self.post_chat("soạn cả tuần cho Fanpage Fermat")
            job_id = res.json()["job"]["id"]
            self.run_agent("--jobs-only")
        job = CoordinatorJob.objects.get(pk=job_id)
        plan_ids = list(job.result["plan_ids"])
        target_id = plan_ids[1]
        before_plans = PostPlan.objects.count()

        res = self.client.post(
            f"/api/publishing/assistant/jobs/{job_id}/messages/",
            {"text": "Sửa bài thứ 2 ngắn hơn nhé"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        edit_ai_output = json.dumps({
            "reply": "Em đã sửa bài thứ 2 ngắn gọn hơn.",
            "edits": [{
                "plan_id": target_id,
                "title": "Bài 2 ngắn gọn",
                "caption": "Nội dung ngắn hơn hẳn cho bài thứ 2.",
                "reel_script": "",
            }],
            "title": "",
            "caption": "",
            "reel_script": "",
        }, ensure_ascii=False)
        with patch("publishing.coordinator.execute_ai_command", return_value=edit_ai_output) as mock_ai:
            self.run_agent("--jobs-only")
            prompt = mock_ai.call_args.args[0]
            self.assertIn(f"Nháp #{target_id}", prompt)
            self.assertIn("Sửa bài thứ 2", prompt)

        self.assertEqual(PostPlan.objects.count(), before_plans)
        target = PostPlan.objects.get(pk=target_id)
        self.assertEqual(target.title, "Bài 2 ngắn gọn")
        self.assertEqual(target.base_content, "Nội dung ngắn hơn hẳn cho bài thứ 2.")
        self.assertEqual(target.status, PostPlan.STATUS_DRAFT)
        variant = target.variants.first()
        self.assertEqual(variant.content, "Nội dung ngắn hơn hẳn cho bài thứ 2.")
        self.assertEqual(variant.status, PostVariant.STATUS_DRAFT)
        untouched = PostPlan.objects.get(pk=plan_ids[0])
        self.assertTrue(untouched.base_content.startswith("Nội dung nháp có hotline 1900. Đăng ký ngay hôm nay!"))
        job.refresh_from_db()
        self.assertEqual(job.status, CoordinatorJob.STATUS_DONE)
        self.assertIn(target_id, job.result.get("edited_plan_ids") or [])
        self.assertIn("Đã sửa bản nháp", job.steps[-1]["detail"])

    def test_follow_up_top_level_caption_with_edit_instruction_edits_target(self):
        with patch("publishing.agent.execute_ai_command", return_value=DRAFT_AI_OUTPUT):
            res = self.post_chat("soạn cả tuần cho Fanpage Fermat")
            job_id = res.json()["job"]["id"]
            self.run_agent("--jobs-only")
        job = CoordinatorJob.objects.get(pk=job_id)
        plan_ids = list(job.result["plan_ids"])
        target_id = plan_ids[1]
        before_plans = PostPlan.objects.count()
        self.client.post(
            f"/api/publishing/assistant/jobs/{job_id}/messages/",
            {"text": "sửa bài thứ 2 ngắn hơn"},
            format="json",
        )
        follow_ai_output = json.dumps({
            "reply": "Em rút gọn bài 2.",
            "title": "Bài 2 rút gọn",
            "caption": "Bản ngắn gọn cho bài thứ 2.",
            "reel_script": "",
        }, ensure_ascii=False)
        with patch("publishing.coordinator.execute_ai_command", return_value=follow_ai_output):
            self.run_agent("--jobs-only")
        self.assertEqual(PostPlan.objects.count(), before_plans)
        target = PostPlan.objects.get(pk=target_id)
        self.assertEqual(target.title, "Bài 2 rút gọn")
        self.assertEqual(target.base_content, "Bản ngắn gọn cho bài thứ 2.")
        self.assertEqual(target.status, PostPlan.STATUS_DRAFT)
        self.assertEqual(target.variants.first().content, "Bản ngắn gọn cho bài thứ 2.")

    def test_resubmit_notification_not_swallowed_and_targeted(self):
        plan = PostPlan.objects.create(
            title="Bài gửi lại",
            base_content="Nội dung",
            creator=self.user,
            status=PostPlan.STATUS_DRAFT,
        )
        PostVariant.objects.create(
            plan=plan,
            channel=self.channel,
            title="Bài gửi lại",
            content="Nội dung",
            status=PostVariant.STATUS_DRAFT,
        )
        self.assertEqual(self.client.post(f"/api/publishing/drafts/{plan.id}/submit/").status_code, 200)
        self.assertEqual(self.client.post(f"/api/publishing/drafts/{plan.id}/submit/").status_code, 200)
        notes = list(WorkspaceNotification.objects.filter(
            event_key__startswith=f"publishing_pending_draft_{plan.id}_pending_"
        ))
        self.assertEqual(len(notes), 2)
        self.assertEqual(len({n.event_key for n in notes}), 2)
        for note in notes:
            self.assertFalse(note.target_modules)
            self.assertTrue(notification_visible_to(note, self.user))
            self.assertFalse(notification_visible_to(note, self.other_user))

    def test_cancel_does_not_overwrite_done_and_works_conditionally(self):
        done_job = CoordinatorJob.objects.create(
            user=self.user,
            title="Đã xong",
            job_type=CoordinatorJob.TYPE_INBOX_ANALYSIS,
            status=CoordinatorJob.STATUS_DONE,
            result_summary="xong",
        )
        res = self.client.post(f"/api/publishing/assistant/jobs/{done_job.id}/cancel/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        done_job.refresh_from_db()
        self.assertEqual(done_job.status, CoordinatorJob.STATUS_DONE)
        self.assertEqual(done_job.result_summary, "xong")

        queued_job = CoordinatorJob.objects.create(
            user=self.user,
            title="Đang chờ",
            job_type=CoordinatorJob.TYPE_INBOX_ANALYSIS,
            status=CoordinatorJob.STATUS_QUEUED,
        )
        res = self.client.post(f"/api/publishing/assistant/jobs/{queued_job.id}/cancel/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        queued_job.refresh_from_db()
        self.assertEqual(queued_job.status, CoordinatorJob.STATUS_CANCELLED)

    def test_worker_cancelled_mid_run_is_not_overwritten(self):
        job = CoordinatorJob.objects.create(
            user=self.user,
            title="Phân tích bình luận",
            job_type=CoordinatorJob.TYPE_INBOX_ANALYSIS,
            status=CoordinatorJob.STATUS_QUEUED,
            payload={"text": "Hay quá!"},
            steps=[
                {"key": "split", "label": "Tách", "status": "pending", "detail": ""},
                {"key": "analyze", "label": "Phân tích", "status": "pending", "detail": ""},
            ],
        )

        def cancel_mid_run(job_obj, step, user_obj):
            CoordinatorJob.objects.filter(pk=job_obj.pk).update(
                status=CoordinatorJob.STATUS_CANCELLED,
                completed_at=timezone.now(),
                result_summary="Phiếu đã hủy.",
            )
            return "đã chạy"

        with patch("publishing.coordinator._execute_inbox_step", side_effect=cancel_mid_run):
            self.run_agent("--jobs-only")
        job.refresh_from_db()
        self.assertEqual(job.status, CoordinatorJob.STATUS_CANCELLED)
        self.assertEqual(job.result_summary, "Phiếu đã hủy.")
        self.assertFalse(
            AgentMessage.objects.filter(job=job, kind=AgentMessage.KIND_JOB_UPDATE).exists()
        )
        self.assertFalse(
            WorkspaceNotification.objects.filter(event_key__startswith=f"publishing_agent_job_{job.id}_").exists()
        )

    def test_worker_no_duplicate_run_and_recovers_stale_running(self):
        running_job = CoordinatorJob.objects.create(
            user=self.user,
            title="Đang chạy",
            job_type=CoordinatorJob.TYPE_INBOX_ANALYSIS,
            status=CoordinatorJob.STATUS_RUNNING,
            payload={"text": "Hay quá!"},
            steps=[
                {"key": "split", "label": "Tách", "status": "running", "detail": ""},
                {"key": "analyze", "label": "Phân tích", "status": "pending", "detail": ""},
                {"key": "summarize", "label": "Tổng hợp", "status": "pending", "detail": ""},
            ],
        )
        # Một worker khác không được chạy trùng phiếu đang RUNNING còn mới.
        with patch("publishing.coordinator.execute_ai_command") as mock_ai:
            self.run_agent("--jobs-only")
            self.assertEqual(mock_ai.call_count, 0)
        running_job.refresh_from_db()
        self.assertEqual(running_job.status, CoordinatorJob.STATUS_RUNNING)

        # Worker crash: phiếu RUNNING quá hạn được thu hồi và chạy tiếp (step running -> pending).
        CoordinatorJob.objects.filter(pk=running_job.pk).update(
            updated_at=timezone.now() - timedelta(minutes=30)
        )
        with patch("publishing.agent.execute_ai_command", return_value=INBOX_AI_OUTPUT) as mock_ai:
            self.run_agent("--jobs-only")
            self.assertEqual(mock_ai.call_count, 1)
        running_job.refresh_from_db()
        self.assertEqual(running_job.status, CoordinatorJob.STATUS_DONE)
        self.assertTrue(all(step["status"] == "done" for step in running_job.steps))

        # Hai tham chiếu cùng một phiếu QUEUED: chỉ một worker nhận được (claim có điều kiện).
        dup_job = CoordinatorJob.objects.create(
            user=self.user,
            title="Không chạy trùng",
            job_type=CoordinatorJob.TYPE_INBOX_ANALYSIS,
            status=CoordinatorJob.STATUS_QUEUED,
            payload={"text": "Hay quá!"},
            steps=[
                {"key": "split", "label": "Tách", "status": "pending", "detail": ""},
                {"key": "analyze", "label": "Phân tích", "status": "pending", "detail": ""},
            ],
        )
        second_ref = CoordinatorJob.objects.get(pk=dup_job.pk)
        calls = {"count": 0}

        def fake_step(job_obj, step, user_obj):
            calls["count"] += 1
            if calls["count"] == 1:
                # Worker thứ hai cố nhận cùng phiếu từ tham chiếu cũ -> claim thất bại.
                coordinator.process_job(second_ref)
            return "ok"

        with patch("publishing.coordinator._execute_inbox_step", side_effect=fake_step):
            coordinator.process_pending_jobs()
        self.assertEqual(calls["count"], 2)
        dup_job.refresh_from_db()
        self.assertEqual(dup_job.status, CoordinatorJob.STATUS_DONE)

    def test_assistant_message_500_hides_exception(self):
        with patch(
            "publishing.views.handle_assistant_message",
            side_effect=RuntimeError("secret-db-detail-xyz"),
        ):
            res = self.post_chat("Xin chào")
        self.assertEqual(res.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        body = res.json()
        self.assertNotIn("secret-db-detail-xyz", body["error"])
        self.assertEqual(body["error"], "Không xử lý được tin nhắn lúc này, chị thử lại sau.")

    def test_owner_rules_priority_and_string_false_bool_parsing(self):
        owner_rule = AgentRule.objects.create(user=self.other_user, content="giọng trang trọng hơn")
        composer_rule = AgentRule.objects.create(user=self.user, content="giọng nhẹ hơn")
        self.channel.owner = self.other_user
        self.channel.save(update_fields=["owner"])
        rules = get_agent_rules(self.user, self.channel)
        self.assertEqual(rules, [owner_rule.content, composer_rule.content])
        with patch("publishing.agent.execute_ai_command", return_value=DRAFT_AI_OUTPUT) as mock_draft_ai:
            generate_page_draft(self.channel, self.user, "caption", topic="Giới thiệu")
            prompt = mock_draft_ai.call_args.args[0]
            self.assertLess(prompt.index(owner_rule.content), prompt.index(composer_rule.content))
            self.assertIn("quy tắc của chủ kênh đứng trước", prompt)

        rule = AgentRule.objects.create(user=self.user, content="Quy tắc bool")
        res = self.client.patch(
            f"/api/publishing/assistant/rules/{rule.id}/",
            {"isActive": "false"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(res.json()["isActive"])
        rule.refresh_from_db()
        self.assertFalse(rule.is_active)
        res = self.client.patch(
            f"/api/publishing/assistant/rules/{rule.id}/",
            {"isActive": "true"},
            format="json",
        )
        self.assertTrue(res.json()["isActive"])

        schedule = AgentSchedule.objects.create(
            user=self.user, title="Lịch bool", time_of_day=time(8, 0), is_default=False
        )
        res = self.client.patch(
            f"/api/publishing/assistant/schedules/{schedule.id}/",
            {"isActive": "false"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertFalse(res.json()["isActive"])
        schedule.refresh_from_db()
        self.assertFalse(schedule.is_active)
        res = self.client.post(
            "/api/publishing/assistant/schedules/",
            {"title": "Lịch tắt", "timeOfDay": "08:00", "isActive": "false"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertFalse(res.json()["isActive"])


class AssistantRetryIdempotencyTests(AssistantGd1bBase):
    """Client gửi lại cùng clientRequestId sau khi mất phản hồi: không tạo trùng."""

    def post_chat_with_id(self, text, request_id, client=None):
        return (client or self.client).post(
            "/api/publishing/assistant/messages/",
            {"message": text, "clientRequestId": request_id},
            format="json",
        )

    def test_retry_lost_response_creates_one_job_and_one_turn(self):
        text = "soạn cả tuần cho Fanpage Fermat"
        first = self.post_chat_with_id(text, "retry-job-1")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        second = self.post_chat_with_id(text, "retry-job-1")
        self.assertEqual(second.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second.json()["job"]["id"], first.json()["job"]["id"])
        self.assertEqual(second.json()["assistantMessage"]["id"], first.json()["assistantMessage"]["id"])
        self.assertEqual(second.json()["userMessage"]["id"], first.json()["userMessage"]["id"])
        self.assertEqual(CoordinatorJob.objects.count(), 1)
        self.assertEqual(AgentMessage.objects.filter(user=self.user).count(), 2)
        self.assertEqual(len(first.json()["job"]["steps"]), 7)

        # Thử lại lần nữa vẫn chỉ một phiếu.
        third = self.post_chat_with_id(text, "retry-job-1")
        self.assertEqual(third.json()["job"]["id"], first.json()["job"]["id"])
        self.assertEqual(CoordinatorJob.objects.count(), 1)
        self.assertEqual(AgentMessage.objects.filter(user=self.user).count(), 2)

    def test_retry_schedule_does_not_duplicate(self):
        self.client.get("/api/publishing/assistant/schedules/")  # tạo lịch mặc định
        text = "8h sáng thứ 2 nhắc tôi kế hoạch tuần"
        first = self.post_chat_with_id(text, "retry-schedule-1")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertIsNotNone(first.json()["schedule"])
        second = self.post_chat_with_id(text, "retry-schedule-1")
        self.assertEqual(second.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second.json()["schedule"]["id"], first.json()["schedule"]["id"])
        self.assertEqual(
            AgentSchedule.objects.filter(user=self.user, is_default=False).count(), 1
        )
        self.assertEqual(AgentMessage.objects.filter(user=self.user).count(), 2)

    def test_retry_rule_and_chat_reply_reused_without_duplicates(self):
        first = self.post_chat_with_id("giọng nhẹ hơn", "retry-rule-1")
        second = self.post_chat_with_id("giọng nhẹ hơn", "retry-rule-1")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second.json()["rule"]["id"], first.json()["rule"]["id"])
        self.assertEqual(AgentRule.objects.filter(user=self.user).count(), 1)
        self.assertEqual(AgentMessage.objects.filter(user=self.user).count(), 2)

        with patch(
            "publishing.coordinator.execute_ai_command", return_value="Em chào chị, em sẵn sàng."
        ) as mock_ai:
            res1 = self.post_chat_with_id("chào em", "retry-chat-1")
            res2 = self.post_chat_with_id("chào em", "retry-chat-1")
            self.assertEqual(mock_ai.call_count, 1)
        self.assertEqual(res1.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res2.json()["assistantMessage"]["id"], res1.json()["assistantMessage"]["id"])
        self.assertEqual(res2.json()["reply"], "Em chào chị, em sẵn sàng.")
        # 2 tin của lượt dạy quy tắc + 2 tin của lượt chat, không nhân đôi.
        self.assertEqual(AgentMessage.objects.filter(user=self.user).count(), 4)

    def test_retry_job_follow_up_does_not_duplicate_step_or_message(self):
        with patch("publishing.agent.execute_ai_command", return_value=DRAFT_AI_OUTPUT):
            res = self.post_chat("soạn cả tuần cho Fanpage Fermat")
            job_id = res.json()["job"]["id"]
            self.run_agent("--jobs-only")
        job = CoordinatorJob.objects.get(pk=job_id)
        messages_before = AgentMessage.objects.filter(user=self.user, job=job).count()
        steps_before = len(job.steps)

        url = f"/api/publishing/assistant/jobs/{job_id}/messages/"
        first = self.client.post(url, {"text": "Thêm bài", "clientRequestId": "retry-follow-1"}, format="json")
        second = self.client.post(url, {"text": "Thêm bài", "clientRequestId": "retry-follow-1"}, format="json")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second.json()["ack"]["id"], first.json()["ack"]["id"])
        job.refresh_from_db()
        self.assertEqual(len(job.steps), steps_before + 1)
        self.assertEqual(
            AgentMessage.objects.filter(user=self.user, job=job).count(), messages_before + 2
        )

    def test_different_request_ids_and_users_are_separate(self):
        r1 = self.post_chat_with_id("soạn cả tuần cho Fanpage Fermat", "retry-sep-1")
        r2 = self.post_chat_with_id("soạn cả tuần cho Fanpage Fermat", "retry-sep-2")
        self.assertNotEqual(r1.json()["job"]["id"], r2.json()["job"]["id"])
        self.assertEqual(CoordinatorJob.objects.filter(user=self.user).count(), 2)

        other = APIClient()
        other.force_authenticate(user=self.other_user)
        r_other = self.post_chat_with_id("giọng nhẹ hơn", "retry-sep-1", client=other)
        self.assertEqual(r_other.status_code, status.HTTP_201_CREATED)
        self.assertEqual(AgentRule.objects.filter(user=self.other_user).count(), 1)
        own_rule = self.post_chat_with_id("giọng nhẹ hơn", "retry-sep-user-rule")
        self.assertNotEqual(r_other.json()["rule"]["id"], own_rule.json()["rule"]["id"])

    def test_in_flight_or_stale_request_log(self):
        AssistantRequestLog.objects.create(
            user=self.user, scope="assistant", request_id="retry-inflight", response={}
        )
        res = self.post_chat_with_id("giọng nhẹ hơn", "retry-inflight")
        self.assertEqual(res.status_code, status.HTTP_409_CONFLICT)
        self.assertEqual(AgentRule.objects.filter(user=self.user).count(), 0)
        self.assertEqual(AgentMessage.objects.filter(user=self.user).count(), 0)

        # Quá hạn xử lý (vd tiến trình chết) thì cho phép xử lý lại.
        AssistantRequestLog.objects.filter(request_id="retry-inflight").update(
            created_at=timezone.now() - timedelta(minutes=5)
        )
        res = self.post_chat_with_id("giọng nhẹ hơn", "retry-inflight")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(AgentRule.objects.filter(user=self.user).count(), 1)


class ReviewRound3FixTests(AssistantGd1bBase):
    """Sửa lỗi review vòng 3: race steps, ghi log nguyên tử, nhận diện câu, quyền kênh."""

    def test_followup_merges_live_steps_and_is_not_overwritten_by_stale_object(self):
        job = CoordinatorJob.objects.create(
            user=self.user,
            title="Phân tích bình luận",
            job_type=CoordinatorJob.TYPE_INBOX_ANALYSIS,
            status=CoordinatorJob.STATUS_RUNNING,
            payload={"text": "Hay quá!"},
            steps=[
                {"key": "split", "label": "Tách", "status": "running", "detail": ""},
                {"key": "analyze", "label": "Phân tích", "status": "pending", "detail": ""},
            ],
        )
        # Giả lập worker vừa ghi tiến độ mới trong lúc người dùng còn giữ bản cũ `stale`.
        stale = CoordinatorJob.objects.get(pk=job.pk)
        CoordinatorJob.objects.filter(pk=job.pk).update(
            steps=[
                {"key": "split", "label": "Tách", "status": "done", "detail": "xong"},
                {"key": "analyze", "label": "Phân tích", "status": "done", "detail": "xong"},
            ]
        )
        coordinator.add_message_to_job(self.user, stale, "Thêm bài nhắc lịch thi")
        stale.refresh_from_db()
        keys = [step["key"] for step in stale.steps]
        self.assertEqual(keys, ["split", "analyze", "followup-2"])
        self.assertEqual([step["status"] for step in stale.steps], ["done", "done", "pending"])
        self.assertEqual(stale.status, CoordinatorJob.STATUS_RUNNING)

    def test_followup_while_running_is_processed_and_requeued_after_done(self):
        job = CoordinatorJob.objects.create(
            user=self.user,
            title="Phân tích bình luận",
            job_type=CoordinatorJob.TYPE_INBOX_ANALYSIS,
            status=CoordinatorJob.STATUS_QUEUED,
            payload={"text": "Hay quá!"},
            steps=[
                {"key": "split", "label": "Tách", "status": "pending", "detail": ""},
                {"key": "analyze", "label": "Phân tích", "status": "pending", "detail": ""},
            ],
        )

        def mid_run_inbox(job_obj, step, user_obj):
            if step["key"] == "split":
                coordinator.add_message_to_job(self.user, job_obj, "Thêm bài nhắc lịch thi")
            return "đã xong"

        def follow_up(job_obj, step, user_obj):
            return "đã làm theo chỉ đạo"

        with patch("publishing.coordinator._execute_inbox_step", side_effect=mid_run_inbox), patch(
            "publishing.coordinator._execute_follow_up_step", side_effect=follow_up
        ):
            coordinator.process_job(job)
        job.refresh_from_db()
        self.assertEqual(job.status, CoordinatorJob.STATUS_DONE)
        self.assertEqual([step["status"] for step in job.steps], ["done", "done", "done"])
        self.assertTrue(job.steps[-1]["key"].startswith("followup-"))
        self.assertEqual(job.steps[-1]["detail"], "đã làm theo chỉ đạo")

        # Gửi chỉ đạo sau khi phiếu đã xong: requeue và bước mới được chạy lại.
        coordinator.add_message_to_job(self.user, job, "Sửa lại bài")
        job.refresh_from_db()
        self.assertEqual(job.status, CoordinatorJob.STATUS_QUEUED)
        self.assertEqual(job.steps[-1]["status"], "pending")
        with patch("publishing.coordinator._execute_follow_up_step", return_value="đã sửa"):
            coordinator.process_pending_jobs()
        job.refresh_from_db()
        self.assertEqual(job.status, CoordinatorJob.STATUS_DONE)
        self.assertEqual(job.steps[-1]["detail"], "đã sửa")

    def test_teach_rule_does_not_save_agreement(self):
        self.assertIsNone(coordinator.detect_teach_rule("Đúng rồi, cảm ơn em"))
        with patch(
            "publishing.coordinator.execute_ai_command", return_value="Dạ, có gì chị cứ nhắn em."
        ) as mock_ai:
            res = self.post_chat("Đúng rồi, cảm ơn em")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(mock_ai.call_count, 1)
        self.assertIsNone(res.json()["rule"])
        self.assertEqual(AgentRule.objects.filter(user=self.user).count(), 0)
        self.assertNotIn("chưa lưu", res.json()["reply"].lower())

    def test_schedule_command_does_not_treat_weekly_job_as_schedule(self):
        self.assertIsNone(coordinator.parse_schedule_command("Soạn cả tuần bài nhắc thi thứ 7"))
        res = self.post_chat("Soạn cả tuần bài nhắc thi thứ 7")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertIsNone(res.json()["schedule"])
        self.assertIsNotNone(res.json()["job"])
        self.assertEqual(res.json()["job"]["jobType"], CoordinatorJob.TYPE_WEEKLY_DRAFTS)
        self.assertEqual(AgentSchedule.objects.filter(user=self.user, is_default=False).count(), 0)

    def test_assistant_turn_records_and_log_commit_atomically(self):
        real_save_message = coordinator.save_message
        calls = {"count": 0}

        def flaky_save_message(*args, **kwargs):
            calls["count"] += 1
            if calls["count"] == 2:
                raise RuntimeError("lỗi giữa chừng sau khi tạo lịch")
            return real_save_message(*args, **kwargs)

        text = "8h sáng thứ 2 nhắc tôi kế hoạch tuần"
        with patch("publishing.coordinator.save_message", side_effect=flaky_save_message):
            failed = self.client.post(
                "/api/publishing/assistant/messages/",
                {"message": text, "clientRequestId": "atomic-schedule-1"},
                format="json",
            )
        self.assertEqual(failed.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        self.assertEqual(AgentSchedule.objects.filter(user=self.user, is_default=False).count(), 0)
        self.assertEqual(AgentMessage.objects.filter(user=self.user).count(), 0)
        self.assertFalse(AssistantRequestLog.objects.filter(request_id="atomic-schedule-1").exists())

        # Thử lại sau lỗi giữa chừng: chỉ một lịch, một cặp tin.
        retried = self.client.post(
            "/api/publishing/assistant/messages/",
            {"message": text, "clientRequestId": "atomic-schedule-1"},
            format="json",
        )
        self.assertEqual(retried.status_code, status.HTTP_201_CREATED)
        self.assertEqual(AgentSchedule.objects.filter(user=self.user, is_default=False).count(), 1)
        self.assertEqual(AgentMessage.objects.filter(user=self.user).count(), 2)

    def test_slow_stale_worker_cannot_commit_after_takeover(self):
        stale_log = AssistantRequestLog.objects.create(
            user=self.user, scope=AssistantRequestLog.SCOPE_ASSISTANT,
            request_id="slow-takeover", response={},
        )
        stale_token = stale_log.created_at
        AssistantRequestLog.objects.filter(pk=stale_log.pk).update(
            created_at=timezone.now() - timedelta(minutes=5)
        )
        stale_log.refresh_from_db()

        res = self.client.post(
            "/api/publishing/assistant/messages/",
            {"message": "giọng nhẹ hơn", "clientRequestId": "slow-takeover"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        # Tiến trình chậm cũ (token cũ) tỉnh dậy ghi kết quả: phải bị chặn, không sinh trùng.
        late_result = coordinator.handle_assistant_message(
            self.user, "giọng nhẹ hơn", request_log=stale_log
        )
        self.assertIsNone(late_result)
        self.assertEqual(AgentRule.objects.filter(user=self.user).count(), 1)
        self.assertEqual(AgentMessage.objects.filter(user=self.user).count(), 2)
        self.assertNotEqual(stale_log.created_at, stale_token)

    def test_context_pending_drafts_count_respects_channel_access(self):
        other_channel = PublishChannel.objects.create(
            owner=self.other_user,
            name="Page nguoi khac",
            kind=PublishChannel.KIND_MANUAL_FB_GROUP,
            link_url="https://facebook.com/other",
            is_shared=False,
        )
        hidden_plan = PostPlan.objects.create(
            title="Nháp kín", base_content="x", creator=self.other_user,
            status=PostPlan.STATUS_PENDING_APPROVAL,
        )
        PostVariant.objects.create(plan=hidden_plan, channel=other_channel, content="x")
        shared_plan = PostPlan.objects.create(
            title="Nháp chung", base_content="y", creator=self.other_user,
            status=PostPlan.STATUS_PENDING_APPROVAL,
        )
        PostVariant.objects.create(plan=shared_plan, channel=self.channel, content="y")

        with patch(
            "publishing.coordinator.execute_ai_command", return_value="ok"
        ) as mock_ai:
            self.post_chat("Tư vấn giúp em hôm nay đăng gì")
        prompt = mock_ai.call_args.args[0]
        self.assertIn("Số nháp đang chờ duyệt: 1", prompt)
