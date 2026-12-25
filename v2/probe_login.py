"""检查官方登录界面和托管机存储隔离。无账号输入、截图、会话导出或聊天操作。"""

import os
from pathlib import Path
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


def probe(page):
    """登录页只读取界面布尔信号，不读取二维码内容、用户身份或聊天数据。"""
    response = page.goto(verify.CHAT, wait_until="commit", timeout=45000)
    status = response.status if response else 0
    deadline = time.monotonic() + 40
    login_since = None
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
