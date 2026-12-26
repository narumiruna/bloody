---
codemode: minor
---

Fix bd and ai rejecting streamed text when a known ID, the only open message or a new content part resolves a missing index. The bd debug log and `ai.respond_stream_with_diagnostics` explain rejected positions without recording reply text. After validation retries run out, bd reminds you to check completed tool results.
