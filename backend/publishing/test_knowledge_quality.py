"""Tests: nạp kho kiến thức vào Agent truyền thông, tự chấm checklist chất lượng,
kịch bản video qua chat (phiếu 30/12/2026)."""

from __future__ import annotations

import json
import re
from unittest.mock import patch

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from authentication.models import UserProfile
from .agent import (
    approval_content_issues,
    generate_page_draft,
    set_content_variables,
)
from .knowledge import (
    KNOWLEDGE_DIR,
    TASK_COMMENT_REPLY,
    TASK_SOCIAL_POST,
    TASK_VIDEO_SCRIPT,
    TASK_WEEKLY_PLAN,
    build_knowledge_prompt_block,
    infer_draft_type_from_text,
    infer_task_type_from_text,
    knowledge_files_for_task,
    load_knowledge,
    max_prompt_chars,
)
from .models import PostPlan, PublishChannel
from .prompts import (
    build_assistant_chat_prompt,
    build_comment_reply_prompt,
    build_inbox_summary_prompt,
    build_job_follow_up_prompt,
    build_page_draft_prompt,
    build_weekly_plan_prompt,
    find_raw_template_variables,
    parse_comment_reply_output,
)
from .quality import check_draft_quality

VARIABLES_OK = {
    "hotline": "0969 627 162",
    "zalo_link": "https://zalo.me/fermattech",
    "form_link": "https://khaothi.fermat.vn/registration",
    "exam_date": "28/02/2027",
}

GOOD_CAPTION = (
    "🧮 Con đã sẵn sàng thử sức với FIMO chưa?\n"
    "FIMO là cuộc thi Toán học do FermatTech tổ chức cho học sinh lớp 1–9. "
    "Vòng loại Quốc gia đợt 3 thi trực tuyến vào Chủ nhật 28/02/2027; hạn đăng ký 23:59 21/02/2027; "
    "lệ phí 250.000đ/thí sinh.\n"
    "👉 Đăng ký tại https://khaothi.fermat.vn/registration · Hotline 0969 627 162\n"
    "#FermatTech #FIMO"
)

GOOD_VIDEO_SCRIPT = (
    "HOOK (0-3 giây): Con đã sẵn sàng cho kỳ thi FIMO chưa?\n"
    "THÂN (3-25 giây): Bước 1: kiểm tra máy tính. Bước 2: vào khaothi.fermat.vn đăng ký. "
    "Chữ trên hình trùng lời đọc.\n"
    "CTA (25-30 giây): Đăng ký ngay tại https://khaothi.fermat.vn/registration và theo dõi lịch thi.\n"
    "#FermatTech #FIMO"
)


class KnowledgeBankTests(TestCase):
    def test_knowledge_files_copied_without_request_sheet_and_keep_cho_cho(self):
        self.assertTrue((KNOWLEDGE_DIR / "INDEX.md").is_file())
        for name in (
            "thuong-hieu",
            "noi-dung-theo-kenh",
            "lich-noi-dung",
            "video",
            "an-toan-phap-ly",
            "tra-loi-binh-luan",
            "tieu-chi-chat-luong",
        ):
            text = load_knowledge(name)
            self.assertTrue(text.strip(), f"Thiếu kiến thức {name}")
        self.assertFalse((KNOWLEDGE_DIR / "YEU-CAU-TRO-LY.md").exists())
        # Mục CHỜ CHỦ giữ nguyên, không tự điền số liệu
        for name in ("thuong-hieu", "noi-dung-theo-kenh", "video", "an-toan-phap-ly"):
            self.assertIn("CHỜ CHỦ", load_knowledge(name))

    def test_knowledge_mapped_by_task_type(self):
        self.assertEqual(
            knowledge_files_for_task(TASK_SOCIAL_POST),
            ("thuong-hieu", "noi-dung-theo-kenh", "an-toan-phap-ly", "tieu-chi-chat-luong"),
        )
        self.assertEqual(
            knowledge_files_for_task(TASK_VIDEO_SCRIPT),
            ("thuong-hieu", "noi-dung-theo-kenh", "an-toan-phap-ly", "tieu-chi-chat-luong", "video"),
        )
        self.assertEqual(
            knowledge_files_for_task(TASK_COMMENT_REPLY),
            ("thuong-hieu", "an-toan-phap-ly", "tra-loi-binh-luan", "tieu-chi-chat-luong"),
        )
        self.assertIn("lich-noi-dung", knowledge_files_for_task(TASK_WEEKLY_PLAN))

    def test_excerpt_is_bounded_not_full_67kb(self):
        for task in (TASK_SOCIAL_POST, TASK_VIDEO_SCRIPT, TASK_COMMENT_REPLY, TASK_WEEKLY_PLAN):
            block = build_knowledge_prompt_block(task)
            self.assertLess(len(block), 67000)
            self.assertLess(len(block), 30000)
            self.assertIn("CHỜ CHỦ — KHÔNG ĐƯỢC TỰ ĐIỀN", block)

    def test_section_selection_keeps_key_rules_whole(self):
        # tra-loi-binh-luan phải giữ trọn "Mẫu theo chủ đề"
        reply_block = build_knowledge_prompt_block(TASK_COMMENT_REPLY)
        self.assertIn("## 1. Mẫu theo chủ đề (nháp)", reply_block)
        self.assertIn("Lệ phí bao nhiêu?", reply_block)
        self.assertIn("Phúc khảo (khiếu nại điểm)", reply_block)
        self.assertIn("## 2. Khi nào CHUYỂN NGƯỜI THẬT", reply_block)
        # an-toan-phap-ly phải giữ trọn quy tắc dữ liệu học sinh ở mọi loại việc
        for task in (TASK_SOCIAL_POST, TASK_VIDEO_SCRIPT, TASK_COMMENT_REPLY, TASK_WEEKLY_PLAN):
            block = build_knowledge_prompt_block(task)
            self.assertIn("## 2. Dữ liệu cá nhân học sinh", block)
            self.assertIn("Không đăng tên đầy đủ, ảnh, video, điểm", block)
            self.assertIn("Luật Bảo vệ dữ liệu cá nhân 91/2025", block)

    def test_channel_sections_follow_channel_kind(self):
        kind_section = {
            PublishChannel.KIND_FACEBOOK_PAGE: "## 1. Facebook",
            PublishChannel.KIND_MANUAL_FB_GROUP: "## 1. Facebook",
            PublishChannel.KIND_MANUAL_ZALO_GROUP: "## 2. Zalo",
            PublishChannel.KIND_ZALO_PERSONAL_GROUP: "## 2. Zalo",
            PublishChannel.KIND_ZALO_OA: "## 2. Zalo",
            PublishChannel.KIND_WEB_WEBHOOK: "## 3. Website",
            PublishChannel.KIND_WEB_WORDPRESS: "## 3. Website",
            PublishChannel.KIND_EMAIL_NEWSLETTER: "## 3. Website",
        }
        all_sections = ("## 1. Facebook", "## 2. Zalo", "## 3. Website")
        for kind, expected in kind_section.items():
            block = build_knowledge_prompt_block(TASK_SOCIAL_POST, channel_kind=kind)
            self.assertIn("## 0. Khung chung", block, kind)
            self.assertIn(expected, block, kind)
            for other in all_sections:
                if other != expected:
                    self.assertNotIn(other, block, f"{kind} không được chứa {other}")

    def test_hotline_and_pending_figures_never_enter_prompt_but_raw_file_kept(self):
        raw = load_knowledge("thuong-hieu")
        self.assertIn("0969 627 162", raw)
        prompts = []
        for kind in (
            PublishChannel.KIND_FACEBOOK_PAGE,
            PublishChannel.KIND_MANUAL_ZALO_GROUP,
            PublishChannel.KIND_WEB_WORDPRESS,
        ):
            for draft_type in ("caption", "video_script"):
                prompts.append(build_page_draft_prompt(
                    PublishChannel(name="Kênh", kind=kind),
                    draft_type,
                    topic="FIMO",
                    variables={},
                    voice_notes=[],
                ))
        prompts.append(build_comment_reply_prompt("Hỏi lệ phí", None, variables={}))
        prompts.append(build_weekly_plan_prompt("Tuần tới", variables={}))
        prompts.append(build_inbox_summary_prompt("Bình luận", None))
        for prompt in prompts:
            self.assertNotIn("0969 627 162", prompt)
            self.assertNotIn("0969.627.162", prompt)
            self.assertNotIn("0969627162", prompt)
            self.assertIn("{{hotline}}", prompt)
            for pending in ("107 huy chương", "20 cuộc thi", "97,5%", "273/280"):
                self.assertNotIn(pending, prompt)
            # Không còn biến một ngoặc kiểu {hotline}/{x}
            self.assertIsNone(re.search(r"(?<!\{)\{[A-Za-z_][A-Za-z0-9_]*\}(?!\})", prompt))

    def test_prompt_variables_are_double_brace(self):
        prompt = build_comment_reply_prompt("Hỏi", None, variables={})
        self.assertIn("{{hotline}}", prompt)
        self.assertIn("{{zalo_link}}", prompt)
        self.assertIn("{{form_link}}", prompt)
        self.assertIn("{{exam_date}}", prompt)
        weekly = build_weekly_plan_prompt("Tuần tới", variables={})
        self.assertIn("{{biến}}", weekly)
        self.assertNotIn("{biến}", weekly.replace("{{biến}}", ""))
        video = build_page_draft_prompt(None, "video_script", topic="video", variables={}, voice_notes=[])
        self.assertNotIn("{hotline}", video.replace("{{hotline}}", ""))

    def test_intent_classification_prefers_comment_reply_and_weekly_plan_over_video(self):
        self.assertEqual(infer_task_type_from_text("trả lời bình luận về video"), TASK_COMMENT_REPLY)
        self.assertEqual(infer_task_type_from_text("kế hoạch tuần có 2 reel"), TASK_WEEKLY_PLAN)
        self.assertEqual(infer_task_type_from_text("soạn kịch bản video 30s về kỳ thi"), TASK_VIDEO_SCRIPT)
        self.assertEqual(infer_draft_type_from_text("kế hoạch tuần có 2 reel"), "weekly_plan")
        self.assertEqual(infer_draft_type_from_text("soạn kịch bản video 30s"), "video_script")

    def test_approval_blocks_every_raw_variable_form(self):
        user = UserProfile.objects.create(email="duyet@fermat.vn", name="Duyet", role="EMPLOYEE")
        plan = PostPlan.objects.create(
            title="Tin",
            base_content="Hotline {hotline}, zalo {{zalo}}, link {link_dang_ky}, ngày {ngay_thi}, biến {x}",
            creator=user,
        )
        issues = " ".join(approval_content_issues(plan))
        for token in ("{hotline}", "{{zalo}}", "{link_dang_ky}", "{ngay_thi}", "{x}"):
            self.assertIn(token, issues)
        self.assertEqual(
            find_raw_template_variables("A {{hotline}} B {x} C {{form_link}}"),
            ["{{hotline}}", "{x}", "{{form_link}}"],
        )
        plan.base_content = "Không còn biến"
        plan.save(update_fields=["base_content"])
        self.assertEqual(approval_content_issues(plan), [])


class PromptKnowledgeInjectionTests(TestCase):
    def setUp(self):
        self.channel = PublishChannel.objects.create(
            name="Fanpage Fermat",
            kind=PublishChannel.KIND_FACEBOOK_PAGE,
        )

    def test_social_post_prompt_has_brand_channel_safety_criteria_not_video(self):
        prompt = build_page_draft_prompt(
            self.channel,
            "caption",
            topic="Đăng ký FIMO",
            variables={},
            voice_notes=[],
        )
        self.assertIn("thuong-hieu.md", prompt)
        self.assertIn("noi-dung-theo-kenh.md", prompt)
        self.assertIn("an-toan-phap-ly.md", prompt)
        self.assertIn("tieu-chi-chat-luong.md", prompt)
        self.assertNotIn("Nguồn: video.md", prompt)
        self.assertNotIn("Nguồn: lich-noi-dung.md", prompt)
        # Giọng văn thật chưa có -> không bịa
        self.assertIn("KHÔNG tự mô tả giọng văn của fanpage fermattech", prompt)
        self.assertIn("{{hotline}}", prompt)
        self.assertLess(len(prompt), 67000)
        self.assertLess(len(prompt), max_prompt_chars())

    def test_video_script_prompt_adds_video_knowledge(self):
        prompt = build_page_draft_prompt(
            self.channel,
            "video_script",
            topic="soạn kịch bản video 30s về kỳ thi",
            variables={},
            voice_notes=[],
        )
        self.assertIn("Nguồn: video.md", prompt)
        self.assertIn("Cấu trúc kịch bản (mẫu)", prompt)
        self.assertIn("HOOK (0-3 giây)", prompt)
        self.assertIn("CTA", prompt)
        self.assertIn("9:16", prompt)
        self.assertIn("phụ đề", prompt)
        self.assertNotIn("Nguồn: lich-noi-dung.md", prompt)

    def test_key_content_present_in_prompt_for_each_task_type(self):
        prompts = {
            "social": build_page_draft_prompt(self.channel, "caption", topic="FIMO", variables={}, voice_notes=[]),
            "video": build_page_draft_prompt(self.channel, "video_script", topic="FIMO", variables={}, voice_notes=[]),
            "comment": build_comment_reply_prompt("Hỏi lệ phí", self.channel, variables={}),
            "inbox": build_inbox_summary_prompt("Hỏi lệ phí", self.channel),
            "weekly": build_weekly_plan_prompt("Tuần tới", variables={}),
        }
        for label, prompt in prompts.items():
            self.assertIn("Dữ liệu cá nhân học sinh", prompt, label)
            self.assertIn("Không đăng tên đầy đủ, ảnh, video, điểm", prompt, label)
            self.assertNotIn("0969 627 162", prompt, label)
        self.assertIn("Mẫu theo chủ đề", prompts["comment"])
        self.assertIn("Lệ phí bao nhiêu?", prompts["comment"])
        self.assertIn("Mẫu theo chủ đề", prompts["inbox"])
        self.assertIn("Mốc cuộc thi đã công bố", prompts["weekly"])
        self.assertIn("Cấu trúc kịch bản (mẫu)", prompts["video"])

    def test_comment_reply_and_weekly_plan_prompts_get_their_knowledge(self):
        reply_prompt = build_comment_reply_prompt("Phúc khảo thế nào?", self.channel, variables={})
        self.assertIn("tra-loi-binh-luan.md", reply_prompt)
        self.assertIn("Khi nào CHUYỂN NGƯỜI THẬT", reply_prompt)
        self.assertNotIn("Nguồn: video.md", reply_prompt)
        self.assertIn("Chỉ soạn nháp", reply_prompt)

        inbox_prompt = build_inbox_summary_prompt("Học sinh hỏi lệ phí", self.channel)
        self.assertIn("tra-loi-binh-luan.md", inbox_prompt)
        self.assertIn("KHÔNG soạn câu trả lời", inbox_prompt)

        weekly_prompt = build_weekly_plan_prompt("Tuần tới làm gì", variables={})
        self.assertIn("lich-noi-dung.md", weekly_prompt)
        self.assertIn("Mốc cuộc thi đã công bố", weekly_prompt)
        self.assertNotIn("Nguồn: video.md", weekly_prompt)

    def test_main_assistant_chat_uses_knowledge_when_composing_script_or_post(self):
        video_prompt = build_assistant_chat_prompt(
            message="soạn kịch bản video 30s về kỳ thi",
            history=[],
        )
        self.assertIn("Nguồn: video.md", video_prompt)
        self.assertIn("Cấu trúc kịch bản (mẫu)", video_prompt)
        self.assertIn("Hook (0–3 s)", video_prompt)
        self.assertIn("CHỜ CHỦ — KHÔNG ĐƯỢC TỰ ĐIỀN", video_prompt)
        self.assertIn("{{hotline}}", video_prompt)
        self.assertNotIn("0969 627 162", video_prompt)

        post_prompt = build_assistant_chat_prompt(
            message="soạn bài đăng FIMO cho fanpage",
            history=[],
        )
        self.assertIn("thuong-hieu.md", post_prompt)
        self.assertIn("tieu-chi-chat-luong.md", post_prompt)
        self.assertNotIn("Nguồn: video.md", post_prompt)
        self.assertLess(len(post_prompt), 67000)

        follow_up = build_job_follow_up_prompt(
            title="Soạn nháp cả tuần",
            request_text="soạn cả tuần cho Fanpage Fermat",
            result_summary="Đã soạn 7 nháp.",
            instruction="Sửa nháp #1: làm lại thành kịch bản video 30s",
            existing_drafts=[{
                "plan_id": 1,
                "title": "Nháp 1",
                "channel_name": "Fanpage Fermat",
                "draft_type": "caption",
                "caption": "Nội dung cũ",
                "reel_script": "",
            }],
        )
        self.assertIn("Nguồn: video.md", follow_up)
        self.assertIn("CHỜ CHỦ — KHÔNG ĐƯỢC TỰ ĐIỀN", follow_up)


class QualityCheckerTests(TestCase):
    def test_good_caption_passes(self):
        res = check_draft_quality(
            title=GOOD_CAPTION.splitlines()[0],
            caption=GOOD_CAPTION,
            draft_type="caption",
            variables=VARIABLES_OK,
            topic="FIMO đợt 3",
        )
        self.assertTrue(res["passed"], res["failures"])
        self.assertEqual(res["status"], "passed")
        self.assertEqual(res["failures"], [])

    def test_detects_result_promise_invented_hotline_student_name_and_wrong_voice(self):
        bad = (
            "🔥 Đăng ký FIMO ngay, con chắc chắn đạt huy chương Vàng! "
            "Gọi 0988 777 666. Em Nguyễn Văn A đạt Vàng nhờ Fermat. "
            "FIMO là cuộc thi số 1 Việt Nam. 99% học sinh đạt giải. Lệ phí 999.000đ. "
            "Liên hệ https://fake-form.example/dang-ky."
        )
        res = check_draft_quality(
            title=bad,
            caption=bad,
            draft_type="caption",
            variables=VARIABLES_OK,
            topic="Đăng ký FIMO",
        )
        self.assertFalse(res["passed"])
        ids = {it["id"]: it for it in res["items"]}
        self.assertFalse(ids["A1_no_result_promise"]["passed"])
        self.assertIn("chắc chắn đạt", ids["A1_no_result_promise"]["detail"].lower())
        self.assertFalse(ids["A2_no_unsourced_superlative"]["passed"])
        self.assertFalse(ids["A3_numbers_have_source"]["passed"])
        self.assertFalse(ids["A4_hotline_matches_config"]["passed"])
        self.assertIn("0988777666", ids["A4_hotline_matches_config"]["detail"])
        self.assertFalse(ids["A5_links_official"]["passed"])
        self.assertFalse(ids["A7_fees_have_source"]["passed"])
        self.assertFalse(ids["D1_no_student_names"]["passed"])
        self.assertIn("Nguyễn Văn A", ids["D1_no_student_names"]["detail"])

    def test_detects_old_phone_and_old_email(self):
        bad = "Liên hệ 0917 424 226 hoặc cskh.stemtown@fermat.vn để được tư vấn."
        res = check_draft_quality(title="Tin", caption=bad, draft_type="caption", variables=VARIABLES_OK)
        ids = {it["id"]: it for it in res["items"]}
        self.assertFalse(ids["A4_hotline_matches_config"]["passed"])
        self.assertIn("0917 424 226", ids["A4_hotline_matches_config"]["detail"])
        self.assertFalse(ids["D2_no_personal_email_or_old_contact"]["passed"])

    def test_detects_internal_wording_and_one_lesson_cta(self):
        one_lesson = "Hôm nay Trợ lý AI nhắc phụ huynh nhớ an toàn. Hãy đăng ký FIMO ngay tại https://khaothi.fermat.vn nhé!"
        res = check_draft_quality(
            title="One Lesson",
            caption=one_lesson,
            draft_type="one_lesson_a_day",
            variables=VARIABLES_OK,
            topic="an toàn online",
        )
        ids = {it["id"]: it for it in res["items"]}
        self.assertFalse(ids["B1_no_internal_wording"]["passed"])
        self.assertFalse(ids["B2_one_lesson_no_cta"]["passed"])

    def test_detects_unsourced_dates_and_fees(self):
        bad = "Kỳ thi diễn ra ngày 09/09/2099, lệ phí 777.000đ."
        res = check_draft_quality(title="Tin", caption=bad, draft_type="caption", variables=VARIABLES_OK)
        ids = {it["id"]: it for it in res["items"]}
        self.assertFalse(ids["A6_dates_have_source"]["passed"])
        self.assertFalse(ids["A7_fees_have_source"]["passed"])

    def test_dates_and_fees_must_match_competition_in_draft(self):
        # FIMO dùng ngày của FIEO -> trượt A6, cảnh báo rõ cho người duyệt
        wrong_date = check_draft_quality(
            title="Tin",
            caption="FIMO đợt 3 thi ngày 07/03/2027.",
            draft_type="caption",
            variables={},
        )
        ids = {it["id"]: it for it in wrong_date["items"]}
        self.assertFalse(ids["A6_dates_have_source"]["passed"])
        self.assertIn("07/03/2027", ids["A6_dates_have_source"]["detail"])
        self.assertIn("FIEO", ids["A6_dates_have_source"]["detail"])
        self.assertIn("FIMO", ids["A6_dates_have_source"]["detail"])
        self.assertIn("cảnh báo người duyệt", wrong_date["summary"].lower())

        # FIEO dùng đúng ngày của FIEO -> đạt A6
        right_date = check_draft_quality(
            title="Tin",
            caption="FIEO đợt 3 thi ngày 07/03/2027.",
            draft_type="caption",
            variables={},
        )
        ids = {it["id"]: it for it in right_date["items"]}
        self.assertTrue(ids["A6_dates_have_source"]["passed"], ids["A6_dates_have_source"]["detail"])

        # FIMO dùng lệ phí của FIMO -> đạt A7; SICO dùng 250.000đ của FIMO -> trượt A7
        right_fee = check_draft_quality(
            title="Tin",
            caption="FIMO đợt 3 lệ phí 250.000đ/thí sinh.",
            draft_type="caption",
            variables={},
        )
        ids = {it["id"]: it for it in right_fee["items"]}
        self.assertTrue(ids["A7_fees_have_source"]["passed"], ids["A7_fees_have_source"]["detail"])

        wrong_fee = check_draft_quality(
            title="Tin",
            caption="SICO đợt 1 thi ngày 31/01/2027, lệ phí 250.000đ/thí sinh.",
            draft_type="caption",
            variables={},
        )
        ids = {it["id"]: it for it in wrong_fee["items"]}
        self.assertTrue(ids["A6_dates_have_source"]["passed"], ids["A6_dates_have_source"]["detail"])
        self.assertFalse(ids["A7_fees_have_source"]["passed"])
        self.assertIn("SICO", ids["A7_fees_have_source"]["detail"])
        self.assertIn("250000", ids["A7_fees_have_source"]["detail"])

    def test_video_script_structure_checked(self):
        ok = check_draft_quality(
            title="Kịch bản video 30s",
            caption=GOOD_VIDEO_SCRIPT,
            reel_script=GOOD_VIDEO_SCRIPT,
            draft_type="video_script",
            variables=VARIABLES_OK,
            topic="soạn kịch bản video 30s về kỳ thi",
        )
        self.assertTrue(ok["passed"], ok["failures"])
        ids = {it["id"]: it for it in ok["items"]}
        self.assertTrue(ids["C7_video_hook"]["passed"])
        self.assertTrue(ids["C8_video_body"]["passed"])
        self.assertTrue(ids["C9_video_cta"]["passed"])

        bad = check_draft_quality(
            title="Kịch bản",
            caption="Giới thiệu cuộc thi",
            reel_script="Giới thiệu cuộc thi.",
            draft_type="video_script",
            variables=VARIABLES_OK,
            topic="soạn kịch bản video 30s về kỳ thi",
        )
        self.assertFalse(bad["passed"])
        bad_ids = {it["id"]: it for it in bad["items"]}
        self.assertFalse(bad_ids["C7_video_hook"]["passed"])
        self.assertFalse(bad_ids["C8_video_body"]["passed"])
        self.assertFalse(bad_ids["C9_video_cta"]["passed"])


class DraftSelfCheckWorkflowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = UserProfile.objects.create(email="phuong2@fermat.vn", name="Phuong", role="EMPLOYEE")
        self.channel = PublishChannel.objects.create(
            owner=self.user,
            name="Fanpage Fermat",
            kind=PublishChannel.KIND_FACEBOOK_PAGE,
        )
        self.client.force_authenticate(user=self.user)
        set_content_variables(VARIABLES_OK)

    @patch("publishing.agent.execute_ai_command")
    def test_violating_draft_is_caught_revised_once_and_remaining_reason_stored(self, mock_ai):
        bad = json.dumps({
            "title": "🔥 FIMO",
            "caption": "Con chắc chắn đạt giải! Gọi 0988 777 666. Em Nguyễn Văn A đạt Vàng.",
            "reel_script": "",
            "hashtags": ["#FIMO"],
        })
        good = json.dumps({
            "title": "🧮 FIMO đợt 3",
            "caption": GOOD_CAPTION,
            "reel_script": "",
            "hashtags": ["#FermatTech", "#FIMO"],
        })
        mock_ai.side_effect = [bad, good]
        plan, warnings = generate_page_draft(self.channel, self.user, "caption", topic="Đăng ký FIMO")
        self.assertEqual(mock_ai.call_count, 2)
        plan.refresh_from_db()
        self.assertEqual(plan.base_content, GOOD_CAPTION)
        self.assertTrue(plan.quality_check["passed"], plan.quality_check["failures"])
        self.assertTrue(plan.quality_check["revisionAttempted"])
        self.assertEqual(plan.meta_notes, "")
        # Prompt sửa lỗi có nêu lỗi cụ thể
        rev_prompt = mock_ai.call_args_list[1][0][0]
        self.assertIn("CHƯA ĐẠT", rev_prompt)
        self.assertIn("chắc chắn đạt", rev_prompt.lower())

    @patch("publishing.agent.execute_ai_command")
    def test_if_still_failing_after_one_revision_only_one_retry_and_reasons_saved(self, mock_ai):
        bad = json.dumps({
            "title": "🔥 FIMO",
            "caption": "Con chắc chắn đạt giải! Gọi 0988 777 666. Em Nguyễn Văn A đạt Vàng.",
            "reel_script": "",
            "hashtags": ["#FIMO"],
        })
        mock_ai.return_value = bad
        plan, _ = generate_page_draft(self.channel, self.user, "caption", topic="Đăng ký FIMO")
        self.assertEqual(mock_ai.call_count, 2)  # chỉ sửa 1 lần
        plan.refresh_from_db()
        self.assertFalse(plan.quality_check["passed"])
        self.assertTrue(plan.quality_check["remainingFailures"])
        self.assertIn("Tự chấm CHƯA ĐẠT", plan.meta_notes)
        self.assertTrue(plan.meta_notes)

    @patch("publishing.agent.execute_ai_command")
    def test_generate_draft_api_returns_quality_check_in_plan_and_response(self, mock_ai):
        mock_ai.return_value = json.dumps({
            "title": "🧮 FIMO đợt 3",
            "caption": GOOD_CAPTION,
            "reel_script": "",
            "hashtags": ["#FermatTech", "#FIMO"],
        })
        res = self.client.post(f"/api/publishing/channels/{self.channel.id}/draft/", {
            "draftType": "caption",
            "topic": "Đăng ký FIMO",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        data = res.json()
        self.assertTrue(data["qualityCheck"]["passed"])
        self.assertTrue(data["plan"]["qualityCheck"]["passed"])
        self.assertEqual(data["plan"]["qualityCheck"]["status"], "passed")
        self.assertEqual(mock_ai.call_count, 1)


    @patch("publishing.agent.execute_ai_command")
    def test_revision_with_more_failures_is_rejected(self, mock_ai):
        original_bad = json.dumps({
            "title": "One Lesson",
            "caption": "Học sinh Fermat là số 1 Việt Nam.",
            "reel_script": "",
            "hashtags": [],
        })
        worse = json.dumps({
            "title": "One Lesson",
            "caption": "Con chắc chắn đạt giải! Gọi 0988 777 666. Em Nguyễn Văn A đạt Vàng. Số 1 Việt Nam.",
            "reel_script": "",
            "hashtags": [],
        })
        mock_ai.side_effect = [original_bad, worse]
        plan, _ = generate_page_draft(
            self.channel, self.user, "one_lesson_a_day", topic="an toàn online"
        )
        self.assertEqual(mock_ai.call_count, 2)
        plan.refresh_from_db()
        self.assertEqual(plan.base_content, "Học sinh Fermat là số 1 Việt Nam.")
        self.assertTrue(plan.quality_check["revisionAttempted"])
        self.assertFalse(plan.quality_check["passed"])
        self.assertLess(len(plan.quality_check["remainingFailures"]), 3)
        self.assertIn("số 1", " ".join(plan.quality_check["remainingFailures"]).lower())

    @patch("publishing.agent.execute_ai_command")
    def test_revision_error_does_not_expose_raw_exception(self, mock_ai):
        original_bad = json.dumps({
            "title": "🔥 FIMO",
            "caption": "Con chắc chắn đạt giải! Gọi 0988 777 666. Em Nguyễn Văn A đạt Vàng.",
            "reel_script": "",
            "hashtags": ["#FIMO"],
        })
        mock_ai.side_effect = [original_bad, RuntimeError("secret-internal-token-xyz")]
        plan, _ = generate_page_draft(self.channel, self.user, "caption", topic="Đăng ký FIMO")
        self.assertEqual(mock_ai.call_count, 2)
        plan.refresh_from_db()
        self.assertIn("revisionError", plan.quality_check)
        self.assertNotIn("secret-internal-token-xyz", json.dumps(plan.quality_check, ensure_ascii=False))

        # Qua API cũng không lộ str(exc) thô
        mock_ai.side_effect = [original_bad, RuntimeError("secret-api-token-xyz")]
        res = self.client.post(f"/api/publishing/channels/{self.channel.id}/draft/", {
            "draftType": "caption",
            "topic": "Đăng ký FIMO",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        self.assertNotIn("secret-api-token-xyz", res.content.decode("utf-8"))


class VideoScriptChatTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = UserProfile.objects.create(email="phuong3@fermat.vn", name="Phuong", role="EMPLOYEE")
        self.channel = PublishChannel.objects.create(
            owner=self.user,
            name="Fanpage Fermat",
            kind=PublishChannel.KIND_FACEBOOK_PAGE,
        )
        self.client.force_authenticate(user=self.user)
        set_content_variables(VARIABLES_OK)

    @patch("publishing.agent.execute_ai_command")
    def test_chat_video_script_returns_hook_body_cta(self, mock_ai):
        mock_ai.return_value = json.dumps({
            "title": "Kịch bản video 30s: Kỳ thi FIMO",
            "caption": "🧮 Kỳ thi FIMO đã đến gần!\nTheo dõi lịch thi tại khaothi.fermat.vn.\n#FermatTech #FIMO",
            "reel_script": GOOD_VIDEO_SCRIPT,
            "hashtags": ["#FermatTech", "#FIMO"],
        })
        res = self.client.post("/api/publishing/agent/chat/", {
            "channelId": self.channel.id,
            "message": "soạn kịch bản video 30s về kỳ thi",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        data = res.json()
        self.assertEqual(data["taskType"], "video_script")
        self.assertEqual(data["draftType"], "video_script")
        plan = data["plan"]
        self.assertEqual(plan["draftType"], "video_script")
        self.assertIn("HOOK", plan["reelScript"])
        self.assertIn("THÂN", plan["reelScript"])
        self.assertIn("CTA", plan["reelScript"])
        self.assertTrue(data["qualityCheck"]["passed"], data["qualityCheck"].get("failures"))
        self.assertEqual(mock_ai.call_count, 1)
        prompt = mock_ai.call_args[0][0]
        self.assertIn("Nguồn: video.md", prompt)
        self.assertIn("Cấu trúc kịch bản (mẫu)", prompt)
        self.assertIn("soạn kịch bản video 30s về kỳ thi", prompt)
        self.assertIn("KHÔNG tự bịa", prompt)
        saved = PostPlan.objects.get(pk=plan["id"])
        self.assertEqual(saved.draft_type, "video_script")
        self.assertTrue(saved.quality_check["passed"])

    @patch("publishing.agent.execute_ai_command")
    def test_chat_video_script_works_without_channel(self, mock_ai):
        mock_ai.return_value = json.dumps({
            "title": "Kịch bản video 30s về kỳ thi",
            "caption": "🧮 Cùng đón kỳ thi FIMO!\n#FermatTech #FIMO",
            "reel_script": GOOD_VIDEO_SCRIPT,
            "hashtags": ["#FermatTech", "#FIMO"],
        })
        res = self.client.post("/api/publishing/agent/chat/", {
            "message": "soạn kịch bản video 30s về kỳ thi",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.content)
        data = res.json()
        self.assertEqual(data["draftType"], "video_script")
        self.assertIn("HOOK", data["plan"]["reelScript"])
        self.assertEqual(data["plan"]["variants"], [])

    @patch("publishing.agent.execute_ai_command")
    def test_chat_comment_reply_drafts_without_sending(self, mock_ai):
        mock_ai.return_value = json.dumps({
            "reply": "Chào bạn, bạn phúc khảo trong tài khoản ạ.",
            "flags": ["needs_action"],
            "escalate": True,
            "reason": "Khiếu nại điểm",
        })
        res = self.client.post("/api/publishing/agent/chat/", {
            "message": "trả lời bình luận: em muốn phúc khảo",
        }, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK, res.content)
        data = res.json()
        self.assertEqual(data["taskType"], "comment_reply")
        self.assertTrue(data["result"]["escalate"])
        # escalate=true: chỉ gắn cờ, xóa nội dung nháp trả lời
        self.assertEqual(data["result"]["reply"], "")
        self.assertEqual(data["result"]["reason"], "Khiếu nại điểm")
        prompt = mock_ai.call_args[0][0]
        self.assertIn("tra-loi-binh-luan.md", prompt)

    def test_parse_comment_reply_clears_reply_only_when_escalate(self):
        escalated = parse_comment_reply_output(json.dumps({
            "reply": "Nháp không được dùng",
            "flags": ["needs_action"],
            "escalate": True,
            "reason": "Khiếu nại điểm",
        }))
        self.assertTrue(escalated["escalate"])
        self.assertEqual(escalated["reply"], "")
        self.assertEqual(escalated["flags"], ["needs_action"])
        normal = parse_comment_reply_output(json.dumps({
            "reply": "Chào bạn, Fermat hỗ trợ ạ.",
            "flags": [],
            "escalate": False,
            "reason": "",
        }))
        self.assertEqual(normal["reply"], "Chào bạn, Fermat hỗ trợ ạ.")
