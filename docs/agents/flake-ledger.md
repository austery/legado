# C1 flake ledger

This ledger records C1 test failures that are not caused by the change under
test. It keeps first failures visible after a green rerun, so instability is
measured instead of erased. Policy reason: a rerun that turns green proves the
test can pass, not that the failure was harmless.

## Rules

1. Record every C1 failure that is unrelated to the PR diff, the first time it
   happens. Rerun the failed job at most once. Keep the first failure in this
   ledger even when the rerun passes.
2. A failure caused by the change itself is not a flake. Fix the change and do
   not record it here.
3. Classify each entry:
   - **test** — a named test failed and passed again on the same head without a
     code change.
   - **infra** — the lane failed before or around tests for an environmental
     reason: port in use, simulator or runner contention, cancelled job,
     unavailable service.
   - **unknown** — the log does not identify the failing test or cause.
4. Count per lane. The denominator is the number of runs that actually
   executed that lane, not all C1 runs. Lanes:
   - `scope` — C1 change scope and documentation checks.
   - `engine` — C1 builds and regular regressions; name the failing step.
   - `process` — C1 local interruption and offline restart.
   - `local` — a C1-equivalent run on the shared Mac outside GitHub Actions.
5. When the same test ID appears a second time within the last 100 executions
   of its lane, open a GitHub issue for it and link the issue here.
6. No freeze threshold yet. Set one after each lane has enough recorded runs to
   give a meaningful rate.
7. Local runs on the shared Mac must wait until
   `~/GitHubRunners/.heavy-ci.link` is absent. A local run that overlaps a CI
   heavy job causes infra failures in both.

## Entries

| Date (UTC) | Lane / step | Test ID | Run, attempt | Runner | Head | First result | Rerun | Class | Notes |
|---|---|---|---|---|---|---|---|---|---|
| 2026-11-22 | engine / Preflight local fixtures | `scripts/path-c` fixture preflight | [45040897461](https://github.com/austery/legado/actions/runs/45040897461) #1 | legado-macmini-local | `c943e500e` | `OSError: [Errno 48] Address already in use` | #2 success | infra | Port contention on the shared Mac. |
| 2026-11-22 | engine / Run native Swift product, interruption and offline restart regressions | unknown | [45042743398](https://github.com/austery/legado/actions/runs/45042743398) #1 (push to `native-reader`) | legado-macmini-local | `483b91ba8` | `process_interruption_regression.py` exited non-zero | not rerun | unknown | The next `native-reader` push run ([45053870676](https://github.com/austery/legado/actions/runs/45053870676), `d2ede7e99`) passed. No artifact retained. |
| 2026-11-22 | engine / Run Kotlin Native regression suites | unknown | [45059652614](https://github.com/austery/legado/actions/runs/45059652614) #1 | legado-macmini-local | `ea4243209` | Gradle Kotlin/Native test task failed | #2 success | unknown | No artifact retained; the failing test ID was not captured. |
| 2026-11-30 | engine / Run Kotlin Native regression suites | fixture server | [46347878419](https://github.com/austery/legado/actions/runs/46347878419) #1 | legado-macmini-local | `c28016513` | `OSError: [Errno 48] Address already in use` | #2 success | infra | Caused by an agent's local validation run that overlapped this job without waiting for the heavy-CI lock. Rule 7 added. |
| 2026-11-30 | local / `kotlin_native_ci.py` | `io.legado.app.data.NativeShelfNativeIntegrationTest.failedBatchMembershipAndGroupDeletionRollBackEveryWrittenRelationship` | local, branch `claude/r1-upstream-clients` | shared Mac (local) | `b39b575ba` | `SQLiteException: database is locked` | local rerun after the lock was free: pass | infra | Overlapped CI run 46347878419 on the same Mac. Watch this test: a second occurrence in any lane opens an issue. |
| 2026-12-07 | local / `scripts/path-c` unittest | `test_native_product_ci.NativeProductGateTest.test_occupied_reading_port_is_not_reused_or_terminated` | local, branch `claude/w-convention-wiring` | shared Mac (local) | `e96688467` | `OSError` binding 127.0.0.1:18769 | local rerun after the lock was free: pass | infra | Overlapped CI heavy job [47722516776](https://github.com/austery/legado/actions/runs/47722516776), whose fixture server held the port. Rule 7 was not followed. |
| 2026-12-07 | engine / Run native Swift product, interruption and offline restart regressions | unknown | [47722516776](https://github.com/austery/legado/actions/runs/47722516776) #1 (#157 upstream sync) | legado-macmini-local | see run | `xcodebuild test-without-building` exited non-zero | not rerun yet | unknown | A local `scripts/path-c` unittest run (row above) overlapped this job on the same Mac; interference is possible but not shown. Decide after a rerun on the same head. |

Not flakes (excluded): run 46696145836 (#153) failed on a real test bug, which was
fixed in `2d383ab10`. Runs 46387282922, 46388267041 and 46390024720 (#152
upstream integration) were followed by code fixes on new heads.
