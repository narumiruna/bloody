---
codemode: patch
---

Fix bd and ai rejecting streamed text when a known ID, the only open message or a new content part resolves a missing index. For out-of-range text, the bd debug log and `ai.respond_stream_with_diagnostics` now identify the failed check, event, indexes, their sources and the message size when known, without recording reply text or item IDs. After validation retries run out, bd reminds you to check completed tool results.
