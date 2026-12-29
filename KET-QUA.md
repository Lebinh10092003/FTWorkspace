# KẾT QUẢ — Agent truyền thông GĐ1 (chạy thử cho chị Phương)

## Đã làm gì

Dựng GĐ1 trên module `publishing` sẵn có (tái dùng `PublishChannel`, `PostPlan`, `PostVariant`, `SystemConfig`, `notify_workspace`, `security.py`), không đụng `examination`, `attendance`, `work_schedule`.

1. **Màn Page/Group**
   - Thêm trường vào `PublishChannel` (migration `0005`): `link_url`, `target_per_week` (mặc định 3), `content_brief`, `last_posted_at`.
   - API channel trả về và nhận các trường này; giao diện mới cho chị tự nhập tên, link, loại (Fanpage/Nhóm FB/Nhóm Zalo/Khác), tần suất bài/tuần, mô tả nội dung từng nơi, bài đăng gần nhất. Không có ô mật khẩu Facebook.
   - Kèm khung nhập **biến nội dung dùng chung** (Hotline, link Zalo, link form đăng ký, ngày thi) lưu trong `SystemConfig` key `publishing_content_variables`.

2. **Soạn nháp theo Page/Group**
   - `POST /api/publishing/channels/<id>/draft/` gọi AI qua `execute_ai_command`, lưu bản nháp thành `PostPlan` + `PostVariant` (thêm `draft_type`, `reel_script` vào `PostPlan`).
   - 3 mẫu: `reel` (20–30s dọc, móc câu hỏi, giải thích từng bước, kêu gọi đăng ký + caption đầy đủ), `caption` (tiêu đề emoji, 2–3 câu, CTA, ngày thi, hotline, link form, hashtag), `one_lesson_a_day` (giọng với phụ huynh, nhắc an toàn, **không kêu gọi đăng ký**, prompt cấm chèn link form).
   - Prompt lấy đúng giá trị biến từ `SystemConfig`; biến chưa cấu hình giữ nguyên mã `{{hotline}}`, `{{form_link}}`… và trả cảnh báo, không bịa số/link.
   - Prompt ghi rõ **không tự mô tả giọng văn fanpage fermattech** khi chưa có ghi chú/dữ liệu thật.

3. **Hàng chờ duyệt**
   - Quy trình: `draft` (Nháp) → `pending_approval` (Chờ chị duyệt/sửa) → `approved` (Đã duyệt) → `published` (Đã đăng).
   - API mới: `drafts/<id>/submit/`, `drafts/<id>/approve/`, `drafts/<id>/mark-published/`.
   - Chặn cứng bản chưa duyệt: `mark-published` của GĐ1 và endpoint cũ `variants/<id>/mark-published/` trả 400 nếu chưa duyệt; `plans/<id>/publish-now/` cũng chặn tự động duyệt với bản nháp GĐ1 (`draft_type` khác rỗng). Sửa nội dung sau khi duyệt tự quay về chờ duyệt lại.
   - “Đã đăng” cho nhập link bài đăng, ghi `external_post_url`, `published_at` và cập nhật `channel.last_posted_at`.

4. **Ghi chú giọng văn**
   - Bảng mới `VoiceNote` (ghi chú tay) + tự động lưu `kind=edit` (trước/sau) mỗi khi variant bị sửa nội dung.
   - Ghi chú của kênh + ghi chú chung (tối đa 20 gần nhất) được chèn vào prompt các lần soạn sau.

5. **Lịch & cảnh báo sót**
   - `channel_schedule_status` / `GET /api/publishing/schedule/`: bảng theo page gồm bài cuối, chỉ tiêu tuần, đã đăng tuần này, còn thiếu, số ngày còn lại, cờ **“sắp trễ” / “sót”**.
   - `check_schedule_alerts` + `POST /api/publishing/schedule/check-alerts/` + lệnh `python manage.py check_publishing_schedule` gửi nhắc qua `notify_workspace` (category `publishing`, event_key theo tuần để không spam; chủ kênh nhận nếu có email, còn lại ADMIN/MANAGER).

6. **Khu bình luận/tin nhắn**
   - Bảng mới `SocialInboxItem`.
   - `POST /api/publishing/inbox/`: chị dán văn bản/số liệu → AI tóm tắt + gắn cờ `needs_action` (Cần xử lý) / `praise` (Khen) / `complaint` (Khiếu nại); cờ lạ bị lọc bỏ. AI lỗi vẫn giữ nguyên nội dung gốc và báo lỗi phân tích.
   - Prompt cấm soạn/trả lời; không có API hay ô trả lời tự động. Có nút “Đã xem” để đánh dấu đã xử lý.

7. **Bảo mật**
   - Không thêm trường/lưu mật khẩu Facebook ở bất kỳ đâu; không có ô nhập mật khẩu.
   - GĐ1 chưa nối Meta API. Khi làm GĐ2, token sẽ dùng cơ chế mã hoá sẵn có `publishing/security.py` (`encrypted_config`, Fernet) — không lưu mật khẩu.

## File đã tạo / sửa

**Backend**
- `backend/publishing/models.py` — thêm trường Page/Group + `draft_type`/`reel_script`; model `VoiceNote`, `SocialInboxItem`.
- `backend/publishing/migrations/0005_postplan_draft_type_postplan_reel_script_and_more.py` — migration mới.
- `backend/publishing/prompts.py` — prompt + parser soạn nháp, tóm tắt bình luận.
- `backend/publishing/agent.py` — nghiệp vụ GĐ1 (biến SystemConfig, soạn nháp, ghi chú giọng văn, lịch/cảnh báo, inbox).
- `backend/publishing/views.py` — API GĐ1 + cập nhật serialize/guard duyệt.
- `backend/publishing/urls.py` — route mới (kèm alias `manual-done/`).
- `backend/publishing/management/commands/check_publishing_schedule.py` — lệnh kiểm tra lịch.
- `backend/publishing/test_agent_gd1.py` — 20 test mới cho GĐ1.

**Frontend**
- `src/components/publishing/publishingTypes.ts` — kiểu dữ liệu GĐ1.
- `src/components/publishing/publishingService.ts` — `agentService` + trường channel/plan mới.
- `src/components/publishing/CommunicationAgentPanel.tsx` — giao diện 5 màn: Page/Group, Hàng chờ duyệt, Lịch & cảnh báo, Bình luận/Tin nhắn, Ghi chú giọng văn + hộp thoại Soạn nháp.
- `src/components/publishing/PublishingCenter.tsx` — thêm tab “Agent truyền thông”.
- `src/components/publishing/PlanEditorModal.tsx` — bổ sung trường mới khi tạo `PublishChannel` tạm.

**Ảnh chụp màn hình** (`docs/publishing-agent-gd1/`)
- `01-page-group.png` — màn Page/Group + biến nội dung.
- `02-hang-cho-duyet.png` — hàng chờ Nháp/Chờ duyệt/Đã duyệt/Đã đăng, chặn chưa duyệt.
- `03-lich-canh-bao.png` — bảng lịch, cờ sắp trễ/sót.
- `04-binh-luan-tin-nhan.png` — khu dán bình luận/tin nhắn, tóm tắt + cờ.
- `05-ghi-chu-giong-van.png` — ghi chú giọng văn và sửa bản nháp.
- `06-hop-thoai-soan-nhap.png` — hộp thoại chọn mẫu soạn nháp.

## Đối chiếu tiêu chí

| Tiêu chí | Kết quả | Bằng chứng |
|---|---|---|
| 1. Màn Page/Group nhập tên, link, loại, tần suất, mô tả; có field `target_per_week`, `content_brief`, `last_posted_at` (migration) | **ĐẠT** | `models.py`, migration `0005`, `views.py` `_serialize_channel`/`channels_list_create`/`channel_detail`, `CommunicationAgentPanel.tsx` tab Page/Group, test `test_channel_api_saves_page_group_fields`, ảnh `01-page-group.png` |
| 2. Nút “Soạn nháp” theo page; 3 mẫu reel/caption/One Lesson a Day; biến Hotline/Zalo/link form/ngày thi từ SystemConfig; không đoán giọng fermattech | **ĐẠT** | `prompts.py` `build_page_draft_prompt`/`parse_page_draft_output`, `agent.py` `generate_page_draft`/`get_content_variables`, `views.py` `channel_generate_draft`, test `test_variables_are_read_from_system_config_and_not_hardcoded`, `test_missing_variables_stay_as_placeholders_not_invented`, `test_one_lesson_template_no_registration_cta`, `test_generate_draft_api_creates_draft_plan_and_variant`; ảnh `06-hop-thoai-soan-nhap.png` |
| 3. Hàng chờ Nháp → Chờ duyệt → Đã duyệt → Đã đăng (chị tự đánh dấu + dán link); chặn cứng chưa duyệt | **ĐẠT** | `views.py` `draft_submit`/`draft_approve`/`draft_mark_published`, guard `post_variant_mark_published`, chặn `post_plan_publish_now` với draft GĐ1; test `test_hard_block_unapproved_cannot_be_marked_published`, `test_submit_approve_edit_resets_then_approve_and_mark_published`, `test_gd1_draft_cannot_bypass_approval_via_publish_now`; ảnh `02-hang-cho-duyet.png` |
| 4. Ghi chú giọng văn/chỉnh sửa lưu vào bảng mới và nhét vào prompt lần sau | **ĐẠT** | `VoiceNote`, `views.py` `voice_notes_list_create` + tự lưu khi `post_variant_detail` sửa content, `agent.py` `get_voice_notes_for_channel`; test `test_voice_notes_are_injected_into_next_prompt_and_edit_saves_note`; ảnh `05-ghi-chu-giong-van.png` |
| 5. Lịch + cảnh báo sót theo page; nhắc qua `notify_workspace` | **ĐẠT** | `agent.py` `channel_schedule_status`/`check_schedule_alerts`, API `schedule/`, `schedule/check-alerts/`, lệnh `check_publishing_schedule`; test `test_schedule_row_flags_overdue_when_never_posted`, `test_schedule_row_due_soon_and_ok`, `test_check_schedule_alerts_notifies_workspace_idempotently`, `test_schedule_api_and_action_endpoints`; ảnh `03-lich-canh-bao.png` |
| 6. Khu dán bình luận/tin nhắn, agent tóm tắt + gắn cờ, không tự trả lời | **ĐẠT** | `SocialInboxItem`, `agent.py` `analyze_inbox_item`, prompt cấm trả lời, API `inbox/`, `inbox/<id>/mark-handled/`; test `test_inbox_create_summarizes_and_flags_without_replying`, `test_inbox_keeps_raw_text_when_ai_fails`, `test_inbox_requires_text_and_parses_flags`; ảnh `04-binh-luan-tin-nhan.png` |
| 7. Không lưu mật khẩu Facebook; token GĐ2 mã hoá bằng `publishing/security.py` | **ĐẠT (phần GĐ1)** | Không thêm trường mật khẩu; channel vẫn dùng `encrypted_config`/`security.py`; test hiện có `test_channel_api_never_exposes_raw_tokens` + `test_fernet_config_encryption_and_decryption`. GĐ2 chưa triển khai nối Meta. |
| Tái dùng module publishing, không đụng examination/attendance/work_schedule | **ĐẠT** | `git status` chỉ có file trong `backend/publishing`, `src/components/publishing`, `docs/publishing-agent-gd1`, `KET-QUA.md`. |
| Test mới + `python manage.py test publishing` xanh | **ĐẠT** | Chạy bằng `/tmp/ftvenv/bin/python manage.py test publishing`: **Ran 75 tests — OK** (55 test cũ + 20 test mới). |
| `npm run lint` + build xanh | **ĐẠT** | `npm run lint`: 0 errors (826 warnings toàn repo, không phải lỗi); `npm run build`: ✓ built in 37.81s. |
| KET-QUA.md liệt kê file, ảnh chụp màn hình từng màn | **ĐẠT** | File này + `docs/publishing-agent-gd1/*.png`. |

## Chỗ chưa chắc / cần chủ quyết

1. **Kiểm tài liệu Meta API (GĐ2): CHƯA KIỂM CHỨNG ĐƯỢC.** Phiên này không được cấp quyền dùng WebFetch/WebSearch nên không đọc được tài liệu Meta hiện hành; không ghi đoán quyền/xét duyệt vào code. Cần Dev/chủ kiểm tra trực tiếp tài liệu Meta Graph API (quyền đăng Page, đọc bình luận/tin nhắn, App Review/Advanced Access) trước khi làm GĐ2.
2. **Ảnh chụp màn hình dùng dữ liệu mẫu qua một trang preview tạm (đã xoá sau khi chụp)**, không phải dữ liệu production hay backend thật đang chạy; giao diện là component React thật (`CommunicationAgentPanel`) chạy trong Vite.
3. **Lịch định kỳ gửi cảnh báo**: đã có lệnh `python manage.py check_publishing_schedule` và nút “Kiểm tra & gửi nhắc”; chưa tạo/cài timer systemd vì việc thêm dịch vụ thường trực cần chủ duyệt/quyết định.
4. **One Lesson a Day**: prompt cấm kêu gọi đăng ký và cấm chèn link form; nếu AI vẫn lỡ đưa “đăng ký” vào bản nháp thì hệ thống cảnh báo cho chị kiểm tra, chưa tự xoá nội dung (tránh làm hỏng câu chữ).
5. **`target_per_week` mặc định 3** cho các kênh đã có sau migration; chị sửa lại theo thực tế trên màn Page/Group.
6. **Chức năng Meta API/đăng tự động, đọc bình luận tự động thuộc GĐ2**, chưa làm trong phiếu này.
