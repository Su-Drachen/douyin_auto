"""离线页面信号及浏览器进程测试工具。"""

import ctypes
from ctypes import wintypes
from pathlib import Path
import time
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError, sync_playwright


BASE = Path(__file__).resolve().parent
BROWSER = BASE / "browser"
CHAT = "https://www.douyin.com/chat?isPopup=1"

# 只返回可见控件的布尔值。不读消息、账号、头像 URL、Cookie 或二维码内容。
PROBE = r"""() => {
    const visible = e => {
        const box = e.getBoundingClientRect(), style = getComputedStyle(e);
        return box.height > 1 && box.width > 1 && box.top < innerHeight &&
            box.bottom > 0 && box.left < innerWidth && box.right > 0 &&
            style.display !== 'none' && style.visibility !== 'hidden' && style.opacity !== '0';
    };
    const shown = s => Array.from(document.querySelectorAll(s)).filter(visible);
    const search = shown('input[placeholder*="搜索"]').some(e => {
        const r = e.getBoundingClientRect();
        return r.x < 380 && r.y < 170;
    });
    const list = shown('[class*="conversation" i]').some(e => e.getBoundingClientRect().x < 380);
    const rows = new Set();
    for (const node of shown('img, [class*="avatar" i]')) {
        const r = node.getBoundingClientRect();
        if (r.left < 100 && r.top >= 40 && r.width >= 24 && r.width <= 85)
            rows.add(Math.round(r.top / 40));
    }
    const login = shown('input[type=tel],input[placeholder*="手机号"],[class*="login-panel" i],'
        + '[class*="login-modal" i], [id*="login-pannel" i], [class*="qrcode" i]').length > 0 ||
        shown('button, [role=button], a, [class*="login" i]').some(
            e => /^(登录|请登录|扫码登录|登录抖音|立即登录|登录后查看)$/.test(e.innerText?.trim()));
    const challenge = shown('iframe[src*="captcha"],[id*="captcha" i], [class*="captcha-container" i]').length > 0;
    return {search, list, rows: rows.size >= 2, login, challenge};
}"""


def is_chat(url):
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and parsed.netloc == "www.douyin.com"
            and parsed.path.rstrip("/") == "/chat")


def classify(chat, flags):
    if flags["challenge"]:
        return "challenge"
    if flags["login"]:
        return "login"
    if chat and flags["search"] and flags["rows"]:
        return "ready"
    return "waiting"


def observe(context):
    states = []
    for page in context.pages:
        try:
            url = urlsplit(page.url)
            if url.scheme != "https" or url.hostname not in ("www.douyin.com", "douyin.com"):
                continue
            flags = page.evaluate(PROBE)
            states.append((classify(is_chat(page.url), flags), flags))
        except PlaywrightError:
            continue  # 跳转中
    for state in ("challenge", "ready", "login", "waiting"):
        for item in states:
            if item[0] == state:
                return item
    return "waiting", {}


def wait_for_page(context, interactive):
    previous = None
    deadline = time.monotonic() + (600 if interactive else 55)
    while time.monotonic() < deadline:
        if not context.pages:
            raise RuntimeError("专用窗口已被关闭，无法完成本轮判断。")
        state, flags = observe(context)
        now = time.monotonic()
        if (state, flags) != previous:
            previous = state, flags
            since = now
            label = {"challenge": "页面要求安全验证", "login": "显示登录入口",
                     "ready": "已显示搜索框和多行会话", "waiting": "等待聊天页就绪"}[state]
            present = " ".join(k for k, v in flags.items() if v)
            print(f"{label} [{present}]", flush=True)
        if state == "ready" and now - since >= 5:
            return "ready"
        if not interactive and state in ("login", "challenge") and now - since >= 12:
            return state
        context.pages[0].wait_for_timeout(500)
    return "unknown"


def browser_pid(context):
    session = context.browser.new_browser_cdp_session()
    try:
        processes = session.send("SystemInfo.getProcessInfo")["processInfo"]
        return next(p["id"] for p in processes if p["type"] == "browser")
    finally:
        session.detach()


def close_and_wait(context, pid):
    # 在关窗之前取得句柄，等待这个浏览器进程实际退出，避免仅关闭了标签页。
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = kernel.OpenProcess(0x00100000, False, pid)
    try:
        context.close()
        if not handle or kernel.WaitForSingleObject(handle, 15000) != 0:
            raise RuntimeError("未确认浏览器进程退出，不会继续重启。")
        print(f"已确认 Chromium 主进程 {pid} 退出。", flush=True)
    finally:
        if handle:
            kernel.CloseHandle(handle)
