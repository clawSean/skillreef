# Consultation and Auth Routing

Read this reference when dispatching or changing the `consult` lane, selecting a
Claude account, or diagnosing native-versus-direct authentication.

## Native OpenClaw consultation (default)

1. Use a hidden, isolated OpenClaw child and provide the exact target directory
   and evidence packet.
2. Default to `anthropic/claude-sonnet-5-5` with high effort. Use
   `anthropic/claude-opus-5-5` with max effort for deep audits or an explicit
   strongest-model request.
3. Let OpenClaw use its configured Anthropic profile order. Pin
   `anthropic/<model>@anthropic:<profile>` only when an exact account is required.
4. Preserve the caller's full permitted tool surface. Do not create a reduced
   allowlist for speed.
5. Bound wall time and require a compact synthesis. The prompt should say to use
   supplied evidence first, avoid workspace-wide discovery unless needed, and
   stop discovery in time to deliver the verdict.
6. Verify the accepted spawn receipt reports the expected resolved model,
   provider `anthropic`, runtime `claude-cli`, and auth profile. Then verify the
   child completed a real tool call when capability proof is part of the test.

OpenClaw forwards saved subscription credentials through its protected native
runtime path. Never read, export, or duplicate those credentials for Foreman.

## Direct CLI consult fallback

```bash
exec scripts/dispatch.sh consult /path/to/target "<evidence-bounded prompt>"
```

The direct `consult` profile keeps `Read`, `Glob`, `Grep`, editing tools,
`WebFetch`, and broad Bash capability. Its defaults are Sonnet/high and six
turns, with synthesis required by turn four. Override model, effort, or turns
only when the task justifies it.

The direct dispatcher authenticates in this order:

1. caller-provided `CLAUDE_CODE_OAUTH_TOKEN` or ambient Claude login;
2. automatic env-backed fallback when at least two usable entries exist in the
   configured profiles file;
3. explicit `--provider claude-cli` / `--profile <name>` selection;
4. Mac-local auth router when invoked through its wrapper.

Default profile file: `$HOME/.openclaw/claude-profiles.json`. Override with
`FOREMAN_CLAUDE_PROFILES_FILE`. Each `profiles.<name>.env_var` names an environment
variable containing a setup token; token values never belong in JSON, scripts,
logs, or repositories.

Explicit `--profile` is strict. Automatic multi-profile mode may move to the next
profile only on an opening-request quota/rate-limit failure with zero meaningful
progress. It records a short cooldown so repeated runs do not hammer the failed
account.

## Mac auth router (retained fallback)

Canonical script:
`scripts/mac-node-claude-foreman-auth-router.sh`.

The router reads Mac-local token environment variables, exports
`CLAUDE_CODE_OAUTH_TOKEN` only to the child process, and then execs Claude or the
dispatcher. Keep its installed convenience command as a symlink to the canonical
skill script rather than a second editable copy.

Native OpenClaw auth and the direct router are deliberately separate. Native is
the consultation default because it owns account selection and protected
credential forwarding. The router remains for direct CLI and host-specific work;
do not remove it as part of native adoption.

## Proof checklist

- Offline: `bash -n scripts/dispatch.sh scripts/test.sh`, then `scripts/test.sh`.
- Skill: run the repository skill validator and `openclaw skills check`.
- Native: run one bounded child against a named saved profile and verify the
  accepted receipt's model/provider/runtime/profile fields plus a real tool call.
- Direct fallback: the fake-stream suite must prove consult defaults, the broad
  tool surface, final-synthesis prompt, profile selection, and quota fallback.
- Never print or snapshot credential values during proof.
