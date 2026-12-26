# bd terminal coding agent

`bd` works in the directory where you start it. It is a separate application, not a mode of the CodeMode interpreter. On Linux, use the Blood and Clang versions in [Quick start](../README.md#quick-start), Bash, `/proc`, and HTTPS curl 8.4 or later at `/usr/bin/curl`.

**Before you start:** `bd` can edit files and run Bash commands without asking. Commands run with your permissions, even outside the project. Read [What bd can access](#what-bd-can-access) before you sign in.

From the repository root:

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

## Agent Skills

`bd` reads the same directory-based `SKILL.md` files as Pi from `.agents/skills/`. No Pi installation is required. For example, start `bd` in this checkout and choose **Trust (this run only)**. After signing in:

1. Ask “How do I run the Blood workspace tests?” The model sees the names, descriptions and absolute paths of the available skills. It can use `read` to load a matching skill and its references. The first request does not include their bodies.
2. To select the skill yourself, type `/skill:`, use the arrow keys and Tab to complete a name, then enter a request such as `/skill:blood-cookbook Explain how to run the workspace tests`. Enter sends the instructions without the frontmatter, followed by your request, as one user message. During a task, Enter steers and Alt+Enter queues a follow-up. `bd` verifies and expands the skill when it accepts the command, not when it later sends the message. A space, tab or line break (including CRLF) separates the name from the request. The command line and the editor preserve trailing spaces and line breaks in skill arguments. You can omit the request. The transcript and ↑ show the original command. If the skill is no longer available, Enter reports an unknown skill. Edit the recalled name to see suggestions again.

**Sources and trust.** Inside a Git repository, bd looks for `.agents/skills/` in the starting directory and each parent through the nearest `.git` directory or worktree file. Outside Git, it checks only the starting directory. It asks before indexing project sources without a saved decision. Review unfamiliar instructions and supporting files first. If the paths span several screens, select **Next sources** to review each page.

| Choice | Effect on the listed sources |
| --- | --- |
| **Skip for now** (default), Esc or Ctrl+C | Skip this scan. Ask again on `/reload` or the next launch. |
| **Trust (this run only)** | Load until you exit `bd`. Do not save the decision. |
| **Trust (remember)** | Load now and on future launches. |
| **Do not trust (remember)** | Skip now and on future launches without asking. |

`bd` saves persistent choices in `~/.bd/trust.json` (mode `0600`). The `read`, `write` and `edit` tools cannot access this file, even through a bind mount in the project. Each entry identifies one listed `.agents/skills` directory by its absolute path, device and inode. Starting in another subdirectory of the same checkout can reuse the same source. Trust does not extend to other sources. Changes to files inside an allowed source do not require another approval.

Use `/trust` while idle to review **all** project sources from the last scan. **Trust**, **Do not trust** and **Forget decision** apply to all listed sources immediately. Forgetting skips those sources until the next scan, when `bd` asks again. Esc or Ctrl+C cancels without changes. Changing trust does not remove content already in the conversation. If the file is invalid or unsafe, `bd` warns you and does not use or overwrite it.

Personal skills in `~/.agents/skills/` load without a prompt unless the same directory is also a project source. Nested sources have separate access boundaries. An enclosing skill cannot traverse the project's `.agents/` directory, including case variants. An enclosing source cannot grant access to a project source that appears during confirmation, is skipped, or is replaced on disk. A skipped directory stays excluded from enclosing sources even after a rename or reload. On Linux this check also covers a checkout accessed through a bind mount. bd does not use Pi's private directories, packages or trust settings.

`-p` and `--prompt` use saved decisions and skip undecided sources without waiting for input. To allow all current project sources for one process, even those marked **Do not trust**, put the flag first. This does not change `trust.json`:

```sh
bd --trust-project-skills -p "/skill:blood-cookbook Explain the tests"
```

Within each source, bd searches recursively and sorts the relative paths of `SKILL.md` files, including the `/` separators. The nearest project wins, then its parents, then personal skills. On a name collision, bd keeps the first valid skill and reports both paths. Run `/reload` while idle to rescan and reread saved decisions. A process-only grant remains active for the same directory. If the working directory moved, bd uses its current location. If bd cannot verify that location, it disables skills. A new path or a different directory identity needs a separate decision. If settings validation fails, neither the settings nor the index changes. Resuming a conversation uses the current index and does not replay old commands.

**Create a skill.** For example, save this as `~/.agents/skills/check-docs/SKILL.md`:

```markdown
---
name: check-docs
description: Check command examples when editing a README.
---

Compare each command with the CLI help. Report unsupported options.
```

The YAML description must be a nonempty string of at most 1,024 characters. The name defaults to the containing directory. Use 1–64 lowercase ASCII letters or digits, with single hyphens between groups. Names cannot contain spaces, even inside YAML quotes. Set `disable-model-invocation: true` to omit the skill from the model's catalog but keep its slash command. This does not restrict file access. Other fields do not grant tool permissions. Skills with invalid metadata, invalid UTF-8 or no instructions are skipped. The limits are 16 KiB for frontmatter, 256 KiB per skill file, 16 directory levels, 8,192 directory entries, 256 skills and 64 KiB of catalog entries.

**Access and privacy.** For an indexed skill outside the starting directory, `read` can also open its file and regular files under its directory, such as `references/recipes.md`. Resolve references relative to the directory containing `SKILL.md`. This exception does not extend `write` or `edit`. bd rejects linked files and directories except for the personal `~/.agents/skills` entry itself: it may link to a directory under your home, outside `~/.bd/`, if you own both the link and the target. A project or home directory can itself be a mount point, but bd skips skill paths that cross another mount below it, including bind mounts of individual files. If a skill changes, use `/reload`.

Discovery and expansion do not run scripts. Skills can still influence the model's tool calls, including unsandboxed Bash. The provider and plaintext conversation journal can receive catalog paths, expanded instructions, arguments and file contents. Keep secrets out of skills and their directories.

## Full-screen terminal

`bd` uses the terminal's alternate screen. It shows the project and activity at the top, with the prompt and model status at the bottom. The conversation wraps to the window width, including after a resize. On exit, `bd` restores the previous terminal screen.

The footer shows the actions available now. At an empty idle prompt, look for `/help` and `Ctrl+D exit`. Start typing to see the clear shortcut. While a task runs, `Esc stop` replaces the exit hint. If a menu is open, Esc closes it first. Ctrl+D at an empty prompt during a task shows `Wait or stop to exit`. It does not schedule an exit. In narrow windows, shortcuts take priority over model details.

- Enter `/help` while idle to see local commands and current chat shortcuts, even before signing in. Use ↑/↓, PgUp/PgDn or the mouse wheel to scroll. Press Esc to return to chat.
- Enter `/exit` or press Ctrl+D at an empty idle prompt to quit. If you select `/exit` from a partial match such as `/ex`, Enter only fills in the command. Press Enter again to quit. If a draft or shell output is pending, the footer tells you how to review or detach it first.
- Type `/` to browse commands and skills, even while `bd` works. The list shows up to eight matches at a time, fewer in short windows. For longer lists, `9/34` means you selected the ninth of 34 matches. Type more to filter, use ↑/↓ to move or PgUp/PgDn to change pages, and press Tab to complete. Esc hides suggestions without clearing your input.
- Commands come first. To find a skill, type its name after `/` or `/skill:`. Exact names come before prefixes, then letters in order. Tab adds a space after a skill name if needed and keeps existing arguments. It never sends the prompt.
- With suggestions open, `Enter runs` selects and runs a command when idle. During a task, `Enter fills` only fills in a **local command** such as `/reload`. A fixed `Run when idle` hint replaces repeated warnings. You must press Enter again when idle. A **skill** works like a message, even while busy.
- Use `/reload` while idle to rebuild bd in the same terminal, even if settings haven't changed. It reloads settings, chat keybindings and skills, cancels unfinished background summaries and starts fresh workers. After any skill review, `✓ Reloaded · Conversation kept` confirms the restart. The next line shows the active Bash approval and debug settings. Your conversation, completed summaries, session ID and input history stay in memory. It doesn't replay startup commands or load a new executable. Invalid settings, invalid keybindings or a different provider cancel the reload. Restart `bd` to switch providers. If the saved login changed, use `/login` to start a fresh conversation.
- Use `/resume` while idle to pick a previous conversation (most recently modified first). Use ↑/↓ and Enter to resume, or Esc to cancel. The list includes conversations from other projects and logins. Your next message uses the current directory, account and model, and continues the same journal. No tools are replayed. Outstanding calls are marked interrupted; they may have had side effects. Unsent steers and follow-ups appear in submission order for review only, never as active work. Truncated JSON records and journals over 64 MiB cannot be resumed.
- Use `/compact` at an idle prompt, even with Auto compact off. Normally it requests a background summary, which can incur charges. If the request exceeds the 8 MiB budget, it offers [local recovery](#recover-an-oversized-conversation) instead. Neither path deletes the transcript or input history.
- Use `/new` at an idle prompt to start a fresh session. It clears the conversation and input history but keeps your sign-in, model and settings. It does not undo file changes.
- At the chat prompt, press ↑ to recall messages you sent in this session and ↓ to return to newer messages or your unfinished draft. Move past the top or bottom visual line to navigate history. Restoring a draft refreshes slash suggestions even after Esc. Recalled skill commands stay exact until you edit them. Press Enter to send the edited message.
- Use the mouse wheel or Page Up and Page Down to scroll the conversation, including tool calls, while a task runs. Scroll to the end to follow new output again. Scrolling and resizing do not pause Bash commands.

## First session

1. If **Trust project skills?** appears, press Enter to **Skip for now** or review the [skill sources and trust options](#agent-skills). Wait for the chat prompt.
2. Enter `/login`. Move with ↑ and ↓, confirm with Enter, or cancel with Esc.
   - **Sign in with an account** uses Codex OAuth. Open the displayed URL, sign in with OpenAI, then paste the **full localhost redirect URL** into the hidden field in `bd`. Copy it from the address bar even if the page fails to load. There is no local callback server. If a delayed paste cancels the hidden field, `bd` discards the paste. Open `/login` and try again.
   - **Sign in with an API key** uses the OpenAI API. Enter your key in the hidden field. Saving a key checks its format, not account access. Requests can incur charges.
3. Use `/model` to choose a model from the active provider's catalog. The catalog does not guarantee account access. Use `/thinking` to choose a reasoning effort. The footer shows the active level when space permits. `default` leaves effort up to the provider. bd remembers your choice and uses the default when a model lacks that level. `/settings` shows the sign-in method, model, Bash approval mode and debug mode. It opens the same model picker.
4. Ask for a change, for example: “Read the project instructions and find where the login menu is defined. Explain how to change the wording.” Only start `bd` in a project whose files you can share with the provider.

| Key | Behavior |
| --- | --- |
| Enter | Send text or a skill. While busy, steer the current task: let the current request or tool group finish, skip undispatched calls and send the correction before the next group. |
| Shift+Enter or Ctrl+J | Insert a line break. Soft wraps are for display only. |
| Alt+Enter or Ctrl+Q | Queue a follow-up while busy. Follow-ups start in order after the preceding task finishes. |
| Alt+↑ or Alt+Q | Retrieve all pending messages as separate drafts without stopping the current task. |
| ← / → or Ctrl+B / Ctrl+F | Move by one displayed character, including combined characters and emoji. |
| ↑ / ↓ | Move one visual line, browse sent messages at the edges, or select a suggestion. |
| Ctrl+← / Ctrl+→ or Alt+B / Alt+F | Move by word. Punctuation, wide characters and folded pastes count as separate units. |
| Home / End or Ctrl+A / Ctrl+E | Move to the start or end of the logical line, or the first or last picker item. When scrolled back, End returns to live output first. |
| Ctrl+W, Ctrl+U, Ctrl+K | Delete the previous word, back to the line start, or forward to the line end. **Ctrl+U no longer clears the entire draft.** |
| Ctrl+- or Alt+Z | Undo an edit, including completion, paste and clear. The current draft keeps up to 100 edits and 2 MiB of deleted text and paste metadata. A larger deletion resets undo. |
| Ctrl+G | Edit the full draft in an external editor while idle. |
| PgUp / PgDn or mouse wheel | Navigate the open picker or suggestions; otherwise scroll the conversation. |
| Ctrl+C | Clear the current chat input without stopping or exiting. After clearing a recalled message, ↓ still returns to your unfinished draft. In sign-in or a picker, cancel. |
| Esc | Close suggestions or a picker first. In chat, stop the current task and retrieve pending inputs. Completed actions are not undone. |
| Ctrl+O | Toggle all tool details, including commands in the active group and previous text results. |
| Ctrl+D | Delete the character under the cursor. Exit only at an empty, idle chat prompt with no pending drafts or shell output. Terminal disconnection still interrupts work. |

**Moving from earlier versions:** use Esc instead of Ctrl+C to stop work and Ctrl+D or `/exit` to quit. Enter must send CR or a distinct Enter sequence. A CRLF pair submits once. A terminal that sends only LF for Enter cannot distinguish it from Ctrl+J; configure it to send CR or bind `submit` to a spare key. Shift+Enter also requires a distinct terminal sequence. On WSL the hints prefer Ctrl+Q, Alt+Q and Alt+Z. Ctrl+Q only acts as Alt+Enter in chat. If a shortcut does not reach bd, check the host terminal's keybindings.

### Pending messages and drafts

The **Steering** and **Follow-up** preview shows pending messages, not model input or skill bodies. On small screens, look for the counts. After dispatch, the message appears once in the conversation. All pending corrections go before follow-ups.

Press Alt+↑ to withdraw the pending messages. Enter edits the selected draft, Delete discards it and Esc returns to chat. While editing, Esc saves your changes back to the list. You can complete local commands but cannot run them or Bash from a retrieved draft. Return to chat first. Enter resubmits and restores the original editor and cursor. While busy, a retrieved follow-up remains a follow-up. A skill is checked again on resubmission. Reopen the list with Alt+↑. Stopping a task also retrieves pending messages.

Retrieved drafts stay in memory across `/reload`, not across `/new`, a session or login change, or exit. The journal retains the original submissions and records the withdrawal. It does not save subsequent edits until you send them. **Use this version or later to resume a conversation that dispatched a queued skill.** Older versions cannot match its original command to the expanded message.

### Files, paste and external editing

- Type `@` at the start of a word. Tab or Enter selects a directory to continue searching, or inserts a relative file path, quoted if it contains spaces. This does not send the message or read the file contents. Esc cancels. The search stays on the project mount and skips links, protected bd data, `.git`, `.bd` and names with control characters, double quotes or backslashes. A search checks up to 4,096 entries, 16 directory levels and 1,024 path bytes, with a two-second budget between filesystem operations. Narrow the search with a directory prefix if a path is missing.
- Bracketed paste inserts text, not keystrokes. After line-ending normalization, pastes of more than 10 lines or 1,000 Unicode characters appear as one marker. Delete it as one unit. Sending, retrieving or opening the draft uses the actual text.
- Finish pasting before you press Ctrl+G. If a paste is still arriving, bd keeps it in the draft instead of opening the editor. Ctrl+G starts the first nonblank `VISUAL` or `EDITOR`, such as `nano -w`. bd splits arguments on spaces and tabs without a shell, quoting or expansion. The last argument is a private temporary file (mode `0600`). Use a trusted editor that saves in place. A zero exit status accepts UTF-8 text, including an empty file, up to 1 MiB or the original draft size if larger. Replacement files, invalid content and nonzero exits leave the draft unchanged. The editor can keep its own backups. Review the draft before sending it.

### Chat keybindings

Optional: save a JSON object in `~/.bd/keybindings.json` (mode `0600`, no symlinks). For example:

```json
{"follow_up":"Ctrl+R","take_queue":"Alt+T","undo":"Alt+Z"}
```

Use these case-sensitive action names: `submit`, `newline`, `follow_up`, `take_queue`, `complete`, `toggle_tools`, `external`, `undo`, `word_left`, `word_right`, `delete_word`, `kill_start`, `kill_end`, `clear`. Use their default keys from the table (write arrows as `Up`, `Left` or `Right`), `Tab` for completion, Alt+A through Alt+Z or Ctrl+L/N/P/R/T/X/Y. Equivalent encodings move together, for example Ctrl+Q and Alt+Enter. To swap conflicting keys, set both actions in the same file. Esc and Ctrl+D stay fixed. Chat bindings do not change menus or sign-in.

Run `/reload` to apply the whole file. A conflict, invalid key or unknown action cancels the reload and keeps the previous settings. To recover from a startup error, fix the file or move it aside and restart bd.

### Run Bash from chat

**This is not a sandbox.** At an idle chat prompt, type `!printf hello` or `!!printf hello` and press Enter. Review the complete quoted command and the sharing mode. Cancel is selected by default. Select **Run** and press Enter to execute. If the command does not fit, enlarge the window or shorten it. To send text starting with `!`, type `\!` instead. For literal backslashes before that `!`, type one extra backslash: `\\!` sends `\!`. A prompt passed with `-p` does not start Bash or remove an escape.

- `!` attaches the command, status and bounded output as user-provided data to your next message, **not** a separate request. Esc detaches it before you send. Once sent, the data is part of model history and the plaintext journal, and may be summarized. Recalling the prompt does not attach the output again, even after `/resume`.
- `!!` displays the result only in this terminal. bd excludes it from input history, model requests, summaries, the journal and debug logs.

If space permits, the header shows the current Git branch. bd checks it again when a Bash command finishes or stops.

Both modes start in the original project directory, with your permissions, no standard input, a 600-second timeout and a 2,000-line / 50 KiB output limit. Esc stops the process group. The command can still modify files outside the project or leave external logs. These confirmations do not change the Auto or YOLO policy for **model** tool calls.

### Activity and results

`bd` shows assistant text as it arrives, then formats the completed reply as Markdown. You can keep typing, scroll back, or press End to follow live output. Before a retry, `bd` clears the failed preview. If you stop a reply or the last attempt fails, any partial text stays on screen marked **Interrupted response**. Partial text is never saved or sent back to the model. Tools run only after the entire response passes validation.

In terminals that support the [Program Status Protocol](https://www.superlogical.com/rex/docs/build/program-status), such as Rex, you can check `bd` from another tab. `bd` automatically sends OSC 7501 when its status changes. It stays `working` across retries, tools, steering and queued follow-ups. Waiting for sign-in input is `blocked` with `kind=auth`. Completion reports `done`, failure that stops the task reports `error`, and cancellation returns to `idle`. A manual `/compact` reports its own result unless you start other work. Background auto compaction does not replace the task status. Reports contain only `app=bd`, the state and, when blocked, the kind. They never include prompts, commands or credentials. Terminals without support should ignore them.

The progress row above the input (the header in compact windows or when scrolling) counts whole seconds from the start of the current turn, including model requests, tools, waits and steering. A queued follow-up starts a new clock. Completion, cancellation and errors clear it. Set `BD_REDUCED_MOTION=1` to hide the spinner without hiding elapsed time. On narrow screens the phase takes priority over the timer.

`BD_DENSITY=compact` keeps the single-line input style and hides the context meter. `BD_DENSITY=detailed` starts with tool results expanded. By default, bd uses a framed input when there is room. `BD_THEME=mint` switches the header and frame accent to mint. `BD_FILE_LINKS=1` enables OSC 8 file links for successful native file operations with visible relative paths in supported terminals. These link to the machine running bd, so leave this off for remote sessions.

Edit summaries count removed and added lines in the replacement fragments, not the project's Git diff. Ctrl+O shows up to 12 changed lines per edit, clipped to 160 columns each. The completion count covers distinct successful native Edit and Write paths, not changes made through Bash.

`BD_THEME=auto` (default) uses the background index in `COLORFGBG` at startup, falling back to dark if unavailable. If your terminal does not advertise its background, start with `BD_THEME=light bd` or `BD_THEME=dark bd`. This changes bd's palette, not the terminal background. Run `uv run --no-project scripts/bd-contrast.py` to check text contrast on both reference themes.

In the transcript, `…` marks the current operation. Two or more consecutive successful inspections fold into one `✓` row. Counts are calls, not unique files: native Read and simple Bash `cat`, `rg`/`grep` and `ls` qualify. A single call stays on its own row. Messages, turn boundaries, writes, edits, other Bash commands, warnings, failures, skips and interruptions split groups. Ctrl+O shows the original commands and results with terminal controls made visible. It does not rerun tools or change the draft or model history.

Slash commands are local except for `/skill:name`, which sends a message, and the model summary requested by a normal `/compact`. If another `bd` is updating `~/.bd/`, retry after it finishes. Signing in starts a fresh conversation. If another instance changes the active account or API key, sign in again before continuing. If the `~/.bd/` directory is moved or replaced, `bd` stops. Restart it before continuing.

## Model request retries

If a foreground model request fails, `bd` shows the cause and, when applicable, the next retry number and delay. It retries up to three times, after **2, 4 and 8 seconds**. Close suggestions or menus and press **Esc** to stop, including during the wait.

- `bd` retries connection failures, timeouts, unexpected stream endings, invalid streamed replies and HTTP 408, 429, 500, 502, 503, 504, 520 or 524.
- Each retry sends the same model input, including completed tool results. It can incur additional charges. It does not rerun tools, consume queued prompts, retry a failed sign-in or retry a failed token refresh.
- Refusals, explicit incomplete replies, invalid local history and size limits stop the request immediately. A refusal or explicit incomplete reply still stops retries if the connection subsequently drops. A tool failure goes back to the model so it can try a correction.

If the request ultimately fails or you cancel it, `bd` shows which queued prompts did not run. A **Reply validation failed** message means `bd` rejected the reply, not that earlier tools failed. Completed tool actions are not rolled back. Check the existing results before you repeat a command.

## What bd can access

**Bash calls from the model do not ask for your confirmation. They run without a sandbox in both modes.** The [chat shortcuts `!` and `!!`](#run-bash-from-chat) require confirmation. A command can read credentials, access the network, or change files outside the starting directory with your permissions. Project file changes also run automatically.

At startup, `bd` shows the active mode. While idle, use **/settings → Approval** to select one:

1. **YOLO (default)** runs each valid Bash call immediately. This also applies when upgrading from a version that prompted for each command.
2. **Auto** lets the same model decide whether to run each command as it proposes it. The model provides a reason, a risk estimate, and a yes/no decision. A skipped call returns `Skipped by model: <reason>` and the task continues. The risk estimate does not block a command. There is no separate review request. **Auto is not a security boundary.**

A saved change applies to the next request without clearing the conversation. Esc cancels the selection. An invalid call returns an error without running the command. Model requests include conversation history and tool results. The agent does not install or restart itself. Review the diff before rebuilding.

bd runs up to four consecutive calls from one model response concurrently: reads together, writes and edits to different paths together, or Bash commands together. It waits between groups and returns results in call order. Changes to the same file run in order, including through bind mounts. For new paths, bd compares the first differing names below the same directory. It serializes changes when the names could share a case-insensitive 8.3 short name or when punctuation or Unicode makes that comparison uncertain. If you stop a group, bd keeps completed results in call order and marks unfinished calls as interrupted. **Bash commands can affect the same files.** bd does not infer shell dependencies; the model should request dependent commands in separate rounds. Each command has its own approval decision. If a write, edit or Bash command fails, bd skips undispatched actions in that response except reads. Already dispatched calls may still change files. Stopping does not roll those changes back.

- `read` can open files inside the starting directory and [indexed skill directories](#agent-skills) without asking. It streams UTF-8 files, including files larger than 8 MiB. `offset` is the first line (1-based) and `limit` is the maximum number of lines. Both accept positive integers or `null` (default: start of file, through EOF). Ranged reads report the actual range and total line count. If a successful result would start with `Error:`, bd adds `File contents:` before sending it to the model. The plain-text tool APIs apply the same label. `Approval.run` returns the typed result without this label. Each page holds up to 2,000 lines or 50 KiB, whichever comes first. A truncated page gives the next `offset`. If a single line cannot fit, bd shows both ends and points to the next line if requested.
- Image reads ignore line ranges. bd accepts PNG, JPEG, WebP and static GIF files up to 8 MiB and 16 million pixels. Images that fit within 2,000 × 2,000 pixels and 4.5 MiB after base64 encoding keep their original bytes. bd resizes or recompresses larger images without upscaling or changing the source file. It reports an error if the image cannot be converted safely.
- `write` creates or replaces a file, including missing parent directories. `edit` takes a nonempty `edits` array of `old_text`/`new_text` pairs for one UTF-8 file up to 8 MiB. Each nonempty `old_text` must match exactly once in the original file, without overlapping other matches. bd validates all edits and checks for file changes before publishing one replacement. Avoid editing the file from another process: the check and replacement are not one atomic operation. Writes and edits stay inside the starting directory. File tools reject links, `..`, and the bd configuration directory.
- `bash` starts in the project directory. It has no interactive input and a 10-minute timeout. Results over 2,000 lines or 50 KiB show the beginning and end. Large output alone does not stop the command.

## Recover an oversized conversation

The 8 MiB request limit includes history, base64 images, tool definitions, headers, JSON and curl escaping. Two 4.5 MiB encoded images can exceed it even when the context meter is low. If the complete input does not fit, bd waits for an active summary or stops. Auto compact never drops tool results to get under this limit.

1. Run `/compact` while idle. This also works after `/resume` or `bd -r <session-id>`. If the next turn or the summary request exceeds the byte budget and a smaller context fits, bd shows **Recover locally?** instead of requesting a model summary. If another instance is updating the saved login, retry `/compact` when it finishes. bd needs the saved header sizes to check the budget.
2. Review the number of tool results that future requests will omit. **Cancel** is selected by default. Press Esc to leave the context unchanged, or select **Recover** and press Enter. Local recovery sends no request and runs no tools.
3. After **Context reduced locally**, send a new message. Restate important constraints and check the original results before asking the model to continue. Recovery does not resume the stopped task or undo changes.

Local recovery replaces older context with a bounded excerpt of earlier prompts and any previous summary. It keeps the latest complete tool group when space permits. The original transcript and journal records stay intact. The saved checkpoint applies to future requests in the same session, including after restart. If saving fails, the change applies only in memory. If no safe cut fits, bd keeps the current context. A large new message can still exceed the budget.

## Automatic compaction

**/settings → Auto compact** sets `compaction_threshold` in `~/.bd/settings.json` (integer percent, default `60`, `0` disables, maximum `100`). At the threshold, bd sends the current model a separate background request for a handoff. It may start earlier to reserve room for output. The header shows estimated context use and **Compacting**. This extra request can incur charges, and switching to the summary may invalidate cached input. Changing the threshold affects future decisions, not a running request.

After a successful handoff, new requests use the fixed instructions, one summary and every message since the snapshot. The visible transcript and original journal records are unchanged. `/resume` restores the latest valid checkpoint. Esc can stop a turn waiting for capacity.

## Settings and saved conversations

`~/.bd/settings.json` remembers the provider, model, `approval` (`"yolo"` or `"auto"`) and `debug` (`true` or `false`). A missing `approval` defaults to `"yolo"`. An invalid value stops startup. You can set approval before signing in. If a save fails, the current approval mode stays active. If `bd` warns that a **model** change could not sync the directory, the new model is active but a crash may undo that change.

`~/.bd/auth.json` stores **plaintext secrets** separately for each provider. Keep the directory at mode `0700` and its files at `0600`. If a token refresh fails or you cancel it after it starts, `bd` can sign you out. It keeps your model preference. Use `/login` again. A failed refresh may already have consumed its token, so `bd` does not retry it. Never paste a key or callback URL into chat.

`bd` saves each conversation in `~/.bd/sessions/<session-id>.jsonl` starting with the first prompt. New session IDs are lowercase UUIDv7 values, such as `017f22e2-79b0-7cc3-98c4-dc0c0c07398f`. The first 12 hexadecimal digits reveal the approximate time of the first save in Unix milliseconds. Within one run of `bd`, new IDs sort in creation order, even if two saves occur in the same millisecond or the clock moves backward.

When you exit a saved conversation, `bd` restores the terminal and prints a command you can copy:

```sh
bd -r 017f22e2-79b0-7cc3-98c4-dc0c0c07398f
```

Run the command from the project directory. If you built `bd` here but did not install it on your `PATH`, use `./bd -r <session-id>`. The long form is `bd --resume <session-id>`. Use the full ID without `.jsonl`.

To send a new prompt immediately, add `-p "next task"` after the ID. If `bd` cannot restore the session, it exits without sending the prompt.

If you don't have the ID, enter `/resume` while idle to pick a conversation. Both methods continue in the original journal, including older journals, and use your current directory, login, model and skill permissions.

`/new`, signing in and starting `bd` without `-r` start fresh conversations without deleting old files. An empty conversation has no session ID.

The journal contains model history (messages including developer instructions, tool calls and results, including images as base64 data URLs) and separate queue and summary checkpoint records. Submitted steers and follow-ups are saved immediately, even if later cancelled. Login forms and unsubmitted drafts are excluded. These files are **plaintext**, even with debug mode off. They can contain sensitive project data and command output. Remove old files when you no longer need them.

## Debug logging

While idle, open **/settings → Debug mode**, select **On** and press Enter. You can do this before signing in. The change takes effect immediately without clearing the conversation. Esc cancels. A missing `debug` setting means **Off**. A non-boolean value prevents startup.

`bd` appends one JSON object per line to `~/.bd/debug.log`, not to the project. Run `tail -f ~/.bd/debug.log` in another terminal to follow it. Entries record startup, activation, login attempts, model requests, background compaction, capacity waits and tool runs. Model and compaction entries include token counts and cached input tokens when reported by the provider. They include timestamps, tool types, results, elapsed milliseconds and error categories or HTTP status codes. They exclude credentials, URLs, conversation text, paths, commands and tool output.

Model and tool events share a local `turn_id` for each user turn. Each attempt has its own `model.start` and `model.finish`. On failure, `retry_after_ms` gives the scheduled delay, if any. For validation failures, `issue` identifies the check that failed. For example, `error: "invalid_response"` with `issue: "tool_call"` means `bd` could not verify a tool call. The log does not include the response body.

For streamed replies, `text` means `bd` could not read a text event. `text_position` means the message or part could not be identified, `text_order` means more text arrived for a completed part, and `text_mismatch` means a snapshot contradicted earlier text.

When both the output index and item ID are missing, `bd` can place text in the only open message. If placement fails, a `model.finish` entry with `issue: "text_position"` can include a `position_reason`:

- `invalid_field`: an index or ID has an invalid value or type.
- `no_unique_message`: no message or more than one message was open.
- `unknown_item`: the event supplied an unknown ID without an index.
- `item_conflict`: the index, ID or item type contradicts earlier events.
- `content_out_of_range`: the part is outside the message's content range.

For `content_out_of_range`, look for the optional `text_range` object. For example:

```json
{
  "event": "output_item_done",
  "check": "pending_annotation",
  "output_index": 0,
  "output_source": "inferred",
  "content_index": 1,
  "content_source": "explicit",
  "part_count": 1,
  "sealed_by": "output_item_done"
}
```

Here an annotation specified part 1 (the second part). Only when `response.output_item.done` arrived could `bd` tell that the message had just one part. Both indexes start at zero. A source is `explicit` if the event supplied that index, or `inferred` if `bd` determined it. For a deferred check, the sources describe the original annotation.

| `check` | What failed |
|---|---|
| `part_snapshot` | A text or part snapshot exceeded the completed message size. |
| `sealed_annotation` | An annotation arrived outside an already completed message's range. |
| `pending_annotation` | The completed message did not contain a part referenced earlier. |
| `streamed_annotation` | There was no final output list to use, and the referenced part was missing from the stream. |
| `cursor_limit` | The next inferred index reached the reserved upper limit. |

`event` identifies the failed check's event. `sealed_by` identifies the first event that established `part_count`. Event names omit `response.` and replace dots with underscores. When the size is unknown, both `sealed_by` and `part_count` are absent. A count of zero means a snapshot confirmed an empty message. An initial `response.output_item.added` with `content: []` does not set the count, even if its status is `completed`. The first part can still follow.

To report a failure, share only the build revision, `error`, `issue`, `position_reason` and `text_range` from the failed `model.finish`, not the whole log or response. The log omits unavailable diagnostics and never includes the upstream item ID. A `compact.finish` error does not identify a foreground stream failure.

A successful `model.finish` records `tool_calls`, the number proposed by the model (including zero), even if some never run. On `tool.finish`, `ranged` indicates a non-null read offset or limit, and `edit_count` counts requested replacements. For tools that return a result, `output_bytes` counts UTF-8 text before adding the `File contents:` label, plus any returned image bytes before base64 encoding. `truncated` means the tool cut output to fit its size limit, not just that a range was requested. Unavailable or inapplicable fields are omitted.

Choose **Off** to stop writing. Other running instances keep their current setting until you run `/reload` or restart them. The log is not rotated or deleted automatically. After you stop logging in all instances, you can delete it. If `bd` cannot write the log, it warns you and continues. Use a regular file at mode `0600` with no symlinks or extra hard links.

## Offline terminal check

After building `bd.main`, run `uv run --no-project scripts/bd-smoke.py` with Python 3.11+ and Bubblewrap on Linux with user namespaces enabled. This [PTY test](../scripts/bd-smoke.py) runs the binary with a temporary home, isolated network, and scripted curl responses. It checks OSC 7501 reports and exercises delayed streaming, split UTF-8 and Markdown, disconnects, retries without tool replay, local recovery and restart after oversized image and text results, resizing, command completion, scrolling, both sign-in methods, model selection, the queue, all four tools, both Bash modes, debug logging, [Agent Skills](#agent-skills), cancellation and terminal restoration. Run `uv run --no-project scripts/bd-editor-smoke.py` to verify foreground editor handoff, cancellation and terminal restoration. Neither test verifies live OpenAI access.
