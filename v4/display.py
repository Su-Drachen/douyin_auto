"""Owner's single-job, temporary Chromium display and restart check."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

from playwright.sync_api import Error, sync_playwright

from frame import public_key, seal_frame

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v2"))
import verify
import session_check
from probe_login import probe
import diagnosis
import gist_profile as profile_store
import password_check
import redact

REPO = "Su-Drachen/douyin_auto"
OWNER = REPO.split("/")[0]


class Stop(Exception):
    pass


def guard(condition, code):
    if not condition:
        raise Stop(code)


def gate(env):
    required = {
        "GITHUB_REPOSITORY": REPO, "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main", "GITHUB_ACTOR": OWNER,
        "GITHUB_TRIGGERING_ACTOR": OWNER, "GITHUB_RUN_ATTEMPT": "1",
        "RUNNER_ENVIRONMENT": "github-hosted", "RUNNER_OS": "Windows",
        "GITHUB_WORKFLOW_REF": REPO + "/.github/workflows/v4-display.yml@refs/heads/main",
    }
    guard(all(env.get(k) == v for k, v in required.items()), "wrong_environment")
    public_key(env["VIEWER"])


def write_file(folder, name, data):
    temporary = folder / (name + ".tmp")
    with temporary.open("xb") as stream:
        stream.write(data)
    temporary.replace(folder / name)


def blank_login(page):
    if len(page.context.pages) != 1 or not verify.is_chat(page.url):
        return False
    flags = page.evaluate(verify.PROBE)
    if flags["challenge"] or flags["search"] or flags["rows"]:
        return False
    return page.evaluate("""() => {
        const visible = el => {
            const box = el.getBoundingClientRect();
            return box.width > 0 && box.height > 0 && box.top >= 0 &&
                   box.bottom <= innerHeight && box.left >= 0 && box.right <= innerWidth &&
                   getComputedStyle(el).visibility !== 'hidden';
        };
        if (document.querySelector('.conversationConversationItemwrapper, [data-slate-editor]')) return false;
        if ([...document.querySelectorAll('input[type=password], input[type=tel], input[placeholder*="手机号"]')]
            .some(el => el.value.length)) return false;
        const caption = [...document.querySelectorAll('div,span,h2,h3,h4,p')]
            .some(el => visible(el) && el.innerText.trim() === '扫码登录');
        return caption && [...document.querySelectorAll('img,canvas,svg')].some(el => {
            const box = el.getBoundingClientRect();
            return visible(el) && box.width >= 100 && Math.abs(box.width-box.height)<8 &&
                   (el.tagName !== 'IMG' || el.complete && el.naturalWidth > 0);
        });
    }""")


def screen(page, emit):
    code, state, _ = probe(page)
    guard(200 <= code < 400 and state == "login", "no_login_or_verification")
    for _ in range(24):
        if blank_login(page):
            page.wait_for_timeout(500)
            if blank_login(page):
                image = page.screenshot(type="png", scale="css", timeout=6500)
                guard(blank_login(page), "screen_changed")
                emit(image)
                return
        page.wait_for_timeout(500)
    raise Stop("login_not_visible")


class Report:
    def __init__(self, folder, viewer):
        self.folder = folder
        self.viewer = viewer
        self.lines = []

    def note(self, line):
        if not self.lines or line != self.lines[-1]:
            self.lines.append(line)
            if len(self.lines) > 60:
                del self.lines[20]

    def publish(self, png, purpose="login"):
        data = seal_frame(self.viewer, png, os.environ["GITHUB_RUN_ID"],
                          os.environ["GITHUB_SHA"], purpose=purpose)
        write_file(self.folder, "screen.enc" if purpose == "login" else "diagnostic.enc", data)

    def observe(self, page, stage):
        guard(len(page.context.pages) == 1 and not page.is_closed(), "unexpected_tab")
        guard(diagnosis.official(page.url), "unexpected_page")
        state = diagnosis.observe(page)
        self.note(diagnosis.summary(stage, state))
        return diagnosis.status(state)

    def after_scan(self, page, *, require_ack=False):
        # Only the local confirmation can enable the optional verification step.
        # Page changes can trigger a read-only diagnostic but never a password.
        start = time.monotonic()
        stable, changed = None, start
        reason = "deadline"
        while time.monotonic() - start < 200:
            try:
                current = self.observe(page, "waiting")
            except Error:
                page.wait_for_timeout(400)
                continue
            if current != stable:
                stable, changed = current, time.monotonic()
            if (self.folder / "ack").exists():
                reason = "owner"
                break
            if not require_ack and current in ("list_ready", "verification_required") and time.monotonic()-changed >= 3:
                reason = "page"
                break
            page.wait_for_timeout(500)
        self.note("capture_" + reason)
        page.wait_for_timeout(3200 if reason == "owner" else 600)
        for _ in range(3):
            try:
                observed = self.observe(page, "snapshot")
                try:
                    masked = redact.capture(page)
                except (Error, RuntimeError):
                    self.note("masked_capture_blocked")
                    page.wait_for_timeout(500)
                    continue
                guard(diagnosis.official(page.url), "unexpected_page")
                self.publish(masked, "diagnostic")
                return reason, observed
            except Error:
                page.wait_for_timeout(650)
        # Never publish an unmasked fallback. The read-only checks are independent.
        self.note("masked_capture_unavailable")
        return reason, self.observe(page, "no_image")


def open_chat(page):
    response = page.goto(verify.CHAT, wait_until="commit", timeout=45000)
    guard(response is not None and response.status < 400, "chat_http_error")


def confirm_scan(page, report, password, *, save_profile=False):
    must_ack = password is not None or save_profile
    reason, state = report.after_scan(page, require_ack=must_ack)
    if must_ack:
        guard(reason == "owner", "owner_confirmation_missing")
    if password is not None:
        # The phone confirmation can reach the browser after the viewer signal.
        end = time.monotonic() + 15
        while state in ("login_panel", "phone_confirmation_pending", "no_list_detected") and time.monotonic() < end:
            page.wait_for_timeout(500)
            state = report.observe(page, "after_scan")
        if state == "verification_required":
            password_check.submit_once(page, password, report.note)
            password_check.check_outcome(page, report.observe)
            return
        guard(state == "list_ready", "unconfirmed_" + state)
        report.note("password_not_needed")
    guard(state != "verification_required", "initial_verification_required")
    guard(reason != "deadline" or state == "list_ready", "unconfirmed_" + state)


def inspect(page, report, *, first, allow_reopen=True, restored=False):
    stage = "restore" if restored else ("initial" if first else "restart")
    deadline = time.monotonic() + 60
    last = None
    since = time.monotonic()
    while time.monotonic() < deadline:
        try:
            state = report.observe(page, stage)
        except Error:
            page.wait_for_timeout(450)
            continue
        if state != last:
            last, since = state, time.monotonic()
        elapsed = time.monotonic() - since
        guard(state != "verification_required", stage + "_verification_required")
        if state == "list_ready" and elapsed >= 5:
            result, name = session_check.inspect_pin(page)
            report.note(stage + "_pin_" + result)
            guard(result == "unique", stage + "_" + result)
            guard(report.observe(page, stage + "_final") == "list_ready", "state_changed")
            return name
        if elapsed > 14:
            # A one-time read-only navigation can distinguish a stale login panel
            # from a session that really cannot load the chat page.
            if allow_reopen and stage == "initial" and state in ("outside_chat", "login_panel", "no_list_detected",
                                                 "search_without_rows"):
                stage, last = "recheck", None
                report.note("reopen_chat_once")
                open_chat(page)
                continue
            if state == "login_panel" and not first:
                raise Stop("login_required_after_restore" if restored else "login_required_after_restart")
            raise Stop(stage + "_" + state)
        page.wait_for_timeout(400)
    raise Stop(stage + "_unstable")


def phase(pw, profile, report, *, first, password=None, capture=None):
    guard(first or password is None, "unexpected_restart_secret")
    ctx = pw.chromium.launch_persistent_context(
        str(profile), headless=False, chromium_sandbox=True, **profile_store.SETTINGS,
        accept_downloads=False, timeout=45000)
    pid = None
    try:
        pid = verify.browser_pid(ctx)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.set_default_timeout(4000)
        if first:
            screen(page, report.publish)
            confirm_scan(page, report, password, save_profile=os.getenv("V4_SAVE_PROFILE") == "true")
        else:
            open_chat(page)
        name = inspect(page, report, first=first, allow_reopen=password is None)
        if capture is not None:
            guard(not first, "unexpected_capture")
            capture(ctx, name)
            guard(report.observe(page, "save") == "list_ready", "state_changed")
        return pid, name
    finally:
        if pid is None:
            ctx.close()
        else:
            verify.close_and_wait(ctx, pid)


def run(folder):
    gate(os.environ)
    report = Report(folder, os.environ.pop("VIEWER"))
    try:
        # Prevent the Playwright driver and both browser processes inheriting the secret.
        password = password_check.take_secret(os.environ)
        save = os.environ.get("V4_SAVE_PROFILE", "false")
        guard(save in ("true", "false"), "invalid_mode")
        capture = None
        if save == "true":
            profile_store.check_job(os.environ, "v4-display")
            vault = profile_store.take_vault(os.environ, os.environ["GITHUB_RUN_ID"])
            def capture(ctx, detected):
                guard(detected == name, "pin_changed")
                data = profile_store.make_snapshot(ctx, detected, os.environ)
                ciphertext = vault.seal(1, data)
                guard(vault.open(ciphertext) == (1, data), "codec_failed")
                write_file(folder, "profile.enc", ciphertext.encode("ascii"))
                report.note("site_profile_encrypted")
        with TemporaryDirectory(prefix="browser-", dir=folder) as tmp, sync_playwright() as pw:
            profile = Path(tmp)
            guard(not any(profile.iterdir()), "not_fresh")
            first, name = phase(pw, profile, report, first=True, password=password)
            del password
            write_file(folder, "first.ok", b"unique")
            report.note("first_closed")
            options = {"capture": capture} if capture else {}
            second, again = phase(pw, profile, report, first=False, **options)
            guard(first != second, "same_process")
            guard(again == name, "pin_changed")
            report.note("second_closed")
    finally:
        write_file(folder, "signals.txt", "\n".join(report.lines).encode("ascii"))
    return "restart_pin_match"


if __name__ == "__main__":
    root = Path(os.environ["RUNNER_TEMP"]) / "v4-display"
    try:
        outcome = run(root)
    except (Stop, password_check.Halt, profile_store.Stop) as exc:
        outcome = str(exc)
    except Error:
        outcome = "browser_error"
    except Exception:
        outcome = "worker_stopped"
    write_file(root, "result.txt", outcome.encode("ascii"))
    sys.exit(0 if outcome == "restart_pin_match" else 1)
