"""Transcribe sermons that don't have a transcript yet.

Uses the GPU when CUDA is available (install with `uv sync --extra gpu`),
otherwise falls back to CPU. Safe to interrupt and re-run: each transcript is
written atomically as soon as it finishes.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from . import TRANSCRIPT_DIR
from .sync import load_sermons, write_json

DEFAULT_MODEL = "large-v3-turbo"
# Nudges Whisper toward "Romans 8:28" style references and correct local names.
PROMPT = (
    "A sermon from Providence Fellowship in Harvest, Alabama. Turn in your Bibles to "
    "Romans 8:28, 1 Corinthians 13:4-7, and Psalm 23."
)


def _add_cuda_dlls() -> None:
    """Make pip-installed cuBLAS/cuDNN DLLs loadable on Windows."""
    if os.name != "nt":
        return
    for pkg in ("nvidia.cublas", "nvidia.cudnn"):
        try:
            spec = importlib.util.find_spec(pkg)
        except ModuleNotFoundError:
            continue
        if not spec or not spec.submodule_search_locations:
            continue
        bin_dir = Path(list(spec.submodule_search_locations)[0]) / "bin"
        if bin_dir.is_dir():
            os.add_dll_directory(str(bin_dir))
            os.environ["PATH"] = f"{bin_dir}{os.pathsep}{os.environ['PATH']}"


def load_model(model_name: str, device: str):
    _add_cuda_dlls()
    import ctranslate2
    from faster_whisper import BatchedInferencePipeline, WhisperModel

    if device == "auto":
        device = "cuda" if ctranslate2.get_cuda_device_count() > 0 else "cpu"
    compute_type = "float16" if device == "cuda" else "int8"
    print(f"loading {model_name} on {device} ({compute_type})", flush=True)
    model = WhisperModel(model_name, device=device, compute_type=compute_type)
    return BatchedInferencePipeline(model), device


def download(url: str, dest: Path) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "sermon-archive/1.0"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as out:
                while chunk := resp.read(1 << 20):
                    out.write(chunk)
            return
        except OSError:
            if attempt == 3:
                raise
            time.sleep(5 * (attempt + 1))


def transcribe(pipeline, audio: Path, batch_size: int) -> dict:
    segments, info = pipeline.transcribe(
        str(audio),
        language="en",
        batch_size=batch_size,
        initial_prompt=PROMPT,
        vad_filter=True,
        word_timestamps=True,
    )
    words = [(w.start, w.end, w.word) for s in segments for w in (s.words or [])]
    return {"duration": round(info.duration, 2), "segments": sentences(words)}


def sentences(words: list[tuple[float, float, str]], max_chars: int = 400) -> list[list]:
    """Regroup word timings into sentence-sized segments: [start, end, text]."""
    rows: list[list] = []
    current: list[tuple[float, float, str]] = []

    def flush() -> None:
        text = "".join(w[2] for w in current).strip()
        if text:
            rows.append([round(current[0][0], 2), round(current[-1][1], 2), text])
        current.clear()

    for i, word in enumerate(words):
        current.append(word)
        token = word[2].strip()
        length = sum(len(w[2]) for w in current)
        nxt = words[i + 1][2].strip() if i + 1 < len(words) else ""
        ends_sentence = token.endswith((".", "?", "!", '."', '?"', '!"')) and not token.endswith("...")
        # Don't split on abbreviations/initials like "Dr." or "v." followed by lowercase.
        if (ends_sentence and length >= 40 and (not nxt or not nxt[0].islower())) or (
            length >= max_chars and token.endswith((",", ";", ":", "..."))
        ) or length >= max_chars * 2:
            flush()
    if current:
        flush()
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, help="transcribe at most this many sermons")
    parser.add_argument(
        "--max-pending",
        type=int,
        help="do nothing if more than this many sermons are waiting (keeps CI from "
        "attempting a backlog that should be run on a GPU)",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--device", default="auto", choices=["auto", "cuda", "cpu"])
    parser.add_argument("--batch-size", type=int)
    parser.add_argument("--only", help="transcribe just this sermon id (overwrites)")
    parser.add_argument(
        "--oldest-first",
        action="store_true",
        help="work from the oldest sermon forward (lets a second machine take the other end)",
    )
    args = parser.parse_args()

    sermons = sorted(load_sermons(), key=lambda s: s["published"], reverse=not args.oldest_first)
    if args.only:
        pending = [s for s in sermons if s["id"] == args.only]
    else:
        pending = [s for s in sermons if not (TRANSCRIPT_DIR / f"{s['id']}.json").exists()]
    print(f"{len(pending)} of {len(sermons)} sermons need transcripts", flush=True)
    if args.max_pending is not None and len(pending) > args.max_pending:
        print(f"more than {args.max_pending} pending; skipping (run the backlog locally)")
        return
    pending = pending[: args.limit] if args.limit else pending
    if not pending:
        return

    pipeline, device = load_model(args.model, args.device)
    batch_size = args.batch_size or (8 if device == "cuda" else 4)
    failures = 0
    total_audio = total_wall = 0.0
    with tempfile.TemporaryDirectory() as tmp:
        for i, sermon in enumerate(pending, 1):
            audio = Path(tmp) / "audio.mp3"
            started = time.time()
            try:
                download(sermon["audio_url"], audio)
                result = transcribe(pipeline, audio, batch_size)
            except Exception as exc:  # keep going; a re-run retries failures
                failures += 1
                print(f"[{i}/{len(pending)}] FAILED {sermon['id']}: {exc!r}", flush=True)
                continue
            finally:
                audio.unlink(missing_ok=True)
            write_json(TRANSCRIPT_DIR / f"{sermon['id']}.json", {"model": args.model, **result})
            wall = time.time() - started
            total_audio, total_wall = total_audio + result["duration"], total_wall + wall
            print(
                f"[{i}/{len(pending)}] {sermon['id']}: {result['duration'] / 60:.0f} min audio "
                f"in {wall:.0f}s ({result['duration'] / wall:.0f}x), "
                f"{len(result['segments'])} segments",
                flush=True,
            )
    if total_wall:
        print(f"done: {total_audio / 3600:.1f} h audio in {total_wall / 60:.1f} min, {failures} failed")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
