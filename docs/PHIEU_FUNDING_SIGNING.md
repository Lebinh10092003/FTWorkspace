# Phiếu: Phiếu đề xuất kinh phí có ký số + lưu BNDC

Chủ giao 07/12/2026. Nhánh: `task/funding-signing`. Mức: lớn (model + API + UI + Word + Drive). Chia 3 đợt, mỗi đợt một PR.

## Quyết định đã chốt với chủ
- "Chữ ký số" = ẢNH chữ ký (tải PNG hoặc vẽ tay) + dấu tên, giờ ký, mã phiếu in lên Word/PDF. Không dùng USB token/CA.
- Mỗi người tự thêm/sửa/xóa chữ ký trong hồ sơ cá nhân. Chưa có chữ ký thì bấm ký phải báo "cần thêm chữ ký trước" và dẫn tới trang thêm.
- Mẫu giữ 4 ô: NGƯỜI LẬP PHIẾU, PHỤ TRÁCH BỘ PHẬN, KẾ TOÁN KIỂM TRA, NGƯỜI PHÊ DUYỆT. Giám đốc KHÔNG ký trên hệ thống; ô PHÊ DUYỆT để trống cho ký tay ngoài giấy.
- Người phụ trách = `UserProfile.manager` của người lập.
- Luồng: Lập phiếu → người lập xác nhận (tự gắn chữ ký ô 1) → thông báo cho manager ký (ô 2) → thông báo kế toán ký (ô 3) → kế toán chọn: In và/hoặc Lưu lên BNDC mục Hành chính / Phiếu đề xuất kinh phí.
- Nếu người lập chính là manager của bộ phận (không có manager trên, hoặc người lập là trưởng ban): tự xác nhận cả ô 1 và ô 2 cùng lúc, chuyển thẳng sang kế toán.
- Sau khi có chữ ký thì phiếu khóa nội dung; sửa lại = hủy các chữ ký, ký lại từ đầu (ghi log).

## Đợt 1 — Chữ ký cá nhân
- Model `UserSignature` (email, ảnh, cập nhật). Lưu file trong media riêng, chỉ chủ sở hữu xem; render vào Word phía server.
- API: GET/PUT/DELETE chữ ký của tôi. UI trong Hồ sơ cá nhân (tải PNG, vẽ canvas, xem trước, xóa).

## Đợt 2 — Quy trình ký
- Mở rộng `FundingProposalRecord`: `status` (draft, wait_manager, wait_accountant, done, rejected), `signatures` (JSON: bước, email, thời điểm, hash nội dung), `locked`.
- API: xác nhận (ký ô 1), ký ô 2, ký ô 3, từ chối kèm lý do, hủy chữ ký khi sửa.
- Thông báo qua `WorkspaceNotification` (target_emails) đúng người của bước kế tiếp.
- Kế toán xác định theo vai trò/module `finance-report` (cần chủ xác nhận danh sách).
- Test: người lập = manager, thiếu chữ ký, sai người ký, ký lặp, sửa sau khi ký.

## Đợt 3 — Xuất + lưu BNDC
- `_signature_strip` chèn ảnh chữ ký + tên + giờ ký vào ô tương ứng; ô phê duyệt trống.
- Nút "In" (PDF/Word) và "Lưu lên BNDC / Hành chính / Phiếu đề xuất kinh phí" cho kế toán sau khi đủ chữ ký. Dùng `funding_archive.py`, cấu hình thư mục qua `FUNDING_PROPOSAL_DRIVE_FOLDER_ID` (chờ chủ gửi link thư mục BNDC).

## Đã chốt thêm (07/12)
- Thư mục lưu = thư mục Drive hiện có `19lI4Pb31gQodj0yyZjV3g8Md_OePgffv` (đúng là BNDC/Hành chính/Phiếu đề xuất kinh phí, trùng FOLDER_ID trong `funding_archive.py`).
- Kế toán ký: `hanh@fermat.edu.vn` (Nguyễn Hải Hà). Cấu hình qua danh sách email kế toán (setting), không hard-code. Ô ký ghi rõ họ tên.
- Tự ký 2 ô khi người lập KHÔNG có `manager` trong hồ sơ: hiện đúng với `dungpv@fermat.edu.vn` (Phạm Việt Dũng) và `liennt@fermat.edu.vn` (Ngô Thị Liên). Quản lý cấp trên (giám đốc) không liên quan.
- Mọi ô ký in rõ họ tên dưới chữ ký.

## Ràng buộc
Không đụng secret; migration thêm cột không phá dữ liệu cũ (phiếu cũ coi như `draft`). Không merge/push khi chưa được chủ duyệt.
