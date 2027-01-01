import json
import os
import re
from pathlib import Path
from google import genai
from google.genai import types

STATE_PATH = Path("config/story_state.json")
OUT_PATH = Path("build/episode.json")

MODEL_NAME = "gemini-3.5-flash-lite"


def load_state() -> dict:
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def build_prompt(state: dict) -> str:
    ep = state.get("current_episode", 1)
    loka = state.get("loka", "Naga Loka")
    bonds = state.get("active_bonds", [])
    last_cliff = state.get("last_cliffhanger", "The ancient seal cracked in Naga Loka.")

    return f"""
You are writing Episode {ep} of "Chakravyuha Kannada", a dark fantasy 2-voice Kannada audio serial for YouTube Shorts.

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
   - Instead, weave short Kannada narrative action cues directly into the line, for example:
     "ಆಗ ರಾಜಶೇಖರ ಗಂಭೀರವಾಗಿ ಹೇಳುತ್ತಾನೆ, ನಾನು ಈಗಲೇ ಹೋಗುತ್ತೇನೆ..."
     "ನಾಗಸುಂದರಿ ಕಂಪಿಸುತ್ತಾ ಉತ್ತರಿಸುತ್ತಾಳೆ, ಆ ಬಾಗಿಲನ್ನು ತೆರೆಯಬೇಡ..."
5. Length & Pacing: Write 12 to 16 lines with rich clauses, natural pauses (commas/ellipses), and emotional escalation so total spoken runtime lands around 55-70 seconds.
6. End with a tense, unresolved cliffhanger.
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
""".strip()


def validate_episode(data: dict) -> None:
    if not isinstance(data.get("lines"), list) or len(data["lines"]) < 8:
        raise ValueError("Generated episode has too few lines (expected 12-16).")
    for idx, line in enumerate(data["lines"], start=1):
        voice = str(line.get("voice", "")).strip().upper()
        text = str(line.get("text_kn", "")).strip()
        if voice not in {"MALE", "FEMALE"}:
            raise ValueError(f"Line {idx} has invalid voice: {voice}")
        if not text:
            raise ValueError(f"Line {idx} has empty text_kn.")
        line["voice"] = voice
        line["text_kn"] = re.sub(r"[\x00-\x1f\x7f]", " ", text).strip()


def main() -> None:
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY environment variable.")

    state = load_state()
    client = genai.Client(api_key=api_key)

    resp = client.models.generate_content(
        model=MODEL_NAME,
        contents=build_prompt(state),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.85,
        ),
    )

    raw = (resp.text or "").strip()
    data = json.loads(raw)
    validate_episode(data)

    ep_num = state.get("current_episode", 1)
    raw_title = data.get("title_kn", "").strip()
    data["title_kn"] = f"Ep {ep_num} | {raw_title} #Shorts"

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Generated Episode {data.get('episode')} with {len(data['lines'])} lines -> {OUT_PATH}")


if __name__ == "__main__":
    main()
