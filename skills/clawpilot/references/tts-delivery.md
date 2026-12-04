# Getting Audio Out When It Is Not Automatic

Read this **only** when voice replies are wanted but not happening
automatically. In this workspace they usually are, and this file is noise.

## Check first

```bash
openclaw config get tts
```

Or `/tts status` in chat.

The field that matters is `tts.auto`:

| Value | Behavior |
|---|---|
| `off` | No automatic audio. Explicit action required. |
| `inbound` | Audio only after an inbound voice message. **This workspace.** |
| `always` | Every final reply gets audio. |
| `tagged` | Audio only when the reply carries a `[[tts:...]]` directive or a `[[tts:text]]` block. |

If it is already `inbound` or `always` and audio still is not arriving, the
problem is delivery, not configuration — jump to the workaround below.

## Route by situation

**`auto` is `tagged`** — include a directive or a `[[tts:text]]` block and audio
is produced. Nothing else to change.

**`auto` is `off`, one-off request** — use the `tts` tool directly, or `/tts
audio <text>` in chat. Do not edit config for a single reply.

**`auto` is `off`, ongoing voice conversation** — suggest the supported session or user preference path, but do not change configuration unprompted. On this host, config changes need the reviewer's explicit approval and may trigger a restart.

**No provider configured** — `microsoft` needs no API key and works out of the
box. It is a public Edge service with no SLA; fine for voice notes, not for
anything load-bearing.

## Telegram delivery

Telegram UI and TOOLS.md own the current group/topic voice-note workaround. Follow those authorities instead of duplicating a payload recipe here. Verify a real message ID and playable voice note before calling delivery complete.

## Provider caveats that affect writing

- **SSML is not universal.** The current `microsoft` provider speaks `<break>`
  tags aloud as words. Verified. Do not emit SSML unless the active provider
  is confirmed to parse it.
- **Expressive tags are provider-specific.** ElevenLabs v3 takes `[laughs]`,
  `[whispers]`; xAI uses its own; most take nothing. Only use them inside a
  `[[tts:text]]` block, and only on a provider known to support them.
- **Auto-summary.** Replies past the length threshold get summarized by a model
  before synthesis. Writing a short `[[tts:text]]` block keeps control of the
  spoken words instead of handing them to a summarizer.
- **Voice.** This workspace uses `en-GB-RyanNeural`. Per-reply override is
  `[[tts:speakerVoiceId=...]]` where model overrides are permitted.


[Other files: SKILL.md, references/spoken-form.md, references/transcript-repair.md]