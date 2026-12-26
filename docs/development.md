# Development

## Check the workspace

Install the [quick start prerequisites](../README.md#quick-start). Run these commands from the repository root on Linux:

```sh
blood pkg fetch
blood check
blood build cli.main
blood build host.main
blood build bd.main
BLOOD_NO_VERDICT_CACHE=1 blood test
blood lint
```

The integration tests launch `./cli` and `./host` and inspect `/proc`. Rebuild both binaries before running the tests. Like [CI](../.github/workflows/ci.yml), disable cached test results so the tests use the current binaries and example scripts.

For core tests only, run `blood test pkg/codemode --engine vm`. This does not require either executable.

Run `prek install` once from the repository root to run `blood check` and `blood lint` on the whole workspace before each commit. Both hooks block the commit on any `warning` or `advice`, even if Blood exits successfully. Run `prek run --all-files` to apply the same checks manually.

If Blood warns that it ignores the workspace's `.blood/` directory, move that legacy directory outside the checkout and rerun the hooks. Blood 0.0.23 uses the user cache by default.

## Measure startup, restart, and reply latency

Run `./host measure` after building. These are example medians of 21 runs on Linux x86-64 with a Ryzen 9 7950X3D, Blood 0.0.22, Clang 21.1.8, and util-linux 2.41.3.

| Script / pause ID | Cold check | First call | Restart to ready | Reply to next event | Total tool time | Snapshot |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| lookup / 2 | 1,080 µs | 1,103 µs | 1,272 µs | 57 µs | 1 µs | 288 B |
| filter / 3 | 1,101 µs | 1,060 µs | 1,222 µs | 70 µs | 3 µs | 348 B |

Cold check and first call each start a fresh worker and include compilation. Restart includes closing the old worker, starting the new one, recompiling, and restoring. The [measurement code](../pkg/host/measure.blood) includes local protocol overhead and reports in-memory tool time separately. It excludes build time and does not flush OS caches.

## Why does CodeMode use its own interpreter?

Blood 0.0.23 does not expose a way to save a running script and resume it in another process. Its [compiler test path](https://github.com/anomalyco/blood/blob/v0.0.23/compiler/check/try_catch_join_e2e_tests.blood#L212) checks and links source into Blood's intermediate representation. [`eval_run`](https://github.com/anomalyco/blood/blob/v0.0.23/compiler/eval/interp.blood#L2314) returns an answer or a failure, while the [private execution loop](https://github.com/anomalyco/blood/blob/v0.0.23/compiler/eval/interp.blood#L2772) owns the instruction position and stack. CodeMode keeps that state in its own `Run` so it can save it at a tool call.

The [compiler package](https://github.com/anomalyco/blood/blob/v0.0.23/compiler/package.blood) also requires capabilities the core does not have. To reproduce this boundary, run the following in a new, empty temporary directory with Blood 0.0.23. The final command should reject the dependency because it requires `.Net`.

```sh
curl -fsSL https://codeload.github.com/anomalyco/blood/tar.gz/refs/tags/v0.0.23 -o source.tar.gz
tar xzf source.tar.gz --strip-components=1 blood-0.0.23/compiler blood-0.0.23/pkg/core blood-0.0.23/pkg/binfmt blood-0.0.23/pkg/diff blood-0.0.23/pkg/verify
mkdir probe
echo 'Workspace { members: ["compiler", "pkg/*", "probe"] }' > workspace.blood
echo 'Package { name: "probe", caps: [], deps: [Dep { name: "blood" }] }' > probe/package.blood
echo 'namespace probe; pub fn pause(h: blood.eval.Heap) -> u64 { h.cells.len() }' > probe/probe.blood
blood check probe/
```

## Releases

For user-facing changes, use [Changenote 0.18.0](https://github.com/changenote/changenote/releases/tag/v0.18.0) or later. For example:

```sh
changenote add update-cli --package codemode --bump patch --message "Update the CLI."
changenote status
```

Commit the note instead of editing versions by hand. On pushes to `main`, the [release workflow](../.github/workflows/release.yml) manages a release PR. The [configuration](../.changenote/config.json) keeps the library and CLI at the same version and excludes the test host.
