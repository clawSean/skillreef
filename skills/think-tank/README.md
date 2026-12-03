# Think Tank

[![OpenClaw](https://img.shields.io/badge/OpenClaw-skill-crimson)](https://openclaw.ai)
[![Python](https://img.shields.io/badge/Python-3.11%2B-blue)](https://www.python.org/)
[![Status](https://img.shields.io/badge/status-explicit%20beta-7c3aed)](#status)

Think Tank is an explicit-use advisory-panel skill for difficult decisions,
plans, architecture, UX, research, reviews, and strategy. It freezes a neutral
decision packet, dispatches context-separated panelists with genuinely distinct
reasoning jobs, verifies load-bearing claims, and synthesizes the smallest
decision-relevant answer.

## Why it exists

Running one model through several named personas often produces repetition,
specification inflation, and false confidence. Think Tank instead uses:

- blind first passes in separate contexts;
- task-specific method charters rather than generic personas;
- a claim ledger instead of voting;
- selective challenge only for pivotal, resolvable conflicts;
- primary-source verification for load-bearing claims; and
- a report-or-error deadline backstop so a panel cannot silently disappear.

## Install

Copy this directory into an OpenClaw skill directory, then verify discovery:

```sh
openclaw skills check
```

The skill is intentionally explicit-use. Invoke it by asking for **Think Tank**
or with the runtime's explicit skill command.

## Repository map

- [`SKILL.md`](SKILL.md) — runtime contract and orchestration workflow
- [`references/aid/docs/PANEL_ARCHITECTURE.md`](references/aid/docs/PANEL_ARCHITECTURE.md) — adaptive method library
- [`references/report-delivery.md`](references/report-delivery.md) — report-or-error delivery protocol
- [`scripts/report_guard.py`](scripts/report_guard.py) — deterministic deadline and receipt controller
- [`templates/decision-record.md`](templates/decision-record.md) — compact decision record template

## Validate

```sh
python3 -m unittest scripts/test_report_guard.py
python3 -m py_compile scripts/report_guard.py
openclaw skills check
```

## Status

Think Tank is an **explicit beta**. Context separation and distinct charters can
improve evidence framing and restraint, but they do not guarantee useful
diversity or a better recommendation. The panel remains advisory: it does not
authorize implementation, publication, purchases, messaging, deployment, or
production changes.

## Privacy and publication

This repository is a scrubbed build of the live Workshop-owned skill. Private
maintenance history, local evaluation artifacts, account identifiers, and
machine-specific state are excluded from the public package.
