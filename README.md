# CodeMode

CodeMode lets your application pause a script at a tool call and resume it in another process **without repeating earlier calls**.

The **worker** checks and runs a small subset of [Blood](https://github.com/anomalyco/blood) with Promise support. Your application is the **host**: it decides which tools the script can use and runs them. CodeMode is experimental, not a security sandbox.

For the separate terminal coding agent, see the [bd guide](docs/bd.md). It explains how to use [Agent Skills](docs/bd.md#agent-skills) on demand or with `/skill:name`.

## Quick start

On Linux, install [Blood 0.0.22](https://github.com/anomalyco/blood/releases/tag/v0.0.22), Clang 16 or later, and `prlimit` from util-linux. From the repository root, build the worker and example host, then run the [lookup script](examples/lookup.blood):

```sh
blood pkg fetch
blood build cli.main
blood build host.main
./host lookup
```

The host prints `44`. Its `lookup` tool doubles the number it receives:

```blood
let first = Tools.lookup(7)
first + Tools.lookup(first + 1)
```

The first call returns `14`. When the worker requests `lookup(15)`, the host saves a **snapshot** of the script's state and stops the worker. A new worker restores `first` and the pending call, accepts the reply `30`, and returns `14 + 30`.

## Usage

You can act as the host by sending one JSON object per line to `./cli`. This script requests two lookups at once. Supply the second result first:

```sh
./cli <<'JSON'
{"op":"start","source":"Promise.all([Tools.lookup(7), Tools.lookup(9)])","allow":["lookup"]}
{"op":"resume","id":2,"value":18}
{"op":"resume","id":1,"value":14}
JSON
```

The worker returns one response per line:

| Status | What happened |
| --- | --- |
| `waiting` | The worker requests `lookup(7)` and `lookup(9)` with IDs `1` and `2`. |
| `waiting` | The worker has saved `18`. Only ID `1` is still pending. |
| `done` | `value` is `[14,18]`. `Promise.all` keeps the order of the calls, not the replies. |

To replace the worker after either `waiting` response, send the latest `snapshot`, original `source`, and tool catalog to a fresh worker with [`restore`](docs/codemode.md#try-the-json-lines-protocol). It reports the pending IDs without requesting those tools again.

## Documentation

- [CodeMode examples](docs/codemode.md#examples) — follow a worker restart, filter documents, or query structured data.
- [Host integration](docs/codemode.md#connect-a-host) — use JSON Lines or embed the Blood library, save sessions, and protect snapshots.
- [Script reference](docs/codemode.md#script-reference) — check syntax, Promise methods, errors, and resource limits.
- [WASI](docs/codemode.md#run-the-cli-on-wasi) — build and test the WebAssembly worker.
- [AI library](docs/ai.md) — call OpenAI models from a Blood application.

## Contributing and license

See the [development guide](docs/development.md) for workspace checks, integration tests, and release notes. CodeMode uses the [MIT license](LICENSE).
