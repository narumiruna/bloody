# bd terminal UI: make activity easier to follow

Status: implemented, pending verification · Scope: interactive chat in `apps/bd` and `pkg/tui`

## Outcome

Keep the user's request and the agent's response easy to find during long runs. Show what is happening now, summarize repetitive inspection work, and keep exact commands and results one keystroke away. Preserve the pinned header, compact layout and keyboard controls described in the [bd PRD](../prd/bd.md).

Example after eight successful inspection calls, with a ninth in progress:

```text
bd  /home/narumi/src/bloody                     ⠹ Running Bash · 12s
────────────────────────────────────────────────────────────────────
› review bd coding agent

  ✓ 8 Bash calls · 4 reads, 3 searches, 1 listing    Ctrl+O details
  … Bash · Searching for ToolArgTooLarge in pkg/ai
```

Counts describe calls, not unique files or percentage complete. Mixed shell commands that cannot be classified stay labeled `Bash`. The timer measures the whole turn, not the last command. This example illustrates the hierarchy, not a fixed width.

## Remaining verification

- [ ] Manually replay the [review scenario](bd-terminal-ui-captures.md) with simple and compound commands, a failed call, a long wait and cancellation. Verify the interaction on both dark and light terminal themes.
