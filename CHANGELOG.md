## 0.0.2

### Patch Changes

- Recover a bd conversation that exceeds the 8 MiB request budget with /compact. Confirm local recovery to keep the original transcript and continue in the same session without rerunning tools.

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

