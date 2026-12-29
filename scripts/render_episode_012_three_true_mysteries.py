#!/usr/bin/env python3
"""Render Episode 012: Three True Mysteries That Still Feel Impossible."""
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
SOURCE = ROOT / "scripts/episode-012-three-true-mysteries-voice.md"
OUT = ROOT / "output"
WORK = OUT / "three-true-mysteries-work"
VOICE = "en-US-ChristopherNeural"
IMAGE_URL = "https://images.unsplash.com/photo-1748374332209-32b194de0091?auto=format&fit=crop&fm=jpg&ixid=NHwxMjA3fDA%3D&ixlib=rb-4.1.0&q=85&w=3200"
IMAGE_PAGE = "https://unsplash.com/photos/lighthouse-stands-on-a-rocky-island-under-stormy-skies-AwSL9YRVO08"
IMAGE_CREDIT = "Photo by John Thomas (@capturelight) on Unsplash; free to use under the Unsplash License."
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
    # Keep the story in the project's 20–30 minute target range, aiming at 24 minutes.
    tempo = min(1.10, max(0.95, raw_duration / (24.0 * 60.0)))
    narration = OUT / "episode-012-three-true-mysteries-full-narration.mp3"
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

    image = WORK / "three-true-mysteries-storm-lighthouse.jpg"
    response = requests.get(
        IMAGE_URL,
        headers={"User-Agent": "DocumentaryFactory/1.0 (educational video production)"},
        timeout=120
    )
    response.raise_for_status()
    if not response.headers.get("Content-Type", "").lower().startswith("image/"):
        raise RuntimeError("Unsplash did not return an image")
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

    # A quiet, original brown-noise atmosphere suggests distant wind and sea.
    # It is continuous and deliberately mixed far below the narration; no jump scares.
    ambience = WORK / "subtle-wind-and-sea-ambience.wav"
    run([
        "ffmpeg", "-y",
        "-f", "lavfi", "-i",
        f"anoisesrc=color=brown:amplitude=0.08:sample_rate=22050:duration={duration:.3f}",
        "-af",
        f"lowpass=f=220,highpass=f=35,volume=0.16,afade=t=in:st=0:d=8,afade=t=out:st={max(duration - 12.0, 0.0):.3f}:d=12",
        "-ac", "1", str(ambience)
    ])

    video = OUT / "episode-012-three-true-mysteries-full-1080p.mp4"
    vf = (
        "scale=2400:1800:force_original_aspect_ratio=increase:flags=lanczos,"
        "crop=2400:1350,"
        f"zoompan=z='min(zoom+0.0000022,1.08)':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d=1:s=1920x1080:fps={FPS},format=yuv420p"
    )
    audio_filter = (
        "[2:a]volume=1.0[amb];"
        "[1:a][amb]amix=inputs=2:duration=first:dropout_transition=3,"
        "alimiter=limit=0.96[aout]"
    )
    run([
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(FPS), "-i", str(image),
        "-i", str(narration),
        "-i", str(ambience),
        "-filter_complex", audio_filter,
        "-vf", vf,
        "-map", "0:v:0", "-map", "[aout]",
        "-t", f"{duration:.3f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(video)
    ])

    report = {
        "episode": "012",
        "title": "3 True Mysteries That Still Feel Impossible",
        "stories": [
            "The Flannan Isles Lighthouse Keepers (1900)",
            "The Isdal Woman (1970)",
            "The Somerton Man (1948; proposed DNA-based identification announced in 2022)"
        ],
        "words": words,
        "voice": VOICE,
        "duration_seconds": round(duration, 2),
        "duration_minutes": round(minutes, 2),
        "voice_atempo": round(tempo, 4),
        "video": video.name,
        "narration": narration.name,
        "ambience": ambience.name,
        "resolution": "1920x1080",
        "fps": FPS,
        "visual": "one high-resolution stormy lighthouse photograph from Unsplash with very slow Ken Burns zoom",
        "music": False,
        "ambience_source": "Original low-volume brown-noise atmosphere generated by FFmpeg; no third-party recording or sample used.",
        "ambience_mix": "Very quiet continuous wind/sea-like rumble under the narration; no sudden sound effects or jump scares.",
        "sound_effects": False,
        "image_source": IMAGE_PAGE,
        "image_credit": IMAGE_CREDIT,
        "image_license_note": "Unsplash photo page currently states that the image is free to use under the Unsplash License. Verify the page and license again before publication.",
        "research_sources": [
            "https://www.nrscotland.gov.uk/learning-and-events/for-the-safety-of-all-scotlands-lighthouses/the-flannan-islands-lighthouse-a-disappearance/",
            "https://www.nlb.org.uk/history/flannan-isles/",
            "https://www.bbc.com/news/world-europe-39369429",
            "https://www.abc.net.au/news/2022-07-26/somerton-man-identified-melbourne-born-engineer-researcher-says/101272182",
            "https://www.abc.net.au/news/2026-07-06/sa-police-report-coroner-into-somerton-man-case-very-soon/106869302"
        ],
        "script_sha256": hashlib.sha256(narration_text.encode("utf-8")).hexdigest()
    }
    (OUT / "episode-012-render-report.json").write_text(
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
