import json
import os
import runpy
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import termios
import time
from contextlib import contextmanager
from http.server import HTTPServer
from pathlib import Path
from uuid import UUID


BIN = Path(__file__).resolve().parents[1] / 'bin'
BD = BIN / 'bd'
FIXTURE = BIN / 'bd-daemon-fixture'
smoke = runpy.run_path(str(Path(__file__).with_name('bd-smoke.py')))
Terminal = smoke['Terminal']
daemon = runpy.run_path(str(Path(__file__).with_name('test-bd-daemon.py')))
TIMEOUT = 12


def options(home, cwd=None):
    return dict(cwd=cwd or home, env={'HOME': str(home), 'TERM': 'xterm-256color'})


def configure_model(root):
    root.mkdir(mode=0o700)
    settings = root / 'settings.json'
    settings.touch(mode=0o600)
    settings.write_text('{"provider":"openai","model":"gpt-5.4-mini"}')


@contextmanager
def terminal(home, *args, binary=BD, cwd=None):
    tty = Terminal(home)
    try:
        tty.proc = subprocess.Popen([binary, *args], **options(home, cwd), stdin=tty.slave, stdout=tty.slave,
                                    stderr=tty.slave, start_new_session=True)
        yield tty
    finally:
        tty.cleanup()


class Fixture:
    def __init__(self, home):
        self.home = home
        self.options = options(home)
        self.root = home / '.bd'
        self.socket = self.root / 'daemon.sock'
        self.note = home / 'note'
        self.note.write_bytes(b'old')
        (home / 'fixture').write_bytes(b'offline')
        configure_model(self.root)

    def check_alive(self):
        assert self.server.poll() is None, f'fixture server exited: {self.server.returncode}'

    @contextmanager
    def serve(self, crash=False):
        mode = 'serve-managed' if crash else 'serve'
        with subprocess.Popen([FIXTURE, mode], **self.options, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, bufsize=0, start_new_session=True) as self.server:
            try:
                self.loaded()
                yield
                if crash:
                    assert self.server.poll() == -signal.SIGKILL and self.socket.is_socket()
                    return
                self.check_alive()
                result = subprocess.run([BD, 'daemon', 'stop'], **self.options,
                                        stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT)
                assert result.returncode == 0 and b'daemon stopped' in result.stdout, result
                extra, _ = self.server.communicate(timeout=TIMEOUT)
                assert self.server.returncode == 0, self.server.returncode
                assert extra == b'', f'unexpected model calls: {extra!r}'
                assert not os.path.lexists(self.socket)
                guards = list((self.root / 'recovery').glob('*.json'))
                assert not guards, guards
            finally:
                if self.server.poll() is None:
                    self.server.kill()

    def loaded(self, *expected):
        deadline = time.monotonic() + TIMEOUT
        result = None
        while time.monotonic() < deadline:
            self.check_alive()
            if self.socket.is_socket():
                result = subprocess.run([FIXTURE, 'ls'], **self.options, stdin=subprocess.DEVNULL,
                                        capture_output=True, text=True, timeout=deadline - time.monotonic())
                if result.returncode == 0 and result.stdout.splitlines() == list(expected):
                    return
            try:
                self.server.wait(timeout=0.03)
            except subprocess.TimeoutExpired:
                pass
        raise AssertionError(f'expected loaded sessions {expected}, got {result}')

    def turns(self, expected):
        deadline = time.monotonic() + TIMEOUT
        data = b''
        while data != expected:
            self.check_alive()
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([self.server.stdout], [], [], remaining)[0]:
                raise AssertionError(f'expected {expected!r}, got {data!r}')
            part = os.read(self.server.stdout.fileno(), 4096)
            data += part
            assert part and expected.startswith(data), (expected, data)

    def client(self, session=None, prompt=None, binary=FIXTURE):
        self.check_alive()
        assert self.socket.is_socket()
        args = ['--no-mcp', '-na']
        if session:
            args.extend(['-r', session])
        if prompt:
            args.extend(['-p', prompt])
        return terminal(self.home, *args, binary=binary)


def header(tty, role, session=None, activity='idle', size='110x24', name='root', details=()):
    status = f'{name} · {role} · {activity}'
    if activity == 'waiting':
        tty.chat_frame('Review request', status, timeout=TIMEOUT)
        return session
    prompt = 'Ask bd to work' if activity == 'idle' else 'Steer the current task'
    frame = tty.chat_frame('◆ bd', prompt, '╭─', '╰─', timeout=TIMEOUT)
    assert 'Size: ' not in frame, frame
    rows, cols = tty.screen.size
    assert f'{cols}x{rows}' == size
    cursor = tty.screen.cursor
    assert cursor and prompt in tty.screen.display[cursor[1] - 1], frame
    tty.send('/session')
    tty.chat_frame('❯ /session', timeout=TIMEOUT)
    tty.send('\r')
    frame = tty.chat_frame('◆ bd', 'bd session', 'Session: ', prompt, status, *details,
                           cursor=cursor, timeout=TIMEOUT)
    report = frame.rpartition('bd session')[2].partition('╭─')[0]
    assert 'Session: ' in report and status in report and all(item in report for item in details), frame
    current = report.split('Session: ', 1)[1].split()[0]
    if session is None:
        parsed = UUID(current)
        assert str(parsed) == current and parsed.version == 7, frame
    else:
        assert current == session, frame
    assert not termios.tcgetattr(tty.slave)[3] & termios.ICANON
    return current


def leave(tty, keys):
    assert tty.proc.poll() is None
    tty.send(keys)
    tty.expect('\x1b[?1049l', raw=True, timeout=TIMEOUT)
    code = tty.proc.wait(timeout=TIMEOUT)
    assert code == 0, (code, tty.transcript[-1000:])
    assert termios.tcgetattr(tty.slave) == tty.before


def embedded(tty):
    frame = tty.chat_frame('What should we work on?', '/login to sign in', timeout=TIMEOUT)
    assert 'Session: ' not in frame and 'Shared daemon' not in frame, frame
    assert not termios.tcgetattr(tty.slave)[3] & termios.ICANON


def check_no_daemon(home):
    root = home / '.bd'
    path = root / 'daemon.sock'
    assert not root.exists()
    for args, status in ((['--help'], 0), (['--version'], 0), (['--no-daemon', '--no-daemon'], 2), ([], 1)):
        cmd = subprocess.run([BD, *args], **options(home), stdin=subprocess.DEVNULL, capture_output=True, timeout=TIMEOUT)
        assert cmd.returncode == status and not root.exists(), cmd
        if args == ['--help']:
            assert b'--no-daemon' in cmd.stdout
    try:
        with terminal(home, '--no-daemon') as tty:
            embedded(tty)
            assert not os.path.lexists(path) and not (root / 'daemon.lock').exists()
            leave(tty, b'\x04')
        assert not os.path.lexists(path) and not (root / 'daemon.lock').exists()
    finally:
        if path.is_socket():
            daemon['command'](home, 'stop')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(path))
        path.chmod(0o600)
        listener.listen()
        with terminal(home, '--no-daemon') as tty:
            embedded(tty)
            leave(tty, b'\x04')
        assert not select.select([listener], [], [], 0)[0], 'standalone terminal contacted the daemon socket'
        assert not (root / 'daemon.lock').exists()


def automatic_start(home):
    root = home / '.bd'
    path = root / 'daemon.sock'
    configure_model(root)
    loaded = daemon['check_loaded']
    try:
        with terminal(home, '--no-daemon') as independent:
            embedded(independent)
            assert not path.exists()
            with terminal(home) as first, terminal(home) as second:
                session = header(first, 'controller')
                other = header(second, 'controller')
                assert session != other
                instance = loaded(path, {session: 1, other: 1})
                assert instance in daemon['command'](home, 'status')
                leave(independent, b'\x04')
                with terminal(home, '--no-daemon') as standalone:
                    embedded(standalone)
                    assert loaded(path, {session: 1, other: 1}) == instance
                    leave(standalone, b'\x04')
                assert not list((root / 'sessions').glob('*.jsonl'))
                leave(second, b'\x04')
                with terminal(home, '-r', session) as observer:
                    header(observer, 'observer', session)
                    assert loaded(path, {session: 2, other: 0}) == instance
                    leave(first, b'/detach\r')
                    observer.chat_frame('No controller', timeout=TIMEOUT)
                    observer.send('/control claim\r')
                    header(observer, 'controller', session)
                    leave(observer, b'/detach\r')
        assert loaded(path, {session: 0, other: 0}) == instance
        with terminal(home, '-r', session) as resumed:
            header(resumed, 'controller', session)
            assert loaded(path, {session: 1, other: 0}) == instance
            leave(resumed, b'\x04')
        assert loaded(path, {session: 0, other: 0}) == instance
    finally:
        stopped = daemon['command'](home, 'stop')
    assert 'daemon stopped' in stopped and not os.path.lexists(path), stopped
    assert not list((root / 'recovery').glob('*.json'))
    daemon['unlocked'](root / 'daemon.lock')
    daemon['unlocked'](root / 'execution.lock')
    assert 'not running' in daemon['command'](home, 'status', 1)


def shared_ui(home):
    root = home / '.bd'
    configure_model(root)
    auth = root / 'auth.json'
    auth.touch(mode=0o600)
    auth.write_text('{"openai":{"type":"api_key","key":"sk-FAKE"}}')
    bindings = root / 'keybindings.json'
    bindings.touch(mode=0o600)
    bindings.write_text('{"select_model":"Ctrl+R"}')
    try:
        with terminal(home) as tty:
            termios.tcsetwinsize(tty.slave, (48, 91))
            frame = tty.chat_frame('◆ bd', 'What should we work on?', 'Bash (YOLO)', '╭─', '╰─',
                                   'openai · gpt-5.4-mini', 'Ctrl+D exit', cursor=(5, 46), timeout=TIMEOUT)
            assert 'controller' not in frame and 'Session: ' not in frame and 'Size: ' not in frame
            assert tty.screen.styled('◆ bd', '38;2;255;66;88')
            tty.send('/')
            tty.chat_frame('→ /model', '/settings', '/thinking', 'Tab complete')
            tty.send(b'\x03')
            tty.chat_frame('Ask bd to work')
            tty.send(b'\x12')
            tty.chat_frame('Type to filter', 'gpt-5.4-mini', 'Esc')
            tty.send('gpt-5.4-nano\r')
            tty.chat_frame('openai · gpt-5.4-nano', 'Ask bd to work')
            tty.send('/thinking\r')
            tty.chat_frame('Thinking level', 'Type to filter')
            tty.send('high\r')
            tty.chat_frame('Thinking: high', 'Ask bd to work')
            tty.send(b'\x1b[Znext draft')
            frame = tty.chat_frame('next draft', 'Thinking:')
            assert 'Thinking: high' not in frame
            tty.send(b'\x03/settings\r')
            tty.chat_frame('Auto compact', '60%', 'Approval')
            tty.send('compact\r')
            tty.chat_frame('Auto compact', '→ 60%')
            tty.send(b'\x1b[B\r')
            header(tty, 'controller', size='91x48', details=('threshold 61%',))
            tty.send('/agent new Bob\r')
            tty.chat_frame('○ root  ○ Bob', 'Ask bd to work')
            tty.send(b'Bob draft\x1b1')
            tty.chat_frame('Review drafts in Bob', 'Ask bd to work')
            tty.send(b'\x1b2')
            tty.chat_frame('Bob draft', cursor=(14, 46))
            tty.send(b'\x1b1root draft')
            tty.chat_frame('root draft', cursor=(15, 46))
            tty.send(b'\x1b[<0;13;2M')
            tty.chat_frame('Bob draft', cursor=(14, 46))
            tty.send(b'\x15/agent close\r')
            tty.chat_frame('root draft', cursor=(15, 46))
            tty.send(b'\x15')
            tty.chat_frame('Ask bd to work')
            termios.tcsetwinsize(tty.slave, (12, 42))
            tty.send('/help\r')
            tty.chat_frame('bd help', '↑↓ scroll', 'Esc back', cursor=None)
            tty.send(b'\x1b')
            tty.chat_frame('Ask bd to work', cursor=(3, 11))
            leave(tty, b'\x04')
        bindings.write_text('{"unknown":"Ctrl+R"}')
        with terminal(home) as tty:
            tty.expect('Invalid ~/.bd/keybindings.json', raw=True, timeout=TIMEOUT)
            assert tty.proc.wait(timeout=TIMEOUT) == 1
    finally:
        daemon['command'](home, 'stop')


def upgrade_sessions(home):
    root = home / '.bd'
    configure_model(root)
    (root / 'settings.json').write_text('{"provider":"openai","model":"retired-model"}')
    auth = root / 'auth.json'
    auth.touch(mode=0o600)
    auth.write_text('{"openai":{"type":"api_key","key":"sk-FAKE"}}')
    session = 'q3J9Xk_2mN8vL0aBcD-eFg'
    journal = root / 'sessions' / (session + '.jsonl')
    journal.parent.mkdir(mode=0o700)
    journal.touch(mode=0o600)
    original = b'{"type":"message","role":"developer","content":"old","images":[]}\n' \
        b'{"type":"message","role":"user","content":"legacy question","images":[]}\n'
    journal.write_bytes(original)
    try:
        with terminal(home, '-p', 'not sent') as rejected:
            rejected.expect('Not sent.', raw=True, timeout=TIMEOUT)
            assert rejected.proc.wait(timeout=TIMEOUT) == 1
        with terminal(home) as setup:
            setup.chat_frame('Startup model unavailable', timeout=TIMEOUT)
            setup.send('/model openai still-retired\r')
            setup.chat_frame('Model unavailable.', timeout=TIMEOUT)
            setup.send('/model openai gpt-5.4-mini\r')
            empty = header(setup, 'controller')
            leave(setup, b'\x04')
        daemon['command'](home, 'stop')
        with terminal(home, '-r', session, '-p', 'not sent') as rejected:
            rejected.expect('Resume without -p', raw=True, timeout=TIMEOUT)
            assert rejected.proc.wait(timeout=TIMEOUT) == 1
        with terminal(home, '-r', session) as cancelled:
            termios.tcsetwinsize(cancelled.slave, (8, 58))
            cancelled.chat_frame('No saved project. bd can edit files outside this folder.', str(home), timeout=TIMEOUT)
            cancelled.send(b'\x1b')
            assert cancelled.proc.wait(timeout=TIMEOUT) == 1
        for flag, target in (('-r', empty), ('--fork', session), ('-r', session)):
            with terminal(home, flag, target) as client:
                client.chat_frame('No saved project.', str(home), timeout=TIMEOUT)
                client.send('yes\r')
                if target == session:
                    client.chat_frame('legacy question', timeout=TIMEOUT)
                opened = header(client, 'controller', target if flag == '-r' else None)
                assert (opened == target) == (flag == '-r')
                leave(client, b'\x04')
        assert journal.read_bytes() == original
    finally:
        daemon['command'](home, 'stop')


PROMPT = 'visible-original-prompt'
REPLY = 'visible-original-reply'
COMMANDS = ('/agent', '/session', '/login', '/logout', '/trust', '/mcp', '/tool', '/scoped-models', '/llama', '/compact')


def wait_request(router, tty):
    deadline = time.monotonic() + TIMEOUT
    while not select.select([router], [], [], 0)[0]:
        assert tty.proc.poll() is None and time.monotonic() < deadline, tty.screen.text
        tty.read(0.04)


def router_reply(router, path, payload, tty=None):
    if tty:
        wait_request(router, tty)
    router.mime = 'application/json' if isinstance(payload, dict) else 'text/event-stream'
    router.reply = (json.dumps(payload) if isinstance(payload, dict) else payload).encode()
    assert select.select([router], [], [], TIMEOUT)[0], path
    router.handle_request()
    url, headers, body = router.received
    assert url == path and 'Authorization' not in headers, url
    return body


def chat_reply(tty, router, content=None, *, calls=()):
    if calls:
        tools = [{'index': i, 'type': 'function', 'id': name, 'function': {'name': name, 'arguments': json.dumps(args)}}
                 for i, (name, args) in enumerate(calls)]
        choice = {'delta': {'tool_calls': tools}, 'finish_reason': 'tool_calls'}
    else:
        choice = {'delta': {'content': content}, 'finish_reason': 'stop'}
    event = {'choices': [choice],
             'usage': {'prompt_tokens': 72, 'completion_tokens': 9, 'total_tokens': 81}}
    body = router_reply(router, '/v1/chat/completions', 'data: ' + json.dumps(event) + '\n\ndata: [DONE]\n\n', tty)
    return json.loads(body)


def ready(tty, *expected):
    return tty.chat_frame(PROMPT, REPLY, 'Ask bd to work', 'Ctrl+D exit', *expected, cursor=(5, 22), timeout=TIMEOUT)


def next_input(tty):
    tty.send('x')
    tty.chat_frame('❯ x', cursor=(6, 22))
    tty.send(b'\x03\x1b[A')
    tty.chat_frame('❯ ' + PROMPT, cursor=(5 + len(PROMPT), 22))
    tty.send(b'\x03')
    ready(tty)


@contextmanager
def command_home(shared, *, mcp=False, scope=False):
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-cmd-') as tmp, \
            HTTPServer(('127.0.0.1', 0), smoke['LocalRouter']) as router:
        home = Path(tmp).resolve()
        root = home / '.bd'
        root.mkdir(mode=0o700)
        auth = {'llama.cpp': {'type': 'api_key', 'key': f'llama.cpp:http://127.0.0.1:{router.server_port}|'}}
        if scope:
            auth['openai'] = {'type': 'api_key', 'key': 'sk-FAKE'}
        files = {'auth': auth, 'settings': {'provider': 'llama.cpp', 'model': 'test-chat', 'compaction_threshold': 0}}
        if mcp:
            fixture = Path(__file__).resolve().with_name('bd-mcp-fixture.py')
            args = ['run', '--no-project', '--offline', '--no-python-downloads', '--python', sys.executable,
                    str(fixture), 'docs', str(home / 'calls.log')]
            files['mcp'] = {'mcpServers': {'docs': {'command': shutil.which('uv'), 'args': args, 'exposure': 'direct'}}}
        for name, data in files.items():
            path = root / (name + '.json')
            path.touch(mode=0o600)
            path.write_text(json.dumps(data))
        sessions = root / ('sessions' if shared else 'standalone/sessions')
        flags = [] if shared else ['--no-daemon']
        try:
            yield home, router, flags, sessions
        finally:
            if (root / 'daemon.sock').is_socket():
                daemon['command'](home, 'stop')
        assert not select.select([router], [], [], 0)[0], 'unexpected router request'


@contextmanager
def command_chat(shared, *, mcp=False, scope=False, writes=False):
    with command_home(shared, mcp=mcp, scope=scope) as (home, router, flags, sessions):
        with terminal(home, *flags, '-p', PROMPT) as tty:
            request = chat_reply(tty, router, REPLY)
            assert request['messages'][-1] == {'role': 'user', 'content': PROMPT}
            ready(tty, 'llama.cpp · test-chat')
            journal, = sessions.glob('*.jsonl')
            original = journal.read_bytes()
            assert json.loads(original.splitlines()[-1])['content'] == REPLY
            yield tty, router, journal
            leave(tty, b'/exit\r')
        if not writes:
            assert {p: p.read_bytes() for p in sessions.glob('*.jsonl')} == {journal: original}


def command_help(tty, shared):
    names = list(COMMANDS) + ['/model', '/settings', '/thinking', '/reload', '/resume', '/new',
                              '/help', '/tree', '/fork', '/exit']
    if shared:
        names.extend(['/control', '/recover', '/detach', '/draft'])
    termios.tcsetwinsize(tty.slave, (80, 110))
    tty.send('/help\r')
    frame = tty.chat_frame('bd help', 'Esc back', *names, cursor=None)
    assert PROMPT not in frame and REPLY not in frame
    tty.send(b'\x1b')
    tty.chat_frame(PROMPT, REPLY, 'Ask bd to work')
    termios.tcsetwinsize(tty.slave, (24, 110))
    ready(tty)
    for name in names:
        tty.send(name)
        tty.chat_frame('→ ' + name, 'Tab complete', 'Enter runs')
        tty.send(b'\x03')
    ready(tty)
    if shared:
        tty.send('/recover\r')
        ready(tty, 'Storage is healthy.')


def agent_commands(tty):
    solo = '#1 root · writer · idle · you'
    for command in ('/agent', '/agent list'):
        tty.send(command)
        tty.chat_frame('❯ ' + command)
        tty.send('\r')
        assert ready(tty, solo, '/agent new [name]').count(solo) == 1
        next_input(tty)
    tty.send('/agent new Bob\r')
    tty.chat_frame('○ Bob', 'Ask bd to work')
    tty.send('/agent\r')
    collapsed = '▸ /agent commands · Ctrl+O'
    expanded = '▾ /agent commands'
    frame = tty.chat_frame('#1 root · writer · idle', '#2 Bob · writer · idle · you', collapsed, cursor=(5, 22))
    assert REPLY not in frame and '/agent stop' not in frame
    tty.send(b'\x0f')
    tty.chat_frame(expanded, '/agent stop <name>', '/agent use <name>')
    tty.send(b'\x0f')
    tty.chat_frame(collapsed)
    row = next(i for i, line in enumerate(tty.screen.display, 1) if collapsed in line)
    tty.send(f'\x1b[<0;8;{row}M')
    tty.chat_frame(expanded, '/agent stop <name>')
    tty.send('/agent switch root\r')
    assert '#2 Bob' not in ready(tty, solo)
    tty.send('/agent list\r')
    frame = ready(tty, collapsed, '#2 Bob · writer · idle')
    assert frame.count(solo) == 2 and '#2 Bob · writer · idle · you' not in frame


def account_selectors(tty):
    auth = tty.root / '.bd/auth.json'
    original = auth.read_bytes()
    for command, title, option in (('/login', 'Select authentication method:', 'Sign in with an API key'),
                                   ('/logout', 'Sign out · remove local login', 'llama.cpp · llama.cpp')):
        tty.send(command + '\r')
        for rows, cols in ((24, 110), (8, 80), (12, 42), (24, 110)):
            termios.tcsetwinsize(tty.slave, (rows, cols))
            frame = tty.chat_frame(title, option, 'Esc cancel')
            if command == '/login':
                assert tty.screen.cursor is None
            else:
                line = next(i for i, text in enumerate(tty.screen.display, 1) if '❯ Type to filter' in text)
                assert tty.screen.cursor == (3, line)
            if cols == 110:
                assert frame.index(PROMPT) < frame.index(REPLY) < frame.index(title)
        tty.send(b'\x1b')
        ready(tty)
        next_input(tty)
        assert auth.read_bytes() == original


def private_login(tty, observer=None):
    auth = tty.root / '.bd/auth.json'
    original = auth.read_bytes()
    tty.send('/login openai\r')
    tty.chat_frame(PROMPT, REPLY, 'Enter your API key', 'API key (hidden)', 'Esc back')
    tty.send(b'\x1b[20')
    tty.read(0.06)
    tty.send(b'0~sk-private-field\x1b[201~')
    tty.chat_frame('••••••', 'API key (hidden)')
    if observer:
        tty.send(b'\x1b\x1b[20')
        ready(tty)
        tty.send(b'0~sk-private-tail\x1b[201~\r')
    else:
        tty.send(b'\x1b')
    ready(tty)
    next_input(tty)
    assert auth.read_bytes() == original and b'sk-private' not in tty.transcript
    if observer:
        tty.send('/login openai\r')
        tty.chat_frame(REPLY, 'API key (hidden)')
        tty.send(b'sk-private-saved\r\x1b[20')
        ready(tty)
        tty.send(b'0~sk-private-tail\x1b[201~\r')
        next_input(tty)
        assert json.loads(auth.read_text())['openai']['key'] == 'sk-private-saved'
        tty.send('/logout\r')
        tty.chat_frame(REPLY, 'Sign out', '→ OpenAI · openai')
        tty.send('\r')
        ready(tty)
        assert json.loads(auth.read_text()) == json.loads(original)
        tty.send('/draft\r')
        ready(tty, 'No drafts to retrieve.')
        observer.send('/control\r')
        observer.chat_frame('Another client controls this tree.')
        assert b'sk-private' not in tty.transcript and b'sk-private' not in observer.transcript


def project_review(tty):
    tty.send('/trust\r')
    for size in ((24, 110), (8, 80), (12, 42), (24, 110)):
        termios.tcsetwinsize(tty.slave, size)
        extra = ('Trust parent folder', 'Do not trust') if size == (24, 110) else ('Next page',)
        tty.chat_frame('Project trust', str(tty.root), 'Saved decision: none', '→ Cancel', 'Esc cancel',
                       *extra, cursor=None)
    tty.send(b'\x1b')
    ready(tty)
    next_input(tty)
    assert not (tty.root / '.bd/project-trust.json').exists()


def mcp_read_only(tty, title):
    tty.send('/mcp\r')
    tty.chat_frame('MCP servers · ' + title, 'docs  ·  connected')
    tty.send('\r')
    frame = tty.chat_frame('Registered tools', title)
    assert all(action not in frame for action in ('Change default exposure', 'Disable server', 'Reconnect'))
    tty.send(b'\x1b')
    tty.chat_frame('MCP servers')
    tty.send(b'\x1b')


def mcp_commands(tty, observer_session=None):
    path = tty.root / '.bd/mcp.json'
    saved = path.read_bytes()
    calls = tty.root / 'calls.log'
    original = calls.read_bytes()
    assert sum(json.loads(line)['event'] == 'start' for line in original.splitlines()) == 1
    if observer_session:
        with terminal(tty.root, '-r', observer_session) as observer:
            observer.chat_frame(REPLY, 'Read only')
            mcp_read_only(observer, 'Read-only')
            observer.chat_frame(REPLY, 'Read only')
            observer.send('/tool\r')
            observer.chat_frame('Read only', 'Session Tools', 'MCP · docs (4)')
            leave(observer, b'\x04')
        assert 'Session Tools' not in ready(tty)
    tty.send('/mcp\r')
    tty.chat_frame(PROMPT, REPLY, 'MCP servers', 'docs  ·  connected  ·  user  ·  4 tools  ·  direct',
                   'Esc cancel', cursor=None)
    tty.send('\r')
    tty.chat_frame('→ Registered tools', 'Change default exposure', 'Disable server', 'Reconnect all enabled servers')
    tty.send('\r')
    tty.chat_frame('Effective exposure', 'mcp__docs__get_index', 'mcp__docs__search', 'Esc back')
    tty.send(b'\x1b')
    tty.chat_frame('→ Registered tools')
    tty.send(b'\x1b[B\r')
    tty.chat_frame('Default exposure', '→ direct', 'Esc cancel')
    for title in ('Registered tools', 'MCP servers', 'Ask bd to work'):
        tty.send(b'\x1b')
        tty.chat_frame(title)
    ready(tty)
    next_input(tty)
    tty.send('/too\t')
    tty.chat_frame('❯ /tool', 'Enter runs')
    tty.send('\r')
    report = ('Session Tools', 'Active branch · 0 calls · 0 tools used', 'None yet', 'Available now',
              'Built-in', 'read', 'edit', 'bash', 'MCP · docs (4)', 'get_index', 'search')
    ready(tty, *report)
    for size in ((8, 80), (12, 42)):
        termios.tcsetwinsize(tty.slave, size)
        tty.chat_frame('MCP · docs (4)', 'get_index', 'Ask bd to work', cursor=(3, size[0] - 1))
    termios.tcsetwinsize(tty.slave, (24, 110))
    assert ready(tty, *report).count('Session Tools') == 1
    next_input(tty)
    assert path.read_bytes() == saved and calls.read_bytes() == original


def model_commands(tty, router):
    def catalog(status, path='/models'):
        models = [{'id': 'alternate', 'status': {'value': status}}, {'id': 'test-chat', 'status': {'value': 'loaded'}}]
        router_reply(router, path, {'data': models}, tty)
        router_reply(router, '/props', {}, tty)

    tty.send('/llam\t')
    tty.chat_frame('❯ /llama', 'Enter runs')
    tty.send('\r')
    catalog('loaded')
    tty.chat_frame(PROMPT, REPLY, '→ Refresh status', 'loaded · test-chat', 'Esc cancel', cursor=None)
    tty.send('\r')
    catalog('loaded', '/models?reload=1')
    tty.chat_frame('→ Refresh status', 'loaded · alternate')
    tty.send(b'\x1b[B\x1b[B\r')
    tty.chat_frame('Confirm llama.cpp action', '"alternate"', '→ Back', 'Unload', cursor=None)
    assert not select.select([router], [], [], 0)[0]
    tty.send(b'\x1b[B\r')
    catalog('loaded')
    assert json.loads(router_reply(router, '/models/unload', {'success': True}, tty)) == {'model': 'alternate'}
    catalog('unloaded')
    tty.chat_frame('Refresh status', 'unloaded · alternate', 'loaded · test-chat')
    tty.send(b'\x1b')
    ready(tty, 'llama.cpp · test-chat')
    next_input(tty)
    settings = tty.root / '.bd/settings.json'
    before = settings.read_bytes()
    mini, nano = 'openai/gpt-5.4-mini', 'openai/gpt-5.4-nano'
    tty.send('/scop\t')
    tty.chat_frame('❯ /scoped-models', 'Enter runs')
    tty.send('\r')
    tty.chat_frame(PROMPT, REPLY, 'Scoped models', 'Type to filter', 'Ctrl+S save', 'Esc cancel')
    tty.send(b'\x18openai/gpt-5.4-\x1b[H')
    tty.chat_frame('→ [ ] ' + mini, '[ ] ' + nano)
    tty.send(b'\r\x1b[B\r')
    tty.chat_frame('[x] ' + mini, '→ [x] ' + nano)
    tty.send(b'\x1b[1;3A')
    tty.chat_frame('→ [x] ' + nano, '1/')
    tty.send(b'\x1b')
    ready(tty, 'llama.cpp · test-chat')
    assert settings.read_bytes() == before
    tty.send('/scoped-models\r')
    frame = tty.chat_frame('Scoped models', '[x] ' + nano, '[x] ' + mini)
    assert frame.index(nano) < frame.index(mini)
    tty.send(b'\x13')
    tty.chat_frame('Scoped models saved')
    tty.send(b'\x1b')
    ready(tty, 'llama.cpp · test-chat')
    next_input(tty)
    saved = json.loads(settings.read_text())
    assert saved['enabled_models'] == [nano, mini] and json.loads(before).items() <= saved.items()


def manual_compaction(tty, router, journal):
    original = journal.read_bytes()
    tty.send('/comp\t')
    tty.chat_frame('❯ /compact', 'Enter runs')
    tty.send('\r')
    summary = chat_reply(tty, router, 'hidden-checkpoint')
    messages = summary['messages']
    assert summary['tool_choice'] == 'none' and 'handoff' in messages[-1]['content']
    assert [m['content'] for m in messages if m['role'] == 'user'] == [PROMPT]
    assert messages[-2]['content'] == REPLY
    ready(tty, 'Context compacted')
    next_input(tty)
    assert b'hidden-checkpoint' not in tty.transcript
    data = journal.read_bytes()
    assert data.startswith(original)
    checkpoint, = data[len(original):].splitlines()
    record = json.loads(checkpoint)
    assert record['type'] == 'checkpoint' and record['summary'] == 'hidden-checkpoint'


def local_recovery(shared):
    with command_home(shared) as (home, router, flags, sessions):
        with terminal(home, *flags, '-p', PROMPT) as tty:
            chat_reply(tty, router, REPLY)
            ready(tty)
            leave(tty, b'\x04')
        if shared:
            daemon['command'](home, 'stop')
        journal, = sessions.glob('*.jsonl')
        smoke['oversized_reads'](journal, False)
        original = journal.read_bytes()
        with terminal(home, *flags, '-r', journal.stem) as tty:
            tty.chat_frame('Ask bd to work', timeout=TIMEOUT)
            for choice in (b'\r', b'\x1b', b'\x1b[B\r'):
                tty.send(b'/compact\r\x1b[B\r')
                tty.chat_frame('Recover locally?', '43 tool results', 'No model request or tool run.', '→ Cancel',
                               cursor=None, timeout=TIMEOUT)
                assert journal.read_bytes() == original and not select.select([router], [], [], 0)[0]
                tty.send(choice)
                tty.chat_frame('Ask bd to work', timeout=TIMEOUT)
            tty.chat_frame('Context reduced locally')
            leave(tty, b'\x04')
        data = journal.read_bytes()
        assert data.startswith(original)
        record = json.loads(data[len(original):])
        assert record['type'] == 'checkpoint' and record['usage'] is None
        assert PROMPT in record['summary'] and 'recovery-output' not in record['summary']


def fork_with_open_mcp(tty, journal):
    tty.send('/agent new Bob\r')
    child = header(tty, 'controller', name='Bob')
    tty.send(b'\x1b1')
    header(tty, 'controller', journal.stem)
    with terminal(tty.root, '-r', journal.stem) as observer:
        observer.chat_frame('Read only', 'Bob')
        observer.send('/mcp\r')
        observer.chat_frame('MCP servers · Read-only', 'docs  ·  connected')
        tty.send('/fork\r')
        tty.chat_frame('Fork session', '#1 user: ' + PROMPT)
        tty.send('\r')
        tty.chat_frame('❯ ' + PROMPT, timeout=TIMEOUT)
        observer.send(b'\x1b')
        observer.chat_frame('Session switched.', 'Ask bd to work', timeout=TIMEOUT)
        observer.send(b'\x1b2')
        header(observer, 'observer', child, name='Bob')
        leave(observer, b'/detach\r')
    tty.send(b'\x03')
    tty.chat_frame('Ask bd to work')


def streaming_reports(tty, router, journal):
    with terminal(tty.root, '-r', journal.stem) as observer:
        observer.chat_frame(PROMPT, REPLY, 'Read only')
        termios.tcsetwinsize(tty.slave, (48, 110))
        tty.send('stream followup\r')
        wait_request(router, tty)
        request, address = router.get_request()
        with request:
            router.mime = 'text/event-stream'
            router.reply = b'data: {"choices":[{"delta":{"content":"stream-start"}}]}\n\n'
            smoke['LocalRouter'](request, address, router)
            url, headers, body = router.received
            assert url == '/v1/chat/completions' and 'Authorization' not in headers
            assert json.loads(body)['messages'][-1]['content'] == 'stream followup'
            tty.chat_frame('stream-start', 'Esc stop')
            mcp_read_only(tty, 'Read-only while busy')
            tty.chat_frame('stream-start', 'Esc stop')
            tty.send('/agent\r')
            tty.chat_frame('root · writer · working · you', 'Esc stop')
            tty.send('/tool\r')
            tty.chat_frame('Session Tools', 'MCP · docs (4)', 'Esc stop')
            header(tty, 'controller', journal.stem, 'running', '110x48')
            tty.send('x')
            tty.chat_frame('❯ x', 'stream-start', 'Esc stop', cursor=(6, 46))
            request.sendall(b'data: {"choices":[{"delta":{"content":"-end"},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n')
        frame = tty.chat_frame('stream-start-end', 'bd session', '❯ x', cursor=(6, 46))
        for text in ('stream-start', 'bd session', 'root · writer · working · you', 'Session Tools'):
            assert frame.count(text) == 1, frame
        frame = observer.chat_frame('stream-start-end', 'Read only', 'Ask bd to work', timeout=TIMEOUT)
        assert all(text not in frame for text in ('bd session', 'root · writer', 'Session Tools', '❯ x'))
        tty.send(b'\x03\x1b[A')
        tty.chat_frame('❯ stream followup')
        tty.send(b'\x03')
        leave(observer, b'\x04')
    records = list(map(json.loads, journal.read_bytes().splitlines()))
    assert [r['content'] for r in records if r.get('role') == 'user'] == [PROMPT, 'stream followup']
    assert records[-1]['content'] == 'stream-start-end'
    tty.send('/tree\r')
    tty.chat_frame('Session tree', '#2 assistant: ' + REPLY, '#4 assistant: stream-start-end')
    tty.send(b'\x1b[H\x1b[B\r')
    frame = tty.chat_frame(REPLY, 'Ask bd to work', cursor=(5, 46))
    assert all(text not in frame for text in ('stream followup', 'stream-start', 'bd session', 'Session Tools', 'root · writer'))
    header(tty, 'controller', journal.stem, size='110x48', details=('Total · 1 request · 72 input · 9 output',))


def call_tool(tty, router, call_id, name, args):
    call = {'index': 0, 'id': call_id, 'type': 'function', 'function': {'name': name, 'arguments': json.dumps(args)}}
    event = {'choices': [{'delta': {'tool_calls': [call]}, 'finish_reason': 'tool_calls'}]}
    router_reply(router, '/v1/chat/completions', 'data: ' + json.dumps(event) + '\n\ndata: [DONE]\n\n', tty)


def edit_parity(shared):
    with command_home(shared) as (home, router, flags, sessions):
        sample = home / 'sample.txt'
        sample.write_text('first\nbefore\nlast\n')
        with terminal(home, *flags, '-p', 'edit sample') as tty:
            termios.tcsetwinsize(tty.slave, (44, 100))
            read = {'path': sample.name, 'offset': 2, 'limit': 1}
            edit = {'path': sample.name, 'edits': [{'old_text': 'before', 'new_text': 'after'}]}
            call_tool(tty, router, 'left', 'read', read)
            call_tool(tty, router, 'change', 'edit', edit)
            call_tool(tty, router, 'right', 'read', read)
            request = chat_reply(tty, router, 'Changes complete.')
            assert [m['content'] for m in request['messages'] if m['role'] == 'tool'] == [
                'Lines 2–2 of 3\nbefore\n', 'Edited one match.', 'Lines 2–2 of 3\nafter\n']
            tty.chat_frame('Changes complete.', 'Ctrl+O expand')
            tty.send(b'\x0f')
            frame = tty.chat_frame('Ctrl+O collapse', '▎   before', '- before', '+ after', '▎   after')
            assert frame.count('sample.txt:2-2') == frame.count('Lines 2–2 of 3') == 2, frame
            assert frame.index('▎   before') < frame.index('- before') < frame.index('+ after') < frame.index('▎   after')
            assert tty.screen.styled('- before', '38;2;255;159;161')
            assert tty.screen.styled('+ after', '38;2;153;222;187')
            leave(tty, b'/exit\r')
        assert sample.read_text() == 'first\nafter\nlast\n'


def tool_parity(shared):
    with command_home(shared) as (home, router, flags, sessions):
        (home / 'sample.txt').write_text('Error: literal text')
        with terminal(home, *flags, '-p', 'inspect sample') as tty:
            for name, args in [('read', {'path': 'sample.txt'}), ('bash', {'command': 'printf sample'})]:
                call_tool(tty, router, name + '_sample', name, args)
            request = chat_reply(tty, router, 'Inspection finished.')
            check_tool_frames(tty)
            if shared:
                journal, = sessions.glob('*.jsonl')
                check_summary_clients(home, tty, journal.stem)
            assert [m['content'] for m in request['messages'] if m['role'] == 'tool'] == [
                'File contents:\nError: literal text', 'Exit status: 0\nsample']
            leave(tty, b'/exit\r')
        journal, = sessions.glob('*.jsonl')
        before = journal.read_bytes()
        if shared:
            daemon['command'](home, 'stop')
        with terminal(home, *flags, '-r', journal.stem) as tty:
            check_tool_frames(tty)
            leave(tty, b'/exit\r')
        assert journal.read_bytes() == before


def check_summary_clients(home, owner, session):
    path = home / '.bd/daemon.sock'
    with daemon['connect'](path) as stream, stream.makefile('rb') as reader:
        daemon['initialize'](stream, reader, ['history'])
        read = {'session_id': session}
        page = daemon['rpc'](stream, reader, 2, 'session/read', read)['result']
        assert [row['data'] for row in page['rows']] == [
            'user: inspect sample', 'read: ok', 'bash: ok', 'assistant: Inspection finished.']
        assert 'sample.txt' not in json.dumps(page) and 'literal text' not in json.dumps(page)
        read['cards'] = {'runtime_id': 'unavailable', 'control_epoch': 1, 'revision': page['revision']}
        denied = daemon['rpc'](stream, reader, 3, 'session/read', read)
        assert 'capability_required' in json.dumps(denied['error']), denied
    with terminal(home, '-r', session) as observer:
        for tty in (observer, owner):
            if tty is owner:
                tty.send('/control release\r')
            tty.send(b'\x0f')
            frame = tty.chat_frame('Tool · read: ok', 'Tool · bash: ok', 'summary only', timeout=TIMEOUT)
            for private in ('sample.txt', 'literal text', 'printf', 'Exit status:', 'Ctrl+O expand', 'Ctrl+O collapse'):
                assert private not in frame, frame
        observer.send('/control claim\r')
        observer.chat_frame('sample.txt', 'printf', timeout=TIMEOUT)
        leave(observer, b'/exit\r')


def check_tool_frames(tty):
    folded = tty.chat_frame('Inspection finished.', 'Ask bd to work', 'Ctrl+O expand', timeout=TIMEOUT)
    assert 'literal text' not in folded and 'Exit status:' not in folded
    assert 'sample.txt' in folded and 'printf' in folded, folded
    label = 'Tool · Read'
    row = next(i for i, line in enumerate(tty.screen.display, 1) if label in line)
    tty.send(f'\x1b[<0;6;{row}M\x1b[<0;6;{row}m')
    detail = 'Error: literal text'
    clicked = tty.chat_frame(detail, 'Ctrl+O expand')
    assert 'Exit status:' not in clicked and clicked.count(detail) == 1, clicked
    tty.send(b'\x0f')
    expanded = tty.chat_frame(detail, '$ printf sample', 'Exit status: 0', 'Ctrl+O collapse')
    termios.tcsetwinsize(tty.slave, (24, 45))
    narrow = tty.chat_frame('Inspection finished.', detail)
    for frame in (expanded, narrow):
        assert all(frame.count(s) == 1 for s in ('sample.txt', '$ printf sample', 'Exit status: 0', detail)), frame
    termios.tcsetwinsize(tty.slave, (24, 110))
    tty.chat_frame('Ctrl+O collapse')


def shared_inputs(shared):
    with command_chat(shared, writes=True) as (tty, router, journal):
        local_only = 'private-shell-probe-41'
        for prefix, marker in [('!!', local_only), ('!', 'attached')]:
            tty.send(f"{prefix}printf 'local-%s' {marker}\r")
            mode = 'Terminal only' if prefix == '!!' else 'Share with next message'
            tty.chat_frame('Run Bash?', '→ Cancel', mode)
            tty.send(b'\x1b[B\r')
            tty.chat_frame('local-' + marker, 'Ask bd to work')
        assert not select.select([router], [], [], 0)[0]
        tty.send('explain\r')
        request = chat_reply(tty, router, 'explained.')
        payload = request['messages'][-1]['content']
        assert payload.startswith('explain\n\nUser-provided Bash data') and payload.count('local-attached') == 1
        assert local_only not in payload and local_only not in json.dumps(request)
        tty.chat_frame('explained.')
        tty.send('work\r')
        tty.chat_frame('Esc stop')
        tty.send(b'follow\x1b\r')
        tty.chat_frame('Follow-up  follow', '1 queued', 'retrieve')
        tty.send(b'draft\x1b[D\x1b[1;3A')
        tty.chat_frame('Retrieved drafts', '→ Follow-up  follow')
        tty.send('\r')
        tty.chat_frame('Editing Follow-up', 'Enter queue', 'Esc back')
        tty.send(' more\r')
        tty.chat_frame('Follow-up  follow more', '1 queued', 'draft')
        work = chat_reply(tty, router, 'first done')
        assert work['messages'][-1]['content'] == 'work' and local_only not in json.dumps(work)
        final = chat_reply(tty, router, 'next done')
        assert final['messages'][-1]['content'] == 'follow more'
        assert json.dumps(final).count('local-attached') == 1 and local_only not in json.dumps(final)
        tty.chat_frame('next done', 'draft')
        tty.send('!')
        tty.chat_frame('draf!t')
        tty.send(b'\x03')
        text = journal.read_text()
        records = [json.loads(line) for line in text.splitlines()]
        assert text.count('local-attached') == 1 and local_only not in text
        assert [r['content'] for r in records if r.get('role') == 'user'] == [PROMPT, payload, 'work', 'follow more']
        if shared:
            assert [r['queue_id'] for r in records if r['type'] == 'queued'] == [1, 2]
            assert [r['queue_ids'] for r in records if r['type'] == 'withdrawn'] == [[1]]
    with command_home(shared) as (home, router, flags, sessions):
        skill = home / '.agents/skills/check'
        skill.mkdir(parents=True)
        (skill / 'SKILL.md').write_text('---\ndescription: Check sample\n---\nTEST_BODY\n')
        with terminal(home, *flags, '-p', 'hi') as tty:
            chat_reply(tty, router, 'ready.')
            tty.chat_frame('ready.', 'Ask bd to work')
            tty.send('/skill:che')
            tty.chat_frame('/skill:check', 'Check sample', 'Tab complete')
            tty.send('\tsample\r')
            payload = chat_reply(tty, router, 'skill done')['messages'][-1]['content']
            assert payload.count('TEST_BODY') == 1 and payload.endswith('</skill>\n\nsample'), payload
            frame = tty.chat_frame('skill done', '/skill:check sample')
            assert 'TEST_BODY' not in frame and '<skill name=' not in frame
            tty.send('@all greet\r')
            assert chat_reply(tty, router, 'greeted')['messages'][-1]['content'] == '@all greet'
            tty.chat_frame('greeted')
            leave(tty, b'/exit\r')
        journal, = sessions.glob('*.jsonl')
        users = [row for row in map(json.loads, journal.read_bytes().splitlines()) if row.get('role') == 'user']
        assert [row['content'] for row in users] == ['hi', payload, '@all greet']
        assert users[1]['skill_command'] == '/skill:check sample'


def offline_transfer():
    with command_home(False) as (home, router, flags, sessions):
        def transfer(destination, source, expected):
            result = subprocess.run([BD, 'copy', '--to', destination, source.stem], **options(home),
                                    stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TIMEOUT)
            assert result.returncode == expected, result
            if expected:
                return
            instruction = result.stdout.splitlines()[-1].split()
            args = ['--no-daemon'] if destination == 'standalone' else []
            assert instruction[:-1] == ['bd', *args, '-r'] and UUID(instruction[-1]).version == 7
            assert not (home / '.bd/daemon.sock').exists()
            return instruction[-1]

        with terminal(home, *flags, '-p', 'portable prompt') as tty:
            chat_reply(tty, router, 'portable reply')
            tty.chat_frame('portable reply', 'Ask bd to work')
            source, = sessions.glob('*.jsonl')
            before = source.read_bytes()
            transfer('daemon', source, 1)
            leave(tty, b'/exit\r')
        copied = transfer('daemon', source, 0)
        assert copied != source.stem and source.read_bytes() == before
        managed = home / '.bd/sessions' / (copied + '.jsonl')
        with terminal(home, '-r', copied) as tty:
            tty.chat_frame('portable prompt', 'portable reply', 'Ask bd to work')
            transfer('standalone', managed, 1)
            tty.send('extend\r')
            assert chat_reply(tty, router, 'extended')['messages'][-1]['content'] == 'extend'
            tty.chat_frame('extended', 'Ask bd to work')
            leave(tty, b'/exit\r')
        daemon['command'](home, 'stop')
        second = managed.read_bytes()
        restored = transfer('standalone', managed, 0)
        assert restored not in (source.stem, copied)
        with terminal(home, *flags, '-r', restored) as tty:
            tty.chat_frame('portable prompt', 'portable reply', 'extend', 'extended', 'Ask bd to work')
            leave(tty, b'/exit\r')
        assert source.read_bytes() == before and managed.read_bytes() == second


def command_matrix(shared):
    with command_chat(shared) as (tty, router, journal):
        command_help(tty, shared)
        account_selectors(tty)
        if shared:
            with terminal(tty.root, '-r', journal.stem) as observer:
                observer.chat_frame(REPLY, 'Read only')
                private_login(tty, observer)
                leave(observer, b'\x04')
        else:
            private_login(tty)
        project_review(tty)
        tty.send('/mcp\r')
        ready(tty, 'No MCP servers. Use bd mcp add, then /reload.')
        next_input(tty)
    with command_chat(shared) as (tty, router, journal):
        agent_commands(tty)
    with command_chat(shared) as (tty, router, journal):
        if shared:
            header(tty, 'controller', journal.stem, details=(f'Live: {tty.root}', 'llama.cpp · test-chat',
                                                           f'Resume with bd -r {journal.stem}'))
        else:
            tty.send('/session\r')
        counts = ' · 1 request · 72 input · 9 output · cache unknown · 81 tokens · cost unknown'
        report = (journal.stem, 'llama.cpp/test-chat' + counts, 'Total' + counts)
        ready(tty, *report)
        for size in ((8, 80), (12, 42)):
            termios.tcsetwinsize(tty.slave, size)
            tty.chat_frame('llama.cpp/test-chat', 'Total · 1 request', 'Ask bd to work', cursor=(3, size[0] - 1))
        termios.tcsetwinsize(tty.slave, (24, 110))
        assert ready(tty, *report).count('Total · 1 request') == 1
        next_input(tty)
    with command_chat(shared, mcp=True) as (tty, router, journal):
        mcp_commands(tty, journal.stem if shared else None)
    with command_chat(shared, scope=True) as (tty, router, journal):
        model_commands(tty, router)
    with command_chat(shared, writes=True) as (tty, router, journal):
        manual_compaction(tty, router, journal)
    local_recovery(shared)
    if shared:
        with command_chat(shared, mcp=True, writes=True) as (tty, router, journal):
            streaming_reports(tty, router, journal)
        with command_chat(shared, mcp=True, writes=True) as (tty, router, journal):
            fork_with_open_mcp(tty, journal)


def writer_paths(shared, approval):
    with command_home(shared) as (home, router, flags, sessions):
        flags.extend(['--no-mcp', '-na'])
        settings = home / '.bd/settings.json'
        settings.write_text(json.dumps({**json.loads(settings.read_bytes()), 'approval': approval}))
        plan = Path('/tmp') / home.name / 'plan.md'
        marker = '# External plan marker\n'
        plan.write_text(marker)
        projects = {}
        for name in ('first', 'second'):
            project = home / name / 'project'
            project.mkdir(parents=True)
            draft = f'{name} draft\n'
            calls = [('read', {'path': str(plan), 'offset': None, 'limit': None}),
                     ('write', {'path': f'~/{name}/scratch/note.txt', 'content': draft})]
            with terminal(home, *flags, '-p', 'Read the plan and write a draft.', cwd=project) as tty:
                request = chat_reply(tty, router, calls=calls)
                results = chat_reply(tty, router, 'Draft ready.')['messages'][-2:]
                tty.chat_frame('Draft ready.', 'Ask bd to work', timeout=TIMEOUT)
                leave(tty, b'\x04')
            tools = {t['function']['name']: t['function'] for t in request['tools']}
            assert ('approved' in tools['bash']['parameters']['required']) == (approval == 'auto')
            for name in ('read', 'write', 'edit'):
                assert 'relative to the session directory' in tools[name]['description']
            assert results == [{'role': 'tool', 'tool_call_id': 'read', 'content': marker},
                               {'role': 'tool', 'tool_call_id': 'write', 'content': f'Wrote {len(draft)} bytes.'}], results
            assert (project.parent / 'scratch/note.txt').read_bytes() == draft.encode()
            journal, = set(sessions.glob('*.jsonl')) - projects.keys()
            projects[journal] = project
        for journal, project in projects.items():
            edits = [{'old_text': 'draft', 'new_text': 'final'}]
            with terminal(home, *flags, '-r', journal.stem, '-p', 'Finish the note.', cwd=project) as tty:
                chat_reply(tty, router, calls=[('edit', {'path': '../scratch/note.txt', 'edits': edits})])
                result = chat_reply(tty, router, 'Note finished.')['messages'][-1]
                tty.chat_frame('Note finished.', 'Ask bd to work', timeout=TIMEOUT)
                leave(tty, b'\x04')
            assert result == {'role': 'tool', 'tool_call_id': 'edit', 'content': 'Edited one match.'}, result
            assert (project.parent / 'scratch/note.txt').read_bytes() == f'{project.parent.name} final\n'.encode()
            records = map(json.loads, journal.read_bytes().splitlines())
            assert [r['name'] for r in records if r['type'] == 'call'] == ['read', 'write', 'edit']
            assert not list(project.iterdir())
        assert plan.read_bytes() == marker.encode()


def writer_home_alias(shared):
    with command_home(shared) as (home, router, flags, _):
        alias = home / 'nested/alias'
        alias.parent.mkdir()
        alias.symlink_to(home)
        target = home / 'report.md'
        other = alias.parent / home.name / 'report.md'
        other.parent.mkdir()
        target.write_text('original')
        other.write_text('untouched')
        project = home / 'project'
        project.mkdir()
        with terminal(alias, *flags, '--no-mcp', '-na', '-p', 'Update the report.', cwd=project) as tty:
            chat_reply(tty, router, calls=[('write', {'path': f'~/../{home.name}/report.md', 'content': 'changed'})])
            result = chat_reply(tty, router, 'Updated.')['messages'][-1]
            tty.chat_frame('Updated.', 'Ask bd to work', timeout=TIMEOUT)
            leave(tty, b'\x04')
        assert result == {'role': 'tool', 'tool_call_id': 'write', 'content': 'Wrote 7 bytes.'}
        assert target.read_bytes() == b'changed'
        assert other.read_bytes() == b'untouched'


def production_run(home, router):
    def respond(path, payload):
        return router_reply(router, path, payload)

    try:
        with terminal(home) as setup:
            setup.chat_frame('What should we work on?', '/login to sign in', timeout=TIMEOUT)
            setup.send('/logout\r')
            setup.chat_frame('No saved logins.', 'Ask bd to work')
            setup.send('/login llama.cpp\r')
            setup.chat_frame(smoke['LOOPBACK_FIELD'], timeout=TIMEOUT)
            setup.send(f'http://127.0.0.1:{router.server_port}\r')
            setup.chat_frame(smoke['ROUTER_KEY_FIELD'], timeout=TIMEOUT)
            setup.send('\r')
            respond('/models', {'data': [{'id': 'smoke', 'status': {'value': 'loaded'}}]})
            respond('/props', {})
            setup.chat_frame('/model PROVIDER MODEL', timeout=TIMEOUT)
            setup.send('/model llama.cpp smoke high\r')
            setup.chat_frame('Use /thinking in chat to set effort.', timeout=TIMEOUT)
            setup.send(b'first draft\x1b[D\x0c')
            setup.chat_frame('Type to filter', 'smoke', timeout=TIMEOUT)
            setup.send('\r')
            setup.chat_frame('llama.cpp · smoke', 'first draft', timeout=TIMEOUT)
            setup.send(b'!\x05')
            setup.chat_frame('first draf!t', timeout=TIMEOUT)
            setup.send(b'\x03')
            header(setup, 'controller')
            setup.send('/model\r')
            setup.chat_frame('Type to filter', 'smoke', timeout=TIMEOUT)
            setup.send(b'\x1b')
            setup.chat_frame('Ask bd to work', timeout=TIMEOUT)
            setup.send('/help\r')
            setup.chat_frame('/control [claim|release]', 'Esc back', timeout=TIMEOUT)
            setup.send(b'\x1b')
            setup.chat_frame('llama.cpp · smoke', timeout=TIMEOUT)
            leave(setup, b'\x04')
        with terminal(home) as fresh:
            fresh.chat_frame('llama.cpp · smoke', 'Ask bd to work', timeout=TIMEOUT)
            assert not select.select([router], [], [], 0)[0]
            fresh.send('/model\r')
            respond('/models', {'data': [{'id': 'second', 'status': {'value': 'loaded'}}]})
            respond('/props', {})
            fresh.chat_frame('Type to filter', 'second', timeout=TIMEOUT)
            fresh.send(b'\x1b')
            fresh.chat_frame('Ask bd to work', timeout=TIMEOUT)
            fresh.send(b'draft\x0c')
            fresh.chat_frame('Type to filter', 'second', timeout=TIMEOUT)
            assert not select.select([router], [], [], 0)[0]
            fresh.send(b'\x1b')
            fresh.chat_frame('❯ draft', timeout=TIMEOUT)
            leave(fresh, b'\x03\x04')
        with terminal(home) as exact:
            exact.chat_frame('Ask bd to work', timeout=TIMEOUT)
            exact.send('/model llama.cpp/second\r')
            exact.chat_frame('Loading llama.cpp models', timeout=TIMEOUT)
            exact.send('next draft')
            respond('/models', {'data': [{'id': 'second', 'status': {'value': 'loaded'}}]})
            respond('/props', {})
            exact.chat_frame('llama.cpp · second', '❯ next draft', timeout=TIMEOUT)
            leave(exact, b'\x03\x04')
        with terminal(home) as cycling:
            cycling.chat_frame('Ask bd to work', timeout=TIMEOUT)
            cycling.send(b'first \x10middle ')
            cycling.chat_frame('Loading llama.cpp models', timeout=TIMEOUT)
            cycling.send('last')
            respond('/models', {'data': [{'id': 'smoke', 'status': {'value': 'loaded'}}]})
            respond('/props', {})
            cycling.chat_frame('❯ first middle last', timeout=TIMEOUT)
            leave(cycling, b'\x03\x04')
        with terminal(home) as cycling:
            cycling.chat_frame('Ask bd to work', timeout=TIMEOUT)
            cycling.send(b'\x10')
            cycling.chat_frame('Loading llama.cpp models', timeout=TIMEOUT)
            cycling.send('/control\r')
            cycling.read(0.1)
            cycling.send('next draft')
            respond('/models', {'data': [{'id': 'smoke', 'status': {'value': 'loaded'}}]})
            respond('/props', {})
            cycling.chat_frame('❯ next draft', timeout=TIMEOUT)
            leave(cycling, b'\x03\x04')
        with terminal(home, '-p', 'check background') as first:
            session = header(first, 'controller', activity='running')
            assert select.select([router], [], [], TIMEOUT)[0]
            leave(first, b'/detach\r')
        answer = 'first line\n' + ('0123456789' * 300) + '\nlast line'
        event = {'choices': [{'delta': {'content': answer}, 'finish_reason': 'stop'}]}
        body = respond('/v1/chat/completions', 'data: ' + json.dumps(event) + '\n\ndata: [DONE]\n\n')
        assert json.loads(body)['messages'][-1]['content'] == 'check background'
        with terminal(home, '-r', session) as resumed:
            resumed.chat_frame('last line', 'Ask bd to work', timeout=TIMEOUT)
            resumed.send(b'\x1b[5~')
            resumed.chat_frame('◆ Agent root', 'first line', timeout=TIMEOUT)
            for command, title in (('/login', 'Select authentication method:'), ('/logout', 'Sign out')):
                resumed.send(command + '\r')
                resumed.chat_frame(title, 'Esc cancel')
                resumed.send(b'\x1b')
                frame = resumed.chat_frame('◆ Agent root', 'first line', 'Ask bd to work')
                assert 'last line' not in frame
            resumed.send(b'\x0c')
            respond('/models', {'data': []})
            respond('/props', {})
            resumed.chat_frame('Check the router and retry /model.', timeout=TIMEOUT)
            termios.tcsetwinsize(resumed.slave, (8, 80))
            resumed.send('/settings\r')
            resumed.chat_frame('Auto compact', 'Approval', timeout=TIMEOUT)
            resumed.send('\r')
            resumed.chat_frame('Loading llama.cpp models · Esc cancel', timeout=TIMEOUT)
            termios.tcsetwinsize(resumed.slave, (24, 110))
            resumed.chat_frame('Loading llama.cpp models', 'Esc cancel', timeout=TIMEOUT)
            respond('/models', {'data': [{'id': 'third', 'status': {'value': 'loaded'}}]})
            respond('/props', {})
            resumed.chat_frame('Type to filter', 'third', timeout=TIMEOUT)
            resumed.send(b'\x1b')
            resumed.chat_frame('Ask bd to work', timeout=TIMEOUT)
            leave(resumed, b'\x04')
        with terminal(home, '--fork', session) as forked:
            forked.chat_frame('last line', timeout=TIMEOUT)
            assert header(forked, 'controller') != session
            leave(forked, b'\x04')
        assert not select.select([router], [], [], 0)[0]
        with terminal(home, '--no-daemon', '-p', 'separate chat') as local:
            event = {'choices': [{'delta': {'content': 'standalone reply'}, 'finish_reason': 'stop'}]}
            body = respond('/v1/chat/completions', 'data: ' + json.dumps(event) + '\n\ndata: [DONE]\n\n')
            assert json.loads(body)['messages'][-1]['content'] == 'separate chat'
            local.chat_frame('standalone reply', 'Ask bd to work', timeout=TIMEOUT)
            leave(local, b'\x04')
        journal, = (home / '.bd/standalone/sessions').glob('*.jsonl')
        assert 'standalone reply' in journal.read_text()
        assert journal.stem not in subprocess.check_output([BD, 'ls'], **options(home), text=True, timeout=TIMEOUT)
        (home / '.bd/settings.json').unlink()
        with terminal(home) as setup:
            setup.chat_frame('What should we work on?', timeout=TIMEOUT)
            setup.send('/model\r')
            respond('/models', {'data': [{'id': 'previous', 'status': {'value': 'loaded'}}]})
            respond('/props', {})
            setup.chat_frame('Type to filter', 'previous', timeout=TIMEOUT)
            setup.send(b'\x1b')
            setup.chat_frame('Ask bd to work', timeout=TIMEOUT)
            setup.send('/model llama.cpp smoke\r')
            setup.chat_frame('llama.cpp · smoke', 'Ask bd to work', timeout=TIMEOUT)
            leave(setup, b'\x04')
        with terminal(home) as cancelled:
            cancelled.chat_frame('Ask bd to work', timeout=TIMEOUT)
            cancelled.send(b'/detach\x0c\r')
            cancelled.chat_frame('Loading llama.cpp models', timeout=TIMEOUT)
            assert select.select([router], [], [], TIMEOUT)[0]
            cancelled.send(b'\x1b')
            cancelled.chat_frame('❯ /detach', 'Enter runs', timeout=TIMEOUT)
            leave(cancelled, b'\x03\x04')
    finally:
        daemon['command'](home, 'stop')
    with terminal(home, '--no-daemon', '-r', journal.stem) as local:
        local.chat_frame('standalone reply', timeout=TIMEOUT)
        leave(local, b'\x04')
    assert not (home / '.bd/daemon.sock').exists()


def reject_legacy_resume(home, session):
    with terminal(home, '--no-daemon', '--no-mcp', '-na', '-r', session) as blocked:
        blocked.expect('cannot safely open daemon-managed data', raw=True, timeout=TIMEOUT)
        assert blocked.proc.wait(timeout=TIMEOUT) == 1
        assert termios.tcgetattr(blocked.slave) == blocked.before


def check_ownership(fixture):
    session = '017f22e2-79b0-7cc3-98c4-dc0c0c07398f'
    sessions = fixture.root / 'sessions'
    sessions.mkdir(mode=0o700)
    journal = sessions / f'{session}.jsonl'
    journal.touch(mode=0o600)
    rows = [
        dict(type='message', role='developer', content='instructions', images=[], cwd=str(fixture.home)),
        dict(type='message', role='user', content='question', images=[]),
        dict(type='message', role='assistant', content='legacy answer', images=[]),
    ]
    journal.write_text(''.join(json.dumps(row) + '\n' for row in rows))
    before = journal.read_bytes()
    with terminal(fixture.home, '--no-daemon', '--no-mcp', '-na', '-r', session) as legacy:
        legacy.chat_frame('legacy answer', timeout=TIMEOUT)
        for args in ([FIXTURE, 'serve'], [BD, '--daemon-serve']):
            conflict = subprocess.run(args, **fixture.options, stdin=subprocess.DEVNULL,
                                      capture_output=True, timeout=TIMEOUT)
            assert conflict.returncode == 1 and not os.path.lexists(fixture.socket), conflict
            daemon['unlocked'](fixture.root / 'daemon.lock')
            assert not (fixture.root / 'agents').exists() and not (fixture.root / 'recovery').exists()
            assert journal.read_bytes() == before and legacy.proc.poll() is None
        leave(legacy, b'\x04')
    assert journal.read_bytes() == before
    with fixture.serve():
        reject_legacy_resume(fixture.home, session)
        read = subprocess.run([BD, 'watch', session], **fixture.options, stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=TIMEOUT, check=True)
        assert b'assistant: legacy answer' in read.stdout
        with fixture.client(session) as owner:
            owner.chat_frame('◆ Agent root', 'legacy answer', timeout=TIMEOUT)
            header(owner, 'controller', session)
            with terminal(fixture.home, '--no-daemon') as standalone:
                embedded(standalone)
                standalone.send('/resume\r')
                frame = standalone.chat_frame('No previous conversations.', timeout=TIMEOUT)
                assert 'legacy answer' not in frame and 'question' not in frame, frame
                fixture.loaded(f'{session} idle 1')
                leave(standalone, b'\x04')
            assert list(sessions.glob('*.jsonl')) == [journal] and journal.read_bytes() == before
            fixture.loaded(f'{session} idle 1')
            leave(owner, b'\x04')
    reject_legacy_resume(fixture.home, session)
    assert journal.read_bytes() == before


def detached_run(fixture):
    with fixture.client() as first:
        session = header(first, 'controller')
        path = fixture.root / 'sessions' / f'{session}.jsonl'
        with fixture.client(session, binary=BD) as second:
            header(second, 'observer', session)
            header(first, 'controller', session, details=(f'Live: {fixture.home}', 'openai · gpt-5.4-mini',
                                                          f'Resume with bd --no-approve --no-mcp -r {session}'))
            first.send('/mcp\r')
            first.chat_frame('MCP disabled by --no-mcp.', 'Ask bd to work')
            first.send('/control release\r')
            header(first, 'observer', session)
            first.send('/control claim\r')
            header(first, 'controller', session)
            first.send('/settings threshold 43\r')
            for tty, role in ((first, 'controller'), (second, 'observer')):
                header(tty, role, session, details=('threshold 43%',))
            first.send('/reload\r')
            clients = [(first, 'controller', 'private-alpha'), (second, 'observer', 'private-beta')]
            for tty, role, draft in clients:
                termios.tcsetwinsize(tty.slave, (18, 90))
                header(tty, role, session, size='90x18')
                tty.send(draft)
            for tty, _, draft in clients:
                tty.chat_frame(draft, timeout=TIMEOUT)
                assert draft in tty.screen.display[-3]
            assert 'private-beta' not in first.screen.text and 'private-alpha' not in second.screen.text
            for tty, _, draft in clients:
                tty.send(b'\x15')
                tty.chat_frame('Ask bd to work on this project', timeout=TIMEOUT)
                assert draft not in tty.screen.text
            first.send(b'update note\r')
            for tty, role, _ in clients:
                header(tty, role, session, 'running', '90x18')
            fixture.turns(b'turn 1\n')
            fixture.loaded(f'{session} running 2')
            prefix = path.read_bytes()
            assert prefix.endswith(b'\n')
            records = list(map(json.loads, prefix.splitlines()))
            assert [r['role'] for r in records] == ['developer', 'user']
            assert records[1]['content'] == 'update note'
            assert fixture.note.read_bytes() == b'old'
            leave(first, b'/detach\r')
            leave(second, b'/detach\r')
            assert b'private-beta' not in first.transcript and b'private-alpha' not in second.transcript

    fixture.loaded(f'{session} running 0')
    fixture.server.send_signal(signal.SIGTERM)
    stop = subprocess.run([BD, 'daemon', 'stop'], **fixture.options,
                          stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TIMEOUT)
    assert stop.returncode == 1 and 'refused shutdown' in stop.stderr and session in stop.stderr, stop
    fixture.loaded(f'{session} running 0')
    assert path.read_bytes() == prefix
    assert not select.select([fixture.server.stdout], [], [], 0)[0]
    fixture.server.stdin.write(b'1')
    fixture.turns(b'turn 2\nturn 3\n')
    fixture.loaded(f'{session} idle 0')
    journal = path.read_bytes()
    assert journal.startswith(prefix) and journal.endswith(b'\n')
    assert b'private-alpha' not in journal and b'private-beta' not in journal
    records = list(map(json.loads, journal.splitlines()))
    assert [r['type'] for r in records] == ['message', 'message', 'call', 'output', 'call', 'output', 'message']
    assert [records[i]['name'] for i in (2, 4)] == ['read', 'edit']
    assert records[-1]['role'] == 'assistant' and records[-1]['content'] == 'Updated.'
    assert fixture.note.read_bytes() == b'new'
    return session, path, journal


def fork_and_restore(fixture, session):
    with fixture.client(session) as first:
        header(first, 'controller', session)
        with subprocess.Popen([FIXTURE, 'watch', session], **fixture.options, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, start_new_session=True) as watch:
            try:
                fixture.loaded(f'{session} idle 2')
                first.send(b'parked draft\x1b[A\x03/tree\r')
                first.chat_frame('Review the current draft first.', 'parked draft', timeout=TIMEOUT)
                first.send(b'\x03/tree\r')
                first.chat_frame('Session tree', '#1 user: update note', 'Updated.')
                first.send(b'\x1b')
                first.chat_frame('Ask bd to work')
                first.send('/fork\r')
                first.chat_frame('Fork session', '#1 user: update note')
                first.send(b'\r')
                first.chat_frame('❯ update note', '◆ bd', timeout=TIMEOUT)
                output, _ = watch.communicate(timeout=TIMEOUT)
                assert watch.returncode == 0 and output.count(b'assistant: Updated.') == 1, output
            finally:
                if watch.poll() is None:
                    watch.kill()
        assert 'update note' in first.screen.display[-3]
        first.send(b'\x15')
        assert 'bd session' not in first.chat_frame('Ask bd to work')
        new = header(first, 'controller')
        assert new != session
        assert not (fixture.root / 'sessions' / f'{new}.jsonl').exists()
        first.send('/resume\r')
        first.chat_frame('Type to filter', 'Current', session)
        first.send(f'{session}\r')
        first.chat_frame('◆ Agent root', 'Updated.', timeout=TIMEOUT)
        header(first, 'controller', session)
        leave(first, b'\x04')


def observer_input(fixture):
    auth = fixture.root / 'auth.json'
    auth.touch(mode=0o600)
    auth.write_text('{"openai":{"type":"api_key","key":"sk-FAKE"}}')
    with fixture.client() as owner:
        root = header(owner, 'controller')
        with fixture.client(root, binary=BD) as observer:
            header(observer, 'observer', root)
            observer.send(b'\x1b[Z')
            observer.chat_frame('not_controller', timeout=TIMEOUT)
            observer.send(b'\x1b[Zmore typing')
            observer.chat_frame('❯ more typing', timeout=TIMEOUT)
            observer.send(b'\x03')
            observer.chat_frame('Ask bd to work')
            owner.send('\\!literal\r')
            fixture.turns(b'turn 1\n')
            owner.chat_frame('Esc stop', timeout=TIMEOUT)
            frame = observer.chat_frame('Steer the current task', 'Read only', timeout=TIMEOUT)
            assert 'Esc stop' not in frame
            owner.send(b'\x0csteering draft')
            owner.chat_frame('❯ steering draft', timeout=TIMEOUT)
            owner.send(b'\x03')
            owner.chat_frame('Steer the current task', timeout=TIMEOUT)
            owner.send(b'\x1b')
            header(owner, 'controller', root)
            owner.send(b'\x1b[A')
            owner.chat_frame('❯ \\!literal', timeout=TIMEOUT)
            leave(owner, b'\x03\x04')
            leave(observer, b'\x04')


def agent_catalog_failure(fixture):
    with fixture.client() as owner:
        root = header(owner, 'controller')
        backup = fixture.root / 'agents' / 'backup.txt'
        backup.write_text('unrelated')
        try:
            with fixture.client(root, binary=BD) as observer:
                observer.chat_frame('Cannot load agent tabs', 'Ask bd to work', timeout=TIMEOUT)
                header(observer, 'observer', root)
                leave(observer, b'\x04')
        finally:
            backup.unlink()
        leave(owner, b'\x04')


def undo_literal_recall(fixture):
    with fixture.client(binary=BD) as tty:
        root = header(tty, 'controller')
        tty.send('/agent new Bob\r')
        child = header(tty, 'controller', name='Bob')
        tty.send(b'\x1b1')
        header(tty, 'controller', root)
        tty.send('@Bob /detach\r')
        fixture.turns(b'turn 1\n')
        tty.send(b'\x1b2')
        header(tty, 'controller', child, 'running', name='Bob')
        tty.send(b'\x1b')
        header(tty, 'controller', child, name='Bob')
        tty.send(b'\x1b[Ax')
        tty.chat_frame('/detachx')
        tty.send(b'\x1b1')
        header(tty, 'controller', root)
        tty.send('@Bob another task\r')
        fixture.turns(b'turn 1\n')
        tty.send(b'\x1b2')
        tty.chat_frame('/detachx', 'Text only')
        tty.send(b'\x1f')
        tty.chat_frame('❯ /detach', 'Text only', 'Run failed.', 'Configuration changed.', '/reload',
                       cursor=(12, 22), timeout=TIMEOUT)
        tty.send('\r')
        fixture.turns(b'turn 1\n')
        tty.chat_frame('Ask bd to work', timeout=TIMEOUT)
        leave(tty, b'/detach\r')


def edited_recall(fixture):
    with fixture.client(binary=BD) as tty:
        root = header(tty, 'controller')
        tty.send('/agent new Bob\r')
        child = header(tty, 'controller', name='Bob')
        tty.send('prior question\r')
        fixture.turns(b'turn 1\n')
        tty.send(b'\x1b')
        header(tty, 'controller', child, name='Bob')
        tty.send(b'original draft\x1b[A\x03edited recall')
        tty.chat_frame('edited recall')
        tty.send(b'\x1b1')
        header(tty, 'controller', root)
        tty.send('@Bob another task\r')
        fixture.turns(b'turn 1\n')
        tty.send(b'\x1b2')
        tty.chat_frame('edited recall', 'Earlier draft available', timeout=TIMEOUT)
        tty.send(b'\x03/draft\r')
        tty.chat_frame('original draft', 'Draft from Bob', timeout=TIMEOUT)
        tty.send(b'\x03')
        tty.chat_frame('Ask bd to work', timeout=TIMEOUT)
        leave(tty, b'\x04')


def closed_tab_draft(fixture):
    with fixture.client() as owner:
        root = header(owner, 'controller')
        owner.send('/agent new Bob\r')
        child = header(owner, 'controller', name='Bob')
        with fixture.client(child) as observer:
            header(observer, 'observer', child, name='Bob')
            observer.send(b'private draft\x1b1')
            header(observer, 'observer', root)
            owner.send('/agent close\r')
            header(owner, 'controller', root)
            assert 'private draft' not in owner.screen.text
            deadline = time.monotonic() + TIMEOUT
            while 'Bob' in observer.screen.display[1] and time.monotonic() < deadline:
                observer.read(0.05)
            assert 'Bob' not in observer.screen.display[1]
            observer.send(b'\x04')
            observer.chat_frame('Use /draft', timeout=TIMEOUT)
            observer.send('/draft\r')
            observer.chat_frame('private draft', 'Draft from Bob', timeout=TIMEOUT)
            assert 'private draft' in observer.screen.display[-3]
            observer.send(b'\x03')
            observer.chat_frame('Ask bd to work', timeout=TIMEOUT)
            leave(observer, b'\x04')
        leave(owner, b'\x04')


def closed_selected_tab(fixture):
    with fixture.client() as owner:
        root = header(owner, 'controller')
        owner.send('/agent new Bob\r')
        child = header(owner, 'controller', name='Bob')
        with fixture.client(root, binary=BD) as observer:
            header(observer, 'observer', root)
            observer.send(b'root draft\x1b2')
            header(observer, 'observer', child, name='Bob')
            owner.send('/agent close\r')
            header(owner, 'controller', root)
            observer.chat_frame('Session switched.', timeout=TIMEOUT)
            for command in ('/login', '/logout'):
                observer.send(command)
                observer.chat_frame('❯ ' + command, timeout=TIMEOUT)
                observer.send('\r')
                observer.chat_frame('Session unavailable.', 'Ask bd to work', timeout=TIMEOUT)
            observer.send(b'\x1b1')
            observer.chat_frame('root draft', 'Read only', timeout=TIMEOUT)
            assert 'root draft' in observer.screen.display[-3]
            observer.send(b'\x03')
            header(observer, 'observer', root)
            leave(observer, b'\x04')
        leave(owner, b'\x04')


def busy_child(fixture):
    with fixture.client() as first:
        root = header(first, 'controller')
        first.send('/agent new Bob\r')
        child = header(first, 'controller', name='Bob')
        with fixture.client(child) as other:
            header(other, 'observer', child, name='Bob')
            other.send('/control\r')
            other.chat_frame('Another client controls this tree.', timeout=TIMEOUT)
            other.send('/control claim\r')
            other.chat_frame('Request rejected:', timeout=TIMEOUT)
            other.send(b'\x15')
            first.send('child work\r')
            fixture.turns(b'turn 1\n')
            header(other, 'observer', child, 'running', name='Bob')
            first.send('/agent use /root\r')
            header(first, 'controller', root)
            with fixture.client(root) as observer:
                observer.chat_frame('● Bob', 'Read only', timeout=TIMEOUT)
                observer.send(b'\x04')
                observer.chat_frame('Work or drafts remain', timeout=TIMEOUT)
                leave(observer, b'/detach\r')
            first.send('/new\r')
            first.chat_frame('What should we work on?', 'Ready', timeout=TIMEOUT)
            fresh = header(first, 'controller')
            assert fresh not in (root, child)
            header(other, 'observer', child, 'running', name='Bob')
            leave(first, b'/detach\r')
            other.chat_frame('No controller', timeout=TIMEOUT)
            other.send('/control claim\r')
            header(other, 'controller', child, 'running', name='Bob')
            other.send(b'\x1b')
            header(other, 'controller', child, 'idle', name='Bob')
            other.send('@root original tree\r')
            fixture.turns(b'turn 1\n')
            other.send('/agent use root\r')
            header(other, 'controller', root, 'running')
            other.send(b'\x1b')
            header(other, 'controller', root, 'idle')
            leave(other, b'\x04')
    journals = fixture.root / 'sessions'
    for sid, prompt in ((child, 'child work'), (root, 'original tree')):
        rows = list(map(json.loads, (journals / f'{sid}.jsonl').read_bytes().splitlines()))
        assert [row['role'] for row in rows] == ['developer', 'user', 'developer']
        assert rows[1]['content'] == prompt
    assert not (journals / f'{fresh}.jsonl').exists()


def approval_handoff(fixture):
    settings = fixture.root / 'settings.json'
    settings.write_text(json.dumps({**json.loads(settings.read_text()), 'codex_imagegen': True}))
    auth = fixture.root / 'auth.json'
    auth.touch(mode=0o600)
    auth.write_text(json.dumps({'openai-codex': {
        'type': 'oauth', 'access': 'dummy-access', 'refresh': 'dummy-refresh',
        'expires': 4102444800000, 'accountId': 'dummy-account',
    }}))
    warning = 'This may use account quota and incur charges.'
    prompt = '/allow or /deny followed by '
    with fixture.serve():
        with fixture.client() as first:
            session = header(first, 'controller')
            with fixture.client(session) as second:
                header(second, 'observer', session)
                first.send('check approval\r')
                fixture.turns(b'turn 1\n')
                for tty, role in ((first, 'controller'), (second, 'observer')):
                    header(tty, role, session, 'waiting')
                    tty.chat_frame(warning, 'Upload prompt: "tree"', 'Save to: "out.png"', timeout=TIMEOUT)
                    assert 'dummy-' not in tty.screen.text
                old = first.screen.display[-2].removeprefix(prompt)
                assert old.count(':') == 2 and prompt not in second.screen.text
                first.send(b'\x04')
                first.chat_frame('Work or drafts remain.', timeout=TIMEOUT)
                leave(first, b'/detach\r')
                second.chat_frame('No controller', warning, timeout=TIMEOUT)
                fixture.loaded(f'{session} waiting 1')
                second.send('/control claim\r')
                header(second, 'controller', session, 'waiting')
                second.chat_frame(prompt, timeout=TIMEOUT)
                current = second.screen.display[-2].removeprefix(prompt)
                assert current != old and current.count(':') == 2
                second.send(f'/allow {old}\r')
                second.chat_frame('Request rejected:', warning, timeout=TIMEOUT)
                fixture.loaded(f'{session} waiting 1')
                second.send(b'\x15')
                second.send(f'/deny {current}\r')
                fixture.turns(b'turn 2\n')
                second.chat_frame('Ask bd to work', '◆ Agent root', 'No upload.', timeout=TIMEOUT)
                leave(second, b'\x04')
        assert not (fixture.home / 'out.png').exists()
        journal = (fixture.root / 'sessions' / f'{session}.jsonl').read_text()
        assert 'dummy-' not in journal and journal.count('Image request cancelled') == 1


def fifo_read(fd):
    if not select.select([fd], [], [], TIMEOUT)[0]:
        raise TimeoutError('the managed Bash child did not respond')
    return os.read(fd, 128)


def managed_crash(fixture):
    for name in ('observed', 'control'):
        os.mkfifo(fixture.home / name, 0o600)
    read = os.open(fixture.home / 'observed', os.O_RDONLY | os.O_NONBLOCK)
    control = os.open(fixture.home / 'control', os.O_RDWR | os.O_NONBLOCK)
    try:
        with fixture.serve(crash=True):
            with fixture.client() as tty:
                session = header(tty, 'controller')
                tty.send('check process\r')
                fixture.turns(b'turn 1\n')
                assert fifo_read(read) == f'{fixture.server.pid}\n'.encode()
                leave(tty, b'/detach\r')
            fixture.loaded(f'{session} running 0')
            journal = fixture.root / 'sessions' / f'{session}.jsonl'
            before = journal.read_bytes()
            call = json.loads(before.splitlines()[-1])
            assert call['name'] == 'bash' and call['call_id'] == 'managed'
            guard, = list((fixture.root / 'recovery').glob('*.json'))
            assert session in json.loads(guard.read_text())['sessions']
            fixture.server.kill()
            fixture.server.wait(timeout=TIMEOUT)

        with fixture.serve():
            def recover(*args):
                fixture.check_alive()
                result = subprocess.run([BD, 'recover', guard.stem, *args], **fixture.options,
                                        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TIMEOUT)
                assert result.returncode == 0, result
                return result.stdout

            reject_legacy_resume(fixture.home, session)
            review = recover()
            assert '1 interrupted tool call' in review, review
            token = review.split('Review ID: ')[1].splitlines()[0]
            os.write(control, b'probe\n')
            assert fifo_read(read) == b'active\n'
            assert guard.exists() and before == journal.read_bytes()
            with fixture.client(session, prompt='no replay') as blocked:
                assert blocked.proc.wait(timeout=TIMEOUT) == 1
                assert termios.tcgetattr(blocked.slave) == blocked.before
            fixture.loaded()
            assert before == journal.read_bytes()
            os.write(control, b'done\n')
            assert fifo_read(read) == b''
            assert 'guard cleared' in recover('--confirm', token)
            assert not guard.exists() and before == journal.read_bytes()
            with fixture.client(session) as resumed:
                resumed.chat_frame('bash', 'Interrupted', timeout=TIMEOUT)
                header(resumed, 'controller', session)
                leave(resumed, b'\x04')
            assert before == journal.read_bytes()
    finally:
        os.write(control, b'done\n')
        os.close(control)
        os.close(read)


def resume(fixture, session, source):
    with fixture.client(session, binary=BD) as tty:
        frame = tty.chat_frame('◆ Agent root', 'Updated.', timeout=TIMEOUT)
        assert 'bd session' not in frame and 'Session Tools' not in frame
        tty.send('/tool\r')
        tty.chat_frame('Session Tools', 'Active branch · 2 calls · 2 tools used', 'edit:  1', 'read:  1', 'Available now')
        header(tty, 'controller', session, details=(f'{source}: {fixture.home}',))
        leave(tty, b'\x04')
    fixture.loaded(f'{session} idle 0')


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('bd terminal test requires Python assertions')
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-standalone-') as tmp:
        check_no_daemon(Path(tmp).resolve())
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-auto-') as tmp:
        automatic_start(Path(tmp).resolve())
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-ui-') as tmp:
        shared_ui(Path(tmp).resolve())
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-upgrade-') as tmp:
        upgrade_sessions(Path(tmp).resolve())
    for shared in (False, True):
        tool_parity(shared)
        edit_parity(shared)
        shared_inputs(shared)
        command_matrix(shared)
        writer_home_alias(shared)
        for approval in ('auto', 'yolo'):
            writer_paths(shared, approval)
    offline_transfer()
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-local-') as tmp:
        with HTTPServer(('127.0.0.1', 0), smoke['LocalRouter']) as router:
            production_run(Path(tmp).resolve(), router)
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-pty-') as tmp:
        check_ownership(Fixture(Path(tmp).resolve()))
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-pty-') as tmp:
        fixture = Fixture(Path(tmp).resolve())
        with fixture.serve():
            session, path, journal = detached_run(fixture)
            resume(fixture, session, 'Live')
        assert path.read_bytes() == journal
        with fixture.serve():
            resume(fixture, session, 'Restored')
            fork_and_restore(fixture, session)
        assert path.read_bytes() == journal
        assert fixture.note.read_bytes() == b'new'
        with fixture.serve():
            observer_input(fixture)
            agent_catalog_failure(fixture)
            edited_recall(fixture)
        with fixture.serve():
            undo_literal_recall(fixture)
        with fixture.serve():
            closed_tab_draft(fixture)
            closed_selected_tab(fixture)
        with fixture.serve():
            busy_child(fixture)
        assert path.read_bytes() == journal and fixture.note.read_bytes() == b'new'
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-pty-') as tmp:
        managed_crash(Fixture(Path(tmp).resolve()))
    with tempfile.TemporaryDirectory(dir='/tmp', prefix='bd-pty-') as tmp:
        approval_handoff(Fixture(Path(tmp).resolve()))
    print('PASS: standalone and shared slash command matrix, external writer paths, original shared TUI, model, thinking, settings, history pickers, agent tabs, automatic shared daemon, loopback login and detached model response, independent standalone terminals, exclusive journal ownership, approval handoff, managed child across SIGKILL, recovery, isolated PTYs, drafts, resize, detach, three offline turns, warm and cold resume, watch, fork, control, root routing, Esc, TTY and daemon cleanup')
