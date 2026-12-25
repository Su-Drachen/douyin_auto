"""手动运行的 Windows 离线演练。使用临时配置及本地虚构用户。"""

from pathlib import Path
from tempfile import TemporaryDirectory
import os
import sys
import unittest

import verify
from desktop import Desktop, enable_dpi
from send import Chat, Attempt, PIN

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


class LocalInput(unittest.TestCase):
    @unittest.skipUnless("--desktop" in sys.argv, "需明确选择 --desktop 才操作本地离线演练窗口")
    def test_physical(self):
        enable_dpi()
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(verify.BROWSER)
        with TemporaryDirectory() as tmp, verify.sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(
                user_data_dir=Path(tmp) / "mock", headless=False, chromium_sandbox=True,
                no_viewport=True, offline=True, service_workers="block", args=["--start-maximized"])
            pid = verify.browser_pid(ctx)
            try:
                ctx.route("**/*", lambda r: r.continue_() if r.request.url == URL else r.abort())
                page = ctx.pages[0]
                page.goto(URL)
                page.evaluate(MOCK, TEXT)
                chat = Chat.from_pinned(Desktop(page, pid, lambda url: url == URL))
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
            finally:
                verify.close_and_wait(ctx, pid)


if __name__ == "__main__":
    unittest.main(argv=[sys.argv[0]], verbosity=2)
