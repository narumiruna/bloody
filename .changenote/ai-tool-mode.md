---
codemode: minor
---

In `ai.respond` and `ai.fits`, replace the trailing `disable_tools` and `multiple_calls` booleans with `.Single` (default), `.Parallel`, or `.Disabled`. If you omitted both flags, no change is needed.
