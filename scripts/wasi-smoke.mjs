// Test-only host: node scripts/wasi-smoke.mjs ./cli /path/to/cli.wasm
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { readFileSync } from 'node:fs';

const maxPages = 1024; // 64 MiB of linear memory, not a limit on Node's heap.

// The linker may omit a maximum. Rewrite just the memory section of this
// in-memory copy before compilation. Section sizes and limits are unsigned LEB128.
function boundedModule(bytes) {
  let pos = 8; // magic and version
  function readU32() {
    let n = 0;
    for (let shift = 0; shift <= 28; shift += 7) {
      const byte = bytes.readUInt8(pos++);
      n += (byte & 127) * 2 ** shift;
      if (byte < 128) return n;
    }
    throw new Error('invalid wasm u32');
  }
  function encode(n) {
    return n < 128 ? [n] : [(n & 127) | 128, ...encode(n >>> 7)];
  }
  while (pos < bytes.length) {
    const start = pos;
    const id = bytes[pos++];
    const size = readU32();
    const end = pos + size;
    if (id !== 5) {
      pos = end;
      continue;
    }
    assert.equal(readU32(), 1, 'expected one defined memory');
    const flags = readU32();
    assert.ok(flags === 0 || flags === 1, 'expected unshared wasm32 memory');
    const min = readU32();
    const max = flags ? Math.min(readU32(), maxPages) : maxPages;
    assert.equal(pos, end);
    assert.ok(min <= max, 'initial memory exceeds the cap');
    const memory = [1, 1, ...encode(min), ...encode(max)];
    return new WebAssembly.Module(Buffer.concat([
      bytes.subarray(0, start), Buffer.from([5, memory.length, ...memory]), bytes.subarray(end),
    ]));
  }
  throw new Error('missing wasm memory section');
}

if (process.argv[2] === '--wasi') {
  const { WASI } = await import('node:wasi');
  const module = boundedModule(readFileSync(process.argv[3]));
  const imports = WebAssembly.Module.imports(module);
  assert.deepEqual(imports.map(i => `${i.module}.${i.name}:${i.kind}`).sort(), [
    'wasi_snapshot_preview1.fd_read:function',
    'wasi_snapshot_preview1.fd_write:function',
    'wasi_snapshot_preview1.proc_exit:function',
  ]);
  const wasi = new WASI({ version: 'preview1', args: [], env: {}, preopens: {}, returnOnExit: true });
  const instance = new WebAssembly.Instance(module, wasi.getImportObject());
  const { memory } = instance.exports;
  const pages = memory.buffer.byteLength / 65536;
  assert.ok(pages <= maxPages);
  assert.throws(() => memory.grow(maxPages + 1 - pages), RangeError);
  assert.equal(wasi.start(instance), 0);
} else {
  assert.equal(process.argv.length, 4, 'usage: node scripts/wasi-smoke.mjs ./cli /path/to/cli.wasm');
  smoke([[process.argv[2]], [process.execPath, import.meta.filename, '--wasi', process.argv[3]]]);
  console.log('Native/WASI parity, replacement, isolation and snapshot interchange passed.');
}

function smoke(workers) {
  const example = name => readFileSync(new URL(`../examples/${name}.blood`, import.meta.url), 'utf8');
  const visible = ({ snapshot, state, ...reply }) => reply;

  // One process per run or session. A parent-side watchdog can kill even a
  // non-yielding WASI instance. Never pass the parent's environment to a worker.
  function both(...transcript) {
    const input = transcript.map(([request]) => JSON.stringify(request) + '\n').join('');
    const results = workers.map(([command, ...args]) => {
      const child = spawnSync(command, args, {
        input, encoding: 'utf8', env: {}, timeout: 10_000, killSignal: 'SIGKILL',
      });
      if (child.error) throw child.error;
      assert.equal(child.status, 0, `${command}: ${child.signal ?? child.status} ${child.stderr}`);
      const lines = child.stdout.split('\n');
      assert.equal(lines.pop(), '', 'missing newline');
      assert.equal(lines.length, transcript.length, `${command}: expected one response per request`);
      return lines.map((line, i) => {
        const [request, expected] = transcript[i];
        const reply = JSON.parse(line);
        const { snapshot, state, first, pc, steps, used, at, session, turn, ...event } = reply;
        assert.deepEqual(event, expected, `${command}: ${request.op} (line ${i + 1})`);
        if (event.status === 'waiting' || event.status === 'call') {
          assert.ok(typeof snapshot === 'string' && snapshot.length > 0);
        }
        if (event.status === 'saved') assert.ok(typeof state === 'string' && state.length > 0);
        if (request.op === 'open') assert.equal(turn, 0);
        if (session !== undefined) assert.equal(session, request.session);
        if (turn !== undefined && request.turn !== undefined) assert.equal(turn, request.turn);
        return reply;
      });
    });
    // Compare all protocol fields and accounting, not opaque encodings.
    assert.deepEqual(results[1].map(visible), results[0].map(visible));
    return results;
  }

  // At every suspension try both replacement targets for each origin, including
  // WASI -> fresh WASI. Restore must not dispatch anything or reset budgets.
  function replace(...transcript) {
    const { limits, ...program } = transcript[0][0];
    const baselines = both(...transcript);
    for (const baseline of baselines) {
      for (const [i, paused] of baseline.entries()) {
        if (!paused.snapshot) continue;
        const restore = { ...program, op: 'restore', snapshot: paused.snapshot };
        const pending = paused.status === 'call' ? { id: paused.id } : { pending: paused.pending };
        const ready = { status: 'ready', ...pending };
        for (const [resumed, ...tail] of both([restore, ready], ...transcript.slice(i + 1))) {
          for (const key of ['pc', 'steps', 'used']) assert.equal(resumed[key], paused[key]);
          assert.deepEqual(tail.map(visible), baseline.slice(i + 1).map(visible));
        }
      }
    }
    return baselines;
  }

  const allow = ['lookup'];
  const start = (source, limits) => ({ op: 'start', source, allow, limits });
  const lookup = (id, arg) => ({ id, name: 'lookup', arg });
  const reply = (id, value) => ({ op: 'resume', id, value });
  const waiting = (calls, pending = calls.map(c => c.id)) => ({ status: 'waiting', calls, pending });
  const done = value => ({ status: 'done', value });
  const failed = code => ({ status: 'failed', code });

  both([start('let i32Count=1; {count:i32Count}'), done({ count: 1 })]);
  both([start('let x={v:1}.v\n(x+1)'), done(2)]);
  both([start('await Tools.lookup(1); Tools.lookup(Promise.withResolvers().promise)'), failed('argument_type')]);
  for (const expr of [
    'await Promise.resolve(Promise.withResolvers()).then(await Promise.resolve())',
    'await Promise.resolve(Promise.withResolvers()).catch(await Promise.resolve(undefined))',
    '{resolve: Promise.withResolvers().resolve}',
    '[Promise.withResolvers()][0]',
    '(await Promise.race([[Promise.withResolvers()],null]))[0]',
    '[Promise.withResolvers()][await Promise.race([0,"missing"])]',
    'await Promise.resolve(Promise.withResolvers()).then([].missing)',
    'await Promise.resolve(Promise.withResolvers()).then(Promise.withResolvers().resolve(1))',
    '(await Promise.allSettled([Promise.reject(Promise.withResolvers())]))[0].reason',
    'await Promise.any([Promise.reject(0),Promise.withResolvers()])',
    'await Promise.any([Promise.try(1),Promise.withResolvers()])',
    'await Promise.any([Promise.withResolvers(),"TypeError".name])',
    'await Promise.resolve(Promise.withResolvers()).then([x=>2][3000000000])',
    'await Promise.resolve(Promise.withResolvers()).then("a".split(",")[0])',
    '(await Promise.allSettled([Promise.any([Promise.reject(Promise.withResolvers())])]))[0].reason.errors[0]',
    'await Promise.race([{resolve:Promise.withResolvers().resolve},{resolve:Promise.withResolvers().resolve}])',
  ]) {
    const program = start(`await Tools.lookup(1); let {resolve}=${expr}; Tools.lookup(resolve)`);
    both([{ ...program, op: 'check' }, failed('argument_type')], [program, failed('argument_type')]);
  }
  both([{
    op: 'start', source: 'await Tools.lookup(1); let {resolve}={resolve:{v:Promise.withResolvers().resolve}}; Tools.send(resolve)',
    tools: [{ name: 'lookup', input: 'i32', output: 'i32' }, { name: 'send', input: 'json', output: 'json' }],
  }, failed('argument_type')]);
  replace(
    [start('let i=await Tools.lookup(1); let fs=[Promise.withResolvers().resolve]; Tools.lookup(await Promise.resolve(2).then(fs[i]))'), waiting([lookup(1, 1)])],
    [reply(1, 1), waiting([lookup(2, 2)])],
    [reply(2, 4), done(4)],
  );
  replace(
    [start('let {resolve}={resolve:2}; Tools.lookup(resolve)'), waiting([lookup(1, 2)])],
    [reply(1, 4), done(4)],
  );
  replace(
    [{ op: 'start', source: 'let n=(await Tools.list()).length; n=n+1; n', allow: ['list'] },
      waiting([{ id: 1, name: 'list', arg: null }])],
    [reply(1, ['a', 'b']), done(3)],
  );

  const list = Array(63).fill('');
  both(
    [{ op: 'start', source: `let a=await Tools.list(); [${'a,'.repeat(16)}]`, allow: ['list'] },
      waiting([{ id: 1, name: 'list', arg: null }])],
    [reply(1, list), done(Array(16).fill(list))],
  );
  both(
    [{ op: 'start', source: 'let n=await Tools.get(); [n+1,1+n]', tools: [{ name: 'get', input: 'none', output: 'json' }] },
      waiting([{ id: 1, name: 'get', arg: null }])],
    [reply(1, 2), done([3, 3])],
  );

  both([start('await Tools.lookup(1); let kit=Promise.withResolvers(); try {throw await Promise.reject(kit)} catch(k) {let {resolve}=k; return Tools.lookup(resolve)}; 1'), failed('argument_type')]);
  both([start('await Tools.lookup(1); let kit=Promise.withResolvers(); try {false && await Promise.reject({resolve:3}); throw kit} catch(k) {let {resolve}=k; return Tools.lookup(resolve)}'), failed('argument_type')]);
  both([{
    op: 'start', source: 'await Tools.lookup(1); Tools.send(await Promise.allSettled("a"))',
    tools: [{ name: 'lookup', input: 'i32', output: 'i32' }, { name: 'send', input: 'json', output: 'json' }],
  }, failed('argument_type')]);
  replace(
    [{ op: 'start', source: 'Tools.lookup((await Promise.all([Tools.get()]))[0])',
      tools: [{ name: 'get', input: 'none', output: 'number' }, { name: 'lookup', input: 'i32', output: 'i32' }] },
    waiting([{ id: 1, name: 'get', arg: null }])],
    [reply(1, 2), waiting([lookup(2, 2)])],
    [reply(2, 4), done(4)],
  );
  const recoveryTools = [{ name: 'get', input: 'none', output: 'json' }, { name: 'read', input: 'str', output: 'str' }];
  for (const source of [
    'let v=await Tools.get(); let r=(await Promise.allSettled([Promise.all(v)]))[0]; Tools.read(r.reason)',
    'let v=await Tools.get(); try {let x=x; throw 1} catch(e) {return Tools.read(e)}',
    'await Tools.get(); try {return null.length+1} catch(e) {return Tools.read(e)}',
  ]) {
    replace(
      [{ op: 'start', source, tools: recoveryTools }, waiting([{ id: 1, name: 'get', arg: null }])],
      [reply(1, 42), waiting([{ id: 2, name: 'read', arg: 'TypeError' }])],
      [reply(2, 'recovered'), done('recovered')],
    );
  }

  const scalar = example('lookup');
  const first = { status: 'call', ...lookup(1, 7) };
  replace([start(scalar), first], [reply(1, 20), { status: 'call', ...lookup(2, 21) }], [reply(2, 24), done(44)]);
  replace([start(scalar, { calls: 1 }), first], [reply(1, 20), failed('call_limit')]);

  const search = {
    op: 'start', source: example('search'), compact: true,
    tools: [{ name: 'search', input: 'object', output: 'object' }],
  };
  const query = waiting([{ id: 1, name: 'search', arg: { query: 'TODO', limit: 3 } }]);
  const items = [
    { id: 7, open: true, score: 2 },
    { id: 8, open: false, score: 9 },
    { id: 9, open: true, score: 3 },
  ];
  const searches = replace([search, query], [reply(1, { items }), done({ first: items[0], total: 5, count: 2 })]);
  for (const [{ snapshot }] of searches) {
    assert.match(snapshot, /^Z1:/);
    const restore = { ...search, op: 'restore', snapshot };
    both([{ ...restore, snapshot: snapshot.slice(0, -2) }, failed('snapshot')]);
    both([{ ...restore, source: search.source + ' ' }, failed('snapshot')]);
    both([{ ...restore, tools: [{ ...search.tools[0], output: 'json' }] }, failed('snapshot')]);
  }
  both([search, query], [reply(1, []), failed('reply_type')]);

  replace(
    [start('await Promise.all([Tools.lookup(1), Tools.lookup(2)])'), waiting([lookup(1, 1), lookup(2, 2)])],
    [reply(2, 4), waiting([], [1])],
    [reply(2, 4), failed('stale_reply')],
    [reply(1, 2), done([2, 4])],
  );
  const recover = example('recover');
  const pair = waiting([lookup(1, 7), lookup(2, 9)]);
  const error = { op: 'resume', id: 1, error: true };
  replace([start(recover), pair], [error, waiting([], [2])], [reply(2, 12), done(12)]);
  both([start(recover), pair], [{ op: 'cancel' }, failed('cancelled')], [reply(1, 2), failed('stale_reply')]);
  both([start(recover), pair], [reply(1, 'wrong'), failed('reply_type')]);
  both([start('await Tools.lookup(7)'), waiting([lookup(1, 7)])], [error, failed('tool_error')]);
  both([{ ...start(recover), allow: [] }, failed('unknown_tool')]);
  both([start(recover, { steps: 1 }), failed('step_limit')]);
  both([start(recover, { bytes: 1 }), failed('memory_limit')]);
  both([start(recover, { calls: 1 }), failed('call_limit')]);
  both([start('a'.repeat(4097)), failed('source_limit')]);

  const session = 7;
  const open = { op: 'open', session, allow };
  const idle = { status: 'idle' };
  const retry = { op: 'eval', session, turn: 1, source: '1' };
  both([open, idle], [{ ...retry, limits: { bytes: 8 } }, failed('memory_limit')], [retry, done(1)]);
  const source = 'x = x + await Tools.lookup(x); x';
  const turn = { session, turn: 2 };
  const sessions = both(
    [open, idle],
    [{ op: 'eval', session, turn: 1, source: 'let x=1; x' }, done(1)],
    [{ op: 'save', session }, { status: 'saved' }],
    [{ op: 'eval', ...turn, source }, waiting([lookup(1, 1)])],
  );
  // The same session and call IDs in another instance do not grant access.
  both([reply(1, 8), failed('stale_reply')]);
  both([open, idle], [{ op: 'eval', session, turn: 1, source: 'let x=42; x' }, done(42)]);
  for (const [, , { state }, { snapshot }] of sessions) {
    both(
      [{ op: 'resume_turn', ...turn, source, allow, state, snapshot }, { status: 'ready', pending: [1] }],
      [{ ...reply(1, 8), ...turn }, done(9)],
    );
    both(
      [{ op: 'load', session, turn: 1, state, allow }, idle],
      [{ op: 'eval', ...turn, source: 'x' }, done(1)],
    );
  }
}
