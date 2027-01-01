import json
import os
import re
from pathlib import Path
from google import genai
from google.genai import types

STATE_PATH = Path("config/story_state.json")
OUT_PATH = Path("build/episode.json")

MODEL_NAME = "gemini-3.5-flash-lite"
HARD_MIN_LINES = 10


def load_state() -> dict:
    return json.loads(STATE_PATH.read_text(encoding="utf-8"))


def clean_lines(raw_lines: list) -> list[dict]:
    cleaned = []
    for item in raw_lines or []:
        if not isinstance(item, dict):
            continue
        voice = str(item.get("voice", "")).strip().upper()
        text = str(item.get("text_kn", "")).strip()
        if voice not in {"MALE", "FEMALE"}:
            voice = "MALE"
        text = re.sub(r"[\x00-\x1f\x7f]", " ", text).strip()
        if text:
            cleaned.append({"voice": voice, "text_kn": text})
    return cleaned


def build_part_prompt(state: dict, part: int, prior_tail: str = "") -> str:
    ep = state.get("current_episode", 1)
    loka = state.get("loka", "Naga Loka")
    bonds = state.get("active_bonds", [])
    last_cliff = state.get("last_cliffhanger", "The ancient seal cracked in Naga Loka.")
    history = state.get("completed_episodes", [])

    if part == 1:
        opening_rule = (
            f"Start with a 1-2 sentence Kannada narrator setup (voice: MALE) explaining the PRESENT SITUATION in {loka} before any character speaks."
            if ep == 1
            else f"Start with a 1-2 sentence Kannada narrator recap (voice: MALE) of what happened before this episode ({last_cliff}) across {len(history)} prior episode(s) before dialogue begins."
        )
        section_goal = f"Write PART 1 (10 to 14 lines) of Episode {ep}. {opening_rule}"
    else:
        section_goal = (
            f"Write PART 2 (10 to 14 lines) continuing Episode {ep} directly from this moment:\n"
            f'"{prior_tail}"\n'
            "Escalate the conflict and do NOT repeat the opening recap."
        )

    return f"""
You are writing Episode {ep} of "Chakravyuha Kannada", a dark fantasy 2-voice Kannada audio serial.

CURRENT STORY STATE:
- Episode: {ep}
- Realm (Loka): {loka}
- Active Bonds/Conflicts: {json.dumps(bonds, ensure_ascii=False)}
- Previous Cliffhanger: {last_cliff}

TASK:
{section_goal}

STRICT RULES:
1. NO generic praise or filler.
2. Use ONLY "MALE" and "FEMALE" in "voice".
3. Storytelling format (NOT textbook/script labels): weave short Kannada narrative action cues into lines, e.g. "ಆಗ ರಾಜಶೇಖರ ಹೇಳುತ್ತಾನೆ, ..."
4. Output ONLY valid JSON matching the schema below.

SCHEMA:
{{
  "episode": {ep},
  "title_kn": "Short dramatic Kannada title without episode number (max 6 words)",
  "description_kn": "2-sentence Kannada synopsis + #ChakravyuhaKannada #KannadaStories #Shorts",
  "next_cliffhanger_en": "Concise 1-2 sentence English summary of where this episode ends",
  "lines": [
    {{
      "voice": "MALE",
      "text_kn": "Spoken Kannada storytelling line"
    }}
  ]
}}
""".strip()


def call_part(client: genai.Client, state: dict, part: int, prior_tail: str = "") -> dict:
    resp = client.models.generate_content(
        model=MODEL_NAME,
        contents=build_part_prompt(state, part=part, prior_tail=prior_tail),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.85,
        ),
    )
    return json.loads((resp.text or "").strip())


def enforce_bridge(lines: list[dict], loka: str) -> None:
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

    part1 = call_part(client, state, part=1)
    lines1 = clean_lines(part1.get("lines", []))
    if len(lines1) < HARD_MIN_LINES // 2:
        raise RuntimeError(f"Part 1 too short: {len(lines1)} lines.")

    tail = lines1[-1]["text_kn"]
    part2 = call_part(client, state, part=2, prior_tail=tail)
    lines2 = clean_lines(part2.get("lines", []))

    merged = (lines1 + lines2)[:26]
    if len(merged) < HARD_MIN_LINES:
        raise RuntimeError(f"Merged episode too short: {len(merged)} lines.")

    loka = state.get("loka", "Naga Loka")
    enforce_bridge(merged, loka)

    ep_num = state.get("current_episode", 1)
    raw_title = (part1.get("title_kn") or "ನಾಗಲೋಕದ ರಹಸ್ಯ").strip()

    data = {
        "episode": ep_num,
        "title_kn": f"Ep {ep_num} | {raw_title} #Shorts",
        "description_kn": part2.get("description_kn") or part1.get("description_kn") or "#ChakravyuhaKannada #Shorts",
        "next_cliffhanger_en": part2.get("next_cliffhanger_en") or part1.get("next_cliffhanger_en") or "",
        "lines": merged,
    }

    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Generated Episode {ep_num} with {len(merged)} lines (part1={len(lines1)}, part2={len(lines2)}) -> {OUT_PATH}")


if __name__ == "__main__":
    main()
