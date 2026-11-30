#!/usr/bin/env python3
"""Capture a scripted terminal tour with archived synthetic Codsworth speech.

Uses the actual terminal renderer and verified pilot-step100 audio. No gateway,
model inference, microphone, or saved user conversation is accessed.
Requires Pillow, FFmpeg, and `git lfs pull --include='media/voice/**'`.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import wave

import capture_terminal as capture
from keyboard import Key

ROOT = Path(__file__).resolve().parents[1]
MEDIA = ROOT / "media"
EPOCH = 100.0


def load_clips(manifest, media=MEDIA):
    """Reject absent LFS objects, changed samples, and unsupported PCM formats."""
    clips = []
    previous_end = 0.0
    for record in manifest["clips"]:
        path = media / record["file"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
            raise ValueError(f"Audio checksum mismatch: {record['file']}; fetch Git LFS media")
        with wave.open(str(path), "rb") as source:
            if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, 48000):
                raise ValueError("Demo audio must be mono, 16-bit, 48 kHz PCM")
            pcm = source.readframes(source.getnframes())
            seconds = source.getnframes() / source.getframerate()
        if abs(seconds - record["duration_seconds"]) > 1 / 48000:
            raise ValueError(f"Audio duration mismatch: {record['file']}")
        if not previous_end <= record["prompt_at"] < record["start"]:
            raise ValueError("Demo scenes must have ordered, non-overlapping prompts and speech")
        end = record["start"] + seconds
        if end > manifest["seconds"]:
            raise ValueError("Demo duration would truncate speech")
        previous_end = end
        clips.append({**record, "pcm": pcm, "end": end})
    return clips


def soundtrack(clips, seconds):
    """Place unmodified sample PCM at the same timestamps used by the renderer."""
    track = bytearray(round(seconds * 48000) * 2)
    for clip in clips:
        start = round(clip["start"] * 48000) * 2
        track[start:start + len(clip["pcm"])] = clip["pcm"]
    return bytes(track)


def scene_at(clips, moment):
    """Derive the visible transcript, draft, and talking state from video time."""
    transcript, draft, active = [], "", None
    for clip in clips:
        typing_end = clip["start"] - 0.35
        if moment < clip["prompt_at"]:
            break
        if moment < typing_end:
            fraction = (moment - clip["prompt_at"]) / (typing_end - clip["prompt_at"])
            draft = clip["prompt"][:int(len(clip["prompt"]) * fraction)]
            break
        transcript.append(("You", clip["prompt"]))
        if moment >= clip["start"]:
            transcript.append(("Codsworth", clip["text"]))
            if moment < clip["end"]:
                active = clip
        else:
            break
    return transcript, draft, active


def main():
    executable = shutil.which("ffmpeg")
    if not executable:
        raise RuntimeError("ffmpeg is required")
    manifest_path = MEDIA / "voice-demo.json"
    manifest = json.loads(manifest_path.read_text())
    clips = load_clips(manifest)
    fps, seconds = manifest["fps"], manifest["seconds"]
    track = soundtrack(clips, seconds)
    previous = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="codsworth-voice-demo-") as disposable:
        temporary = Path(disposable)
        wav = temporary / "soundtrack.wav"
        with wave.open(str(wav), "wb") as output:
            output.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
            output.writeframes(track)
        os.chdir(temporary)
        try:
            app = capture.demo_app(temporary / "state.json")
            app.cwd = Path("/demo")
            app.state.title = "Scripted voice tour"
            app.settings.muted = False
            app.settings.speed = 1.0
            screen = capture.CaptureScreen()
            command = [executable, "-y", "-hide_banner", "-loglevel", "error",
                       "-f", "rawvideo", "-pix_fmt", "rgb24",
                       "-s", f"{capture.COLS*capture.CELL_W}x{capture.ROWS*capture.CELL_H}",
                       "-r", str(fps), "-i", "pipe:0", "-i", str(wav),
                       "-c:v", "libx264", "-preset", "slow", "-crf", "20",
                       "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
                       "-movflags", "+faststart", "-shortest",
                       str(MEDIA / "codsworth-voice-demo.mp4")]
            with subprocess.Popen(command, stdin=subprocess.PIPE) as encoder:
                try:
                    for frame in range(round(fps * seconds)):
                        moment = frame / fps
                        transcript, draft, active = scene_at(clips, moment)
                        app.transcript, app.input, app.cursor = transcript, draft, len(draft)
                        app.phase = "speaking" if active else "idle"
                        app.expression = active["expression"] if active else "neutral"
                        app.status = "Scripted demo · prerecorded synthetic voice"
                        app._phase_started = EPOCH + (active["start"] if active else moment)
                        app.client.levels.clear()
                        if active:
                            app.client.levels.add(active["pcm"], EPOCH + active["start"])
                        if frame == round(fps * 8.5):
                            app.handle_key(Key("4", modifiers=2, code=52))
                        if frame == round(fps * 13):
                            app.handle_key(Key("5", modifiers=2, code=53))
                        bitmap = capture.render(app, screen, EPOCH + moment)
                        if frame == round(fps * 12):
                            bitmap.save(MEDIA / "codsworth-voice-demo.png", optimize=True)
                        encoder.stdin.write(bitmap.tobytes())
                finally:
                    encoder.stdin.close()
                if encoder.wait():
                    raise RuntimeError("FFmpeg could not encode the voiced demo")
        finally:
            os.chdir(previous)
    subprocess.run([executable, "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(MEDIA / "codsworth-voice-demo.mp4"),
                    "-filter_complex", "[0:v]fps=10,scale=1080:-1:flags=lanczos,split[a][b];"
                    "[a]palettegen=max_colors=128[p];[b][p]paletteuse=dither=bayer:bayer_scale=4",
                    "-an", "-loop", "0", str(MEDIA / "codsworth-demo.gif")], check=True)
    provenance = {"source_manifest": "voice-demo.json", "synthetic_audio": True,
                  "scripted_conversation": True, "live_backend": False,
                  "method": "Terminal.draw and original glyph frames, with archived pilot-step100 PCM; no inference",
                  "soundtrack_pcm_sha256": hashlib.sha256(track).hexdigest(),
                  "sources": {}, "outputs": {}}
    for relative in ["scripts/capture_voice_demo.py", "scripts/capture_terminal.py",
                     "agent/terminal.py", "agent/glyph_terminal.py", "media/voice-demo.json"]:
        provenance["sources"][relative] = hashlib.sha256((ROOT / relative).read_bytes()).hexdigest()
    for name in ["codsworth-voice-demo.mp4", "codsworth-demo.gif", "codsworth-voice-demo.png"]:
        content = (MEDIA / name).read_bytes()
        provenance["outputs"][name] = {"bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
    (MEDIA / "voice-demo-provenance.json").write_text(json.dumps(provenance, indent=2) + "\n")
    print("Created voiced MP4, looping GIF, poster, and capture provenance.")


if __name__ == "__main__":
    main()
