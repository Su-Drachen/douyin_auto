"""离线演练。--browser 使用浏览器内部输入，--desktop 使用 Windows 桌面。"""

from pathlib import Path
from tempfile import TemporaryDirectory
import os
import sys
import time
import unittest

import verify
from desktop import Desktop, enable_dpi
from send import Chat, Attempt, PIN
from windows_input import find_window

URL = (verify.BASE.parent / "demo_chat.html").as_uri()
TEXT = "续火花🔥"
MOCK = r"""message => {
    const rows = [...document.querySelectorAll('.contact')];
    rows.forEach((row, i) => {
        const item = document.createElement('div');
        row.before(item);
        item.append(row);
        item.dataset.index = String(i);
        row.classList.add('conversationConversationItemwrapper');
        row.querySelector('b').classList.add('conversationConversationItemtitle');
    });
    rows[0].classList.add('conversationConversationItemisStickOnTop');
    rows[0].addEventListener('click', () => {
        rows[0].classList.add('conversationConversationItemcurConversation');
        const old = document.querySelector('.mine .bubble');
        old.textContent = message;
    });
    document.querySelector('[data-testid=chat-name]').classList.add('RightPanelHeadertitle');
    const editor = document.querySelector('#editor');
    editor.parentElement.classList.add('messageEditorimChatEditorContainer','messageMsgInputinputAction');
    const send = document.querySelector('#send');
    send.classList.add('e2e-send-msg-btn');
    window.submissions = 0;
    send.addEventListener('click', () => window.submissions++);
    new MutationObserver(() => {
        for (const e of document.querySelectorAll('.mine .bubble')) {
            e.parentElement.classList.add('MessageItemTextisFromMe');
            e.classList.add('MessageItemTextbubbleTextContent');
        }
    }).observe(document.querySelector('#thread'), {childList: true});
}"""


class MockPageInput:
    """只驱动本地演练页，让没有交互式桌面的运行器也能独立检查会话逻辑。"""

    def __init__(self, page):
        self.page = page

    def guard(self):
        if self.page.url != URL or len(self.page.context.pages) != 1:
            raise AssertionError("浏览器测试只能操作本地演练页")

    def click(self, element, validate, before_click=None):
        self.guard()
        element.click(trial=True)
        validate()
        self.guard()
        if before_click is not None:
            before_click()
        element.click()

    def type_text(self, editor, text):
        self.guard()
        if not editor.evaluate("e => e.isContentEditable && e === document.activeElement"):
            raise AssertionError("模拟输入框未获得焦点")
        self.page.keyboard.insert_text(text)


def wait_for_window(page, pid):
    if page.url != URL:
        raise AssertionError("拒绝修改非演练页面的标题")
    marker = f"V2-offline-{pid}-"
    page.evaluate("prefix => { document.title = prefix + document.title; }", marker)
    page.bring_to_front()
    print("模拟页尺寸与焦点", page.evaluate("() => [innerWidth, innerHeight, document.hasFocus()]"))
    deadline = time.monotonic() + 6
    while not find_window(marker, ("chrome.exe",), pid=pid):
        if time.monotonic() >= deadline:
            report_browser_windows(pid)
            raise RuntimeError("等待 6 秒后仍无唯一可见的 Chromium 窗口，未进行系统输入。")
        page.wait_for_timeout(200)
    return marker


def report_browser_windows(pid):
    """仅统计本轮测试浏览器的窗口，不输出窗口标题或其他进程的信息。"""
    import windows_input as win
    counts = dict(total=0, visible=0, titled=0, matched=0)
    title = win.C.create_unicode_buffer(256)

    @win._EnumProc
    def visit(hwnd, _):
        if win._pid(hwnd) == pid:
            counts["total"] += 1
            if win._visible(hwnd):
                counts["visible"] += 1
                if win._title(hwnd, title, len(title)):
                    counts["titled"] += 1
                    if win._browser(hwnd, ("chrome.exe",)):
                        counts["matched"] += 1
        return True

    print("窗口枚举成功", bool(win._enum(visit, 0)), counts)


class LocalInput(unittest.TestCase):
    @unittest.skipUnless("--browser" in sys.argv, "需选择 --browser 才运行浏览器内部输入测试")
    def test_browser(self):
        self.exercise(physical=False)

    @unittest.skipUnless("--desktop" in sys.argv, "需明确选择 --desktop 才操作本地离线演练窗口")
    def test_physical(self):
        enable_dpi()
        self.exercise(physical=True)

    def exercise(self, *, physical):
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(verify.BROWSER)
        with TemporaryDirectory() as tmp, verify.sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(
                user_data_dir=Path(tmp) / "mock", headless=not physical, chromium_sandbox=True,
                executable_path=pw.chromium.executable_path, no_viewport=physical, offline=True,
                service_workers="block", args=["--start-maximized"] if physical else [])
            pid = verify.browser_pid(ctx)
            try:
                ctx.route("**/*", lambda r: r.continue_() if r.request.url == URL else r.abort())
                page = ctx.pages[0]
                page.set_default_timeout(5000)
                page.goto(URL)
                page.evaluate(MOCK, TEXT)
                if physical:
                    marker = wait_for_window(page, pid)
                    ui = Desktop(page, pid, lambda url: url == URL, window_title=marker)
                else:
                    ui = MockPageInput(page)
                chat = Chat.from_pinned(ui)
                self.assertEqual(chat.friend, "松果同学")
                chat.select()
                base = chat.baseline(TEXT)
                self.assertEqual(base["count"], 1)
                token = Attempt(Path(tmp), "mock")
                page.locator(".contact").nth(1).evaluate("(e,c)=>e.classList.add(c)", PIN)
                with self.assertRaises(RuntimeError):
                    chat.send_once(TEXT, base, token)
                page.locator(".contact").nth(1).evaluate("(e,c)=>e.classList.remove(c)", PIN)
                chat.send_once(TEXT, base, token)
                self.assertTrue(chat.confirm_added(TEXT, base))
                with self.assertRaises(RuntimeError):
                    chat.send_once(TEXT, base, token)
                self.assertEqual(page.evaluate("window.submissions"), 1)
                self.assertEqual(chat.snapshot(TEXT)["count"], 2)
                outgoing = page.locator('[data-testid="outgoing"]')
                self.assertEqual(outgoing.count(), 1)
                self.assertEqual(outgoing.get_attribute("data-recipient"), "松果同学")
                self.assertEqual(outgoing.text_content(), TEXT)
            finally:
                verify.close_and_wait(ctx, pid)


if __name__ == "__main__":
    modes = {"--browser": "LocalInput.test_browser", "--desktop": "LocalInput.test_physical"}
    chosen = [case for flag, case in modes.items() if flag in sys.argv]
    unittest.main(argv=[sys.argv[0], *chosen], verbosity=2)
