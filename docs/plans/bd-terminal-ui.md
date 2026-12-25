# bd terminal UI: make activity easier to follow

Status: proposed · Scope: interactive chat in `apps/bd` and `pkg/tui`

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

## 1. Show meaningful activity (high priority)

- [ ] In `apps/bd/worker.blood`, separate validated display metadata from the literal tool summary. Carry tool name, action, target and outcome to the live and completed views in `apps/bd/app.blood`. Use the same presentation rules for resumed history where data exists. Do not change tool execution, approval, persistence or model input.
- [ ] Keep native `Read`, `Write` and `Edit` labels. For simple, unambiguous Bash invocations, distinguish `Read` (`cat`), `Search` (`rg` or `grep`) and `List` (`ls`). Retain Bash provenance. Fall back to the sanitized command for chains, redirects, substitutions, ambiguous flags or unknown programs. Never execute or expand shell text to produce a label.
- [ ] Show one active row with a concrete description, such as `Reading apps/bd/main.blood`. Prefer an available, validated user-facing reason when it explains the action. Otherwise describe the observable operation only. Never invent intent, progress or reasoning. Replace the preview on completion rather than appending a duplicate.
- [ ] In compact rows, reserve space for outcome and action first. Shorten paths in the middle to preserve the filename; keep the search term and target ahead of flags. Measure terminal cells and truncate at grapheme boundaries. Preserve the complete sanitized command and result in the expanded view.

**Pass when:** a long path, a search and a compound command are distinguishable at 60 columns; expanding reveals the original command even when the compact label is semantic.

## 2. Fold repeated tool calls (high priority)

- [ ] Extend `pkg/tui/transcript.blood`'s existing folded tool rows rather than introducing a second transcript. Track group ranges over the original entries. Keep one completed call as a single row; collapse two or more consecutive successful inspection calls into one count summary. Include per-tool counts when space permits.
- [ ] End a group at a message, turn boundary, write, edit, unclassified shell command, warning, failure, skip or cancellation. Leave these events individually visible. Never count an active or unsuccessful call as completed. Keep approval and safety notices outside groups.
- [ ] Reuse the existing global **Ctrl+O** toggle: folded summaries → individual calls with their existing result bodies → folded summaries. Show `Ctrl+O details` or `Ctrl+O collapse` once when space allows, including while busy. Prioritize stop and queue controls on narrow screens.
- [ ] Preserve the draft, model history, scroll position and follow mode across toggling, appends and resizing. Map a position inside a folded group to its summary. Update only the trailing group on ordinary appends; do not duplicate result bodies.

**Pass when:** eight eligible calls occupy one folded row; a failure between them remains visible and splits the group. Two toggles restore the original folded view without losing content.

## 3. Improve contrast, prompt hierarchy and spacing (high/medium priority)

- [ ] Audit actual colors in `apps/bd/view.blood` and `pkg/tui/render.blood`. Use named styles for the submitted prompt, primary text, commands, metadata, accent, success, error and divider. Brighten low-contrast command rows without dimming already readable text. Target at least 4.5:1 for readable text on the reference dark background (`#15171E`); check actual terminal themes separately rather than forcing a background.
- [ ] Give submitted prompts a bright, bold `›` prefix and align continuation lines with the text. Keep assistant labels distinct. Pair status colors with symbols or words so prompts and errors remain identifiable without color. Reset styles before the next row.
- [ ] Use one divider under the header, no extra blank row before the first message, one blank row between conversation blocks and none between related tool rows. Avoid double spacing around markdown. On short terminals remove optional gaps before sacrificing content, warnings or the pinned editor.

**Pass when:** the prompt, current operation and any failure can be located in a monochrome capture. Compare before/after frames at 40×10, 60×16, 80×24 and 120×36, including CJK, emoji and multiline prompts.

## 4. Make busy state informative (medium priority)

- [ ] In `apps/bd/main.blood`, track monotonic turn start independently of debug logging. Keep elapsed time across model/tool transitions. Reset on completion, cancellation, error or a new turn. Do not treat login as a chat turn.
- [ ] In `apps/bd/view.blood`, replace the static busy dot with a small spinner and whole elapsed seconds. Use the existing busy input loop, refreshing only when a frame changes, at most eight times per second. Avoid idle wakeups and full transcript reflow on ticks. Provide a static text fallback for reduced motion or unsupported glyphs.
- [ ] Preserve the current phase, history indicator, working directory and footer controls. Drop optional timer and animation before important state on narrow screens. Keep typing, steering, scrolling and cancellation responsive during long operations.

**Pass when:** a fixed-clock test shows elapsed time increasing across jobs, no stale timer on `Ready`, and no animation-driven changes to the draft or scroll position.

## Verification and delivery

- [ ] Implement in the order above, pairing each change with regression tests. In `apps/bd/app_tests.blood` and `view_tests.blood`, cover action fallback, previews, outcomes, prompt styles, busy/idle transitions and keyboard hints. Check resumed sessions in `sessions_tests.blood`.
- [ ] In `pkg/tui/transcript_tests.blood`, cover grouping boundaries, expanded output, repeated toggles, scroll anchors, Unicode clipping, control-character sanitization and resize with large results.
- [ ] Run `blood check`, `blood build cli.main`, `blood build host.main`, then `blood test` from the workspace root. Manually replay the review scenario with simple and compound commands, a failed call, a long wait and cancellation. Verify the interaction on both dark and light terminal themes.
- [ ] Update the README and PRD with the final folding rules, Ctrl+O behavior and timer semantics. Attach compact and expanded captures at narrow and normal widths to the implementation review.
