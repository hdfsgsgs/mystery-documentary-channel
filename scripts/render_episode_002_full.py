#!/usr/bin/env python3
"""Render the complete Roanoke story as ONE narration + still-image MP4."""
from __future__ import annotations
import asyncio, hashlib, json, re, shutil, subprocess, sys
from pathlib import Path
import requests
import edge_tts

ROOT = Path(__file__).resolve().parents[1]
SOURCES = [
    ROOT / "scripts/episode-002-part-01-voice.md",
    ROOT / "scripts/episode-002-part-02-voice.md",
]
OUT = ROOT / "output"
VOICE = "en-US-ChristopherNeural"
IMAGE_URL = "https://commons.wikimedia.org/wiki/Special:Redirect/file/Fort_Raleigh_National_Historic_Site_LOC_80693050.jpg"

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
            words, piece = sentence.split(), ""
            for word in words:
                candidate = f"{piece} {word}".strip()
                if len(candidate) > limit and piece:
                    candidate = piece
                    chunks.append(candidate)
                    piece = word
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
    if not chunks or max(map(len,chunks)) > limit:
        raise RuntimeError("Could not split narration safely for TTS")
    return chunks

async def save_tts(text, target, number):
    last = None
    for attempt in range(4):
        try:
            await edge_tts.Communicate(text, VOICE, rate="-5%", volume="+0%", pitch="-1Hz").save(str(target))
            if target.exists() and target.stat().st_size > 1000:
                return
            raise RuntimeError("TTS returned an empty audio file")
        except Exception as exc:
            last = exc
            if attempt < 3:
                await asyncio.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"Voice chunk {number} failed after retries: {last}")

async def main():
    for exe in ("ffmpeg","ffprobe"):
        if shutil.which(exe) is None:
            raise RuntimeError(f"Missing required executable: {exe}")
    OUT.mkdir(parents=True,exist_ok=True)
    work = OUT / "roanoke-single-video-work"
    work.mkdir(exist_ok=True)
    text = "\n\n".join(clean_script(p) for p in SOURCES)
    words = len(re.findall(r"\b[\w’'-]+\b",text))
    if words < 3000:
        raise RuntimeError(f"Complete story is unexpectedly short: {words} words")
    chunks = make_chunks(text)
    print(f"Complete story: {words} words; {len(chunks)} voice chunks; voice={VOICE}")
    mp3s=[]
    for i,chunk in enumerate(chunks,1):
        target=work/f"voice-{i:03d}.mp3"
        print(f"Generating narration {i}/{len(chunks)}")
        await save_tts(chunk,target,i)
        mp3s.append(target)
    concat=work/"voice-list.txt"
    concat.write_text("".join(f"file '{p.as_posix()}'\n" for p in mp3s),encoding="utf-8")
    narration=OUT/"episode-002-roanoke-full-narration.mp3"
    run(["ffmpeg","-y","-f","concat","-safe","0","-i",str(concat),"-c:a","libmp3lame","-q:a","2",str(narration)])
    duration=float(run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(narration)]))
    minutes=duration/60
    print(f"Narration duration: {minutes:.2f} minutes")
    if not 20 <= minutes <= 30:
        raise RuntimeError(f"Narration is {minutes:.2f} minutes; required 20-30 minutes. Video not rendered.")

    image=work/"roanoke-reference-image.jpg"
    response=requests.get(IMAGE_URL,headers={"User-Agent":"DocumentaryFactory/1.0"},timeout=90)
    response.raise_for_status()
    if not response.headers.get("Content-Type","").lower().startswith("image/"):
        raise RuntimeError("Wikimedia did not return an image")
    image.write_bytes(response.content)
    info=json.loads(run(["ffprobe","-v","error","-select_streams","v:0","-show_entries","stream=width,height","-of","json",str(image)]))
    stream=info["streams"][0]
    if stream["width"]<1920 or stream["height"]<1080:
        raise RuntimeError(f"Source image resolution too small: {stream['width']}x{stream['height']}")

    video=OUT/"episode-002-roanoke-full-1080p.mp4"
    vf=("scale=2400:1800:force_original_aspect_ratio=increase:flags=lanczos,"
        "crop=2400:1350,"
        "zoompan=z='min(zoom+0.00004,1.08)':"
        "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        "d=1:s=1920x1080:fps=30,format=yuv420p")
    run(["ffmpeg","-y","-loop","1","-framerate","30","-i",str(image),"-i",str(narration),
         "-vf",vf,"-map","0:v:0","-map","1:a:0","-t",f"{duration:.3f}",
         "-c:v","libx264","-preset","veryfast","-crf","20",
         "-c:a","aac","-b:a","192k","-movflags","+faststart","-shortest",str(video)])
    report={
        "episode":"002","title":"The Lost Colony of Roanoke","words":words,
        "voice":VOICE,"duration_seconds":round(duration,2),"duration_minutes":round(minutes,2),
        "video":video.name,"narration":narration.name,"resolution":"1920x1080","fps":30,
        "visual":"one still image with slow Ken Burns zoom","music":False,"sound_effects":False,
        "editing":"not applied; intended for user editing",
        "image_source":"https://commons.wikimedia.org/wiki/File:Fort_Raleigh_National_Historic_Site_LOC_80693050.jpg",
        "image_license":"Public domain in the United States; US National Park Service government work",
        "script_sha256":hashlib.sha256(text.encode()).hexdigest()
    }
    (OUT/"episode-002-render-report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print("RENDER SUCCESS")
    print(json.dumps(report,indent=2))

if __name__=="__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(f"ERROR: {exc}",file=sys.stderr)
        sys.exit(1)
