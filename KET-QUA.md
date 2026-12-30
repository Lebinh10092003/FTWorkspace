# KẾT QUẢ — Bài website: sắp xếp theo ngày & sửa bài cũ

Nhánh: `task/bai-website-sap-ngay` (tách từ `task/job-30110705-hq` / nền `155989c`).

## Ghi chú phạm vi (điểm không khớp trong phiếu)

Phiếu ghi đường dẫn `src/components/news-posts/NewsPostCenter.tsx`, `backend/news_posts`, nhưng mô tả (trang “Đăng bài website”, “bài cũ” nhập tháng 7, trạng thái nháp/đăng/đã đăng, quy tắc “không sửa bản đã đăng lên website mà không đăng lại”, nhánh `task/bai-website-sap-ngay`) khớp với trang **Bài website (tin.fermat.vn)**: `src/components/publishing/SiteArticleStudio.tsx` + `backend/site_articles` (model `SiteArticle`, lệnh `import_legacy_articles` nhập 167 **bài cũ** tháng 7, các trạng thái `draft / scheduled / published / archived`).
`NewsPostCenter` / `backend/news_posts` là trang “Tin bài (AI Studio)”, model `NewsPost` chỉ có `draft / generating / completed / failed`, không có ngày đăng website, không có bài cũ tháng 7 và không có luồng “đăng lại”.
→ Đã làm theo `SiteArticle` / `SiteArticleStudio` / `backend/site_articles`; **không sửa** `NewsPostCenter`/`backend/news_posts`. Nếu chủ thực sự muốn sửa trang “Tin bài (AI)” thì cần phiếu riêng.

## Đã làm gì

### 1. Sắp xếp danh sách bài website
- **Backend** (`backend/site_articles/views.py`, `articles_list_create`): sắp theo `Coalesce(published_at, created_at)` giảm dần, `nulls_last`, phụ `-id` (ổn định khi trùng ngày). Nghĩa là bài đã đăng xếp theo **ngày đăng**, bài chưa đăng (nháp) xếp theo **ngày tạo**; bài cũ tháng 7 không còn bị đẩy lên đầu chỉ vì vừa được nhập.
- **Public feed** (`public_feed`): thêm phụ `-id` sau `-published_at`.
- **Frontend** (`SiteArticleStudio.tsx`): có `sortArticles` (cùng quy tắc, phòng khi API trả thứ tự khác) và hiển thị ngày `Đăng/Tạo dd/MM/yyyy` theo múi giờ `Asia/Ho_Chi_Minh` (`Intl.DateTimeFormat` với `timeZone`). Đặt ngày lên đầu dòng meta để không bị cắt trên mobile.
- Ô thời gian thông báo (`fmt`) cũng dùng `Asia/Ho_Chi_Minh`.

### 2. Sửa bài ở mọi trạng thái
- Mở danh sách bấm vào bất kỳ bài nào (kể cả bài cũ đã đăng) đều mở `ArticleEditor`.
- **Nháp (`draft`), hẹn giờ (`scheduled`), lưu trữ (`archived`)**: `Lưu nháp` (PATCH) hoạt động bình thường; `Xuất bản` lưu rồi đăng.
- **Đã xuất bản (`published`, gồm bài cũ tháng 7)**:
  - Vẫn mở editor và sửa nội dung bình thường.
  - Bỏ nút `Lưu nháp` (và backend trả `409` nếu gọi PATCH trực tiếp vào bài `published`) để không âm thầm sửa bài đang sống trên website.
  - Nút `Cập nhật bài đã đăng` gửi nội dung kèm yêu cầu `POST /publish/`; backend áp dụng nội dung rồi đăng lại trong một bước (tạo revision, cập nhật `published_at`, `sync_state = pending`). Giữ quy tắc “không sửa bản đã đăng lên website mà không đăng lại”.
  - Giữ nguyên **slug** khi không đổi (kể cả slug bài cũ dài > 80 ký tự, trước đây bị `save()` rút gọn khi sửa); nới giới hạn title/h1/seo_title trong `_apply_payload` lên 500 đúng theo model để không cắt tiêu đề bài cũ.
  - Xóa bài đã đăng vẫn chuyển sang `archived` (không bị guard 409 chặn).
- Quyền: chỉ owner bài hoặc `ADMIN`/`MANAGER` mới sửa/đăng lại; người khác chỉ xem bài `is_shared`.

### 3. Kiểm thử & kiểm chứng
- Thêm `SiteArticleOrderAndEditTests` (3 test) trong `backend/site_articles/tests.py`: thứ tự (ngày đăng/ngày tạo, phụ id, bài cũ tháng 7 xuống dưới, có `createdAt`), PATCH theo từng trạng thái + 409 với bài đã đăng + xóa bài đã đăng -> lưu trữ, cập nhật bài cũ dài kèm giữ slug và tạo revision.
- Chạy `/tmp/tv/bin/python manage.py test site_articles -v 2`: **25 test OK**.
- `npm run lint`: **0 error** (856 warning sẵn có toàn repo).
- `npm run build`: **built thành công** (Vite, chỉ cảnh báo chunk lớn sẵn có).
- Playwright thật (`/tmp/run_site_articles_e2e.py`, Django thật + SQLite tạm + Chromium):
  - Seed 4 bài: đăng 20/12/2026 (lưu UTC 19/12 18:30), đăng 10/12/2026, nháp tạo 01/12/2026 (UTC 30/11 18:00), bài cũ 24/07/2026.
  - Kiểm DOM: đúng thứ tự `[Fermat ra mắt nền tảng mới, Hợp tác chuyển đổi số trường học, Bản nháp bài tháng 12, Bài cũ tháng 7]`; ngày hiển thị lần lượt `20/12/2026`, `10/12/2026`, `01/12/2026`, `24/07/2026` (đúng múi giờ Việt Nam, dd/MM/yyyy).
  - Kiểm sửa bài cũ: mở bài cũ tháng 7 → không còn nút `Lưu nháp`, có `Cập nhật bài đã đăng`; đổi tiêu đề + bấm cập nhật → API trả trạng thái `published`, tiêu đề mới, slug dài cũ giữ nguyên.
  - Ảnh đã tự xem (desktop 1440×900, mobile 390×844): `docs/tasks/bai-website-sap-ngay-screens/desktop-list.png`, `mobile-list.png` — bài mới nhất trên đầu, ngày đúng (thư mục ảnh nằm trong `.gitignore`).

## File đã đổi

- `backend/site_articles/views.py`
- `backend/site_articles/tests.py`
- `src/components/publishing/SiteArticleStudio.tsx`
- `src/components/publishing/publishingService.ts`
- `KET-QUA.md`

## Đối chiếu từng tiêu chí

| Tiêu chí | Kết quả | Bằng chứng |
|---|---|---|
| 1. Tìm backend order_by + frontend sort, sửa mới nhất lên đầu, ngày rỗng cuối, phụ id | **ĐẠT** | `articles_list_create` order `Coalesce(published_at, created_at) DESC NULLS LAST, id DESC`; `sortArticles` frontend; test ordering OK; E2E đúng thứ tự |
| 1. Ngày hiển thị đúng múi giờ Asia/Ho_Chi_Minh, dd/MM/yyyy | **ĐẠT** | `fmtDate` dùng `timeZone: 'Asia/Ho_Chi_Minh'`; E2E UTC 19/12 18:30 → hiện `20/12/2026`, UTC 30/11 18:00 → `01/12/2026`; ảnh desktop/mobile |
| 2. Kiểm mọi trạng thái mở sửa/lưu, gỡ chặn không hợp lý, giữ quy tắc đã đăng phải đăng lại | **ĐẠT** (có lưu ý) | Draft/scheduled/archived PATCH OK; published mở sửa và `Cập nhật bài đã đăng` lưu+đăng lại, PATCH trực tiếp trả 409; test + E2E. Lưu ý: ảnh bìa/tệp đính kèm của bài đã đăng vẫn cập nhật qua endpoint riêng và `touch_sync` (xem dưới) |
| 3. Test backend thứ tự | **ĐẠT** | `manage.py test site_articles` 25/25 OK |
| 3. tsc/lint/build sạch | **ĐẠT** | `npm run lint` 0 error; `npm run build` thành công |
| 3. Playwright chụp desktop+mobile, tự xem bài mới nhất trên đầu, ngày đúng | **ĐẠT** | E2E trên + ảnh `docs/tasks/bai-website-sap-ngay-screens/*.png` đã xem |
| 3. Nhánh `task/bai-website-sap-ngay`, commit | **ĐẠT** | commit ngay sau file này |

## Chỗ chưa chắc / còn lại

- **Đường dẫn trong phiếu lệch với thực tế**: đã ghi rõ ở mục Ghi chú phạm vi; cần chủ xác nhận nếu muốn sửa cả trang “Tin bài (AI)”.
- **Ảnh bìa và tệp đính kèm của bài đã xuất bản**: hiện `article_upload_image` / `article_attachment_upload` vẫn cập nhật trực tiếp và `touch_sync()` ngay, chưa đi qua bước “Cập nhật bài đã đăng”. Nếu quy tắc “không sửa bản đã đăng mà không đăng lại” áp cả ảnh bìa/tệp đính kèm thì cần xử lý thêm (lưu chờ duyệt hoặc chặn).
- Trạng thái “đã duyệt” không tồn tại ở `SiteArticle` (chỉ có nháp/hẹn giờ/đã xuất bản/lưu trữ); đã kiểm đủ 4 trạng thái thực tế.
- Test backend chỉ chạy `site_articles` (phạm vi phiếu); không chạy bộ `examination attendance work_schedule` của toàn repo.
