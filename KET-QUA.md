# KẾT QUẢ — Ghép bản nạp kiến thức lên main mới (job 30075919-hq)

Ngày: 30/12/2026. Nhánh `task/job-30075919-hq` tạo từ `origin/main` (`155989c`, đã có PR #150).
Nguồn: 2 commit `e41b5b4`, `f8cac05` của nhánh `task/job-30060547-hq` (`ops/jobs/30060547-hq/repo`).

## Đã làm gì

1. Tạo nhánh mới từ `origin/main` (`155989c`) và cherry-pick 2 commit nguồn:
   - `91727ed` = cherry-pick `e41b5b4` (Nạp kho kiến thức và tự chấm chất lượng cho Agent truyền thông).
   - `d307179` = cherry-pick `f8cac05` (Vá 9 lỗi review nạp kiến thức Agent truyền thông).
2. Giải xung đột 5 file, giữ cả hai bên:
   - `KET-QUA.md`: viết báo cáo này, giữ nguyên báo cáo PR #150 và báo cáo bản nạp kiến thức ở 2 phụ lục cuối.
   - `backend/publishing/agent.py`: giữ `AgentRule` + `get_agent_rules` của PR #150 và import/`agent_chat` + tự chấm chất lượng của bản kiến thức.
   - `backend/publishing/prompts.py`: giữ `build_assistant_chat_prompt`, `build_job_follow_up_prompt`, `parse_job_follow_up_output` của PR #150 cùng `build_comment_reply_prompt`, `parse_comment_reply_output`, `build_weekly_plan_prompt`, `parse_weekly_plan_output`, `find_raw_template_variables` và phần ghép kiến thức của bản nguồn; `build_page_draft_prompt` giữ cả `rules` của PR #150 và `channel` optional + khối kiến thức.
   - `backend/publishing/views.py`: giữ import `coordinator` (PR #150) và import `infer_draft_type_from_text` / endpoint `agent_chat` / `qualityCheck` của bản kiến thức; toàn bộ endpoint assistant của PR #150 giữ nguyên.
   - `src/components/publishing/CommunicationAgentPanel.tsx`: giữ tab "Trợ lý" (`AssistantPanel`, PR #150) và ô "Chat với agent truyền thông" + khối "Tự chấm checklist" của bản kiến thức.
3. Xử lý trùng số migration: migration của bản kiến thức đổi từ `0006_postplan_quality_check_draft_types.py` thành `0008_postplan_quality_check_draft_types.py`, phụ thuộc `0007_assistant_request_log` (của PR #150), giữ được cả hai nhánh migration.
4. Trợ lý chính (chat) dùng kiến thức khi soạn bài/kịch bản:
   - `build_assistant_chat_prompt` tự nhận loại việc bằng `infer_task_type_from_text(message)` và chèn `build_knowledge_prompt_block(task_type)` (kèm khối "CHỜ CHỦ — KHÔNG ĐƯỢC TỰ ĐIỀN" và quy tắc không bịa số liệu, giữ `{{hotline}}`/`{{form_link}}`/`{{exam_date}}`/`{{zalo_link}}`).
   - `build_job_follow_up_prompt` cũng chèn khối kiến thức theo chỉ đạo và loại bản nháp đang có (ưu tiên kiến thức video nếu nháp/chỉ đạo là video/reel).
   - Thêm test `test_main_assistant_chat_uses_knowledge_when_composing_script_or_post`.
5. Cập nhật 1 test cũ của PR #150: `test_long_job_weekly_created_immediately_processed_in_background` đổi kỳ vọng số lần gọi AI từ 7 → 14, vì mỗi bản nháp trong fixture trượt tự chấm checklist (thiếu ngày thi/link form) nên được sửa thêm đúng 1 lần theo tính năng mới; vẫn kiểm 7 nháp, không tự đăng.

Không đụng `src/components/assistant-ui`.

## File đã đổi (so với `origin/main` 155989c)

- `KET-QUA.md`
- `backend/publishing/agent.py`
- `backend/publishing/knowledge.py`
- `backend/publishing/knowledge/INDEX.md`
- `backend/publishing/knowledge/an-toan-phap-ly.md`
- `backend/publishing/knowledge/lich-noi-dung.md`
- `backend/publishing/knowledge/noi-dung-theo-kenh.md`
- `backend/publishing/knowledge/thuong-hieu.md`
- `backend/publishing/knowledge/tieu-chi-chat-luong.md`
- `backend/publishing/knowledge/tra-loi-binh-luan.md`
- `backend/publishing/knowledge/video.md`
- `backend/publishing/migrations/0008_postplan_quality_check_draft_types.py`
- `backend/publishing/models.py`
- `backend/publishing/prompts.py`
- `backend/publishing/quality.py`
- `backend/publishing/test_agent_gd1b.py`
- `backend/publishing/test_knowledge_quality.py`
- `backend/publishing/urls.py`
- `backend/publishing/views.py`
- `src/components/publishing/CommunicationAgentPanel.tsx`
- `src/components/publishing/publishingService.ts`
- `src/components/publishing/publishingTypes.ts`

## Đối chiếu từng tiêu chí "xong" của phiếu

| Tiêu chí | Kết quả | Bằng chứng |
|---|---|---|
| Nhánh mới từ `origin/main`, cherry-pick 2 commit `e41b5b4`, `f8cac05` | **ĐẠT** | Nhánh `task/job-30075919-hq`; `git log --oneline -4`: `d307179`, `91727ed`, `155989c` (gốc `origin/main`) |
| Giải xung đột ở KET-QUA.md, agent.py, prompts.py, views.py, CommunicationAgentPanel.tsx | **ĐẠT** | Không còn marker `<<<<<<<`/`>>>>>>>`; cả 5 file giữ đủ chức năng hai bên (mục 2 phần "Đã làm gì") |
| Giữ mọi tính năng PR #150 (chỉ đạo phiếu, race steps, idempotency, detect_teach_rule...) | **ĐẠT** | `test_agent_gd1b.py` toàn bộ class GĐ1b/phiếu/race/idempotency/rule/lịch đạt trong tổng 142 test; `coordinator.py`, `assistant-ui` không bị sửa |
| Giữ mọi sửa kiến thức/kiểm chất lượng (khối kiến thức, chấm checklist, sửa 1 lần, 9 lỗi review) | **ĐẠT** | `test_knowledge_quality.py` 19 test (18 cũ + 1 test trợ lý chính) đạt; `knowledge.py`, `quality.py`, `knowledge/*.md` giữ nguyên từ `f8cac05` |
| Trợ lý chính (chat) dùng kiến thức khi soạn bài/kịch bản | **ĐẠT** | `build_assistant_chat_prompt` + `build_job_follow_up_prompt` chèn `build_knowledge_prompt_block`; test `test_main_assistant_chat_uses_knowledge_when_composing_script_or_post` kiểm `Nguồn: video.md`, "Cấu trúc kịch bản (mẫu)", "Hook (0–3 s)", "CHỜ CHỦ — KHÔNG ĐƯỢC TỰ ĐIỀN", `{{hotline}}`, không lộ hotline thật |
| Toàn bộ test publishing đạt (ghi số) | **ĐẠT** | `/tmp/ftvenv/bin/python manage.py test publishing` → **Ran 142 tests ... OK** (System check identified no issues) |
| tsc/lint sạch | **ĐẠT** | `npm run lint` exit 0: 3 script check OK, `tsc --noEmit` OK, `eslint src` 0 errors (859 warnings có sẵn, không lỗi) — đã `npm ci --offline` vào `node_modules` cục bộ để chạy |
| Commit | **ĐẠT** | Commit trên nhánh `task/job-30075919-hq` (2 commit cherry-pick + commit vá ghép/báo cáo) |
| Không đụng `src/components/assistant-ui` | **ĐẠT** | `git diff 155989c --stat -- src/components/assistant-ui` rỗng |

## Chỗ chưa chắc / lưu ý

- `test_agent_gd1b.py` phải tăng kỳ vọng `mock_ai.call_count` 7 → 14 cho kịch bản phiếu nền soạn 7 nháp: đây là hệ quả trực tiếp của tự chấm checklist (nháp mẫu trượt rồi được sửa 1 lần), không phải nới lỏng hành vi; các kiểm tra 7 nháp/nháp trạng thái draft/không tự đăng vẫn giữ nguyên.
- Checker chất lượng vẫn là bộ quy tắc heuristic như báo cáo nguồn (câu vi phạm diễn đạt lạ có thể lọt; `quality_check` không tự chấm lại khi sửa tay).
- `npm ci` đã thay symlink `node_modules` rỗng trỏ ra ngoài bằng thư mục cục bộ trong worktree để chạy tsc/eslint; không ảnh hưởng git (không commit `node_modules`).
- Không bấm thử UI trên trình duyệt; phần FE kiểm bằng `tsc` + `eslint`.

---

## Phụ lục A — Báo cáo PR #150 (giữ nguyên từ `origin/main`)

# KẾT QUẢ — Hoàn thiện khung chat (nền job 30024110-hq)

Nền: `ops/jobs/30024110-hq/repo` (kết quả thay khung chat bằng `@assistant-ui/react`), trên nền GĐ1b+review `ops/jobs/30022244-hq/repo`.
Làm tiếp trên nhánh `task/job-30032217-hq` của worktree `ops/jobs/30032217-hq/repo`.

## Thư viện / phiên bản đã dùng (giữ nguyên từ nền)

- **`@assistant-ui/react@0.16.1`**, **`@assistant-ui/react-markdown@0.14.31`**, **`remark-gfm@4.0.1`**; runtime `useExternalStoreRuntime` nối API publishing (`/api/publishing/assistant/...`).
- Phụ thuộc kéo theo: `nanoid@6.0.2` (engines `^22 || ^24 || >=26`, nằm dưới `@assistant-ui/core` và `assistant-stream`).

## Các commit (theo đúng thứ tự yêu cầu)

| Commit | Nội dung |
|---|---|
| `8823f8f` | **Nền GĐ1b + sửa review** (agent truyền thông publishing: backend `coordinator.py`, API/UI GĐ1b, test, E2E GĐ1b) — commit riêng TRƯỚC |
| `55b2832` | **FE thư viện chat**: thay khung chat tự dựng bằng `@assistant-ui/react` (AssistantPanel, index.css, package.json/lock, E2E assistant-ui) |
| `ff49ea1` | **Backend chống trùng khi Thử lại** (`clientRequestId`): model `AssistantRequestLog` + migration 0007, sửa 2 endpoint messages, 6 test backend |
| `2a03ddf` | **FE/E2E hoàn thiện**: Thử lại idempotent, bố cục mobile 390, thanh tiến độ phiếu, E2E thật (Enter/Shift+Enter/Sao chép/cuộn), ảnh viewport; chốt Node >=22 ở `deploy.sh` + `engines` |
| (commit báo cáo này) | `KET-QUA.md` |

Backend publishing giữ nguyên so với nền ở commit `55b2832`; các thay đổi backend sau đó chỉ nằm trong commit `ff49ea1`.

## Đã làm gì

### 1. Test E2E thật (`scripts/run_e2e_assistant_ui.py`)
- **Shift+Enter xuống dòng**: gõ `dòng một` + `Shift+Enter` + `dòng hai`; kiểm `textarea.value === "dòng một\ndòng hai"` và chưa có tin nào được gửi.
- **Enter gửi**: gõ tin, bấm `Enter`; chờ ô nhập tự xoá, tin trả lời markdown (`<strong>`, `<ul><li>`) hiện ra.
- **Bấm Sao chép**: bấm nút `aria-label="Sao chép tin nhắn"` của tin trả lời; bắt `navigator.clipboard.writeText` (grant quyền clipboard) và kiểm nội dung chép có `Chào chị Phương!`.
- **Cuộn tự động khi tin dài**: gửi 3 tin dài (~350 ký tự) vào hội thoại; kiểm viewport có thanh cuộn (`scrollHeight > clientHeight`) và `scrollTop + clientHeight >= scrollHeight - 6`, tin cuối nằm trong tầm nhìn.
- Chạy cho cả **sáng và tối**, 2 người dùng riêng (`phuong@fermat.vn`, `phuong.dark@fermat.vn`).

### 2. "Thử lại" (onReload) không tạo trùng — idempotency bằng client request id
- **Backend**: thêm model `AssistantRequestLog(user, scope, request_id, response)` với ràng buộc duy nhất `(user, scope, request_id)` (migration `0007_assistant_request_log`).
  - `POST /api/publishing/assistant/messages/` và `POST /api/publishing/assistant/jobs/<id>/messages/` nhận `clientRequestId` (chấp nhận cả `client_request_id`/`requestId`/`request_id`).
  - Lần đầu: giành khóa bằng 1 `INSERT` ngắn (không bọc transaction quanh lời gọi AI), xử lý xong lưu id các bản ghi (`userMessageId`, `assistantMessageId`, `ruleId`, `scheduleId`, `jobId`, hoặc `ackId`/`jobId`).
  - Lần gửi lại cùng `clientRequestId`: **trả lại đúng kết quả cũ** (cùng phiếu/lịch/quy tắc/tin nhắn), không tạo bản ghi mới.
  - Request cùng id đang xử lý dở: trả **409** kèm thông báo; quá 90 giây (tiến trình chết) thì cho xử lý lại.
  - Nếu không gửi `clientRequestId` thì giữ hành vi cũ (không đổi các test/API sẵn có).
- **Frontend**: `newClientRequestId()` tạo id cho từng lượt gửi (giữ trong `PendingTurn`); lần gửi đầu và mọi lần bấm "Thử lại" dùng **cùng một id** (`AssistantPanel.tsx` → `agentService.sendAssistantMessage(..., clientRequestId)` / `sendJobMessage(..., clientRequestId)`).
- **Test backend** `AssistantRetryIdempotencyTests` (6 test): gửi lại cùng id cho phiếu (1 phiếu, 2 tin, 7 bước), lịch (1 lịch), quy tắc + chat (AI chỉ gọi 1 lần), chỉ đạo trong phiếu (1 bước follow-up, 2 tin), khác id/khác người dùng tách riêng, log đang xử lý → 409 và log quá hạn → xử lý lại.
- **E2E thật cho kịch bản "server đã nhận nhưng mất phản hồi"**: route `route.fetch()` (request tới Django thật, trả 201) rồi `route.abort("failed")` để trình duyệt thấy lỗi mạng; bấm "Thử lại"; kiểm:
  - request thử lại mang đúng cùng `clientRequestId` như lần đầu;
  - API đọc lại: lịch tạo từ chat chỉ **1** (ngoài lịch mặc định), phiếu chỉ **1** (7 bước), tin nhắn người dùng/câu trả lời của lượt đó chỉ **1**;
  - làm cho cả lịch (mốc 02) và phiếu (mốc 04).

### 3. Bố cục mobile 390 & giao diện (`src/components/publishing/AssistantPanel.tsx`)
- **FAB & thanh dưới không che ô nhập/nút Gửi**: panel trợ lý thêm `padding-bottom` mobile `pb-[calc(4rem+env(safe-area-inset-bottom,0px))]` (cùng đệm sẵn có của frame/publishing); chiều cao vùng tin nhắn mobile thu gọn (`max-h-[30vh] sm:max-h-[440px]`, chat trong phiếu `max-h-[135px]`) để hộp chat vừa vùng nhìn thấy; cuộn tới mốc phiếu ở cuối trang để phần đệm đưa ô nhập lên trên FAB/thanh dưới. E2E kiểm bằng hình học bounding box: không giao nhau giữa `textarea`/nút Gửi (chính) và nút Gửi chỉ đạo (phiếu) với 2 FAB (`Mở Trợ lý AI Workspace`, `Túi đồ`) và `nav[aria-label="Điều hướng tab dưới màn hình"]`.
- **Placeholder không bị cắt**: rút gọn placeholder ô chỉ đạo trong phiếu thành `Hỏi lại/ra lệnh...`; E2E đo bề rộng chữ placeholder bằng canvas so với bề rộng khả dụng của `textarea` cho cả 2 ô nhập.
- **Nút icon >= 40px**: size tường minh `40px` (`h-[40px] w-[40px]` / `min-h-[40px]`) cho Sao chép, Làm mới, đóng thông báo, bật/tắt–sửa–xoá quy tắc, tạm dừng–xoá lịch, Thử lại, Gửi, Thêm, Lưu, Hủy, Hủy phiếu (do root font 15px nên `h-10` chỉ ra 37.5px — đã đổi sang px). E2E quét mọi nút chỉ có icon trong `[data-testid="assistant-panel"]` khi hiển thị: rộng/cao >= 40px.
- **Phiếu có THANH tiến độ**: component `JobProgress` (nhãn `n/total bước xong` + `%` + thanh `role="progressbar"`, `aria-valuemax=total`) hiện ở cả thẻ danh sách phiếu và chi tiết phiếu; E2E kiểm nhãn `0/7 bước xong`, `aria-valuemax=7` khi giao việc dài.
- **Giờ gửi to + tương phản**: `text-[11px]` (trước 10px), màu `text-blue-50` trên bong bóng người dùng, `text-slate-600 dark:text-slate-300` trên bong bóng trợ lý; E2E đo `font-size >= 11px` và tỉ lệ tương phản >= 4.5 (tính luminance từ màu thực tế).
- **Bỏ khoảng trống thừa ở chat ít tin**: bỏ `min-h-[560px]` của khung chat và `flex-1` kéo giãn viewport; hạ padding trạng thái rỗng; E2E kiểm sau 1 lượt trao đổi chiều cao khung chat < 560px.

### 4. Ảnh Playwright (viewport, không full-page)
- Chụp lại đủ **16 ảnh** tại `docs/tasks/assistant-ui-screens/` (4 mốc × 1440×900 / 390×844 × sáng/tối) bằng `page.screenshot(full_page=False)`:
  `01-gui-tin-nhan-tra-loi-*`, `02-loi-mang-*`, `03-day-quy-tac-*`, `04-giao-viec-dai-phieu-*`.
- Cuộn đúng khung cuộn (`<main>` trên desktop, window trên mobile) dưới header dính; ảnh desktop lẫn mobile không bị header dính che nội dung.
- Lưu ý: `.gitignore` của dự án có `docs/tasks/*-screens/` nên các ảnh nằm trong working tree, không vào git diff (giống nền trước).

### 5. Node build/deploy
- **CI** (`.github/workflows/ci.yml`, job `frontend`): `actions/setup-node@v4` với **`node-version: '22'`**.
- **Dockerfile**: `FROM node:22-alpine AS frontend-build`.
- **Máy build/kiểm tra ở đây**: `node -v` = **v22.23.4**, `npm` = 10.9.9 (build/lint/tsc/E2E đều chạy Node 22).
- **Deploy**: job `deploy` của CI không cài Node mà SSH sang VPS rồi chạy `deploy.sh` (chạy `npm ci` + `npm run build` trên VPS). Repo không ghi phiên bản Node của VPS; em không SSH VPS để kiểm (theo quy tắc).
- Đã thêm chốt an toàn:
  - `deploy.sh`: trước `npm ci` kiểm `node` major >= 22, nếu thấp hơn báo lỗi rõ và dừng sớm.
  - `package.json` + root `package-lock.json`: `"engines": { "node": ">=22" }`.
  - **Cần chủ kiểm trên VPS**: `node -v` phải >= 22 trước khi deploy (nanoid 6.0.2 yêu cầu `^22 || ^24 || >=26`); nếu VPS còn Node cũ, `deploy.sh` sẽ dừng với thông báo rõ thay vì build/hỏng giữa chừng.

## File đã đổi (so với nền GĐ1b `8823f8f`)

- `backend/publishing/models.py`: thêm `AssistantRequestLog`.
- `backend/publishing/migrations/0007_assistant_request_log.py`: migration mới.
- `backend/publishing/views.py`: helper nhận `clientRequestId`, giành/ghi log, replay kết quả; áp cho `assistant_messages` và `assistant_job_messages`.
- `backend/publishing/test_agent_gd1b.py`: thêm `AssistantRetryIdempotencyTests` (6 test).
- `src/components/publishing/publishingService.ts`: `sendAssistantMessage`/`sendJobMessage` nhận `clientRequestId`.
- `src/components/publishing/AssistantPanel.tsx`: truyền `clientRequestId` + giữ khi Thử lại; `JobProgress`; padding mobile; placeholder; nút icon 40px; giờ gửi; bỏ khoảng trống thừa.
- `scripts/run_e2e_assistant_ui.py`: viết lại để test thật Enter/Shift+Enter/Sao chép/cuộn, kịch bản mất phản hồi + Thử lại không trùng, kiểm bố cục mobile, chụp viewport.
- `deploy.sh`, `package.json`, `package-lock.json`: chốt Node >= 22.
- `KET-QUA.md`: báo cáo này.

## `git diff --numstat` so với nền

### Nền GĐ1b + review (`30ac0dc..8823f8f`) — commit riêng trước

```text
90	45	KET-QUA.md
37	1	backend/publishing/agent.py
1235	0	backend/publishing/coordinator.py
44	0	backend/publishing/management/commands/run_publishing_agent.py
128	0	backend/publishing/migrations/0006_coordinator_assistant.py
186	0	backend/publishing/models.py
165	0	backend/publishing/prompts.py
745	0	backend/publishing/test_agent_gd1b.py
10	0	backend/publishing/urls.py
485	5	backend/publishing/views.py
344	0	scripts/run_e2e_gd1b.py
1	0	src/App.tsx
829	0	src/components/publishing/AssistantPanel.tsx
11	3	src/components/publishing/CommunicationAgentPanel.tsx
13	4	src/components/publishing/PublishingCenter.tsx
160	1	src/components/publishing/publishingService.ts
73	0	src/components/publishing/publishingTypes.ts
```

### FE thư viện chat (`8823f8f..55b2832`) — so với nền GĐ1b

```text
6247	2694	package-lock.json
3	0	package.json
366	0	scripts/run_e2e_assistant_ui.py
2	2	scripts/run_e2e_gd1b.py
376	144	src/components/publishing/AssistantPanel.tsx
26	0	src/index.css
```

**Số dòng chat tự viết bị xoá/thêm chính xác (thay khung chat tự dựng bằng thư viện):**
`AssistantPanel.tsx` tăng **829 → 1061 dòng**: **+376 thêm / −144 xoá** (không phải "khoảng 183 dòng" như báo trước; 1061 − 829 = +232 dòng ròng).

### Hoàn thiện job này (`55b2832..2a03ddf`)

```text
29	0	backend/publishing/migrations/0007_assistant_request_log.py
31	0	backend/publishing/models.py
117	0	backend/publishing/test_agent_gd1b.py
168	9	backend/publishing/views.py
7	0	deploy.sh
3	0	package-lock.json
3	0	package.json
501	55	scripts/run_e2e_assistant_ui.py
116	52	src/components/publishing/AssistantPanel.tsx
4	4	src/components/publishing/publishingService.ts
```

### Tổng FE thư viện chat + hoàn thiện so với nền GĐ1b (`8823f8f..2a03ddf`)

```text
466	170	src/components/publishing/AssistantPanel.tsx
4	4	src/components/publishing/publishingService.ts
26	0	src/index.css
```

(`AssistantPanel.tsx` cuối cùng 1125 dòng; tăng 296 dòng ròng so với bản GĐ1b 829 dòng.)

## Đối chiếu từng tiêu chí "xong"

| Tiêu chí | Kết quả | Bằng chứng |
|---|---|---|
| 1. E2E thật: Enter gửi, Shift+Enter xuống dòng, cuộn tự động khi tin dài, bấm Sao chép | **ĐẠT** | `scripts/run_e2e_assistant_ui.py` các bước 1 và 5 chạy trên trình duyệt thật (Chromium headless), cả light/dark; log `[OK] Clipboard sau khi bấm Sao chép: '**Chào chị Phương!** ...'`, `[OK] Cuộn tới đáy: scrollTop=1248/1248`; assert `Shift+Enter` giữ `\n` và không gửi, `Enter` gửi thành công. |
| 2. "Thử lại" không tạo trùng phiếu/lịch/quy tắc khi server đã nhận mà mất phản hồi (client request id idempotency), có test backend + E2E | **ĐẠT** | Backend: `AssistantRequestLog` + migration 0007, `views.py` replay theo `clientRequestId`; `manage.py test publishing` → **Ran 105 tests — OK** (6 test mới `AssistantRetryIdempotencyTests`). E2E: route `route.fetch()` + `route.abort()` (server nhận 201, client mất phản hồi) cho lịch và phiếu; kiểm request thử lại cùng `clientRequestId`, API xác nhận 1 lịch / 1 phiếu (7 bước) / 1 tin người dùng / 1 câu trả lời. |
| 3. Commit nền GĐ1b + sửa review riêng TRƯỚC, rồi commit FE thư viện chat; KET-QUA đính `git diff --numstat` so với nền, đúng số dòng xoá/thêm; xác nhận Node build/deploy | **ĐẠT** (riêng VPS Node: xem "Chỗ chưa chắc") | `git log`: `8823f8f` (nền GĐ1b+review) → `55b2832` (FE thư viện chat) → `ff49ea1` (backend idempotency) → `2a03ddf` (FE/E2E hoàn thiện) → commit KET-QUA. Numstat đính ở trên: `AssistantPanel.tsx` của commit FE là **+376/−144** (829→1061); tổng so với nền GĐ1b là +466/−170 (829→1125). Node: CI dùng **Node 22**, Dockerfile `node:22-alpine`, máy build v22.23.4; `deploy.sh` chốt `>=22`. |
| 4. Mobile 390: FAB + thanh dưới không che ô nhập/nút Gửi (padding-bottom); placeholder không cắt; nút icon >= 40px; phiếu có THANH tiến độ n/7 bước; giờ gửi to + tương phản; bỏ khoảng trống thừa chat ít tin | **ĐẠT** (ảnh đã xem lại) | E2E kiểm tự động trên viewport 390×844: không giao nhau giữa ô nhập/nút Gửi (chat + phiếu) với 2 FAB và thanh điều hướng dưới; placeholder vừa bề rộng cho cả chat và phiếu; mọi nút chỉ có icon trong panel >= 40×40px; `[data-testid="assistant-job-progress-label"]` = `0/7 bước xong`, `role="progressbar" aria-valuemax="7"`; giờ gửi font >= 11px, tương phản >= 4.5; khung chat sau 1 lượt cao < 560px. Ảnh `01/02/03/04-*-390px.png` xác nhận bằng mắt. |
| 5. Chụp lại ảnh Playwright theo viewport (không full-page); test publishing + lint + tsc sạch | **ĐẠT** | `/tmp/tv/bin/python scripts/run_e2e_assistant_ui.py` → exit 0, in `[Done] ... hoàn tất.`, ghi 16 ảnh `page.screenshot(full_page=False)` trong `docs/tasks/assistant-ui-screens/`. `manage.py test publishing --noinput` → 105 tests OK; `manage.py makemigrations --check --dry-run` → No changes detected. `npx tsc --noEmit` → exit 0. `npm run lint` → `856 problems (0 errors, 856 warnings)`, exit 0 (cùng số cảnh báo `no-explicit-any` sẵn có như trước khi sửa). `npm run build` → `✓ built` (cảnh báo chunk >500kB sẵn có). Chạy lại hồi quy `scripts/run_e2e_gd1b.py` → exit 0, `[Done] E2E GĐ1b hoàn tất.` |

## Chỗ chưa chắc / lưu ý

- **Node trên VPS chưa kiểm chứng được**: repo không ghi phiên bản Node của VPS, và em không SSH VPS (theo quy tắc). CI frontend và Dockerfile dùng Node 22; `deploy.sh` giờ sẽ dừng sớm nếu VPS có Node < 22. Cần chủ chạy `node -v` trên VPS (hoặc xem log deploy) để chắc chắn; nếu là Node 20/18 phải nâng trước khi đẩy `main`.
- E2E và test backend vẫn chạy trên SQLite tạm + AI mock (như GĐ1b), chưa gọi AI thật/production.
- Ảnh chụp nằm ở `docs/tasks/assistant-ui-screens/` nhưng bị `.gitignore` của dự án (`docs/tasks/*-screens/`) loại khỏi Git; nếu cần đưa vào commit thì phải gỡ rule đó.
- Idempotency áp cho 2 đường gửi có nút "Thử lại": chat chính (`/assistant/messages/`) và chỉ đạo trong phiếu (`/assistant/jobs/<id>/messages/`). Các nút thêm/sửa quy tắc, lịch ở cột phải không có nút "Thử lại".
- Nếu tiến trình chết giữa chừng sau khi đã tạo log (chưa kịp lưu kết quả), thử lại trong 90 giây đầu nhận 409 "đang được xử lý"; sau 90 giây hệ thống cho xử lý lại.
- Hai nút nổi `Túi đồ` và `Trợ lý AI Workspace` là FAB toàn cục của Workspace, vẫn nổi khi cuộn trang (có thể nằm trên thẻ Quy tắc/Lịch như mọi trang khác); riêng ô nhập/nút Gửi của chat và phiếu đã được đệm và E2E chứng minh không bị che ở 390×844.

---

# Sửa lỗi review vòng 3 (30/12/2026)

Nền: `ops/jobs/30032217-hq/repo` (nhánh `task/job-30032217-hq`), đọc `../REVIEW.md`.

## Từng mục review

| # | Mức | Nội dung | Trạng thái | Bằng chứng / ghi chú |
|---|---|---|---|---|
| 1 | Phạm vi | Review bản cũ thiếu dán `views.py`, `AssistantPanel.tsx`, E2E, `deploy.sh`, `package.json` | ĐẠT (đã xem trực tiếp toàn bộ file trong repo) | Làm trực tiếp trên repo đầy đủ; các mục dưới đã sửa/kiểm trong repo. |
| 2 | Cao | Chỉ đạo khi phiếu đang chạy bị worker ghi đè `steps` cũ (`process_job`/`add_message_to_job`) | ĐẠT | `coordinator.py`: `add_message_to_job` khóa dòng (`select_for_update`), đọc lại `steps`, gộp bước `followup-N`; worker đọc lại `steps` dưới khóa trước mỗi bước và khi chốt phiếu (`_update_running_step`, `_finalize_running_job`), gộp theo `key` thay vì ghi đè cả mảng; bước mới chạy ngay khi phiếu đang chạy hoặc requeue `queued` khi phiếu đã done/failed. Test: `test_followup_merges_live_steps_and_is_not_overwritten_by_stale_object`, `test_followup_while_running_is_processed_and_requeued_after_done`. |
| 3 | Vừa | `views.py` quá 90s chạy lại có thể sinh trùng; cần ghi bản ghi + log nguyên tử | ĐẠT | `coordinator.py` `_commit_assistant_turn`: mọi bản ghi của lượt chat và `AssistantRequestLog.response` ghi trong cùng `transaction.atomic()` (AI gọi ngoài transaction); `views.py`: tiếp quản log quá hạn bằng cập nhật nguyên tử `created_at` làm token thay vì xóa/tạo lại; lượt chậm cũ không ghi đè được sau khi bị tiếp quản. `assistant_job_messages` cũng ghi chỉ đạo + log cùng transaction. Test: `test_assistant_turn_records_and_log_commit_atomically` (lỗi giữa chừng sau khi tạo lịch → rollback, không còn lịch/tin/log; thử lại chỉ 1 lịch), `test_slow_stale_worker_cannot_commit_after_takeover`. |
| 4 | Vừa | `detect_teach_rule`: "Đúng rồi, cảm ơn em" bị lưu thành quy tắc | ĐẠT | `coordinator.py`: mẫu `^dung` loại các câu đồng ý (`dung roi/vay/a/nhe/nha/phai/cam on/lun`) ở cả `detect_teach_rule` và `looks_like_rule_attempt`. Test: `test_teach_rule_does_not_save_agreement` (không tạo `AgentRule`, đi luồng chat bình thường). |
| 5 | Vừa | `parse_schedule_command`: "Soạn cả tuần bài nhắc thi thứ 7" bị hiểu là đặt lịch | ĐẠT | `coordinator.py`: loại câu giao việc soạn hàng loạt/cụm "bài nhắc"; chỉ nhận đặt lịch khi có động từ đặt lịch hoặc "nhắc tôi/em/chị..." / câu bắt đầu bằng "nhắc". Test: `test_schedule_command_does_not_treat_weekly_job_as_schedule` (không tạo lịch, tạo phiếu `weekly_drafts`). |
| 6 | Vừa | `package-lock.json` +6247/−2694 so với `package.json` +3 dòng | ĐẠT (đã giải thích) | Đối chiếu 2 bản lockfile bằng script: **0 gói bị xóa**, **181 gói mới** (từ `@assistant-ui/react`, `@assistant-ui/react-markdown`, `remark-gfm` và các phụ thuộc radix-ui/streamdown…), chỉ **3 gói cũ đổi phiên bản vá**: `@floating-ui/core` 1.8.0→1.8.1, `@floating-ui/dom` 1.8.0→1.8.1, `@floating-ui/utils` 0.2.12→0.2.13 (npm kéo bản vá thỏa range khi thêm phụ thuộc mới). Phần lớn dòng +/− còn lại là npm sắp xếp lại thứ tự key trong lockfile; không nâng/đổi phiên bản lớn ngoài ý muốn. |
| 7 | Vừa | Node trên VPS chưa xác nhận | KHÔNG ĐẠT / CHƯA KIỂM CHỨNG (ngoài quyền) | Không SSH VPS theo quy tắc AGENTS. Đã kiểm tại máy build: `node -v` = `v22.23.4`, `npm` = `10.9.9`; CI dùng Node 22, Dockerfile `node:22-alpine`; `deploy.sh` đã có chốt dừng nếu Node < 22. **Chủ cần chạy `node -v` trên VPS (cần ≥ 22) trước khi đẩy `main`.** |
| 8 | Thấp | FAB có thể đè nội dung khi cuộn; E2E chỉ đo ở vị trí cuộn đã chọn | ĐẠT (sửa + bổ sung kiểm) | `AssistantPanel.tsx`: ô nhập thêm `scroll-mb-[calc(6rem+env(safe-area-inset-bottom,0px))]` để khi focus trình duyệt cuộn ô nhập lên trên thanh dưới/FAB. `scripts/run_e2e_assistant_ui.py`: mỗi mốc mobile 390 đo thêm ở vị trí cuộn mặc định (top 0) và sau khi focus ô nhập, rồi mới đo lại ở vị trí mốc chụp. **Chưa chạy lại script Playwright sau sửa đổi này** (đã `py_compile`; test publishing/tsc/lint đạt). |
| 9 | Thấp | `_assistant_context_lines` đếm nháp chờ duyệt của mọi người dùng | ĐẠT | `coordinator.py`: chỉ đếm `PostPlan` chờ duyệt có biến thể trên kênh người dùng được xem (`accessible_channels`) hoặc do chính người đó tạo. Test: `test_context_pending_drafts_count_respects_channel_access`. |

## File đã đổi (vòng 3)

- `backend/publishing/coordinator.py`: gộp `steps` dưới khóa, worker đọc lại `steps`, requeue bước chỉ đạo; ghi bản ghi + log nguyên tử; sửa nhận diện quy tắc/đặt lịch; lọc nháp theo quyền kênh.
- `backend/publishing/views.py`: tiếp quản log nguyên tử theo token `created_at`; gọi `handle_assistant_message(..., request_log=...)`; ghi chỉ đạo trong phiếu + log cùng transaction.
- `backend/publishing/test_agent_gd1b.py`: thêm `ReviewRound3FixTests` (7 test).
- `src/components/publishing/AssistantPanel.tsx`: `scroll-margin-bottom` cho ô nhập.
- `scripts/run_e2e_assistant_ui.py`: đo bố cục mobile thêm ở vị trí cuộn mặc định và khi focus ô nhập.
- `KET-QUA.md`: mục này.

## Kiểm chứng đã chạy

- `/tmp/ftvenv/bin/python manage.py test publishing`: **112 tests OK**.
- `npx tsc --noEmit`: exit 0.
- `npm run lint`: exit 0 (0 errors, 856 warnings sẵn có).

---

## Phụ lục B — Báo cáo nạp kiến thức / vá 9 lỗi review (giữ nguyên từ nhánh nguồn)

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
