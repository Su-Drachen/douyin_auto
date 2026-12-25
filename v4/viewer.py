"""Display one encrypted frame from an owner-dispatched GitHub Actions run."""

import argparse
import io
import json
import os
import re
import subprocess
import threading
import time
import zipfile

OWNER = "Su-Drachen"
REPO = OWNER + "/douyin_auto"
WORKFLOW = "v4-display.yml"
LIMIT = 2 * 1024 * 1024


class Arguments(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError


def gh(executable, *args):
    env = dict(os.environ, GH_HOST="github.com", GH_PROMPT_DISABLED="1",
               GH_NO_UPDATE_NOTIFIER="1", NO_COLOR="1")
    env.pop("GH_DEBUG", None)
    with subprocess.Popen(
        [executable, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, env=env,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as proc:
        timer = threading.Timer(30, proc.kill)
        timer.start()
        try:
            data = proc.stdout.read(LIMIT + 1)
            if len(data) > LIMIT or proc.wait() != 0:
                raise ValueError
            return data
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()


def unpack(data):
    if len(data) > LIMIT:
        raise ValueError
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entry, = archive.infolist()
        if (entry.orig_filename != "screen.enc" or not 0 < entry.file_size <= LIMIT
                or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)):
            raise ValueError
        with archive.open(entry) as stream:
            payload = stream.read(LIMIT + 1)
            if len(payload) != entry.file_size:
                raise ValueError
            return payload


def fetch(executable, sha):
    from frame import generate, open_frame

    def api(path):
        return json.loads(gh(executable, "api", path))

    repo = f"repos/{REPO}"
    if (api("user")["login"] != OWNER or api(repo)["full_name"] != REPO
            or api(f"{repo}/branches/main")["commit"]["sha"] != sha):
        raise ValueError
    private, public = generate()
    print("DISPATCH", flush=True)
    reply = gh(executable, "workflow", "run", WORKFLOW, "--repo", REPO,
               "--ref", "main", "--raw-field", f"viewer={public}").decode()
    run_id, = re.findall(
        rf"(?<!\S)https://github\.com/{re.escape(REPO)}/actions/runs/([1-9][0-9]*)(?!\S)", reply
    )
    print("RUN", run_id, flush=True)
    path = f"{repo}/actions/runs/{run_id}"

    def active():
        run = api(path)
        if (str(run["id"]) != run_id or run["actor"]["login"] != OWNER
                or run["event"] != "workflow_dispatch" or run["run_attempt"] != 1
                or run["head_sha"] != sha or run["head_branch"] != "main"
                or run["path"] != f".github/workflows/{WORKFLOW}"
                or run["status"] not in ("queued", "in_progress", "pending", "waiting", "requested")):
            raise ValueError
        return run["status"] == "in_progress"

    deadline = time.monotonic() + 300
    while time.monotonic() < deadline:
        if active():
            artifacts = api(f"{path}/artifacts")["artifacts"]
            matches = [a for a in artifacts if a["name"] == f"screen-{run_id}"]
            if matches:
                artifact, = matches
                if artifact["expired"] or not 0 < artifact["size_in_bytes"] <= LIMIT:
                    raise ValueError
                url = f"{repo}/actions/artifacts/{int(artifact['id'])}/zip"
                encrypted = unpack(gh(executable, "api", url))
                if not active():
                    raise ValueError
                return run_id, open_frame(private, encrypted, run_id, sha)
        time.sleep(4)
    raise TimeoutError


def display(run_id, png):
    import tkinter as tk

    root = tk.Tk()
    root.withdraw()
    root.title(f"www.douyin.com  |  GitHub Actions 运行 {run_id}")
    root.attributes("-topmost", True)
    image = tk.PhotoImage(data=png, format="png")
    notice = "扫码将登录你自己的 GitHub Actions 云端浏览器。请在手机上核实登录设备，禁止转发。"
    tk.Label(root, text=notice, fg="#942400", pady=7).pack()
    close = tk.Button(root, command=root.destroy)
    close.pack(side="bottom", pady=4)
    canvas = tk.Canvas(root, width=min(image.width(), root.winfo_screenwidth() - 40),
                       height=min(image.height(), root.winfo_screenheight() - 175),
                       highlightthickness=0, cursor="fleur")
    canvas.pack(fill="both", expand=True)
    canvas.create_image(0, 0, anchor="nw", image=image)
    canvas.configure(scrollregion=canvas.bbox("all"))
    canvas.bind("<Button-1>", lambda e: canvas.scan_mark(e.x, e.y))
    canvas.bind("<B1-Motion>", lambda e: canvas.scan_dragto(e.x, e.y, gain=1))
    root.bind("<Escape>", lambda e: root.destroy())
    root.after(105000, root.destroy)
    close.configure(text="关闭窗口  (Esc)   ·   105 秒后自动关闭")
    root.deiconify()
    print("DISPLAY", flush=True)
    root.mainloop()


def main():
    parser = Arguments(add_help=False, allow_abbrev=False)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--gh", required=True)
    args = parser.parse_args()
    if not re.fullmatch("[0-9a-fA-F]{40}", args.sha):
        raise ValueError
    print("CHECK", flush=True)
    display(*fetch(args.gh, args.sha.lower()))
    print("CLOSED", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (Exception, KeyboardInterrupt):
        print("FAILED", flush=True)
        raise SystemExit(1)
