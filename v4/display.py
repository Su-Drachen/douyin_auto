"""Owner's single-job, temporary Chromium display and restart check."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

from playwright.sync_api import Error, sync_playwright

from frame import SIZE, public_key, seal_frame

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v2"))
import verify
import session_check
from probe_login import probe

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


def inspect(page, *, first):
    deadline = time.monotonic() + (210 if first else 60)
    last, since = None, 0
    while time.monotonic() < deadline:
        guard(len(page.context.pages) == 1 and not page.is_closed(), "unexpected_tab")
        guard(verify.is_chat(page.url), "unexpected_page")
        state = verify.observe(page.context)[0]
        if state != last:
            last, since = state, time.monotonic()
        elapsed = time.monotonic() - since
        guard(state != "challenge", "verification_required")
        if not first and state == "login" and elapsed > 12:
            raise Stop("login_required_after_restart")
        if state == "ready" and elapsed >= 5:
            status, name = session_check.inspect_pin(page)
            guard(status == "unique", status)
            guard(verify.observe(page.context)[0] == "ready", "state_changed")
            return name
        page.wait_for_timeout(400)
    raise Stop("login_timeout" if first else "restart_unconfirmed")


def phase(pw, profile, emit):
    ctx = pw.chromium.launch_persistent_context(
        str(profile), headless=False, chromium_sandbox=True, viewport=dict(zip(("width","height"),SIZE)),
        device_scale_factor=1, locale="zh-CN", accept_downloads=False, timeout=45000)
    pid = None
    try:
        pid = verify.browser_pid(ctx)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.set_default_timeout(4000)
        if emit is not None:
            screen(page, emit)
        else:
            response = page.goto(verify.CHAT, wait_until="commit", timeout=45000)
            guard(response is not None and response.status < 400, "restart_http_error")
        return pid, inspect(page, first=emit is not None)
    finally:
        if pid is None:
            ctx.close()
        else:
            verify.close_and_wait(ctx, pid)


def run(folder):
    gate(os.environ)
    viewer = os.environ.pop("VIEWER")
    def publish(image):
        sealed = seal_frame(viewer, image, os.environ["GITHUB_RUN_ID"], os.environ["GITHUB_SHA"])
        write_file(folder, "screen.enc", sealed)

    with TemporaryDirectory(prefix="browser-", dir=folder) as tmp, sync_playwright() as pw:
        profile = Path(tmp)
        guard(not any(profile.iterdir()), "not_fresh")
        first, name = phase(pw, profile, publish)
        write_file(folder, "first.ok", b"unique")
        second, again = phase(pw, profile, None)
        guard(first != second, "same_process")
        guard(again == name, "pin_changed")
    return "restart_pin_match"


if __name__ == "__main__":
    root = Path(os.environ["RUNNER_TEMP"]) / "v4-display"
    try:
        outcome = run(root)
    except Stop as exc:
        outcome = str(exc)
    except Error:
        outcome = "browser_error"
    except Exception as exc:
        outcome = "stopped_" + type(exc).__name__
    write_file(root, "result.txt", outcome.encode("ascii"))
