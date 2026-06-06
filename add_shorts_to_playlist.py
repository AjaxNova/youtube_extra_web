#!/usr/bin/env python3
"""
Malayalam Shorts → YouTube Playlist Adder
------------------------------------------
Fetches all Shorts (≤90s) from given YouTube channels
and adds them to your YouTube playlist automatically.

Requirements:
  pip install yt-dlp google-auth google-auth-oauthlib google-api-python-client

Setup:
  1. Go to https://console.cloud.google.com
  2. Create a project → Enable "YouTube Data API v3"
  3. Create OAuth 2.0 credentials (Desktop App)
  4. Download client_secret.json → put it in same folder as this script
  5. Fill in YOUR_PLAYLIST_ID below
  6. Run: python add_shorts_to_playlist.py
"""

import os
import json
import subprocess
import pickle
from googleapiclient.discovery import build
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request

# ─────────────────────────────────────────
# CONFIG — edit these
# ─────────────────────────────────────────
PLAYLIST_ID = "YOUR_PLAYLIST_ID_HERE"  # e.g. PLxxxxxxxxxxxxxxxx

CHANNELS = [
    "https://www.youtube.com/@hashireeeee777",
    "https://www.youtube.com/@Karikku_Fresh",
    "https://www.youtube.com/@malayalamcomedyscenes",
    # Add more channels here
]

MAX_SHORTS_PER_CHANNEL = 50   # how many shorts to pull per channel
MAX_DURATION_SECONDS   = 90   # filter: only videos ≤ this duration
# ─────────────────────────────────────────

SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
TOKEN_FILE = "token.pkl"
CLIENT_SECRET_FILE = "client_secret.json"


def get_authenticated_service():
    """Authenticate and return YouTube API client."""
    creds = None

    if os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, "rb") as f:
            creds = pickle.load(f)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CLIENT_SECRET_FILE):
                print(f"\n❌ '{CLIENT_SECRET_FILE}' not found!")
                print("   Download it from Google Cloud Console → APIs & Services → Credentials")
                exit(1)
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_FILE, SCOPES)
            creds = flow.run_local_server(port=0)

        with open(TOKEN_FILE, "wb") as f:
            pickle.dump(creds, f)
        print("✅ Auth token saved — won't need to log in again next run")

    return build("youtube", "v3", credentials=creds)


def fetch_shorts_from_channel(channel_url: str) -> list[dict]:
    """Use yt-dlp to fetch all Shorts (≤90s) from a channel."""
    print(f"\n🔍 Fetching shorts from: {channel_url}")

    shorts_url = channel_url.rstrip("/") + "/shorts"

    cmd = [
        "yt-dlp",
        "--flat-playlist",           # don't download, just get metadata
        "--playlist-end", str(MAX_SHORTS_PER_CHANNEL),
        "--match-filter", f"duration <= {MAX_DURATION_SECONDS}",
        "--print", '{"id":"%(id)s","title":"%(title)s","duration":%(duration)s}',
        "--no-warnings",
        shorts_url,
    ]

    result = subprocess.run(cmd, capture_output=True, text=True)

    videos = []
    for line in result.stdout.strip().split("\n"):
        line = line.strip()
        if not line:
            continue
        try:
            video = json.loads(line)
            if video.get("id") and video.get("duration", 999) <= MAX_DURATION_SECONDS:
                videos.append(video)
        except json.JSONDecodeError:
            continue

    print(f"   ✅ Found {len(videos)} shorts")
    return videos


def get_existing_playlist_video_ids(youtube, playlist_id: str) -> set[str]:
    """Fetch all video IDs already in the playlist to avoid duplicates."""
    print(f"\n📋 Checking existing videos in playlist...")
    existing_ids = set()
    next_page_token = None

    while True:
        request = youtube.playlistItems().list(
            part="contentDetails",
            playlistId=playlist_id,
            maxResults=50,
            pageToken=next_page_token,
        )
        response = request.execute()

        for item in response.get("items", []):
            existing_ids.add(item["contentDetails"]["videoId"])

        next_page_token = response.get("nextPageToken")
        if not next_page_token:
            break

    print(f"   ℹ️  Playlist already has {len(existing_ids)} videos")
    return existing_ids


def add_video_to_playlist(youtube, playlist_id: str, video_id: str, title: str) -> bool:
    """Add a single video to the playlist."""
    try:
        youtube.playlistItems().insert(
            part="snippet",
            body={
                "snippet": {
                    "playlistId": playlist_id,
                    "resourceId": {
                        "kind": "youtube#video",
                        "videoId": video_id,
                    },
                }
            },
        ).execute()
        return True
    except Exception as e:
        error_msg = str(e)
        if "quotaExceeded" in error_msg:
            print(f"\n⚠️  YouTube API quota exceeded! Wait 24hrs and run again.")
            print(   "   Tip: Free quota is 10,000 units/day. Each insert costs 50 units (~200 videos/day)")
            return False
        elif "duplicate" in error_msg.lower() or "403" in error_msg:
            print(f"   ⏭️  Skipped (already in playlist): {title[:50]}")
            return True
        else:
            print(f"   ❌ Failed to add '{title[:50]}': {e}")
            return True  # continue with others


def main():
    print("=" * 55)
    print("  Malayalam Shorts → YouTube Playlist Adder")
    print("=" * 55)

    if PLAYLIST_ID == "YOUR_PLAYLIST_ID_HERE":
        print("\n❌ Please set your PLAYLIST_ID in the script first!")
        print("   Find it in the URL when viewing your playlist:")
        print("   youtube.com/playlist?list=PLxxxxxxxx  ← that's your ID")
        exit(1)

    # Step 1 — Auth
    print("\n🔐 Authenticating with YouTube...")
    youtube = get_authenticated_service()
    print("✅ Authenticated!")

    # Step 2 — Fetch existing playlist videos (dedup)
    existing_ids = get_existing_playlist_video_ids(youtube, PLAYLIST_ID)

    # Step 3 — Fetch shorts from all channels
    all_shorts = []
    for channel_url in CHANNELS:
        shorts = fetch_shorts_from_channel(channel_url)
        all_shorts.extend(shorts)

    # Deduplicate across channels
    seen = set()
    unique_shorts = []
    for v in all_shorts:
        if v["id"] not in seen:
            seen.add(v["id"])
            unique_shorts.append(v)

    # Filter out already in playlist
    new_shorts = [v for v in unique_shorts if v["id"] not in existing_ids]

    print(f"\n📊 Summary:")
    print(f"   Total shorts found:     {len(unique_shorts)}")
    print(f"   Already in playlist:    {len(unique_shorts) - len(new_shorts)}")
    print(f"   New to add:             {len(new_shorts)}")

    if not new_shorts:
        print("\n✅ Nothing new to add — playlist is up to date!")
        return

    # Step 4 — Add to playlist
    print(f"\n➕ Adding {len(new_shorts)} new shorts to playlist...\n")
    added = 0
    for i, video in enumerate(new_shorts, 1):
        title = video.get("title", "Unknown")
        vid_id = video["id"]
        duration = video.get("duration", 0)

        print(f"   [{i}/{len(new_shorts)}] {title[:50]}... ({duration}s)", end=" ")
        success = add_video_to_playlist(youtube, PLAYLIST_ID, vid_id, title)
        if success:
            print("✅")
            added += 1
        else:
            break  # quota exceeded

    print(f"\n🎉 Done! Added {added}/{len(new_shorts)} videos to your playlist.")
    print(f"   View it: https://www.youtube.com/playlist?list={PLAYLIST_ID}")


if __name__ == "__main__":
    main()
