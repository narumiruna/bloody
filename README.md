# bd

![bd welcome screen with the /login command, Bash permissions warning, and chat prompt](https://assets.narumi.dev/bloody/bd-welcome.png)

`bd` is a terminal coding agent written in [Blood](https://github.com/anomalyco/blood). Ask it to explore a codebase, edit files, or run tests. While it works, you can steer the current task or queue the next one.

## Quick start

The installer supports Linux x86-64 and macOS 15 or later on Apple silicon. `bd` needs Bash and curl 8.4 or later with HTTPS support at `/usr/bin/curl`. Linux also requires `/proc`.

**macOS:** Use APFS for your home and project directories. The v0.0.2 binary cannot start on macOS. If it is still the latest release, [build from source](#build-from-source) instead.

To install the latest release in `~/.local/bin/bd`, run:

```sh
curl -fsSL https://raw.githubusercontent.com/narumiruna/bd/main/tools/install.sh | sh
```

The [installer](tools/install.sh) verifies the archive's SHA-256 checksum before replacing `bd`. If `~/.local/bin` isn't on your `PATH`, run the following command and add it to your shell profile:

```sh
export PATH="$HOME/.local/bin:$PATH"
```

For future releases, run [`bd update`](docs/bd.md#update-bd) in your shell. Check the installed version with `bd --version`. If your copy does not recognize `update`, run the installer above again.

> [!WARNING]
> `bd` can edit files and run Bash commands without asking. Commands run with your permissions, even outside the project. Only use `bd` in projects you can share with your model provider. Read [what `bd` can access](docs/bd.md#what-bd-can-access) before signing in.

Start `bd` in the project you want to work on:

```sh
bd
```

By default, `bd` starts one [local daemon](docs/bd.md#manage-the-local-daemon) per home directory. Other terminals reuse it. Each `bd` opens a new conversation. Use `bd -r ID` to join an existing one. Use `bd --no-daemon` to run the standalone terminal instead.

1. Enter `/login` and choose a method. [OpenAI Codex and OpenRouter](docs/provider-login.md) can sign in through a local browser. If the result does not return automatically, paste the full redirect URL into the hidden field. Enter [keys and tokens](docs/ai.md#provider-credentials) only in hidden fields. Requests can incur charges.
2. Check the model. The first login usually selects a default. To switch, enter `/model PROVIDER MODEL`, for example `/model openai gpt-5.4-mini`. For a local router, use `/login llama.cpp`, then `/model llama.cpp MODEL`.
3. Review [project skills and MCP servers](docs/bd.md#project-trust) before using `/trust accept`. By default the daemon skips untrusted project resources. This does not restrict Bash.
4. Try a task in your project:

   > How do I run this project's tests? Show me the relevant files without changing them.

**Optional MCP servers:** [Connect tools](docs/bd.md#mcp-servers) over stdio or Streamable HTTP. Use `bd mcp --help` for setup, `/mcp enable NAME` to enable a configured server in `root`, or `bd --no-mcp` to skip connections. Direct and searchable tools do not need CodeMode.

**[CodeMode](docs/bd.md#codemode) is built in.** `root` and agents you add with `/agent new NAME` can chain tool calls in one short `blood-script` program and return just the answer. For example, a script can read a filename from one file and check the next file for `TODO`. No extra installation is needed. **Bash still runs on the host with your permissions.**

**[Codex images and dictation](docs/bd.md#codex-images-and-dictation) are experimental.** Codex Imagegen is off by default. In standalone mode or the idle daemon controller, **F8** starts dictation. It requires FFmpeg. Both use `/login openai-codex` without switching chat models. [Authorization for live requests and public release is unconfirmed](docs/provider-login.md#codex-media-authorization).

## Working with bd

Type `/` to browse commands or enter `/help` for shortcuts. In a shared chat, use `/model` (**Ctrl+L**), `/thinking` and `/settings` to open the pickers. Use `/resume` to find conversations, `/tree` to revisit a message or `/fork` to edit a previous prompt in a new session. Add an agent with `/agent new Bob`. Click a tab or press **Alt+1–9** to switch without losing your draft.

Enter `/session` to see the Session ID and who has control. Use `/detach` to leave a task running. It can still change files and incur charges. Use **Esc** to close a menu or interrupt the selected task. Check `bd ls` for Session IDs, `bd watch ID` for read-only output and `bd daemon status` for the service status.

In the **controlling terminal**, click a tool to see its arguments and result, or press **Ctrl+O** for all details in this tab. Use **Alt+↑** to retrieve pending messages. In an idle writer tab, **Ctrl+S** saves a picker default. Review `!` to share Bash output once or `!!` to keep it local. Use `/skill:name` for an available skill and `@all` to message the team.

Observers, `bd watch` and older connections get tool summaries only. Check `bd daemon status`; after work finishes, run `bd daemon restart` and reconnect with the updated client. See [shared chat permissions and upgrade steps](docs/bd.md#manage-the-local-daemon).

### Standalone terminal

Use `bd --no-daemon` to run tasks in the terminal process. It neither starts nor connects to the daemon. [Standalone sessions](docs/bd.md#standalone-mode) can have a separate history. To transfer an eligible conversation without sharing the journal, follow the [offline copy procedure](docs/bd.md#copy-a-conversation-between-modes). The table below describes standalone use.

| Task | Action |
| --- | --- |
| Add a provider without switching | Enter `/login anthropic`, for example. `/logout` removes one local login. |
| Switch providers in a conversation | Use `/model openai/gpt-5.4-mini` after `/login openai`. The next request can share earlier messages and tool results with OpenAI. |
| Cycle models or reasoning levels | Use **Ctrl+P** for the next model, **Alt+P** for the previous one and **Shift+Tab** for thinking. See [`/scoped-models` and `/thinking`](docs/bd.md#thinking-and-model-shortcuts). |
| Check usage | Enter [`/session`](docs/bd.md#session-usage) for tokens and estimated costs by model on the active branch. |
| Change direction while `bd` works | Press **Enter** to send a correction after all tool calls in the current response finish. This does not cancel pending writes. Use **Esc** to stop. |
| Queue a follow-up while `bd` works | Type the task and press **Alt+Enter** or **Ctrl+Q**. |
| Work with [multiple agents](docs/bd.md#work-with-multiple-agents) | Type `/agent` to list agents. With teammates, click `▸ /agent commands` for the command list. Use `/agent new` for a random lowercase name or `/agent new Bob` to choose one. Both give the agent the same tools as `root`, including file edits and Bash. Ask `root` to start a read-only teammate. Use `@Bob` or `@all` to send a message. |
| Use an [Agent Skill](docs/bd.md#agent-skills) | Type `/skill:` and press **Tab** to complete a name. |
| Inspect tool calls and results | Click a completed tool block marked by a red line to expand or collapse just that result. Press **Ctrl+O** to toggle all tools, incoming agent messages and `/agent` command lists in the selected tab. |
| Edit your pending messages | Press **Alt+↑** or **Alt+Q**. Select one with Enter, or press Delete to discard it. |
| Stop the current task | Press **Esc** after closing suggestions or menus. Your pending messages become drafts. Completed actions are not undone. |
| Find commands and shortcuts | Enter `/help` while idle. Press **Esc** to return to chat. |
| Clear the input or exit | **Ctrl+C** clears the input. At an empty idle prompt, type `/exit` or press **Ctrl+D**. Resolve pending drafts and shell output first. |
| Continue a previous conversation | Run `bd --no-daemon -r <session-id>` with the ID printed on exit, or enter `/resume` while idle. |
| [Try another approach](docs/bd.md#branch-a-conversation) | Use `/tree` to revisit a point in this session or `/fork` to edit a previous prompt in a separate session. |
| Start a fresh conversation | Enter `/new` while idle. |

Type `/` to find commands and skills. Skills can steer or queue work. Local commands such as `/reload` require an idle prompt. In chat, `!` and `!!` start a **Bash confirmation**, not a message. Type `\!` for a literal leading `!`. See the [bd guide](docs/bd.md) for keyboard shortcuts, settings, and [debug logging](docs/bd.md#debug-logging).

## Development

See the [development guide](docs/development.md) for workspace checks, integration tests, and release notes. The workspace also includes:

- [AI library](docs/ai.md) — stream chat replies, handle tool calls, generate images and classify inputs in Blood.
- [Standalone CodeMode worker](docs/codemode.md#examples) — pause a script at a tool call and resume it in another process without repeating earlier calls. Unlike [CodeMode in `bd`](docs/codemode.md#blood-script-in-bd), the worker alone is not a security sandbox.

### Build from source

Install [Blood 0.0.30](https://github.com/anomalyco/blood/releases/tag/v0.0.30), `wasm-ld` and stable Rust with Cargo. The minimum Clang version depends on the build target:

- Linux x86-64: Clang 16.
- Linux arm64: Clang 18.
- Apple silicon Mac: Apple Clang 17 or Clang 18. The build can use Apple Clang and the `wasm-ld` bundled with Rust. Homebrew LLVM and LLD are optional.

From the repository root, run:

```sh
blood pkg fetch
bash scripts/build-bd.sh
./bin/bd
```

To use your build in other projects, [install it on your `PATH`](docs/bd.md). The example CodeMode host and workspace integration tests require Linux and `prlimit` from util-linux.

<details>
<summary>Build the CodeMode worker and example host</summary>

Install `prlimit` from util-linux in addition to Blood and Clang. From the repository root, run:

```sh
blood pkg fetch
blood build cli.main -o bin/codemode-worker
blood build host.main -o bin/host
./bin/host lookup
```

The worker runs a subset of Blood with Promise support. The host decides which tools the script can call and runs them. In the [lookup example](docs/codemode.md#how-lookup-gets-44), the host replaces the worker during the second call. The new worker restores the first result from a snapshot and returns `44`.

- [Run tools concurrently](docs/codemode.md#run-tools-concurrently) and reply out of order.
- [Connect a host](docs/codemode.md#connect-a-host) over JSON Lines or embed the Blood library.
- Check [script syntax and limits](docs/codemode.md#script-reference) or [build the worker for WASI](docs/codemode.md#run-the-cli-on-wasi).

</details>

## License

[MIT](LICENSE)
