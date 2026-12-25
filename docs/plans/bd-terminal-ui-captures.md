# bd terminal review replay

Monochrome captures from the `review replay across terminal sizes` frame test. The test uses scripted results and a 12-second clock advance; it also checks 60×16 and 120×36, toggles back and cancels the running search. The scrollbar in expanded mode shows that the viewport is following the tail.

## 40×10, folded

```text
bd  /src/bd        ⠋ Running Bash · 12s
───────────────────────────────────────
                     › review bd 中文 👩‍💻
                       check tests
  ✓ 8 Bash calls
  ✓ Bash   ls && pwd
  ! Bash · Read missing: Error: exit st…
  … Bash · Searching for test in pkg -n
→ Steer the current task…   Enter steer
Working…  Ctrl+O details  Ctrl+C stop
```

## 40×10, expanded

```text
bd  /src/bd        ⠋ Running Bash · 12s
───────────────────────────────────────
  ✓ Bash   ls && pwd                   │
Exit status: 0                         │
ok                                     │
  ! Bash   cat missing                 │
Error: exit status: 1                  │
  … Bash   rg -n test pkg              ┃
→ Steer the current task…   Enter steer
Working…  Ctrl+O collapse  Ctrl+C stop
```

## 80×24, folded

```text
bd  /src/bd                                    Context 0%  ⠋ Running Bash · 12s
───────────────────────────────────────────────────────────────────────────────
                                                             › review bd 中文 👩‍💻
                                                               check tests

  ✓ 8 Bash calls · 4 reads, 3 searches, 1 listing
  ✓ Bash   ls && pwd
  ! Bash · Read missing: Error: exit status: 1
  … Bash · Searching for test in pkg -n













→ Steer the current task…                                           Enter steer
Working…  ·  Thinking: default      0 queued  ·  Ctrl+O details  ·  Ctrl+C stop
```

## 80×24, expanded

```text
bd  /src/bd                                    Context 0%  ⠋ Running Bash · 12s
───────────────────────────────────────────────────────────────────────────────
Exit status: 0                                                                 │
ok                                                                             │
  ✓ Bash   cat main                                                            │
Exit status: 0                                                                 │
ok                                                                             │
  ✓ Bash   rg test                                                             │
Exit status: 0                                                                 │
ok                                                                             │
  ✓ Bash   cat app                                                             ┃
Exit status: 0                                                                 ┃
ok                                                                             ┃
  ✓ Bash   grep test app                                                       ┃
Exit status: 0                                                                 ┃
ok                                                                             ┃
  ✓ Bash   ls && pwd                                                           ┃
Exit status: 0                                                                 ┃
ok                                                                             ┃
  ! Bash   cat missing                                                         ┃
Error: exit status: 1                                                          ┃
  … Bash   rg -n test pkg                                                      ┃
→ Steer the current task…                                           Enter steer
Working…  ·  Thinking: default     0 queued  ·  Ctrl+O collapse  ·  Ctrl+C stop
```
