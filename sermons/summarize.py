"""Write a short summary for each transcribed sermon that doesn't have one yet.

Summaries are stored in data/summaries/<id>.json and replace any summary from the feed.
Uses the Gemini API (free tier). The key is read from the GEMINI_API_KEY environment
variable, or from a .env file in the project root for local runs.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import re
import time
import urllib.error
import urllib.request

from . import DATA, ROOT, TRANSCRIPT_DIR
from . import topics
from .build import clock, paragraphs
from .sync import load_sermons, write_json

SUMMARY_DIR = DATA / "summaries"
DEFAULT_MODEL = "gemini-4-hydrogen"
API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

INSTRUCTIONS = """You write short summaries of sermons for a church's sermon archive.

Write 2 to 4 sentences (45 to 90 words) in plain prose that say what the sermon teaches
from its passage and what it calls listeners to do. Match the style of these examples:

- In this sermon on Matthew 10, we discuss the call of discipleship and the need for great \
faith and courage to follow Jesus. It reminds us that we are imperfect, but Jesus equips us \
and empowers us for the journey. The sermon also highlights the importance of faithful and \
steady discipleship, even if it seems small and unnoticed.
- In this sermon on 1 Kings 19, we see Elijah's journey from fear and discouragement to \
restoration and renewed faith in God.
- In this sermon on Romans 12, Chad emphasizes the importance of zeal in the Christian life. \
He encourages listeners to have genuine zeal for the Lord and to not be slothful in their \
devotion.

Rules: use only what is in the transcript; do not add doctrine, quotes or details the \
preacher did not say. Refer to the preacher by first name only (for example "Chad" or \
"Chris"), and never use a title such as Pastor, Elder, Brother or Dr. Skip announcements, \
greetings and prayers. Output the summary with no heading or quotes, then a blank line, \
then the tags described below."""


def api_key() -> str:
    key = os.environ.get("GEMINI_API_KEY", "")
    env = ROOT / ".env"
    if not key and env.exists():
        raw = env.read_bytes()
        # PowerShell's `echo ... > .env` writes UTF-16; accept either encoding.
        text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
        for line in text.splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "GEMINI_API_KEY":
                key = value.strip().strip("\"'")
    return key


def sermon_prompt(sermon: dict, segments: list[list]) -> str:
    """The sermon as shown to the model: details, then the transcript with a time marker on
    each paragraph (the same paragraphs the site shows)."""
    body = "\n".join(
        f"[{clock(p['t'])}] " + " ".join(segments[i][2] for i in p["segs"]) for p in paragraphs(segments)
    )
    return (
        f"Title: {sermon['title']}\nSpeaker: {sermon['speaker'] or 'unknown'}\n"
        f"Passage: {sermon['passage'] or 'not given'}\n"
        f"Length: {clock(sermon['duration'] or 0)}\n\nTranscript:\n{body}"
    )


def system_text() -> str:
    return f"{INSTRUCTIONS}\n\n{topics.RULES}\n\nTopics:\n{topics.listing()}"


def split_tags(text: str) -> tuple[str, str]:
    """Separate the summary from the tag lines that follow it."""
    match = re.search(r"^\s*[-*]*\s*\**(main|section|new topic)\**\s*:", text, flags=re.I | re.M)
    if not match:
        return text.strip(), ""
    return text[: match.start()].strip(), text[match.start() :]


def generate(model: str, key: str, prompt: str) -> str:
    body = {
        "systemInstruction": {"parts": [{"text": system_text()}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.3},
    }
    request = urllib.request.Request(
        API.format(model=model),
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(request, timeout=180) as resp:
                data = json.load(resp)
            parts = data["candidates"][0]["content"]["parts"]
            return " ".join(p["text"] for p in parts if "text" in p and not p.get("thought")).strip()
        except urllib.error.HTTPError as err:
            detail = err.read().decode(errors="replace")[:500]
            if err.code in (429, 500, 503) and attempt < 3:
                time.sleep(20 * (attempt + 1))
                continue
            raise RuntimeError(f"Gemini API error {err.code}: {detail}") from None
    raise RuntimeError("unreachable")


def pending() -> list[dict]:
    sermons = sorted(load_sermons(), key=lambda s: s["published"], reverse=True)
    return [
        s
        for s in sermons
        if (TRANSCRIPT_DIR / f"{s['id']}.json").exists()
        and not (SUMMARY_DIR / f"{s['id']}.json").exists()
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, help="summarize at most this many sermons")
    parser.add_argument(
        "--max-pending", type=int, help="do nothing if more than this many sermons are waiting"
    )
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--only", help="summarize just this sermon id (overwrites)")
    parser.add_argument("--dry-run", action="store_true", help="print the summary, don't save it")
    args = parser.parse_args()

    todo = [s for s in load_sermons() if s["id"] == args.only] if args.only else pending()
    print(f"{len(todo)} sermons to summarize", flush=True)
    if args.max_pending is not None and len(todo) > args.max_pending:
        print(f"more than {args.max_pending} pending; skipping (run the backlog separately)")
        return
    todo = todo[: args.limit] if args.limit else todo
    if not todo:
        return
    key = api_key()
    if not key:
        print("GEMINI_API_KEY is not set; skipping summaries")
        return

    failures = 0
    for sermon in todo:
        segments = json.loads((TRANSCRIPT_DIR / f"{sermon['id']}.json").read_text(encoding="utf-8"))["segments"]
        try:
            text = generate(args.model, key, sermon_prompt(sermon, segments))
        except Exception as exc:
            failures += 1
            print(f"FAILED {sermon['id']}: {exc}", flush=True)
            continue
        summary, tag_text = split_tags(text)
        print(f"{sermon['id']}:\n  {summary}\n{tag_text}", flush=True)
        if summary and not args.dry_run:
            starts = [p["t"] for p in paragraphs(segments)]
            record = {"model": args.model, "summary": summary, **topics.tags_from_output(tag_text, starts)}
            write_json(SUMMARY_DIR / f"{sermon['id']}.json", record)
        time.sleep(4)  # stay well under free-tier per-minute limits
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
