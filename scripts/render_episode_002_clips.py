#!/usr/bin/env python3
"""Create two independently editable Roanoke video clips (one per script part)."""
from __future__ import annotations
import asyncio, hashlib, json, re, shutil, subprocess, sys
from pathlib import Path
import requests
import edge_tts

ROOT = Path(__file__).resolve().parents[1]
PARTS = [
    ("01", ROOT / "scripts/episode-002-part-01-voice.md", "The Edge of the Known World"),
    ("02", ROOT / "scripts/episode-002-part-02-voice.md", "The Clues That Remain"),
]
OUT = ROOT / "output" / "roanoke-clips"
VOICE = "en-US-ChristopherNeural"
IMAGE_URL = "https://commons.wikimedia.org/wiki/Special:Redirect/file/Fort_Raleigh_National_Historic_Site_LOC_80693050.jpg"
IMAGE = OUT / "roanoke-fort-raleigh-map.jpg"

def run(cmd):
    return subprocess.run(cmd, check=True, text=True, capture_output=True).stdout.strip()

def read_script(path):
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

def chunks_for(text, limit=2300):
    chunks, current = [], ""
    for paragraph in text.split("\n\n"):
        for sentence in re.split(r"(?<=[.!?])\s+", paragraph.strip()):
            if not sentence:
                continue
            pieces, piece = [], ""
            for word in sentence.split():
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
    if not chunks or any(len(x) > limit for x in chunks):
        raise RuntimeError("TTS chunking failed")
    return chunks

async def tts_chunk(text, path, number):
    last = None
    for attempt in range(4):
        try:
            await edge_tts.Communicate(text, VOICE, rate="-5%", volume="+0%", pitch="-1Hz").save(str(path))
            if path.exists() and path.stat().st_size > 1000:
                return
            raise RuntimeError("Empty TTS output")
        except Exception as exc:
            last = exc
            if attempt < 3:
                await asyncio.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"TTS chunk {number} failed: {last}")

async def main():
    for executable in ("ffmpeg", "ffprobe"):
        if shutil.which(executable) is None:
            raise RuntimeError(f"{executable} is required")
    OUT.mkdir(parents=True, exist_ok=True)
    response = requests.get(IMAGE_URL, headers={"User-Agent":"DocumentaryFactory/1.0"}, timeout=90)
    response.raise_for_status()
    if not response.headers.get("Content-Type","").lower().startswith("image/"):
        raise RuntimeError("Wikimedia did not return an image")
    IMAGE.write_bytes(response.content)
    probe = json.loads(run(["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=width,height","-of","json",str(IMAGE)]))
    stream = probe["streams"][0]
    if stream["width"] < 1920 or stream["height"] < 1080:
        raise RuntimeError(f"Image too small: {stream['width']}x{stream['height']}")

    reports = []
    for part_id, source, title in PARTS:
        text = read_script(source)
        words = len(re.findall(r"\b[\w’'-]+\b", text))
        if words < 1000:
            raise RuntimeError(f"Part {part_id} unexpectedly short ({words} words)")
        chunks = chunks_for(text)
        chunk_dir = OUT / f"part-{part_id}-chunks"
        if chunk_dir.exists():
            shutil.rmtree(chunk_dir)
        chunk_dir.mkdir()
        print(f"Part {part_id}: {words} words, {len(chunks)} TTS chunks")
        for i, chunk in enumerate(chunks, 1):
            target = chunk_dir / f"chunk-{i:03d}.mp3"
            print(f"Part {part_id}: generating voice {i}/{len(chunks)}")
            await tts_chunk(chunk, target, i)

        concat = OUT / f"part-{part_id}-concat.txt"
        concat.write_text("".join(f"file '{(chunk_dir / f'chunk-{i:03d}.mp3').as_posix()}'\n" for i in range(1,len(chunks)+1)), encoding="utf-8")
        audio = OUT / f"roanoke-part-{part_id}-narration.mp3"
        run(["ffmpeg","-y","-f","concat","-safe","0","-i",str(concat),"-c:a","libmp3lame","-q:a","2",str(audio)])
        duration = float(run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(audio)]))
        video = OUT / f"roanoke-part-{part_id}-1080p.mp4"
        vf = ("scale=2400:1800:force_original_aspect_ratio=increase:flags=lanczos,"
              "crop=2400:1350,zoompan=z='min(zoom+0.00004,1.08)':"
              "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
              "d=1:s=1920x1080:fps=30,format=yuv420p")
        run(["ffmpeg","-y","-loop","1","-framerate","30","-i",str(IMAGE),"-i",str(audio),
             "-vf",vf,"-map","0:v:0","-map","1:a:0","-t",f"{duration:.3f}",
             "-c:v","libx264","-preset","veryfast","-crf","20",
             "-c:a","aac","-b:a","192k","-movflags","+faststart","-shortest",str(video)])
        reports.append({
            "part":part_id,"title":title,"words":words,"voice":VOICE,
            "duration_seconds":round(duration,2),"duration_minutes":round(duration/60,2),
            "resolution":"1920x1080","fps":30,"video":video.name,"audio":audio.name,
            "background_music":"not included; reserved for manual editing",
            "image_source":"https://commons.wikimedia.org/wiki/File:Fort_Raleigh_National_Historic_Site_LOC_80693050.jpg",
            "image_license":"Public domain in the United States; US National Park Service government work",
            "script_sha256":hashlib.sha256(text.encode()).hexdigest()
        })
        print(f"SUCCESS: {video}")
    (OUT / "render-report.json").write_text(json.dumps(reports,indent=2),encoding="utf-8")
    print(json.dumps(reports,indent=2))

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"ERROR: {exc}",file=sys.stderr)
        sys.exit(1)
