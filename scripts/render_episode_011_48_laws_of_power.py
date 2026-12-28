#!/usr/bin/env python3
"""Render Episode 011: The 48 Laws of Power, with audio-led narration, one still image, slow zoom, and original background music."""
from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import wave
from array import array
from pathlib import Path

import edge_tts
import requests

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "scripts/episode-011-48-laws-of-power-voice.md"
OUT = ROOT / "output"
VOICE = "en-US-ChristopherNeural"
IMAGE_URL = "https://images.unsplash.com/photo-1758101308952-b2e3d7eb449b?auto=format&fit=crop&fm=jpg&ixid=NHwxMjA3fDA%3D&ixlib=rb-4.1.0&q=60&w=3000"
IMAGE_PAGE = "https://unsplash.com/photos/a-dark-king-chess-piece-stands-on-a-chessboard-mRfmWO-rnv4"
IMAGE_CREDIT = "Photo by Nathan Bailly on Unsplash; used under the Unsplash License."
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


def midi_to_freq(note):
    return 440.0 * (2.0 ** ((note - 69) / 12.0))


def create_original_music(target):
    """Create an original, sample-free ambient instrumental loop using synthesized tones."""
    sample_rate = 22050
    bpm = 72.0
    beat_seconds = 60.0 / bpm
    bar_seconds = beat_seconds * 4.0
    chords = [
        [48, 52, 55, 59],  # C major 7
        [45, 48, 52, 55],  # A minor 7
        [41, 45, 48, 52],  # F major 7
        [43, 45, 50, 55],  # G suspended
        [50, 53, 57, 60],  # D minor 7
        [45, 48, 52, 55],  # A minor 7
        [41, 45, 48, 52],  # F major 7
        [43, 47, 50, 55],  # G major
    ]
    bars = 32
    duration = bars * bar_seconds
    total_frames = int(sample_rate * duration)
    samples = array("h")

    for frame in range(total_frames):
        t = frame / sample_rate
        bar_index = min(int(t / bar_seconds), bars - 1)
        beat_index = int((t % bar_seconds) / beat_seconds)
        chord = chords[bar_index % len(chords)]

        pad = 0.0
        for index, note in enumerate(chord):
            frequency = midi_to_freq(note)
            pad += (
                0.62 * math.sin(2.0 * math.pi * frequency * t + index * 0.19)
                + 0.12 * math.sin(4.0 * math.pi * frequency * t + index * 0.31)
            )
        pad *= 0.018

        bass_frequency = midi_to_freq(chord[0] - 12)
        bass = 0.032 * math.sin(2.0 * math.pi * bass_frequency * t)

        pluck_age = t % beat_seconds
        pluck_note = chord[(bar_index + beat_index) % len(chord)] + 12
        pluck_frequency = midi_to_freq(pluck_note)
        pluck = (
            math.sin(2.0 * math.pi * pluck_frequency * pluck_age)
            + 0.18 * math.sin(4.0 * math.pi * pluck_frequency * pluck_age)
        ) * 0.055 * math.exp(-4.2 * pluck_age)

        bell_age = t % (beat_seconds * 2.0)
        bell_note = chord[(bar_index + beat_index // 2) % len(chord)] + 24
        bell_frequency = midi_to_freq(bell_note)
        bell = 0.012 * math.sin(2.0 * math.pi * bell_frequency * bell_age) * math.exp(-2.2 * bell_age)

        breathing = 0.92 + 0.08 * math.sin(2.0 * math.pi * t / 22.0)
        value = (pad + bass + pluck + bell) * breathing
        if t < 2.0:
            value *= t / 2.0
        value = max(-0.85, min(0.85, value))
        samples.append(int(value * 32767))

    # Crossfade the loop tail into its opening so the repeating bed has no hard cut.
    fade_frames = min(sample_rate * 3, total_frames // 4)
    crossfade = array("h")
    for index in range(fade_frames):
        blend = index / max(1, fade_frames - 1)
        tail = samples[total_frames - fade_frames + index]
        head = samples[index]
        crossfade.append(int(tail * (1.0 - blend) + head * blend))
    loop_samples = samples[fade_frames:] + crossfade

    with wave.open(str(target), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(loop_samples.tobytes())

    return duration


async def main():
    for executable in ("ffmpeg", "ffprobe"):
        if shutil.which(executable) is None:
            raise RuntimeError(f"Missing required executable: {executable}")

    OUT.mkdir(parents=True, exist_ok=True)
    work = OUT / "48-laws-of-power-work"
    work.mkdir(exist_ok=True)

    narration_text = clean_script(SOURCE)
    words = len(re.findall(r"\b[\w’'-]+\b", narration_text))
    if words < 3000:
        raise RuntimeError(f"Script is too short for the target episode: {words} words")

    chunks = make_chunks(narration_text)
    print(f"Script: {words} words; {len(chunks)} TTS chunks; voice={VOICE}")

    mp3_parts = []
    for index, chunk in enumerate(chunks, 1):
        part = work / f"voice-{index:03d}.mp3"
        print(f"Generating narration {index}/{len(chunks)}")
        await save_tts(chunk, part, index)
        mp3_parts.append(part)

    concat_list = work / "voice-list.txt"
    concat_list.write_text(
        "".join(f"file '{part.as_posix()}'\n" for part in mp3_parts),
        encoding="utf-8"
    )
    raw_narration = work / "narration-unadjusted.mp3"
    run([
        "ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list),
        "-c:a", "libmp3lame", "-q:a", "2", str(raw_narration)
    ])

    raw_duration = probe_duration(raw_narration)
    # Keep the finished narration in the project's 20–30 minute target range.
    tempo = min(1.15, max(0.95, raw_duration / (25.0 * 60.0)))
    narration = OUT / "episode-011-48-laws-of-power-full-narration.mp3"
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

    image = work / "48-laws-of-power-chess-background.jpg"
    response = requests.get(
        IMAGE_URL,
        headers={"User-Agent": "DocumentaryFactory/1.0 (educational video production)"},
        timeout=90
    )
    response.raise_for_status()
    if not response.headers.get("Content-Type", "").lower().startswith("image/"):
        raise RuntimeError("Wikimedia did not return an image")
    image.write_bytes(response.content)

    image_info = json.loads(run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "json", str(image)
    ]))
    stream = image_info["streams"][0]
    if stream["width"] < 1920 or stream["height"] < 1080:
        raise RuntimeError(
            f"Source image resolution too small: {stream['width']}x{stream['height']}"
        )

    music_wav = work / "original-ambient-music.wav"
    music_duration = create_original_music(music_wav)
    music = OUT / "episode-011-48-laws-of-power-background-music.mp3"
    run([
        "ffmpeg", "-y", "-i", str(music_wav), "-ac", "2",
        "-codec:a", "libmp3lame", "-b:a", "160k", str(music)
    ])

    video = OUT / "episode-011-48-laws-of-power-full-1080p.mp4"
    vf = (
        "scale=2400:1800:force_original_aspect_ratio=increase:flags=lanczos,"
        "crop=2400:1350,"
        f"zoompan=z='min(zoom+0.0000022,1.08)':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d=1:s=1920x1080:fps={FPS},format=yuv420p"
    )
    audio_filter = (
        f"[2:a]volume=0.07,afade=t=out:st={max(duration - 5.0, 0.0):.3f}:d=5[bg];"
        "[1:a][bg]amix=inputs=2:duration=first:dropout_transition=3,"
        "alimiter=limit=0.96[aout]"
    )
    run([
        "ffmpeg", "-y",
        "-loop", "1", "-framerate", str(FPS), "-i", str(image),
        "-i", str(narration),
        "-stream_loop", "-1", "-i", str(music),
        "-filter_complex", audio_filter,
        "-vf", vf,
        "-map", "0:v:0", "-map", "[aout]",
        "-t", f"{duration:.3f}",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20",
        "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        str(video)
    ])

    report = {
        "episode": "011",
        "title": "The 48 Laws of Power: The Psychology of Influence, Strategy, and Human Nature",
        "book": "The 48 Laws of Power",
        "episode_type": "Original educational guide inspired by the December 2026 topic; not a substitute for the book.",
        "author": "Robert Greene",
        "words": words,
        "voice": VOICE,
        "duration_seconds": round(duration, 2),
        "duration_minutes": round(minutes, 2),
        "voice_atempo": round(tempo, 4),
        "video": video.name,
        "narration": narration.name,
        "background_music": music.name,
        "resolution": "1920x1080",
        "fps": FPS,
        "visual": "one high-resolution dramatic chess photograph from Unsplash with very slow Ken Burns zoom",
        "music": True,
        "music_source": "Original procedural ambient instrumental synthesized in this renderer; no third-party recording or sample used; no attribution required.",
        "music_loop_seconds": round(music_duration, 2),
        "music_mix": "Very quiet original ambient bed mixed under narration at low level; narration remains clearly in the foreground.",
        "sound_effects": False,
        "image_source": IMAGE_PAGE,
        "image_license_note": "Source image is served by Unsplash. Verify the exact photo page and current Unsplash License before publication.",
        "editing": "single still image, slow zoom, narration plus original low-volume ambient music",
        "script_sha256": hashlib.sha256(narration_text.encode("utf-8")).hexdigest()
    }
    (OUT / "episode-011-render-report.json").write_text(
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
