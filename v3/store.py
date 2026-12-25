"""Encrypted snapshots for a single writer. Only ciphertext reaches the Gist."""
import base64
from dataclasses import dataclass
import json
import os
import re
import secrets
import subprocess
import urllib.request

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.exceptions import InvalidTag


REPO = "Su-Drachen/douyin_auto"
ENVIRONMENT = "v3-state-test"
DEMO = "v3-demo.enc.json"
SESSION = "v3-session.enc.json"
LIMIT = 512 * 1024


class Stop(Exception):
    """Only fixed, non-sensitive status codes may be passed to this exception."""


def require(condition, code):
    if not condition:
        raise Stop(code)


def encode(data):
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()


def b64(data):
    return base64.b64encode(data).decode("ascii")


def github(cli, args, *, body=None, token=None):
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1",
           "GH_HOST": "github.com"}
    for entry in ("GH_DEBUG", "DEBUG", "GH_TOKEN", "GITHUB_TOKEN", "V3_KEY",
                  "V3_GIST_ID", "V3_GIST_TOKEN", "V3_INITIAL_STATE"):
        env.pop(entry, None)
    if token:
        env["GH_TOKEN"] = token
    try:
        proc = subprocess.run([cli, *args], env=env, capture_output=True,
                              input=body or b"", timeout=40)
    except (OSError, subprocess.TimeoutExpired):
        raise Stop("github_unavailable") from None
    require(proc.returncode == 0, "github_request_failed")
    return proc.stdout


@dataclass(frozen=True)
class Snapshot:
    version: str
    text: str | None


class Gist:
    def __init__(self, gist_id, filename, *, cli="gh", token=None):
        require(re.fullmatch(r"[a-f0-9]{32}", gist_id), "bad_gist_id")
        require(filename in (DEMO, SESSION) or re.fullmatch(r"v4-[1-9][0-9]{0,19}\.enc\.json", filename),
                "bad_file")
        self.gist_id = gist_id
        self.filename = filename
        self.cli, self.token = cli, token

    def request(self, payload=None):
        if self.cli is None:
            require(payload is None, "read_only")
            # A link-only Gist can be read without a write token. Never fetch raw_url.
            req = urllib.request.Request("https://api.github.com/gists/" + self.gist_id,
                                         headers={"Accept": "application/vnd.github+json"})
            with urllib.request.urlopen(req, timeout=30) as response:
                require(response.geturl() == req.full_url, "unexpected_redirect")
                return response.read(2 * 1024 * 1024)
        args = ["api", "--hostname", "github.com", "gists/" + self.gist_id]
        if payload is not None:
            args += ["--method", "PATCH", "--input", "-"]
        return github(self.cli, args, body=payload, token=self.token)

    def read(self):
        obj = json.loads(self.request())
        require(obj["id"] == self.gist_id and obj["owner"]["login"] == REPO.split("/")[0]
                and obj["public"] is False, "unexpected_owner_or_visibility")
        require(not obj.get("truncated") and obj.get("history"), "incomplete_gist")
        file = obj["files"].get(self.filename)
        if file is not None:
            require(not file.get("truncated") and isinstance(file.get("content"), str)
                    and 0 < len(file["content"]) <= LIMIT, "bad_file_size")
        return Snapshot(obj["history"][0]["version"], file["content"] if file else None)

    def write(self, previous, text):
        require(len(text) <= LIMIT, "too_large")
        require(self.read() == previous, "revision_conflict")
        # PATCH only our file. Never repeat a request with an uncertain result.
        try:
            self.request(encode({"files": {self.filename: {"content": text}}}))
        except Stop:
            if self.read().text != text:
                raise Stop("write_unconfirmed") from None
        result = self.read()
        require(result.text == text and result.version != previous.version, "write_unconfirmed")
        return result


class Vault:
    def __init__(self, gist, key):
        require(len(key) == 32, "bad_key")
        self.gist = gist
        self.cipher = AESGCM(key)
        self.aad = encode([REPO, gist.gist_id, gist.filename, "v3", 1])

    def seal(self, generation, payload):
        nonce = secrets.token_bytes(12)
        plaintext = encode({"generation": generation, "payload": payload})
        encrypted = self.cipher.encrypt(nonce, plaintext, self.aad)
        return encode({"format": 1, "nonce": b64(nonce), "ciphertext": b64(encrypted)}).decode()

    def open(self, text):
        try:
            obj = json.loads(text)
            require(set(obj) == {"format", "nonce", "ciphertext"} and obj["format"] == 1, "bad_format")
            nonce = base64.b64decode(obj["nonce"], validate=True)
            require(len(nonce) == 12, "bad_nonce")
            ciphertext = base64.b64decode(obj["ciphertext"], validate=True)
            decoded = json.loads(self.cipher.decrypt(nonce, ciphertext, self.aad))
            n = decoded["generation"]
            require(type(n) is int and n >= 1 and isinstance(decoded["payload"], dict), "bad_payload")
            return n, decoded["payload"]
        except (TypeError, KeyError, ValueError, InvalidTag):
            raise Stop("invalid_or_unauthenticated") from None

    def update(self, build, validate, *, initialize=False):
        before = self.gist.read()
        if initialize:
            require(before.text is None, "already_initialized")
            revision, current = 0, None
        else:
            require(before.text is not None, "not_initialized")
            revision, current = self.open(before.text)
        candidate = build(current)
        require(isinstance(candidate, dict) and validate(candidate) is True, "validation_failed")
        encrypted = self.seal(revision + 1, candidate)
        require(self.open(encrypted) == (revision + 1, candidate), "codec_failed")
        written = self.gist.write(before, encrypted)
        require(self.open(written.text) == (revision + 1, candidate), "readback_failed")
        return revision + 1
