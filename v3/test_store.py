import json
import unittest
from unittest.mock import Mock, patch

from playwright.sync_api import sync_playwright

from checks import Session, demo_run
from store import Gist, Snapshot, Vault, Stop, DEMO, SESSION


class FakeGist(Gist):
    def __init__(self):
        super().__init__("0" * 32, DEMO)
        self.data = None
        self.calls = 0
        self.timeout = False

    def read(self):
        return Snapshot(str(self.calls), self.data)

    def request(self, payload=None):
        self.calls += 1
        request = json.loads(payload)
        if set(request) != {"files"} or list(request["files"]) != [self.filename]:
            raise AssertionError("refuse unrelated changes")
        self.data = request["files"][self.filename]["content"]
        if self.timeout:
            raise Stop("github_unavailable")


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.g = FakeGist()
        self.v = Vault(self.g, bytes(range(32)))
        self.data = {"test": "placeholder-sensitive-value"}

    def init(self):
        self.v.update(lambda _: self.data, lambda _: True, initialize=True)

    def test_roundtrip_and_random_nonce(self):
        a, b = (self.v.seal(1, self.data) for _ in range(2))
        self.assertNotEqual(a, b)
        self.assertNotIn(self.data["test"], a)
        self.assertEqual(self.v.open(a), (1, self.data))

    def test_wrong_key_or_file(self):
        self.init()
        with self.assertRaises(Stop):
            Vault(self.g, bytes(32)).open(self.g.data)
        with self.assertRaises(Stop):
            Vault(Gist("0" * 32, SESSION), bytes(range(32))).open(self.g.data)

    def test_damaged(self):
        self.init()
        obj = json.loads(self.g.data)
        value = obj["ciphertext"]
        obj["ciphertext"] = ("B" if value[0] == "A" else "A") + value[1:]
        self.g.data = json.dumps(obj)
        with self.assertRaises(Stop):
            self.v.update(lambda _: self.data, lambda _: True)
        self.assertEqual(self.g.calls, 1)

    def test_explicit_initialization(self):
        with self.assertRaises(Stop):
            self.v.update(lambda _: self.data, lambda _: True)
        self.init()
        with self.assertRaises(Stop):
            self.init()
        self.assertEqual(self.g.calls, 1)

    def test_validation_and_network_failure(self):
        self.init()
        initial = self.g.read()
        for validate in (lambda _: False, lambda _: None, Mock(side_effect=TimeoutError)):
            with self.assertRaises((Stop, TimeoutError)):
                self.v.update(lambda _: self.data, validate)
            self.assertEqual(self.g.read(), initial)

    def test_revision_changed(self):
        self.init()
        first = self.g.read()
        with patch.object(self.g, "read", side_effect=[first, Snapshot("other", first.text)]):
            with self.assertRaisesRegex(Stop, "revision_conflict"):
                self.v.update(lambda _: self.data, lambda _: True)
        self.assertEqual(self.g.calls, 1)

    def test_lost_response(self):
        self.g.timeout = True
        self.init()
        self.assertEqual(self.g.calls, 1)

    def test_anonymous_read_only(self):
        g = Gist("0" * 32, DEMO, cli=None)
        with self.assertRaisesRegex(Stop, "read_only"):
            g.request(b"not allowed")

    def test_read_only_expiry_gate(self):
        self.init()
        previous = self.g.read()
        with patch("checks.Demo.build", return_value=self.data), \
                patch("checks.Demo.validate", return_value=False), \
                patch.object(self.g, "write", side_effect=AssertionError("write blocked")):
            outcome = demo_run(self.v, Mock(), "demo-expired")
        self.assertEqual(outcome, ("expired_unchanged", 1))
        self.assertEqual(previous, self.g.read())

    def test_login_and_pin_must_pass_in_both_contexts(self):
        sample = {"state": {"cookies": [{"domain": ".douyin.com", "name": "demo", "value": "fake"}],
                            "origins": []}, "key": "00" * 32, "expected": "demo"}
        self.v.update(lambda _: sample, lambda _: True, initialize=True)
        before = self.g.read()
        browser = Mock()
        browser.new_context.return_value.storage_state.return_value = sample["state"]
        task = Session(browser)
        task.check = Mock(DOMAINS={".douyin.com"})
        task.check.verify_match.return_value = True
        for condition in ("verification_required", "login_required", "changed", "no_pin"):
            task.check.observe_chat.side_effect = [("unique", "demo"), (condition, None)]
            with self.assertRaisesRegex(Stop, "login_or_pin_unconfirmed"):
                self.v.update(task.build, task.validate)
            self.assertEqual(self.g.read(), before)
        task.check.observe_chat.side_effect = [("unique", "demo")]
        task.check.verify_match.return_value = False
        with self.assertRaisesRegex(Stop, "pin_mismatch"):
            self.v.update(task.build, task.validate)
        self.assertEqual(self.g.read(), before)
        task.check.observe_chat.side_effect = [("unique", "demo"), ("unique", "demo")]
        task.check.verify_match.return_value = True
        self.assertEqual(self.v.update(task.build, task.validate), 2)

    def test_owner_and_visibility(self):
        g = Gist("0" * 32, DEMO)
        for user, public in (("someone", False), ("Su-Drachen", True)):
            obj = {"id": g.gist_id, "owner": {"login": user}, "public": public}
            with patch.object(g, "request", return_value=json.dumps(obj)):
                with self.assertRaisesRegex(Stop, "unexpected_owner"):
                    g.read()

    def test_browser_handoff(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=pw.chromium.executable_path, headless=True)
            try:
                self.assertEqual(demo_run(self.v, browser, "demo-init"), ("verified", 1))
                self.assertEqual(demo_run(self.v, browser, "demo-next"), ("verified", 2))
                before = self.g.read()
                self.assertEqual(demo_run(self.v, browser, "demo-read"), ("read_verified", 2))
                self.assertEqual(before, self.g.read())
                self.assertEqual(demo_run(self.v, browser, "demo-expired"), ("expired_unchanged", 2))
                self.assertEqual(before, self.g.read())
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
