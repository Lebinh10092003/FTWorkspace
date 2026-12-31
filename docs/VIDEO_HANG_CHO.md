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
- Đã cài `requirements.txt` vào venv (gồm `edge-tts`, `playwright`, `pillow`).
- Chrome/Chromium cho Playwright (hoặc đặt `CHROME_PATH`).
- Thư mục lưu video bền vững: mặc định trên bản chạy `/var/www/ft-workspace` là
  `/home/workspace/ft-workspace-data/video-studio`; đổi bằng biến môi trường
  `VIDEO_STUDIO_OUTPUT_DIR` (cùng biến cho Django service và worker).
- Venv thực tế trên VPS có thể là `/var/www/ft-workspace/venv/bin/python` — sửa
  `ExecStart` cho đúng đường dẫn python đang dùng cho `workspace-django.service`.
- Nếu service Django có `EnvironmentFile` chứa `DJANGO_DB_PATH`, `WORKSPACE_DATA_DIR`…
  thì worker cũng cần nạp cùng biến để dùng đúng DB/thư mục dữ liệu.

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
