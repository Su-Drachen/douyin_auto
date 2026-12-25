"""An authenticated, site-scoped snapshot for a single owner-dispatched run."""
import base64
import hmac
import os
from pathlib import Path
import re
import secrets
import sys

from frame import SIZE

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "v3"))
from store import Gist, Vault, Stop, require, REPO, LIMIT


SETTINGS = {"viewport": dict(zip(("width", "height"), SIZE)),
            "device_scale_factor": 1, "locale": "zh-CN"}
SITE = "https://www.douyin.com"
DOMAINS = {"www.douyin.com", "douyin.com", ".douyin.com"}
LOCAL = re.compile(r"^(?:auth|login|passport|sso|token|session|access_token|refresh_token|"
                   r"locale|language|theme|volume|muted)(?:[_.:-](?:token|state|id|status|time|mode))?$", re.I)


def check_job(env, workflow):
    owner = REPO.split("/")[0]
    required = dict(GITHUB_REPOSITORY=REPO, GITHUB_ACTOR=owner, GITHUB_TRIGGERING_ACTOR=owner,
                    GITHUB_EVENT_NAME="workflow_dispatch", GITHUB_REF="refs/heads/main",
                    GITHUB_RUN_ATTEMPT="1", RUNNER_OS="Windows", RUNNER_ENVIRONMENT="github-hosted",
                    GITHUB_WORKFLOW_REF=f"{REPO}/.github/workflows/{workflow}.yml@refs/heads/main")
    require(all(env.get(k) == v for k, v in required.items()) and
            re.fullmatch(r"[a-f0-9]{40}", env.get("GITHUB_SHA", "")) and
            re.fullmatch(r"[1-9][0-9]{0,19}", env.get("GITHUB_RUN_ID", "")) and
            env.get("COMPUTERNAME"), "wrong_environment")
    require(env.get("RUNNER_DEBUG") != "1" and not any(env.get(x) for x in
            ("DEBUG", "GH_DEBUG", "PWDEBUG")), "debug_disabled")


def take_vault(env, source, *, publishing=False):
    token = env.pop("V3_GIST_TOKEN", "")
    key = env.pop("V3_KEY", "")
    gist_id = env.pop("V3_GIST_ID", "")
    require(bool(token) == publishing and key and gist_id, "gist_configuration")
    require(re.fullmatch(r"[1-9][0-9]{0,19}", source), "bad_source")
    gist = Gist(gist_id, f"v4-{source}.enc.json", cli="gh" if publishing else None, token=token or None)
    return Vault(gist, base64.b64decode(key.strip(), validate=True))


def scoped(state):
    # Exclude cross-site cookies, unrecognized storage fields, drafts and chat databases.
    cookies = [item for item in state["cookies"] if item["domain"] in DOMAINS and
               not item.get("partitionKey") and "url" not in item]
    require(cookies, "no_site_state")
    origins = []
    for site in state["origins"]:
        if site["origin"] == SITE:
            values = [entry for entry in site["localStorage"] if LOCAL.fullmatch(entry["name"])
                      and set(entry) == {"name", "value"} and len(entry["value"]) <= 8192]
            if values:
                origins.append({"origin": SITE, "localStorage": values})
    return {"cookies": cookies, "origins": origins}


def tag(salt, kind, value):
    return hmac.digest(bytes.fromhex(salt), (kind + "\0" + value).encode(), "sha256").hex()


def make_snapshot(ctx, name, env):
    salt = secrets.token_hex(32)
    return {"schema": "v4.1", "source": env["GITHUB_RUN_ID"], "sha": env["GITHUB_SHA"],
            "settings": SETTINGS, "salt": salt, "pin": tag(salt, "pin", name),
            "machine": tag(salt, "machine", env["COMPUTERNAME"]),
            "state": scoped(ctx.storage_state(indexed_db=False))}


def unpack(vault, text, source, env, *, restoring):
    require(text and len(text) <= LIMIT, "missing_or_large_snapshot")
    generation, data = vault.open(text)
    sha = env.get("V4_SOURCE_SHA") if restoring else env["GITHUB_SHA"]
    require(generation == 1 and data["schema"] == "v4.1" and data["source"] == source and
            data["sha"] == sha and data["settings"] == SETTINGS, "source_mismatch")
    require(all(re.fullmatch("[0-9a-f]{64}", data[k]) for k in ("salt", "machine", "pin"))
            and scoped(data["state"]) == data["state"], "scope_mismatch")
    # GitHub-hosted Windows images can share COMPUTERNAME. Compare Actions runner
    # IDs in the workflow. The machine tag only binds the local publication step.
    if restoring:
        require(source != env["GITHUB_RUN_ID"] and env.get("V4_DISTINCT_RUNNER") == "yes", "runner_mismatch")
    else:
        require(source == env["GITHUB_RUN_ID"] and hmac.compare_digest(
            tag(data["salt"], "machine", env["COMPUTERNAME"]), data["machine"]), "runner_mismatch")
    return data


def matches(data, name):
    return hmac.compare_digest(data["pin"], tag(data["salt"], "pin", name))


def publish(env):
    check_job(env, "v4-display")
    source = env["GITHUB_RUN_ID"]
    vault = take_vault(env, source, publishing=True)
    root = Path(env["RUNNER_TEMP"]) / "v4-display"
    require((root / "result.txt").read_text("ascii") == "restart_pin_match", "restart_unconfirmed")
    encrypted = (root / "profile.enc").read_text("ascii")
    unpack(vault, encrypted, source, env, restoring=False)
    before = vault.gist.read()
    require(before.text is None, "already_initialized")
    saved = vault.gist.write(before, encrypted)
    require(saved.text == encrypted, "readback_failed")
    unpack(vault, saved.text, source, env, restoring=False)


if __name__ == "__main__":
    try:
        publish(os.environ)
    except Stop as exc:
        sys.exit("V4_RESULT=" + str(exc))
    except Exception:
        sys.exit("V4_RESULT=gist_publish_stopped")
    print("V4_STAGE=gist_saved_and_verified")
