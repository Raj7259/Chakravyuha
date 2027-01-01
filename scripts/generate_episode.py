import json
import os
from pathlib import Path
from google import genai
from google.genai import types

STATE_PATH = Path("config/story_state.json")
OUT_PATH = Path("build/episode_script.json")


def build_prompt(state: dict) -> str:
    ep = state["current_episode"]
    loka = state.get("loka", "Naga Loka")
    bonds = state.get("active_bonds", "")
    prev = state.get("last_cliffhanger", "")

    return f"""
You are writing Episode {ep} of "Chakravyuha Kannada" for YouTube Shorts (55-75 seconds).
Format: Single movie-poster visual with continuous, gripping 2-voice Kannada storytelling (NOT slow grandma narration).

Realm (Loka): {loka}
Character Bonds & Tension: {bonds}
Previous Cliffhanger: {prev}

RULES:
1. NO generic praise or filler (never write "citizens are happy" or "everyone loves the king").
2. Cold open in 0-3s: start inside danger, an accusation, a secret, or a broken seal.
3. Use ONLY "MALE" and "FEMALE" voices. Include character name callouts in dialogue so listeners know who is speaking.
4. Write 8 to 12 short, punchy spoken Kannada lines with emotional friction (debts, oaths, suspicion).
5. End with a tense cliffhanger.

Return ONLY valid JSON:
{{
  "episode": {ep},
  "title_kn": "Short Kannada title #Shorts",
  "description_kn": "2-line Kannada teaser #ChakravyuhaKannada #KannadaStories #Shorts",
  "next_cliffhanger_en": "One sentence summary of the cliffhanger",
  "lines": [
    {{"voice": "FEMALE", "line_kn": "..."}},
    {{"voice": "MALE", "line_kn": "..."}}
  ]
}}
""".strip()


def main():
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=build_prompt(state),
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.85,
        ),
    )

    script = json.loads(response.text)
    OUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUT_PATH.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Generated Episode {script['episode']}: {len(script['lines'])} lines")


if __name__ == "__main__":
    main()
