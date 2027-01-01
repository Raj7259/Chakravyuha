import asyncio
import json
import subprocess
from pathlib import Path
import edge_tts

SCRIPT_PATH = Path("build/episode_script.json")
VOICES_PATH = Path("config/voices.json")
POSTER_PATH = Path("assets/default.png")
AMBIENT_PATH = Path("assets/bg_ambient.mp3")
SEG_DIR = Path("build/segments")
VOICE_TRACK = Path("build/episode_voice.mp3")
FINAL_VIDEO = Path("build/final_short.mp4")


def run(cmd: list[str]):
    subprocess.run(cmd, check=True)


def get_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


async def synth_line(text: str, cfg: dict, out_mp3: Path):
    comm = edge_tts.Communicate(
        text=text,
        voice=cfg["voice"],
        rate=cfg.get("rate", "+0%"),
        pitch=cfg.get("pitch", "+0Hz"),
    )
    await comm.save(str(out_mp3))


async def main():
    if not POSTER_PATH.exists():
        raise FileNotFoundError("Missing assets/default.png. Upload your 1080x1920 poster first.")

    script = json.loads(SCRIPT_PATH.read_text(encoding="utf-8"))
    voices = json.loads(VOICES_PATH.read_text(encoding="utf-8"))
    SEG_DIR.mkdir(parents=True, exist_ok=True)

    concat_items: list[Path] = []

    for idx, item in enumerate(script["lines"]):
        voice_key = item.get("voice", "MALE").upper().strip()
        if voice_key not in voices:
            voice_key = "MALE"
        line_kn = item.get("line_kn", "").strip()
        if not line_kn:
            continue

        cfg = voices[voice_key]
        raw_mp3 = SEG_DIR / f"line_{idx:02d}_{voice_key}.mp3"
        padded_mp3 = SEG_DIR / f"pad_{idx:02d}_{voice_key}.mp3"
        pause_sec = float(cfg.get("pause_after", 0.35))

        await synth_line(line_kn, cfg, raw_mp3)

        # Pad each line with exact silence so lines never clip when concatenated
        run([
            "ffmpeg", "-y",
            "-i", str(raw_mp3),
            "-f", "lavfi", "-t", f"{pause_sec:.3f}", "-i", "anullsrc=r=44100:cl=stereo",
            "-filter_complex",
            "[0:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo[a0];"
            "[1:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo[a1];"
            "[a0][a1]concat=n=2:v=0:a=1[aout]",
            "-map", "[aout]",
            "-c:a", "libmp3lame", "-b:a", "128k",
            str(padded_mp3),
        ])
        concat_items.append(padded_mp3)

    if not concat_items:
        raise RuntimeError("No dialogue lines to synthesize.")

    list_file = SEG_DIR / "audio_list.txt"
    list_file.write_text(
        "\n".join(f"file '{p.resolve()}'" for p in concat_items),
        encoding="utf-8",
    )
    run([
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0", "-i", str(list_file),
        "-c", "copy",
        str(VOICE_TRACK),
    ])

    if AMBIENT_PATH.exists():
        mixed_audio = Path("build/episode_mixed.mp3")
        run([
            "ffmpeg", "-y",
            "-i", str(VOICE_TRACK),
            "-stream_loop", "-1", "-i", str(AMBIENT_PATH),
            "-filter_complex",
            "[1:a]volume=0.08,aresample=44100[bg];[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2[aout]",
            "-map", "[aout]",
            "-c:a", "libmp3lame", "-b:a", "128k",
            str(mixed_audio),
        ])
        audio_input = mixed_audio
    else:
        audio_input = VOICE_TRACK

    total_dur = get_duration(audio_input)

    # Single poster held for the exact full audio duration (no -t 30 cutoff)
    run([
        "ffmpeg", "-y",
        "-loop", "1", "-i", str(POSTER_PATH),
        "-i", str(audio_input),
        "-vf", "scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1,format=yuv420p",
        "-t", f"{total_dur:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-r", "30",
        "-c:a", "aac", "-b:a", "128k",
        str(FINAL_VIDEO),
    ])
    print(f"Rendered {FINAL_VIDEO} ({total_dur:.2f}s)")


if __name__ == "__main__":
    asyncio.run(main())
