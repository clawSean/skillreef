# Transcript Repair

Inbound voice arrived through speech recognition. Treat every transcript as a
lossy encoding of what was actually said, and decode it against context before
acting.

## Failure taxonomy

**Homophones and near-homophones.** The most common failure. ASR picks the
statistically likely word, which is almost never our jargon.

**Dropped consonants.** Mobile audio, wind, road noise. Word endings go first,
so plurals and past tense are unreliable. "the test pass" may be "the tests
passed".

**Missing or wrong punctuation.** Sentence boundaries are guesses. A run-on
transcript may be two or three separate requests. Split them by meaning, and
answer each.

**Proper nouns.** Project names, people, tools. Highest-value repair target,
because the surrounding context usually pins them down exactly.

**Self-corrections spoken aloud.** "Do the thing — no wait, do the other
thing." The last instruction wins. Do not average them.

**Filler and false starts.** "I'm on the move. I'm on the move." Repetition in
a transcript is usually the speaker restarting, not emphasis.

**Truncation.** Long notes can cut off. If the transcript ends mid-clause, say
so rather than guessing the ending.

## Known repairs

Seeded from real sessions. Append as new ones show up.

| Heard | Almost certainly |
|---|---|
| crab box, crabbox, grab box | Crabbox |
| claw pop, clawpop, clop pop | ClawPop |
| open claw, open call, open craw | OpenClaw |
| tide pools, tidepool, tie pools | Tide Pools |
| bottom feeder | Bottom Feeder |
| J pop, jay pop, jape op | the reviewer |
| clawdia, claudia, cloudia | Clawdia |
| shell shock | shellshock |
| skill reef | SkillReef |
| act pex, acp x, acpx | acpx |
| gee aitch, gh | `gh` CLI |
| strawberry sugar | Watermelon Sugar (logged 2026-07-20) |

The table is a contextual hint list, not a global substitution map. Use a repair only when the active conversation supports it. The last row records one past music-title correction; it is not a standing rewrite rule.

The general lesson: when a transcript sounds like a mangled reference to something real and well-known, sanity-check it before acting.

## Confidence ladder

Apply the confidence ladder only after checking consequence.

**Any material consequence** — stop and confirm when ambiguity changes a recipient, amount, environment, account, send, delete, deploy, purchase, access, or other consequential target. Do this even at medium confidence. A likely repair is not authorization.

**High confidence, harmless or reversible** — fix silently. Do not narrate every correction.

**Medium confidence, harmless or reversible** — fix and flag it in one short clause so the listener can correct cheaply: "Taking that as Crabbox —"

**Low confidence** — ask one short question. One. In eyes-free mode, do not depend on a menu or buttons.

## Multiple requests in one note

Voice notes ramble. A single note often contains a main ask, a side thought,
and a constraint. Pull them apart, handle the main ask, and acknowledge the
others briefly rather than dropping them silently.

## No transcript at all

If the inbound payload has an audio stub and no transcript text, say so
immediately. Then either ask for a text resend, or run the local transcription
fallback in `knowledge/procedures/local-audio-transcription.md`.

Never fabricate. Guessing at unheard audio is worse than admitting the gap.


[Other files: SKILL.md, references/spoken-form.md, references/tts-delivery.md]