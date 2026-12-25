"""Offline regression checks. No live URLs or logins."""
import io
from pathlib import Path
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from playwright.sync_api import sync_playwright
import display
import frame
import viewer

SHA = "d" * 40
FIXTURE = "https://example.invalid/"


class DisplayTests(unittest.TestCase):
    def test_environment(self):
        _, public = frame.generate()
        env = dict(GITHUB_REPOSITORY=display.REPO, GITHUB_ACTOR=display.OWNER,
                   GITHUB_TRIGGERING_ACTOR=display.OWNER, GITHUB_EVENT_NAME="workflow_dispatch",
                   GITHUB_REF="refs/heads/main", GITHUB_RUN_ATTEMPT="1", RUNNER_OS="Windows",
                   RUNNER_ENVIRONMENT="github-hosted", VIEWER=public,
                   GITHUB_WORKFLOW_REF=display.REPO+"/.github/workflows/v4-display.yml@refs/heads/main")
        display.gate(env)
        for key in env:
            with self.assertRaises((ValueError,display.Stop)):
                display.gate({**env, key:"other"})

    def test_owner_frame(self):
        private, public = frame.generate()
        with sync_playwright() as pw, pw.chromium.launch(
                executable_path=pw.chromium.executable_path, headless=True) as browser:
            page = browser.new_page(offline=True, viewport=dict(zip(("width","height"),frame.SIZE)))
            page.set_content('<span>扫码登录</span><canvas width="120" height="120"></canvas>')
            with patch.object(display.verify, "is_chat", return_value=True):
                self.assertTrue(display.blank_login(page))
                png = page.screenshot()
                page.evaluate("document.body.innerHTML += '<div class=conversationConversationItemwrapper></div>'")
                self.assertFalse(display.blank_login(page))
        sealed = frame.seal_frame(public, png, "1024", SHA)
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("screen.enc", sealed)
        self.assertEqual(frame.open_frame(private,viewer.unpack(data.getvalue()),"1024",SHA),png)
        for key, run in [(private, "1023"),(frame.generate()[0], "1024")]:
            with self.assertRaises(Exception):
                frame.open_frame(key,sealed,run,SHA)
        with patch("frame.time.time",return_value=9999999999):
            with self.assertRaises(ValueError):
                frame.open_frame(private,sealed,"1024",SHA)

    def test_restart(self):
        with TemporaryDirectory() as tmp, sync_playwright() as pw:
            ids = []
            for n in range(2):
                ctx = pw.chromium.launch_persistent_context(tmp, offline=True, headless=True,
                    executable_path=pw.chromium.executable_path, service_workers="block")
                ids.append(display.verify.browser_pid(ctx))
                try:
                    ctx.route("**/*", lambda r:r.fulfill(body="<p>test</p>",content_type="text/html")
                              if r.request.url == FIXTURE else r.abort())
                    page = ctx.pages[0] if ctx.pages else ctx.new_page()
                    page.goto(FIXTURE)
                    if not n:
                        page.evaluate("localStorage.setItem('fixture','ok')")
                    else:
                        self.assertEqual(page.evaluate("localStorage.getItem('fixture')"),"ok")
                finally:
                    display.verify.close_and_wait(ctx, ids[-1])
            self.assertNotEqual(*ids)


if __name__ == "__main__":
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(__file__).resolve().parents[1]/"v2"/"browser")
    unittest.main(verbosity=2)
