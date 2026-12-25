This is a Blood workspace (`workspace.blood`) with packages in `pkg/codemode/`, `apps/cli/`, and `pkg/host/`.
Run `blood guide` for syntax/laws, `blood guide std` for typed stdlib signatures, and `blood guide list` for all topics.
Run `blood check` and `blood test` after edits (both auto-sync disk).

- [UNREVIEWED] Before `blood test`, run `blood build cli.main` and `blood build host.main` from the workspace root because integration tests launch both binaries.
