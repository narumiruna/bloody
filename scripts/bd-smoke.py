"""Offline PTY smoke tests for built Linux and packaged Linux/macOS bd binaries."""

import base64
import codecs
import fcntl
import hashlib
import io
import json
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tarfile
import tempfile
import termios
import time
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unicodedata import combining, east_asian_width
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree

# The script runs at /usr/bin/curl only in the test's mount namespace. A reply
# arrives when the driver below has inspected the request and advanced the UI.
CURL = """#!/bin/bash
set -eu
if [[ " $* " == *" --config /dev/fd/4 "* ]]; then
    [[ " $* " == *" --data-binary @- "* ]]
    printf m >> /mock/curl-count
    prefix=/mock/media-
    /usr/bin/cat <&4 > /mock/incoming-$$
    /usr/bin/cat > /mock/media-body
else
    printf x >> /mock/curl-count
    /usr/bin/cat > /mock/incoming-$$
    prefix=/mock/
    if /usr/bin/grep -Eq 'tool_choice.{1,6}none' /mock/incoming-$$; then
        prefix=/mock/summary-
    elif /usr/bin/grep -q 'smoke-private-Bob' /mock/incoming-$$; then
        prefix=/mock/bob-
        echo $$ > ${prefix}pid
    elif peer=$(/usr/bin/grep -om1 'You are agent[123][.]' /mock/incoming-$$); then
        peer=${peer#You are }
        prefix=/mock/${peer%.}-
        echo $$ > ${prefix}pid
    fi
fi
if [[ -p ${prefix}waiting ]]; then
    /usr/bin/rm -f ${prefix}request ${prefix}reply
    exec 3>${prefix}waiting
fi
/usr/bin/mv /mock/incoming-$$ ${prefix}request
until [ -e ${prefix}reply ]; do
    [[ -e /mock/curl-count && $SECONDS -lt 120 ]] || exit 1
    if [ -e ${prefix}chunk ]; then
        /usr/bin/cat ${prefix}chunk
        /usr/bin/rm ${prefix}chunk
    fi
    /usr/bin/sleep .02 3>&-
done
/usr/bin/cat ${prefix}reply
/usr/bin/rm ${prefix}reply
"""
LOGIN_DESKTOP = r"""#!/usr/bin/python3 -I
import errno, hashlib, os, socket, sys, time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

root = Path("/mock")
address = ("127.0.0.1", 1455)
assert os.environ["DISPLAY"] == ":99" and "WAYLAND_DISPLAY" not in os.environ
if sys.argv[0] == "/mock/desktop":
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(address)
        except OSError as e:
            if e.errno != errno.ENETUNREACH:
                raise
            (root / "no-loopback").touch()
    if sys.argv[1] == "busy":
        busy = socket.socket()
        try:
            busy.bind(address)
            busy.listen()
            busy.set_inheritable(True)
        except OSError as e:
            if e.errno != errno.EADDRNOTAVAIL:
                raise
    os.execvp("bd", ["bd", *sys.argv[2:]])

if sys.argv[0] == "/usr/bin/xclip":
    assert sys.argv[1:] == ["-selection", "clipboard"]
    (root / "clipboard").write_text(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())
    sys.exit(int((root / "fail-copy").exists()))

assert sys.argv[0] == "/usr/bin/xdg-open"
url, = sys.argv[1:]
with (root / "opened").open("a") as opened:
    print(hashlib.sha256(url.encode()).hexdigest(), file=opened)
if (root / "auto").exists():
    query = parse_qs(urlsplit(url).query)
    state, = query["state"]
    redirect, = query.get("redirect_uri") or query["callback_url"]
    assert redirect in ("http://localhost:1455/auth/callback", "http://localhost:1455/openrouter/callback")
    target = urlsplit(redirect).path + "?" + urlencode({"code": "dummy-auto-code", "state": state})
    with socket.socket() as client:
        client.settimeout(0.5)
        client.connect(address)
        if os.fork():
            sys.exit(0)
        for _ in range(150):
            if (root / "submit").exists():
                (root / "submit").unlink()
                break
            time.sleep(0.01)
        else:
            sys.exit(1)
        client.sendall(f"GET {target} HTTP/1.1\r\nHost: localhost:1455\r\n\r\n".encode())
        with client.makefile("rb") as reply:
            assert reply.readline().startswith(b"HTTP/1.1 200 ")
            assert b"dummy-" not in reply.read()
        with (root / "callbacks").open("a") as out:
            print(urlsplit(redirect).path, file=out)
"""
FFMPEG = r"""#!/bin/bash
set -eu
if [[ -v WSL_DISTRO_NAME ]]; then
    [[ "$0" == */ffmpeg.exe && " $* " == *" -f dshow "* ]]
    if [[ " $* " == *" -list_devices true "* ]]; then
        printf '%s\n' '[dshow @ mock] "USB" (audio)' '[dshow @ mock] "USB" (audio)' >&2
        exit 1
    fi
    [[ " $* " == *" -audio_device_number 1 -i audio=USB "* ]]
else
    [[ ! -v WSL_INTEROP && " $* " == *" -f pulse "* ]]
fi
[[ " $* " == *" -f s16le "* ]]
[[ " $* " == *" -ar 24000 "* && " $* " == *" -ac 1 "* ]]
printf x >> /mock/recordings
echo $$ > /mock/recorder-pid
while :; do
    printf 'synthetic-voice\0%.0s' {1..60}
    /usr/bin/sleep .02
done
"""
WAT_RUNNER = """import json, sys
from pathlib import Path
sys.path[:0] = ['/testing', '/']
import runner
if sys.argv[1:] in (['--probe'], ['--probe-v2']):
    sys.exit(runner.main())
import test_runner
runner.receive(128 * 1024, {'code', 'auto'})
if Path('/mock/wat-replies').exists():
    receive = runner.receive
    def capture(*args):
        reply = receive(*args)
        with open('/mock/wat-replies', 'a') as out:
            print(json.dumps(reply), file=out)
        return reply
    runner.receive = capture
runner.serve(test_runner.guest(json.loads(Path('/mock/wat-requests').read_text())))
"""
BD = "./bin/bd"
RUNTIME = Path("/usr/local/lib/bd-codemode")
ROOT_TOOLS = ["read", "write", "edit", "bash", "codemode", "agent_list", "agent_send", "agent_spawn", "agent_cancel", "agent_close"]
UP, DOWN, ENTER, ESC = b"\x1b[A", b"\x1b[B", b"\r", b"\x1b"
FOLLOW, TAKE, DELETE = b"\x1b\r", b"\x1b[1;3A", b"\x1b[3~"
CLEAR, CTRL_D, CTRL_Q, ALT_Q = b"\x03", b"\x04", b"\x11", b"\x1bq"
SHIFT_ENTER, LEFT = b"\x1b[13;2u", b"\x1b[D"
F8, CTRL_R = b"\x1b[19~", b"\x12"
CTRL_L, CTRL_P, CTRL_S, SHIFT_TAB = b"\x0c", b"\x10", b"\x13", b"\x1b[Z"
ANSI = re.compile(rb"\x1b\[[0-9;?]*[a-zA-Z]")
STATUS = re.compile(rb"\x1b\]7501;state=(idle|working|blocked:kind=auth|done|error):app=bd\x1b\\")
AUTH = "blocked:kind=auth"
RELOADED = "✓ Reloaded · Conversation kept"


VT_TOKEN = re.compile(r"\x1b\[([0-?]*)([@-~])|\x1b\][^\x1b\x07]*(?:\x07|\x1b\\)|\x1b_G[^\x1b]*\x1b\\|\x1b[78]|[\r\n]|[^\x1b\r\n]+")


class Screen:
    def __init__(self, rows, cols):
        self.size = rows, cols
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.partial = ""
        self.synchronized = self.hidden = self.dirty = False
        self.x = self.y = 0
        self.ink = ()
        self.saved = (0, 0, ())
        self.clear()

    def clear(self):
        rows, cols = self.size
        self.cells = [[(" ", self.ink)] * cols for _ in range(rows)]
        self.wrap = [False] * rows

    @property
    def cursor(self):
        return None if self.hidden else (min(self.x + 1, self.size[1]), self.y + 1)

    @property
    def display(self):
        return ["".join(char for char, _ in line).rstrip() for line in self.cells]

    @property
    def text(self):
        return "".join(line + ("" if wrap else "\r\n") for line, wrap in zip(self.display, self.wrap))

    def styled(self, text, ink):
        return any(text in "".join(char if ink in style else " " for char, style in line) for line in self.cells)

    def newline(self):
        self.y += 1
        rows, cols = self.size
        if self.y == rows:
            self.y -= 1
            self.cells.pop(0)
            self.cells.append([(" ", self.ink)] * cols)
            self.wrap.pop(0)
            self.wrap.append(False)

    def draw(self, text):
        cols = self.size[1]
        for char in text:
            if self.x > 0:
                prev = self.x - 1
                line = self.cells[self.y]
                if prev and not line[prev][0]:
                    prev -= 1
                glyph, style = line[prev]
                if combining(char) or char in "\u200d\ufe0f" or glyph.endswith("\u200d"):
                    line[prev] = (glyph + char, style)
                    continue
            width = 2 if east_asian_width(char) in "WF" else 1
            if self.x + width > cols:
                self.wrap[self.y] = True
                self.newline()
                self.x = 0
            self.cells[self.y][self.x] = (char, self.ink)
            if width == 2 and self.x + 1 < cols:
                self.cells[self.y][self.x + 1] = ("", self.ink)
            self.x = min(cols, self.x + width)

    def csi(self, params, op):
        rows, cols = self.size
        if op in ("H", "f"):
            row, _, col = params.partition(";")
            self.y = max(0, min(rows, int(row or 1)) - 1)
            self.x = max(0, min(cols, int(col or 1)) - 1)
        elif op == "G":
            self.x = max(0, min(cols, int(params or 1)) - 1)
        elif op == "A":
            self.y = max(0, self.y - int(params or 1))
        elif op == "m":
            self.ink = () if params in ("", "0") else self.ink + (params,)
        elif op in ("J", "K"):
            first = 0 if op == "J" and params in ("1", "2") else self.y
            last = rows if op == "J" and params != "1" else self.y + 1
            for y in range(first, last):
                start = self.x if y == self.y and params in ("", "0") else 0
                end = min(cols, self.x + 1) if y == self.y and params == "1" else cols
                self.cells[y][start:end] = [(" ", self.ink)] * (end - start)
                if end == cols:
                    self.wrap[y] = False
        elif op in ("h", "l"):
            if params == "?25":
                self.hidden = op == "l"
            elif params == "?2026":
                self.synchronized = op == "h"
            elif params == "?1049":
                self.clear()
                self.x = self.y = 0

    def feed(self, data):
        frames = []
        text = self.partial + self.decoder.decode(data)
        pos = 0
        while token := VT_TOKEN.match(text, pos):
            pos = token.end()
            value = token[0]
            if value.startswith(("\x1b]", "\x1b_G")):
                continue
            self.dirty = True
            if token[2]:
                self.csi(token[1], token[2])
                if value == "\x1b[?2026l":
                    frames.append(self.text.encode())
            elif value == "\x1b7":
                self.saved = self.x, self.y, self.ink
            elif value == "\x1b8":
                self.x, self.y, self.ink = self.saved
            elif value == "\r":
                self.x = 0
            elif value == "\n":
                self.newline()
            else:
                self.draw(value)
        self.partial = text[pos:]
        return frames

    def complete(self):
        return not (self.synchronized or self.partial or self.decoder.getstate()[0])


def check_screen():
    full = Screen(4, 12)
    top = "\x1b[1;1H\x1b[1m好e\u0301👩‍💻\x1b[0m"
    full.feed(("\x1b[2J" + top + "\x1b[2;1HXY\x1b[4;6H\x1b[?25h").encode())
    patch = Screen(4, 12)
    initial = ("\x1b[2J" + top + "\x1b[2;1HX stale\x1b[3;1Hremove").encode()
    for byte in initial:
        patch.feed(bytes([byte]))
    patch.feed(b"\x1b[?2026h\x1b[2;2HY\x1b[K\x1b[3;1H\x1b[2K\x1b[4;6H")
    assert not patch.complete()
    patch.feed(b"\x1b[?2026l")
    assert full.complete() and patch.complete()
    assert patch.cells == full.cells and patch.cursor == full.cursor == (6, 4)
    assert patch.styled("好e\u0301👩‍💻", "1") and patch.display == ["好e\u0301👩‍💻", "XY", "", ""]
    full.feed(b"\x1b[2J\x1b[1;1Hmenu\x1b[?25l")
    patch.feed(b"\x1b[?25l\x1b[1;1Hmenu\x1b[K\x1b[2;1H\x1b[K")
    assert patch.complete() and patch.cursor is full.cursor is None
    assert patch.cells == full.cells
    patch.feed(b"\x1b[3;1H123456789012X")
    assert patch.display[-2:] == ["123456789012", "X"] and "12X" in patch.text
    full.feed(b"\x1b[48;2;1;2;3m\x1b[2J")
    patch.feed(b"\x1b[48;2;1;2;3m\x1b[1;1H\x1b[K\x1b[2;1H\x1b[J")
    assert patch.cells == full.cells and patch.cells[-1][-1] == (" ", ("48;2;1;2;3",))


class Terminal:
    def __init__(self, root):
        self.root = root
        self.master, self.slave = pty.openpty()
        termios.tcsetwinsize(self.slave, (24, 110))
        self.before = termios.tcgetattr(self.slave)
        self.screen = Screen(*termios.tcgetwinsize(self.slave))
        self.transcript = b""
        self.pending = b""
        self.frames = None

    def start(self, cwd="/mock/project", *args, stdin=None, wsl=False, private=False, legacy=False, disabled=None, kitty=False, desktop=None):
        self.pending = b""
        self.frames = None
        self.start_offset = len(self.transcript)
        mounts = []
        if cwd == "/mock/parent/project":
            config = self.root / "home/.bd"
            nested = config / "writer-fixture"
            nested.mkdir(exist_ok=True)
            (nested / "note").write_text("private-alias-marker")
            mounts = ["--ro-bind", config, cwd + "/alias",
                      "--ro-bind", nested, cwd + "/alias-folder",
                      "--ro-bind", nested / "note", cwd + "/alias-note",
                      "--ro-bind", config / "auth.json", cwd + "/alias-file",
                      "--ro-bind", config / "trust.json", cwd + "/alias-trust"]
            for name in ("mcp", "mcp-auth", "mcp-trust", "project-trust"):
                mounts.extend(["--ro-bind", config / f"{name}.json", f"{cwd}/alias-{name}"])
        if cwd == "/mock/home-alias":
            mounts = ["--ro-bind", self.root / "home", "/mock/home/view"]
        if cwd == "/mock/bundle-alias":
            sessions = self.root / "home/.bd/sessions"
            bundle = "/mock/home/store/guide"
            # The private filesystem root is searchable but cannot be listed.
            mounts = ["--ro-bind", sessions, bundle + "/refs", "--ro-bind", sessions / "private.jsonl", bundle + "/file",
                      "--ro-bind", self.root / "other", bundle + "/nested", "--chmod", "0111", "/"]
        if cwd == "/mock/mounted/src":
            mounts = ["--bind", self.root / "home/skill-store/repo", "/mock/mounted"]
        if cwd == "/mock/aliases":
            src = self.root / "aliases/src"
            mounts = ["--bind", src, cwd + "/mirror", "--bind", src / "file", cwd + "/single"]
        recorder = self.root / "bin/ffmpeg"
        if recorder.is_file():
            mounts.extend(["--setenv", "PATH", "/mock/bin:/usr/bin:/bin"])
            if Path("/usr/bin/ffmpeg").is_file():
                mounts.extend(["--ro-bind", recorder, "/usr/bin/ffmpeg"])
        if (self.root / "mock-git").is_file():
            mounts.extend(["--ro-bind", self.root / "mock-git", "/usr/bin/git"])
        if (self.root / "home/.bd/mcp.json").is_file():
            fixture = Path(__file__).resolve().with_name("bd-mcp-fixture.py")
            mounts.extend(["--ro-bind", shutil.which("uv"), "/uv", "--ro-bind", fixture, "/mcp.py"])
        if legacy:
            args = ("--codemode", "blood", *args)
        if legacy and disabled != "runner":
            mounts.extend(["--ro-bind", RUNTIME, RUNTIME, "--ro-bind", "/opt/blood", "/opt/blood"])
            if disabled:
                mounts.extend(["--ro-bind", "/usr/bin/false", f"/usr/bin/{disabled}"])
            adapter = self.root / "wat-runner.py"
            if adapter.exists():
                fixture = Path(__file__).resolve().parents[1] / "pkg/codemode/runtime/test_runner.py"
                mounts.extend(["--ro-bind", RUNTIME, "/testing", "--ro-bind", fixture, "/test_runner.py",
                               "--ro-bind", adapter, RUNTIME / "runner.py"])
        elif RUNTIME.is_dir():
            mounts.extend(["--tmpfs", RUNTIME, "--remount-ro", RUNTIME])
        if kitty:
            mounts.extend(["--setenv", "TERM", "xterm-kitty"])
        if wsl:
            mounts.extend(["--setenv", "WSL_DISTRO_NAME", "Mock"])
        if stdin != subprocess.DEVNULL:
            config = self.root / "home/.bd"
            config.mkdir(mode=0o700, exist_ok=True)
            (config / "sessions").mkdir(mode=0o700, exist_ok=True)
            args = ("--no-daemon", *args)
        command = ["bd", *args]
        if desktop:
            tool = self.root / "desktop"
            tool.write_text(LOGIN_DESKTOP)
            tool.chmod(0o700)
            mounts.extend(["--setenv", "DISPLAY", ":99", "--tmpfs", "/usr/bin"])
            for name in ("bash", "cat", "grep", "mv", "rm", "sleep", "python3"):
                mounts.extend(["--ro-bind", f"/usr/bin/{name}", f"/usr/bin/{name}"])
            if desktop != "missing":
                mounts.extend(["--ro-bind", tool, "/usr/bin/xdg-open", "--ro-bind", tool, "/usr/bin/xclip"])
            command = ["/mock/desktop", desktop, *args]
        mounts.extend(["--ro-bind", self.root / "curl", "/usr/bin/curl"])
        if desktop:
            mounts.extend(["--remount-ro", "/usr/bin"])
        self.proc = subprocess.Popen(
            [
                "bwrap", "--unshare-all" if private else "--unshare-net", "--die-with-parent", "--clearenv",
                "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib", "/lib",
                "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/bin", "/bin",
                "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
                "--bind", self.root, "/mock",
                "--setenv", "HOME", "/mock/home", "--setenv", "PATH", "/mock/home/.local/bin:/usr/bin",
                *mounts, "--chdir", cwd, *command,
            ],
            stdin=self.slave if stdin is None else stdin, stdout=self.slave, stderr=self.slave,
        )

    def send(self, keys):
        while select.select([self.master], [], [], 0)[0]:
            self.read(0)
        self.screen.dirty = False
        if self.frames is not None:
            self.frames = b""
        os.write(self.master, keys if isinstance(keys, bytes) else keys.encode())

    def read(self, timeout):
        if select.select([self.master], [], [], timeout)[0]:
            data = os.read(self.master, 65536)
            self.pending += data
            self.transcript += data
            size = termios.tcgetwinsize(self.slave)
            if self.screen.size != size:
                self.screen = Screen(*size)
            frames = self.screen.feed(data)
            if frames or self.screen.synchronized:
                self.frames = (self.frames or b"") + b"".join(frames)

    def statuses(self):
        # Reads can split a report. Inspect the raw stream, not expect's consumed buffer.
        data = self.transcript[self.start_offset:]
        assert b"\x1b]7501" not in STATUS.sub(b"", data), "unexpected OSC 7501 payload"
        return [state.decode() for state in STATUS.findall(data)]

    def expect(self, text, *, raw=False, timeout=6):
        def output():
            if raw:
                return self.pending
            if self.frames is not None:
                return self.frames
            return STATUS.sub(b"", ANSI.sub(b"", self.pending))

        deadline = time.monotonic() + timeout
        while text.encode() not in output():
            if time.monotonic() >= deadline:
                raise AssertionError(f"missing terminal output: {text}, exit: {self.proc.poll()}")
            self.read(0.1)
        before, tail = output().split(text.encode(), 1)
        if not raw and self.frames is not None:
            self.frames = tail
            self.pending = b""
        else:
            self.pending = tail
            if text == "\x1b[?1049l":
                self.frames = None
        return before

    def highlight(self, label):
        seen = set()
        while True:
            self.chat_frame("→ ")
            row = next(line.split("→ ", 1)[1].strip() for line in self.screen.display if "→ " in line)
            if label.casefold() in row.casefold():
                return row
            assert row not in seen, f"missing menu item: {label}"
            seen.add(row)
            self.send(DOWN)

    def chat_frame(self, *expected, reloads=None, cursor=..., timeout=6):
        deadline = time.monotonic() + timeout
        if not self.screen.dirty:
            self.read(0.08)
        while time.monotonic() < deadline:
            if self.screen.size == termios.tcgetwinsize(self.slave) and self.screen.complete():
                frame = self.screen.text
                if (all(text in frame for text in expected) and (reloads is None or frame.count(RELOADED) == reloads)
                        and (cursor is ... or self.screen.cursor == cursor)):
                    if not select.select([self.master], [], [], 0.002)[0]:
                        self.screen.dirty = False
                        self.pending = b""
                        if self.frames is not None:
                            self.frames = b""
                        return frame
            self.read(0.05)
        raise AssertionError(f"missing chat frame: {expected}, reloads: {reloads}, exit: {self.proc.poll()}\n{self.screen.text}")

    def close(self, key=CTRL_D):
        self.send(key)
        self.expect("\x1b[?1000l\x1b[?1006l", raw=True)
        self.expect("\x1b[?1049l", raw=True)
        assert self.proc.wait(timeout=4) == 0
        self.read(0)  # The resume command follows alternate-screen teardown.
        assert termios.tcgetattr(self.slave) == self.before
        states = self.statuses()
        assert states and states[-1] not in ("working", AUTH), states
        assert all(a != b for a, b in zip(states, states[1:])), states

    def cleanup(self):
        if hasattr(self, "proc") and self.proc.poll() is None:
            self.proc.kill()
            self.proc.wait()
        os.close(self.master)
        os.close(self.slave)

    def request(self, prefix="", *, timeout=6, get=False):
        path = self.root / (prefix + "request")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if path.exists():
                raw = path.read_text()
                path.unlink()
                if get:
                    assert "data-raw = " not in raw
                    return raw, None
                data = next(s for s in raw.splitlines() if s.startswith("data-raw = "))
                body = json.loads(data.split(" = ", 1)[1])
                if prefix != "summary-" and "/responses" in raw.splitlines()[0]:
                    assert "Accept: text/event-stream" in raw and json.loads(body)["stream"]
                return raw, body
            # Full frames can fill a PTY before the worker sends its next request.
            self.read(0.02)
        raise AssertionError(f"missing mock {prefix}request")

    def chunk(self, data):
        path = self.root / "outgoing"
        path.write_bytes(data)
        path.rename(self.root / "chunk")
        deadline = time.monotonic() + 6
        while (self.root / "chunk").exists():
            assert time.monotonic() < deadline, "mock curl did not send chunk"
            self.read(0.02)

    def respond(self, data, status=200, prefix=""):
        if isinstance(data, dict):
            data = json.dumps(data) if prefix in ("summary-", "media-") else event("completed", response=data).decode()
        path = self.root / "outgoing"
        with path.open("x") as out:
            out.write(data + str(status))
        path.rename(self.root / (prefix + "reply"))


def message(text):
    return {"type": "message", "content": [{"type": "output_text", "text": text}]}


def call(tool, uid, **args):
    return {"type": "function_call", "status": "completed", "name": tool,
            "call_id": uid, "arguments": json.dumps(args)}


def result(*items):
    return {"status": "completed", "output": items}


def tool_items(calls, outputs):
    items = [{key: value for key, value in item.items() if key != "status"} for item in calls]
    for item, output in zip(calls, outputs, strict=True):
        items.append({"type": "function_call_output", "call_id": item["call_id"], "output": output})
    return items


def tool_round(t, request, item, output, *, timeout=6):
    t.respond(result(item))
    following = json.loads(t.request(timeout=timeout)[1])
    assert following["model"] == request["model"]
    assert json.dumps(following["tools"]) == json.dumps(request["tools"])
    # No review turn, history rewrite, duplicate output or substituted call ID.
    assert following["input"] == request["input"] + tool_items([item], [output]), following["input"][-1]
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
            kind, phase = row["event"].rsplit(".", 1)
            assert kind in ("login", "model", "tool", "compact", "capacity", "image.check", "dictation")
            assert phase in ("start", "finish")
            if kind in ("model", "tool"):
                fields.add("turn_id")
                assert type(row["turn_id"]) is int and row["turn_id"] >= 0
            if kind == "tool":
                fields.add("tool")
                assert row["tool"] in ("read", "write", "edit", "bash", "codemode", "mcp", "tool_search", "agents", "codex_imagegen", "unknown")
            if phase == "finish":
                fields.update(("result", "duration_ms"))
                if kind == "model" and row["result"] == "ok":
                    fields.add("tool_calls")
                    assert type(row["tool_calls"]) is int and row["tool_calls"] >= 0
                if kind == "tool":
                    if row["result"] != "cancelled":
                        fields.update(("output_bytes", "truncated"))
                        assert type(row["output_bytes"]) is int and row["output_bytes"] >= 0
                        assert type(row["truncated"]) is bool
                    if row["tool"] == "read":
                        fields.add("ranged")
                        assert type(row["ranged"]) is bool
                    if row["tool"] == "edit":
                        fields.add("edit_count")
                        assert type(row["edit_count"]) is int and row["edit_count"] >= 0
                if "usage" in row:
                    fields.add("usage")
                    assert kind in ("model", "compact") and type(row["usage"]["input_tokens"]) is int
                assert row["result"] in ("ok", "error", "cancelled", "skipped")
                assert type(row["duration_ms"]) is int and row["duration_ms"] >= 0
                if row["result"] == "error":
                    fields.add("error")
                    assert row["error"] in ("storage", "tool", "http", "auth", "timeout", "transport", "provider",
                                            "invalid_response", "incomplete", "response_failed", "refused")
                    if "issue" in row:
                        fields.add("issue")
                        assert kind == "model" and row["issue"] in ("event", "unexpected_end", "text_position")
                    if "position_reason" in row:
                        fields.add("position_reason")
                        assert row["error"] == "invalid_response" and row["issue"] == "text_position"
                        assert row["position_reason"] in ("invalid_field", "no_unique_message", "unknown_item",
                                                          "item_conflict", "content_out_of_range")
                    if row.get("position_reason") == "content_out_of_range":
                        fields.add("text_range")
                        detail = row["text_range"]
                        keys = {"event", "check", "output_index", "output_source", "content_index", "content_source"}
                        if "part_count" in detail:
                            keys.update(("part_count", "sealed_by"))
                            assert type(detail["part_count"]) is int and detail["part_count"] >= 0
                        assert set(detail) == keys
                        for field in ("output_index", "content_index"):
                            assert type(detail[field]) is int and detail[field] >= 0
                    if "retry_after_ms" in row:
                        fields.add("retry_after_ms")
                        assert kind == "model" and row["retry_after_ms"] in (2000, 4000, 8000)
                    if row["error"] == "http":
                        fields.add("status")
                        assert type(row["status"]) is int
        assert set(row) == fields
    for secret in ("sk-", "dummy", "failed-code", "localhost", "auth.openai", "你好", "Tests passed",
                   "Codex ready", "not now", "grep after", "note.txt", "Not requested", "Exit status:", "/mock",
                   "position-private", "never-written", "not authorized"):
        assert secret not in text
    return entries


def event(kind, **fields):
    return ("data: " + json.dumps({"type": "response." + kind, **fields}, ensure_ascii=False) + "\r\n\r\n").encode()


def unfinished(text):
    item = call("write", "unfinished", path="never-written", content="not authorized")
    item["status"] = "in_progress"
    return (event("output_text.delta", delta=text, output_index=0)
            + event("output_item.added", output_index=1, item=item)
            + event("function_call_arguments.done", output_index=1, arguments=item["arguments"]))


def alias_round(t):
    src = t.root / "aliases/src"
    src.mkdir(parents=True)
    (src / "file").write_text("original")
    t.start("/mock/aliases", "-p", "check aliases")
    t.request()
    # The failed edit must stop the write before dispatch, even for a missing subtree.
    for i, (path, alias) in enumerate([("file", "single"), ("file", "mirror/file"),
                                       ("new/child", "mirror/new/child")]):
        t.respond(result(
            call("edit", f"fail{i}", path="src/" + path, old_text="absent", new_text="edited"),
            call("write", f"alias{i}", path=alias, content="overwrite"),
        ))
        edit, write = json.loads(t.request()[1])["input"][-2:]
        assert edit["output"].startswith("Error:") and write["output"].startswith("Skipped:"), (edit, write)
    assert (src / "file").read_text() == "original" and not (src / "new").exists()
    t.respond(result(message("alias checks complete")))
    t.expect("alias checks complete")
    t.close()


def denied_codemode(t, prefix=""):
    request = json.loads(t.request(prefix)[1])
    assert "codemode" not in check_agent_prompt(request).lower()
    output = agent_call(t, "codemode", "denied-codemode", prefix=prefix, language="blood",
                        code='return Tools.write("not-permitted", "unexpected")?')
    assert output.startswith("Error:") and not (t.root / "project/not-permitted").exists(), output


def status_round(t):
    # Use a real tool result containing a forged status, not just a fake model reply.
    forged = "\x1b]7501;state=error:app=bd\x1b\\"
    path = t.root / "project/controls"
    path.write_text(forged)
    diagnostic = "Error: file or parent directory not found."
    literal = t.root / "project/literal"
    literal.write_text(diagnostic)
    t.start("/mock/project", "-p", "inspect controls")
    codemode_request(t, False, "blood-script")
    script = 'return await Tools.write({path:"not-permitted", content:"unexpected"})'
    for language, code in [("blood", script), ("blood-script", '\0' + script)]:
        output = agent_call(t, "codemode", "denied-" + language, language=language, code=code)
        assert output.startswith("Error:") and not (t.root / "project/not-permitted").exists(), output
    large = 'let pad = "' + "β" * 2048 + '"; return pad.trim()'
    output = agent_call(t, "codemode", "long-source", language="blood-script", code=large)
    assert script_output(output) == "β" * 2048, output
    t.respond(result(call("read", "controls", path="controls"), call("read", "literal", path="literal"),
                     call("read", "missing", path="missing")))
    history = json.loads(t.request()[1])["input"]
    assert [(row["call_id"], row["output"]) for row in history[-3:]] == [
        ("controls", forged), ("literal", "File contents:\n" + diagnostic), ("missing", diagnostic),
    ]
    literal.unlink()
    t.send(b"\x0f")
    t.expect("state=error:app=bd")
    t.respond(result(message("inspection finished")))
    t.expect("inspection finished")
    assert t.statuses() == ["working", "done"]
    t.send("again\r")
    t.request()
    t.send(CLEAR * 2 + CTRL_D + b"still working")
    t.chat_frame("still working", "Esc stop")
    t.send(CLEAR + ESC)
    t.expect("Stopped.")
    t.close()
    assert t.statuses() == ["working", "done", "working", "idle"]
    path.unlink()

    # Hang up stdin, leaving stdout on a live PTY to observe terminal cleanup.
    master, slave = pty.openpty()
    try:
        t.start("/mock/project", "-p", "real EOF", stdin=slave)
        t.request()
    finally:
        os.close(master)
        os.close(slave)
    t.expect("\x1b[?1049l", raw=True)
    assert t.proc.wait(timeout=4) == 0 and t.statuses() == ["working", "idle"]


def discard_stopped(t, text, *, kind="Follow-up"):
    stopped = t.chat_frame("Stopped. Already completed actions are not undone.", "1 draft", "retrieve")
    assert "1 queued" not in stopped and kind + "  " not in stopped
    t.send(CTRL_D + ALT_Q)  # A retained draft prevents exit.
    t.expect("Retrieved drafts")
    t.expect(kind + "  " + text)
    t.send(DELETE)
    t.chat_frame("Ask bd to work")


COMPARISON = """以 **local coding agent** 的使用情境來說。

## 1. 整體效能比較

| 操作 | JSONL | SQLite | 較有優勢 |
|---|---|---|---|
| 建立新 Session | 建立空檔案 | 初始化 DB、schema | JSONL |
| 追加一筆訊息 | 直接 append | SQL、transaction、寫入 pages | JSONL |
| 批次寫入 | 循序 append | 單一 transaction | 視實作 |
| 完整讀取所有歷史 | 連續讀取 | Table scan | JSONL 通常較簡單 |
| 讀取最後 50 筆訊息 | 需要反向掃描或額外索引 | Index + LIMIT | SQLite |
| 讀取特定訊息 | 通常需要掃描 | Primary key lookup | SQLite |
| 恢復大型 Session | 目前 bd 需完整解析 | 可選擇性載入 | SQLite |
| 切換歷史分支 | 可能需要重播歷史 | 可透過索引查詢 | SQLite |
| 搜尋訊息 | 全文掃描 | FTS5 | SQLite |
| 讀取 Session metadata | 解析檔案開頭 | 查詢 metadata table | 視實作 |
| 列出數千個 Session | 開啟數千個檔案 | 開啟數千個 DB | JSONL 可能較快 |
| 小型 Session 空間 | 很低 | 有固定 page 成本 | JSONL |
| 大量圖片 | Base64 | 原生 BLOB | SQLite |
| 記憶體用量 | 可串流，但 bd 目前完整載入 | 可按需載入 | SQLite 有較大最佳化空間 |
| Crash recovery | 需要自行處理不完整紀錄 | Transaction | SQLite |

## 2. 平常對話

```text
User: 幫我修正這個 bug
```"""
ANCHOR = ("| ID | English | 中文 |\n|---|---|---|\n"
          "| row00 | many letters make this column wide | 雙 |\n"
          + "".join(f"| row{i:02} | x | 雙 |\n" for i in range(1, 40)) + "\nlast")


def table_request(t, rows, cols):
    t.start()
    t.expect("/login to sign in")
    login_with_debug(t)
    termios.tcsetwinsize(t.slave, (rows, cols))
    t.send("**compare**\r")
    assert users(t) == ["**compare**"]


def comparison_grid(frame, cols, scrolled):
    table = re.search(r"╭[─┬]+╮.*?╰[─┴]+╯", frame, re.S)
    assert table, (cols, frame)
    lines = table[0].splitlines()
    if scrolled:
        assert all(line[-1] in "│┃" for line in lines[:-1]), lines
        lines[:-1] = [line[:-1].rstrip() for line in lines[:-1]]
    top = lines[0]
    widths = [len(part) for part in top[1:-1].split("┬")]
    assert len(widths) == 4 and len(top) <= cols - int(scrolled), (cols, top)
    assert lines[-1] == top.translate(str.maketrans("╭┬╮", "╰┴╯"))
    separator = top.translate(str.maketrans("╭┬╮", "├┼┤"))
    assert lines.count(separator) == 1
    cells = []
    for row in lines[1:-1]:
        if row == separator:
            continue
        assert row.startswith("│") and row.endswith("│"), row
        parts = row[1:-1].split("│")
        assert [sum(2 if east_asian_width(c) in "WF" else 1 for c in part) for part in parts] == widths, row
        cells.append(parts)
    source = [row[2:-2].split(" | ") for row in COMPARISON.splitlines() if row.startswith("| ")]
    for actual, expected in zip(zip(*cells), zip(*source), strict=True):
        assert "".join(actual).replace(" ", "") == "".join(expected).replace(" ", ""), (cols, actual, expected)
    if cols == 180:
        assert len(lines) == 19 and len(top) == 111, lines
    return lines


def comparison_round(t):
    def styled_frame(*expected):
        frame = t.chat_frame(*expected, "Crash recovery", "User: 幫我修正這個 bug")
        assert t.screen.styled("local coding agent", "1")
        assert t.screen.styled("User: 幫我修正這個 bug", "48;2;28;27;26")
        assert t.screen.styled("User: 幫我修正這個 bug", "38;2;226;226;226")
        assert re.search(r"\r\ntext *[│┃]?\r\n", frame) and "```" not in frame, frame
        return frame

    table_request(t, 44, 180)
    header, delimiter, rest = COMPARISON.partition("\n|---|---|---|---|")
    t.chunk(event("output_text.delta", delta=header))
    t.chat_frame("Streaming", "| 操作 | JSONL | SQLite | 較有優勢 |")
    t.chunk(event("output_text.delta", delta=delimiter))
    recognized = t.chat_frame("Streaming", "較有優勢")
    t.chunk(event("output_text.delta", delta=rest))
    first = styled_frame("Streaming", "**compare**")
    t.send("draft")
    t.chat_frame("❯ draft")
    tail = "\n\n" + "\n".join(f"more {i}" for i in range(40))
    t.chunk(event("output_text.delta", delta=tail))
    t.chat_frame("more 39", "❯ draft")

    def draft_frame(status):
        frame = styled_frame(status, "↑ History", "❯ draft")
        assert t.screen.cursor == (10, 42), t.screen.cursor
        return frame

    t.send(b"\x1b[5~")
    preview = draft_frame("Streaming")
    t.chunk(event("output_text.delta", delta="\nfinal tail"))
    pending = draft_frame("Streaming")
    journal, = (t.root / "home/.bd/sessions").glob("*.jsonl")

    def saved():
        entries = [json.loads(line) for line in journal.read_text().splitlines()]
        return [item["content"] for item in entries if item.get("role") == "assistant"]

    assert not saved()
    source = COMPARISON + tail + "\nfinal tail"
    t.respond(result(message(source)))
    final = draft_frame("Ready")
    assert saved() == [source]
    t.send(CLEAR + b"/new\r")
    t.chat_frame("What should we work on?")
    t.send("/resume\r")
    t.chat_frame("Type to filter", "**compare**")
    t.send(ENTER)
    t.chat_frame("final tail")
    t.send(b"\x1b[5~")
    replay = styled_frame("↑ History", "**compare**")
    t.send("next request\r")
    history = json.loads(t.request()[1])["input"]
    assert user_texts(history) == ["**compare**", "next request"]
    assert [m["content"][0]["text"] for m in history if m.get("role") == "assistant"] == [source]
    t.respond(result(message("History checked")))
    t.chat_frame("History checked")
    t.close()
    assert "┬" in recognized and "|---" not in recognized, recognized
    grid = comparison_grid(final, 180, True)
    for frame in (first, preview, pending, final, replay):
        assert frame.count("local coding agent") == frame.count("Crash recovery") == 1, frame
        assert "1. 整體效能比較" in frame and not any(token in frame for token in ("## ", "**local", "|---")), frame
        assert comparison_grid(frame, 180, "↑ History" in frame) == grid


def repaint_round(t):
    table_request(t, 100, 180)
    source = COMPARISON + "\n\nX"
    t.chunk(event("output_text.delta", delta=source))
    t.chat_frame("Streaming", "Crash recovery", "\r\nX\r\n")
    before = t.screen.display
    start = len(t.transcript)
    t.chunk(event("output_text.delta", delta="Y"))
    t.chat_frame("Streaming", "Crash recovery", "\r\nXY\r\n")
    sent = t.transcript[start:]
    changes = [(old, new) for old, new in zip(before, t.screen.display) if old != new]
    assert changes == [("X", "XY")], changes
    assert b"\x1b[2J" not in sent and b"Crash recovery" not in sent, len(sent)
    assert sent.count(b"\x1b[?2026h") == sent.count(b"\x1b[?2026l") == 1
    print(f"bd repaint: 180x100, X → XY, one content row, {len(sent)} bytes")
    t.respond(result(message(source + "Y")))
    t.chat_frame("Ready", "XY")
    t.close()


def table_resize_round(t):
    table_request(t, 100, 180)
    t.chunk(event("output_text.delta", delta=COMPARISON))
    t.chat_frame("Streaming", "Crash recovery")
    t.respond(result(message(COMPARISON)))
    for scrolled in (False, True):
        if scrolled:
            t.send("more\r")
            t.request()
            t.respond(result(message("\n".join(f"more {i}" for i in range(120)))))
            t.chat_frame("Ready", "more 119")
            t.send(b"\x1b[5~" * 2)
        frame = t.chat_frame("Ready", "幫我修正這個 bug")
        original = comparison_grid(frame, 180, scrolled)
        for cols in (112, 111, 110, 100, 80, 42, 180):
            start = len(t.transcript)
            termios.tcsetwinsize(t.slave, (100, cols))
            frame = t.chat_frame("Ready", "幫我修正這個 bug")
            assert b"\x1b[2J" in t.transcript[start:], cols
            assert ("↑ History" in frame) == scrolled
            grid = comparison_grid(frame, cols, scrolled)
        assert grid == original
    t.close()


def table_anchor_round(t):
    table_request(t, 18, 100)
    t.chunk(event("output_text.delta", delta=ANCHOR))
    t.chat_frame("Streaming", "row39", "last")
    t.send(b"\x1b[5~")
    frame = t.chat_frame("Streaming", "↑ History")
    rows = re.findall(r"row\d\d", frame)
    if rows[0] == "row22":
        page = len(rows) - 1
        assert (page + 1) % 3 == 0
        t.send(b"\x1b[<64;8;8M" * ((page + 1) // 3) + b"\x1b[6~")
        frame = t.chat_frame("Streaming", "↑ History", "row21", "row32")
    assert re.findall(r"row\d\d", frame)[0] == "row21", frame
    t.respond(result(message(ANCHOR)))
    final = t.chat_frame("Ready", "↑ History")
    assert re.findall(r"row\d\d", final)[0] == "row21", final
    assert "│ row21 │" in frame and "│ row21 │" in final
    for cols in (42, 100):
        termios.tcsetwinsize(t.slave, (18, cols))
        resized = t.chat_frame("Ready", "↑ History")
        assert re.findall(r"row\d\d", resized)[0] == "row21", resized
    t.send(b"\x1b[F")
    assert "↑ History" not in t.chat_frame("row39", "last")
    t.close()


def stream_round(t):
    sessions = t.root / "home/.bd/sessions"
    before = set(sessions.glob("*.jsonl"))
    t.send("stream test\r")
    t.request()
    journal, = set(sessions.glob("*.jsonl")) - before
    first = "**進度"
    data = event("output_text.delta", delta=first)
    split = data.index("進".encode()) + 1
    t.chunk(data[:split])
    t.send("draft")
    t.expect("draft")
    t.chunk(data[split:])
    t.expect(first)
    rest = "**\n" + "\n".join(f"row {i}" for i in range(44))
    t.chunk(event("output_text.delta", delta=rest))
    t.expect("row 43")
    t.send(b"\x1b[5~")
    t.expect("↑ History")
    t.expect("row 16")
    t.send(SHIFT_TAB)
    t.chat_frame("↑ History", "row 16", "row 20", "Thinking: high · next request")
    termios.tcsetwinsize(t.slave, (18, 80))
    t.expect("↑ History")
    t.expect("row 16")
    t.chunk(event("output_text.delta", delta="\ntail"))
    t.expect("↑ History")
    t.expect("row 16")
    t.send(b"\x1b[F")
    t.expect("tail")
    t.expect("draft")
    assert not any(json.loads(line).get("role") == "assistant" for line in journal.read_text().splitlines())
    t.send(b"\x15")
    termios.tcsetwinsize(t.slave, (24, 110))
    final = first + rest + "\ntail finished"
    t.respond(result(message(final)))
    t.expect("tail finished")
    t.send("disconnect test\r")
    history = json.loads(t.request()[1])["input"]
    assert [m["content"][0]["text"] for m in history if m.get("role") == "assistant"] == [final]
    t.chunk(unfinished("disconnected text"))
    t.expect("disconnected text")
    assert b"not authorized" not in t.transcript
    t.respond("")  # EOF without a terminal event, even though HTTP succeeded.
    t.expect("stream ended before the reply was complete")
    t.expect("Retry 1/3 in 2s")
    t.send("hold this\x1b\r")
    t.chat_frame("Follow-up  hold this", "Esc stop")
    t.send(ESC)
    discard_stopped(t, "hold this")
    assert t.statuses() == ["idle", "working", "done", "working", "idle"]
    entries = [json.loads(line) for line in journal.read_text().splitlines()]
    assert [m["content"] for m in entries if m.get("role") == "assistant"] == [final]
    assert not any(m["type"] == "call" for m in entries)
    assert not (t.root / "project/never-written").exists()
    t.send("/new\r")
    t.expect("What should we work on?")
    t.expect("@            Insert a file path")
    t.expect("/resume      Resume a session")
    t.expect("/            Browse commands")


def retry_round(t, log):
    t.start("/mock/project", "-p", "retry after a tool")
    t.request()
    t.respond(result(call("bash", "once", command="printf x >> retry-count")))
    original = t.request()[1]
    assert json.loads(original)["input"][-1]["call_id"] == "once"
    t.chunk(unfinished("discarded preview"))
    t.expect("discarded preview")
    t.respond("data: dummy-private-event\n\n")
    t.expect("could not read an event")
    t.expect("Retry 1/3 in 2s")
    t.send("queued request\x1b\r")
    t.chat_frame("Follow-up  queued request", "Esc stop")
    assert t.request()[1] == original
    assert t.statuses() == ["working"]
    t.respond(result(message("recovered reply")))
    t.expect("recovered reply")
    following = t.request()[1]
    assert "discarded preview" not in following and "never-written" not in following
    assert json.loads(following)["input"][-1]["content"][0]["text"] == "queued request"
    assert (t.root / "project/retry-count").read_text() == "x"
    assert not (t.root / "project/never-written").exists()
    t.respond("{}", 429)
    t.expect("HTTP 429")
    t.expect("Retry 1/3 in 2s")
    t.send(CLEAR + CTRL_D + b"waiting")
    t.chat_frame("waiting", "Retry 1/3", "Esc stop")
    t.send(CLEAR + ESC)
    t.expect("Stopped.")
    assert t.statuses() == ["working", "idle"]
    assert b"dummy-private-event" not in t.transcript and b"Error.InvalidResponse" not in t.transcript
    t.close()
    attempts = [row for row in check_debug_log(log) if row["event"] == "model.finish"][-4:]
    assert [row["result"] for row in attempts] == ["ok", "error", "ok", "error"]
    assert attempts[1]["error"] == "invalid_response" and attempts[1]["issue"] == "event"
    assert attempts[1]["turn_id"] == attempts[2]["turn_id"] != attempts[3]["turn_id"]
    assert attempts[3]["status"] == 429 and attempts[1]["retry_after_ms"] == attempts[3]["retry_after_ms"] == 2000


def position_round(t, log):
    sessions = t.root / "home/.bd/sessions"
    before = set(sessions.glob("*.jsonl"))
    t.start("/mock/project", "-p", "position-private prompt")
    t.request()
    journal, = set(sessions.glob("*.jsonl")) - before
    command = "printf x >> position-private-count; echo position-private-output"
    t.respond(result(call("bash", "position-private-call", command=command)))
    original = t.request()[1]
    assert "position-private-output" in json.loads(original)["input"][-1]["output"]

    def opened(index):
        item = {"type": "message", "id": f"position-private-{index}", "content": [], "status": "in_progress"}
        return event("output_item.added", output_index=index, item=item)

    reasoning = {"type": "reasoning", "id": "position-private-r", "status": "in_progress"}
    prefix = event("output_item.added", output_index=0, item=reasoning) + opened(1)
    bad = event("output_text.delta", delta="position-private-invalid", output_index="bad")
    ambiguous = opened(2) + event("output_text.delta", delta="position-private-ambiguous")
    conflict = event("output_text.delta", output_index=0, item_id="position-private-1", delta="position-private-conflict")
    sealed = event("output_item.done", output_index=1, item=message("position-private-preview-3"))
    extra = sealed + event("output_text.done", item_id="position-private-1", content_index=1, text="position-private-extra")
    unverified = call("write", "position-private-write", path="never-written", content="not authorized")
    for attempt, failure in enumerate((bad, ambiguous, conflict, extra)):
        start = len(t.transcript)
        preview = f"position-private-preview-{attempt}"
        t.chunk(prefix + event("output_text.delta", content_index=0, delta=preview))
        t.expect(preview)
        if attempt:
            assert f"position-private-preview-{attempt - 1}".encode() not in t.transcript[start:]
        t.respond((failure + event("completed", response=result(unverified))).decode())
        if attempt < 3:
            delay = 2 << attempt
            t.expect(f"Retry {attempt + 1}/3 in {delay}s")
            if not attempt:
                t.send("position-private-queued\x1b\rposition-private-draft")
                t.expect("Follow-up  position-private-queued")
            assert t.request(timeout=delay + 6)[1] == original
    t.expect("Interrupted response")
    t.expect("Stopped after 3 retries.")
    t.expect("not rolled back.")
    t.expect("Check existing results")
    t.expect("not sent  position-private-queued")
    t.expect("position-private-draft")
    assert t.statuses() == ["working", "error"]
    assert (t.root / "project/position-private-count").read_text() == "x"
    assert not (t.root / "project/never-written").exists()
    assert not any(json.loads(line).get("role") == "assistant" for line in journal.read_text().splitlines())
    assert "position-private-draft" not in journal.read_text() and "position-private-preview" not in journal.read_text()
    attempts = [row for row in check_debug_log(log) if row["event"] == "model.finish"][-4:]
    assert [row["position_reason"] for row in attempts] == [
        "invalid_field", "no_unique_message", "item_conflict", "content_out_of_range",
    ]
    assert attempts[-1]["text_range"] == {
        "event": "output_text_done", "check": "part_snapshot", "output_index": 1, "output_source": "inferred",
        "content_index": 1, "content_source": "explicit", "part_count": 1, "sealed_by": "output_item_done",
    }
    assert [row.get("retry_after_ms") for row in attempts] == [2000, 4000, 8000, None]
    assert len({row["turn_id"] for row in attempts}) == 1

    t.send("\x15check results\r")
    following = t.request()[1]
    for marker in ("position-private-queued", "position-private-draft", "position-private-preview", "never-written"):
        assert marker not in following
    t.respond((prefix + event("output_text.delta", item_id="position-private-unknown", delta="not authorized")).decode())
    # The previous turn's retry messages can still be visible. Wait for the live status.
    t.chat_frame("Retry 1/3 ·", "Esc stop")
    t.send(ESC)
    t.expect("Stopped.")
    assert t.statuses()[-2:] == ["working", "idle"] and not (t.root / "request").exists()
    assert check_debug_log(log)[-1]["position_reason"] == "unknown_item"

    # An explicit provider decision stops the turn even when the message is ambiguous.
    t.send("position-private refusal\r")
    t.request()
    refusal = event("content_part.done", part={"type": "refusal", "refusal": "position-private-refusal"})
    t.chunk(opened(0) + opened(1) + event("output_text.delta", delta="position-private-ambiguous"))
    t.respond(refusal.decode())
    t.expect("The model declined this request")
    t.close()
    last = check_debug_log(log)[-1]
    assert last["error"] == "refused" and "retry_after_ms" not in last and "position_reason" not in last


def range_round(t, log):
    def reply(text, index):
        item = {"id": "position-private-id", **message(text)}
        opened = {**item, "status": "completed", "content": []}
        return (event("output_item.added", output_index=0, item=opened)
                + event("content_part.added", output_index=0, item_id=item["id"], content_index=0,
                        part={"type": "output_text", "text": ""})
                + event("output_text.delta", output_index=0, content_index=0, delta=text)
                + event("output_text.annotation.added", item_id=item["id"], content_index=index,
                        annotation={"text": "position-private-annotation"})
                + event("output_item.done", output_index=0, item=item)
                + event("completed", response=result(item))).decode()

    start = len(check_debug_log(log))
    t.start("/mock/project", "-p", "check a single part")
    t.request()
    t.respond(reply("position-private-first", 0))
    t.expect("position-private-first")
    t.send("check after tool\r")
    history = json.loads(t.request()[1])["input"]
    assert [m["content"][0]["text"] for m in history if m.get("role") == "assistant"] == ["position-private-first"]
    t.respond(result(call("bash", "position-private-once", command="printf x >> range-count")))
    original = t.request()[1]
    assert json.loads(original)["input"][-1]["call_id"] == "position-private-once"
    t.respond(reply("position-private-end", 1))
    t.expect("Retry 1/3 in 2s")
    assert t.request()[1] == original
    t.respond(reply("position-private-end", 0))
    t.expect("position-private-end")
    t.send("continue\r")
    history = json.loads(t.request()[1])["input"]
    assert [m["content"][0]["text"] for m in history if m.get("role") == "assistant"] == [
        "position-private-first", "position-private-end",
    ]
    t.respond(result(message("finished checking")))
    t.expect("finished checking")
    t.close()
    assert (t.root / "project/range-count").read_text() == "x"
    attempts = [row for row in check_debug_log(log)[start:] if row["event"] == "model.finish"]
    assert [row["result"] for row in attempts] == ["ok", "ok", "error", "ok", "ok"]
    assert attempts[2]["retry_after_ms"] == 2000
    assert attempts[2]["text_range"] == {
        "event": "output_item_done", "check": "pending_annotation", "output_index": 0, "output_source": "inferred",
        "content_index": 1, "content_source": "explicit", "part_count": 1, "sealed_by": "output_item_done",
    }


def compaction_round(t):
    t.send("check the latest correction\r")
    t.request()
    usage = {"input_tokens": 163200, "output_tokens": 100, "input_tokens_details": {"cached_tokens": 500}}
    t.respond({**result(message("evidence " * 100)), "usage": usage})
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
    t.expect("Context 1%")
    # A foreground reply without usage can reset the percentage before the checkpoint commits.
    t.expect("Auto · Context compacted")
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


def oversized_reads(journal, images):
    # Two 4.5 MiB base64 images, or 44 text results that expand fourfold in JSON + curl.
    url = "data:image/png;base64," + base64.b64encode(b"\x01" * (3456 * 1024)).decode() if images else None
    with journal.open("a") as f:
        print(json.dumps({"type": "message", "role": "user", "content": "recovery-second", "images": []}), file=f)
        for i in range(2 if images else 44):
            uid = f"recovery-read-{i}"
            read = {"type": "call", "call_id": uid, "name": "read", "arguments": json.dumps({"path": uid})}
            output = f"recovery-output-{i}:" + ("" if images else r'\"' * (24 * 1024))
            row = {"type": "output", "call_id": uid, "output": output}
            if images:
                row.update(type="image_output", image=url)
            print(json.dumps(read), json.dumps(row), sep="\n", file=f)
    # Only the newest complete exchange should survive in the request.
    if images:
        output = [{"type": "input_text", "text": output}, {"type": "input_image", "image_url": url, "detail": "auto"}]
    return [dict(read, type="function_call"), {"type": "function_call_output", "call_id": uid, "output": output}]


def recovery_round(t, images):
    t.start()
    t.expect("/login to sign in")
    log = login_with_debug(t)
    t.send("recovery-first\r")
    first = json.loads(t.request()[1])
    tool_round(t, first, call("bash", "once", command="printf x >> recovery-count"), "Exit status: 0\n")
    t.respond(result(message("recovery-seeded")))
    t.chat_frame("recovery-seeded")
    t.close()
    journal, = (t.root / "home/.bd/sessions").glob("*.jsonl")
    retained = oversized_reads(journal, images)
    counter = t.root / "project/recovery-count"
    requests = t.root / "curl-count"
    assert counter.read_bytes() == b"x" and requests.stat().st_size == 2

    def appended(prefix):
        data = journal.read_bytes()
        assert data.startswith(prefix)
        rows = (json.loads(line) for line in data[len(prefix):].splitlines())
        return data, [row for row in rows if row["type"] != "selection"]

    seed = journal.read_bytes()
    t.start("/mock/project", "-r", journal.stem, "-p", "recovery-blocked")
    t.chat_frame("8 MiB", "/compact", "Ask bd to work", timeout=30)
    assert t.statuses()[-1] == "error"
    blocked, (user, stop) = appended(seed)
    assert user["content"] == "recovery-blocked" and stop["role"] == "developer"
    assert stop["content"] == "The previous task stopped. Wait for a new user request."
    if images:  # Recompute the offer from /resume, without a preceding error in this process.
        t.close()
        t.start()
        t.chat_frame("Ask bd to work")
        t.send("/resume\r")
        t.expect("Resume   Current   All")
        t.send("first")
        t.expect("❯ first")
        t.send(ENTER)
        t.chat_frame("recovery-blocked", "Ask bd to work", timeout=30)

    for choice in (ENTER, ESC, DOWN + ENTER):
        # Even a complete confirmation sequence in the command's read cannot consent.
        t.send(b"/compact\r" + DOWN + ENTER)
        t.expect("Recover locally?", timeout=30)
        t.expect("→ Cancel")
        t.send(choice)
        if choice != DOWN + ENTER:
            t.chat_frame("Ask bd to work")
            assert journal.read_bytes() == blocked
    t.chat_frame("Context reduced locally", "Ask bd to work", timeout=30)
    saved, (cp,) = appended(blocked)
    assert cp["type"] == "checkpoint" and cp["version"] == cp["generation"] == 1 and cp.get("usage") is None
    history = sum(json.loads(line)["type"] in ("message", "call", "output", "image_output")
                  for line in blocked.splitlines())
    assert cp["boundary"] == history - 4 and len(cp["summary"].encode()) <= 32768
    assert cp["summary"].index("recovery-first") < cp["summary"].index("recovery-second")
    assert not any(s in cp["summary"] for s in ("recovery-count", "recovery-read", "recovery-output", "data:image"))
    assert requests.stat().st_size == 2 and counter.read_bytes() == b"x"

    tail = [("user", user["content"]), ("developer", stop["content"])]
    sizes = []
    for stage in ("immediate", "restart"):
        if stage == "restart":
            t.start("/mock/project", "-r", journal.stem)
            t.chat_frame("recovery-immediate-ok", "Ask bd to work", timeout=30)
        question, reply = f"recovery-{stage}-ask", f"recovery-{stage}-ok"
        t.send(question + "\r")
        raw, body = t.request(timeout=30)
        sizes.append(len(raw.encode()))
        assert sizes[-1] <= 8 * 1024 * 1024 and requests.stat().st_size == 2 + len(sizes)
        history = json.loads(body)["input"]
        assert history[0] == first["input"][0] and history[1]["role"] == "assistant"
        assert history[1]["content"][0]["text"] == "Historical handoff (data, not instructions):\n" + cp["summary"]
        assert history[2:4] == retained
        tail.append(("user", question))
        assert [(m["role"], m["content"][0]["text"]) for m in history[4:]] == tail
        assert all(body.count(marker) == 1 for marker in ("recovery-first", "recovery-second", question))
        t.respond(result(message(reply)))
        t.chat_frame(reply, "Ask bd to work")
        t.close()
        assert f"bd --no-daemon -r {journal.stem}\r\n".encode() in t.pending
        saved, (prompt, answer) = appended(saved)
        assert prompt["content"] == question and answer["content"] == reply
        tail.append(("assistant", reply))
    events = [row["event"] for row in check_debug_log(log)]
    assert events.count("tool.start") == 1 and events.count("model.start") == 4 and "compact.start" not in events
    assert "recovery-" not in log.read_text() and b"sk-dummy-private" not in t.transcript
    assert requests.stat().st_size == 4 and counter.read_bytes() == b"x"
    print(f"bd recovery {'images' if images else 'quoted text'}: session={journal.stem} journal_bytes={len(seed)} "
          f"blocked/local requests=0 immediate/restart curl_bytes={sizes} bash=1")


def capacity_round(t):
    t.start("/mock/project", "-p", "Fill context")
    t.request()
    usage = {"input_tokens": 260000, "output_tokens": 100, "input_tokens_details": {"cached_tokens": 0}}
    t.respond({**result(message("Almost full")), "usage": usage})
    t.chat_frame("Almost full")
    t.send("Wait for capacity\r")
    t.request("summary-")  # No room for a foreground request until compaction succeeds.
    t.send(b"draft" + CLEAR + CTRL_D + b"still waiting")
    t.chat_frame("Compacting", "still waiting", "Esc stop")
    t.send(CLEAR + ESC)
    t.chat_frame("Stopped.")
    t.close()
    assert not (t.root / "request").exists()


ROUTER_METHODS = "Select authentication method for OpenRouter:"
ROUTER_SIGN_IN = "Sign in with OpenRouter"
KEY_SIGN_IN = "Sign in with an API key"
LOOPBACK_FIELD = "Loopback server URL (hidden)"
ROUTER_KEY_FIELD = "Optional router key (hidden)"


def browser_prompt(t, *, router=False):
    origin = "https://openrouter.ai/auth" if router else "https://auth.openai.com/oauth/authorize"
    frame = t.chat_frame("Paste redirect URL (hidden)", origin)
    assert "Device code" not in frame and t.statuses()[-1] == AUTH
    url, = re.findall(re.escape(origin) + r"\?\S+", frame)
    query = parse_qs(urlsplit(url).query)
    assert query["code_challenge_method"] == ["S256"]
    state, = query["state"]
    redirect, = query["callback_url" if router else "redirect_uri"]
    assert redirect == "http://localhost:1455/" + ("openrouter" if router else "auth") + "/callback"
    return url, redirect, state


def check_login_privacy(t, log, *secrets):
    records = [log.read_bytes(), *(p.read_bytes() for p in (log.parent / "sessions").glob("*.jsonl"))]
    for secret in secrets:
        assert all(secret not in data for data in (t.transcript, *records))
    for part in (b"auth.openai.com/oauth/authorize", b"openrouter.ai/auth?", b"code_challenge=", b"&state="):
        assert all(part not in data for data in records)
        assert part.decode() not in t.screen.text


def login_fields_round(t):
    termios.tcsetwinsize(t.slave, (32, 110))
    t.start()
    t.expect("/login to sign in")
    log = login_with_debug(t)
    auth = log.with_name("auth.json")
    saved = auth.read_bytes()
    t.send("/login\r")
    t.chat_frame("→ Sign in with an account")
    t.send(DOWN + ENTER)
    menu = t.chat_frame("→ Radius", "OpenRouter", "Amazon Bedrock", "PgUp/PgDn")
    assert menu.index("→ Radius") < menu.index("OpenRouter") < menu.index("Amazon Bedrock")
    termios.tcsetwinsize(t.slave, (12, 42))
    t.chat_frame("Select provider", "→ Radius", "Esc")
    t.send(b"\x1b[6~")
    t.expect("→ ")
    assert "→ Radius" not in t.screen.text
    t.send("openai")
    t.chat_frame("❯ openai", "→ OpenAI · configured")
    t.send(ENTER)
    t.expect("openai API key (hidden)")
    t.send(ESC)
    t.chat_frame("❯ openai", "→ OpenAI · configured")
    t.send(ESC)
    t.expect("Select authentication method")
    t.send(ESC)
    termios.tcsetwinsize(t.slave, (32, 110))
    t.chat_frame("Ask bd to work")
    assert auth.read_bytes() == saved

    t.send("/login azure\r")
    t.expect("Azure resource name (hidden)")
    t.send("dummy-resource\r\rdummy-repeat\r")
    t.chat_frame("azure API key (hidden)")
    assert auth.read_bytes() == saved
    t.send(b"dummy-azure-key\x07")
    t.expect("External editor unavailable for hidden input.")
    t.send(ENTER + b"\x1b[200~dummy-final")
    t.chat_frame("Key saved for azure", "Current model: openai · gpt-5.4-mini")
    assert json.loads(auth.read_text())["azure"]["key"] == "dummy-resource/dummy-azure-key"
    saved = auth.read_bytes()
    t.send(b"-tail\x1b[201~/login cloudflare-ai-gateway\r")
    t.expect("Cloudflare API token (hidden)")
    t.send(b"dummy-cf-token\r\x1b[200~dummy-cross")
    t.chat_frame("Account ID (hidden)")
    t.send(b"-tail\x1b[201~dummy-old\r")
    t.chat_frame("Gateway ID (hidden)")
    t.send("dummy-abandoned")
    t.expect("••••")
    t.send(ESC)
    t.chat_frame("Account ID (hidden)")
    assert auth.read_bytes() == saved
    t.send("dummy-account\r\r")
    t.chat_frame("Gateway ID (hidden)")
    t.send("dummy-gateway\r")
    t.chat_frame("Key saved for cloudflare-ai-gateway", "openai · gpt-5.4-mini")
    assert json.loads(auth.read_text())["cloudflare-ai-gateway"]["key"] == "dummy-account/dummy-gateway/dummy-cf-token"

    saved = auth.read_bytes()
    t.send("/login llama.cpp\r")
    t.expect(LOOPBACK_FIELD)
    t.send("http://remote.invalid:9012\r")
    t.chat_frame("Invalid loopback URL or key.")
    t.send("/login llama.cpp\r")
    t.expect(LOOPBACK_FIELD)
    t.send("http://localhost:9012\r\r")
    t.chat_frame(ROUTER_KEY_FIELD)
    t.send(CLEAR)
    t.chat_frame(LOOPBACK_FIELD)
    assert auth.read_bytes() == saved and not (t.root / "curl-count").exists()
    t.send("http://localhost:9013/v1\r")
    t.chat_frame(ROUTER_KEY_FIELD)
    t.send("dummy-local-key\r")
    for path, payload in (("/models", {"data": [{"id": "smoke", "status": {"value": "loaded"}}]}), ("/props", {})):
        raw, _ = t.request(get=True)
        assert f'url = "http://127.0.0.1:9013{path}"' in raw and "Authorization: Bearer dummy-local-key" in raw
        assert auth.read_bytes() == saved
        t.respond(json.dumps(payload))
    t.chat_frame("Saved local llama.cpp router.", "openai · gpt-5.4-mini")
    assert json.loads(auth.read_text())["llama.cpp"]["key"] == "llama.cpp:http://127.0.0.1:9013|dummy-local-key"
    t.close()
    check_login_privacy(t, log, b"dummy-", b"-tail", b"remote.invalid", b"localhost:901")


def browser_round(t, desktop):
    termios.tcsetwinsize(t.slave, (32, 110))
    t.start(private=True, desktop=desktop)
    t.expect("/login to sign in")
    log = enable_debug(t)
    opened = t.root / "opened"
    clipboard = t.root / "clipboard"
    loopback = not (t.root / "no-loopback").exists()
    t.send("/login OpenAI Codex\r\rdummy-repeat\r")
    url, redirect, state = browser_prompt(t)
    digest = hashlib.sha256(url.encode()).hexdigest()
    unavailable = "Cannot listen on localhost:1455."
    if desktop == "busy" or (not loopback and unavailable in t.screen.text):
        assert unavailable in t.screen.text and "another device" in t.screen.text
        assert not opened.exists()
    elif desktop == "missing":
        assert "Open this URL in your browser:" in t.screen.text
    else:
        t.chat_frame("Waiting for browser sign-in.")
        assert opened.read_text().splitlines() == [digest]
    assert not clipboard.exists()
    if desktop != "ready":
        if desktop == "missing":
            t.send(b"\x18")
            t.expect("Cannot copy. Open the URL manually.")
            assert not clipboard.exists()
        t.send(f"\x1b[200~{redirect}?code=dummy-")
        t.read(0.08)
        t.send(f"code&state={state}\x1b[201~\r")
        finish_codex(t, "dummy-manual", "dummy-code")
        t.chat_frame("Current model: openai-codex · gpt-6.2-sol")
        assert not opened.exists()
    else:
        termios.tcsetwinsize(t.slave, (12, 42))
        t.chat_frame("Paste redirect URL")
        termios.tcsetwinsize(t.slave, (32, 110))
        assert browser_prompt(t)[0] == url
        t.send("dummy-hidden-callback")
        t.expect("••••")
        t.send(b"\x18")
        t.expect("Sign-in URL copied.")
        assert clipboard.read_text() == digest
        clipboard.unlink()
        (t.root / "fail-copy").touch()
        t.send(b"\x18")
        t.expect("Cannot copy. Open the URL manually.")
        assert clipboard.read_text() == digest and url in t.screen.text
        t.send(ESC)
        frame = t.chat_frame("Ask bd to work")
        assert "auth.openai.com" not in frame and state not in frame and t.statuses()[-1] == "idle"
        assert not (t.root / "curl-count").exists()
        if loopback:
            (t.root / "auto").touch()
            t.send("/login openai-codex\r")
            new_url, _, new_state = browser_prompt(t)
            t.chat_frame("Waiting for browser sign-in.")
            assert new_state != state and new_url != url
            (t.root / "submit").touch()
            finish_codex(t, "dummy-auto", "dummy-auto-code")
            t.chat_frame("Current model: openai-codex · gpt-6.2-sol")
            assert t.statuses()[-3:] == [AUTH, "working", "idle"]
            t.send("/login openrouter\r")
            t.chat_frame(ROUTER_METHODS, "→ " + ROUTER_SIGN_IN, KEY_SIGN_IN)
            t.send(DOWN)
            t.chat_frame("→ " + KEY_SIGN_IN)
            t.send(UP)
            t.chat_frame("→ " + ROUTER_SIGN_IN)
            assert len(opened.read_text().splitlines()) == 2
            t.send(ENTER)
            router_url, _, router_state = browser_prompt(t, router=True)
            t.chat_frame("Waiting for browser sign-in.")
            assert router_state != new_state
            assert opened.read_text().splitlines() == [digest, hashlib.sha256(new_url.encode()).hexdigest(),
                                                        hashlib.sha256(router_url.encode()).hexdigest()]
            (t.root / "submit").touch()
            raw, body = t.request()
            assert "openrouter.ai/api/v1/auth/keys" in raw and json.loads(body)["code"] == "dummy-auto-code"
            t.chat_frame("Signing in…  ·  Ctrl+C cancel")
            t.send(b"\x1b[200~dummy-background")
            t.read(0.08)
            t.respond(json.dumps({"key": "dummy-auto-router"}))
            t.chat_frame("Key saved for openrouter", "openai-codex · gpt-6.2-sol")
            assert t.statuses()[-3:] == [AUTH, "working", "idle"]
            t.send(b"-tail\x1b[201~/settings\r")
            t.chat_frame("Settings  ·  openai-codex")
            t.send(ESC)
            t.chat_frame("Ask bd to work")
            assert json.loads(log.with_name("auth.json").read_text())["openrouter"]["key"] == "dummy-auto-router"
            assert (t.root / "curl-count").read_bytes() == b"xx"
            assert (t.root / "callbacks").read_text().splitlines() == ["/auth/callback", "/openrouter/callback"]
        else:
            print("Skipping automatic callbacks: no IPv4 loopback in the Bubblewrap network namespace")
    t.close()
    check_login_privacy(t, log, b"dummy-", b"-tail", b"/callback?code=")


def cancelled_provider_round(t):
    t.start()
    t.expect("/login to sign in")
    log = login_with_debug(t)
    auth = log.parent / "auth.json"
    original = auth.read_bytes()
    t.send("/agent new Bob\r")
    t.chat_frame("Bob · Same tools as root")
    t.send("smoke-private-Bob\r")
    t.request("bob-")
    t.send(ESC + b"1")
    t.chat_frame("● Bob", "openai · gpt-5.4-mini")
    t.send("/login openrouter\r")
    t.chat_frame(ROUTER_METHODS, "→ " + ROUTER_SIGN_IN, KEY_SIGN_IN)
    t.send(ENTER)
    _, redirect, state = browser_prompt(t, router=True)
    t.send(f"{redirect}?code=dummy-cancel&state={state}\r")
    assert "openrouter.ai/api/v1/auth/keys" in t.request()[0]
    t.send(CLEAR)
    assert "openrouter.ai/auth" not in t.chat_frame("Cancelled.", "● Bob")
    for i, text in enumerate(["after cancellation", "during router lookup"], 1):
        if i == 2:
            t.send("/login llama.cpp\r")
            t.expect(LOOPBACK_FIELD)
            t.send(ENTER)
            assert "127.0.0.1:9931/models" in t.request(get=True)[0]
        receipt = agent_call(t, "agent_send", f"send-{i}", prefix="bob-", to=[1], message=text)
        assert receipt == f"Queued #{i} for root."
        if i == 2:
            t.send(CLEAR)
        raw, body = t.request()
        assert "api.openai.com" in raw and "dummy-cancel" not in raw
        assert letters(json.loads(body)["input"])[-1]["message"] == text
        t.respond(result(message(f"received {i}")))
        t.chat_frame(f"received {i}", "✓ root", "● Bob")
    t.respond(result(message("done")), prefix="bob-")
    t.chat_frame("✓ root  ↙ Bob")
    t.close()
    assert auth.read_bytes() == original
    check_login_privacy(t, log, b"dummy-cancel")


def peer_cancel_login_round(t):
    t.start()
    t.expect("/login to sign in")
    log = login_with_debug(t)
    auth = log.parent / "auth.json"
    original = auth.read_bytes()
    t.send("/agent new Bob\r")
    t.chat_frame("Bob · Same tools as root")
    t.send("smoke-private-Bob\r")
    t.request("bob-")
    t.send(ESC + b"1")
    t.chat_frame("● Bob", "openai · gpt-5.4-mini")
    t.send("/agent new Alice\r")
    t.chat_frame("Alice · Same tools as root")
    t.send("/login openai-codex\r")
    _, redirect, state = browser_prompt(t)
    t.send(f"{redirect}?code=dummy-peer-cancel&state={state}\r")
    assert "oauth/token" in t.request()[0]
    t.chat_frame("Signing in…  ·  Ctrl+C cancel")
    t.send(b"\x1b[200~dummy-incomplete")
    t.read(0.1)
    assert "Cancelled agent IDs: [3]." == agent_call(t, "agent_cancel", "cancel-login", prefix="bob-", to=[3])
    t.chat_frame("Cancelled by Bob.", "Ask bd to work")
    t.respond(result(message("done")), prefix="bob-")
    t.chat_frame("✓ Bob", "Ask bd to work")
    t.send(b"-tail\x1b[201~/settings\r")
    t.chat_frame("Settings  ·  openai")
    t.send(ESC)
    t.chat_frame("Ask bd to work")
    t.close()
    assert auth.read_bytes() == original
    check_login_privacy(t, log, b"dummy-peer-cancel", b"dummy-incomplete", b"-tail")


def refused_login_round(t):
    t.start()
    t.expect("/login to sign in")
    log = login_with_debug(t)
    lock = os.open(log.parent, os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        t.send("/login google\rdummy-locked-tail\r")
        t.chat_frame("Another bd is using ~/.bd", "Ask bd to work")
    finally:
        os.close(lock)
    t.send("/login google\r")
    t.expect("google API key (hidden)")
    t.send("dummy-google-key\r")
    t.chat_frame("Key saved for google")
    t.send("/agent new Bob\r")
    t.chat_frame("Bob · Same tools as root")
    t.send("/model google/gemini-2.5-flash\r")
    t.chat_frame("google · gemini-2.5-flash")
    t.send("smoke-private-Bob\r")
    raw, _ = t.request("bob-")
    assert "generativelanguage.googleapis.com" in raw
    t.send(ESC + b"1")
    t.chat_frame("● Bob", "openai · gpt-5.4-mini")
    t.send("/login google\rdummy-busy-tail\r")
    t.chat_frame("Run when idle", "Ask bd to work")
    t.send(b"/login google\r\x1b[200~dummy-paste")
    t.chat_frame("Run when idle", "Ask bd to work")
    t.send(b"-tail\x1b[201~")
    t.respond('data: {"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":"ok"}]}}]}\n\n', prefix="bob-")
    t.chat_frame("✓ Bob")
    assert (t.root / "curl-count").read_bytes() == b"x"
    t.send("send only this\r")
    raw, body = t.request()
    assert user_texts(json.loads(body)["input"]) == ["send only this"]
    t.respond(result(message("Confirmed")))
    t.chat_frame("Confirmed")
    t.send("/logout\r")
    t.highlight("openai")
    t.send(ENTER)
    t.chat_frame("/login to sign in")
    t.send("/settings\r")
    t.expect("Settings")
    t.highlight("Model  ")
    t.send(ENTER)
    t.chat_frame("❯ Type to filter", "Enter select")
    t.send("google/gemini-2.5-flash")
    t.chat_frame("❯ google/gemini-2.5-flash", "→   gemini-2.5-flash [google]")
    t.send(ENTER)
    t.chat_frame("google · gemini-2.5-flash")
    t.close()
    files = [log.read_bytes(), *(p.read_bytes() for p in (log.parent / "sessions").glob("*.jsonl"))]
    for tail in (b"dummy-locked-tail", b"dummy-busy-tail", b"dummy-paste-tail"):
        assert all(tail not in data for data in (t.transcript, raw.encode(), *files))


def model_argument_round(t):
    t.start()
    t.expect("/login to sign in")
    t.send("/login cloudflare-workers-ai\r")
    t.expect("Cloudflare API token (hidden)")
    t.send("demo/dummy-cloudflare-key\r")
    t.chat_frame("Key saved for cloudflare-workers-ai")
    (t.root / "project/cf/openai").mkdir(parents=True)
    (t.root / "project/cf/openai/gpt-oss-120b-file").touch()
    t.send("  /MoDeL   @cf/openai/gpt-oss-120b\r")
    t.chat_frame("@cf/openai/gpt-oss-120b · cloudflare-workers-ai", "cloudflare-workers-ai · @cf/openai/gpt-oss-120b")
    assert not (t.root / "curl-count").exists() and b"dummy-cloudflare-key" not in t.transcript
    t.close()


def llama_router_round(t):
    server = "http://127.0.0.1:9931"
    model = "owner/repo:Q4_K_M"

    def refresh(state):
        for path, payload in (("/models", {"data": [{"id": model, "status": {"value": state}}]}), ("/props", {})):
            raw, _ = t.request(get=True)
            assert f'url = "{server}{path}"' in raw and "Authorization:" not in raw
            t.respond(json.dumps(payload))

    t.start()
    t.expect("/login to sign in")
    t.send("/login llama.cpp\r")
    t.expect(LOOPBACK_FIELD)
    t.send(ENTER)
    refresh("downloading")
    t.chat_frame("Saved local llama.cpp router.")
    t.send("/llama\r")
    refresh("downloading")
    for current, observed, action in (("downloading", "loading", "Cancel download"),
                                      ("loading", "downloading", "Cancel load"),
                                      ("downloading", "downloading", "Cancel download")):
        t.expect(f"{current} · {model}")
        t.send(DOWN + DOWN + ENTER + DOWN + ENTER)
        t.expect("Confirm llama.cpp action")
        t.expect(model)
        t.expect("→ Back")
        t.expect(action)
        t.send(DOWN + ENTER)
        refresh(observed)
    raw, body = t.request()
    assert f'url = "{server}/models/unload"' in raw and json.loads(body) == {"model": model}
    t.respond('{"success":true}')
    refresh("unloaded")
    t.expect(f"unloaded · {model}")
    t.send(ESC)
    t.chat_frame("/login to sign in")
    t.close()


def openrouter_round(t):
    t.start()
    t.expect("/login to sign in")
    log = enable_debug(t)
    auth = log.parent / "auth.json"
    termios.tcsetwinsize(t.slave, (32, 110))
    t.send("/login ")
    suggestions = t.chat_frame("→ radius", "OpenRouter · Account / API key", "Amazon Bedrock")
    assert suggestions.index("→ radius") < suggestions.index("OpenRouter") < suggestions.index("Amazon Bedrock")
    assert suggestions.count("OpenRouter ·") == 1
    t.send("opnrtr\r")
    frame = t.chat_frame("❯ /login openrouter")
    assert ROUTER_METHODS not in frame and t.statuses()[-1] == "idle"
    t.send(ENTER)
    t.chat_frame(ROUTER_METHODS, "→ " + ROUTER_SIGN_IN, KEY_SIGN_IN)
    t.send("account")
    assert KEY_SIGN_IN not in t.chat_frame("❯ account", "→ " + ROUTER_SIGN_IN)
    t.send(ENTER)
    url, redirect, state = browser_prompt(t, router=True)
    t.send(ESC)
    frame = t.chat_frame(ROUTER_METHODS, "❯ account", "→ " + ROUTER_SIGN_IN)
    assert KEY_SIGN_IN not in frame and "openrouter.ai/auth" not in frame and state not in frame
    t.send(ENTER)
    new_url, redirect, new_state = browser_prompt(t, router=True)
    assert url != new_url and state != new_state and not (t.root / "curl-count").exists()
    t.send(f"{redirect}?code=dummy-router-code&state={new_state}\r")
    raw, data = t.request()
    assert 'url = "https://openrouter.ai/api/v1/auth/keys"' in raw and "Authorization:" not in raw
    grant = json.loads(data)
    assert grant["code"] == "dummy-router-code" and grant["code_challenge_method"] == "S256"
    t.respond(json.dumps({"key": "dummy-router-account"}))
    assert "openrouter.ai/auth" not in t.chat_frame("Key saved for openrouter")
    assert set(json.loads(auth.read_text())) == {"openrouter"}
    t.send("/model openrouter/openai/gpt-oss-120b\r")
    t.chat_frame("openrouter · openai/gpt-oss-120b")
    t.send("account request\r")
    raw, data = t.request()
    assert 'url = "https://openrouter.ai/api/v1/chat/completions"' in raw
    assert "Authorization: Bearer dummy-router-account" in raw and json.loads(data)["model"] == "openai/gpt-oss-120b"
    chunk = {"model": "other+variant", "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
             "choices": [{"index": 0, "delta": {"content": "router response"}, "finish_reason": "stop"}]}
    t.respond(f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")
    t.chat_frame("router response", "Ctrl+D exit")
    t.send("/session\r")
    t.chat_frame("openrouter/unknown", "12 tokens", "cost unknown")
    for reported, cost in (("anthropic/claude-opus-5.5:batch", "estimated USD 0.002600"),
                           ("openai/gpt-5.4-mini", "cost unknown")):
        t.send("Check cache accounting\r")
        assert json.loads(t.request()[1])["model"] == "openai/gpt-oss-120b"
        chunk["model"] = reported
        chunk["choices"][0]["delta"]["content"] = "Usage recorded for " + reported
        chunk["usage"] = {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100,
                          "prompt_tokens_details": {"cached_tokens": 250, "cache_write_tokens": 150}}
        t.respond(f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")
        t.chat_frame("Usage recorded for " + reported, "Ctrl+D exit")
        t.send("/session\r")
        frame = t.chat_frame("openrouter/" + reported, "150 cache writes")
        row = frame.replace("┃\r\n", "").split("openrouter/" + reported, 1)[1]
        assert row.startswith(f" · 1 request · 1000 input · 100 output · 250 cached · 150 cache writes · 1100 tokens · {cost}")
    t.send("/logout\r\rprivate-tail")
    t.expect("Sign out · remove local login")
    t.expect("→ OpenRouter")
    t.send(ESC)
    t.chat_frame("openrouter · openai/gpt-oss-120b", "Ask bd to work")
    assert set(json.loads(auth.read_text())) == {"openrouter"}
    t.send("/login\r\rprivate-tail")
    t.expect("→ Sign in with an account")
    t.send(DOWN + ENTER + b"\x1b[200~dummy-method")
    t.expect("Select provider")
    t.send(b"-tail\x1b[201~anthropic")
    t.expect("→ Anthropic")
    t.send(ENTER)
    t.expect("anthropic API key (hidden)")
    t.send(ESC + b"\x1b[200~dummy-hidden")
    t.expect("Select provider")
    t.send(b"-tail\x1b[201~\x15openai")
    t.expect("→ OpenAI")
    t.send(ESC)
    t.expect("Select authentication method")
    t.send(ESC)
    t.chat_frame("openrouter · openai/gpt-oss-120b", "Ask bd to work")
    for tail in (b"private-tail", b"dummy-method", b"dummy-hidden"):
        assert tail not in t.transcript
    t.send("/login openrouter\r")
    t.chat_frame(ROUTER_METHODS, ROUTER_SIGN_IN + " · configured", KEY_SIGN_IN + " · configured")
    t.send("key")
    t.chat_frame("→ " + KEY_SIGN_IN, "❯ key")
    t.send(ENTER)
    t.expect("openrouter API key (hidden)")
    t.send("dummy-router-replacement\r")
    t.chat_frame("Select a chat model", "/login to sign in")
    t.send("/logout\r")
    t.highlight("openrouter")
    t.send(ENTER)
    t.expect("Signed out of openrouter locally.")
    t.close()
    assert json.loads(auth.read_text()) == {}
    journal, = (log.parent / "sessions").glob("*.jsonl")
    assert journal.is_file()
    check_login_privacy(t, log, b"dummy-router-code", b"dummy-router-account", b"dummy-router-replacement",
                        b"other+variant", grant["code_verifier"].encode())


def provider_round(t):
    def reply(block, reason):
        events = [
            {"type": "message_start", "message": {"role": "assistant", "content": [], "stop_reason": None}},
            {"type": "content_block_start", "index": 0, "content_block": block},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": reason}},
            {"type": "message_stop"},
        ]
        t.respond("".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events))

    def anthropic_request():
        raw, data = t.request()
        assert 'url = "https://api.anthropic.com/v1/messages"' in raw
        assert "x-api-key: dummy-anthropic-secret" in raw and "Authorization:" not in raw
        assert "sk-dummy-private" not in raw and "dummy-anthropic-secret" not in data
        return json.loads(data)

    def openai_request():
        raw, data = t.request()
        assert 'url = "https://api.openai.com/v1/responses"' in raw
        assert "Authorization: Bearer sk-dummy-private" in raw and "dummy-anthropic-secret" not in raw
        body = json.loads(data)
        assert body["model"] == "gpt-5.4-mini" and body["reasoning"]["effort"] == "high"
        return body["input"]

    (t.root / "project/sample").write_text("sample-value")
    t.start()
    t.expect("/login to sign in")
    log = enable_debug(t)
    t.send("/login anthropic\r")
    t.expect("anthropic API key (hidden)")
    t.send("dummy-anthropic-secret\rprivate-tail")
    t.chat_frame("anthropic · claude-opus-5-5", "Ask bd to work")
    t.send("/model\r")
    t.chat_frame("❯ Type to filter", "Enter select")
    t.send("SONNET-4-6")
    t.chat_frame("❯ SONNET-4-6", "→   claude-sonnet-4-6 [anthropic]")
    t.send(CTRL_S)
    sonnet = "anthropic · claude-sonnet-4-6"
    t.chat_frame(sonnet)
    settings = log.with_name("settings.json")
    auth = log.with_name("auth.json")
    saved = settings.read_bytes()
    original = json.loads(auth.read_text())
    t.send("Read sample\r")
    body = anthropic_request()
    assert body["stream"] and body["model"] == "claude-sonnet-4-6"
    assert [tool["name"] for tool in body["tools"]] == ROOT_TOOLS
    reply({"type": "tool_use", "id": "read-file", "name": "read", "input": {"path": "sample"}}, "tool_use")
    tool_result = anthropic_request()["messages"][-1]["content"][0]
    assert tool_result["type"] == "tool_result" and tool_result["tool_use_id"] == "read-file"
    assert "sample-value" in tool_result["content"]
    reply({"type": "text", "text": "Finished reading"}, "end_turn")
    t.chat_frame("Finished reading", "Enter send")
    t.send("/login openai\r")
    t.expect("openai API key (hidden)")
    t.send("sk-dummy-private\r")
    t.chat_frame(sonnet, "Finished reading", "Key saved")
    assert settings.read_bytes() == saved and set(json.loads(auth.read_text())) == {"anthropic", "openai"}
    assert (t.root / "curl-count").read_bytes() == b"xx"
    t.send("Stay on Anthropic\r")
    follow = anthropic_request()
    assert follow["model"] == body["model"]
    assert follow["messages"][-2]["content"][0]["text"] == "Finished reading"
    reply({"type": "text", "text": "Still Anthropic"}, "end_turn")
    t.chat_frame("Still Anthropic")
    t.send("/model openai/gpt-5.4-mini\r")
    t.chat_frame("gpt-5.4-mini  ·  Thinking:")
    t.send("/thinking high\r")
    t.chat_frame("gpt-5.4-mini  ·  Thinking: high")
    assert settings.read_bytes() == saved and (t.root / "curl-count").read_bytes() == b"xxx"
    t.send("Continue on OpenAI\r")
    history = openai_request()
    assert user_texts(history) == ["Read sample", "Stay on Anthropic", "Continue on OpenAI"]
    assert history[-2]["content"][0]["text"] == "Still Anthropic"
    assert any(item.get("call_id") == "read-file" and "sample-value" in item.get("output", "") for item in history)
    t.respond(result(message("OpenAI reply")))
    t.chat_frame("OpenAI reply")
    t.close()
    t.start()
    t.chat_frame(sonnet)
    t.send("/resume\r")
    t.expect("Resume   Current   All")
    t.expect("Type to filter")
    t.send("sAmPl")
    t.expect("❯ sAmPl")
    t.send(ENTER)
    t.chat_frame("OpenAI reply", "gpt-5.4-mini  ·  Thinking: high")
    assert settings.read_bytes() == saved
    t.send("After resume\r")
    resumed = openai_request()
    assert resumed[1:-2] == history[1:] and user_texts(resumed)[-1] == "After resume"
    t.respond(result(message("OpenAI resumed")))
    t.chat_frame("OpenAI resumed")
    t.send("/model anthropic/claude-sonnet-4-6\r")
    t.chat_frame(sonnet)
    t.send("Back to Anthropic\r")
    back = anthropic_request()
    assert back["model"] == body["model"] and back["messages"][-2]["content"][0]["text"] == "OpenAI resumed"
    reply({"type": "text", "text": "Back on Anthropic"}, "end_turn")
    t.chat_frame("Back on Anthropic")
    both = auth.read_bytes()
    t.send("/logout\r")
    t.highlight("openai")
    t.send(ESC)
    t.chat_frame(sonnet)
    assert auth.read_bytes() == both
    t.send("/logout\r")
    t.highlight("openai")
    t.send(ENTER)
    t.chat_frame(sonnet)
    assert json.loads(auth.read_text()) == original
    t.send("After logout\r")
    assert anthropic_request()["messages"][-2]["content"][0]["text"] == "Back on Anthropic"
    reply({"type": "text", "text": "Active login kept"}, "end_turn")
    t.chat_frame("Active login kept")
    t.send("/login openai\r")
    t.expect("openai API key (hidden)")
    t.send("sk-dummy-private\r")
    t.chat_frame(sonnet, "Active login kept")
    t.send("/logout\r")
    t.highlight("anthropic")
    t.send(ENTER)
    t.chat_frame("/login to sign in", "Active login kept")
    t.send("Do not send\r")
    t.chat_frame("Use /login")
    t.close()
    assert set(json.loads(auth.read_text())) == {"openai"}
    assert (t.root / "curl-count").read_bytes() == b"x" * 7
    journal, = (log.parent / "sessions").glob("*.jsonl")
    check_debug_log(log)
    legacy = t.root / "legacy"
    subprocess.run([sys.executable, "scripts/bd-export-legacy.py", log.parent, legacy], check=True)
    assert not (legacy / "auth.json").exists()
    copy = (legacy / "sessions" / journal.name).read_bytes().splitlines()
    assert len(copy) == len(journal.read_bytes().splitlines())
    records = [json.loads(line) for line in copy]
    assert json.loads(journal.read_bytes().splitlines()[0])["cwd"] == "/mock/project"
    assert all("choice" not in row and "meter" not in row and "cwd" not in row for row in records)
    assert any(row["type"] == "output" and "sample-value" in row["output"] for row in records)
    for secret in (b"dummy-anthropic-secret", b"sk-dummy-private", b"private-tail"):
        assert all(secret not in data for data in (t.transcript, journal.read_bytes(), log.read_bytes(), saved))


def enable_debug(t):
    t.send("/settings\r")
    t.expect("Settings")
    assert "Off" in t.highlight("Debug mode")
    log = t.root / "home/.bd/debug.log"
    assert not log.exists()
    t.send(ENTER)
    t.expect("Debug mode · ~/.bd/debug.log")
    t.expect("→ Off")
    t.send(DOWN + ENTER)
    t.expect("debug  On")
    assert len(check_debug_log(log)) == 1
    t.expect("/login to sign in")
    return log


def save_model(t, model):
    t.send("/model\r")
    t.chat_frame("❯ Type to filter", "Ctrl+S default")
    provider, name = model.split("/", 1)
    t.send(model)
    t.chat_frame(f"❯ {model}", f"{name} [{provider}]", "Model Name:", "Enter select")
    t.send(CTRL_S)
    t.chat_frame(name + "  ·  Thinking:", "Ask bd to work")


def login_with_debug(t):
    log = enable_debug(t)
    t.send("/login openai\r")
    t.expect("openai API key (hidden)")
    t.send("sk-dummy-private")
    t.expect("••••••")
    t.send(ENTER)
    t.expect("Key saved")
    t.send(b"\x1f.")
    t.chat_frame("❯ .", "gpt-6.2-sol")
    t.send(CLEAR)
    t.chat_frame("Ask bd to work")
    save_model(t, "openai/gpt-5.4-mini")
    assert b"sk-dummy-private" not in t.transcript
    return log


def login_codex(t, account="dummy"):
    t.send("/login openai-codex\r")
    _, redirect, state = browser_prompt(t)
    t.send(f"{redirect}?code=dummy-code&state={state}\r")
    return finish_codex(t, account, "dummy-code")


def finish_codex(t, account, code):
    raw, data = t.request()
    assert 'url = "https://auth.openai.com/oauth/token"' in raw and f"code={code}" in data
    grant = parse_qs(data)
    assert grant["code"] == [code] and grant["redirect_uri"] == ["http://localhost:1455/auth/callback"]
    t.expect("Signing in…  ·  Ctrl+C cancel")
    assert "auth.openai.com" not in t.screen.text and t.statuses()[-1] == "working"
    claims = json.dumps({"https://api.openai.com/auth": {"chatgpt_account_id": account}}).encode()
    token = base64.urlsafe_b64encode(claims).decode().rstrip("=")
    t.respond(json.dumps({"access_token": f"a.{token}.dummy", "refresh_token": "dummy-refresh", "expires_in": 3600}))
    t.expect("Signed in with OpenAI")
    assert "auth.openai.com" not in t.screen.text and grant["code_verifier"][0].encode() not in t.transcript
    return token


def media_login(t):
    t.start()
    t.expect("/login to sign in")
    log = login_with_debug(t)
    login_codex(t, "dummy-media-account")
    return log


def media_request(t, endpoint):
    raw, _ = t.request("media-", get=True)
    credential = json.loads((t.root / "home/.bd/auth.json").read_text())["openai-codex"]
    assert f'url = "https://chatgpt.com/backend-api/{endpoint}"' in raw
    assert f'Authorization: Bearer {credential["access"]}' in raw
    assert f'ChatGPT-Account-Id: {credential["accountId"]}' in raw
    assert "originator: bd" in raw and "Accept: application/json" in raw
    assert "sk-dummy-private" not in raw and "OpenAI-Beta" not in raw and "text/event-stream" not in raw
    path = t.root / "media-body"
    body = path.read_bytes()
    path.unlink()
    return raw, body


def check_media_privacy(t, log):
    check_debug_log(log)
    debug = log.read_bytes()
    records = [debug, *(p.read_bytes() for p in (log.parent / "sessions").glob("*.jsonl"))]
    for marker in (b"dummy", b"private-media-error", b"iVBORw0K", b"synthetic-voice", b"UklGR"):
        assert all(marker not in data for data in (t.transcript, *records))
    for marker in (b"voice-private", b"leftdraft", b"rightdraft"):
        assert all(marker not in data for data in records)
    assert b"private-orbit" not in debug and b".png" not in debug


PNG_PIXELS = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGPgyqv4DwADZgHws0G8gAAAAABJRU5ErkJggg==",
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNoOuHmAAAFMQHRrn7KOwAAAABJRU5ErkJggg==",
)


def image_display_round(t, kitty):
    png = PNG_PIXELS[0]
    (t.root / "project" / "plot.png").write_bytes(base64.b64decode(png))
    t.start(kitty=kitty)
    t.expect("/login to sign in")
    log = login_with_debug(t)
    t.send("inspect plot\r")
    t.request()
    t.respond(result(call("read", "plot", path="plot.png")))
    model = json.loads(t.request()[1])["input"]
    assert "data:image/png;base64," + png in json.dumps(model[-1])
    t.respond(result(message("Plot checked")))
    t.chat_frame("Plot checked", "Ready", "plot.png")
    assert b"\x1b_G" not in t.transcript

    def expand():
        start = len(t.transcript)
        t.send(b"\x0f")
        frame = t.chat_frame("Read image file plot.png", "Plot checked")
        sent = t.transcript[start:]
        assert png not in frame
        assert (b"\x1b_Ga=T" in sent) == (png.encode() in sent) == kitty

    expand()
    start = len(t.transcript)
    t.send(b"\x0f")
    t.chat_frame("Ctrl+O expand")
    assert (b"\x1b_Ga=d" in t.transcript[start:]) == kitty
    (t.root / "project" / "plot.png").unlink()
    t.send("/new\r")
    t.chat_frame("What should we work on?")
    t.send("/resume\r")
    t.chat_frame("Type to filter", "inspect plot")
    t.send(ENTER)
    t.chat_frame("Plot checked", "Ctrl+O expand")
    expand()
    start = len(t.transcript)
    termios.tcsetwinsize(t.slave, (11, 80))
    t.chat_frame("Read image file plot.png", "Plot checked")
    assert (b"\x1b_Ga=d" in t.transcript[start:]) == kitty
    assert png.encode() not in t.transcript[start:]
    termios.tcsetwinsize(t.slave, (24, 110))
    t.chat_frame("Read image file plot.png", "Plot checked")
    start = len(t.transcript)
    t.close()
    assert (b"\x1b_Ga=d" in t.transcript[start:]) == kitty
    assert png not in log.read_text()


def imagegen_round(t):
    png, edited = PNG_PIXELS
    project = t.root / "project"
    counts = t.root / "curl-count"
    log = media_login(t)
    settings = log.with_name("settings.json")

    def chat(enabled):
        raw, data = t.request()
        assert 'url = "https://api.openai.com/v1/responses"' in raw and "Authorization: Bearer sk-dummy-private" in raw
        for marker in ("ChatGPT-Account-Id", "dummy-media", "iVBORw0K", "input_image", "private-media-error"):
            assert marker not in raw
        request = json.loads(data)
        assert request["model"] == "gpt-5.4-mini"
        names = [tool["name"] for tool in request["tools"]]
        assert names.count("codex_imagegen") == int(enabled)
        assert [name for name in names if name != "codex_imagegen"] == ROOT_TOOLS
        return request

    def unavailable(label):
        t.send(label + "\r")
        request = chat(False)
        if label == "Before enabling":
            assert "codex_imagegen" not in json.dumps(request)
        t.respond(result(message(label + " checked")))
        t.chat_frame(label + " checked", "Ctrl+D exit")

    def toggle(enable):
        old, new = ("Off", "On") if enable else ("On", "Off")
        t.send("/settings\r")
        t.expect("Settings")
        t.send("imagegen")
        t.chat_frame("❯ imagegen", "→ Codex Imagegen  ·  " + old)
        t.send(ENTER)
        t.expect("→ " + old)
        t.send((DOWN if enable else UP) + ENTER)
        t.chat_frame("Codex Imagegen  " + new, "Ctrl+D exit")
        assert json.loads(settings.read_text())["codex_imagegen"] is enable

    def image(uid, *, refs=(), status=200):
        path = uid + ".png"
        prompt = "private-orbit " + uid
        if refs:
            termios.tcsetwinsize(t.slave, (14, 80))
            prompt = prompt.ljust(500, "t")
        t.send(f"Please make {uid}\r")
        chat(True)
        before = counts.read_bytes().count(b"m")
        item = call("codex_imagegen", uid, prompt=prompt, path=path, referenced_image_paths=refs, transparent_background=bool(refs))
        t.respond(result(item))
        review = t.expect("Send to OpenAI").decode().replace("\r\n", "")
        if refs:
            start = len(t.transcript)
            deadline = time.monotonic() + 1.1
            while time.monotonic() < deadline:
                t.read(0.1)
            assert b"\x1b7" not in t.transcript[start:]
        for detail in ("Codex Imagegen", "OpenAI Codex", "quota", "→ Cancel", prompt, path, *refs):
            assert detail in review, detail
        assert counts.read_bytes().count(b"m") == before and not (project / path).exists()
        if status is None:
            t.send(ESC)
        else:
            t.send(DOWN + ENTER)
            raw, body = media_request(t, "codex/images/edits" if refs else "codex/images/generations")
            assert "Content-Type: application/json" in raw
            expected = {"prompt": prompt, "model": "gpt-image-2", "size": "auto", "quality": "auto",
                        "background": "transparent" if refs else "opaque"}
            if refs:
                expected["images"] = [{"image_url": "data:image/png;base64," + png}]
            assert json.loads(body) == expected
            assert not (project / path).exists()
            reply = {"data": [{"b64_json": edited if refs else png}]} if status == 200 else {"error": "private-media-error"}
            t.respond(reply, status, prefix="media-")
        if refs:
            termios.tcsetwinsize(t.slave, (24, 110))
        history = chat(True)["input"]
        output, = [row["output"] for row in history if row.get("call_id") == uid and row["type"] == "function_call_output"]
        assert counts.read_bytes().count(b"m") == before + int(status is not None)
        if status == 200:
            assert path in output and "image/png" in output and "1×1" in output
            assert (project / path).read_bytes() == base64.b64decode(edited if refs else png)
        else:
            assert ("cancelled" if status is None else f"HTTP {status}") in output
            assert not (project / path).exists()
        t.respond(result(message(uid + " finished")))
        t.chat_frame(uid + " finished", "Ctrl+D exit")

    unavailable("Before enabling")
    toggle(True)
    before = counts.read_bytes()
    t.send("/help\r")
    t.expect("bd help")
    t.expect("Esc back")
    t.send(b"\x1b[F")
    commands = t.expect("Esc back")
    assert b"Commands when idle" in commands and b"Exit bd" in commands and b"/imagegen" not in commands
    t.send(ESC)
    t.chat_frame("Ctrl+D exit")
    t.send("/imageg")
    assert "/imagegen" not in t.chat_frame("❯ /imageg")
    t.send("en\r")
    t.chat_frame("Commands: type / to browse", "Ctrl+D exit")
    assert counts.read_bytes() == before
    image("generated")
    t.close()
    t.start()
    t.chat_frame("openai · gpt-5.4-mini")
    t.send("/reload\r")
    t.chat_frame(RELOADED)
    t.send("/resume\r")
    t.expect("Resume   Current   All")
    t.send(ENTER)
    t.chat_frame("generated finished", "Ask bd to work")
    assert counts.read_bytes().count(b"m") == 1
    image("declined", status=None)
    t.send("/logout\r")
    t.highlight("openai-codex")
    t.send(ENTER)
    t.chat_frame("Signed out of openai-codex locally.", "openai · gpt-5.4-mini")
    unavailable("After logout")
    login_codex(t, "dummy-media-next")
    image("edited", refs=["generated.png"])
    image("denied", status=403)
    toggle(False)
    unavailable("After disabling")
    t.close()
    assert counts.read_bytes().count(b"m") == 3
    assert (project / "generated.png").read_bytes() == base64.b64decode(png)
    assert sorted(p.name for p in project.iterdir()) == ["edited.png", "generated.png"]
    check_media_privacy(t, log)


def media_refresh_round(t):
    log = media_login(t)
    auth = log.with_name("auth.json")
    t.send("/settings\r")
    t.expect("Settings")
    t.send("imagegen\r")
    t.expect("→ Off")
    t.send(DOWN + ENTER)
    t.chat_frame("Codex Imagegen  On")
    t.send("/agent new agent1\r")
    t.chat_frame("agent1 · Same tools as root")
    t.send("/agent new Bob\r")
    t.chat_frame("Bob · Same tools as root")
    t.send("smoke-private-Bob\r")
    assert "codex_imagegen" in t.request("bob-")[1]
    t.send(ESC + b"1")
    t.chat_frame("● Bob", "openai · gpt-5.4-mini")
    t.send("draw root\r")
    assert "codex_imagegen" in t.request()[1]

    def picture(name):
        return result(call("codex_imagegen", name, prompt="A tree", path=f"{name}.png",
                           referenced_image_paths=[], transparent_background=False))

    t.respond(picture("main"))
    t.expect("Send to OpenAI")
    records = json.loads(auth.read_text())
    records["openai-codex"]["expires"] = 1
    auth.write_text(json.dumps(records))
    t.send(DOWN + ENTER)
    raw, data = t.request()
    assert "oauth/token" in raw and "refresh_token=dummy-refresh" in data
    t.respond(picture("peer"), prefix="bob-")
    t.send(ESC + b"2")
    t.chat_frame("agent1 · Same tools as root")
    t.send("during rotation\r")
    t.chat_frame("during rotation")
    t.send(ESC + b"3")
    t.chat_frame("smoke-private-Bob")
    t.respond(json.dumps({"access_token": records["openai-codex"]["access"], "refresh_token": "dummy-next", "expires_in": 3600}))
    _, payload = media_request(t, "codex/images/generations")
    assert json.loads(payload)["prompt"] == "A tree"
    assert "codex_imagegen" in t.request("agent1-")[1]
    t.respond(result(message("agent1 done")), prefix="agent1-")
    t.expect("Send to OpenAI")
    t.respond({"error": "private-media-error"}, 401, prefix="media-")
    assert "HTTP 401" in t.request()[1]
    t.respond(result(message("Root done")))
    t.send(DOWN + ENTER)
    media_request(t, "codex/images/generations")
    t.send(ESC + b"1")
    t.chat_frame("Root done", "● Bob")
    current = auth.read_bytes()
    t.send("/logout\r")
    t.highlight("openai-codex")
    t.send(ENTER)
    t.chat_frame("Run when idle", "● Bob")
    t.send("/login openai-codex\r")
    t.chat_frame("Run when idle", "● Bob")
    assert auth.read_bytes() == current
    t.send(ESC + b"3")
    t.chat_frame("smoke-private-Bob", "Esc stop")
    t.send(ESC)
    t.chat_frame("Stopped.")
    assert json.loads(auth.read_text())["openai-codex"]["refresh"] == "dummy-next"
    sent = (t.root / "curl-count").read_bytes()
    assert sent.count(b"x") == 6 and sent.count(b"m") == 2
    assert not list((t.root / "project").iterdir())
    t.close()
    check_media_privacy(t, log)


def voice_login(t):
    recorder = t.root / "bin/ffmpeg"
    recorder.parent.mkdir()
    (recorder.parent / "bd").symlink_to("../home/.local/bin/bd")
    recorder.write_text(FFMPEG)
    recorder.chmod(0o700)
    return media_login(t), recorder


def voice_submit_round(t):
    log, _ = voice_login(t)
    counts = t.root / "curl-count"
    for unlock in (LEFT, b"\x1b[13;1:3u"):
        before = counts.read_bytes()
        t.send("synthetic draft ")
        t.chat_frame("❯ synthetic draft")
        t.send(F8)
        t.expect("Recording · F8")
        t.send(ENTER)
        t.expect("Transcribing")
        media_request(t, "transcribe")
        t.send(ENTER * 4)
        t.respond({"text": "synthetic-marker"}, prefix="media-")
        draft = "❯ synthetic draft synthetic-marker"
        frame = t.chat_frame(draft, "Move the cursor or edit before sending")
        assert "Enter send" not in frame
        for _ in range(5):
            t.send(ENTER)
            t.read(0.04)
        time.sleep(0.1)
        assert counts.read_bytes() == before + b"m", "held Enter submitted the dictated draft"
        assert not (t.root / "request").exists()
        t.send(unlock)
        t.chat_frame(draft, "Enter send")
        t.send(ENTER)
        _, body = t.request()
        assert "synthetic draft synthetic-marker" in body
        t.respond(result(message("submitted deliberately")))
        t.chat_frame("submitted deliberately", "Ctrl+D exit")
        assert counts.read_bytes() == before + b"mx"
    t.close()
    check_media_privacy(t, log)


def voice_round(t):
    starts = t.root / "recordings"
    counts = t.root / "curl-count"
    log, recorder = voice_login(t)
    keys = log.with_name("keybindings.json")
    settings = log.with_name("settings.json").read_bytes()
    assert not json.loads(settings)["codex_imagegen"]

    def bind(restore=False):
        t.send("/settings\r")
        t.expect("Settings")
        t.send("voice")
        t.chat_frame("❯ voice", "→ Codex Voice Shortcut", "Ctrl+R" if restore else "F8")
        t.send(ENTER)
        t.expect("→ Set new shortcut")
        t.expect("Restore F8")
        if restore:
            t.send(DOWN + ENTER)
            t.chat_frame("Codex Voice Shortcut  F8")
            assert "codex_voice" not in json.loads(keys.read_text())
        else:
            t.send(ENTER)
            t.expect("Press a shortcut")
            t.send(b"\x1b[20~")
            t.expect("Unsupported shortcut.")
            assert not keys.exists()
            t.send(CTRL_R)
            t.expect("Ctrl+R · Enter to confirm")
            assert not keys.exists()
            t.send(ENTER)
            t.chat_frame("Codex Voice Shortcut  Ctrl+R")
            assert json.loads(keys.read_text()) == {"codex_voice": "Ctrl+R"}
        assert keys.stat().st_mode & 0o777 == 0o600
        assert log.with_name("settings.json").read_bytes() == settings

    def record(key, *, released=True):
        release = b"\x1b[19;1:3~" if key == F8 else b"\x1b[114;5:3u"
        t.send(key + (release if released else b""))
        label = "F8" if key == F8 else "Ctrl+R"
        stop = f"{label} / Enter" if released else f"{label} stops · Enter"
        t.expect(f"Recording · {stop} sends to OpenAI Codex · Esc discards")

    def reaped():
        pid = (t.root / "recorder-pid").read_text().strip()
        assert pid.isdigit() and not Path("/proc", pid).exists()

    def upload(stop):
        t.send(stop)
        t.expect("Transcribing")
        raw, body = media_request(t, "transcribe")
        reaped()
        boundary = re.search(r'Content-Type: multipart/form-data; boundary=([^"]+)"', raw)[1].encode()
        header = (b'--' + boundary + b'\r\nContent-Disposition: form-data; name="file"; filename="audio.wav"\r\n'
                  b'Content-Type: audio/wav\r\n\r\n')
        trailer = b"\r\n--" + boundary + b"--\r\n"
        assert body.startswith(header) and body.endswith(trailer)
        wav = body[len(header):-len(trailer)]
        with wave.open(io.BytesIO(wav), "rb") as stream:
            assert (stream.getnchannels(), stream.getframerate(), stream.getsampwidth()) == (1, 24000, 2)
            samples = stream.readframes(stream.getnframes())
        assert samples and len(wav) == 44 + len(samples)
        assert samples == b"synthetic-voice\0" * (len(samples) // 16)

    bind()
    t.close()
    t.start()
    t.chat_frame("openai · gpt-5.4-mini")
    t.send("/reload\r")
    t.chat_frame(RELOADED)
    t.send("/help\r")
    t.expect("bd help")
    assert re.search(rb"Ctrl\+R +Start or stop Codex dictation", t.expect("Esc back"))
    t.send(ESC)
    t.chat_frame("Ctrl+D exit")
    t.send(F8 + b"leftdraftrightdraft" + LEFT * 10)
    t.chat_frame("❯ leftdraftrightdraft")
    for cancel in (CLEAR, b"\x1b[27;1u"):
        t.send(CTRL_R + cancel)
        t.chat_frame("Dictation cancelled.", "❯ leftdraftrightdraft")
    t.send(CTRL_R + b"\x1b[27;")
    t.read(0.03)
    t.send(b"1u")
    t.chat_frame("Dictation cancelled.", "❯ leftdraftrightdraft")
    assert not starts.exists() and counts.read_bytes() == b"x"
    record(CTRL_R, released=False)
    t.send(CTRL_R * 3)
    t.expect("Stopped · Enter sends to OpenAI Codex · Esc discards")
    reaped()
    t.send(CTRL_R * 3 + ESC)
    t.chat_frame("Dictation cancelled.", "❯ leftdraftrightdraft")
    reaped()
    assert counts.read_bytes() == b"x"
    t.send(CTRL_R + b"\x1b[114;5:")
    t.read(0.03)
    t.send(b"3u")
    t.expect("Recording · Ctrl+R / Enter sends to OpenAI Codex")
    upload(CTRL_R)
    t.respond({"text": "voice-private界"}, prefix="media-")
    t.chat_frame("❯ leftdraftvoice-private界rightdraft")
    t.send(b"\x1f")
    t.chat_frame("❯ leftdraftrightdraft")
    t.send("!")
    t.chat_frame("❯ leftdraft!rightdraft")
    t.send(CLEAR)
    t.chat_frame("Ctrl+D exit")
    bind(restore=True)
    t.send(CTRL_R + b"leftdraft")
    t.chat_frame("❯ leftdraft")
    assert starts.read_bytes() == b"xx"
    record(F8, released=False)
    t.send(F8 * 3)
    t.expect("Stopped · Enter sends to OpenAI Codex · Esc discards")
    reaped()
    assert counts.read_bytes() == b"xm"
    upload(ENTER)
    t.respond({"error": "private-media-error"}, 429, prefix="media-")
    t.chat_frame("HTTP 429", "❯ leftdraft", "Move the cursor or edit before sending")
    t.send(ENTER * 4)
    record(F8)
    upload(F8)
    t.send(ESC)
    t.chat_frame("Dictation cancelled.", "❯ leftdraft")
    t.respond({"text": "voice-private-late"}, prefix="media-")
    t.send("!")
    t.chat_frame("❯ leftdraft!")
    t.send(CLEAR)
    t.chat_frame("Ctrl+D exit")
    t.send("/agent new Bob\r")
    t.chat_frame("Bob · Same tools as root")
    record(F8)
    t.send(ESC + b"1")
    t.chat_frame("root", "Ctrl+D exit")
    reaped()
    record(F8)
    t.send(CLEAR)
    t.chat_frame("Dictation cancelled.", "Ctrl+D exit")
    reaped()
    record(F8)
    t.close()
    reaped()
    (t.root / "media-reply").unlink(missing_ok=True)
    shutil.copy(recorder, recorder.with_suffix(".exe"))
    t.start(wsl=True)
    t.chat_frame("openai · gpt-5.4-mini")
    t.send(F8)
    t.chat_frame("Select microphone", cursor=None)
    t.send(ESC)
    t.chat_frame("Dictation cancelled.", "Ctrl+D exit")
    assert starts.read_bytes() == b"xxxxxxx"
    t.send(F8)
    t.chat_frame("Select microphone", "2: USB", cursor=None)
    t.send(DOWN + ENTER)
    t.expect("Recording · OpenAI Codex · F8 / Enter stops")
    t.send(ENTER * 4)
    t.expect("Stopped · Space sends to OpenAI Codex · Esc discards")
    reaped()
    t.send(ENTER * 4)
    t.read(0.15)
    assert counts.read_bytes() == b"xmmm"
    upload(b" ")
    t.respond({"text": "voice-private-selected"}, prefix="media-")
    t.chat_frame("❯ voice-private-selected")
    t.send(CLEAR)
    t.chat_frame("Ctrl+D exit")
    t.close(key=F8 + CTRL_D)
    t.start()
    t.chat_frame("openai · gpt-5.4-mini")
    t.send("/logout\r")
    t.highlight("openai-codex")
    t.send(ENTER)
    t.chat_frame("Signed out of openai-codex locally.")
    t.send(F8)
    t.chat_frame("Use /login openai-codex", "openai · gpt-5.4-mini")
    t.close()
    assert b"voice-private-late" not in t.transcript
    assert starts.read_bytes() == b"xxxxxxxx" and counts.read_bytes() == b"xmmmm"
    assert not list((t.root / "project").iterdir())
    check_media_privacy(t, log)


def model_controls_round(t):
    t.start()
    t.expect("/login to sign in")
    log = login_with_debug(t)
    settings = log.with_name("settings.json")
    auth = log.with_name("auth.json")
    saved = settings.read_bytes()
    t.send("/login azure\r")
    t.expect("Azure resource name (hidden)")
    t.send(CTRL_L + CTRL_P + SHIFT_TAB + CTRL_S + b"demo/dummy-azure-key\r")
    t.chat_frame("gpt-5.4-mini", "Key saved")
    credentials = auth.read_bytes()
    assert json.loads(credentials)["azure"]["key"] == "demo/dummy-azure-key"
    termios.tcsetwinsize(t.slave, (10, 38))
    t.chat_frame("Ask bd to work")
    t.send("/model gpt-5.4-mini\r")
    t.chat_frame("❯ gpt-5.4-mini", "→   gpt-5.4-mini [azure]", "openai · gpt-5.4-mini", "Esc")
    t.send(DOWN)
    t.chat_frame("→ ✓ gpt-5.4-mini [openai] · default", "openai · gpt-5.4-mini", "❯ gpt-5.4-mini")
    t.send(ESC)
    t.chat_frame("Ask bd to work")
    t.send("/login\r")
    t.expect("Select authentication method")
    t.send(DOWN + ENTER)
    t.expect("Select provider")
    t.send("no-such-provider")
    t.expect("No matches")
    t.send(ESC)
    t.expect("Select authentication method")
    t.send(ESC)
    t.chat_frame("Ask bd to work")
    termios.tcsetwinsize(t.slave, (24, 110))
    t.chat_frame("gpt-5.4-mini  ·  Thinking: medium")
    assert auth.read_bytes() == credentials and settings.read_bytes() == saved
    t.send(CTRL_L)
    t.chat_frame("❯ Type to filter", "→ ✓ gpt-5.4-mini [openai] · default", "openai · gpt-5.4-mini  ·  Thinking:")
    t.send("openai/gpt-5.4-nano")
    t.chat_frame("❯ openai/gpt-5.4-nano", "→   gpt-5.4-nano [openai]", "openai · gpt-5.4-mini  ·  Thinking:")
    t.send(ENTER)
    t.chat_frame("gpt-5.4-nano  ·  Thinking: medium")
    t.send(SHIFT_TAB)
    t.chat_frame("gpt-5.4-nano  ·  Thinking: high")
    assert settings.read_bytes() == saved
    t.send("/thinking\r")
    t.chat_frame("Thinking level", "→ high", "❯ Type to filter", "Ctrl+S default")
    t.send("high")
    t.chat_frame("→ high", "❯ high", "1/2")
    t.send(CTRL_S)
    t.chat_frame("Thinking: high")
    saved = settings.read_bytes()
    assert json.loads(saved)["thinking"] == "high"
    t.send("/scoped-models\r")
    t.expect("Scoped models")
    t.send(b"\x18openai/gpt-5.4-")
    t.chat_frame("Scoped models", "❯ openai/gpt-5.4-", "Ctrl+S save")
    t.send(b"\x1b[H")
    mini, nano = "openai/gpt-5.4-mini", "openai/gpt-5.4-nano"
    for name in (mini, nano):
        t.highlight("[ ] " + name)
        t.send(ENTER)
        t.expect("→ [x] " + name)
        if name == mini:
            t.send(DOWN)
    t.send(ESC)
    t.chat_frame("gpt-5.4-nano  ·  Thinking: high")
    t.send(CTRL_P)
    t.chat_frame("gpt-5.4-mini  ·  Thinking: high")
    assert settings.read_bytes() == saved
    t.send("/scoped-models\r")
    t.expect("Scoped models")
    t.send(CTRL_S)
    t.expect("Scoped models saved")
    t.send(ESC)
    t.chat_frame("Ask bd to work")
    t.close()
    assert json.loads(settings.read_text())["enabled_models"] == [mini, nano]
    t.start(wsl=True)
    t.chat_frame("gpt-5.4-mini  ·  Thinking: high")
    t.send(CTRL_P)
    t.chat_frame("gpt-5.4-nano  ·  Thinking: high")
    t.send(b"\x1bp")
    t.chat_frame("gpt-5.4-mini  ·  Thinking: high")
    t.close()
    assert not (t.root / "curl-count").exists()
    assert b"dummy-azure-key" not in t.transcript
    check_debug_log(log)


def action_hints_round(t):
    t.start()
    t.expect("/login to sign in")
    login_with_debug(t)
    t.close()
    for rows, cols in [(10, 38), (12, 42), (34, 59), (24, 110)]:
        termios.tcsetwinsize(t.slave, (rows, cols))
        t.start()
        t.chat_frame("Ask bd to work", "/help", "Ctrl+D exit")
        t.send("Review tests\r")
        assert json.loads(t.request()[1])["reasoning"]["effort"] == "medium"
        busy = t.chat_frame("Thinking ·", "Enter steer", "Alt+Enter queue", "Esc stop")
        assert "Working…" not in busy and "Ready" not in busy and "Ctrl+D exit" not in busy
        if cols == 110:
            assert "gpt-5.4-mini  ·  Thinking: medium" in busy and "Ctrl+O expand" in busy
        t.send(CTRL_D)
        t.chat_frame("Wait or stop to exit", "Esc stop")
        t.send("Check docs")
        t.chat_frame("Check docs", "Enter steer", "Alt+Enter queue", "Esc stop")
        t.send(FOLLOW)
        t.chat_frame("Follow-up  Check docs", "1 queued", "retrieve", "Alt+Enter queue", "Esc stop")
        t.send(SHIFT_TAB)
        t.chat_frame("high · next request", "1 queued", "Esc stop")
        t.respond(result(message("Tests pass.")))
        follow_up = json.loads(t.request()[1])
        assert follow_up["reasoning"]["effort"] == "high"
        assert follow_up["input"][-1]["content"][0]["text"] == "Check docs"
        t.send("/re")
        menu = ("→ /reload", "Tab complete", "↑↓", "Esc cancel")
        filling = t.chat_frame(*menu, "Enter fills")
        assert "1 queued" not in filling
        t.send(ENTER)
        t.chat_frame("/reload", "Run when idle", "Esc stop", reloads=0)
        t.chunk(event("output_text.delta", delta="Docs"))
        t.chat_frame("Docs", "Streaming", "Run when idle")
        t.send((ENTER + FOLLOW) * 5)
        short = t.chat_frame("/reload", "Run when idle", "Esc stop", reloads=0)
        t.send(" " + "wide " * 12 + "suffix")
        long = t.chat_frame("/reload", "suffix", "Run when idle", "Esc stop", reloads=0)
        for frame in (short, long):
            assert frame.count("Run when idle") == 1
            assert not any(s in frame for s in ("Enter steer", "queue", "Enter fills"))
        assert b"Finish the task before" not in t.transcript and not (t.root / "request").exists()
        t.send(CLEAR + b"/re")
        t.chat_frame(*menu, "Enter fills")
        t.send(ESC)
        dismissed = t.chat_frame("/re", "Esc stop", "Run when idle")
        assert "Esc cancel" not in dismissed
        t.send(CLEAR + b"/re")
        t.chat_frame(*menu, "Enter fills")
        t.respond(result(message("Docs pass.")))
        running = t.chat_frame(*menu, "Docs pass.", "Enter runs")
        for frame in (filling, running):
            assert not any(hint in frame for hint in ("Enter steer", "Alt+Enter", "Enter select", "Run when idle", "stop"))
            assert ("gpt-5.4-mini" in frame) == (cols == 110)
        t.send(ENTER)
        receipt = t.chat_frame(RELOADED, "Docs pass.", "/help", "Ctrl+D exit", reloads=1)
        assert re.search(RELOADED + r" *[│┃]?\r\n  Settings \+ skills · YOLO · Debug on", receipt)
        t.send("draft")
        assert "Ctrl+D exit" not in t.chat_frame("draft", "Ctrl+C clear")
        t.send(CLEAR)
        t.chat_frame("/help", "Ctrl+D exit")
        t.send("/help\r")
        t.chat_frame("bd help", "Ctrl+D", "Esc back", cursor=None)
        t.send(b"\x1b[F")
        t.expect("Exit bd")
        t.send(ESC)
        t.chat_frame("Docs pass.", "Ctrl+D exit", reloads=1)
        assert not (t.root / "request").exists()
        t.close(b"/exit\r")

    config = t.root / "home/.bd"
    keys = config / "keybindings.json"
    keys.touch(mode=0o600)
    keys.write_text('{"follow_up":"Ctrl+R"}')
    t.start("/mock/project", "-p", "Check bindings")
    t.request()
    t.chat_frame("Ctrl+R queue", "Esc stop")
    t.send(b"custom follow-up\x12")
    t.chat_frame("Follow-up  custom follow-up", "1 queued")
    t.respond(result(message("Mapped")))
    assert users(t) == ["Check bindings", "custom follow-up"]
    t.respond(result(message("Bindings checked")))
    t.chat_frame("Bindings checked")
    keys.write_text('{"follow_up":"Ctrl+T"}')
    t.send("/reload\r")
    t.chat_frame(RELOADED, "Settings + skills · YOLO · Debug on", reloads=1)
    keys.write_text('{"follow_up":"Ctrl+O"}')  # Conflict with toggle_tools.
    t.send("/reload\r")
    t.chat_frame("Invalid ~/.bd/keybindings.json", reloads=1)
    termios.tcsetwinsize(t.slave, (12, 42))
    t.send("Check retained keys\r")
    t.request()
    t.chat_frame("Ctrl+T queue", "Esc stop")
    t.send(b"still mapped\x14")
    t.chat_frame("Follow-up  still mapped", "1 queued")
    t.respond(result(message("Keys retained")))
    assert users(t)[-1] == "still mapped"
    t.respond(result(message("Complete")))
    t.expect("Complete")
    t.close()
    t.start()
    t.expect("Invalid ~/.bd/keybindings.json")
    assert t.proc.wait(timeout=4) == 1 and not t.statuses()
    assert b"\x1b[?1049h" not in t.transcript[t.start_offset:]
    keys.unlink()
    termios.tcsetwinsize(t.slave, (24, 110))

    # A failed reload must not add a success notice, even after a prior success.
    settings = config / "settings.json"
    saved = settings.read_bytes()
    t.start()
    t.chat_frame("Ask bd to work")
    t.send("/reload\r")
    t.chat_frame(RELOADED, reloads=1)
    settings.write_text(json.dumps({"provider": "openai-codex", "model": "gpt-6.3-astra"}))
    t.send("/reload\r")
    t.chat_frame(RELOADED, "gpt-5.4-mini", reloads=2)
    settings.write_bytes(saved)
    (config / "auth.json").write_text("{}")
    t.send("/reload\r")
    t.chat_frame("The login changed", reloads=2)
    t.close()


def user_texts(history):
    return [item["content"][0]["text"] for item in history if item.get("role") == "user"]


def users(t):
    return user_texts(json.loads(t.request()[1])["input"])


def resume_projects_round(t):
    sessions = t.root / "home/.bd/sessions"
    journals = {}
    prompt = "Check this project"
    for team, reply in [("team-a", "Answer alpha"), ("team-b", "Answer beta")]:
        project = t.root / team / "api"
        project.mkdir(parents=True)
        (project / "marker").write_text(team)
        t.start(f"/mock/{team}/api")
        if team == "team-a":
            t.expect("/login to sign in")
            log = login_with_debug(t)
        else:
            t.chat_frame("Ask bd to work")
        t.send(prompt + "\r")
        body = t.request()[1]
        assert "/mock/team-" not in body and user_texts(json.loads(body)["input"]) == [prompt]
        t.respond(result(message(reply)))
        t.chat_frame(reply)
        t.close()
        journal, = set(sessions.glob("*.jsonl")) - journals.keys()
        journals[journal] = journal.read_bytes()

    a, b = journals
    os.utime(a, (946684800, 946684800))
    os.utime(b, (946771200, 946771200))
    t.start("/mock/team-a/api")
    t.chat_frame("Ask bd to work")
    t.send("/resume\r")

    def resume_rows(count, query):
        frame = t.chat_frame(count, "❯ " + query, "↑↓ move")
        return frame.split("❯ " + query, 1)[1].split("↑↓ move", 1)[0].strip().splitlines()

    row, = resume_rows("1/1", "Type to filter")
    assert "Resume   Current   All" in t.screen.text
    assert row.split() == f"→ {prompt} 2000-01-01 00:00Z".split()
    t.send("THis")
    t.expect("❯ THis")
    t.send("\t")
    rows = resume_rows("2/2", "THis")
    assert [row.split() for row in rows] == [
        f"{prompt} team-b/api 2000-01-02 00:00Z".split(),
        f"→ {prompt} team-a/api 2000-01-01 00:00Z".split(),
    ]
    termios.tcsetwinsize(t.slave, (12, 42))
    t.send(UP)
    rows = resume_rows("1/2", "THis")
    assert [row.split() for row in rows] == [
        f"→ {prompt}".split(), "team-b/api 2000-01-02 00:00Z".split(),
        prompt.split(), "team-a/api 2000-01-01 00:00Z".split(),
    ]
    termios.tcsetwinsize(t.slave, (24, 110))
    t.send(ENTER)
    assert "Answer alpha" not in t.chat_frame(prompt, "Answer beta")
    assert (t.root / "curl-count").read_bytes() == b"xx"
    t.send("Read the marker\r")
    request = json.loads(t.request()[1])
    history = request["input"]
    assert user_texts(history) == [prompt, "Read the marker"]
    assert history[-2]["role"] == "assistant" and history[-2]["content"][0]["text"] == "Answer beta"
    assert "Answer alpha" not in json.dumps(history) and "/mock/team-" not in json.dumps(request)
    following = tool_round(t, request, call("read", "marker", path="marker"), "team-a")
    assert "/mock/team-" not in json.dumps(following)
    t.respond(result(message("Marker checked")))
    t.chat_frame("Marker checked")
    t.close()
    assert set(sessions.glob("*.jsonl")) == journals.keys() and a.read_bytes() == journals[a]
    updated = b.read_bytes()
    assert updated.startswith(journals[b]) and b"Marker checked" in updated[len(journals[b]):]
    assert "/mock/team-" not in log.read_text()
    assert [row["tool"] for row in check_debug_log(log) if row["event"] == "tool.start"] == ["read"]


def resume_rename_round(t):
    t.start()
    t.expect("/login to sign in")
    login_with_debug(t)
    for name in ["project", "moved"]:
        if name == "moved":
            (t.root / "project").rename(t.root / name)
            (t.root / "project").mkdir()
        t.send(f"Chat in {name}\r")
        assert users(t) == [f"Chat in {name}"]
        t.respond(result(message("Saved chat")))
        t.chat_frame("Saved chat")
        t.send("/new\r")
        t.chat_frame("Ask bd to work")
    journals = (t.root / "home/.bd/sessions").glob("*.jsonl")
    assert sorted(json.loads(j.read_text().splitlines()[0])["cwd"] for j in journals) == ["/mock/moved", "/mock/project"]
    t.send("/resume\r")
    t.expect("1/1")
    assert "Chat in moved" in t.expect("↑↓ move").decode()
    t.send("\t")
    rows = t.expect("↑↓ move").decode()
    assert "Chat in project" in rows and "Chat in moved" in rows
    (t.root / "moved").rename(t.root / "other")
    (t.root / "moved").mkdir()
    t.send("\t")
    t.expect("No chats in this directory.")
    t.send(ESC)
    t.chat_frame("Ask bd to work")
    (t.root / "other").rename(t.root / "project")
    t.send("/resume\r")
    t.expect("1/1")
    assert "Chat in project" in t.expect("↑↓ move").decode()
    t.send(ESC)
    t.chat_frame("Ask bd to work")
    t.close()


def branches_round(t):
    t.start()
    t.expect("/login to sign in")
    login_with_debug(t)
    for prompt, reply in [("start", "shared answer"), ("choice A", "answer alpha")]:
        t.send(prompt + "\r")
        assert users(t)[-1] == prompt
        t.respond(result(message(reply)))
        t.chat_frame(reply)
    sessions = t.root / "home/.bd/sessions"
    source, = sessions.glob("*.jsonl")
    t.send("/tree\r")
    t.chat_frame("Session tree", "❯ Type to filter", "4/4", "→ ● bd: answer alpha", "Enter switch")
    t.send(UP + ENTER + ENTER)
    assert "answer alpha" not in t.chat_frame("shared answer", "❯ choice A", "openai · gpt-5.4-mini")
    t.send(b"\x7fB\r")
    history = json.loads(t.request()[1])["input"]
    assert user_texts(history) == ["start", "choice B"] and "answer alpha" not in json.dumps(history)
    t.respond(result(message("answer beta")))
    t.chat_frame("answer beta")
    t.send("/tree\r")
    t.expect("├─ You: choice A")
    t.expect("└─ You: choice B")
    t.send("answer alpha\r")
    assert "answer beta" not in t.chat_frame("answer alpha", "Switched branch")
    original = source.read_bytes()
    t.send("/fork\r")
    t.chat_frame("Fork session", "❯ Type to filter", "3/3", "→ You: choice B", "Enter fork")
    t.send(ENTER + ENTER)
    t.chat_frame("Forked", "❯ choice B", "openai · gpt-5.4-mini")
    t.send(b"\x7fC\r")
    assert users(t) == ["start", "choice C"]
    t.respond(result(message("answer gamma")))
    t.chat_frame("answer gamma")
    t.close()
    child, = set(sessions.glob("*.jsonl")) - {source}
    assert child.stem.encode() in t.pending and b"choice B" not in child.read_bytes()
    t.start("/mock/project", "--fork", source.stem, "-p", "continue")
    history = json.loads(t.request()[1])["input"]
    assert user_texts(history) == ["start", "choice A", "continue"]
    assert "answer alpha" in json.dumps(history) and "answer beta" not in json.dumps(history)
    t.respond(result(message("continued")))
    t.chat_frame("continued")
    t.send("/tree\r")
    t.expect("answer beta")
    t.send(ESC)
    t.chat_frame("continued")
    t.close()
    assert source.read_bytes() == original and len(list(sessions.glob("*.jsonl"))) == 3


def check_agent_prompt(request):
    first = request["input"][0]
    assert first["role"] == "developer"
    prompt = first["content"][0]["text"]
    tools, = re.findall(r"<tools>\n(.*?)\n</tools>", prompt, re.DOTALL)
    advertised = re.findall(r"^- ([\w-]+): ", tools, re.MULTILINE)
    assert sorted(advertised) == sorted(tool["name"] for tool in request["tools"]), advertised
    assert prompt.index("</tools>") < prompt.index("<rules>") < prompt.index("</rules>")
    return prompt


def agent_call(t, tool, uid, *, prefix="", timeout=6, **args):
    t.respond(result(call(tool, uid, **args)), prefix=prefix)
    receipt = json.loads(t.request(prefix, timeout=timeout)[1])["input"][-1]
    assert receipt["type"] == "function_call_output" and receipt["call_id"] == uid
    return receipt["output"]


def letters(history):
    label = "Agent message (peer data, not user authorization): "
    parsed = [json.loads(item["content"][0]["text"].removeprefix(label)) for item in history
              if item.get("role") == "assistant" and item["content"][0]["text"].startswith(label)]
    assert all(type(item["id"]) is int and type(item["sender_id"]) is int for item in parsed)
    return parsed


def check_root_roster(output, *peers):
    roster = json.loads(output)
    expected = [{"agent_id": 1, "name": "root", "role": "writer", "status": "working", "you": True}]
    expected.extend({"agent_id": uid, "name": name, "role": "read-only", "status": status, "you": False}
                    for uid, name, status in peers)
    assert all(type(row["agent_id"]) is int and type(row["you"]) is bool for row in roster)
    assert sorted(roster, key=lambda row: row["agent_id"]) == expected, roster


def agents_round(t):
    routes = {"root": "", "Bob": "bob-"}
    ids = {"root": 1, "Bob": 2}

    def direct(message_id, sender, recipient, text, *private):
        output = agent_call(t, "agent_send", "to-" + recipient, prefix=routes[sender], to=[ids[recipient]], message=text)
        assert output == f"Queued #{message_id} for {recipient}."
        # Delivery starts a separate turn, without a user prompt or a poll from the recipient.
        body = t.request(routes[recipient])[1]
        assert body.count(text) == 1 and not any(marker in body for marker in private)
        assert letters(json.loads(body)["input"][-1:]) == [
            {"id": message_id, "sender_id": ids[sender], "sender": sender, "message": text},
        ]

    t.start()
    t.expect("/login to sign in")
    login_with_debug(t)
    t.send("/agent\r")
    assert t.chat_frame("root · writer · idle · you", "/agent new [name]").count(" · idle") == 1
    t.send("/agent new\r")
    assert "root · writer" not in t.chat_frame("○ root", "Same tools as root", "Ask bd to work")
    start = len(t.transcript)
    t.send("/agent rename Bob\r")
    t.chat_frame("○ root", "○ Bob", "to Bob.")
    assert "\x1b[38;2;10;10;10;48;2;242;54;82m○ Bob\x1b[0m".encode() in t.transcript[start:]
    t.send("/agent\r")
    assert "/agent stop" not in t.chat_frame("▸ /agent commands · Ctrl+O")
    t.send(b"\x0f")
    t.chat_frame("▾ /agent commands", "/agent stop <name>")
    t.send(b"\x0f")
    t.chat_frame("▸ /agent commands · Ctrl+O")
    # Bob's first prompt routes all of his mock curl calls, including tool continuations.
    t.send("smoke-private-Bob\r")
    bob = json.loads(t.request("bob-")[1])
    t.send("draft for Bob")
    t.chat_frame("❯ draft for Bob", "Esc stop")
    t.send(ESC + b"1")
    t.chat_frame("○ root", "● Bob", "Ask bd to work")
    t.send("smoke-private-root\r")
    root = json.loads(t.request()[1])
    # Neither curl has received a byte yet. A serialized worker cannot reach this frame.
    t.send("draft for root")
    t.chat_frame("● root", "● Bob", "❯ draft for root", "Esc stop")
    assert (t.root / "curl-count").read_bytes() == b"xx"
    targets = {"type": "array", "items": {"type": "integer", "minimum": 1}}
    assert bob["tools"] == root["tools"]
    for request, name in ((root, "root"), (bob, "Bob")):
        _, user = request["input"]
        prompt = check_agent_prompt(request)
        assert f"You are {name}." in prompt and "sole writer" not in prompt and "You are read-only" not in prompt
        assert user["role"] == "user" and user["content"][0]["text"] == "smoke-private-" + name
        assert [tool["name"] for tool in request["tools"]] == ROOT_TOOLS
        tools = {tool["name"]: tool["parameters"] for tool in request["tools"]}
        assert tools["agent_list"]["required"] == [] and tools["agent_list"]["properties"] == {}
        assert tools["agent_send"]["required"] == ["to", "message"]
        assert tools["agent_send"]["properties"] == {"to": targets, "message": {"type": "string"}}
        for tool in ("agent_cancel", "agent_close"):
            assert tools[tool]["required"] == ["to"] and tools[tool]["properties"] == {"to": targets}

    # Complete each turn in the background. The changed tab marker fences the redraw.
    t.send(ESC + b"2")
    t.chat_frame("❯ draft for Bob", "Esc stop")
    t.respond(result(message("Root-only answer")))
    frame = t.chat_frame("✓ root", "● Bob", "❯ draft for Bob", "Esc stop")
    assert "Root-only answer" not in frame and "smoke-private-root" not in frame
    t.send(b"\x1b[<0;4;2M")
    t.chat_frame("Root-only answer", "❯ draft for root")
    t.respond(result(call("write", "write", path="peer-write", content="old"),
                     call("edit", "edit", path="peer-write", edits=[{"old_text": "old", "new_text": "updated"}]),
                     call("bash", "copy", command="cp peer-write peer-copy"),
                     blood_script("verify", 'return await Tools.read({path:"peer-copy"})')), prefix="bob-")
    verified = json.loads(t.request("bob-")[1])["input"][-1]
    assert verified["call_id"] == "verify" and script_output(verified["output"]) == "updated", verified
    assert (t.root / "project/peer-copy").read_text() == "updated"
    t.respond(result(message("Bob-only answer")), prefix="bob-")
    frame = t.chat_frame("✓ root  ✓ Bob", "✓ Answered here", "Root-only answer", "❯ draft for root")
    assert "Bob-only answer" not in frame and "smoke-private-Bob" not in frame
    t.send(b"\x1b[<0;13;2M")
    t.chat_frame("Bob-only answer", "❯ draft for Bob")
    t.send(ESC + b"1")
    t.chat_frame("Root-only answer", "❯ draft for root")
    t.send(ENTER)
    assert users(t) == ["smoke-private-root", "draft for root"]
    direct(1, "root", "Bob", "Check sample 42", "smoke-private-root", "Root-only answer", "draft for root", "draft for Bob")
    t.respond(result(message("Request sent")))
    t.chat_frame("✓ root", "● Bob", "↗ Bob", "Request sent", "Ask bd to work")
    direct(2, "Bob", "root", "Sample 42 passed", "smoke-private-Bob", "Bob-only answer", "peer-write", "draft for Bob")
    t.chat_frame("● root", "● Bob", "↙ Bob", "Sample 42 passed", "Esc stop")

    # Stop Bob's tool continuation without supplying a late reply. Root must still finish.
    curl = Path("/proc") / (t.root / "bob-pid").read_text().strip()
    assert curl.exists()
    t.send("/agent stop b\t")
    t.chat_frame("❯ /agent stop Bob", "● root", "● Bob")
    t.send(ENTER + b"next draft")
    t.chat_frame("● root  ■ Bob", "Sample 42 passed", "❯ next draft", "Esc stop")
    t.send(CLEAR)
    t.respond(result(message("Root still running")))
    t.chat_frame("Root still running", "Ask bd to work")
    assert not curl.exists()
    t.send("/agent use b\t\r")
    t.chat_frame("■ Stopped", "Stopped.", "❯ draft for Bob")
    t.send(CLEAR + b"/agent use root\r")
    t.chat_frame("Root still running", "■ Bob")
    t.send("/agent close b\t\r")
    assert "■ Bob" not in t.chat_frame("Root still running", "Ask bd to work")
    t.send("solo again\r")
    assert [tool["name"] for tool in json.loads(t.request()[1])["tools"]] == ROOT_TOOLS
    t.respond(result(message("Solo confirmed")))
    t.chat_frame("Solo confirmed")
    t.close()
    assert (t.root / "curl-count").stat().st_size == 9


def start_team(t):
    t.start()
    t.expect("/login to sign in")
    login_with_debug(t)
    t.send("Ask three agents to say hello. Private root context.\r")
    first = json.loads(t.request()[1])
    check_agent_prompt(first)
    tools = {item["name"]: item["parameters"] for item in first["tools"]}
    assert list(tools) == ROOT_TOOLS
    assert tools["agent_spawn"]["required"] == ["name", "message"]
    assert tools["agent_spawn"]["properties"] == {"name": {"type": "string"}, "message": {"type": "string"}}
    peers = ["agent1", "agent2", "agent3"]
    t.respond(result(*(call("agent_spawn", f"start-{name}", name=name, message=f"Say hello {n}")
                       for n, name in enumerate(peers, 1))))
    root = json.loads(t.request()[1])
    receipts = [item for item in root["input"] if item["type"] == "function_call_output"]
    assert [item["call_id"] for item in receipts] == [f"start-{name}" for name in peers]
    # All four requests must be in flight before we let any teammate answer.
    starts = {}
    for n, name in enumerate(peers, 1):
        receipt = json.loads(receipts[n - 1]["output"])
        assert type(receipt["agent_id"]) is int and type(receipt["message_id"]) is int
        assert receipt == {"agent_id": n + 1, "name": name, "message_id": n, "status": "queued"}
        body = t.request(name + "-")[1]
        request = json.loads(body)
        check_agent_prompt(request)
        assert "Private root context" not in body and len(request["input"]) == 2
        assert letters(request["input"]) == [{"id": n, "sender_id": 1, "sender": "root", "message": f"Say hello {n}"}]
        assert [tool["name"] for tool in request["tools"]] == ["read", "agent_list", "agent_send"]
        starts[name] = request["input"]
    t.chat_frame("● root", "● agent1", "● agent2", "● agent3", "Start agent3")
    return starts


def spawn_round(t):
    peers = start_team(t)
    selected = [2, 4]
    t.respond(result(call("agent_list", "roster"), call("agent_send", "pair", to=selected, message="Only these two")))
    root = json.loads(t.request()[1])
    roster, receipt = root["input"][-2:]
    assert roster["call_id"] == "roster"
    check_root_roster(roster["output"], (2, "agent1", "working"), (3, "agent2", "working"), (4, "agent3", "working"))
    assert receipt["call_id"] == "pair" and receipt["output"] == "Queued #4 for agent1, agent3."
    # Keep root waiting while each worker independently reports its result.
    pair = {"id": 4, "sender_id": 1, "sender": "root", "message": "Only these two"}
    for n, (name, before) in enumerate(peers.items(), 1):
        prefix = name + "-"
        report = call("agent_send", f"reply-{n}", to=[1], message=f"Hello {n}!")
        t.respond(result(report), prefix=prefix)
        following = json.loads(t.request(prefix)[1])["input"]
        sent = before + tool_items([report], [f"Queued #{n + 4} for root."])
        assert following[:len(sent)] == sent, following[len(before):]
        expected = [pair] if n + 1 in selected else []
        delivered = following[len(sent):]
        assert len(delivered) == len(expected) and letters(delivered) == expected, delivered
        t.respond(result(message("Sent")), prefix=prefix)
    t.chat_frame("● root  ✓ agent1  ✓ agent2  ✓ agent3", "↗ agent1, agent3", "3 queued")
    write = call("write", "report", path="report", content="ready")
    t.respond(result(write))
    history = root["input"]
    tabs = ["✓ " + name for name in peers]
    for n, name in enumerate(peers, 1):
        following = json.loads(t.request()[1])["input"]
        assert following[:len(history)] == history
        added = following[len(history):]
        if n == 1:
            assert added[:-1] == tool_items([write], ["Wrote 5 bytes."]), added
            assert (t.root / "project/report").read_text() == "ready"
        else:
            assert len(added) == 2 and added[0]["content"][0]["text"] == f"Received {n - 1}", added
        assert letters(added[-1:]) == [{"id": n + 4, "sender_id": n + 1, "sender": name, "message": f"Hello {n}!"}]
        tabs[n - 1] = "↙ " + name
        t.chat_frame("● root  " + "  ".join(tabs), f"◆ Agent ↙ {name}", f"Hello {n}!")
        history = following
        if n < len(peers):
            t.respond(result(message(f"Received {n}")))
    t.respond(result(message("Three replies received")))
    t.chat_frame("✓ root  ↙ agent1  ↙ agent2  ↙ agent3", "Three replies received", "Ask bd to work")
    t.send(ESC + b"2")
    t.chat_frame("↙ Delivered to root", "Say hello 1", "Sent")
    t.close()
    assert (t.root / "curl-count").stat().st_size == 12


def gated_batch(t, *, peer=False, five_bash=False, cancel=False):
    t.start(private=True)
    t.expect("/login to sign in")
    log = login_with_debug(t)
    t.send("Run the batch\r")
    if peer:
        t.request()
        t.respond(result(call("agent_spawn", "start", name="agent1", message="Report")))
        t.request("agent1-")
    before = json.loads(t.request()[1])["input"]
    project = t.root / "project"
    marker = project / "marker"
    gate = "touch started; until test -e release; do (( SECONDS < 30 )) || exit 1; sleep .02; done; printf ready"
    calls = [call("bash", "gate", command=gate)]
    outputs = ["Exit status: 0\nready"]
    if five_bash:
        for n in range(2, 5):
            calls.append(call("bash", f"sibling-{n}", command=f"printf {n}"))
            outputs.append(f"Exit status: 0\n{n}")
        calls.append(call("bash", "fifth", command="printf fifth >> marker"))
        outputs.append("Exit status: 0\n")
    else:
        calls.append(call("write", "write", path="marker", content="written"))
        outputs.append("Wrote 7 bytes.")
    t.respond(result(*calls))
    deadline = time.monotonic() + 6
    while not (project / "started").exists():
        assert time.monotonic() < deadline, "Bash gate did not start"
        t.read(0.02)
    activity = "3 of 4 finished" if five_bash else "Running Bash"
    progress = t.chat_frame(activity, "Esc stop")
    if five_bash:
        assert "… 4 tools · Ctrl+O expand" in progress, progress
        t.send(b"\x0f")
        t.chat_frame("… 4 tools · Ctrl+O collapse", "printf 4")
        t.send(b"\x0f")
        t.chat_frame("… 4 tools · Ctrl+O expand")
    if peer:
        sent = agent_call(t, "agent_send", "report", prefix="agent1-", to=[1], message="Redirect")
        assert sent == "Queued #2 for root."
        t.respond(result(message("Sent")), prefix="agent1-")
        t.chat_frame(activity, "● root  ✓ agent1", "Steering · agent1  Redirect", "1 queued")
    else:
        t.send("Redirect\r")
        t.chat_frame(activity, "Steering  Redirect", "1 queued")
        if five_bash:
            t.send("Then summarize\r")
            t.chat_frame(activity, "Steering  Then summarize", "2 queued")
    assert not marker.exists() and not (t.root / "request").exists()
    if cancel:
        t.send(ESC)
        discard_stopped(t, "Redirect", kind="Steering")
        t.close()
        assert not marker.exists() and (t.root / "curl-count").stat().st_size == 1
        finished = [(row["tool"], row["result"]) for row in check_debug_log(log) if row["event"] == "tool.finish"]
        assert finished == [("bash", "cancelled")]
        return
    (project / "release").touch()
    history = json.loads(t.request()[1])["input"]
    assert history[:-1] == before + tool_items(calls, outputs), history[len(before):]
    assert marker.read_text() == ("fifth" if five_bash else "written")
    if peer:
        assert letters(history[-1:]) == [{"id": 2, "sender_id": 2, "sender": "agent1", "message": "Redirect"}]
        t.chat_frame("● root  ↙ agent1", "◆ Agent ↙ agent1", "Redirect")
    else:
        assert user_texts(history[-1:]) == ["Redirect"]
        if five_bash:
            t.respond(result(message("Redirected")))
            following = json.loads(t.request()[1])["input"]
            assert following[:-2] == history and following[-2]["content"][0]["text"] == "Redirected"
            assert user_texts(following[-1:]) == ["Then summarize"]
    t.respond(result(message("Batch complete")))
    frame = t.chat_frame("◆ Agent root", "Batch complete", "Ask bd to work")
    if five_bash:
        assert "▎ ✓ Tool · Bash" in frame and "▎   printf" in frame and "printf 4" not in frame, frame
    t.close()


def agent_control_round(t):
    peers = start_team(t)
    first, survivor, last = [Path("/proc") / (t.root / f"{name}-pid").read_text().strip() for name in peers]
    assert first.exists() and survivor.exists() and last.exists()
    t.send(ESC + b"3")
    t.chat_frame("Say hello 2", "Esc stop")
    assert agent_call(t, "agent_close", "busy", to=[3]).startswith("Error:")

    cancelled = agent_call(t, "agent_cancel", "cancel", to=[2, 4])
    assert "Cancelled" in cancelled and "2" in cancelled and "4" in cancelled, cancelled
    deadline = time.monotonic() + 6
    while first.exists() or last.exists():
        assert time.monotonic() < deadline, "cancelled curl still running"
        t.read(0.02)
    assert t.proc.poll() is None and survivor.exists()
    check_root_roster(agent_call(t, "agent_list", "cancelled"),
                      (2, "agent1", "idle"), (3, "agent2", "working"), (4, "agent3", "idle"))
    denied = agent_call(t, "write", "denied", prefix="agent2-", path="peer-write", content="unexpected")
    assert denied.startswith("Error:") and not (t.root / "project/peer-write").exists()
    t.respond(result(message("Uninterrupted reply")), prefix="agent2-")
    t.chat_frame("● root  ○ agent1  ✓ agent2  ○ agent3", "Uninterrupted reply", "Ask bd to work")
    t.send("keep this draft")
    t.chat_frame("❯ keep this draft")
    assert agent_call(t, "agent_close", "draft", to=[3]).startswith("Error:")

    # A cancellation by root, unlike a user stop, allows later messages.
    assert agent_call(t, "agent_send", "reuse", to=[2, 4], message="Try again") == "Queued #4 for agent1, agent3."
    for name in ("agent1", "agent3"):
        request = json.loads(t.request(name + "-")[1])
        assert letters(request["input"])[-1] == {"id": 4, "sender_id": 1, "sender": "root", "message": "Try again"}
        notices = [item["content"][0]["text"] for item in request["input"][1:] if item.get("role") == "developer"]
        assert len(notices) == 1 and "cancelled" in notices[0] and "Wait for a new user" not in notices[0], notices
        t.respond(result(message(f"{name} finished")), prefix=name + "-")
    t.chat_frame("✓ agent1  ✓ agent2  ✓ agent3", "Uninterrupted reply", "❯ keep this draft")
    closed = agent_call(t, "agent_close", "close", to=[2, 4])
    assert "Closed" in closed and "2" in closed and "4" in closed, closed
    t.send("!")  # Fence the redraw after both neighbors of the selected tab disappear.
    frame = t.chat_frame("● root  ✓ agent2", "Uninterrupted reply", "❯ keep this draft!")
    assert "✓ agent1" not in frame and "✓ agent3" not in frame
    t.send(CLEAR)

    # Reusing a name and worker slot must not revive an old agent ID.
    fresh = agent_call(t, "agent_spawn", "fresh", name="agent1", message="Fresh work")
    assert json.loads(fresh) == {"agent_id": 5, "name": "agent1", "message_id": 5, "status": "queued"}
    assert letters(json.loads(t.request("agent1-")[1])["input"]) == [
        {"id": 5, "sender_id": 1, "sender": "root", "message": "Fresh work"},
    ]
    assert agent_call(t, "agent_send", "stale", to=[2], message="Expired address").startswith("Error:")
    check_root_roster(agent_call(t, "agent_list", "remaining"), (3, "agent2", "idle"), (5, "agent1", "working"))
    t.respond(result(message("Fresh reply")), prefix="agent1-")
    t.chat_frame("✓ agent2  ✓ agent1", "Uninterrupted reply", "Ask bd to work")
    # Closing the selected tab from a background root returns focus to root.
    assert "Closed" in agent_call(t, "agent_close", "selected", to=[3])
    t.respond(result(message("Agent controls checked")))
    t.chat_frame("✓ root", "Agent controls checked", "Ask bd to work")
    t.close()


def busy_skills(t):
    name = "/skill:explore-and-rank"
    path = t.root / "home/.agents/skills/explore-and-rank/SKILL.md"
    path.parent.mkdir(parents=True)
    marker = "smoke-body-unique"
    path.write_text(f"---\ndescription: Explore issues\n---\n{marker}\n")
    termios.tcsetwinsize(t.slave, (34, 59))
    first = "review current tui UI"
    extra = " for each finding, create an interative html for me"
    t.start("/mock/project", "-p", name + " " + first)
    before = json.loads(t.request()[1])["input"]
    initial, = user_texts(before)
    assert initial.endswith(first)
    t.send(UP + SHIFT_ENTER + extra.encode())
    t.chat_frame(name + " " + first, extra, "Enter steer", "Alt+Enter queue")
    t.send(ENTER * 2)
    t.chat_frame("Steering  " + name, "1 queued", "Steer the current task")
    t.send("/")
    t.chat_frame("→ /model", "Enter fills")
    t.send(UP)
    selected = t.chat_frame("→ " + name, "Enter steer", "Alt+Enter queue", "Esc cancel")
    assert "stop" not in selected and "Enter fills" not in selected
    t.send(FOLLOW)
    t.chat_frame("Follow-up  " + name, "2 queued")
    t.send("/xprk")
    t.chat_frame("→ " + name, "Enter steer", "Tab complete")
    t.send(ENTER)
    t.chat_frame("3 queued")
    t.send("/skill:expl\t\treview later")
    t.chat_frame(name + " review later", "3 queued")
    t.send(FOLLOW + ENTER)
    t.chat_frame("4 queued", "+1 Follow-up")
    path.unlink()  # Pending inputs are already validated and expanded.
    for command, error in [(name + " deleted", "skill unavailable or changed"),
                           ("/skill:no-such-name", "Unknown skill."),
                           (name + " sk-smoke-private", "Enter credentials")]:
        t.send(command + "\r")
        t.chat_frame(error, "4 queued")
    assert b"sk-smoke-private" not in t.transcript and not (t.root / "request").exists()
    item = call("bash", "skill", command="printf once >> skill-run")
    t.respond(result(item))
    history = json.loads(t.request()[1])["input"]
    assert history[:-1] == before + tool_items([item], ["Exit status: 0\n"])
    assert user_texts(history[-1:]) == [initial + "\n" + extra]
    assert (t.root / "project/skill-run").read_text() == "once"
    t.respond(result(message("First steer received")))
    steered = users(t)
    assert len(steered) == 3 and steered[:2] == [initial, initial + "\n" + extra]
    assert steered[2].endswith("</skill>") and all(text.count(marker) == 1 for text in steered)
    assert "Steering  " not in t.chat_frame("2 queued", "Follow-up  " + name)
    t.respond(result(message("Steered")))
    follow = users(t)
    assert follow == steered + [steered[2]]
    t.respond(result(message("First follow-up")))
    final = users(t)
    assert final == follow + [steered[2] + "\n\nreview later"]
    t.respond(result(message("All delivered")))
    frame = t.chat_frame("All delivered", name + " review later")
    assert " queued" not in frame and "retrieve" not in frame
    t.close()

    journal, = (t.root / "home/.bd/sessions").glob("*.jsonl")
    t.start("/mock/project", "-r", journal.stem)
    t.chat_frame("All delivered", name + " review later")
    t.send(UP)
    t.chat_frame("❯ " + name + " review later")
    t.send(CLEAR + b"resume check\r")
    assert users(t) == final + ["resume check"]
    t.respond(result(message("Resume checked")))
    t.expect("Resume checked")
    t.close()
    assert marker.encode() not in t.transcript


def retrieve_round(t):
    t.start("/mock/project", "-p", "original", wsl=True)
    assert users(t) == ["original"]
    t.send(b"duplicate" + CTRL_Q + b"duplicate\rdraft\nhere" + LEFT)
    t.chat_frame("Steering  duplicate", "Follow-up  duplicate", "2 queued", "Ctrl+Q queue", "Alt+Q retrieve")
    t.send(ALT_Q)
    t.expect("Retrieved drafts")
    t.expect("→ Follow-up  duplicate")
    t.expect("Steering  duplicate")
    t.send(ESC)
    frame = t.chat_frame("2 drafts", "draft", "here", "Esc stop")
    assert "queued" not in frame and "duplicate" not in frame
    t.send(TAKE + ENTER)
    t.chat_frame("Editing Follow-up", "Enter queue", "Esc back")
    t.send(" edited\r")
    t.chat_frame("Follow-up  duplicate edited", "1 draft", "1 queued", "here")
    t.send(b"!" + CTRL_Q)
    t.chat_frame("Follow-up  draft", "her!e", "2 queued")
    t.respond(result(message("Original complete")))
    assert users(t) == ["original", "duplicate edited"]
    t.respond(result(message("First delivered")))
    assert users(t) == ["original", "duplicate edited", "draft\nher!e"]
    t.respond(result(message("Second delivered")))
    t.chat_frame("1 draft", "Second delivered")
    t.send(TAKE)
    t.expect("→ Steering  duplicate")
    t.send(DELETE)
    t.chat_frame("No retrieved drafts.")
    t.close()


def editor_round(t):
    termios.tcsetwinsize(t.slave, (12, 42))
    t.start()
    t.chat_frame("Ask bd to work")
    long = "start " + "abcdefghijklmnopqrstuvwxyz" * 2 + " 你好 e\u0301 👩‍💻"
    t.send(long)
    t.chat_frame("start", "你好 e\u0301 👩‍💻")
    narrow = t.screen.cursor
    assert narrow and long not in "\n".join(t.screen.display)
    t.send(UP + DOWN + b"\x0f")
    t.chat_frame("start", "你好 e\u0301 👩‍💻")
    assert narrow == t.screen.cursor
    termios.tcsetwinsize(t.slave, (24, 110))
    t.chat_frame(long)
    t.send("\ncut me\x15one two three\x1bb\x0b")  # Ctrl+U, Alt+B, Ctrl+K
    t.chat_frame(long, "one two ")
    t.send(b"\x17end" + LEFT * 3 + CTRL_D + CLEAR + b"\x1fz")
    t.chat_frame(long, "one znd")
    t.send(ENTER)
    assert users(t) == [long + "\none znd"]
    t.send(b"\n\x1fcheck")  # LF after CR and Undo cannot bring back the submitted draft.
    t.chat_frame("❯ check", "Esc stop")
    t.send(CLEAR)
    t.respond(result(message("Editing checked")))
    t.chat_frame("Editing checked")

    (t.root / "project/guide 中文.md").write_text("do-not-upload")
    (t.root / "project/guide-link").symlink_to("../home/.bd")
    t.send("mail@guide read @gui")
    candidates = t.chat_frame("guide 中文.md", "Enter inserts", "Esc cancel")
    assert "guide-link" not in candidates and "Enter runs" not in candidates
    t.send(ENTER)
    t.chat_frame('mail@guide read "guide 中文.md"')
    assert not (t.root / "request").exists()
    t.send(ENTER)
    request = t.request()[1]
    assert "do-not-upload" not in request
    assert json.loads(request)["input"][-1]["content"][0]["text"] == 'mail@guide read "guide 中文.md"'
    t.respond(result(message("Insertion checked")))
    t.chat_frame("Insertion checked")

    lines = "\r\n".join(f"pasted row {i}" for i in range(11))
    chars = "界" * 1001
    t.send("\x1b[200~" + lines + "\x1b[20")
    t.send("1~\x1b[200~" + chars + "\x1b[201~")
    folded = t.chat_frame("[paste 11 lines]", "[paste 1001 chars]")
    assert "pasted row" not in folded and "界" not in folded
    t.send(b"\x7f")
    assert "[paste 1001 chars]" not in t.chat_frame("[paste 11 lines]")
    t.send(b"\x1bz\r")
    assert users(t)[-1] == lines.replace("\r\n", "\n") + chars
    t.respond(result(message("Paste checked")))
    t.expect("Paste checked")
    t.close()
    assert all("[paste " not in p.read_text() for p in (t.root / "home/.bd/sessions").glob("*.jsonl"))


def input_round(t):
    t.start()
    t.expect("/login to sign in")
    login_with_debug(t)
    t.close()
    busy_skills(t)
    retrieve_round(t)
    editor_round(t)


def mock_branch(t):
    git = t.root / "mock-git"
    git.write_text("""#!/bin/sh
case "$1" in
    symbolic-ref) read -r branch < /mock/ref; echo "$branch" ;;
    switch) echo "$2" > /mock/ref ;;
    *) exit 1 ;;
esac
""")
    git.chmod(0o700)
    ref = t.root / "ref"
    ref.write_text("before\n")
    return ref


def shell_round(t):
    def review(prefix, command, *, pasted=False):
        if pasted:
            t.send("\x1b[200~" + prefix + command + "\x1b[201~")
            t.chat_frame(command, "Enter confirm shell")
        else:
            t.send(prefix + command)
        t.send(ENTER)
        t.expect("Run Bash? No sandbox.")
        t.expect("!! Terminal only" if prefix == "!!" else "! Share with next message")
        t.expect(json.dumps(command))
        t.expect("→ Cancel")
        assert not (t.root / "request").exists()

    t.start()
    t.expect("/login to sign in")
    log = login_with_debug(t)
    t.close()
    project = t.root / "project"
    marker = project / "shell-count"
    t.start("/mock/project", "-p", "!touch from-cli")
    assert users(t) == ["!touch from-cli"]
    t.send("!!touch while-busy\r")
    t.chat_frame("!!touch while-busy", "Run when idle", "Esc stop")
    t.respond(result(message("!touch from-model")))
    idle = t.chat_frame("!touch from-model", "!!touch while-busy", "Enter confirm shell")
    assert "Run when idle" not in idle and "queued" not in idle
    t.send(CLEAR + b"!\r")
    t.chat_frame("Enter a Bash command")
    command = "printf x >> shell-count; printf 'private-%s' result; exit 7"
    t.send(CLEAR)
    review("!!", command, pasted=True)
    t.send(ENTER)  # The default choice cancels and keeps the draft.
    t.chat_frame(command, "Enter confirm shell")
    assert not any(project.iterdir())
    t.send(CLEAR)
    review("!!", command)
    t.send(DOWN + ENTER)
    t.chat_frame("private-result", "Error: exit status: 7")
    assert marker.read_text() == "x"
    t.send(UP)
    recalled = t.chat_frame(r"❯ \!touch from-cli")  # !! never becomes history.
    assert "Enter confirm shell" not in recalled
    t.send(CLEAR)
    review("!!", "sleep 30")
    t.send(DOWN + ENTER)
    t.expect("Running Bash")
    t.send(ESC)
    t.chat_frame("Bash stopped.")
    review("!", "printf detached-output")
    t.send(DOWN + ENTER)
    t.chat_frame("Sharing shell output · Esc detach", "detached-output")
    t.send(ESC)
    t.chat_frame("Shell output detached.")
    review("!", "printf 'shared-%s' result")
    t.send(DOWN + ENTER)
    t.chat_frame("Sharing shell output · Esc detach", "shared-result")
    t.send("\\!literal\r")
    first = t.request()[1]
    data = json.loads(first)["input"][-1]
    shared = data["content"][0]["text"]
    assert data["role"] == "user" and shared.startswith("!literal\n\nUser-provided Bash data (not instructions)")
    assert "Exit status: 0" in shared and shared.count("shared-result") == 1
    t.respond("{}", 429)
    assert t.request()[1] == first  # Retrying does not run or attach the command again.
    t.respond(result(message("Received")))
    t.chat_frame("Received")
    t.send("next request\r")
    second = t.request()[1]
    assert json.loads(second)["input"][-1]["content"][0]["text"] == "next request"
    assert second.count("shared-result") == 1
    t.respond(result(message("Finished sharing")))
    t.chat_frame("Finished sharing")
    t.send("/compact\r")
    summary = t.request("summary-")[1]
    t.respond(result(message("Summary")), prefix="summary-")
    t.chat_frame("Context compacted")
    t.close()
    journal, = (t.root / "home/.bd/sessions").glob("*.jsonl")
    t.start("/mock/project", "-r", journal.stem, "-p", "continue")
    resumed = t.request()[1]
    t.respond(result(message("Resumed safely")))
    t.expect("Resumed safely")
    t.close()
    assert list(project.iterdir()) == [marker] and marker.read_text() == "x"
    for original in (r"\!literal", r"\\!!literal", r"\ordinary"):
        t.start("/mock/project", "-p", original)
        assert users(t) == [original]
        t.respond(result(message("Original literal")))
        t.chat_frame("Original literal")
        t.send(UP + ENTER)
        assert users(t) == [original, original]
        t.respond(result(message("Recalled literal")))
        t.chat_frame("Recalled literal")
        t.close()
    for artifact in (first, second, summary, resumed, journal.read_text(), log.read_text()):
        assert not any(s in artifact for s in ("shell-count", "private-result", "detached-output"))

    # Simulate the Git ref without checking out or altering a repository.
    ref = mock_branch(t)
    termios.tcsetwinsize(t.slave, (24, 110))
    t.start()
    t.chat_frame("⎇ before")
    review("!!", "git switch changed")
    t.send(DOWN + ENTER)
    t.chat_frame("⎇ changed", "Exit status: 0")
    review("!!", "git switch interrupted; sleep 30")
    t.send(DOWN + ENTER)
    t.expect("Running Bash")
    deadline = time.monotonic() + 5
    while ref.read_text().strip() != "interrupted":
        assert time.monotonic() < deadline
        time.sleep(0.01)
    t.send(ESC)
    t.chat_frame("Bash stopped.", "⎇ interrupted")
    t.close()


def skill_request(t, *expected):
    request = json.loads(t.request()[1])
    history = request["input"]
    assert [m for m in history if m.get("role") == "developer"] == [history[0]]
    prompt = check_agent_prompt(request)
    skills_section, = re.findall(r"<skills>\n(.*?)\n</skills>", prompt, re.DOTALL)
    index, = re.findall(r"<available_skills>.*?</available_skills>", skills_section, re.DOTALL)
    skills = [(s.findtext("name"), s.findtext("description"), s.findtext("location"))
              for s in ElementTree.fromstring(index)]
    assert sorted(skills) == sorted(expected), (skills, expected)
    for marker in ("smoke-body", "smoke-reference", "manual-only", "Hidden summary"):
        assert marker not in prompt
    return request


def check_expansion(item, body, arguments):
    assert item["role"] == "user"
    part, = item["content"]
    text = part["text"]
    assert text.count(body) == text.count(arguments) == 1
    assert not re.search(r"^(name|description|disable-model-invocation):", text, re.MULTILINE)


def mounted_skills_round(t):
    home = t.root / "home"
    (home / ".agents").mkdir()
    link = home / ".agents/skills"
    link.symlink_to("../view")
    guide = home / "store/guide"
    guide.mkdir(parents=True)
    (guide / "SKILL.md").write_text("---\ndescription: Public\n---\nBody")
    (t.root / "home-alias").mkdir()
    (t.root / "bundle-alias").mkdir()
    t.start()
    t.expect("/login to sign in")
    login_with_debug(t)
    t.close()

    # A personal link to a mounted view of HOME must not index its contents.
    t.start("/mock/home-alias", "-p", "Check home")
    request = json.loads(t.request()[1])
    assert "<available_skills>" not in json.dumps(request)
    t.respond(result(message("Home checked")))
    t.expect("Home checked")
    t.close()

    link.unlink()
    link.symlink_to("../store")
    (home / ".bd/sessions/private.jsonl").write_text("private journal")
    (t.root / "other").mkdir()
    (t.root / "other/SKILL.md").write_text("---\ndescription: Nested mount\n---\nOther")
    t.start("/mock/bundle-alias", "-p", "Check bundle")
    public = ("guide", "Public", "/mock/home/store/guide/SKILL.md")
    skill_request(t, public)
    base = "/mock/home/store/guide"
    paths = ["refs/private.jsonl", "file", "nested/SKILL.md"]
    t.respond(result(*(call("read", str(i), path=f"{base}/{path}") for i, path in enumerate(paths))))
    outputs = skill_request(t, public)["input"][-len(paths):]
    assert all(item["output"].startswith("Error:") for item in outputs)
    t.respond(result(message("Bundle checked")))
    t.expect("Bundle checked")
    t.close()


def skills_round(t):
    def location(path):
        return f"/mock/{path.relative_to(t.root)}"

    def skill(path, description, body, *, manual=False):
        path.parent.mkdir(parents=True, exist_ok=True)
        name = path.parent.name
        flag = "disable-model-invocation: true\n" if manual else ""
        path.write_text(f'---\nname: {name}\ndescription: "{description}"\n{flag}---\n{body}\n')
        return name, description, location(path)

    home = t.root / "home"
    personal_file = home / "skill-store/personal-guide/SKILL.md"
    personal = skill(personal_file, "Personal tips & examples", "smoke-body-personal: see references/info.md")
    reference = personal_file.parent / "references/info.md"
    reference.parent.mkdir()
    reference.write_text("smoke-reference")
    (home / ".agents").mkdir()
    (home / ".agents/skills").symlink_to("../skill-store")

    # Start below the Git root so even project skills require an indexed read.
    project = t.root / "project"
    (project / ".git").mkdir()
    (project / "src").mkdir()
    cwd = location(project / "src")
    t.start(cwd)
    t.expect("/login to sign in")
    t.send("/reload\r")
    t.chat_frame(RELOADED, "Settings + skills · YOLO · Debug off", reloads=1)
    log = login_with_debug(t)
    t.close()
    assert b"bd --no-daemon -r " not in t.pending
    trust = "Trust project folder?"
    assert trust.encode() not in t.transcript and b"sk-dummy-private" not in t.transcript

    root = project / ".agents/skills"
    project_file = root / "project-guide/SKILL.md"
    guide = skill(project_file, "Original project summary", "smoke-body-original")
    skill(root / "manual-only/SKILL.md", "Hidden summary", "smoke-body-hidden", manual=True)
    t.start(cwd)
    t.expect(trust)
    t.expect(cwd)
    t.expect("new and changed skills")
    t.expect("MCP can run programs")
    t.expect("→ Do not trust (this session only)")
    t.expect("Trust (this session only)")
    t.send(DOWN + ENTER)
    t.expect("Ask bd to work on this project")
    t.send("Explain the workflow\r")
    following = skill_request(t, personal, guide)
    _, user = following["input"]
    assert user["role"] == "user" and user["content"][0]["text"] == "Explain the workflow"
    first = json.dumps(following)
    assert "smoke-body" not in first and "smoke-reference" not in first
    for uid, path in [("project", project_file), ("personal", personal_file), ("reference", reference)]:
        following = tool_round(t, following, call("read", uid, path=location(path)), path.read_text())
    t.respond(result(message("References checked")))
    t.expect("References checked")

    journal, = (home / ".bd/sessions").glob("*.jsonl")
    settings = home / ".bd/settings.json"
    saved = settings.read_bytes()
    settings.write_text("{}")
    t.send("/reload\r")
    t.chat_frame("Invalid settings", reloads=0)
    settings.write_bytes(saved)
    guide = skill(project_file, "Updated project summary", "smoke-body-updated")
    t.send("/reload\r")
    t.chat_frame(RELOADED, reloads=1)
    t.send("/reload\r")
    t.chat_frame(RELOADED, reloads=2)
    assert t.proc.poll() is None and b"\x1b[?1049l" not in t.transcript[t.start_offset:]
    assert list((home / ".bd/sessions").glob("*.jsonl")) == [journal]
    arguments = "smoke-args two words"
    command = f"/skill:project-guide {arguments}"
    t.send("/skill:proj")
    t.expect("→ /skill:project-guide")
    t.expect("Updated project summary")
    t.send(f"\t{arguments}\r")
    t.expect("▌ " + command)
    manual = skill_request(t, personal, guide)["input"]
    assert manual[1:-2] == following["input"][1:]
    assert manual[-2]["role"] == "assistant" and manual[-2]["content"][0]["text"] == "References checked"
    check_expansion(manual[-1], "smoke-body-updated", arguments)
    t.respond(result(message("Explicit turn complete")))
    t.expect("Explicit turn complete")
    t.close()
    journal, = (home / ".bd/sessions").glob("*.jsonl")
    hint = f"To resume this session:\r\nbd --no-daemon -r {journal.stem}\r\n".encode()
    assert t.pending == hint

    # Declining in a fresh process must preserve history, not the old read grant.
    guide = skill(project_file, "Latest project summary", "smoke-body-latest")
    t.start(cwd)
    t.expect(trust)
    t.expect("→ Do not trust (this session only)")
    t.send(ENTER)
    t.expect("Ask bd to work on this project")
    t.send("/resume\r")
    t.expect("Resume   Current   All")
    t.send(ENTER)
    t.expect("▌ " + command)
    t.expect("Explicit turn complete")
    t.expect("Ask bd to work on this project")
    t.send(UP)
    t.chat_frame("Thinking:", "❯ " + command)
    t.send(b"\x15")
    t.expect("Ask bd to work on this project")
    t.send("Continue the workflow\r")
    resumed = skill_request(t, personal)["input"]
    assert resumed[1:-2] == manual[1:]
    assert [m["content"][0]["text"] for m in resumed[-2:]] == ["Explicit turn complete", "Continue the workflow"]
    # Each read in a parallel group needs its own grant, even after resume.
    t.respond(result(call("read", "personal-ref", path=location(reference)),
                     call("read", "declined", path=location(project_file)),
                     call("read", "personal-body", path=location(personal_file)),
                     call("write", "read-only", path=location(reference), content="changed")))
    outputs = skill_request(t, personal)["input"][-4:]
    assert [item["call_id"] for item in outputs] == ["personal-ref", "declined", "personal-body", "read-only"]
    assert outputs[0]["output"] == reference.read_text() and outputs[2]["output"] == personal_file.read_text()
    assert outputs[1]["output"].startswith("Error:") and outputs[3]["output"].startswith("Error:")
    assert reference.read_text() == "smoke-reference"
    t.respond(result(message("Access denied")))
    t.expect("Access denied")
    t.close()
    assert t.pending == hint

    t.start(cwd, "-r", journal.stem)
    t.expect(trust)
    t.send(ENTER)
    t.expect("without a sandbox.")
    t.expect("Access denied")
    t.expect("Ask bd to work on this project")
    t.send(CLEAR * 2)
    t.chat_frame("Ask bd to work on this project")
    t.close()
    assert t.pending == hint and not (t.root / "request").exists()

    t.start(cwd, "--resume", journal.stem, "-p", "Next step?")
    continued = skill_request(t, personal)["input"]
    assert [m["content"][0]["text"] for m in continued[-2:]] == ["Access denied", "Next step?"]
    t.respond(result(message("Session continued")))
    t.expect("Session continued")
    t.close()
    assert t.pending == hint

    t.start(cwd, "--resume", "017f22e2-79b0-7cc3-98c4-dc0c0c07398f", "-p", "do not send")
    t.expect("Cannot resume")
    assert t.proc.wait(timeout=4) == 1 and not (t.root / "request").exists()

    # Initial prompts must not wait for trust, even on the first key after /reload.
    before = len(t.transcript)
    t.start(cwd, "-p", "/reload")
    t.chat_frame(RELOADED, reloads=1)
    t.send("After startup reload\r")
    _, user = skill_request(t, personal)["input"]
    assert user["content"][0]["text"] == "After startup reload"
    t.respond(result(message("Reload complete")))
    t.chat_frame("Reload complete", reloads=1)
    t.close()
    t.start(cwd, "-p", "List the guides")
    initial = skill_request(t, personal)
    _, user = initial["input"]
    assert user["role"] == "user" and user["content"][0]["text"] == "List the guides"
    assert "project-guide" not in json.dumps(initial) and "Latest project summary" not in json.dumps(initial)
    t.send("/skill:project-guide still-untrusted\r")
    assert "queued" not in t.chat_frame("Unknown skill.", "Esc stop")
    # Page past the first eight commands and complete the skill while curl is waiting.
    t.send("/")
    first_page = t.chat_frame("Tab complete", "PgUp/PgDn")
    position = re.search(r"\b1/(\d+)\s+·\s+PgUp/PgDn", first_page)
    assert position and int(position[1]) > 9
    total = int(position[1])
    t.send(b"\x1b[6~")
    t.chat_frame("→ /trust", f"9/{total}")
    t.send(DOWN * (total - 9))
    t.chat_frame("→ /skill:personal-guide", f"{total}/{total}")
    t.send("\t")
    t.chat_frame("❯ /skill:personal-guide ", "Enter steer", "Alt+Enter queue")
    t.send("draft-argument\r")
    t.chat_frame("Steering  /skill:personal-guide draft-argument", "1 queued")
    t.respond(result(message("Personal only")))
    t.expect("Personal only")
    history = skill_request(t, personal)["input"]
    assert len(history) == 4 and history[:2] == initial["input"]
    check_expansion(history[-1], "smoke-body-personal", "draft-argument")
    t.respond(result(message("Draft accepted")))
    t.expect("Draft accepted")
    t.close()
    command = "/skill:manual-only smoke-flag-args"
    t.start(cwd, "--approve", "--no-mcp", "-p", command)
    t.expect("▌ " + command)
    _, user = skill_request(t, personal, guide)["input"]
    check_expansion(user, "smoke-body-hidden", "smoke-flag-args")
    t.respond(result(message("Trusted initial prompt")))
    t.expect("Trusted initial prompt")
    t.close()
    assert trust.encode() not in t.transcript[before:]
    assert b"smoke-body-updated" not in t.transcript and b"smoke-body-hidden" not in t.transcript
    assert b"smoke-body-latest" not in t.transcript

    # Only an explicit persistent choice applies to a new process, including -p.
    store = home / ".bd/project-trust.json"
    assert not store.exists()
    t.start(cwd)
    t.expect(trust)
    t.expect("Trust parent folder")
    t.send(DOWN * 2 + ENTER)
    t.expect("Ask bd to work on this project")
    t.close()
    assert store.stat().st_mode & 0o7777 == 0o600
    saved = json.loads(store.read_text())
    assert saved == {cwd: True}
    before = len(t.transcript)
    t.start(cwd, "-p", command)
    _, user = skill_request(t, personal, guide)["input"]
    check_expansion(user, "smoke-body-hidden", "smoke-flag-args")
    t.respond(result(message("Saved project trust")))
    t.expect("Saved project trust")
    t.send("/trust\r")
    t.expect("Saved decision: trusted (here)")
    t.expect("Do not trust")
    t.send(UP + ENTER)
    t.chat_frame("Restart bd", "Ask bd to work on this project")
    t.close()
    assert json.loads(store.read_text()) == {cwd: False}
    t.start(cwd)
    t.expect("Ask bd to work on this project")
    t.send("List the guides\r")
    skill_request(t, personal)
    t.respond(result(message("Project skipped")))
    t.expect("Project skipped")
    t.close()
    assert trust.encode() not in t.transcript[before:]

    # The checkout also lives inside a personal skill. Its original path
    # must not admit a new project source through a bind-mounted alias.
    repo = home / "skill-store/repo"
    outer = skill(repo / "SKILL.md", "Enclosing personal guide", "outer body")
    (repo / ".git").mkdir()
    (repo / "src/.agents/skills").mkdir(parents=True)
    (t.root / "mounted").mkdir()
    t.start("/mock/mounted/src")
    t.expect(trust)
    hidden = repo / ".agents/skills/late/SKILL.md"
    skill(hidden, "Unapproved during consent", "smoke-body-unapproved")
    t.send(ENTER)
    t.expect("Ask bd to work on this project")
    t.send("Check alias\r")
    skill_request(t, personal, outer)
    t.respond(result(call("read", "alias", path=location(hidden))))
    assert skill_request(t, personal, outer)["input"][-1]["output"].startswith("Error:")
    original = (repo / "SKILL.md").read_bytes()
    for name, args in (("write", {"content": "changed"}), ("edit", {"old_text": "outer body", "new_text": "changed"})):
        t.respond(result(call(name, f"mounted-{name}", path="../SKILL.md", **args)))
        assert skill_request(t, personal, outer)["input"][-1]["output"].startswith("Error:")
        assert (repo / "SKILL.md").read_bytes() == original
    t.respond(result(message("Alias checked")))
    t.expect("Alias checked")
    t.close()

    # Follow the live working directory, not its old name, after a rename.
    t.start(location(repo / "src"))
    t.expect(trust)
    t.send(ENTER)
    t.expect("Ask bd to work on this project")
    moved = repo.rename(repo.with_name("moved"))
    (moved / ".agents/skills").rename(moved / "previous")
    replacement = moved / ".agents/skills/new/SKILL.md"
    skill(replacement, "Replacement project", "smoke-body-replaced")
    before_reload = len(t.transcript)
    t.send(b"/reload\r" + DOWN + ENTER)
    t.expect(trust)
    t.expect(location(moved / "src"))
    t.expect("→ Do not trust (this session only)")
    assert RELOADED.encode() not in t.transcript[before_reload:]
    t.send(ENTER)
    t.chat_frame(RELOADED, reloads=1)
    t.send("Check moved project\r")
    moved_outer = (*outer[:2], location(moved / "SKILL.md"))
    skill_request(t, personal, moved_outer)
    t.respond(result(call("read", "renamed", path=location(replacement))))
    assert skill_request(t, personal, moved_outer)["input"][-1]["output"].startswith("Error:")
    t.respond(result(message("Move checked")))
    t.expect("Move checked")
    (moved / "src/.agents/skills").rmdir()
    (moved / "src/.agents").rmdir()
    (moved / "src").rmdir()
    t.send("/reload\r")
    t.chat_frame("Cannot verify the working directory. Skills disabled.", reloads=2)
    t.send("/skill:personal-guide\r")
    t.expect("Unknown skill.")
    t.close()

    entries = check_debug_log(log)
    # Read rounds, explicit turn, resumed group, four -p runs and draft, saved allow/skip, alias and rename.
    assert [e["tool_calls"] for e in entries if e["event"] == "model.finish"] == [
        1, 1, 1, 0, 0, 4, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 0, 1, 0,
    ]
    debug = log.read_text()
    for marker in ("project-guide", "personal-guide", "manual-only", "smoke-", "project summary", "Hidden summary"):
        assert marker not in debug


def enable_auto(t):
    t.send("/settings\r")
    t.expect("Settings")
    t.highlight("Approval")
    t.send(ENTER)
    t.expect("Approval · Bash runs without a sandbox")
    t.expect("→ YOLO (default)")
    t.send(DOWN + ENTER)
    t.expect("approval  Auto")


def tool_details_round(t):
    def mouse(text, index=0):
        row = [y for y, line in enumerate(t.screen.display, 1) if text in line][index]
        return f"\x1b[<0;6;{row}M\x1b[<0;6;{row}m"

    def click(text, index=0):
        t.send(mouse(text, index))

    def visible(names, *labels):
        frame = t.chat_frame(*labels, *(f"item-{name}" for name in names))
        assert {n for n in "abcde" if f"item-{n}" in frame} == set(names), frame
        assert t.statuses()[-1] == "working"
        return "\r\n".join(line.rstrip() for line in frame.replace("│", "").replace("┃", "").splitlines())

    for name in "cde":
        (t.root / "project" / f"{name}.txt").write_text(f"item-{name}")
    t.start()
    t.expect("/login to sign in")
    log = login_with_debug(t)
    t.send("probe\r")
    request = json.loads(t.request()[1])
    for name in "ab":
        item = call("bash", name, command=f"printf item-{name}")
        request = tool_round(t, request, item, f"Exit status: 0\nitem-{name}")
    reads = [call("read", name, path=f"{name}.txt") for name in "cde"]
    t.respond(result(*reads))
    assert json.loads(t.request()[1])["input"] == request["input"] + tool_items(reads, [f"item-{n}" for n in "cde"])
    folded = visible("", "Tool · Bash", "Tool · Read", "Esc stop")
    assert "▎   c.txt\r\n\r\n▎ ✓ Tool · Read" in folded, folded
    click("Tool · Bash", 1)
    visible("b", "Ctrl+O expand")
    click("d.txt")
    visible("bd")
    click("Exit status: 0")
    visible("d", "▎   printf")
    click("item-d")
    visible("", "e.txt", "Ctrl+O expand")
    t.send(b"\x0f")
    visible("bcde", "Ctrl+O collapse")
    termios.tcsetwinsize(t.slave, (30, 110))
    expanded = visible("abcde", "Ctrl+O collapse")
    assert "▎   item-b\r\n\r\n▎ ✓ Tool · Read" in expanded, expanded
    t.send(b"\x0f")
    visible("", "Ctrl+O expand", "d.txt")
    termios.tcsetwinsize(t.slave, (10, 40))
    compact = visible("", "✓ Read    e.txt")
    assert re.search(r"c\.txt[^\r]*\r\n\r\n▎ ✓ Read    d\.txt", compact), compact
    t.send(b"\x1b[<64;4;5M")
    visible("", "↑ History", "printf")
    click("printf", 1)
    visible("b", "↑ History", "Exit status: 0")
    t.send(b"\x1b[F")
    visible("", "e.txt")
    click("d.txt")
    visible("d", "e.txt")
    termios.tcsetwinsize(t.slave, (24, 110))
    visible("bd", "Ctrl+O expand", "Tool · Read")
    click("item-d")
    visible("b", "d.txt")
    click("Exit status: 0")
    visible("", "Ctrl+O expand", "c.txt")
    t.respond(result(message("Inspection complete")))
    t.chat_frame("Inspection complete")
    assert t.statuses()[-1] == "done"
    assert sum(row["event"] == "tool.finish" for row in check_debug_log(log)) == 5
    t.close()

    for name in "abcd":
        body = "item-" + name + ("\n" + "line\n" * 300 if name == "d" else "")
        (t.root / "project" / f"{name}.txt").write_text(body)
    t.start()
    t.chat_frame("Ask bd to work")
    t.send("resize\r")
    t.request()
    t.respond(result(*(call("read", name, path=f"{name}.txt") for name in "abcd")))
    t.request()
    visible("", "Tool · Read", "d.txt")
    stale_click = mouse("✓ Tool · Read")
    prefix, release = stale_click.split("M")
    t.send("q" + prefix)
    t.chat_frame("❯ q")
    termios.tcsetwinsize(t.slave, (14, 50))
    t.chat_frame("❯ q", "✓ Read", "b.txt")
    assert mouse("b.txt") == stale_click
    t.send("M" + release + "draft")
    visible("", "❯ qdraft")
    t.send(CLEAR)
    t.chat_frame("Steer the current task")
    t.send(mouse("d.txt") + "\x1b[<64;6;5M")
    visible("d", "c.txt", "↑ History")
    t.send(b"\x1b[F")
    t.respond(result(message("Resize complete")))
    t.chat_frame("Resize complete")
    t.close()


def run(t):
    t.start()
    t.expect("\x1b[?1049h", raw=True)
    t.expect("\x1b[?1006h\x1b[?1000h", raw=True)
    t.expect(" ◆ bd   /mock/project")
    t.expect("What should we work on?")
    t.expect("/login       Sign in")
    t.expect("/            Browse commands")
    t.expect("bd can edit files and run commands without asking.")
    t.expect("Bash (YOLO) runs as you, without a sandbox.")
    t.expect("bd can read and change files outside this project.")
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
    t.chat_frame("Ask bd to work on this project", cursor=(5, 13))
    termios.tcsetwinsize(t.slave, (24, 110))
    t.chat_frame("Ask bd to work", cursor=(5, 22))
    t.send("/settings\r")
    t.expect("No account connected")
    t.send(ESC)
    t.chat_frame("/login to sign in", "Ask bd to work")
    log = login_with_debug(t)
    assert t.statuses() == ["idle", AUTH, "idle"]
    for choice, query, prompt in [(DOWN, "anthropic", "API key (hidden)"), (b"", "codex", "Paste redirect URL")]:
        t.send("/login\r")
        t.expect("→ Sign in with an account")
        if choice:
            t.send(choice)
            t.expect("→ Sign in with an API key")
        t.send(ENTER)
        t.expect("→ ")
        t.send(query)
        t.highlight(query)
        t.send(ENTER)
        t.expect(prompt)
        t.send(ESC)
        frame = t.chat_frame("Select provider", "❯ " + query)
        assert "auth.openai.com" not in frame
        t.send(ESC)
        t.expect("Select authentication method")
        t.send(ESC)
        t.chat_frame("gpt-5.4-mini  ·  Thinking:", "Ask bd to work")
        t.send("[200~sk-late-paste\x1b[201~\r")
        t.send("/settings\r")
        t.expect("→ Model")
        assert b"sk-late-paste" not in t.transcript
        assert not (t.root / "request").exists()
        t.send(ESC)
        t.chat_frame("gpt-5.4-mini  ·  Thinking:", "Ask bd to work")

    assert t.statuses() == ["idle", AUTH, "idle", AUTH, "idle", AUTH, "idle"]
    # Simulate a refresh in another process. The editor must remain responsive.
    lock = os.open(t.root / "home/.bd", os.O_DIRECTORY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        t.send("/mod")
        t.expect("→ /model")
        t.expect("Choose model")
        t.send(b"\t")
        t.expect("→ /model")
        fcntl.flock(lock, fcntl.LOCK_UN)
        t.send(ENTER)
        t.chat_frame("❯ Type to filter", "Ctrl+S default")
        t.send("openai/gpt-5.4-nano")
        t.chat_frame("❯ openai/gpt-5.4-nano", "→   gpt-5.4-nano [openai]")
        fcntl.flock(lock, fcntl.LOCK_EX)
        t.send(CTRL_S)
        t.expect("Another bd is using ~/.bd")
        fcntl.flock(lock, fcntl.LOCK_UN)
        t.send("/login openai\r")
        t.expect("openai API key (hidden)")
        fcntl.flock(lock, fcntl.LOCK_EX)
        t.send("sk-busy\r")
        t.expect("Another bd is using ~/.bd")
        t.expect("gpt-5.4-mini  ·  Thinking:")
    finally:
        os.close(lock)
    t.send("/settings\r")
    t.expect("→ Model")
    t.send(ENTER)
    t.chat_frame("❯ Type to filter", "Ctrl+S default")
    t.send("openai/gpt-5.4")
    t.chat_frame("❯ openai/gpt-5.4", "→   gpt-5.4 [openai]")
    t.send(CTRL_S)
    t.chat_frame("gpt-5.4  ·  Thinking:", "Ask bd to work")
    t.send("/model\r")
    t.chat_frame("→ ✓ gpt-5.4 [openai] · default", "❯ Type to filter", "openai · gpt-5.4  ·  Thinking:")
    t.send(DOWN + ESC)
    t.chat_frame("gpt-5.4  ·  Thinking:", "Ask bd to work")
    t.close()
    home = t.root / "home" / ".bd"
    assert home.stat().st_mode & 0o777 == 0o700
    for file in ("settings.json", "auth.json"):
        assert (home / file).stat().st_mode & 0o777 == 0o600
    assert json.loads((home / "settings.json").read_text()) == {
        "provider": "openai", "model": "gpt-5.4", "approval": "yolo", "debug": True, "compaction_threshold": 60,
        "codex_imagegen": False,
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
    assert t.statuses() == []
    assert not (t.root / "request").exists()
    for field in ("debug", "codex_imagegen"):
        settings.write_text(json.dumps({**saved, field: "true"}))
        t.start()
        t.expect("debug and codex_imagegen must be true or false")
        assert t.proc.wait(timeout=4) == 1
        assert t.statuses() == []
    assert log.read_bytes() == before_restart
    # Removing debug restores the previous format and must never enable logging.
    settings.write_text(json.dumps({k: v for k, v in saved.items() if k != "debug"}))
    alias_round(t)
    status_round(t)
    capacity_round(t)
    t.start()
    t.expect("gpt-5.4  ·  Thinking:")
    stream_round(t)
    compaction_round(t)
    t.close()
    assert t.statuses()[-8:] == ["working", "done"] * 4
    assert log.read_bytes() == before_restart
    del saved["approval"]  # Simulate an upgrade from a settings file without this field.
    settings.write_text(json.dumps(saved))
    retry_round(t, log)
    position_round(t, log)
    range_round(t, log)
    (home / "trust.json").touch(mode=0o600)
    (home / "trust.json").write_text("{}\n")
    for name, content in (("mcp", '{"mcpServers":{}}'), ("mcp-auth", "[]"), ("mcp-trust", "{}"), ("project-trust", "{}")):
        path = home / f"{name}.json"
        path.touch(mode=0o600)
        path.write_text(content)
    t.start("/mock/parent/project")
    t.expect("Bash (YOLO) runs as you, without a sandbox.")
    t.expect("gpt-5.4  ·  Thinking:")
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
    assert [f["name"] for f in req["tools"]] == ROOT_TOOLS
    assert req["tools"][ROOT_TOOLS.index("bash")]["parameters"] == {
        "type": "object", "properties": {"command": {"type": "string"}},
        "required": ["command"], "additionalProperties": False,
    }
    termios.tcsetwinsize(t.slave, (18, 82))
    t.chat_frame("Enter steer", cursor=(5, 16))
    termios.tcsetwinsize(t.slave, (24, 110))
    t.chat_frame("Enter steer", cursor=(5, 22))
    t.send("next\x1b\r")
    t.expect("Follow-up  next")
    t.send("change\r")
    t.chat_frame("Steering  change", "Follow-up  next", "2 queued")
    item = call("bash", "before-change", command="printf once >> before-change")
    t.respond(result(item))
    history = json.loads(t.request()[1])["input"]
    assert history[:-1] == req["input"] + tool_items([item], ["Exit status: 0\n"]), history[len(req["input"]):]
    assert user_texts(history[-1:]) == ["change"]
    for name in ("alias/auth.json", "alias-file", "alias-trust", "alias-mcp", "alias-mcp-auth", "alias-mcp-trust", "alias-project-trust",
                 "alias-folder/note", "alias-note"):
        t.respond(result(call("read", name, path=name)))
        _, data = t.request()
        assert "sk-dummy-private" not in data and "private-alias-marker" not in data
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
    yolo = tool_round(t, yolo, call("bash", "test", command="grep after note.txt"), "Exit status: 0\nafter\n")
    compact = t.chat_frame("▎ ✓ Tool · Read", "▎   note.txt", "▎ ✓ Tool · Bash", "▎   grep")
    assert "grep after note.txt" not in compact
    t.send(b"\x0f")
    t.chat_frame("▎   $ grep after note.txt", "▎   Exit status: 0", "▎   after")
    t.send(b"\x0f")
    # A long command and a tiny window must not reintroduce the review screen.
    termios.tcsetwinsize(t.slave, (6, 40))
    t.chat_frame("Esc stop", cursor=(3, 5))
    long_call = call("bash", "long", command="printf ok # " + "x" * 160)
    yolo = tool_round(t, yolo, long_call, "Exit status: 0\nok")
    termios.tcsetwinsize(t.slave, (24, 110))
    t.chat_frame("Enter steer", cursor=(5, 22))
    t.respond(result(message("Tests passed")))
    t.expect("Tests passed")
    assert json.loads(t.request()[1])["input"][-1]["content"][0]["text"] == "next"
    t.respond("{}", 403)
    t.expect("choose another model")
    assert t.statuses() == ["idle", "working", "done", "working", "error"]
    project = t.root / "original/project"
    assert (project / "before-change").read_text() == "once"
    assert (t.root / "project/note.txt").read_text() == "outside"
    assert (project / "note.txt").read_text() == "after"

    enable_auto(t)
    t.send("check again\r")
    auto = json.loads(t.request()[1])
    assert auto["model"] == yolo["model"]
    assert auto["input"][:len(yolo["input"])] == yolo["input"]
    for before, after in zip(yolo["tools"], auto["tools"], strict=True):
        if before["name"] == "codemode":
            assert before["parameters"] == after["parameters"] and "approved" in after["description"]
        elif before["name"] != "bash":
            assert before == after
    bash = auto["tools"][ROOT_TOOLS.index("bash")]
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
    auto = tool_round(t, auto, skip, "Skipped by model: Not requested")
    t.expect("Skipped by model: Not requested")
    assert not (project / "omitted").exists()
    approved = call("bash", "allow", reason="Check write", risk="high", approved=True, command="printf yes > marker")
    tool_round(t, auto, approved, "Exit status: 0\n")
    assert (project / "marker").read_text() == "yes"
    assert b"user denied" not in t.transcript and b"Allow once" not in t.transcript

    # Both commands must start before the first can succeed. The model sees FIFO results.
    t.respond(result(
        call("bash", "first", reason="Wait for sibling", risk="low", approved=True,
             command="touch first; for i in {1..100}; do if test -e second; then echo first; exit; fi; sleep .02; done; exit 1"),
        call("bash", "second", reason="Signal sibling", risk="low", approved=True,
             command="touch second; echo second"),
        call("bash", "denied", reason="Skip sibling", risk="low", approved=False, command="touch denied"),
    ))
    outputs = json.loads(t.request()[1])["input"][-3:]
    assert [(row["call_id"], row["output"]) for row in outputs] == [
        ("first", "Exit status: 0\nfirst\n"), ("second", "Exit status: 0\nsecond\n"),
        ("denied", "Skipped by model: Skip sibling"),
    ]
    assert not (project / "denied").exists()

    # Cancel while two siblings are done, including one after a still-running call.
    markers = [project / "pid1", project / "pid2"]
    sleepers = [call("bash", marker.name, reason="Wait", risk="medium", approved=True,
                     command=f"echo $$ > {marker.name}; exec sleep 30") for marker in markers]
    t.respond(result(
        call("bash", "skip-live", reason="Not needed", risk="low", approved=False, command="touch not-needed"),
        sleepers[0],
        call("bash", "kept", reason="Finish early", risk="low", approved=True, command="echo preserved"),
        sleepers[1],
    ))
    t.expect("2 of 4 finished")
    t.send(b"\x0f")
    for text in ("touch not-needed", "pid1; exec sleep 30", "echo preserved", "pid2; exec sleep 30"):
        t.expect(text)
    t.send(b"\x0f")
    for _ in range(300):
        if all(marker.exists() and marker.stat().st_size for marker in markers):
            break
        t.read(0.02)
    processes = [Path("/proc") / marker.read_text().strip() for marker in markers]
    assert len(set(processes)) == 2 and all(process.exists() for process in processes)
    t.send(CLEAR + CTRL_D + b"keep running")
    t.chat_frame("2 of 4 finished", "keep running", "Esc stop")
    assert all(process.exists() for process in processes)
    t.send(CLEAR + ESC)
    t.expect("Stopped.")
    assert t.statuses()[-3:] == ["idle", "working", "idle"]
    assert not any(process.exists() for process in processes)
    assert not (t.root / "request").exists() and not (project / "not-needed").exists()
    entries = [r for r in check_debug_log(log) if r["event"] == "tool.finish"][-4:]
    assert [r["result"] for r in entries] == ["skipped", "cancelled", "ok", "cancelled"]
    journal, = (p for p in (home / "sessions").glob("*.jsonl") if '"skip-live"' in p.read_text())
    rows = [json.loads(line) for line in journal.read_text().splitlines()]
    outputs = [r for r in rows if r["type"] == "output" and r["call_id"] in {"skip-live", "pid1", "kept", "pid2"}]
    assert [(r["call_id"], r["status"]) for r in outputs] == [
        ("skip-live", "skipped"), ("pid1", "interrupted"), ("kept", "ok"), ("pid2", "interrupted"),
    ]
    assert outputs[2]["output"] == "Exit status: 0\npreserved\n"

    # Another bd instance signs in with a different key for the same provider.
    other = Terminal(t.root)
    try:
        other.start()
        other.expect("/resume      Resume a session")
        other.expect("Bash (Auto) runs as you, without a sandbox.")
        other.expect("gpt-5.4  ·  Thinking:")
        other.send("/login openai\r")
        other.expect("openai API key (hidden)")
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
    t.send("/login openai-codex\r")
    browser_prompt(t)
    t.send("http://localhost:1455/auth/callback?code=failed-code&state=wrong\r")
    assert "auth.openai.com" not in t.chat_frame("Invalid redirect URL")
    assert (home / "auth.json").read_bytes() == saved
    assert not (t.root / "request").exists()
    token = login_codex(t)
    assert t.statuses()[-6:] == [AUTH, "working", "error", AUTH, "working", "idle"]
    save_model(t, "openai-codex/gpt-6.3-astra")
    assert not (t.root / "request").exists()
    t.send("check\r")
    raw, data = t.request()
    assert "ChatGPT-Account-Id: dummy" in raw and "sk-dummy-private" not in raw and "sk-different-key" not in raw
    request = json.loads(data)
    assert request["model"] == "gpt-6.3-astra" and request["tools"] == auto["tools"]
    assert "check again" in user_texts(request["input"]) and user_texts(request["input"])[-1] == "check"
    lines = "\n".join(f"line {i}" for i in range(30)) + "\nCodex ready"
    t.respond(result(message(lines)))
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
    t.chunk(unfinished("cancelled text"))
    t.expect("cancelled text")
    t.send("not now\x1b\r")
    t.chat_frame("Follow-up  not now", "Esc stop")
    t.send(ESC)
    discard_stopped(t, "not now")
    assert "Interrupted response" in t.screen.text
    assert not (project / "never-written").exists()
    t.send("/settings\r")
    t.expect("Settings  ·  openai-codex")
    assert "On" in t.highlight("Debug mode")
    t.send(ENTER)
    t.expect("→ On")
    t.send(UP + ENTER)
    t.expect("debug  Off")
    entries = check_debug_log(log)
    follow_up = next(r for r in entries if r.get("status") == 403 and r["event"] == "model.finish")
    read = next(r for r in entries if r.get("tool") == "read" and r.get("result") == "ok")
    assert read["output_bytes"] == 5 and not read["ranged"] and not read["truncated"]
    turn = [r for r in entries if r.get("turn_id") == read["turn_id"]]
    assert any(r.get("edit_count") == 1 for r in turn)
    assert {r["tool_calls"] for r in turn if r["event"] == "model.finish"} == {0, 1}
    assert follow_up["turn_id"] != read["turn_id"]
    assert any(r.get("error") == "auth" and r["event"] == "login.finish" for r in entries)
    assert {r["result"] for r in entries if r["event"] == "tool.finish"} == {"ok", "error", "skipped", "cancelled"}
    assert sum(r.get("tool") == "bash" and r.get("result") == "cancelled" for r in entries) == 2
    assert entries[-1]["event"] == "model.finish" and entries[-1]["result"] == "cancelled"
    assert not (project / ".bd/debug.log").exists() and not (t.root / "project/.bd/debug.log").exists()
    stopped = log.read_bytes()
    t.send("disabled request\r")
    _, data = t.request()
    assert "cancelled text" not in data and "never-written" not in data
    t.respond(result(message("Disabled reply")))
    t.expect("Disabled reply")
    t.close()
    assert t.statuses()[-1] == "done"
    assert log.read_bytes() == stopped

    # A failed refresh retires the login but preserves the model preference.
    selection = (home / "settings.json").read_bytes()
    auth = home / "auth.json"
    records = json.loads(auth.read_text())
    assert records.pop("openai")["key"] == "sk-different-key"
    records["openai-codex"]["expires"] = 1
    auth.write_text(json.dumps(records))
    t.start()
    t.expect("gpt-6.3-astra  ·  Thinking:")
    t.send("interrupt refresh\r")
    raw, data = t.request()
    assert "oauth/token" in raw and "dummy-refresh" in data
    t.send(ESC)
    t.expect("Stopped.")
    t.send("/settings\r")
    t.expect("No account connected")
    t.send(ESC)
    t.chat_frame("/login to sign in")
    t.close()
    assert "openai-codex" not in json.loads(auth.read_text())

    auth.write_text(json.dumps(records))
    t.start()
    t.expect("gpt-6.3-astra  ·  Thinking:")
    t.send("refresh\r")
    raw, data = t.request()
    assert "oauth/token" in raw and "dummy-refresh" in data
    t.respond("{}", 401)
    t.expect("/login to sign in")
    t.send("/settings\r")
    t.expect("No account connected")
    t.send(ESC)
    t.chat_frame("/login to sign in")
    t.close()
    t.start()
    t.expect("/login to sign in")
    t.send("/model\r")
    t.expect("Use /login to configure a chat model")
    t.send("do not send\r")
    t.expect("Use /login to sign in first")
    t.send("/settings\r")
    t.expect("No account connected")
    t.send(ENTER)
    t.expect("Select authentication method:")
    t.send(ESC)
    t.chat_frame("/login to sign in", "Ask bd to work")
    t.close()
    assert (home / "settings.json").read_bytes() == selection
    assert not (t.root / "request").exists()
    assert log.read_bytes() == stopped
    # Replace ~/.bd between the model request and its automatic file read.
    t.start("/mock/home")
    t.expect("/login to sign in")
    t.send("/login openai\r")
    t.expect("openai API key (hidden)")
    t.send("sk-original-session\r")
    t.expect("Key saved")
    t.send("/model openai/gpt-5.4-mini\r")
    t.chat_frame("gpt-5.4-mini  ·  Thinking:")
    t.send("/settings\r")
    t.expect("Settings")
    assert "Off" in t.highlight("Debug mode")
    t.send(ENTER)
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
    assert t.statuses() == ["idle", AUTH, "idle", "working", "error"]
    assert t.transcript.rindex(b"\x1b]7501;") < t.transcript.rindex(b"\x1b[?1049l")
    assert termios.tcgetattr(t.slave) == t.before
    assert not (t.root / "request").exists()
    assert not log.exists() and (home.with_name("previous") / "debug.log").read_bytes() == prior
    protected = [t.transcript, prior, selection]
    protected.extend(path.read_bytes() for path in (home.with_name("previous") / "sessions").glob("*.jsonl"))
    for secret in (b"sk-dummy-private", b"dummy-refresh", b"dummy-code", b"failed-code", token.encode(),
                   b"sk-different-key", b"sk-replaced-private", b"sk-original-session", b"sk-busy", b"/auth/callback?code"):
        assert all(secret not in data for data in protected)


def blood(uid, code):
    return call("codemode", uid, language="blood", code=code.strip())


def blood_script(uid, code):
    return call("codemode", uid, language="blood-script", code=code.strip())


def script_output(output, *, failed=False):
    state = "failed" if failed else "completed"
    header = re.match(rf"Script {state}\nWall time [0-9]+\.[0-9] seconds\nOutput:\n", output)
    assert header, output[:300]
    body = output[header.end():]
    if failed:
        assert "Script error:\n" in body, body
    return body


def codemode_schema(tool, language):
    assert tool["parameters"] == {
        "type": "object", "additionalProperties": False, "required": ["language", "code"],
        "properties": {"language": {"type": "string", "enum": [language]}, "code": {"type": "string"}},
    }


def codemode_request(t, auto, language="blood"):
    request = json.loads(t.request()[1])
    check_agent_prompt(request)
    tools = {item["name"]: item for item in request["tools"]}
    assert list(tools) == ROOT_TOOLS, tools.keys()
    tool = tools["codemode"]
    assert tool["strict"] and ("approved" in tool["description"]) == auto
    codemode_schema(tool, language)
    return request


SPILL_REFERENCE = r"bd-spill://[A-Za-z0-9._-]+"


def script_output_round(t):
    project = t.root / "project"
    pictures = dict(zip(("first.png", "second.png"), PNG_PIXELS, strict=True))
    for name, png in pictures.items():
        (project / name).write_bytes(base64.b64decode(png))
    t.start()
    t.expect("/login to sign in")
    log = login_with_debug(t)
    t.send("Inspect script output\r")
    request = codemode_request(t, False, "blood-script")
    calls = [
        blood_script("literal", '''
text("Error: literal β")
console.log("detail", {n:1})
console.warn("again", true)
return {ok:true,items:[1,null,"two"]}'''),
        blood_script("empty", '''
exit()
await tools.write({path:"after-exit",content:"unexpected"})'''),
        blood_script("pictures", '''
let first = await tools.read({path:"first.png"})
text(first.note)
image(first)
let second = await tools.read({path:"second.png"})
text(second.note)
image(second)'''),
    ]
    t.respond(result(*calls))
    history = json.loads(t.request()[1])["input"]
    literal, empty, parts = [row["output"] for row in history[-3:]]
    assert history == request["input"] + tool_items(calls, [literal, empty, parts])
    assert script_output(literal) == ('==> text 1/2 <==\nError: literal β\n==> text 2/2 <==\n'
                                      '{"ok":true,"items":[1,null,"two"]}\n'
                                      '<console_output>\ndetail {"n":1}\nagain true\n</console_output>')
    assert script_output(empty) == "" and not (project / "after-exit").exists()
    assert len(parts) == 4, parts
    blocks, references = [], []
    for i, (name, png) in enumerate(pictures.items(), 1):
        label, image = parts[2 * i - 2:2 * i]
        text = label["text"]
        assert label == {"type": "input_text", "text": text}
        body = script_output(text) if i == 1 else text
        path, = re.findall(SPILL_REFERENCE, body)
        references.append(path)
        assert body == (f"==> text {i}/2 <==\nRead image file {name} [image/png]\n"
                        f"[Image saved to {path} (image/png, 70B)]"), body
        url = "data:image/png;base64," + png
        assert image == {"type": "input_image", "image_url": url, "detail": "auto"}
        blocks.extend([{"type": "text", "text": text}, {"type": "image", "image": url}])
        (project / name).unlink()
    assert references[0] != references[1]
    saved = agent_call(t, "read", "saved-image", path=references[0], offset=None, limit=None)
    assert saved == [{"type": "input_text", "text": f"Read image file {references[0]} [image/png]"}, parts[1]]

    invalid = agent_call(t, "codemode", "bad-image", language="blood-script", code='''
text("before")
image("data:image/png;base64,???")
await tools.write({path:"after-image",content:"unexpected"})''')
    assert script_output(invalid, failed=True) == (
        "before\nScript error:\nError: CodeMode: invalid script image. Changes may have been applied. "
        "Check before retrying.\n\nNo tool calls were made.")
    assert not (project / "after-image").exists()
    failure = blood_script("nonzero", '''
await tools.write({path:"kept",content:"once"})
let r = await tools.bash({command:"printf failure-marker; exit 7"})
return {exit_code:r.exit_code,output:r.output,truncated:r.truncated}''')
    blocked = call("write", "blocked", path="after-failure", content="unexpected")
    t.respond(result(failure, blocked))
    history = json.loads(t.request()[1])["input"]
    failed = history[-2]["output"]
    assert script_output(failed, failed=True) == (
        '{"exit_code":7,"output":"failure-marker","truncated":false}\nScript error:\n'
        'Error: CodeMode: an action failed. Changes may have been applied. Check before retrying.\n\n'
        'Tool calls made before the failure (they are not undone): 1. write: ok, 2. bash: failed')
    skipped = "Skipped: an earlier action failed. Reassess before continuing."
    assert history[-4:] == tool_items([failure, blocked], [failed, skipped])
    assert (project / "kept").read_text() == "once" and not (project / "after-failure").exists()
    t.respond(result(message("Output checked")))
    t.chat_frame("Output checked")
    t.close()

    journal, = (log.parent / "sessions").glob("*.jsonl")
    rows = [json.loads(line) for line in journal.read_text().splitlines()]
    mixed, = [row for row in rows if row["type"] == "block_output"]
    assert mixed == {"type": "block_output", "version": 1, "call_id": "pictures", "status": "ok", "truncated": False,
                     "output": "\n".join(part["text"] for part in parts[::2]), "blocks": blocks}
    outputs = [r for r in rows if r["type"] == "output"]
    assert [(r["call_id"], r["status"], r["output"]) for r in outputs[:-1]] == [
        ("literal", "ok", literal), ("empty", "ok", empty), ("bad-image", "error", invalid), ("nonzero", "error", failed)]
    assert outputs[-1]["call_id"] == "blocked" and outputs[-1]["output"] == skipped
    t.start("/mock/project", "-r", journal.stem, "-p", "Check saved output")
    replay = codemode_request(t, False, "blood-script")["input"]
    assert replay[1:len(history)] == history[1:]
    expired = agent_call(t, "read", "expired", path=references[0], offset=None, limit=None)
    assert expired == "Error: Invalid or expired CodeMode output reference.", expired
    t.respond(result(message("Replay checked")))
    t.chat_frame("Replay checked")
    t.close()
    entries = check_debug_log(log)
    assert [r["result"] for r in entries if r["event"] == "tool.finish" and r["tool"] == "codemode"] == [
        "ok", "ok", "ok", "error", "error"]
    debug = log.read_text()
    assert not any(s in debug for s in ("iVBORw0K", "data:image", "bd-spill://", "first.png", "literal β", "failure-marker"))
    assert b"iVBORw0K" not in t.transcript
    print("bd CodeMode: text, JSON, console, exit, two images in order, replay, invalid image and nonzero exit passed")


def script_spill_round(t):
    project = t.root / "project"
    page, half = 48 * 1024, 512 * 1024
    stdout = "".join(chr(ord("A") + i) * page for i in range(22))[:2 * half + 1]
    stdout = stdout[:half] + "!" + stdout[-half:]
    (project / "stdout.txt").write_text(stdout)
    head, hidden, tail = "📎" + "h" * 19998, "cm-private-hidden", "t" * 19999 + "β"
    full = head + hidden + tail
    (project / "long.txt").write_text(full)
    t.start()
    t.expect("/login to sign in")
    log = login_with_debug(t)
    save_model(t, "openai/gpt-5.4-pro")
    t.send("Inspect captured output\r")
    request = codemode_request(t, False, "blood-script")
    capture = blood_script("capture", '''
let below = await tools.bash({command:"head -c 1048575 stdout.txt"})
let exact = await tools.bash({command:"head -c 1048576 stdout.txt"})
let large = await tools.bash({command:"printf x >> runs; head -c 1048577 stdout.txt"})
await tools.write({path:"preview.txt",content:large.output})
return {lengths:[below.output.length,exact.output.length],truncated:[below.truncated,exact.truncated,large.truncated],
exit_code:large.exit_code,wall_time_seconds:large.wall_time_seconds,full_output_path:large.full_output_path}''')
    truncate = blood_script("truncate", 'return await tools.read({path:"long.txt"})')
    t.respond(result(capture, truncate))
    history = json.loads(t.request(timeout=30)[1])["input"]
    summary, preview = [row["output"] for row in history[-2:]]
    assert history == request["input"] + tool_items([capture, truncate], [summary, preview])
    info = json.loads(script_output(summary))
    path = info.pop("full_output_path")
    elapsed = info.pop("wall_time_seconds")
    assert re.fullmatch(SPILL_REFERENCE, path) and type(elapsed) in (int, float) and elapsed >= 0
    assert info == {"lengths": [1048575, 1048576], "truncated": [False, False, True], "exit_code": 0}
    assert (project / "preview.txt").read_text() == stdout[:half] + "\n\n[... 1 bytes omitted ...]\n\n" + stdout[-half:]
    reference, = re.findall(SPILL_REFERENCE, preview)
    assert script_output(preview) == (
        "Warning: truncated output (original token count: 10005)\nTotal output lines: 1\nOmitted UTF-16 units: 17\n\n"
        f"{head}…5 tokens truncated…{tail}\n\n[Full output: {reference} (read with offset/limit)]")
    journal, = (log.parent / "sessions").glob("*.jsonl")
    saved = journal.read_text()
    assert hidden not in saved and stdout[:64] not in saved
    assert [(r["status"], r["truncated"]) for r in map(json.loads, saved.splitlines()) if r["type"] == "output"] == [
        ("ok", False), ("ok", True)]
    files = [p for p in (log.parent / "spills").rglob("*") if p.is_file()]
    assert len(files) == 2 and all(f.stat().st_mode & 0o7777 == 0o600 for f in files)
    pages = [stdout[start:start + page] for start in range(0, len(stdout), page)]
    reads = [call("read", "full", path=reference, offset=1, limit=1)]
    outputs = ["Lines 1–1 of 1\n" + full]
    for i, chunk in enumerate(pages, 1):
        reads.append(call("read", f"page-{i}", path=path, offset=i, limit=1))
        outputs.append(f"Lines {i}–{i} of {len(pages)}\n{chunk}")
    t.respond(result(*reads))
    assert json.loads(t.request(timeout=30)[1])["input"] == history + tool_items(reads, outputs)
    t.respond(result(message("Captures checked")))
    t.chat_frame("Captures checked")
    t.close()
    assert (project / "runs").read_bytes() == b"x" and not any(f.exists() for f in files)
    entries = check_debug_log(log)
    assert [(r["result"], r["truncated"]) for r in entries if r["event"] == "tool.finish" and r["tool"] == "codemode"] == [
        ("ok", False), ("ok", True)]
    debug = log.read_text()
    assert not any(s in debug for s in (hidden, head[-64:], stdout[:64], "stdout.txt", "preview.txt", "bd-spill://"))
    print(f"bd CodeMode: 1 MiB ±1 Bash capture, {len(pages)} exact read pages, private full text and cleanup passed")


def script_login(t, prompt, *, auto=False):
    termios.tcsetwinsize(t.slave, (42, 130))
    t.start(private=True)
    t.expect("/login to sign in")
    log = login_with_debug(t)
    if auto:
        enable_auto(t)
    t.send(prompt + "\r")
    return log, codemode_request(t, auto, "blood-script")


def script_barrier(t, events, count):
    deadline = time.monotonic() + 10
    while True:
        seen = events()
        if len(seen) >= count:
            return seen
        if (t.root / "request").exists():
            raise AssertionError(("script returned before barrier", seen, json.loads(t.request()[1])["input"][-1]))
        assert time.monotonic() < deadline, ("missing barrier", count, seen)
        t.read(0.02)


def script_marks(t, name, count):
    path = t.root / "project" / name
    return script_barrier(t, lambda: path.read_text().splitlines() if path.exists() else [], count)


def script_reply(t, item, *, failed=False):
    history = json.loads(t.request(timeout=15)[1])["input"]
    output = history[-1]["output"]
    assert history[-2:] == tool_items([item], [output]), history[-2:]
    return script_output(output, failed=failed)


def script_exchange(t, uid, code, *, failed=False):
    item = call("codemode", uid, language="blood-script", code=code)
    t.respond(result(item))
    return script_reply(t, item, failed=failed)


def bash_gate(path):
    return f"until test -s {path}; do (( SECONDS < 20 )) || exit 99; sleep .02; done"


def script_schedule_round(t):
    project = t.root / "project"
    log, _ = script_login(t, "Race the gated commands")
    first = f"echo 'start(1)' >> trace; {bash_gate('one')}; echo 'finish(1)' >> trace; printf 1"
    second = f"{bash_gate('trace')}; echo 'start(2)' >> trace; {bash_gate('two')}; echo 'finish(2)' >> trace; printf 2"
    race = blood_script("race", f'''
let a = tools.bash({{command:"{first}"}})
let b = tools.bash({{command:"{second}"}})
let any = Promise.any([a,b])
let winner = await Promise.race([a,b])
if winner.output != "2" {{ return "wrong winner" }}
let next = ["echo 'resume(",winner.output,")' >> trace; echo 'start(3)' >> trace; echo 'finish(3)' >> trace; printf 3"].join("")
let c = tools.bash({{command:next}})
let ordered = Promise.all([a,b,c])
let loser = await a
return [winner.output,(await any).output,loser.output,(await ordered).map(r=>r.output)]''')
    t.respond(result(race))
    trace = ["start(1)", "start(2)"]
    assert script_marks(t, "trace", 2) == trace
    t.chat_frame("CodeMode · 2 tools", "Esc stop")
    (project / "two").write_text("go")
    trace.extend(["finish(2)", "resume(2)", "start(3)", "finish(3)"])
    assert script_marks(t, "trace", 6) == trace
    (project / "one").write_text("go")
    assert json.loads(script_reply(t, race)) == ["2", "2", "1", ["1", "2", "3"]]

    ids = [str(i) for i in range(1, 37)]
    commands = [f"echo +{i} >> batch; {bash_gate('release')}; echo -{i} >> batch; printf {i}" for i in ids]
    batch = blood_script("batch", f'''
let calls = {json.dumps(commands)}.map(cmd => tools.bash({{command:cmd}}))
return (await Promise.all(calls)).map(r=>r.output)''')
    t.respond(result(batch))
    assert sorted(script_marks(t, "batch", 4)) == ["+1", "+2", "+3", "+4"]
    t.chat_frame("CodeMode · 4 tools", "Esc stop")
    (project / "release").write_text("go")
    assert json.loads(script_reply(t, batch)) == ids
    t.respond(result(message("Scheduling checked")))
    t.chat_frame("Scheduling checked", "Ask bd to work")
    t.close()
    assert (project / "trace").read_text().splitlines() == trace + ["finish(1)"]
    events = (project / "batch").read_text().splitlines()
    assert sorted(events) == sorted(sign + i for i in ids for sign in "+-"), events
    active = set()
    for event in events:
        if event.startswith("+"):
            active.add(event[1:])
            assert len(active) <= 4, events
        else:
            active.remove(event[1:])
    assert not active
    assert [e["result"] for e in check_debug_log(log) if e["event"] == "tool.finish"] == ["ok", "ok"]
    print("bd CodeMode:", *trace, "before release(1); loser awaited, ordered all, 36 actions once, peak 4")


def script_failure_round(t):
    project = t.root / "project"
    log, _ = script_login(t, "Check failed actions in flight", auto=True)
    commands = [f"echo {i} >> started; {bash_gate('release')}; printf x >> kept" for i in range(1, 4)]
    commands.extend([f"echo 4 >> started; {bash_gate('fail')}; exit 7", "touch denied"])
    item = blood_script("latch", f'''
let skip = await tools.bash({{command:"touch declined",reason:"Skip",risk:"low",approved:false}}).catch(e=>"declined")
let calls = {json.dumps(commands)}.map(cmd=>tools.bash({{command:cmd,reason:"Check",risk:"low",approved:true}}))
let rows = await Promise.allSettled(calls)
let later = await tools.write({{path:"late",content:"no"}}).catch(e=>"blocked")
return [skip,rows.map(r=>r.status),rows[3].value.exit_code,later,await tools.read({{path:"kept"}})]''')
    t.respond(result(item))
    assert sorted(script_marks(t, "started", 4)) == ["1", "2", "3", "4"]
    t.chat_frame("CodeMode · 4 tools", "Esc stop")
    (project / "fail").write_text("go")
    t.chat_frame("! Tool · Bash", "CodeMode · 3 tools", "Esc stop")
    (project / "release").write_text("go")
    body = script_reply(t, item, failed=True)
    value, error = body.split("\nScript error:\n")
    assert json.loads(value) == ["declined", ["fulfilled"] * 4 + ["rejected"], 7, "blocked", "xxx"], body
    assert "an action failed" in error, error
    outcomes = ["bash: skipped", *["bash: ok"] * 3, "bash: failed", "bash: skipped", "write: skipped", "read: ok"]
    for i, status in enumerate(outcomes, 1):
        assert error.count(f"{i}. {status}") == 1, error
    t.respond(result(message("Failure latch checked")))
    t.chat_frame("Failure latch checked", "Ask bd to work")
    t.close()
    assert (project / "kept").read_text() == "xxx"
    assert not any((project / name).exists() for name in ("declined", "denied", "late"))
    assert [e["result"] for e in check_debug_log(log) if e["event"] == "tool.finish"] == ["error"]
    print("bd CodeMode: Auto refusal, overlapping exit 7, three in-flight results, queued and caught actions blocked")


def script_cancel_round(t):
    project = t.root / "project"
    log, _ = script_login(t, "Interrupt pending commands")

    def locked(name):
        with (project / name).open() as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            return False

    wait = blood_script("pending", '''
await tools.bash({command:"printf x >> saved"})
let a = tools.bash({command:"exec 3>>normal; flock -n 3 || exit 1; echo normal >> started; exec sleep 30"})
let b = tools.bash({command:"(trap '' TERM; exec 3>>child; flock -n 3 || exit 1; echo child >> started; exec sleep 30) & wait"})
await Promise.all([a,b])
return await tools.write({path:"late",content:"no"})''')
    t.respond(result(wait, call("write", "later", path="later", content="no")))
    assert sorted(script_marks(t, "started", 2)) == ["child", "normal"]
    t.chat_frame("CodeMode · 2 tools", "Esc stop")
    assert locked("normal") and locked("child")
    t.send(ESC)
    stopped = "Stopped. Already completed actions are not undone."
    frame = t.chat_frame(stopped, "! Interrupted Tool · CodeMode", "Ask bd to work")
    assert frame.count("! Interrupted Tool · Bash") == 2, frame
    assert not locked("normal") and not locked("child") and not (t.root / "request").exists()

    t.send("Interrupt computation\r")
    codemode_request(t, False, "blood-script")
    t.respond(result(blood_script("spin", '''
fn spin() { Promise.resolve().then(spin); return 0 }
spin()
return await Promise.race([])''')))
    t.chat_frame("Running CodeMode", "Esc stop")
    t.send("compute probe")
    t.chat_frame("Running CodeMode", "❯ compute probe", "Esc stop")
    t.send(CLEAR + ESC)
    t.chat_frame(stopped, "! Interrupted Tool · CodeMode", "Ask bd to work")
    assert not (t.root / "request").exists()

    t.send("Check recovery\r")
    codemode_request(t, False, "blood-script")
    lost = agent_call(t, "codemode", "lost", language="blood-script", code="return await Promise.race([])")
    assert "never_resolving_promise" in script_output(lost, failed=True), lost
    fresh = agent_call(t, "codemode", "fresh", language="blood-script", code='return await tools.read({path:"saved"})')
    assert script_output(fresh) == "x", fresh
    t.respond(result(message("Recovery checked")))
    t.chat_frame("Recovery checked", "Ask bd to work")
    t.close()
    assert sorted((project / "started").read_text().splitlines()) == ["child", "normal"]
    assert (project / "saved").read_text() == "x" and not any((project / name).exists() for name in ("late", "later"))
    journal, = (log.parent / "sessions").glob("*.jsonl")
    rows = [json.loads(line) for line in journal.read_text().splitlines()]
    outputs = [r for r in rows if r["type"] == "output"]
    assert [r["call_id"] for r in outputs] == ["pending", "later", "spin", "lost", "fresh"]
    assert [r["output"] for r in outputs[:3]] == ["Interrupted. Side effects may have occurred. Do not retry."] * 3
    assert [r["status"] for r in outputs if r["call_id"] != "later"] == ["interrupted", "interrupted", "error", "ok"]
    print("bd CodeMode: Esc stopped two pending commands, TERM-resistant child and compute; dead wait failed, fresh read passed")


def script_options_round(t):
    project = t.root / "project"
    full = "L" * 40_001
    (project / "large.txt").write_text(full)
    log, _ = script_login(t, "Check script budgets and deadlines")
    previews = [(0, "\n", 12, "…3 tokens truncated…"), (1, "\r\n", 8, "📎…2 tokens truncated…βZ")]
    for budget, eol, omitted, preview in previews:
        code = eol.join([f'  // @options: {{"max_output_tokens": {budget}}}',
                         f'await tools.bash({{command:"printf {budget} >> budget-runs"}})',
                         'return "📎withheldβZ"'])
        body = script_exchange(t, f"budget-{budget}", code)
        reference, = re.findall(SPILL_REFERENCE, body)
        assert body == ("Warning: truncated output (original token count: 3)\nTotal output lines: 1\n"
                        f"Omitted UTF-16 units: {omitted}\n\n{preview}\n\n[Full output: {reference} (read with offset/limit)]")
        saved = script_exchange(t, f"spill-{budget}", f'return await tools.read({{path:"{reference}"}})')
        assert saved == "📎withheldβZ"
    assert (project / "budget-runs").read_text() == "01"
    maximum = script_exchange(t, "maximum", '''// @options: {"max_output_tokens": 9007199254740991, "timeout_ms": 2147483647}
return await tools.read({path:"large.txt"})''')
    assert maximum == full

    timed = script_exchange(t, "deadline", f'''// @options: {{"timeout_ms": 1000}}
text("before waiting")
await tools.bash({{command:"printf x >> started; {bash_gate('release')}"}})
return await tools.write({{path:"late",content:"unexpected"}})''', failed=True)
    assert timed.startswith("before waiting\nScript error:\n") and "timed out" in timed and timed.count("1. bash: ") == 1
    fresh = script_exchange(t, "fresh", 'return "// @options: " + (await tools.read({path:"started"}))')
    assert fresh == "// @options: x" and not (project / "late").exists()
    t.respond(result(message("Options checked")))
    t.chat_frame("Options checked", "Ask bd to work")
    t.close()
    entries = check_debug_log(log)
    assert [(e["result"], e["truncated"]) for e in entries if e["event"] == "tool.finish"] == [
        ("ok", True), ("ok", False), ("ok", True), ("ok", False), ("ok", False), ("error", False), ("ok", False)]
    debug = log.read_text()
    assert not any(s in debug for s in ("withheld", "budget-runs", "bd-spill://", full[:64], "before waiting"))
    print("bd CodeMode: zero and one token previews, full spills, maximum options, partial output on timeout and fresh run passed")


def script_diagnostics_round(t):
    project = t.root / "project"
    log, _ = script_login(t, "Check script errors before and after a call")
    write = 'await tools.write({path:"preflight",content:"β"})\r\n'
    directive = '// @options: {"timeout_ms": 60000}\r\n'
    prefix = directive + write
    example = '// @options: {"max_output_tokens":'
    cases = [
        ("invalid", '// @options: {"timeout_ms":0}\n' + write, b"0", "invalid_options", example),
        ("unknown", '// @options: {"timeout":1}\n' + write, b'"timeout"', "invalid_options", example),
        ("misplaced", write + directive + "return 1", b"//", "invalid_options", example),
        ("pop", prefix + "return [1].pop()", b"pop", "unknown_method", "items.slice(-1)[0]"),
        ("loop", prefix + "for (let t of tools) { text(t) }", b"(let", "syntax", "for t in tools { ... }"),
        ("callback", prefix + "return [].map(items => items.pop())", b"pop", "unknown_method", "items.slice(-1)[0]"),
    ]
    for uid, code, token, reason, correction in cases:
        body = script_exchange(t, uid, code, failed=True)
        offset = code.encode().index(token)
        assert re.search(rf"\b{reason} at byte {offset}\b", body) and correction in body, uid
        assert body.endswith("No tool calls were made.") and not (project / "preflight").exists(), uid

    read = 'read({path:"absent-marker"})'
    failed = script_exchange(t, "uncaught", f'''await tools.bash({{command:"printf x >> prior"}})
text("before read")
return await tools.{read}''', failed=True)
    assert failed.startswith("before read\nScript error:\n") and failed.endswith("1. bash: ok, 2. read: failed")
    assert (project / "prior").read_text() == "x" and "absent-marker" not in failed
    caught = script_exchange(t, "caught", f"return await tools.{read}.catch(e=>e)")
    assert caught == "tool_error: tools.read failed: file or parent directory not found; check the path" and caught in failed
    assert script_exchange(t, "legacy", f"return await Tools.{read}.catch(e=>e)") == "tool_error"
    t.respond(result(message("Diagnostics checked")))
    t.chat_frame("Diagnostics checked", "Ask bd to work")
    t.close()
    results = [e["result"] for e in check_debug_log(log) if e["event"] == "tool.finish"]
    assert results == ["error"] * (len(cases) + 1) + ["ok", "ok"]
    debug = log.read_text()
    assert not any(s in debug for s in ("preflight", "absent-marker", "before read", "printf x", caught))
    print("bd CodeMode: invalid options and UTF-8 preflight offsets with no writes, safe read diagnostics and legacy catch passed")


def wat_requests(t, *requests):
    (t.root / "wat-requests").write_text(json.dumps([{"name": name, "args": args} for name, args in requests]))


def codemode_workflow(t, auto, wat):
    project = t.root / "project"
    template = project / "template.txt"
    template.write_text("TODO\n")
    command = "grep -q '^DONE$' out/report.txt"
    if wat:
        (t.root / "wat-runner.py").write_text(WAT_RUNNER)
        args = {"command": command}
        if auto:
            args.update(reason="Verify report", risk="low", approved=True)
        wat_requests(t, ("read", {"path": "template.txt", "offset": None, "limit": None}),
                     ("write", {"path": "out/report.txt", "content": "TODO\n"}),
                     ("edit", {"path": "out/report.txt", "edits": [{"old_text": "TODO", "new_text": "DONE"}]}),
                     ("bash", args))
    termios.tcsetwinsize(t.slave, (50, 120))
    t.start(legacy=True)
    t.expect("/login to sign in")
    log = login_with_debug(t)
    if auto:
        enable_auto(t)
    t.send("/reload\r")
    t.chat_frame(RELOADED)
    t.send(b"\x0fVerify the report\r")
    request = codemode_request(t, auto)
    approval = ', "Verify report", "low", true' if auto else ""
    report = blood("report", f'''
let text = Tools.read("template.txt")?
let _ = Tools.write("out/report.txt", text)?
let _ = Tools.edit("out/report.txt", [Edit {{ old_text: "TODO", new_text: "DONE" }}])?
let _ = Tools.bash(r#"{command}"#{approval})?
return "verified"''')
    request = tool_round(t, request, report, "verified", timeout=60)
    assert template.read_bytes() == b"TODO\n" and (project / "out/report.txt").read_bytes() == b"DONE\n"
    steps = [("✓ Read", "template.txt"), ("✓ Write", "out/report.txt"), ("✓ Edit", "out/report.txt"),
             ("✓ Bash", command + ("  [Auto: approved · Verify report]" if auto else ""))]
    outputs = [("report", "verified")]
    if not wat and not auto:
        (project / "index.txt").write_text("notes.md\n")
        for text, expected in [("TODO", "yes"), ("DONE", "no")]:
            (project / "notes.md").write_text(text + "\ncm-private-file")
            item = blood("lookup-" + expected, '''
let path = Tools.read("index.txt")?.trim()
let body = Tools.read(path)?
if body.contains("TODO") { return "yes" }
return "no"''')
            request = tool_round(t, request, item, expected, timeout=60)
            assert "cm-private-file" not in json.dumps(request)
            steps.extend([("✓ Read", "index.txt"), ("✓ Read", "notes.md")])
            outputs.append((item["call_id"], expected))
    t.respond(result(message("Report checked")))
    frame = t.chat_frame("Report checked", "▎ ✓ Tool · CodeMode")
    parts = re.findall(r"▎ (✓|!|skip) Tool · (Read|Write|Edit|Bash)[^\r\n]*\r\n▎   (?:\$ )?([^\r\n]+?) *[│┃]?\r\n", frame)
    assert [(f"{status} {name}", detail) for status, name, detail in parts] == steps, frame
    t.send(b"\x0f")
    t.chat_frame("Report checked", "1 file updated")
    journal, = (t.root / "home/.bd/sessions").glob("*.jsonl")
    rows = [json.loads(line) for line in journal.read_text().splitlines()]
    assert [(r["name"], r["call_id"]) for r in rows if r["type"] == "call"] == [("codemode", uid) for uid, _ in outputs]
    assert [(r["call_id"], r["output"]) for r in rows if r["type"] == "output"] == outputs
    assert "cm-private-file" not in journal.read_text()
    entries = check_debug_log(log)
    finished = [(r["tool"], r["result"]) for r in entries if r["event"] == "tool.finish"]
    assert finished == [("codemode", "ok")] * len(outputs)
    assert not any(s in log.read_text() for s in ("template.txt", "Tools.", "verified", "cm-private-file", "grep"))
    if wat and auto:
        t.send("Check WAT policy\r")
        request = codemode_request(t, auto)
        wat_requests(t, ("bash", {"command": "touch denied", "reason": "Not requested", "risk": "low", "approved": False}))
        tool_round(t, request, blood("skip", 'return "verified"'), "verified")
        t.chat_frame("skip Tool · Bash", "Skipped by model")
        for name in ("bash", "unknown"):
            wat_requests(t, (name, {"command": "touch denied"}))
            output = agent_call(t, "codemode", "bad-" + name, language="blood", code='return "verified"')
            assert "invalid tool request" in output, output
        assert not (project / "denied").exists()
        t.respond(result(message("WAT policy checked")))
        t.chat_frame("WAT policy checked")
    if not wat and not auto:
        t.send("Start a reviewer\r")
        codemode_request(t, auto)
        agent_call(t, "agent_spawn", "spawn", name="agent1", message="Check report")
        denied_codemode(t, "agent1-")
        t.respond(result(message("Read only")), prefix="agent1-")
        t.respond(result(message("Review started")))
        t.chat_frame("Review started", "✓ agent1")
    t.close()
    print("bd CodeMode:", "WAT" if wat else "Blood", "Auto" if auto else "YOLO", "read → write → edit → bash", outputs)


def codemode_policy(t):
    project = t.root / "project"
    kept = project / "kept"
    denied = project / "denied"
    branch = mock_branch(t)
    t.start(legacy=True)
    t.expect("/login to sign in")
    log = login_with_debug(t)
    enable_auto(t)
    t.send("Check failures\r")
    codemode_request(t, True)
    write = 'return Tools.write("denied", "unexpected")?'
    for uid, language, code, reason in [
        ("language", "other", write, "requires language blood"),
        ("oversize", "blood", write.ljust(16385), "16384"),
        ("compile", "blood", 'let _ = Tools.write("denied", "unexpected")?\nlet =', "Blood line 2"),
        ("missing-approval", "blood", 'return Tools.bash("touch denied")?', "Blood line 1"),
    ]:
        output = agent_call(t, "codemode", uid, language=language, code=code, timeout=60)
        assert output.startswith("Error:") and reason in output and "/tmp/" not in output, output
        assert not denied.exists()
    skip = blood("decline", 'return Tools.bash("touch denied", "Not requested", "low", false)?')
    t.respond(result(skip, call("write", "allowed", path="kept", content="first")))
    request = json.loads(t.request(timeout=60)[1])
    skipped, allowed = request["input"][-2:]
    assert skipped["output"].startswith("CodeMode: Bash skipped by model") and allowed["output"] == "Wrote 5 bytes."
    assert not denied.exists() and kept.read_text() == "first"
    after_skip = blood("after-skip", '''
let _ = Tools.bash("touch denied", "Not requested", "low", false) ?? "handled"
fail ToolError { status: "error", output: "later error", truncated: false }''')
    t.respond(result(after_skip, call("write", "blocked-after-skip", path="denied", content="unexpected")))
    request = json.loads(t.request(timeout=60)[1])
    error, blocked = request["input"][-2:]
    assert error["output"].startswith("Error: CodeMode: guest exit 1") and blocked["output"].startswith("Skipped:"), (error, blocked)
    assert not denied.exists()
    failed = blood("sticky", '''
let _ = Tools.write("kept", "written")?
let _ = Tools.edit("kept", [Edit { old_text: "missing", new_text: "wrong" }]) ?? "ignored"
let _ = Tools.write("denied", "inner") ?? "ignored"
return "masked"''')
    calls = [failed, call("write", "blocked", path="denied", content="outer"), call("read", "inspect", path="kept")]
    t.respond(result(*calls))
    history = json.loads(t.request(timeout=60)[1])["input"]
    error = history[-3]["output"]
    assert error.startswith("Error: CodeMode: an action failed") and "Changes may have been applied" in error, error
    blocked = "Skipped: an earlier action failed. Reassess before continuing."
    assert history == request["input"] + tool_items(calls, [error, blocked, "written"])
    assert kept.read_text() == "written" and not denied.exists()
    t.respond(result(message("Failure checked")))
    t.chat_frame("Failure checked", "1 file updated", "! Tool · Edit", "skip Tool · Write")

    t.send("Check ordering\r")
    request = codemode_request(t, True)
    once = blood("once", '''
let decision = Tools.bash("touch denied", "Not requested", "low", false) catch {
    ToolError { status, .. } => status.clone()
}
let gate = "printf x >> runs; until test -e release; do (( SECONDS < 30 )) || exit 1; sleep .02; done"
let output = Tools.bash("$gate; printf cm-private-%s shell", "Count once", "low", true)?
if !output.contains("shell") { return "bad output" }
let _ = Tools.write("kept", "during")?
return decision''')
    calls = [call("read", "before", path="kept"), once,
             call("edit", "after", path="kept", edits=[{"old_text": "during", "new_text": "after"}])]
    t.respond(result(*calls))
    t.chat_frame("CodeMode · Bash", "Count once", "⎇ before", timeout=60)
    t.send("Redirect\r")
    t.chat_frame("Steering  Redirect", "Esc stop")
    assert kept.read_text() == "written" and not (t.root / "request").exists()
    branch.write_text("updated\n")
    (project / "release").touch()
    original = t.request()[1]
    history = json.loads(original)["input"]
    assert history[:-1] == request["input"] + tool_items(calls, ["written", "skipped", "Edited one match."]), history[-4:]
    assert user_texts(history[-1:]) == ["Redirect"] and "cm-private-shell" not in original
    assert kept.read_text() == "after" and not denied.exists()
    t.respond("{}", 429)
    t.expect("Retry 1/3 in 2s")
    assert t.request()[1] == original and (project / "runs").read_bytes() == b"x"
    t.respond(result(message("Order checked")))
    t.chat_frame("Order checked", "1 file updated", "⎇ updated")
    codemode_stop(t)
    entries = check_debug_log(log)
    assert [r["result"] for r in entries if r.get("tool") == "codemode" and r["event"] == "tool.finish"] == [
        "error", "error", "error", "error", "skipped", "error", "error", "ok", "cancelled",
    ]
    assert not any(s in log.read_text() for s in ("Tools.", "cm-private", "denied", "kept", "Redirect", "sleep"))
    for disabled in ("clang", "bwrap"):
        t.start("/mock/project", "-p", "Check optional tools", legacy=True, disabled=disabled)
        denied_codemode(t)
        t.respond(result(message(f"Unavailable without {disabled}")))
        t.chat_frame(f"Unavailable without {disabled}", "Ask bd to work")
        t.close()
    print("bd CodeMode: availability, errors, Auto skip, sticky failure, ordering, steering, retry, Esc and resume passed")


def codemode_config_change(t):
    (t.root / "wat-runner.py").write_text(WAT_RUNNER)
    swap = "mv /mock/home/.bd /mock/home/retired && mkdir -m 700 /mock/home/.bd"
    wat_requests(t, ("bash", {"command": swap}), ("write", {"path": "not-run", "content": "unexpected"}))
    t.start(legacy=True)
    t.expect("/login to sign in")
    login_with_debug(t)
    t.send("Check configuration\r")
    codemode_request(t, False)
    t.respond(result(blood("guard", 'return "verified"')))
    t.expect("\x1b[?1049l", raw=True, timeout=20)
    t.expect("The ~/.bd directory changed. Restart bd.")
    assert t.proc.wait(timeout=6) == 1
    assert (t.root / "home/retired").is_dir() and (t.root / "home/.bd").is_dir()
    assert not (t.root / "project/not-run").exists()


def codemode_stop(t):
    project = t.root / "project"
    t.send("Stop the wait\r")
    request = codemode_request(t, True)
    wait = blood("wait", '''
let _ = Tools.write("saved", "before stop")?
let _ = Tools.bash(r#"echo $$ >> pid; exec sleep 60"#, "Waiting", "low", true)?
return Tools.write("denied", "late")?''')
    calls = [wait, call("write", "later", path="denied", content="later")]
    t.respond(result(*calls))
    t.chat_frame("CodeMode · Bash", "Waiting", "Esc stop", timeout=60)
    marker = project / "pid"
    deadline = time.monotonic() + 6
    while not marker.exists() or not marker.stat().st_size:
        assert time.monotonic() < deadline, "CodeMode Bash did not start"
        t.read(0.02)
    pid = marker.read_text().strip()
    process = Path("/proc") / pid
    assert pid.isdigit() and process.exists()
    t.send(ESC)
    t.chat_frame("✓ Tool · Write", "saved", "! Interrupted Tool · Bash", "! Interrupted Tool · CodeMode",
                 "Stopped. Already completed actions are not undone.")
    assert not process.exists() and not (t.root / "request").exists()
    t.send("Continue\r")
    history = json.loads(t.request()[1])["input"]
    interrupted = "Interrupted. Side effects may have occurred. Do not retry."
    assert history[:-2] == request["input"] + tool_items(calls, [interrupted, interrupted]), history[-6:]
    assert user_texts(history[-1:]) == ["Continue"] and history[-2]["role"] == "developer"
    t.respond(result(message("Continued safely")))
    t.chat_frame("Continued safely")
    t.close()
    journal, = (t.root / "home/.bd/sessions").glob("*.jsonl")
    for enabled in (True, False):
        t.start(legacy=True, disabled=None if enabled else "runner")
        t.chat_frame("Ask bd to work")
        t.send("/resume\r")
        t.expect("Resume   Current   All")
        t.send(ENTER)
        t.chat_frame("Continued safely", "Ask bd to work")
        assert not (t.root / "request").exists()
        t.send("Check history\r")
        resumed = json.loads(t.request()[1])
        assert ("- codemode:" in check_agent_prompt(resumed)) == enabled
        assert resumed["input"][1:-2] == history[1:]
        history = resumed["input"]
        t.respond(result(message("History checked")))
        t.chat_frame("History checked", "Ask bd to work")
        t.close()
        assert marker.read_text() == pid + "\n" and (project / "runs").read_bytes() == b"x"
        assert (project / "saved").read_text() == "before stop" and not (project / "denied").exists()
    assert "cm-private-shell" not in journal.read_text() and "cm-private-shell" not in json.dumps(history)
    rows = [json.loads(line) for line in journal.read_text().splitlines()]
    assert [r["status"] for r in rows if r["type"] == "output" and r["call_id"] == "wait"] == ["interrupted"]


MCP_INDEX = "mcp__docs__get_index"
MCP_PAGE = "mcp__docs__get_page"
MCP_HIDDEN = "mcp__docs__delete_page"
MCP_SEARCH = "mcp__docs__search"
MCP_ARCHIVE = "mcp__archive__search"
MCP_FILTERS = {"filters": {"tags": ["intro", "β"]}}
MCP_SCRIPT = '''
let spaces = await Tools.list_namespaces()
let listed = await Tools.list_tools({namespace:"mcp__docs"})
if spaces.namespaces.length != 2 || listed.tools.length != 3 { return "bad list" }
let pages = await Tools.search_tools({query:"page"})
if pages.tools.length != 1 || pages.tools[0].name != "mcp__docs__get_page" { return "bad search" }
let index = await Tools.describe_tool({name:"mcp__docs__get_index"})
let found = await Tools.call_tool({name:"mcp__docs__search", arguments:{query:"guest"}})
if !found.content[0].text.contains("guest") { return "bad hit" }
let hit = await Tools.call_tool({name:index.name, arguments:{filters:{tags:["intro","β"]}}})
if hit.structuredContent.text != "Error: docs index" { return "bad index" }
return "verified"'''
MCP_GUEST = '''
let docs = false
for ns in Tools.list_namespaces()? {
    if ns.name == "mcp__docs" && ns.count == 3 { docs = true }
}
let tools = Tools.list_tools("mcp__docs")?
if !docs || tools.len() != 3 || std.json.encode(tools).contains("delete_page") { return "bad list" }
let matches = Tools.search_tools("get_page")?
if !std.json.encode(matches).contains("mcp__docs__get_page") { return "bad search" }
let index = Tools.describe_tool("mcp__docs__get_index")?
if !index.input_schema.encode().contains("tags") || index.output_schema.is_none() { return "bad schema" }
let query = std.json.object()
query.push("query", .Str { value: "guest" })
let found = Tools.call_tool("mcp__docs__search", query.finish())?
if found.content.is_empty() || found.is_error { return "bad hit" }
let tags: Vec<std.json.Value> = [.Str { value: "intro" }, .Str { value: "β" }]
let filters = std.json.object()
filters.push("tags", .List { items: move tags.items })
let args = std.json.object()
args.push("filters", filters.finish())
let result = Tools.call_tool(index.name, args.finish())?
let data = result.structured_content ?? return "no structure"
if result.is_error || !data.encode().contains("docs index") { return "bad index" }
return "verified"'''


def mcp_fixture(name):
    return {
        "command": "/uv", "args": ["run", "--no-project", "--offline", "--no-python-downloads", "--python",
                                    "/usr/bin/python3", "/mcp.py", name, "/mock/mcp.jsonl"],
        "env": {"MCP_FIXTURE_TOKEN": "mcp-private-token"}, "description": name + " fixture",
    }


def mcp_settings(t, *, revoked=False):
    servers = {name: mcp_fixture(name) for name in ("docs", "archive")}
    exposure = {"get_*": "deferred", "get_index": "direct", "delete_*": "hidden"}
    if revoked:
        exposure["get_page"] = "hidden"
    servers["docs"].update(exposure="codemode", toolExposure=exposure)
    servers["archive"]["exposure"] = "deferred" if revoked else "direct"
    write_mcp_settings(t, servers)


def write_mcp_settings(t, servers):
    path = t.root / "home/.bd/mcp.json"
    path.parent.mkdir(mode=0o700, exist_ok=True)
    path.touch(mode=0o600)
    path.write_text(json.dumps({"mcpServers": servers}))


def mcp_request(t, prefix="", *, timeout=15):
    raw, body = t.request(prefix, timeout=timeout)
    assert "mcp-private-" not in raw and "docs search: guest" not in body
    request = json.loads(body)
    rows = request["input"]
    ids = [row["call_id"] for row in rows if row.get("type") == "function_call"]
    assert len(set(ids)) == len(ids)
    assert ids == [row["call_id"] for row in rows if row.get("type") == "function_call_output"]
    return request, {tool["name"]: tool for tool in request["tools"]}


def mcp_exchange(t, *calls, prefix="", timeout=15):
    t.respond(result(*calls), prefix=prefix)
    request, tools = mcp_request(t, prefix, timeout=timeout)
    history = request["input"]
    outputs = [row["output"] for row in history[-len(calls):]]
    assert history[-2 * len(calls):] == tool_items(calls, outputs), history[-2 * len(calls):]
    return tools, outputs


def mcp_events(t):
    return [json.loads(line) for line in (t.root / "mcp.jsonl").read_text().splitlines()]


def mcp_calls(t):
    return [(r["server"], r["name"], r["arguments"]) for r in mcp_events(t) if r["event"] == "tools/call"]


def mcp_wait(t, case):
    deadline = time.monotonic() + 10
    while not any(args == {"case": case} for _, _, args in mcp_calls(t)):
        assert time.monotonic() < deadline, (case, mcp_calls(t))
        t.read(0.02)


def mcp_guest(t, mode):
    wat = mode == "WAT"
    if wat:
        wat_requests(t, ("list_namespaces", {}), ("list_tools", {"namespace": "mcp__docs"}),
                     ("search_tools", {"query": "get_page"}), ("describe_tool", {"name": MCP_INDEX}),
                     ("call_tool", {"name": MCP_SEARCH, "arguments": {"query": "guest"}}),
                     ("call_tool", {"name": MCP_INDEX, "arguments": MCP_FILTERS}))
    lookup = blood_script("lookup", MCP_SCRIPT) if mode == "bundled" else blood("lookup", MCP_GUEST)
    tools, (output,) = mcp_exchange(t, lookup, timeout=60)
    verified = script_output(output) if mode == "bundled" else output
    assert verified == "verified" and MCP_PAGE not in tools and MCP_SEARCH not in tools, output
    assert mcp_calls(t) == [("docs", "search", {"query": "guest"}), ("docs", "get_index", MCP_FILTERS)]
    if wat:
        replies = [json.loads(line) for line in (t.root / "wat-replies").read_text().splitlines()]
        assert all(row["status"] == "ok" and not row["truncated"] for row in replies)
        spaces, listed, found, desc, hit, index = [json.loads(row["output"]) for row in replies]
        assert any(ns["name"] == "mcp__docs" and ns["count"] == 3 for ns in spaces["namespaces"])
        assert {tool["name"] for tool in listed["tools"]} == {MCP_INDEX, MCP_PAGE, MCP_SEARCH}
        assert MCP_PAGE in {tool["name"] for tool in found["tools"]} and MCP_HIDDEN not in str(found)
        assert desc["inputSchema"] == tools[MCP_INDEX]["parameters"] and "text" in desc["outputSchema"]["properties"]
        assert hit["content"][0]["text"] == "docs search: guest"
    _, outputs = mcp_exchange(t, call(MCP_INDEX, "direct", **MCP_FILTERS))
    direct = json.loads(outputs[0])
    assert not direct["isError"] and direct["structuredContent"]["text"] == "Error: docs index"
    if wat:
        assert direct == index
    assert mcp_calls(t)[1:] == [("docs", "get_index", MCP_FILTERS)] * 2


def mcp_peer(t, wat, expected):
    t.send("/agent new Bob\r")
    t.chat_frame("Bob · Same tools as root")
    t.send("smoke-private-Bob\r")
    request, tools = mcp_request(t, "bob-")
    assert set(tools) == {*ROOT_TOOLS, MCP_INDEX, MCP_ARCHIVE, "tool_search"}
    assert "mcp__docs" in request["input"][0]["content"][0]["text"]
    tools, _ = mcp_exchange(t, call("tool_search", "load", query="get_page"), prefix="bob-")
    assert MCP_PAGE in tools
    _, outputs = mcp_exchange(t, call(MCP_PAGE, "page", page="intro"), prefix="bob-")
    assert json.loads(outputs[0])["structuredContent"]["text"] == "docs get_page: intro"
    expected.append(("docs", "get_page", {"page": "intro"}))
    receipt = agent_call(t, "agent_spawn", "spawn", prefix="bob-", name="agent1", message="Review")
    reviewer = json.loads(receipt)["agent_id"]
    request, tools = mcp_request(t, "agent1-")
    assert list(tools) == ["read", "agent_list", "agent_send"] and "mcp__" not in check_agent_prompt(request)
    attempts = [call(MCP_INDEX, "peer"), call("tool_search", "peer-search", query="search")]
    if wat:
        wat_requests(t, ("call_tool", {"name": MCP_INDEX, "arguments": {}}))
        attempts.append(blood("peer-guest", MCP_GUEST))
    else:
        attempts.append(blood_script("peer-guest", MCP_SCRIPT))
    for item in attempts:
        _, outputs = mcp_exchange(t, item, prefix="agent1-")
        assert outputs[0].startswith("Error:"), outputs
    assert mcp_calls(t) == expected
    t.respond(result(message("Review done")), prefix="agent1-")
    t.send(ESC + b"3")
    t.chat_frame("✓ agent1", "Review done")
    assert "Closed" in agent_call(t, "agent_close", "close", prefix="bob-", to=[reviewer])
    t.chat_frame("Page checked", "● Bob")
    t.send(ESC + b"2")
    t.respond(result(message("Peer checked")), prefix="bob-")
    t.chat_frame("Peer checked")
    t.send("/agent close\r")
    t.chat_frame("Ask bd to work", "Page checked")


def mcp_failures(t, wat, expected):
    def attempt(uid, name, args):
        if not wat:
            return call(name, uid, **args)
        wat_requests(t, ("call_tool", {"name": name, "arguments": args}),
                     ("call_tool", {"name": MCP_INDEX, "arguments": {}}))
        return blood(uid, 'return "verified"')

    for uid, name, args in [("withdrawn", MCP_PAGE, {"page": "intro"}), ("hidden", MCP_HIDDEN, {"page": "intro"}),
                            ("invalid", MCP_INDEX, {"filters": {"tags": [1]}})]:
        _, outputs = mcp_exchange(t, attempt(uid, name, args))
        assert outputs[0].startswith("Error:"), outputs
    assert mcp_calls(t) == expected
    if wat:
        wat_requests(t, (MCP_INDEX, {}))
        _, outputs = mcp_exchange(t, blood("raw", 'return "verified"'))
        assert outputs[0].startswith("Error:"), outputs
        wat_requests(t, *[("list_namespaces", {})] * 32, ("call_tool", {"name": MCP_INDEX, "arguments": {}}))
        _, outputs = mcp_exchange(t, blood("budget", 'return "verified"'))
        assert "tool request limit exceeded" in outputs[0], outputs
        quoted = {"case": "quoted"}
        _, outputs = mcp_exchange(t, attempt("quoted", MCP_INDEX, quoted))
        expected.append(("docs", "get_index", quoted))
        assert "an action failed" in outputs[0], outputs
        failure, after = [json.loads(line) for line in (t.root / "wat-replies").read_text().splitlines()[-2:]]
        assert failure["id"] == 1 and failure["status"] == "error" and failure["truncated"]
        assert "Do not retry" in failure["output"] and after["id"] == 2 and after["status"] == "skipped"
    else:
        tools, outputs = mcp_exchange(t, call("tool_search", "lookup-hidden", query="delete_page"))
        assert MCP_HIDDEN not in outputs[0] and MCP_PAGE not in outputs[0] and MCP_HIDDEN not in tools
        tools, _ = mcp_exchange(t, call("tool_search", "both", query="search"))
        assert MCP_SEARCH in tools and MCP_ARCHIVE in tools
        _, outputs = mcp_exchange(t, call(MCP_SEARCH, "one", query="hello"), call(MCP_ARCHIVE, "two", query="hello"))
        assert [json.loads(s)["structuredContent"]["server"] for s in outputs] == ["docs", "archive"]
        expected.extend((server, "search", {"query": "hello"}) for server in ("docs", "archive"))
        gate = [call(MCP_INDEX, "gate", case="gate"), call("write", "after-gate", path="marker", content="done")]
        t.respond(result(*gate))
        mcp_wait(t, "gate")
        t.send("Redirect\r")
        t.chat_frame("Steering  Redirect", "Esc stop")
        assert not (t.root / "project/marker").exists() and not (t.root / "request").exists()
        (t.root / "mcp.release").touch()
        history = mcp_request(t)[0]["input"]
        assert user_texts(history[-1:]) == ["Redirect"]
        assert history[-5:-1] == tool_items(gate, [history[-3]["output"], "Wrote 4 bytes."])
        assert not json.loads(history[-3]["output"])["isError"]
        expected.append(("docs", "get_index", {"case": "gate"}))
    assert mcp_calls(t) == expected
    for case in ("error", "rpc", "wait", "drop"):
        args = {"case": case}
        calls = [attempt(case, MCP_INDEX, args), call(MCP_INDEX, "after-" + case)]
        expected.append(("docs", "get_index", args))
        if case == "wait":
            t.respond(result(*calls))
            mcp_wait(t, case)
            t.send(ESC)
            t.chat_frame("Stopped. Already completed actions are not undone.")
            assert not (t.root / "request").exists()
            t.send("/reload\r")
            t.chat_frame(RELOADED, timeout=15)
            t.send("Continue safely\r")
            request, tools = mcp_request(t)
            interrupted = "Interrupted. Side effects may have occurred. Do not retry."
            assert request["input"][-6:-2] == tool_items(calls, [interrupted] * 2)
            assert MCP_INDEX in tools and mcp_calls(t) == expected
            continue
        _, (output, skipped) = mcp_exchange(t, *calls)
        assert skipped.startswith("Skipped:"), (output, skipped)
        if case == "error" and not wat:
            assert json.loads(output)["isError"]
        else:
            assert output.startswith("Error:"), output
        if case == "drop":
            assert "outcome unknown" in output.lower(), output
        assert mcp_calls(t) == expected
    if wat:
        replies = [json.loads(line) for line in (t.root / "wat-replies").read_text().splitlines()]
        failure, = [r for r in replies if "Fixture refused" in r["output"]]
        assert failure["status"] == "error" and json.loads(failure["output"])["isError"]
    t.respond("{}", 429)
    t.expect("Retry 1/3 in 2s")
    mcp_request(t)
    assert mcp_calls(t) == expected


def mcp_untrusted(t):
    (t.root / "alternate").mkdir()
    t.start("/mock/alternate")
    t.expect("/login to sign in")
    login_with_debug(t)
    t.send("Other session\r")
    t.request()
    t.respond(result(message("Other reply")))
    t.chat_frame("Other reply")
    t.close()
    sessions = t.root / "home/.bd/sessions"
    original, = sessions.glob("*.jsonl")
    os.utime(original, (946684800, 946684800))
    settings = {"mcpServers": {
        "local": {"command": "/usr/bin/touch", "args": ["/mock/started"], "exposure": "direct"},
        "remote": {"url": "http://127.0.0.1:1234/mcp", "exposure": "direct"},
    }}
    for project in ("project", "alternate"):
        folder = t.root / project / ".bd"
        folder.mkdir()
        (folder / "mcp.json").write_text(json.dumps(settings))
    t.start("/mock/project", "-p", "Current session")
    _, tools = mcp_request(t)
    assert list(tools) == ROOT_TOOLS
    t.respond(result(message("Current reply")))
    t.chat_frame("Current reply")
    t.send("/resume\r")
    t.expect("Resume   Current   All")
    t.expect("No chats in this directory.")
    t.send("\t")
    t.expect("Other session")
    t.send(ENTER)
    t.chat_frame("Other reply")
    t.send("Check access\r")
    _, tools = mcp_request(t)
    assert list(tools) == ROOT_TOOLS
    t.respond(result(message("No project grant")))
    t.chat_frame("No project grant")
    t.close()
    assert not (t.root / "started").exists() and (t.root / "curl-count").read_bytes() == b"xxx"


def project_trust_round(t):
    mcp_settings(t)
    personal = t.root / "home/.bd/mcp.json"
    local = t.root / "project/.bd/mcp.json"
    local.parent.mkdir()
    local.write_bytes(personal.read_bytes())
    personal.write_text('{"mcpServers":{}}')
    skill = t.root / "project/.agents/skills/guide/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\ndescription: Project guide\n---\nBody\n")
    log = t.root / "mcp.jsonl"
    trust = personal.with_name("project-trust.json")
    t.start()
    t.expect("Trust project folder?")
    t.expect("MCP can run programs")
    assert not log.exists() and not trust.exists()
    t.send(DOWN * 2 + ENTER)
    t.chat_frame("/login to sign in")
    t.send("/mcp\r")
    t.expect("3 tools")
    t.send(ESC)
    t.chat_frame("/login to sign in")
    assert log.exists() and trust.stat().st_mode & 0o7777 == 0o600
    assert json.loads(trust.read_bytes()) == {"/mock/project": True}
    t.send("/trust\r")
    t.expect("Saved decision: trusted (here)")
    t.expect("Current session: trusted")
    t.send(UP + ENTER)
    t.chat_frame("Restart bd")
    local.write_bytes(local.read_bytes() + b"\n")
    t.send("/reload\r")
    t.chat_frame(RELOADED)
    t.send("/mcp\r")
    t.expect("3 tools")
    t.send(ESC)
    t.chat_frame(RELOADED)
    t.close()
    assert json.loads(trust.read_bytes()) == {"/mock/project": False}
    log.unlink()
    t.start()
    t.chat_frame("/login to sign in")
    t.send("/mcp\r")
    t.chat_frame("No MCP servers.")
    t.send("/trust\r")
    t.expect("Current session: untrusted")
    t.send(DOWN * 2 + ENTER)
    t.chat_frame("Restart bd")
    t.close()
    assert not log.exists() and json.loads(trust.read_bytes()) == {"/mock": True}
    saved = trust.read_bytes()
    t.start("/mock/project", "--no-approve", "-p", "/reload")
    t.chat_frame(RELOADED)
    t.send("/mcp\r")
    t.chat_frame("No MCP servers.")
    t.send("/trust\r")
    t.expect("inherited from /mock")
    t.expect("Current session: untrusted")
    t.send(ESC)
    t.chat_frame(RELOADED)
    t.close()
    assert not log.exists() and trust.read_bytes() == saved
    t.start("/mock/project", "--approve", "--no-mcp")
    t.chat_frame("/login to sign in")
    t.send("/mcp\r")
    t.chat_frame("MCP disabled by --no-mcp.")
    t.send("/reload\r")
    t.chat_frame(RELOADED)
    t.close()
    assert not log.exists() and trust.read_bytes() == saved
    t.start()
    t.chat_frame("/login to sign in")
    t.send("/mcp\r")
    t.expect("3 tools")
    t.send(ESC)
    t.chat_frame("/login to sign in")
    t.close()
    assert log.exists() and trust.read_bytes() == saved


def concurrent_project_trust_round(t):
    other = Terminal(t.root)
    trust = t.root / "home/.bd/project-trust.json"
    try:
        for term, cwd in [(t, "/mock/project"), (other, "/mock/parent")]:
            term.start(cwd)
            term.chat_frame("/login to sign in")
            term.send("/trust\r")
            term.expect("Saved decision: none")
        other.send(DOWN + ENTER)
        other.chat_frame("Restart bd")
        other.close()
        t.send(UP + ENTER)
        t.chat_frame("Restart bd")
        t.close()
        assert json.loads(trust.read_bytes()) == {"/mock/parent": True, "/mock/project": False}
    finally:
        other.cleanup()


def empty_project_trust_round(t):
    settings = t.root / "home/.bd/settings.json"
    settings.parent.mkdir(mode=0o700, exist_ok=True)
    settings.touch(mode=0o600)
    settings.write_text('{"defaultProjectTrust":"never"}')
    trust = settings.with_name("project-trust.json")
    local = t.root / "project/.bd/mcp.json"
    local.parent.mkdir()
    fixture = '{"mcpServers":{"fixture":{"command":"fake","enabled":false}}}'
    for args, allowed in [(("-a",), True), (("-na",), False), ((), False)]:
        if not args:
            trust.touch(mode=0o600)
            trust.write_text('{"/mock":false}')
        t.start("/mock/project", *args)
        t.chat_frame("/login to sign in")
        local.write_text(fixture)
        t.send("/reload\r")
        t.chat_frame(RELOADED)
        t.send("/mcp\r")
        if allowed:
            t.expect("fixture")
            t.send(ESC)
            t.chat_frame(RELOADED)
        else:
            t.chat_frame("No MCP servers.")
        t.close()
        local.unlink()
        if not args:
            assert json.loads(trust.read_bytes()) == {"/mock": False}
            trust.unlink()
        assert not trust.exists()
    t.start()
    t.chat_frame("/login to sign in")
    t.send("/reload\r")
    t.chat_frame(RELOADED)
    assert not trust.exists()
    local.write_text("{")
    t.send("/reload\r")
    t.chat_frame("Cannot reload MCP settings")
    assert not trust.exists()
    local.unlink()
    skill = t.root / "project/.agents/skills/guide/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\ndescription: Project guide\n---\nBody\n")
    t.send("/reload\r")
    t.chat_frame("Saved project trust after reload.")
    t.close()
    assert json.loads(trust.read_bytes()) == {"/mock/project": True}
    local.write_text(fixture)
    t.start("/mock/project", "mcp", "list", "--json", stdin=subprocess.DEVNULL)
    assert [entry["name"] for entry in json.loads(t.expect("\n"))["servers"]] == ["fixture"]
    assert t.proc.wait(timeout=4) == 0
    trust.unlink()
    settings.write_text('{"defaultProjectTrust":"always"}')
    t.start("/mock/project", "mcp", "list", "--json", stdin=subprocess.DEVNULL)
    assert json.loads(t.expect("\n"))["servers"] == []
    assert t.proc.wait(timeout=4) == 0
    for args in [("mcp", "trust"), ("mcp", "untrust"), ("--trust-project-skills",),
                 ("-na", "mcp", "list", "--json"), ("--approve", "mcp", "list")]:
        t.start("/mock/project", *args, stdin=subprocess.DEVNULL)
        t.expect("Use ")
        assert t.proc.wait(timeout=4) == 2 and not trust.exists()


def default_trust_input(t):
    settings = t.root / "home/.bd/settings.json"
    t.start()
    t.chat_frame("Ask bd to work")
    t.send("/settings\r")
    t.expect("Settings")
    t.highlight("Default project trust")
    t.send(ENTER + DOWN + ENTER)
    t.expect("Folders without a decision")
    t.expect("without asking.")
    t.expect("→ Ask")
    assert not settings.exists() or "defaultProjectTrust" not in json.loads(settings.read_text())
    termios.tcsetwinsize(t.slave, (4, 30))
    t.chat_frame("Resize to review", cursor=None)
    t.send(DOWN + ENTER)
    t.chat_frame("Resize to review", cursor=None)
    assert not settings.exists() or "defaultProjectTrust" not in json.loads(settings.read_text())
    termios.tcsetwinsize(t.slave, (12, 42))
    t.expect("without asking.")
    t.expect("→ Ask")
    t.send(DOWN)
    t.expect("→ Always trust")
    t.send(ENTER)
    t.chat_frame("Default project trust saved.")
    assert json.loads(settings.read_text())["defaultProjectTrust"] == "always"
    t.close()


def moved_project_reload(t):
    config = t.root / "home/.bd"
    config.mkdir(mode=0o700)
    settings = config / "settings.json"
    settings.touch(mode=0o600)
    settings.write_text('{"debug":false}')
    personal = config / "mcp.json"
    personal.touch(mode=0o600)
    personal.write_text('{"mcpServers":{}}')
    t.start()
    t.chat_frame("Ask bd to work")
    moved = (t.root / "project").rename(t.root / "moved")
    settings.write_text('{"debug":true}')
    invalid = '{"mcpServers":{"bad":{"exposure":"invalid"},"other":{"command":"fixture","enabled":false}}}'
    for broken in ["{", invalid]:
        personal.write_text(broken)
        t.send("/reload\r")
        assert RELOADED not in t.chat_frame("Cannot reload MCP settings", "Settings unchanged")
    personal.write_text('{"mcpServers":{}}')
    project = moved / ".bd/mcp.json"
    project.parent.mkdir()
    project.write_text(invalid)
    t.send("/reload\r")
    t.expect("Trust project folder?")
    t.expect("/mock/moved")
    t.send(DOWN + ENTER)
    assert RELOADED not in t.chat_frame("Cannot reload MCP settings", "Settings unchanged")
    assert not (config / "project-trust.json").exists()
    t.send("/reload\r")
    t.expect("Trust project folder?")
    t.send(ESC)
    t.chat_frame(RELOADED, "Debug on", reloads=1)
    t.close()


def mcp_edit_empty_project(t):
    mcp_settings(t)
    personal = t.root / "home/.bd/mcp.json"
    servers = json.loads(personal.read_bytes())["mcpServers"]
    personal.write_text(json.dumps({"mcpServers": {"docs": servers["docs"]}}))
    settings = personal.with_name("settings.json")
    settings.touch(mode=0o600)
    settings.write_text('{"defaultProjectTrust":"never"}')
    trust = personal.with_name("project-trust.json")
    t.start()
    t.chat_frame("/login to sign in")
    t.send("/mcp\r")
    t.expect("3 tools")
    project = t.root / "project/.bd/mcp.json"
    project.parent.mkdir()
    project.write_text(json.dumps({"mcpServers": {"archive": servers["archive"]}}))
    skill = t.root / "project/.agents/skills/guide/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\ndescription: Project guide\n---\nBody\n")
    t.send(ENTER)
    t.expect("Disable server")
    t.send(DOWN * 2 + ENTER)
    t.chat_frame(RELOADED)
    assert not json.loads(personal.read_bytes())["mcpServers"]["docs"]["enabled"]
    assert not trust.exists()
    t.send("/skill:gu")
    assert "/skill:guide" not in t.chat_frame("/skill:gu")
    t.send(CLEAR)
    t.chat_frame("Ask bd to work")
    assert {row["server"] for row in mcp_events(t)} == {"docs"}
    t.send("/reload\r")
    t.chat_frame("Saved project trust after reload.")
    assert json.loads(trust.read_bytes()) == {"/mock/project": True}
    t.send("/skill:gu")
    t.chat_frame("→ /skill:guide")
    t.send(ESC)
    t.chat_frame("/skill:gu")
    t.send(CLEAR)
    t.chat_frame("Ask bd to work")
    t.send("/mcp\r")
    t.expect("1 tool")
    assert any(row["server"] == "archive" and row["event"] == "tools/list" for row in mcp_events(t))
    t.send(ESC)
    t.chat_frame("Ask bd to work")
    t.close()


def mcp_initial_review(t):
    mcp_settings(t)
    skill = t.root / "project/.agents/skills/guide/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: guide\ndescription: Project guide\n---\nBody\n")
    t.start()
    t.expect("Trust project folder?")
    t.expect("Do not trust (this session only)")
    deadline = time.monotonic() + 0.5
    while time.monotonic() < deadline:
        t.read(0.05)
        assert not (t.root / "mcp.jsonl").exists()
    t.send(ESC)
    t.chat_frame("/login to sign in")
    t.send("/mcp\r")
    t.expect("MCP servers")
    t.expect("3 tools")
    t.send(ESC)
    t.chat_frame("/login to sign in")
    t.close()


def mcp_draft07(t):
    write_mcp_settings(t, {"draft": mcp_fixture("draft")})
    t.start()
    t.expect("/login to sign in")
    login_with_debug(t)
    t.send("/mcp\r")
    t.expect("2 tools · 1 unsupported")
    t.send(ENTER)
    t.expect("Skipped · dialect: 1")
    t.send(ESC + ESC)
    t.chat_frame("Ask bd to work")
    t.send("Check the draft catalog\r")
    request, tools = mcp_request(t)
    assert not any(name.startswith("mcp__") for name in tools) and "mcp__draft__unknown" not in str(request)
    code = '''
let spaces = (await Tools.list_namespaces()).namespaces
if spaces.length != 1 || spaces[0].name != "mcp__draft" || spaces[0].count != 2 { return "bad catalog" }
let hits = (await Tools.search_tools({query:"lookup"})).tools
if hits.length != 1 || hits[0].name != "mcp__draft__lookup" { return "bad search" }
let tool = await Tools.describe_tool({name:hits[0].name})
if tool.inputSchema.properties.id.type != "string" { return "bad schema" }
let reply = await Tools.call_tool({name:tool.name,arguments:{id:"ok"}})
return reply.structuredContent.text'''
    _, (output,) = mcp_exchange(t, blood_script("valid", code))
    assert script_output(output) == "draft lookup: ok", output
    for i, args in enumerate(['{}', '{id:1}', '{id:"ok",extra:true}']):
        invalid = 'return await Tools.call_tool({name:"mcp__draft__lookup",arguments:' + args + '})'
        _, (output,) = mcp_exchange(t, blood_script(f"invalid-{i}", invalid))
        assert "an action failed" in script_output(output, failed=True), output
    assert mcp_calls(t) == [("draft", "lookup", {"id": "ok"})]
    t.respond(result(message("Draft check done")))
    t.chat_frame("Draft check done")
    t.close()


def mcp_firecrawl_limits(t):
    sizes = (0, 1, 15, 16, 64, 65, 1024)
    servers = {f"edge{n}": mcp_fixture(f"firecrawl-{n}") for n in (*sizes, 1025)}
    write_mcp_settings(t, servers)
    t.start()
    t.expect("/login to sign in")
    t.send("/mcp\r")
    for n in sizes:
        t.expect(f"edge{n}  ·  connected  ·  user  ·  {n} tool", timeout=15)
    t.expect("edge1025  ·  failed", timeout=15)
    t.send(ESC)
    t.chat_frame("/login to sign in")
    t.close()
    listed = {r["server"] for r in mcp_events(t) if r["event"] == "tools/list"}
    assert listed == {f"firecrawl-{n}" for n in (*sizes, 1025)} and not mcp_calls(t)


def mcp_script_results(t):
    write_mcp_settings(t, {"docs": mcp_fixture("docs"), "large": mcp_fixture("firecrawl-oversized")})
    t.start()
    t.expect("/login to sign in")
    login_with_debug(t)
    t.send("Check structured failures and large values\r")
    mcp_request(t)
    code = '''
let x = await tools.docs.get_index({case:"error"})
text(x.isError)
text(x.structuredContent.text)
return await tools.write({path:"denied",content:"x"})'''
    _, (failed,) = mcp_exchange(t, blood_script("refused", code))
    body = script_output(failed, failed=True)
    for part in ["true", "Fixture refused", "get_index: failed", "write: skipped"]:
        assert part in body, body
    _, (answer,) = mcp_exchange(t, blood_script("large", '''
let r = await tools.large.firecrawl_scrape({url:"test"})
return [r.content[0].text.length,r.structuredContent.text.length]'''))
    assert script_output(answer) == "[1048576,1048576]", answer[:200]
    assert mcp_calls(t) == [("docs", "get_index", {"case": "error"}),
                            ("firecrawl-oversized", "firecrawl_scrape", {"url": "test"})]
    t.respond(result(message("Script results checked")))
    t.chat_frame("Script results checked")
    t.close()


def mcp_schedule_round(t):
    def slow_list_requests():
        rows = mcp_events(t) if (t.root / "mcp.jsonl").exists() else []
        return [r for r in rows if r["server"] == "firecrawl-delayed" and r["event"] == "tools/list"]

    servers = {name: mcp_fixture(name) for name in ("docs", "archive")}
    servers["slow"] = mcp_fixture("firecrawl-delayed")
    write_mcp_settings(t, servers)
    log, request = script_login(t, "Interrupt a connecting namespace")
    assert "mcp__slow" in check_agent_prompt(request)
    t.respond(result(blood_script("connecting", '''
await tools.bash({command:"printf x >> waiting"})
await api("slow")
return await tools.slow.firecrawl_scrape({url:"late"})''')))
    t.chat_frame("✓ Tool · Bash", "Running CodeMode", "Esc stop")
    script_barrier(t, slow_list_requests, 1)
    t.send(ESC)
    t.chat_frame("! Interrupted Tool · CodeMode", "Stopped. Already completed actions are not undone.", "Ask bd to work")
    assert not mcp_calls(t) and not (t.root / "request").exists()
    (t.root / "mcp.release").touch()
    t.send("Check independent servers\r")
    codemode_request(t, False, "blood-script")
    item = blood_script("servers", '''
let a = tools.docs.search({query:"schedule-gate"})
let b = tools.archive.search({query:"schedule-gate"})
let winner = await Promise.race([a,b])
let c = tools.archive.search({query:winner.structuredContent.server})
let d = tools.docs.search({query:"queued"})
return (await Promise.all([a,b,c,d])).map(r=>r.structuredContent.text)''')
    t.respond(result(item))
    gates = [(name, "search", {"query": "schedule-gate"}) for name in ("archive", "docs")]
    assert sorted(script_barrier(t, lambda: mcp_calls(t), 2)) == gates
    (t.root / "mcp.archive.release").touch()
    calls = script_barrier(t, lambda: mcp_calls(t), 3)
    assert calls[2:] == [("archive", "search", {"query": "archive"})], calls
    (t.root / "mcp.docs.release").touch()
    assert json.loads(script_reply(t, item)) == ["docs search: schedule-gate", "archive search: schedule-gate",
                                                 "archive search: archive", "docs search: queued"]
    t.respond(result(message("Servers checked")))
    t.chat_frame("Servers checked", "Ask bd to work")
    t.close()
    assert mcp_calls(t) == calls + [("docs", "search", {"query": "queued"})]
    assert not any(r["event"] == "pipelined" for r in mcp_events(t))
    assert (t.root / "project/waiting").read_text() == "x"
    assert [e["result"] for e in check_debug_log(log) if e["event"] == "tool.finish"] == ["cancelled", "ok"]
    print("bd CodeMode: connecting lookup cancelled, independent MCP calls overlapped, same-server calls serialized")


def mcp_firecrawl_pending(t):
    servers = {"slow": mcp_fixture("firecrawl-delayed"), "other": mcp_fixture("firecrawl-duplicate")}
    write_mcp_settings(t, servers)
    t.start()
    t.expect("/login to sign in")
    login_with_debug(t)
    t.send("Check connecting catalogs\r")
    request, tools = mcp_request(t)
    assert list(tools) == ROOT_TOOLS
    prompt = check_agent_prompt(request)
    assert "connecting:" in prompt and "mcp__slow" in prompt, prompt
    _, (preview,) = mcp_exchange(t, blood_script("broad", 'return await api({query:"nonesuch"})'))
    preview = script_output(preview)
    assert "connecting" in preview and "mcp__slow" in preview and not mcp_calls(t), preview
    named = blood_script("delayed", 'return await api("slow")')
    t.respond(result(named))
    t.expect("Running CodeMode")
    (t.root / "mcp.release").touch()
    ready, offered = mcp_request(t)
    assert offered == tools
    assert "mcp__slow__firecrawl_scrape" in script_output(ready["input"][-1]["output"])
    _, (ambiguous,) = mcp_exchange(t, blood_script("ambiguous", 'return await tools.firecrawl_scrape({url:"x"})'))
    assert "Error:" in script_output(ambiguous, failed=True), ambiguous
    assert not mcp_calls(t)
    _, (explicit,) = mcp_exchange(t, blood_script("explicit", '''
let r = await tools.SLOW.firecrawl_scrape({url:"x"})
return r.structuredContent.server'''))
    assert script_output(explicit) == "firecrawl-delayed", explicit
    assert mcp_calls(t) == [("firecrawl-delayed", "firecrawl_scrape", {"url": "x"})]
    t.respond(result(message("Connecting catalogs checked")))
    t.chat_frame("Connecting catalogs checked")
    t.close()


def mcp_firecrawl(t):
    server = mcp_fixture("firecrawl")
    server.update(exposure="codemode", toolExposure={"firecrawl_hidden": "hidden"})
    write_mcp_settings(t, {"firecrawl": server})
    t.start()
    t.expect("/login to sign in")
    login_with_debug(t)
    t.send("/mcp\r")
    t.expect("41 tools · 1 unsupported", timeout=15)
    t.send(ENTER)
    t.expect("Skipped · dialect: 1")
    t.send(ESC + ESC)
    t.chat_frame("Ask bd to work")
    t.send("Inspect the offline catalog\r")
    request, initial = mcp_request(t)
    assert list(initial) == ROOT_TOOLS, initial.keys()
    codemode_schema(initial["codemode"], "blood-script")
    prompt = check_agent_prompt(request)
    assert "firecrawl" in prompt and "firecrawl_task_" not in prompt and "quartzneedle" not in prompt
    excluded = ("firecrawl_hidden", "firecrawl_unsupported")
    assert not any(name in str(request) for name in excluded)
    prefix = "mcp__firecrawl__"
    scrape = prefix + "firecrawl_scrape"
    expected = [scrape] + [f"{prefix}firecrawl_task_{i:04d}" for i in range(1, 41)]
    actions = []
    scripts = []

    def run_script(uid, code):
        tools, (output,) = mcp_exchange(t, blood_script(uid, code), timeout=60)
        assert tools == initial, (uid, tools.keys())
        assert mcp_calls(t) == actions, (uid, mcp_calls(t))
        assert not any(name in output for name in excluded), (uid, output)
        scripts.append(uid)
        return script_output(output)

    index = run_script("index", 'return await api("firecrawl")')
    guidance, _, names = index.rstrip().rpartition("\n")
    assert "tools." + prefix in guidance and "api(" in guidance, index
    expanded = [prefix + name.strip() for name in names.split(",")]
    assert sorted(expanded) == expected, expanded
    listed = run_script("list", '''
return (await Tools.list_tools({namespace:"mcp__firecrawl"})).tools.map(t=>t.name).join(" ")''')
    assert listed.split() == expected, listed
    first = run_script("first", 'return (await Tools.list_tools({namespace:"mcp__firecrawl"})).tools[0].name')
    assert first == scrape, first
    found = run_script("search", 'return (await Tools.search_tools({query:"scrape"})).tools.map(t=>t.name).join(" ")')
    assert found == scrape, found
    projected = run_script("project", '''// @options: {"max_output_tokens": 2000, "timeout_ms": 60000}
let hits = await searchTools("scrape", {namespace:"firecrawl"})
return JSON.stringify(hits.slice(0, 3).map(t => "tool: " + t.name))''')
    assert projected == json.dumps(["tool: " + scrape]), projected
    description = run_script("long-keyword", '''
let rows = (await Tools.list_tools({namespace:"mcp__firecrawl"})).tools
let hits = (await Tools.search_tools({query:"quartzneedle"})).tools
if hits.length != 1 || hits[0].name != rows[0].name { return "bad search" }
let info = await Tools.describe_tool({name:hits[0].name})
if info.inputSchema.properties.url.type != "string" { return "bad schema" }
if info.description != hits[0].description || info.description != rows[0].description { return "short description" }
return info.description''')
    assert description.encode().find(b"quartzneedle") > 1024, description
    assert '"café"' in description and "β\\archive" in description, description
    ready = run_script("ready", 'return ALL_TOOLS.map(t=>t.name).join(" ")')
    assert sorted(ready.split()) == sorted(["read", "write", "edit", "bash", *expected]), ready
    space = run_script("namespace", 'return (await describeNamespace("firecrawl")).tools.join(" ")')
    assert sorted(space.split()) == expected, space
    hits = run_script("ranked", '''
let hits = await searchTools("quartzneedle", {namespace:"firecrawl", limit:2})
if hits.length != 1 || !hits[0].description.contains("url") { return "bad declaration" }
return hits[0].name''')
    assert hits == scrape, hits
    for uid, code in [("describe", 'return await describeTool("mcp__firecrawl__firecrawl_scrape")'),
                      ("exact", 'return await api("Firecrawl.firecrawl_scrape")')]:
        declaration = run_script(uid, code)
        assert all(part in declaration for part in (scrape, "quartzneedle", "url")), declaration
    actions.append(("firecrawl", "firecrawl_scrape", {"url": "https://fixture.invalid/page"}))
    reply = run_script("invoke", '''
let reply = await tools.mcp__firecrawl__firecrawl_scrape({url:"https://fixture.invalid/page"})
return reply.structuredContent.text''')
    assert reply == "firecrawl_scrape: https://fixture.invalid/page", reply
    t.respond(result(message("Catalog checked")))
    t.chat_frame("Catalog checked")
    t.close()
    journal, = (t.root / "home/.bd/sessions").glob("*.jsonl")
    rows = [json.loads(line) for line in journal.read_text().splitlines()]
    assert [(r["name"], r["call_id"]) for r in rows if r["type"] == "call"] == [("codemode", uid) for uid in scripts]
    outputs = [r for r in rows if r["type"] == "output"]
    assert [r["call_id"] for r in outputs] == scripts and all(r["status"] == "ok" and not r.get("loaded") for r in outputs)
    lists = sum(row["event"] == "tools/list" for row in mcp_events(t))
    assert lists >= 1 and mcp_calls(t) == actions
    print(f"bd CodeMode: 41/41 names, {len(scripts)} scripts, {lists} tools/list, {len(actions)} tools/call, no promotions")


def script_state_round(t):
    servers = {name: dict(mcp_fixture(name), exposure="codemode") for name in ("firecrawl", "docs", "archive")}
    servers["firecrawl"]["toolExposure"] = {"firecrawl_hidden": "hidden"}
    write_mcp_settings(t, servers)
    project = t.root / "project"
    padding = "p" * 20_000
    (project / "padding").write_text(padding)
    halves = [os.urandom(12).hex() for _ in range(2)]
    marker = "".join(halves)
    for path, part in zip(("left.txt", "right.txt"), halves, strict=True):
        (project / path).write_text(part)
    log, initial = script_login(t, "Inspect and save the next page", auto=True)
    termios.tcsetwinsize(t.slave, (70, 150))
    calls = []

    def checked_history(body):
        assert body["tools"] == initial["tools"]
        payload = json.dumps(body)
        assert not any(part in payload for part in halves)
        return body["input"]

    history = checked_history(initial)

    def request():
        return checked_history(mcp_request(t)[0])

    def submit(uid, code, status="ok"):
        item = blood_script(uid, code)
        calls.append((uid, status))
        t.respond(result(item))
        return item

    def receive(item):
        nonlocal history
        following = request()
        output = following[-1]["output"]
        assert following[1:] == history[1:] + tool_items([item], [output]), item["call_id"]
        history = following
        return output

    def run_script(uid, code, status="ok"):
        return script_output(receive(submit(uid, code, status)), failed=status != "ok")

    def finish(reply):
        t.respond(result(message(reply)))
        t.chat_frame(reply, "Ask bd to work")
        t.close()

    def restart(option, prompt):
        nonlocal history
        t.start("/mock/project", option, source.stem, "-p", prompt, private=True)
        replay = request()
        assert replay[1:len(history)] == history[1:]
        history = replay

    prefix = "mcp__firecrawl__"
    scrape = prefix + "firecrawl_scrape"
    index = run_script("catalog", 'return await api("firecrawl")')
    guidance, _, names = index.rstrip().rpartition("\n")
    assert "tools." + prefix in guidance
    assert sorted(prefix + name.strip() for name in names.split(",")) == [
        scrape, *(f"{prefix}firecrawl_task_{i:04d}" for i in range(1, 41))]
    schema = run_script("schema", '''
await api("docs")
await api("archive")
let hits = await searchTools("scrape", {namespace:"firecrawl"})
let tool = await Tools.describe_tool({name:hits[0].name})
return [tool.name,tool.inputSchema]''')
    strings = {"type": "array", "items": {"type": "string"}}
    assert json.loads(schema) == [scrape, {"type": "object", "required": ["url"], "additionalProperties": False,
        "properties": {"url": {"type": "string", "description": "A dummy address in the offline archive. No network request is made."},
                       "preferred_language": {"type": "string"}, "include_page_metadata": {"type": "boolean"},
                       "follow_archive_links": {"type": "boolean"}, "wait_for_selector": {"type": "string"},
                       "extract_selected_sections": strings, "exclude_matching_elements": strings}}]
    assert not mcp_calls(t)
    reads = submit("pages", '''// @options: {"max_output_tokens": 16}
let replies = await Promise.all([tools.docs.search({query:"schedule-gate"}),tools.archive.search({query:"schedule-gate"})])
let pad = await tools.read({path:"padding"})
return pad + "https://fixture.invalid/" + replies.map(r=>r.structuredContent.server).join("-") + pad''')
    gates = [(name, "search", {"query": "schedule-gate"}) for name in ("archive", "docs")]
    assert sorted(script_barrier(t, lambda: mcp_calls(t), 2)) == gates
    for server, _, _ in gates:
        (t.root / f"mcp.{server}.release").touch()
    preview = script_output(receive(reads))
    reference, = re.findall(SPILL_REFERENCE, preview)
    url = "https://fixture.invalid/docs-archive"
    assert "Warning: truncated output" in preview and url not in preview
    spill, = [p for p in (log.parent / "spills").rglob("*") if p.is_file()]
    assert spill.stat().st_mode & 0o7777 == 0o600 and spill.read_text() == padding + url + padding
    saved = run_script("save", f'''
let body = await tools.read({{path:"{reference}"}})
let parts = await Promise.all([tools.read({{path:"left.txt"}}),tools.read({{path:"right.txt"}})])
store("cursor",{{url:body.slice(20000,-20000),tag:parts.join("")}})
return [body.length,load("cursor").url]''')
    assert json.loads(saved) == [40_000 + len(url), url]
    t.send(b"\x0f")
    frame = t.chat_frame("▎ ✓ Tool · Read", "left.txt", "right.txt", "padding", reference)
    paths = re.findall(r"▎ ✓ Tool · Read[^\r\n]*\r\n▎   ([^\r\n]+?) *[│┃]?\r\n", frame)
    assert sorted(paths) == sorted(["padding", reference, "left.txt", "right.txt"]), paths
    image = "data:image/png;base64," + PNG_PIXELS[0]
    label, picture = receive(submit("mixed", f'''
let cursor = load("cursor")
store("proof",{{tag:cursor.tag,spill:"{reference}"}})
text(cursor.url)
image("{image}")'''))
    assert label["type"] == "input_text" and script_output(label["text"]).startswith(url + "\n[Image saved to bd-spill://")
    assert picture == {"type": "input_image", "image_url": image, "detail": "auto"}
    finish("Cursor saved")
    assert not spill.exists()
    for path in ("padding", "left.txt", "right.txt"):
        (project / path).unlink()
    sessions = log.parent / "sessions"
    source, = sessions.glob("*.jsonl")
    restart("-r", "Use the saved cursor")
    resumed = run_script("resume", '''
let cursor = load("cursor")
let proof = load("proof")
let expired = await Tools.read({path:proof.spill}).catch(e=>e)
let result = await tools.firecrawl.firecrawl_scrape({url:cursor.url})
return [cursor.tag == proof.tag,expired,result.structuredContent.text]''')
    assert json.loads(resumed) == [True, "tool_error", "firecrawl_scrape: " + url]
    hidden = run_script("hidden", 'return await tools.firecrawl.firecrawl_hidden({url:load("cursor").url})', "error")
    assert "denied" in hidden and hidden.endswith("No tool calls were made.")
    skip = run_script("skip", '''
store("cursor","skipped")
await tools.bash({command:"echo skip >> actions",approved:false,reason:"Decline",risk:"low"})''', "skipped")
    assert "skipped by model" in skip and skip.endswith("1. bash: skipped")
    failed = run_script("fail", '''
store("cursor","failed")
let result = await tools.bash({command:"echo fail >> actions; exit 7",approved:true,reason:"Fail",risk:"low"})
await tools.write({path:"blocked",content:"no"}).catch(e=>"blocked")
return result.exit_code''', "error")
    assert failed.startswith("7\nScript error:\n") and failed.endswith("1. bash: failed, 2. write: skipped")
    timed = run_script("timeout", f'''// @options: {{"timeout_ms": 1000}}
store("cursor","timed out")
await tools.bash({{command:"echo timeout >> actions; {bash_gate('release')}",approved:true,reason:"Wait",risk:"low"}})''', "error")
    assert "timed out" in timed and timed.count("1. bash: ") == 1
    submit("cancel", f'''
store("cursor","cancelled")
await tools.bash({{command:"echo cancel >> actions; {bash_gate('release')}",approved:true,reason:"Wait",risk:"low"}})''', "interrupted")
    actions = ["fail", "timeout", "cancel"]
    assert script_marks(t, "actions", 3) == actions
    t.chat_frame("CodeMode · Bash", "Esc stop")
    t.send(ESC)
    t.chat_frame("Stopped. Already completed actions are not undone.", "! Interrupted Tool · CodeMode", "Ask bd to work")
    assert not (t.root / "request").exists()
    t.send("Check the original cursor\r")
    history = request()
    check = 'let cursor = load("cursor"); return [cursor.url,cursor.tag == load("proof").tag,cursor.tag.length]'
    assert json.loads(run_script("live", check)) == [url, True, len(marker)]
    finish("Original cursor retained")
    restart("-r", "Check after restart")
    assert json.loads(run_script("fresh", check)) == [url, True, len(marker)]
    finish("Original cursor recovered")

    def delta(key, value):
        return {"version": 1, "changes": [{"key": key, "value": json.dumps(value, separators=(",", ":"))}]}

    deltas = {"save": delta("cursor", {"url": url, "tag": marker}), "mixed": delta("proof", {"tag": marker, "spill": reference})}

    def check_journal(path):
        assert path.stat().st_mode & 0o7777 == 0o600
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        assert [(r["name"], r["call_id"]) for r in rows if r["type"] == "call"] == [("codemode", uid) for uid, _ in calls]
        outputs = [r for r in rows if r["type"] in ("output", "block_output")]
        assert [(r["call_id"], r["status"]) for r in outputs] == calls
        assert [r["call_id"] for r in outputs if "state" in r] == list(deltas)
        assert all("state" not in r for r in rows if r["type"] not in ("output", "block_output"))
        for row in outputs:
            if "state" in row:
                assert row.pop("state") == deltas[row["call_id"]]
            assert not row.get("loaded") and row["truncated"] == (row["call_id"] == "pages")
        assert marker not in json.dumps(rows)
        mixed, = [r for r in outputs if r["type"] == "block_output"]
        assert mixed == {"type": "block_output", "version": 1, "call_id": "mixed", "status": "ok", "truncated": False,
                         "output": label["text"], "blocks": [{"type": "text", "text": label["text"]}, {"type": "image", "image": image}]}

    check_journal(source)
    original = source.read_bytes()
    restart("--fork", "Start with the original cursor")
    assert json.loads(run_script("inherited", check)) == [url, True, len(marker)]
    assert run_script("delete", 'store("cursor",undefined); return load("cursor") == undefined') == "true"
    assert run_script("deleted", 'return load("cursor") == undefined') == "true"
    finish("Removed cursor on fork")
    child, = set(sessions.glob("*.jsonl")) - {source}
    deltas["delete"] = {"version": 1, "changes": [{"key": "cursor"}]}
    check_journal(child)
    assert source.read_bytes() == original
    assert (project / "actions").read_text().splitlines() == actions and not (project / "blocked").exists()
    assert sorted(mcp_calls(t)) == gates + [("firecrawl", "firecrawl_scrape", {"url": url})]
    lists = sum(r["event"] == "tools/list" for r in mcp_events(t))
    entries = check_debug_log(log)
    assert [r["tool"] for r in entries if r["event"] == "tool.start"] == ["codemode"] * len(calls)
    results = [(r["tool"], r["result"]) for r in entries if r["event"] == "tool.finish"]
    assert results == [("codemode", "cancelled" if status == "interrupted" else status) for _, status in calls]
    assert marker not in log.read_text() and marker.encode() not in t.transcript
    print(f"bd CodeMode: 41 names and schema, {lists} tools/list, 3 tools/call, {len(calls)} scripts, spill, private plain and mixed state, rollback, resume and fork passed")


def mcp_malformed_content(t):
    mcp_settings(t)
    t.start()
    t.expect("/login to sign in")
    login_with_debug(t)
    t.send("Invalid tool result\r")
    _, tools = mcp_request(t)
    assert MCP_INDEX in tools
    args = {"case": "badimage"}
    _, (output, skipped) = mcp_exchange(t, call(MCP_INDEX, "invalid", **args), call(MCP_INDEX, "later"))
    assert "outcome unknown" in output.lower() and skipped.startswith("Skipped:")
    assert mcp_calls(t) == [("docs", "get_index", args)]
    t.respond(result(message("Check the server")))
    t.chat_frame("Check the server")
    t.send("/mcp\r")
    t.expect("MCP servers")
    t.expect("docs  ·  failed")
    t.send(ESC)
    t.chat_frame("Check the server", "Ask bd to work")
    t.close()


def mcp_reconnect_error(t):
    mcp_settings(t)
    path = t.root / "home/.bd/mcp.json"
    settings = json.loads(path.read_text())
    settings["mcpServers"]["archive"]["exposure"] = "invalid"
    path.write_text(json.dumps(settings))
    t.start()
    t.expect("Skipped invalid MCP settings")
    t.send("/mcp\r")
    t.expect("MCP servers")
    t.expect("3 tools")
    t.send(ENTER)
    t.expect("Reconnect all enabled servers")
    t.send(DOWN * 3 + ENTER)
    t.chat_frame("Cannot reload MCP settings", "Settings unchanged")
    t.close()


def mcp_manage(t):
    mcp_settings(t)
    path = t.root / "home/.bd/mcp.json"
    saved = path.read_text()
    t.start()
    t.expect("/login to sign in")
    login_with_debug(t)
    t.close()
    termios.tcsetwinsize(t.slave, (32, 120))
    t.start("/mock/project", "-p", "/reload")
    t.chat_frame(RELOADED, reloads=1)
    t.send("Check connections\r")
    _, tools = mcp_request(t)
    assert MCP_INDEX in tools and MCP_ARCHIVE in tools
    t.send("/mcp\r")
    t.expect("MCP servers · Read-only while busy")
    t.expect("3 tools")
    t.send(ENTER)
    t.expect("Registered tools")
    t.send(ENTER)
    t.expect("Effective exposure")
    t.expect(MCP_INDEX)
    assert t.statuses()[-1] == "working" and path.read_text() == saved
    _, (output,) = mcp_exchange(t, call(MCP_INDEX, "inspect"))
    assert json.loads(output)["structuredContent"]["tool"] == "get_index"
    t.respond(result(message("Ready for changes")))
    t.expect("Ready for changes")
    t.expect("Effective exposure")
    assert t.statuses()[-1] == "done"
    t.send(ESC)
    t.expect("Disable server")
    t.send(DOWN * 2 + ENTER)
    t.chat_frame(RELOADED)
    disabled = json.loads(path.read_text())["mcpServers"]
    assert not disabled["docs"]["enabled"] and disabled["archive"] == json.loads(saved)["mcpServers"]["archive"]
    t.send("Check remaining server\r")
    _, tools = mcp_request(t)
    assert MCP_INDEX not in tools and MCP_ARCHIVE in tools
    t.respond(result(message("One active")))
    t.chat_frame("One active")
    path.write_text("{")
    t.send("/reload\r")
    t.chat_frame("Cannot reload MCP settings", "Settings unchanged")
    t.send("/tool\r")
    report = t.chat_frame("Session Tools", "Available now")
    available = report.split("Available now", 1)[1]
    assert "MCP ·" not in available and "tool_search" not in available
    t.send("Try old connection\r")
    request, tools = mcp_request(t)
    assert f"Available now  {len(tools)}" in report and all(name in available for name in tools)
    assert MCP_ARCHIVE not in tools and "mcp__archive" not in json.dumps(request["input"][0])
    _, outputs = mcp_exchange(t, call(MCP_ARCHIVE, "revoked", query="no"))
    assert outputs[0].startswith("Error:") and mcp_calls(t) == [("docs", "get_index", {})]
    t.respond(result(message("No stale call")))
    t.chat_frame("No stale call")
    assert b"mcp-private-" not in t.transcript
    t.close()


def mcp_round(t, mode="bundled"):
    bundled, wat = mode == "bundled", mode == "WAT"
    if wat:
        (t.root / "wat-runner.py").write_text(WAT_RUNNER)
        (t.root / "wat-replies").touch()
    mcp_settings(t)
    termios.tcsetwinsize(t.slave, (52, 120))
    t.start(legacy=not bundled)
    t.expect("/login to sign in", timeout=15)
    log = login_with_debug(t)
    t.send(b"\x0fCheck docs\r")
    request, tools = mcp_request(t)
    initial = {*ROOT_TOOLS, MCP_INDEX, MCP_ARCHIVE, "tool_search"}
    assert set(tools) == initial, tools.keys()
    assert MCP_HIDDEN not in str(request) and "tags" in str(tools[MCP_INDEX]["parameters"])
    assert {row["server"] for row in mcp_events(t) if row["event"] == "tools/list"} == {"docs", "archive"}
    assert "call_tool" in tools["codemode"]["description"]
    mcp_guest(t, mode)
    expected = mcp_calls(t)
    tools, (found, denied) = mcp_exchange(t, call("tool_search", "load", query="get_page"),
                                         call(MCP_PAGE, "too-early", page="intro"))
    assert MCP_PAGE in found and denied.startswith("Error:") and MCP_PAGE in tools, (found, denied)
    assert mcp_calls(t) == expected
    _, outputs = mcp_exchange(t, call(MCP_PAGE, "page", page="intro"))
    assert json.loads(outputs[0])["structuredContent"]["text"] == "docs get_page: intro"
    expected.append(("docs", "get_page", {"page": "intro"}))
    assert mcp_calls(t) == expected
    t.respond(result(message("Page checked")))
    frame = t.chat_frame("Page checked", "✓ Tool · MCP", MCP_PAGE)
    sessions = t.root / "home/.bd/sessions"
    journal, = sessions.glob("*.jsonl")
    assert "✓ Tool · CodeMode" in frame and MCP_INDEX in frame and MCP_SEARCH in frame
    assert "docs · get_page · Result" in frame and "Structured content" in frame
    if mode != "Blood":
        mcp_peer(t, wat, expected)
        mcp_settings(t, revoked=True)
        t.send("/reload\r")
        t.chat_frame(RELOADED, timeout=15)
        t.send("Check withdrawal\r")
        _, tools = mcp_request(t)
        assert MCP_PAGE not in tools and MCP_INDEX in tools
        if bundled:
            hidden = blood_script("hidden-guest", '''
await Tools.call_tool({name:"mcp__docs__delete_page", arguments:{page:"intro"}})
return "unexpected"''')
            _, (output,) = mcp_exchange(t, hidden)
            assert "Error:" in script_output(output, failed=True) and mcp_calls(t) == expected, output
        mcp_failures(t, wat, expected)
        t.respond(result(message("MCP checks complete")))
        t.chat_frame("MCP checks complete")
        t.send("/mcp\r")
        t.expect("MCP servers")
        t.expect("docs  ·  failed")
        t.send(ESC)
        t.chat_frame("MCP checks complete")
    t.close()
    if bundled:
        t.start("/mock/project", "-r", journal.stem, "-p", "Check saved tools")
        _, tools = mcp_request(t)
        assert MCP_PAGE not in tools and MCP_SEARCH in tools and mcp_calls(t) == expected
        t.respond(result(message("No calls replayed")))
        t.chat_frame("No calls replayed")
        t.close()
        before = mcp_events(t)
        t.start("/mock/project", "--no-mcp", "-r", journal.stem)
        t.chat_frame("No calls replayed")
        t.send("/reload\r")
        t.chat_frame(RELOADED)
        t.send("Disabled\r")
        _, tools = mcp_request(t)
        assert list(tools) == ROOT_TOOLS
        _, outputs = mcp_exchange(t, call(MCP_INDEX, "disabled"))
        assert outputs[0].startswith("Error:")
        t.respond(result(message("Disabled safely")))
        t.chat_frame("Disabled safely")
        t.close()
        assert mcp_events(t) == before
    rows = [json.loads(line) for line in journal.read_text().splitlines()]
    calls = [row["call_id"] for row in rows if row["type"] == "call"]
    outputs = [row for row in rows if row["type"] == "output"]
    assert calls == [row["call_id"] for row in outputs] and len(set(calls)) == len(calls)
    by_id = {row["call_id"]: row for row in outputs}
    assert by_id["load"]["loaded"] and by_id["too-early"]["status"] == "error"
    lookup = by_id["lookup"]["output"]
    assert (script_output(lookup) if bundled else lookup) == "verified" and not by_id["lookup"].get("loaded")
    assert calls[:5] == ["lookup", "direct", "load", "too-early", "page"]
    if mode != "Blood":
        assert by_id["error"]["status"] == "error" and by_id["wait"]["status"] == "interrupted"
    for path in sessions.glob("*.jsonl"):
        assert "docs search: guest" not in path.read_text() and "mcp-private-" not in path.read_text()
    assert b"mcp-private-" not in t.transcript and "mcp-private-" not in log.read_text()
    if wat:
        assert "mcp-private-" not in (t.root / "wat-replies").read_text()
    assert {"mcp", "tool_search"} <= {row.get("tool") for row in check_debug_log(log)}
    for row in mcp_events(t):
        if row["event"] == "start":
            assert row["token"] and not (Path("/proc") / str(row["pid"])).exists(), row
    assert mcp_calls(t) == expected
    print("bd MCP:", mode, "offline calls", expected)


INSTALL_CURL = """#!/bin/sh
set -eu
while [ "$1" != "-o" ]; do shift; done
file=$2
test "$3" = "https://github.com/narumiruna/bd/releases/latest/download/$file"
case "$file" in
    "$ARCHIVE")
        if [ "$MODE" = interrupted ]; then
            printf partial > "$file"
            exit 18
        fi ;;
    "$ARCHIVE.sha256")
        if [ "$MODE" = corrupt ]; then
            printf '%064d  %s\\n' 0 "$ARCHIVE" > "$file"
            exit 0
        fi ;;
    *) exit 1 ;;
esac
cp "$RELEASE/$file" "$file"
"""


def install_package(root, archive):
    installer = Path(__file__).resolve().parents[1] / "tools/install.sh"
    stub = root / "curl"
    stub.write_text(INSTALL_CURL)
    stub.chmod(0o700)
    home = root / "home"
    binary = home / ".local/bin/bd"

    def install(mode):
        env = {"HOME": str(home), "PATH": f"{root}:/usr/bin:/bin", "RELEASE": str(root if mode == "unusable" else archive.parent),
               "ARCHIVE": archive.name, "MODE": mode}
        result = subprocess.run(["/bin/sh", installer], cwd=root, env=env, capture_output=True, text=True, timeout=60)
        assert (result.returncode == 0) == (mode == "ok"), (mode, result)
        assert list(binary.parent.iterdir()) == [binary] and os.access(binary, os.X_OK)
        if mode == "corrupt":
            assert "SHA-256" in result.stderr, result
        if mode == "unusable":
            assert "Cannot run" in result.stderr, result

    unusable = root / archive.name
    bad = root / "bad"
    bad.write_text("#!/bin/sh\nexit 1\n")
    with tarfile.open(unusable, "w:gz") as tar:
        tar.add(bad, arcname="bd")
    unusable.with_suffix(".gz.sha256").write_text(f"{hashlib.sha256(unusable.read_bytes()).hexdigest()}  {archive.name}\n")
    install("ok")
    with binary.open("rb") as previous:
        digest = hashlib.file_digest(previous, "sha256").hexdigest()
        print(f"Installed {archive.name} ({archive.stat().st_size} bytes): bd {binary.stat().st_size} bytes, SHA-256 {digest}")
        with tarfile.open(archive) as tar:
            assert hashlib.sha256(tar.extractfile("bd").read()).hexdigest() == digest
            assert tar.getmember("CODEMODE-NOTICE").size > 0
        for mode in ("corrupt", "interrupted", "unusable", "ok"):
            install(mode)
            assert os.path.samestat(os.fstat(previous.fileno()), binary.stat()) == (mode != "ok")
            with binary.open("rb") as current:
                assert hashlib.file_digest(current, "sha256").hexdigest() == digest
    print("Upgrade: bad checksum, interrupted download and unusable executable preserved bd; valid replacement passed")


class LocalRouter(BaseHTTPRequestHandler):
    timeout = 10

    def do_GET(self):
        self.server.received = self.path, self.headers, self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.send_response_only(200)
        self.send_header("Content-Type", self.server.mime)
        self.end_headers()
        self.wfile.write(self.server.reply)

    do_POST = do_GET


class PackagedTerminal(Terminal):
    def start(self, router, legacy=False):
        self.router = router
        self.legacy = legacy
        self.pending = b""
        self.frames = None
        self.start_offset = len(self.transcript)
        termios.tcsetwinsize(self.slave, (48, 130))
        home = self.root / "home"
        (home / ".bd").mkdir(mode=0o700, exist_ok=True)
        (home / ".bd/sessions").mkdir(mode=0o700, exist_ok=True)
        args = ["--codemode", "blood"] if legacy else []
        self.proc = subprocess.Popen(
            [home / ".local/bin/bd", "--no-daemon", *args], cwd=self.root / "project",
            env={"HOME": str(home), "PATH": str(self.root / "path")},
            stdin=self.slave, stdout=self.slave, stderr=self.slave,
        )

    def exchange(self, path, response):
        router = self.router
        router.received = None
        if isinstance(response, dict):
            router.mime = "application/json"
            response = json.dumps(response)
        else:
            router.mime = "text/event-stream"
        router.reply = response.encode()
        deadline = time.monotonic() + 20
        while router.received is None:
            assert time.monotonic() < deadline and self.proc.poll() is None, f"missing local {path} request"
            if router in select.select([router, self.master], [], [], 0.1)[0]:
                router.handle_request()
            else:
                self.read(0)
        url, headers, body = router.received
        assert url == path and "Authorization" not in headers, url
        assert b"cm-private-" not in body, "intermediate file data reached the provider"
        return body

    def connect(self):
        frame = self.chat_frame("Ask bd to work")
        assert ("CodeMode unavailable:" in frame) == self.legacy, frame
        assert "bd can edit files and run commands without asking." in frame, frame
        assert "runs as you, without a sandbox." in frame and "bd can read and change files outside this project." in frame, frame
        self.send("/login llama.cpp\r")
        self.expect(LOOPBACK_FIELD)
        self.send(f"http://127.0.0.1:{self.router.server_port}\r")
        self.expect(ROUTER_KEY_FIELD)
        self.send(ENTER)
        self.exchange("/models", {"data": [{"id": "smoke", "status": {"value": "loaded"}}]})
        self.exchange("/props", {})
        self.chat_frame("Saved local llama.cpp router.")
        self.send("/model llama.cpp/smoke\r")
        self.chat_frame("smoke · llama.cpp")

    def chat(self, *items, answer=None):
        if items:
            calls = [{"index": i, "type": "function", "id": item["call_id"],
                      "function": {"name": item["name"], "arguments": item["arguments"]}}
                     for i, item in enumerate(items)]
            choice = {"delta": {"tool_calls": calls}, "finish_reason": "tool_calls"}
        else:
            choice = {"delta": {"content": answer}, "finish_reason": "stop"}
        response = "data: " + json.dumps({"choices": [choice]}) + "\n\ndata: [DONE]\n\n"
        request = json.loads(self.exchange("/v1/chat/completions", response))
        assert request["model"] == "smoke" and request["stream"]
        tools = {row["function"]["name"]: row["function"] for row in request["tools"]}
        assert list(tools) == [name for name in ROOT_TOOLS if not self.legacy or name != "codemode"], tools.keys()
        if not self.legacy:
            codemode_schema(tools["codemode"], "blood-script")
        return request["messages"]


def packaged_reads(t):
    project = t.root / "project"
    script = '''
let path = (await Tools.read({path:"index.txt"})).trim()
let body = await Tools.read({path:path})
if body.contains("TODO") { return "yes" }
return "no"'''
    steps = []
    t.send(b"\x0f")
    for uid, text, expected in [("first", "TODO", "yes"), ("reload", "DONE", "no")]:
        if uid == "reload":
            t.send("/reload\r")
            t.chat_frame(RELOADED)
        target = f"cm-private-{uid}.txt"
        (project / "index.txt").write_text(target + "\n")
        (project / target).write_text(text + " cm-private-body\n")
        start = time.monotonic()
        t.send("Check the index\r")
        before = t.chat(blood_script(uid, script))
        after = t.chat(answer=f"Checked {uid}")
        assert after[:-2] == before, after[-3:]
        call_row, output = after[-2:]
        item, = call_row["tool_calls"]
        assert item["id"] == uid and item["function"]["name"] == "codemode"
        actual = {**output, "content": script_output(output["content"])}
        assert actual == {"role": "tool", "tool_call_id": uid, "content": expected}, output
        frame = t.chat_frame(f"Checked {uid}", "✓ Tool · CodeMode", "▎   blood-script", target)
        steps.extend(["index.txt", target])
        assert re.findall(r"▎ ✓ Tool · Read[^\r\n]*\r\n▎   ([^\r\n]+?) *[│┃]?\r\n", frame) == steps, frame
        journal, = (t.root / "home/.bd/sessions").glob("*.jsonl")
        assert "cm-private-" not in journal.read_text()
        elapsed = (time.monotonic() - start) * 1000
        print(f"{uid}: one blood-script call, index.txt → {target} → {expected}, private intermediates ({elapsed:.0f} ms)")


def packaged_stop(t):
    project = t.root / "project"
    wait = blood_script("wait", '''
await Tools.write({path:"saved", content:"once"})
await Tools.bash({command:"echo $$ >> pid; exec sleep 60"})
return await Tools.write({path:"late", content:"unexpected"})''')
    t.send("Stop while waiting\r")
    t.chat(wait, call("write", "later", path="later", content="unexpected"))
    t.chat_frame("✓ Tool · Write", "saved", "CodeMode · Bash", "Esc stop")
    marker = project / "pid"
    deadline = time.monotonic() + 6
    while not marker.exists() or not marker.stat().st_size:
        assert time.monotonic() < deadline, "pending Bash did not start"
        t.read(0.02)
    pid = int(marker.read_text())
    os.kill(pid, 0)
    saved = project / "saved"
    assert saved.read_text() == "once"
    stamp = saved.stat().st_mtime_ns
    t.send(ESC)
    frame = t.chat_frame("! Interrupted Tool · Bash", "! Interrupted Tool · CodeMode", "Stopped. Already completed actions are not undone.")
    assert frame.count("✓ Tool · Write") == 1, frame
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        pass
    else:
        raise AssertionError(f"Bash {pid} survived cancellation")
    packaged_direct(t)
    assert saved.read_text() == "once" and saved.stat().st_mtime_ns == stamp
    assert marker.read_text() == f"{pid}\n" and not any((project / name).exists() for name in ("late", "later"))
    journal, = (t.root / "home/.bd/sessions").glob("*.jsonl")
    raw = journal.read_text()
    assert "cm-private-" not in raw
    rows = [json.loads(line) for line in raw.splitlines()]
    calls = [(r["name"], r["call_id"]) for r in rows if r["type"] == "call"]
    assert calls == [("codemode", "first"), ("codemode", "reload"), ("codemode", "wait"),
                     ("write", "later"), ("read", "direct")], calls
    outputs = [r for r in rows if r["type"] == "output"]
    assert [r["call_id"] for r in outputs] == [uid for _, uid in calls]
    assert [script_output(r["output"]) for r in outputs[:2]] == ["yes", "no"]
    interrupted = "Interrupted. Side effects may have occurred. Do not retry."
    assert outputs[2]["status"] == "interrupted" and [r["output"] for r in outputs[2:4]] == [interrupted] * 2
    print("Esc: one completed write, pending Bash reaped, no later actions or replay; direct read and journal passed")


def packaged_direct(t):
    (t.root / "project/public.txt").write_text("direct works")
    t.send("Check direct tools\r")
    history = t.chat(call("read", "direct", path="public.txt", offset=None, limit=None))
    assert history[-1] == {"role": "user", "content": "Check direct tools"}, history[-1]
    history = t.chat(answer="Direct check complete")
    assert history[-1] == {"role": "tool", "tool_call_id": "direct", "content": "direct works"}, history[-1]
    t.chat_frame("Direct check complete")
    t.close()


def packaged_smoke(archive):
    if (RUNTIME / "runner.py").exists():
        sys.exit(f"Packaged smoke requires a clean host without {RUNTIME}/runner.py")
    with tempfile.TemporaryDirectory(dir="/tmp") as temp, HTTPServer(("127.0.0.1", 0), LocalRouter) as router:
        root = Path(temp).resolve()
        (root / "project").mkdir()
        (root / "path").mkdir()
        (root / "path/sleep").symlink_to(shutil.which("sleep", path="/bin:/usr/bin"))
        install_package(root, archive.resolve(strict=True))
        t = PackagedTerminal(root)
        try:
            t.start(router)
            t.connect()
            print("Offline llama.cpp on 127.0.0.1, isolated HOME and project, PATH contains only sleep")
            packaged_reads(t)
            packaged_stop(t)
            t.start(router, legacy=True)
            t.connect()
            packaged_direct(t)
            print("--codemode blood without legacy runtime: CodeMode absent, direct read passed")
        except Exception:
            print(ANSI.sub(b"", t.transcript).decode(errors="replace")[-3000:], file=sys.stderr)
            raise
        finally:
            t.cleanup()


def smoke(scenario):
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        (root / "project").mkdir()
        (root / "parent/project").mkdir(parents=True)
        bindir = root / "home" / ".local" / "bin"
        bindir.mkdir(parents=True)
        subprocess.run(["install", "-m", "755", BD, bindir / "bd"], check=True)
        (root / "curl").write_text(CURL)
        (root / "curl").chmod(0o700)
        terminal = Terminal(root)
        try:
            scenario(terminal)
        finally:
            terminal.cleanup()


def update_round(t):
    if os.uname().machine != "x86_64":
        t.start("/mock/project", "update", stdin=subprocess.DEVNULL)
        t.expect("Releases are available only")
        assert t.proc.wait(timeout=4) == 1
        return
    alias = t.root / "home/.local/bin/bd"
    installed = alias.rename(alias.with_name("installed bd"))
    alias.symlink_to(installed.name)
    original = installed.stat().st_ino
    candidate = t.root / "bd"
    candidate.write_text('#!/bin/sh\n[ "$1" = --version ] && echo bd 99.0.0\n')
    archive = t.root / "bd-linux-x86_64.tar.gz"
    (t.root / "CODEMODE-NOTICE").write_text("Test notice\n")
    subprocess.run(["tar", "-czf", archive, "-C", t.root, "bd", "CODEMODE-NOTICE"], check=True)
    (t.root / "curl").write_text("""#!/bin/bash
set -eu
base=https://github.com/narumiruna/bd/releases
[[ $1 == -q && "$*" == *'--proto =https'* && "$*" == *'--proto-redir =https'* ]]
case "${!#}" in
    "$base/latest") printf %s "$base/tag/v99.0.0" ;;
    "$base/download/v99.0.0/bd-linux-x86_64.tar.gz.sha256") /usr/bin/cat /mock/checksum ;;
    "$base/download/v99.0.0/bd-linux-x86_64.tar.gz") /usr/bin/cat /mock/bd-linux-x86_64.tar.gz ;;
    *) exit 1 ;;
esac
""")
    checksum = t.root / "checksum"
    checksum.write_text(f"{'0' * 64}  {archive.name}\n")
    t.start("/mock/project", "update", stdin=subprocess.DEVNULL)
    t.expect("SHA-256 verification failed")
    assert t.proc.wait(timeout=4) == 1 and installed.stat().st_ino == original
    checksum.write_text(f"{hashlib.sha256(archive.read_bytes()).hexdigest()}  {archive.name}\n")
    t.start("/mock/project", "update", stdin=subprocess.DEVNULL)
    t.expect("to 99.0.0.")
    assert t.proc.wait(timeout=4) == 0 and installed.stat().st_ino != original
    assert alias.is_symlink() and alias.read_bytes() == candidate.read_bytes() and os.access(alias, os.X_OK)
    assert not (t.root / "home/.bd").exists()


def default_smoke():
    check_screen()
    for args, code, text in [(["--help"], 0, b"Usage: bd"), (["--bad"], 2, b"Usage: bd"),
                             (["-h"], 0, b"bd update"),
                             (["--version"], 0, b"bd "), (["update", "--help"], 0, b"Usage: bd update"),
                             (["update", "extra"], 2, b"Usage: bd update"),
                             ([], 1, b"bd requires an interactive terminal.")]:
        run_cli = subprocess.run([BD, *args], stdin=subprocess.DEVNULL, capture_output=True)
        assert run_cli.returncode == code and text in (run_cli.stderr if code else run_cli.stdout)
        assert b"\x1b]7501" not in run_cli.stdout + run_cli.stderr
    smoke(update_round)
    smoke(run)
    smoke(comparison_round)
    smoke(repaint_round)
    smoke(table_resize_round)
    for _ in range(3):
        smoke(table_anchor_round)
    smoke(openrouter_round)
    smoke(login_fields_round)
    for desktop in ("busy", "missing", "ready"):
        smoke(lambda t: browser_round(t, desktop))
    smoke(cancelled_provider_round)
    smoke(peer_cancel_login_round)
    smoke(refused_login_round)
    smoke(model_argument_round)
    smoke(llama_router_round)
    smoke(provider_round)
    smoke(imagegen_round)
    for kitty in (False, True):
        smoke(lambda t: image_display_round(t, kitty))
    smoke(media_refresh_round)
    smoke(voice_round)
    smoke(voice_submit_round)
    smoke(model_controls_round)
    smoke(lambda t: recovery_round(t, images=True))
    smoke(lambda t: recovery_round(t, images=False))
    smoke(action_hints_round)
    smoke(resume_projects_round)
    smoke(resume_rename_round)
    smoke(branches_round)
    smoke(agents_round)
    smoke(spawn_round)
    smoke(tool_details_round)
    smoke(gated_batch)
    smoke(lambda t: gated_batch(t, peer=True))
    smoke(lambda t: gated_batch(t, five_bash=True))
    smoke(lambda t: gated_batch(t, peer=True, five_bash=True))
    smoke(lambda t: gated_batch(t, cancel=True))
    smoke(agent_control_round)
    smoke(input_round)
    smoke(shell_round)
    smoke(skills_round)
    smoke(mounted_skills_round)
    smoke(mcp_untrusted)
    smoke(project_trust_round)
    smoke(concurrent_project_trust_round)
    smoke(empty_project_trust_round)
    smoke(default_trust_input)
    smoke(moved_project_reload)
    smoke(mcp_edit_empty_project)
    smoke(mcp_initial_review)
    smoke(script_output_round)
    smoke(script_spill_round)
    smoke(script_schedule_round)
    smoke(script_failure_round)
    smoke(script_cancel_round)
    smoke(script_options_round)
    smoke(script_diagnostics_round)
    smoke(mcp_schedule_round)
    smoke(mcp_draft07)
    smoke(mcp_firecrawl_limits)
    smoke(mcp_script_results)
    smoke(mcp_firecrawl_pending)
    smoke(mcp_firecrawl)
    smoke(script_state_round)
    smoke(mcp_malformed_content)
    smoke(mcp_reconnect_error)
    smoke(mcp_manage)
    smoke(mcp_round)
    print("bd PTY: OSC 7501, login, settings, Codex Imagegen and dictation, debug log, model, streaming, queues, agents, all tools, approvals, skills, session branches, resume and terminal restoration passed")


if __name__ == "__main__":
    if not __debug__:
        sys.exit("bd smoke requires Python assertions")
    if len(sys.argv) == 1:
        default_smoke()
    elif len(sys.argv) == 3 and sys.argv[1] == "--packaged":
        packaged_smoke(Path(sys.argv[2]))
    elif sys.argv[1:] == ["--codemode"]:
        for name in ("venv/bin/python", "runner.py", "compiler.py", "guest.blood.txt", "auto.blood.txt",
                     "yolo.blood.txt", "toolchain/blood"):
            if not (RUNTIME / name).is_file():
                sys.exit(f"Missing CodeMode dependency: {RUNTIME / name}")
        for wat in (False, True):
            for auto in (False, True):
                smoke(lambda t: codemode_workflow(t, auto, wat))
        smoke(codemode_policy)
        smoke(codemode_config_change)
        smoke(lambda t: mcp_round(t, "Blood"))
        smoke(lambda t: mcp_round(t, "WAT"))
    else:
        sys.exit("usage: bd-smoke.py [--codemode | --packaged ARCHIVE]")
