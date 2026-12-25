"""Offline regression checks. No live URLs or logins."""
import io
from pathlib import Path
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
import zipfile

from playwright.sync_api import ElementHandle, TimeoutError as PlaywrightTimeoutError, sync_playwright
import display
import frame
import viewer
import diagnosis
import password_check
import redact

SHA = "d" * 40
FIXTURE = "https://example.invalid/"


class DisplayTests(unittest.TestCase):
    def test_owner_ack_required_to_use_password(self):
        report, page = Mock(), Mock()
        with patch.object(password_check, "submit_once") as submit, \
                patch.object(password_check, "check_outcome") as outcome:
            for reason in ("deadline", "page"):
                report.after_scan.return_value = (reason, "verification_required")
                with self.assertRaisesRegex(display.Stop, "^owner_confirmation_missing$"):
                    display.confirm_scan(page, report, "fixture")
                report.after_scan.assert_called_with(page, require_ack=True)
            report.after_scan.return_value = ("owner", "verification_required")
            with self.assertRaisesRegex(display.Stop, "^initial_verification_required$"):
                display.confirm_scan(page, report, None)
            report.after_scan.return_value = ("owner", "list_ready")
            display.confirm_scan(page, report, "fixture")
            submit.assert_not_called()
            outcome.assert_not_called()
            report.after_scan.return_value = ("owner", "phone_confirmation_pending")
            report.observe.return_value = "verification_required"
            display.confirm_scan(page, report, "fixture")
            submit.assert_called_once_with(page, "fixture", report.note)
            outcome.assert_called_once_with(page, report.observe)

    def test_password_only_for_first_process(self):
        def phase(pw, profile, report, *, first, password=None):
            self.assertNotIn("V4_LOGIN_PASSWORD", os.environ)
            self.assertEqual(password, "fixture" if first else None)
            return (101 if first else 202), "contact"

        with TemporaryDirectory() as tmp, patch.dict(os.environ, VIEWER="fake", V4_PASSWORD_CHECK="true",
                V4_LOGIN_PASSWORD="fixture"), patch.object(display, "gate"), \
                patch.object(display, "sync_playwright") as start, patch.object(display, "phase", side_effect=phase) as launch:
            start.return_value.__enter__.side_effect = lambda: self.assertNotIn("V4_LOGIN_PASSWORD", os.environ)
            folder = Path(tmp)
            self.assertEqual(display.run(folder), "restart_pin_match")
            self.assertEqual(launch.call_count, 2)
            self.assertEqual((folder / "signals.txt").read_text(), "first_closed\nsecond_closed")
            self.assertFalse(list(folder.glob("browser-*")))

    def test_take_secret(self):
        for mode, password, extra, expected in [
            ("false", "fixture", {}, None),
            ("true", "fixture", {}, "fixture"),
            ("invalid", "fixture", {}, "invalid_mode"),
            ("true", "", {}, "missing_secret"),
            ("true", "fake\nvalue", {}, "missing_secret"),
            ("true", "fake\rvalue", {}, "missing_secret"),
            ("true", "fixture", {"RUNNER_DEBUG": "1"}, "debug_disabled"),
            ("true", "fixture", {"DEBUG": "pw:api"}, "debug_disabled"),
            ("true", "fixture", {"PWDEBUG": "1"}, "debug_disabled"),
        ]:
            with self.subTest(mode=mode, expected=expected, flags=list(extra)):
                env = dict(extra, V4_PASSWORD_CHECK=mode, V4_LOGIN_PASSWORD=password)
                if expected in (None, "fixture"):
                    self.assertEqual(password_check.take_secret(env), expected)
                else:
                    with self.assertRaisesRegex(password_check.Halt, f"^{expected}$"):
                        password_check.take_secret(env)
                self.assertEqual(env, extra)
        self.assertIsNone(password_check.take_secret({}))

    def test_method_labels_only_in_verification_panel(self):
        with sync_playwright() as pw, pw.chromium.launch(
                executable_path=pw.chromium.executable_path, headless=True) as browser:
            page = browser.new_page(offline=True, viewport=dict(zip(("width","height"),frame.SIZE)))
            page.set_content("""
                <style>
                [role=dialog]{margin:60px auto;width:600px;text-align:center}
                button{display:block;width:340px;height:58px;margin:16px auto}
                </style>
                <div class="conversationConversationItemwrapper">好友辅助验证</div>
                <section role="dialog">
                  <h2>身份验证</h2>
                  <button><span>通过</span><b>手机</b><span>短信验证</span>（100****0000）</button>
                  <button><span>验证邮箱</span><small>（private@example.invalid）</small></button>
                  <button>使用登录密码验证</button>
                  <button>测试昵称的手机验证</button>
                  <button style="display:none">人脸识别</button>
                  <input value="654321">
                </section>
                <p>微信扫码验证</p>""")
            def visible_labels():
                handle = page.evaluate_handle(redact._PREPARE, ["data-test-mask", redact._CAPTIONS, redact._WORDS])
                try:
                    self.assertTrue(handle.evaluate("m => m.valid()"))
                    return page.evaluate("""() => Array.from(document.querySelectorAll('[data-test-mask]'))
                        .map(e => getComputedStyle(e, '::after').content)
                        .filter(s => s !== 'none').map(s => JSON.parse(s))""")
                finally:
                    handle.evaluate("m => m.cleanup()")
                    handle.dispose()
            self.assertEqual(visible_labels(),["身份验证","通过手机短信验证","验证邮箱","使用登录密码验证"])
            before = redact.capture(page)
            frame.validate(before)
            page.evaluate("""() => {
                const b = document.querySelectorAll("button");
                b[0].lastChild.textContent = '（199****9999）';
                b[1].querySelector('small').textContent = '（example@example.invalid）';
                document.querySelector('input').value = '123456';
            }""")
            self.assertEqual(redact.capture(page),before)
            self.assertEqual(page.locator("[data-test-mask]").count(),0)
            page.locator("h2").evaluate("e=>e.remove()")
            self.assertEqual(visible_labels(),[])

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
        with self.assertRaises(Exception):
            frame.open_frame(private, sealed, "1024", SHA, purpose="diagnostic")
        masked = frame.seal_frame(public,png,"1024",SHA,purpose="diagnostic")
        self.assertEqual(frame.open_frame(private,masked,"1024",SHA,purpose="diagnostic"),png)
        with self.assertRaises(Exception):
            frame.open_frame(private,masked,"1024",SHA)
        with self.assertRaises(ValueError):
            viewer.unpack(data.getvalue(), "diagnostic")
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

    def test_ui(self):
        with sync_playwright() as pw, pw.chromium.launch(
                executable_path=pw.chromium.executable_path, headless=True) as browser:
            page = browser.new_page(offline=True, viewport=dict(zip(("width","height"),frame.SIZE)))
            page.route("**/*", lambda r: r.fulfill(content_type="text/html",body="<p>Fixture</p>")
                       if r.request.url==FIXTURE else r.abort())
            page.goto(FIXTURE)
            row = '''<div data-index="0"><div class="conversationConversationItemwrapper
                      conversationConversationItemisStickOnTop">
                      <div class="conversationConversationItemtitle">Fixture</div></div></div>'''
            with patch.object(diagnosis, "official",return_value=True), \
                    patch.object(display.verify,"is_chat",return_value=True):
                for html, status in [
                    ("<p>扫码登录</p>","login_panel"),
                    ("<p>请在手机上确认登录</p>","phone_confirmation_pending"),
                    ("<p>二维码已失效</p>","qr_expired"),
                    ("<p>网络异常</p>","page_error"),
                    ('<input placeholder="搜索">',"search_without_rows"),
                    ('<p>安全验证</p>'+row,"verification_required"),
                    ('<p>密码登录</p>'+row,"login_panel"),
                    (row,"list_ready")]:
                    with self.subTest(status=status):
                        page.set_content(html)
                        signals = diagnosis.observe(page)
                        self.assertEqual(diagnosis.status(signals), status)
                        self.assertNotIn("Fixture", diagnosis.summary("test", signals))
                self.assertEqual(signals["old"], "waiting")
                self.assertEqual(signals["pins"],1)
                self.assertTrue(signals["top"] and signals["first"])
                frame.validate(redact.capture(page))
                self.assertEqual(display.session_check.inspect_pin(page), ("unique", "Fixture"))
                page.set_content(row + row)
                self.assertEqual(diagnosis.observe(page)["pins"],2)
                self.assertNotEqual(display.session_check.inspect_pin(page)[0],"unique")
                page.set_content(row.replace("conversationConversationItemisStickOnTop",""))
                self.assertEqual(display.session_check.inspect_pin(page)[0],"no_pin")

    def test_confirmation_does_not_assume_success(self):
        with TemporaryDirectory() as tmp, sync_playwright() as pw, pw.chromium.launch(
                executable_path=pw.chromium.executable_path, headless=True) as browser:
            page = browser.new_page(offline=True, viewport=dict(zip(("width","height"),frame.SIZE)))
            page.set_content("<div>安全验证</div>")
            folder = Path(tmp)
            (folder/"ack").touch()
            key,public=frame.generate()
            report=display.Report(folder,public)
            with patch.object(diagnosis,"official",return_value=True), \
                    patch.dict(os.environ,GITHUB_RUN_ID="1024",GITHUB_SHA=SHA):
                self.assertEqual(report.after_scan(page),("owner","verification_required"))
            self.assertNotIn("first_closed", report.lines)
            payload=(folder/"diagnostic.enc").read_bytes()
            frame.validate(frame.open_frame(key,payload,"1024",SHA,purpose="diagnostic"))
            with patch.object(diagnosis, "official", return_value=True), \
                    patch.object(redact,"capture",side_effect=RuntimeError("protected")), \
                    patch.object(report,"publish") as publish, patch.object(page, "wait_for_timeout"):
                self.assertEqual(report.after_scan(page),("owner","verification_required"))
                publish.assert_not_called()
                self.assertIn("masked_capture_unavailable",report.lines)


class PasswordPageTests(unittest.TestCase):
    # The guarded origin is simulated by a single local response. No requests
    # may leave the context, including any accidental form submissions.
    HTML = """<!doctype html><meta charset="utf-8">
        <section id="options"><h2>身份验证</h2>
          <button onclick="events.push('choose'); options.hidden=true; panel.hidden=false">
            <span>验证登录密码</span></button>
        </section>
        <section id="panel" hidden><h2>请输入登录密码</h2>
          <form method="post" onsubmit="event.preventDefault(); events.push('submit'); result.hidden=false">
            <div><label><input type="password" placeholder="输入登录密码"
                         oninput="events.push('input')"></label></div>
            <footer><button onclick="events.push('click')"><span>确认验证</span></button></footer>
          </form>
        </section>
        <p id="result" hidden></p>
        <script>window.events = []</script>"""

    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(executable_path=pw.chromium.executable_path, headless=True)
        cls.addClassCleanup(cls.browser.close)

    def load(self, url=display.verify.CHAT):
        context = self.browser.new_context(offline=True, service_workers="block")
        self.addCleanup(context.close)
        requests = []

        def intercept(route):
            request = route.request
            requests.append((request.method, request.url))
            if len(requests) == 1 and request.is_navigation_request() and requests[0] == ("GET", url):
                route.fulfill(content_type="text/html; charset=utf-8", body=self.HTML)
            else:
                route.abort()

        context.route("**/*", intercept)
        page = context.new_page()
        page.goto(url)
        self.addCleanup(self.assertEqual, requests, [("GET", url)])
        return page

    def test_nested_form_submitted_once(self):
        page = self.load()
        notes = []
        password_check.submit_once(page, "fixture", notes.append)
        password_check.check_outcome(page, lambda p, stage: "list_ready")
        self.assertEqual(page.evaluate("events"), ["choose", "input", "click", "submit"])
        self.assertEqual(page.locator("input").input_value(), "fixture")
        self.assertEqual(notes, ["password_option_selected", "password_filled",
                                 "password_submit_reserved", "password_submitted_once"])

    def test_unsafe_page_stops_before_submission(self):
        for url, change, reason, events in [
            (FIXTURE, "", "unexpected_password_page", []),
            (display.verify.CHAT, "options.append(options.querySelector('button').cloneNode(true))",
             "password_option_unavailable", []),
            (display.verify.CHAT, "options.id='captcha'", "further_verification", []),
            (display.verify.CHAT, "panel.querySelector('form').method='get'", "form_changed", ["choose"]),
            (display.verify.CHAT, "panel.querySelector('button').formAction='https://example.invalid/'",
             "form_changed", ["choose"]),
            (display.verify.CHAT, "panel.append(panel.querySelector('button').cloneNode(true))",
             "unknown_submit_control", ["choose"]),
            (display.verify.CHAT, """document.querySelector('input').addEventListener('input',
                () => { document.querySelector('#panel h2').id = 'captcha' })""",
             "further_verification", ["choose", "input"]),
        ]:
            with self.subTest(reason=reason, events=events):
                page = self.load(url)
                if change:
                    page.evaluate(change)
                with self.assertRaisesRegex(password_check.Halt, f"^{reason}$"):
                    password_check.submit_once(page, "fixture", lambda _: None)
                self.assertEqual(page.evaluate("events"), events)

    def test_rejection_stops_without_retry(self):
        page = self.load()
        page.evaluate("result.textContent = '登录密码错误'")
        password_check.submit_once(page, "fixture", lambda _: None)
        with self.assertRaisesRegex(password_check.Halt, "^password_rejected_or_limited$"):
            password_check.check_outcome(page, lambda p, stage: self.fail("rejection must stop"))
        self.assertEqual(page.evaluate("events"), ["choose", "input", "click", "submit"])

    def test_click_timeout_after_submission_never_retries(self):
        page = self.load()
        notes = []
        click = ElementHandle.click

        def lost_response(button, **kwargs):
            click(button, **kwargs)
            raise PlaywrightTimeoutError("fixture")

        with patch.object(ElementHandle, "click", lost_response):
            with self.assertRaisesRegex(password_check.Halt, "^password_ui_stopped$"):
                password_check.submit_once(page, "fixture", notes.append)
        self.assertEqual(page.evaluate("events"), ["choose", "input", "click", "submit"])
        self.assertEqual(notes[-1], "password_submit_reserved")


if __name__ == "__main__":
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(__file__).resolve().parents[1]/"v2"/"browser")
    unittest.main(verbosity=2)
