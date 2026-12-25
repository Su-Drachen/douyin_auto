"""测试全部使用虚构页面和临时目录，不接触 V2 的真实配置。"""
from pathlib import Path
import os
from tempfile import TemporaryDirectory
import unittest

from playwright.sync_api import sync_playwright

import verify


class OfflineTest(unittest.TestCase):
    def test_locations(self):
        self.assertTrue(verify.is_chat(verify.CHAT))
        for bad in ["https://example.org/chat", "http://www.douyin.com/chat", "https://www.douyin.com/"]:
            self.assertFalse(verify.is_chat(bad))

    def test_restart_and_signals(self):
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(verify.BROWSER)
        with TemporaryDirectory(prefix="v2-test-") as tmp, sync_playwright() as pw:
            def launch():
                context = pw.chromium.launch_persistent_context(
                    user_data_dir=Path(tmp) / "demo", headless=True,
                    executable_path=pw.chromium.executable_path,
                    offline=True, service_workers="block",
                )
                context.route("**/*", lambda route: route.fulfill(
                    status=200, content_type="text/html; charset=utf-8",
                    body="""<input placeholder="搜索">
                    <aside class="conversation">
                      <div class="avatar" style="margin-top:60px;width:40px;height:40px"></div>
                      <div class="avatar" style="margin-top:30px;width:40px;height:40px"></div>
                    </aside>"""))
                page = context.pages[0]
                page.goto("https://offline.invalid/chat")
                return context, page, verify.browser_pid(context)

            first, page, pid = launch()
            try:
                page.evaluate("localStorage.setItem('test','offline')")
                self.assertEqual(verify.classify(True, page.evaluate(verify.PROBE)), "ready")
                self.assertEqual(verify.classify(False, page.evaluate(verify.PROBE)), "waiting")
                page.evaluate("document.body.insertAdjacentHTML('beforeend','<button>登录</button>')")
                self.assertEqual(verify.classify(True, page.evaluate(verify.PROBE)), "login")
                page.evaluate("document.body.insertAdjacentHTML('beforeend','<div id=captcha>test</div>')")
                self.assertEqual(verify.classify(True, page.evaluate(verify.PROBE)), "challenge")
                page.evaluate("document.querySelector('aside').remove();document.querySelector('button').remove();document.querySelector('#captcha').remove()")
                self.assertEqual(verify.classify(True, page.evaluate(verify.PROBE)), "waiting")
            finally:
                verify.close_and_wait(first, pid)
            second, page, pid2 = launch()
            try:
                self.assertNotEqual(pid, pid2)
                self.assertEqual(page.evaluate("localStorage.getItem('test')"), "offline")
            finally:
                verify.close_and_wait(second, pid2)


if __name__ == "__main__":
    unittest.main()
