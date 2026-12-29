# KẾT QUẢ — Vá lỗi reviewer Agent truyền thông GĐ1

Phạm vi: chỉ sửa `backend/publishing/views.py`, `backend/publishing/agent.py`, `backend/publishing/test_agent_gd1.py` (và file báo cáo này). Không đổi UI/frontend.

## Đã làm gì / file nào đổi

### `backend/publishing/views.py`
- Thêm helper phân quyền/kiểm tra dùng chung:
  - `_can_access_channel`: ADMIN/MANAGER, chủ kênh, hoặc kênh `is_shared` (đúng cách module đang dùng cho soạn nháp/Zalo).
  - `_owns_channel_for_approval`: chỉ đúng chủ kênh (kênh shared không đủ để tự duyệt).
  - `_can_manage_plan`: ADMIN/MANAGER, người tạo plan, hoặc có quyền trên kênh của plan.
  - `_payload_text`: coi JSON `null` là chuỗi rỗng (không thành `"None"`).
  - `_is_valid_http_url` / `_url_error`: chỉ nhận `http://` hoặc `https://` có host.
  - `_parse_datetime_strict`: trả lỗi khi chuỗi thời gian sai định dạng.
- **Mục 1:** bỏ hẳn việc ghi `draftType`/`draft_type` trong `post_plan_detail`; chặn `post_variant_publish_now` (`variants/<id>/publish-now/`) với bản GĐ1 chưa duyệt (plan hoặc variant đang draft/pending) và variant đã hủy.
- **Mục 2:** kiểm quyền cho `draft_submit`, `draft_mark_published`, `post_variant_mark_published`, `publishing_variables` (PUT/PATCH chỉ ADMIN/MANAGER; GET vẫn đọc được), `inbox_list_create` (POST theo kênh; GET lọc theo kênh được xem), `inbox_mark_handled`, `voice_notes_list_create` (POST theo kênh; GET lọc theo kênh được xem). Trả 403.
- **Mục 3:** `draft_approve` (và nhánh GĐ1 của `post_plan_approve`) chỉ cho chủ kênh/ADMIN/MANAGER; người soạn không tự duyệt trừ ADMIN/MANAGER; chỉ duyệt từ `pending_approval` (draft/cancelled/published → 400).
- **Mục 4:** `post_variant_mark_published` và `draft_mark_published` từ chối variant đã hủy; kiểm URL http/https cho `link_url` kênh (tạo/sửa), `link_url` variant, `external_post_url` khi đánh dấu đã đăng; URL `javascript:` trả 400 và không ghi.
- **Mục 5:** gọi `approval_content_issues(plan)` trước khi duyệt; có lỗi trả 400 kèm lý do rõ.
- **Mục 6:** khi `reel_script` của plan đổi trong `post_plan_detail` thì gọi `record_edit_voice_note` (ghi `VoiceNote` `kind=edit` cho từng kênh của plan; không có kênh thì ghi chú chung).
- **Mục 7:** `linkUrl`/`contentBrief` (kênh tạo/sửa) và `linkUrl` variant nhận `null` thành `""`; `lastPostedAt` sai định dạng trả 400, kiểm tra trước khi gán nên giá trị cũ được giữ nguyên.
- Sửa thêm lỗi import thiếu `Q` (dùng cho bộ lọc mới; trước đó `Q` mới chỉ import alias `models_Q`).

### `backend/publishing/agent.py`
- Thêm `approval_content_issues(plan)`:
  - phát hiện còn `{{hotline}}`, `{{zalo_link}}`, `{{form_link}}`, `{{exam_date}}` trong base_content, reel_script, title/content của variant;
  - với `one_lesson_a_day`: phát hiện chữ "đăng ký"/"đăng kí"/"form_link"/"link form" hoặc chính giá trị `form_link` đang cấu hình.

### `backend/publishing/test_agent_gd1.py`
- Cập nhật 2 test cũ cho khớp quy định mới (PUT biến bằng ADMIN; duyệt bằng ADMIN thay vì tự duyệt).
- Thêm `ReviewerHardeningTests` gồm 7 test mới cho lần lượt các mục 1–7.
- Tổng số test của module: **82** (75 cũ + 7 mới).

## Đối chiếu từng mục 1–7

| Mục | Kết quả | Bằng chứng |
|---|---|---|
| 1. Không cho PATCH `draft_type`/`draftType`; chặn `variants/<id>/publish-now/` với bản GĐ1 chưa duyệt | **ĐẠT** | `views.py`: bỏ block ghi draft_type trong `post_plan_detail`; guard trong `post_variant_publish_now`; test `test_patch_draft_type_cannot_bypass_and_variant_publish_now_blocks` (PATCH `draftType:""` vẫn giữ `reel`; publish-now trả 400, `dispatch_variant` không được gọi) |
| 2. Kiểm quyền submit, mark-published, PUT variables, inbox, voice-notes; chỉ chủ kênh/ADMIN/MANAGER; test 403 | **ĐẠT** | Helpers `_can_access_channel`/`_can_manage_plan`; test `test_write_endpoints_reject_other_user` (đều 403 với EMPLOYEE khác: submit, PUT variables, POST inbox theo kênh, POST voice-notes theo kênh, draft/variant mark-published) |
| 3. Người soạn không tự duyệt trừ ADMIN/MANAGER; chỉ duyệt từ pending_approval | **ĐẠT** | `draft_approve` kiểm `plan.creator_id == request.user.pk` (khi không phải ADMIN/MANAGER) → 403; kiểm `status != pending_approval` → 400; test `test_author_cannot_self_approve_and_only_pending_can_be_approved` (gồm cả ADMIN là tác giả được tự duyệt) |
| 4. mark-published từ chối variant đã hủy; `external_post_url`/`link_url` chỉ http/https | **ĐẠT** | `_url_error` dùng ở channel create/update, variant update, variant mark-published, draft mark-published; `draft_mark_published` chặn plan có variant cancelled; test `test_mark_published_rejects_cancelled_and_non_http_urls` |
| 5. Chặn duyệt khi còn `{{hotline}}`/`{{form_link}}`… hoặc One Lesson a Day còn kêu gọi đăng ký/link form; 400 nêu rõ | **ĐẠT** | `agent.py` `approval_content_issues`; gọi ở `draft_approve` và nhánh GĐ1 của `post_plan_approve`; test `test_approve_blocks_unfilled_variables_and_one_lesson_cta` (kiểm cả placeholder, CTA chữ, link form thật, và trường hợp sạch duyệt được 200) |
| 6. Sửa `reel_script` cũng lưu `VoiceNote kind=edit` | **ĐẠT** | `post_plan_detail` gọi `record_edit_voice_note`; test `test_reel_script_edit_saves_edit_voice_note` |
| 7. `null` cho `linkUrl`/`contentBrief` không thành `"None"`; `lastPostedAt` sai định dạng trả 400, không xóa giá trị cũ | **ĐẠT** | `_payload_text` + `_parse_datetime_strict`; test `test_null_fields_not_none_and_invalid_last_posted_at_rejected` |

## Kiểm chứng

- `cd backend && /tmp/ftvenv/bin/python manage.py test publishing`: **Ran 82 tests — OK**.
- `npm run lint`: chạy qua 3 bước `check:dialogs`, `check:email-renderers`, `check:document-types` đều OK, nhưng dừng ở `tsc: not found` vì thư mục repo này **không có `node_modules`**. Chưa chạy được `tsc`/`eslint` và `npm run build` trong môi trường này. Không có file frontend nào bị sửa trong lần vá này.

## Chỗ chưa chắc / ghi chú

- Quyền với kênh `is_shared`: theo cách phân quyền sẵn có của module (`channel_generate_draft`, `zalo_automation_*`), nhân viên được dùng kênh shared để soạn nháp/ghi inbox/voice-note; riêng thao tác duyệt chỉ tính chủ kênh thật (không tính shared), trừ ADMIN/MANAGER.
- Inbox/voice-notes không gắn kênh (`channel_id` trống): giữ cho mọi tài khoản đã đăng nhập (test cũ `test_inbox_keeps_raw_text_when_ai_fails` và UI chọn "Tất cả kênh" đang dựa vào việc này).
- `npm run lint`/`npm run build` chưa chạy trọn do thiếu `node_modules` trong bản repo này; cần chạy lại ở môi trường có dependency trước khi coi là xanh hoàn toàn.
