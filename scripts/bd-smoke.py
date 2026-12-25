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
/usr/bin/cat > /mock/incoming-$$
prefix=/mock/
if /usr/bin/grep -q 'tool_choice' /mock/incoming-$$; then prefix=/mock/summary-; fi
/usr/bin/mv /mock/incoming-$$ ${prefix}request
until [ -e ${prefix}reply ]; do /usr/bin/sleep .02; done
/usr/bin/cat ${prefix}reply
/usr/bin/rm ${prefix}reply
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
        self.expect("\x1b[?1000l\x1b[?1006l", raw=True)
        self.expect("\x1b[?1049l", raw=True)
        assert self.proc.wait(timeout=4) == 0
        assert termios.tcgetattr(self.slave) == self.before

    def cleanup(self):
        if self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        os.close(self.master)
        os.close(self.slave)

    def request(self, prefix=""):
        path = self.root / (prefix + "request")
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

    def respond(self, data, status=200, prefix=""):
        path = self.root / "outgoing"
        path.write_text(data + str(status))
        path.rename(self.root / (prefix + "reply"))


def message(text):
    return {"type": "message", "content": [{"type": "output_text", "text": text}]}


def call(name, uid, **args):
    return {"type": "function_call", "status": "completed", "name": name,
            "call_id": uid, "arguments": json.dumps(args)}


def result(*items):
    return json.dumps({"status": "completed", "output": items})


def bash_round(t, request, item, output):
    t.respond(result(item))
    following = json.loads(t.request()[1])
    assert following["model"] == request["model"]
    assert json.dumps(following["tools"]) == json.dumps(request["tools"])
    # No review turn, history rewrite, duplicate output or substituted call ID.
    assert following["input"] == request["input"] + [
        {key: value for key, value in item.items() if key != "status"},
        {"type": "function_call_output", "call_id": item["call_id"], "output": output},
    ]
    return following


def check_debug_log(path):
    text = path.read_text()
    assert text.endswith("\n") and path.stat().st_mode & 0o7777 == 0o600
    entries = [json.loads(line) for line in text.splitlines()]
    assert entries[0]["event"] == "debug.enabled"
    for row in entries:
        assert type(row["ts_ms"]) is int and row["ts_ms"] > 0
        fields = {"ts_ms", "event"}
        if row["event"] not in ("startup", "debug.enabled"):
            kind, phase = row["event"].split(".")
            assert kind in ("login", "model", "tool", "compact", "capacity") and phase in ("start", "finish")
            if kind == "tool":
                fields.add("tool")
                assert row["tool"] in ("read", "write", "edit", "bash", "unknown")
            if phase == "finish":
                fields.update(("result", "duration_ms"))
                if "usage" in row:
                    fields.add("usage")
                    assert kind in ("model", "compact") and type(row["usage"]["input_tokens"]) is int
                assert row["result"] in ("ok", "error", "cancelled", "skipped")
                assert type(row["duration_ms"]) is int and row["duration_ms"] >= 0
                if row["result"] == "error":
                    fields.add("error")
                    assert row["error"] in ("storage", "tool", "http", "auth", "timeout", "transport", "provider")
                    if row["error"] == "http":
                        fields.add("status")
                        assert type(row["status"]) is int
        assert set(row) == fields
    for secret in ("sk-", "dummy", "failed-code", "localhost", "auth.openai", "你好", "Tests passed",
                   "Codex ready", "not now", "grep after", "note.txt", "Not requested", "Exit status:", "/mock"):
        assert secret not in text
    return entries


def compaction_round(t):
    t.send("check the latest correction\r")
    t.request()
    usage = {"input_tokens": 163200, "output_tokens": 100, "input_tokens_details": {"cached_tokens": 500}}
    t.respond(json.dumps({"status": "completed", "output": [message("evidence " * 100)], "usage": usage}))
    t.expect("Context 60%")
    t.send("continue\r")
    first = json.loads(t.request()[1])
    frozen = json.loads(t.request("summary-")[1])
    assert frozen["input"][:-1] == first["input"] and frozen["input"][-1]["role"] == "developer"
    assert frozen["tools"] == first["tools"] and frozen["tool_choice"] == "none"
    assert "tool_choice" not in first
    t.expect("Compacting")
    t.respond(result(message("first foreground reply")))
    t.expect("first foreground reply")
    t.send("still working\r")
    second = json.loads(t.request()[1])
    assert second["input"][:len(first["input"])] == first["input"]
    assert not (t.root / "summary-request").exists()
    t.respond(result(message("hidden checkpoint")), prefix="summary-")
    t.expect("Context 0%")
    t.respond(result(message("second foreground reply")))
    t.expect("second foreground reply")
    t.send("resume now\r")
    final = json.loads(t.request()[1])["input"]
    assert final[0] == first["input"][0] and final[1]["role"] == "assistant"
    assert "hidden checkpoint" in final[1]["content"][0]["text"]
    assert [m["content"][0]["text"] for m in final[2:]] == [
        "first foreground reply", "still working", "second foreground reply", "resume now",
    ]
    assert b"hidden checkpoint" not in t.transcript
    t.respond(result(message("handoff verified")))
    t.expect("handoff verified")


def run(t):
    t.start()
    t.expect("\x1b[?1049h", raw=True)
    t.expect("\x1b[?1006h\x1b[?1000h", raw=True)
    t.expect("bd  /mock/project")
    t.expect("What would you like to build?")
    t.expect("Project files can be changed automatically")
    t.expect("Bash approval: YOLO")
    t.expect("No user prompts. No sandbox.")
    t.expect("outside the project with your permissions")
    t.expect("/login to sign in")
    termios.tcsetwinsize(t.slave, (24, 24))
    t.expect("Bash YOLO: no prompt")
    t.expect("sandbox")
    t.expect("outside")
    t.expect("permissions.")
    termios.tcsetwinsize(t.slave, (4, 24))
    t.expect("Bash YOLO: no prompt")
    t.expect("sandbox. Runs as you")
    t.expect("outside the project.")
    termios.tcsetwinsize(t.slave, (5, 40))
    t.expect("Bash YOLO: no prompt or sandbox")
    t.expect("outside the project")
    t.expect("with your permissions.")
    termios.tcsetwinsize(t.slave, (15, 70))
    t.expect("\x1b[14;1H", raw=True)
    t.expect("Ask bd to work on this project")
    termios.tcsetwinsize(t.slave, (24, 110))
    t.expect("\x1b[23;1H", raw=True)
    t.send("/settings\r")
    t.expect("No account connected")
    t.send(ESC)
    t.expect("/login to sign in")
    t.send("/settings\r")
    t.expect("Debug mode  ·  Off")
    log = t.root / "home/.bd/debug.log"
    assert not log.exists()
    t.send(UP + ENTER)
    t.expect("Debug mode · ~/.bd/debug.log")
    t.expect("→ Off")
    t.send(DOWN + ENTER)
    t.expect("debug  On")
    assert len(check_debug_log(log)) == 1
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
    assert json.loads((home / "settings.json").read_text()) == {
        "provider": "openai", "model": "gpt-5.4", "approval": "yolo", "debug": True, "compaction_threshold": 60,
    }
    assert not (t.root / "request").exists()

    before_restart = log.read_bytes()
    assert [row.get("result") for row in check_debug_log(log) if row["event"] == "login.finish"] == ["ok", "error"]
    # Never silently fall back to YOLO for a malformed approval setting.
    settings = home / "settings.json"
    saved = json.loads(settings.read_text())
    settings.write_text(json.dumps({**saved, "approval": "invalid"}))
    t.start()
    t.expect("approval must be 'yolo' or 'auto'")
    assert t.proc.wait(timeout=4) == 1
    assert not (t.root / "request").exists()
    settings.write_text(json.dumps({**saved, "debug": "true"}))
    t.start()
    t.expect("debug must be true or false")
    assert t.proc.wait(timeout=4) == 1
    assert log.read_bytes() == before_restart
    # Removing debug restores the previous format and must never enable logging.
    settings.write_text(json.dumps({k: v for k, v in saved.items() if k != "debug"}))
    t.start()
    t.expect("openai / gpt-5.4 ")
    compaction_round(t)
    t.close()
    assert log.read_bytes() == before_restart
    del saved["approval"]  # Simulate an upgrade from a settings file without this field.
    settings.write_text(json.dumps(saved))
    t.start("/mock/parent/project")
    t.expect("Bash approval: YOLO")
    t.expect("openai / gpt-5.4 ")
    assert log.read_bytes().startswith(before_restart) and check_debug_log(log)[-1]["event"] == "startup"
    # Make the log unsafe during a model/tool round trip. No output should land in it.
    prior = log.read_bytes()
    log.chmod(0o644)
    t.send("diagnostic failure\r")
    t.request()
    t.respond(result(call("write", "log-test", path="probe", content="probe value")))
    assert "Wrote" in json.loads(t.request()[1])["input"][-1]["output"]
    t.respond(result(message("Continued normally")))
    t.expect("Cannot write ~/.bd/debug.log.")
    t.expect("Continued normally")
    assert log.read_bytes() == prior
    log.chmod(0o600)
    t.send("你好x\x7f\r")
    raw, data = t.request()
    assert "Bearer sk-dummy-private" in raw
    req = json.loads(data)
    assert req["model"] == "gpt-5.4" and "sk-dummy-private" not in data
    assert req["input"][-1]["content"][0]["text"] == "你好"
    assert [f["name"] for f in req["tools"]] == ["read", "write", "edit", "bash"]
    assert req["tools"][-1]["parameters"] == {
        "type": "object", "properties": {"command": {"type": "string"}},
        "required": ["command"], "additionalProperties": False,
    }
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
    # A replacement ancestor must not redirect automatic file operations or Bash.
    (t.root / "parent").rename(t.root / "original")
    (t.root / "parent").symlink_to(".")
    (t.root / "project" / "note.txt").write_text("outside")
    t.respond(result(call("write", "write", path="note.txt", content="before")))
    assert "Wrote" in json.loads(t.request()[1])["input"][-1]["output"]
    t.respond(result(call("edit", "edit", path="note.txt", old_text="before", new_text="after")))
    assert "Edited" in json.loads(t.request()[1])["input"][-1]["output"]
    t.respond(result(call("read", "read", path="note.txt")))
    yolo = json.loads(t.request()[1])
    assert yolo["input"][-1]["output"] == "after"
    assert yolo["tools"] == req["tools"]
    yolo = bash_round(t, yolo, call("bash", "test", command="grep after note.txt"), "Exit status: 0\nafter\n")
    t.send(b"\x0f")
    t.expect("grep after note.txt")
    t.send(b"\x0f")
    # A long command and a tiny window must not reintroduce the review screen.
    termios.tcsetwinsize(t.slave, (6, 40))
    t.expect("\x1b[5;1H", raw=True)
    long_call = call("bash", "long", command="printf ok # " + "x" * 160)
    yolo = bash_round(t, yolo, long_call, "Exit status: 0\nok")
    termios.tcsetwinsize(t.slave, (24, 110))
    t.expect("\x1b[23;1H", raw=True)
    t.respond(result(message("Tests passed")))
    t.expect("Tests passed")
    assert json.loads(t.request()[1])["input"][-1]["content"][0]["text"] == "next"
    t.respond("{}", 403)
    t.expect("choose another model")
    project = t.root / "original/project"
    assert not (project / "skipped").exists()
    assert (t.root / "project/note.txt").read_text() == "outside"
    assert (project / "note.txt").read_text() == "after"

    t.send("/settings\r")
    t.expect("→ Model")
    t.send(UP + UP + ENTER)
    t.expect("Approval · Bash runs without a sandbox")
    t.expect("→ YOLO (default)")
    t.send(DOWN + ENTER)
    t.expect("approval  Auto")
    t.send("check again\r")
    auto = json.loads(t.request()[1])
    assert auto["model"] == yolo["model"]
    assert auto["input"][:len(yolo["input"])] == yolo["input"]
    assert auto["tools"][:-1] == yolo["tools"][:-1]
    bash = auto["tools"][-1]
    assert bash["name"] == "bash" and bash["strict"]
    params = bash["parameters"]
    assert not params["additionalProperties"]
    assert list(params["properties"]) == params["required"] == ["reason", "risk", "approved", "command"]
    assert params["properties"] == {
        "reason": {"type": "string"},
        "risk": {"type": "string", "enum": ["low", "medium", "high", "unknown"]},
        "approved": {"type": "boolean"},
        "command": {"type": "string"},
    }
    skip = call("bash", "omit", reason="Not requested", risk="low", approved=False, command="touch omitted")
    auto = bash_round(t, auto, skip, "Skipped by model: Not requested")
    t.expect("Skipped by model: Not requested")
    assert not (project / "omitted").exists()
    approved = call("bash", "allow", reason="Check write", risk="high", approved=True, command="printf yes > marker")
    bash_round(t, auto, approved, "Exit status: 0\n")
    assert (project / "marker").read_text() == "yes"
    assert b"user denied" not in t.transcript and b"Allow once" not in t.transcript

    # Stop a real Bash job and verify the spawned process has been reaped.
    t.respond(result(call("bash", "cancel", reason="Wait", risk="medium", approved=True,
                          command="echo $$ > pid; exec sleep 30")))
    for _ in range(300):
        if (project / "pid").exists() and (project / "pid").stat().st_size:
            break
        time.sleep(0.02)
    process = Path("/proc") / (project / "pid").read_text().strip()
    assert process.exists()
    t.send(b"\x03")
    t.expect("Stopped.")
    assert not process.exists()
    assert not (t.root / "request").exists()

    # Another bd instance signs in with a different key for the same provider.
    other = Terminal(t.root)
    try:
        other.start()
        other.expect("Bash approval: Auto")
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
    assert json.loads(data)["tools"] == auto["tools"]
    lines = "\n".join(f"line {i}" for i in range(30)) + "\nCodex ready"
    t.respond('data: {"type":"response.completed","response":' + result(message(lines)) + '}\n\n')
    t.expect("Codex ready")
    t.send(b"\x1b[<64;10;5M")
    t.expect("↑ History")
    t.send(b"\x1b[<65;10;5M")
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
    t.expect("Debug mode  ·  On")
    t.send(UP + ENTER)
    t.expect("→ On")
    t.send(UP + ENTER)
    t.expect("debug  Off")
    entries = check_debug_log(log)
    assert any(r.get("status") == 403 and r["event"] == "model.finish" for r in entries)
    assert any(r.get("error") == "auth" and r["event"] == "login.finish" for r in entries)
    assert {r["result"] for r in entries if r["event"] == "tool.finish"} == {"ok", "error", "skipped", "cancelled"}
    assert entries[-1]["event"] == "model.finish" and entries[-1]["result"] == "cancelled"
    assert not (project / ".bd/debug.log").exists() and not (t.root / "project/.bd/debug.log").exists()
    stopped = log.read_bytes()
    t.send("disabled request\r")
    t.request()
    t.respond('data: {"type":"response.completed","response":' + result(message("Disabled reply")) + '}\n\n')
    t.expect("Disabled reply")
    t.close()
    assert log.read_bytes() == stopped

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
    assert log.read_bytes() == stopped
    # Replace ~/.bd between the model request and its automatic file read.
    t.start("/mock/home")
    t.expect("/login to sign in")
    t.send("/login\r")
    t.expect("Select authentication method:")
    t.send(DOWN + ENTER)
    t.expect("API key (hidden)")
    t.send("sk-original-session\r")
    t.expect("Key saved")
    t.send("/settings\r")
    t.expect("Debug mode  ·  Off")
    t.send(UP + ENTER)
    t.expect("→ Off")
    t.send(DOWN + ENTER)
    t.expect("debug  On")
    t.send("read\r")
    t.request()
    assert check_debug_log(log)[-1]["event"] == "model.start"
    prior = log.read_bytes()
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
    assert not log.exists() and (home.with_name("previous") / "debug.log").read_bytes() == prior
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
    print("bd PTY: login, settings, debug log, model, queues, all tools, approvals and terminal restoration passed")
