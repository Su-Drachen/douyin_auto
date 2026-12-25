"""只读复核 V2 的登录界面和唯一置顶。输出固定状态，不输出页面或联系人。"""
import base64
import hashlib
import hmac
import json
import os
import sys
import time
import zlib

from playwright.sync_api import Error, sync_playwright

import verify
from send import NoPin, unique_pin


MAX_VALUE = 30000  # 兼顾 Windows 单个环境变量和 Actions Secret 的长度限制
DOMAINS = {"www.douyin.com", ".douyin.com", "douyin.com"}


class ReadOnlyView:
    def __init__(self, page):
        self.page = page

    def guard(self):
        if len(self.page.context.pages) != 1 or not verify.is_chat(self.page.url):
            raise RuntimeError("unexpected page")


def inspect_pin(page):
    """用网页可见行识别，不点击会话或编辑器。"""
    view = ReadOnlyView(page)
    view.guard()
    try:
        first = unique_pin(view)
        page.wait_for_timeout(1000)
        if unique_pin(view) != first:
            return "changed", None
    except NoPin:
        return "no_pin", None
    except RuntimeError:
        return "not_unique_or_not_ready", None
    view.guard()
    return "unique", first


def observe_chat(page):
    page.set_default_timeout(5000)
    response = page.goto(verify.CHAT, wait_until="commit", timeout=45000)
    if response is not None and response.status >= 400:
        return "http_error", None
    end = time.monotonic() + 55
    previous, since = None, 0
    while time.monotonic() < end:
        state, _ = verify.observe(page.context)
        if state == "challenge":
            return "verification_required", None
        if state != previous:
            previous, since = state, time.monotonic()
        elapsed = time.monotonic() - since
        if state == "login" and elapsed >= 12:
            return "login_required", None
        if state == "ready" and elapsed >= 5:
            return inspect_pin(page)
        page.wait_for_timeout(500)
    return "page_unconfirmed", None


def unpack(value):
    if not value or len(value) > MAX_VALUE:
        raise ValueError("missing or oversized test data")
    raw = base64.b64decode(value, validate=True)
    packet = json.loads(zlib.decompress(raw))
    state = packet["state"]
    if set(state) != {"cookies", "origins"} or not state["cookies"] or state["origins"]:
        raise ValueError("unexpected storage")
    if any(c["domain"] not in DOMAINS for c in state["cookies"]):
        raise ValueError("unexpected site")
    return state, bytes.fromhex(packet["key"]), packet["expected"]


def verify_match(name, key, expected):
    actual = hmac.new(key, name.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, actual)


def check_snapshot(pw, value):
    state, key, expected = unpack(value)
    browser = pw.chromium.launch(headless=False, chromium_sandbox=True)
    try:
        ctx = browser.new_context(storage_state=state, locale="zh-CN",
                                  accept_downloads=False, service_workers="block")
        try:
            status, name = observe_chat(ctx.new_page())
            if status != "unique":
                return status
            return "login_and_pin_match" if verify_match(name, key, expected) else "pin_mismatch"
        finally:
            ctx.close()
    finally:
        browser.close()


def main():
    value = os.environ.pop("V2_STATE", "")
    if (os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch" or
            os.environ.get("GITHUB_REPOSITORY") != "Su-Drachen/douyin_auto" or
            os.environ.get("GITHUB_REF") != "refs/heads/main" or
            os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"):
        sys.exit("V2_RESULT=wrong_environment")
    if not value:
        sys.exit("V2_RESULT=missing_secret")
    try:
        with sync_playwright() as pw:
            status = check_snapshot(pw, value)
    except Error:
        status = "browser_or_navigation_error"
    except Exception:
        status = "check_failed"
    print("V2_RESULT=" + status)
    return 0 if status == "login_and_pin_match" else 1


if __name__ == "__main__":
    sys.exit(main())
