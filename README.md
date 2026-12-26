# bloody

`bd` is a terminal coding agent written in [Blood](https://github.com/anomalyco/blood). Ask it to explore a codebase, edit files, or run tests. While it works, you can steer the current task or queue the next one.

## Quick start

On Linux, install [Blood 0.0.23](https://github.com/anomalyco/blood/releases/tag/v0.0.23) and Clang 16 or later. `bd` also needs Bash, `/proc`, and curl 8.4 or later with HTTPS support at `/usr/bin/curl`.

The CodeMode host and workspace integration tests also require `prlimit` from util-linux. For `./cli` and `./host`, see [Build the CodeMode worker and example host](#development).

> [!WARNING]
> `bd` can edit files and run Bash commands without asking. Commands run with your permissions, even outside the project. Only use `bd` in projects you can share with your model provider. Read [what `bd` can access](docs/bd.md#what-bd-can-access) before signing in.

Build and start `bd` from the repository root:

```sh
blood pkg fetch
blood build bd.main
./bd
```

1. If **Trust project skills?** appears, press **Enter** to skip. If you trust the listed [Agent Skills](docs/bd.md#agent-skills) sources, choose **Trust (this run only)** or **Trust (remember)**. Use `/trust` to change a saved decision.
2. At the chat prompt, enter `/login` and sign in with your OpenAI account or an API key. API requests can incur charges.
3. Enter `/model` to choose a model.
4. Try a task in this repository:

   > Trace `/model` from the command handler to the model picker. Show me the relevant files without changing them.

`bd` works in the directory where you start it. To use it in another project, [install `bd` on your `PATH`](docs/bd.md) and run `bd` from that project.

## Working with bd

| Task | Action |
| --- | --- |
| Change direction while `bd` works | Type a correction and press **Enter**. |
| Queue a follow-up while `bd` works | Type the task and press **Alt+Enter** or **Ctrl+Q**. |
| Use an [Agent Skill](docs/bd.md#agent-skills) | Type `/skill:` and press **Tab** to complete a name. |
| Inspect tool calls and results | Press **Ctrl+O** to expand or collapse details. |
| Edit pending messages | Press **Alt+↑** or **Alt+Q**. Select one with Enter, or press Delete to discard it. |
| Stop the current task | Press **Esc** after closing suggestions or menus. Pending messages become drafts. Completed actions are not undone. |
| Find commands and shortcuts | Enter `/help` while idle. Press **Esc** to return to chat. |
| Clear the input or exit | **Ctrl+C** clears the input. At an empty idle prompt, type `/exit` or press **Ctrl+D**. Resolve pending drafts and shell output first. |
| Continue a previous conversation | Run `bd -r <session-id>` with the ID printed on exit (`./bd -r <session-id>` for a local build), or enter `/resume` while idle. |
| Start a fresh conversation | Enter `/new` while idle. |

Type `/` to find commands and skills. Skills can steer or queue work. Local commands such as `/reload` require an idle prompt. In chat, `!` and `!!` start a **Bash confirmation**, not a message. Type `\!` for a literal leading `!`. See the [bd guide](docs/bd.md) for keyboard shortcuts, settings, and [debug logging](docs/bd.md#debug-logging).

## Development

See the [development guide](docs/development.md) for workspace checks, integration tests, and release notes. The workspace also includes:

- [AI library](docs/ai.md) — call OpenAI models, stream replies, and handle tool calls in a Blood application.
- [CodeMode](docs/codemode.md) — pause a script at a tool call and resume it in another process without repeating earlier calls. This experimental interpreter is separate from `bd` and is not a security sandbox.

<details>
<summary>Build the CodeMode worker and example host</summary>

Install `prlimit` from util-linux in addition to Blood and Clang. From the repository root, run:

```sh
blood pkg fetch
blood build cli.main
blood build host.main
./host lookup
```

The worker runs a subset of Blood with Promise support. The host decides which tools the script can call and runs them. In the [lookup example](docs/codemode.md#how-lookup-gets-44), the host replaces the worker during the second call. The new worker restores the first result from a snapshot and returns `44`.

- [Run tools concurrently](docs/codemode.md#run-tools-concurrently) and reply out of order.
- [Connect a host](docs/codemode.md#connect-a-host) over JSON Lines or embed the Blood library.
- Check [script syntax and limits](docs/codemode.md#script-reference) or [build the worker for WASI](docs/codemode.md#run-the-cli-on-wasi).

</details>

## License

[MIT](LICENSE)
