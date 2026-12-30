"""Playwright E2E cho khung chat trợ lý truyền thông dùng @assistant-ui/react.

Chụp ảnh 1440px + 390px ở cả chế độ sáng và tối cho 4 mốc:
gửi tin/nhận trả lời (markdown), lỗi mạng + thử lại, dạy quy tắc, giao việc dài thấy phiếu.

AI được giả lập bằng script mock qua biến AI_AGY_COMMAND (cùng lớp documents.ai_service).
Chạy: /tmp/tv/bin/python scripts/run_e2e_assistant_ui.py
"""

from __future__ import annotations

import glob
import json
import mimetypes
import os
import subprocess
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
DJANGO_PORT = 58095
WEB_PORT = 58755
TMP_DIR = Path("/tmp/assistant-ui-e2e")
DB_PATH = TMP_DIR / "e2e.sqlite3"
SCREEN_DIR = ROOT / "docs" / "tasks" / "assistant-ui-screens"
TOKEN = "e2e-token-assistant-ui-secret"
TOKEN_DARK = "e2e-token-assistant-ui-secret-dark"
CHAT_TEXTAREA = 'textarea[aria-label="Tin nhắn cho trợ lý"]'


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
        "import json, sys\n"
        "prompt = ' '.join(sys.argv[1:]) or sys.stdin.read()\n"
        "if 'trợ lý truyền thông chính' in prompt or 'điều phối viên' in prompt:\n"
        "    print('**Chào chị Phương!** Em đang trực tuyến và sẵn sàng hỗ trợ:\\n\\n'\n"
        "          '- Soạn **bài đăng** cho Fanpage theo đúng quy tắc chị đặt\\n'\n"
        "          '- Theo dõi **phiếu việc nền** và báo lại khi xong\\n'\n"
        "          '- Nhắc việc theo **lịch định kỳ**\\n\\n'\n"
        "          'Chị cần em làm việc gì trước ạ?')\n"
        "else:\n"
        "    print(json.dumps({\n"
        "      'title': 'Bản nháp tuần',\n"
        "      'caption': 'Nội dung nháp cho tuần mới, hotline 1900 1234.',\n"
        "      'reel_script': 'Hook: chị đã biết cách chọn vở cho con?',\n"
        "      'hashtags': ['#FIMO', '#FermatTech'],\n"
        "    }, ensure_ascii=False))\n",
        encoding="utf-8",
    )
    return mock


def save_stage(page, stage: str, theme: str):
    for width, height, suffix in ((1440, 900, "1440px"), (390, 844, "390px")):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(400)
        page.locator('[data-testid="assistant-chat-messages"]').scroll_into_view_if_needed()
        page.wait_for_timeout(200)
        path = SCREEN_DIR / f"{stage}-{theme}-{suffix}.png"
        page.screenshot(path=str(path), full_page=True)
        print(f"[Screenshot] {path.name}")
    page.set_viewport_size({"width": 1440, "height": 900})
    page.wait_for_timeout(250)


def send_chat(page, text: str, expect_clear: bool = True):
    box = page.locator(CHAT_TEXTAREA)
    box.fill(text)
    btn = page.locator(f'form:has({CHAT_TEXTAREA}) button').first
    page.wait_for_function(
        """(text) => {
            const t = document.querySelector('textarea[aria-label="Tin nhắn cho trợ lý"]');
            const b = t && t.closest('form') && t.closest('form').querySelector('button');
            return t && t.value === text && b && !b.disabled;
        }""",
        arg=text,
        timeout=10000,
    )
    btn.click()
    if expect_clear:
        page.wait_for_function(
            """() => {
                const t = document.querySelector('textarea[aria-label="Tin nhắn cho trợ lý"]');
                return t && t.value === '';
            }""",
            timeout=20000,
        )


def run_theme(browser, theme: str):
    token = TOKEN if theme == "light" else TOKEN_DARK
    print(f"[Theme] {theme}")
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    page = context.new_page()
    page.goto(f"http://127.0.0.1:{WEB_PORT}/")
    page.evaluate(
        """({token, theme}) => {
            sessionStorage.setItem('timesheet_dismiss_yesterday', '1');
            localStorage.setItem('ft-workspace-appearance-v1', JSON.stringify({
                theme, customColor: '#8b5cf6', backgroundImage: '',
            }));
            localStorage.setItem('ft_auth_session', JSON.stringify({
                token,
                user: {
                    uid: 'phuong@fermat.vn', email: 'phuong@fermat.vn',
                    displayName: 'Nguyễn Thị Phương', accessModules: ['social-dashboard'],
                },
                role: 'ADMIN',
            }));
        }""",
        {"token": token, "theme": theme},
    )
    page.goto(f"http://127.0.0.1:{WEB_PORT}/social-dashboard/publishing?assistant=1", wait_until="networkidle")
    page.locator('[data-testid="assistant-panel"]').wait_for(timeout=30000)
    page.locator('[data-testid="assistant-chat-messages"]').wait_for(timeout=15000)
    if theme == "dark":
        page.wait_for_function("() => document.documentElement.classList.contains('dark')", timeout=10000)

    # 1. Gửi tin -> nhận trả lời có markdown (thư viện render)
    print("[Step 1] Gửi tin và nhận trả lời markdown...")
    send_chat(page, "chào em, hôm nay hỗ trợ được gì?")
    messages = page.locator('[data-testid="assistant-chat-messages"]')
    messages.get_by_text("Chào chị Phương!").first.wait_for(timeout=15000)
    messages.locator("strong").first.wait_for(timeout=10000)
    messages.locator("ul li").first.wait_for(timeout=10000)
    page.locator('button[aria-label="Sao chép tin nhắn"]').first.wait_for(timeout=5000)
    save_stage(page, "01-gui-tin-nhan-tra-loi", theme)

    # 2. Lỗi mạng -> hiện lỗi + nút Thử lại -> bấm Thử lại thành công
    print("[Step 2] Mô phỏng lỗi mạng và thử lại...")
    failed = {"done": False}

    def route_messages(route):
        if route.request.method == "POST" and not failed["done"]:
            failed["done"] = True
            route.abort("failed")
        else:
            route.continue_()

    page.route("**/api/publishing/assistant/messages/", route_messages)
    send_chat(page, "kiểm tra giúp em lịch tuần này", expect_clear=False)
    messages.get_by_text("Không kết nối được tới máy chủ").first.wait_for(timeout=15000)
    retry_button = page.get_by_role("button", name="Thử lại")
    retry_button.wait_for(timeout=10000)
    save_stage(page, "02-loi-mang", theme)
    retry_button.click()
    messages.get_by_text("Chào chị Phương!").nth(0).wait_for(timeout=10000)
    page.wait_for_function(
        """() => !document.querySelector('button[aria-label="Thử lại"]')""",
        timeout=15000,
    )
    # Sau khi thử lại thành công có thêm một câu trả lời markdown nữa.
    page.wait_for_function(
        """() => {
            const el = document.querySelector('[data-testid="assistant-chat-messages"]');
            return el && (el.innerText.match(/Chào chị Phương!/g) || []).length >= 2;
        }""",
        timeout=15000,
    )
    page.unroute("**/api/publishing/assistant/messages/", route_messages)

    # 3. Dạy quy tắc bằng chat
    rule_text = "giọng nhẹ hơn" if theme == "light" else "mỗi bài ngắn hơn"
    print(f"[Step 3] Dạy quy tắc '{rule_text}'...")
    send_chat(page, rule_text)
    page.locator('[data-testid="assistant-rules"]').get_by_text(rule_text).first.wait_for(timeout=15000)
    messages.get_by_text("Đã ghi nhớ quy tắc").first.wait_for(timeout=15000)
    save_stage(page, "03-day-quy-tac", theme)

    # 4. Giao việc dài -> thấy phiếu việc nền
    print("[Step 4] Giao việc dài và thấy phiếu...")
    send_chat(page, "soạn cả tuần cho Fanpage Fermat")
    page.locator('[data-testid="assistant-jobs"]').get_by_text("Soạn nháp cả tuần").first.wait_for(timeout=15000)
    page.locator('[data-testid="assistant-jobs"]').get_by_text("Đang chờ").first.wait_for(timeout=15000)
    messages.get_by_text("Đã nhận việc").first.wait_for(timeout=15000)
    page.locator('[data-testid="assistant-job-detail"]').scroll_into_view_if_needed()
    page.wait_for_timeout(300)
    save_stage(page, "04-giao-viec-dai-phieu", theme)
    context.close()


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
Token.objects.update_or_create(user=u, defaults={'key': 'e2e-token-assistant-ui-secret'})
u2, _ = User.objects.get_or_create(username='phuong.dark@fermat.vn', defaults={'email': 'phuong.dark@fermat.vn'})
u2.email = 'phuong.dark@fermat.vn'
u2.is_superuser = True
u2.is_staff = True
u2.save()
Token.objects.update_or_create(user=u2, defaults={'key': 'e2e-token-assistant-ui-secret-dark'})
p2, _ = UserProfile.objects.get_or_create(email='phuong.dark@fermat.vn', defaults={'name': 'Nguyễn Thị Phương'})
p2.name = 'Nguyễn Thị Phương'
p2.role = 'ADMIN'
p2.access_modules = ['social-dashboard']
p2.employment_status = 'ACTIVE'
p2.save()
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
            run_theme(browser, "light")
            run_theme(browser, "dark")
            browser.close()
        web.shutdown()
        print("[Done] E2E giao diện trợ lý (@assistant-ui/react) hoàn tất.")
    finally:
        django.terminate()
        try:
            django.wait(timeout=5)
        except Exception:
            django.kill()


if __name__ == "__main__":
    main()
