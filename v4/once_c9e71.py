"""Temporary manual run. No session writes, no login flow, no second send."""
import base64
from contextlib import redirect_stdout, redirect_stderr
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright
import display
import gist_profile as gp
import diagnosis
import verify
from send import Attempt, BUBBLE, Chat, EDITOR, HEADER, PIN, ROW, SEND, validate_message
from session_check import ReadOnlyView


def mark(stage):
    print("V4_STAGE=" + stage, file=sys.__stdout__, flush=True)


def ready(page):
    gp.require(len(page.context.pages) == 1 and verify.is_chat(page.url)
               and diagnosis.status(diagnosis.observe(page)) == "list_ready", "page_not_ready")


class SingleClick:
    def __init__(self, page):
        self.page = page
        self.index = 0

    def guard(self):
        ready(self.page)
        gp.require(self.page.evaluate("document.hasFocus() && !document.hidden"), "lost_focus")

    def click(self, element, validate, before_click=None):
        expected = (ROW + "." + PIN, EDITOR, SEND)
        gp.require(self.index < 3 and (before_click is not None) == (self.index == 2), "order_changed")
        selector = expected[self.index]
        self.guard()
        target = element.element_handle(timeout=3000)
        gp.require(target and target.is_visible() and target.is_enabled(), "not_enabled")
        box = target.bounding_box()
        gp.require(box and box["width"] > 2 and box["height"] > 2, "target_unavailable")
        x, y = box["x"] + box["width"]/2, box["y"] + box["height"]/2
        self.page.mouse.move(x, y)
        self.page.wait_for_timeout(160)
        validate()
        self.guard()
        gp.require(target.evaluate("""(el,[s,x,y])=>{
            const nodes=document.querySelectorAll(s);
            return nodes.length===1 && nodes[0]===el && el.matches(':hover') &&
                !el.closest('[disabled],[aria-disabled=true]') &&
                el.contains(document.elementFromPoint(x,y));
        }""", [selector, x, y]), "hit_test_failed")
        self.index += 1
        if before_click:
            before_click()
        self.page.mouse.click(x, y, click_count=1)

    def type_text(self, editor, message):
        self.guard()
        gp.require(self.index == 2 and editor.evaluate("el=>el===document.activeElement && el.isContentEditable"),
                   "editor_not_focused")
        self.page.keyboard.insert_text(message)


class Receipt(Chat):
    def snapshot(self, text):
        # Only return counters, status flags and an optional ID. Never return chat text.
        return self.page.locator(BUBBLE).evaluate_all(r"""(els, text) => {
            const shown = e => e.getClientRects().length && getComputedStyle(e).visibility==='visible';
            const items = els.filter(shown);
            const matches = e => {
                const clone=e.cloneNode(true);
                for(const img of clone.querySelectorAll('img[alt]')) img.replaceWith(img.alt);
                return clone.textContent.replace(/[\u200b\ufeff]/g,'') === text;
            };
            const last=items.at(-1);
            const area=last?.closest('.MessageItemTextisFromMe')?.parentElement?.parentElement;
            const failed=area && Array.from(area.querySelectorAll(
                '[class*="fail" i],[class*="error" i],[class*="sending" i],[class*="loading" i],'+
                '[title*="发送失败"],[aria-label*="发送失败"],[title*="重试"]')).some(shown);
            const id=e=>e.closest('[data-message-id]')?.getAttribute('data-message-id') || '';
            return {count:items.filter(matches).length, last:!!last && matches(last),
                    pending:!!failed, loaded:!!area,
                    ids:items.filter(matches).map(id).filter(Boolean), tail:last?id(last):''};
        }""", text)


class Reservation(Attempt):
    def reserve(self, before):
        super().reserve(before)
        mark("click_reserved")


def evidence(chat, message, before):
    ready(chat.page)
    chat.check_chat()
    item = chat.snapshot(message)
    if item["pending"]:
        return "pending_or_failed", ""
    if not item["loaded"] or chat.draft() != "":
        return "incomplete", ""
    if item["count"] == before["count"]:
        return "no_increase", ""
    if item["count"] != before["count"] + 1 or not item["last"] or item["tail"] in before["ids"]:
        return "ambiguous", ""
    return "plus_one", item["tail"]


def inspect_view(page, data, report, *, reload=False):
    if reload:
        response = page.reload(wait_until="commit", timeout=45000)
        gp.require(response is not None and response.status < 400, "reload_failed")
        mark("refresh_committed")
    else:
        display.open_chat(page)
    name = display.inspect(page, report, first=False, allow_reopen=False, restored=True)
    gp.require(gp.matches(data, name), "pin_changed")
    return name


def read_result(page, name, message, before, stage):
    reader = Receipt.from_pinned(ReadOnlyView(page), expected=name)
    reader.check_pin()
    reader.pin.click(timeout=4500)
    page.locator(HEADER).wait_for(state="visible", timeout=8000)
    reader.editor.wait_for(state="visible", timeout=8000)
    page.wait_for_timeout(3200)
    first = evidence(reader, message, before)
    page.wait_for_timeout(2600)
    second = evidence(reader, message, before)
    result = first if first == second else ("unstable", "")
    mark(stage + "_" + result[0])
    return result


def execute(ctx, data, message, attempt, report):
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.set_default_timeout(4000)
    page.bring_to_front()
    name = inspect_view(page, data, report)
    mark("login_pin_match")
    chat = Receipt.from_pinned(SingleClick(page), expected=name)
    chat.select()
    mark("header_match")
    page.wait_for_timeout(3400)
    before = chat.baseline(message)
    gp.require(before["loaded"], "no_history_baseline")
    mark("stable_before")
    try:
        chat.send_once(message, before, attempt)
        mark("clicked_once")
    except Exception:
        if not attempt.path.exists():
            raise
        mark("click_status_uncertain")
    # No code path after reservation can invoke the sender again.
    page.wait_for_timeout(8500)
    try:
        initial = evidence(chat, message, before)
        mark("initial_" + initial[0])
    except Exception:
        mark("initial_unavailable")
    gp.require(len(ctx.pages) == 1 and verify.is_chat(page.url), "page_changed")
    mark("refresh_start")
    gp.require(inspect_view(page, data, report, reload=True) == name, "pin_changed")
    mark("refresh_pin_match")
    after = read_result(page, name, message, before, "refresh")
    # A separate in-memory context has no previous message cache or editing path.
    state = gp.scoped(ctx.storage_state(indexed_db=False))
    with ctx.browser.new_context(storage_state=state, accept_downloads=False,
                                 service_workers="block", **gp.SETTINGS) as fresh:
        other = fresh.new_page()
        other.set_default_timeout(4000)
        mark("independent_read")
        gp.require(inspect_view(other, data, report) == name, "pin_changed")
        mark("independent_pin_match")
        independent = read_result(other, name, message, before, "independent")
    return (after[0] == independent[0] == "plus_one" and
            (not after[1] or not independent[1] or after[1] == independent[1]))


def run(env):
    gp.check_job(env, "v4-once-c9e71")
    gp.require(env.get("GITHUB_RUN_NUMBER") == "1" and
               not any(env.get(k) for k in ("GH_TOKEN","GITHUB_TOKEN","V3_GIST_TOKEN","V4_LOGIN_PASSWORD")),
               "unauthorized")
    ticket = json.loads(base64.b64decode(env.pop("V4_ONCE_C9E71").strip(), validate=True))
    source = env["V4_SOURCE_RUN"]
    gp.require(ticket["sha"] == env["GITHUB_SHA"] and ticket["source"] == source
               and ticket["writer"] == env["V4_SOURCE_SHA"], "ticket_mismatch")
    validate_message(ticket["text"])
    vault = gp.take_vault(env, source)
    data = gp.unpack(vault, vault.gist.read().text, source, env, restoring=True)
    del vault
    mark("decrypted")
    with TemporaryDirectory(dir=env["RUNNER_TEMP"]) as tmp, sync_playwright() as pw:
        report = display.Report(Path(tmp), None)
        attempt = Reservation(tmp, "c9e71")
        ctx = pw.chromium.launch_persistent_context(str(Path(tmp)/"browser"), headless=False,
            chromium_sandbox=True, accept_downloads=False, timeout=45000, **gp.SETTINGS)
        try:
            gp.require(not ctx.cookies(), "not_fresh")
            ctx.set_storage_state(data.pop("state"))
            mark("restored")
            return execute(ctx, data, ticket["text"], attempt, report)
        finally:
            for line in report.lines:
                print("V4_UI=" + line, file=sys.__stdout__, flush=True)
            ctx.close()


if __name__ == "__main__":
    passed = False
    with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
        try:
            passed = run(os.environ)
            mark("web_confirmed" if passed else "web_unconfirmed")
        except (display.Stop, gp.Stop) as exc:
            mark("stop_" + str(exc))
        except Exception as exc:
            mark("stop_" + type(exc).__name__)
    sys.exit(0 if passed else 1)
