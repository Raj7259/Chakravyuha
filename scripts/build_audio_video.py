import asyncio
import json
import shutil
import subprocess
from pathlib import Path
import edge_tts

EPISODE_PATH = Path("build/episode.json")
VOICES_PATH = Path("config/voices.json")
POSTER_PATH = Path("assets/default.png")
AMBIENT_PATH = Path("assets/bg_ambient.mp3")

SEGMENTS_DIR = Path("build/segments")
VOICE_MP3 = Path("build/episode_voice.mp3")
MIXED_MP3 = Path("build/episode_mixed.mp3")
TEMP_MP4 = Path("build/final_short.tmp.mp4")
FINAL_MP4 = Path("build/final_short.mp4")

AMBIENT_VOLUME = 0.14
EDGE_PAD_SECONDS = 0.35
MAX_SHORTS_SECONDS = 179.0


def run_cmd(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, capture_output=True, text=True)


def get_duration(path: Path) -> float:
    res = run_cmd([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(path),
    ])
    val = res.stdout.strip()
    return float(val) if val else 0.0


def verify_video(path: Path) -> None:
    if not path.exists() or path.stat().st_size < 10_000:
        raise RuntimeError(f"Rendered video missing or too small: {path}")
    res = run_cmd([
        "ffprobe", "-v", "error",
        "-show_entries", "stream=codec_type",
        "-of", "csv=p=0",
        str(path),
    ])
    streams = {line.strip() for line in res.stdout.splitlines() if line.strip()}
    if "video" not in streams or "audio" not in streams:
        raise RuntimeError(f"Video missing required streams (found: {streams})")
    dur = get_duration(path)
    if dur <= 1.0:
        raise RuntimeError(f"Rendered video duration too short: {dur:.2f}s")
    print(f"Verified {path} ({dur:.2f}s, streams={sorted(streams)})", flush=True)


def make_silence(out_path: Path, seconds: float) -> None:
    run_cmd([
        "ffmpeg", "-y",
        "-f", "lavfi",
        "-i", "anullsrc=r=24000:cl=mono",
        "-t", f"{seconds:.3f}",
        "-q:a", "9",
        "-acodec", "libmp3lame",
        str(out_path),
    ])


async def tts_with_retry(text: str, cfg: dict, out_path: Path, attempts: int = 3) -> None:
    last_err = None
    for attempt in range(1, attempts + 1):
        try:
            comm = edge_tts.Communicate(
                text=text,
                voice=cfg["voice"],
                rate=cfg.get("rate", "+0%"),
                pitch=cfg.get("pitch", "+0Hz"),
            )
            await asyncio.wait_for(comm.save(str(out_path)), timeout=25)
            if out_path.exists() and out_path.stat().st_size > 0 and get_duration(out_path) > 0.3:
                return
            raise RuntimeError("Empty or ultra-short TTS audio.")
        except Exception as exc:
            last_err = exc
            print(f"TTS attempt {attempt}/{attempts} failed for {out_path.name}: {exc}", flush=True)
            await asyncio.sleep(1.5 * attempt)
    raise RuntimeError(f"TTS failed after {attempts} attempts: {last_err}")


async def build_voice_track(episode: dict, voices: dict) -> list[Path]:
    if SEGMENTS_DIR.exists():
        shutil.rmtree(SEGMENTS_DIR)
    SEGMENTS_DIR.mkdir(parents=True, exist_ok=True)

    playlist: list[Path] = []
    total = len(episode["lines"])

    lead_pad = SEGMENTS_DIR / "pad_start.mp3"
    make_silence(lead_pad, EDGE_PAD_SECONDS)
    playlist.append(lead_pad)

    for idx, line in enumerate(episode["lines"], start=1):
        voice_key = line["voice"]
        cfg = voices[voice_key]
        seg_mp3 = SEGMENTS_DIR / f"line_{idx:03d}.mp3"
        await tts_with_retry(line["text_kn"], cfg, seg_mp3)
        print(f"TTS line {idx}/{total} OK", flush=True)
        playlist.append(seg_mp3)

        pause_sec = min(float(cfg.get("pause_after", 0.4)), 0.45)
        if idx < total and pause_sec > 0:
            pad_mp3 = SEGMENTS_DIR / f"pad_{idx:03d}.mp3"
            make_silence(pad_mp3, pause_sec)
            playlist.append(pad_mp3)

    tail_pad = SEGMENTS_DIR / "pad_end.mp3"
    make_silence(tail_pad, EDGE_PAD_SECONDS)
    playlist.append(tail_pad)

    return playlist


def concat_audio(playlist: list[Path], out_mp3: Path) -> None:
    list_file = SEGMENTS_DIR / "concat.txt"
    lines = [f"file '{p.resolve()}'" for p in playlist]
    list_file.write_text("\n".join(lines), encoding="utf-8")

    run_cmd([
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(list_file),
        "-c:a", "libmp3lame",
        "-ar", "24000",
        "-ac", "1",
        "-b:a", "128k",
        str(out_mp3),
    ])


def mix_ambient_if_present(voice_mp3: Path, out_mp3: Path) -> Path:
    if not AMBIENT_PATH.exists():
        print("No assets/bg_ambient.mp3 found — using dry voice track.", flush=True)
        return voice_mp3

    print(f"Mixing {AMBIENT_PATH} at volume={AMBIENT_VOLUME}", flush=True)
    run_cmd([
        "ffmpeg", "-y",
        "-i", str(voice_mp3),
        "-stream_loop", "-1",
        "-i", str(AMBIENT_PATH),
        "-filter_complex",
        f"[1:a]volume={AMBIENT_VOLUME}[bg];[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2[out]",
        "-map", "[out]",
        "-c:a", "libmp3lame",
        "-b:a", "128k",
        str(out_mp3),
    ])
    return out_mp3


def render_video(audio_path: Path, poster_path: Path, temp_mp4: Path, final_mp4: Path) -> None:
    if not poster_path.exists():
        raise FileNotFoundError(f"Missing poster image: {poster_path}")

    duration = get_duration(audio_path)
    if duration > MAX_SHORTS_SECONDS:
        print(f"Trimming audio from {duration:.2f}s to {MAX_SHORTS_SECONDS:.2f}s for Shorts cap", flush=True)
        duration = MAX_SHORTS_SECONDS

    print(f"Rendering video for {duration:.2f}s using {poster_path}", flush=True)
    run_cmd([
        "ffmpeg", "-y",
        "-loop", "1",
        "-framerate", "24",
        "-i", str(poster_path),
        "-i", str(audio_path),
        "-c:v", "libx264",
        "-tune", "stillimage",
        "-pix_fmt", "yuv420p",
        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920",
        "-c:a", "aac",
        "-b:a", "128k",
        "-shortest",
        "-t", f"{duration:.3f}",
        str(temp_mp4),
    ])

    verify_video(temp_mp4)
    if final_mp4.exists():
        final_mp4.unlink()
    temp_mp4.replace(final_mp4)


def main() -> None:
    episode = json.loads(EPISODE_PATH.read_text(encoding="utf-8"))
    voices = json.loads(VOICES_PATH.read_text(encoding="utf-8"))

    for stale in (VOICE_MP3, MIXED_MP3, TEMP_MP4):
        if stale.exists():
            stale.unlink()

    playlist = asyncio.run(build_voice_track(episode, voices))
    concat_audio(playlist, VOICE_MP3)
    final_audio = mix_ambient_if_present(VOICE_MP3, MIXED_MP3)
    render_video(final_audio, POSTER_PATH, TEMP_MP4, FINAL_MP4)


if __name__ == "__main__":
    main()
