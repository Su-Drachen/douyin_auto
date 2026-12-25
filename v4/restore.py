"""Only restore a successful source run. No login UI, password, screenshot or write path."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import Error, sync_playwright

import display
import gist_profile as profiles


def check(env):
    profiles.check_job(env, "v4-restore")
    profiles.require(not any(env.get(k) for k in ("V4_LOGIN_PASSWORD", "V3_GIST_TOKEN",
                     "GH_TOKEN", "GITHUB_TOKEN", "V3_INITIAL_STATE", "VIEWER")), "unexpected_secret")
    source = env["V4_SOURCE_RUN"]
    profiles.require(source != env["GITHUB_RUN_ID"], "bad_source")
    vault = profiles.take_vault(env, source)
    item = vault.gist.read()
    data = profiles.unpack(vault, item.text, source, env, restoring=True)
    del item, vault
    print("V4_STAGE=gist_decrypted_different_runner")
    with TemporaryDirectory(prefix="v4-restore-", dir=env["RUNNER_TEMP"]) as tmp, sync_playwright() as pw:
        report = display.Report(Path(tmp), None)
        ctx = pw.chromium.launch_persistent_context(tmp, headless=False, chromium_sandbox=True,
            accept_downloads=False, timeout=45000, **profiles.SETTINGS)
        pid = None
        try:
            pid = display.verify.browser_pid(ctx)
            profiles.require(not ctx.cookies(), "not_fresh")
            ctx.set_storage_state(data.pop("state"))
            print("V4_STAGE=profile_loaded")
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            page.set_default_timeout(4000)
            display.open_chat(page)
            name = display.inspect(page, report, first=False, allow_reopen=False, restored=True)
            profiles.require(profiles.matches(data, name), "restore_pin_changed")
        finally:
            for status in report.lines:
                print("V4_UI=" + status)
            if pid is None:
                ctx.close()
            else:
                display.verify.close_and_wait(ctx, pid)


if __name__ == "__main__":
    try:
        check(os.environ)
    except (profiles.Stop, display.Stop) as exc:
        sys.exit("V4_RESULT=" + str(exc))
    except Error:
        sys.exit("V4_RESULT=restore_browser_error")
    except Exception:
        sys.exit("V4_RESULT=restore_stopped")
    print("V4_RESULT=restored_pin_match")
