"""Playwright E2E cho khung chat trợ lý truyền thông dùng bộ Thread dựng sẵn assistant-ui.

Kiểm tra thật trên trình duyệt (Chromium headless), cả sáng và tối, desktop 1440
và mobile 390:
- màn chào + gợi ý, bấm gợi ý gửi được;
- Shift+Enter xuống dòng, Enter gửi, câu trả lời markdown, nút Sao chép;
- nút Dừng khi đang trả lời;
- lỗi mạng sau khi server đã nhận (route.fetch rồi abort) → bấm "Thử lại" dùng
  lại cùng clientRequestId, không tạo trùng lịch/phiếu/tin nhắn;
- giao việc dài: phiếu nền trong khung phụ, thanh tiến độ n/7 bước;
- bố cục mobile 390: không tràn ngang, không bị FAB/thanh dưới che, placeholder vừa ô;
- chụp ảnh theo viewport (không full-page) cho chào, trả lời markdown, lỗi mạng,
  phiếu nền.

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
SCREEN_DIR = ROOT / "docs" / "tasks" / "assistant-chatgpt-screens"
TOKEN = "e2e-token-assistant-ui-secret"
TOKEN_DARK = "e2e-token-assistant-ui-secret-dark"
CHAT_TEXTAREA = 'textarea[aria-label="Tin nhắn cho trợ lý"]'
JOB_TEXTAREA = 'textarea[aria-label="Tin nhắn trong phiếu"]'
MESSAGES = '[data-testid="assistant-chat-messages"]'
CHAT_SECTION = '[data-testid="assistant-chat-section"]'
SIDE_PANEL = '[data-testid="assistant-side-panel"]'
SIDE_TOGGLE = '[data-testid="assistant-side-toggle"]'
PANEL = '[data-testid="assistant-panel"]'
JOB_DETAIL = '[data-testid="assistant-job-detail"]'
WELCOME = '[data-testid="assistant-welcome"]'
SCHEDULE_TEXT = "8h sáng thứ 2 nhắc tôi kế hoạch tuần"
JOB_TEXT = "soạn cả tuần cho Fanpage Fermat"
STOP_TEXT = "chờ lâu rồi trả lời giúp em"

CLIPBOARD_SHIM = """
(() => {
  window.__copiedTexts = [];
  const proto = window.Clipboard && window.Clipboard.prototype;
  if (proto && proto.writeText) {
    const original = proto.writeText;
    proto.writeText = function (text) {
      window.__copiedTexts.push(String(text));
      return original.call(this, text).catch(() => {});
    };
  }
})();
"""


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


def api_get(token: str, path: str):
    req = urllib.request.Request(
        f"http://127.0.0.1:{DJANGO_PORT}{path}",
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        return json.loads(resp.read())


def check(condition: bool, message: str):
    if not condition:
        raise AssertionError(message)


def write_mock_ai() -> Path:
    mock = TMP_DIR / "mock_ai.py"
    mock.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys, time\n"
        "prompt = ' '.join(sys.argv[1:]) or sys.stdin.read()\n"
        "if 'chờ lâu' in prompt:\n"
        "    time.sleep(3)\n"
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


def scroll_to(page, selector: str, extra_top: int = 8):
    """Cuộn mọi khung chứa (window + scroller lồng nhau) để phần tử lộ ra dưới header."""
    result = page.evaluate(
        """([selector, extraTop]) => {
            const el = document.querySelector(selector);
            if (!el) return {found: false};
            const findScroller = () => {
                let node = el.parentElement;
                while (node && node !== document.body && node !== document.documentElement) {
                    const cs = getComputedStyle(node);
                    if (/(auto|scroll)/.test(cs.overflowY) && node.scrollHeight > node.clientHeight + 4) return node;
                    node = node.parentElement;
                }
                return null;
            };
            const topBar = () => {
                let top = 0;
                document.querySelectorAll('header, nav').forEach(node => {
                    const pos = getComputedStyle(node).position;
                    if (pos !== 'fixed' && pos !== 'sticky') return;
                    const rect = node.getBoundingClientRect();
                    if (rect.height > 0 && rect.top <= 4 && rect.height <= 220 && rect.width >= window.innerWidth * 0.3) {
                        top = Math.max(top, rect.bottom);
                    }
                });
                return top;
            };
            const adjust = () => {
                const scroller = findScroller();
                const rect = el.getBoundingClientRect();
                const visibleTop = Math.max(topBar(), scroller ? scroller.getBoundingClientRect().top : 0);
                const delta = rect.top - visibleTop - extraTop;
                if (scroller) scroller.scrollTop += delta;
                else window.scrollBy(0, delta);
            };
            el.scrollIntoView({block: 'start', inline: 'nearest'});
            adjust();
            return {found: true};
        }""",
        [selector, extra_top],
    )
    check(result.get("found") is True, f"Không tìm thấy {selector} để cuộn tới")
    page.wait_for_timeout(150)
    page.evaluate(
        """([selector, extraTop]) => {
            const el = document.querySelector(selector);
            if (!el) return;
            let node = el.parentElement;
            let scroller = null;
            while (node && node !== document.body && node !== document.documentElement) {
                const cs = getComputedStyle(node);
                if (/(auto|scroll)/.test(cs.overflowY) && node.scrollHeight > node.clientHeight + 4) { scroller = node; break; }
                node = node.parentElement;
            }
            let topBar = 0;
            document.querySelectorAll('header, nav').forEach(n => {
                const pos = getComputedStyle(n).position;
                if (pos !== 'fixed' && pos !== 'sticky') return;
                const r = n.getBoundingClientRect();
                if (r.height > 0 && r.top <= 4 && r.height <= 220 && r.width >= window.innerWidth * 0.3) {
                    topBar = Math.max(topBar, r.bottom);
                }
            });
            const rect = el.getBoundingClientRect();
            const visibleTop = Math.max(topBar, scroller ? scroller.getBoundingClientRect().top : 0);
            const delta = rect.top - visibleTop - extraTop;
            if (scroller) scroller.scrollTop += delta;
            else window.scrollBy(0, delta);
        }""",
        [selector, extra_top],
    )
    page.wait_for_timeout(250)

def collect_mobile_issues(page, *, check_job_textarea: bool = False) -> list[str]:
    """Kiểm tra bố cục mobile 390: tràn ngang, bị FAB/thanh dưới che, placeholder cắt, tab tràn."""
    result = page.evaluate(
        """({chatSel, jobSel, checkJob}) => {
            const issues = [];

            if (document.documentElement.scrollWidth > window.innerWidth + 1) {
                issues.push(`Tràn ngang: scrollWidth=${document.documentElement.scrollWidth} > ${window.innerWidth}`);
            }

            const fields = [document.querySelector(chatSel)];
            if (checkJob) fields.push(document.querySelector(jobSel));
            const fixedNodes = [];
            document.querySelectorAll('nav, button').forEach(node => {
                if (getComputedStyle(node).position !== 'fixed') return;
                const label = node.getAttribute('aria-label') || '';
                if (
                    label === 'Mở Trợ lý AI Workspace' ||
                    label === 'Túi đồ' ||
                    label === 'Điều hướng tab dưới màn hình'
                ) fixedNodes.push(node);
            });
            for (const field of fields) {
                if (!field) continue;
                const r = field.getBoundingClientRect();
                if (r.width === 0 || r.height === 0) continue;
                if (r.bottom <= 0 || r.top >= window.innerHeight) continue;
                const sendBtn = field.closest('.aui-composer-root')?.querySelector('button[aria-label="Gửi tin nhắn"], button[aria-label="Dừng trả lời"], button[aria-label="Hủy gửi"]');
                for (const target of [field, sendBtn].filter(Boolean)) {
                    const tr = target.getBoundingClientRect();
                    if (tr.bottom <= 0 || tr.top >= window.innerHeight) continue;
                    for (const fixed of fixedNodes) {
                        const fr = fixed.getBoundingClientRect();
                        const hit = !(fr.right <= tr.left || fr.left >= tr.right || fr.bottom <= tr.top || fr.top >= tr.bottom);
                        if (hit) {
                            issues.push(`Bị che: ${target.getAttribute('aria-label') || target.tagName} [${Math.round(tr.left)},${Math.round(tr.top)},${Math.round(tr.right)},${Math.round(tr.bottom)}] <-> ${fixed.getAttribute('aria-label') || fixed.tagName} [${Math.round(fr.left)},${Math.round(fr.top)},${Math.round(fr.right)},${Math.round(fr.bottom)}]`);
                        }
                    }
                }
            }

            const checkPlaceholder = (textarea) => {
                if (!textarea) return;
                const r = textarea.getBoundingClientRect();
                if (r.width === 0 || r.height === 0) return;
                const cs = getComputedStyle(textarea);
                const canvas = document.createElement('canvas');
                const ctx = canvas.getContext('2d');
                ctx.font = `${cs.fontWeight} ${cs.fontSize} ${cs.fontFamily}`;
                const placeholder = textarea.getAttribute('placeholder') || '';
                const textWidth = ctx.measureText(placeholder).width;
                const contentWidth = textarea.clientWidth - parseFloat(cs.paddingLeft || '0') - parseFloat(cs.paddingRight || '0');
                if (textWidth > contentWidth + 1) {
                    issues.push(`Placeholder bị cắt: "${placeholder}" (${Math.round(textWidth)}px > ${Math.round(contentWidth)}px)`);
                }
            };
            checkPlaceholder(document.querySelector(chatSel));
            if (checkJob) checkPlaceholder(document.querySelector(jobSel));

            const sideTabs = document.querySelector('[data-testid="assistant-side-panel"]');
            if (sideTabs) {
                const sr = sideTabs.getBoundingClientRect();
                if (sr.right > window.innerWidth + 1 || sr.left < -1) {
                    issues.push(`Khung phụ tràn ngang: left=${Math.round(sr.left)} right=${Math.round(sr.right)}`);
                }
            }

            return issues;
        }""",
        {"chatSel": CHAT_TEXTAREA, "jobSel": JOB_TEXTAREA, "checkJob": check_job_textarea},
    )
    return result


def align_side_panel(page):
    """Mobile: cuộn trang để cả khung phụ nằm dưới thanh trên và trên FAB/thanh dưới."""
    page.evaluate(
        """() => {
            const panel = document.querySelector('[data-testid="assistant-side-panel"]');
            if (!panel) return;
            let topBar = 0;
            document.querySelectorAll('header, nav').forEach(n => {
                const pos = getComputedStyle(n).position;
                if (pos !== 'fixed' && pos !== 'sticky') return;
                const r = n.getBoundingClientRect();
                if (r.height > 0 && r.top <= 4 && r.height <= 220 && r.width >= window.innerWidth * 0.3) {
                    topBar = Math.max(topBar, r.bottom);
                }
            });
            const rect = panel.getBoundingClientRect();
            window.scrollBy(0, rect.top - topBar - 8);
        }"""
    )
    page.wait_for_timeout(150)


def save_stage(page, stage: str, theme: str, anchor: str, *, check_job_textarea: bool = False, expect_progress: bool = False):
    # Bỏ focus trước khi đổi kích thước cửa sổ để trình duyệt không tự cuộn tới nút đang focus (copy...).
    page.evaluate("() => { if (document.activeElement instanceof HTMLElement) document.activeElement.blur(); }")
    for width, height, suffix in ((1440, 900, "1440px"), (390, 844, "390px")):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(300)
        if width == 390 and anchor == JOB_DETAIL:
            align_side_panel(page)
        scroll_to(page, anchor)
        issues: list[str] = []
        if width == 390:
            issues = collect_mobile_issues(page, check_job_textarea=check_job_textarea)
            if check_job_textarea:
                job_box = page.locator(JOB_TEXTAREA)
                if job_box.count() == 0:
                    issues.append("Thiếu ô nhập chỉ đạo trong phiếu")
                else:
                    align_side_panel(page)
                    scroll_to(page, JOB_TEXTAREA)
                    issues += collect_mobile_issues(page, check_job_textarea=True)
                    align_side_panel(page)
                    scroll_to(page, anchor)
            if expect_progress:
                progress = page.locator('[data-testid="assistant-job-progress"]').first
                if progress.count() == 0:
                    issues.append("Thiếu thanh tiến độ phiếu")
                else:
                    label = page.locator('[data-testid="assistant-job-progress-label"]').first.inner_text().strip()
                    if not label.startswith("0/7 bước xong"):
                        issues.append(f"Nhãn tiến độ sai: {label}")
                    bar = page.locator('[role="progressbar"]').first
                    if bar.get_attribute("aria-valuemax") != "7":
                        issues.append("aria-valuemax của thanh tiến độ không phải 7")
        if issues:
            raise AssertionError(f"Bố cục mobile 390 mốc {stage} ({theme}): " + "; ".join(issues))
        path = SCREEN_DIR / f"{stage}-{theme}-{suffix}.png"
        page.screenshot(path=str(path), full_page=False)
        print(f"[Screenshot] {path.name}")
    page.set_viewport_size({"width": 1440, "height": 900})
    page.wait_for_timeout(200)


def wait_composer_cleared(page, selector: str = CHAT_TEXTAREA, timeout: int = 20000):
    page.wait_for_function(
        """(sel) => {
            const t = document.querySelector(sel);
            return t && t.value === '';
        }""",
        arg=selector,
        timeout=timeout,
    )


def send_chat_with_enter(page, text: str, *, expect_clear: bool = True):
    box = page.locator(CHAT_TEXTAREA)
    box.click()
    box.fill(text)
    page.wait_for_timeout(80)
    box.press("Enter")
    if expect_clear:
        wait_composer_cleared(page)


def wait_at_bottom(page, selector: str = MESSAGES, timeout: int = 15000):
    page.wait_for_function(
        """(sel) => {
            const el = document.querySelector(sel);
            if (!el) return false;
            return el.scrollHeight > el.clientHeight + 8 &&
                el.scrollTop + el.clientHeight >= el.scrollHeight - 12;
        }""",
        arg=selector,
        timeout=timeout,
    )


def run_theme(browser, theme: str):
    token = TOKEN if theme == "light" else TOKEN_DARK
    print(f"[Theme] {theme}")
    context = browser.new_context(viewport={"width": 1440, "height": 900})
    context.grant_permissions(["clipboard-read", "clipboard-write"])
    context.add_init_script(CLIPBOARD_SHIM)
    page = context.new_page()
    page_errors: list[str] = []
    page.on("pageerror", lambda err: page_errors.append(str(err)))

    route_state = {"lose": False, "bodies": [], "server_statuses": []}

    def route_messages(route):
        if route.request.method == "POST":
            try:
                body = route.request.post_data_json
            except Exception:
                try:
                    body = json.loads(route.request.post_data or "{}")
                except Exception:
                    body = {}
            route_state["bodies"].append(body)
            if route_state["lose"]:
                route_state["lose"] = False
                resp = route.fetch()
                route_state["server_statuses"].append(resp.status)
                route.abort("failed")
                return
        route.continue_()

    page.route("**/api/publishing/assistant/messages/", route_messages)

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
    page.goto(f"http://127.0.0.1:{WEB_PORT}/social-dashboard/publishing", wait_until="networkidle")
    page.locator('[data-testid="assistant-panel"]').wait_for(timeout=30000)
    page.locator(MESSAGES).wait_for(timeout=15000)
    if theme == "dark":
        page.wait_for_function("() => document.documentElement.classList.contains('dark')", timeout=10000)
    check(page.locator(SIDE_PANEL).count() == 0, "Bảng phụ phải mặc định đóng (gọn)")
    check(page.get_by_role("button", name="Mở Trợ lý AI Workspace").count() == 0, "Nút nổi Trợ lý AI phải ẩn trên trang Agent")
    check(page.get_by_role("button", name="Túi đồ").count() == 0, "Nút nổi Túi đồ phải ẩn trên trang Agent")

    # ------------------------------------------------------------------
    # 1. Mặc định mở tab Trợ lý; màn chào + gợi ý; bấm gợi ý gửi luôn (dạy quy tắc)
    # ------------------------------------------------------------------
    print("[Step 1] Màn chào + gợi ý...")
    page.locator(WELCOME).wait_for(timeout=15000)
    for suggestion in ("giọng nhẹ hơn", "soạn cả tuần cho Fanpage…", "8h sáng thứ 2 nhắc tôi kế hoạch tuần"):
        check(
            page.locator(MESSAGES).get_by_text(suggestion, exact=True).count() >= 1
            or page.locator(CHAT_SECTION).get_by_text(suggestion).count() >= 1,
            f"Thiếu gợi ý: {suggestion}",
        )
    save_stage(page, "01-chao", theme, PANEL)

    page.locator(CHAT_SECTION).get_by_role("button", name="giọng nhẹ hơn").click()
    page.locator(MESSAGES).get_by_text("Đã ghi nhớ quy tắc").first.wait_for(timeout=15000)
    page.locator(SIDE_TOGGLE).click()
    page.locator(SIDE_PANEL).wait_for(timeout=10000)
    page.locator('[data-testid="assistant-rules"]').get_by_text("giọng nhẹ hơn").first.wait_for(timeout=15000)
    rules = api_get(token, "/api/publishing/assistant/rules/")
    check(sum(1 for r in rules if r["content"] == "giọng nhẹ hơn") == 1, "Gợi ý/bấm gửi tạo quy tắc sai")
    print("  [OK] Gợi ý bấm gửi thành công, quy tắc lưu 1 lần")

    # ------------------------------------------------------------------
    # 2. Shift+Enter xuống dòng, Enter gửi, markdown, Sao chép
    # ------------------------------------------------------------------
    print("[Step 2] Shift+Enter xuống dòng, Enter gửi, markdown, Sao chép...")
    box = page.locator(CHAT_TEXTAREA)
    box.click()
    box.type("dòng một")
    box.press("Shift+Enter")
    box.type("dòng hai")
    value = box.input_value()
    check(value == "dòng một\ndòng hai", f"Shift+Enter không xuống dòng: {value!r}")
    box.fill("")
    page.wait_for_timeout(100)

    send_chat_with_enter(page, "chào em, hôm nay hỗ trợ được gì?")
    messages = page.locator(MESSAGES)
    messages.get_by_text("Chào chị Phương!").last.wait_for(timeout=15000)
    messages.locator("strong").last.wait_for(timeout=10000)
    messages.locator("ul li").last.wait_for(timeout=10000)
    check(page.get_by_text("Trợ lý đã trả lời.").count() == 0, "Không hiện banner 'Trợ lý đã trả lời.'")
    copy_buttons = page.locator('button[aria-label="Sao chép tin nhắn"]')
    check(copy_buttons.count() >= 1, "Thiếu nút Sao chép cho tin nhắn trợ lý")

    copy_buttons.last.click()
    page.wait_for_function(
        """() => (window.__copiedTexts && window.__copiedTexts.length > 0)""",
        timeout=5000,
    )
    copied = page.evaluate("() => window.__copiedTexts || []")
    check(
        any("Chào chị Phương!" in text for text in copied),
        f"Bấm Sao chép không chép nội dung tin nhắn: {copied!r}",
    )
    print(f"  [OK] Clipboard sau khi bấm Sao chép: {copied[-1][:60]!r}...")

    save_stage(page, "02-tra-loi-markdown", theme, PANEL)

    # ------------------------------------------------------------------
    # 2b. Nút Dừng khi đang trả lời
    # ------------------------------------------------------------------
    print("[Step 2b] Nút Dừng khi đang trả lời...")
    send_chat_with_enter(page, STOP_TEXT)
    stop_button = page.locator('button[aria-label="Dừng trả lời"]')
    stop_button.wait_for(state="visible", timeout=10000)
    page.wait_for_timeout(400)
    stop_button.click()
    stop_button.wait_for(state="detached", timeout=10000)
    page.locator('button[aria-label="Gửi tin nhắn"]').wait_for(state="visible", timeout=10000)
    print("  [OK] Bấm Dừng thì nút dừng ẩn, ô nhập trở lại bình thường")
    page.wait_for_timeout(3200)

    # ------------------------------------------------------------------
    # 3. Server đã nhận nhưng mất phản hồi → báo lỗi → Thử lại không tạo trùng
    # ------------------------------------------------------------------
    print("[Step 3] Mất phản hồi sau khi server đã xử lý lịch + Thử lại...")
    bodies_before = len(route_state["bodies"])
    route_state["lose"] = True
    send_chat_with_enter(page, SCHEDULE_TEXT, expect_clear=False)
    messages.get_by_text("Không kết nối được tới máy chủ").first.wait_for(timeout=15000)
    retry_button = page.locator('button[aria-label="Thử lại"]')
    retry_button.wait_for(timeout=10000)
    check(route_state["server_statuses"][-1] == 201, "Server chưa thực sự nhận request lần đầu")
    check(len(route_state["bodies"]) == bodies_before + 1, "Thiếu body request lần đầu")
    first_body = route_state["bodies"][-1]
    check(bool(first_body.get("clientRequestId")), "Request thiếu clientRequestId")
    save_stage(page, "03-loi-mang", theme, PANEL)

    retry_button.click()
    page.wait_for_function(
        """() => !document.querySelector('button[aria-label="Thử lại"]')""",
        timeout=15000,
    )
    messages.get_by_text("Đã đặt lịch").first.wait_for(timeout=15000)
    check(len(route_state["bodies"]) == bodies_before + 2, "Thử lại không gửi lại request")
    retry_body = route_state["bodies"][-1]
    check(
        retry_body.get("clientRequestId") == first_body.get("clientRequestId"),
        "Thử lại phải dùng lại đúng clientRequestId",
    )
    schedules = api_get(token, "/api/publishing/assistant/schedules/")
    custom_schedules = [s for s in schedules if not s.get("isDefault")]
    check(len(custom_schedules) == 1, f"Thử lại tạo trùng lịch: {len(custom_schedules)} lịch")
    check(custom_schedules[0]["title"] == "Kế hoạch tuần", f"Tiêu đề lịch sai: {custom_schedules[0]['title']}")
    all_messages = api_get(token, "/api/publishing/assistant/messages/")
    check(
        sum(1 for m in all_messages if m["role"] == "user" and m["content"] == SCHEDULE_TEXT) == 1,
        "Thử lại tạo trùng tin nhắn người dùng",
    )
    check(
        sum(1 for m in all_messages if "Đã đặt lịch" in m["content"]) == 1,
        "Thử lại tạo trùng câu trả lời đặt lịch",
    )
    print("  [OK] Thử lại dùng lại clientRequestId; lịch/tin nhắn chỉ 1 bản")

    # ------------------------------------------------------------------
    # 4. Giao việc dài: server đã nhận nhưng mất phản hồi → Thử lại → 1 phiếu
    # ------------------------------------------------------------------
    print("[Step 4] Giao việc dài, mất phản hồi + Thử lại, thấy phiếu và thanh tiến độ...")
    bodies_before = len(route_state["bodies"])
    route_state["lose"] = True
    send_chat_with_enter(page, JOB_TEXT, expect_clear=False)
    messages.get_by_text("Không kết nối được tới máy chủ").last.wait_for(timeout=15000)
    retry_button = page.locator('button[aria-label="Thử lại"]')
    retry_button.wait_for(timeout=10000)
    check(route_state["server_statuses"][-1] == 201, "Server chưa nhận request giao việc")
    first_job_body = route_state["bodies"][-1]
    retry_button.click()
    page.wait_for_function(
        """() => !document.querySelector('button[aria-label="Thử lại"]')""",
        timeout=15000,
    )
    page.locator('[data-testid="assistant-jobs"]').get_by_text("Soạn nháp cả tuần").first.wait_for(timeout=15000)
    page.locator('[data-testid="assistant-jobs"]').get_by_text("Đang chờ").first.wait_for(timeout=15000)
    messages.get_by_text("Đã nhận việc").first.wait_for(timeout=15000)
    check(len(route_state["bodies"]) == bodies_before + 2, "Thử lại giao việc không gửi lại request")
    retry_job_body = route_state["bodies"][-1]
    check(
        retry_job_body.get("clientRequestId") == first_job_body.get("clientRequestId"),
        "Thử lại giao việc phải dùng lại đúng clientRequestId",
    )
    jobs = api_get(token, "/api/publishing/assistant/jobs/")
    check(len(jobs) == 1, f"Thử lại tạo trùng phiếu: {len(jobs)} phiếu")
    check(len(jobs[0]["steps"]) == 7, f"Phiếu phải có 7 bước, có {len(jobs[0]['steps'])}")
    all_messages = api_get(token, "/api/publishing/assistant/messages/")
    check(
        sum(1 for m in all_messages if m["role"] == "user" and m["content"] == JOB_TEXT) == 1,
        "Thử lại tạo trùng tin nhắn giao việc",
    )
    check(
        sum(1 for m in all_messages if "Đã nhận việc" in m["content"]) == 1,
        "Thử lại tạo trùng câu trả lời giao việc",
    )
    page.locator(JOB_DETAIL).wait_for(timeout=15000)
    page.wait_for_timeout(300)
    save_stage(page, "04-phieu-nen", theme, JOB_DETAIL, check_job_textarea=True, expect_progress=True)

    # ------------------------------------------------------------------
    # 5. Cuộn tự động khi hội thoại dài
    # ------------------------------------------------------------------
    print("[Step 5] Kiểm tra cuộn tự động khi tin dài...")
    for index in range(3):
        long_text = f"tin dài {index + 1}: " + ("nội dung kiểm tra cuộn tự động " * 10)
        replies_before = messages.get_by_text("Chào chị Phương!").count()
        send_chat_with_enter(page, long_text)
        messages.get_by_text(f"tin dài {index + 1}:").first.wait_for(timeout=15000)
        page.wait_for_function(
            """(n) => {
                const el = document.querySelector('[data-testid="assistant-chat-messages"]');
                return el && (el.innerText.match(/Chào chị Phương!/g) || []).length >= n;
            }""",
            arg=replies_before + 1,
            timeout=15000,
        )
    page.wait_for_timeout(300)
    wait_at_bottom(page, MESSAGES, timeout=15000)
    metrics = page.evaluate(
        """(sel) => {
            const el = document.querySelector(sel);
            return {
                scrollTop: el.scrollTop,
                scrollHeight: el.scrollHeight,
                clientHeight: el.clientHeight,
            };
        }""",
        MESSAGES,
    )
    check(metrics["scrollHeight"] > metrics["clientHeight"] + 8, "Hội thoại dài nhưng chưa phát sinh cuộn")
    print(f"  [OK] Cuộn tới đáy: scrollTop={metrics['scrollTop']:.0f}/{metrics['scrollHeight'] - metrics['clientHeight']:.0f}")

    check(not page_errors, f"Lỗi JavaScript trên trang: {page_errors}")
    page.unroute("**/api/publishing/assistant/messages/", route_messages)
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
        print("[Done] E2E giao diện trợ lý (assistant-ui Thread dựng sẵn) hoàn tất.")
    finally:
        django.terminate()
        try:
            django.wait(timeout=5)
        except Exception:
            django.kill()


if __name__ == "__main__":
    main()
