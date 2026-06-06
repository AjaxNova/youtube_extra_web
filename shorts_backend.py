#!/usr/bin/env python3
"""
Shorts Manager — Flask Backend
Run: python shorts_backend.py
Then open http://localhost:5000
"""

import os, json, pickle, subprocess
from flask import Flask, request, Response, send_file
from googleapiclient.discovery import build
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request

app = Flask(__name__)

SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
TOKEN_FILE = "token.pkl"
CLIENT_SECRET_FILE = "client_secret.json"


def get_youtube_client():
    creds = None
    if os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE, "rb") as f:
            creds = pickle.load(f)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRET_FILE, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(TOKEN_FILE, "wb") as f:
            pickle.dump(creds, f)
    return build("youtube", "v3", credentials=creds)


def fetch_shorts(channel_handle, max_duration, max_per_channel):
    url = channel_handle
    if not url.startswith("http"):
        handle = channel_handle.lstrip("@")
        url = f"https://www.youtube.com/@{handle}/shorts"
    elif "/shorts" not in url:
        url = url.rstrip("/") + "/shorts"

    cmd = [
        "yt-dlp", "--flat-playlist",
        "--playlist-end", str(max_per_channel),
        "--print", "%(id)s|%(title)s",
        "--no-warnings", url,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    videos = []
    for line in result.stdout.strip().split("\n"):
        line = line.strip()
        if not line or "|" not in line:
            continue
        try:
            parts = line.split("|", 1)
            if len(parts) < 2:
                continue
            vid_id, title = parts
            if vid_id:
                videos.append({"id": vid_id, "title": title, "duration": 0})
        except:
            pass
    return videos


def get_playlist_video_ids(youtube, playlist_id):
    existing, token = set(), None
    while True:
        resp = youtube.playlistItems().list(
            part="contentDetails", playlistId=playlist_id,
            maxResults=50, pageToken=token,
        ).execute()
        for item in resp.get("items", []):
            existing.add(item["contentDetails"]["videoId"])
        token = resp.get("nextPageToken")
        if not token:
            break
    return existing


def add_to_playlist(youtube, playlist_id, video_id):
    try:
        youtube.playlistItems().insert(
            part="snippet",
            body={"snippet": {"playlistId": playlist_id, "resourceId": {"kind": "youtube#video", "videoId": video_id}}},
        ).execute()
        return "added"
    except Exception as e:
        err = str(e)
        print(f"ADD ERROR: {err}")  # ADD THIS LINE
        if "quota" in err.lower(): return "quota"
        if "duplicate" in err.lower() or "already" in err.lower(): return "skipped"
        return "failed"


def evt(type_, **kwargs):
    return json.dumps({"type": type_, **kwargs}) + "\n"


@app.route("/")
def index():
    return send_file("shorts_manager.html")


@app.route("/api/run", methods=["POST"])
def run():
    data = request.get_json()
    playlist_id  = data.get("playlistId", "").strip()
    channels     = data.get("channels", [])
    max_duration = int(data.get("maxDuration", 90))
    max_per_ch   = int(data.get("maxPerChannel", 50))

    def generate():
        try:
            yield evt("log", msg="Authenticating with YouTube...", level="info")
            youtube = get_youtube_client()
            yield evt("log", msg="Authenticated!", level="success")

            yield evt("log", msg="Checking existing playlist videos...", level="info")
            existing_ids = get_playlist_video_ids(youtube, playlist_id)
            yield evt("log", msg=f"Playlist already has {len(existing_ids)} videos", level="info")

            stats = {"found": 0, "added": 0, "skipped": 0, "failed": 0}
            all_shorts, seen_ids = [], set()

            for i, channel in enumerate(channels):
                yield evt("log", msg=f"Scanning {channel}...", level="info")
                try:
                    shorts = fetch_shorts(channel, max_duration, max_per_ch)
                    new_s = [v for v in shorts if v["id"] not in seen_ids]
                    for v in new_s: seen_ids.add(v["id"])
                    all_shorts.extend(new_s)
                    stats["found"] += len(new_s)
                    yield evt("log", msg=f"Found {len(new_s)} shorts from {channel}", level="success")
                    yield evt("stats", data=dict(stats))
                    yield evt("progress", pct=int((i+1)/len(channels)*40), label=f"Fetched {stats['found']} shorts...")
                except Exception as e:
                    yield evt("log", msg=f"Failed for {channel}: {e}", level="error")

            new_shorts = [v for v in all_shorts if v["id"] not in existing_ids]
            yield evt("log", msg=f"{stats['found']} found | {len(new_shorts)} new to add", level="info")

            if not new_shorts:
                yield evt("log", msg="Nothing new to add — playlist is up to date!", level="success")
                yield evt("progress", pct=100, label="Complete")
                return

            yield evt("log", msg=f"Adding {len(new_shorts)} shorts to playlist...", level="info")

            for i, video in enumerate(new_shorts):
                title = video.get("title", "Unknown")[:55]
                result = add_to_playlist(youtube, playlist_id, video["id"])

                if result == "added":
                    stats["added"] += 1
                    yield evt("log", msg=f"[{i+1}/{len(new_shorts)}] Added: {title}", level="success")
                elif result == "skipped":
                    stats["skipped"] += 1
                    yield evt("log", msg=f"[{i+1}/{len(new_shorts)}] Already exists: {title}", level="info")
                elif result == "quota":
                    yield evt("log", msg="YouTube API quota exceeded! Wait 24hrs and try again.", level="warning")
                    break
                else:
                    stats["failed"] += 1
                    yield evt("log", msg=f"[{i+1}/{len(new_shorts)}] Failed: {title}", level="error")

                yield evt("stats", data=dict(stats))
                yield evt("progress", pct=40+int((i+1)/len(new_shorts)*60), label=f"{stats['added']} added...")

        except FileNotFoundError:
            yield evt("log", msg="client_secret.json not found! Download it from Google Cloud Console.", level="error")
        except Exception as e:
            yield evt("log", msg=f"Error: {e}", level="error")

    return Response(generate(), mimetype="text/plain", headers={"X-Accel-Buffering": "no"})


if __name__ == "__main__":
    print("\nShorts Manager Backend running at http://localhost:5000\n")
    app.run(debug=False, port=5000)
