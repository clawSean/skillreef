# Direct Claude subscription: bounded matched campaign (2026-09-30)

**Status:** reference design and provider-free telemetry implementation, not a live
launcher, account proof, candidate authorization, or rank-ready protocol. The
frozen 13-route/507-slot generalized protocol is unchanged and remains NO-GO.
A 2026-10-15 review reopened direct-Claude telemetry sign-off: Claude Code's
`total_cost_usd` is a client-side estimate rather than provider or billing
evidence, and result `usage` is not whole-tree token coverage when nested
agents are possible.

## Proposal and decision

The reviewer proposed running Claude first, then, if its five-hour subscription quota
ends, truncating the other models to the same completed prefix. This is the right
quota-protection instinct only when the prefix and stop rule are frozen *before*
results exist. Post-hoc truncation can cherry-pick an easy or cheap prefix and
cannot turn incomplete blocks into matched evidence. Do **not** run the
13-route/507-slot plan on Pro.

**Recommended:** use a fixed three-card core inside matched sequential blocks.
Freeze route, task, condition, attempt count, priority order, stop rule, and
estimand before any live candidate call. A block contains every admitted route
on the same card, condition, and attempt. Run Claude first inside each block;
run comparator cells only after Claude completes validly. This protects quota
but creates a route-position confound, which must be reported. Future repeated
campaigns can counterbalance order.

The initial core is the existing score-blind Python order:

1. `cd-lr-py-exception-cycle` — localized repair;
2. `cd-fa-py-idempotency` — backward-compatible feature/API work;
3. `cd-xr-py-tenant-bulk-auth` — cross-file authorization repair.

One exact Claude model plus one exact non-metered baseline produces six scoring
cells plus two route/account canaries, with at most one Claude canary and three
Claude scoring calls. Qualify other Claude models in separately frozen campaigns
with fresh quota gates rather than letting the first model consume their shared
window.

End at the last **fully completed common block**. If Claude ends mid-cell or
mid-block, retain the diagnostic receipt, do not run/backfill the comparator for
that block, and exclude the whole block from comparison. Unrun cells have no
outcome or performance claim. One or two completed blocks support only the named
task-specific observations; all three support a fixed-core feasibility/signal
summary, not reliability or a general model ranking. Expansion requires a new,
score-blind matched block plan and owner go/no-go.

## Direct account binding: fail closed

The only acceptable Claude path is the reviewer's **direct Anthropic Claude subscription**,
not OpenRouter or an API-key fallback. The **current live route is not qualified**:
the enabled `claude-auth-router` plugin exposes `claude/*` from
`~/projects/clawSean/cli-tap-out`. Its `command` override is unset, so
`src/backend.mjs` selects the bundled `claude-auth-router.sh` (SHA-256 prefix
`ab9b5a74b5e933b496d114782005069b06201736a402468b243bbf125d445078`),
**not** `~/.local/bin/claude-auth-router.sh` (different SHA-256
`e29390433034dd9d22b5ba9ae3046dd2f8f745ab8349a2983b8f0c77ab310f00`).
The backend's `DEFAULT_ARGS` starts with `-p`, but the
router consumes `--auth-profile`/`--profile` only as its **first** argument.
Consequently the current plugin invocation falls back to the registry's mutable
`active` profile (observed as `personal` again on 2026-10-15), which is not an
explicit per-invocation personal pin or account proof. The source repo is 0.4.3
at commit `2f12c5b64d3f80bee60e951c3d261cf65c4fb77c`; its 2026-10-09 status says
the Gateway still served an older 0.4.1 handler, and the current read-only control
surface did not expose the loaded handler version. Do not use the global
`claude/*` route as a direct-subscription benchmark receipt.

A future **benchmark-only**, isolated launcher/shim must pin the reviewed router
path and digest, use a run-local registry containing only `personal`, prepend
`--auth-profile personal` *before* forwarded `-p` args, set
`CLAUDE_AUTH_ROUTER_ROTATE_ON_RATE_LIMIT=0`, pin one exact model, and reject
fallbacks, retries, resumes, alternate profiles, account rotation, and paid
Extra Usage. It must pin the actual stream-JSON, no-session-persistence, and
tool/subagent-denial arguments after offline qualification; prompt transport is
isolated stdin. Unknown options/aliases are rejected. It must not change live
global plugin/Gateway config. Build a scrubbed child environment:
remove `OPENCLAW_MCP_CURRENT_CHANNEL_ID`,
`OPENCLAW_MCP_SOURCE_REPLY_DELIVERY_MODE`, `OPENCLAW_MCP_SESSION_KEY`,
`OPENCLAW_MCP_MESSAGE_CHANNEL`, and `OPENCLAW_MCP_CURRENT_THREAD_TS` so a quota
rejection cannot call the router's `notify_source_chat()` into a source chat.
Reject any truthy `OPENCLAW_MCP_*` source-chat context, provider/API-key or
OpenRouter override, router notification variable, and hook setting; require
`ANTHROPIC_API_KEY` absent and independently observed zero notification
attempts/sends and zero hook executions. Use an isolated HOME with notifications,
hooks, Agent/Skill tools, nested agents, and session persistence disabled.
Route/account proof must record the exact router, allowlisted launcher
path/version/digest, Claude CLI version/digest, no API-key source or Extra Usage,
and zero fallback/retry/resume/rotation counts. Account-side usage credits must
be independently confirmed disabled before a pilot; the current setup-token
credentials cannot query authoritative quota because they lack `user:profile`.
These are design requirements, not an implemented launcher or canary approval.
Require an independently observed per-invocation receipt tying requested,
resolved, and response route to the same direct Anthropic model and the
personal subscription account. `validate_direct_claude_binding` checks a
receipt's shape; it does **not** create or independently attest one. Until that
observer/launcher is built and qualified, a live direct-Claude ClawGauge run is
blocked. The existing disposable-Gateway personal campaign does not support
subscription handoff and must not be repointed to an API key or OpenRouter.
The `validate_direct_claude_binding` inputs must be supplied from a verified,
cell-bound observer, not copied from an untrusted JSONL event or mutable registry.
Its current exact-argv contract omits the required stream-JSON,
no-session-persistence, and tool/subagent-denial arguments; its environment
allowlist also cannot yet express the run-local credential/profile handoff. Repair
and re-test that validator before implementing the launcher.

**Execution boundary:** OpenClaw's separate model-scoped
`agentRuntime.id="claude-cli"` path can retain an `anthropic/claude-*` model
reference, but it is **not** the installed `claude/*` router plugin. Neither path
is a qualified ClawGauge subscription launcher. `claude-cli` is not an embedded
`AgentHarness`/ClawBench adapter ID and must never be passed as one.
`scripts/personal_campaign_worker.py` currently invokes
`clawbench.harness.BenchmarkHarness` through a disposable Gateway with its
adapter pinned to `openclaw`; that path does **not** establish Claude Code CLI
subscription execution, even if a model reference or config mentions Claude.
The JSONL parser and binding validator are offline evidence utilities, not a
launcher; their `anthropic/claude-*` reference receipt is not proof that the
live `claude/*` plugin used the personal subscription. A separate, explicitly
qualified Claude-CLI execution path and independent per-invocation route/account
observation remain unimplemented; until then, this campaign's Claude
subscription cells are blocked.

## Quota, telemetry, and stop/resume

- Hard gate **between every cell and block**, reserving owner-declared five-hour
  headroom; if quota state/remaining capacity is ambiguous, do not start the
  next cell. A `five_hour` warning, limit, reset time, or overage signal is a
  stop/review input, not permission to consume overage. No reset-chasing,
  automatic retries, account rotation, or auto-resume.
- Collect observed input, output, reasoning, cache-creation, cache-read, and
  total tokens per cell. Claude JSONL may contain cumulative assistant snapshots
  and a cumulative result: deduplicate per message ID and prefer the result;
  missing counters stay null. Result `usage` covers only the main agent loop;
  either keep Agent/Skill tools and nested agents disabled, or ingest and validate
  `modelUsage` before claiming whole-tree totals. Preserve `five_hour`,
  `resetsAt`, `overageStatus`, and `isUsingOverage` as allowlisted metadata.
  Never persist prompt/output
  content, credentials, auth tokens, profile secrets, or raw private streams.
  Rate-limit labels are closed enumerations; unknown labels fail closed without
  echoing their content. A JSONL `rate_limit_event` alone yields an untrusted
  review signal, never hard quota admission. Explicit quota outcomes are
  `stop`/`review`/`unknown`; only a separately authenticated, per-cell observer
  receipt bound to that stream and a pinned launcher/observer digest can make
  one authoritative. The offline helper requires a caller-supplied observer
  HMAC key, which is **not configured in the current runner**; it does not create
  a trusted observer. None of these outcomes grants the next
  cell; fresh quota headroom and owner policy remain separate gates.
- The router's friendly quota sentinel may look like a successful result with
  zero tokens and `$0` cost. `router_friendly_rate_limit=true` or
  `session_id=claude-auth-router-rate-limit` means `quota_stopped`, not scored,
  with no terminal usage/cost observation. A truncated **final** JSONL object
  prefix of at most 64 KiB leaves prior counters as invalid/interrupted
  diagnostics; earlier malformed lines or oversized tails fail closed. No
  invalid or interrupted cell can promote a campaign full total. Exact duplicate
  terminal events dedupe; differing terminal events fail closed. Aggregate only
  unique frozen cell-digest receipts and reject replays before summing; valid
  unrelated-cell subtotals survive a quarantined malformed cell. The supervisor's
  observed worker exit and timeout bind each receipt: nonzero or unknown outcome
  makes even a complete worker-written receipt invalid, incomplete, diagnostic-only,
  and score-ineligible. Its validated counters remain separately labeled
  diagnostics, never complete-cell coverage or campaign totals.
- `total_cost_usd` in Claude Code JSONL is a **client-side estimated
  API-equivalent cost**, computed from a bundled or configured price table. It is
  neither provider billing data nor proven subscription spend and can drift from
  actual charges. `cost_usd` must carry client-estimate provenance/semantics;
  `billed_cost_usd` stays null without independent account Usage/invoice
  evidence, including when JSONL reports an explicit zero. Campaign totals
  require complete cell coverage and uniform cost semantics; partial coverage
  has labeled observed subtotals only. The current parser still labels this value
  provider-reported and must be corrected before live use. Worker receipts must
  accept only fixed absent, native-estimate, and Claude-client-estimate tuples
  with matching numeric fields; malformed or private-looking labels quarantine
  the cell and never become aggregate metadata. The complete normalized usage object is an
  exact-key schema: unknown or missing keys, unallowlisted enum values, duplicate
  or unknown observed-fields entries, or value/observation mismatches quarantine
  the cell before any worker-controlled field is persisted in the supervisor
  receipt.
- If a cell is interrupted, preserve partial usage and classify the block
  incomplete. Later live work needs owner approval, a newly frozen continuation
  plan/new run ID, a fresh quota gate, and prospective score-blind selection.
  Do not replay failed cells into the old prefix or infer unrun outcomes.

Anthropic's current [Pro/Max Claude Code guidance](https://support.claude.com/en/articles/11145838-use-claude-code-with-your-pro-or-max-plan)
says Claude and Claude Code share five-hour and weekly plan limits. Its
[usage-credit guidance](https://support.claude.com/en/articles/12429409-manage-usage-credits-for-paid-claude-plans)
says optional enabled usage credits permit continuation at standard API-rate
billing. A small capped wrap-up allowance may let an already-running response
continue briefly after the session limit, so between-cell gating is not a hard
in-flight cap. Neither a JSONL `total_cost_usd` value nor a reset establishes
whether credits were charged. The [Agent SDK cost guide](https://code.claude.com/docs/en/agent-sdk/cost-tracking)
defines that field as a client-side estimate and says `modelUsage` is required
for whole-tree accounting when subagents run. The [Claude Code usage guide](https://support.claude.com/en/articles/14552983-models-usage-and-limits-in-claude-code)
describes `/cost` as running spend for API-key sign-in. Local Claude Code
2.1.274 `--help` calls `--max-budget-usd` a maximum for API calls in `--print`
mode; it is not verified as an included-subscription quota gate. Keep the
independent quota and billing gates separate from API-equivalent telemetry.

## Minimum conditional pilot

After independent router/account observation, exact-route canaries, task/grader
calibration, privacy/containment, and owner approval: two routes (direct Claude
and the current exact baseline) × three pre-registered public/synthetic Python
reliability cards covering distinct failure surfaces × one fresh attempt =
**six matched scoring cells**, plus two non-scoring route canaries. Proposed cards
for review: `cd-lr-py-exception-cycle`, `cd-fa-py-idempotency`, and
`cd-xr-py-tenant-bulk-auth`. Freeze their order score-blind; Claude-first pairs
are permitted with the position limitation above. This is a feasibility and
signal pilot, not a reliability estimate, winner, or rank-readiness claim.
TypeScript remains separate until exact toolchain canaries; System-Fit and
longitudinal stay out of ranking until independently qualified. Expansion blocks
need a new explicit cap and owner go/no-go, not an automatic continuation.
