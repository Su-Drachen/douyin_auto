"""仅在临时、断网的无头 Chromium 中核对虚构置顶列表，不模拟输入。"""

import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

import verify
from send import Chat, NoPin, parse_args, perform


def fixture(names=("松果同学", "半夏"), pinned=(0,), first_index=0, selected=0, header=None):
    rows = []
    for index, name in enumerate(names):
        classes = ["conversationConversationItemwrapper"]
        if index in pinned:
            classes.append("conversationConversationItemisStickOnTop")
        if index == selected:
            classes.append("conversationConversationItemcurConversation")
        rows.append(f"""
            <div data-index="{first_index + index}">
                <div class="{' '.join(classes)}">
                    <div class="conversationConversationItemtitle">{name}</div>
                </div>
            </div>""")
    return f"""
        <div class="conversationConversationListwrapper">{''.join(rows)}</div>
        <div class="RightPanelHeadertitle">{names[selected] if header is None else header}</div>
    """


class ReadOnlyDesktop:
    def __init__(self, page):
        self.page = page

    def guard(self):
        if self.page.url != "about:blank":
            raise AssertionError("测试只能访问内存中的模拟页面")


class PinnedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(patch.dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=str(verify.BROWSER)))
        profile = cls.enterClassContext(TemporaryDirectory(prefix="v2-pinned-test-"))
        pw = cls.enterClassContext(sync_playwright())
        context = pw.chromium.launch_persistent_context(
            profile, executable_path=pw.chromium.executable_path,
            headless=True, offline=True, service_workers="block",
        )
        cls.addClassCleanup(context.close)
        context.route("**/*", lambda route: route.abort())
        cls.page = context.pages[0]
        cls.page.set_default_timeout(1500)

    def setUp(self):
        self.page.set_content(fixture())
        self.ui = ReadOnlyDesktop(self.page)

    def test_unique_pin(self):
        chat = Chat.from_pinned(self.ui)
        self.assertEqual(chat.friend, "松果同学")
        chat.check_recipient()

    def test_new_run_follows_change_but_active_run_stops(self):
        old = Chat.from_pinned(self.ui)
        self.page.set_content(fixture(names=("半夏", "松果同学")))
        with self.assertRaises(RuntimeError):
            old.check_pin()
        current = Chat.from_pinned(self.ui)
        self.assertEqual(current.friend, "半夏")
        current.check_recipient()

    def test_no_pin(self):
        self.page.set_content(fixture(pinned=()))
        with self.assertRaises(NoPin):
            Chat.from_pinned(self.ui)

    def test_multiple_pins(self):
        self.page.set_content(fixture(pinned=(0, 1)))
        with self.assertRaises(RuntimeError):
            Chat.from_pinned(self.ui)

    def test_pin_on_second_row_only(self):
        self.page.set_content(fixture(pinned=(1,)))
        with self.assertRaises(RuntimeError):
            Chat.from_pinned(self.ui)

    def test_scrolled_list(self):
        self.page.set_content(fixture(first_index=3))
        with self.assertRaises(RuntimeError):
            Chat.from_pinned(self.ui)

    def test_blank_title(self):
        self.page.set_content(fixture(names=("  ", "半夏")))
        with self.assertRaises(RuntimeError):
            Chat.from_pinned(self.ui)

    def test_header_mismatch(self):
        chat = Chat.from_pinned(self.ui)
        self.page.set_content(fixture(header="半夏"))
        with self.assertRaises(RuntimeError):
            chat.check_recipient()

    def test_pin_removed_after_detection(self):
        chat = Chat.from_pinned(self.ui)
        self.page.set_content(fixture(pinned=()))
        with self.assertRaises(RuntimeError):
            chat.check_pin()

    def test_selected_row_mismatch(self):
        chat = Chat.from_pinned(self.ui)
        self.page.set_content(fixture(selected=1, header="松果同学"))
        with self.assertRaises(RuntimeError):
            chat.check_recipient()

    def test_expected_name_mismatch(self):
        with self.assertRaises(RuntimeError):
            Chat.from_pinned(self.ui, expected="半夏")

    def test_cli_defaults_to_identification_without_name_or_body(self):
        args = parse_args([])
        self.assertIsNone(args.friend)
        self.assertIsNone(args.message)
        self.assertFalse(args.send_once)
        with patch("send.Desktop", return_value=self.ui), \
                patch("verify.wait_for_page", return_value="ready"), \
                patch.object(Chat, "select") as select, \
                patch.object(Chat, "baseline") as baseline, \
                patch.object(Chat, "send_once") as send, patch("builtins.print"):
            perform(Mock(), None, args, None)
            select.assert_called_once_with(identify_only=True)
            baseline.assert_not_called()
            send.assert_not_called()

    def test_no_pin_stops_before_any_selection(self):
        self.page.set_content(fixture(pinned=()))
        with patch("send.Desktop", return_value=self.ui), \
                patch("verify.wait_for_page", return_value="ready"), \
                patch.object(Chat, "select") as select, \
                patch.object(Chat, "send_once") as send, patch("builtins.print"):
            perform(Mock(), None, parse_args([]), None)
            select.assert_not_called()
            send.assert_not_called()

    def test_send_parameters_still_required(self):
        with self.assertRaises(RuntimeError):
            parse_args(["--send-once", "--request-id", "demo"])
        with self.assertRaises(RuntimeError):
            parse_args(["--send-once", "--message", "测试"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
