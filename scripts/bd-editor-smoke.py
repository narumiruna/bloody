"""Run Ctrl+G against a foreground editor on a real, isolated Linux PTY."""

from pathlib import Path
import runpy
import termios


smoke = runpy.run_path(str(Path(__file__).with_name("bd-smoke.py")))
EDIT = b"\x07"
UNDO = b"\x1bz"
PASTE = "\n".join(f"line {n} 記" for n in range(11))
EDITOR = """#!/usr/bin/python3
import os, signal, stat, sys, termios
from pathlib import Path
assert signal.getsignal(signal.SIGINT) != signal.SIG_IGN
parent = int(Path('/mock/pid').read_text())
assert parent == os.getppid()
os.kill(parent, signal.SIGINT)
assert os.tcgetpgrp(0) == os.getpgrp()
assert all(os.isatty(fd) for fd in range(3))
assert termios.tcgetattr(0)[3] & termios.ICANON
assert sys.argv[1:-1] == ['--wait', '$HOME', ';']
p = Path(sys.argv[-1])
assert stat.S_IMODE(p.lstat().st_mode) == 0o600
assert stat.S_IMODE(p.parent.lstat().st_mode) == 0o700
Path('/mock/received').write_bytes(p.read_bytes())
print('editor ready', flush=True)
mode = input()
if mode == 'return':
    os.kill(parent, signal.SIGINT)
    sys.exit(1)
if mode == 'cancel':
    p.write_text('discard this')
    flags = termios.tcgetattr(0)
    flags[6][termios.VEOF] = b'x'
    termios.tcsetattr(0, termios.TCSANOW, flags)
    sys.exit(1)
if mode == 'replace':
    p.rename(p.with_suffix('.bak'))
    p.touch(mode=0o600)
    p.write_text('replacement')
elif mode == 'symlink':
    p.unlink()
    p.symlink_to('/mock/received')
elif mode == 'permissions':
    p.chmod(0o644)
elif mode == 'invalid':
    p.write_bytes(b'\\xff')
elif mode == 'empty':
    p.write_bytes(b'')
else:
    assert mode == 'save'
    p.write_text('!!touch /mock/unwanted\\r\\ndone')
"""


def start(t, **env):
    # The smoke harness clears the environment. Supply only our editor settings
    # inside the sandbox and give bd a controlling tty, not just three tty fds.
    program = t.root / "home/.local/bin/bd"
    program.rename(program.with_name("real-bd"))
    program.write_text(f"""#!/usr/bin/python3
import fcntl, os, signal, termios
# A background test runner can leave SIGINT ignored across exec.
signal.signal(signal.SIGINT, signal.SIG_DFL)
os.setsid()
fcntl.ioctl(0, termios.TIOCSCTTY, 0)
with open('/mock/pid', 'w') as f:
    f.write(str(os.getpid()))
os.environ.update({env!r})
os.execvp('real-bd', ['bd'])
""")
    program.chmod(0o700)
    editor = t.root / "editor"
    editor.write_text(EDITOR)
    editor.chmod(0o700)
    t.start()
    t.chat_frame("/login to sign in")


def check_restored(t):
    pid = (t.root / "pid").read_text()
    status = dict(line.split(":", 1) for line in Path(f"/proc/{pid}/status").read_text().splitlines())
    assert not (int(status["SigIgn"], 16) | int(status["SigCgt"], 16)) & 2, "SIGINT not restored"
    assert not list(Path(f"/proc/{pid}/root/tmp").iterdir()), "editor files left behind"
    assert not termios.tcgetattr(t.slave)[3] & termios.ICANON
    assert not (t.root / "request").exists()
    assert not (t.root / "unwanted").exists()


def edit(t, mode, *expected):
    original = termios.tcgetattr(t.slave)
    t.send(EDIT)
    t.expect("\x1b[?1049l", raw=True)
    t.expect("editor ready")
    assert termios.tcgetattr(t.slave) == t.before
    assert (t.root / "received").read_text() == PASTE
    if mode == "save":
        termios.tcsetwinsize(t.slave, (12, 42))
    t.send(b"\x03" if mode == "interrupt" else mode + "\r")
    t.expect("\x1b[?1049h", raw=True)
    t.chat_frame(*expected)
    assert termios.tcgetattr(t.slave) == original
    check_restored(t)


def editor_round(t):
    start(t, VISUAL="/mock/editor  --wait\t$HOME ;", EDITOR="/mock/missing")
    t.send("/login\r")
    t.expect("→ Sign in with an account")
    t.send(smoke["DOWN"] + smoke["ENTER"])
    t.expect("API key (hidden)")
    t.send(b"sk-partial\x11\x1b[113;5u\x1b[27;5;113~private-field")
    t.chat_frame("••••••")
    t.send(EDIT)
    t.chat_frame("••••••", "External editor unavailable")
    assert not (t.root / "received").exists() and b"private-field" not in t.transcript
    t.send(smoke["ESC"])
    t.chat_frame("Ask bd to work")
    smoke["login_with_debug"](t)
    t.send("Check busy\r")
    t.request()
    t.send("retain me")
    t.chat_frame("retain me")
    t.send(EDIT)
    t.chat_frame("retain me", "Run when idle")
    assert not (t.root / "received").exists()
    t.send(EDIT + b" after refusal")
    t.chat_frame("retain me after refusal")
    t.respond(smoke["result"](smoke["message"]("Ready for edits")))
    t.chat_frame("Ready for edits", "retain me after refusal")
    t.send(b"\x03")
    t.chat_frame("Ask bd to work")
    t.send("\x1b[200~" + PASTE + "\x1b[201~")
    t.chat_frame("[paste 11 lines]")
    cancelled = ("cancel", "interrupt", "return")
    for mode in (*cancelled, "replace", "symlink", "permissions", "invalid"):
        notice = "Edit cancelled" if mode in cancelled else "Invalid or replaced draft"
        edit(t, mode, "[paste 11 lines]", notice)
    edit(t, "empty", "Ask bd to work")
    t.send(UNDO)
    t.chat_frame("[paste 11 lines]")
    edit(t, "save", "!!touch /mock/unwanted", "done")
    # At 42x12 the plain input row ends at column 7 (prompt + 'done').
    assert b"\x1b[12;1H" in t.frame_raw and t.frame_raw.endswith(b"\x1b[7G")
    t.send(UNDO)
    t.chat_frame("[paste 11 lines]")
    t.send(b"\x03")
    t.chat_frame("Ask bd to work")
    t.close()


def check_completion(t, *, handoff):
    smoke["login_with_debug"](t)
    (t.root / "project/guide.md").write_text("private file")
    t.send("review @gui")
    t.chat_frame("guide.md", "Enter inserts")
    if handoff:
        t.send(EDIT)
        t.chat_frame("Cannot run editor", "guide.md")
        t.send(smoke["ENTER"])
    else:
        t.send(EDIT + smoke["ENTER"])
    t.chat_frame("review guide.md")
    check_restored(t)
    t.send(smoke["CLEAR"])
    t.chat_frame("Ask bd to work")


def failed_launch(t):
    start(t, EDITOR="/mock/missing")
    t.send(EDIT + b"\x1b[200~keep ")
    t.chat_frame("Finish input before opening the editor")
    t.send(b"this\r/new\rstill here\x1b[201~")
    t.chat_frame("keep this", "/new", "still here")
    check_restored(t)
    t.send(smoke["CLEAR"])
    t.chat_frame("Ask bd to work")
    t.send("unchanged")
    t.chat_frame("unchanged")
    t.send(EDIT)
    t.chat_frame("unchanged", "Cannot run editor")
    check_restored(t)
    t.send(b"\x03")
    t.chat_frame("Ask bd to work")
    check_completion(t, handoff=True)
    t.close()


def unset_editor(t):
    start(t)
    t.send(EDIT)
    t.chat_frame("Set VISUAL or EDITOR")
    t.send(EDIT + b"typed after refusal")
    t.chat_frame("typed after refusal")
    check_restored(t)
    t.send(smoke["CLEAR"])
    t.chat_frame("Ask bd to work")
    check_completion(t, handoff=False)
    t.close()


if __name__ == "__main__":
    for scenario in (unset_editor, failed_launch, editor_round):
        smoke["smoke"](scenario)
    print("bd external editor: foreground tty, draft, undo, resize, failures and cleanup passed")
