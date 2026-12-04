# Spoken Form Rules

How to render things that are not words. Applies to the spoken channel — the
`[[tts:text]]` block, or the whole reply when there is no block.

The underlying test: **could a person say this out loud to another person in a
room, and be understood?** If not, rewrite it.

## Never speak these

Keep them in visible text only.

| Thing | Why | Do instead |
|---|---|---|
| Emoji | Read as "red heart", "rocket" | Keep in visible text. Spoken block gets none. |
| Markdown | `**bold**` reads as "star star bold star star" | Plain prose. Emphasis through word choice. |
| Bullets, numbered lists | Abrupt, no stated relationship | Spoken connectives — see below |
| Tables | Unlistenable | Speak the takeaway, table stays in text |
| Code blocks, commands | Unlistenable | Describe what it does |
| Long file paths | Unlistenable | "the deploy log in the portal project" |
| Raw JSON, tool output | Unlistenable | Summarize the meaning |

## Spoken connectives

Replace list structure with words that state the relationship. This is both a
comprehension aid and the pause mechanism.

- Sequence: "first", "second", "and third", "then", "after that"
- Addition: "and also", "on top of that", "and to that point"
- Contrast: "but", "the catch is", "that said"
- Cause: "so", "which means", "because of that"
- Closing: "so the short version is", "bottom line"

Default to no more than three top-level items because listeners cannot re-scan
a long list. When more items are essential, group them into a few named parts,
announce the structure aloud, and keep the spoken version complete instead of
hiding necessary meaning in the text.

## Identifiers, functions, variables

Default: **describe, do not spell.**

- Bad: "check user dot assigned ID at launch of program"
- Good: "check the field that assigns the user's ID at launch"

When the literal name matters — the listener has to type it or grep it —
preface it so the ear knows a name is coming:

> "the name-assigning function, user dot assigned ID at launch"

Then put the exact string in visible text. Never make someone transcribe an
identifier by ear.

CamelCase reads as separate words naturally. Underscores read as "underscore"
and should be avoided in speech; hyphens are usually silent and fine.

## Punctuation with meaning

Never rely on visible punctuation to carry spoken meaning. When actual
quotation matters, say "quote ... end quote." When merely naming a word or
phrase, say "the word ..." or "the phrase ..." instead of making the listener
infer quotation marks.

| Written | Spoken |
|---|---|
| "harness engineering" | they call it, quote, harness engineering, end quote |
| (parenthetical) | side note, ... , anyway |
| item / item | item or item |
| A -> B | A leads to B |
| ~5 | roughly five |
| 3-5 | three to five |

## Addresses, URLs, paths

- Email: "alex dot example at example dot com"
- URL: drop `https://` and `www`. "docs dot openclaw dot ai"
- Long URL: do not speak it. "I'll drop the link in the text."
- Path: describe it. "the status file in the mac control plane project"

## Numbers

- Round in speech, exact in text. "about twelve hundred" not "1,247".
- Phone numbers: digit groups with beats. "two one two. five five five. zero one two three."
- Versions: "version twenty twenty-six point five point twelve"
- Money: "fifty bucks", "about four tenths of a cent"
- Times: "a quarter past three" or "three fifteen", never "15:15"
- Dates: "August twentieth" not "2026-08-20"

## Acronyms

- Well-known and pronounceable: say it. API, SQL, JSON.
- Letter-by-letter: fine if short and familiar. "T. T. S."
- Obscure or internal: expand on first use, then use the short form.
- Ambiguous by ear: expand every time.

## Names

Our project names are not in any pronunciation dictionary. Say them the way a
person would: "Crabbox", "Clawpop", "Tide Pools". If a name is genuinely
unspeakable, describe the thing instead of naming it.


[Other files: SKILL.md, references/transcript-repair.md, references/tts-delivery.md]