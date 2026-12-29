#!/usr/bin/env python3
"""Render Episode 013: The $500 Million Art Heist That Was Never Solved."""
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
SOURCE = ROOT / "scripts/episode-013-gardner-art-heist-voice.md"
OUT = ROOT / "output"
WORK = OUT / "gardner-art-heist-work"
VOICE = "en-US-ChristopherNeural"
IMAGE_URL = "https://commons.wikimedia.org/wiki/Special:Redirect/file/Empty_Frames_at_Isabella_Stewart_Gardner_Museum.jpg"
IMAGE_PAGE = "https://commons.wikimedia.org/wiki/File:Empty_Frames_at_Isabella_Stewart_Gardner_Museum.jpg"
IMAGE_CREDIT = "Federal Bureau of Investigation (FBI), public-domain photograph; image shows an empty frame after the 1990 theft."
FPS = 24


def run(cmd):
    result = subprocess.run(cmd, check=True, text=True, capture_output=True)
    return result.stdout.strip()


def probe_duration(path):
    return float(run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", str(path)
    ]))


def clean_script(path):
    paragraphs, current = [], []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            if current:
                paragraphs.append(" ".join(current))
                current = []
            continue
        if line.startswith("#") or line == "---" or line.startswith("["):
            continue
        current.append(line)
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(paragraphs).strip()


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
                text, VOICE, rate="-10%", volume="+0%", pitch="-1Hz"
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
    WORK.mkdir(parents=True, exist_ok=True)

    narration_text = clean_script(SOURCE)
    words = len(re.findall(r"\b[\w’'-]+\b", narration_text))
    if words < 3000:
        raise RuntimeError(f"Script is too short for the target episode: {words} words")

    chunks = make_chunks(narration_text)
    print(f"Script: {words} words; {len(chunks)} TTS chunks; voice={VOICE}")

    mp3_parts = []
    for index, chunk in enumerate(chunks, 1):
        part = WORK / f"voice-{index:03d}.mp3"
        print(f"Generating narration {index}/{len(chunks)}")
        await save_tts(chunk, part, index)
        mp3_parts.append(part)

    concat_list = WORK / "voice-list.txt"
    concat_list.write_text(
        "".join(f"file '{part.as_posix()}'\n" for part in mp3_parts),
        encoding="utf-8"
    )
    raw_narration = WORK / "narration-unadjusted.mp3"
    run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c:a", "libmp3lame", "-q:a", "2", str(raw_narration)
    ])

    raw_duration = probe_duration(raw_narration)
    tempo = min(1.10, max(0.95, raw_duration / (24.0 * 60.0)))
    narration = OUT / "episode-013-gardner-art-heist-full-narration.mp3"
    run([
        "ffmpeg", "-y", "-i", str(raw_narration), "-filter:a", f"atempo={tempo:.4f}",
        "-c:a", "libmp3lame", "-q:a", "2", str(narration)
    ])
    duration = probe_duration(narration)
    minutes = duration / 60.0
    print(f"Narration duration: {minutes:.2f} minutes; atempo={tempo:.4f}")
    if not 20.0 <= minutes <= 30.0:
        raise RuntimeError(
            f"Narration is {minutes:.2f} minutes; required 20–30 minutes. Video not rendered."
        )

    image = WORK / "gardner-museum-empty-frame-public-domain.jpg"
    response = requests.get(
        IMAGE_URL,
        headers={"User-Agent": "DocumentaryFactory/1.0 (educational video production)"},
        timeout=120
    )
    response.raise_for_status()
    if not response.headers.get("Content-Type", "").lower().startswith("image/"):
        raise RuntimeError("Wikimedia Commons did not return an image")
    image.write_bytes(response.content)
    if image.stat().st_size < 100000:
        raise RuntimeError("Background image download is unexpectedly small")

    image_info = json.loads(run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "json", str(image)
    ]))
    stream = image_info["streams"][0]
    if stream["width"] < 1920 or stream["height"] < 1080:
        raise RuntimeError(
            f"Source image resolution too small: {stream['width']}x{stream['height']}"
        )

    video = OUT / "episode-013-gardner-art-heist-full-1080p.mp4"
    vf = (
        "scale=2400:1800:force_original_aspect_ratio=increase:flags=lanczos,"
        "crop=2400:1350,"
        f"zoompan=z='min(zoom+0.0000022,1.08)':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d=1:s=1920x1080:fps={FPS},format=yuv420p"
    )
    run([
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(FPS), "-i", str(image),
        "-i", str(narration),
        "-vf", vf,
        "-map", "0:v:0", "-map", "1:a:0",
        "-t", f"{duration:.3f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(video)
    ])

    report = {
        "episode": "013",
        "title": "The $500 Million Art Heist That Was Never Solved",
        "subject": "The 1990 Isabella Stewart Gardner Museum theft in Boston",
        "words": words,
        "voice": VOICE,
        "duration_seconds": round(duration, 2),
        "duration_minutes": round(minutes, 2),
        "voice_atempo": round(tempo, 4),
        "video": video.name,
        "narration": narration.name,
        "resolution": "1920x1080",
        "fps": FPS,
        "visual": "single high-resolution FBI public-domain photograph of an empty frame after the theft, with very slow Ken Burns zoom",
        "music": False,
        "sound_effects": False,
        "audio": "Narration only; no music or sound effects.",
        "image_source": IMAGE_PAGE,
        "image_credit": IMAGE_CREDIT,
        "research_sources": [
            "https://www.gardnermuseum.org/about/theft",
            "https://www.fbi.gov/wanted/seeking-info/stolen-museum-artwork",
            "https://www.justice.gov/usao-ma/pr/fbi-provides-new-information-regarding-1990-isabella-stewart-gardner-museum-art",
            "https://www.ap.org/news-highlights/spotlights/2026/inside-the-worlds-largest-art-heist-when-over-500m-of-paintings-were-stolen-from-a-boston-museum/"
        ],
        "editorial_note": "Allegations and investigative theories are attributed and distinguished from proven facts. No suspect is presented as convicted of this theft.",
        "script_sha256": hashlib.sha256(narration_text.encode("utf-8")).hexdigest()
    }
    (OUT / "episode-013-render-report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8"
    )
    print("RENDER SUCCESS")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
