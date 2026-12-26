# CodeMode

CodeMode is an experimental interpreter for a small subset of [Blood](https://github.com/anomalyco/blood) with Promise support. It lets you stop a worker at a tool call and deliver replies to a new worker **without replaying earlier calls**.

CodeMode checks the whole script before it requests a tool. Your application, the *host*, decides which tools to allow and runs them. CodeMode is **not a production sandbox**.

This workspace also contains [bd](#bd-terminal-coding-agent), a separate terminal coding agent.

## Quick start

On Linux, install [Blood 0.0.22](https://github.com/anomalyco/blood/releases/tag/v0.0.22), Clang 16 or later, and `prlimit` from util-linux. From the repository root, fetch the dependencies pinned in `package.lock` before checking or building a fresh checkout:

```sh
blood pkg fetch
blood check
blood build cli.main
blood build host.main
./host lookup  # 44
./host filter  # 2
```

Both examples replace the worker while a call is pending. The host prints only the final number.

### How `lookup` gets 44

The [lookup script](examples/lookup.blood) uses the result of one call to compute the next argument. The example host doubles each input.

```blood
let first = Tools.lookup(7)
first + Tools.lookup(first + 1)
```

```mermaid
sequenceDiagram
    participant A as Worker A
    participant H as Host
    participant B as Worker B
    H->>A: Start script
    A->>H: Call 1 — lookup(7)
    H->>A: Reply 14
    A->>H: Call 2 — lookup(15) + snapshot
    Note over H: Save snapshot and stop A
    H->>B: Restore script and snapshot
    B->>H: Ready for reply 2
    H->>B: Reply 30
    B->>H: Done — 14 + 30 = 44
```

The snapshot already contains `14` and the position of the next instruction. Worker B waits for `30` instead of requesting either lookup again.

### How `filter` keeps its place

The [filter script](examples/filter.blood) counts documents that contain `TODO`:

```blood
let paths = Tools.list()
let hits: u64 = 0
for path in paths {
    if Tools.read(path).contains("TODO") { hits = hits + 1 }
}
hits
```

The host restarts the worker during the second `read`. Because the snapshot preserves the loop position and `hits`, the host handles one `list` and three `read` calls in total. Two documents match. All three live in memory; the script cannot access the filesystem.

### Run tools concurrently

With Promise syntax, each `Tools` call returns a promise. The host can run independent calls at the same time. This [script](examples/promises.blood) lists the available paths, then requests every read in one batch:

```blood
let paths = await Tools.list()
Promise.allSettled(paths.map(path => Tools.read(path)))
```

Try it with two paths. Reply to the second read first:

```sh
./cli <<'JSON'
{"op":"start","source":"let paths = await Tools.list(); Promise.allSettled(paths.map(path => Tools.read(path)))","allow":["list","read"]}
{"op":"resume","id":1,"value":["a","b"]}
{"op":"resume","id":3,"error":true}
{"op":"resume","id":2,"value":"TODO"}
JSON
```

The final `value` keeps the input order:

```json
[{"status":"fulfilled","value":"TODO"},{"status":"rejected","reason":"tool_error"}]
```

To use the first successful result instead, write `Promise.any([Tools.lookup(1), Tools.lookup(2)])`. The run can finish while a tool is still running. CodeMode cannot undo external effects.

### Query structured data

The host can supply a tool catalog instead of the three example tools. For the [search script](examples/search.blood), send `"tools":[{"name":"search","input":"object","output":"object"}]` instead of `allow`. The script cannot add tools.

```blood
let page = await Tools.search({query: "TODO", limit: 3})
let hits = page.items.filter(row => row.open && row.score >= 2)
let first = hits.find(row => row.id == 7)
let total = hits.reduce((n, row) => n + row.score, 0)
{first: first, total: total, count: hits.length}
```

For a reply of `{"items":[{"id":7,"open":true,"score":2},{"id":8,"open":false,"score":9},{"id":9,"open":true,"score":3}]}`, the answer is `{"first":{"id":7,"open":true,"score":2},"total":5,"count":2}`. The host performs one search; filtering and aggregation run in the worker.

## Connect a host

- **From any language:** run [`apps/cli`](apps/cli/) as a child process and exchange JSON over standard input and output.
- **From Blood:** embed [`pkg/codemode`](pkg/codemode/) directly. The library requires no capabilities.

[`pkg/host`](pkg/host/) is a working example of the first approach. It supplies the tools and manages the worker processes.

### Try the JSON Lines protocol

Send one UTF-8 JSON object per line. Here the second line supplies the tool result that a host would normally compute after receiving the first response:

```sh
./cli <<'JSON'
{"op":"start","source":"1 + Tools.lookup(7)","allow":["lookup"]}
{"op":"resume","id":1,"value":14}
JSON
```

The first response is a `call` with `id: 1`, `name: "lookup"`, `arg: 7`, and a `snapshot`. The second is:

```json
{"status":"done","value":15,"first":3,"pc":4,"steps":4,"used":32}
```

For synchronous scripts, `first` and `pc` identify the first instruction executed and the next instruction to run. For Promise scripts, they describe the first executed instruction and the position after the last instruction in this turn. A callback can resume at a different position. A turn without instructions keeps the previous position. `steps` and `used` count instructions and managed bytes across the entire run, including restarts.

| Operation | Send | Response |
| --- | --- | --- |
| `check` | `source`, `allow` or `tools` | `checked` without execution |
| `start` | `source`, `allow` or `tools`, optional `limits` and `compact` | `call`, `waiting`, or `done` |
| `restore` | Original `source`, original catalog, and saved `snapshot` in a fresh worker | `ready` with the pending ID or IDs, **not** another request |
| `resume` | Pending `id` and one of `value`, `error: true`, or `cancel: true` | `call`, `waiting`, `done`, or `failed` |
| `cancel` | No other fields | Ends the current wait with `failed` and code `cancelled` |

For Promise scripts, `waiting` has three fields the host must keep distinct:

- `calls`: **new** requests to authorize and dispatch once, each with `id`, `name`, and `arg`. A partial reply may produce no new requests.
- `pending`: **all** IDs that can still receive a reply, in issue order. Send one `resume` per ID, in any order.
- `snapshot`: the latest state, including earlier replies, suspended callbacks, and remaining work. On restore, `ready` returns `pending` without reissuing requests.

A tool request reaches the host only if the worker pauses. If the final result is ready in the same turn, the worker does not dispatch unused requests.

A pending promise does not require a pending tool. For example, `Promise.race([])` stays `waiting` with both lists empty. Cancel that run instead of polling it. After `done`, cancellation, or a terminal failure, stop delivering replies. Cancel any external work separately.

The [CLI tool table](apps/cli/input.blood) recognizes `lookup(i32) → i32`, `list() → Vec<str>`, and `read(str) → str`. Include only authorized names in `allow`. Keep this channel private: snapshots can contain intermediate tool results.

### Host-defined tools

Send exactly one of `allow` or `tools` with each `check`, `start`, and `restore`. Each `tools` entry has a unique ASCII identifier `name` and required `input` and `output` tags. Use `none` for **no argument** (input only), `i32`, `u64`, `str`, or `strings` for the original scalar/list paths. The new tags are `object`, `array`, `bool`, `number`, `null`, or `json` (any data value). `none` takes zero arguments; `null` takes one explicit null. Both use `arg: null` on the wire. For multiple parameters, pass one named object. Shape tags check the root kind; the host must still check specific fields, permissions and business rules before executing a tool and delivering its reply.

Structured signatures use the extended interpreter: tool calls return promises even when no other Promise syntax appears. JSON Lines carries ordinary JSON, not strings containing JSON. In Blood, structured arguments and replies use `Value.Json` with one JSON document. Check `run.reply_kind(id)` before constructing a reply. Only data crosses the boundary; capabilities, functions, undefined, and promise handles are not valid tool arguments. Keep tool order and shapes unchanged for restore.

### Embed the Blood library

1. Pass the source and an ordered `Vec<codemode.Tool>` to [`codemode.compile`](pkg/codemode/compile.blood). Each signature specifies a unique name, input kind (`.None` for no argument), and output kind. A `codemode.Fault` reports a code and a zero-based byte offset.
2. Call [`codemode.start(move program, limits)`](pkg/codemode/run.blood). It returns a `Run` and an `Event`: `.ToolCall { id, name, arg }`, `.Waiting(calls)`, `.Done(value)`, or `.Failed(code)`. For `.Waiting`, dispatch only `calls`. Use `run.pending_ids()` or `run.accepts(id)` to check outstanding requests. Structured answers use `Value.Json(text)` with pre-encoded JSON.
3. To change workers at a call, save `run.dump()?`. Recompile the same source bytes with the same ordered signatures and call [`codemode.restore(move program, snapshot)?`](pkg/codemode/snapshot.blood). Restore executes no script instructions.
4. Deliver the result with `run.resume(id, .Ok(value))?`. Use `.Error` for a rejected request or `.Cancel` to end the run. Handle the returned event as in step 2. Drop the `Run` to abandon a wait with no pending ID.

See the [library tests](pkg/codemode/run_tests.blood) for a complete round trip and the [host implementation](pkg/host/fixture.blood) for authorization and process replacement.

### Keep state between turns

A worker holds **one** ordinary run or one session. Use separate workers for independent sessions. The host assigns a unique `session` ID and consecutive `turn` numbers (unsigned integers). Sessions always use the extended interpreter. For example, send these lines to `./cli`:

```jsonl
{"op":"open","session":7,"allow":["lookup"]}
{"op":"eval","session":7,"turn":1,"source":"let x=1; fn add(n) { x=x+n; return x }; x"}
{"op":"save","session":7}
{"op":"eval","session":7,"turn":2,"source":"add(await Tools.lookup(x))"}
{"op":"resume","session":7,"turn":2,"id":1,"value":8}
{"op":"eval","session":7,"turn":3,"source":"x"}
{"op":"close","session":7}
```

Turn 1 returns `1`. Turn 2 requests `lookup(1)`. After the reply, turns 2 and 3 both return `9`. Send a reply only after checking that the call is pending and authorized.

| Operation | Fields in addition to `session` | Result |
| --- | --- | --- |
| `open` | `allow` or `tools` | `idle` at turn 0 |
| `eval` | Next `turn`, `source`, optional `limits` and `compact` | `done`, `waiting` or `failed` |
| `resume` / `cancel` | Current `turn`; for resume, a normal reply with `id` | Continue or abort this turn |
| `save` | None | `saved` with `turn` and opaque idle `state` (`S1`) |
| `load` | Saved `turn`, `state`, original catalog | `idle` in a fresh worker |
| `resume_turn` | Active `turn`, previous idle `state`, exact active `source`, latest `snapshot` and original catalog | `ready` with pending IDs, no dispatch |
| `reset` / `close` | None | Clear bindings without rewinding the counter / destroy the session |

For a replacement during turn 2, save the idle state **before** starting turn 2. Use that state and the latest waiting snapshot (`T1`, optionally compressed) in `resume_turn`. Do not re-evaluate the script. A stale session, turn or call ID cannot consume a pending reply. While waiting, a second evaluation, save, reset or close fails with `busy`. Cancel first.

In Blood, use [`open_session` or `load_session`](pkg/codemode/session.blood), then `s.eval(turn, source)?`, `s.waiting(turn)?.dump()?`, `s.resume(turn, id, reply)?` and `s.save()?`. To continue a suspended turn, load the previous checkpoint and call `s.restore_turn(turn, source, snapshot)?`.

- Only successful turns commit. A preflight or initialization error (`Fault` in Blood) leaves the turn number unchanged. For example, if the byte budget cannot cover the root promise or its frame, retry the same turn with a larger budget. Once execution starts, failure (`Event.Failed`) or cancellation consumes that number but discards changes to bindings. This cannot undo external effects.
- Persist top-level data, undefined and directly bound functions, including named async functions. Resolve promises before storing their values. Handles, settlement records, escaping local closures and uninitialized declarations cannot be committed (`session_value`). Up to 64 top-level bindings and 16 KiB of saved state are allowed, including source fragments that introduce bindings. A rejected commit keeps the previous bindings.
- Limits apply per turn. Retained values count toward its managed-byte budget. Restore continues the original counters. The host must enforce an overall deadline, storage and lifetime quotas, recheck authorization and keep a fresh ledger keyed by session, turn and call ID across replacements. Never reuse session IDs or let the script supply checkpoints. Use a new session if the catalog changes.

### Optional snapshot compression

Use `run.dump_compact()?` or send `"compact":true` on each `start` or `resume` that should return a smaller snapshot. Restore accepts plain snapshots or `Z1:<raw byte count>:<unpadded Base64 of raw DEFLATE>`. Both the envelope and the decoded snapshot must fit 16,384 bytes. The worker keeps the original if the envelope does not reduce both storage and JSON wire bytes. Compression does not change logical limits, restore checks, or the trust model.

Run `./host snapshots` for the median of 11 warm-worker trials per mode. Save includes compilation, execution to first pause, serialization and local JSON Lines I/O. Restore includes compilation in a fresh, warmed worker. Wire bytes include JSON quotes and escaping around the snapshot. Peak managed bytes are the cumulative counter at completion, not RSS. Compression trades CPU for size.

### What the host must protect

- **Snapshot integrity.** Restore only trusted snapshots from the same runtime build. The checksum in `B1` (synchronous), `P1` (Promise), `J1` (extended), `S1` (idle session), or `T1` (session turn) detects corruption, not forgery. Keep credentials and resource handles out of script data. There is no snapshot migration or replay fallback. The field-access parser fix changes instruction positions. This build rejects earlier Promise, extended and session checkpoints. If the source still compiles, a mismatched compiler identity returns `snapshot`. Otherwise, restore can report the preflight error first. Finish or cancel those runs on the original worker build.
- **Call identity.** Store the run ID, pending call IDs, source, signatures, deadline, and snapshot together. Keep the original until the next transition succeeds. Reject stale snapshots and recheck permissions before restore, dispatch, and resume.
- **External effects.** Keep a call log. If a tool might already have completed, check its outcome before retrying. CodeMode does not retry calls or guarantee exactly-once tool execution.

The example host keeps state in memory. It survives worker restarts, not a crash of the host itself.

## Script reference

Use ASCII identifiers and separate statements with a newline or semicolon. Keep the opening `(` of a call or `[` of a subscript on the same line as its receiver. End a synchronous script with a numeric expression.

| Supported | Rules |
| --- | --- |
| Numbers | Nonnegative decimal literals default to `i32` unless the context selects `u64`. Addition checks for overflow. |
| Variables | `let` with optional `: i32` or `: u64`. Only numeric variables can be reassigned. |
| Strings and lists | Plain UTF-8 literals in synchronous scripts; the extended interpreter also accepts JSON escapes. No interpolation. |
| Control flow | `for path in paths { … }`, `if text.contains("literal") { … }`, and extended conditions below. |
| Tools | Static `Tools.name()` or `Tools.name(argument)` calls. No imports, dynamic tool names, or FFI. |

### Data expressions

- Object literals use identifier or JSON string keys. Access fields with `obj.key` or `obj["key"]`. Keys are unique after decoding and retain insertion order. A missing key is `undefined`, distinct from `null`. Keys such as `map`, `length`, `then`, and `promise` are ordinary object data. On lists and strings, `length` is an `i32` count of entries or UTF-8 bytes. Calling a built-in method requires parentheses.
- Use `true`, `false`, `!`, `+`, `< <= > >=`, `== !=`, `&&`, and `||` in that precedence order. Logical operators short-circuit and return booleans. Equality does not coerce text to numbers. Containers compare by identity. Only numbers with numbers and strings with strings support ordering. Use `if condition { ... } else { ... }`. Preflight checks tool references even in skipped branches.
- `filter` and `find` call a synchronous predicate with `(value, index, array)`. Return a boolean. `find` stops at the first match and returns undefined on a miss. `reduce` calls `(accumulator, value, index, array)` in order, starting with the supplied initial value or the first element. Reducing an empty array without an initial value is a type error. These callbacks cannot issue tools or return promises. For asynchronous work use `await Promise.all(items.map(...))` first.
- JSON integer tokens range from `-9223372036854775808` through `18446744073709551615`. Decimal and exponent forms retain their spelling for output and compare by decimal digits, not rounded floats. They must pass the finite `f64` range check and use an exponent between −10,000 and 10,000. Numeric tokens are at most 1,024 bytes. Addition is checked `i32` or `u64` arithmetic. A `json` or `number` reply can appear on either side of `+` if both operands have the same integer type. The worker checks the decoded integer width before passing a reply to an `i32` or `u64` tool. Strings and decimals are not converted.
- Each structured tool document is limited to 16 KiB, 1,024 expanded values, 32 container levels, 64 entries per container, and 1,024 UTF-8 bytes per decoded key or string. Repeated references count at each occurrence. The 1,024-value limit (`node_limit`) applies to tool arguments and replies, not final results. Final results charge every emitted byte, including repeated lists, against `output`. The snapshot and total managed-byte limits are separate.

### Functions, errors and text

Use `fn name(a, b) { return ... }` or `async fn name(a, b) { return await ... }`. Declarations take effect in order. A function captures live bindings, including its own name for recursion. Parameters can shadow outer bindings. Missing arguments are undefined, extra arguments are ignored, and falling through returns undefined. All frames share one budget; active calls are limited to 32 nested frames.

[Recover from a failed lookup](examples/recover.blood):

```blood
async fn lookup(n) {
    try { return await Tools.lookup(n) }
    catch (reason) { return 0 }
}
let values = await Promise.all([lookup(7), lookup(9)])
values.reduce((sum, n) => sum + n, 0)
```

`try` handles thrown values, script type errors and **awaited** rejections. Returning a promise without awaiting it passes failure to the caller. Use `throw reason` to rethrow. Bad host replies, cancellation, hard limits and preflight failures cannot be caught. Revoke a tool in the host by stopping the run, not by sending a catchable tool error.

`" 甲,乙 ".trim().split(",").join(" / ")` returns `"甲 / 乙"`. Trim removes Unicode whitespace. Split retains empty fields; an empty separator yields Unicode scalars, not bytes. Join accepts only strings. `"abab".replace("ab", "x")` gives `"xx"`: every non-overlapping literal match is replaced, and an empty search string raises a type error.

### Promise API

CodeMode adds JavaScript-style Promise methods to its script language. It does not run JavaScript. Scripts using structured data, extended expressions, functions, `try`, `Promise` calls, `await`, arrow functions, or chain methods use Promise mode throughout, including calls before the first `await`. The final expression is automatically awaited. Arrays, text, numbers, and settlement records can be returned as JSON. Undefined results become `null`.

| API | Behavior |
| --- | --- |
| `new Promise((resolve, reject) => { resolve(42) })` | Runs the executor immediately. The first resolution, rejection, or thrown value wins. Returning a value does not settle the promise. |
| `Promise.withResolvers()` | Returns `promise`, `resolve`, and `reject`. Use fields or `let {promise, resolve, reject} = Promise.withResolvers()`. |
| `Promise.resolve(value)`, `Promise.reject(reason)` | Adopt a promise or fulfill with a value; reject with a reason. Both arguments are optional. |
| `Promise.try(fn, arg1, arg2)` | Calls the function now with zero or more arguments. Adopts its result or rejects if it throws. |
| `p.then(onValue, onError)`, `p.catch(onError)` | Return a new promise. Missing or non-callable handlers pass through the original outcome. A handler can return a value or promise, or `throw` a reason. |
| `p.finally(cleanup)` | Waits for cleanup and preserves the outcome unless cleanup throws or rejects. |
| `Promise.all(items)` | Returns values in input order or rejects on the first rejection. |
| `Promise.allSettled(items)` | Waits for all outcomes. Each record has `status` and either `value` or `reason`. |
| `Promise.race(items)` | Uses the first fulfillment **or** rejection. An empty race stays pending. |
| `Promise.any(items)` | Uses the first fulfillment. If none succeed, rejects with an `AggregateError` whose `errors` are in input order. |

The four group methods accept arrays, tool lists, or strings (one item per Unicode scalar). Plain values count as fulfilled. With empty input, `all` and `allSettled` produce `[]` and `any` rejects with an empty error list. A non-iterable input, including a scalar JSON number, rejects the group promise with `"TypeError"`. A losing promise is still usable if the script awaits it later.

Callbacks use `x => x + 1` or `async x => { return await Tools.lookup(x) }`. Use `return` in block bodies. Use `await` at the top level or inside an `async` callback. Access results with `items[0]`, `items.length`, or `items.map((item, i) => ...)`. There are no custom JavaScript objects, thenables, subclasses, or timers.

Ready callbacks run in first-in, first-out order before a worker pauses. Blood's `std.VecDeque` holds those jobs. Scoped `std.tasks` operations join their children before leaving the scope; they cannot transfer a live wait to another worker. CodeMode saves the pending work as data instead.

### Failures

The CLI reports `failed` with a `code` and an `at` byte offset (`0` when not applicable).

- `syntax`, `unknown_tool`, or a statically known `argument_type` error: validation failed before dispatch, even inside an unused callback. Preflight checks known fields and elements of literal arguments. It distinguishes a missing object field from an operation that throws. For example, `{}.length` is `undefined`, but `null.length` raises a catchable `TypeError`. It rejects resolver handles, including those nested in JSON payloads or read from known `Promise.allSettled` rejection reasons. A field named `resolve` can still hold ordinary JSON data. If a callback result or a computed index determines the argument type, the worker checks the argument before issuing that call.
- `stale_reply`: the ID does not match a pending call, or the run has ended. A mismatched ID leaves the pending call intact.
- In Promise mode, `error: true` rejects that tool promise with `"tool_error"`. Use `.catch` or `allSettled` to handle it. A rejection without an observer when the ready queue drains ends the run with `tool_error`, `aggregate_error`, or `unhandled_rejection`.
- `reply_type`, `cancelled`, `overflow`, a synchronous `tool_error`, or an exhausted run budget: the run has ended. Do not send another reply.
- `snapshot`: the snapshot is damaged or incompatible. `message`: the worker could not accept the protocol message.

### Limits

| Resource | Maximum | Failure code |
| --- | ---: | --- |
| Source / nesting | 4,096 UTF-8 bytes / 32 levels | `source_limit` / `depth_limit` |
| Input line, excluding LF | 65,536 bytes | `message_limit` |
| String / list or tool table | 1,024 UTF-8 bytes / 64 items | `string_limit` / `collection_limit` |
| Snapshot, including header | 16,384 bytes | `snapshot_limit` |
| Steps (including Promise jobs) / tool requests | 10,000 / 64 | `step_limit` / `call_limit` |
| Managed bytes | 65,536 | `memory_limit` |
| Output | 20 bytes for a decimal answer; 16,384 JSON bytes in Promise mode | `output_limit` |

Lower `steps`, `calls`, `bytes`, or `output` at start with [`codemode.Limits`](pkg/codemode/limits.blood) or the CLI's `limits` object. The default `output` budget is 16,384 bytes. For synchronous scripts, the runtime caps it at the 20 bytes needed for the largest integer. Values above the configured maxima fail with `limits`. Restoring a snapshot does not reset the counters.

Managed bytes measure work, not process memory. Synchronous slots, values, and list entries cost eight bytes plus UTF-8 payloads. Promise runs also charge for bindings, captured variables, promises, and queued work. Discarding a value does not refund its cost. A large batch can hit the snapshot limit before the tool count limit.

The [example host](pkg/host/worker.blood) enforces one five-second deadline across tool waits and worker restarts. Each worker gets two CPU seconds, 256 MiB of address space, 32 file descriptors, and no core dumps. These limits do not isolate tenants.

## bd terminal coding agent

`bd` works in the directory where you start it. It is a separate application, not a mode of the CodeMode interpreter. On Linux, use the Blood and Clang versions in [Quick start](#quick-start), Bash, `/proc`, and HTTPS curl 8.4 or later at `/usr/bin/curl`.

From the repository root, fetch the locked Blood dependencies and build `bd`:

```sh
blood pkg fetch
blood build bd.main
./bd
```

To run `bd` from another repository, first check that `command -v bd` does not name another program. Install the binary in a directory on your `PATH`:

```sh
mkdir -p "$HOME/.local/bin"
install -m 755 ./bd "$HOME/.local/bin/bd"
export PATH="$HOME/.local/bin:$PATH"
bd
```

After signing in, run `bd --prompt "print hello world"` (or `bd -p "print hello world"`) to send the first message automatically. The interactive chat stays open for follow-up messages.

### Agent Skills

`bd` reads the same directory-based `SKILL.md` files as Pi from `.agents/skills/`. No Pi installation is required. For example, start `bd` in this checkout and choose **Allow for this process**. After signing in:

1. Ask “How do I run the Blood workspace tests?” The model sees the names, descriptions and absolute paths of the available skills. It can use `read` to load a matching skill and its references. The first request does not include their bodies.
2. To select the skill yourself, type `/skill:`, use the arrow keys and Tab to complete a name, then enter a request such as `/skill:blood-cookbook Explain how to run the workspace tests`. Enter sends the instructions without the frontmatter, followed by your request, as one user message. You can omit the request. The transcript and ↑ show the original command.

**Sources and trust.** Inside a Git repository, bd looks for `.agents/skills/` in the starting directory and each parent through the nearest `.git` directory or worktree file. Outside Git, it checks only the starting directory. It asks before indexing these project sources. If the paths span several screens, select **Next sources** to review each page before allowing access. The default, Esc and Ctrl+C skip them. Review unfamiliar instructions and supporting files first. Trust applies only to the listed roots for this process. Personal skills in `~/.agents/skills/` load without a prompt. Nested sources have separate access boundaries. An enclosing source cannot grant access to a project source that appears during confirmation, is skipped, or is replaced on disk. A skipped directory stays excluded from enclosing sources even if renamed and reloaded in the same process. bd does not use Pi's private directories, packages or trust settings.

`-p` and `--prompt` skip project skills rather than wait for input. To enable them for a trusted checkout, put the flag first:

```sh
bd --trust-project-skills -p "/skill:blood-cookbook Explain the tests"
```

Within each source, bd searches subdirectories recursively in sorted order. The nearest project wins, then its parents, then personal skills. On a name collision, bd keeps the first valid skill and reports both paths. Run `/reload` while idle to rescan. New or replaced project roots need consent. If settings validation fails, neither the settings nor the index changes. Resuming a conversation uses the current index and does not replay old commands.

**Create a skill.** For example, save this as `~/.agents/skills/check-docs/SKILL.md`:

```markdown
---
name: check-docs
description: Check command examples when editing a README.
---

Compare each command with the CLI help. Report unsupported options.
```

The YAML description must be a nonempty string of at most 1,024 characters. The name defaults to the containing directory. Use 1–64 lowercase ASCII letters or digits, with single hyphens between groups. Set `disable-model-invocation: true` to omit the skill from the model's catalog but keep its slash command. This does not restrict file access. Other fields do not grant tool permissions. Skills with invalid metadata or no instructions are skipped. The limits are 16 KiB for frontmatter, 256 KiB per skill file, 16 directory levels, 8,192 directory entries, 256 skills and 64 KiB of catalog entries.

**Access and privacy.** For an indexed skill outside the starting directory, `read` can also open its file and regular files under its directory, such as `references/recipes.md`. Resolve references relative to the directory containing `SKILL.md`. This exception does not extend `write` or `edit`. bd rejects linked files and directories except for the personal `~/.agents/skills` entry itself: it may link to a directory under your home, outside `~/.bd/`, if you own both the link and the target. If a skill changes, use `/reload`.

Discovery and expansion do not run scripts. Skills can still influence the model's tool calls, including unsandboxed Bash. The provider and plaintext conversation journal can receive catalog paths, expanded instructions, arguments and file contents. Keep secrets out of skills and their directories.

### Full-screen terminal

`bd` uses the terminal's alternate screen. It shows the project and activity at the top, with the prompt and model status at the bottom. The conversation wraps to the window width, including after a resize. On exit, `bd` restores the previous terminal screen.

- Type `/` at an idle prompt to list local commands. Type more to filter the list, use ↑ and ↓ to move, Tab to complete, Enter to run, or Esc to dismiss suggestions without clearing your input. For example, `/mod` followed by Enter opens the model picker.
- Use `/reload` while idle to refresh skills and apply model, auto compact, Bash approval and debug changes from `~/.bd/settings.json` without clearing the conversation or input history. If the file is invalid or the provider changed, the current settings stay in effect. Restart `bd` to switch providers.
- Use `/resume` while idle to pick a previous conversation (most recently modified first). Use ↑/↓ and Enter to resume, or Esc to cancel. The list includes conversations from other projects and logins. Your next message uses the current directory, account and model, and continues the same journal. No tools are replayed. Outstanding calls are marked interrupted; they may have had side effects. Unsent steers and follow-ups appear in submission order for review only, never as active work. Truncated JSON records and journals over 64 MiB cannot be resumed.
- Use `/compact` at an idle prompt to summarize the conversation in the background, even when Auto compact is off. This makes an extra model request that may incur charges. A shorter summary replaces earlier context for future requests without deleting the transcript or input history.
- Use `/new` at an idle prompt to start a fresh session. It clears the conversation and input history but keeps your sign-in, model and settings. It does not undo file changes.
- At the chat prompt, press ↑ to recall messages you sent in this session and ↓ to return to newer messages or your unfinished draft. Recalling a different entry refreshes slash suggestions even after Esc. Press Enter to send the edited message.
- Use the mouse wheel or Page Up and Page Down to scroll the conversation, including tool calls, while a task runs. Scroll to the end to follow new output again. Scrolling and resizing do not pause Bash commands.

### First session

1. Enter `/login`. Move with ↑ and ↓, confirm with Enter, or cancel with Esc.
   - **Sign in with an account** uses Codex OAuth. Open the displayed URL, sign in with OpenAI, then paste the **full localhost redirect URL** into the hidden field in `bd`. Copy it from the address bar even if the page fails to load. There is no local callback server. If a delayed paste cancels the hidden field, `bd` discards the paste. Open `/login` and try again.
   - **Sign in with an API key** uses the OpenAI API. Enter your key in the hidden field. Saving a key checks its format, not account access. Requests can incur charges.
2. Use `/model` to choose a model from the active provider's catalog. The catalog does not guarantee account access. Use `/thinking` to choose a reasoning effort. The footer shows the active level. `default` leaves effort up to the provider. bd remembers your choice and uses the default when a model lacks that level. `/settings` shows the sign-in method, model, Bash approval mode and debug mode. It opens the same model picker.
3. Ask for a change, for example: “Read the project instructions and find where the login menu is defined. Explain how to change the wording.” Only start `bd` in a project whose files you can share with the provider.

| Key | Behavior |
| --- | --- |
| Enter | Send a new task. While busy, steer the current task: let the current request or tool group finish, skip undispatched calls, and send the correction before the next group. |
| Shift+Enter | Insert a line break without sending (requires a terminal that distinguishes Shift+Enter from Enter). |
| Alt+Enter | While busy, queue a follow-up. Follow-ups start in order after the previous task finishes. |
| ← / → or Ctrl+B / Ctrl+F | Move one character, keeping combined characters and emoji together. |
| ↑ / ↓ | Move between draft lines. At the first or last line, browse sent messages or restore the draft. When suggestions are visible, change the selection instead. |
| Home / End or Ctrl+A / Ctrl+E | Go to the start or end of the draft, or the first or last picker item. While browsing conversation history, End returns to live output first. |
| Ctrl+U | Clear the input. |
| PgUp / PgDn or mouse wheel | Navigate the open picker or command suggestions; otherwise scroll the conversation. |
| Ctrl+C | Stop work and discard queued inputs, cancel a selection, or clear the input. At an empty idle prompt, exit. |
| Ctrl+O | Toggle all tool details, even while busy. Expand to see every command in the active group and previous text results. Press again to restore the summaries. |
| Ctrl+D | Exit and keep queued inputs for review in `/resume`. |

`bd` shows assistant text as it arrives, then formats the completed reply as Markdown. You can keep typing, scroll back, or press End to follow live output. If you stop a reply or the connection drops, the partial text stays on screen marked **Interrupted response**. It isn't saved or sent back to the model. Tools run only after the entire response passes validation.

In terminals that support the [Program Status Protocol](https://www.superlogical.com/rex/docs/build/program-status), such as Rex, you can check `bd` from another tab. `bd` automatically sends OSC 7501 when its status changes. It stays `working` across tools, steering and queued follow-ups. Waiting for sign-in input is `blocked` with `kind=auth`. Completion reports `done`, failure that stops the task reports `error`, and cancellation returns to `idle`. A manual `/compact` reports its own result unless you start other work. Background auto compaction does not replace the task status. Reports contain only `app=bd`, the state and, when blocked, the kind. They never include prompts, commands or credentials. Terminals without support should ignore them.

The progress row above the input (the header in compact windows or when scrolling) counts whole seconds from the start of the current turn, including model requests, tools, waits and steering. A queued follow-up starts a new clock. Completion, cancellation and errors clear it. Set `BD_REDUCED_MOTION=1` to hide the spinner without hiding elapsed time. On narrow screens the phase takes priority over the timer.

`BD_DENSITY=compact` keeps the single-line input style and hides the context meter. `BD_DENSITY=detailed` starts with tool results expanded. By default, bd uses a framed input when there is room. `BD_THEME=mint` switches the header and frame accent to mint. `BD_FILE_LINKS=1` enables OSC 8 file links for successful native file operations with visible relative paths in supported terminals. These link to the machine running bd, so leave this off for remote sessions.

Edit summaries count removed and added lines in the replacement fragments, not the project's Git diff. Ctrl+O shows up to 12 changed lines per edit, clipped to 160 columns each. The completion count covers distinct successful native Edit and Write paths, not changes made through Bash.

`BD_THEME=auto` (default) uses the background index in `COLORFGBG` at startup, falling back to dark if unavailable. If your terminal does not advertise its background, start with `BD_THEME=light bd` or `BD_THEME=dark bd`. This changes bd's palette, not the terminal background. Run `python3 scripts/bd-contrast.py` to check text contrast on both reference themes.

In the transcript, `…` marks the current operation. Two or more consecutive successful inspections fold into one `✓` row. Counts are calls, not unique files: native Read and simple Bash `cat`, `rg`/`grep` and `ls` qualify. A single call stays on its own row. Messages, turn boundaries, writes, edits, other Bash commands, warnings, failures, skips and interruptions split groups. Ctrl+O shows the original commands and results with terminal controls made visible. It does not rerun tools or change the draft or model history.

Use slash commands while idle. They are local except for `/skill:name`, which sends a message, and `/compact`, which requests a summary. If another `bd` is updating `~/.bd/`, retry after it finishes. Signing in starts a fresh conversation. If another instance changes the active account or API key, sign in again before continuing. If the `~/.bd/` directory is moved or replaced, `bd` stops. Restart it before continuing. On a failed model request or cancellation, `bd` stops and shows which queued prompts did not run. A tool failure is returned to the model so it can try a correction. Stopping does not undo changes.

### What bd can access

**Bash no longer asks you to confirm commands. It runs without a sandbox in both modes.** A command can read credentials, access the network, or change files outside the starting directory with your permissions. Project file changes also run automatically.

At startup, `bd` shows the active mode. While idle, use **/settings → Approval** to select one:

1. **YOLO (default)** runs each valid Bash call immediately. This also applies when upgrading from a version that prompted for each command.
2. **Auto** lets the same model decide whether to run each command as it proposes it. The model provides a reason, a risk estimate, and a yes/no decision. A skipped call returns `Skipped by model: <reason>` and the task continues. The risk estimate does not block a command. There is no separate review request. **Auto is not a security boundary.**

A saved change applies to the next request without clearing the conversation. Esc cancels the selection. An invalid call returns an error without running the command. Model requests include conversation history and tool results. The agent does not install or restart itself. Review the diff before rebuilding.

bd runs up to four consecutive calls from one model response concurrently: reads together, writes and edits to different paths together, or Bash commands together. It waits between groups and returns results in call order. Changes to the same file run in order, including through bind mounts. For new paths, bd compares the first differing names below the same directory. It serializes changes when the names could share a case-insensitive 8.3 short name or when punctuation or Unicode makes that comparison uncertain. If you stop a group, bd keeps completed results in call order and marks unfinished calls as interrupted. **Bash commands can affect the same files.** bd does not infer shell dependencies; the model should request dependent commands in separate rounds. Each command has its own approval decision. If a write, edit or Bash command fails, bd skips undispatched actions in that response except reads. Already dispatched calls may still change files. Stopping does not roll those changes back.

- `read` can open files inside the starting directory and [indexed skill directories](#agent-skills) without asking. It streams UTF-8 files, including files larger than 8 MiB. `offset` is the first line (1-based) and `limit` is the maximum number of lines. Both accept positive integers or `null` (default: start of file, through EOF). Ranged reads report the actual range and total line count. If a successful result would start with `Error:`, bd adds `File contents:` before sending it to the model. The plain-text tool APIs apply the same label. `Approval.run` returns the typed result without this label. Each page holds up to 2,000 lines or 50 KiB, whichever comes first. A truncated page gives the next `offset`. If a single line cannot fit, bd shows both ends and points to the next line if requested.
- Image reads ignore line ranges. bd accepts PNG, JPEG, WebP and static GIF files up to 8 MiB and 16 million pixels. Images that fit within 2,000 × 2,000 pixels and 4.5 MiB after base64 encoding keep their original bytes. bd resizes or recompresses larger images without upscaling or changing the source file. It reports an error if the image cannot be converted safely.
- `write` creates or replaces a file, including missing parent directories. `edit` takes a nonempty `edits` array of `old_text`/`new_text` pairs for one UTF-8 file up to 8 MiB. Each nonempty `old_text` must match exactly once in the original file, without overlapping other matches. bd validates all edits and checks for file changes before publishing one replacement. Avoid editing the file from another process: the check and replacement are not one atomic operation. Writes and edits stay inside the starting directory. File tools reject links, `..`, and the bd configuration directory.
- `bash` starts in the project directory. It has no interactive input and a 10-minute timeout. Results over 2,000 lines or 50 KiB show the beginning and end. Large output alone does not stop the command.

Before sending a model request, bd checks the full context and the 8 MiB request limit, including history, base64, JSON and curl escaping. If the complete input cannot fit, bd waits for any active compaction or stops with an explanation instead of silently dropping messages or tool results.

**/settings → Auto compact** sets `compaction_threshold` in `~/.bd/settings.json` (integer percent, default `60`, `0` disables, maximum `100`). At the threshold, bd sends the current model a separate background request for a handoff. It may start earlier to reserve room for output. The header shows estimated context use and **Compacting**. This extra request can incur charges, and switching to the summary may invalidate cached input. Changing the threshold affects future decisions, not a running request.

After a successful handoff, new requests use the fixed instructions, one summary and every message since the snapshot. The visible transcript and original journal records are unchanged. `/resume` restores the latest valid checkpoint. Ctrl+C can stop a turn waiting for capacity.

`~/.bd/settings.json` remembers the provider, model, `approval` (`"yolo"` or `"auto"`) and `debug` (`true` or `false`). A missing `approval` defaults to `"yolo"`. An invalid value stops startup. You can set approval before signing in. If a save fails, the current approval mode stays active. If `bd` warns that a **model** change could not sync the directory, the new model is active but a crash may undo that change.

`~/.bd/auth.json` stores **plaintext secrets** separately for each provider. Keep the directory at mode `0700` and its files at `0600`. If a token refresh fails or you cancel it after it starts, `bd` can sign you out. It keeps your model preference. Use `/login` again. A failed refresh may already have consumed its token, so `bd` does not retry it. Never paste a key or callback URL into chat.

`bd` saves each conversation in `~/.bd/sessions/<session-id>.jsonl` starting with the first prompt. New session IDs are lowercase UUIDv7 values, such as `017f22e2-79b0-7cc3-98c4-dc0c0c07398f`. The first 12 hexadecimal digits reveal the approximate time of the first save in Unix milliseconds. Within one run of `bd`, new IDs sort in creation order, even if two saves occur in the same millisecond or the clock moves backward.

`/new`, signing in and restarting `bd` start fresh conversations without deleting or reloading old files. Use `/resume` to continue older conversations in their original files. No conversion is needed.

The journal contains model history (messages including developer instructions, tool calls and results, including images as base64 data URLs) and separate queue and summary checkpoint records. Submitted steers and follow-ups are saved immediately, even if later cancelled. Login forms and unsubmitted drafts are excluded. These files are **plaintext**, even with debug mode off. They can contain sensitive project data and command output. Remove old files when you no longer need them.

### Debug logging

While idle, open **/settings → Debug mode**, select **On** and press Enter. You can do this before signing in. The change takes effect immediately without clearing the conversation. Esc cancels. A missing `debug` setting means **Off**. A non-boolean value prevents startup.

`bd` appends one JSON object per line to `~/.bd/debug.log`, not to the project. Run `tail -f ~/.bd/debug.log` in another terminal to follow it. Entries record startup, activation, login attempts, model requests, background compaction, capacity waits and tool runs. Model and compaction entries include token counts and cached input tokens when reported by the provider. They include timestamps, tool types, results, elapsed milliseconds and error categories or HTTP status codes. They exclude credentials, URLs, conversation text, paths, commands and tool output.

Model and tool events share a local `turn_id` for each user turn. A successful `model.finish` records `tool_calls`, the number proposed by the model (including zero), even if some never run. On `tool.finish`, `ranged` indicates a non-null read offset or limit, and `edit_count` counts requested replacements. For tools that return a result, `output_bytes` counts UTF-8 text before adding the `File contents:` label, plus any returned image bytes before base64 encoding. `truncated` means the tool cut output to fit its size limit, not just that a range was requested. Unavailable or inapplicable fields are omitted.

Choose **Off** to stop writing. Other running instances keep their current setting until you run `/reload` or restart them. The log is not rotated or deleted automatically. After you stop logging in all instances, you can delete it. If `bd` cannot write the log, it warns you and continues. Use a regular file at mode `0600` with no symlinks or extra hard links.

### Offline terminal check

After building `bd.main`, run `uv run --no-project scripts/bd-smoke.py` with Python 3.11+ and Bubblewrap on Linux with user namespaces enabled. This [PTY test](scripts/bd-smoke.py) runs the binary with a temporary home, isolated network, and scripted curl responses. It checks OSC 7501 reports and exercises delayed streaming, split UTF-8 and Markdown, disconnects, resizing, command completion, scrolling, both sign-in methods, model selection, the queue, all four tools, both Bash modes, debug logging, [Agent Skills](#agent-skills), cancellation and terminal restoration. It does not verify live OpenAI access.

## Generate text from a Blood application

[`pkg/ai`](pkg/ai) is a separate Blood library. It does not add commands to the CLI or give CodeMode scripts access to a model. On Linux, install curl 8.4 or later with HTTPS support at `/usr/bin/curl`. A workspace application can use this manifest:

```blood
Package {
    name: "chat"
    caps: [.Clock, .Process, .Random]
    deps: [Dep { name: "ai", caps: [.Clock, .Process, .Random] }]
}
```

Choose a provider with `ai.provider(id)`, list its models with `provider.models()`, then call `provider.model(id)`. The built-in [catalogs](pkg/ai/models.blood) do not guarantee account access. The same ID can have different limits on each provider.

### OpenAI API key

Pass a literal key from your application's secret store. Requests go to the OpenAI Responses API and can incur charges.

```blood
pub fn ask_openai(key: str, prompt: str) -> ai.Completion
    needs { std.sys.Process, std.sys.Clock } fails { ai.Error } {
    let model = ai.provider("openai")?.model("gpt-4.1-mini")?
    let credential = ai.Credential.ApiKey { key: key.clone() }
    ai.complete(model, credential, [ai.Message { role: .User, content: prompt.clone() }])?
}
```

### Codex OAuth

Call `let login = ai.begin_login()?` with `std.sys.Random`. Open `login.url` in the user's browser. Your application must collect the full redirect URL at `http://localhost:1455/auth/callback` and pass it to `ai.finish_login(login, callback)?`. The library does not start a listener. Keep the returned credential for ChatGPT Codex requests.

```blood
pub fn ask_codex(credential: ai.Credential, prompt: str) -> ai.Completion
    needs { std.sys.Process, std.sys.Clock } fails { ai.Error } {
    let model = ai.provider("openai-codex")?.model("gpt-6.1-sol")?
    ai.complete(model, credential, [ai.Message { role: .User, content: prompt.clone() }])?
}
```

Both examples return `.text` and optional `.usage` after the response completes. Pass messages in conversation order, including earlier `.Assistant` replies. Codex sends `Follow the instructions in the conversation.` as its top-level instruction and keeps `.Developer` messages in order. It uses server-sent events internally. Requests have a 120-second curl timeout and an 8 MiB limit each for the curl input and response body. The library does not follow redirects, retry, switch providers, or refresh automatically.

For a vision-capable model, attach one or more images to a user message in `ai.complete` or `ai.respond`. Supply encoded file bytes (`Vec<u8>`) in PNG, JPEG, WebP or non-animated GIF format. The library sends text first (omit it with `content: ""`), then images in order as base64 data URLs. The 8 MiB request limit includes that encoding and all conversation history. File paths in text are not read automatically.

```blood
let message = ai.Message {
    role: .User
    content: "What does this screenshot show?"
    images: [ai.Image { format: .Png, data: move png_bytes }]
}
```

**Protect credentials in your application.** Keep a separate record per provider. `ai.encode_credential` and `ai.decode_credential` handle one plaintext JSON record, not a file. OAuth `expires` is Unix time in milliseconds. When `credential.expired()` is true, call `ai.refresh(credential)?` and securely replace the old record with the returned one before the next request. Keep credentials, login state and callback URLs out of logs, scripts, worker messages and snapshots.

### Function calls

Use `ai.respond(model, credential, input, tools)` for one Responses request with tools. Each [`ai.Tool`](pkg/ai/tools.blood) has a name, description, and ordered list of required parameter names. Arguments form a flat object. Each parameter is a string by default. For example:

```blood
let tools = [ai.Tool { name: "read", description: "Read a project file", parameters: ["path"] }]
let input: Vec<ai.Item> = [.Message(ai.Message { role: .User, content: "Read README.md" })]
let reply = ai.respond(model, credential, input, tools)?
```

For incremental text on either provider, use `ai.respond_stream(model, credential, input, tools, effort, multiple_calls) { delta => … }`. The callback receives provisional text fragments, not tool arguments. Replace the preview with the returned `Completion.text` rather than appending it. Only the successful return value contains verified calls and usage.

For a JSON boolean or a restricted set of strings, include the parameter name in `parameters` and specify its type in `types`:

```blood
let tool = ai.Tool { name: "choose", description: "Choose a size", parameters: ["size", "apply"] }
tool.types.insert("size", .StringEnum(["small", "large"]))
tool.types.insert("apply", .Boolean)
```

`ai.validate_call` returns a string map. For a boolean parameter, it accepts only JSON `true` or `false` (not quoted strings) and returns the corresponding text `"true"` or `"false"`.

A reply can contain text, calls, or both. Keep assistant text in the history and append each `.Call` with one matching `.Output { call_id, output }` or `.ImageOutput { call_id, output, image }`. Before dispatch, use `ai.validate_call(tools, call)` to check the name, argument types, and exact keys. Return a tool error for invalid arguments or a denied call. The library does not execute tools. See [the agent loop](pkg/agent/loop.blood) and [the coding tools](pkg/coding-agent/tools.blood).

## Run the CLI on WASI

Blood 0.0.22 builds the same entry point for WASI Preview 1. The Linux host is not part of this artifact. With `wasm-ld` and Node.js 26.15.1, run the parity test from the project root:

```sh
blood pkg fetch
blood build cli.main
out=$(mktemp -d)
trap 'rm -rf -- "$out"' EXIT
blood build cli.main --target wasm32-wasip1 -o "$out/cli.wasm"
node scripts/wasi-smoke.mjs ./cli "$out/cli.wasm"
```

Deploy `cli.wasm` with stdin and stdout connected to the same private JSON Lines channel. Give each run or session its own instance and allow only `fd_read`, `fd_write` and `proc_exit` from `wasi_snapshot_preview1`. Do not provide directories, environment variables, sockets or threads. The [test runner](scripts/wasi-smoke.mjs) caps linear memory at 1,024 pages (64 MiB) in the in-memory module before instantiation. A parent process kills each worker after 10 seconds. These are host controls, not guarantees provided by the artifact. Set equivalent limits in your runtime and separately limit the host process. Node's experimental WASI API alone is not a security boundary.

CI runs the same transcripts on native and WASI workers, including restoring plain and compressed waits, partial Promise batches and sessions in fresh instances in both directions. Interchange requires the same build, source, ordered signatures and snapshot format. Do not assume compatibility across builds.

## Development

To run `blood check` and `blood lint` on the whole workspace before each commit, run `prek install` once from the repository root. Run `prek run --all-files` to check the workspace manually.

Rebuild both executables as in [Quick start](#quick-start) before running the integration tests. They inspect Linux `/proc`. Like [CI](.github/workflows/ci.yml), disable cached test results so changes to the binaries and example scripts take effect.

```sh
BLOOD_NO_VERDICT_CACHE=1 blood test
blood lint
```

For core tests only, run `blood test pkg/codemode --engine vm`. This does not require either executable.

<details>
<summary>Measure startup, restart, and reply latency</summary>

Run `./host measure` after building. These are example medians of 21 runs on Linux x86-64 with a Ryzen 9 7950X3D, Blood 0.0.22, Clang 21.1.8, and util-linux 2.41.3.

| Script / pause ID | Cold check | First call | Restart to ready | Reply to next event | Total tool time | Snapshot |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| lookup / 2 | 1,080 µs | 1,103 µs | 1,272 µs | 57 µs | 1 µs | 288 B |
| filter / 3 | 1,101 µs | 1,060 µs | 1,222 µs | 70 µs | 3 µs | 348 B |

Cold check and first call each start a fresh worker and include compilation. Restart includes closing the old worker, starting the new one, recompiling, and restoring. The [measurement code](pkg/host/measure.blood) includes local protocol overhead and reports in-memory tool time separately. It excludes build time and does not flush OS caches.

</details>

<details>
<summary>Why does CodeMode use its own interpreter?</summary>

Blood 0.0.22 does not expose a way to save a running script and resume it in another process. Its [compiler test path](https://github.com/anomalyco/blood/blob/v0.0.22/compiler/check/try_catch_join_e2e_tests.blood#L212) checks and links source into Blood's intermediate representation. [`eval_run`](https://github.com/anomalyco/blood/blob/v0.0.22/compiler/eval/interp.blood#L2299) returns an answer or a failure, while the [private execution loop](https://github.com/anomalyco/blood/blob/v0.0.22/compiler/eval/interp.blood#L2762) owns the instruction position and stack. CodeMode keeps that state in its own `Run` so it can save it at a tool call.

The [compiler package](https://github.com/anomalyco/blood/blob/v0.0.22/compiler/package.blood) also requires capabilities the core does not have. To reproduce this boundary, run the following in a new, empty temporary directory with Blood 0.0.22. The final command should reject the dependency because it requires `.Net`.

```sh
curl -fsSL https://codeload.github.com/anomalyco/blood/tar.gz/refs/tags/v0.0.22 -o source.tar.gz
tar xzf source.tar.gz --strip-components=1 blood-0.0.22/compiler blood-0.0.22/pkg/core blood-0.0.22/pkg/binfmt blood-0.0.22/pkg/diff blood-0.0.22/pkg/verify
mkdir probe
echo 'Workspace { members: ["compiler", "pkg/*", "probe"] }' > workspace.blood
echo 'Package { name: "probe", caps: [], deps: [Dep { name: "blood" }] }' > probe/package.blood
echo 'namespace probe; pub fn pause(h: blood.eval.Heap) -> u64 { h.cells.len() }' > probe/probe.blood
blood check probe/
```

</details>

### Releases

For user-facing changes, use [Changenote 0.18.0](https://github.com/changenote/changenote/releases/tag/v0.18.0) or later. For example:

```sh
changenote add update-cli --package codemode --bump patch --message "Update the CLI."
changenote status
```

Commit the note instead of editing versions by hand. On pushes to `main`, the [release workflow](.github/workflows/release.yml) manages a release PR. The [configuration](.changenote/config.json) keeps the library and CLI at the same version and excludes the test host.

## License

[MIT](LICENSE)
