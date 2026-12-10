"""Build the static site into dist/ and index it with Pagefind."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from . import CHURCH_NAME, CHURCH_URL, ROOT, SITE_TITLE, SPOTIFY_SHOW_URL, TRANSCRIPT_DIR
from .bible import BOOK_NAMES, CHAPTERS, TESTAMENT, Ref, find_refs, slug
from .sync import load_sermons

HERE = Path(__file__).parent
DIST = ROOT / "dist"


def clock(seconds: float) -> str:
    s = int(seconds)
    h, m, s = s // 3600, s % 3600 // 60, s % 60
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


def long_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%B} {d.day}, {d.year}"


def paragraphs(segments: list[list]) -> list[dict]:
    """Group sentence segments into readable paragraphs with a start time."""
    out: list[dict] = []
    current: list[list] = []
    for i, seg in enumerate(segments):
        current.append(seg)
        length = sum(len(s[2]) for s in current)
        gap = segments[i + 1][0] - seg[1] if i + 1 < len(segments) else 0
        if length >= 700 or (length >= 250 and gap >= 1.5) or gap >= 6:
            out.append({"t": int(current[0][0]), "text": " ".join(s[2] for s in current)})
            current = []
    if current:
        out.append({"t": int(current[0][0]), "text": " ".join(s[2] for s in current)})
    return out


def transcript_refs(segments: list[list]) -> list[tuple[Ref, int]]:
    """Scripture references spoken in a transcript, each with its timestamp."""
    text, starts = "", []
    for seg in segments:
        starts.append((len(text), seg[0]))
        text += seg[2] + " "
    found = []
    idx = 0
    for ref in find_refs(text):
        while idx + 1 < len(starts) and starts[idx + 1][0] <= ref.start:
            idx += 1
        found.append((ref, int(starts[idx][1])))
    return found


def linkify(text: str, refs: list[Ref]) -> Markup:
    """Wrap each reference found in a paragraph in a link to its scripture page."""
    out, pos = [], 0
    for ref in refs:
        anchor = f"#c{ref.chapter}" if ref.chapter else ""
        out.append(escape(text[pos : ref.start]))
        out.append(
            Markup('<a class="ref" href="{}scripture/{}/{}">{}</a>').format(
                Markup("%BASE%"), slug(ref.book), anchor, text[ref.start : ref.end]
            )
        )
        pos = ref.end
    out.append(escape(text[pos:]))
    return Markup("").join(out)


def load() -> list[dict]:
    sermons = sorted(load_sermons(), key=lambda s: s["published"], reverse=True)
    for s in sermons:
        s["year"] = s["date"][:4]
        s["date_long"] = long_date(s["date"])
        d = date.fromisoformat(s["date"])
        s["date_short"] = f"{d:%b} {d.day}"
        s["duration_text"] = clock(s["duration"]) if s["duration"] else ""
        s["passage_refs"] = find_refs(s["passage"], strict=True)
        s["books"] = list(dict.fromkeys(r.book for r in s["passage_refs"]))
        path = TRANSCRIPT_DIR / f"{s['id']}.json"
        s["paragraphs"], s["mentions"] = [], []
        if path.exists():
            segments = json.loads(path.read_text(encoding="utf-8"))["segments"]
            s["paragraphs"] = paragraphs(segments)
            for p in s["paragraphs"]:
                p["html"] = linkify(p["text"], find_refs(p["text"]))
            # Collapse repeats: one entry per distinct reference, first time it's heard.
            seen: dict[str, dict] = {}
            for ref, t in transcript_refs(segments):
                entry = seen.setdefault(ref.label, {"ref": ref, "t": t, "count": 0})
                entry["count"] += 1
            s["mentions"] = sorted(seen.values(), key=lambda m: m["ref"].sort_key)
        s["has_transcript"] = bool(s["paragraphs"])
    return sermons


def scripture_index(sermons: list[dict]) -> dict:
    """book -> {'whole': [...], 'chapters': {n: {'primary': [...], 'mentions': [...]}}}"""
    index = {
        b: {"whole": [], "chapters": defaultdict(lambda: {"primary": [], "mentions": []})}
        for b in BOOK_NAMES
    }
    for s in sermons:
        primary_chapters = set()
        for ref in s["passage_refs"]:
            if ref.chapter is None:
                index[ref.book]["whole"].append({"sermon": s, "ref": ref})
            for ch in ref.chapters:
                primary_chapters.add((ref.book, ch))
                index[ref.book]["chapters"][ch]["primary"].append({"sermon": s, "ref": ref})
        by_chapter: dict[tuple, list] = defaultdict(list)
        for m in s["mentions"]:
            for ch in m["ref"].chapters:
                if (m["ref"].book, ch) not in primary_chapters:
                    by_chapter[(m["ref"].book, ch)].append(m)
        for (book, ch), mentions in by_chapter.items():
            index[book]["chapters"][ch]["mentions"].append(
                {"sermon": s, "items": mentions, "t": min(m["t"] for m in mentions)}
            )
    for book in index.values():
        for ch in book["chapters"].values():
            ch["primary"].sort(key=lambda e: (e["ref"].verse or 0, e["sermon"]["date"]))
            ch["mentions"].sort(key=lambda e: e["sermon"]["date"], reverse=True)
    return index


def build(base: str, run_pagefind: bool = True) -> None:
    base = "/" + base.strip("/") + "/" if base.strip("/") else "/"
    env = Environment(
        loader=FileSystemLoader(HERE / "templates"),
        autoescape=select_autoescape(["html"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["clock"] = clock
    env.filters["bookslug"] = slug
    env.globals.update(
        base=base,
        site_title=SITE_TITLE,
        church_name=CHURCH_NAME,
        church_url=CHURCH_URL,
        spotify_url=SPOTIFY_SHOW_URL,
    )

    # Empty dist/ rather than deleting it, so a preview server running in it keeps working.
    DIST.mkdir(exist_ok=True)
    for child in DIST.iterdir():
        shutil.rmtree(child) if child.is_dir() else child.unlink()
    shutil.copytree(HERE / "static", DIST / "assets")

    def render(template: str, out: str, **ctx) -> None:
        path = DIST / out
        path.parent.mkdir(parents=True, exist_ok=True)
        html = env.get_template(template).render(**ctx).replace("%BASE%", base)
        path.write_text(html, encoding="utf-8")

    sermons = load()
    index = scripture_index(sermons)
    transcribed = sum(s["has_transcript"] for s in sermons)

    speakers: dict[str, list] = defaultdict(list)
    years: dict[str, list] = defaultdict(list)
    for s in sermons:
        years[s["year"]].append(s)
        if s["speaker"]:
            speakers[s["speaker"]].append(s)
    speaker_list = sorted(speakers.items(), key=lambda kv: (-len(kv[1]), kv[0]))

    book_stats = []
    for name in BOOK_NAMES:
        entry = index[name]
        preached = {e["sermon"]["id"] for c in entry["chapters"].values() for e in c["primary"]}
        preached |= {e["sermon"]["id"] for e in entry["whole"]}
        mentioned = {e["sermon"]["id"] for c in entry["chapters"].values() for e in c["mentions"]}
        book_stats.append(
            {
                "name": name,
                "testament": TESTAMENT[name],
                "preached": len(preached),
                "mentioned": len(mentioned - preached),
            }
        )

    render(
        "index.html",
        "index.html",
        recent=sermons[:12],
        total=len(sermons),
        transcribed=transcribed,
        first_year=min(years),
    )
    render("all.html", "all/index.html", years=sorted(years.items(), reverse=True), total=len(sermons))
    render("speakers.html", "speakers/index.html", speakers=speaker_list)
    render("scripture.html", "scripture/index.html", books=book_stats)
    for i, s in enumerate(sermons):
        render(
            "sermon.html",
            f"sermon/{s['id']}/index.html",
            s=s,
            newer=sermons[i - 1] if i else None,
            older=sermons[i + 1] if i + 1 < len(sermons) else None,
        )
    for name in BOOK_NAMES:
        entry = index[name]
        chapters = [
            {"n": n, **entry["chapters"][n]}
            for n in range(1, CHAPTERS[name] + 1)
            if n in entry["chapters"]
        ]
        render(
            "book.html",
            f"scripture/{slug(name)}/index.html",
            book=name,
            whole=entry["whole"],
            chapters=chapters,
            chapter_word="Psalm" if name == "Psalms" else "Chapter",
        )
    (DIST / ".nojekyll").write_text("", encoding="utf-8")
    print(f"built {len(sermons)} sermon pages ({transcribed} with transcripts) -> {DIST}")

    if run_pagefind:
        subprocess.run(
            [sys.executable, "-m", "pagefind", "--site", str(DIST)], check=True
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", default="/", help="URL path the site is served from, e.g. /sermons/")
    parser.add_argument("--no-pagefind", action="store_true")
    args = parser.parse_args()
    build(args.base, run_pagefind=not args.no_pagefind)


if __name__ == "__main__":
    main()
