"""Owner-dispatched one-shot. Only fixed stage markers go into the log."""
import base64
import contextlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

from playwright.sync_api import sync_playwright
from store import REPO, SESSION, Gist, Vault, Stop, require

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v2"))
import session_check as sc
import verify
from desktop import Desktop, enable_dpi
from send import Attempt, Chat, BUBBLE, validate_message
from windows_input import find_window


def mark(code):
    print("TX_STAGE=" + code, file=sys.__stdout__, flush=True)


def authorized(env, sha):
    fixed = {
        "GITHUB_REPOSITORY": REPO, "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main", "GITHUB_ACTOR": REPO.split("/")[0],
        "GITHUB_TRIGGERING_ACTOR": REPO.split("/")[0], "GITHUB_SHA": sha,
        "GITHUB_RUN_NUMBER": "1", "GITHUB_RUN_ATTEMPT": "1",
        "RUNNER_ENVIRONMENT": "github-hosted",
        "GITHUB_WORKFLOW_REF": REPO + "/.github/workflows/v3-once-a865.yml@refs/heads/main",
    }
    return len(sha) == 40 and all(env.get(k) == v for k, v in fixed.items())


def require_ready(ctx):
    state = verify.observe(ctx)[0]
    if state in ("login", "challenge"):
        raise Stop("page_" + state)
    require(state == "ready", "page_not_ready")


def window(page):
    pid = verify.browser_pid(page.context)
    prefix = f"V3-{pid}-"
    page.bring_to_front()
    page.evaluate("p => document.title = p + document.title", prefix)
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        if page.title().startswith(prefix) and find_window(prefix, ("chrome.exe",), pid=pid):
            return Desktop(page, pid, verify.is_chat, window_title=prefix)
        page.wait_for_timeout(200)
    raise Stop("no_window")


class One(Attempt):
    def reserve(self, before):
        super().reserve(before)
        mark("reserved")


def match(page, payload, *, reload=False):
    if reload:
        response = page.reload(wait_until="commit", timeout=45000)
        mark("refresh_committed")
        require(response is not None and response.status < 400, "refresh_http_error")
        status = verify.wait_for_page(page.context, False)
        require(status == "ready", "refresh_" + status)
        status, name = sc.inspect_pin(page)
    else:
        status, name = sc.observe_chat(page)
    require(status == "unique", status)
    require(sc.verify_match(name, bytes.fromhex(payload["key"]), payload["expected"]), "pin_mismatch")
    return name


def context(browser, state):
    require(not state["origins"] and state["cookies"] and
            all(c["domain"] in sc.DOMAINS for c in state["cookies"]), "unexpected_scope")
    return browser.new_context(storage_state=state, no_viewport=True, locale="zh-CN",
                               accept_downloads=False, service_workers="block")


def evidence(chat, message, before):
    chat.check_chat()
    item = chat.snapshot(message)
    if item["pending"]:
        return "pending_or_failed"
    if item["count"] == before["count"]:
        return "no_increase"
    if item["count"] != before["count"] + 1 or not item["last"] or chat.draft() != "":
        return "ambiguous"
    failed = chat.page.locator(BUBBLE).evaluate_all("""els => {
        const last = els.filter(e => e.getClientRects().length).at(-1);
        const area = last?.closest('.MessageItemTextisFromMe')?.parentElement?.parentElement;
        return !area || !!area.querySelector('[class*="error" i],[title*="发送失败"],[aria-label*="发送失败"]');
    }""")
    return "pending_or_failed" if failed else "plus_one"


def read_conversation(page, name, message, before):
    # This view has no methods for editing text or clicking the send button.
    view = Chat.from_pinned(sc.ReadOnlyView(page), expected=name)
    view.check_pin()
    view.pin.click(timeout=6000)
    view.editor.wait_for(state="visible", timeout=10000)
    page.wait_for_timeout(2600)
    require_ready(page.context)
    first = evidence(view, message, before)
    page.wait_for_timeout(2400)
    require_ready(page.context)
    second = evidence(view, message, before)
    return first if first == second else "unstable"


def exercise(browser, payload, message, attempt):
    with context(browser, payload["state"]) as ctx:
        page = ctx.new_page()
        name = match(page, payload)
        mark("login_pin_match")
        chat = Chat.from_pinned(window(page), expected=name)
        chat.select()
        mark("header_match")
        page.wait_for_timeout(2600)
        before = chat.baseline(message)
        require_ready(ctx)
        mark("stable_before")
        chat.send_once(message, before, attempt)
        mark("clicked_once")
        page.wait_for_timeout(8000)
        try:
            require_ready(ctx)
            mark("initial_" + evidence(chat, message, before))
        except Stop as exc:
            if str(exc) in ("page_challenge", "page_login"):
                raise
            mark("initial_unavailable")
        except Exception:
            mark("initial_unavailable")
        mark("refresh_start")
        refreshed = match(page, payload, reload=True)
        require(refreshed == name, "pin_changed")
        mark("refresh_pin_match")
        after = read_conversation(page, name, message, before)
        mark("refresh_" + after)
        scoped = [c for c in ctx.cookies() if c["domain"] in sc.DOMAINS]
        candidate = {**payload, "state": {"cookies": scoped, "origins": []}}
    mark("fresh_start")
    with context(browser, candidate["state"]) as fresh:
        page = fresh.new_page()
        require(match(page, candidate) == name, "pin_changed")
        mark("fresh_pin_match")
        independent = read_conversation(page, name, message, before)
        mark("fresh_" + independent)
        require_ready(fresh)
    return candidate, after == independent == "plus_one"


def run():
    once = json.loads(base64.b64decode(os.environ.pop("V3_ONCE").strip(), validate=True))
    require(authorized(os.environ, once["sha"]), "not_authorized")
    message = once["message"]
    validate_message(message)
    token = os.environ.pop("V3_GIST_TOKEN")
    require(token, "no_token")
    gist = Gist(os.environ.pop("V3_GIST_ID"), SESSION, token=token)
    vault = Vault(gist, base64.b64decode(os.environ.pop("V3_KEY").strip(), validate=True))
    original = gist.read()
    require(original.version == once["revision"] and original.text, "wrong_revision")
    generation, payload = vault.open(original.text)
    require(generation == 2, "wrong_generation")
    mark("restored_two")
    enable_dpi()
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        browser = pw.chromium.launch(headless=False, chromium_sandbox=True, args=["--start-maximized"])
        try:
            candidate, confirmed = exercise(browser, payload, message, One(tmp, "a865"))
        finally:
            browser.close()
    mark("web_confirmed" if confirmed else "web_unconfirmed")
    if confirmed:
        # Only publish after the fresh, cookie-only context has verified the candidate.
        encrypted = vault.seal(generation + 1, candidate)
        require(vault.open(encrypted) == (generation + 1, candidate), "invalid_snapshot")
        written = gist.write(original, encrypted)
        require(vault.open(written.text) == (generation + 1, candidate), "readback_failed")
        mark("saved_three")
    return confirmed


if __name__ == "__main__":
    ok = False
    try:
        with open(os.devnull, "w") as sink, contextlib.redirect_stdout(sink):
            ok = run()
    except Stop as exc:
        mark("stop_" + str(exc))
    except Exception as exc:
        mark("stop_" + type(exc).__name__)
    sys.exit(0 if ok else 1)
