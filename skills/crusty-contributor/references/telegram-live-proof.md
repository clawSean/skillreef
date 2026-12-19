# Telegram Live Proof and Reviewer Handoff

Use for OpenClaw contributions that change Telegram behavior.

1. Read the current upstream [testing policy](https://github.com/openclaw/openclaw/blob/main/.agents/skills/openclaw-testing/SKILL.md)
   and [Telegram runner guide](https://github.com/openclaw/openclaw/blob/main/.agents/skills/telegram-e2e-userbot/SKILL.md).
   Check official Test Server access at intake when that lane is required.
2. Prove the exact head with an isolated OpenClaw runtime, synthetic inputs,
   and a dedicated QA chat and authorized test identities. Pair the changed
   behavior with a working control. The real production Telegram transport is
   useful evidence even when the test's model is deterministic or mocked;
   disclose what was real, what was mocked, and what wasn't tested.
3. For user-visible claims, capture the actual client action and result in
   the QA chat; don't substitute Bot API logs or reconstructed screenshots.
   Keep only redacted QA content. For internal claims, correlate the client
   action with inspected requests, retained state, or other relevant runtime
   receipts. Include the head SHA, client/platform version, ordered steps,
   expected and observed outcomes, and a link to the sanitized evidence.
4. Lead the reviewer note with the concrete result and why the control makes
   it meaningful, not adjectives or an apology for the test lane. Distinguish
   production Telegram with QA accounts from official Test Server proof.
   Keep the latter outstanding until run or explicitly accepted as satisfied
   by the maintainer; do not call a contributor run official.
5. When required official access is unavailable, ask once in the existing
   review or tracking thread: **Will this reproducible live evidence count?
   If not, can the QA owner arrange temporary scoped access or run the
   supplied scenario on the reviewed head?** Don't ask for shared credentials
   in public. Record the remaining owner/access dependency and next trigger;
   do not spam re-reviews for an unchanged gap.
