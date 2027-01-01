import json
import os
import re
from pathlib import Path
from google import genai
from google.genai import types

STATE_PATH = Path("config/story_state.json")
OUT_PATH = Path("build/episode.json")

MODEL_NAME = "gemini-3.5-flash-lite"
MIN_LINES = 20
TARGET_LINES = "24 to 32"


def load_state() -> dict:
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def build_prompt(state: dict, attempt: int = 1) -> str:
    ep = state.get("current_episode", 1)
    loka = state.get("loka", "Naga Loka")
    bonds = state.get("active_bonds", [])
    last_cliff = state.get("last_cliffhanger", "The ancient seal cracked in Naga Loka.")
    extra_push = (
        "\nIMPORTANT: Your previous attempt was too short. You MUST output AT LEAST 24 lines."
        if attempt > 1
        else ""
    )

    return f"""
You are writing Episode {ep} of "Chakravyuha Kannada", a dark fantasy 2-voice Kannada audio serial.

CURRENT STORY STATE:
- Episode: {ep}
- Realm (Loka): {loka}
- Active Bonds/Conflicts: {json.dumps(bonds, ensure_ascii=False)}
- Previous Cliffhanger: {last_cliff}

STRICT RULES:
1. NO generic praise or filler (never write "citizens are happy" or "everyone loves the king").
2. Cold open in 0-3s: start directly inside danger, an accusation, a secret, or a broken seal.
3. Use ONLY "MALE" and "FEMALE" in the "voice" field.
4. Storytelling format (NOT textbook/script labels):
   - DO NOT write raw labels like "ರಾಜಶೇಖರ: ನಾನು ಹೋಗುತ್ತೇನೆ" or 'Rajashekhara "nanu hoguttene"'.
   - Weave short Kannada narrative action cues directly into the line, e.g.:
     "ಆಗ ರಾಜಶೇಖರ ಗಂಭೀರವಾಗಿ ಹೇಳುತ್ತಾನೆ, ನಾನು ಈಗಲೇ ಹೋಗುತ್ತೇನೆ..."
     "ನಾಗಸುಂದರಿ ಕಂಪಿಸುತ್ತಾ ಉತ್ತರಿಸುತ್ತಾಳೆ, ಆ ಬಾಗಿಲನ್ನು ತೆರೆಯಬೇಡ..."
5. Length & Runtime: Write {TARGET_LINES} lines (minimum {MIN_LINES} lines). Each line should have 2-3 vivid Kannada clauses with natural pauses so total spoken audio is AT LEAST 120 seconds (2+ minutes).
6. Next-episode bridge on the FINAL line: explicitly point to what is missing or unresolved in {loka} and end with a dramatic question in the style of:
   "ರಾಜಶೇಖರ ಅದನ್ನು ಮತ್ತೆ ಹುಡುಕುತ್ತಾನೆಯೇ, ಇಲ್ಲವೇ ಎಲ್ಲಾ ಸೋಲುತ್ತಾನಾ?"
7. Output ONLY valid JSON matching the exact schema below.

SCHEMA:
{{
  "episode": {ep},
  "title_kn": "Short dramatic Kannada title without episode number (max 6 words)",
  "description_kn": "2-sentence Kannada synopsis + #ChakravyuhaKannada #KannadaStories #Shorts",
  "next_cliffhanger_en": "Concise 1-2 sentence English summary of where this episode ends for continuity",
  "lines": [
    {{
      "voice": "MALE",
      "text_kn": "Spoken Kannada storytelling line with narrative cue"
    }}
  ]
}}
{extra_push}
""".strip()


def validate_episode(data: dict) -> None:
    lines = data.get("lines")
    if not isinstance(lines, list) or len(lines) < MIN_LINES:
        count = len(lines) if isinstance(lines, list) else 0
        raise ValueError(f"Generated episode has too few lines: {count} (expected {TARGET_LINES}).")
    for idx, line in enumerate(lines, start=1):
        voice = str(line.get("voice", "")).strip().upper()
        text = str(line.get("text_kn", "")).strip()
        if voice not in {"MALE", "FEMALE"}:
            raise ValueError(f"Line {idx} has invalid voice: {voice}")
        if not text:
            raise ValueError(f"Line {idx} has empty text_kn.")
        line["voice"] = voice
        line["text_kn"] = re.sub(r"[\x00-\x1f\x7f]", " ", text).strip()


def enforce_bridge(data: dict, loka: str) -> None:
    lines = data["lines"]
    bridge_kn = (
        f"ಆದರೆ {loka}ದಲ್ಲಿ ಇನ್ನೂ ಏನೋ ಕಾಣೆಯಾಗಿದೆ... "
        "ರಾಜಶೇಖರ ಅದನ್ನು ಮತ್ತೆ ಹುಡುಕುತ್ತಾನೆಯೇ, ಇಲ್ಲವೇ ಎಲ್ಲಾ ಸೋಲುತ್ತಾನಾ?"
    )
    last_text = lines[-1]["text_kn"]
    if "ಹುಡುಕುತ್ತಾನೆಯೇ" not in last_text and "ಸೋಲುತ್ತಾನಾ" not in last_text:
        lines[-1]["text_kn"] = f"{last_text} {bridge_kn}".strip()


def main() -> None:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY environment variable.")

    state = load_state()
    client = genai.Client(api_key=api_key)

    data = None
    last_err = None
    for attempt in (1, 2, 3):
        resp = client.models.generate_content(
            model=MODEL_NAME,
            contents=build_prompt(state, attempt=attempt),
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.85,
            ),
        )
        raw = (resp.text or "").strip()
        candidate = json.loads(raw)
        try:
            validate_episode(candidate)
            data = candidate
            break
        except ValueError as exc:
            last_err = exc
            print(f"Attempt {attempt} failed validation: {exc}")

    if data is None:
        raise RuntimeError(f"Failed to generate enough lines after retries: {last_err}")

    enforce_bridge(data, state.get("loka", "Naga Loka"))

    ep_num = state.get("current_episode", 1)
    raw_title = data.get("title_kn", "").strip()
    data["title_kn"] = f"Ep {ep_num} | {raw_title} #Shorts"

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Generated Episode {data.get('episode')} with {len(data['lines'])} lines -> {OUT_PATH}")


if __name__ == "__main__":
    main()
