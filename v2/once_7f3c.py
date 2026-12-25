"""One authorized UI test. Only fixed status markers go to the workflow log."""
import base64
import contextlib
import os
import sys
import time
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright
import verify
import session_check
from desktop import Desktop, enable_dpi, ensure
from send import Chat, Attempt, validate_message
from windows_input import find_window


def mark(status):
    print("V2_STEP=" + status, file=sys.__stdout__, flush=True)


def gate(env):
    required = {
        "GITHUB_REPOSITORY": "Su-Drachen/douyin_auto", "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main", "GITHUB_ACTOR": "Su-Drachen",
        "GITHUB_TRIGGERING_ACTOR": "Su-Drachen", "GITHUB_RUN_NUMBER": "2",
        "GITHUB_RUN_ATTEMPT": "1", "RUNNER_ENVIRONMENT": "github-hosted",
        "GITHUB_WORKFLOW_REF": "Su-Drachen/douyin_auto/.github/workflows/v2-once-7f3c.yml@refs/heads/main",
    }
    return all(env.get(k) == v for k, v in required.items())


def window(page, pid):
    ensure(verify.is_chat(page.url) and len(page.context.pages) == 1, "page")
    title = f"V2-session-check-{pid}-"
    page.bring_to_front()
    page.evaluate("prefix => {document.title = prefix + document.title;}", title)
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        if page.title().startswith(title) and find_window(title, ("chrome.exe",), pid=pid):
            mark("unique_window")
            return Desktop(page, pid, verify.is_chat, window_title=title)
        page.wait_for_timeout(200)
    mark("window_unavailable")
    raise RuntimeError("window")


class SingleAttempt(Attempt):
    def reserve(self, before):
        super().reserve(before)
        mark("reserved")


def exercise(chat, message, attempt):
    page = chat.page
    chat.select()
    mark("header_matched")
    before = chat.baseline(message)
    ensure(verify.observe(page.context)[0] == "ready", "page")
    mark("draft_empty_and_stable")
    chat.send_once(message, before, attempt)
    mark("clicked_once")
    if not chat.confirm_added(message, before):
        return "uncertain_after_click"
    mark("one_new_bubble")
    page.wait_for_timeout(3500)
    chat.check_chat()
    ensure(chat.draft() == "", "draft")
    page.reload(wait_until="commit", timeout=45000)
    ensure(verify.wait_for_page(page.context, False) == "ready", "refresh")
    chat.ui.calibrate()
    chat.select()
    if not chat.confirm_added(message, before):
        return "uncertain_after_refresh"
    page.wait_for_timeout(1500)
    chat.check_chat()
    after = chat.snapshot(message)
    if (after["count"] == before["count"] + 1 and after["last"]
            and not after["pending"] and chat.draft() == ""):
        return "one_new_bubble_after_refresh"
    return "uncertain_after_refresh"


def run():
    value = os.environ.pop("V2_STATE", "")
    data = os.environ.pop("V2_ONCE", "")
    if not gate(os.environ) or not value or not data:
        return "not_authorized"
    message = base64.b64decode(data.strip(), validate=True).decode("utf-8")
    validate_message(message)
    state, key, expected = session_check.unpack(value)
    enable_dpi()
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False, chromium_sandbox=True, args=["--start-maximized"])
        try:
            ctx = browser.new_context(storage_state=state, no_viewport=True, locale="zh-CN",
                                      accept_downloads=False, service_workers="block")
            page = ctx.new_page()
            status, name = session_check.observe_chat(page)
            if status != "unique":
                return status
            if not session_check.verify_match(name, key, expected):
                return "pin_mismatch"
            mark("pin_matched")
            ui = window(page, verify.browser_pid(ctx))
            mark("calibrated")
            chat = Chat.from_pinned(ui, expected=name)
            mark("before_select")
            return exercise(chat, message, SingleAttempt(tmp, "7f3c"))
        finally:
            browser.close()


if __name__ == "__main__":
    try:
        with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink):
            result = run()
    except Exception:
        result = "stopped"
    mark(result)
    sys.exit(0 if result == "one_new_bubble_after_refresh" else 1)
