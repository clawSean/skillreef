---
name: "claude-foreman"
description: "Delegate bounded consultation, planning, implementation, or review work to Claude with native OpenClaw auth or the direct CLI fallback."
---

# Claude Foreman

Delegate bounded work while the main agent keeps the conversation, memory,
project state, and final decision. Foreman is an execution harness, not a
replacement model route.

## Default Stance

Use Foreman when an independent Claude perspective improves judgment, coverage,
or separation of implementation from orchestration. Keep one-line fixes and
tiny lookups native.

- Ordinary consultation: use `consult`.
- Substantive planning, review, or editing: default to Opus/max.
- Multiple lanes are useful only when they have distinct angles.
- Never silently downgrade user-requested Foreman work to Haiku or fast mode.

When used inside Ralph Wiggum, Foreman executes one heavy slice. Ralph still owns
iteration, verification, and completion.

## Consultation Lane

Use `consult` for second opinions, option checks, architecture gut checks, and
evidence-bounded reviews. It defaults to Sonnet/high, six turns, evidence-first
prompting, and synthesis by turn four. It keeps the broad tool surface; speed
must not come from capability removal.

The default route is a hidden, isolated native OpenClaw child on an available
`anthropic/*` Claude model. OpenClaw owns account order, failover, and protected
credential forwarding. Keep the caller's tool-policy ceiling and provide the
exact evidence packet plus target directory. Use Opus/max for genuinely deep
consultations.

If native dispatch is unavailable, use the direct fallback:

```bash
exec scripts/dispatch.sh consult /path/to/target \
  "Assess this evidence packet and recommend the next action."
```

The direct fallback retains ambient Claude login, env-backed profiles, and the
existing custom router. Do not remove those paths. Read
[consult and auth routing](references/consult-and-auth.md) before changing or
testing either route.

## Direct CLI Profiles

| Profile | Use For |
|---|---|
| `consult` | Fast evidence-bounded consultation with broad capabilities |
| `plan` | Read-only local analysis and architecture |
| `implement` | Code edits, file creation, and refactors |
| `review` | Read-only audit or planning with public URL fetches |
| `wide-open` | Root-safe broad access through allowlists |
| `claws-out` | Full bypass in trusted non-root environments only |

`plan` has no web fetch. Use `review` for public URLs, `implement` for edits,
and `wide-open` instead of `claws-out` when running as Linux root.

## Models And Effort

- Direct profiles default to `opus`, except `consult` (`sonnet`, high effort).
- Aliases resolve to pinned current IDs: `opus` → `claude-opus-5-5`, `sonnet` →
  `claude-sonnet-5-5`, `haiku` → `claude-haiku-5-5`, and `fable` →
  `claude-fable-5-2`.
- Explicit IDs stay pinned.
- Fable is opt-in and requires `--max-budget-usd`. Suggest it only for a
  token-efficient important task and get the reviewer's approval before dispatch.

## Direct Dispatch

Use `scripts/dispatch.sh` for direct Claude CLI work. It owns flag routing,
stream parsing, cost logging, profile fallback, and artifacts.

```bash
exec scripts/dispatch.sh <profile> <target_dir> "<prompt>" [flags]
```

Common examples:

```bash
exec scripts/dispatch.sh plan /path/to/repo "Map the affected files." \
  --model opus --effort max --max-turns 16 --max-budget-usd 6

exec scripts/dispatch.sh review /path/to/repo \
  "Review this branch against main for regressions." --model opus --effort max

exec scripts/dispatch.sh implement /path/to/repo \
  "Implement the agreed refactor and run focused tests." --worktree
```

Use absolute target paths. Add `--worktree` for isolated repo changes when useful.

## Prompt Contract

Give Foreman:

1. user intent and confirmed decisions;
2. the smallest sufficient evidence packet and exact files;
3. acceptance criteria and required output shape;
4. explicit prohibitions on unauthorized external actions, installs, upgrades,
   repairs, restarts, or package-manager commands.

Ask for compact conclusions and concrete evidence. `wide-open` prompts are not
enforcement; monitor the early stream and stop unauthorized activity.

## Timeout And Completion

Do not wrap ordinary Foreman work in a 120-second process timeout. Prefer early
yield plus bounded collection: about 900 seconds for planning and 1,800 seconds
for implementation or review. Reserve 3,600 seconds for genuinely large work.

After each run:

1. Check stop reason and written result.
2. Inspect saved artifacts if it ended on tool use or without a result event.
3. Treat `max_turns` as partial work, not success.
4. Review worktree diffs before integrating.
5. Report the strongest recommendation rather than forwarding the transcript.

## Auth And Fallback

Native consultations use OpenClaw Anthropic auth profiles by default. A successful
test must prove the resolved model, runtime, and auth profile in the spawn receipt
or equivalent trusted status—not merely produce Claude text. Never extract stored
credentials to make the direct dispatcher imitate native routing.

Direct CLI auth remains available through ambient login, explicit env-backed
profiles, the automatic profile fallback file, and the Mac auth router. Detailed
selection, verification, and fallback rules live in
[consult and auth routing](references/consult-and-auth.md).

If Claude is quota-blocked, try the configured fallback lane. If all Claude lanes
fail, record the failure and report the blocker; do not disguise another model as
Foreman.

## Budget And Logs

The direct dispatcher enforces an `$80` rolling five-hour budget: warn below
`$15`, block below `$5` unless explicitly forced. `--max-turns` is not a spend
cap; use `--max-budget-usd` when a hard per-run ceiling matters.

Dispatch metadata goes to `cost-log.json`; raw stream events go under
`artifacts/streams/`; durable runtime findings belong in `NOTES.md`.
