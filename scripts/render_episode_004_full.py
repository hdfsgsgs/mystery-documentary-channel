#!/usr/bin/env python3
"""Render episode 004 as one English narration and one still-image 1080p MP4."""
from __future__ import annotations
import asyncio, hashlib, json, re, shutil, subprocess, sys, time
from pathlib import Path
import requests
import edge_tts

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "scripts/episode-004-psychology-of-money-voice.md"
OUT = ROOT / "output"
VOICE = "en-US-ChristopherNeural"
IMAGE_URL = "https://commons.wikimedia.org/wiki/Special:Redirect/file/US-%24100-IBN-1864-Fr-204.jpg"
IMAGE_PAGE = "https://commons.wikimedia.org/wiki/File:US-$100-IBN-1864-Fr-204.jpg"
FPS = 24

def run(cmd):
    p = subprocess.run(cmd, check=True, text=True, capture_output=True)
    return p.stdout.strip()

def clean_script(path):
    paragraphs, current = [], []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line:
            if current:
                paragraphs.append(" ".join(current)); current = []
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
                    chunks.append(piece); piece = word
                else:
                    piece = candidate
            if piece:
                candidate = f"{current} {piece}".strip()
                if len(candidate) > limit and current:
                    chunks.append(current); current = piece
                else:
                    current = candidate
    if current:
        chunks.append(current)
    if not chunks or max(map(len, chunks)) > limit:
        raise RuntimeError("Could not split narration safely for TTS")
    return chunks

async def save_tts(text, target, number):
    last = None
    for attempt in range(4):
        try:
            await edge_tts.Communicate(text, VOICE, rate="-10%", volume="+0%", pitch="-1Hz").save(str(target))
            if target.exists() and target.stat().st_size > 1000:
                return
            raise RuntimeError("TTS returned an empty audio file")
        except Exception as exc:
            last = exc
            if attempt < 3:
                await asyncio.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"Voice chunk {number} failed after retries: {last}")

async def main():
    for exe in ("ffmpeg", "ffprobe"):
        if shutil.which(exe) is None:
            raise RuntimeError(f"Missing required executable: {exe}")
    OUT.mkdir(parents=True, exist_ok=True)
    work = OUT / "psychology-of-money-work"
    work.mkdir(exist_ok=True)
    narration_text = clean_script(SOURCE)
    words = len(re.findall(r"\b[\w’'-]+\b", narration_text))
    if words < 2800:
        raise RuntimeError(f"Script is too short for the target episode: {words} words")
    chunks = make_chunks(narration_text)
    print(f"Script: {words} words; {len(chunks)} TTS chunks; voice={VOICE}")
    mp3s = []
    for i, chunk in enumerate(chunks, 1):
        target = work / f"voice-{i:03d}.mp3"
        print(f"Generating narration {i}/{len(chunks)}")
        await save_tts(chunk, target, i)
        mp3s.append(target)
    concat = work / "voice-list.txt"
    concat.write_text("".join(f"file '{p.as_posix()}'\n" for p in mp3s), encoding="utf-8")
    narration = OUT / "episode-004-psychology-of-money-full-narration.mp3"
    raw_narration = work / "narration-unadjusted.mp3"
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat), "-c:a", "libmp3lame", "-q:a", "2", str(raw_narration)])
    # A tiny pitch-preserving speed adjustment keeps the complete narration inside
    # the 20-30 minute target without cutting any script content or regenerating TTS.
    run(["ffmpeg", "-y", "-i", str(raw_narration), "-filter:a", "atempo=1.025", "-c:a", "libmp3lame", "-q:a", "2", str(narration)])
    duration = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(narration)]))
    minutes = duration / 60
    print(f"Narration duration: {minutes:.2f} minutes")
    if not 20 <= minutes <= 30:
        raise RuntimeError(f"Narration is {minutes:.2f} minutes; required 20-30 minutes. Video not rendered.")
    image = work / "money-history-reference.jpg"
    response = requests.get(IMAGE_URL, headers={"User-Agent": "DocumentaryFactory/1.0"}, timeout=90)
    response.raise_for_status()
    if not response.headers.get("Content-Type", "").lower().startswith("image/"):
        raise RuntimeError("Wikimedia did not return an image")
    image.write_bytes(response.content)
    info = json.loads(run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json", str(image)]))
    stream = info["streams"][0]
    if stream["width"] < 1000 or stream["height"] < 650:
        raise RuntimeError(f"Source image resolution too small: {stream['width']}x{stream['height']}")
    video = OUT / "episode-004-psychology-of-money-full-1080p.mp4"
    vf = (f"scale=2400:1800:force_original_aspect_ratio=increase:flags=fast_bilinear,"
          f"crop=2400:1350,"
          f"zoompan=z='min(zoom+0.00004,1.08)':"
          f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
          f"d=1:s=1920x1080:fps={FPS},format=yuv420p")
    run(["ffmpeg", "-y", "-loop", "1", "-framerate", str(FPS), "-i", str(image), "-i", str(narration),
         "-vf", vf, "-map", "0:v:0", "-map", "1:a:0", "-t", f"{duration:.3f}",
         "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", str(video)])
    report = {
        "episode": "004",
        "title": "The Psychology of Money — Why Your Behavior Matters More Than Your Financial IQ",
        "words": words, "voice": VOICE, "duration_seconds": round(duration, 2),
        "duration_minutes": round(minutes, 2), "video": video.name, "narration": narration.name,
        "resolution": "1920x1080", "fps": FPS,
        "visual": "one historical public-domain banknote image with slow Ken Burns zoom",
        "music": False, "sound_effects": False, "editing": "not applied; intended for user editing",
        "image_source": IMAGE_PAGE, "image_license_note": "Wikimedia Commons file page identifies the 1864 US government banknote image; verify reuse conditions and local currency-image rules before publication.",
        "script_sha256": hashlib.sha256(narration_text.encode()).hexdigest()
    }
    (OUT / "episode-004-render-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print("RENDER SUCCESS")
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
