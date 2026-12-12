# Original ClawBench / ShellBench provenance

Checked 2026-12-11. The original local checkout remains
`~/projects/shellbench`, with origin
`https://github.com/openclaw/shellbench.git`.

- `git fetch origin`: repository not found.
- `git ls-remote https://github.com/openclaw/clawbench.git HEAD`: repository not found.
- Authenticated GitHub repository lookup for `openclaw/clawbench`: HTTP 404.
- Repository-name searches returned unrelated projects and a non-fork copy;
  none proves an authorized successor. No replacement origin was guessed.

This proves current access failure, not whether the owner deleted, privatized,
or relocated the repository. Updating from upstream is blocked until its owner
supplies a reachable canonical repository or restores this account's access.

## Retained immutable references

- Checked-out Core-v1 source: `884dd1bb55112c93292e1633081d62504ba49905`.
- Last locally known `origin/main`: `7e117cba3bd82d510a36f028fc1cf8d5328a8160`,
  dated 2026-08-28. It is cached tracking state, **not a fresh upstream check**.
- Package identity: `clawbench`, `0.4.0.dev1`.
- Native package homepage metadata also points to the unavailable
  `openclaw/clawbench`; preserve historical provenance instead of silently
  changing it to an unrelated same-name benchmark.

No source checkout was advanced to an unverifiable "latest" revision. Existing
runs retain their original task hashes. The local practical coding lane reuses
ClawGauge's frozen synthetic cards, not an updated upstream release.

## Dependency check

`uv pip check --python ~/projects/shellbench/.venv/bin/python` found
72 installed packages, all compatible. Python is 3.13.15. The local transport
and disposable grader adapter add no third-party Python dependencies. The
already-installed VM image is pinned by digest in the grader controller.

The cached later upstream revision changes websockets, datasets, gradio, numpy,
click and optional development/MLflow version floors. Those changes concern
the broader native harness and UI, not this standard-library local diagnostic.
They were inspected, not installed wholesale into a working benchmark env.
A full upstream refresh remains pending access and its own validation.

## Installed OpenClaw reference drift

The historical inactive SSH adapter pins `ssh-backend-CErX-1SG.mjs`, which is no
longer installed. It now reports an explicit compatibility hold instead of an
uncaught FileNotFoundError; the original transport allowlist is **not** silently
rebound to new code. Its unit argv test uses a mocked pin check, and a separate
regression proves missing backends fail closed.

The installed path-scope regression now targets the current
`ssh-backend-C3CX533L.mjs` export `s` (`createRemoteShellSandboxFsBridge`). Real
Node proof accepts the owned workspace path and rejects both sibling and
traversal paths. This updates the reference test, not live SSH-adapter admission.
Twenty-four focused local/SSH tests and 25 subtests pass.

The legacy personal-campaign standalone test passed after extending its
18-cell mock-matrix test timeout from 30 to 120 seconds. No operational model,
provider, campaign, memory, or security limit was relaxed.

## Read-only recovery lead (not a replacement origin)

A follow-up GitHub check found the exact retained commits addressable through
`EliseT123/clawbench-benchmark-for-AI-Agents-like-OpenClaw-`. Its default branch
is `e9ff1632171a435e877fbcd0916f33bc68f2c05e`, not either retained pin; metadata
identifies it as a non-fork copy and does not establish canonical succession.
This is an immutable-source recovery lead only, not a trusted latest upstream.
The similarly named `trajectoryRL/clawbench` lacks the retained Core-v1 commit;
searching the `steipete` account found no ClawBench repository. Origin unchanged.
