# Hàng chờ video — hướng dẫn cài worker (chạy bởi root)

Phiếu video trong **Truyền thông → Hàng chờ video** được dựng bằng lệnh:

```bash
cd /var/www/ft-workspace/backend
python manage.py run_video_worker
```

Lệnh này **không chạy thường trực**: mỗi lần gọi nó lấy phiếu `queued` cũ nhất,
dựng một video qua pipeline `video_studio` (đã có `render_lock` để mỗi lúc chỉ một
video được dựng), rồi cập nhật trạng thái `done`/`failed` và tiến độ.

Root cài systemd timer gọi lệnh mỗi phút một lần. **Không tự cài** trong quá trình
phát triển mã nguồn; các lệnh dưới đây để root chạy khi triển khai VPS Workspace.

## Điều kiện trên VPS

- Có `ffmpeg` (và `ffprobe`) trong `PATH` hoặc đặt `FFMPEG_PATH`/`FFPROBE_PATH`.
- Đã cài `requirements.txt` vào venv (gồm `piper-tts`, `edge-tts`, `playwright`, `pillow`).
- Model giọng đọc Piper tiếng Việt `vi_VN-vais1000-medium` (xem mục dưới), nếu thiếu
  thì worker tự dùng `edge-tts` dự phòng (máy bị Microsoft chặn IP có thể lỗi).
- Chrome/Chromium cho Playwright (hoặc đặt `CHROME_PATH`).
- Thư mục lưu video bền vững: mặc định trên bản chạy `/var/www/ft-workspace` là
  `/home/workspace/ft-workspace-data/video-studio`; đổi bằng biến môi trường
  `VIDEO_STUDIO_OUTPUT_DIR` (cùng biến cho Django service và worker).
- Venv thực tế trên VPS có thể là `/var/www/ft-workspace/venv/bin/python` — sửa
  `ExecStart` cho đúng đường dẫn python đang dùng cho `workspace-django.service`.
- Nếu service Django có `EnvironmentFile` chứa `DJANGO_DB_PATH`, `WORKSPACE_DATA_DIR`…
  thì worker cũng cần nạp cùng biến để dùng đúng DB/thư mục dữ liệu.

## Giọng đọc Piper offline (lệnh root)

Gói Python nằm trong `requirements.txt` (`piper-tts`). Cài vào đúng venv của worker:

```bash
/var/www/ft-workspace/venv/bin/pip install -r /var/www/ft-workspace/backend/requirements.txt
# hoặc chỉ gói Piper nếu các gói khác đã có:
/var/www/ft-workspace/venv/bin/pip install "piper-tts>=1.2,<2"
```

Tải model `vi_VN-vais1000-medium` (`.onnx` + `.onnx.json`) từ Hugging Face
`rhasspy/piper-voices/vi/vi_VN/vais1000/medium` về
`/home/workspace/ft-workspace-data/piper/`:

```bash
install -d -o workspace -g workspace -m 755 /home/workspace/ft-workspace-data/piper
curl -fL --retry 3 -o /home/workspace/ft-workspace-data/piper/vi_VN-vais1000-medium.onnx \
  https://huggingface.co/rhasspy/piper-voices/resolve/main/vi/vi_VN/vais1000/medium/vi_VN-vais1000-medium.onnx
curl -fL --retry 3 -o /home/workspace/ft-workspace-data/piper/vi_VN-vais1000-medium.onnx.json \
  https://huggingface.co/rhasspy/piper-voices/resolve/main/vi/vi_VN/vais1000/medium/vi_VN-vais1000-medium.onnx.json
chown workspace:workspace /home/workspace/ft-workspace-data/piper/vi_VN-vais1000-medium.onnx \
  /home/workspace/ft-workspace-data/piper/vi_VN-vais1000-medium.onnx.json
chmod 644 /home/workspace/ft-workspace-data/piper/vi_VN-vais1000-medium.onnx \
  /home/workspace/ft-workspace-data/piper/vi_VN-vais1000-medium.onnx.json
```

Biến môi trường liên quan (đặt cùng chỗ với `VIDEO_STUDIO_OUTPUT_DIR` nếu cần đổi):

- `VIDEO_TTS=auto` (mặc định): dùng Piper khi có model, không có thì rơi sang `edge-tts`.
  `VIDEO_TTS=piper`: ưu tiên Piper (thiếu model/lỗi vẫn rơi sang `edge-tts`).
  `VIDEO_TTS=edge`: chỉ dùng `edge-tts`.
- `PIPER_VOICE_PATH`: đường dẫn file `.onnx` của model, mặc định
  `/home/workspace/ft-workspace-data/piper/vi_VN-vais1000-medium.onnx`
  (file cấu hình cùng tên thêm `.json`).

Không tải model trong mã nguồn hay lúc chạy test.

## File systemd (root tạo)

`/etc/systemd/system/workspace-video-worker.service`:

```ini
[Unit]
Description=FT Workspace - dựng một phiếu video trong hàng chờ
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=workspace
Group=workspace
WorkingDirectory=/var/www/ft-workspace/backend
# Thêm cùng EnvironmentFile nếu workspace-django.service dùng:
# EnvironmentFile=/var/www/ft-workspace/backend/.env
Environment=DJANGO_SETTINGS_MODULE=config.settings
Environment=VIDEO_STUDIO_OUTPUT_DIR=/home/workspace/ft-workspace-data/video-studio
ExecStart=/var/www/ft-workspace/venv/bin/python manage.py run_video_worker --timeout 600
Nice=10
IOSchedulingClass=idle
# Giới hạn RAM tổng của lượt dựng (Chrome + ffmpeg + Python); điều chỉnh nếu cần.
MemoryMax=2G
TimeoutStartSec=900

[Install]
WantedBy=multi-user.target
```

`/etc/systemd/system/workspace-video-worker.timer`:

```ini
[Unit]
Description=FT Workspace - chạy worker hàng chờ video mỗi phút

[Timer]
OnCalendar=*-*-* *:*:00
AccuracySec=5s
Persistent=true
Unit=workspace-video-worker.service

[Install]
WantedBy=timers.target
```

## Lệnh root bật timer (chỉ chạy khi chủ dự án đồng ý)

```bash
systemctl daemon-reload
systemctl enable --now workspace-video-worker.timer
systemctl list-timers workspace-video-worker.timer
journalctl -u workspace-video-worker.service -n 50 --no-pager
```

Không chạy `systemctl start workspace-video-worker.service` liên tục bằng vòng lặp;
mỗi lượt chỉ dựng một video và pipeline đã có khóa `render_lock` (mặc định
`/tmp/ft-video-studio.lock`, đổi bằng `VIDEO_STUDIO_LOCK_FILE`).

## Kiểm tra nhanh không cần timer

```bash
cd /var/www/ft-workspace/backend
python manage.py run_video_worker
# hoặc chạy tay một kịch bản:
python manage.py render_video /duong/dan/script.json /home/workspace/ft-workspace-data/video-studio/thu.mp4
```

Một video 20–30 giây dọc 9:16, máy không có ffmpeg: worker ghi phiếu `failed` với
thông báo tiếng Việt «Máy chủ chưa có ffmpeg nên chưa dựng được video…»; người dùng
bấm **Dựng lại** sau khi root cài ffmpeg.
