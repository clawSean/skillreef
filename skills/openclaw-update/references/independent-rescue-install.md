# Independent rescue install on the same host (macOS launchd)

Verified 2026-12-18 on OpenClaw `2026.12.15`. VM rehearsal on a disposable guest
matching the live topology, then a live cutover of `ai.openclaw.rescue`.

## Why

A rescue Gateway that runs the primary's installation is replaced when the
primary updates, and the native updater refuses to update it from any other
install: `This state directory uses the OpenClaw installation at <primary
release>, not the invoking installation. Nothing changed.` Give the rescue its own
install so it stays up while the primary updates and can update on its own.

## Check the starting topology

1. `PlistBuddy -c 'Print ProgramArguments' ~/Library/LaunchAgents/ai.openclaw.<rescue>.plist`
   shows the entry the rescue actually runs.
2. If the entry sits under the rescue's own `<rescue-state>/git-install/`, the
   rescue already owns a release. `gateway install --force` keeps that
   launcher on purpose (`hasReleaseUpdateOwner`). Update it with its own
   `openclaw update`. It needs no migration.
3. If the entry is the primary's install (for example
   `~/.openclaw/git-install/openclaw/dist/index.js`) and
   `<rescue-state>/git-install` does not exist, migrate it with the steps below.

## Migrate (rescue only, the primary keeps running)

Run from a clean shell, not from inside an agent `exec` that inherits the
primary Gateway's environment. An inherited `OPENCLAW_WRAPPER` is persisted
into the rescue service and re-routes it through the primary's CLI.
`OPENCLAW_STATE_DIR` must also not point at the primary.

```bash
NODE=/path/to/supported/node/bin            # same Node the service uses
R=~/.openclaw-rescue                        # rescue state dir
clean(){ env -u OPENCLAW_STATE_DIR -u OPENCLAW_CLI OPENCLAW_WRAPPER= \
  PATH="$NODE:/usr/bin:/bin:/usr/sbin:/sbin" "$@"; }

# 1. Separate install (offline-capable; use the exact reviewed package)
PATH="$NODE:$PATH" npm install --global --prefix "$R/install" --no-audit --no-fund <openclaw-X.tgz|openclaw@X>
clean "$R/install/bin/openclaw" --version

# 2. Verified backup of the rescue state
clean "$R/install/bin/openclaw" --profile rescue backup create --verify --output ~/Backups/openclaw

# 3. Native rebind: restarts only the rescue LaunchAgent
clean "$R/install/bin/openclaw" --profile rescue gateway install --force --port <rescue-port> --json
```

`OPENCLAW_WRAPPER=` (empty) is the documented way to clear a persisted wrapper.
The existing heap flag and service env are preserved.

## Verify (all must pass)

- The plist and the running PID's command (`ps -o command= -p <pid>`) point at
  `$R/install/lib/node_modules/openclaw/dist/index.js`, not the primary's
  install and not a wrapper.
- `grep -c OPENCLAW_WRAPPER= $R/service-env/*.env` returns `0`.
- The primary's launchd PID and `/readyz` `uptimeMs` keep increasing, so it
  didn't restart.
- `clean "$R/install/bin/openclaw" --profile rescue channels status --probe`
  shows the rescue's channel connected (same bot identity).
- `clean "$R/install/bin/openclaw" --profile rescue gateway status --deep` shows
  the new command and the rescue state/config paths.
- `clean "$R/install/bin/openclaw" --profile rescue update --dry-run --json`
  reports `root` = the new install and no "not the invoking installation".
- An existing rescue conversation continues (prior context recalled).

## Wire A2A both ways

Use one `config patch` per side with a distinct token per direction. Each
side's `peers.<other>.token` (inbound) equals the other side's `outboundToken`.
Add a direct `a2a` binding to the intended agent. Arrays replace on patch, so
build `bindings` from the current config. On the rescue, also enable the
`a2a` plugin (`plugins.allow` + `plugins.entries.a2a.enabled`). `channels.a2a`
hot-reloads and `bindings` needs no restart. On a busy primary, the channel
reload defers until active runs, including the writing agent's own turn,
drain. Run the primary-side probe after that turn ends.

Probe each direction with a wrong token (expect `401`), then an authenticated
`SendMessage` asking for a marker. Pass only on `TASK_STATE_COMPLETED` with the
marker in the agent's reply. RPC acceptance alone does not prove an agent reply.

## Rollback

Keep the pre-change plist, env file, and configs. Reinstalling from the primary's
CLI (`--profile rescue gateway install --force`) returns the rescue to the shared
install. Restore state only from the verified backup, with the rescue stopped.
