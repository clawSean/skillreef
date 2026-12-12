# ClawGauge operational history — 2026-09-29

Promoted from `STATUS.md` on 2026-09-30 to keep the current status concise.

## Sol 6 route qualification

There is no remaining blocker for a contained Sol 6 competition when every
cell explicitly selects `openai/gpt-6-sol`, resolves runtime `codex`, keeps the
restricted sandbox, and passes the route/response receipt gate.

At 01:14 PDT, `openclaw plugins reload codex --json` was blocked because the
plugin still had active retained work. Gateway generation 2 was not applied and
Gateway PID stayed `53815`. The Codex route canary was not run. A pre-proof flip
of `agents.defaults.models["openai/gpt-6-sol"].agentRuntime.id` from `openclaw`
to `codex` was restored to `openclaw`; config validated. Evidence:
`runs/20260929T0114-sol6-codex-reload-blocked/`.

At 01:46 PDT, after competing Codex work drained and the reviewer restarted the Gateway,
stable npm Codex `0.158.0` loaded. Exact Sol 6 + Codex + sandboxed tool use
passed, and the model-scoped runtime stayed `codex`. Evidence:
`runs/20260929T0144-sol6-codex-01580-canary/`.

A no-model-override cross-agent launch can resolve the parent/global model
instead of `clawgauge`'s configured primary. Keep every campaign cell explicit.

## Later maintenance

- Generalize the contained runner only after a second real campaign proves the
  first implementation reusable rather than a one-off.
- Replace historical `ClawBench` filenames only when doing so does not break an
  upstream schema or preserved evidence contract.
