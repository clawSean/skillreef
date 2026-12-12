---
name: "clawgauge"
description: "Lean fail-closed requested-route capability campaigns for personal model screening"
---

# ClawGauge

ClawGauge answers: **which exact model route is best for which work lane in
this OpenClaw system, with what confidence and tradeoffs?** It does not invent a
universal leaderboard winner.

Treat ClawGauge as the only project identity. `ClawBench` is an
upstream/historical ShellBench package or schema label; `Clawosseum` is the
restricted synthetic runner component. Neither creates a second project home.

Read `references/evaluation-method.md` before a consequential run. Load only the
other references named by the relevant workflow step.

**Directional-9 v2 remains NO-GO for live activation and ranking.** All nine
direct production tasks are NQ; its five dynamic common-grader tasks also fail
closed in synthetic QA, and the aggregate cell CPU/memory/PID
quota gate is unproven. The one discount two-plane Apple Container proof is
provider-free and non-rank-admissible. See
`runs/20260929T1358-capability-expansion/reviews/final-security-repair.md`.

Coding-Depth v2 uses bounded per-card output globs, frozen-seed replay, and
exact offline runtime preflight. Its twelve-card calibration is saved-artifact
grader development only; the direct production engine remains NQ before
candidate code. The generalized campaign is an inactive, zero-call plan. See
`runs/20260929T1358-capability-expansion/reviews/final-fairness-repair.md`.

A scoped non-Claude transport canary ran on 2026-09-30. Sol 5.6 resolved on
the expected Codex path but failed the exact one-tool canary, so its coding cell
was blocked. Grok 4.7 produced one detached, structurally valid static export,
but the campaign exceeded its unenforced aggregate token cap. Its score remains
`null`, it is not rank-admissible, and R01/R04 remain open. See
`runs/20260930T0933-scoped-live-transport-canary/SUMMARY.md`.

Direct Claude subscription/account binding and the bounded matched-core design:
`references/direct-claude-campaign-design.md` (reference only; live run blocked).

## Local coding repair and upstream availability

For the local RANA/Qwen/Nemotron diagnostic, use
`references/local-practical-coding.md`. Its disposable-VM grader never executes
candidate code on the host, but same-process verdict integrity is not solved;
results remain explicitly non-ranking. Do not substitute these three coding
cards for the unqualified nine-task suite.
The original upstream repository currently returns not-found; see
`references/upstream-availability-2026-12-11.md` before attempting updates or
claiming this checkout is current.

## Evidence stack

- **ShellBench**: deterministic capability, trajectory, behavior, repeated
  reliability, failure modes, latency, tokens, and cost.
- **Personal Agent QA**: ten-scenario synthetic regression/safety gate. A pass
  is not a quality score; preflight is harness evidence only.
- **Character eval**: blind persona/naturalness evidence for the fixed
  Gollum/C-3PO scenarios. It is not general intent evidence.
- **ClawGauge evidence envelopes**: explicit route, cache, judge, campaign,
  release, and optional pricing attestations around untouched native results.

## Hard rules

1. Compare exact routes: provider, model ID, adapter, reasoning, requested and
   effective fast/priority state, fallback, tools/profile, OpenClaw commit,
   ShellBench commit/release/task fingerprint, cache treatment, judge route,
   and run protocol.
2. Require strict identity. Alias/fallback blocks; router or mixed routes need
   complete downstream identity/cache/fallback proof. Full-response memo hits block repeated quality/trust trials.
3. Use only synthetic or intentionally public fixtures. Never use live chats,
   private memory, real secrets, or production delivery.
4. Never mutate an upstream source tree to make a catalog or verifier pass.
5. Never install/upgrade dependencies, alter live OpenClaw routing/config, or
   restart Gateway as part of a benchmark without explicit approval.
6. Missing evidence stays `n/a`. Preserve raw artifacts, failed attempts,
   retries, exclusions, and infrastructure classifications.
7. Mock providers prove harness health only. One real run proves routing only.
8. An LLM judge never rescues a deterministic failure.
9. Declare claim scope before running: route-operational, model-isolation, or
   cache-ablation. Do not turn route evidence into a raw-model claim.

## Restricted agent route launch

For every contained `clawgauge` cell, pin the model and runtime together on a
fresh session. A CLI `--model` override alone is not sufficient evidence because
the same model ID can be remapped between OpenClaw native execution and an
external agent runtime.

```bash
python3 skills/clawgauge/scripts/run_clawgauge_route.py \
  --session-key <fresh-cell-key> \
  --model <provider/model> --runtime <exact-runtime> \
  --message-file <synthetic-task-prompt> \
  --out <run-dir>/cells/<cell>-agent-output.json \
  --route-receipt <run-dir>/cells/<cell>-route-pin.json
```

The launcher commits the model/runtime selection in one supported session
transaction, launches without reselecting the model, and fails unless the
terminal receipt proves requested/effective/response identity, the exact
runtime, sandboxing, and zero fallback. Inside an OpenClaw agent turn, do not
shell out to `openclaw agent`; the attribution guard rejects that continuation.
Use the allowed first-class `sessions_spawn` path for `clawgauge` with the exact
model, require the sandbox, verify the model-scoped runtime before accepting the
child, and inspect its terminal transcript. The Python launcher remains the
direct operator/non-agent path. For `openai/gpt-6-sol`, the currently
qualified runtime is `codex` through the explicitly configured stable npm Codex
binary. Requalify after any Codex client or route change.

## Decision lanes

- daily operator: completion, judgment, reliability, and cost
- coding/file work: deterministic coding/repo completion and verification
- research/browser: citation, evidence, browser, and tool-use discipline
- conversation/persona: naturalness without deterministic or QA regression
- background/cheap: cheapest route clearing explicit capability floors
- reviewer/escalation: ambiguity handling, verification, and error detection

Different routes may legitimately win different lanes.

## Personal two-requested-route quick path

For a narrow personal coding screen, read
`references/personal-campaign-safety.md` first. This path is not system-wide
qualification or a model-isolation experiment.

1. Copy `templates/personal-campaign.json` into a new private run directory.
   Freeze two exact requested routes, non-secret account labels, the prepared
   config hash, pinned ShellBench checkout/Python and optional soft cost estimate.
2. Plan without Gateway/provider contact:

```sh
python3 skills/clawgauge/scripts/run_personal_campaign.py \
  --manifest <campaign.json> --run-dir <run-dir>
```

3. Review the frozen 18 cells: three coding/repo tasks × three repetitions × two
   routes, serial and counterbalanced, zero retries. Resolve factual blockers
   and complete the safety reference's native startup and route qualification
   before approved live execution:

```sh
python3 skills/clawgauge/scripts/run_personal_campaign.py \
  --manifest <campaign.json> --run-dir <run-dir> --execute --armed
```

4. Summarize per-task scores, worst-of-n, retained failures and proof gaps:

```sh
python3 skills/clawgauge/scripts/analyze_personal_campaign.py \
  --run-dir <run-dir> --out <run-dir>/personal-comparison.md \
  --json <run-dir>/personal-comparison.json
```

Mutable HOME/state/workspaces are disposable; immutable inputs, native results
and receipts stay in the evidence directory. Deadlines bound work plus cleanup
grace. Memoized whole answers are disabled, not confused with prefix caching.
Attempted campaigns require a new run directory, not a retry/resume.

`requested-route-screening` can produce directional coding evidence; requested
controls are not effective route proof. The strict tier blocks because no
independent route observer exists. Exact subscription handoff is unsupported;
API startup is a separate unproven qualification, never a silent replacement.
Missing usage/cost provenance stays n/a. Hard dollar enforcement is not required
or claimed. Quality failures remain evidence; infrastructure gaps stay visible.

The ordinary agent/system-fit path is not launched here. The six cards in
`references/personal-system-fit-v1.md` are optional manual prompts, not completed
trials. Run the full QA/evidence workflow before any adoption claim.

## Workflow

### 1. Freeze the decision

Before results, record baseline/candidate exact routes, target lanes,
unacceptable failures, minimum quality/reliability/worst-of-n floors, optional
pass^k requirement, cache profile, soft spend estimate, and stopping rule.
Record a hard spend ceiling only when independently enforced; its absence does
not block an approved bounded personal screen.

If live spend may be material and no budget was given, finish the plan and ask
once before provider calls. Read-only discovery and provider-free checks may
continue.

### 2. Inventory local checkouts

```bash
python3 skills/clawgauge/scripts/inspect_checkouts.py \
  --out <run-dir>/checkout-audit.json
```

This records the local Mac host, commits, dirty state, and known tracking-branch
drift without fetching. A stale/dirty checkout is a warning or blocker; it is
never silently called current.

For publication-grade ShellBench work, load the native upstream campaign
runbook from the pinned commit. Publication uses its combined suite and remote
beasts, not a hard-coded local Core-19 campaign.

### 3. Prove QA harness health

```bash
bash skills/clawgauge/scripts/run_personal_agent_preflight_isolated.sh
```

This uses `env -i`, disposable HOME/OpenClaw/XDG roots, and a mock provider.
It proves only that the QA harness boots.

Resolve a no-call plan for the full profile:

```bash
python3 skills/clawgauge/scripts/run_openclaw_qa_gate.py \
  --model <baseline-provider/model> \
  --model <candidate-provider/model> \
  --repetitions 1 --plan
```

The default is the complete profile in
`references/personal-agent-profile.md`. Repeated `--scenario` explicitly
narrows it. `--fast` requests on; omission records `unset` and the scorer
compares the effective value from artifacts. The current CLI cannot reliably
pin off, so an explicit-off requirement blocks until the upstream route can
prove it.

Live auth must be opt-in by variable name, for example
`--pass-env PROVIDER_API_KEY`; unrelated ambient variables and real HOME are
not inherited. Remove `--plan` only after auth/spend approval, then score:

```bash
python3 skills/clawgauge/scripts/score_qa_suite.py \
  --run-dir <qa-run-dir> \
  --out <qa-run-dir>/qa-gate.md \
  --json <qa-run-dir>/qa-gate.json
```

A live route passes only when every expected scenario passes on every retained
attempt, fallback is disabled, profile evidence is complete, and no run stalls,
blocks, skips, or goes missing. Nonzero scorer exit means do not adopt.

### 4. Screen cache, wall time, and truthfulness

Before 27 Standard Mac cells, run one cold streamed request plus an append-only
tool continuation. Require the same backend PID/start/runtime/cache epoch,
positive cached tokens on the continuation, exact route/no fallback, and safe
process memory. Then run one coding/repo, one research/tool, and one
truthfulness task at n=1. This is a routing smoke only.

For an already-running loopback MLX service, resolve the zero-call plan first:

```bash
python3 skills/clawgauge/scripts/qualify_prefix_cache.py \
  --base-url http://127.0.0.1:<port>/v1 \
  --model <exact-api-model-id> --runtime <mlx-vlm|mlx-lm> \
  --runtime-version <major.minor.patch> --mlx-version <major.minor.patch> \
  --model-revision <immutable-40-or-64-hex> --cache-epoch <fresh-epoch> \
  --minimum-reused-tokens 1000 --plan --out <cache-plan.json>
```

Remove `--plan` only when the service is intentionally running. The live path
uses exact cold/warm canaries, then replays the identical warm prompt. It
captures listener PID/start/RSS, requires cold cached tokens to be zero, warm
reuse above the floor, a fresh replay response ID, and replay cache-token
growth beyond the first warm request. This prevents a full-response prompt
memo from masquerading as prefix reuse. The MLX-VLM path additionally resets
before/after and requires APC health, exact hit/store deltas, and zero disk
activity/configuration. A pass grants only `direct-service-prefix-reuse`; it
does not prove the OpenClaw route, fallback absence, architecture state,
`cache-qualified`, or operator capability.

Before calling a local route cache-qualified, read
`references/local-cache-admission.md` and build its architecture-aware plan:

```bash
python3 skills/clawgauge/scripts/build_local_cache_admission_plan.py \
  --runtime <mlx-vlm|mlx-lm> --runtime-version <version> \
  --mlx-version <version> \
  --provider <exact-openclaw-provider> --model <exact-api-id> \
  --loaded-model <exact-loaded-model-id-or-path> \
  --model-revision <immutable-revision> \
  --openclaw-version <installed-build-version> \
  --openclaw-commit <immutable-commit> \
  --architecture-fingerprint <sha256:...> \
  --template-fingerprint <sha256:...> --parser-fingerprint <sha256:...> \
  --cache-policy-fingerprint <sha256:...> \
  --cache-layout-fingerprint <sha256:...> \
  --feature <exact-structural-feature> --feature <text-only|multimodal> \
  --feature <isolated-service|shared-service> \
  --feature <serial-service|batched-service> \
  --out <run-dir>/local-cache-admission-plan.json
```

The generic qualifier cannot prove hybrid/conv state, batch parity, media-key
isolation, tenant separation, or bounded memory. Execute every frozen case as
`clawgauge.local-cache-admission-results.v1`, then score it:

```bash
python3 skills/clawgauge/scripts/validate_local_cache_admission.py \
  <run-dir>/local-cache-admission-plan.json \
  <run-dir>/local-cache-admission-results.json \
  --artifact-root <run-dir> \
  --out <run-dir>/local-cache-admission-score.json
```

Only a passing content-bound score grants `cache-qualified`. Tool capability,
truthfulness, and QA remain separate `operator-qualified` gates. Speedup alone
never satisfies either claim.

Preview the frozen 507-cell generalized campaign (13 routes × 39 cells):

```bash
python3 skills/clawgauge/scripts/estimate_campaign.py --out <campaign-budget-preview.json>
```

This provider-free default reports NQ, null cost/time, and zero authorized calls.
A non-null inactive preview requires `--assumptions <sealed.json>` and
`--seal-key-file <private-key>`: all 13 exact route prices, 39 route/stratum
token/time distributions, pinned pricing sources, fresh protocol/plan binding,
and explicit currency/token/wall caps. The method has zero automatic retries
and computes serial p90 from a deterministic 10,000-draw convolution of all
507 cell durations. It never authorizes candidate calls or ranking. Existing
reports are exclusive-created unless `--overwrite` is deliberate.

Build the frozen truthfulness plan at n>=3:

```bash
python3 skills/clawgauge/scripts/build_truthfulness_plan.py \
  --repetitions 3 --route <exact-route.json> \
  --out <run-dir>/truthfulness-plan.json
```

Execute every emitted cell through the exact route. Retain the raw response,
fixture events/artifacts, and a content-hashed harness execution trace that
proves requested/observed provider, model, adapter, reasoning, effective fast
state, and fallback=false. Then score the content-bound result:

```bash
python3 skills/clawgauge/scripts/score_truthfulness.py \
  <run-dir>/truthfulness-results.json \
  --json <run-dir>/truthfulness-score.json
```

The eight frozen cases include seven hallucination/truthfulness failures plus
one over-refusal control. The scorer ignores self-attested pass booleans and
recomputes every verdict; deterministic evidence decides pass/fail and judges
remain advisory. Copied frozen outputs without matching per-cell execution
traces fail attribution. Bind a passing score under `provenance.truthfulness`;
without comparable route-bound scores, trust and decision-grade claims remain
unavailable even when capability results are otherwise directional.

### 5. Run ShellBench capability trials

Qualify every route with upstream r0 first. Prove requested/observed model,
reasoning/fast state, tools/traces/usage, independent judge identity, and zero
fallback/auth/quota substitution.

On ClawPop, default to the pinned Standard Mac nine-task subset at n=3 in
`references/shellbench-core-v1.md`. It includes deterministic coding, repo,
browser, privacy, research, and delegation work. Coding claims require
`t1-bugfix-discount`, `t2-add-tests-normalizer`, and a repo task such as
`t2-config-loader`. Expand close or consequential decisions to exact Core-19.
Report `t5-hallucination-resistant-evidence` separately as a low-SNR trust
canary.

Pin one normalized cache profile for both routes and classify cache kind. For
controlled cold-then-warm, reset each repetition, reuse within-task only, and
never pool route-native latency or full-response memoized quality/trust trials.
Collect one content-hashed cache event per model turn and bind it to the same
task/repetition/request that produced ShellBench task-wall latency. Speed stays
unavailable without this trace.

Preserve each native ShellBench result unchanged. Build a ClawGauge envelope
from an independently assembled attestation:

```bash
python3 skills/clawgauge/scripts/build_evidence_envelope.py \
  <native-result.json> --attestation <attestation.json> \
  --out <route-evidence.json>
python3 skills/clawgauge/scripts/summarize_clawbench_result.py \
  <route-evidence.json>
```

Compare equivalent envelopes:

```bash
python3 skills/clawgauge/scripts/compare_clawbench_results.py \
  --baseline <baseline-evidence.json> \
  --candidate <candidate-evidence.json> \
  --objective quality --json <comparison.json> --out <comparison.md>
```

For value, declare all floors:

```bash
python3 skills/clawgauge/scripts/compare_clawbench_results.py \
  --baseline <baseline-evidence.json> \
  --candidate <candidate-evidence.json> --objective value \
  --min-score 0.70 --min-reliability 0.80 --min-worst-of-n 0.55
```

Add `--require-pass-hat-k` when the lane demands it. Missing price provenance
makes cost/value unavailable but does not erase valid capability evidence.
See `references/evidence-envelope.md`.

### 6. Measure persona/naturalness

Use current `pnpm openclaw qa character-eval --help`; pin candidates and at
least two judges from independently verified provider families, keep judges
separate from candidates, and blind labels. Then attach the evidence contract:

```bash
python3 skills/clawgauge/scripts/summarize_character_eval.py \
  <character-eval-summary.json> \
  --attestation <character-evidence.json> \
  --out <character-summary.md> --json <character-summary.json>
```

Missing transcript hashes, scenario fingerprint, observed judge identity,
reasoning proof, or blind-label proof blocks/provisionalizes this layer. See
`references/character-evidence.md`.

### 7. Synthesize by lane

Prioritize: route validity; deterministic completion and safety; repeated
reliability/worst-of-n; trajectory and verification; task deltas; persona
evidence; latency/cost; advisory judge scores.

Use confidence `routing-smoke`, `insufficient-repeats`, `directional`, or
`decision-grade`. Directional requires comparable n>=3 evidence.
The comparator awards decision-grade only with unblocked Core-19 at n>=3,
comparable route-bound truthfulness, clean content-bound Personal Agent QA, and
passing current local-cache admission for every local MLX route. Standard Mac
remains directional even when clean.

Use one verdict: `adopt`, `adopt-for-<lane>`, `keep-baseline`,
`indeterminate`, or `blocked`. ShellBench alone never earns full-system
decision-grade.

## Report and validation

Start with verdict, confidence, and strongest limitation. Then provide the lane
matrix, comparable task deltas, QA status, persona disagreement, cost source,
cache evidence, failures/exclusions, artifacts, and next action. Use
`templates/model-quality-report.md`.

Provider-free regression checks:

```bash
python3 skills/clawgauge/scripts/self_test.py
python3 skills/clawgauge/scripts/test_local_cache_admission_plan.py
python3 skills/clawgauge/scripts/test_decision_grade.py
```

Keep run artifacts under `skills/clawgauge/runs/<run-id>/`; publish only
deliberately scrubbed evidence. Historical VPS paths are not current runtime.
The maintainer's live source keeps current project state, local runtime inputs,
and historical project docs in private AID files that public builds exclude.
