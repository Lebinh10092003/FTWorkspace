# Nhập nhiều trường từ Google Sheet — Kế hoạch triển khai

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Dán link Google Sheet (mỗi tab một trường) → chọn tab → popup rộng, mỗi trường một khung giống hệt hộp thoại nhập một trường → nhập độc lập từng trường.

**Architecture:** Backend xuất Sheet ra .xlsx qua Drive API rồi dùng lại `school_import` cho từng tab. Frontend tách thân `SchoolImportDialog` thành `SchoolImportPanel`, dùng cho cả hộp thoại một trường và từng khung của `SheetSchoolImportDialog`.

**Tech Stack:** Django/DRF, openpyxl, google-api-python-client (Drive v3); React + Tailwind v4.

**Spec:** `docs/superpowers/specs/2026-11-30-sheet-multi-school-import-design.md`

## Global Constraints
- Chỉ nhập Sheet → Web một lần; không đồng bộ, không quét, không ghi ngược Sheet.
- Lỗi một dòng chỉ bỏ dòng; lỗi chung của một trường chỉ bỏ trường đó.
- Ngày sinh đọc từ ô ngày (serial/ISO), không đọc chuỗi hiển thị; giữ số 0 đầu CCCD/SĐT.
- Không tự xếp đợt/phòng/ca/link.
- Vị trí mẫu Phụ lục IV: A STT · B Họ tên · C Ngày sinh · D CCCD · E Lớp · F Cuộc thi · G Lệ phí · H Phụ huynh · I Điện thoại · J Email · K Ghi chú.

## Review Focus
- Khối thông tin trường của tab này không được lọt sang tab khác (hiện `read_workbook` gom metadata mọi tab).
- Nhập trường 1 làm đổi `candidateState` → token xem trước của trường 2 hết hiệu lực; "Nhập tất cả" phải kiểm tra lại từng trường ngay trước khi nhập và dừng trường đó nếu số lượt thay đổi.
- Mỗi lần xuất .xlsx có byte khác nhau (thời điểm trong docProps) → `fileHash` phải là băm nội dung tab, không phải băm file.
- Tab có tiêu đề cột bị đổi tên nhưng giữ vị trí → đọc theo vị trí mẫu kèm lưu ý; tiêu đề không có STT ở cột A thì không đoán theo vị trí.
- Service account không có quyền / link sai → thông báo nêu email cần chia sẻ, không lỗi 500.

---

### Task 1: Đọc tab chắc chắn hơn (`school_import.py`)

**Files:** Modify `backend/examination/school_import.py` · Test `backend/examination/test_school_import.py`

**Interfaces — Produces:**
- `inspect_workbook(content: bytes) -> list[dict]` mỗi tab: `{name, ok, error, rows, school, notes}`.
- `read_workbook_detail(content, sheet_name='') -> dict` khóa `records, metadata, sheet, sheets, notes, digest`.
- `read_workbook(...)` giữ nguyên chữ ký (bọc `read_workbook_detail`).
- `TEMPLATE_COLUMNS = {'stt':0,'name':1,'dob':2,'cccd':3,'className':4,'contests':5,'amount':6,'parent':7,'phone':8,'email':9,'generalNote':10}`.

- [ ] Test `test_contest_header_and_template_positions`: tiêu đề `Cuộc thi (*)\n(chọn danh sách)` → `contests` đọc được; cột I đổi tên "Liên lạc" → `phone` đọc theo vị trí, `notes` có "theo vị trí mẫu".
- [ ] Test `test_metadata_stays_in_its_tab`: 2 tab, mỗi tab có thông tin trường + bảng riêng → `read_workbook(content, 'B')[1]['school'] == 'Trường B'`.
- [ ] Test `test_inspect_reports_unreadable_tab`: tab không có bảng → `ok False`, `error` chứa "Không tìm thấy dòng tiêu đề".
- [ ] Chạy test → FAIL; cài đặt: dò tiêu đề trong 60 dòng đầu; nhận `cuoc thi…`; điền cột thiếu theo `TEMPLATE_COLUMNS` chỉ khi ô A tiêu đề là STT và cột chưa dùng; metadata riêng từng tab (tab chỉ có thông tin, không có bảng, vẫn bổ sung cho file một trường); giới hạn kích thước theo tab; `digest` = sha256 của các dòng tab đã chọn + metadata; `_build_plan` dùng `digest` thay `sha256(content)` và đưa `notes` vào issues mức warning.
- [ ] Chạy `python manage.py test examination.test_school_import` → PASS.

### Task 2: Endpoint Sheet (`school_sheet_import.py`)

**Files:** Create `backend/examination/school_sheet_import.py` · Modify `backend/examination/urls.py`, `school_import.py` (tách `run_school_import(content, options, request, filename) -> Response`) · Test `test_school_import.py`

**Interfaces — Produces:** `POST /api/examination/import/school-sheet` JSON `{action:'tabs'|'preview'|'commit', url, sheet?, ...options như import Excel}`.
- `tabs` → `{spreadsheetId, title, tabs: inspect_workbook(...)}` (tải mới, lưu cache 30 phút theo user + ID).
- `preview` → plan như `/import/school` (dùng cache, hết thì tải lại).
- `commit` → luôn tải mới; 409 khi tab đã đổi.
- `download_spreadsheet(spreadsheet_id) -> tuple[str, bytes]` (patch được trong test); Sheet gốc dùng `files.export_media` xlsx, file .xlsx trên Drive dùng `get_media`; lỗi quyền → `ValueError` nêu `client_email`.

- [ ] Test `test_sheet_import_lists_tabs_and_imports_each_school` (patch `download_spreadsheet`): 2 tab trường A/B + 1 tab lỗi → `tabs` đúng; preview+commit tab A rồi preview+commit tab B → 2 đối tác, 2 nhóm trường.
- [ ] Test link không hợp lệ → 400.
- [ ] Cài đặt, chạy test → PASS.

### Task 3: `SchoolImportPanel` + hộp thoại một trường

**Files:** Create `src/components/examination/SchoolImportPanel.tsx` · Modify `SchoolImportDialog.tsx`

**Interfaces — Produces:**
- `type PanelSource = { kind: 'file'; initialFile: File | null } | { kind: 'sheet'; url: string; sheet: string }`
- `type PanelStatus = { hasSource; checking; canCommit; registrations; skipped; blockers: string[]; done: boolean; school: string }`
- `type SchoolImportPanelHandle = { check(): void; commit(opts?: { revalidate?: boolean }): Promise<ImportResult | null> }`
- `usePartners(idToken)`; types `ImportResult`, `ImportIssue` xuất từ file panel.
- Hộp thoại một trường: tiêu đề + panel + chân như cũ, hiển thị giống trước.

- [ ] `npm run lint` + `npx tsc --noEmit` sạch; mở hộp thoại Excel một trường thấy như cũ.

### Task 4: `SheetSchoolImportDialog` + nút trên trang Nhập dữ liệu

**Files:** Create `src/components/examination/SheetSchoolImportDialog.tsx` · Modify `ImportData.tsx`, `AGENTS.md`

- Bước 1 (hộp thoại thường): ô link, "Đọc Sheet", danh sách tab có ô chọn (mặc định chọn hết tab đọc được; tab lỗi hiện lý do, không chọn được), "Chọn tất cả / Bỏ chọn tất cả", "Tiếp tục với N trường".
- Bước 2: popup `w-[min(144rem,calc(100vw-2rem))]`, lưới `xl:grid-cols-2` khi ≥2 trường; mỗi khung viền, tiêu đề = tên tab, chứa `SchoolImportPanel` nguồn sheet. Xem trước chạy tối đa 2 khung cùng lúc.
- Chân: "N trường sẵn sàng · M lượt · K trường cần xử lý"; nút "Nhập N trường · M lượt đăng ký" gọi lần lượt `commit({revalidate:true})` cho các khung sẵn sàng; trường lỗi không chặn trường khác; xong thì nút "Hoàn tất".
- AGENTS.md: sửa câu "chỉ có một luồng".

- [ ] `npm run lint`, `npx tsc --noEmit`, `python manage.py test examination attendance work_schedule` → sạch.
