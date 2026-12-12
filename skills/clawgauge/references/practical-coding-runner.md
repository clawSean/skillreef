# Practical coding runner

Updated: 2026-10-01 by the contributor

## Current execution boundary (2026-12-11)

Candidate execution now uses the pinned disposable Apple Container adapter,
not the host subprocess described in historical records below. There is no
host fallback. The new direct-local diagnostic and its explicit integrity
limitations are documented in [local practical coding](local-practical-coding.md).
Historical scores/receipts are unchanged. Expanded nine-task qualification
remains open; the practical lane is not a substitute for it.

## Purpose

This lane answers a narrow internal question: how do exact model routes perform
on the same frozen synthetic coding repairs when each route gets one bounded,
one-shot response? It deliberately avoids the audit-grade public leaderboard
work that is not needed yet.

The active subscription adapter is `scripts/run_oauth_coding_pilot.py`; its frozen
manifest is `templates/practical-coding-sol6-oauth.json`; it uses the versioned,
contract-corrected `resources/clawosseum-runtime/tasks/coding-depth-practical-v1.json`. The earlier
`scripts/run_practical_coding_pilot.py` direct-API path is retained for historical
evidence and loopback tests, but real provider execution/preflight is disabled.

## What it does

- Sends only the public/synthetic Coding-Depth task prompt and source files.
- Calls exact direct-provider model IDs; there is no fallback list.
- Requests a provider-level `max_output_tokens` and treats any observed breach
  as NQ; the xAI result below proves that parameter is not itself a hard budget.
- Reserves a conservative input upper bound, maximum output, estimated cost,
  grader time, and wall time before the campaign and before every call.
- Runs each provider request in a killable child process with a parent-enforced
  deadline, serializes calls, and performs zero automatic retries.
- Requests `store=false`, low reasoning effort, and strict JSON output.
- Accepts only a detached JSON map of allowlisted changed files, overlays those
  files onto the hash-pinned public case, and grades the reconstructed case.
- Runs the existing hidden external verifier in a separate subprocess whose
  environment contains no provider credentials.
- Records observed/reasoning tokens, elapsed time, pricing-based estimated cost,
  and provider-reported cost when the response exposes it. Independent billed
  cost remains null without billing-system evidence.

A provider/network error with untrusted or missing usage stops the campaign; it
does not retry or continue spending. A route mismatch, usage inconsistency, cap
breach, or grader infrastructure failure also stops fail-closed.

## Current pilot

Two direct API routes:

- `gpt-5.5` through OpenAI Responses
- `grok-4.7` through xAI Responses

Three pre-registered Python cards:

- `cd-lr-py-exception-cycle`
- `cd-fa-py-idempotency`
- `cd-xr-py-tenant-bulk-auth`

One fresh attempt per route/card produces six matched cells. The pre-call
reservation is 106,906 tokens and $0.908699 against campaign ceilings of
110,000 tokens and $1.00. Each request asks for at most 6,144 output tokens;
that is an admission assumption, not a trusted hard provider ceiling.

Pricing pinned for this pilot on 2026-09-30:

- OpenAI GPT-5.5: $5/M input, $0.50/M cached input, $30/M output.
  Source: https://developers.openai.com/api/docs/models/gpt-5.5
- xAI Grok 4.7: $2/M input, $0.50/M cached input, $6/M output.
  Source: https://docs.x.ai/developers/models/grok-4.7

Re-verify pricing before reusing the manifest later.

## Commands

The pilot pins the calibrated Python 3.13 + pytest interpreter at
`~/projects/shellbench/.venv/bin/python`; the host's default Python 3.9
is not qualified for these graders.

Plan only; no network:

`~/projects/shellbench/.venv/bin/python scripts/run_practical_coding_pilot.py --manifest templates/practical-coding-pilot.json`

Exact-route metadata preflight; zero candidate calls:

`~/projects/shellbench/.venv/bin/python scripts/run_practical_coding_pilot.py --manifest templates/practical-coding-pilot.json --preflight-only`

Live one-shot execution:

`~/projects/shellbench/.venv/bin/python scripts/run_practical_coding_pilot.py --manifest templates/practical-coding-pilot.json --execute --armed --run-dir runs/<unique-run-id>`

A route-subset diagnostic can add `--route-id <exact-route-id>`; its claim
boundary automatically says it is not a matched comparison.

The protected environment must supply `OPENAI_API_KEY` and `XAI_API_KEY`.
Keys are never written to the run directory or grader environment.

## Interpretation

This is a feasibility/signal pilot, not a reliability estimate or public rank.
A pass means the detached export passed that card's deterministic external
verifier. A failure is useful task evidence. NQ means transport, receipt, budget,
or grader infrastructure did not qualify. Do not declare an overall winner from
one attempt per card.

Research scoring, Claude routing, Core/System-Fit admission, exhaustive custody,
and public mirror synchronization remain outside this practical lane.

## First live attempt — 2026-09-30

- Matched run `20260930T2009-practical-coding-pilot` stopped on the first
  `gpt-5.5` request with HTTP 429. It made no retry, completed zero calls, and
  did not start the remaining five cells. Usage and spend are unknown.
- Route-subset run `20260930T2011-practical-coding-xai` completed one
  `grok-4.7` request, then stopped. The request echoed a 6,144-token maximum but
  reported 17,224 output tokens, including 16,726 reasoning tokens, plus 2,501
  input tokens. Provider-reported cost was `$0.106618`.
- That call also returned after 199.983 seconds despite the original 180-second
  in-process deadline. The runner now uses a killable worker; its deadline test
  proves a delayed provider process is stopped before 2.5 seconds on a one-second
  test cap.
- The detached Grok export passed all 33 deterministic exception-graph checks
  after the runner's full-public-case reconstruction bug was repaired. The live
  cell remains NQ and non-rankable because budget/deadline contracts failed.

## Current OAuth result (2026-10-01)

The exact `openai/gpt-6-sol` route ran through Codex with ChatGPT OAuth. No
API-key/pay-per-credit profile or fallback was used. Three scored cells consumed
34,254 tokens and completed inside the 80,000-token cap:

- exception cycle: pass, 33 deterministic checks;
- idempotency: pass after removing an unstated empty-message assertion;
- tenant bulk auth: pass, 33 deterministic checks.

One earlier idempotency output was preserved as transport-NQ because collector
text truncation prevented exact full-candidate custody. Structured output fixed
that transport for the scored attempt and the third cell. Campaign/canary/transport OAuth usage was about 72,069 tokens. A post-campaign
read-only OAuth review used another 53,619 tokens but timed out without a verdict;
it is disclosed, not counted as proof. Combined usage was 125,688 tokens. Dollar
cost is not guessed: metered API spend was zero and subscription billed cost is
null. Focused verification passed 14 tests (13 runner plus one contract regression);
the full suite ran 285 tests with three skips and no failures.

**Current verdict:** the corrected OAuth single-route diagnostic is complete at 3/3. It is
not a matched comparison, reliability estimate, or winner claim. A future matched
comparison may add one non-metered subscription/local route on the same three
cards; pay-per-credit API profiles remain prohibited.
