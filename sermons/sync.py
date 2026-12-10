"""Sync episode metadata from the podcast RSS feed into data/sermons/*.json."""

from __future__ import annotations

import argparse
import html
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from . import DATA, FEED_URL, SERMON_DIR, TIMEZONE
from .bible import find_refs

ITUNES = "{http://www.itunes.com/dtds/podcast-1.0.dtd}"
OVERRIDES = DATA / "overrides.json"
_SEPARATORS = re.compile(r"\s*(?:\s[-–—]\s|\|)\s*")


def _lines(description: str) -> list[str]:
    text = re.sub(r"</p\s*>|<br\s*/?>", "\n", description or "", flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", text))
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def parse_description(description: str) -> dict:
    """Split a description like 'Chad Cronin - Matthew 12:15-21' (+ optional summary)."""
    lines = _lines(description)
    header: list[str] = []
    while lines and len(header) < 2 and len(lines[0]) <= 80:
        header.append(lines.pop(0))
    head = " | ".join(header)
    refs = find_refs(head, strict=True)

    rest = head
    for ref in reversed(refs):
        rest = rest[: ref.start] + " | " + rest[ref.end :]
    speaker = ""
    for piece in _SEPARATORS.split(rest):
        piece = re.sub(r"^Pastor\s+", "", piece.strip(" -–—|:,"))
        if piece and len(piece.split()) <= 4 and piece[0].isupper() and not speaker:
            if not re.match(r"(?i)a look at", piece):
                speaker = piece
    return {
        "speaker": speaker,
        "passage": "; ".join(r.label for r in refs),
        "summary": " ".join(lines),
    }


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60].strip("-") or "sermon"


def _duration(value: str | None) -> int:
    if not value:
        return 0
    seconds = 0
    for part in value.split(":"):
        seconds = seconds * 60 + int(float(part))
    return seconds


def fetch_feed(url: str = FEED_URL) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "sermon-archive/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read()


def parse_feed(xml: bytes) -> list[dict]:
    channel = ET.fromstring(xml).find("channel")
    tz = ZoneInfo(TIMEZONE)
    episodes = []
    for item in channel.iter("item"):
        enclosure = item.find("enclosure")
        if enclosure is None:
            continue
        published = parsedate_to_datetime(item.findtext("pubDate"))
        image = item.find(f"{ITUNES}image")
        episodes.append(
            {
                "guid": item.findtext("guid").strip(),
                "title": item.findtext("title").strip(),
                "date": published.astimezone(tz).date().isoformat(),
                "published": published.isoformat(),
                **parse_description(item.findtext("description") or ""),
                "duration": _duration(item.findtext(f"{ITUNES}duration")),
                "audio_url": enclosure.get("url"),
                "audio_bytes": int(enclosure.get("length") or 0),
                "link": (item.findtext("link") or "").strip(),
                "image": image.get("href") if image is not None else "",
            }
        )
    return episodes


def load_sermons(include_hidden: bool = False) -> list[dict]:
    """Every sermon record. Ones marked "hidden" in overrides.json are left out of the site."""
    sermons = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(SERMON_DIR.glob("*.json"))]
    return [s for s in sermons if include_hidden or not s.get("hidden")]


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def sync(xml: bytes) -> tuple[int, int]:
    existing = {s["guid"]: s for s in load_sermons(include_hidden=True)}
    used_ids = {s["id"] for s in existing.values()}
    overrides = json.loads(OVERRIDES.read_text(encoding="utf-8")) if OVERRIDES.exists() else {}
    added = updated = 0
    # Oldest first so id collisions resolve the same way on every run.
    for ep in sorted(parse_feed(xml), key=lambda e: e["published"]):
        old = existing.get(ep["guid"])
        if old:
            ep["id"] = old["id"]
        else:
            base = f"{ep['date']}-{_slugify(ep['title'])}"
            ep["id"], n = base, 2
            while ep["id"] in used_ids:
                ep["id"], n = f"{base}-{n}", n + 1
            used_ids.add(ep["id"])
        ep.update(overrides.get(ep["id"], {}))
        record = {"id": ep.pop("id"), **ep}
        if record != old:
            write_json(SERMON_DIR / f"{record['id']}.json", record)
            added, updated = added + (old is None), updated + (old is not None)
    return added, updated


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--feed-file", help="read the feed from a local file instead of the network")
    args = parser.parse_args()
    xml = Path(args.feed_file).read_bytes() if args.feed_file else fetch_feed()
    added, updated = sync(xml)
    print(f"{datetime.now():%H:%M:%S} sync: {added} new, {updated} updated, {len(load_sermons())} total")


if __name__ == "__main__":
    main()
