# Providence Fellowship Sermon Archive

A searchable archive of every sermon from [Providence Fellowship](https://providencefellowship.org)
(Harvest, AL), live at **[sermons.providencefellowship.org](https://sermons.providencefellowship.org)**.

Each sermon has a full transcript, a short summary, topics, and audio that jumps to the
moment a passage or phrase was spoken. Visitors can search every word, browse by book of
the Bible, by topic or by speaker, and read any passage a sermon mentions without leaving
the page.

The site is fully static and hosted free on GitHub Pages. Audio is not stored here; it
plays from the church's podcast feed.

## How a new sermon gets onto the site

Nothing needs to be done by hand. Upload the sermon to Spotify as usual, with a
description that starts with the speaker and passage:

```
Chad Cronin - Matthew 12:15-21
```

A GitHub Actions workflow (`.github/workflows/site.yml`) picks it up on Sunday afternoon
(2pm and 5pm Central) or at the daily catch-up run, then transcribes it, summarizes it and
publishes the site. To run it sooner, open the Actions tab and run "Sync, transcribe and
deploy" manually.

## How it works

| Step | Command | What it does |
| --- | --- | --- |
| Sync | `uv run python -m sermons.sync` | Reads the podcast RSS feed and writes one file per sermon to `data/sermons/` (title, date, speaker, passage, audio URL). |
| Transcribe | `uv run python -m sermons.transcribe` | Transcribes any sermon without a file in `data/transcripts/`, using [faster-whisper](https://github.com/SYSTRAN/faster-whisper) (`large-v3-turbo`). |
| Summarize | `uv run python -m sermons.summarize` | Writes a summary, topics and timed sections to `data/summaries/` for any transcribed sermon without one, using the Gemini API (free tier). |
| Build | `uv run python -m sermons.build` | Renders the site into `dist/` and indexes it with [Pagefind](https://pagefind.app). |

Every step only does the work that is missing, so each one is safe to run again.

The workflow runs all four on its schedule and commits any new files in `data/`. On a push
to `main` it skips Transcribe and Summarize and only rebuilds the site, so pushing changes
never uses the Gemini quota. A failed summary does not block the deploy; the sermon is
published without one and picked up on the next run.

Scripture references are not stored. They are parsed at build time from the episode
description (the sermon text) and from the transcript (every passage mentioned), by
`sermons/bible.py`. Improving the parser improves every sermon on the next build.

## What is where

| Path | Contents |
| --- | --- |
| `sermons/__init__.py` | Site settings: feed URL, site title, church name and addresses, time zone. |
| `sermons/sync.py`, `transcribe.py`, `summarize.py`, `build.py` | The four steps above. |
| `sermons/bible.py` | Scripture reference parser. |
| `sermons/readings.py` | Finds where Scripture is read aloud in a transcript. |
| `sermons/topics.py` | Reads the topic list and the tags the summarizer returns. |
| `sermons/templates/`, `sermons/static/` | Page templates, styles, scripts, icons and the share image. |
| `data/sermons/` | One file per sermon from the feed. |
| `data/transcripts/` | One transcript per sermon, as timed segments. |
| `data/summaries/` | One summary per sermon, with its topics and timed sections. |
| `data/topics.json` | The list of topics, in groups. |
| `data/overrides.json` | Manual corrections (see below). |
| `data/bible/` | Public-domain Bible text (BSB, KJV, ASV). |
| `tests/` | Tests for the reference parser and the reading detection. |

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

Then open <http://localhost:8000>.

### Transcribing

Transcription is resumable: stop it any time and run it again. On an RTX 3070 it runs at
roughly 40x real time. GitHub's runners have no GPU, so the workflow only transcribes a
few new sermons per run and skips a large backlog; transcribe a backlog locally and push
the results.

To redo one sermon: `--only <sermon-id>`.

### Summarizing

Summaries need a Gemini API key. In GitHub it is the repository secret `GEMINI_API_KEY`.
Locally, set the `GEMINI_API_KEY` environment variable or put it in a `.env` file in the
project root (`.env` is ignored by git; never commit it):

```
GEMINI_API_KEY=your-key
```

```sh
uv run python -m sermons.summarize --only <sermon-id> --dry-run   # print, don't save
uv run python -m sermons.summarize --limit 3
```

`--only` overwrites an existing summary. Summaries use only what is in the transcript and
refer to the preacher by first name.

## Fixing things

**Speaker or passage is wrong.** Both come from the episode description on Spotify, so
the best fix is to edit the description there. To override something here instead, add an
entry to `data/overrides.json` keyed by sermon id:

```json
{ "2021-02-14-church-membership": { "passage": "Hebrews 10:24-25" } }
```

**An episode should not appear.** Set `"hidden": true` for its id, for example when the
wrong audio was uploaded under a sermon's title.

**A recording is incomplete.** A `transcript_note` entry adds a bracketed note at the end
of that sermon's transcript, for example when a recording was cut short.

**A summary is wrong.** Edit its file in `data/summaries/`, or run the summarizer again
with `--only <sermon-id>`.

**A transcript is wrong.** Edit its file in `data/transcripts/`, or run the transcriber
again with `--only <sermon-id>`.

Push the change to `main` and the site rebuilds.

## Topics

Each summary is stored with a list of topics, which drive the Topics page and the topic
filter in search. Topics come from the list in `data/topics.json`, so tags stay consistent.
Each topic there has a name, a one-line description and a list of synonyms.

The summarizer picks every listed topic a sermon is substantially about, and marks the
stretches of the sermon where a topic is taught so a listener can jump to them. If nothing
on the list fits, it may create one new topic, which is added to the "Other" group in
`data/topics.json`. To move, rename or merge topics, edit that file and the `topics` arrays
in `data/summaries/`.

## Scripture text

The site shows passages from the [Berean Standard Bible](https://berean.bible), which is in
the public domain, and links to esv.org for the ESV. The ESV itself can't be stored or
displayed here under Crossway's licence.

`data/bible/` holds the BSB plus the KJV and ASV (`uv run python -m sermons.fetch_bible`
re-downloads them). The KJV and ASV are never shown; `sermons/readings.py` uses all three to
recognise when Scripture is being read aloud in a sermon, so those sentences can be tinted in
the transcript. That detection is a heuristic and only looks at passages the sermon refers to.

## Church website

The build also writes `latest.json` (the newest sermon's title, date, speaker, passage and
summary). The church website reads it to show its "latest sermon" card.

## Tests

```sh
uv run pytest
```
