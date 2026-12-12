# Local practical coding diagnostic

This is the contained three-card Coding-Depth practical lane, **not** the
Directional-9/ShellBench agent suite. It does not repair or waive the expanded
suite's independent-observer, research-grader, or aggregate-quota gates.

## Execution

`run_local_coding_pilot.py --execute --fleet <fleet-root> --run-dir <new-dir>`

The current frozen candidates are RANA 27B, Qwen 122B, and Nemotron 120B.
Each receives one identical synthetic prompt per card, no tools, no retries,
and at most 16,384 generated tokens per call. The cards cover exception graphs,
durable idempotency, and tenant authorization. A separate exact-output canary
precedes each route. Failure, truncation, model mismatch, missing usage, or
memory admission errors remain evidence; nothing silently falls back.

The controller starts one owned local server at a time on reserved diagnostic
ports through the fleet's existing residency wrapper. It requires configured
memory guards, retains server logs and response bodies, and stops only its own
process group. It never unloads image models or changes Gateway configuration.
The benchmark is direct-service evidence, not an OpenClaw-agent tool-use test.

A fresh seed-fail/saved-reference-pass calibration runs before any model call.
All requests, responses, usage, prompt hashes, task/catalog/controller hashes,
fleet hashes, results, and failures remain in a new run directory. Each request
has a 1,800-second parent-enforced deadline; a timeout stops the campaign and its
owned server. HTTP proxies and redirects are disabled.

## Grading boundary

Both the historical practical and OAuth runners now call
`isolated_practical_grader.py`. There is no host-execution fallback.
The existing, digest-pinned Apple Container image supplies Python; no new
packages, Docker installation, Gateway restart, or global dependency update is
needed. The disposable VM has no network, a read-only root, only read-only
candidate/grader mounts, UID/GID 65534, dropped capabilities, a 32-process
per-user limit, file limits, and controller wall/output limits. The VM is
removed after the call, including failures.

The requested VM settings are 1 CPU / 512 MiB. The observed guest reports two
available CPUs and approximately 612 MiB including runtime overhead: these
flags are **not** proof of exact aggregate cell quotas. Do not mark R01 solved.

The legacy driver still imports candidate code in the same Python process and
can be inspected or influenced by it. Consequently every result is explicitly
`rank_admissible: false`: useful internal diagnostic evidence, **not** a
hostile-candidate-proof score. Hidden-grader custody remains unfinished.
One attempt is not a reliability estimate; route-native caches and different
runtimes do not support a controlled speed ranking.

## Integrity and dependencies

Run tests with `PYTHONDONTWRITEBYTECODE=1`; `scripts/conftest.py` also suppresses
bytecode creation by dynamically imported fixtures. Generated `__pycache__`
inside the pinned idempotency-v2 grader caused a false tree-drift failure.
Preserve/move such generated files out of the grader; do not bless a new digest
or weaken source integrity checks. The original grader hash remains valid.

The controller uses Python standard-library modules. Its calibrated host
interpreter is the existing ShellBench virtual environment, Python 3.13.15;
the pinned VM uses Python 3.14.4. Image changes require renewed calibration.
See [upstream provenance](upstream-availability-2026-12-11.md) for the unavailable
original repository, preserved checkout, and dependency audit.

## Current evidence

`runs/20261211-local-repair/calibration/`: all three untouched seeds fail and
all three saved reference solutions pass inside disposable VMs.
`runs/20261211-local-three-model-diagnostic/`: live comparison attempt; inspect
`outcome.json` before calling it complete. Failed attempts are never replaced.

## Matched-budget continuation

The initial 4,096-token run is preserved unchanged. Owner-authorized continuation
uses a fresh run ID and the same 16,384-token budget for all three routes. A valid
identity/usage-checked truncated response is recorded as a failed cell and the
next distinct task proceeds without retry. Identity, transport, timeout, canary,
memory and grader-infrastructure failures still stop the campaign. No partial
truncated artifact is executed or counted as a pass.
