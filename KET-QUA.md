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
