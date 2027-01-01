import json
import os
import re
from pathlib import Path
from google import genai
from google.genai import types

STATE_PATH = Path("config/story_state.json")
OUT_PATH = Path("build/episode.json")

MODEL_NAME = "gemini-3.5-flash-lite"
MIN_LINES = 18
MAX_LINES = 24


def load_state() -> dict:
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def build_prompt(state: dict, attempt: int = 1) -> str:
    ep = state.get("current_episode", 1)
    loka = state.get("loka", "Naga Loka")
    bonds = state.get("active_bonds", [])
    last_cliff = state.get("last_cliffhanger", "The ancient seal cracked in Naga Loka.")
    history = state.get("completed_episodes", [])

    opening_rule = (
        f"Episode 1 opening: Start with a 1-2 sentence Kannada narrator setup (voice: MALE) explaining the PRESENT SITUATION in {loka} before any character speaks."
        if ep == 1
        else f"Episode {ep} opening: Start with a 1-2 sentence Kannada narrator recap (voice: MALE) of what happened before this episode ({last_cliff}) and why {len(history)} prior episode(s) led here, before dialogue begins."
    )

    extra_push = (
        f"\nIMPORTANT: Output between {MIN_LINES} and {MAX_LINES} lines so runtime stays between 135s and 170s (under 180s for Shorts)."
        if attempt > 1
        else ""
    )

    return f"""
You are writing Episode {ep} of "Chakravyuha Kannada", a dark fantasy 2-voice Kannada audio serial for YouTube Shorts.

CURRENT STORY STATE:
- Episode: {ep}
- Realm (Loka): {loka}
- Active Bonds/Conflicts: {json.dumps(bonds, ensure_ascii=False)}
- Previous Cliffhanger: {last_cliff}

STRICT RULES:
1. NO generic praise or filler (never write "citizens are happy" or "everyone loves the king").
2. {opening_rule}
3. Use ONLY "MALE" and "FEMALE" in the "voice" field.
4. Storytelling format (NOT textbook/script labels):
   - Never write raw "Name: quote" labels.
   - Weave short Kannada narrative action cues directly into lines, e.g. "ಆಗ ರಾಜಶೇಖರ ಗಂಭೀರವಾಗಿ ಹೇಳುತ್ತಾನೆ, ..."
5. Length & Shorts Cap: Write {MIN_LINES} to {MAX_LINES} lines with concise, punchy clauses so total spoken audio is 135-170 seconds (strictly under 180s so YouTube classifies it as a Short).
6. Next-episode bridge on the FINAL line: point to what is missing/unresolved in {loka} and end with a question like:
   "ರಾಜಶೇಖರ ಅದನ್ನು ಮತ್ತೆ ಹುಡುಕುತ್ತಾನೆಯೇ, ಇಲ್ಲವೇ ಎಲ್ಲಾ ಸೋಲುತ್ತಾನಾ?"
7. Output ONLY valid JSON matching the schema below.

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
    if not isinstance(lines, list) or not (MIN_LINES <= len(lines) <= MAX_LINES + 4):
        count = len(lines) if isinstance(lines, list) else 0
        raise ValueError(f"Line count out of range: {count} (target {MIN_LINES}-{MAX_LINES}).")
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
        candidate = json.loads((resp.text or "").strip())
        try:
            validate_episode(candidate)
            data = candidate
            break
        except ValueError as exc:
            last_err = exc
            print(f"Attempt {attempt} failed validation: {exc}")

    if data is None:
        raise RuntimeError(f"Failed to generate valid line count after retries: {last_err}")

    enforce_bridge(data, state.get("loka", "Naga Loka"))

    ep_num = state.get("current_episode", 1)
    raw_title = data.get("title_kn", "").strip()
    data["title_kn"] = f"Ep {ep_num} | {raw_title} #Shorts"

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Generated Episode {data.get('episode')} with {len(data['lines'])} lines -> {OUT_PATH}")


if __name__ == "__main__":
    main()
