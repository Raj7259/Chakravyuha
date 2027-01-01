import json
import os
import sys
from pathlib import Path
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

EPISODE_PATHS = [Path("build/episode.json"), Path("build/episode_script.json")]
VIDEO_PATH = Path("build/final_short.mp4")
STATE_PATH = Path("config/story_state.json")

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def load_episode() -> dict:
    for p in EPISODE_PATHS:
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    raise FileNotFoundError("Missing build/episode.json (and fallback build/episode_script.json).")


def get_youtube_service():
    raw_token = os.environ.get("YT_TOKEN_JSON", "").strip()
    if not raw_token:
        raise RuntimeError("Missing YT_TOKEN_JSON secret.")

    token_data = json.loads(raw_token)
    creds = Credentials.from_authorized_user_info(token_data, SCOPES)
    if creds.expired and creds.refresh_token:
        creds.refresh(Request())
    return build("youtube", "v3", credentials=creds)


def resolve_privacy() -> str:
    val = (os.environ.get("YT_PRIVACY") or "private").strip().lower()
    return val if val in {"private", "unlisted", "public"} else "private"


def main() -> None:
    if not VIDEO_PATH.exists() or VIDEO_PATH.stat().st_size < 10_000:
        raise FileNotFoundError(f"Rendered video missing or invalid: {VIDEO_PATH}")

    episode = load_episode()
    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))

    ep_num = int(episode.get("episode", state.get("current_episode", 1)))
    title = (episode.get("title_kn") or f"Ep {ep_num} | Chakravyuha Kannada #Shorts")[:100]
    description = episode.get("description_kn") or "Chakravyuha Kannada dark fantasy serial."
    privacy = resolve_privacy()

    youtube = get_youtube_service()
    body = {
        "snippet": {
            "title": title,
            "description": description,
            "categoryId": "24",
            "defaultLanguage": "kn",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(str(VIDEO_PATH), mimetype="video/mp4", resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)

    response = None
    while response is None:
        _, response = request.next_chunk()

    video_id = response.get("id")
    if not video_id:
        raise RuntimeError(f"Upload returned no video ID: {response}")

    print(f"Uploaded Episode {ep_num} -> https://youtu.be/{video_id} ({privacy})")

    completed = state.get("completed_episodes", [])
    completed.append({
        "episode": ep_num,
        "video_id": video_id,
        "title_kn": title,
        "privacy": privacy,
    })
    state["completed_episodes"] = completed
    state["current_episode"] = ep_num + 1
    if episode.get("next_cliffhanger_en"):
        state["last_cliffhanger"] = episode["next_cliffhanger_en"]

    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Updated {STATE_PATH} -> next current_episode={state['current_episode']}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"Upload failed: {exc}", file=sys.stderr)
        sys.exit(1)
