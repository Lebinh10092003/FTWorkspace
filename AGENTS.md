# Quy tắc cho AI agent (Codex, Claude…)

Đọc hết file này trước khi sửa code. Các mục dưới đây là **quyết định đã chốt của chủ dự án**, không phải gợi ý. Muốn làm khác thì hỏi lại trước, không tự đổi.

## Luồng dữ liệu Khảo thí ↔ Google Sheet

### Nguyên tắc
1. **Web là nguồn gốc.** Sheet khảo thí (vd `11h9E1WPewoUzoMK8UToIC2oJqRyFrvrw5oZfl81NZM8`, các tab `FT - FIMO`, `FT - FIEO`, `SCO - …`) là bản xuất từ web.
2. **Web → Sheet: ghi thẳng.** Lưu hồ sơ, đăng ký, kết quả trên web thì hàng đợi `SessionSheetOutbox` ghi ra tab tương ứng (`session_sheet_queue.py`). Không hỏi, không chờ duyệt.
3. **Sheet → Web: tự cập nhật theo từng dòng, KHÔNG chờ duyệt.** Ai sửa tay trên Sheet thì web nhận đúng nội dung đó.
   - Dòng có mã FT khớp họ tên/CCCD: ghép đúng hồ sơ đó, kể cả khi web có hồ sơ trùng giống hệt.
   - Ô trống trên Sheet không xóa dữ liệu web. Hồ sơ không có trên Sheet không bị xóa.
   - Chỉ ghi dòng mới hoặc dòng có thay đổi, không ghi lại cả tab.
   - Dòng không ghép chắc chắn được (mã FT không khớp người, nghi trùng, trùng tên mà thiếu định danh): **chỉ bỏ qua dòng đó** và ghi vào nhật ký kỳ (`LogNote`). Không chặn các dòng khác.
   - **Đổi họ tên từ Sheet phải xác nhận trên web** (chốt 04/12/2026, `sheet_name_changes.py`, `SheetNameChangeAlerts.tsx`): dòng có mã FT mà họ tên khác hồ sơ (kể cả "F" dán nhầm, kể cả sửa chính tả) không tự cập nhật; cả dòng được giữ thành `SheetNameChange` và trang Khảo thí hiện cảnh báo "Thí sinh … vừa bị đổi tên trong Sheet thành …, vui lòng kiểm tra và xác nhận". Bấm vào mở form thông tin trước/sau và các cuộc thi đang tham gia. Xác nhận thì hồ sơ nhận thông tin của dòng; không xác nhận thì web giữ tên cũ và ghi lại ra Sheet. Đây là ngoại lệ duy nhất của quy tắc "không chờ duyệt"; các trường khác (SĐT, email, ngày sinh…) vẫn tự cập nhật.
   - Dòng không có mã mà họ tên không hợp lệ ("F", "`", một chữ) không tạo hồ sơ; một mã FT nằm ở nhiều dòng với thông tin khác nhau thì bỏ qua các dòng đó và ghi nhật ký; CCCD trên Sheet khác CCCD hồ sơ cùng mã thì bỏ qua dòng.
   - Thay đổi web còn đang chờ ghi ra Sheet (job vừa vào hàng đợi, chưa thử, dưới 10 phút) thì không bị giá trị cũ trên Sheet đè lên.

### Kích hoạt: theo sự kiện, không quét liên tục
- **Đường chính:** Apps Script gắn vào Sheet (`apps-script/examination-sheet-alert/Code.gs`), dùng trigger onEdit/onChange, gọi `POST /api/examination/sheets/change-webhook`. Web đọc lại đúng tab đó rồi tự nhập.
- **Dự phòng:** `workspace-examination-sheet-scan.timer` chỉ chạy **06:00, 12:00, 18:00**. Lần quét chỉ so dấu vân tay (fingerprint) của tab, không đổi thì bỏ qua.
- **CẤM** đổi lịch quét thành mỗi phút hoặc mỗi giờ. CẤM thêm polling để "phát hiện nhanh hơn". Cần nhanh hơn thì sửa Apps Script/webhook.
- Lượt web tự ghi ra Sheet (fingerprint khớp `last_content_fingerprint`) không được coi là có người sửa.
- **Web → Sheet không bao giờ ghi ô trống đè lên ô đang có nội dung** (ví dụ năm sinh, link, phòng, điểm người dùng gõ trên Sheet mà web chưa có).
- **Trước khi hàng đợi ghi ra Sheet, phải nhập thay đổi của tab vào web trước** (`scan_sheet_changes` trong `drain_session_sheet_queue`). Dữ liệu đã nhập từ Sheet vào web thì không ghi ngược lại tab đó.
- **Cột A (STT) là công thức `ARRAYFORMULA` ở A3, đếm theo cột B.** Web chỉ ghi từ cột B trở đi. File ở locale Việt Nam dùng dấu `;` trong công thức (`ensure_stt_formula`).
- **Không bao giờ xóa trắng rồi ghi lại cả tab.** Mọi lần xuất (kể cả lịch 11:00/16:00) chỉ cập nhật đúng dòng tại chỗ và thêm dòng mới ở cuối, để giữ thứ tự dòng và các ô chỉ có trên Sheet.
- Dòng vừa nhập từ Sheet vào web **không được ghi ngược lại** chính tab đó (xóa job `SessionSheetOutbox` của các hồ sơ vừa cập nhật).
- Nhập kết quả vòng thi phải ghép vào kết quả sẵn có của cùng vòng **và cùng đợt** (kể cả bản có mã ca rỗng), giữ tên vòng theo cấu hình kỳ. Mỗi vòng, mỗi đợt chỉ một bản kết quả; khối của đợt này không bao giờ ghi vào kết quả của đợt khác, và Sheet không tạo đợt mới khi thí sinh đã có kết quả của vòng đó (thêm đợt bằng nút "Thêm đợt" trên web). Vòng thi nhiều đợt có một khối 15 cột `VÒNG n · ĐỢT k (dd/mm/yyyy)` cho mỗi đợt; khối ghi ngày khác lịch đợt của kỳ thì không đọc, không ghi (`session_sheet_layout`); tab cũ được mở rộng bằng lệnh `expand_session_sheet_batches`.
- **Điểm danh coi thi chỉ ghi Sheet phân phòng** (`room_sheet.py`), không ghi tab khảo thí của kỳ. Tab khảo thí không xuất và không nhập cột "Trạng thái dự thi"; ô đang có trên tab giữ nguyên. Điểm vẫn ghi tab khảo thí như cũ. Mỗi đợt có thể có file phân phòng riêng (chốt 04/12/2026: `sheet_tab` của nguồn `room-output` là ngày thi của đợt); file không gắn ngày chỉ chứa các đợt chưa có file riêng. File này lỗi (vd mất quyền) không chặn file khác.
- **Trang coi thi** (chốt 05/12/2026): không có ô nhập điểm; mỗi thí sinh có nút "Lấy link thi" đọc từ cột "Link thi" của kỳ. Bài nộp Quilgo do Zapier gửi về webhook `quilgo.py` (khóa bí mật trong SystemConfig `quilgo-webhook`) hiện "Đã nộp bài" và điểm; ghép theo email, email dùng chung thì theo khối trong tên bài và họ tên, link tạo theo tên (không email) thì theo họ tên. Bài ghép chắc chắn một thí sinh thì ghi điểm vào ô Điểm của kết quả vòng thi (ra Sheet qua hàng đợi như mọi sửa đổi), nhưng không đè điểm khác đã nhập tay; bài nghi trùng không ghi điểm (chốt 05/12/2026). Zapier chỉ có trigger "Test Submitted", không báo lúc bắt đầu làm bài. File phân phòng (`room_sheet.py`) có thêm cột "Bài nộp" và "Điểm" ở cuối mỗi tab phòng (chỉ xuất, ghi lại khi có bài nộp).
- **Lệnh hàng đợi `sync_examination_candidate_queue` chỉ chạy một bản tại một thời điểm** (khóa không chờ): lượt khởi chạy đến sau thoát ngay, lượt đang chạy làm thêm tối đa 3 vòng nếu có việc mới, phần còn lại do timer mỗi phút nhận. Không bỏ khóa này: lúc nhiều giám thị cùng điểm danh hoặc nhiều thí sinh cùng nộp bài, các tiến trình chờ khóa từng làm nghẽn VPS (chốt 05/12/2026).
- **Không gọi mạng (Google Sheets, HTTP) bên trong `transaction.atomic()`.** SQLite giữ khóa ghi suốt giao dịch; tải CSV trong đó làm mọi lần lưu khác chờ và báo "database is locked". Nhập Sheet: tải trước bằng `fetch_sheet_csv`, rồi mới mở giao dịch (`import_registration_sheet`).

### Những điều CẤM
- **Không** gắn cờ `pending_manual_import`, không đặt `status='attention'`, không gửi `notify_workspace` kiểu "Sheet thay đổi, cần xem trước và nhập".
- **Không** hiện banner kiểu "N nguồn Sheet khảo thí cần kiểm tra" hoặc "Google Sheet có thay đổi đang chờ đưa vào web" trong `ExaminationModule.tsx`.
- **Không** để một dòng lỗi chặn cả tab, cả file hay cả lô hàng đợi.
- **Không** sửa test để hợp thức hóa hành vi ngược với các quy tắc trên. Test hiện có ở `SheetChangeScanTests` (`backend/examination/tests.py`) mô tả đúng hành vi mong muốn.

Commit `6985864` từng chuyển sang "duyệt tay + banner + quét mỗi phút" và **đã bị hoàn tác** ở `65f23b6`. Đừng làm lại.

## Nhập Excel đăng ký của trường
- Trang Khảo thí → Nhập dữ liệu **chỉ có một luồng**: nhập danh sách đăng ký của trường, với hai nguồn dùng chung bộ đọc (`school_import.py`) và giao diện (`SchoolImportPanel.tsx`):
  - file Excel của một trường (`SchoolImportDialog.tsx`);
  - Google Sheet gom nhiều trường, mỗi tab một trường (`SheetSchoolImportDialog.tsx`, `school_sheet_import.py`, chốt 30/11/2026). Đây là nhập một lần Sheet → Web: không đồng bộ, không quét, không ghi ngược lên Sheet. Mỗi tab đọc riêng (thông tin trường của tab này không dùng cho tab khác), mỗi trường nhập độc lập; trường lỗi không chặn trường khác. Tab không có khối thông tin trường thì tìm đối tác theo tên tab (bỏ chữ "Trường" ở đầu); không có thì tạo trường mới mang tên tab (chốt 03/12/2026).
  Thí sinh cá nhân đi qua Form, không nhập tay. Đừng thêm lại nút nhập CSV hoặc nhập Sheet khảo thí chung.
- Cột của danh sách trường đọc theo từ khóa tiêu đề; cột không nhận ra mà dòng tiêu đề có "STT" ở cột A thì đọc theo vị trí mẫu Phụ lục IV (A STT · B Họ tên · C Ngày sinh · D CCCD · E Lớp · F Cuộc thi · G Lệ phí · H Phụ huynh · I Điện thoại · J Email · K Ghi chú) và báo lưu ý. Tab không đọc được thì nêu lý do.
- **Phải nhập đủ 100% học sinh trong danh sách** (chốt 01/12/2026). Lệ phí, liên lạc (kể cả email người liên lạc của trường sai mẫu), ngày sinh thiếu/sai (để trống) chỉ là cảnh báo, không bao giờ làm bỏ học sinh; hai dòng của cùng một em ghi lớp/SĐT… khác nhau thì giữ dòng đầu và cảnh báo. Dòng nghi trùng hồ sơ phải được chọn hồ sơ (hoặc "tạo hồ sơ mới") trước khi nhập trường đó, không bị bỏ qua âm thầm. Chỉ dòng hỏng dữ liệu thật (họ tên không hợp lệ, mã cuộc thi không tồn tại…) mới bỏ riêng dòng đó và báo rõ. Lỗi chung của cả file (thiếu tên trường) mới chặn.
- Cột "Cuộc thi đăng ký" nhận nhiều mã: `FIMO & FIEO & SIAIO`, `A, B và C`, `A - B`, `A | B`, `A + B / C`.
- **Lệ phí lấy theo cấu hình kỳ** (`fee` của vòng đầu, như Form đăng ký), mỗi cuộc thi một mức; dòng "FIMO & FIEO" là 2 lượt × lệ phí từng kỳ (chốt 01/12/2026). Cột lệ phí trong file chỉ dùng khi kỳ chưa công bố lệ phí: khi đó lệ phí chung của dòng nhiều cuộc thi chia theo giá học từ các dòng một cuộc thi, chia đều nếu chia hết; không đọc/không chia được (ô `#REF!`, chữ, trống) thì để trống lệ phí cho kế toán nhập, không bỏ dòng. Lượt đã nhập trước vào nhóm của trường giữ nguyên lệ phí cũ, nhập lại không so lệ phí.
- Đọc ngày trong Excel bằng serial/ISO, **không** đọc chuỗi hiển thị (M/D/YY gây đảo ngày/tháng). Giữ số 0 đầu của CCCD/SĐT. Cột "Nộp lệ phí" là ô tích, không phải số tiền.
- **Trùng họ tên + CCCD/hộ chiếu là cùng một học sinh** (chốt 30/11/2026), kể cả khi ngày sinh hoặc SĐT khác: tự dùng hồ sơ cũ, không hỏi; ngày sinh/SĐT hợp chuẩn ghi đè theo danh sách trường. Học sinh trong danh sách trường **được dùng chung email/SĐT** (anh chị em, liên lạc phụ huynh — chốt 01/12/2026): khác họ tên mà chỉ trùng email/SĐT là học sinh khác, không hỏi. Cùng họ tên, trùng liên lạc nhưng CCCD/ngày sinh khác thì vẫn hỏi; trùng CCCD mà khác tên vẫn hỏi.
- **Thông tin hồ sơ ưu tiên theo danh sách của trường** khi giá trị hợp chuẩn (`standard_value`: email đúng mẫu, SĐT 10 số bắt đầu bằng 0, CCCD 12 số hoặc hộ chiếu, ngày sinh đầy đủ và năm hợp lý). Giá trị sai chuẩn không ghi đè. Năm sinh vô lý thì tính theo khối: năm học 2026-2027, năm sinh = 2021 − khối (giữ ngày/tháng).
- **Dòng chỉ có họ tên** (không CCCD, SĐT, email, ngày sinh đầy đủ) trùng tên một hồ sơ đã có thì phải chọn hồ sơ (hoặc tạo mới), không tự tạo; trùng tên một dòng đủ thông tin trong cùng danh sách thì dùng chung hồ sơ đó (chốt 04/12/2026, `name_only_row`). Ô Lớp trống hoặc chỉ ghi "Lớp 1" mà Ghi chú là tên lớp ("1A5") thì lấy lớp theo Ghi chú. Năm sinh vô lý được tính theo khối ngay khi nhập (`birth_date_by_grade`), kể cả hồ sơ mới, để ghép đúng hồ sơ đã có.
- **Ngày sinh bị Google Sheets đảo** (chốt 04/12/2026, `swapped_birth_date`): ô ngày thật trên danh sách trường mà chỉ là ngày trên web đảo ngày/tháng thì giữ ngày trên web và cảnh báo; ô chữ "dd/mm/yyyy" vẫn thắng theo quy tắc danh sách trường.
- **Lệ phí:** ô Excel số thực ("250000.0") là số, không bỏ dấu thập phân; "500.000VNĐ"/"250,000" là dấu phân cách nghìn; số dưới 10.000 là nghìn đồng ("250" = 250.000đ).
- **Lớp và khối** của học sinh luôn theo danh sách năm học mới nhất của trường (các trường khác chỉ điền khi trống).
- **Yêu cầu đối soát của trường** (`SchoolRegistration`, mỗi yêu cầu một khoản thu): nhập thêm học sinh thì vào yêu cầu mới nhất nếu kế toán **chưa xử lý** hóa đơn của nó (tổng tiền tăng theo); đã xử lý (xác nhận chuyển khoản, xuất hóa đơn, có chứng từ — `billing_processed`) thì hệ thống tự tạo **yêu cầu đối soát mới** (`sequence` 2, 3…) chỉ gồm các lượt mới. Lượt đã thuộc yêu cầu cũ không bị chuyển, không đổi tiền (chốt 01/12/2026).
- **Lượt cá nhân của học sinh có trong danh sách trường:** chỉ giữ riêng khi đã có thanh toán/chứng từ/kế toán xử lý (`has_individual_accounting`); còn lại chuyển vào nhóm trường và bỏ khoản thu cá nhân trống, để tổng của trường đủ và không tính hai lần.
- **Nhập tay cho học sinh của trường** (dòng file không nhập được): chọn "Đăng ký qua" trường + lệ phí trong "Thêm hồ sơ"/"Thêm thí sinh từ kho" (`attach_to_school`, `refresh_group_billing`).
- Khi đối chiếu danh sách trường với web: kiểm tra **cả thiếu lẫn thừa** theo từng cuộc thi, sai thông tin, tab Sheet, và tổng lệ phí.
- **Đăng ký không bao giờ tự xếp phòng, giờ/ca thi, hình thức thi hay link.** Ngoại lệ duy nhất (chốt 25/11/2026): vòng đầu tổ chức nhiều đợt (FIMO, FIEO) thì thí sinh cá nhân đăng ký mới (Form, trang đăng ký) được xếp vào **đợt đang mở** — chỉ đợt + ngày thi (`registration_batch.py`); người Khảo thí đã xếp thì giữ nguyên. Nhóm trường nhập sau để trống, chờ Khảo thí xếp — trừ khi người nhập **chọn đợt** trong hộp thoại nhập danh sách trường (chốt 30/11/2026): đợt đó áp dụng cho mọi lượt trong danh sách qua `add_batch` (như nút "Thêm đợt", giữ đợt đã thi), chỉ ghi đợt + ngày thi; mặc định là "Chưa xếp đợt", popup nhiều trường điền sẵn theo tên Sheet ("… đợt 2"). Không sao chép theo nhóm trước hoặc theo vòng đã diễn ra.
- Mã cuộc thi khớp nhiều kỳ (vd FIEO cũ không năm học và FIEO 2026-2027) là lỗi chung của danh sách, không bỏ dòng; năm học mặc định là năm học hiện tại.
- **Sheet đăng ký Form 2026–2027 đọc và ghi theo tiêu đề cột** (`FORM_COLUMNS` trong `form_registration.py` và `Code.gs`), không theo vị trí: kế toán có thể chèn cột như "Hóa đơn" vào giữa tab.

## Menu Khảo thí
- **Không có mục Đề thi** (ngân hàng đề, ma trận đề, cấu hình AI) trong Khảo thí: đề thi có web riêng (chốt 08/12/2026). Đừng thêm lại các trang này; API `/api/examination/papers` vẫn giữ cho Office.
- **Lịch thi** (`ExamScheduleCalendar.tsx`, `/examination/schedule`): lịch tháng chỉ đọc cấu hình kỳ tổ chức. Một lịch thi = một vòng có ngày thi, hoặc một đợt của vòng chia nhiều đợt; dải 12 tháng của năm học (tháng 8 – tháng 7) đếm số lịch thi mỗi tháng.

## Dữ liệu thí sinh trong từng kỳ
- **Mỗi kỳ chỉ chứa kết quả của chính kỳ đó.** Thêm thí sinh có sẵn (từ kho, Excel, Sheet) vào kỳ mới **không bao giờ** chép kết quả vòng thi của kỳ khác. Mọi đường ghi kết quả đi qua `history_for_session` (bỏ dòng có `sessionId` khác hoặc mã vòng không có trong kỳ).
- **"Điều kiện tham gia" không có giá trị mặc định.** Vòng đầu nhận mọi thí sinh đã đăng ký trừ người bị đánh dấu "Không đủ điều kiện" (`eligible_for_round_q`); vòng sau chỉ nhận người được đánh dấu "Đủ điều kiện" sau khi có kết quả vòng trước. Không tự ghi "Đủ điều kiện" ra Sheet.
- **Tab của kỳ đã qua** (trạng thái Hoàn thành hoặc năm học trước, `session_is_past`) chỉ ghi vào dữ liệu riêng của kỳ đó (điểm, giải, SBD…). Hồ sơ chung (lớp, khối, trường, SĐT, giải cao nhất…) chỉ được điền khi đang trống, không bao giờ bị ghi đè bằng dữ liệu năm cũ. Chiều ngược lại, web không ghi lớp/khối/trường của năm nay đè lên tab cũ.
- **Số báo danh (SBD) FermatTech** (`contest_number.py`, chốt 03/12/2026): chỉ cho kỳ có BTC quốc tế `FT` (FIMO, FIEO; sau này FIAIO, FISO). Mỗi học sinh **một SBD cho cả năm học**, dùng cho mọi vòng và mọi cuộc thi FT: `FT` + 2 số cuối năm sinh + 4 số thứ tự đăng ký (FT150478). Chưa có ngày sinh thì năm sinh = năm bắt đầu năm học − 5 − khối. Cấp tự động ở lượt đăng ký FT đầu tiên trong năm; đăng ký thêm cuộc thi dùng lại số cũ. Sửa ngày sinh không đổi SBD; hủy lượt thì bỏ trống số, không cấp lại (`ContestNumber`, mốc số cao nhất trong `SystemConfig` `contest-number-lock`). SBD đã có trên Sheet (cột "Số báo danh (SBD)" của từng vòng/đợt) được giữ nguyên; web chỉ điền ô SBD trống của vòng/đợt đã có ngày thi (vòng chưa xếp như chung kết để trống, có ngày thì tự điền). Vòng/đợt có Điều kiện tham gia "Không tham gia" không mang SBD (web xóa và không tự điền lại). Cấp bù cho cả năm bằng nút "Cấp SBD" (xem trước rồi mới ghi) trong tab Thông tin kỳ tổ chức.
- **Gộp hồ sơ trùng** (chốt 04/12/2026, `candidate_merge.py`): giữ mã đang dùng năm học hiện tại, chuyển lượt dự thi/kết quả/SBD/lognote của mã kia sang rồi xóa mã đó. Hai lượt cùng một kỳ thì giữ lượt của mã giữ lại (một SBD). Thông tin lấy giá trị hợp lý hơn: CCCD đúng mã tỉnh và khớp năm sinh (`plausible_identity`), email/SĐT đúng mẫu, ngày sinh đầy đủ; trường–lớp–khối đi theo cả nhóm của hồ sơ năm nay. Mã bị gộp được ghi nhớ (`merged_code_aliases`): Sheet kỳ cũ còn mã đó thì Sheet → web hiểu là mã giữ lại; tab năm nay bỏ dòng mã cũ, tab kỳ đã qua để nguyên.
- **Khối lớp lưu dạng số** ("6"), theo lớp khi lớp bắt đầu bằng số (`normalize_grade`).
- Khi sửa một lỗi dữ liệu: rà **tất cả** kỳ và tab cùng loại, đọc từng cột và các dòng cuối, không chỉ dòng được báo.

## Lịch công tác và bảng chấm công
- Bảng chấm công tháng (`attendance/sheet_sync.py`) là bản phụ. Lỗi ở đó (thiếu tab, sai tháng, thiếu dòng ngày) **chỉ bỏ qua đúng nhân viên–ngày đó** và ghi log. Không được làm hỏng hàng đợi Lịch công tác (`push_attendance_safely` trong `work_schedule/sheet_sync.py`).
- **Dòng có dấu `*` ở đầu trong ô Nội dung (và ô đánh giá) của Lịch công tác là lịch cá nhân**, kể cả các dòng xuống hàng ngay sau nó. Web không nhập, không tính là việc, không đánh số, không đánh giá, không in đậm/nghiêng (`split_star_blocks` trong `sheet_parser.py`). Khi web ghi lại ô Nội dung thì giữ nguyên các dòng này tại chỗ (`_merge_star_lines`).
- File chấm công tháng do kế toán tạo bằng cách sao từ tháng trước. Tab thiếu ngày cuối tháng (vd ngày 31) thì hệ thống tự chèn dòng **bên trong** vùng công thức Tổng. Không chèn bên dưới dòng cuối, vì như vậy dòng mới nằm ngoài vùng SUM.

## Cách làm việc
- Trước khi đổi cơ chế đồng bộ, hàng đợi hoặc lịch timer: **hỏi chủ dự án**. Sửa lỗi cụ thể thì cần ví dụ cụ thể (tab, dòng, mã FT).
- Không hoàn tác commit của người khác khi chưa hỏi.
- Thay đổi dữ liệu production: chạy thử (dry-run) trước, sao lưu DB vào `/home/workspace/ft-workspace-data/backups/` rồi mới ghi.
- Chạy `python manage.py test examination attendance work_schedule` và `npm run lint` trước khi push. Đẩy lên `main` sẽ tự deploy.
