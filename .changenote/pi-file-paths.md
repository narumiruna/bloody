---
codemode: patch
---

bd writers can now read, write and edit regular files outside the project without a prompt, including paths with ../, ~/ and symbolic links. Use OS isolation to limit access. Read-only agents and CodeMode file tools keep their existing limits.
