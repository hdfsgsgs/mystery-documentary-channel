#!/usr/bin/env python3
"""Free TTS renderer: Edge neural voice + FFmpeg. No paid API key required."""
from __future__ import annotations
import asyncio, hashlib, json, re, shutil, subprocess, sys, time
from pathlib import Path
import requests
import edge_tts

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_FILES = [ROOT / "scripts/episode-001-part-01-voice.md", ROOT / "scripts/episode-001-part-02-voice.md"]
OUTPUT = ROOT / "output"
CHUNKS_DIR = OUTPUT / "audio_chunks"
VOICE = "en-US-ChristopherNeural"
IMAGE_URL = "https://commons.wikimedia.org/wiki/Special:Redirect/file/Mary_Celeste_as_Amazon_in_1861.jpg"
IMAGE_PATH = OUTPUT / "mary-celeste-amazon-1861.jpg"
AUDIO_PATH = OUTPUT / "episode-001-narration.mp3"
VIDEO_PATH = OUTPUT / "episode-001-mary-celeste-1080p.mp4"

def run(command):
    return subprocess.run(command, check=True, text=True, capture_output=True).stdout.strip()

def narration_text(path):
    if not path.exists():
        raise FileNotFoundError(f"Missing narration file: {path}")
    paragraphs, current = [], []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            if current:
                paragraphs.append(" ".join(current)); current = []
            continue
        if line.startswith("#") or line == "---":
            continue
        if line.lower().startswith(("narration text only", "approximately ", "paste this entire text")):
            continue
        current.append(line)
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(paragraphs).strip()

def split_paragraph(paragraph, limit=2400):
    sentences = re.split(r"(?<=[.!?])\s+", paragraph.strip())
    chunks, current = [], ""
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        if len(sentence) > limit:
            words = sentence.split()
            parts, part = [], ""
            for word in words:
                candidate = f"{part} {word}".strip()
                if len(candidate) > limit and part:
                    parts.append(part); part = word
                else:
                    part = candidate
            if part:
                parts.append(part)
        else:
            parts = [sentence]
        for piece in parts:
            candidate = f"{current} {piece}".strip()
            if len(candidate) > limit and current:
                chunks.append(current); current = piece
            else:
                current = candidate
    if current:
        chunks.append(current)
    return chunks

def make_chunks(text, limit=2400):
    chunks, current = [], ""
    for paragraph in text.split("\n\n"):
        for piece in split_paragraph(paragraph, limit):
            candidate = f"{current}\n\n{piece}".strip()
            if len(candidate) > limit and current:
                chunks.append(current); current = piece
            else:
                current = candidate
    if current:
        chunks.append(current)
    if not chunks or any(len(c) > limit for c in chunks):
        raise RuntimeError("TTS chunking failed.")
    return chunks

async def synthesize(text, target, index):
    last_error = None
    for attempt in range(4):
        try:
            communicate = edge_tts.Communicate(text, VOICE, rate="-5%", volume="+0%", pitch="-1Hz")
            await communicate.save(str(target))
            if not target.exists() or target.stat().st_size < 1000:
                raise RuntimeError("TTS returned an empty or very small MP3.")
            return
        except Exception as exc:
            last_error = exc
            if attempt < 3:
                await asyncio.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"Edge TTS chunk {index} failed after retries: {last_error}")

async def main():
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            raise RuntimeError(f"{tool} is required on PATH.")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    if CHUNKS_DIR.exists():
        shutil.rmtree(CHUNKS_DIR)
    CHUNKS_DIR.mkdir(parents=True)
    text = "\n\n".join(narration_text(p) for p in SCRIPT_FILES)
    words = len(re.findall(r"\b[\w’'-]+\b", text))
    if words < 2500:
        raise RuntimeError(f"Only {words} narration words found; refusing to render a partial episode.")
    chunks = make_chunks(text)
    print(f"Words={words}; characters={len(text)}; voice={VOICE}; chunks={len(chunks)}")
    for i, chunk in enumerate(chunks, 1):
        target = CHUNKS_DIR / f"chunk-{i:03d}.mp3"
        print(f"Generating audio chunk {i}/{len(chunks)} ({len(chunk)} characters)")
        await synthesize(chunk, target, i)

    concat_file = OUTPUT / "audio-concat.txt"
    concat_file.write_text("".join(
        f"file '{(CHUNKS_DIR / f'chunk-{i:03d}.mp3').as_posix()}'\n"
        for i in range(1, len(chunks) + 1)), encoding="utf-8")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file),
         "-c:a", "libmp3lame", "-q:a", "2", str(AUDIO_PATH)])

    response = requests.get(IMAGE_URL, headers={"User-Agent": "DocumentaryFactory/1.0"},
                            timeout=90, allow_redirects=True)
    response.raise_for_status()
    if not response.headers.get("Content-Type", "").lower().startswith("image/"):
        raise RuntimeError("Wikimedia Commons did not return an image.")
    IMAGE_PATH.write_bytes(response.content)

    duration = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=noprint_wrappers=1:nokey=1", str(AUDIO_PATH)]))
    if not 20 * 60 <= duration <= 30 * 60:
        raise RuntimeError(f"Narration duration is {duration/60:.1f} minutes, outside 20–30 minutes. Extend or tighten the script before rendering.")
    vf = ("scale=2400:1800:force_original_aspect_ratio=increase,crop=2400:1350,"
          "zoompan=z='min(zoom+0.000025,1.08)':x='iw/2-(iw/zoom/2)':"
          "y='ih/2-(ih/zoom/2)':d=1:s=1920x1080:fps=30,format=yuv420p")
    run(["ffmpeg", "-y", "-loop", "1", "-framerate", "30", "-i", str(IMAGE_PATH),
         "-i", str(AUDIO_PATH), "-vf", vf, "-t", f"{duration:.3f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
         "-shortest", str(VIDEO_PATH)])
    report = {
        "episode": "001", "title": "The Mary Celeste: The Ship That Sailed Without Its Crew",
        "tts_engine": "edge-tts (Microsoft Edge online neural TTS; unofficial integration)",
        "voice": VOICE, "words": words, "narration_characters": len(text),
        "audio_chunks": len(chunks), "duration_seconds": round(duration, 2),
        "duration_minutes": round(duration/60, 2), "resolution": "1920x1080", "fps": 30,
        "image": "Mary Celeste as Amazon in 1861; historical painting, not an image of the 1872 discovery",
        "image_source": "https://commons.wikimedia.org/wiki/File:Mary_Celeste_as_Amazon_in_1861.jpg",
        "video": VIDEO_PATH.name, "audio": AUDIO_PATH.name,
        "script_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()
    }
    (OUTPUT / "render-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"SUCCESS: {VIDEO_PATH}")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
