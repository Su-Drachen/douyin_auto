"""Owner-dispatched, single-writer Playwright checks."""
import base64
import os
import sys

from playwright.sync_api import sync_playwright

from checks import Session, demo_run
from store import DEMO, SESSION, REPO, Gist, Vault, Stop, require


def main():
    token = os.environ.pop("V3_GIST_TOKEN", "")
    gist_id = os.environ.pop("V3_GIST_ID", "")
    key = os.environ.pop("V3_KEY", "")
    seed = os.environ.pop("V3_INITIAL_STATE", "")
    mode = os.environ["V3_MODE"]
    require(mode in {"demo-read", "demo-init", "demo-next", "demo-expired", "session-init", "session-check"},
            "bad_mode")
    require(os.environ.get("GITHUB_REPOSITORY") == REPO and
            os.environ.get("GITHUB_ACTOR") == REPO.split("/")[0] and
            os.environ.get("GITHUB_REF") == "refs/heads/main" and
            os.environ.get("GITHUB_EVENT_NAME") == "workflow_dispatch" and
            os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted", "wrong_environment")
    require(gist_id and key, "missing_configuration")
    read_only = mode in {"demo-read", "demo-expired"}
    require(token or read_only, "missing_gist_token")
    live = mode.startswith("session-")
    gist = Gist(gist_id, SESSION if live else DEMO, cli=None if read_only else "gh", token=token)
    vault = Vault(gist, base64.b64decode(key.strip(), validate=True))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not live, chromium_sandbox=True,
                                     executable_path=pw.chromium.executable_path)
        try:
            if live:
                task = Session(browser, seed)
                generation = vault.update(task.build, task.validate, initialize=mode == "session-init")
                result = "session_verified"
            else:
                result, generation = demo_run(vault, browser, mode)
        finally:
            browser.close()
    print(f"V3_RESULT={result} GENERATION={generation}")


if __name__ == "__main__":
    try:
        main()
    except Stop as error:
        sys.exit("V3_RESULT=" + str(error))
    except Exception as error:
        sys.exit("V3_RESULT=stopped " + type(error).__name__)
