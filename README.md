# Providence Fellowship Sermon Archive

A searchable archive of every sermon from [Providence Fellowship](https://providencefellowship.org)
(Harvest, AL): full transcripts, a scripture index, and audio that jumps to the moment a
passage or phrase was spoken.

The site is fully static and hosted on GitHub Pages. Audio is not stored here; it plays
from the church's podcast feed.

## How it works

| Step | Command | What it does |
| --- | --- | --- |
| Sync | `uv run python -m sermons.sync` | Reads the podcast RSS feed and writes one file per sermon to `data/sermons/` (title, date, speaker, passage, audio URL). |
| Transcribe | `uv run python -m sermons.transcribe` | Transcribes any sermon without a file in `data/transcripts/` using [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (`large-v3-turbo`). |
| Build | `uv run python -m sermons.build` | Renders the site into `dist/` and indexes it with [Pagefind](https://pagefind.app). |

A GitHub Actions workflow (`.github/workflows/site.yml`) runs all three on a schedule, so a
new sermon appears on the site on its own after it is uploaded to Spotify.

Scripture references are not stored. They are parsed at build time from the episode
description (the sermon text) and from the transcript (every passage mentioned), by
`sermons/bible.py`. Improving the parser improves every sermon on the next build.

## Scripture text

The site shows passages from the [Berean Standard Bible](https://berean.bible), which is in
the public domain, and links to esv.org for the ESV. The ESV itself can't be stored or
displayed here under Crossway's licence.

`data/bible/` holds the BSB plus the KJV and ASV (`uv run python -m sermons.fetch_bible`
re-downloads them). The KJV and ASV are never shown; `sermons/readings.py` uses all three to
recognise when Scripture is being read aloud in a sermon, so those sentences can be tinted in
the transcript. That detection is a heuristic and only looks at passages the sermon refers to.

## Running locally

Install [uv](https://docs.astral.sh/uv/), then:

```sh
uv sync                 # CPU only
uv sync --extra gpu     # with CUDA libraries for an NVIDIA GPU

uv run python -m sermons.sync
uv run python -m sermons.transcribe --limit 1
uv run python -m sermons.build
uv run python -m http.server -d dist 8000
```

Transcription is resumable: stop it any time and run it again. On an RTX 3070 it runs at
roughly 40x real time. To redo one sermon: `--only <sermon-id>`.

## Fixing metadata

Speaker and passage come from the episode description on Spotify, so the best fix is to
edit the description there. To override something locally instead, add an entry to
`data/overrides.json` keyed by sermon id:

```json
{ "2021-02-14-church-membership": { "passage": "Hebrews 10:24-25" } }
```

To leave an episode out of the site entirely (for example when the wrong audio was uploaded
under a sermon's title), set `"hidden": true` for its id.

A `transcript_note` entry adds a bracketed note at the end of that sermon's transcript,
for example when a recording was cut short.

## Topics

Each summary is stored with a list of topics, which drive the Topics page and the topic
filter in search. Topics come from the list in `data/topics.json`, so tags stay consistent.
The summarizer picks every listed topic a sermon is substantially about. If nothing on the
list fits, it may create one new topic, which is added to the "Other" group in
`data/topics.json`. To move, rename or merge topics, edit that file and the `topics` arrays
in `data/summaries/`.

## Tests

```sh
uv run pytest
```
