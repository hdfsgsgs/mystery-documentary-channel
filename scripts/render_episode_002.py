#!/usr/bin/env python3
"""Render Documentary Factory episode 002: Roanoke, with original generated ambience."""
from __future__ import annotations
import asyncio, hashlib, json, re, shutil, subprocess, sys
from pathlib import Path
import requests
import edge_tts

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_FILES = [ROOT / "scripts/episode-002-part-01-voice.md",
                ROOT / "scripts/episode-002-part-02-voice.md"]
OUTPUT = ROOT / "output"
CHUNKS_DIR = OUTPUT / "episode-002-audio-chunks"
VOICE = "en-US-ChristopherNeural"
IMAGE_URL = ("https://commons.wikimedia.org/wiki/Special:Redirect/file/"
             "Fort_Raleigh_National_Historic_Site_LOC_80693050.jpg")
IMAGE_PATH = OUTPUT / "roanoke-fort-raleigh-map.jpg"
AUDIO_PATH = OUTPUT / "episode-002-narration.mp3"
VIDEO_PATH = OUTPUT / "episode-002-roanoke-1080p.mp4"
AMBIENCE_PATH = OUTPUT / "episode-002-original-ambience.wav"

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
        if line.startswith("#") or line == "---" or line.startswith("["):
            continue
        current.append(line)
    if current:
        paragraphs.append(" ".join(current))
    return "\n\n".join(paragraphs).strip()

def make_chunks(text, limit=2300):
    chunks, current = [], ""
    for paragraph in text.split("\n\n"):
        sentences = re.split(r"(?<=[.!?])\s+", paragraph.strip())
        for sentence in sentences:
            if not sentence:
                continue
            words = sentence.split()
            pieces, piece = [], ""
            for word in words:
                candidate = f"{piece} {word}".strip()
                if len(candidate) > limit and piece:
                    pieces.append(piece); piece = word
                else:
                    piece = candidate
            if piece:
                pieces.append(piece)
            for part in pieces:
                candidate = f"{current} {part}".strip()
                if len(candidate) > limit and current:
                    chunks.append(current); current = part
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
            tts = edge_tts.Communicate(text, VOICE, rate="-5%", volume="+0%", pitch="-1Hz")
            await tts.save(str(target))
            if not target.exists() or target.stat().st_size < 1000:
                raise RuntimeError("TTS returned an empty or very small MP3.")
            return
        except Exception as exc:
            last_error = exc
            if attempt < 3:
                await asyncio.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"TTS chunk {index} failed after retries: {last_error}")

def make_ambience(duration):
    # Original sound design synthesized locally by FFmpeg; no third-party music/sample files.
    dur = f"{duration:.3f}"
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"anoisesrc=color=pink:amplitude=0.22:sample_rate=48000:duration={dur}",
        "-f", "lavfi", "-i", f"anoisesrc=color=brown:amplitude=0.28:sample_rate=48000:duration={dur}",
        "-f", "lavfi", "-i", f"sine=frequency=55:sample_rate=48000:duration={dur}",
        "-f", "lavfi", "-i", f"sine=frequency=82.41:sample_rate=48000:duration={dur}",
        "-filter_complex",
        "[0:a]highpass=f=90,lowpass=f=650,tremolo=f=0.075:d=0.72,volume=0.17[wind];"
        "[1:a]lowpass=f=260,tremolo=f=0.055:d=0.82,volume=0.12[surf];"
        "[2:a]tremolo=f=0.035:d=0.65,volume=0.018[tone1];"
        "[3:a]tremolo=f=0.027:d=0.55,volume=0.010[tone2];"
        "[wind][surf][tone1][tone2]amix=inputs=4:duration=longest:normalize=0,"
        "afade=t=in:st=0:d=6,afade=t=out:st=" + f"{max(0,duration-10):.3f}" +
        ":d=10,alimiter=limit=0.90[out]",
        "-map", "[out]", "-t", dur, "-c:a", "pcm_s16le", str(AMBIENCE_PATH)
    ]
    run(cmd)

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
    if words < 3000:
        raise RuntimeError(f"Only {words} narration words found; refusing to render a partial episode.")
    chunks = make_chunks(text)
    print(f"Words={words}; characters={len(text)}; voice={VOICE}; chunks={len(chunks)}")
    for i, chunk in enumerate(chunks, 1):
        target = CHUNKS_DIR / f"chunk-{i:03d}.mp3"
        print(f"Generating narration {i}/{len(chunks)} ({len(chunk)} characters)")
        await synthesize(chunk, target, i)

    concat_file = OUTPUT / "episode-002-audio-concat.txt"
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
    probe = json.loads(run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=width,height", "-of", "json", str(IMAGE_PATH)]))
    stream = probe["streams"][0]
    if stream["width"] < 1920 or stream["height"] < 1080:
        raise RuntimeError(f"Source image too small for 1080p: {stream['width']}x{stream['height']}")

    duration = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=noprint_wrappers=1:nokey=1", str(AUDIO_PATH)]))
    if not 20 * 60 <= duration <= 30 * 60:
        raise RuntimeError(f"Narration is {duration/60:.1f} minutes, outside 20–30 minutes.")
    make_ambience(duration)

    vf = ("scale=2400:1800:force_original_aspect_ratio=increase:flags=lanczos,"
          "crop=2400:1350,zoompan=z='min(zoom+0.000025,1.08)':"
          "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
          "d=1:s=1920x1080:fps=30,format=yuv420p")
    fc = ("[2:a]volume=0.85[bed];"
          "[bed][1:a]sidechaincompress=threshold=0.018:ratio=9:attack=25:release=750[duck];"
          "[1:a][duck]amix=inputs=2:duration=first:weights='1 0.62',"
          "alimiter=limit=0.95[aout]")
    run(["ffmpeg", "-y", "-loop", "1", "-framerate", "30", "-i", str(IMAGE_PATH),
         "-i", str(AUDIO_PATH), "-i", str(AMBIENCE_PATH),
         "-filter_complex", fc, "-map", "0:v:0", "-map", "[aout]",
         "-vf", vf, "-t", f"{duration:.3f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
         "-shortest", str(VIDEO_PATH)])

    report = {
        "episode": "002", "title": "The Lost Colony of Roanoke: The Clues That Remain",
        "tts_engine": "edge-tts (Microsoft Edge online neural TTS; unofficial integration)",
        "voice": VOICE, "words": words, "narration_characters": len(text),
        "audio_chunks": len(chunks), "duration_seconds": round(duration, 2),
        "duration_minutes": round(duration / 60, 2), "resolution": "1920x1080", "fps": 30,
        "image": "Fort Raleigh National Historic Site map, Library of Congress / US National Park Service",
        "image_source": "https://commons.wikimedia.org/wiki/File:Fort_Raleigh_National_Historic_Site_LOC_80693050.jpg",
        "image_license": "Public domain in the United States; US National Park Service government work",
        "ambience": "Original wind, surf-like noise and restrained harmonic drone synthesized with FFmpeg",
        "video": VIDEO_PATH.name, "audio": AUDIO_PATH.name,
        "script_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()
    }
    (OUTPUT / "episode-002-render-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"SUCCESS: {VIDEO_PATH}")

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
