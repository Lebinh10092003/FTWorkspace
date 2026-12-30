"""Playwright E2E cho GĐ1b: chat -> dạy quy tắc -> giao việc dài -> phiếu đổi trạng thái -> đặt lịch.

AI được giả lập bằng một script mock qua đúng biến AI_AGY_COMMAND (cùng lớp documents.ai_service).
Chạy: /tmp/ftvenv/bin/python scripts/run_e2e_gd1b.py
"""

from __future__ import annotations

import glob
import json
import mimetypes
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
BACKEND = ROOT / "backend"
DIST = ROOT / "dist"
VENV_PY = "/tmp/tv/bin/python"
DJANGO_PORT = 58094
WEB_PORT = 58754
TMP_DIR = Path("/tmp/gd1b-e2e")
DB_PATH = TMP_DIR / "e2e.sqlite3"
SCREEN_DIR = ROOT / "docs" / "tasks" / "gd1b-screens"
TOKEN = "e2e-token-gd1b-secret"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _proxy(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {
            k: v for k, v in self.headers.items()
            if k.lower() not in ("host", "content-length", "connection")
        }
        req = urllib.request.Request(
            f"http://127.0.0.1:{DJANGO_PORT}{self.path}",
            data=body,
            method=self.command,
            headers=headers,
        )
        try:
            resp = urllib.request.urlopen(req, timeout=60)
        except urllib.error.HTTPError as exc:
            resp = exc
        data = resp.read()
        self.send_response(getattr(resp, "status", None) or resp.code)
        for key, value in resp.headers.items():
            if key.lower() in ("transfer-encoding", "connection", "content-length"):
                continue
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _static(self):
        path = self.path.split("?", 1)[0]
        if path == "/" or not Path(path).suffix:
            candidate = DIST / "index.html"
        else:
            candidate = DIST / path.lstrip("/")
        if not candidate.exists() or not candidate.is_file():
            candidate = DIST / "index.html"
        data = candidate.read_bytes()
        mime = mimetypes.guess_type(str(candidate))[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith("/api/"):
            self._proxy()
        else:
            self._static()

    def do_POST(self):
        self._proxy()

    def do_PUT(self):
        self._proxy()

    def do_PATCH(self):
        self._proxy()

    def do_DELETE(self):
        self._proxy()


def wait_http(url: str, timeout: float = 30.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                if resp.status < 500:
                    return
        except Exception:
            time.sleep(0.3)
    raise RuntimeError(f"Không khởi động được {url}")


def write_mock_ai() -> Path:
    mock = TMP_DIR / "mock_ai.py"
    mock.write_text(
        "#!/usr/bin/env python3\n"
        "import json\n"
        "print(json.dumps({\n"
        "  'title': 'Bản nháp tuần',\n"
        "  'caption': 'Nội dung nháp cho tuần mới, hotline 1900 1234.',\n"
        "  'reel_script': 'Hook: chị đã biết cách chọn vở cho con?',\n"
        "  'hashtags': ['#FIMO', '#FermatTech'],\n"
        "}, ensure_ascii=False))\n",
        encoding="utf-8",
    )
    return mock


def save_screens(page, name: str):
    for width, height, suffix in ((1440, 900, "1440px"), (390, 844, "390px")):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(350)
        page.screenshot(path=str(SCREEN_DIR / f"{name}-{suffix}.png"), full_page=True)
    page.set_viewport_size({"width": 1440, "height": 900})
    page.wait_for_timeout(250)
    print(f"[Screenshot] {name}-1440px.png / {name}-390px.png")


def main():
    SCREEN_DIR.mkdir(parents=True, exist_ok=True)
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()
    mock_ai = write_mock_ai()

    env = os.environ.copy()
    env.update({
        "DJANGO_DB_PATH": str(DB_PATH),
        "AI_AGY_COMMAND": f"python3 {mock_ai}",
        "AI_AGY_WORKDIR": str(TMP_DIR),
        "DJANGO_DEBUG": "true",
    })

    print("[Setup] Migrate DB...")
    subprocess.run([VENV_PY, str(BACKEND / "manage.py"), "migrate", "--noinput"], cwd=BACKEND, env=env, check=True, stdout=subprocess.DEVNULL)

    seed = """
from django.contrib.auth.models import User
from rest_framework.authtoken.models import Token
from authentication.models import UserProfile
from publishing.models import PublishChannel
u, _ = User.objects.get_or_create(username='phuong@fermat.vn', defaults={'email': 'phuong@fermat.vn'})
u.email = 'phuong@fermat.vn'
u.is_superuser = True
u.is_staff = True
u.save()
Token.objects.update_or_create(user=u, defaults={'key': 'e2e-token-gd1b-secret'})
p, _ = UserProfile.objects.get_or_create(email='phuong@fermat.vn', defaults={'name': 'Nguyễn Thị Phương'})
p.name = 'Nguyễn Thị Phương'
p.role = 'ADMIN'
p.access_modules = ['social-dashboard']
p.employment_status = 'ACTIVE'
p.save()
PublishChannel.objects.get_or_create(
    owner=p,
    name='Fanpage Fermat',
    defaults={
        'kind': 'manual_facebook_group',
        'link_url': 'https://facebook.com/fermat',
        'target_per_week': 3,
        'content_brief': 'Tin tuyển sinh và hoạt động học tập.',
    },
)
print('seeded')
"""
    subprocess.run([VENV_PY, str(BACKEND / "manage.py"), "shell", "-c", seed], cwd=BACKEND, env=env, check=True, stdout=subprocess.DEVNULL)

    django = subprocess.Popen(
        [VENV_PY, str(BACKEND / "manage.py"), "runserver", f"127.0.0.1:{DJANGO_PORT}", "--noreload"],
        cwd=BACKEND,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )
    try:
        wait_http(f"http://127.0.0.1:{DJANGO_PORT}/api/health/")
        web = ThreadingHTTPServer(("127.0.0.1", WEB_PORT), Handler)
        threading.Thread(target=web.serve_forever, daemon=True).start()
        print(f"[Setup] Web http://127.0.0.1:{WEB_PORT} -> Django {DJANGO_PORT}")

        exe = sorted(glob.glob("/home/orcauser/.cache/ms-playwright/chromium-*/chrome-linux64/chrome"))[-1]
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True,
                executable_path=exe,
                args=["--no-sandbox", "--disable-dev-shm-usage"],
            )
            context = browser.new_context(viewport={"width": 1440, "height": 900})
            page = context.new_page()
            page.goto(f"http://127.0.0.1:{WEB_PORT}/")
            page.evaluate(
                """(token) => {
                    sessionStorage.setItem('timesheet_dismiss_yesterday', '1');
                    localStorage.setItem('ft_auth_session', JSON.stringify({
                        token,
                        user: {
                            uid: 'phuong@fermat.vn', email: 'phuong@fermat.vn',
                            displayName: 'Nguyễn Thị Phương', accessModules: ['social-dashboard'],
                        },
                        role: 'ADMIN',
                    }));
                }""",
                TOKEN,
            )
            page.goto(f"http://127.0.0.1:{WEB_PORT}/social-dashboard/publishing?assistant=1", wait_until="networkidle")
            page.locator('[data-testid="assistant-panel"]').wait_for(timeout=30000)

            def send_chat(text: str):
                box = page.locator('textarea[aria-label="Tin nhắn cho trợ lý"]')
                btn = page.locator('form:has(textarea[aria-label="Tin nhắn cho trợ lý"]) button[type="submit"]')
                box.fill(text)
                page.wait_for_function(
                    """(text) => {
                        const t = document.querySelector('textarea[aria-label="Tin nhắn cho trợ lý"]');
                        const b = t && t.closest('form') && t.closest('form').querySelector('button[type="submit"]');
                        return t && t.value === text && b && !b.disabled;
                    }""",
                    arg=text,
                    timeout=10000,
                )
                btn.click()
                page.wait_for_function(
                    """() => {
                        const t = document.querySelector('textarea[aria-label="Tin nhắn cho trợ lý"]');
                        return t && t.value === '';
                    }""",
                    timeout=20000,
                )

            # 1. Dạy quy tắc bằng chat
            print("[Step 1] Dạy quy tắc 'giọng nhẹ hơn' và 'bài nào cũng có hotline'...")
            send_chat("giọng nhẹ hơn")
            page.locator('[data-testid="assistant-rules"]').get_by_text("giọng nhẹ hơn").first.wait_for(timeout=15000)
            send_chat("bài nào cũng có hotline")
            page.locator('[data-testid="assistant-rules"]').get_by_text("bài nào cũng có hotline").first.wait_for(timeout=15000)
            page.locator('[data-testid="assistant-chat-messages"]').get_by_text("Đã ghi nhớ quy tắc").first.wait_for(timeout=15000)
            save_screens(page, "01-chat-dạy-quy-tắc")

            # 2. Giao việc dài -> phiếu queued
            print("[Step 2] Giao việc dài 'soạn cả tuần cho Fanpage Fermat'...")
            send_chat("soạn cả tuần cho Fanpage Fermat")
            page.locator('[data-testid="assistant-jobs"]').get_by_text("Soạn nháp cả tuần").first.wait_for(timeout=15000)
            page.locator('[data-testid="assistant-jobs"]').get_by_text("Đang chờ").first.wait_for(timeout=15000)
            page.locator('[data-testid="assistant-chat-messages"]').get_by_text("Đã nhận việc").first.wait_for(timeout=15000)
            page.locator('[data-testid="assistant-job-detail"]').scroll_into_view_if_needed()
            page.wait_for_timeout(300)
            save_screens(page, "02-phieu-đang-chờ")

            # 3. Chạy lệnh quản lý nền với AI mock -> phiếu hoàn thành
            print("[Step 3] Chạy run_publishing_agent --jobs-only (AI mock)...")
            result = subprocess.run(
                [VENV_PY, str(BACKEND / "manage.py"), "run_publishing_agent", "--jobs-only"],
                cwd=BACKEND,
                env=env,
                check=True,
                capture_output=True,
                text=True,
                timeout=120,
            )
            print("[Worker]", result.stdout.strip()[:300])
            page.locator('[data-testid="assistant-panel"] button[title="Làm mới"]').click()
            page.locator('[data-testid="assistant-jobs"]').get_by_text("Hoàn thành").first.wait_for(timeout=20000)
            page.locator('[data-testid="assistant-jobs"]').get_by_text("7/7 bước xong").first.wait_for(timeout=20000)
            page.locator('[data-testid="assistant-job-detail"]').get_by_text("7 bản nháp").first.wait_for(timeout=20000)
            page.locator('[data-testid="assistant-chat-messages"]').get_by_text("Phiếu #").first.wait_for(timeout=15000)
            page.locator('[data-testid="assistant-job-detail"]').scroll_into_view_if_needed()
            page.wait_for_timeout(300)
            save_screens(page, "03-phieu-hoàn-thành")

            # 3b. Ra lệnh trong phiếu: sửa nháp đã soạn tại chỗ (không tạo thêm nháp)
            print("[Step 3b] Gửi chỉ đạo 'Sửa bài thứ 2 ngắn hơn nhé' trong phiếu...")
            job_box = page.locator('textarea[aria-label="Tin nhắn trong phiếu"]')
            job_box.fill("Sửa bài thứ 2 ngắn hơn nhé")
            page.locator('[data-testid="assistant-job-detail"]').get_by_role("button", name="Gửi chỉ đạo").click()
            page.wait_for_function(
                """() => {
                    const t = document.querySelector('textarea[aria-label="Tin nhắn trong phiếu"]');
                    return t && t.value === '';
                }""",
                timeout=20000,
            )
            result_follow = subprocess.run(
                [VENV_PY, str(BACKEND / "manage.py"), "run_publishing_agent", "--jobs-only"],
                cwd=BACKEND,
                env=env,
                check=True,
                capture_output=True,
                text=True,
                timeout=120,
            )
            print("[Worker follow-up]", result_follow.stdout.strip()[:300])
            page.locator('[data-testid="assistant-panel"] button[title="Làm mới"]').click()
            page.locator('[data-testid="assistant-job-detail"]').get_by_text("Đã sửa bản nháp").first.wait_for(timeout=20000)
            page.locator('[data-testid="assistant-job-detail"]').scroll_into_view_if_needed()
            page.wait_for_timeout(300)
            save_screens(page, "05-sửa-nháp-trong-phiếu")

            # 4. Đặt lịch bằng câu chat
            print("[Step 4] Đặt lịch '8h sáng thứ 2 nhắc tôi kế hoạch tuần'...")
            send_chat("8h sáng thứ 2 nhắc tôi kế hoạch tuần")
            page.locator('[data-testid="assistant-schedules"]').get_by_text("Kế hoạch tuần").first.wait_for(timeout=15000)
            page.locator('[data-testid="assistant-chat-messages"]').get_by_text("Đã đặt lịch").first.wait_for(timeout=15000)
            save_screens(page, "04-đặt-lịch-từ-chat")

            # 5. Xác nhận có lịch mặc định nhắc sót bài 8h sáng
            default_text = page.locator('[data-testid="assistant-schedules"]').inner_text()
            assert "Nhắc sót bài đăng" in default_text, default_text
            assert "Mặc định" in default_text, default_text
            print("[Done] E2E GĐ1b hoàn tất.")

            browser.close()
        web.shutdown()
    finally:
        django.terminate()
        try:
            django.wait(timeout=5)
        except Exception:
            django.kill()


if __name__ == "__main__":
    main()
