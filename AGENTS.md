Write code only in Blood.

This Blood workspace (`workspace.blood`) keeps libraries in `pkg/` and executable entry points in `cmd/bd/`, `cmd/blood-script/` and `cmd/codemode/`. The CodeMode example host and integration tests are in `examples/host/`.
Run `blood guide` for syntax/laws, `blood guide std` for typed stdlib signatures, and `blood guide list` for all topics.
Run `blood pkg fetch` from the workspace root on a fresh checkout or after `package.lock` changes.
Run `blood check` and `blood test` after edits (both auto-sync disk).
Build executables under `bin/` with `-o`.

- Run `bash scripts/build-bd.sh` to build `bd` and before workspace tests so the linked engine contains the current Wasm guest.
- Before `blood test`, run `blood build cli.main -o bin/codemode-worker` and `blood build host.main -o bin/host` from the workspace root because integration tests launch both binaries.

## Code style

- Do not add comments to source code.

## Changenote

Use Changenote 0.18.0 or later for every user-facing change, including `bd` and CLI changes. Documentation, tests, and internal refactors that do not affect users need no note.

- Check `.changenote/*.md` first. Update an existing note for the same change; otherwise add one note per independent change from the workspace root:
  `changenote add <slug> --package codemode --bump patch --message "<user-facing summary>"`
- Use `patch` for every note, including new features and breaking changes.
- For breaking changes, explain what no longer works and how to migrate.
- Run `changenote status` to verify the release plan and include the note in the same commit as the change. Leave version updates and tagging to the release workflow on `main`.
