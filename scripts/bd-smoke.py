"""Linux PTY smoke test: run a built bd with no network, private HOME and scripted curl."""

import base64
import fcntl
import json
import os
from pathlib import Path
import pty
import re
import select
import subprocess
import tempfile
import termios
import time
from urllib.parse import parse_qs, urlsplit


# The script runs at /usr/bin/curl only in the test's mount namespace. A reply
# arrives when the driver below has inspected the request and advanced the UI.
CURL = """#!/bin/bash
set -eu
/usr/bin/cat > /mock/incoming
/usr/bin/mv /mock/incoming /mock/request
until [ -e /mock/reply ]; do /usr/bin/sleep .02; done
/usr/bin/cat /mock/reply
/usr/bin/rm /mock/reply
"""
UP, DOWN, ENTER, ESC = b"\x1b[A", b"\x1b[B", b"\r", b"\x1b"
ANSI = re.compile(rb"\x1b\[[0-9;?]*[a-zA-Z]")


class Terminal:
    def __init__(self, root):
        self.root = root
        self.master, self.slave = pty.openpty()
        termios.tcsetwinsize(self.slave, (24, 110))
        self.before = termios.tcgetattr(self.slave)
        self.transcript = b""
        self.pending = b""

    def start(self, cwd="/mock/project"):
        self.pending = b""
        mounts = []
        if cwd == "/mock/parent/project":
            auth = self.root / "home/.bd"
            mounts = ["--ro-bind", auth, cwd + "/alias", "--ro-bind", auth / "auth.json", cwd + "/alias-file"]
        self.proc = subprocess.Popen(
            [
                "bwrap", "--unshare-net", "--die-with-parent", "--clearenv",
                "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib",
                "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/bin", "/bin",
                "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
                "--bind", self.root, "/mock", "--ro-bind", self.root / "curl", "/usr/bin/curl",
                "--setenv", "HOME", "/mock/home", "--setenv", "PATH", "/mock/home/.local/bin:/usr/bin",
                *mounts, "--chdir", cwd, "bd",
            ],
            stdin=self.slave, stdout=self.slave, stderr=self.slave,
        )

    def send(self, keys):
        os.write(self.master, keys if isinstance(keys, bytes) else keys.encode())

    def read(self, timeout):
        if select.select([self.master], [], [], timeout)[0]:
            data = os.read(self.master, 65536)
            self.pending += data
            self.transcript += data

    def expect(self, text, *, raw=False):
        def output():
            return self.pending if raw else ANSI.sub(b"", self.pending)

        deadline = time.monotonic() + 6
        while text.encode() not in output():
            if time.monotonic() >= deadline:
                raise AssertionError(f"missing terminal output: {text}, exit: {self.proc.poll()}")
            self.read(0.1)
        self.pending = output().split(text.encode(), 1)[1]

    def close(self):
        self.send(b"\x04")
        self.expect("\x1b[?1049l", raw=True)
        assert self.proc.wait(timeout=4) == 0
        assert termios.tcgetattr(self.slave) == self.before

    def cleanup(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        os.close(self.master)
        os.close(self.slave)

    def request(self):
        path = self.root / "request"
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            if path.exists():
                raw = path.read_text()
                path.unlink()
                data = next(s for s in raw.splitlines() if s.startswith("data-raw = "))
                return raw, json.loads(data.split(" = ", 1)[1])
            # Full frames can fill a PTY before the worker sends its next request.
            self.read(0.02)
        raise AssertionError("missing mock request")

    def respond(self, data, status=200):
        path = self.root / "outgoing"
        path.write_text(data + str(status))
        path.rename(self.root / "reply")


def message(text):
    return {"type": "message", "content": [{"type": "output_text", "text": text}]}


def call(name, uid, **args):
    return {"type": "function_call", "status": "completed", "name": name,
            "call_id": uid, "arguments": json.dumps(args)}


def result(*items):
    return json.dumps({"status": "completed", "output": items})


def run(t):
    t.start()
    t.expect("\x1b[?1049h", raw=True)
    t.expect("bd  /mock/project")
    t.expect("What would you like to build?")
    t.expect("Project files can be changed automatically")
    t.expect("/login to sign in")
    termios.tcsetwinsize(t.slave, (15, 70))
    t.expect("\x1b[14;1H", raw=True)
    t.expect("Ask bd to work on this project")
    termios.tcsetwinsize(t.slave, (24, 110))
    t.expect("\x1b[23;1H", raw=True)
    t.send("/settings\r")
    t.expect("No account connected")
    t.send(ESC)
    t.expect("/login to sign in")
    t.send("/login\r")
    t.expect("→ Sign in with an account")
    t.send(DOWN)
    t.expect("→ Sign in with an API key")
    t.send(ENTER)
    t.expect("API key (hidden)")
    t.send("sk-dummy-private")
    t.expect("••••••")
    t.send(ENTER)
    t.expect("Key saved")
    for choice, prompt in [(DOWN, "API key (hidden)"), (b"", "Paste redirect URL")]:
        t.send("/login\r")
        t.expect("Select authentication method:")
        t.send(choice + ENTER)
        t.expect(prompt)
        t.send(ESC)
        t.expect("openai / gpt-5.4-mini ")
        t.send("[200~sk-late-paste\x1b[201~\r")
        t.send("/settings\r")
        t.expect("→ Model")
        assert b"sk-late-paste" not in t.transcript
        assert not (t.root / "request").exists()
        t.send(ESC)
        t.expect("openai / gpt-5.4-mini ")

    # Simulate a refresh in another process. The editor must remain responsive.
    lock = os.open(t.root / "home/.bd", os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        t.send("/mod")
        t.expect("→ /model")
        t.expect("Choose model")
        t.send(b"\t")
        t.expect("→ /model")
        t.send(ENTER)
        t.expect("Select model")
        t.send(UP + ENTER)
        t.expect("Another bd is using ~/.bd")
        t.send("/login\r")
        t.expect("Select authentication method:")
        t.send(DOWN + ENTER)
        t.expect("API key (hidden)")
        t.send("sk-busy\r")
        t.expect("Another bd is using ~/.bd")
        t.expect("openai / gpt-5.4-mini ")
    finally:
        os.close(lock)
    t.send("/settings\r")
    t.expect("→ Model")
    t.send(ENTER)
    t.expect("Select model")
    t.send(UP + ENTER)
    t.expect("model  gpt-5.4")
    t.send("/model\r")
    t.expect("→ gpt-5.4")
    t.send(DOWN + ESC)
    t.expect("openai / gpt-5.4 ")
    t.close()
    home = t.root / "home" / ".bd"
    assert home.stat().st_mode & 0o777 == 0o700
    for file in ("settings.json", "auth.json"):
        assert (home / file).stat().st_mode & 0o777 == 0o600
    assert json.loads((home / "settings.json").read_text()) == {"provider": "openai", "model": "gpt-5.4"}
    assert not (t.root / "request").exists()

    t.start("/mock/parent/project")
    t.expect("openai / gpt-5.4 ")
    t.send("你好x\x7f\r")
    raw, data = t.request()
    assert "Bearer sk-dummy-private" in raw
    req = json.loads(data)
    assert req["model"] == "gpt-5.4" and "sk-dummy-private" not in data
    assert req["input"][-1]["content"][0]["text"] == "你好"
    assert {f["name"] for f in req["tools"]} == {"read", "edit", "bash", "write"}
    termios.tcsetwinsize(t.slave, (18, 82))
    t.expect("\x1b[17;1H", raw=True)
    t.expect("Enter steer")
    termios.tcsetwinsize(t.slave, (24, 110))
    t.expect("\x1b[23;1H", raw=True)
    t.send("next\x1b\r")
    t.expect("queued  next")
    t.send("change\r")
    t.expect("steer  change")
    t.respond(result(call("bash", "skip", command="touch skipped")))
    history = json.loads(t.request()[1])["input"]
    assert history[-2]["call_id"] == "skip" and "Skipped" in history[-2]["output"]
    assert history[-1]["content"][0]["text"] == "change"
    for name in ("alias/auth.json", "alias-file"):
        t.respond(result(call("read", name, path=name)))
        _, data = t.request()
        assert "sk-dummy-private" not in data
        assert json.loads(data)["input"][-1]["output"].startswith("Error:")
    # A replacement ancestor must not redirect automatic file operations or approved Bash.
    (t.root / "parent").rename(t.root / "original")
    (t.root / "parent").symlink_to(".")
    (t.root / "project" / "note.txt").write_text("outside")
    t.respond(result(call("write", "write", path="note.txt", content="before")))
    assert "Wrote" in json.loads(t.request()[1])["input"][-1]["output"]
    t.respond(result(call("edit", "edit", path="note.txt", old_text="before", new_text="after")))
    assert "Edited" in json.loads(t.request()[1])["input"][-1]["output"]
    t.respond(result(call("read", "read", path="note.txt")))
    assert json.loads(t.request()[1])["input"][-1]["output"] == "after"
    t.respond(result(call("bash", "test", command="grep after note.txt")))
    t.expect('bash command="grep after note.txt"')
    t.expect("Run unsandboxed shell command?")
    t.expect("→ Deny")
    t.send(DOWN)
    t.expect("→ Allow once")
    termios.tcsetwinsize(t.slave, (0, 0))
    t.expect("Resize to 32×7")
    t.send(DOWN + ENTER)
    t.expect("Resize to 32×7")
    termios.tcsetwinsize(t.slave, (6, 40))
    t.expect("Resize to 32×7")
    t.send(ENTER)
    t.expect("Resize to 32×7")
    assert not (t.root / "request").exists()
    termios.tcsetwinsize(t.slave, (24, 110))
    t.expect("→ Deny")
    t.send(DOWN + ENTER)
    assert json.loads(t.request()[1])["input"][-1]["output"] == "Exit status: 0\nafter\n"
    termios.tcsetwinsize(t.slave, (7, 32))
    t.expect("\x1b[6;1H", raw=True)
    t.respond(result(call("bash", "deny", command="touch denied # " + "x" * 48)))
    t.expect('bash command="touch denied')
    t.expect("PgDn to review Bash")
    t.send(b"\x1b[6~" + DOWN + ENTER)
    t.expect("Run unsandboxed shell command?")
    t.expect("→ Deny")
    assert not (t.root / "request").exists()
    termios.tcsetwinsize(t.slave, (24, 110))
    t.expect("→ Deny")
    t.send(ENTER)
    assert "denied" in json.loads(t.request()[1])["input"][-1]["output"]
    t.respond(result(message("Tests passed")))
    t.expect("Tests passed")
    assert json.loads(t.request()[1])["input"][-1]["content"][0]["text"] == "next"
    t.respond("{}", 403)
    t.expect("choose another model")
    assert not any((t.root / "original/project" / name).exists() for name in ("skipped", "denied"))
    assert (t.root / "project/note.txt").read_text() == "outside"
    assert (t.root / "original/project/note.txt").read_text() == "after"

    # Another bd instance signs in with a different key for the same provider.
    other = Terminal(t.root)
    try:
        other.start()
        other.expect("openai / gpt-5.4 ")
        other.send("/login\r")
        other.expect("Select authentication method:")
        other.send(DOWN + ENTER)
        other.expect("API key (hidden)")
        other.send("sk-different-key\r")
        other.expect("Key saved")
        other.close()
        assert b"sk-different-key" not in other.transcript
    finally:
        other.cleanup()
    t.send("continue\r")
    t.expect("The login changed")
    assert not (t.root / "request").exists()
    saved = (home / "auth.json").read_bytes()
    t.send("/login\r\r")
    t.expect("Paste redirect URL")
    t.send("http://localhost:1455/auth/callback?code=failed-code&state=wrong\r")
    t.expect("Invalid redirect URL")
    assert (home / "auth.json").read_bytes() == saved
    assert not (t.root / "request").exists()
    t.send("/login\r\r")
    t.expect("Paste redirect URL")
    url = re.findall(rb"https://auth.openai.com/[^\r\n]+", t.transcript)[-1].decode()
    state = parse_qs(urlsplit(url).query)["state"][0]
    t.send(f"http://localhost:1455/auth/callback?code=dummy-code&state={state}\r")
    raw, data = t.request()
    assert "oauth/token" in raw and "code=dummy-code" in data
    t.expect("Signing in…  ·  Ctrl+C cancel")
    claims = b'{"https://api.openai.com/auth":{"chatgpt_account_id":"dummy"}}'
    token = base64.urlsafe_b64encode(claims).decode().rstrip("=")
    t.respond(json.dumps({"access_token": f"a.{token}.dummy", "refresh_token": "dummy-refresh", "expires_in": 3600}))
    t.expect("Signed in with OpenAI")
    t.send("check\r")
    raw, data = t.request()
    assert "ChatGPT-Account-Id: dummy" in raw and "sk-dummy-private" not in raw
    assert len(json.loads(data)["input"]) == 2
    lines = "\n".join(f"line {i}" for i in range(30)) + "\nCodex ready"
    t.respond('data: {"type":"response.completed","response":' + result(message(lines)) + '}\n\n')
    t.expect("Codex ready")
    t.send(b"\x1b[5~")
    t.expect("↑ History")
    t.expect("line 0")
    t.send(b"\x1b[6~")
    t.expect("Codex ready")
    t.send("cancel this request\r")
    t.request()
    t.send("not now\x1b\r")
    t.expect("queued  not now")
    t.send(b"\x03")
    t.expect("not sent  not now")
    t.send("/settings\r")
    t.expect("Settings  ·  openai-codex")
    t.close()

    # A failed refresh retires the login but preserves the model preference.
    selection = (home / "settings.json").read_bytes()
    auth = home / "auth.json"
    records = json.loads(auth.read_text())
    records["openai-codex"]["expires"] = 1
    auth.write_text(json.dumps(records))
    t.start()
    t.expect("openai-codex / ")
    t.send("interrupt refresh\r")
    raw, data = t.request()
    assert "oauth/token" in raw and "dummy-refresh" in data
    t.send(b"\x03")
    t.expect("Stopped.")
    t.send("/settings\r")
    t.expect("No account connected")
    t.close()
    assert "openai-codex" not in json.loads(auth.read_text())

    auth.write_text(json.dumps(records))
    t.start()
    t.expect("openai-codex / ")
    t.send("refresh\r")
    raw, data = t.request()
    assert "oauth/token" in raw and "dummy-refresh" in data
    t.respond("{}", 401)
    t.expect("/login to sign in")
    t.send("/settings\r")
    t.expect("No account connected")
    t.close()
    t.start()
    t.expect("/login to sign in")
    t.send("/model\r")
    t.expect("Use /login before selecting a model")
    t.send("do not send\r")
    t.expect("Use /login to sign in first")
    t.send("/settings\r")
    t.expect("No account connected")
    t.send(ENTER)
    t.expect("Select authentication method:")
    t.close()
    assert (home / "settings.json").read_bytes() == selection
    assert not (t.root / "request").exists()
    # Replace ~/.bd between the model request and its automatic file read.
    t.start("/mock/home")
    t.expect("/login to sign in")
    t.send("/login\r")
    t.expect("Select authentication method:")
    t.send(DOWN + ENTER)
    t.expect("API key (hidden)")
    t.send("sk-original-session\r")
    t.expect("Key saved")
    t.send("read\r")
    t.request()
    home.rename(home.with_name("previous"))
    home.mkdir(mode=0o700)
    replacement = home / "auth.json"
    replacement.touch(mode=0o600)
    replacement.write_text(json.dumps({"openai": {"type": "api_key", "key": "sk-replaced-private"}}))
    t.respond(result(call("read", "config", path=".bd/auth.json")))
    t.expect("\x1b[?1049l", raw=True)
    t.expect("Restart bd")
    assert t.proc.wait(timeout=4) == 1
    assert termios.tcgetattr(t.slave) == t.before
    assert not (t.root / "request").exists()
    for secret in (b"sk-dummy-private", b"dummy-refresh", b"dummy-code", b"failed-code",
                   b"sk-replaced-private", b"sk-original-session", b"sk-busy", b"/auth/callback?code"):
        assert secret not in t.transcript


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "project").mkdir()
        (root / "parent/project").mkdir(parents=True)
        bindir = root / "home" / ".local" / "bin"
        bindir.mkdir(parents=True)
        subprocess.run(["install", "-m", "755", "./bd", bindir / "bd"], check=True)
        (root / "curl").write_text(CURL)
        (root / "curl").chmod(0o700)
        terminal = Terminal(root)
        try:
            run(terminal)
        finally:
            terminal.cleanup()
    print("bd PTY: login, settings, model, queues, all tools, approvals and terminal restoration passed")
