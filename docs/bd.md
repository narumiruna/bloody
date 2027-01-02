# bd terminal coding agent

`bd` works in the directory where you start it. See [Quick start](../README.md#quick-start) for the runtime requirements and the installer for Linux x86-64 and Apple silicon Macs. [CodeMode](#codemode) is built in.

**Before you start:** `bd` can read and change files outside the project and run Bash commands without asking. It runs with your permissions. Read [What bd can access](#what-bd-can-access) before you sign in.

To compile `bd`, install the [build prerequisites](../README.md#build-from-source). Then run these commands from the repository root:

```sh
blood pkg fetch
bash scripts/build-bd.sh
./bin/bd
```

To run `bd` from another repository, first check that `command -v bd` does not name another program. Install the binary in a directory on your `PATH`:

```sh
mkdir -p "$HOME/.local/bin"
install -m 755 ./bin/bd "$HOME/.local/bin/bd"
export PATH="$HOME/.local/bin:$PATH"
bd
```

By default, `bd` starts or reuses a [local daemon](#manage-the-local-daemon). Enter `/login` to sign in. After signing in, run `bd -p "print hello world"` (or `bd --prompt "print hello world"`) to send a plain message automatically. The terminal stays open for follow-up messages. Use `bd --no-daemon` for the [standalone interface](#standalone-mode).

## Update bd

Run these commands in your shell, not at the chat prompt:

```sh
bd update
bd --version
```

`bd update` checks the latest stable [GitHub release](https://github.com/narumiruna/bd/releases/latest) for Linux x86-64 or macOS on Apple silicon. If your installed release is the same or newer, nothing changes. No login or interactive terminal is required.

The command updates the executable you ran, following symbolic links. You need read and write access to its directory. `bd` verifies the archive's SHA-256 checksum and runs the new binary with `--version` before replacing the old file in one rename. If a check fails, the old file stays in place. Open sessions keep using the old version until you restart them.

Only one `bd update` can replace an executable in the same directory at a time. If another update holds the lock or has changed the executable, wait for it to finish and run `bd update` again.

Local builds report `bd dev`. Running `bd update` on a local build replaces it with the latest release. To keep your local changes, [rebuild from source](../README.md#build-from-source) instead. If your copy does not recognize `update`, rerun the [installer](../README.md#quick-start).

## Manage the local daemon

A daemon is a background process. All terminals with the same user and verified `~/.bd` share it, even across projects. The daemon runs the model and tools. Each `bd` starts a new conversation in the calling directory; it does not attach to somebody else's running task. A Session is a conversation with its own ID.

| Task | Command |
| --- | --- |
| Find commands | Type `/` to browse suggestions. Press **Tab** to complete or **Enter** to run the selection. Enter `/help` to see shortcuts. |
| Inspect the shared chat | Enter `/session` for the Session ID, project, model, activity, role, reconnect command and [usage and estimated cost](#session-usage). Enter `/tool` for call counts and available tools by source. |
| Manage accounts | In the idle controller, use `/login`, `/login PROVIDER` or `/logout`. The selectors keep chat visible. Enter credentials only in the hidden field. A change of controller or Session cancels the menu. After changing the active account, use `/new` before sending. |
| Select a model | Enter `/model` or press **Ctrl+L**. Type to filter and press **Enter** to select. In chat, you can also use `/model PROVIDER MODEL [EFFORT]`. If there is no startup model, use the picker or `/model PROVIDER MODEL` without an effort to save the first default. Then use `/thinking` in chat. After `/login llama.cpp`, the picker includes models from the saved router. A new or reconnected client reads the model list when you first open the picker or cycle models. Press **Esc** to cancel the lookup. If a new model is missing from the list, use `/model llama.cpp MODEL` to select it by ID. |
| Change settings | Use `/thinking` or **Shift+Tab** for reasoning effort. Use `/settings` to select a model, effort, Bash approval mode or auto-compaction threshold. |
| Save defaults | In an idle writer tab with control, press **Ctrl+S** in `/model` or `/thinking`. **Enter** changes only this conversation. If saving fails, check the selected value before trying again. Other tabs keep their choices. |
| Limit the model list | Use `/scoped-models` to filter and order models in this tab. **Enter** toggles a model. **Alt+↑/↓** changes the order. **Esc** keeps the list in this tab. **Ctrl+S** saves the list for new tabs from the idle controller. An empty list allows all models. |
| Manage local models | Use `/llama` from the idle controller to check the [saved llama.cpp router](#local-models-with-llamacpp). Review the full model ID before you confirm a load, unload or download. **Esc** stops waiting, not necessarily the operation. Check status before you retry. |
| Manage project resources | Use `/trust` to review folder trust or `/mcp` in `root` to inspect servers, tools and exposure. You can also use `/trust accept`, `/trust deny`, `/mcp enable NAME`, `/mcp disable NAME`, `/mcp reconnect NAME` and `/reload`. |
| Compact the current branch | As controller, use `/compact` when the tab is idle, even if Auto compact is off. A summary request can incur charges. If the request is too large, review the [local recovery](#recover-an-oversized-conversation) before confirming. Recovery does not call the model. Neither action deletes history. |
| Work with another Agent | Use `/agent new Bob` and `@Bob MESSAGE`. With teammates, `@all MESSAGE` targets every open agent in this tree once, including this tab. The message is literal, even if it starts with `/`. Each recipient can incur charges. Click a tab, press **Alt+1–9** or enter `/agent use root` to switch. Each tab keeps its draft. If another terminal closes the selected tab, switch to an open tab before you sign in or send a message. Enter `/agent` or `/agent list` for the roster. With teammates, click `▸ /agent commands` or press **Ctrl+O** for instructions. |
| Recover a draft | Use `/draft` to retrieve text from a tab another terminal closed. If a refresh happens while you edit a recalled prompt, your edits stay in the editor and `/draft` retrieves the earlier draft. Review the text before sending it to the current agent, or press **Ctrl+C** to clear it. Repeat for other drafts. **Undo** keeps recovered text and recalled messages such as `/detach` as text, not commands. |
| Edit and send | Use **Shift+Enter** for a new line, **Ctrl+G** for an external editor when idle and **Ctrl+C** to clear the input. While working, **Enter** steers and **Alt+Enter** queues a follow-up. |
| Retrieve pending messages | Press **Alt+↑** or **Alt+Q** as controller. Select a draft, edit and send it again, or press **Delete** to discard it. Messages already dispatched cannot be withdrawn. Redacted items and messages from agents stay queued. Your earlier draft stays in the editor when you finish. |
| Use a skill | Type `/skill:` and press **Tab** to complete a name. The daemon expands only a skill in its active [catalog](#agent-skills). The transcript shows the command, not the instructions. |
| Run local Bash | In an idle writer tab with control, use [`!` or `!!`](#run-bash-from-chat). Check the full command and select **Run**. `!` shares the result with the next ordinary prompt or skill; `!!` never sends the result to the daemon. |
| Dictate | Press **F8** in the idle controller. [Dictation](#voice-dictation) runs in your terminal and inserts text for review. It does not send a prompt. |
| Read replies | Use **PgUp/PgDn** to scroll and **End** to follow new output. Click one tool or press **Ctrl+O** to toggle all details in this tab. |
| Monitor work | The controller shows active calls, context use when available, compaction, approval and retry status. After a failure, check the suggested next step and any completed actions before retrying. |
| Interrupt or detach | Press **Esc** to close a menu or suggestions first, then **Esc** to interrupt. Use `/exit` or press **Ctrl+D** at an empty prompt to quit. If work or drafts remain, the terminal stays open. Use `/detach` to leave work running. **Closing the terminal does not cancel work.** Tools can still change files and requests can incur charges. Unsent drafts are local and are not saved. |
| Resume or observe | Enter `/resume` to find previous conversations by Session ID, Agent ID, path or activity. The controller can also see permitted first-prompt summaries for this agent. Press **Tab** for all projects. You can also run `bd -r ID` in the original project with the same startup options, or enter `/resume ID`. A second client observes. Only the controller can use **Esc** to stop work. Use `/control release` on the controller and `/control claim` on the observer to transfer control. |
| Branch or copy | Use `/tree` to select a saved point on any branch, or `/fork` to select a user prompt. The current point is marked with **●**. Reopen the picker if the Session changed. Selecting a point does not rerun tools. If you recalled a prompt over a draft, `/tree` restores the draft first. Send or clear it before you change branches. The pickers show item numbers for `/tree ITEM` and `/fork ITEM`. Run `bd --fork ID` to copy all saved branches into a separate conversation. |

The **controller** receives a short tool description first. Expanding a visible card loads its saved arguments and result in pages of up to 64 KiB. A Read card shows the file and range; a Bash card shows the command, exit status and output. An Edit card shows the recorded replacements, not a fresh read of the file. Images can appear as text descriptions. Binary MCP data and suspected credentials can make a card unavailable. These checks cannot recognize every secret. An old record without a reliable outcome shows **status unknown**, even if its output starts with `Error:`.

Observers and `bd watch` receive only tool summaries. They can still see chat messages. Changing control invalidates access to tool details. It cannot erase information already seen or recorded by a terminal.

The `/agent`, `/session` and `/tool` reports stay in this tab. You can type immediately, even during a reply. Other terminals and the model do not receive the reports. The open terminal keeps expansion choices, scroll position and reports for matching history items. An earlier report can be stale. Run its command again to refresh it. Closing the terminal discards this local display state. **Esc** is not needed to dismiss a report. It can interrupt a running task. `/help`, device codes and confirmation pages still use a separate screen.

Only the idle `root` controller can save project changes. Wait for all agents to finish. Check the folder and warnings before saving trust. Trusting a parent also covers sibling projects. With `--approve` or `--no-approve`, trust is read-only. In `/mcp`, you can also change the default exposure or sign in to or out of a supported HTTP server. Only the initiating terminal handles the browser redirect. A successful change reloads project resources. If the update is not confirmed, check the saved setting and use `/reload` before continuing.

**After an upgrade**, check `bd daemon status`. If either end lacks the `interactive-v2` capability, expect tool summaries only. The new controller shortcuts, progress details and cross-branch picker also require both updates. Older daemons can omit usage, menus, `/tool` or `/compact`. Let work finish, run `bd daemon restart` when safe, then reconnect with the updated client. Do not open updated journals with an older binary. In particular, older readers cannot replay selective queue withdrawals.

If `bd` cannot load the agent list, the current chat stays open and `bd` retries. Check `~/.bd/agents/` for unrelated files such as backups. Keep backups outside that directory.

If the saved startup model is no longer available, start `bd` without `-p` and use `/model PROVIDER MODEL` to select a new default. Sign in first if needed.

If an older journal or an empty Session has no saved project, start `bd -r ID` without `-p`. Review the directory and type `yes` to let tools run there, or press **Esc** to cancel. The same check applies to `bd --fork ID` for older journals. A startup prompt cannot confirm a project.

A live Session keeps its original project and tool environment. A startup prompt is sent only after the client has control of a compatible, idle Session. If the connection fails, check the Session before retrying. The client does not silently switch to standalone mode.

To inspect conversations without resuming work:

```sh
bd ls
bd watch 017f22e2-79b0-7cc3-98c4-dc0c0c07398f
```

Copy the full Session ID from `bd ls` without changing its capitalization. This also applies to `bd -r` and `bd --fork`, even on a case-insensitive file system. For an inactive Session, `bd watch ID` prints the saved conversation on its selected branch and exits. For a loaded Session, it follows committed history without requesting control. Press Ctrl+C to stop watching. Neither command resumes work, changes the selected branch or loads project tools. Both commands can start the daemon if it is not running. If the saved file changes between pages, run `bd watch ID` again to read the new revision.

The list ignores files without a valid Session ID. If a save fails during a live chat, use `/recover` to check the available actions before leaving.

```sh
bd daemon start
bd daemon status
bd daemon stop
bd daemon restart
```

`start` starts a detached service or connects to the existing instance. `status` reports its version, instance ID, loaded Session count and shutdown blockers. It exits with status 1 if no daemon is running. Neither `status` nor `stop` starts a service. `stop` succeeds if no service is running. `restart` waits for shutdown before it starts the installed binary. Updating `bd` does not replace a running daemon.

If `bd ls` reports `review_required`, run `bd recover ROOT_AGENT_ID` with the root ID from the listing. This starts the daemon if necessary. A guard in `~/.bd/recovery/` means a previous daemon did not confirm a clean shutdown. A valid last line in a journal does not prove that a write completed or that a subprocess stopped.

1. Check the listed files, unfinished tools, undelivered inputs and any processes that may still be running. Check the effects on your project. Do not resume the conversation or remove the guard manually.
2. If you can verify the history and account for all processes and effects, run `bd recover ROOT_AGENT_ID --confirm REVIEW_ID` with the review ID from that inspection. This checks the files again, syncs the retained data and removes only the matching guard. It does not stop processes, undo changes, replay work or grant approval.
3. If the evidence changes or storage is busy, inspect the guard again. The daemon keeps the guard if it cannot verify the files. The daemon checks the Agent and the recorded initial model. New daemon-managed journals also record the Session ID. Recovery rejects a journal with a different ID, even if both Sessions belong to the same Agent.

Older journals have no Session ID in the header. The daemon does not rewrite them and cannot detect every file swap. Keep the original files for review. Do not mix journals and Agent metadata from different backups. Do not open them in an older client that does not enforce guards.

The service uses a private Unix socket at `~/.bd/daemon.sock`. Both endpoints check the peer's user ID. The daemon holds `daemon.lock` and an exclusive `execution.lock` while running. Use a short absolute home path and keep `~/.bd` private (mode `0700`). Do not remove a live socket or lock file. After upgrading from a history-only daemon, run `bd daemon restart` when safe.

## Standalone mode

Run `bd --no-daemon` to use the same terminal interface without starting, contacting or stopping a daemon. The terminal runs its own tasks. They do not continue in the daemon when you exit. Settings and logins still come from `~/.bd`.

- On a new installation, standalone journals go in `~/.bd/standalone/sessions/`. Use `bd --no-daemon -r ID` or `bd --no-daemon --fork ID` for these conversations. They are not in `bd ls` or `bd watch`.
- An existing `~/.bd/sessions/` can still be used directly if there is no running daemon, Agent metadata, recovery guard or standalone directory. Close these legacy terminals before starting the daemon.
- Otherwise, standalone mode uses its separate directory, including after the daemon stops. It cannot resume daemon-managed Sessions. Use `bd -r ID` for those.

### Copy a conversation between modes

Use an **offline copy** to continue under a new Session ID. It preserves the saved branches and their selected point. It does not copy active processes, peer agents or unsent drafts. The source journal stays unchanged.

1. Note the exact source ID and original project directory. Finish all work. Complete any [required recovery](#manage-the-local-daemon). Close all standalone terminals, including older versions.
2. Stop the daemon with `bd daemon stop`. If it refuses, resolve the blockers. Do not remove locks, sockets or recovery guards.
3. Run **one** command:
   - From isolated standalone storage to the daemon: `bd copy --to daemon ID`.
   - From daemon storage to standalone: `bd copy --to standalone ID`.
4. From the original project, run the command printed by `bd copy`: `bd -r NEW_ID` or `bd --no-daemon -r NEW_ID`. The daemon adopts its copy as an independent root on first resume. Future changes in either copy do not affect the other.

The source must be a daemon root with write access or an isolated standalone journal with recorded write access. An older standalone journal without that record can still be resumed in its original mode. Copying fails if ownership, permissions, locks, pending work or history cannot be verified. Do not move files between the two directories by hand.

The following sections describe standalone use. See the [daemon table](#manage-the-local-daemon) for controller permissions and shared chat commands.

## Work with multiple agents

The first agent is now `root`, not `main`. To select it, use `/agent use root` or `/agent use /root`. With teammates, address it with `@root`. The name `main` no longer identifies the first agent. Saved messages keep their original sender names.

You can run up to nine agents in one `bd` terminal. They share the project, saved logins, startup defaults and skill catalog. A new teammate starts with the creating tab's model, thinking level and model list. Each tab can then change these independently. Agents see changes to the same files, but they do not inherit each other's conversations.

- **Writers:** `root` and agents you add with `/agent new` have the same tools. They can edit files, run Bash, use CodeMode and call enabled MCP tools. Give writers separate files to avoid conflicting edits.
- **Read-only agents:** Agents created by the `agent_spawn` tool can only read files, list agents and send messages.

After signing in, you can ask `root` directly: `Start three agents named agent1, agent2 and agent3. Ask each to send you a greeting and show me their replies.` `root` can start all three without switching your tab.

| Command | Result |
| --- | --- |
| `/agent` | List agent IDs, names, permissions and status. When only `root` is open, the hint shows `/agent new [name]`. With teammates, click `▸ /agent commands` to expand just that list. Click the list again to collapse it. Repeating the command does not duplicate an unchanged list. |
| `/agent new` | Open a tab with an unused, random lowercase name. |
| `/agent new Bob` | Open a tab named Bob. The new agent has the same tools as `root`, even if you run the command from a read-only tab. |
| `/agent rename Bob` | Rename the selected agent without changing its ID or conversation. You cannot rename `root`. |
| `/agent use Bob` | Switch to Bob. You can also click a tab or press **Alt+1–9**. |
| `/agent stop Bob` | Stop Bob's work without switching tabs. Keep the conversation and retrieve queued user input as drafts. |
| `/agent close Bob` | Close Bob's tab. Omit the name to close the selected tab and return to `root`. Finish or stop work and resolve drafts first. `root` stays open. |

After `use`, `stop` or `close`, type a space and part of a name. Use **↑/↓** to select a match and **Tab** to complete it. **Enter** runs the command as typed. The older `/agent list`, `/agent add [name]` and `/agent switch <name>` forms still work.

For example, enter `/agent new Bob`, then `@root Read the parser and ask Bob to check edge cases. Compare his reply with your findings.` Opening the tab does not send a model request. You can keep typing in Bob's tab while `root` works. `root` and Bob can exchange messages directly.

The selected tab has a red background behind both the status icon and the name. The top right shows its status. Switching preserves each draft, cursor, input history and scroll position. Background replies do not change the selection. The tab row disappears when only `root` remains. Use `/new` to start a fresh conversation in the selected tab, not to add an agent.

**Tab symbols.** Each tab shows the state of its current or most recent turn.

| Symbol | Status | Meaning |
| --- | --- | --- |
| ○ | Idle | The agent is ready for work. |
| ● | Working | The agent has work in progress. |
| ✓ | Answered here | The answer is in this tab. For a teammate, `root` has not received a message from this turn. |
| ↙ | Delivered to `root` | `root` received a message the teammate sent with `agent_send` this turn. This does not forward the final answer. |
| ■ | Stopped | The agent waits for a new user prompt. |
| ! | Failed | The task ended with an error. |

Delivery means `bd` has started a model request for `root` that includes the message. It does not guarantee a reply. If a teammate sends several messages in one turn, the first delivery counts. The tab shows `●` while the sender works and `↙` when it finishes normally. A queued message or a late delivery from an earlier turn does not change the current turn’s status.

Use unique names of up to 24 display columns and 64 UTF-8 bytes. Letters, digits, `-` and `_` are allowed. Names are case-insensitive; `all` is reserved.

**Addressing.** Plain text goes to the selected agent. At the start of a prompt, `@Bob message` goes only to Bob and `@all message` goes to every agent, including the selected one. For example, `@all Review README.md for outdated commands` starts independent requests. Addressed text does not run slash commands, expand skills or attach shell output. In the recipient’s tab, retrieved drafts and ↑ history recall keep addressed messages as **Text only**, even after you resume a saved conversation. A leading `@all` in that text does not send to other agents. Press ↓ to return to your draft after recall. Only a matching name or `@all` selects a recipient. Other `@` references keep the usual file completion and go to the current tab if sent. Use a path such as `./Bob` to refer to a file instead.

**Tools for agents.** Writers have all five team tools from the first request. Each agent’s prompt lists only its available tools in `<tools>`, followed by `<rules>` and, when applicable, `<skills>`.

| Tool | Available to | Behavior |
| --- | --- | --- |
| `agent_list()` | All agents | Return a JSON array with `agent_id`, `name`, `role`, `status` and `you` for each agent. The caller has `you: true`. An agent with a background summary in progress counts as `working`. |
| `agent_spawn(name, message)` | Writers | Open a read-only teammate in the background and send its first message. Example result: `{"agent_id":2,"name":"Bob","message_id":1,"status":"queued"}`. |
| `agent_send(to, message)` | All agents | Send the same message to one or more agents. To reply, use the incoming `sender_id`, not the message `id`. |
| `agent_cancel(to)` | Writers | Stop current work but keep the tabs, conversations and drafts. Idle agents are unchanged. A new message can start work again. |
| `agent_close(to)` | Writers | Close teammates with no active work, open menus or drafts. Cancel active work first. If the selected tab closes, focus returns to `root`. |

Tools use numeric agent IDs, not names. Set `to` to an array of one to eight distinct IDs, such as `[2]` or `[2, 4]`. If any ID is unknown, repeated or belongs to the caller, the entire call fails. Sending to a stopped agent or closing a busy agent also fails for the whole group.

`agent_cancel` and `agent_close` cannot target `root` (ID `1`). IDs belong to the current `bd` run, not to a saved session or a tab position. They survive `/new` and `/reload`. Reopening a name after closing it gives the new agent a new ID. After restarting `bd`, call `agent_list()` again.

Each message must contain non-whitespace text and fit in 8,192 UTF-8 bytes. A queue confirmation means bd added the message to the recipient’s steering queue. It does not mean the recipient has read the message or finished the work. Look for `↗ Bob` when sending and `◆ Agent ↙ root` when receiving. The collapsed view shows the first sentence or line of each incoming message. Click the preview to read the rest. Click the message body to collapse it. The recipient gets the full message. A normal final answer stays in its own tab. Agents use `agent_send` for both requests and replies.

Changing providers or login identities in a tab with history stops automatic wake-ups. Restoring a conversation with history also pauses these wake-ups, even when the saved model matches the startup default. Send a prompt to that tab to allow agent messages again. If any addressed tab has no active login, bd rejects the whole delivery.

**Agent messages steer the recipient.** An idle agent starts work, even while you read `/help`. In `/resume`, `/tree` and `/fork`, messages wait until you leave the picker. If one arrives, bd keeps the current conversation instead of switching. A busy agent finishes all tool calls from the current response, even if they run in several groups. Your corrections and agent messages share one queue. Each new model request takes the oldest pending correction or agent message, ahead of any follow-ups. Several messages can therefore require several requests. To wait for a reply, an agent can end its turn. A new message starts work again.

Agent messages do not grant user authorization. Only the message and its source are forwarded, not the sender's full history. Messages can still contain file contents and are sent to the recipient's provider and saved in plaintext journals. These tabs are not a sandbox.

**Stopping and cost.** After closing menus, **Esc** stops only the selected agent. Use `/agent stop Bob` to stop Bob from any tab. Unlike `agent_cancel`, both actions prevent peers from waking the stopped agent until you send it another prompt. `/new`, `/resume`, `/tree` and `/fork` do not lift this stop. Ctrl+C clears the input. Agents do not poll the model for messages. `bd` does not limit the number of model requests a team can make between user prompts. Concurrent requests and automatic replies can incur separate charges.

The team can send up to 32 messages between agents per user prompt. Each recipient counts separately, including the first message to a new agent. Closing the last teammate does not reset the count. A new user prompt resets it.

Each agent has its own journal. `/new`, `/resume`, `/tree` and `/fork` affect only the selected conversation. The resume picker excludes conversations already open in another tab. Restarting restores one journal at a time, not the team or pending work. Wait for all agents to finish before changing shared settings, using the external editor or quitting. To replace or remove a login, wait for all tabs using that provider to finish. You do not have to close them.

## Project trust

The daemon uses the saved folder decision or the configured default. With no decision and the default set to ask, it skips project resources until you grant trust with `/trust` or `/trust accept`. Use `--approve` or `--no-approve` to override trust for the run.

By default, `bd --no-daemon` asks **Trust project folder?** once for the directory where you start it. This one choice controls both [project skills](#agent-skills) and [project MCP settings](#configuration-and-trust). Skills can influence edits and commands. MCP can start programs, use environment variables and contact the network before you send a message.

**Review the folder and its skill sources before trusting it.** Ordinary folder trust also allows skills from parent folders up to the nearest Git root or, outside Git, the filesystem root. You do not need to select **Trust parent folder** to load those skills. Trust covers new and changed resources, including a different checkout at the same path. Like [Pi's project trust](https://github.com/earendil-works/pi/blob/v1.12.0/packages/coding-agent/docs/security.md#understand-project-trust), this controls what loads, [not what tools can do](#what-bd-can-access).

| Startup choice | Effect |
| --- | --- |
| **Do not trust (this session only)** (default), Esc or Ctrl+C | Skip both project resources for this run. Save nothing. |
| **Trust (this session only)** | Load both for this run. Save nothing. |
| **Trust** or **Do not trust** | Use and remember that decision for this folder and its descendants. |
| **Trust parent folder** | Trust the displayed parent, including sibling projects. Remove the current folder's exception. Keep other explicit decisions. |

Use **Next page** if the folder and warnings span several screens. A bare `.bd` directory does not cause a prompt. `bd` checks for `.bd/mcp.json` here and `.agents/skills/` here or in an ancestor, excluding personal resources. It can ask about an ancestor above the Git root even though it does not index that source.

When project resources exist, the first applicable rule wins:

1. **Command line.** Use `--no-approve` (`-na`) to skip project resources or `--approve` (`-a`) to load them for one run. Use only one, before session or prompt arguments. These flags do not save a decision. Personal skills and servers still load. `--no-mcp` disables **all** MCP servers even with `--approve`.
2. **Saved decision.** `bd` starts at the actual working directory and checks each parent up to the filesystem root. The closest decision wins, even across Git boundaries. For example, if you trust `/work` and deny `/work/demo`, `/work/demo/src` is denied and `/work/app` is trusted.
3. **User default.** Choose **/settings → Default project trust** or set `defaultProjectTrust` in `~/.bd/settings.json`. Use `"ask"` (default), `"never"` (skip) or `"always"` (load). **Always trust can start programs from unfamiliar projects without asking.** The settings menu waits for a new keypress after it displays the warning. If the warning and choices do not fit, resize the terminal or press Esc. With `"ask"`, `-p` and `--prompt` skip undecided resources.

In standalone mode, use `/trust` while idle to see the saved decision, where it came from and the current session's status. You can save a different decision even when you used a command-line override. **Restart bd for the change to take effect.** Neither `/reload` nor starting a new conversation changes an existing folder decision. To stop using an active server immediately, exit `bd`.

**Empty-folder exception:** When no protected resources, saved decision or CLI override exist at startup, the session starts trusted. If you later add resources, a successful interactive `/reload` can load them and save trust, even with the default set to `"never"`. It does not overwrite a saved decision. Automatic reloads after `/mcp` actions do not activate or save this exception. Use `bd --no-approve` to skip project resources even on an explicit reload.

### Migration from separate approvals

`bd` saves canonical directory paths and decisions in `~/.bd/project-trust.json` (mode `0600`). Until the first save, it reads the old `trust.json` and `mcp-trust.json` in `~/.bd`. **Old approvals do not grant folder trust.** Old denials apply to both resources and descendants of the folder containing `.agents/skills` or `.bd/mcp.json`. The first save includes these denials. It leaves the old files unchanged. Older versions do not see new denials.

- Replace `bd mcp trust`, `bd mcp untrust` and `/trust mcp` with `/trust`, then restart.
- Replace `--trust-project-skills` with `--approve --no-mcp` to load project skills **without any MCP servers**, including personal ones.
- If a trust file is invalid or unsafe, `bd` reports the problem instead of treating it as a missing decision. Fix the file before relying on saved trust. `bd` never uses Pi's trust files.

## Global instructions

Put personal instructions in `~/.bd/APPEND_SYSTEM.md`. When `bd` loads skills, it appends this text to the built-in instructions for the main agent and read-only teammates, before the skill catalog. This works even without skills or project trust. Project copies are ignored.

Use a regular UTF-8 file up to 64 KiB, with no links or group or other write permissions (`chmod 600 ~/.bd/APPEND_SYSTEM.md`). Missing or blank files have no effect. Keep secrets out: the instructions can reach the provider and the plaintext session journal.

## Agent Skills

`bd` reads the same directory-based `SKILL.md` files as Pi from `.agents/skills/`. No Pi installation is required. For example, start `bd` in this checkout and choose **Trust (this session only)**. After signing in:

1. Ask “How do I run the Blood workspace tests?” The model sees the names, descriptions and absolute paths of the available skills. It can use `read` to load a matching skill and its references. The first request does not include their bodies.
2. To select the skill yourself, type `/skill:`, use the arrow keys and Tab to complete a name, then enter a request such as `/skill:blood-cookbook Explain how to run the workspace tests`. Enter sends the instructions without the frontmatter, followed by your request, as one user message. During a task, Enter steers and Alt+Enter queues a follow-up. `bd` verifies and expands the skill when it accepts the command, not when it later sends the message. A space, tab or line break (including CRLF) separates the name from the request. The command line and the editor preserve trailing spaces and line breaks in skill arguments. You can omit the request. The transcript and ↑ show the original command. If the skill is no longer available, Enter reports an unknown skill. Edit the recalled name to see suggestions again.

**Sources and trust.** Inside a Git repository, `bd` looks for `.agents/skills/` in the starting directory and each parent through the nearest `.git` directory or worktree file. Outside Git, it checks each parent up to the filesystem root. [Project trust](#project-trust) determines whether it indexes these sources.

Personal skills in `~/.agents/skills/` load without a prompt unless the same directory is also a project source. Nested sources have separate access boundaries. An enclosing skill cannot traverse the project's `.agents/` directory, including case variants. An enclosing source cannot grant access to a project source that appears during confirmation, is skipped, or is replaced on disk. A skipped directory stays excluded from enclosing sources even after a rename or reload. On Linux this check also covers a checkout accessed through a bind mount. bd does not use Pi's private directories, packages or trust settings.

Within each source, `bd` searches recursively and sorts the relative paths of `SKILL.md` files, including the `/` separators. The nearest project wins, then its parents, then personal skills. On a name collision, bd keeps the first valid skill and reports both paths. Run `/reload` while idle to rescan. If the working directory moved, bd determines trust at the new path. If it cannot verify that location, it disables skills. If settings validation fails, neither the settings nor the index changes. Resuming a conversation uses the current index and does not replay old commands.

**Create a skill.** For example, save this as `~/.agents/skills/check-docs/SKILL.md`:

```markdown
---
name: check-docs
description: Check command examples when editing a README.
---

Compare each command with the CLI help. Report unsupported options.
```

The YAML description must be a nonempty string of at most 1,024 characters. The name defaults to the containing directory. Use 1–64 lowercase ASCII letters or digits, with single hyphens between groups. Names cannot contain spaces, even inside YAML quotes. Set `disable-model-invocation: true` to omit the skill from the model's catalog but keep its slash command. This does not restrict file access. Other fields do not grant tool permissions. Skills with invalid metadata, invalid UTF-8 or no instructions are skipped. The limits are 16 KiB for frontmatter, 256 KiB per skill file, 16 directory levels, 8,192 directory entries, 256 skills and 64 KiB of catalog entries.

**Access and privacy.** For an indexed skill outside the starting directory, `read` can open its file and regular files under its directory, such as `references/recipes.md`. Resolve references relative to the directory containing `SKILL.md`. External skill sources remain read-only. For skill reads, bd rejects linked files and directories except for the personal `~/.agents/skills` entry itself: it may link to a directory under your home, outside `~/.bd/`, if you own both the link and the target. A project or home directory can itself be a mount point, but bd skips skill paths that cross another mount below it, including bind mounts of individual files. If a skill changes, use `/reload`.

Discovery and expansion do not run scripts. Skills can still influence the model's tool calls, including unsandboxed Bash. The provider and plaintext conversation journal can receive catalog paths, expanded instructions, arguments and file contents. Keep secrets out of skills and their directories.

## Full-screen terminal

`bd` uses the terminal's alternate screen. It shows the project and activity at the top, with the prompt and model status at the bottom. On exit, `bd` restores the previous terminal screen.

The welcome screen shows `/login` to sign in and `/` to browse commands. With an active chat model, it shows `@` to insert a file path instead of `/login`. It also shows `/resume` when `bd` finds a previous conversation to list. Opening file or command suggestions hides these shortcuts. The permission notice stays in the center.

The Blood theme uses a red `◆ bd` label for replies. Your messages appear on the right with a red bar on each line. In a transcript at least 60 columns wide, a message uses up to 72% of the available width. In smaller windows, it can use the full width. Resizing rewraps the conversation without changing the saved text.

Replies start at the left edge. A short line follows each heading when space permits. Inline code has a shaded background. Fenced code uses the full row, including blank lines.

`bd` highlights fenced code as replies stream in, when they finish and when you reopen a conversation. In `diff` and `patch` blocks, added lines appear green and removed lines appear red. The `+` and `-` markers stay visible. Other supported languages include Blood, Python, JavaScript, TypeScript, Rust, Shell, JSON and SQL. If the language is missing or unknown, `bd` shows plain code. Previews over 64 KiB wait for the completed reply before highlighting. Highlighting does not change saved messages or tool output.

Type `/` to see commands and skills **below** the input box, above the footer. The cursor stays in the input. The highlight covers the selected command and its description.

**Opening a picker replaces the chat input, not the conversation.** The panel grows from the bottom. When space is tight, bd hides spacing, borders or model details to keep the selection visible. Use ↑/↓ to move one item and PgUp/PgDn to move by the number of visible items. The number at the right of a search panel shows your position among matches.

- In `/settings` and `/thinking`, type words from the displayed options to filter them. For example, type `debug` in `/settings` and press Enter to open **Debug mode**. Current settings stay aligned in a separate column.
- In a **Type to filter** field, use ←/→, Backspace or Delete to edit your search. The cursor stays in the field while you browse. Enter acts on the highlighted result, not the search text. Esc returns to the previous screen or clears a branch search first.

The footer shows the actions available now. At an empty idle prompt, look for `/help` and `Ctrl+D exit`. Start typing to see the clear shortcut. While a task runs, `Esc stop` replaces the exit hint. If a menu is open, Esc closes it first. Ctrl+D at an empty prompt during a task shows `Wait or stop to exit`. It does not schedule an exit. In narrow windows, shortcuts take priority over model details.

- Enter `/help` to see current chat shortcuts and which commands you can run during a task. You do not need to sign in. Use ↑/↓, PgUp/PgDn or the mouse wheel to scroll. A scrollbar shows your position when there is room. Press Esc to return to chat.
- Enter `/exit` or press Ctrl+D at an empty idle prompt to quit. If you select `/exit` from a partial match such as `/ex`, Enter only fills in the command. Press Enter again to quit. If a draft or shell output is pending, the footer tells you how to review or detach it first.
- Type `/` to browse commands and skills, even while `bd` works. The list shows up to eight matches at a time, fewer in short windows. For longer lists, `9/34` means you selected the ninth of 34 matches. Type more to filter, use ↑/↓ to move or PgUp/PgDn to change pages, and press Tab to complete. Esc hides suggestions without clearing your input.
- Commands come first. To find a skill, type its name after `/` or `/skill:`. Exact names come before prefixes, then letters in order. Tab adds a space after a skill name if needed and keeps existing arguments. It never sends the prompt.
- During a task, you can use `/help`, `/session`, `/tool`, `/agent` and `/thinking`. In `root`, you can also browse [MCP servers](#mcp-servers) with `/mcp`. Opening a menu does not pause the task. A **skill** works like a message, even while busy.
- With suggestions open, `Enter runs` runs the selected command. `Enter fills` only completes it. If you see `Run when idle`, the command stays in the input box. Press Enter again when this tab is idle. For `/reload`, `/settings`, `/trust` and `/llama`, wait for all agents to finish.
- Use `/reload` while idle to reread settings, chat keybindings, skills and [MCP servers](#mcp-servers), check [CodeMode availability](#codemode), cancel unfinished background summaries and start fresh workers. It keeps the conversation, completed summaries, session ID, input history and each tab's model, thinking level and model list, even if the startup defaults changed. It does not replay startup commands or load a new executable. Invalid settings, MCP configuration or keybindings cancel the reload. If the active login changed, use `/model` to confirm the destination before continuing.
- Use `/resume` while idle. **Current** lists conversations from this working directory, most recently modified first, up to ten per page. Type part of a title or first-prompt preview to filter locally, ignoring case. Search uses the loaded previews, not full transcripts. Press Tab to switch to **All** or back without clearing the search, even when Current is empty. All shows a project label for each conversation. Look for **Unknown project** to find older conversations without a recorded directory. Move through matches with ↑/↓ or PgUp/PgDn. Edit the search with ←/→ (Ctrl+B/F), Home/End (Ctrl+A/E), Backspace, Delete or Ctrl+W/U/K as in the prompt. Press Enter to resume a match. Esc or Ctrl+C cancels without changing the active conversation or draft. [Resuming](#settings-and-saved-conversations) never changes your working directory.
- Use `/tree` to [switch branches](#branch-a-conversation) in this conversation or `/fork` to start a separate one from a previous prompt.
- Use `/compact` at an idle prompt, even with Auto compact off. Normally it requests a background summary, which can incur charges. If the request exceeds the 8 MiB budget, it offers [local recovery](#recover-an-oversized-conversation) instead. Neither path deletes the transcript or input history.
- Use `/new` at an idle prompt to start a fresh session. It clears the conversation and input history but keeps your sign-in, model and settings. It does not undo file changes.
- At the chat prompt, press ↑ to recall messages you sent in this session and ↓ to return to newer messages or your unfinished draft. Move past the top or bottom visual line to navigate history. If you clear a recalled message and run a command that is available during a task, bd restores your draft, cursor and undo history. Restoring a draft refreshes slash suggestions even after Esc. Recalled skill commands stay exact until you edit them. Press Enter to send the edited message.
- Use the mouse wheel or Page Up and Page Down to scroll the conversation, including tool calls, while a task runs. Scroll to the end to follow new output again. Scrolling and resizing do not pause Bash commands.

## First session

1. If the [project trust prompt](#project-trust) appears, review the folder or press Esc to skip project resources for this session. Wait for the chat prompt.
2. Enter `/login`. Choose a method, then type to filter providers by name, ID or method. Each row shows whether a login is configured. Move with ↑/↓, confirm with Enter or go back with Esc.
   - **Sign in with an account** supports **OpenAI Codex** and **OpenRouter**. bd first listens on `127.0.0.1:1455` and, when IPv6 is available, `[::1]:1455`. A conflict on either address prevents automatic browser launch. If needed, press **Ctrl+X** to copy the sign-in URL or use **PgUp/PgDn** to read it. If the port is unavailable, retry later or open the URL on another trusted device. If the browser cannot return to bd, paste the **full localhost redirect URL** in the hidden field, even if the page did not load. Esc or Ctrl+C cancels the attempt. The browser prompt expires after ten minutes. See [account requirements](provider-login.md).
   - **Sign in with an API key** accepts [provider keys and manual tokens](ai.md#provider-credentials), including Copilot and Google AI Ultra tokens. `openai` takes an API key; `openai-codex` is separate. For Azure, enter the resource name, then the key. For Cloudflare, enter the API token, account ID and, for AI Gateway, gateway ID. The first field still accepts the [combined format](ai.md#provider-credentials). For a local router, see [llama.cpp](#local-models-with-llamacpp).
   - Enter secrets **only in the hidden field**, never in chat or a command argument. If a delayed paste cancels the field, start again. Submitting `/login` or `/logout`, changing sign-in screens or moving between fields discards remaining keystrokes in the same terminal read, including any unfinished bracketed paste. The same input boundary applies if bd cannot open the login screen. An unfinished paste cannot carry over when a callback arrives or the exchange finishes. In chat, bd rejects a pasted Codex or OpenRouter callback URL with a query.
3. Check the model before sending. If no model is selected, the first chat login normally sets the current and startup model from Pi 1.12.0's built-in defaults. For example, Anthropic starts on `claude-opus-5-5`; OpenAI and Codex each start on `gpt-6.2-sol`. If no default is available, the login stays saved. Use `/model` to select a chat model. A saved key or [catalog entry](ai-models.md) does not prove account access or tool support. Requests can incur charges.
4. Try “Read the project instructions and find where the login menu is defined. Explain how to change the wording.”

### Switch models

**`/login` saves a credential. `/model` changes where the next request goes.** For example:

1. Starting with no model, enter `/login anthropic` and supply the key.
2. While using Anthropic, enter `/login openai` and supply the OpenAI key. The conversation stays on Anthropic.
3. Enter `/model openai/gpt-5.4-mini`. To switch back without signing in again, enter `/model anthropic/claude-opus-5-5`.

Type `/login ` with a space to see one suggestion per provider. Filter by ID, name or method. Use ↑/↓ to select and Tab to fill the ID. Enter on a partial match fills the ID without running it. Enter on an exact ID or name opens the only method directly or offers both methods for `openrouter`. To open the list with a partial search, press Esc to close suggestions, then Enter. Provider and model searches ignore case.

Switching models does not send a request or clear the conversation. **The next request can share earlier messages, tool results and images with the new provider.** Use `/new` first if you don't want to share that history. If the conversation contains images, choose a model with image input or start a new conversation.

Use `/model`, **Ctrl+L** or **/settings → Model** to browse chat models from configured providers, even after signing out of the current one. The picker replaces the chat input. Type words from the provider, model ID or display name in its search field. Use ←/→, Backspace and Delete to edit, or Ctrl+U to clear. Use ↑/↓ to browse and PgUp/PgDn to move a page.

**→** and the model details follow the highlighted row. **✓** marks the model in use. **default** marks the startup model. Browsing does not change either one. The status line below the picker shows the active conversation. To select or save a model, use at least 12 columns and three rows, or 16 columns with two rows. If two shortened model IDs look identical, filter further or widen the terminal before selecting. Esc or Ctrl+C cancels and restores your draft and cursor. The picker excludes [catalog image and classifier models](ai.md#choose-a-model). [Codex Imagegen](#codex-imagegen) is a separate agent tool. You can save a TypeSafe key, but TypeSafe has no chat models.

- **Enter** or a direct `/model` command changes only the current conversation. **Ctrl+S** in the picker also saves the startup model, not the thinking level. Esc cancels.
- Use a full `provider/model` ID or a unique model ID. Full IDs take priority. An exact spelling wins over case-insensitive matches. Keep any slashes inside the ID, as in `/model openrouter/openai/gpt-oss-120b`. In `/model @cf/openai/gpt-oss-120b`, `@cf` is part of the ID, not a file search. An ambiguous or missing match opens the picker with your query. If a known full ID is unavailable, bd does not automatically select another provider with that ID as a model name.
- `/logout` lists saved logins. Enter removes only the selected **local** record. It does not revoke remote access or delete conversations. Logging out, replacing a key or changing accounts disconnects tabs using the old login. Sign in again if necessary. Then reselect a model with `/model` in each affected tab before sending. Other providers stay connected.

### Thinking and model shortcuts

Use `/thinking` to see the active model's reasoning levels, or set one directly with `/thinking high`. The possible levels are `off`, `minimal`, `low`, `medium`, `high`, `xhigh` and `max`. An unsupported argument leaves the level unchanged. [Not all adapters offer every level](ai-models.md#reasoning-levels). Unspecified thinking is not the same as `off`.

- Use **Shift+Tab**, `/thinking <level>` or **Enter** in the `/thinking` picker to change the level in this tab, even while a task runs. **Ctrl+S** in the picker also saves the global default.
- The new level applies to the next model request, including one after a tool call in the same task. The current request and any retries keep their original level.
- In **/settings → Default thinking per model**, choose a full model ID and press Enter on a level to save an override. **Use global default** removes it. Editing the active model's override also updates this tab.
- On the next model switch, bd tries the per-model default, global default, current level, then Pi's `medium`, in that order. If necessary, it uses the next supported level at or above the target, or the highest available. With no adjustable level it leaves thinking unspecified.

Use `/scoped-models` to limit the picker, direct `/model` matches and keyboard cycling in this tab. To make a short list, press **Ctrl+X** before filtering, then search and press **Enter** to toggle each model. **Ctrl+P** toggles the highlighted provider's whole group. **Ctrl+A** selects all matches; **Ctrl+X** clears them. **Alt+↑/↓** moves a selected model in the cycle.

Changes apply immediately. **Esc** closes the list without undoing changes or saving preferences. **Ctrl+S** saves the list for future starts. Selecting all, clearing all or having no available selections restores access to all available chat models. Unavailable selections are skipped until they return.

### Local models with llama.cpp

1. Start a trusted llama.cpp router separately. Enter `/login llama.cpp`. In the hidden field, press Enter for `http://127.0.0.1:9931` without a key, or enter a loopback URL. At the next prompt, enter the optional **router** key or press Enter to skip it. You can still paste the URL and key separated by a space into the first field. Only `127.0.0.1`, `localhost` and `[::1]` are accepted. bd checks the router before saving and does not send cloud credentials to it.
2. Enter `/llama` to refresh the list. Select an unloaded model to load it or a loaded or sleeping model to unload it. Review the full ID on the confirmation page. If the details do not fit, resize the terminal before you confirm. **Retry** refreshes status without repeating the action.
3. Use `/model` to select a local chat model. Loaded and sleeping models are available. With autoload enabled on the router, unloaded models can also appear. After restarting bd, run `/llama` to refresh the list and image capabilities. Before refresh, a saved local model can still accept text by ID, but image input is unavailable.

**Downloads use the network.** In `/llama`, choose **Download model…** and search by model name. The search and repository lookup go to Hugging Face, not just the router. Select a repository and a GGUF quantization (the model's numeric precision). Check the size, available disk space and license before confirming the router download. For gated models, obtain access and configure `HF_TOKEN` on the router, not in chat.

Use **Refresh status** to check progress in bytes when available. Select a loading or downloading entry and confirm cancellation to stop it. Before loading, unloading or cancelling, bd checks that the same action still applies to that ID. If it changed, bd refreshes the list without acting. The router does not make the check and action atomic. Esc backs out of menus. Ctrl+C interrupts a pending bd request. Neither cancels a download that the router has already started. bd does not delete model files. Offline tests use simulated services, not real downloads.

### Session usage

Enter `/session` to see the session ID and usage by provider and model on the active branch. It counts completed replies and model summaries, not failed attempts or individual tool calls. It works with debug logging off. A fork includes usage from the copied history.

Enter `/tool` to see how many times the model called each tool on the active branch and which tools it can call directly now. All bars use the same scale. If the terminal is too narrow for bars, the counts remain visible. Available tools are grouped by source, with MCP names listed under their server. Calls inside a CodeMode script count as one `codemode` call.

During a request, `/tool` shows the tools offered when the request started, including during retries and tool calls. A new Codex login or tools found by `tool_search` can change the list on the next request. If another process is updating `~/.bd` and bd cannot check image access, retry `/tool` after the update. This does not interrupt other agents.

bd uses the last reported model when recognized, the requested model only if the response omits it, and `unknown` for invalid or unrecognized IDs. Cache counts are part of input, not extra tokens. A reported zero counts as a report. A cache count marked `partial` is missing data from at least one request. If a response omits the input or output count, bd does not assume zero. Missing or partial data, including older journal entries, can leave counts or costs unknown. A total cost requires an estimate for every included request. [USD estimates](ai.md#usage-and-cost-estimates) use snapshot prices, not your plan, credits or invoice.

### Keyboard shortcuts

| Key | Behavior |
| --- | --- |
| Alt+1–9 | Switch agent tabs, in creation order. |
| Ctrl+L | Open the model picker while idle. |
| Ctrl+P | Cycle to the next model. In `/scoped-models`, toggle the highlighted provider. |
| Shift+Ctrl+P or Alt+P | Cycle to the previous model. Use Alt+P on WSL or when the terminal sends Ctrl+P for both directions. |
| Shift+Tab | Cycle through supported thinking levels. If you scroll up during a reply, the footer shows the new level without moving your place. |
| F8 | Start [voice dictation](#voice-dictation) at an idle prompt. Press the same shortcut to stop, Enter to stop and upload, or Esc to cancel. |
| Ctrl+S | Save the highlighted model or thinking level as a default, or save the scoped list in `/scoped-models`. |
| Enter | Send text or a skill. While busy, steer the current task after all tool calls in the current response finish. Use Esc to stop work instead. |
| Shift+Enter or Ctrl+J | Insert a line break. Soft wraps are for display only. |
| Alt+Enter or Ctrl+Q | Queue a follow-up while busy. Follow-ups start in order after the preceding task finishes. |
| Alt+↑ or Alt+Q | Retrieve your pending messages as separate drafts without stopping the current task. |
| ← / → or Ctrl+B / Ctrl+F | Move by one displayed character, including combined characters and emoji. |
| ↑ / ↓ | Move one visual line, browse sent messages at the edges, or select a suggestion. |
| Ctrl+← / Ctrl+→ or Alt+B / Alt+F | Move by word. Punctuation, wide characters and folded pastes count as separate units. |
| Home / End or Ctrl+A / Ctrl+E | Move to the start or end of the logical line, or the first or last picker item. When scrolled back, End returns to live output first. |
| Ctrl+W, Ctrl+U, Ctrl+K | Delete the previous word, back to the line start, or forward to the line end. **Ctrl+U no longer clears the entire draft.** |
| Ctrl+- or Alt+Z | Undo an edit, including completion, paste and clear. The current draft keeps up to 100 edits and 2 MiB of deleted text and paste metadata. A larger deletion resets undo. |
| Ctrl+G | Edit the full draft in an external editor while idle. |
| PgUp / PgDn or mouse wheel | Navigate the open picker or suggestions; otherwise scroll the conversation. |
| Ctrl+C | Clear the current chat input without stopping or exiting. After clearing a recalled message, ↓ still returns to your unfinished draft. In sign-in or a picker, cancel. Cancelling a sign-in or a llama.cpp request does not stop the conversation or discard queued teammate messages. |
| Esc | Close suggestions or a picker first. In chat, stop the current task and retrieve pending inputs. Completed actions are not undone. |
| Ctrl+O | Expand or collapse all tool results, received agent messages and `/agent` command lists in the selected tab. New entries follow this setting. |
| Ctrl+D | Delete the character under the cursor. Exit only at an empty, idle chat prompt with no pending drafts or shell output. Terminal disconnection still interrupts work. |

**Moving from earlier versions:** use Esc instead of Ctrl+C to stop work and Ctrl+D or `/exit` to quit. Enter must send CR or a distinct Enter sequence. A CRLF pair submits once. A terminal that sends only LF for Enter cannot distinguish it from Ctrl+J; configure it to send CR or bind `submit` to a spare key. Shift+Enter also requires a distinct terminal sequence. On WSL the hints prefer Ctrl+Q, Alt+Q and Alt+Z. Ctrl+Q only acts as Alt+Enter in chat. If a shortcut does not reach bd, check the host terminal's keybindings.

### Pending messages and drafts

The **Steering** and **Follow-up** preview shows pending messages, not model input or skill bodies. A label such as **Steering · Bob** identifies the sender. You cannot retrieve agent messages as drafts. On small screens, look for the counts. After dispatch, the message appears once in the conversation. All pending corrections go before follow-ups.

**Steering does not stop a command or prevent a pending write.** For example, if a response requests Bash and then Write, pressing Enter during Bash still lets Write run. The next model request includes both results and the first correction. To stop work, close any menu or suggestions and press **Esc**. This does not undo completed actions.

Press Alt+↑ to withdraw your pending messages. Enter edits the selected draft, Delete discards it and Esc returns to chat. While editing, Esc saves your changes back to the list. You can complete local commands but cannot run them or Bash from a retrieved draft. Return to chat first. Enter resubmits and restores the original editor and cursor. While busy, a retrieved follow-up remains a follow-up. A skill is checked again on resubmission. Reopen the list with Alt+↑. Stopping a task retrieves your pending messages and marks pending agent messages as **not delivered**.

Retrieved drafts stay in memory across `/reload`, not across `/new`, a session change, or exit. The journal retains the original submissions and records the withdrawal. It does not save subsequent edits until you send them. **Use this version or later to resume a conversation that dispatched a queued skill.** Older versions cannot match its original command to the expanded message.

### Files, paste and external editing

- Type `@` at the start of a word for fuzzy project search. For one directory at a time, type a path such as `./` or `src/`, or press Tab on a plain prefix. Absolute paths, `~/` and `../` work only when the directory resolves inside the project. The search uses project and nested `.gitignore` files (up to 64 KiB total).
- Use ↑/↓ to select a match. Tab or Enter opens a directory or inserts the file path without the `@`, quoting spaces. This does not send the message or read the selected file. While the search is pending or the matches cannot fit, Enter and Tab do not submit the draft. Arrow and page navigation stay with the search instead of moving through chat history. Esc cancels. The search stays on the project mount and skips links, protected bd data, `.git`, `.bd` and names with control characters, double quotes or backslashes. A search checks up to 4,096 entries, 16 directory levels and 1,024 path bytes, with a two-second budget between filesystem operations. Narrow the search with a directory prefix if a path is missing.
- Bracketed paste inserts text, not keystrokes. After line-ending normalization, pastes of more than 10 lines or 1,000 Unicode characters appear as one marker. Delete it as one unit. Sending, retrieving or opening the draft uses the actual text.
- Finish pasting before you press Ctrl+G. If a paste is still arriving, bd keeps it in the draft instead of opening the editor. Ctrl+G starts the first nonblank `VISUAL` or `EDITOR`, such as `nano -w`. bd splits arguments on spaces and tabs without a shell, quoting or expansion. The last argument is a private temporary file (mode `0600`). Use a trusted editor that saves in place. A zero exit status accepts UTF-8 text, including an empty file, up to 1 MiB or the original draft size if larger. Replacement files, invalid content and nonzero exits leave the draft unchanged. The editor can keep its own backups. Review the draft before sending it.

### Chat keybindings

Optional: save a JSON object in `~/.bd/keybindings.json` (mode `0600`, no symlinks). For example:

```json
{"codex_voice":"Ctrl+R","take_queue":"Alt+T","undo":"Alt+Z"}
```

Use these case-sensitive action names: `submit`, `newline`, `follow_up`, `take_queue`, `complete`, `toggle_tools`, `external`, `undo`, `word_left`, `word_right`, `delete_word`, `kill_start`, `kill_end`, `clear`, `select_model`, `cycle_model`, `cycle_model_back`, `cycle_thinking`, `codex_voice`. Use their default keys from the table (write arrows as `Up`, `Left` or `Right`), `Tab` for completion, Alt+A through Alt+Z or Ctrl+L/N/P/R/T/X/Y. For [dictation](#voice-dictation), use F8 or a spare shortcut, not Ctrl+X or another action's default. Equivalent encodings move together, for example Ctrl+Q and Alt+Enter. An existing custom binding takes priority over a new model shortcut on that key. To swap keys, set both actions in the same file. Esc, Ctrl+D and picker Ctrl+S stay fixed. Chat bindings do not change menus or sign-in.

Run `/reload` to apply the whole file. A conflict, invalid key or unknown action cancels the reload and keeps the previous settings. To recover from a startup error, fix the file or move it aside and restart bd.

### Run Bash from chat

**This is not a sandbox.** At an idle chat prompt, type `!printf hello` or `!!printf hello` and press Enter. Review the complete quoted command and the sharing mode. Cancel is selected by default. Select **Run** and press Enter to execute. If the command does not fit, enlarge the window or shorten it. To send text starting with `!`, type `\!` instead. For literal backslashes before that `!`, type one extra backslash: `\\!` sends `\!`. A prompt passed with `-p` does not start Bash or remove an escape.

- `!` attaches the command, status and bounded output as user-provided data to your next message, **not** a separate request. Esc detaches it before you send. Once sent, the data is part of model history and the plaintext journal, and may be summarized. Recalling the prompt does not attach the output again, even after `/resume`.
- `!!` displays the result only in this terminal. bd excludes it from input history, model requests, summaries, the journal and debug logs.

If space permits, the header shows the current Git branch. bd checks it again when a Bash command finishes or stops.

Both modes start in the original project directory, with your permissions, no standard input, a 600-second timeout and a 2,000-line / 50 KiB output limit. Esc stops the process group. The command can still modify files outside the project or leave external logs. These confirmations do not change the Auto or YOLO policy for **model** tool calls.

### Math and diagrams

`bd` draws LaTeX math and Mermaid diagrams with Unicode characters in the terminal. You do not need Pi, Node.js, a browser or a TeX installation. Rendering changes only the display of submitted prompts and assistant replies. The editor, input history, saved messages and model requests keep the original text. Tool output stays literal.

- **LaTeX** is on by default. Use `$x^2$` or `\(x^2\)` for inline math, including in lists and tables. For display math, put `$$…$$` or `\[…\]` on its own line or across lines. Display math can stack fractions and operator limits, stretch paired delimiters around tall expressions, and align matrices, cases and equations. `bd` keeps unmatched `\(` and `\[` visible and continues formatting later text and formulas. Use backticks to show literal delimiters. This is a math renderer, not a full TeX engine.
- **Mermaid** accepts a fenced code block with the language `mermaid`. Supported families are `flowchart` (also `graph`), `stateDiagram` (also `stateDiagram-v2`), `classDiagram`, `erDiagram`, `sequenceDiagram`, `pie`, `mindmap`, `timeline`, `gitGraph` and `gantt`. Use `classDef` for node colors and bold text. On recognized terminals, `click` and `link` can make node labels in replies into HTTP or HTTPS links. `bd` does not run callbacks or fetch the links.

For example, paste this prompt into `bd`:

````markdown
Explain why $x^2$ appears in this formula:

$$
f(x) = \frac{x^2}{2}
$$

```mermaid
flowchart LR
  A[Input] --> B[Square] --> C[Divide by two]
```
````

Inside a table, use `$\|v\|$` for `‖v‖`. Outside math, `\|` inserts a literal pipe in the cell. A price such as `$5` can appear next to a cell with `$x^2$`.

`bd` adds spaces between adjacent inline fractions and between equation pairs in aligned rows. It shows `$\frac{2}{3}^2$` as `(2/3)²` and `$\frac{2}{3^2}$` as `2/3²`.

If an inline formula fits on the next line, `bd` moves it there instead of splitting it. For wide display formulas, `bd` first tries to break before a relation such as `=` or `≤`, then before `+` or `-`. It keeps fractions and grouped expressions together. If a formula or diagram still does not fit, `bd` shows the source. Widen the terminal to restore the layout.

Unsupported syntax can also show as source. For a partially parsed flowchart or state diagram, the completed reply shows the source and a warning. Dense graphs can have overlapping paths. Class and entity diagrams use top-down layouts. Gantt supports day durations relative to one start date or a preceding task.

In `/settings`, select **LaTeX** → **On** or **Off**, or **Mermaid** → **Streaming** (default), **Final** or **Off**. Streaming previews diagrams as the reply arrives. Final waits for a completed reply. Off shows the source. Previews longer than 64 KiB use literal text until completion. A setting applies to new messages and to conversations you reopen with `/resume`.

### Activity and results

`bd` formats assistant Markdown while the reply arrives and when you use `/resume`. It supports nested emphasis, strikethrough, inline code, task lists, quotes, headings and links. Unfinished markers stay visible. An open code fence can already have syntax colors. Only safe HTTP and HTTPS links can be active in assistant text on supported terminals. Relative paths remain text. Prompts and tool output do not become assistant Markdown.

A table appears when its header and separator agree. Cells wrap independently. If the columns cannot fit, `bd` shows the source until you widen the window. When you scroll back, `bd` keeps your place as the reply grows, finishes or changes width. Press **End** to follow live output. You can continue typing throughout the reply.

`bd` updates changed rows together and restores the cursor after each update. It repaints the whole screen on resize and after returning from an external editor. Before a retry, `bd` clears the failed preview. If you stop a reply or the last attempt fails, any partial text stays on screen marked **Interrupted response**. Partial text is never saved or sent back to the model. Tools run only after the entire response passes validation.

In terminals that support the [Program Status Protocol](https://www.superlogical.com/rex/docs/build/program-status), such as Rex, you can check `bd` from another tab. `bd` automatically sends OSC 7501 when its status changes. It stays `working` while any agent is running, including retries, tools, steering and queued follow-ups. When the team is idle, the selected tab determines the status. MCP sign-in reports `working` during server requests. Waiting for sign-in input, including an MCP redirect URL, is `blocked` with `kind=auth`. Completion reports `done`, failure that stops the task reports `error`, and cancellation returns to `idle`. A manual `/compact` reports its own result unless you start other work. Background auto compaction does not replace the task status. Reports contain only `app=bd`, the state and, when blocked, the kind. They never include prompts, commands or credentials. Terminals without support should ignore them.

The progress row above the input (the header in compact windows or when scrolling) counts whole seconds from the start of the current turn, including model requests, tools, waits and steering. When several tools run together, a separate line shows the tool count and the shortcut for details if space permits. A queued follow-up starts a new clock. Completion, cancellation and errors clear it. A moving pulse indicates activity, not a completion percentage. It shrinks to a spinner when space is limited. Set `BD_REDUCED_MOTION=1` to use a static marker without hiding elapsed time. On narrow screens the phase takes priority over the timer.

`BD_DENSITY=compact` keeps the single-line input style and hides the context meter. `BD_DENSITY=detailed` starts with tool results, incoming agent messages and the `/agent` command list expanded. By default, bd uses a framed input when there is room. `BD_THEME=mint` switches the header and frame accent to mint. `BD_FILE_LINKS=1` enables OSC 8 file links for successful native file operations with visible relative paths in supported terminals. These link to the machine running bd, so leave this off for remote sessions.

Edit summaries count removed and added lines in the replacement fragments, not the project's Git diff. Expanding an edit shows up to 12 changed lines, clipped to 160 columns each. The completion count covers distinct successful native Edit and Write paths, not changes made through Bash.

`BD_THEME=auto` (default) uses the background index in `COLORFGBG` at startup, falling back to dark if unavailable. If your terminal does not advertise its background, start with `BD_THEME=light bd` or `BD_THEME=dark bd`. The dark theme uses the Blood website’s red accents on a near-black background inside `bd`. This does not change your terminal settings. Run `uv run --no-project scripts/bd-contrast.py` to check text contrast on both reference themes.

`◆ Agent` and the agent name mark a new reply. Restored replies show `◆ Agent` without a name because the journal does not store the original author. A red line runs down the left of each tool call and its output, including wrapped lines. When there is room, a heading such as `✓ Tool · Bash` appears above the command. `…` marks a running operation. `!` marks a failure or warning.

The collapsed view shows command names for completed Bash calls, for example `git status ; gh pr view 37`. If `bd` cannot summarize a command, it shows `…`. Each completed call has its own block, even when several calls read the same file or you resume a conversation. One blank line separates adjacent tool blocks, whether expanded or collapsed. Small terminals keep this line. Clicking it does nothing.

Click the heading, command or output of a completed call to expand or collapse only that block. You can keep several results open for comparison. Clicking a running preview does nothing. If the screen redraws before bd receives a complete click, click again on the new screen. If a long result takes you away from the latest output, scroll to the bottom or press **End** to follow new output again.

Press **Ctrl+O** to expand or collapse all details in the selected tab, including incoming agent messages and `/agent` command lists. If the footer shows **Ctrl+O expand**, opening one result with the mouse leaves that action unchanged. Pressing **Ctrl+O** then opens everything and sets new results to open by default. Individual choices are not saved in the conversation.

Expanded blocks show the original commands and text results with terminal controls made visible. Expanding a block does not rerun the tool, reopen a file or change the draft or model history.

- Read and Write use syntax colors for recognized file types. The Write preview shows at most 12 lines or 50 KiB of the submitted content. Edit shows removed and added fragments with `-` and `+` markers.
- Bash separates the command, exit status and output. CodeMode distinguishes output, console messages, errors and image positions. MCP shows the server and tool, text and structured results. If the recorded result has no usable metadata, `bd` keeps the text view. It omits MCP media data and truncated results that could contain binary data.
- On a directly connected Kitty or Ghostty terminal, a validated static PNG can appear below its label in an expanded block. The preview takes at most 36 columns and 6 rows. Small windows, other formats, unknown terminals and terminal multiplexers keep the label. Only image data already in the result is used. `bd` does not fetch Markdown images.

Slash commands are not sent as chat prompts. Skills send messages, `/compact` can request a model summary, and account sign-in and `/llama` can make network requests. If another `bd` is updating `~/.bd/`, retry after it finishes. If the `~/.bd/` directory is moved or replaced, `bd` stops. Restart it before continuing.

## Model request retries

If a foreground model request fails, `bd` shows the cause and, when applicable, the next retry number and delay. It retries up to three times, after **2, 4 and 8 seconds**. Close suggestions or menus and press **Esc** to stop, including during the wait.

- `bd` retries connection failures, timeouts, unexpected stream endings, invalid streamed replies and HTTP 408, 429, 500, 502, 503, 504, 520 or 524.
- Each retry sends the same model input, including completed tool results. It can incur additional charges. It does not rerun tools, consume queued prompts, retry a failed sign-in or retry a failed token refresh.
- Refusals, explicit incomplete replies, invalid local history and size limits stop the request immediately. A refusal or explicit incomplete reply still stops retries if the connection subsequently drops. A tool failure goes back to the model so it can try a correction.

If the request ultimately fails or you cancel it, `bd` shows which queued prompts did not run. A **Reply validation failed** message means `bd` rejected the reply, not that earlier tools failed. Completed tool actions are not rolled back. Check the existing results before you repeat a command.

## What bd can access

**Writer agents can read and change files outside the project without asking.** This applies to both `bd` and `bd --no-daemon`. The model provider and the plaintext session journal can receive file contents. Neither project trust nor the Bash approval mode limits file access.

- Direct `read`, `write` and `edit` calls accept absolute paths such as `/tmp/plans/plan.md`, paths relative to the session directory such as `../notes.md`, and paths under the session user's home such as `~/notes.md`. If `HOME` is a symbolic link, `~/` uses the actual home directory before `..` is applied. No shell expansion is needed. On reconnect, the session directory still applies.
- bd resolves `.` and `..` in the supplied path before following symbolic links. Writing or editing through a link changes the target, not the link. File tools reject dangling links, cycles, files with multiple hard links, non-regular files and the private `~/.bd` directory. A different project's `.bd` directory is not your private directory.
- Read-only agents can read project files and [indexed skill references](#agent-skills). External skill sources still require an indexed read. [CodeMode](#codemode) file calls and the public file-tool API keep their existing project limits. The wider paths do not apply to `@` completion or Imagegen.

**Bash calls from the model do not ask for your confirmation. They run without a sandbox in both modes.** The [chat shortcuts `!` and `!!`](#run-bash-from-chat) require confirmation. A command can read credentials, access the network, or change files outside the starting directory with your permissions. [Codex Imagegen](#codex-imagegen) always requires your confirmation.

Files and command output can contain instructions that mislead the model, even if you decline [project trust](#project-trust). For untrusted work, run the entire `bd` process in an isolated container or virtual machine. Expose only the files, credentials and network services the task requires. Review changes before using them elsewhere.

At startup, `bd` shows the active mode. While idle, use **/settings → Approval** to select one:

1. **YOLO (default)** runs each valid Bash call immediately. This also applies when upgrading from a version that prompted for each command.
2. **Auto** lets the same model decide whether to run each command as it proposes it. The model provides a reason, a risk estimate, and a yes/no decision. A skipped call returns `Skipped by model: <reason>` and the task continues. The risk estimate does not block a command. There is no separate review request. **Auto is not a security boundary.**

A saved change applies to the next request without clearing the conversation. Esc cancels the selection. An invalid call returns an error without running the command. Model requests include conversation history and tool results. The agent does not install or restart itself. Review the diff before rebuilding.

bd runs up to four consecutive calls from one model response concurrently: reads together, writes and edits to different paths together, or Bash commands together. It waits between groups and returns results in call order. Within one response, changes to the same file run in order, including through bind mounts. Different agents can write concurrently. bd runs changes to paths outside the project, through links, or with `~/` or `..` separately. For new project paths, bd compares the first differing names below the same directory. It serializes changes when the names could share a case-insensitive 8.3 short name or when punctuation or Unicode makes that comparison uncertain. If you stop a group, bd keeps completed results in call order and marks unfinished calls as interrupted. **Bash commands can affect the same files.** bd does not infer shell dependencies. Use separate rounds for dependent commands or run them in one [CodeMode](#codemode) program. Each command has its own approval decision. If a write, edit or Bash command fails, bd skips undispatched actions in that response except reads. Already dispatched calls may still change files. Stopping does not roll those changes back.

- `read` streams UTF-8 files, including files larger than 8 MiB. `offset` is the first line (1-based) and `limit` is the maximum number of lines. Both accept positive integers or `null` (default: start of file, through EOF). Ranged reads report the actual range and total line count. If a successful result would start with `Error:`, bd adds `File contents:` before sending it to the model. The plain-text tool APIs apply the same label. `Approval.run` returns the typed result without this label. Each page holds up to 2,000 lines or 50 KiB, whichever comes first. A truncated page gives the next `offset`. If a single line cannot fit, bd shows both ends and points to the next line if requested.
- If the active model accepts only text, an image read returns a tool error instead of attaching the image. If earlier messages contain images, use `/model` to select a model that accepts them. Image reads ignore line ranges. bd accepts PNG, JPEG, WebP and static GIF files up to 8 MiB and 16 million pixels. Images that fit within 2,000 × 2,000 pixels and 4.5 MiB after base64 encoding keep their original bytes. bd resizes or recompresses larger images without upscaling or changing the source file. It reports an error if the image cannot be converted safely.
- `write` creates or replaces a file, including missing parent directories. `edit` takes a nonempty `edits` array of `old_text`/`new_text` pairs for one UTF-8 file up to 8 MiB. Each nonempty `old_text` must match exactly once in the original file, without overlapping other matches. bd validates all edits and checks for file changes before publishing one replacement. Avoid editing the file from another process: the check and replacement are not one atomic operation.
- `bash` starts in the project directory. It has no interactive input and a 10-minute timeout. Results over 2,000 lines or 50 KiB show the beginning and end. Large output alone does not stop the command.

## Codex images and dictation

**Live use and public release are pending [OpenAI authorization](provider-login.md#codex-media-authorization).** Service access, hardware, charges and quota are unverified. `/session` does not estimate these operations. bd never automatically resends media. Stop on an access denial or uncertain result. Cancelling after upload cannot retract data or guarantee a quota refund.

Both features use bd's `/login openai-codex`, even with a different chat provider. Neither changes your chat model or falls back to an `openai` API key. Wait for an image-enabled turn to finish or cancel it before signing out of Codex or replacing its login in another tab. You can change either setting before sign-in. Saving applies it immediately and keeps it across `/reload` and restart. It does not sign you in, start recording or send a request.

### Codex Imagegen

1. Select **/settings → Codex Imagegen → On**. The default is **Off**, even after sign-in. Without a Codex login, **On** only saves the [preference](#settings-and-saved-conversations). Once signed in, [writers](#work-with-multiple-agents) get `codex_imagegen` on their next model request. It is not available to read-only agents, CodeMode or MCP. There is no `/imagegen` command.
2. Ask a model that supports tools, for example: “Generate a blue paper kite on a transparent background. Save it as `kite.png`.” To edit it, ask: “Use `kite.png` as the only reference. Make the kite gold and save it as `gold-kite.png`.”
3. For **each** call, check the destination, quota warning, prompt, upload list, transparency and output path. **Cancel** is selected by default. Press **Esc** to decline without uploading. Use **Next page** if shown. To approve on the last page, press **↓** to select **Send to OpenAI**, then **Enter**. The model cannot confirm for you, even in YOLO.

The tool requires four arguments:

| Argument | Rule |
| --- | --- |
| `prompt` | A nonblank string of 1–32,000 characters. |
| `path` | A string naming a new file in an existing project directory. The tool never overwrites a file. |
| `referenced_image_paths` | An array of project path strings. Use `[]` to generate or 1–5 paths in order to edit. No automatic attachments from chat. |
| `transparent_background` | A boolean. `true` requests transparency; check the saved image for transparent pixels. |

Use project-relative paths on the same mount, such as `art/kite.png` with `art/` already present. The output filesystem must support hard links for atomic publication without overwrite. Do not include `./`, `..` components, double quotes or backslashes. Links, `.git`, `.bd` and protected bd files are off limits.

Use static PNG, JPEG or WebP, at most 16 million pixels per image. The references together and the single output each have a 32 MiB limit. bd checks file contents, not just extensions. It does not resize images or switch to generation if a reference fails. Select **Off** to remove the tool from subsequent requests.

**Confirmation controls the image upload, not chat history.** Your request goes to the chat provider. Tool arguments, including the prompt and paths, remain in the [plaintext journal](#settings-and-saved-conversations) even if you decline. After confirmation, bd rechecks the setting, account and files before sending the prompt and original reference bytes to OpenAI. Check for sensitive image metadata first. The tool returns text such as the path, format and dimensions, not image bytes. A separate [`read`](#what-bd-can-access) can still share an image with a vision model and save it in the journal.

### Voice dictation

Dictation works with Imagegen **Off**. Only dictation needs microphone permission and FFmpeg. Install a trusted executable outside the project. bd searches only absolute directories on `PATH`.

| Platform | Recorder and input |
| --- | --- |
| Native Linux | `ffmpeg` with the default PulseAudio input, including PipeWire's PulseAudio service. Change the default in your system settings. |
| macOS | `ffmpeg` with AVFoundation. Choose a microphone if several are available. |
| WSL2 | Windows `ffmpeg.exe` with DirectShow. Choose a microphone if several are available. The number distinguishes devices with the same name. |

1. Place the cursor in an idle chat draft and close any suggestions. Press **F8** or your current shortcut. Wait for **Recording** before speaking. Dictation is not a model tool or a background listener.
2. Press **Enter** to stop and send the recording to OpenAI for transcription. You can also press the same shortcut again. If the terminal reported the first key release, this stops and sends the recording. Otherwise bd stops recording and waits for **Enter** before uploading, so a held shortcut cannot send audio. If you selected a microphone and bd cannot distinguish a new **Enter** press from a held key, follow the **Space** prompt to confirm the upload. Repeated **Enter** presses at this prompt do not send audio. This does **not** submit the draft. bd keeps audio in memory and sends only the WAV file, not the draft, chat, working directory or device name. Stop before the 120-second limit or bd discards the whole recording without uploading it.
3. Review the text inserted at the original cursor. You can undo it as one edit. If you used **Enter** during dictation and the terminal does not report when you release it, bd ignores repeated presses. Move the cursor or edit the draft before pressing **Enter** to submit it. If the draft now starts with `/`, `!` or `@`, bd treats it as text, not a command or address. Dictation does not run commands, queue a message, contact the chat model or save unsent text in the journal.

Press **Esc** or **Ctrl+C** during recording or transcription to cancel. Switching tabs also cancels dictation. With an empty draft, **Ctrl+D** cancels dictation and requests exit. Cancelling before upload sends no audio. Cancellation or failure leaves the draft unchanged.

To change the key, choose **/settings → Codex Voice Shortcut → Set new shortcut**. Press an unused shortcut such as **Ctrl+R**, check the displayed key, then press **Enter** to save or **Esc** to cancel. bd rejects plain text and reserved, unsupported or conflicting keys. It saves `codex_voice` only in [`~/.bd/keybindings.json`](#chat-keybindings). Choose **Restore F8** in the same menu to remove this override. Check `/help` for the active shortcut.

## MCP servers

Use the Model Context Protocol (MCP) to give [writers](#work-with-multiple-agents) tools from other programs or HTTP services. Manage the servers from `root`. No servers are configured by default. Start `bd --no-mcp` to skip all MCP settings and connections, including on `/reload`. This does not disable the built-in tools.

**Only add servers you trust.** A local server runs with your permissions, not in the CodeMode sandbox. A remote server receives the requests sent to it. Enabled servers can start before the first prompt, even if all tools are hidden. MCP actions do not ask for confirmation. The Bash approval setting is not an MCP policy.

### Add and check a server

For a server you already installed, replace the example path or URL:

```sh
bd mcp add docs --exposure deferred -- /absolute/path/to/docs-server --stdio
bd mcp add wiki --exposure direct --header 'Authorization=Bearer ${WIKI_TOKEN}' --url https://example.org/mcp
bd mcp list --json
```

Use `--env KEY=VALUE` for a local server and `--header KEY=VALUE` for HTTP. Repeat the option for more values. Quote references to keep secrets out of shell history. Set the variables in the environment **before** starting `bd`. Use `bd mcp --help` for the syntax.

- `add` and `bd mcp remove docs` edit only `~/.bd/mcp.json`. They do not start a server. Remove an existing entry before adding it again.
- `bd mcp list` starts enabled servers and lists tools without calling them. It waits up to 10 seconds per server, 60 seconds in total, including graceful shutdown. The configured idle timeout applies separately to each request. An invalid entry or a failed connection returns status 1. `--json` reports `servers` (name, source, enabled, exposure, status, `tools`, `unsupported` and problem) and `warning`. `tools` counts non-hidden tools. `unsupported` counts how many of them `bd` cannot register. When this count is positive, `rejected` lists one `name` and `reason` per skipped tool. [Check skipped tools](#check-skipped-tools) before changing the exposure.
- In `root`, use `/mcp` to see connection status, registered tools and the number of unsupported tools. The menu is read-only while any agent is working, including during manual or automatic compaction. Select a server, then **Registered tools**, to see each tool's exposure. Press **Esc** to go back. In a narrow terminal, a long name shows the server's list number and the end of its name. Widen the terminal to see the full name.
- When all agents are idle, the server menu also lets you change the default exposure, enable or disable the server, reconnect, or manage HTTP sign-in. You do not need to reopen `/mcp`. Changes reload the configuration. Use `/reload` after external edits. An invalid reload keeps the previous settings, but changed files block calls under the old configuration.

### Configuration and trust

Keep `~/.bd` at mode `0700` and personal files at `0600`. For example, in `~/.bd/mcp.json`:

```json
{
  "mcpServers": {
    "docs": {
      "command": "/absolute/path/to/docs-server",
      "args": ["--stdio"],
      "description": "Project documentation",
      "toolExposure": {
        "get_*": "deferred",
        "get_index": "direct",
        "delete_*": "hidden"
      }
    }
  }
}
```

Each of up to 32 servers needs a name of 1–128 ASCII letters, digits, underscores or hyphens. Use **one** transport:

- `command` with optional `args` and `env` starts the executable directly. No shell expands the arguments. Specify the environment explicitly. Use absolute paths.
- `url` with optional `headers` uses Streamable HTTP over HTTPS or loopback HTTP. Redirects, proxy environment variables and the old HTTP+SSE transport are not supported. Do not put credentials in a URL.

The optional `type` must match: `stdio`, `http` or `streamable-http`. Set `enabled: false` to prevent connection. The optional `timeout` is an idle limit in seconds (1–86400, default 60). Only `env` and `headers` values expand `${NAME}`. `bd` resolves variables for enabled servers only. Missing or empty variables and `!command` values are errors. If enabling a server in `/mcp` would make the configuration invalid, `bd` keeps the previous settings. A bad server entry does not authorize another server in its place.

Review `.bd/mcp.json` in the directory where you start `bd`, including executable paths, network destinations and variable references. [Folder trust](#project-trust) covers future edits. A changed file blocks calls that rely on the previous configuration. Use `/reload` to validate and connect with the new settings; you will not be asked to approve each change.

The standalone commands `bd mcp list`, `bd mcp login` and `bd mcp logout` load project settings **only with a saved folder approval**, including an inherited one. They never prompt for trust or apply `defaultProjectTrust`. Do not put `--approve` or `--no-approve` before `mcp`.

A project entry with its own transport replaces the personal entry of the same name. An entry with only `enabled`, `exposure` or `toolExposure` overrides those fields. A supplied `toolExposure` replaces the whole map. The menu edits the effective source without changing folder trust.

### Check skipped tools

A server can be `connected` even if none of its tools can register. Select the server in `/mcp` to see counts by reason. If the counts do not fit, increase the terminal height or run `bd mcp list --json` to identify the tools. For example, `"tools":3,"unsupported":1,"rejected":[{"name":"lookup","reason":"unsupported_dialect"}]` means two tools registered. Hidden tools are not counted. Names longer than 128 characters or outside ASCII letters, digits, `_`, `-` and `.` appear as `<redacted>` in the list of rejections.

| Reason | What to check on the server |
|---|---|
| `unsupported_dialect`, `unsupported_keyword` | Check the schema version and rules. Use only supported rules, even in optional fields. |
| `unsupported_pattern`, `unsupported_format` | Check the [supported string constraints](development.md#mcp-client-and-offline-tests). |
| `invalid_schema` | Check the schema structure, types and bounds. |
| `resource_limit` | Check description length, [numeric limits](development.md#mcp-client-and-offline-tests), schema size and validation cost. |
| `http_annotation` | Check the placement, type and name of each `x-mcp-header` annotation. |
| `invalid_name`, `name_collision` | Use distinct, nonempty tool names without control characters. |

`bd` validates arguments before sending a call. It accepts a subset of JSON Schema 2020-12 (the default) and a subset of Draft-07 declared with `http://json-schema.org/draft-07/schema#` or the same URI without `#`. Draft-07 supports object inputs, including `propertyNames`, selected patterns and the `uri` and `uuid` formats. It does not support references or tuple-form `items`. Changing exposure does not make an unsupported tool available.

### Choose which tools writers can use

| Exposure | How a writer gets the tool | Example above |
|---|---|---|
| `codemode` (default) | Discover it in a [CodeMode script](codemode.md#mcp-tools-in-blood-script). No initial declaration. | `search` |
| `deferred` | Use `tool_search` to load matching declarations for the **next** model request. | `get_page` |
| `direct` | Include the declaration as soon as it is ready. | `get_index` |
| `hidden` | Exclude it from discovery, declarations and calls. | `delete_page` |

For each original tool name, an exact match wins, then the first matching `*` pattern in file order, then the server's `exposure`. Use the public name that `bd` reports, such as `mcp__docs__get_page`. Long names and names with special characters can have a hash suffix. Blood Script rejects a stale target rather than sending the call to a similarly named server.

To see all the registered names, ask a writer to run `return await api("firecrawl")` in [Blood Script](codemode.md#mcp-tools-in-blood-script). Replace `firecrawl` with your server name. A large namespace returns a name index without requiring multiple calls. Discovery does not add tools to the model’s direct tool list.

The first request waits up to **10 seconds total** for servers with direct tools or direct overrides. The timer starts when discovery begins, after any project skill review. Other servers load in the background. A registered deferred tool enables `tool_search`. Both search and CodeMode can find non-hidden tools, including those in the other indirect mode. Model search selects up to eight matches. CodeMode search never loads declarations. If you select an older compiled runner without MCP support, use `direct` or `deferred`. `bd` never promotes a tool automatically.

To leave room for conversation, `bd` adds MCP declarations only while the estimated total for all tools fits within half the model's context window or 262,144 tokens, whichever is smaller. `bd` also limits each request to 128 declarations, including built-in tools and `tool_search`. Direct tools have priority, followed by saved selections in loading order. `tool_search` reports when matches do not fit. Switching models or resuming a branch applies the budget again. This limit does not restrict guest discovery. Each writer's context meter accounts for tools added or removed by discovery, search and access checks.

Search selections follow the conversation branch. They are not permissions. A different project, changed definition or revoked server can make a saved selection unusable. The host validates each call against the current registration and the original [input schema](development.md#mcp-client-and-offline-tests). Unsupported schemas are skipped. A model can also have [stricter limits](ai.md#function-calls).

### Sign in to an HTTP server

Use `bd mcp login NAME` in a terminal or **Sign in** in `/mcp`. Do not set an Authorization header for this method. Open the sign-in URL in a browser. Within ten minutes, copy the complete redirect URL into the **hidden sign-in field**, even if the browser cannot load the page. Never paste it into chat. `bd` does not run a callback listener.

You can quote the bare redirect URL in chat. Paste an OAuth response with a code, state or error only into the sign-in prompt.

This flow requires OAuth with PKCE S256 and a public client. For an existing registration, set `"oauth": {"clientId":"your-public-client-id"}` and register `http://127.0.0.1:8765/callback`. Otherwise the service must support dynamic registration. Endpoints must match the authorization server's origin. Use a resource URL without a query or fragment. The server can advertise its origin as the resource through `/.well-known/oauth-protected-resource` on that origin. Other metadata URLs must identify the exact MCP endpoint.

`~/.bd/mcp-auth.json` contains **plaintext tokens** bound to the server name and URL. This login is separate from the model login. Signing in again or signing out invalidates outstanding calls and hides cached tool definitions from the previous login. If access changes while a request is queued for retry, `bd` stops the retry. This does not erase earlier conversation history. A failed or interrupted refresh can require a new login. `bd mcp logout NAME` removes the local login. It does not revoke the grant at the service.

The built-in file tools block access to `~/.bd/mcp.json`, `~/.bd/mcp-auth.json` and all three [trust files](#migration-from-separate-approvals), even if a file is mounted separately in the project. This restriction does not apply to Bash or local servers.

### Results and interruptions

`bd` checks the required fields in [MCP content blocks](https://modelcontextprotocol.io/specification/2026-07-28/schema#contentblock) for text, images, audio, resource links and embedded resources. It does not open resource links. If discovery fails or a reply is lost or invalid, `bd` removes the server's tools until it reconnects. Check `/mcp` for `failed` or `sign-in required`. A server can reject an individual tool call without losing its connection.

For direct calls, `bd` uses the server's `isError` flag, not a text prefix, to report failure. It keeps the status when resuming the conversation. See [provider support](ai.md#function-calls).

A server can change data outside the project. Treat its descriptions and results as untrusted data. Direct arguments and results can reach the model provider and the plaintext journal. Do not use a server that returns secrets in these fields. A guest can return intermediate data in its final text. Press **Ctrl+O** for activity and **Esc** to stop.

Each agent runs calls one at a time, apart from project tool groups. A tool error stops later actions in that reply. A timeout, cancellation, lost reply or malformed tool result does not undo an action. If `bd` cannot confirm the outcome, the server may already have acted. **Check the server before trying again.** Reconnecting, retrying a model request and resuming a session do not resend the call.

## CodeMode

`root` and agents you add with `/agent new` can call `codemode(language, code)` at startup and after `/reload`. This is a model tool, not a slash command. For example, ask `root`:

> Use CodeMode to read a filename from index.txt. Read that file and return only yes or no depending on whether it contains TODO.

The second read uses the first result without another model request. [Blood Script](codemode.md#blood-script-in-bd) can filter a large reply before returning it. The file tool's own read limits still apply.

**Choose the language when you start `bd`:**

1. **`bd` or `bd --codemode blood-script` (default).** Writers can use only `language: "blood-script"`, an experimental subset of Blood. The single binary includes the interpreter and WebAssembly engine. No compiler, separate runner or first-use download is needed.
2. **`bd --codemode blood` (Linux only).** Use this to keep running [compiled Blood programs](codemode.md#blood-guests-in-bd) with `language: "blood"`. Only this option checks for the [optional runtime](#install-the-optional-runtime). If the check fails, writers keep the direct tools but have no CodeMode.

`/reload` keeps the selected language. To switch, restart `bd`. Existing compiled programs do not run unchanged in the interpreter. Rewrite calls with `await` and object arguments or select `blood`. `bd` never switches runtimes on failure or runs a script natively.

**Bash runs outside WebAssembly.** The program has no direct access to host files, the network or processes. It can ask `bd` to run `read`, `write`, `edit` and `bash`. The bundled interpreter and compatible compiled runners can also request [registered MCP tools](#mcp-servers). `bd` checks each request separately. Unlike [direct writer calls](#what-bd-can-access), CodeMode file tools stay in the project and reject links, `..` and private bd storage. Before every tool call, `bd` checks that `~/.bd` is still the same private directory. If it changed, the program stops. Blood Script can display project images with `image(await tools.read({path:"plot.png"}))`. Neither dialect has extra read access to indexed skills outside the project. Bash runs on the host with your permissions, even outside the project. In YOLO, each valid command runs. In Auto, the model supplies a reason, risk and approval decision for **each** command. Neither mode asks you.

For the bundled interpreter, the first line of a script can set a [text budget and timeout](codemode.md#options-and-expressions-in-blood-script). For example, `// @options: {"max_output_tokens": 2000, "timeout_ms": 60000}` limits the preview to about 2,000 tokens and the run to 60 seconds, including queue time. Put the program on the following lines. Syntax errors report byte offsets in the original script and stop it before any tool runs.

`bd` schedules the program separately from direct tools. Compiled Blood runs one call at a time. [Blood Script can run independent requests concurrently](codemode.md#parallel-calls-in-blood-script), up to four per group. Two scripts can occupy Wasm slots at once; other scripts wait in order for up to 60 seconds. There is no default script deadline. A program can handle a read error or an Auto skip and continue. If a write, edit, Bash command or MCP action fails, the program can still read, but `bd` blocks later actions and reports the whole call as an error, even if the program catches the failure. The usual rule for skipping undispatched actions in the same model response also applies.

The terminal shows active steps, reports completions as they arrive and labels each CodeMode call with its language, even when you resume with a different language selected. Press **Ctrl+O** to inspect paths, commands and Auto decisions. Successful writes and edits count toward the changed files even if a later step fails.

Use [`store(key, value)` and `load(key)`](codemode.md#save-json-on-a-conversation-branch) for small JSON values between scripts. The limit is 262,144 UTF-16 units per encoded value and 1,048,576 for all keys and values on the branch. A successful result saves the changes in the **plaintext journal**, not in the model history. Do not store secrets. An error, skip, cancellation, timeout or failed result write leaves the previous values in effect. `/new` and new agents start empty.

The provider and the plaintext [session journal](#settings-and-saved-conversations) can receive the program and one result, including [explicit text, JSON, images and console output](codemode.md#results-in-blood-script). Mixed results need a version of `bd` that can read `block_output` records. The legacy exporter refuses to discard these images. Keep a compatible reader. `bd` does not automatically add intermediate file contents, command output or MCP results to the conversation. The program can still return that data or send it elsewhere through Bash. Large text and displayed images can have temporary `bd-spill://` references. Read them with `read` in the same live chat. The private files do not become permanent journal attachments.

Press **Esc** to stop. **There is no rollback.** A write, edit or command may already have taken effect, even on timeout or interruption. Neither a model request retry nor `/resume` replays the program. Check the files and command state before trying again.

### Install the optional runtime

Skip this section unless you need compiled Blood with `bd --codemode blood`.

Use Ubuntu 24.04 and run `bd` as a **non-root** user. In addition to the [usual prerequisites](../README.md#quick-start), you need:

- A working, non-setuid `/usr/bin/bwrap` (Bubblewrap) that supports `--disable-userns`. Your system must allow unprivileged user namespaces for Bubblewrap.
- Clang 18 at `/usr/bin/clang`, LLVM's `wasm-ld` 18 at `/usr/bin/wasm-ld`, `/usr/bin/prlimit` from util-linux and Python 3.12 at `/usr/bin/python3`.
- [uv](https://docs.astral.sh/uv/) and the unpacked [official Blood 0.0.30 Linux release](https://github.com/anomalyco/blood/releases/tag/v0.0.30) for your architecture. Use the actual release directory at `/opt/blood`, with `blood` and `std-store/` directly inside it, not a launcher on `PATH`.

If you are upgrading, move the previous `/opt/blood` and `/usr/local/lib/bd-codemode/` directories aside first. Install the matching compiler and runtime together.

For example, if the unpacked release is in `$HOME/.blood/toolchains/v0.0.30` and `/opt/blood` does not exist, prepare the system with:

```sh
sudo apt-get update
sudo apt-get install -y bubblewrap clang lld util-linux python3
sudo cp -R "$HOME/.blood/toolchains/v0.0.30" /opt/blood
```

From the repository root, use the command below to run the [installer](../pkg/codemode/runtime/install.sh). Use only a trusted checkout and `uv` executable: the script and `uv` run as root. The installer does not overwrite an existing runtime.

```sh
sudo bash scripts/codemode/install.sh /opt/blood "$(command -v uv)"
```

The installer sets up the Python `wasmtime` package at version `51.0.0` under `/usr/local/lib/bd-codemode/`. Keep `/opt/blood` in place: the runtime links to it. You do not need `codemode-worker` or the example host.

After installation or repairs, start `bd --codemode blood` or enter `/reload` if you already selected `blood`. See [runtime checks](development.md#verify-bd-codemode) to test the installation offline.

## Branch a conversation

Use `/tree` to try another approach without losing a reply. Use `/fork` if you want to keep the new work in a separate session.

1. Wait for the selected agent to finish. Review any retrieved drafts and send or detach pending shell output.
2. Enter `/tree` or `/fork`. Type to search. Each result must contain all the search words, in any order. Use ↑/↓ or PgUp/PgDn to move. The tree uses about half the terminal height for entries. With an empty tree search, ←/→ also change pages. The fork list shows up to ten prompts per page. Esc clears a search; with no search, Esc cancels.
3. Press Enter to select a point:
   - **`/tree`** shows all branches. **●** marks the current point. Select a **You:** prompt to move to just before it and put its text back in the editor. Edit and send it to create another branch. Select a reply, completed tool group or context checkpoint to continue after it with an empty editor.
   - **`/fork`** lists your prompts across all branches, with the newest selected. bd copies only the selected path **before** that prompt and puts the prompt in the editor. If you choose the first prompt, bd creates the new journal when you send a message. Use `/resume` to return to the original session.

Selecting a point does not send a request, rerun tools or undo file changes. A skill returns as its command, not the expanded instructions. Shell output is not reattached. The selected path determines the restored model, thinking level, history, summaries and [usage](#session-usage). `/resume` and `bd -r` restore the selected point, not an unsent edit. Open `/tree` again to switch back. If the account changed, switching branches does not confirm the new account. Use `/model` to confirm it before continuing.

To copy **all** branches of a standalone session instead, run `bd --no-daemon --fork <session-id>` from the project directory. Use the full ID printed on exit. This opens the copy at the saved point. You can add `-p "next task"` after the ID. Do not combine `--fork` with `-r` or `--resume`.

## Recover an oversized conversation

The 8 MiB request limit includes history, base64 images, tool definitions, headers, JSON and curl escaping. Two 4.5 MiB encoded images can exceed it even when the context meter is low. If the complete input does not fit, bd waits for an active summary or stops. Auto compact never drops tool results to get under this limit.

1. Run `/compact` while idle. This also works after `/resume` or `bd --no-daemon -r <session-id>`. If the next turn or the summary request exceeds the byte budget and a smaller context fits, bd shows **Recover locally?** instead of requesting a model summary. If another instance is updating the saved login, retry `/compact` when it finishes. bd needs the saved header sizes to check the budget.
2. Review the number of tool results that future requests will omit. **Cancel** is selected by default. Press Esc to leave the context unchanged, or select **Recover** and press Enter. Local recovery sends no request and runs no tools.
3. After **Context reduced locally**, send a new message. Restate important constraints and check the original results before asking the model to continue. Recovery does not resume the stopped task or undo changes.

Local recovery replaces older context with a bounded excerpt of earlier prompts and any previous summary. It keeps the latest complete tool group when space permits. The original transcript and journal records stay intact. The saved checkpoint applies to future requests in the same session, including after restart. If saving fails, the change applies only in memory. If no safe cut fits, bd keeps the current context. A large new message can still exceed the budget.

## Automatic compaction

**/settings → Auto compact** sets `compaction_threshold` in `~/.bd/settings.json` (integer percent, default `60`, `0` disables, maximum `100`). At the threshold, bd asks the current model for a summary in a separate background request, but only if there is new conversation history to summarize. It may start earlier to reserve room for output. The header shows estimated context use and **Compacting**. A pending steer counts toward the request size check but not the displayed percentage until the request starts. This extra request can incur charges, and switching to the summary may invalidate cached input. Changing the threshold affects future decisions, not a running request.

After a successful handoff, new requests use the fixed instructions, one summary and every message since the snapshot. Pending corrections and agent messages stay out of the summary. When space is available, the waiting request includes the oldest pending steer in full, even if it arrived during the wait. Later steers and follow-ups stay queued. The visible transcript and original journal records are unchanged. `/resume` restores the latest valid checkpoint on the active branch. Esc can stop a turn waiting for capacity.

## Settings and saved conversations

**Upgrading:** bd reads existing `provider`, `model` and `thinking` values in `~/.bd/settings.json` as startup defaults. **Enter no longer saves a startup default** in `/model` or `/thinking`. Press **Ctrl+S** in the respective picker instead. The optional `model_thinking` object maps full model IDs to levels; `enabled_models` is the saved ordered list of full IDs. If an ID appears more than once, bd uses its first position. For example:

```json
{
  "provider": "openai",
  "model": "gpt-5.4-mini",
  "thinking": "medium",
  "model_thinking": {"openai/gpt-5.4-mini": "high"},
  "enabled_models": ["openai/gpt-5.4-mini", "anthropic/claude-opus-5-5"]
}
```

The same file stores [`defaultProjectTrust`](#project-trust), `approval` (`"yolo"` or `"auto"`), `debug` (`true` or `false`) and [`codex_imagegen`](#codex-imagegen) (boolean, default `false`). Missing approval defaults to `"yolo"`. An invalid setting stops startup. You can set approval before signing in. If a save fails, check the error and retry before relying on the new default.

The optional `markdown` object in `~/.bd/settings.json` controls [math and diagrams](#math-and-diagrams). Its defaults are `{"mermaid":"streaming","latex":true}`. `mermaid` accepts `"streaming"`, `"final"` or `"off"`. `latex` accepts `true` or `false`. Use `/reload` after editing the file.

`~/.bd/auth.json` stores **plaintext secrets** separately for each provider. Signing in again replaces only that provider's record. bd does not read Pi's credentials. Keep the directory at mode `0700` and its files at `0600`. If a Codex token refresh fails or you cancel it after it starts, `bd` can sign you out. It keeps your model preference. Use `/login` again, then reselect the model in each affected tab. A failed refresh may already have consumed its token, so `bd` does not retry it. Never paste a key or callback URL into chat.

The daemon assigns an ID when it creates a Session. It saves the journal in `~/.bd/sessions/<session-id>.jsonl` starting with the first prompt. For standalone journals, see [Standalone mode](#standalone-mode). New session IDs are lowercase UUIDv7 values, such as `017f22e2-79b0-7cc3-98c4-dc0c0c07398f`. The first 12 hexadecimal digits reveal the approximate creation time in Unix milliseconds.

When you exit a saved conversation, `bd` restores the terminal and prints a command you can copy:

```sh
bd -r 017f22e2-79b0-7cc3-98c4-dc0c0c07398f
```

Run the command from the project directory. If you built `bd` here but did not install it on your `PATH`, use `./bin/bd -r <session-id>`. The long form is `bd --resume <session-id>`. Use the full ID without `.jsonl`.

To send a new prompt immediately, add `-p "next task"` after the ID. If `bd` cannot restore the session, it exits without sending the prompt.

For daemon Sessions, find the ID with `bd ls`. In **standalone mode**, enter `/resume` while idle to open the picker. It starts in **Current** each time. The directory must match exactly. Two subdirectories of the same Git repository count as different projects. If you rename the directory while bd is running, new conversations use the new path. Press Tab for **All** to find conversations saved under the old path or in other directories. Both lists can include conversations from other logins.

The picker shows the title first. At 72 columns or more, the project (in **All**) and the last update time (UTC) appear on the right. In narrower terminals, they move below the title when there is room for two lines. bd quotes project labels with leading or trailing spaces. On very narrow screens, bd gives the project label priority over the time. Resizing keeps the same conversation selected.

**Standalone mode restores history, not the working directory.** For example, if you start `bd` in `team-a/api` and select a conversation labeled `team-b/api`, tools still run in `team-a/api`. Both `/resume` and `bd --no-daemon -r` continue the selected journal with your current skill permissions. They restore the last recorded provider, model and thinking level on the selected branch, without changing startup defaults or other tabs. Older journals without a selection keep the current model and level. Neither replays tools. Outstanding calls are marked interrupted but may have had side effects. Unsent steers and follow-ups appear in submission order for review only. Truncated JSON records and journals over 64 MiB cannot be resumed.

When bd can verify the working directory, it saves the absolute path in the first journal record as a plaintext `cwd` field. The picker uses this field for filtering and labels. bd does not add it to model requests or debug logs. Resuming does not change or backfill the field. A new `/fork` records the current directory. `bd --no-daemon --fork <session-id>` copies the entire journal, so it keeps the original directory label, if any.

**Check the account before sending.** The journal stores the selection, not the identity of the original account. bd uses the current saved login for that provider. If the model or login is unavailable, bd keeps the history and waits for you to use `/login` or `/model`. It does not silently redirect the history to another provider.

`/new` and starting `bd` without `-r` or `--fork` start fresh conversations without deleting old files. A standalone conversation has no session ID until its first save.

`/tree` records branch changes in the same journal. Earlier messages stay on disk, even when you return to the start. Use this version or later to open a journal with branch changes. Older linear journals still work. The 64 MiB resume limit applies to the whole file, including inactive branches.

The journal contains model history (messages including developer instructions, tool calls and results, including images as base64 data URLs) and records for the queue, summary checkpoints, model choices and usage. Changes to model or thinking level are not chat turns. Your submitted steers and follow-ups are saved immediately, even if later cancelled. Agent messages enter the recipient’s journal on delivery, not when queued. If you submit a prompt after an agent wakes a new tab but before its first message arrives, your queue record comes first. Use this version or later to resume those journals. Login forms and unsubmitted drafts are excluded. These files are **plaintext**, even with debug mode off. They can contain sensitive project data and command output. Remove old files when you no longer need them.

### Export for an older bd

Older versions may reject new settings and journal records. **Do not run an older binary against your current `~/.bd`.** Close all clients and run `bd daemon stop`. If shutdown is refused, resolve the listed work before you proceed. Keep the journals, Agent metadata and recovery guards together in a backup. The exporter reads `sessions/` from the specified source, not `standalone/sessions/`. Back up standalone journals separately. The exporter refuses a running daemon, a leftover socket, or nonempty `agents/` or `recovery/` directories. Legacy bd cannot enforce Agent permissions or recovery guards. In that case, use a consistent backup from before the migration. Do not delete these files to force an export.

On Linux or macOS with Python 3.11 or later, run the following from the repository root to [export](../scripts/bd-export-legacy.py) a private copy under a separate home. Use paths without symbolic links. The destination must be new and outside the source directory. If the command fails, do not use the incomplete copy. Retry with a new directory.

```sh
legacy_home=$(mktemp -d "$HOME/bd-legacy.XXXXXXXX") &&
  uv run --no-project scripts/bd-export-legacy.py "$HOME/.bd" "$legacy_home/.bd"
```

The exporter warns when it removes CodeMode state from the copy. It refuses journals with mixed text and image results (`block_output`). Keep the newer reader and the original files in that case. Do not replay tools to rebuild lost values.

After a successful export, start the older binary with `HOME="$legacy_home" /path/to/older/bd`. Sign in again and check the model before resuming. The copy keeps compatible settings, branches and tool history, but omits credentials, trust decisions, `defaultProjectTrust`, `codex_imagegen`, keybindings (including `codex_voice`), per-model defaults, model lists, unsupported thinking levels, the llama.cpp startup selection and new journal metadata, including the project path and MCP tool selections. It does not copy MCP configuration. In older versions with project filters, use **All** to find exported conversations. Treat the copy as private plaintext. The original files remain unchanged.

## Debug logging

While idle, open **/settings → Debug mode**, select **On** and press Enter. You can do this before signing in. The change takes effect immediately without clearing the conversation. Esc cancels. A missing `debug` setting means **Off**. A non-boolean value prevents startup.

`bd` appends one JSON object per line to `~/.bd/debug.log`, not to the project. Run `tail -f ~/.bd/debug.log` in another terminal to follow it. Entries record startup, activation, login attempts, model requests, background compaction, capacity waits, image checks, dictation and tool runs. Model and compaction entries include token counts and cached input tokens when reported by the provider. They include timestamps, tool types, results, elapsed milliseconds and error categories or HTTP status codes. They exclude credentials, URLs, conversation text, paths, commands, tool output, image data and audio.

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

To operate a disposable bd session step by step, see [Debug the bd terminal from Pi](development.md#debug-the-bd-terminal-from-pi).

After building `bin/bd`, run `uv run --no-project scripts/bd-smoke.py` with Python 3.11+ and Bubblewrap on Linux with user namespaces enabled. This [PTY test](../scripts/bd-smoke.py) runs the binary with a temporary home, isolated network, scripted curl responses and a fake FFmpeg recorder. It checks [Codex images and dictation](#codex-images-and-dictation) without a real microphone or provider. It checks OSC 7501 reports and exercises delayed streaming, split UTF-8 and Markdown, disconnects, retries without tool replay, local recovery and restart after oversized image and text results, resizing, command completion, scrolling, Codex and API key sign-in, [provider switching and model controls](development.md#verify-provider-and-model-commands-offline), an Anthropic tool round trip, the queue, the four project tools, concurrent agents, starting, cancelling and closing teammates from model requests, single- and multi-recipient messages, stale agent IDs, read-only enforcement, both Bash modes, debug logging, [Agent Skills](#agent-skills), cancellation and terminal restoration. Run `uv run --no-project scripts/bd-editor-smoke.py` to verify foreground editor handoff, cancellation and terminal restoration. Neither test verifies live provider access.

See [CodeMode checks](development.md#verify-bd-codemode) to test the bundled interpreter and the optional compiled runtime separately.
