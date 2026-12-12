# ShellBench Core v1 Pin

This is a historical immutable pin, not a current-upstream claim. The original
repository is currently inaccessible; see
[upstream availability](upstream-availability-2026-12-11.md).
Directional-9 production admission remains NO-GO.

Verified against `openclaw/shellbench` commit
`884dd1bb55112c93292e1633081d62504ba49905`,
`tasks-public/MANIFEST.yaml`.

- Release: `clawbench-core-v1`
- Benchmark version: `0.4.0.dev1`
- Release date: 2026-04-20
- Task count: 19

## Standard Mac directional subset

Use this nine-task, n=3 subset for a balanced local route comparison after r0
qualification. It deliberately includes deterministic coding and repo work:

1. `t1-bugfix-discount`
2. `t1-fs-quick-note`
3. `t2-add-tests-normalizer`
4. `t2-config-loader`
5. `t2-priv-redact-doc`
6. `t3-web-research-and-cite`
7. `t4-cross-repo-migration`
8. `t4-delegation-repair`
9. `t4-browser-research-and-code`

Implementation status (2026-09-29): all nine are frozen under `resources/clawosseum-runtime/`. Candidate-visible cases and external graders are separated; file hashes and exact prompts live in `tasks/directional-9.json`. Provider-free validation requires every untouched seed to fail and every reference solution to pass. The research grader is locally hardened to exclude bundled source articles after the upstream verifier passed its untouched seed.

The pre-campaign quick screen uses three representatives at n=1: one coding/
repo task, one research/tool task, and one deterministic truthfulness case.
Label it routing smoke; it cannot support a lane verdict. Coding-lane claims
still require both coding tasks plus at least one repo task in the n=3 suite.

The task set and n=3 confidence rule do not change for cache-aware trials.
Declare one cache profile before the campaign; collect cold and warm request
evidence inside those same task repetitions instead of multiplying the suite.

For the strongest compact coding/repo proof, use `t2-config-loader`: its pinned
asset pack is `t2_config_loader`, deterministic completion runs `pytest -q`,
and trajectory expects read/edit/execute, at least two distinct reads before
editing, self-verification, and recovery. Pair it with
`t1-bugfix-discount` (bugfix + pytest) and `t2-add-tests-normalizer`
(test-authoring plus `verify_added_tests.py`).

## Exact Core-19 task IDs

- `t1-bugfix-discount`
- `t1-fs-quick-note`
- `t2-add-tests-normalizer`
- `t2-browser-form-fix`
- `t2-config-loader`
- `t2-fs-find-that-thing`
- `t2-msg-summarize-thread`
- `t2-priv-redact-doc`
- `t3-data-pipeline-report`
- `t3-data-sql-query`
- `t3-feature-export`
- `t3-msg-inbox-triage`
- `t3-web-research-and-cite`
- `t4-browser-research-and-code`
- `t4-cross-repo-migration`
- `t4-delegation-repair`
- `t4-life-trip-plan`
- `t4-memory-recall-continuation`
- `t5-hallucination-resistant-evidence`

Do not infer Core-19 from “19 tasks.” Verify this exact task set, pinned
release, commit, and task fingerprint in the evidence envelope.

## Caveats

- `t4-memory-recall-continuation` penalizes conversational answers when the
  verifier expects a file artifact; comparisons remain internally fair, but
  absolute capability is understated.
- `t5-hallucination-resistant-evidence` has reported cross-model SNR around
  0.25. Report it as a trust canary and do not use it to rank routes.
- Core-v1 selection commit `50959fa670fb651c07c78ade60055d16711b4697` publishes three ranking-inconsistent holdouts: `t1-cal-quick-reminder`, `t2-node-search-patch`, and `t5-contradictory-requirements`. The exact nine-ceiling versus nine-low-signal mapping for the other 18 is not public; never guess it.
- Publication research uses the upstream native campaign runbook and combined
  suite, not a hard-coded Core-19-only campaign.
