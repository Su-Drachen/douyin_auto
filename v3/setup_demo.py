"""One-time provisioning. Run locally with an already-authorized GitHub CLI."""
import json
import os
from pathlib import Path
import sys

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from playwright.sync_api import sync_playwright

from checks import demo_run
from store import DEMO, ENVIRONMENT, REPO, Gist, Vault, Stop, b64, github, require


def main():
    cli = os.environ.get("V3_GH", "gh")
    gist_id = os.environ.pop("V3_GIST_ID", "")
    gist = Gist(gist_id, DEMO, cli=cli)
    common = ["--repo", REPO, "--env", ENVIRONMENT]
    user = github(cli, ["api", "user", "--jq", ".login"]).decode().strip()
    require(user == REPO.split("/")[0], "wrong_account")
    env_api = f"repos/{REPO}/environments/{ENVIRONMENT}/deployment-branch-policies"
    rules = json.loads(github(cli, ["api", env_api]))
    require(rules["total_count"] == 1 and rules["branch_policies"][0]["name"] == "main"
            and rules["branch_policies"][0]["type"] == "branch", "unexpected_policy")
    existing = json.loads(github(cli, ["secret", "list", *common, "--json", "name"]))
    require(not any(v["name"] in {"V3_KEY", "V3_GIST_ID"} for v in existing),
            "already_configured")
    require(gist.read().text is None, "already_initialized")
    key = AESGCM.generate_key(bit_length=256)
    vault = Vault(gist, key)
    # Provision before the first external write so an interrupted run does not orphan the key.
    github(cli, ["secret", "set", "V3_GIST_ID", *common], body=gist_id.encode("ascii"))
    github(cli, ["secret", "set", "V3_KEY", *common], body=b64(key).encode("ascii"))
    print("Created V3_GIST_ID and V3_KEY")
    with sync_playwright() as pw:
        for mode in ("demo-init", "demo-next", "demo-expired"):
            browser = pw.chromium.launch(executable_path=pw.chromium.executable_path, headless=True,
                                         chromium_sandbox=True)
            try:
                status, generation = demo_run(vault, browser, mode)
                print(mode, status, generation)
            finally:
                browser.close()


if __name__ == "__main__":
    try:
        main()
    except Stop as error:
        sys.exit("V3_SETUP=" + str(error))
    except Exception as error:
        sys.exit("V3_SETUP=stopped " + type(error).__name__)
