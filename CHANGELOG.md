## 0.0.20

### Patch Changes

- bd suggests project paths as you type, completes plain names with Tab, and filters file suggestions using .gitignore.

## 0.0.19

### Patch Changes

- Add global instructions for bd agents and teammates with ~/.bd/APPEND_SYSTEM.md.

- Show recorded tool outcomes consistently in live and restored daemon sessions, and mark missing outcomes as unknown instead of guessing from output text.

- bd writers can now read, write and edit regular files outside the project without a prompt, including paths with ../, ~/ and symbolic links. Use OS isolation to limit access. Read-only agents and CodeMode file tools keep their existing limits.

- Keep the conversation visible during /login and /logout. Cancel account changes if the shared session or controller changes.

- Keep /agent, /session and /tool in the shared chat. Show usage, estimated costs and tool counts for the current branch.

- Use /compact in an idle shared chat to request a summary or review local recovery for oversized requests.

- Use /mcp in shared chats to browse registered tools, manage server exposure and sign in or out of HTTP servers.

- Use /scoped-models in shared chats to set a model order per tab. Press Ctrl+S to save it for new tabs.

- Review folder and parent trust with /trust in shared chats. Save and reload from the idle root controller.

- Use /llama in shared chats to manage a saved local router and review model changes before confirming.

## 0.0.18

### Patch Changes

- Preserve backslashes before ! when recalling messages in shared bd chats.

- Show Esc stop only to a terminal that can interrupt the running task.

- Use saved llama.cpp models in the bd picker after restart or reconnect without signing in again. Keep typing while the catalog loads.

- Keep text typed immediately after a rejected model or thinking shortcut in shared chats, including Ctrl+L while a task is running.

## 0.0.17

### Patch Changes

- Restore the original terminal interface for default bd chats, including the framed editor, Markdown replies, command suggestions, model and session pickers, and agent tabs. Use /session to see the daemon session ID and control status. Use /draft to retrieve unsent text after a history refresh or if another terminal closes an agent tab. Background work and /detach still work.

## 0.0.16

### Patch Changes

- Switching branches with `/tree` no longer accepts a changed account. Use `/model` to confirm the new account before continuing.

- bd now starts or reuses one background daemon per home directory for interactive chats. Closing the terminal no longer cancels daemon work. Use /detach to leave, bd -r ID to reconnect, or bd --no-daemon for the original standalone terminal and its pickers. Use bd daemon start, status, stop and restart to manage the service. Restart an older history-only daemon before chatting. If the startup model is unavailable, choose a replacement with /model PROVIDER MODEL. For a session with no saved project, resume without -p and confirm the directory. Blood callers must provide std.sys.Net and std.sys.Unix and grant .Net to coding_agent for local IPC.

- List saved conversations with bd ls and print the saved branch with bd watch ID. Use the exact Session ID from bd ls. Changing its capitalization no longer opens the same journal on case-insensitive file systems. These commands can start the local daemon without resuming work or loading project tools. The terminal retries pending saves if a reader holds the journal lock and respects queue changes during the delay. With a live Session on a compatible daemon, watch follows committed updates without taking control.

- Use bd recover ROOT_AGENT_ID to inspect a leftover recovery guard and confirm the reviewed history without replaying work. Recovery and history reads check the initial model against the saved selection. New managed journals include the Session ID so the daemon can detect exchanged files, even for forks of the same Agent. Recovery no longer holds directory locks while syncing the reviewed files.

- The first bd agent is now root. Replace /agent use main with /agent use root and @main with @root. The name main no longer targets the first agent. Saved sender names are unchanged.

- Stop the daemon before exporting for legacy bd. The legacy exporter refuses homes with Agent metadata or recovery guards. Use a pre-migration backup instead. Standalone mode cannot open daemon-managed journals. It uses ~/.bd/standalone/sessions on new installations and when the daemon owns the original journals. Resume these conversations with bd --no-daemon -r ID.

- MCP discovery now checks access immediately before starting a local server or launching curl. Blood callers must allow the access callback to run more than once.

- Blood callers can set mcp_client.Config.cwd to start a stdio MCP server in an explicit working directory. Use absolute paths for both cwd and command.

## 0.0.15

### Patch Changes

- Sign in to OpenAI Codex and OpenRouter through a local browser. In bd, press Ctrl+X to copy the sign-in URL or paste the full redirect URL if the browser cannot return automatically.

- Use `/help` and `/session` or browse `/mcp` in `main` without interrupting a running bd task. MCP settings stay read-only until all agents are idle, including during manual compaction.

- Keep navigation in bd’s file search while results are pending or the window is too small to show them.

- Show a scrollbar in bd help when the shortcuts do not fit on screen.

- In bd, click a tool result, incoming agent message or `/agent` command list to toggle only that entry. Consecutive inspections now appear separately. Ctrl+O still toggles all details in the selected tab.

- Preview validated PNG tool results when expanded in Kitty or Ghostty. Other terminals and small windows keep the text label.

- Enter Azure, Cloudflare and llama.cpp settings in separate hidden fields. You can still paste the combined value into the first field.

- Type `/login ` to search providers by name, ID or sign-in method. Press Tab to complete a provider ID without starting login.

- Build bd on macOS with Apple Clang and Rust’s bundled wasm-ld when Homebrew LLVM and LLD are unavailable.

- Render nested Markdown styles, task lists, quotes, code spans and links in bd replies.

- Reduce terminal flicker in bd by updating changed rows together and restoring the cursor after each update.

- Format Markdown as assistant replies arrive in bd. Keep the original text in conversation history and use a literal preview above 64 KiB.

- Wrap table cells to fit the terminal and keep the row you are reading in view when a reply finishes or the window changes size.

- Use `/tool` in bd to compare tool call counts on the active branch and see the tools offered to the model. During a request, the list reflects the tools available when it started. Both `/tool` and `/session` restore your draft after you clear a recalled message.

- Show syntax-colored file excerpts, marked edit fragments and separate command, status and output sections in expanded bd tool results, including CodeMode and MCP.

- bd now leaves one blank line between consecutive tool results, even when they are collapsed or the terminal is small.

- Build bd and CodeMode with Blood 0.0.30 and its matching packages. For `bd --codemode blood` on Linux, replace Blood 0.0.28 at `/opt/blood` with 0.0.30 and reinstall the optional runtime. The bundled interpreter needs no extra setup. Blood callers of `tui.Terminal.open()` must now pass standard input with `tui.Terminal.open(std.os.from_raw(0))?`.

## 0.0.14

### Patch Changes

- bd now uses Blood to identify image formats from file contents. Codex Imagegen and the `read` tool still accept PNG, JPEG and WebP. `read` also accepts static GIFs.

## 0.0.13

### Patch Changes

- Build bd and the CodeMode tools with Blood 0.0.28 and its matching packages. The optional Linux runtime for `bd --codemode blood` no longer accepts Blood 0.0.26. Install Blood 0.0.28 at `/opt/blood` and reinstall the runtime. The bundled interpreter needs no extra setup.

## 0.0.12

### Patch Changes

- bd previews the first sentence of incoming agent messages and shows command names for completed Bash calls. Parallel tools show a separate details hint above progress. Press Ctrl+O or click a preview to see the full text.

- bd now uses Blood colors to highlight the selected tab’s icon and name. New replies show the agent name, and a red line marks tool calls and results, including wrapped output.

- Use slice, string addition, JSON.parse and JSON.stringify in bundled Blood Script. Set a first-line output budget or timeout with // @options:. Script errors now identify unsupported syntax or failed tools and suggest corrections.

- Blood Script now returns structured values, text, images and console output. Use explicit return, text or image instead of relying on a trailing expression. Replies include status and elapsed time. Use same-chat read references for long output. New mixed image results need this or a newer bd reader; the legacy exporter refuses lossy conversion.

- Let bd Blood Script process large tool replies, retain them across calls and run more than 32 calls without standalone worker snapshot limits.

- Use Promise.all in bd Blood Script to run up to four independent tools at once. Runs no longer end automatically after 120 seconds. Press Esc to interrupt; per-tool limits still apply. Await dependent calls explicitly, including Bash commands.

- Save and retrieve JSON values with store and load in bundled Blood Script. Successful changes follow the saved conversation branch. Values are plaintext. For an older bd, export to a new home with scripts/bd-export-legacy.py; the copy loses script state and cannot represent mixed image results.

- In bd, enable Codex Imagegen in /settings to let a writable agent generate or edit project images with your Codex login. You review each request before upload.

- In bd, press F8 to dictate into the draft with FFmpeg and your Codex login. Change or restore the shortcut in /settings. If prompted, move the cursor or edit before sending to prevent a held Enter from submitting your draft.

- bd now displays the default agent as `main`. Consecutive `/agent` commands show an unchanged list only once. When `main` is the only tab, the hint shows just `/agent new [name]`. With teammates, click `▸ /agent commands` or press Ctrl+O to show the full command list.

- In bd Blood Script, use `return await api("firecrawl")` to list a full namespace in one request. Search and inspect declarations, call registered tools with `tools.<name>`, or use `Tools.list_tools` to get all entries and their full descriptions without paging. If a server connects during a script and its catalog changes, bd rejects stale calls instead of redirecting them to another server.

## 0.0.11

### Patch Changes

- bd teams can now continue past 64 model requests without another user prompt. The limit of 32 messages between agents still applies, counting each recipient separately.

- In bd, use Shift+Tab or /thinking while a task runs. The new level applies to the next model request without interrupting the current one.

## 0.0.10

### Patch Changes

- Use bd_debug baseline and diff to compare changed rows, terminal size, cursor, status and pending replies against a fixed screen.

- Simulate HTTP 429 and 500 replies in bd_debug to test retries and cancellation offline.

- Set cols and rows on bd_debug start to test the first screen at a specific terminal size.

- Use bd_debug waitFor conditions to check the actual bd status, visible text, cursor, pending mock replies and screen stability together.

## 0.0.9

### Patch Changes

- In bd, `/resume`, `/fork`, `/tree` and other pickers open at the bottom of the conversation. Type to filter settings and thinking levels, edit searches in place and use PgUp/PgDn to move one visible page.

## 0.0.8

### Patch Changes

- The bd model picker now has an editable search field. The arrow tracks browsing, the check marks the active model and `default` marks the startup model. Press Esc to return to your draft.

- In bd, one folder decision now covers project skills and MCP servers, including changed files, subfolders and skills from parent directories. The nearest saved decision wins. Old approvals do not carry over; denials apply to both resources. Replace `bd mcp trust` and `bd mcp untrust` with `/trust`, then restart. Replace `--trust-project-skills` with `--approve --no-mcp` (also disables personal servers). Use `--no-approve` to skip project resources for one run, including resources added before `/reload` in an initially empty folder.

- In bd, slash commands and skills appear below the input box. The cursor stays in your draft while you browse.

- bd can now register and validate MCP tools that use a supported subset of JSON Schema Draft-07, including Firecrawl tools. Select a server in `/mcp` for skipped tool counts by reason, or run `bd mcp list --json` for individual reasons.

## 0.0.7

### Patch Changes

- In bd, `/agent new [NAME]` (formerly `/agent add`) gives the new agent the same tools as Main, including file edits, Bash, CodeMode, enabled MCP tools and team controls. For a read-only teammate, ask a writer to use `agent_spawn` instead.

- In bd, use `/agent new` to pick an unused lowercase name at random, or `/agent new Bob` to choose the name yourself.

- In bd, use `/agent` to list agents, `/agent new [name]` to create one and `/agent rename <name>` to rename the selected agent. Use `/agent use <name>`, `/agent stop <name>` or `/agent close [name]` with Tab completion. The previous `list`, `add` and `switch` commands still work.

- Build bd and the CodeMode tools with Blood 0.0.26 and its matching packages. The updated optional Linux runtime for `bd --codemode blood` no longer accepts Blood 0.0.25. Install Blood 0.0.26 at `/opt/blood` and reinstall the runtime. The bundled interpreter needs no extra setup.

## 0.0.6

### Patch Changes

- Run `bd update` to install the latest stable GitHub release over the running executable. The updater verifies the SHA-256 checksum, checks the new binary and prevents concurrent updates from overwriting each other. Use `bd --version` to see the installed version.

## 0.0.5

### Patch Changes

- Blood applications can pass nested JSON Schema in `ai.Tool.schema` and check adapter support with `ai.supports_tool`. Validate these calls against the original schema instead of the flat `ai.validate_call` API. Use `ai.Item.Output.is_error` or `agent.Session.result_with_status` to report failures to chat providers that support tool result status.

- bd highlights labeled code blocks as replies stream in, when they finish and when you reopen a conversation. In diff and patch blocks, additions appear green and deletions red.

- Connect Main to trusted MCP servers over stdio or Streamable HTTP. Use `bd mcp` and `/mcp` to manage servers and choose direct, searchable, CodeMode or hidden tools. Start with `--no-mcp` to skip all MCP connections.

- Type in /resume to filter saved conversation titles and first-prompt previews. Tab keeps your search when switching between Current and All.

- Use CodeMode in Main without extra setup on Linux x86-64 and Apple silicon. The default language is now `blood-script`. To keep using compiled Blood on Linux, start `bd --codemode blood` with the optional runner installed.

## 0.0.4

### Patch Changes

- On supported Linux systems, install the optional CodeMode runner to let Main chain read, write, edit and Bash in a Blood program and return only the selected text.

- Keep joined emoji and the text that follows them visible in bd_debug terminal snapshots.

- Connect a local llama.cpp router with `/login llama.cpp` and manage its models with `/llama`. Blood consumers with exhaustive `ai.Provider` matches must add `.LlamaCpp` or a fallback.

- Set `/thinking [level]`, per-model defaults and an ordered `/scoped-models` list. Enter changes the active tab. Use Ctrl+S to keep the default. Update exhaustive `ai.Effort` matches for `Off`, `Minimal` and `Max`. TUI consumers should handle the new shortcut events for Ctrl+A and Alt+Up.

- Sign in to OpenRouter with a browser or API key. Codex refresh now rejects account changes. Use `/login` again if a refresh fails.

- Manage saved logins with `/login [provider]` and `/logout`. Switch providers in the current tab with `/model [provider/model]` without resetting the conversation. Enter no longer saves a startup model. Use Ctrl+S in the picker to save it.

- Restore the model and thinking level on the selected conversation branch. Older bd versions cannot read all new records. Stop bd and export a separate copy with `scripts/bd-export-legacy.py` before downgrading.

- Use `/session` to see completed requests, token counts, cache usage and estimated cost by provider and model on the current branch.

- Build bd and the CodeMode tools with Blood 0.0.25. The workspace now uses the matching image and yaml packages.

- The previous Blood dependency grant for `coding_agent` no longer covers the interactive application. Add `.Env`, `.Scheduler`, `.Stdio` and `.Tty` to the caller’s `caps` and `Dep.caps`, and set `allow_ffi: true` on the dependency. No changes are needed to run `bd`.

- Choose a chat provider with `/login` and filter model IDs in `/model`. The `ai` library now covers the built-in pi-ai 1.12.0 catalog for chat, image generation and classification. Blood applications that match only the two OpenAI variants of `ai.Provider` must handle the new variants or add a fallback. Use `model.api` for providers with multiple APIs.

- Use /resume to list conversations in the current folder and press Tab to see all projects. The picker shows titles first and moves project names and timestamps below them in narrow terminals.

## 0.0.3

### Patch Changes

- Install or update bd in ~/.local/bin with curl on Linux x86-64 and Apple silicon Macs.

- Fix bd startup on Apple silicon Macs. Settings, sessions, project files, skills and Bash now work without Linux /proc. Blood callers of coding_agent.local_bash must provide std.sys.Fs as well as std.sys.Process.

- Use /tree in bd to switch branches without losing earlier replies. Use /fork to edit a past prompt in a separate session, or bd --fork ID to copy a saved session with all its branches.

## 0.0.2

### Patch Changes

- Give bd a Blood-inspired red theme with clearer prompts, replies, tool failures and settings. A pulse shows when a task is running. Existing theme and reduced-motion settings still work.

- Use the project-local Pi tool `bd_debug` to drive `bin/bd` in a temporary offline terminal, inspect screens and debug events, and supply mock replies without using your bd login.

- Render inline and display LaTeX math in bd prompts and replies, including stacked fractions, limits, matrices and cases. Keep short inline formulas together, stretch delimiters around tall expressions and wrap long equations at operators in narrow terminals. Preserve fraction grouping, separate adjacent equations and handle prices and norm symbols in tables. Continue formatting after unmatched math delimiters. Use /settings to show the original notation instead.

- Run multiple agents at once in bd. Main can start read-only teammates with `agent_spawn(name, message)`, cancel work without closing the conversation with `agent_cancel`, and close idle tabs with `agent_close`. Use `agent_list` to get the numeric IDs for `agent_send`. In chat, use `/agent add Bob` and `@Bob`. Tab symbols distinguish a local answer (`✓`) from a message delivered to Main (`↙`), a stop (`■`) or a failure (`!`). The header explains the selected tab’s status. Your corrections and agent messages now wait for all tool calls in the current response, including pending writes. Use Esc rather than Enter to stop work. Each new model request takes one steer in arrival order, so several steers can increase request costs. Pending steers keep their original text through automatic compaction. The steering preview identifies the sender. Only your own messages can become drafts. Use this version or later to resume a journal that starts with a queued prompt. Agents can receive work while you read `/help`. Retrieved drafts and recalled messages stay in the addressed tab, even if the text starts with `@all`. Press Esc to stop an agent until you send it another prompt, even across `/new` and `/resume`. Only Main can edit files or run Bash. The team limit of 64 model requests stays in effect until your next prompt, even if you close the last teammate.

- View ten types of Mermaid diagrams in bd, including class diagrams, mind maps, timelines and Git graphs. Choose streaming, final-only or source display in /settings. Narrow terminals show the source until the diagram fits.

- bd now separates tools, rules and skills in the model prompt. Each agent sees instructions for the tools it can use.

- GitHub Releases now include bd binaries and SHA-256 checksums for Linux x86_64 and macOS ARM64. The macOS build is experimental: settings, file operations, and Bash tools still depend on Linux /proc.

- Identify bd consistently in Codex sign-in and model requests.

- Recover a bd conversation that exceeds the 8 MiB request budget with /compact. Confirm local recovery to keep the original transcript and continue in the same session without rerunning tools.

- Show relevant shortcuts on the bd welcome screen based on sign-in status and saved conversations. Keep the Bash permissions notice visible when browsing commands or files.

- Local builds now use `bin/`. Build bd with `blood build bd.main -o bin/bd` and run `./bin/bd`. For CodeMode, run `blood build cli.main -o bin/codemode-worker` and `blood build host.main -o bin/host`. Update scripts to use `./bin/codemode-worker` and `./bin/host` instead of `./cli` and `./host`. For WASI, use `bin/codemode-worker.wasm` as the output path.

## 0.0.1

### Patch Changes

- In `ai.respond` and `ai.fits`, replace the trailing `disable_tools` and `multiple_calls` booleans with `.Single` (default), `.Parallel`, or `.Disabled`. If you omitted both flags, no change is needed.

- bd shows /help and Ctrl+D exit at an empty idle prompt, even after a reply. The footer switches to the clear shortcut as you type and keeps queue and stop shortcuts visible in narrow terminals. During a task, Ctrl+D at an empty prompt explains how to exit. With command suggestions open, the footer shows whether Enter runs the command or fills it in.

- Use Agent Skills in bd from personal and trusted project .agents/skills directories. Select a skill with /skill:name or let the model load it on demand. Refresh skills with /reload.

- bd runs model-requested Bash commands without user confirmation or a sandbox. YOLO is the default, including for existing settings. Choose Auto in /settings → Approval to let the same model run or skip each command.

- bd reads large text files in pages, keeping whole lines when they fit, and resizes large images without changing the originals. Read and Bash text results are limited to 2,000 lines or 50 KiB each. Plain-text results distinguish file contents that start with `Error:` from actual failures. Image filenames no longer cause false truncation warnings on resume.

- bd now displays the current Git branch when space permits and refreshes it after a Bash command finishes or stops.

- Repeated attempts to run a local command while bd is busy now keep the draft and show one Run when idle hint instead of adding warnings to the conversation.

- Override bd chat shortcuts in a private ~/.bd/keybindings.json and apply them with /reload. Invalid reloads keep your current bindings.

- Type /help at an idle bd prompt to browse commands and your current chat shortcuts. Use PgUp and PgDn to scroll. Press Esc to return. If /help or a blocked /exit restores a draft, its command suggestions return too.

- Use /settings → Debug mode in bd to log diagnostic events to ~/.bd/debug.log without recording conversation text or credentials. Logging is off by default.

- Undo draft edits with Ctrl+- or Alt+Z in bd. Move and delete by word or logical line. Ctrl+U now deletes back to the line start; use Ctrl+C to clear the entire draft.

- Fix bd and ai rejecting the first streamed text part when OpenAI initially marks an empty message as completed.

- Use Ctrl+G in idle bd chat to edit the draft with VISUAL or EDITOR. Save in place and exit successfully to update the draft without sending it.

- Type @ in bd to find project paths. Tab or Enter inserts a relative path without reading or uploading file contents.

- Open bd in a full-screen terminal with a fixed prompt and scrollable history. Browse up to eight slash commands or skills at a time with PgUp and PgDn. Complete a command with Tab even while bd works, then press Enter when idle to run it.

- In bd chat, leading ! now opens a Bash confirmation. Use ! to attach the result to your next message, !! for terminal-only output or `\!` for a literal exclamation mark. Commands run without a sandbox.

- bd retries transient model request failures after 2, 4 and 8 seconds without rerunning completed tools. Close suggestions and press Esc to cancel a retry.

- Ctrl+J (LF) now inserts a newline in bd instead of submitting. Send CR for Enter or rebind submit. Ctrl+Q queues a follow-up and Alt+Q retrieves pending messages, including on WSL.

- bd runs up to four compatible tools at once. Writes and edits to the same file stay in order, including case differences and potential DOS short-name aliases. Request dependent Bash commands in separate rounds. Ctrl+O shows the group and stopping keeps completed results. For Blood integrations, replace `Approval.execute_with_status` with `Approval.run` and `ToolResult`. Use `ai.fits` for the whole request instead of `ai.request_room` and `ai.output_cost`.

- bd displays large bracketed pastes as one removable marker and sends the original text, not the marker.

- The bd startup prompt explains how project skills can influence edits and commands. Choose Trust (remember) or Do not trust (remember) to save your decision in ~/.bd/trust.json. Use /trust to review, change or forget decisions. bd -p also uses saved choices. The read, write and edit tools block access to trust.json even through a project bind mount.

- bd now previews pending corrections and follow-ups separately from the conversation, with counts and a retrieval shortcut.

- After /reload, bd confirms that it kept the conversation and shows the current Bash approval and debug settings.

- bd explains request and storage errors in plain language. The debug log and the new ai.respond_stream_detailed function distinguish misplaced, late and conflicting text updates without exposing the response body.

- When you exit a saved conversation, bd prints `bd -r <session-id>`. Run that command or `bd --resume <session-id>` to continue the same conversation.

- Use `/resume` in bd to continue a saved conversation. The old `/resumes` command no longer works.

- Press Alt+Up or Alt+Q in bd to withdraw pending messages as separate editable drafts without stopping work. Select with Enter or discard with Delete.

- Track bd from another tab in Rex and other terminals that support OSC 7501. Reports show foreground activity, sign-in prompts, completion and errors without sending conversation content.

- bd now shows your messages on the right, including steering and queued follow-ups. Replies and tool output stay on the left.

- Steer with Enter or queue a skill with Alt+Enter while bd is working. The provider receives the verified expansion; the conversation shows the original command. Use this version or newer to resume conversations that dispatched queued skills.

- Find bd skills by name or abbreviation after /. Tab completes the selected skill and adds a space for arguments when needed.

- Rebuild bd in place with /reload while keeping the current conversation, input history and session ID.

- In bd chat, Ctrl+C now clears the input instead of stopping or exiting. Close menus and press Esc to stop and retrieve pending messages. Ctrl+D deletes forward or exits at an empty idle prompt without pending drafts or output. Use /exit to quit under the same conditions.

- Fix bd and ai rejecting streamed text when a known ID, the only open message or a new content part resolves a missing index. For out-of-range text, the bd debug log and `ai.respond_stream_with_diagnostics` now identify the failed check, event, indexes, their sources and the message size when known, without recording reply text or item IDs. After validation retries run out, bd reminds you to check completed tool results.

- Add bd, a terminal coding agent with OpenAI sign-in, model selection, tool approvals, steering and follow-ups. Add native function calls to the ai package.

- bd now uses time-ordered UUIDv7 filenames for new conversations. Use /resume to continue older conversations without renaming their files.

- Long bd drafts now wrap to the window. Up and Down move by visual line before browsing sent messages.

- Build bd and the CodeMode tools with Blood 0.0.23. The workspace now selects the compiler version that matches the locked `image` and `yaml` packages.

- Support structured JSON tools, comparisons, conditional execution, and bounded array transformations in CodeMode scripts. Add recoverable `try`/`catch`, named functions, text operations, and optional compressed snapshots. Save committed session bindings across turns and run the same worker protocol on WASI Preview 1.

- Add the standalone `ai` Blood package for text generation with OpenAI API keys or Codex OAuth. Each provider has its own model catalog. Applications control credential storage and refresh.

- Add Promise methods, async callbacks, and await to CodeMode scripts. Hosts can deliver concurrent tool replies in any order and resume a partially completed batch in a fresh worker.

- Replace the template with an experimental Blood tool runtime that can resume a pending call in another process.

- Reject known resolver handles before tool dispatch. Fix object parsing, length arithmetic and addition with JSON integers. Preserve byte-bounded final results and let sessions retry turns that fail during setup. Finish pending Promise runs and sessions on their original build: the new parser rejects their old checkpoints.

- In `tui.Editor.field`, replace the optional final `framed` boolean with `.Framed` for `true` or `.Plain` for `false`. The default is still plain.

