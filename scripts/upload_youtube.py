import json
import os
from pathlib import Path
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCRIPT_PATH = Path("build/episode_script.json")
STATE_PATH = Path("config/story_state.json")
VIDEO_PATH = Path("build/final_short.mp4")


def main():
    creds = Credentials.from_authorized_user_info(json.loads(os.environ["YT_TOKEN_JSON"]))
    youtube = build("youtube", "v3", credentials=creds)

    script = json.loads(SCRIPT_PATH.read_text(encoding="utf-8"))
    privacy = os.environ.get("YT_PRIVACY", "private")

    body = {
        "snippet": {
            "title": script["title_kn"][:95],
            "description": script["description_kn"],
            "categoryId": "24",
            "defaultLanguage": "kn",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(str(VIDEO_PATH), mimetype="video/mp4", resumable=True)
    response = youtube.videos().insert(part="snippet,status", body=body, media_body=media).execute()
    video_id = response["id"]
    print(f"Uploaded video ID: {video_id} ({privacy})")

    state = json.loads(STATE_PATH.read_text(encoding="utf-8"))
    state.setdefault("completed_episodes", []).append({
        "episode": script["episode"],
        "video_id": video_id,
        "title_kn": script["title_kn"],
    })
    state["current_episode"] = script["episode"] + 1
    state["last_cliffhanger"] = script.get("next_cliffhanger_en", "")
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
