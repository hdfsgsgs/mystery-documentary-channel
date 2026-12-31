#!/usr/bin/env python3
"""Render Book Spark Episode 002: The Let Them Theory."""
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
from PIL import Image, ImageFilter, ImageEnhance

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "book-spark/episode-002-let-them-theory.md"
OUT = ROOT / "output"
WORK = OUT / "book-spark-episode-002-work"
VOICE = "en-US-ChristopherNeural"
IMAGE_URL = "https://books.google.com/books/content?id=ZEbT0AEACAAJ&printsec=frontcover&img=1&zoom=2&source=gbs_api"
IMAGE_PAGE = "https://www.penguinrandomhouse.com/books/743134/the-let-them-theory-by-mel-robbins-and-sawyer-robbins/9781401971366/"
IMAGE_CREDIT = "Official book-cover artwork for The Let Them Theory; copyright remains with the publisher and authors. Confirm applicable cover-art usage rights before publication."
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
    print(f"Book Spark Episode 002: {words} words; {len(chunks)} TTS chunks; voice={VOICE}")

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
    tempo = min(1.15, max(0.95, raw_duration / (25.0 * 60.0)))
    narration = OUT / "book-spark-episode-002-let-them-theory-narration.mp3"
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

    image = WORK / "let-them-theory-book-cover.jpg"
    image_headers = {
        "User-Agent": "Mozilla/5.0 (compatible; BookSpark/1.0; +https://github.com/)"
    }
    image_candidates = [IMAGE_URL]

    # Google Books occasionally returns a tiny placeholder instead of the cover.
    # Ask its ISBN API for the current thumbnail URL, then fall back to the
    # publisher page's Open Graph image if necessary.
    try:
        api_response = requests.get(
            "https://www.googleapis.com/books/v1/volumes",
            params={"q": "isbn:9781401971366"},
            headers=image_headers,
            timeout=30
        )
        api_response.raise_for_status()
        api_data = api_response.json()
        for item in api_data.get("items", []):
            links = item.get("volumeInfo", {}).get("imageLinks", {})
            for key in ("extraLarge", "large", "medium", "thumbnail", "smallThumbnail"):
                candidate = links.get(key)
                if candidate:
                    image_candidates.append(candidate.replace("http://", "https://"))
                    break
    except Exception as exc:
        print(f"Google Books ISBN lookup unavailable; trying publisher fallback: {exc}")

    try:
        page_response = requests.get(IMAGE_PAGE, headers=image_headers, timeout=30)
        page_response.raise_for_status()
        page_html = page_response.text
        for pattern in (
            r'<meta[^>]+property=["\\']og:image["\\'][^>]+content=["\\']([^"\\']+)',
            r'<meta[^>]+content=["\\']([^"\\']+)["\\'][^>]+property=["\\']og:image["\\']'
        ):
            match = re.search(pattern, page_html, flags=re.IGNORECASE)
            if match:
                image_candidates.append(match.group(1).replace("&amp;", "&"))
                break
    except Exception as exc:
        print(f"Publisher page image lookup unavailable: {exc}")

    image_downloaded = False
    download_errors = []
    for candidate_url in dict.fromkeys(image_candidates):
        try:
            response = requests.get(
                candidate_url, headers=image_headers, timeout=120
            )
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "").lower()
            if not content_type.startswith("image/") or len(response.content) < 50000:
                raise RuntimeError(
                    f"Not a full-size image (type={content_type or 'unknown'}, "
                    f"bytes={len(response.content)})"
                )
            image.write_bytes(response.content)
            # Verify the downloaded bytes are a decodable image before proceeding.
            with Image.open(image) as downloaded_cover:
                downloaded_cover.verify()
            print(f"Downloaded book cover from: {candidate_url}")
            image_downloaded = True
            break
        except Exception as exc:
            download_errors.append(f"{candidate_url}: {exc}")

    if not image_downloaded:
        raise RuntimeError(
            "Could not download a valid book-cover image. Tried: "
            + " | ".join(download_errors)
        )

    image_info = json.loads(run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "json", str(image)
    ]))
    stream = image_info["streams"][0]
    if stream["width"] < 600 or stream["height"] < 900:
        raise RuntimeError(
            f"Book cover resolution too small: {stream['width']}x{stream['height']}"
        )
    print(f"Book cover image: {stream['width']}x{stream['height']}")

    # Preserve the complete portrait cover over a blurred enlargement of itself.
    cover = Image.open(image).convert("RGB")
    canvas_size = (1920, 1080)
    bg_ratio = max(canvas_size[0] / cover.width, canvas_size[1] / cover.height)
    bg = cover.resize((int(cover.width * bg_ratio), int(cover.height * bg_ratio)), Image.Resampling.LANCZOS)
    left = (bg.width - canvas_size[0]) // 2
    top = (bg.height - canvas_size[1]) // 2
    bg = bg.crop((left, top, left + canvas_size[0], top + canvas_size[1]))
    bg = ImageEnhance.Brightness(bg.filter(ImageFilter.GaussianBlur(radius=32))).enhance(0.42)

    foreground_h = 1010
    foreground_w = int(cover.width * foreground_h / cover.height)
    foreground = cover.resize((foreground_w, foreground_h), Image.Resampling.LANCZOS)
    shadow = Image.new("RGBA", (foreground_w + 80, foreground_h + 80), (0, 0, 0, 0))
    shadow.paste(Image.new("RGBA", (foreground_w, foreground_h), (0, 0, 0, 180)), (40, 40))
    shadow = shadow.filter(ImageFilter.GaussianBlur(24))
    bg_rgba = bg.convert("RGBA")
    bg_rgba.alpha_composite(shadow, ((canvas_size[0] - shadow.width)//2, (canvas_size[1] - shadow.height)//2))
    bg_rgba.paste(foreground, ((canvas_size[0] - foreground_w)//2, (canvas_size[1] - foreground_h)//2))
    background = WORK / "let-them-theory-book-cover-background.jpg"
    bg_rgba.convert("RGB").save(background, quality=94, optimize=True)
    print(f"Prepared full-cover background: {background}")

    video = OUT / "book-spark-episode-002-let-them-theory-1080p.mp4"
    vf = (
        "scale=2400:1800:force_original_aspect_ratio=increase:flags=lanczos,"
        "crop=2400:1350,"
        f"zoompan=z='min(zoom+0.0000022,1.08)':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d=1:s=1920x1080:fps={FPS},format=yuv420p"
    )
    run([
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(FPS), "-i", str(background),
        "-i", str(narration),
        "-vf", vf,
        "-map", "0:v:0", "-map", "1:a:0",
        "-t", f"{duration:.3f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(video)
    ])

    report = {
        "channel": "Book Spark",
        "episode": "002",
        "title": "The Let Them Theory: Stop Trying to Control Everyone",
        "book": "The Let Them Theory",
        "authors": ["Mel Robbins", "Sawyer Robbins"],
        "format": "Original educational summary and commentary; not a reading or reproduction of the book",
        "words": words,
        "voice": VOICE,
        "duration_seconds": round(duration, 2),
        "duration_minutes": round(minutes, 2),
        "voice_atempo": round(tempo, 4),
        "video": video.name,
        "narration": narration.name,
        "resolution": "1920x1080",
        "fps": FPS,
        "visual": "full, readable portrait book cover centered over a softly blurred enlargement of the same cover, with a very slow Ken Burns zoom",
        "music": False,
        "sound_effects": False,
        "audio": "Narration only; no music or sound effects.",
        "image_source": IMAGE_PAGE,
        "image_credit": IMAGE_CREDIT,
        "editorial_note": "Original paraphrase, examples, and practical commentary. No extended passages from the book.",
        "script_sha256": hashlib.sha256(narration_text.encode("utf-8")).hexdigest()
    }
    (OUT / "book-spark-episode-002-render-report.json").write_text(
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
