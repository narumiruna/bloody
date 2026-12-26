This is a Blood workspace (`workspace.blood`) with packages in `pkg/codemode/`, `apps/cli/`, and `pkg/host/`.
Run `blood guide` for syntax/laws, `blood guide std` for typed stdlib signatures, and `blood guide list` for all topics.
Run `blood pkg fetch` from the workspace root on a fresh checkout or after `package.lock` changes.
Run `blood check` and `blood test` after edits (both auto-sync disk).

- [UNREVIEWED] Before `blood test`, run `blood build cli.main` and `blood build host.main` from the workspace root because integration tests launch both binaries.
