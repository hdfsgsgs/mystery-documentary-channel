#!/usr/bin/env python3
"""Render Episode 001 using the official Speechma TTS API and FFmpeg."""
from __future__ import annotations
import hashlib, json, os, re, shutil, subprocess, sys, time
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_FILES = [ROOT / "scripts/episode-001-part-01-voice.md", ROOT / "scripts/episode-001-part-02-voice.md"]
OUTPUT = ROOT / "output"
CHUNKS_DIR = OUTPUT / "audio_chunks"
BASE_URL = "https://speechma.com/api/v1"
IMAGE_URL = "https://commons.wikimedia.org/wiki/Special:Redirect/file/Mary_Celeste_as_Amazon_in_1861.jpg"
IMAGE_PATH = OUTPUT / "mary-celeste-amazon-1861.jpg"
AUDIO_PATH = OUTPUT / "episode-001-narration.mp3"
VIDEO_PATH = OUTPUT / "episode-001-mary-celeste-1080p.mp4"

def run(command):
    p = subprocess.run(command, check=True, text=True, capture_output=True)
    return p.stdout.strip()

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
    return "\n\n".join(p for p in paragraphs if p).strip()

def split_paragraph(paragraph, limit):
    sentences = re.split(r"(?<=[.!?])\s+", paragraph.strip())
    pieces, current = [], ""
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        words = sentence.split()
        fragments, fragment = [], ""
        for word in words:
            candidate = f"{fragment} {word}".strip()
            if len(candidate) > limit and fragment:
                fragments.append(fragment); fragment = word
            else:
                fragment = candidate
        if fragment:
            fragments.append(fragment)
        for item in fragments:
            candidate = f"{current} {item}".strip()
            if len(candidate) > limit and current:
                pieces.append(current); current = item
            else:
                current = candidate
    if current:
        pieces.append(current)
    return pieces

def make_chunks(text, limit):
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
        raise RuntimeError("Could not split narration within the Speechma character limit.")
    return chunks

def api_get(session, url, headers):
    response = session.get(url, headers=headers, timeout=45)
    response.raise_for_status()
    payload = response.json()
    if payload.get("success") is False:
        raise RuntimeError(payload.get("error", "Speechma API error"))
    return payload

def get_rowan_voice(session, headers):
    payload = api_get(session, f"{BASE_URL}/voices?language=English", headers)
    matches = [v for v in payload.get("voices", [])
               if v.get("name", "").strip().lower() == "rowan high"
               and v.get("language", "").strip().lower() == "english"
               and (v.get("tier") == "High" or v.get("high") is True)]
    if not matches:
        raise RuntimeError("English Rowan High was not returned by the Speechma API voice list.")
    return matches[0]["voice_id"], matches[0]["name"]

def generate_chunk(session, headers, voice_id, text, target, index):
    for attempt in range(4):
        response = session.post(f"{BASE_URL}/tts", headers=headers,
                                json={"text": text, "voice": voice_id}, timeout=180)
        if response.status_code in (429, 500, 502, 503, 504) and attempt < 3:
            time.sleep(2 ** (attempt + 1)); continue
        if not response.ok:
            try: detail = response.json().get("error", response.text[:400])
            except Exception: detail = response.text[:400]
            raise RuntimeError(f"Speechma chunk {index} failed ({response.status_code}): {detail}")
        content_type = response.headers.get("Content-Type", "").lower()
        if "audio" not in content_type and not response.content.startswith(b"ID3"):
            raise RuntimeError(f"Chunk {index} was not returned as MP3 (Content-Type: {content_type}).")
        if len(response.content) < 1000:
            raise RuntimeError(f"Chunk {index} returned an unexpectedly small audio file.")
        target.write_bytes(response.content)
        return
    raise RuntimeError(f"Speechma chunk {index} failed after retries.")

def main():
    for tool in ("ffmpeg", "ffprobe"):
        if shutil.which(tool) is None:
            raise RuntimeError(f"{tool} is required on PATH.")
    api_key = os.environ.get("SPEECHMA_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Missing SPEECHMA_API_KEY GitHub Actions secret.")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    if CHUNKS_DIR.exists():
        shutil.rmtree(CHUNKS_DIR)
    CHUNKS_DIR.mkdir(parents=True)
    text = "\n\n".join(narration_text(p) for p in SCRIPT_FILES)
    words = len(re.findall(r"\b[\w’'-]+\b", text))
    if words < 2500:
        raise RuntimeError(f"Only {words} narration words found; refusing to render a partial episode.")
    session = requests.Session()
    headers = {"X-API-Key": api_key, "Content-Type": "application/json"}
    usage = api_get(session, f"{BASE_URL}/usage", headers)
    plan = usage.get("account", {}).get("plan", "starter").lower()
    remaining = int(usage.get("quota", {}).get("chars_remaining", 0))
    if remaining < len(text):
        raise RuntimeError(f"Only {remaining:,} Speechma characters remain; episode needs {len(text):,}.")
    limit = 9500 if plan == "pro" else 4800
    chunks = make_chunks(text, limit)
    voice_id, voice_name = get_rowan_voice(session, headers)
    print(f"Words={words}; characters={len(text)}; plan={plan}; voice={voice_name}/{voice_id}; chunks={len(chunks)}")
    for i, chunk in enumerate(chunks, 1):
        target = CHUNKS_DIR / f"chunk-{i:03d}.mp3"
        print(f"Generating chunk {i}/{len(chunks)} ({len(chunk)} chars)")
        generate_chunk(session, headers, voice_id, chunk, target, i)
    concat_file = OUTPUT / "audio-concat.txt"
    concat_file.write_text("".join(
        f"file '{(CHUNKS_DIR / f'chunk-{i:03d}.mp3').as_posix()}'\n"
        for i in range(1, len(chunks) + 1)), encoding="utf-8")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_file),
         "-c:a", "libmp3lame", "-q:a", "2", str(AUDIO_PATH)])
    image_response = requests.get(IMAGE_URL, headers={"User-Agent": "DocumentaryFactory/1.0"},
                                  timeout=90, allow_redirects=True)
    image_response.raise_for_status()
    if not image_response.headers.get("Content-Type", "").lower().startswith("image/"):
        raise RuntimeError("Wikimedia Commons did not return an image.")
    IMAGE_PATH.write_bytes(image_response.content)
    duration = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=noprint_wrappers=1:nokey=1", str(AUDIO_PATH)]))
    if not 18 * 60 <= duration <= 32 * 60:
        raise RuntimeError(f"Narration duration is {duration/60:.1f} minutes, outside the 20–30 minute target tolerance.")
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
        "voice": voice_name, "voice_id": voice_id, "words": words,
        "narration_characters": len(text), "audio_chunks": len(chunks),
        "duration_seconds": round(duration, 2), "duration_minutes": round(duration/60, 2),
        "resolution": "1920x1080", "fps": 30,
        "image": "Mary Celeste as Amazon in 1861; historical painting, not an image of the 1872 discovery",
        "image_source": "https://commons.wikimedia.org/wiki/File:Mary_Celeste_as_Amazon_in_1861.jpg",
        "image_license": "Public domain mark as listed by Wikimedia Commons",
        "video": VIDEO_PATH.name, "audio": AUDIO_PATH.name,
        "script_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()
    }
    (OUTPUT / "render-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"SUCCESS: {VIDEO_PATH}")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
