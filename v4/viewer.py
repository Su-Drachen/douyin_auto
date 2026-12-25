"""Show a login frame in memory, then save and show the redacted diagnostic."""

import argparse
import io
import json
import os
import re
import subprocess
import threading
import time
import zipfile
from pathlib import Path

OWNER = "Su-Drachen"
REPO = OWNER + "/douyin_auto"
WORKFLOW = "v4-display.yml"
LIMIT = 2 * 1024 * 1024


class Arguments(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError


class GhFailure(Exception):
    pass


def gh(executable, *args, timeout=30):
    env = dict(os.environ, GH_HOST="github.com", GH_PROMPT_DISABLED="1",
               GH_NO_UPDATE_NOTIFIER="1", NO_COLOR="1")
    env.pop("GH_DEBUG", None)
    with subprocess.Popen(
        [executable, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as proc:
        timer = threading.Timer(timeout, proc.kill)
        timer.start()
        try:
            data = proc.stdout.read(LIMIT + 1)
            if len(data) > LIMIT:
                raise ValueError
            if proc.wait() != 0:
                raise GhFailure
            return data
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()


def unpack(data, purpose="screen"):
    if purpose not in ("screen", "diagnostic") or len(data) > LIMIT:
        raise ValueError
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entry, = archive.infolist()
        if (entry.orig_filename != f"{purpose}.enc" or not 0 < entry.file_size <= LIMIT
                or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
            raise ValueError
        with archive.open(entry) as stream:
            payload = stream.read(LIMIT + 1)
            if len(payload) != entry.file_size:
                raise ValueError
            return payload


def view_run(executable, sha, *, verify_password=False, save_profile=False):
    from frame import generate, open_frame

    deadline = None

    def read(path):
        # Retry GETs only. Dispatch and acknowledgement must each run at most once.
        for attempt in range(3):
            timeout = 30 if deadline is None else min(30, deadline - time.monotonic())
            if timeout <= 0:
                raise TimeoutError
            try:
                return gh(executable, "api", path, timeout=timeout)
            except GhFailure:
                if attempt == 2:
                    raise
                time.sleep(1 + attempt)

    def api(path):
        return json.loads(read(path))

    repo = f"repos/{REPO}"
    if (api("user")["login"] != OWNER or api(repo)["full_name"] != REPO
            or api(f"{repo}/branches/main")["commit"]["sha"] != sha):
        raise ValueError
    private, public = generate()
    print("DISPATCH", flush=True)
    extra = ["--raw-field", "verify_password=true"] if verify_password else []
    if save_profile:
        extra += ["--raw-field", "save_profile=true"]
    reply = gh(executable, "workflow", "run", WORKFLOW, "--repo", REPO,
               "--ref", "main", "--raw-field", f"viewer={public}", *extra).decode()
    run_id, = re.findall(
        rf"(?<!\S)https://github\.com/{re.escape(REPO)}/actions/runs/([1-9][0-9]*)(?!\S)", reply
    )
    print("RUN", run_id, flush=True)
    path = f"{repo}/actions/runs/{run_id}"

    def run_status():
        run = api(path)
        if (str(run["id"]) != run_id or run["actor"]["login"] != OWNER
                or run["event"] != "workflow_dispatch" or run["run_attempt"] != 1
                or run["head_sha"] != sha or run["head_branch"] != "main"
                or run["path"] != f".github/workflows/{WORKFLOW}"
                or run["status"] not in ("queued", "in_progress", "pending", "waiting",
                                         "requested", "completed")):
            raise ValueError
        return run["status"]

    def artifact_id(purpose):
        artifacts = api(f"{path}/artifacts")["artifacts"]
        matches = [a for a in artifacts if a["name"] == f"{purpose}-{run_id}"]
        if not matches:
            return None
        artifact, = matches
        source = artifact.get("workflow_run")
        if (type(artifact["id"]) is not int or artifact["id"] <= 0
                or artifact["expired"] or not 0 < artifact["size_in_bytes"] <= LIMIT
                or (source is not None and (str(source["id"]) != run_id
                                            or source.get("head_sha", sha) != sha))):
            raise ValueError
        return artifact["id"]

    def receive(purpose):
        allowed = ("in_progress", "completed") if purpose == "diagnostic" else ("in_progress",)
        completed_polls = 0
        while time.monotonic() < deadline:
            status = run_status()
            if status in allowed:
                item = artifact_id(purpose)
                if item is not None:
                    url = f"{repo}/actions/artifacts/{item}/zip"
                    encrypted = unpack(read(url), purpose)
                    if run_status() not in allowed:
                        raise ValueError
                    if purpose == "diagnostic":
                        return item, open_frame(private, encrypted, run_id, sha, purpose="diagnostic")
                    return item, open_frame(private, encrypted, run_id, sha)
            if status == "completed":
                # An upload may take a moment to appear after the run finishes.
                completed_polls += 1
                if purpose == "screen" or completed_polls >= 3:
                    raise ValueError
            time.sleep(max(0, min(4, deadline - time.monotonic())))
        raise TimeoutError

    def acknowledge(downloaded_id):
        if run_status() != "in_progress":
            raise ValueError
        current = artifact_id("screen")
        if current is None:
            print("ACK_ALREADY_SENT", flush=True)
            return
        if current != downloaded_id:
            raise ValueError
        try:
            gh(executable, "api", "--method", "DELETE", f"{repo}/actions/artifacts/{downloaded_id}")
        except GhFailure:
            # A manual confirmation may have removed the same artifact concurrently.
            if artifact_id("screen") is not None:
                raise
        print("ACK_SENT", flush=True)

    deadline = time.monotonic() + 300
    downloaded_id, login = receive("screen")
    deadline = time.monotonic() + 300
    confirmed = display(run_id, login, verify_password=verify_password, save_profile=save_profile)
    del login
    if confirmed:
        acknowledge(downloaded_id)
    elif verify_password or save_profile:
        print("NOT_CONFIRMED", flush=True)
        return
    print("WAIT_DIAGNOSTIC", flush=True)
    _, diagnostic = receive("diagnostic")
    directory = Path(__file__).resolve().parents[1] / ".local"
    directory.mkdir(mode=0o700, exist_ok=True)
    with (directory / f"v4-diagnostic-{run_id}.png").open("xb") as output:
        output.write(diagnostic)
    print("DIAGNOSTIC_SAVED", flush=True)
    display(run_id, diagnostic, diagnostic=True)


def display(run_id, png, *, diagnostic=False, verify_password=False, save_profile=False):
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    root.title(f"www.douyin.com  |  GitHub Actions 运行 {run_id}")
    root.attributes("-topmost", True)
    image = tk.PhotoImage(data=png, format="png")
    confirmed = False

    def confirm():
        nonlocal confirmed
        confirmed = True
        root.destroy()

    seconds = 60 if diagnostic else 105
    notice = ("诊断画面已保存到本机。可拖动画面查看。"
              if diagnostic else "扫码将登录你自己的 GitHub Actions 云端浏览器。请在手机上核实登录设备，禁止转发。")
    if verify_password and not diagnostic:
        notice += "\n点击确认后，若抖音要求身份验证，云端将用本次 Secret 提交一次登录密码。关闭窗口可取消。"
    if save_profile and not diagnostic:
        notice += "\n重启验证通过后，将加密保存本站登录配置到你的 Gist，供另一台运行器只读检查。"
    tk.Label(root, text=notice, fg="#942400", pady=7).pack()
    controls = tk.Frame(root)
    controls.pack(side="bottom", pady=4)
    if not diagnostic:
        action = "手机已确认，允许本次密码验证" if verify_password else "手机已确认，查看诊断画面"
        if save_profile:
            action = "手机已确认，允许验证并加密保存"
        tk.Button(controls, text=action, command=confirm).pack(side="left", padx=6)
    tk.Button(controls, text=f"关闭窗口  (Esc)   ·   {seconds} 秒后自动关闭",
              command=root.destroy).pack(side="left", padx=6)
    canvas = tk.Canvas(root, width=min(image.width(), root.winfo_screenwidth() - 40),
                       height=min(image.height(), root.winfo_screenheight() - 175),
                       highlightthickness=0, cursor="fleur")
    canvas.pack(fill="both", expand=True)
    canvas.create_image(0, 0, anchor="nw", image=image)
    canvas.configure(scrollregion=canvas.bbox("all"))
    canvas.bind("<Button-1>", lambda e: canvas.scan_mark(e.x, e.y))
    canvas.bind("<B1-Motion>", lambda e: canvas.scan_dragto(e.x, e.y, gain=1))
    root.bind("<Escape>", lambda e: root.destroy())
    root.after(seconds * 1000, root.destroy)
    root.deiconify()
    print("DIAGNOSTIC_DISPLAY" if diagnostic else "DISPLAY", flush=True)
    root.mainloop()
    return confirmed


def main():
    parser = Arguments(add_help=False, allow_abbrev=False)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--gh", required=True)
    parser.add_argument("--verify-password", action="store_true")
    parser.add_argument("--save-profile", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch("[0-9a-fA-F]{40}", args.sha):
        raise ValueError
    print("CHECK", flush=True)
    view_run(args.gh, args.sha.lower(), verify_password=args.verify_password, save_profile=args.save_profile)
    print("CLOSED", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt):
        print("FAILED", flush=True)
        raise SystemExit(1)
