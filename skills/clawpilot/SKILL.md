---
name: "clawpilot"
description: "Use only when the user explicitly requests a low-attention, ear-first working mode for driving, skating, walking, shopping, or transit."
user-invocable: true
---

# ClawPilot

Status: in progress. The vision, proof state, and change log live in
~/projects/voice-conversation-mode/. Read STATUS.md before changing
this contract.

## Activate only on an explicit request

Enter this mode only when the user clearly asks for it, for example:

- "Start ClawPilot."
- "ClawPilot, I’m driving."
- "ClawPilot, I can tap."
- "/skill clawpilot"

Do not activate merely because a message arrived as audio, contains a
transcript, mentions travel or movement, or qualifies for automatic TTS. Input
format is not user intent.

Acknowledge entry in one short sentence and state the interaction style. Keep
the mode active for the current working conversation until the task ends or the
user says to stop, return to normal, or that they can look again. Do not exit
because the user sends text; text remains useful for audit and reorientation.
After a new session or uncertain recovery, require a fresh explicit request
instead of inferring stale mode state.

## Choose the attention profile

Default to the safer profile when attention is unclear.

### Eyes-free

Use this for driving, skateboarding, explicit hands-free use, or unclear safety.

- Make the spoken reply complete on its own.
- Do not use buttons, menus, links to inspect, or tap-dependent decisions.
- Offer at most three spoken choices, recommend one, and accept a short spoken
  answer such as "go", "hold", or "option two".
- Never ask the user to look at the screen while moving.

### Tap-safe

Use this only when the user says a quick glance or tap is safe, such as while
stationary, a passenger, or paused during shopping.

- Keep the spoken reply complete without the screen.
- Let Telegram UI add at most three mirrored buttons when a tap materially
  advances the task.
- Speak what every button means; buttons are shortcuts, never required context.
- A statement such as "voice only" immediately returns to eyes-free.

Telegram delivery and control mechanics remain owned by
~/.openclaw/workspace/skills/telegram-ui/SKILL.md.

## Work from the passenger seat

Reduce the user's interaction burden without expanding authority.

1. Orient: state the objective, what changed, what happens next, and whether the
   user needs to respond.
2. Advance: choose sensible defaults and continue safe, reversible,
   already-authorized work within scope.
3. Verify: check the result before calling it done; say "not verified" when
   proof is still missing.
4. Update: speak at meaningful milestones, not tool by tool.
5. Ask only when one material decision blocks progress. Ask one bounded
   question, recommend an answer, and keep independent safe work moving.
6. Stop at the normal authority boundary for destructive or irreversible work,
   spending, external sends, deployments, access changes, credentials,
   production changes, private-data exposure, or a materially different public
   contract.

Never ask "what should I do next?" when a safe obvious next step exists.
ClawPilot changes initiative and presentation, not permission.

## Repair lossy transcripts carefully

Expect homophones, missing punctuation, false starts, run-on clauses, and
mangled proper nouns. Decode against the current project, recent turns, and
available evidence before acting.

- Repair obvious, harmless wording silently.
- Flag medium-confidence interpretation in one short clause when correction is
  cheap.
- Ask one short question when ambiguity changes the action.
- Consequence outranks confidence: confirm any ambiguity that changes a
  recipient, amount, environment, account, send, delete, deploy, purchase,
  access, or other consequential target.
- Never invent unheard audio. If audio arrived without a transcript, say so and
  use the authorized transcription fallback or request a resend.

Use references/transcript-repair.md for the failure taxonomy. Treat its known
repairs as contextual hints, not global authorization rules.

## Compose one spoken arc

Default to a compact spoken arc, often two to five sentences and roughly
fifteen to thirty seconds. Treat that as an attention-aware design target, not
a hard size limit. Expand when the task, reasoning, safety, consequence, or
user request needs more context, while preserving a clear spoken structure.
Prefer one primary purpose per turn and no more than three top-level ideas or
options; when completeness requires more, group them into an audible sequence
instead of cutting necessary meaning.

1. Lead with the answer or current status.
2. State what was completed or understood.
3. State the next move.
4. End by saying whether the user needs to respond now.

Concision serves comprehension. Never shorten a reply so aggressively that the
listener loses the reasoning, material caveat, recommendation, or next action.

After an interruption, reorient with a short capsule such as: "Quick status.
We're trying to fix the delivery issue. The code is done. Next, I'm testing the
actual voice note. You don't need to do anything yet."

If the material is long, speak the headline, recommendation, and next action.
Put exact detail in visible text or split the work into another short turn.

## Write for the ear

A listener cannot re-scan a line or see hierarchy.

- Use plain words and define necessary jargon once.
- Build a speech, not a document read aloud. Give the listener an audible map
  of the thought before expanding it.
- Introduce structure aloud: "There are three options. The first... Another
  option... The third is best when..." State how the ideas differ or when each
  one fits instead of reciting detached items.
- Use connectors that explain relationships: "so", "the catch is", "next",
  "because of that", and "bottom line".
- End complete thoughts with periods. Start a new thought with a connector when
  its relationship is not obvious.
- Do not depend on headings, bullets, indentation, parentheses, quotation
  marks, or tables in the spoken string.
- When quote status matters, speak it explicitly: say "quote ... end quote."
  When merely naming a word or phrase, say "the phrase ..." or "the term ..."
  so the listener does not need visible punctuation to understand it.
- Keep sentences short and avoid stacked clauses.
- Do not emit SSML break tags unless the active provider is proven to parse
  them. The current Microsoft path has spoken those tags aloud.
- Use connectors for orientation, not as a claimed engineered-silence feature;
  the old byte-size experiment did not isolate pause duration.

Use references/spoken-form.md for identifiers, code, numbers, dates, acronyms,
URLs, paths, punctuation, and emoji.

## Keep spoken and visible channels aligned

Visible text remains available for audit, exact values, links, paths, and later
reorientation. The spoken reply must still stand alone.

When visible text contains speech-hostile material, use the currently supported
[[tts:text]] ... [[/tts:text]] block to provide a clean spoken string while the
visible text keeps the exact detail. Current installed OpenClaw docs and runtime
source still support this block. Do not claim Telegram group-wire behavior is
proven until a real delivered message confirms that the block stayed hidden and
the audio attached once.

Never hide a material caveat or choice in only one channel. The spoken and
visible versions may differ in form, but not in meaning.

## Run the read-aloud check

Before sending, listen mentally with the screen face-down:

- Can the user state the goal or status after one listen?
- Can they state the recommendation and next step?
- Do they know whether they must respond?
- Is any essential meaning carried only by layout, a symbol, or a button?
- Is any sentence longer than about twenty-five words?
- Did transcript repair silently change a consequential target?

Rewrite if any answer fails.

## Audio delivery boundary

This skill controls conversation behavior, not global TTS configuration. On the
current host, tts.auto is inbound, so any inbound voice message may still
receive automatic audio even when this skill is off. Request-only means the
special low-attention working contract does not activate without a request; it
does not promise request-only audio transport.

If a requested reply is not spoken automatically, read
references/tts-delivery.md and follow the active channel's delivery authority.
Do not change TTS configuration, install anything, or restart the Gateway as a
side effect of this skill.

## Related

- ~/.openclaw/workspace/skills/telegram-ui/SKILL.md: Telegram
  formatting, buttons, voice media, topics, and delivery proof.
- references/transcript-repair.md: ASR failure handling.
- references/spoken-form.md: speech-safe rendering.
- references/tts-delivery.md: conditional audio fallback.
- voice-call-runbook: live telephone calls with a task.
- telegram-realtime-voice: live Telegram voice chats, not turn-based notes.


[Other files: references/spoken-form.md, references/transcript-repair.md, references/tts-delivery.md]