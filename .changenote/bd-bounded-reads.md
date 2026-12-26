---
codemode: minor
---

bd reads large text files in pages, keeping whole lines when they fit, and resizes large images without changing the originals. Read and Bash text results are limited to 2,000 lines or 50 KiB each. Plain-text results distinguish file contents that start with `Error:` from actual failures. Image filenames no longer cause false truncation warnings on resume.
