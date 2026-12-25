"""Read-only session verification. No messaging, unattended login or retries."""
from pathlib import Path
import sys

from store import Stop, require


SITE = "https://v3-test.invalid/"


class Demo:
    """Use a real browser with synthetic state and no network access."""
    def __init__(self, browser, expire=False):
        self.browser, self.expire = browser, expire

    def page(self, ctx):
        ctx.route("**/*", lambda r: r.fulfill(content_type="text/html", body="<title>Fixture</title>")
                  if r.request.url == SITE else r.abort())
        page = ctx.new_page()
        page.goto(SITE, timeout=10000)
        return page

    def build(self, current):
        ctx = self.browser.new_context(offline=True, service_workers="block",
                                       storage_state=current["state"] if current else None)
        try:
            page = self.page(ctx)
            if current is None:
                page.evaluate("document.cookie='fixture=demo; Secure; Path=/; SameSite=Strict'")
            require(page.evaluate("document.cookie === 'fixture=demo'"), "invalid_fixture")
            last = page.evaluate("Number(localStorage.getItem('visits'))")
            require(last == (current["visits"] if current else 0), "visits_mismatch")
            page.evaluate("n => localStorage.setItem('visits', String(n))", last + 1)
            if self.expire:
                ctx.clear_cookies()
            return {"state": ctx.storage_state(), "visits": last + 1}
        finally:
            ctx.close()

    def validate(self, candidate):
        ctx = self.browser.new_context(offline=True, service_workers="block",
                                       storage_state=candidate["state"])
        try:
            page = self.page(ctx)
            valid = page.evaluate("""n => document.cookie === 'fixture=demo' &&
                localStorage.getItem('visits') === String(n)""", candidate["visits"])
            require(not (self.expire and valid), "fixture_still_valid")
            return valid
        finally:
            ctx.close()


def demo_run(vault, browser, mode):
    expire = mode == "demo-expired"
    task = Demo(browser, expire)
    if mode == "demo-read":
        previous = vault.gist.read()
        require(previous.text is not None, "not_initialized")
        generation, fixture = vault.open(previous.text)
        require(task.validate(fixture), "validation_failed")
        return "read_verified", generation
    require(mode in {"demo-init", "demo-next", "demo-expired"}, "bad_mode")
    previous = vault.gist.read() if expire else None
    try:
        generation = vault.update(task.build, task.validate, initialize=mode == "demo-init")
    except Stop as error:
        if not expire or str(error) != "validation_failed":
            raise
        require(vault.gist.read() == previous, "revision_changed")
        return "expired_unchanged", vault.open(previous.text)[0]
    require(not expire, "unexpected_update")
    return "verified", generation


class Session:
    """Explicit owner-only mode for the V2 site-scoped state and pinned-name check."""
    def __init__(self, browser, seed=None):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v2"))
        import session_check
        self.check, self.browser, self.seed = session_check, browser, seed

    def inspect(self, payload, *, refresh):
        state = payload["state"]
        require(set(state) == {"cookies", "origins"} and not state["origins"] and state["cookies"]
                and all(c["domain"] in self.check.DOMAINS for c in state["cookies"]), "unexpected_scope")
        ctx = self.browser.new_context(storage_state=state, locale="zh-CN",
                                       accept_downloads=False, service_workers="block")
        try:
            page = ctx.new_page()
            result, name = self.check.observe_chat(page)
            require(result == "unique", "login_or_pin_unconfirmed")
            require(self.check.verify_match(name, bytes.fromhex(payload["key"]), payload["expected"]),
                    "pin_mismatch")
            if not refresh:
                return True
            cookies = [item for item in ctx.storage_state()["cookies"]
                       if item["domain"] in self.check.DOMAINS]
            require(cookies, "empty_state")
            return {**payload, "state": {"cookies": cookies, "origins": []}}
        finally:
            ctx.close()

    def build(self, current):
        if current is None:
            require(self.seed, "missing_initial_state")
            state, key, expected = self.check.unpack(self.seed)
            current = {"state": state, "key": key.hex(), "expected": expected}
        return self.inspect(current, refresh=True)

    def validate(self, candidate):
        return self.inspect(candidate, refresh=False)
