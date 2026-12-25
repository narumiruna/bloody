---
codemode: patch
---

Reject known resolver handles before tool dispatch. Fix object parsing, length arithmetic and addition with JSON integers. Preserve byte-bounded final results and let sessions retry turns that fail during setup. Finish pending Promise runs and sessions on their original build: the new parser rejects their old checkpoints.
