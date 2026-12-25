"""只使用离线虚构页和固定假值核对只读检查。"""
import base64
import hashlib
import hmac
import json
import os
import unittest
from unittest.mock import patch
import zlib

import session_check as check
import verify
from test_pinned import fixture


class SessionCheckTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.enterClassContext(patch.dict(os.environ, PLAYWRIGHT_BROWSERS_PATH=str(verify.BROWSER)))
        pw = cls.enterClassContext(check.sync_playwright())
        browser = pw.chromium.launch(headless=True, executable_path=pw.chromium.executable_path)
        cls.addClassCleanup(browser.close)
        cls.ctx = browser.new_context(offline=True, service_workers="block")
        cls.ctx.route("**/*", lambda r: r.fulfill(body="<html></html>", content_type="text/html"))
        cls.page = cls.ctx.new_page()
        cls.page.goto(verify.CHAT)

    def load(self, **kw):
        self.page.set_content(fixture(**kw))
        self.page.evaluate("""() => {
            window.touched = false;
            for (const event of ['click','input','keydown']) {
                addEventListener(event, () => window.touched = true);
            }
        }""")

    def test_stable_without_clicks(self):
        self.load()
        self.assertEqual(check.inspect_pin(self.page), ("unique", "松果同学"))
        self.assertFalse(self.page.evaluate("window.touched"))

    def test_nonunique(self):
        self.load(pinned=())
        self.assertEqual(check.inspect_pin(self.page), ("no_pin", None))
        self.load(pinned=(0, 1))
        self.assertEqual(check.inspect_pin(self.page), ("not_unique_or_not_ready", None))

    def test_change(self):
        self.load()
        self.page.evaluate("""() => setTimeout(() => {
            document.querySelector('.conversationConversationItemtitle').textContent = '更名';
        }, 200)""")
        self.assertEqual(check.inspect_pin(self.page), ("changed", None))

    def test_challenge(self):
        with patch.object(verify, "observe", return_value=("challenge", {})):
            self.assertEqual(check.observe_chat(self.page), ("verification_required", None))

    def test_scope_and_match(self):
        key = b"fixture"
        tag = hmac.new(key, "松果同学".encode(), hashlib.sha256).hexdigest()
        packet = {"state": {"cookies": [{"domain": ".douyin.com", "name": "demo", "value": "demo"}],
                            "origins": []}, "key": key.hex(), "expected": tag}

        def encode():
            return base64.b64encode(zlib.compress(json.dumps(packet).encode())).decode()

        _, key, tag = check.unpack(encode())
        self.assertTrue(check.verify_match("松果同学", key, tag))
        self.assertFalse(check.verify_match("半夏", key, tag))
        packet["state"]["origins"] = [{"origin": "https://example.org"}]
        with self.assertRaises(ValueError):
            check.unpack(encode())
        packet["state"]["origins"] = []
        packet["state"]["cookies"][0]["domain"] = "notdouyin.com"
        with self.assertRaises(ValueError):
            check.unpack(encode())
        with self.assertRaises(ValueError):
            check.unpack("a" * (check.MAX_VALUE + 1))


if __name__ == "__main__":
    unittest.main(verbosity=2)
