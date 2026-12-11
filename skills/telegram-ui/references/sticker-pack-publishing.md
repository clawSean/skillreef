# Telegram sticker-pack publishing

Use for **creating or updating a pack**, not for sending one existing sticker.
Prefer the Bot API when the selected bot has a token and the requester authorizes
publication; it can create a **user-owned** set that the bot can subsequently
edit. Otherwise use Telegram's `@Stickers` app. Keep pack administration distinct
from chat delivery, which belongs to OpenClaw's `message` tool.

## Prepare video stickers

- Deliver playable MP4 previews for design review if useful, but publish `.webm`
  **VP9** files, not the MP4s. Telegram requires one side exactly **512 px**
  (the other no larger), duration **≤3 s**, frame rate **≤30 fps**, size
  **≤256 KB**, and **no audio**. Looping and transparency are desirable.
- Verify each output's actual dimensions, duration, codec, frame rate, size,
  absence of audio, and representative frames. For alpha, use an alpha-capable
  VP9 decoder (e.g. FFmpeg `-c:v libvpx-vp9`) and inspect its alpha plane;
  `alpha_mode` metadata alone is not proof. FFmpeg's native VP9 decoder may
  display a black background even when alpha is present.
- Keep original artwork and publish-ready WEBMs as separate assets. A subtle
  whole-image wobble may technically animate yet read as a still at chat size.

## Bot API route

1. Resolve the **selected bot** and the intended **owner's Telegram user ID**
   from trusted runtime context. Use its existing secret-held bot token without
   printing it, persisting it with the assets, or putting it in chat. Confirm
   `getMe` returns the expected bot. Do not borrow a different account's token.
2. Choose a short name of 1–64 English letters/digits/underscores, beginning
   with a letter, with no consecutive underscores, and ending
   `_by_<bot_username>`. Before any create/retry, call `getStickerSet(name)` to
   avoid a duplicate or misattributed set.
3. Call `uploadStickerFile` per WEBM with `user_id`, multipart `sticker`, and
   `sticker_format=video`. Retain each returned **uploaded-file ID** for pack
   creation; do not mistake it for a native sticker ID.
4. Call `createNewStickerSet` with `user_id`, `name`, `title`,
   `sticker_type=regular`, and a JSON `stickers` array (1–50 items). Each
   `InputSticker` has `sticker=<uploaded-file ID>`, `format=video`, and an
   `emoji_list` of 1–20 emoji; optional keywords improve discovery. The bot
   can later use `addStickerToSet` on a set it created. On an uncertain create
   response, inspect `getStickerSet` before considering a retry.
5. Verify `getStickerSet(name)` returns the expected title/count and each
   sticker has `is_video=true`. The install link is
   `https://t.me/addstickers/<name>`; check it resolves to the expected title.
6. To prove **native sticker delivery**, send one of the *sticker* `file_id`s
   returned by `getStickerSet` through `message(action="sticker",
   stickerId:["<sticker file_id>"], ...)` when the selected Telegram account
   enables the sticker action. Read back the sent message and require
   `mediaType=sticker`. Passing an `uploadStickerFile` ID here can send a
   **document** instead. Keep the current chat/topic routing on the send.

For updates, use the same bot and owner, upload the new file, then call
`addStickerToSet` with one `InputSticker`; read back the set before claiming it
landed. A successful API call is not client visual proof—inspect the Telegram
client when appearance or playback matters.

Primary sources: [Telegram sticker requirements](https://core.telegram.org/stickers),
[createNewStickerSet](https://core.telegram.org/bots/api/methods/createnewstickerset.md),
[uploadStickerFile](https://core.telegram.org/bots/api/methods/uploadstickerfile.md),
[InputSticker](https://core.telegram.org/bots/api/types/inputsticker.md).
