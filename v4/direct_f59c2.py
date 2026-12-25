"""Owner-confirmed QR login, one click and one reload in the original tab."""
import base64
from contextlib import redirect_stdout, redirect_stderr
import json
import os
from pathlib import Path
from datetime import datetime, timezone
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright
import display
import password_check
import gist_profile as gp
import diagnosis
import verify
from send import Attempt, BUBBLE, Chat, EDITOR, HEADER, PIN, ROW, SEND, validate_message
from session_check import ReadOnlyView


class LiveAudit(display.Report):
    def note(self, line):
        super().note(line.replace("restart", "refresh"))


def mark(stage):
    audit.note(stage)
    if stage in ("clicked_once","refresh_committed"):
        audit.note(stage + "_utc_" + datetime.now(timezone.utc).strftime("%H%M%S"))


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
            const seen=new Set();
            const items = els.filter(e=>{
                if (!shown(e) || e.closest('[class*="quote" i],[class*="replyContent" i]')) return false;
                const own=e.closest('.MessageItemTextisFromMe');
                if(!own || seen.has(own)) return false;
                seen.add(own);
                return true;
            });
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
    delta = item["count"] - before["count"]
    if delta == 0:
        return "no_increase", ""
    if delta < 0:
        return "history_shift", ""
    if delta > 1:
        return "multiple_matches", ""
    if not item["last"]:
        return "tail_mismatch", ""
    if item["tail"] and item["tail"] in before["ids"]:
        return "old_tail", ""
    return "plus_one", item["tail"]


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


def execute(page, message, attempt, report):
    ctx = page.context
    name = display.inspect(page, report, first=True, allow_reopen=False)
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
    initial = ("unknown", "")
    try:
        initial = evidence(chat, message, before)
        mark("initial_" + initial[0])
    except Exception:
        mark("initial_unavailable")
    gp.require(len(ctx.pages) == 1 and verify.is_chat(page.url), "page_changed")
    mark("refresh_start")
    response = page.reload(wait_until="commit", timeout=45000)
    gp.require(response is not None and response.status < 400, "reload_failed")
    mark("refresh_committed")
    refreshed = display.inspect(page, report, first=False, allow_reopen=False)
    gp.require(refreshed == name, "pin_changed")
    mark("refresh_pin_match")
    after = read_result(page, name, message, before, "refresh")
    if initial[0] == "plus_one" and initial[1] and after[1] and initial[1] != after[1]:
        mark("message_id_changed")
        return False
    return after[0] == "plus_one"


def run(env, root):
    global audit
    gp.check_job(env, "v4-direct-f59c2")
    gp.require(env.get("GITHUB_RUN_NUMBER") == "1" and not any(env.get(k) for k in
               ("GH_TOKEN", "GITHUB_TOKEN", "V3_GIST_TOKEN", "V3_KEY", "V3_GIST_ID", "V3_INITIAL_STATE")),
               "unauthorized")
    ticket = json.loads(base64.b64decode(env.pop("V4_DIRECT_F59C2").strip(), validate=True))
    gp.require(ticket["sha"] == env["GITHUB_SHA"], "ticket_mismatch")
    validate_message(ticket["text"])
    password = password_check.take_secret(env)
    gp.require(password is not None, "missing_secret")
    viewer = env.pop("VIEWER")
    display.public_key(viewer)
    audit = LiveAudit(root, viewer)
    try:
        with TemporaryDirectory(dir=root) as tmp, sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(tmp, headless=False, chromium_sandbox=True,
                accept_downloads=False, timeout=45000, **gp.SETTINGS)
            try:
                gp.require(not ctx.cookies(), "not_fresh")
                pid = verify.browser_pid(ctx)
                page = ctx.pages[0] if ctx.pages else ctx.new_page()
                page.set_default_timeout(4000)
                page.bring_to_front()
                mark("new_browser")
                display.screen(page, audit.publish)
                display.confirm_scan(page, audit, password)
                del password
                gp.require(verify.browser_pid(ctx) == pid and ctx.pages == [page], "changed_browser")
                mark("same_tab_after_scan")
                ok = execute(page, ticket["text"], Reservation(root, "f59c2"), audit)
                gp.require(verify.browser_pid(ctx) == pid and ctx.pages == [page], "changed_browser")
                mark("same_tab_after_refresh")
                return "web_confirmed" if ok else "web_unconfirmed"
            finally:
                ctx.close()
    finally:
        display.write_file(root, "signals.txt", "\n".join(audit.lines).encode("ascii"))


if __name__ == "__main__":
    root = Path(os.environ["RUNNER_TEMP"]) / "v4-display"
    with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
        try:
            result = run(os.environ, root)
        except (display.Stop, gp.Stop, password_check.Halt) as exc:
            result = str(exc).replace("restart_", "refresh_").replace("_after_restart", "_after_refresh")
        except Exception as exc:
            result = "stopped_" + type(exc).__name__
    display.write_file(root, "result.txt", result.encode("ascii"))
    sys.exit(0 if result == "web_confirmed" else 1)
