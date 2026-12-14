# Description, credit-line and metadata templates

The naming rule that shapes everything below: **the source creator's name
never appears in the channel title or brand.** It appears prominently in
(1) the channel description, (2) the channel's fixed tags, and (3) the
credit line of every video. The channel is an own-brand channel that
credits its source; it never impersonates the creator (no creator name,
no creator avatar/logo as the channel brand).

## Channel description (set at creation, on Rumble)

Multi-source channel:

```
<Channel Brand> brings you <niche promise in one line> — <topics>,
explained daily. New video every day.
```

Single-source channel (creator named up front):

```
All videos originally published by <Source Creator> on YouTube.
<Channel Brand> <niche promise in one line> — <topics>, every day.
New video every day.
```

## Per-video description (built deterministically by `build_metadata`)

```
<description_lines from config.yaml, 2 lines: niche promise + cadence>

Originally published by <Source Creator> on YouTube: https://www.youtube.com/watch?v=<video_id>

<cleaned excerpt of the source description, when usable>
```

- Title: the original title, whitespace-normalized, max 100 chars.
  Maximum fidelity to the source title — do not rewrite it.
- Credit line: always present, exactly as above.
- Excerpt: `clean_excerpt()` strips every URL and every promo line
  (subscribe/follow, sponsor/merch/patreon/affiliate, discount codes,
  phone numbers, cross-promo) and cuts at the last sentence boundary
  within ~500 chars. If nothing usable remains, the excerpt is omitted —
  the post goes out with the channel block + credit line only. A weak
  but harmless excerpt (e.g. a fair-use disclaimer) is acceptable.
- Tags: the channel's fixed tags (creator name included) + title words,
  max 15.
- Category: by niche — Finance → Finance & Crypto, Education/explainer →
  Health & Science ("Education" is not a Rumble upload category),
  News/politics → News, Crime → Entertainment. The uploader selects by
  stable `data-value`, never by the localized label.
- License: **Rumble Player** (60% of net ad revenue collected in the
  player; all rights retained). Never Video Management.

## Preview block (shown to the owner before any upload)

`worker.py --preview "<Channel>" --count 2` prints, per post: destination
channel + URL, source + YouTube id, exact title, category, license, tags,
duration/resolution/fps, file size, thumbnail presence, and the full
description. The metadata is stored under `data/previews/<video_id>.json`;
the validation upload refuses to proceed if a rebuild differs from the
approved preview in any field. **Upload only what the owner approved,
byte for byte.**
