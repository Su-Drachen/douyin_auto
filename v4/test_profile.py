"""Offline checks with two fresh profiles, fake state and no external services."""
import base64
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

import display
import gist_profile as gp
import restore
from store import Snapshot


def env(restore=False):
    workflow = "v4-restore" if restore else "v4-display"
    owner = gp.REPO.split("/")[0]
    return dict(GITHUB_REPOSITORY=gp.REPO, GITHUB_ACTOR=owner, GITHUB_TRIGGERING_ACTOR=owner,
                GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REF="refs/heads/main",
                GITHUB_RUN_ATTEMPT="1", RUNNER_OS="Windows", RUNNER_ENVIRONMENT="github-hosted",
                GITHUB_WORKFLOW_REF=f"{gp.REPO}/.github/workflows/{workflow}.yml@refs/heads/main",
                GITHUB_SHA="a"*40, GITHUB_RUN_ID="202" if restore else "101", V4_SOURCE_RUN="101",
                COMPUTERNAME="SharedImage", V3_GIST_ID="a"*32,
                V4_SOURCE_SHA="a"*40, V4_DISTINCT_RUNNER="yes",
                V3_KEY=base64.b64encode(bytes(range(32))).decode())


class Profiles(unittest.TestCase):
    def setUp(self):
        self.vault = gp.take_vault(env(), "101")
        fake = Mock()
        fake.storage_state.return_value = {
            "cookies": [{"domain": ".douyin.com", "name": "test", "value": "example-value"},
                        {"domain": "other.invalid", "name": "skip"}],
            "origins": [{"origin": gp.SITE, "indexedDB": ["excluded"], "localStorage": [
                {"name": "theme", "value": "dark"}, {"name": "chat_drafts", "value": "excluded"}]},
                {"origin": "https://other.invalid", "localStorage": []}]}
        self.original = gp.make_snapshot(fake, "test-name", env())
        self.blob = self.vault.seal(1, self.original)

    def test_source_and_scope(self):
        self.assertNotIn("test-name", str(self.original))
        self.assertNotIn("excluded", str(self.original))
        self.assertNotIn("other.invalid", str(self.original))
        self.assertNotIn("example-value", self.blob)
        data = gp.unpack(self.vault, self.blob, "101", env(True), restoring=True)
        self.assertTrue(gp.matches(data, "test-name"))
        self.assertFalse(gp.matches(data, "another"))
        for change in [dict(V4_SOURCE_SHA="f"*40),dict(GITHUB_RUN_ID="101"),dict(V4_DISTINCT_RUNNER="no")]:
            with self.assertRaises(gp.Stop):
                gp.unpack(self.vault, self.blob, "101", {**env(True), **change}, restoring=True)
        with self.assertRaises(gp.Stop):
            gp.unpack(gp.take_vault(env(), "102"), self.blob, "102", env(True), restoring=True)
        with self.assertRaises(gp.Stop):
            gp.unpack(self.vault, self.blob[:-4], "101", env(True), restoring=True)
        with self.assertRaises(gp.Stop):
            gp.take_vault(env(), "../x")

    def test_no_write_from_restore(self):
        for key in ("V4_LOGIN_PASSWORD", "V3_GIST_TOKEN", "GH_TOKEN"):
            with self.assertRaisesRegex(gp.Stop, "unexpected_secret"):
                restore.check({**env(True), key: "fake"})
        config = env(True)
        vault = gp.take_vault(config, "101")
        self.assertNotIn("V3_KEY", config)
        self.assertNotIn("V3_GIST_ID", config)
        self.assertIsNone(vault.gist.cli)
        with self.assertRaisesRegex(gp.Stop, "read_only"):
            vault.gist.request(b"blocked")
        with patch.object(gp.Gist, "read", return_value=Snapshot("v1", self.blob)), \
                patch.object(gp.Gist, "write") as write, patch.object(restore, "sync_playwright") as pw:
            with self.assertRaisesRegex(gp.Stop, "runner_mismatch"):
                restore.check({**env(True), "V4_DISTINCT_RUNNER": "no"})
            pw.assert_not_called()
            write.assert_not_called()

    def test_write_once_only_after_restart(self):
        with TemporaryDirectory() as tmp, patch.object(gp.Gist, "read") as read, \
                patch.object(gp.Gist, "write", return_value=Snapshot("v1", self.blob)) as write:
            folder = Path(tmp) / "v4-display"
            folder.mkdir()
            def run():
                gp.publish({**env(), "RUNNER_TEMP":tmp, "V3_GIST_TOKEN":"test"})
            (folder/"result.txt").write_text("pin_changed")
            with self.assertRaisesRegex(gp.Stop,"restart_unconfirmed"):
                run()
            (folder/"result.txt").write_text("restart_pin_match")
            (folder/"profile.enc").write_text(self.blob)
            read.return_value = Snapshot("v1", "old")
            with self.assertRaisesRegex(gp.Stop,"already_initialized"):
                run()
            write.assert_not_called()
            read.return_value = Snapshot("v0", None)
            run()
            write.assert_called_once_with(read.return_value,self.blob)

    def test_offline_transfer_two_fresh_directories(self):
        with sync_playwright() as pw:
            for second in (False, True):
                with TemporaryDirectory() as tmp:
                    ctx = pw.chromium.launch_persistent_context(tmp, executable_path=pw.chromium.executable_path,
                        headless=True, service_workers="block", offline=True, **gp.SETTINGS)
                    pid = display.verify.browser_pid(ctx)
                    try:
                        ctx.route("**/*", lambda r: r.fulfill(body="<p>test</p>",content_type="text/html")
                                  if r.request.url == display.verify.CHAT else r.abort())
                        self.assertFalse(ctx.cookies())
                        if second:
                            data = gp.unpack(self.vault, encrypted, "101", env(True), restoring=True)
                            ctx.set_storage_state(data["state"])
                        page = ctx.pages[0] if ctx.pages else ctx.new_page()
                        page.goto(display.verify.CHAT)
                        if not second:
                            page.evaluate("""() => { document.cookie='demo=ok; Secure; Path=/';
                                localStorage.theme='dark'; localStorage.draft='ignored'; }""")
                            encrypted = self.vault.seal(1, gp.make_snapshot(ctx, "test-name", env()))
                        else:
                            self.assertEqual(page.evaluate("document.cookie"), "demo=ok")
                            self.assertEqual(page.evaluate("localStorage.theme"), "dark")
                            self.assertIsNone(page.evaluate("localStorage.draft"))
                    finally:
                        display.verify.close_and_wait(ctx, pid)


if __name__ == "__main__":
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(__file__).resolve().parents[1]/"v2"/"browser")
    unittest.main(verbosity=2)
