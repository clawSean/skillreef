# ClawGauge suite expansion — 2026-09-29

## Decision

The 2026-09-29 three-task campaign was ClawGauge’s bounded quick screen, not the Standard Mac directional suite and not ShellBench Core v1. Keep it as route/smoke evidence; do not use it for an overall-model winner claim.

The next comparison should use the now-frozen upstream-derived **Standard Mac nine-task suite at n=3**. Keep the six Core-40 readmission candidates in a separate repair-and-pilot pack; do not silently expand the default suite.

## Verified baseline

- The three-task 2026-09-29 campaign remains a bounded quick screen.
- The canonical Clawosseum runtime now implements all nine Standard Mac tasks, with 26 candidate-visible fixture files and 11 external grader files.
- `tasks/directional-9.json` freezes exact prompts, the ShellBench source pin, file hashes, service declarations, deterministic components, and trajectory components.
- Provider-free validation proves every untouched seed fails, every reference solution passes, and both local services reach `/health`.
- The cited-research grader was hardened before model use after the upstream verifier incorrectly passed the untouched seed by reading bundled source articles.
- Pinned ShellBench Core v1 has 19 tasks across five tiers and six families: tools, coding, repo, browser, multi-tool, and adversarial.
- Upstream selected those 19 from a 40-task development pool, excluding nine ceiling tasks, nine low-signal/noisy tasks, and three ranking-inconsistent tasks.
- The normalizer verifier makes `tests/test_normalizer.py` an all-or-nothing gate. Four otherwise passing Sol suites used the repository root; one additional Sol 6 suite had an over-strict failing assertion. Useful diagnostic evidence, but too concentrated for a general rank.

## Suite ladder

### 1. Smoke-3

Three tasks at n=1–3. Use only for route qualification, sandbox/tool proof, and cheap regression detection. Required report label: `quick-screen`.

### 2. Directional-9 — recommended next build

The complete ClawGauge Standard Mac subset is now frozen in Clawosseum:

1. `t1-bugfix-discount` (present)
2. `t1-fs-quick-note`
3. `t2-add-tests-normalizer` (present)
4. `t2-config-loader` (present)
5. `t2-priv-redact-doc`
6. `t3-web-research-and-cite`
7. `t4-cross-repo-migration`
8. `t4-delegation-repair`
9. `t4-browser-research-and-code`

At n=3 this is 27 cells/model, or 108 cells for four models. It spans coding, repo work, file/tools, privacy, synthetic local-web research, browser work, and delegation. Report it as directional evidence.

### 3. Core-19

Run exact pinned ShellBench Core v1 at n=3: 57 cells/model, or 228 for four models. Preserve upstream IDs, assets, fingerprints, and trace scoring. Use it for consequential routing decisions or external claims.

### 4. Coding-depth pack

The 2026-09-29 research, three Sol reviews, Claude Foreman audit, and Think Tank beta superseded this initial sketch. The canonical design is [Coding Depth + OpenClaw Agent Fit v1](coding-depth-and-agent-fit-v1.md): prove an additive grader v2 first, use a six-card no-rank development pilot, then freeze 12 private tasks across the same six families. V1 blocks language by family with one Python and one TypeScript task per family; Go/Rust wait for a larger v2 bank. Coding, OpenClaw system fit, and real longitudinal continuity remain separate evidence planes.

The current Directional-9 grader is Python-specific and treats every non-trajectory component as a hard gate; it cannot host the proposed partial-credit/multi-language pack unchanged. Browser/delegation trajectory weight can also be unreachable under the restricted runner while the default threshold still permits a technical pass. Treat those conditions as harness applicability, expose component scores, and do not interpret a capped pass as complete tool behavior.

## Task and verifier design

- **ShellBench:** immutable task IDs, completion + trajectory + behavior scoring, pass^k, worst-of-n, bootstrap intervals, failure taxonomy, and SNR-based retirement.
- **Harbor / Terminal-Bench 4.0:** current versioned benchmark built on Harbor; agent/verifier separation, semantic dataset versions, oracle/no-op checks, calibrated resources, continuous task repair, and retirement of saturated or contaminated tasks. Terminal-Bench 2.x is historical context, not the current target.
- **SWE-bench Verified:** pinned real-repo commits, issue-style prompts, `PASS_TO_PASS` regression checks plus `FAIL_TO_PASS` required fixes.
- **SWE-smith:** controlled LM/procedural/PR-mirroring mutations retained when they turn previously passing repository tests into `FAIL_TO_PASS` failures. SWE-smith exposes those failing tests to the agent; ClawGauge must add its own external holdout grader rather than calling SWE-smith tests hidden.
- **Aider Polyglot:** multi-language coverage and empirical selection for difficulty/headroom.

Every task bundle must pin prompt/task version, repository commit, image digest, route/adapter/reasoning controls, budgets, deterministic grader, oracle, provenance date, and contamination status. Keep hidden tests, expected values, and mutation operators outside the agent-writable workspace. If an exact path is intended, state or score it separately.

### Test-authoring score

Replace the single binary gate with predeclared components: hidden functional/boundary checks; weighted hidden mutation score; clean-baseline and regression behavior; and repository-layout compliance as a separate subscore. Start with 10–20 manually validated non-equivalent mutants rather than two visible mutants.

## Reporting

Primary quality report: per-family macro score; per-task deterministic completion/partial credit; n=3 mean, pass^3, and worst-of-3; bootstrap interval and paired deltas; failure modes and trace diagnostics.

Efficiency report, separate from rank: median/p95 wall time, timeout/tool-error rates, tool calls, tokens, cache evidence, and provider-reported cost when available. Do not force a winner when confidence intervals overlap; expand close candidates to n=6 under the frozen protocol. Keep low-SNR adversarial tasks as trust canaries.

## Maintenance

- Pilot new tasks across strong and weaker routes before promotion.
- The 21-task Core-40 exclusion audit lives in `runs/20260929T0910-suite-expansion-audit/`: six concepts are repair-and-pilot candidates, seven are separate canaries, and eight remain redesign/no-readmit.
- Retire or demote universal passes/failures and unstable graders.
- Require positive discrimination and stable verifier behavior.
- Keep private holdout/perturbed variants; never tune after candidate results.
- Rotate some tasks while retaining longitudinal anchors.
- Requalify after material OpenClaw, agent, runtime, or provider changes.

## Primary sources

- ShellBench Core v1 README: https://github.com/openclaw/shellbench/blob/884dd1bb55112c93292e1633081d62504ba49905/README.md
- ShellBench manifest: https://github.com/openclaw/shellbench/blob/884dd1bb55112c93292e1633081d62504ba49905/tasks-public/MANIFEST.yaml
- ClawGauge Standard Mac/Core pin: https://github.com/clawSean/clawgauge/blob/2d58480b830e791b547331d81914ad7464a17380/references/shellbench-core-v1.md
- Terminal-Bench 4.0: https://www.tbench.ai/news/terminal-bench-4-0
- Terminal-Bench repository: https://github.com/harbor-framework/terminal-bench
- Harbor: https://github.com/harbor-framework/harbor
- SWE-bench: https://github.com/SWE-bench/SWE-bench
- SWE-smith: https://github.com/SWE-bench/SWE-smith
- Aider Polyglot: https://github.com/Aider-AI/polyglot-benchmark
