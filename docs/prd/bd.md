# bd: a minimal terminal coding agent

**Status: Draft.** `bd` is a Blood application separate from `cli` and `host`. See the [usage guide](../bd.md) for current behavior.

## Problem

A developer working in a repository wants to start `bd` in the terminal, describe a change, and let the agent inspect files, edit code, and run checks. The developer needs to correct the current task or queue the next one without waiting for the agent to finish.

The first use case is improving `bd` itself. A developer should be able to run `bd` in this checkout and ask it to make and verify a small change to its own source. The developer reviews the diff and decides whether to install the new build.

## Goals and non-goals

- Make first use possible from the terminal without manually editing configuration files.
- Support OpenAI account sign-in and per-provider API keys or tokens. Make the active provider and model visible.
- Keep the conversation and tool activity in one terminal view that accepts input while work is in progress.

The first version does not need saved conversations, context compaction, extensions, MCP, subagents, themes, or Markdown rendering. Editing its own source does not mean that `bd` replaces its running executable or deploys changes automatically.

## Requirements

The following checks describe acceptance criteria for the first release.

### Start `bd`

Running `bd` opens a full-screen terminal UI in the current working directory. The header shows the directory and activity. The prompt stays at the bottom while the conversation scrolls with Page Up and Page Down. Local commands include `/help`, `/exit`, `/login`, `/model`, `/settings` and `/reload`.

**Acceptance check:** With `bd` on `PATH` and no `~/.bd/`, start it in a test repository. The prompt accepts input and points to `/login`. Starting the UI does not require a model request. Local commands do not enter the model conversation. Type `/mod`, check the `/model` suggestion, and press Tab to complete it. Resize the terminal without typing and verify that the prompt stays at the bottom. Clear it with Ctrl+C. At 38 columns, check that the idle footer shows `/help` and `Ctrl+D exit` both at startup and after a reply. Open `/help`, check the active shortcuts, and press Esc to return. Verify in separate runs that Ctrl+D and `/exit` restore the original shell screen.

### Follow activity during a turn

Keep the directory, phase and history indicator in the pinned header. Show elapsed whole seconds for the entire turn, not the current job. Steering continues the clock; a queued follow-up starts a new one. Stop the clock on completion, cancellation or error. Sign-in is not a turn. Hide animation for `BD_REDUCED_MOTION=1` or `TERM=dumb`; omit optional animation and timing before clipping the phase.

Mark submitted prompts with `›`, assistant replies with `bd` and the current operation with `…`. Replace the preview with its outcome. Give each completed call its own block, including consecutive successful inspections and repeated reads of the same file. Keep one blank line between adjacent tool blocks in both expanded and collapsed views, including in compact windows. Apply the same rules when resuming saved history. A click toggles one completed result, incoming message or `/agent` command list. Ctrl+O toggles all details in the selected tab and sets the default for new entries.

**Acceptance check:** Run two Bash commands and three Reads. While the next reply is pending, open the second Bash result and the middle Read. Close either without changing the other. Clicking a running preview must not toggle anything. Press Ctrl+O to show all five calls and their sanitized results, then press it again to collapse them. Verify that a long result opens at its start, resizing preserves the selected results, and End resumes following new output. Keep the draft and queue intact, and keep stop and queue controls ahead of optional hints.

### Sign in and select a model

`/login` opens an inline selector, not a text prompt for a credential. The arrow marks the highlighted row. Use the same selector for `/model`.

```text
Select authentication method:

  Sign in with an account  ·  openai-codex
→ Sign in with an API key  ·  openai
  amazon-bedrock
  ant-ling
  anthropic
  …
```

| Requirement | Acceptance check |
| --- | --- |
| Use `↑` and `↓` to move, `Enter` to confirm, and `Esc` to cancel. | Move between providers. The arrow and highlight move together. Cancel either selector and verify the active provider, model, and stored credentials are unchanged. |
| **Sign in with an account** uses OpenAI Codex OAuth (`openai-codex`). | Complete browser authorization and return to `bd`. A request uses the new account. An invalid callback leaves any previous login intact. When the credential expires, refresh it and save the rotated credential before the next request. |
| **Sign in with an API key** uses the OpenAI API (`openai`). | Enter a key without displaying it. A request uses this provider, not Codex. If authentication fails, the UI explains how to sign in again without printing the key or silently switching providers. |
| Each other [chat provider](../ai-models.md) has a row in `/login`. | Select `anthropic`, enter a key and confirm that the model picker opens. Verify the next request goes to Anthropic and uses only the Anthropic key. |
| `/model` lists only the active provider's chat models and indicates the current selection. | Type part of an ID to filter the list. Select a different model. Verify that the UI and the next request use its ID. If the account cannot use it, show the error and let the user select another model. |

### Manage settings

`/settings` opens an in-terminal settings view. It shows the active provider, sign-in method, model, Bash approval mode and debug mode. Selecting the model opens the same picker as `/model`.

| Requirement | Acceptance check |
| --- | --- |
| `/settings` works before and after sign-in without exposing credentials. | Before login, open `/settings` and verify it indicates that no account is connected. After login, verify it shows the selected provider, sign-in method, and model, but no key or token. |
| `/settings` and `/model` use the same saved selection. | Change the model from `/settings` and open `/model`. The new model is highlighted. Press `Esc` without confirming another change. The saved selection stays unchanged. |
| Change Bash approval only while idle. | Open **Approval** before or after sign-in. Choose **YOLO (default)** or **Auto**. The next request uses the selected schema and retains conversation history. Esc or a failed save leaves the mode unchanged. |
| Change **Debug mode** while idle, before or after sign-in. | Select **On** and press Enter. Verify that `~/.bd/debug.log` immediately records activation, then login, model and tool events as JSON Lines. Esc or a failed save leaves the setting unchanged. **Off** stops appends without deleting the file or clearing the conversation. |
| Keep diagnostic data private. | Verify that the log contains only timing, local turn IDs, fixed event and tool names, results, error categories, HTTP status codes, token and compaction metrics, tool call and replacement counts, output sizes and range/truncation flags. It must not include conversation text, credentials, URLs, paths, commands, arguments or output. An unsafe log target triggers one warning per activation without blocking work. |
| Keep user configuration under `~/.bd/`. Remember the provider, model, approval and debug mode in `~/.bd/settings.json`. | Restart `bd` in another repository. Verify that the same settings apply and logging, if enabled, appends to the same file. Missing approval means YOLO; missing `debug` means **Off**. Invalid values stop startup. No credentials appear in `settings.json` or the project directory. |
| Keep credentials separate from settings and conversation content. | Sign in with each method. Verify that the two records do not overwrite each other and that keys, tokens, and callback URLs do not appear in the transcript, model input, or logs. |

Proposed storage: `~/.bd/auth.json` holds one credential per provider. On Linux, use owner-only permissions for the directory (`0700`) and all three files (`0600`). After disabling logging in all instances, the user can remove `debug.log` manually. The credential file contains plaintext secrets, not encrypted storage.

Example `~/.bd/settings.json` (not a default model choice):

```json
{
  "provider": "openai-codex",
  "model": "gpt-6.3-astra",
  "approval": "auto",
  "debug": false
}
```

### Complete a coding task

`bd` shows which tool the model requested and whether it succeeded. It sends the result back to the model so the model can decide what to do next. A failed tool call is not a successful change.

| Tool | Requirement and acceptance check |
| --- | --- |
| `read` | Stream UTF-8 text, including files over 8 MiB, in pages up to 2,000 lines or 50 KiB. Verify Unicode, complete lines and continuation offsets. Check small images are unchanged and large images are resized proportionally without modifying the file. A missing file returns an error and does not create a file. |
| `write` | Create or replace a file with the supplied content. Verify the resulting bytes and confirm an unrelated file is unchanged. |
| `edit` | Replace one exact match. Verify that surrounding text is unchanged. If the old text is missing or ambiguous, report the problem and leave the file unchanged. |
| `bash` | Run a command in the working directory. Verify the model receives output and exit status for both a passing check and a failing check. Retain the beginning and end of output that exceeds 2,000 lines or 50 KiB. |

**File paths:** In shared and standalone sessions, verify that a writer can read an absolute path outside the project, write to `~/notes/draft.md`, and edit it through a relative path or symbolic link. Keep the link intact. Reject dangling links and access to private `~/.bd` data, including through aliases. Read-only agents keep project and indexed skill reads. CodeMode file tools stay in the project.

**Parallel calls:** Dispatch up to four consecutive reads, changes to distinct paths, or Bash commands per group. Verify that same-file changes and different groups run in order, and every result reaches the correct call ID in model order. An action failure skips later undispatched actions except reads, without rolling back siblings. With no menu or suggestions open, Esc cancels the group and reaps child processes. File contents must not determine tool status. Check capacity on the complete next request, not on projected results.

**Loop check:** In a disposable checkout, use scripted model responses to request a read, an edit, and a test. Return a failing test result, then request a correction and a second test. Verify that each result reaches the corresponding call exactly once, the agent can correct its edit, and the final reply reports the actual test outcome.

### Steer or queue work

The default chat shortcuts distinguish a correction to the current task (**steer**) from a separate task (**follow-up**).

| Action | Acceptance check |
| --- | --- |
| `Enter` while idle sends a new task. | Submit a prompt. The UI shows that work has started and continues to accept input. |
| `Enter` while busy steers the current task. | Queue two corrections while the first four of five Bash calls run. Verify the fifth call runs and all five results precede the first correction. The next request adds only that correction. The following request adds the second. Enter does not cancel pending writes. |
| `Alt+Enter` while busy queues a follow-up. | Queue two requests, then send a steer. The steer affects the current task. The queued requests start in submission order, one at a time, after the preceding task finishes. Neither is sent as a correction. |
| `Alt+↑` or `Alt+Q` withdraws pending inputs. | Queue two identical prompts with different modes. Confirm the preview reflects each mode. Retrieve them without stopping the tool, edit the follow-up, and resubmit it once. The other entry stays a draft and the original editor and cursor return. |
| `Esc` stops work. | Close suggestions first. Stop a retry or a running tool. Check that queued prompts are now drafts, completed results survive and no prompt is replayed on resume. Ctrl+C clears the current input. Ctrl+D deletes forward. Ctrl+D and `/exit` quit only at an idle prompt without pending drafts or output. Selecting `/exit` from a partial match fills it without quitting. |

### Compose and review input

- Select a trusted skill by bare name or abbreviation. Tab completes the name without sending. Enter and Alt+Enter (or Ctrl+Q) work as for ordinary messages. The provider gets one expansion per accepted input. Show only the command in the queue, transcript and recall. Reject busy local commands with one replaceable hint and no transcript spam.
- Wrap long drafts without changing their contents. Test vertical motion, word edits, undo and two folded pastes across resizes. Shift+Enter and Ctrl+J add a newline. Hidden sign-in values cannot be recalled, completed, exported or restored with undo.
- Complete a project path with `@`. Check that directory selection continues the search and file selection inserts only a path. Do not read contents, follow links, search protected bd data or send a message.
- Use Ctrl+G in idle chat. A successful editor session replaces only the draft. Cancellation preserves it. Both restore terminal modes and remove temporary files. Validate private keybindings as a unit at startup and reload. A failed reload keeps the previous bindings and does not confirm success.
- Require a separate, default-cancel review before user-initiated Bash. Run only after showing the complete command and whether its output will be shared. Check that `!` attaches the result once to the next message unless detached, and `!!` stays out of requests, summaries, recall and storage. Do not reinterpret CLI prompts or model text as shell input. Model tool approvals are unchanged.

## Success measures

The release demonstration is a developer using `bd` to improve `bd` in a disposable checkout. Start from a working build, sign in, choose a model, and ask:

> Show the path to the active settings file in `/settings`. Add a test for the displayed path, then run the workspace checks.

The developer can inspect a focused diff, see the new test and its result, and verify the path in `/settings` after rebuilding and restarting `bd`. No manual source edit is needed. The agent distinguishes passed, failed, and unrun checks. Follow the [workspace test prerequisites](../development.md#check-the-workspace) when evaluating the result.

## Dependencies and implementation choices

The [`ai` library](../ai.md) provides provider credentials, [model catalogs](../ai-models.md) and chat adapters. Catalog membership does not guarantee account access or tool support. The agent uses the [shared chat interface](../../pkg/ai/responses.blood) to exchange tool calls and results. The text-only API remains available.

Package responsibilities: `cmd/bd` starts the application. `pkg/coding-agent` owns the coding tools, settings, persistence, worker scheduling, team rules and interactive mode. It combines the provider API in `pkg/ai`, the session state machine and queues in `pkg/agent`, the terminal components in `pkg/tui` and the bundled interpreter and optional compiler bridges in `pkg/codemode/host`.

First-version choices:

1. Allow writers to read, write and edit regular files inside and outside the project automatically. At startup, show the current Bash mode and warn that file changes and commands can affect files outside the project without asking the user. Bash runs without a sandbox and with the user's permissions. [YOLO](../bd.md#what-bd-can-access) runs valid calls directly. In Auto the same model supplies a reason, risk and boolean decision in the call. Verify that high risk with `true` runs and low risk with `false` skips, with no extra review request. Invalid calls never run.
2. Accept the OAuth redirect URL in a hidden field. Do not start a local server.
3. On explicit stop, keep undispatched inputs as editable drafts. On an unrecoverable model error, report the unsent inputs and clear the queues. Let the model handle individual tool failures.
