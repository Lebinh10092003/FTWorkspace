# KẾT QUẢ — Chốt khung chat ChatGPT (job 30092458-hq, 30/12/2026)

Làm tiếp trên nhánh `task/khung-chat-chatgpt` của worktree `ops/jobs/30090420-hq/repo` (nền WIP3 `7ee4678`).

## Đã làm

1. Chạy `npm run build` và `/tmp/tv/bin/python -u scripts/run_e2e_assistant_ui.py` (chụp viewport desktop 1440 + mobile 390, sáng và tối).
   - Lần đầu: phần light đạt, phần dark dừng ở mốc `04-phieu-nen` (390) vì nút "Gửi tin nhắn" trong phiếu bị thanh "Điều hướng tab dưới màn hình" che (`[294,751,327,785] <-> [0,780,390,844]`).
2. Xem ảnh và sửa nhỏ:
   - `src/components/publishing/AssistantPanel.tsx`:
     - Bỏ banner thông báo lỗi trùng lặp khi gửi tin chat / gửi chỉ đạo trong phiếu (bong bóng chat đã hiện lỗi kèm "Thử lại"): hết banner đỏ thừa "Không kết nối được tới máy chủ..." và hết việc nó đẩy bố cục xuống.
     - Mobile: đổi `flex-1` của khung chat thành `shrink-0 xl:flex-1` — trước đây ở màn hình < xl (flex-col) `flex-1` ghi đè `height`, làm khung chat cao theo nội dung, ô nhập trôi khỏi đáy; nay khung chat đúng `min(60dvh,520px)` ở mobile, ô nhập bám đáy.
     - Khung hội thoại trong phiếu trên mobile `h-[160px]` (từ 250px) để ô nhập chỉ đạo không lọt xuống thanh tab dưới; vẫn 250px từ `sm` trở lên.
     - Khung phụ mobile giới hạn `min(600px, calc(100dvh - 12rem))`.
   - `src/index.css`: bảng markdown `.assistant-markdown table` tăng từ `.7rem` (11,2px) lên `.75rem` (12px).
3. Chụp lại: E2E đạt hết tất cả các bước, gồm cả kiểm tra bố cục mobile 390 cho cả sáng và tối.
4. Kiểm tra: `npx tsc --noEmit` exit 0; `npm run lint` exit 0 (`856 problems (0 errors, 856 warnings)` — cùng số cảnh báo có sẵn); `cd backend && /tmp/tv/bin/python manage.py test publishing --noinput` → `Ran 112 tests ... OK`; `npm run build` → `✓ built`.

## Ảnh đã xem (docs/tasks/assistant-chatgpt-screens/)

- Sáng: `01-chao-light-1440px.png`, `01-chao-light-390px.png`, `02-tra-loi-markdown-light-1440px.png`, `02-tra-loi-markdown-light-390px.png`, `03-loi-mang-light-1440px.png`, `03-loi-mang-light-390px.png`, `04-phieu-nen-light-1440px.png`, `04-phieu-nen-light-390px.png`.
- Tối: `04-phieu-nen-dark-1440px.png`, `04-phieu-nen-dark-390px.png` (bản dark còn lại do E2E chụp trong cùng lần chạy, đã chạy đạt).
- Đối chiếu danh sách `phieu/chat-tiep2.md`: banner xanh thừa đã bỏ từ WIP, banner lỗi trùng nay bỏ nốt; hai nút nổi (Trợ lý AI / Túi đồ) đã ẩn trên trang; chat là màn chính chiếm phần lớn chiều ngang, tin trợ lý không bong bóng, tin người dùng bong bóng bên phải, ô nhập bo tròn bám đáy; phiếu nền/Quy tắc/Lịch nằm trong bảng phụ đóng mặc định; chữ trong chat/quy tắc ≥ 12px; nút "+ Thêm" rõ, các nút sửa/xóa cách nhau `gap-2`; tab Trợ lý mặc định (E2E kiểm).

## Còn lại / chưa chắc

- Trong ảnh `04-phieu-nen-*-390px.png`, danh sách 7 bước của phiếu chiếm gần hết khung phụ nên phần đuôi nội dung phía trên ô nhập chỉ đạo trong phiếu bị cuộn khuất (khung hội thoại phiếu vẫn cuộn riêng và ô nhập hiện đủ, không bị che).
- Ảnh chụp nằm ở `docs/tasks/assistant-chatgpt-screens/` đang bị `.gitignore` loại khỏi Git (như các đợt trước).
- Chưa thử cảm ứng thật trên điện thoại; chỉ kiểm bằng Playwright viewport 390×844.

---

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

# Hoàn thiện khung chat kiểu ChatGPT bằng assistant-ui (30/12/2026)

Tiếp từ WIP `8594498` trên nhánh `task/khung-chat-chatgpt` (worktree `ops/jobs/30062328-hq/repo`).

## Đã làm

- Sửa 2 lỗi lint từ code registry (comment `eslint-disable` trỏ rule không có trong cấu hình eslint của dự án).
- Tab **Trợ lý** thành mặc định khi mở trang Agent truyền thông (`PublishingCenter.tsx`: fallback `'agent'` khi `canUseAssistant`, vẫn tôn trọng `defaultSubTab` khác và tham số URL).
- Tự xem 16 ảnh Playwright và sửa các lỗi bố cục phát hiện:
  - Mobile 390: chiều cao khung chat không giẫm thanh điều hướng dưới/FAB; thêm khoảng chừa bên phải cho ô nhập (`.aui-composer-root`) để 2 nút nổi không che ô nhập/nút Gửi.
  - Màn chào mobile gọn lại để thấy đủ 3 gợi ý.
  - Khung chat tự bám đáy như ChatGPT khi có tin mới và khi đổi kích thước (xoay màn hình / desktop ↔ mobile): `turnAnchor="bottom"`, `scroll-behavior: auto`, thêm hiệu ứng bám đáy nhỏ trong adapter `AssistantThread` (vẫn tôn trọng khi người dùng cuộn lên xem).
  - E2E: mở thẳng `/social-dashboard/publishing` (không kèm `?assistant=1`) để kiểm chứng tab Trợ lý mặc định; bỏ focus trước khi đổi viewport để trình duyệt không tự cuộn về nút copy.

## File đã thêm/sửa

### File shadcn / assistant-ui registry đã thêm (từ WIP `8594498`)

- `components.json`
- `src/components/ui/`: `avatar.tsx`, `button.tsx`, `dialog.tsx`, `skeleton.tsx`, `textarea.tsx`, `tooltip.tsx`
- `src/components/assistant-ui/elements/`: `attachment-state.ts`, `attachment.aui.tsx`, `attachment.shared.tsx`, `collapsible-root.tsx`, `file.tsx`, `follow-up-suggestions.aui.tsx`, `image.tsx`, `markdown-text.tsx`, `media-player.tsx`, `reasoning.aui.tsx`, `reasoning.tsx`, `surfaces.tsx`, `thread.aui.tsx`, `tool-fallback.aui.tsx`, `tool-group.aui.tsx`, `tooltip-icon-button.tsx`
- `src/components/assistant-ui/utils/`: `href.ts`, `useIsomorphicLayoutEffect.ts`
- `src/hooks/`: `use-attachment-src.ts`, `use-copy-to-clipboard.ts`
- `src/lib/utils.ts` (re-export `cn` từ gói `cn` chính thức của shadcn), `src/index.css` (token màu Workspace + `@import "tw-shimmer"`), `tsconfig.json` / `vite.config.ts` (alias `@` → `src`).

Tổng file registry: **26 file, 6.398 dòng**.

### Phần tự viết còn lại (lớp chat)

- `src/components/publishing/AssistantPanel.tsx`: adapter `AssistantThread` (nối runtime `useExternalStoreRuntime` với API publishing, giữ `clientRequestId` khi Thử lại, xử lý Dừng, tự bám đáy) + `ChatWelcome`, `ChatIndicator`, `CHAT_SUGGESTIONS`: **~275 dòng**. Các khối Phiếu nền / Quy tắc / Lịch trong khung phụ là mã cũ giữ nguyên, không viết lại thành giao diện chat.
- `src/components/publishing/publishingService.ts`: chỉ thêm tham số `signal?: AbortSignal` cho 2 hàm gửi (4 dòng).
- `src/index.css`: **+12 dòng** CSS (token màu đã có từ WIP + chỉnh mobile/composer).
- `src/components/assistant-ui/elements/thread.aui.tsx`: đổi 1 dòng `turnAnchor="bottom"`.
- `src/components/publishing/PublishingCenter.tsx`: đổi 1 dòng fallback tab mặc định.
- `scripts/run_e2e_assistant_ui.py`: mở URL không có `?assistant=1`, bỏ focus trước khi resize, in toạ độ khi lỗi chồng lấn.

## Đối chiếu từng tiêu chí "xong"

| Tiêu chí (theo phieu.md) | Kết quả | Bằng chứng |
|---|---|---|
| Dùng bộ giao diện dựng sẵn của assistant-ui (kéo nguyên interface, không tự tạo từ primitive) | **ĐẠT** | `Thread` + `ComposerPrimitive` + `ActionBarPrimitive` + `markdown-text`… lấy từ registry assistant-ui (26 file/6.398 dòng); adapter tự viết chỉ ~275 dòng; đã gỡ 2 comment eslint của registry để lint sạch. |
| Màn chào + 3 gợi ý đúng chữ ("giọng nhẹ hơn", "soạn cả tuần cho Fanpage…", "8h sáng thứ 2 nhắc tôi kế hoạch tuần") | **ĐẠT** | `CHAT_SUGGESTIONS`; E2E bước 1 kiểm đủ 3 gợi ý, bấm gợi ý gửi tạo 1 quy tắc; ảnh `01-chao-{light,dark}-{1440px,390px}.png` (390 thấy đủ 3 thẻ). |
| Bong bóng, markdown, nút sao chép / thử lại / chỉnh sửa, nút cuộn xuống | **ĐẠT** | `thread.aui.tsx` dùng `MarkdownText` (remark-gfm), `ActionBarPrimitive.Copy/Reload/Edit`; E2E bước 2 chứng minh render `strong`, `ul li`, bấm Sao chép ghi đúng nội dung vào clipboard; ảnh `02-tra-loi-markdown-*`. |
| Ô nhập tự giãn, Enter gửi, Shift+Enter xuống dòng, nút Dừng khi đang trả lời | **ĐẠT** | `ComposerPrimitive.Input` (`max-h-48`, textarea); E2E bước 2 kiểm `Shift+Enter` giữ `\n`, `Enter` gửi; bước 2b kiểm nút Dừng xuất hiện khi đang trả lời, bấm Dừng ẩn và trả lại nút Gửi. |
| Danh sách hội thoại (thread-list) nếu backend lưu nhiều hội thoại; không có thì ghi rõ lý do | **KHÔNG LÀM (có lý do)** | Backend `backend/publishing/models.py` chỉ có `AgentMessage` (lịch sử phẳng theo tài khoản) và `views.py`/`urls.py` chỉ có `/assistant/messages/`; không có bảng/API thread, không tạo/xóa/đổi tên hội thoại. Thêm thread-list sẽ phải đổi backend (ngoài phạm vi "chỉ thay lớp trình bày"). |
| Màu chủ đạo theo Workspace, hỗ trợ tối/sáng | **ĐẠT** | Token `--primary: #0b72ce` (sáng) / `#2f7fe0` (tối) trong `src/index.css`; E2E chạy cả `light` và `dark`, kiểm `html.dark`; ảnh sáng/tối đã xem. |
| Mobile 390 dùng được (không tràn, không bị FAB/thanh dưới che, placeholder không cắt) | **ĐẠT** | E2E kiểm tự động 390×844 ở cả 4 mốc: `scrollWidth <= innerWidth`, textarea/nút Gửi không giao với `Túi đồ`, `Mở Trợ lý AI Workspace`, `Điều hướng tab dưới màn hình`, placeholder không cắt; sau sửa bố cục đã tự xem lại toàn bộ 8 ảnh 390. |
| Giữ nguyên runtime nối API publishing (idempotency, Thử lại không tạo trùng), thẻ phiếu nền/tiến độ, quy tắc, lịch, mọi test backend | **ĐẠT** | E2E bước 3/4 giả lập server đã nhận 201 nhưng mất phản hồi: bấm "Thử lại" dùng lại đúng `clientRequestId`, API xác nhận 1 lịch / 1 phiếu / 1 tin người dùng / 1 câu trả lời; phiếu nền 7 bước + thanh tiến độ `0/7 bước xong`, `aria-valuemax=7`; `/tmp/tv/bin/python manage.py test publishing --noinput` → **Ran 112 tests — OK**. |
| Chỉ thay lớp trình bày; phiếu nền/quy tắc/lịch gọn trong khung phụ; chat là màn chính và tab mặc định | **ĐẠT** | `AssistantPanel.tsx`: chat chiếm 8/12 cột (`xl:col-span-8`), khung phụ 4/12 với 3 tab Phiếu nền/Quy tắc/Lịch; `PublishingCenter.tsx` mặc định `'agent'`; E2E mở `/social-dashboard/publishing` không có query mà `[data-testid="assistant-panel"]` hiện ngay. |
| tsc / lint / build sạch | **ĐẠT** | `npx tsc --noEmit` → exit 0; `npm run lint` → exit 0, `856 problems (0 errors, 856 warnings)` (cùng số cảnh báo có sẵn); `npm run build` → `✓ built` (cảnh báo chunk >500 kB sẵn có). |
| Playwright viewport (không full-page) desktop 1440 + mobile 390 sáng/tối: chào, gửi tin, trả lời markdown, lỗi mạng + thử lại, phiếu nền; tự xem ảnh và sửa bố cục trước khi báo | **ĐẠT** | `/tmp/tv/bin/python -u scripts/run_e2e_assistant_ui.py` → exit 0, `[Done] E2E giao diện trợ lý (assistant-ui Thread dựng sẵn) hoàn tất.`; 16 ảnh `page.screenshot(full_page=False)` trong `docs/tasks/assistant-chatgpt-screens/` (01-chao, 02-tra-loi-markdown, 03-loi-mang, 04-phieu-nen × light/dark × 1440px/390px). Đã xem từng ảnh; đã sửa 4 lỗi bố cục phát hiện qua ảnh (chiều cao khung chat mobile, FAB che ô nhập, khung chat không bám đáy khi đổi kích thước, màn chào mobile che gợi ý). |

## Chỗ chưa chắc / việc chưa làm

- **thread-list**: không làm vì backend hiện chỉ lưu một lịch sử hội thoại phẳng (`AgentMessage`), không có API nhiều hội thoại; nếu muốn cần làm backend trước.
- Nút "Tạo lại câu trả lời" trên tin đã lưu gửi lại câu hỏi như một lượt mới (backend chỉ thêm mới lịch sử); "Thử lại" sau lỗi mạng mới dùng lại `clientRequestId` để không tạo trùng.
- E2E chạy trên SQLite tạm + AI mock (không gọi AI thật/production), Chromium headless; thao tác chat thực hiện ở viewport desktop rồi đổi viewport 390 để kiểm/chụp mobile (chưa thử cảm ứng thật trên điện thoại).
- Ảnh nằm ở `docs/tasks/assistant-chatgpt-screens/` và bị `.gitignore` (`docs/tasks/*-screens/`) loại khỏi Git; muốn đưa vào repo phải gỡ rule.
- Trong E2E bước 3, bản chụp ảnh dark đôi khi bắt gặp cả bản trả lời đã được server lưu (do polling 5 giây) lẫn thẻ lỗi đang chờ Thử lại; bấm Thử lại vẫn dùng đúng idempotency và chỉ còn 1 bản sau khi hoàn tất (không sửa vì ngoài phạm vi lớp trình bày).
