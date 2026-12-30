# Chuẩn video — Agent truyền thông Fermat Tech
Soạn 30/12/2026. Quy tắc: chỉ ghi điều có nguồn; chỗ chưa biết = **CHỜ CHỦ**. "(đề xuất)" = ý của người soạn, chưa được chủ chốt.

## 0. Ai làm phần nào
- **Agent truyền thông (Workspace) chỉ soạn kịch bản + caption** (lời, cảnh, chữ trên hình, gợi ý ảnh). Agent **không dựng video**. Nguồn: `~/hermes-workspace/projects/agent-truyen-thong/BRIEF.md` (agent soạn nháp bài/reel, chị Phương duyệt mọi bài).
- Phân khâu video (nguồn: `~/hermes-workspace/ROLES.md`):
  - Kịch bản, kiểm chứng nội dung → **Biên kịch** (video-kichban).
  - Ảnh minh họa, nhân vật, UI → **Họa sĩ** (video-hoasi). Ảnh AI Cloudflare FLUX chỉ cho nền/kết cấu, chủ duyệt mới dùng.
  - Giọng đọc, nhạc, dựng → **Dựng** (video-dung), cần ảnh/kịch bản trước. Gửi việc qua `ops/queue.py submit video ...`.
  - Điều phối cả video → **Video Manager (QL)**. Duyệt/quyết định → **Chủ**; duyệt bài trước đăng → **chị Phương**.
- Agent truyền thông không tự gửi phiếu dựng nếu chưa có quy trình chốt trong Workspace → **CHỜ CHỦ** (xem mục cuối).

## 1. Chuẩn hiện có của Fermat
- Reel mẫu của chị Phương: **20–30 giây, tỉ lệ dọc (9:16), logo Fermat ở góc**; cấu trúc: móc câu hỏi → giải thích từng bước → kêu gọi đăng ký. Nguồn: `agent-truyen-thong/BRIEF.md` (mục "Mẫu nội dung", là kết luận của Trợ lý, **chờ chị Phương xác nhận**).
- Series "One Lesson a Day": giọng nói với phụ huynh, nhắc an toàn, **không** kêu gọi đăng ký. Nguồn: BRIEF.md.
- Hình: chị Phương muốn **chân thực hơn**, tránh ảnh học sinh trông như AI. Nguồn: BRIEF.md.
- Reel mẫu để xem: https://www.facebook.com/reel/2349418419235035 · /29204543485807023 · /4225189427779074 · /4858222851166484 (trích từ BRIEF.md; chưa có bản phân tích từng reel — **CHỜ CHỦ/chị Phương**).
- Clip dài của đội (hoạt hình 2D phẳng/cắt giấy, 16:9, 5–20 phút): chuẩn kỹ thuật ở `~/hermes-workspace/projects/video-kien-thuc/CHUNG.md` và `kien-thuc/05-dung-edit-hieu-ung.md`. Không dùng ảnh AI sinh, 3D bóng.
- Engine nội bộ `projects/hq-video-engine`: xuất MP4 H.264/AAC **16:9** (1920×1080 hoặc 1280×720); **chưa hỗ trợ 9:16** (để GĐ2). Nguồn: `projects/hq-video-engine/SPEC.md`. → Reel dọc hiện **không** render được bằng engine này.

## 2. Thông số
| Mục | Giá trị | Nguồn |
|---|---|---|
| Reel/ngắn | 20–30 s, 9:16 | BRIEF.md |
| Video dài/giải thích | 16:9, 1920×1080; nếu làm cả hai, vẽ gốc 16:9 rồi xuất 9:16 riêng, không crop tự động làm mất chữ | video-kien-thuc/kien-thuc/05 (B1) |
| Hook 3 giây đầu | có trong yêu cầu của phiếu; BRIEF ghi "móc câu hỏi" | YEU-CAU-TRO-LY.md; BRIEF.md |
| Vùng an toàn chữ 9:16 | chừa ~10–15% trên, 15–20% dưới vì giao diện che — *(suy luận của tài liệu 05, chưa phải số công bố)* | 05 (B1) |
| Xuất | MP4, H.264 High, yuv420p, AAC 48 kHz, `-movflags +faststart`; 1080p SDR tham khảo 8 Mbps | 05 (A10), theo YouTube https://support.google.com/youtube/answer/1722171 |
| Phụ đề | tối đa 2 dòng; mỗi sự kiện 5/6 s–7 s; ~160–180 từ/phút (BBC); chữ trắng, nền/viền tối; 9:16 cỡ chữ ~3,9–4,5% chiều cao, ~25 ký tự/dòng | 05 (A9): BBC https://www.bbc.co.uk/accessibility/forproducts/guides/subtitles/ ; Netflix https://partnerhelp.netflixstudios.com/hc/en-us/articles/215758617 |
| Font phụ đề | phải hiển thị đủ dấu tiếng Việt (ă â đ ê ô ơ ư…) — kiểm tra từng video | 05 (B6) |
| Âm lượng | nhạc/SFX thấp hơn lời ≥ 20 dB; peak ≤ −1 dBTP | video-kien-thuc/kien-thuc/04 (A1), 05 (B9) |

## 3. Cấu trúc kịch bản (mẫu)
Bám BRIEF.md; thời lượng từng phần là *(đề xuất)*.
1. **Hook (0–3 s)**: một câu hỏi/tình huống học sinh hay gặp. Không hứa hẹn kết quả (xem `an-toan-phap-ly.md`).
2. **Thân (≈ 15–20 s)**: giải thích từng bước, mỗi câu một ý, chữ trên hình trùng lời.
3. **CTA (≈ 3–5 s)**: đăng ký tại khaothi.fermat.vn (nguồn: https://fermat.vn: "Đăng ký dự thi, thanh toán, luyện tập và tra cứu kết quả thực hiện tại khaothi.fermat.vn"). Ngày thi, hotline, link form: **dùng biến**, không viết cứng (BRIEF.md: hotline/Zalo có thể đổi, đang đối chiếu).
4. Series "One Lesson a Day": bỏ CTA đăng ký, thay bằng nhắc an toàn.

**Khuôn trả về cho Dựng** (agent điền, người duyệt):
```
Tên | Kênh/page | Thời lượng | Tỉ lệ
Cảnh # | Lời đọc | Chữ trên hình | Hình/ảnh cần (loại, nguồn, đã có đồng ý?) | Nhạc/SFX (nguồn+giấy phép)
Caption + hashtag (CHỜ CHỦ: bộ hashtag chuẩn)
Biến: {ngay_thi} {hotline} {link_form}
Trạng thái: Nháp → Chị Phương duyệt → Giao Dựng
```

## 4. Nhạc, giọng, ảnh bản quyền
- Chỉ dùng nhạc/SFX có giấy phép rõ: YouTube Audio Library, Incompetech (CC BY 4.0), Free Music Archive, Freesound lọc CC. CC0 không cần ghi công; CC BY phải ghi công (tên bài, tác giả, nguồn, giấy phép); tránh SA. **Ghi sổ giấy phép** cho từng file. Nguồn: `video-kien-thuc/kien-thuc/04-giong-doc-am-thanh-nhac.md` mục B6.
- Giọng TTS: với video có thể bật kiếm tiền/quảng cáo chỉ dùng giọng có giấy phép thương mại rõ (Piper `vais1000` CC BY 4.0, VieNeu Apache 2.0); F5-TTS ViVoice/VietTTS là CC BY-NC (cấm thương mại). Nguồn: 04 (bảng giọng).
- Ảnh/video học sinh thật: cần đồng ý của phụ huynh — xem `an-toan-phap-ly.md`.

## 5. Danh sách kiểm trước khi đăng
- [ ] Đúng sự thật: ngày thi, lệ phí, hạn đăng ký đối chiếu với https://khaothi.fermat.vn/calendar (không dùng số cũ).
- [ ] Hook trong 3 giây đầu; tổng 20–30 s (reel).
- [ ] Logo Fermat ở góc; tỉ lệ đúng kênh.
- [ ] Phụ đề tiếng Việt đủ dấu, ≤ 2 dòng, không che mặt/chi tiết.
- [ ] Nhạc/SFX/ảnh có giấy phép + đã ghi sổ; credit trong mô tả nếu CC BY.
- [ ] Hình học sinh: có đồng ý của phụ huynh; ảnh không "mùi AI".
- [ ] Không hứa kết quả/giải thưởng, không dùng "nhất/số một" khi chưa có tài liệu chứng minh.
- [ ] Hotline/link lấy từ biến đã chốt.
- [ ] Nghe thử bằng tai nghe và loa điện thoại; không clip tiếng.
- [ ] **Chị Phương đã duyệt** (agent không đăng bản chưa duyệt).

## CHỜ CHỦ
- Chuẩn độ dài video dài (ngoài reel 20–30 s) và video YouTube: chưa có chuẩn chốt của Fermat.
- Giờ đăng, tần suất, bộ hashtag chuẩn cho video.
- Chị Phương xác nhận mẫu reel (BRIEF.md ghi "cần chị xác nhận").
- Ai nhận khâu dựng reel dọc 9:16 (engine chưa hỗ trợ) và quy trình agent→Dựng trong Workspace.
- Nội dung 4 reel mẫu: Facebook chặn đọc khi chưa đăng nhập; chưa có phân tích thật.
- Hotline/Zalo/link form chính thức (biến cấu hình).
