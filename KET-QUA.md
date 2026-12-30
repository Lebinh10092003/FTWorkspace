# KẾT QUẢ — Sửa 9 lỗi review việc nạp kiến thức Agent truyền thông

Ngày: 30/12/2026. Làm tiếp trong repo `ops/jobs/30060547-hq/repo`, sửa theo `../REVIEW.md`, không làm ngoài danh sách.

## File đã đổi
- `backend/publishing/knowledge.py`
- `backend/publishing/prompts.py`
- `backend/publishing/agent.py`
- `backend/publishing/quality.py`
- `backend/publishing/test_knowledge_quality.py`
- `KET-QUA.md`

Không tạo file mới (không có file nào cần `git add -N`).

## Đã làm / đối chiếu từng mục

| Mục | Kết quả | Đã làm gì / bằng chứng |
|---|---|---|
| 1 (Cao). Thống nhất biến `{{ten}}`; checker duyệt chặn mọi biến thô | **ĐẠT** | `knowledge.py`: khi ghép excerpt/pending đổi mọi `{ten}` thành `{{ten}}`; `prompts.py`: sửa mọi chỗ hướng dẫn/khung mẫu sang `{{hotline}}`, `{{zalo_link}}`, `{{form_link}}`, `{{exam_date}}`, `{{biến}}`; thêm `find_raw_template_variables()` bắt cả `{x}` và `{{x}}`. `agent.py:approval_content_issues()` dùng hàm này chặn mọi biến thô còn sót (không chỉ 4 biến cấu hình). Test: `test_prompt_variables_are_double_brace`, `test_approval_blocks_every_raw_variable_form`, `test_hotline_and_pending_figures_never_enter_prompt_but_raw_file_kept` (quét prompt không còn biến một ngoặc). |
| 2 (Cao). Chọn mục `##` có chủ đích, không cắt giữa quy tắc | **ĐẠT** | `get_file_excerpt()` chỉ nhận trọn từng mục `##` nếu vừa ngân sách, không cắt giữa mục; bỏ mục `CHỜ CHỦ`/`Nguồn` khỏi excerpt (đã có khối riêng). Nâng ngân sách file/tổng (`DEFAULT_TOTAL_BUDGET=30000`). `tra-loi-binh-luan` ưu tiên "Mẫu theo chủ đề" trước, giữ trọn mục; `an-toan-phap-ly` ưu tiên "Dữ liệu cá nhân" trước, giữ trọn quy tắc. Test: `test_section_selection_keeps_key_rules_whole`, `test_key_content_present_in_prompt_for_each_task_type` (kiểm "Mẫu theo chủ đề", "Lệ phí bao nhiêu?", "Phúc khảo (khiếu nại điểm)", "Không đăng tên đầy đủ, ảnh, video, điểm", "Luật Bảo vệ dữ liệu cá nhân 91/2025" trong prompt từng loại việc). |
| 3 (Cao). `noi-dung-theo-kenh` chọn mục theo `channel.kind` | **ĐẠT** | `knowledge.py` thêm `_CHANNEL_SECTION_BY_KIND`, lọc mục Facebook/Zalo/Website theo kind (có bí danh ngắn `facebook`/`zalo`/`website`, `email_newsletter` dùng Website, kind lạ chỉ lấy Khung chung/Tần suất/Ví dụ). `build_page_draft_prompt()` truyền `channel.kind`. Test: `test_channel_sections_follow_channel_kind` kiểm facebook_page/manual_facebook_group → chỉ Facebook; manual_zalo_group/zalo_personal_group/zalo_oa → chỉ Zalo; web_webhook/web_wordpress/email → chỉ Website; không lẫn mục kênh khác. |
| 4 (Vừa). Hotline `0969 627 162` và số liệu CHỜ CHỦ không vào prompt | **ĐẠT** | `_sanitize_knowledge_text()` thay hotline (mọi dạng dấu cách/chấm) bằng `{{hotline}}`, thay 20 cuộc thi/14 môn, 107 huy chương Vàng, 97,5%, 273/280 thành `[số liệu CHỜ CHỦ]`, áp cho cả excerpt và pending; file gốc trong `knowledge/*.md` giữ nguyên. Test: `test_hotline_and_pending_figures_never_enter_prompt_but_raw_file_kept` (file gốc còn `0969 627 162`; prompt caption/video/comment/weekly/inbox không còn hotline và số liệu CHỜ CHỦ; có `{{hotline}}`). |
| 5 (Vừa). Phân loại ý định xét trả lời bình luận / kế hoạch tuần trước video/reel | **ĐẠT** | `infer_task_type_from_text()` đổi thứ tự: comment reply → weekly plan → video/reel. Test: `test_intent_classification_prefers_comment_reply_and_weekly_plan_over_video` với "trả lời bình luận về video" → `comment_reply`, "kế hoạch tuần có 2 reel" → `weekly_plan`, "soạn kịch bản video 30s về kỳ thi" → `video_script`. |
| 6 (Vừa). `escalate=true` xóa `reply` | **ĐẠT** | `parse_comment_reply_output()` trả `reply=""` khi `escalate` true (giữ flags/reason); prompt comment reply yêu cầu để `reply` rỗng khi escalate. Test: `test_parse_comment_reply_clears_reply_only_when_escalate`, `test_chat_comment_reply_drafts_without_sending` (escalate true → reply rỗng). |
| 7 (Vừa). `quality.py`: ngày/lệ phí phải khớp đúng cuộc thi nhắc trong bài | **ĐẠT** | `quality.py` dựng `_competition_sources()` từ kho kiến thức (bảng markdown + mệnh đề có mã cuộc thi), tách nguồn ngày/lệ phí theo từng mã; A6/A7 chỉ cho phép ngày/lệ phí của chính cuộc thi có trong bài (vẫn cho `exam_date`/chủ đề), không khớp thì trượt kèm cảnh báo nêu rõ ngày/mức tiền thuộc cuộc thi nào và "cảnh báo người duyệt cần đối chiếu". Test: `test_dates_and_fees_must_match_competition_in_draft` (FIMO dùng ngày FIEO 07/03/2027 → A6 trượt, nêu FIEO/FIMO; FIEO đúng ngày → đạt; FIMO lệ phí 250.000đ → đạt A7; SICO dùng 250.000đ → A7 trượt nêu SICO). |
| 8 (Thấp). `generate_page_draft`: chỉ nhận bản sửa khi ít lỗi hơn; `revisionError` không lưu `str(exc)` thô | **ĐẠT** | `agent.py`: so sánh số lỗi bắt buộc của bản sửa với bản đầu, chỉ thay khi ít hơn; khi lỗi gọi AI sửa thì lưu `revisionError` cố định "Không sửa được bản nháp tự động; giữ bản nháp đầu.", log chỉ tên loại lỗi. Test: `test_revision_with_more_failures_is_rejected`, `test_revision_error_does_not_expose_raw_exception` (kiểm cả `plan.quality_check` và response API không chứa chuỗi exception). |
| 9. Test publishing đạt, tsc/lint sạch, `git add -N` file mới, KET-QUA liệt kê từng mục | **ĐẠT một phần (ghi rõ)** | Test: `/tmp/ftvenv/bin/python backend/manage.py test publishing --keepdb` → **111 tests OK** (System check no issues). `npm run lint`: 3 script check (`check:dialogs`, `check:email-renderers`, `check:document-types`) đều OK; bước `tsc --noEmit` không chạy được trong worktree này vì `node_modules` của repo là thư mục rỗng, không có `tsc`/`eslint` (lỗi `sh: 1: tsc: not found`, exit 127). Không sửa file frontend/TS nào. Không có file mới nên không cần `git add -N`. |

## Chỗ chưa chắc / lưu ý
- `npm run lint` chưa chạy trọn được `tsc`/`eslint` do thiếu dependency trong `node_modules` của worktree (môi trường, không phải lỗi code); các bước check script đều đạt, backend test đạt 111/111.
- Bộ đọc `_competition_sources()` lấy nguồn từ chính các file kiến thức hiện có; nếu sau này thêm cuộc thi/mốc mới vào file, cần kiểm lại cách gắn mã–ngày–lệ phí (hiện nhận diện theo mã cuộc thi trong bảng/mệnh đề, có thể gắn cả ngày nhắc hạn nếu cùng câu với mã).
- Bản sửa `generate_page_draft` so theo số mục bắt buộc trượt; nếu bản sửa đổi lỗi này lấy lỗi khác cùng số lượng thì giữ bản đầu (đúng yêu cầu "chỉ nhận khi ít lỗi hơn").
