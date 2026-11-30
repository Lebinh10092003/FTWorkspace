# Nhập danh sách nhiều trường từ một Google Sheet

## Mục đích
Mỗi trường gửi một file Excel theo mẫu Phụ lục IV. Khảo thí dán từng file thành một tab trong một Google Sheet chung để theo dõi trực tuyến. Tính năng này nhập cả Sheet đó vào web trong một lần, thay vì nhập từng file Excel.

## Luồng
1. Trang Khảo thí → Nhập dữ liệu có thêm nút **"Nhập từ Google Sheet (nhiều trường)"**. Người dùng dán link Sheet.
2. Web dùng tài khoản dịch vụ (service account) đang có để đọc file và hiện danh sách tab. Tab nào cũng được chọn sẵn, người dùng bỏ chọn tab không cần nhập. Tab không đọc được vẫn hiện trong danh sách, kèm lý do, không chọn được.
3. Popup nhiều trường mở ra, rộng gấp đôi hộp thoại hiện nay. Mỗi tab là một khung lớn có tiêu đề là tên tab, xếp 2 khung một hàng, cuộn dọc. Màn hình hẹp thì xếp 1 cột.
4. Mỗi khung **giống hệt giao diện nhập một trường** hiện nay: đối tác và thông tin trường (đọc sẵn từ khối thông tin ở đầu tab), năm học, 4 ô tổng hợp, bảng kỳ tổ chức, lỗi và lưu ý, bảng "Đối chiếu hồ sơ học sinh". Sửa gì trong khung thì khung đó tự kiểm tra lại như bây giờ.
5. Nút cuối popup: "Nhập N trường · M lượt đăng ký". Mỗi trường được nhập riêng. Trường còn lỗi chung (ví dụ thiếu tên trường) thì bị bỏ qua, các trường khác vẫn nhập. Báo cáo cuối liệt kê kết quả từng trường và các trường bị bỏ qua kèm lý do.

## Cách làm (đã chọn)
- **Đọc Sheet:** backend xuất cả file ra .xlsx qua Drive API (`files.export`, quyền `drive.readonly`, dùng `build_google_credentials`) trong một lần gọi. Sau đó chạy đúng bộ đọc của `school_import.py` cho từng tab. Ngày sinh đọc từ ô ngày thật, không đọc chuỗi hiển thị. Số 0 đầu của CCCD và SĐT được giữ.
- Bản .xlsx đã tải được lưu tạm phía server theo khóa là ID của Sheet. Nhờ vậy, khi người dùng sửa ở một khung, web chỉ kiểm tra lại khung đó mà không tải lại cả file. Bước xác nhận nhập thì tải lại để dùng dữ liệu mới nhất. Mã xem trước hiện có sẽ từ chối nếu tab đã đổi từ lúc xem trước.
- **Giao diện:** tách phần thân của `SchoolImportDialog.tsx` thành component `SchoolImportPanel`. Component này nhận nguồn dữ liệu (file hoặc Sheet + tab) và báo trạng thái (sẵn sàng / số lượt / lỗi) lên popup chứa nó. Hộp thoại nhập một trường và từng khung của popup mới cùng dùng component này.
- Các hướng đã loại: đọc qua Sheets API (ngày sinh thành chuỗi M/D dễ đảo, hoặc thành số không phân biệt được với ô khác); bắt người dùng tự tải .xlsx (đi ngược mục đích).

## Đọc cột
- Dò cột theo từ khóa như hiện nay. Cột cuộc thi nhận thêm "Cuộc thi", "Cuộc thi (*) (chọn danh sách)".
- Cột nào không dò được thì lấy theo vị trí của mẫu Phụ lục IV: A STT · B Họ tên · C Ngày sinh · D CCCD · E Lớp · F Cuộc thi · G Lệ phí · H Phụ huynh · I Điện thoại · J Email · K Ghi chú. Chỉ lấy khi cột đó chưa được gán cho trường thông tin khác. Mỗi lần lấy theo vị trí có lưu ý "Cột … đọc theo vị trí mẫu".
- Phần này dùng chung cho cả nhập Excel một trường.
- Tab không đọc được thì báo rõ lý do: không thấy dòng tiêu đề bảng, thiếu cột bắt buộc, quá 1.000 dòng, tab trống.

## Quy tắc giữ nguyên
Mọi quy tắc của mục "Nhập Excel đăng ký của trường" trong AGENTS.md vẫn áp dụng cho từng tab:
- Lỗi một dòng chỉ bỏ qua dòng đó.
- Thông tin hợp chuẩn của trường được ưu tiên.
- Lệ phí đọc theo cách hiện có.
- Lượt cá nhân giữ riêng hoặc chuyển vào nhóm trường như hiện nay.
- **Không** tự xếp đợt, phòng, ca hay link.

Đây là **nhập một lần theo chiều Sheet → Web**: không đồng bộ tiếp, không quét định kỳ, không ghi ngược lên Sheet.

## Cập nhật AGENTS.md
Sửa câu "chỉ có một luồng… Đừng thêm lại nút nhập … Google Sheet chung" thành: luồng nhập danh sách trường có hai nguồn, là file Excel của một trường và Google Sheet nhiều tab (mỗi tab một trường). Cả hai nguồn dùng chung bộ đọc và giao diện. Vẫn không thêm lại nhập CSV hay Sheet khảo thí chung.

## Để người làm tự quyết
Thời gian lưu tạm bản .xlsx, câu chữ chi tiết, biểu tượng.
