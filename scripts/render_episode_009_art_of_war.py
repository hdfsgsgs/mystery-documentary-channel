#!/usr/bin/env python3
"""Render Episode 009: The Art of War full audiobook video."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import edge_tts
import requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
VOICE = "en-US-ChristopherNeural"
BOOK_URL = "https://www.gutenberg.org/cache/epub/17405/pg17405.txt"
IMAGE_URL = "https://live.staticflickr.com/2823/9873714545_9a13b2ed8d_o.jpg"
IMAGE_PAGE = "https://commons.wikimedia.org/wiki/File:Sunzi,_Author_of_Art_of_War_(9873714545).jpg"
FPS = 24


def run(cmd):
    result = subprocess.run(cmd, check=True, text=True, capture_output=True)
    return result.stdout.strip()


def probe_duration(path):
    return float(run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path)
    ]))


def get_book_text():
    response = requests.get(
        BOOK_URL,
        headers={"User-Agent": "DocumentaryFactory/1.0 audiobook production"},
        timeout=90
    )
    response.raise_for_status()
    raw = response.content.decode("utf-8", errors="replace")
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    start = re.search(r"CHAPTER\s+I\.\s*LAYING\s+PLANS", raw, re.IGNORECASE)
    if not start:
        raise RuntimeError("Could not locate Chapter I in the Project Gutenberg source")
    end = re.search(r"\*\*\*\s*END OF THE PROJECT GUTENBERG EBOOK", raw[start.start():], re.I)
    text = raw[start.start(): start.start() + end.start()] if end else raw[start.start():]
    # Remove isolated page numbers and normalize line wrapping without changing wording.
    lines = []
    for line in text.splitlines():
        line = line.strip()
        if not line or re.fullmatch(r"\d{1,4}", line):
            if not line:
                lines.append("")
            continue
        if "PROJECT GUTENBERG" in line.upper() or line.startswith("http"):
            continue
        lines.append(line)
    paragraphs, current = [], []
    for line in lines:
        if not line:
            if current:
                paragraphs.append(" ".join(current))
                current = []
        else:
            current.append(line)
    if current:
        paragraphs.append(" ".join(current))
    cleaned = "\n\n".join(paragraphs).strip()
    # Check that the unabridged text still contains all thirteen chapter headings.
    for numeral in ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII", "XIII"):
        if not re.search(rf"CHAPTER\s+{numeral}\b", cleaned, re.I):
            raise RuntimeError(f"Missing expected chapter heading: {numeral}")
    words = len(re.findall(r"\b[\w’'-]+\b", cleaned))
    if words < 4000:
        raise RuntimeError(f"Downloaded text looks incomplete: only {words} words")
    return cleaned, words


def make_chunks(text, limit=2300):
    chunks, current = [], ""
    for paragraph in text.split("\n\n"):
        for sentence in re.split(r"(?<=[.!?])\s+", paragraph.strip()):
            if not sentence:
                continue
            piece = ""
            for word in sentence.split():
                candidate = f"{piece} {word}".strip()
                if len(candidate) > limit and piece:
                    chunks.append(piece)
                    piece = word
                else:
                    piece = candidate
            if piece:
                candidate = f"{current} {piece}".strip()
                if len(candidate) > limit and current:
                    chunks.append(current)
                    current = piece
                else:
                    current = candidate
    if current:
        chunks.append(current)
    if not chunks or max(map(len, chunks)) > limit:
        raise RuntimeError("Could not split narration safely for TTS")
    return chunks


async def save_tts(text, target, number):
    last_error = None
    for attempt in range(4):
        try:
            await edge_tts.Communicate(
                text, VOICE, rate="-5%", volume="+0%", pitch="-1Hz"
            ).save(str(target))
            if target.exists() and target.stat().st_size > 1000:
                return
            raise RuntimeError("TTS returned an empty audio file")
        except Exception as exc:
            last_error = exc
            if attempt < 3:
                await asyncio.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"Voice chunk {number} failed after retries: {last_error}")


async def main():
    for executable in ("ffmpeg", "ffprobe"):
        if shutil.which(executable) is None:
            raise RuntimeError(f"Missing required executable: {executable}")

    OUT.mkdir(parents=True, exist_ok=True)
    work = OUT / "art-of-war-work"
    work.mkdir(exist_ok=True)

    narration_text, words = get_book_text()
    chunks = make_chunks(narration_text)
    print(f"Book text: {words} words; {len(chunks)} TTS chunks; voice={VOICE}")
    (work / "art-of-war-source.txt").write_text(narration_text, encoding="utf-8")

    mp3_parts = []
    for index, chunk in enumerate(chunks, 1):
        part = work / f"voice-{index:03d}.mp3"
        print(f"Generating narration {index}/{len(chunks)}")
        await save_tts(chunk, part, index)
        mp3_parts.append(part)

    concat_list = work / "voice-list.txt"
    concat_list.write_text(
        "".join(f"file '{part.as_posix()}'\n" for part in mp3_parts),
        encoding="utf-8"
    )
    narration = OUT / "episode-009-art-of-war-full-narration.mp3"
    run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c:a", "libmp3lame", "-q:a", "2", str(narration)
    ])
    duration = probe_duration(narration)
    minutes = duration / 60.0
    print(f"Narration duration: {minutes:.2f} minutes")

    # Create a full 1080p audiobook video using one still image and a very slow zoom.
    image_path = work / "sun-tzu-cover.jpg"
    image_response = requests.get(IMAGE_URL, headers={"User-Agent": "DocumentaryFactory/1.0"}, timeout=90)
    image_response.raise_for_status()
    image_path.write_bytes(image_response.content)
    if image_path.stat().st_size < 10000:
        raise RuntimeError("Downloaded cover image is unexpectedly small")

    video = OUT / "episode-009-art-of-war-full-1080p.mp4"
    frame_count = max(1, int(duration * FPS))
    zoom_filter = (
        "scale=1920:1080:force_original_aspect_ratio=increase,"
        "crop=1920:1080,"
        f"zoompan=z='min(zoom+0.0000015,1.10)':d={frame_count}:"
        "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        "s=1920x1080:fps=24,format=yuv420p"
    )
    print(f"Rendering 1080p video: {minutes:.2f} minutes; {frame_count} frames")
    run([
        "ffmpeg", "-y", "-loop", "1", "-framerate", str(FPS), "-i", str(image_path),
        "-i", str(narration), "-vf", zoom_filter, "-t", f"{duration:.3f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "24",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", "-shortest", str(video)
    ])

    report = {
        "episode": "009",
        "title": "The Art of War by Sun Tzu | Full Audiobook",
        "book": "The Art of War",
        "author": "Sun Tzu",
        "translator": "Lionel Giles (1910)",
        "text_source": BOOK_URL,
        "text_license_note": "Project Gutenberg identifies the 1910 Lionel Giles translation as public domain in the United States. Check local law outside the United States.",
        "image_source": IMAGE_PAGE,
        "words": words,
        "chapters": 13,
        "voice": VOICE,
        "duration_seconds": round(duration, 2),
        "duration_minutes": round(minutes, 2),
        "narration": narration.name,
        "video": video.name,
        "resolution": "1920x1080",
        "fps": FPS,
        "music": False,
        "sound_effects": False,
        "delivery": "full audiobook video with one still image and slow cinematic zoom"
    }
    (OUT / "episode-009-render-report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print("AUDIOBOOK VIDEO GENERATION SUCCESS")
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)

# Trigger revision for the narration-only audiobook render.
