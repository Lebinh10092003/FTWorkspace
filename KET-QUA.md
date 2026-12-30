# KẾT QUẢ — Nạp kho kiến thức vào Agent truyền thông (backend/publishing)

Ngày: 30/12/2026. Phạm vi: `backend/publishing` (backend + migration), `src/components/publishing` (thẻ nháp + chat), file báo cáo này. Không đụng module khác.

## Đã làm gì / file nào đổi

### 1. Kho kiến thức trong repo
- Thêm `backend/publishing/knowledge/` gồm đúng các file từ `~/hermes-workspace/projects/ft-workspace/kien-thuc/`:
  `INDEX.md`, `thuong-hieu.md`, `noi-dung-theo-kenh.md`, `lich-noi-dung.md`, `video.md`, `an-toan-phap-ly.md`, `tra-loi-binh-luan.md`, `tieu-chi-chat-luong.md`.
- **Không** chép `YEU-CAU-TRO-LY.md`. Các mục `CHỜ CHỦ` giữ nguyên văn, không tự điền số liệu (đã `diff -rq` với thư mục nguồn: chỉ khác đúng file YEU-CAU bị loại).

### 2. Nạp kiến thức vào agent theo loại việc
- Thêm `backend/publishing/knowledge.py`:
  - `knowledge_files_for_task()` ánh xạ:
    - `social_post` = thuong-hieu + noi-dung-theo-kenh + an-toan-phap-ly + tieu-chi-chat-luong
    - `video_script` = social_post + video
    - `comment_reply` = thuong-hieu + an-toan-phap-ly + tra-loi-binh-luan + tieu-chi-chat-luong
    - `weekly_plan` = thuong-hieu + noi-dung-theo-kenh + lich-noi-dung + an-toan-phap-ly + tieu-chi-chat-luong
  - Chọn đoạn theo thứ tự ưu tiên mục (##), giới hạn ngân sách chữ từng file ~2.200–2.600 ký tự và tổng ~9.000–12.000 ký tự (khối thực tế 11–14KB thay vì nhồi 67KB).
  - Ghép khối `KHO KIẾN THỨC BẮT BUỘC` + khối `CHỜ CHỦ — KHÔNG ĐƯỢC TỰ ĐIỀN` (nhắc tuyệt đối không bịa hotline, lệ phí, ngày thi, địa chỉ, số liệu; giữ `{{biến}}` và hỏi lại người soạn).
  - `infer_task_type_from_text()` / `infer_draft_type_from_text()` nhận diện yêu cầu chat kiểu "soạn kịch bản video 30s…".
- Sửa `backend/publishing/prompts.py`:
  - `build_page_draft_prompt()` chèn khối kiến thức theo loại bản nháp; thêm quy tắc 5–7 về kho kiến thức/CHỜ CHỦ/checklist.
  - Thêm loại bản nháp `video_script` (cấu trúc bắt buộc `HOOK (0-3 giây)` → `THÂN` → `CTA`, 9:16, logo, phụ đề theo video.md) và `weekly_plan`.
  - Thêm `build_comment_reply_prompt()` (chỉ soạn nháp, có `escalate`, không tự gửi), `parse_comment_reply_output()`, `build_weekly_plan_prompt()`, `parse_weekly_plan_output()`.
  - `build_inbox_summary_prompt()` nạp tri thức `tra-loi-binh-luan` để gắn cờ đúng trường hợp chuyển người thật, vẫn giữ quy tắc KHÔNG soạn câu trả lời.
- Sửa `backend/publishing/agent.py`:
  - `generate_page_draft()` gọi tự chấm sau khi soạn; nếu trượt mục bắt buộc thì gọi AI sửa đúng **1 lần**; còn lỗi thì lưu lý do vào `Plan.quality_check["remainingFailures"]` và `Plan.meta_notes`.
  - Thêm `draft_comment_reply()`, `generate_weekly_plan()`, `agent_chat()`.
- Sửa `backend/publishing/models.py` + migration `0006_postplan_quality_check_draft_types.py`: thêm `PostPlan.quality_check` (JSONField) và choices `video_script`, `weekly_plan`.
- Sửa `backend/publishing/views.py`, `urls.py`:
  - `_serialize_plan()` trả `qualityCheck`/`quality_check`; response soạn nháp trả thêm `qualityCheck`.
  - Thêm `POST /api/publishing/agent/chat/` (chọn loại việc theo câu lệnh; không cần chọn kênh cho kịch bản video; vẫn kiểm quyền kênh nếu có `channelId`).
  - `channels/<id>/draft/` nhận `draftType=video_script`; nếu thiếu `draftType` mà chủ đề có "kịch bản video" thì tự nhận `video_script`.

### 3. Tự chấm checklist chất lượng
- Thêm `backend/publishing/quality.py` — `check_draft_quality()` kiểm các mục BẮT BUỘC từ `tieu-chi-chat-luong.md`:
  - A: hứa kết quả/giải thưởng; "nhất/số 1/duy nhất" và số liệu chung chung; số % không có trong kho / số đang CHỜ CHỦ (107 huy chương, 20 cuộc thi, 97,5%); hotline/SĐT phải khớp biến cấu hình, chặn số cũ 0917 424 226 và "phím 2"; link phải thuộc kênh chính thức/biến; ngày thi/mốc thời gian phải có nguồn (kho kiến thức, biến `exam_date`, chủ đề); lệ phí phải có trong kiến thức; không bịa lời trích dẫn.
  - B: từ ngữ nội bộ (Dev, Trợ lý AI, prompt…); One Lesson a Day không kêu gọi đăng ký/link form.
  - C: bài đăng ký/cuộc thi có CTA, ngày thi, hotline, link form, hashtag; kịch bản video có Hook/Thân/CTA.
  - D: không nêu tên học sinh (khi chưa có đồng ý), không email cá nhân/email cũ; ghi chú biến chưa điền.
- Kết quả lưu `PostPlan.quality_check`, hiển thị trong thẻ nháp (nhãn ĐẠT/KHÔNG ĐẠT, số mục bắt buộc, danh sách từng mục, lý do còn lại; báo "đã thử sửa 1 lần").
- Sửa `src/components/publishing/publishingTypes.ts`, `publishingService.ts`, `CommunicationAgentPanel.tsx`:
  - kiểu `QualityCheck`, `PostPlan.quality_check/meta_notes`, `AgentDraftType` thêm `video_script`, option soạn "Kịch bản video ngắn 30s";
  - thẻ nháp hiển thị khối "Tự chấm checklist";
  - thêm ô "Chat với agent truyền thông" (chọn Page/Group + gõ "soạn kịch bản video 30s về kỳ thi", gọi `/agent/chat/`, tự chuyển sang Hàng chờ duyệt).

### 4. Test
- Thêm `backend/publishing/test_knowledge_quality.py` — **18 test**:
  - Kho kiến thức: file đã chép, không có YEU-CAU, giữ CHỜ CHỦ; ánh xạ file theo loại việc; độ dài trích đoạn có giới hạn.
  - Prompt: đúng mảnh kiến thức theo loại việc (social/video/comment reply/inbox/weekly plan); video có "Cấu trúc kịch bản (mẫu)", HOOK/CTA/9:16/phụ đề; không lẫn kiến thức loại khác; giữ `{{hotline}}`.
  - Checker: bài đạt qua; bắt hứa kết quả, hotline bịa/số cũ, tên học sinh, sai giọng (One Lesson CTA, từ nội bộ, "số 1"), email cũ, số liệu/ngày/lệ phí/link bịa; kịch bản video thiếu Hook/Thân/CTA.
  - Workflow: AI trả bài vi phạm rồi bài tốt → sửa 1 lần và đạt; vẫn vi phạm → chỉ gọi 2 lần (1 lần sửa), lưu lý do vào `meta_notes`; API trả `qualityCheck`.
  - Chat: "soạn kịch bản video 30s về kỳ thi" → `draft_type=video_script`, `reel_script` có HOOK/THÂN/CTA, prompt có video.md; chạy được cả khi không chọn kênh; chat trả lời bình luận chỉ soạn nháp + `escalate`.

## Đối chiếu từng tiêu chí "Xong"

| Mục phiếu | Kết quả | Bằng chứng |
|---|---|---|
| 1. Sao chép kiến thức vào `backend/publishing/knowledge/*.md`, bỏ YEU-CAU, giữ nguyên CHỜ CHỦ | **ĐẠT** | 8 file .md trong `backend/publishing/knowledge/`; `diff -rq` chỉ khác YEU-CAU-TRO-LY.md ở nguồn; test `test_knowledge_files_copied_without_request_sheet_and_keep_cho_cho` |
| 2. Ghép kiến thức theo loại việc, giới hạn độ dài, không bịa khi CHỜ CHỦ | **ĐẠT** | `knowledge.py` `TASK_FILES`, `build_knowledge_prompt_block`; prompt ~11–14KB khối kiến thức (test `test_excerpt_is_bounded_not_full_67kb`, `test_*_prompt_*`); khối `CHỜ CHỦ — KHÔNG ĐƯỢC TỰ ĐIỀN` trong mọi prompt |
| 3. Tự chấm checklist BẮT BUỘC, sửa 1 lần, ghi lý do còn lại vào nháp, hiển thị thẻ nháp | **ĐẠT** | `quality.py`, `generate_page_draft`, `PostPlan.quality_check`, `meta_notes`, khối tự chấm trong `CommunicationAgentPanel.tsx`; test `DraftSelfCheckWorkflowTests` |
| 4. Test mock bài vi phạm bị bắt, bài đạt qua, prompt đúng mảnh, test cũ đạt, chat kịch bản video 30s đúng hook/thân/CTA | **ĐẠT** | `test_knowledge_quality` 18 test; toàn module `publishing`: **Ran 100 tests — OK** (82 cũ + 18 mới); `VideoScriptChatTests` |
| 5. Test publishing đạt, tsc/lint sạch, KET-QUA liệt kê file + số test + việc chưa làm được | **ĐẠT** | `python manage.py test publishing` → 100 OK; `npm run lint` exit 0 (tsc + eslint, 0 errors; còn 829 warnings có sẵn của repo) |

## Chỗ chưa chắc / việc chưa làm được

- Checker là bộ quy tắc heuristic (regex/so khớp kho kiến thức), không phải AI chấm ngữ nghĩa: câu hứa kết quả diễn đạt lạ, tên học sinh không theo mẫu "em/học sinh + Họ Tên", hay số liệu không nằm trong mẫu regex có thể lọt. Khi trượt vẫn chỉ là cảnh báo trong thẻ nháp, chị Phương quyết định duyệt/không.
- Mục E (trình bày) chỉ ghi nhận, không làm trượt (đúng thiết kế checklist: E là [NÊN]).
- `weekly_plan` có backend (kiến thức + prompt + chat) nhưng chưa có nút chọn riêng trong hộp thoại soạn nháp (UI chỉ thêm `video_script`); gọi qua chat "lập kế hoạch tuần…" sẽ trả kế hoạch dạng văn bản, không tạo PostPlan.
- Chưa có test frontend tự động (chỉ chạy `tsc --noEmit` + `eslint`); thẻ nháp/ô chat mới được kiểm qua kiểu dữ liệu và lint, chưa bấm thử trên trình duyệt trong môi trường này.
- Kết quả `quality_check` lưu lúc soạn nháp không tự chấm lại khi chị Phương sửa tay nội dung trên thẻ nháp (cần bấm soạn lại hoặc chấp nhận là kết quả của bản AI).
