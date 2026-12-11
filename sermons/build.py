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

from . import CHURCH_NAME, CHURCH_URL, DATA, ROOT, SITE_TITLE, SITE_URL, SPOTIFY_SHOW_URL, TRANSCRIPT_DIR
from .bible import BOOK_NAMES, CHAPTERS, TESTAMENT, Ref, book_aliases, find_refs, slug
from .readings import bible, find_readings
from . import topics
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
    """Group sentence segments into readable paragraphs: start time + segment indexes."""
    out: list[dict] = []
    current: list[int] = []

    def flush() -> None:
        out.append({"t": int(segments[current[0]][0]), "segs": list(current)})
        current.clear()

    for i, seg in enumerate(segments):
        current.append(i)
        length = sum(len(segments[j][2]) for j in current)
        gap = segments[i + 1][0] - seg[1] if i + 1 < len(segments) else 0
        if length >= 700 or (length >= 250 and gap >= 1.5) or gap >= 6:
            flush()
    if current:
        flush()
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


def ref_attrs(ref: Ref) -> Markup:
    """Link + data attributes that let the page show the passage in a popover."""
    anchor = f"#c{ref.chapter}" if ref.chapter else ""
    packed = "|".join(
        str(x or "") for x in (slug(ref.book), ref.chapter, ref.verse, ref.end_chapter, ref.end_verse)
    )
    return Markup('href="%BASE%scripture/{}/{}" data-r="{}" data-label="{}"').format(
        slug(ref.book), anchor, packed, ref.label
    )


def linkify(text: str) -> Markup:
    """Wrap each reference found in the text in a link that opens the passage."""
    out, pos = [], 0
    for ref in find_refs(text):
        out.append(escape(text[pos : ref.start]))
        out.append(
            Markup('<a class="ref" {}>{}</a>').format(ref_attrs(ref), text[ref.start : ref.end])
        )
        pos = ref.end
    out.append(escape(text[pos:]))
    return Markup("").join(out)


def paragraph_html(indexes: list[int], segments: list[list], readings: dict[int, Ref]) -> Markup:
    """Paragraph text with references linked and Scripture readings tinted."""
    runs: list[list] = []  # [reading Ref or None, text]
    for i in indexes:
        ref, text = readings.get(i), segments[i][2]
        last = runs[-1] if runs else None
        if last and ref is None and last[0] is None:
            last[1] += " " + text
        elif last and ref and last[0] and (last[0].book, last[0].chapter) == (ref.book, ref.chapter):
            first = min(last[0].verse, ref.verse)
            end = max(last[0].end_verse or last[0].verse, ref.end_verse or ref.verse)
            last[0] = Ref(ref.book, ref.chapter, first, None, end if end > first else None)
            last[1] += " " + text
        else:
            runs.append([ref, text])
    parts = []
    for ref, text in runs:
        if ref is None:
            parts.append(linkify(text))
        else:
            parts.append(
                Markup(
                    '<span class="reading">{}</span>'
                    '<a class="rtag" data-pagefind-ignore title="Scripture reading" {}>{}</a>'
                ).format(linkify(text), ref_attrs(ref), ref.label)
            )
    return Markup(" ").join(parts)


def passage_text(refs: list[Ref], limit: int = 60) -> list[dict]:
    """BSB text for a sermon's passage, as blocks of numbered verses."""
    text = bible("bsb")
    blocks = []
    for ref in refs:
        verses = []
        for ch in ref.chapters:
            chapter = text.get(ref.book, [])[ch - 1 : ch]
            for n, verse in enumerate(chapter[0] if chapter else [], 1):
                if ref.verse is not None:
                    last_chapter = ref.end_chapter or ref.chapter
                    if ch == ref.chapter and n < ref.verse:
                        continue
                    end = ref.end_verse or (ref.verse if not ref.end_chapter else None)
                    if ch == last_chapter and end and n > end:
                        continue
                if verse:
                    verses.append({"n": n if len(ref.chapters) == 1 else f"{ch}:{n}", "text": verse})
        if verses:
            blocks.append(
                {"ref": ref, "verses": verses[:limit], "truncated": len(verses) > limit, "esv": esv_url(ref)}
            )
    return blocks


def esv_url(ref: Ref) -> str:
    return "https://www.esv.org/" + ref.label.replace(" ", "+") + "/"


def load() -> list[dict]:
    sermons = sorted(load_sermons(), key=lambda s: s["published"], reverse=True)
    valid_topics = set(topics.names())
    synonyms = topics.synonyms()
    for s in sermons:
        s["topics"], s["sections"], s["topic_synonyms"] = [], [], []
        s["year"] = s["date"][:4]
        s["date_long"] = long_date(s["date"])
        d = date.fromisoformat(s["date"])
        s["date_short"] = f"{d:%b} {d.day}"
        s["duration_text"] = clock(s["duration"]) if s["duration"] else ""
        s["passage_refs"] = find_refs(s["passage"], strict=True)
        s["books"] = list(dict.fromkeys(r.book for r in s["passage_refs"]))
        path = TRANSCRIPT_DIR / f"{s['id']}.json"
        generated = DATA / "summaries" / f"{s['id']}.json"
        if generated.exists():
            stored = json.loads(generated.read_text(encoding="utf-8"))
            s["summary"] = stored["summary"]
            s["topics"] = [t for t in stored.get("topics", []) if t in valid_topics]
            s["sections"] = [
                {**sec, "minutes": max(1, round((sec["end"] - sec["start"]) / 60))}
                for sec in stored.get("sections", [])
                if sec["topic"] in valid_topics and sec["topic"] not in s["topics"]
            ]
        s["paragraphs"], s["mentions"], s["reading_count"] = [], [], 0
        s["passage_text"] = passage_text(s["passage_refs"])
        s["passage_verses"] = sum(len(b["verses"]) for b in s["passage_text"])
        if path.exists():
            segments = json.loads(path.read_text(encoding="utf-8"))["segments"]
            spoken = transcript_refs(segments)
            readings = find_readings(segments, s["passage_refs"] + [r for r, _ in spoken])
            s["reading_count"] = len(readings)
            s["paragraphs"] = paragraphs(segments)
            s["topic_synonyms"] = [w for t in s["topics"] for w in synonyms.get(t, [])]
            starts = {sec["start"]: sec for sec in s["sections"]}
            for p in s["paragraphs"]:
                p["section"] = starts.get(p["t"])
                p["html"] = paragraph_html(p["segs"], segments, readings)
            # Collapse repeats: one entry per distinct reference, first time it's heard.
            seen: dict[str, dict] = {}
            for ref, t in spoken:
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


def chapter_refs(entry: dict) -> dict:
    """One book's references in the compact form search uses: for each chapter, the sermons
    preached from it and the ones that mention it, each with the verses covered in that
    chapter ([first, last]; the whole chapter is [1, 999])."""

    def span(ref: Ref, chapter: int) -> list[int]:
        if ref.verse is None:
            return [1, 999]
        last_chapter = ref.end_chapter or ref.chapter
        lo = ref.verse if ref.chapter == chapter else 1
        hi = (ref.end_verse or ref.verse) if last_chapter == chapter else 999
        return [lo, hi]

    def who(s: dict) -> dict:
        return {"id": s["id"], "title": s["title"], "date": s["date_long"], "speaker": s["speaker"]}

    out = {}
    for n, ch in entry["chapters"].items():
        out[n] = {
            "preached": [{**who(e["sermon"]), "label": e["ref"].label, "v": span(e["ref"], n)} for e in ch["primary"]],
            "mentioned": [
                {**who(e["sermon"]), "label": m["ref"].label, "v": span(m["ref"], n), "t": m["t"]}
                for e in ch["mentions"]
                for m in e["items"]
                if n in m["ref"].chapters
            ],
        }
    return out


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
    env.filters["topicslug"] = topics.topic_slug
    env.globals.update(
        base=base,
        site_title=SITE_TITLE,
        church_name=CHURCH_NAME,
        church_url=CHURCH_URL,
        spotify_url=SPOTIFY_SHOW_URL,
        site_url=SITE_URL,
    )

    # Empty dist/ rather than deleting it, so a preview server running in it keeps working.
    DIST.mkdir(exist_ok=True)
    for child in DIST.iterdir():
        shutil.rmtree(child) if child.is_dir() else child.unlink()
    shutil.copytree(HERE / "static", DIST / "assets")
    shutil.copy(HERE / "static" / "favicon.ico", DIST / "favicon.ico")  # browsers ask for /favicon.ico

    def render(template: str, out: str, **ctx) -> None:
        path = DIST / out
        path.parent.mkdir(parents=True, exist_ok=True)
        ctx["page_url"] = f"{SITE_URL}/{out.removesuffix('index.html')}"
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

    by_topic: dict[str, list] = defaultdict(list)
    for s in sermons:
        for t in s["topics"]:
            by_topic[t].append(s)
    parts: dict[str, list] = defaultdict(list)
    for s in sermons:
        for sec in s["sections"]:
            parts[sec["topic"]].append({"sermon": s, **sec})
    groups = [
        {
            "name": g["group"],
            "topics": [
                {
                    "name": t["name"],
                    "about": t.get("about", ""),
                    "synonyms": t.get("synonyms", []),
                    "slug": topics.topic_slug(t["name"]),
                    "sermons": by_topic[t["name"]],
                    "parts": parts[t["name"]],
                }
                for t in g["topics"]
                if by_topic[t["name"]] or parts[t["name"]]
            ],
        }
        for g in topics.groups()
    ]
    groups = [g for g in groups if g["topics"]]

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
        book_aliases={alias.lower(): [name, slug(name)] for alias, name in book_aliases().items()},
        topic_index=[
            {
                "name": t["name"],
                "about": t["about"],
                "synonyms": t["synonyms"],
                "url": f"topics/{t['slug']}/",
                "sermons": len(t["sermons"]),
                "sections": len(t["parts"]),
            }
            for g in groups
            for t in g["topics"]
        ],
    )
    render("all.html", "all/index.html", years=sorted(years.items(), reverse=True), total=len(sermons))
    render("speakers.html", "speakers/index.html", speakers=speaker_list)
    render("scripture.html", "scripture/index.html", books=book_stats)
    render(
        "topics.html",
        "topics/index.html",
        groups=groups,
        tagged=sum(bool(s["topics"]) for s in sermons),
        total=len(sermons),
    )
    for g in groups:
        for t in g["topics"]:
            render("topic.html", f"topics/{t['slug']}/index.html", t=t, group=g["name"])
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
    # One file per book of who preached from or mentioned each chapter, fetched when someone
    # searches for a reference like "Matthew 12" or "John 1:23".
    for name in BOOK_NAMES:
        path = DIST / "refs" / f"{slug(name)}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(chapter_refs(index[name]), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    # One small file per chapter, fetched when a reader opens a passage.
    for name, chapters in bible("bsb").items():
        folder = DIST / "bible" / slug(name)
        folder.mkdir(parents=True, exist_ok=True)
        for n, verses in enumerate(chapters, 1):
            (folder / f"{n}.json").write_text(
                json.dumps(verses, ensure_ascii=False, separators=(",", ":")), encoding="utf-8"
            )
    # The newest sermon, for the church website's "Latest sermon" card.
    newest = sermons[0]
    latest = {
        "id": newest["id"],
        "title": newest["title"],
        "date": newest["date_long"],
        "speaker": newest["speaker"],
        "passage": newest["passage"],
        "minutes": round(newest["duration"] / 60) if newest["duration"] else None,
        "summary": newest.get("summary", ""),
        "topics": newest["topics"],
        "url": f"{SITE_URL}/sermon/{newest['id']}/",
        "count": len(sermons),
    }
    (DIST / "latest.json").write_text(json.dumps(latest, ensure_ascii=False), encoding="utf-8")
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
