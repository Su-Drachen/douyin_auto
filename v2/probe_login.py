"""检查官方登录界面和托管机存储隔离。无账号输入、截图、会话导出或聊天操作。"""

import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit

from playwright.sync_api import Error, sync_playwright

import verify


MARKER_URL = "https://v2-test.invalid/"
QR_UI = """() => {
    const nodes = document.querySelectorAll(
        '[class*="qrcode" i], [class*="qr-code" i], [data-e2e*="qrcode" i], img[alt*="二维码"]');
    return [...nodes].some(e => {
        const r = e.getBoundingClientRect();
        return r.width >= 60 && r.height >= 60 && r.top < innerHeight && r.bottom > 0 &&
            r.left < innerWidth && r.right > 0 && getComputedStyle(e).visibility === 'visible';
    });
}"""


def marker(pw, profile, *, write):
    """该配置目录只加载拦截到本地的虚构页，绝不用于真实网站。"""
    ctx = pw.chromium.launch_persistent_context(
        profile, executable_path=pw.chromium.executable_path, headless=True,
        offline=True, service_workers="block", accept_downloads=False)
    try:
        ctx.route("**/*", lambda r: r.fulfill(content_type="text/html", body="<p>V2</p>")
                  if r.request.url == MARKER_URL else r.abort())
        page = ctx.pages[0]
        page.goto(MARKER_URL, timeout=15000)
        seen = page.evaluate("localStorage.getItem('v2-probe') === 'ok'")
        if write:
            page.evaluate("localStorage.setItem('v2-probe','ok')")
        return seen
    finally:
        verify.close_and_wait(ctx, verify.browser_pid(ctx))


def check_preferences(pw):
    """只验证固定虚构源的两条显示偏好。浏览器和真实登录页完全分开。"""
    fixture = Path(__file__).parent / "fixtures" / "offline-preferences.json"
    data = json.loads(fixture.read_text(encoding="utf-8"))
    allowed = {
        "cookies": [{"name": "theme", "value": "dark", "domain": "v2-test.invalid",
                     "path": "/", "expires": -1, "httpOnly": False, "secure": True,
                     "sameSite": "Strict"}],
        "origins": [{"origin": MARKER_URL.rstrip("/"),
                     "localStorage": [{"name": "view", "value": "compact"}]}],
    }
    if data != allowed:
        sys.exit("测试数据不符合固定的离线示例，拒绝载入。")
    browser = pw.chromium.launch(headless=True, executable_path=pw.chromium.executable_path)
    try:
        ctx = browser.new_context(offline=True, storage_state=data, service_workers="block")
        ctx.route("**/*", lambda r: r.fulfill(content_type="text/html", body="<p>V2</p>")
                  if r.request.url == MARKER_URL else r.abort())
        page = ctx.new_page()
        page.goto(MARKER_URL, timeout=15000)
        theme, view = page.evaluate("""() => [
            document.cookie === 'theme=dark', localStorage.getItem('view') === 'compact'
        ]""")
        print("离线导入主题 Cookie", theme, "视图 localStorage", view)
        if not (theme and view):
            sys.exit("未能读回两项测试偏好。")
    finally:
        browser.close()


def open_login_panel(page):
    """只允许点击未登录页面中唯一的登录入口，禁止提交表单。"""
    if not verify.is_chat(page.url):
        return False
    if page.locator('input[type=tel]:visible, input[type=password]:visible, '
                    'input[placeholder*="手机号"]:visible, [class*="login-modal" i]:visible').count():
        return False
    entry = page.locator('button:visible, [role=button]:visible').filter(
        has_text=re.compile(r"^\s*登录\s*$"))
    if entry.count() != 1 or not entry.evaluate("e => !e.closest('form') && !e.form"):
        return False
    if not verify.is_chat(page.url) or page.evaluate(verify.PROBE)["challenge"]:
        return False
    entry.click(timeout=3000)
    return True


def probe(page):
    """登录页只读取界面布尔信号，不读取二维码内容、用户身份或聊天数据。"""
    response = page.goto(verify.CHAT, wait_until="commit", timeout=45000)
    status = response.status if response else 0
    deadline = time.monotonic() + 40
    login_since = None
    attempted = False
    while time.monotonic() < deadline:
        parsed = urlsplit(page.url)
        if parsed.scheme != "https" or parsed.netloc not in {"douyin.com", "www.douyin.com"}:
            return status, "unexpected_origin", False
        try:
            flags = page.evaluate(verify.PROBE)
            qr = page.evaluate(QR_UI)
        except Error:
            page.wait_for_timeout(500)
            continue
        state = verify.classify(verify.is_chat(page.url), flags)
        if state in ("challenge", "ready"):
            return status, state, False
        if state == "login" or qr:
            login_since = login_since or time.monotonic()
            if time.monotonic() - login_since >= 5:
                if not qr and not attempted and 200 <= status < 400:
                    attempted = True
                    opened = open_login_panel(page)
                    print("已点击唯一登录入口", opened)
                    if opened:
                        login_since = None
                        page.wait_for_timeout(1000)
                        continue
                return status, "login", qr
        else:
            login_since = None
        page.wait_for_timeout(500)
    return status, "unknown", False


def main():
    if (os.environ.get("GITHUB_ACTIONS") != "true"
            or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or not os.environ.get("GITHUB_REPOSITORY_ID", "").isdigit()):
        sys.exit("仅可在 GitHub 托管运行器执行。")
    profile = Path.home() / ("v2-marker-" + os.environ["GITHUB_REPOSITORY_ID"])
    with sync_playwright() as pw:
        previous = marker(pw, profile, write=True)
        print("初次打开时已有离线标记", previous)
        reopened = marker(pw, profile, write=False)
        print("本次重启后读回离线标记", reopened)
        if not reopened:
            sys.exit("离线标记未通过本次重启验证。")
        check_preferences(pw)

        # 真实页面始终使用独立临时上下文，关闭后丢弃所有站点数据。
        browser = pw.chromium.launch(headless=False, chromium_sandbox=True)
        try:
            ctx = browser.new_context(locale="zh-CN", accept_downloads=False)
            try:
                status, state, qr = probe(ctx.new_page())
            finally:
                ctx.close()
        finally:
            browser.close()
    print("页面响应码", status, "界面状态", state, "扫码区域可见", qr)
    if state != "login" or status >= 400:
        sys.exit("未确认正常登录入口。已停止，未尝试登录。")
    print("已确认登录入口。未扫码、未进入会话、未发送消息。")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        sys.exit("检查中断，异常类型 " + type(exc).__name__)
