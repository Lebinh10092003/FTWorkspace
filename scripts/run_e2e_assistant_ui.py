"""Playwright E2E cho khung chat trợ lý truyền thông dùng @assistant-ui/react.

Kiểm tra thật:
- Shift+Enter xuống dòng, Enter gửi;
- bấm Sao chép thì nội dung tin nhắn được ghi vào clipboard;
- cuộn tự động xuống tin mới nhất khi hội thoại dài;
- lỗi mạng sau khi server đã nhận (route.fetch rồi abort) → bấm "Thử lại" dùng
  lại cùng clientRequestId, server trả lại kết quả cũ, không tạo trùng
  lịch/phiếu/tin nhắn;
- bố cục mobile 390: FAB và thanh dưới không che ô nhập/nút Gửi, placeholder
  không bị cắt, nút icon >= 40px, phiếu có thanh tiến độ n/7 bước, giờ gửi dễ đọc.

Chụp ảnh theo viewport (không full-page) 1440x900 + 390x844 ở cả sáng và tối
cho 4 mốc: gửi tin/nhận trả lời (markdown), lỗi mạng, dạy quy tắc, giao việc dài
thấy phiếu + thanh tiến độ.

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
JOB_TEXTAREA = 'textarea[aria-label="Tin nhắn trong phiếu"]'
MESSAGES = '[data-testid="assistant-chat-messages"]'
CHAT_SECTION = '[data-testid="assistant-chat-section"]'
JOB_DETAIL = '[data-testid="assistant-job-detail"]'
SCHEDULE_TEXT = "8h sáng thứ 2 nhắc tôi kế hoạch tuần"
JOB_TEXT = "soạn cả tuần cho Fanpage Fermat"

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


def scroll_to(page, selector: str, extra_top: int = 8):
    """Cuộn khung cuộn (window trên mobile, <main> trên desktop) để phần tử nằm dưới header."""
    result = page.evaluate(
        """([selector, extraTop]) => {
            const el = document.querySelector(selector);
            if (!el) return {found: false};
            let scroller = null;
            let node = el.parentElement;
            while (node && node !== document.body && node !== document.documentElement) {
                const cs = getComputedStyle(node);
                if (/(auto|scroll)/.test(cs.overflowY) && node.scrollHeight > node.clientHeight + 4) {
                    scroller = node;
                    break;
                }
                node = node.parentElement;
            }
            let topBar = 0;
            document.querySelectorAll('header, nav').forEach(node => {
                const pos = getComputedStyle(node).position;
                if (pos !== 'fixed' && pos !== 'sticky') return;
                const rect = node.getBoundingClientRect();
                // Chỉ thanh ngang ở mép trên; bỏ qua rail/sidebar cao bằng cả màn hình.
                if (rect.height > 0 && rect.top <= 4 && rect.height <= 220 && rect.width >= window.innerWidth * 0.3) {
                    topBar = Math.max(topBar, rect.bottom);
                }
            });
            const rect = el.getBoundingClientRect();
            const visibleTop = Math.max(topBar, scroller ? scroller.getBoundingClientRect().top : 0);
            const delta = rect.top - visibleTop - extraTop;
            if (scroller) scroller.scrollTop += delta;
            else window.scrollBy(0, delta);
            return {found: true, scroller: scroller ? scroller.tagName : 'window', topBar};
        }""",
        [selector, extra_top],
    )
    check(result.get("found") is True, f"Không tìm thấy {selector} để cuộn tới")
    page.wait_for_timeout(120)
    # Cuộn lại lần nữa phòng khi layout/header dính vừa đổi chiều cao.
    page.evaluate(
        """([selector, extraTop]) => {
            const el = document.querySelector(selector);
            if (!el) return;
            let scroller = null;
            let node = el.parentElement;
            while (node && node !== document.body && node !== document.documentElement) {
                const cs = getComputedStyle(node);
                if (/(auto|scroll)/.test(cs.overflowY) && node.scrollHeight > node.clientHeight + 4) {
                    scroller = node;
                    break;
                }
                node = node.parentElement;
            }
            let topBar = 0;
            document.querySelectorAll('header, nav').forEach(node => {
                const pos = getComputedStyle(node).position;
                if (pos !== 'fixed' && pos !== 'sticky') return;
                const rect = node.getBoundingClientRect();
                if (rect.height > 0 && rect.top <= 4 && rect.height <= 220 && rect.width >= window.innerWidth * 0.3) {
                    topBar = Math.max(topBar, rect.bottom);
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
    page.wait_for_timeout(350)


def collect_mobile_issues(page, *, check_job_textarea: bool = False) -> list[str]:
    """Kiểm tra bố cục mobile 390: không bị FAB/thanh dưới che, placeholder vừa ô,
    nút icon >= 40px, giờ gửi đủ to/tương phản, thanh tiến độ phiếu."""
    result = page.evaluate(
        """({chatSel, jobSel, checkJob}) => {
            const issues = [];

            // 1) Ô nhập/nút Gửi không bị FAB hoặc thanh dưới che.
            const fields = [document.querySelector(chatSel)];
            if (checkJob) fields.push(document.querySelector(jobSel));
            const fixedNodes = [];
            document.querySelectorAll('nav, button').forEach(node => {
                const pos = getComputedStyle(node).position;
                if (pos !== 'fixed') return;
                const label = node.getAttribute('aria-label') || '';
                if (
                    label === 'Mở Trợ lý AI Workspace' ||
                    label === 'Túi đồ' ||
                    label === 'Điều hướng tab dưới màn hình'
                ) fixedNodes.push(node);
            });
            for (const field of fields) {
                if (!field) continue;
                const form = field.closest('form') || field.parentElement;
                const textarea = field;
                const sendBtn = form ? form.querySelector('button[aria-label], button') : null;
                const targets = [textarea, sendBtn].filter(Boolean);
                for (const target of targets) {
                    const r = target.getBoundingClientRect();
                    if (r.bottom <= 0 || r.top >= window.innerHeight || r.right <= 0 || r.left >= window.innerWidth) continue;
                    for (const fixed of fixedNodes) {
                        const fr = fixed.getBoundingClientRect();
                        const hit = !(fr.right <= r.left || fr.left >= r.right || fr.bottom <= r.top || fr.top >= r.bottom);
                        if (hit) {
                            issues.push(`Bị che: ${target.getAttribute('aria-label') || target.tagName} <-> ${fixed.getAttribute('aria-label') || fixed.tagName}`);
                        }
                    }
                }
            }

            // 2) Placeholder không bị cắt.
            const checkPlaceholder = (textarea) => {
                if (!textarea) return;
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

            // 3) Nút chỉ có icon trong bảng trợ lý phải >= 40x40px.
            const panel = document.querySelector('[data-testid="assistant-panel"]');
            if (panel) {
                panel.querySelectorAll('button').forEach(btn => {
                    const rect = btn.getBoundingClientRect();
                    if (rect.width === 0 || rect.height === 0) return;
                    if (btn.offsetParent === null) return;
                    const hasIcon = Boolean(btn.querySelector('svg'));
                    const text = (btn.textContent || '').trim();
                    const label = btn.getAttribute('aria-label') || text || btn.tagName;
                    if (hasIcon && !text) {
                        if (rect.width < 40 || rect.height < 40) {
                            issues.push(`Nút icon nhỏ: ${label} (${Math.round(rect.width)}x${Math.round(rect.height)})`);
                        }
                    }
                });
            }

            // 4) Giờ gửi: cỡ chữ >= 11px và tương phản >= 4.5 trên nền bong bóng.
            const parseColor = (value) => {
                const m = value.match(/rgba?\\(([^)]+)\\)/);
                if (!m) return null;
                const parts = m[1].split(',').map(p => parseFloat(p.trim()));
                return { r: parts[0], g: parts[1], b: parts[2], a: parts.length > 3 ? parts[3] : 1 };
            };
            const lum = (c) => {
                const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
                return 0.2126 * f(c.r) + 0.7152 * f(c.g) + 0.0722 * f(c.b);
            };
            const blend = (fg, bg) => ({
                r: fg.r * fg.a + bg.r * (1 - fg.a),
                g: fg.g * fg.a + bg.g * (1 - fg.a),
                b: fg.b * fg.a + bg.b * (1 - fg.a),
                a: 1,
            });
            const bgOf = (node) => {
                let cur = node;
                while (cur) {
                    const c = parseColor(getComputedStyle(cur).backgroundColor);
                    if (c && c.a > 0.5) return c;
                    cur = cur.parentElement;
                }
                return { r: 255, g: 255, b: 255, a: 1 };
            };
            const timeEl = document.querySelector('[data-testid="assistant-message-time"]');
            if (timeEl) {
                const cs = getComputedStyle(timeEl);
                const size = parseFloat(cs.fontSize);
                if (size < 11) issues.push(`Giờ gửi quá nhỏ: ${size}px`);
                const fg = parseColor(cs.color);
                const bg = bgOf(timeEl.parentElement || timeEl);
                if (fg && bg) {
                    const fgSolid = blend(fg, bg);
                    const l1 = lum(fgSolid), l2 = lum(bg);
                    const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
                    if (ratio < 4.5) issues.push(`Tương phản giờ gửi thấp: ${ratio.toFixed(2)}`);
                }
            }

            return issues;
        }""",
        {"chatSel": CHAT_TEXTAREA, "jobSel": JOB_TEXTAREA, "checkJob": check_job_textarea},
    )
    return result


def save_stage(page, stage: str, theme: str, anchor: str, *, job_textarea: bool = False, expect_progress: bool = False):
    for width, height, suffix in ((1440, 900, "1440px"), (390, 844, "390px")):
        page.set_viewport_size({"width": width, "height": height})
        page.wait_for_timeout(300)
        if width == 390 and anchor == JOB_DETAIL:
            # Mốc phiếu nằm cuối trang: cuộn hết trang để phần đệm dưới đẩy ô nhập
            # lên trên FAB và thanh điều hướng dưới.
            page.evaluate("() => window.scrollTo(0, document.documentElement.scrollHeight)")
            page.wait_for_timeout(350)
        else:
            scroll_to(page, anchor)
        issues = []
        if width == 390:
            # Đo thêm ở vị trí cuộn mặc định và khi ô nhập đang focus (browser tự cuộn vào trong).
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(150)
            issues = collect_mobile_issues(page, check_job_textarea=job_textarea)
            focus_sel = JOB_TEXTAREA if job_textarea else CHAT_TEXTAREA
            focus_loc = page.locator(focus_sel).first
            if focus_loc.count() > 0 and focus_loc.is_visible():
                focus_loc.focus()
                page.wait_for_timeout(200)
                issues += [
                    f"Khi focus ô nhập: {msg}"
                    for msg in collect_mobile_issues(page, check_job_textarea=job_textarea)
                ]
            # Quay lại vị trí cuộn của mốc chụp để đo lần nữa.
            if anchor == JOB_DETAIL:
                page.evaluate("() => window.scrollTo(0, document.documentElement.scrollHeight)")
                page.wait_for_timeout(350)
            else:
                scroll_to(page, anchor)
                page.wait_for_timeout(150)
            issues += collect_mobile_issues(page, check_job_textarea=job_textarea)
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


def send_chat_with_button(page, text: str):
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
    wait_composer_cleared(page)


def wait_at_bottom(page, selector: str = MESSAGES, timeout: int = 15000):
    page.wait_for_function(
        """(sel) => {
            const el = document.querySelector(sel);
            if (!el) return false;
            return el.scrollHeight > el.clientHeight + 8 &&
                el.scrollTop + el.clientHeight >= el.scrollHeight - 6;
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

    # Route ghi lại request + chế độ "server đã nhận nhưng mất phản hồi".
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
    page.goto(f"http://127.0.0.1:{WEB_PORT}/social-dashboard/publishing?assistant=1", wait_until="networkidle")
    page.locator('[data-testid="assistant-panel"]').wait_for(timeout=30000)
    page.locator(MESSAGES).wait_for(timeout=15000)
    if theme == "dark":
        page.wait_for_function("() => document.documentElement.classList.contains('dark')", timeout=10000)

    # ------------------------------------------------------------------
    # 1. Shift+Enter xuống dòng, Enter gửi, markdown, Sao chép
    # ------------------------------------------------------------------
    print("[Step 1] Shift+Enter xuống dòng, Enter gửi, Sao chép...")
    box = page.locator(CHAT_TEXTAREA)
    box.click()
    box.type("dòng một")
    box.press("Shift+Enter")
    box.type("dòng hai")
    value = box.input_value()
    check(value == "dòng một\ndòng hai", f"Shift+Enter không xuống dòng: {value!r}")
    check(
        page.locator(MESSAGES).get_by_text("dòng một").count() == 0,
        "Shift+Enter đã gửi tin thay vì xuống dòng",
    )
    box.fill("")
    page.wait_for_timeout(100)

    send_chat_with_enter(page, "chào em, hôm nay hỗ trợ được gì?")
    messages = page.locator(MESSAGES)
    messages.get_by_text("Chào chị Phương!").first.wait_for(timeout=15000)
    messages.locator("strong").first.wait_for(timeout=10000)
    messages.locator("ul li").first.wait_for(timeout=10000)
    copy_buttons = page.locator('button[aria-label="Sao chép tin nhắn"]')
    check(copy_buttons.count() >= 2, "Thiếu nút Sao chép cho tin nhắn")
    check(
        page.evaluate("() => document.querySelectorAll('[data-testid=\"assistant-message-time\"]').length") >= 2,
        "Thiếu giờ gửi trên tin nhắn",
    )

    # Bấm Sao chép tin trả lời của trợ lý (nút cuối) và kiểm tra clipboard.
    copy_buttons.last.click()
    page.wait_for_function(
        """() => (window.__copiedTexts && window.__copiedTexts.length > 0) ||
            Boolean(document.querySelector('button[aria-label="Đã sao chép"]'))""",
        timeout=5000,
    )
    copied = page.evaluate("() => window.__copiedTexts || []").copy()
    if not copied:
        try:
            copied.append(page.evaluate("() => navigator.clipboard.readText()"))
        except Exception:
            pass
    check(
        any("Chào chị Phương!" in text for text in copied),
        f"Bấm Sao chép không chép nội dung tin nhắn: {copied!r}",
    )
    print(f"  [OK] Clipboard sau khi bấm Sao chép: {copied[-1][:60]!r}...")

    # Ít tin nhưng không có khoảng trống thừa (bỏ min-height 560px cũ).
    section_box = page.locator(CHAT_SECTION).bounding_box() or {}
    check(
        (section_box.get("height") or 9999) < 560,
        f"Chat ít tin vẫn có khoảng trống thừa: cao {section_box.get('height')}px",
    )
    save_stage(page, "01-gui-tin-nhan-tra-loi", theme, CHAT_SECTION)

    # ------------------------------------------------------------------
    # 2. Server đã nhận nhưng mất phản hồi → báo lỗi → Thử lại không tạo trùng
    # ------------------------------------------------------------------
    print("[Step 2] Mất phản hồi sau khi server đã xử lý lịch + Thử lại...")
    bodies_before = len(route_state["bodies"])
    route_state["lose"] = True
    send_chat_with_enter(page, SCHEDULE_TEXT, expect_clear=False)
    messages.get_by_text("Không kết nối được tới máy chủ").first.wait_for(timeout=15000)
    retry_button = page.get_by_role("button", name="Thử lại")
    retry_button.wait_for(timeout=10000)
    check(route_state["server_statuses"][-1] == 201, "Server chưa thực sự nhận request lần đầu")
    check(len(route_state["bodies"]) == bodies_before + 1, "Thiếu body request lần đầu")
    first_body = route_state["bodies"][-1]
    check(bool(first_body.get("clientRequestId")), "Request thiếu clientRequestId")
    save_stage(page, "02-loi-mang", theme, CHAT_SECTION)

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
    # 3. Dạy quy tắc bằng chat (gửi bằng nút)
    # ------------------------------------------------------------------
    rule_text = "giọng nhẹ hơn" if theme == "light" else "mỗi bài ngắn hơn"
    print(f"[Step 3] Dạy quy tắc '{rule_text}'...")
    send_chat_with_button(page, rule_text)
    page.locator('[data-testid="assistant-rules"]').get_by_text(rule_text).first.wait_for(timeout=15000)
    messages.get_by_text("Đã ghi nhớ quy tắc").first.wait_for(timeout=15000)
    rules = api_get(token, "/api/publishing/assistant/rules/")
    check(sum(1 for r in rules if r["content"] == rule_text) == 1, "Quy tắc bị trùng")
    save_stage(page, "03-day-quy-tac", theme, CHAT_SECTION)

    # ------------------------------------------------------------------
    # 4. Giao việc dài: server đã nhận nhưng mất phản hồi → Thử lại → 1 phiếu
    # ------------------------------------------------------------------
    print("[Step 4] Giao việc dài, mất phản hồi + Thử lại, thấy phiếu và thanh tiến độ...")
    bodies_before = len(route_state["bodies"])
    route_state["lose"] = True
    send_chat_with_enter(page, JOB_TEXT, expect_clear=False)
    messages.get_by_text("Không kết nối được tới máy chủ").last.wait_for(timeout=15000)
    retry_button = page.get_by_role("button", name="Thử lại")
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
    page.locator('[data-testid="assistant-job-detail"]').wait_for(timeout=15000)
    page.wait_for_timeout(300)
    save_stage(page, "04-giao-viec-dai-phieu", theme, JOB_DETAIL, job_textarea=True, expect_progress=True)

    # ------------------------------------------------------------------
    # 5. Cuộn tự động khi hội thoại dài (thêm nhiều tin dài)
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
            const last = el.querySelectorAll('[data-testid="assistant-message-time"]');
            const lastEl = last.length ? last[last.length - 1].closest('div[class*="rounded-2xl"]') || last[last.length - 1] : null;
            return {
                scrollTop: el.scrollTop,
                scrollHeight: el.scrollHeight,
                clientHeight: el.clientHeight,
                lastVisible: lastEl ? lastEl.getBoundingClientRect().bottom <= el.getBoundingClientRect().bottom + 2 : false,
            };
        }""",
        MESSAGES,
    )
    check(metrics["scrollHeight"] > metrics["clientHeight"] + 8, "Hội thoại dài nhưng chưa phát sinh cuộn")
    check(metrics["lastVisible"], f"Tin mới nhất chưa được cuộn vào tầm nhìn: {metrics}")
    print(f"  [OK] Cuộn tới đáy: scrollTop={metrics['scrollTop']:.0f}/{metrics['scrollHeight'] - metrics['clientHeight']:.0f}")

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
        print("[Done] E2E giao diện trợ lý (@assistant-ui/react) hoàn tất.")
    finally:
        django.terminate()
        try:
            django.wait(timeout=5)
        except Exception:
            django.kill()


if __name__ == "__main__":
    main()
