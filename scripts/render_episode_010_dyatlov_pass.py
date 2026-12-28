#!/usr/bin/env python3
"""Render Episode 010: The Dyatlov Pass Mystery."""
from __future__ import annotations
import asyncio, json, re, shutil, subprocess, sys, time
from pathlib import Path
import edge_tts, requests

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "output"
WORK = OUT / "dyatlov-pass-work"
VOICE = "en-US-ChristopherNeural"
SCRIPT = ROOT / "scripts" / "episode-010-dyatlov-pass-voice.md"
IMAGE_URL = "https://images.unsplash.com/photo-1454496522488-7a8e488e8606?w=3840&q=90"
IMAGE_PAGE = "https://unsplash.com/photos/aerial-photography-of-mountain-covered-snow-1454496522488"
FPS = 24

def run(cmd):
    p = subprocess.run(cmd, check=True, text=True, capture_output=True)
    return p.stdout.strip()

def duration(path):
    return float(run(["ffprobe","-v","error","-show_entries","format=duration","-of","default=noprint_wrappers=1:nokey=1",str(path)]))

def split_chunks(text, limit=2300):
    chunks, current = [], ""
    for paragraph in text.split("\n\n"):
        for sentence in re.split(r"(?<=[.!?])\s+", paragraph.strip()):
            if not sentence: continue
            piece = ""
            for word in sentence.split():
                candidate = (piece + " " + word).strip()
                if len(candidate) > limit and piece:
                    chunks.append(piece); piece = word
                else: piece = candidate
            if piece:
                candidate = (current + " " + piece).strip()
                if len(candidate) > limit and current:
                    chunks.append(current); current = piece
                else: current = candidate
    if current: chunks.append(current)
    return chunks

async def make_audio(text, path, number):
    last = None
    for attempt in range(4):
        try:
            await edge_tts.Communicate(text, VOICE, rate="-5%", volume="+0%", pitch="-1Hz").save(str(path))
            if path.exists() and path.stat().st_size > 1000: return
            raise RuntimeError("Empty TTS output")
        except Exception as exc:
            last = exc
            if attempt < 3: await asyncio.sleep(2 ** (attempt + 1))
    raise RuntimeError(f"TTS chunk {number} failed: {last}")

async def main():
    for exe in ("ffmpeg","ffprobe"):
        if not shutil.which(exe): raise RuntimeError(f"Missing {exe}")
    OUT.mkdir(exist_ok=True); WORK.mkdir(exist_ok=True)
    raw = SCRIPT.read_text(encoding="utf-8")
    text = re.sub(r"^THE DYATLOV PASS MYSTERY\s*\nNine Hikers\. One Terrifying Night\.\s*\n*", "", raw.strip(), flags=re.I)
    text = re.sub(r"\nEND\s*$", "", text).strip()
    words = len(re.findall(r"\b[\w’'-]+\b", text))
    if words < 2200: raise RuntimeError(f"Script too short: {words} words")
    chunks = split_chunks(text)
    print(f"Episode 010 script: {words} words; {len(chunks)} chunks; voice={VOICE}")
    (WORK / "episode-010-script.txt").write_text(text, encoding="utf-8")
    parts=[]
    for i, chunk in enumerate(chunks,1):
        p=WORK/f"voice-{i:03d}.mp3"
        print(f"Generating narration {i}/{len(chunks)}")
        await make_audio(chunk,p,i); parts.append(p)
    listing=WORK/"voice-list.txt"
    listing.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts),encoding="utf-8")
    narration=OUT/"episode-010-dyatlov-pass-narration.mp3"
    run(["ffmpeg","-y","-f","concat","-safe","0","-i",str(listing),"-c:a","libmp3lame","-q:a","2",str(narration)])
    seconds=duration(narration); minutes=seconds/60
    image=WORK/"dyatlov-pass-background.jpg"
    response=requests.get(IMAGE_URL,headers={"User-Agent":"DocumentaryFactory/1.0"},timeout=120)
    response.raise_for_status()
    image.write_bytes(response.content)
    if image.stat().st_size < 50000: raise RuntimeError("Background image download is too small")
    video=OUT/"episode-010-dyatlov-pass-full-1080p.mp4"
    frames=max(1,int(seconds*FPS))
    vf=("scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
        f"zoompan=z='min(zoom+0.0000015,1.10)':d={frames}:"
        "x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1920x1080:fps=24,format=yuv420p")
    print(f"Rendering 1080p video: {minutes:.2f} minutes, {frames} frames")
    run(["ffmpeg","-y","-loop","1","-framerate",str(FPS),"-i",str(image),"-i",str(narration),
         "-vf",vf,"-t",f"{seconds:.3f}","-c:v","libx264","-preset","ultrafast","-crf","23",
         "-pix_fmt","yuv420p","-c:a","aac","-b:a","192k","-movflags","+faststart","-shortest",str(video)])
    report={
      "episode":"010","title":"The Dyatlov Pass Mystery: Nine Hikers, One Terrifying Night",
      "words":words,"voice":VOICE,"duration_seconds":round(seconds,2),"duration_minutes":round(minutes,2),
      "narration":narration.name,"video":video.name,"resolution":"1920x1080","fps":FPS,
      "background_image_url":IMAGE_URL,"background_image_page":IMAGE_PAGE,
      "music":False,"sound_effects":False,
      "delivery":"original English documentary narration over one still cinematic mountain image with slow Ken Burns zoom",
      "research_sources":[
        "https://ethz.ch/en/news-and-events/eth-news/news/2021/01/a-new-take-on-an-old-mystery.html",
        "https://www.nature.com/articles/s43247-020-00081-8",
        "https://www.rferl.org/a/russian-officials-reportedly-close-investigation-into-mysterious-1959-hiking-disaster-dyatlov/30722068.html"
      ]
    }
    (OUT/"episode-010-render-report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print("EPISODE 010 VIDEO GENERATION SUCCESS")
    print(json.dumps(report,indent=2))

if __name__=="__main__":
    try: asyncio.run(main())
    except Exception as exc:
        print(f"ERROR: {exc}",file=sys.stderr); sys.exit(1)
