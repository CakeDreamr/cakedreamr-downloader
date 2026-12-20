
import json
import re
import shutil
import subprocess
import uuid
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

app = FastAPI(title="CakeDreamr Downloader")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://cakedreamr.com",
        "https://www.cakedreamr.com"
    ],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition", "Content-Length"]
)

DOWNLOAD_DIR = Path("/tmp/downloads")
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

MAX_DOWNLOAD_SIZE = 500 * 1024 * 1024
ALLOWED_FORMATS = {"mp4", "webm", "mp3", "gif", "original"}


class URLRequest(BaseModel):
    url: str = Field(min_length=8, max_length=4096)


class DownloadRequest(URLRequest):
    format: str = "mp4"
    quality: str = "best"


def validate_url(url):
    parsed = urlparse(url)

    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(400, "Invalid video URL.")

    return url


def run_ytdlp(args):
    try:
        result = subprocess.run(
            ["yt-dlp", "--no-warnings", "--no-playlist"] + args,
            capture_output=True,
            text=True,
            timeout=180
        )
    except subprocess.TimeoutExpired:
        raise HTTPException(504, "Video processing timed out.")
    except FileNotFoundError:
        raise HTTPException(500, "yt-dlp is not installed.")

    if result.returncode != 0:
        message = result.stderr.strip() or "Unable to process this video."
        raise HTTPException(400, message[-1000:])

    return result


def get_video_info(url):
    validate_url(url)

    result = run_ytdlp([
        "--dump-single-json",
        "--skip-download",
        url
    ])

    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        raise HTTPException(500, "Could not read video information.")


def clean_filename(name):
    name = re.sub(r'[\\/:*?"<>|]', "", name or "video")
    return name[:120].strip() or "video"


@app.get("/")
def home():
    return {
        "status": "online",
        "service": "CakeDreamr Downloader"
    }


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/analyze")
def analyze_video(request: URLRequest):
    info = get_video_info(request.url)

    formats = []
    for item in info.get("formats", []):
        if not item.get("url"):
            continue

        formats.append({
            "format_id": item.get("format_id"),
            "ext": item.get("ext"),
            "resolution": item.get("resolution"),
            "width": item.get("width"),
            "height": item.get("height"),
            "filesize": item.get("filesize") or item.get("filesize_approx"),
            "vcodec": item.get("vcodec"),
            "acodec": item.get("acodec"),
            "format_note": item.get("format_note")
        })

    return {
        "id": info.get("id"),
        "title": info.get("title"),
        "thumbnail": info.get("thumbnail"),
        "duration": info.get("duration"),
        "uploader": info.get("uploader"),
        "webpage_url": info.get("webpage_url"),
        "extractor": info.get("extractor"),
        "formats": formats
    }


@app.post("/download")
def download_video(request: DownloadRequest):
    validate_url(request.url)

    output_format = request.format.lower()
    quality = request.quality.lower()

    if output_format not in ALLOWED_FORMATS:
        raise HTTPException(400, "Unsupported output format.")

    if quality not in ("best", "1080p", "720p", "480p", "360p", "audio"):
        raise HTTPException(400, "Unsupported video quality.")

    job_id = uuid.uuid4().hex
    output_template = str(DOWNLOAD_DIR / f"{job_id}.%(ext)s")

    args = [
        "--no-playlist",
        "--no-warnings",
        "--max-filesize", str(MAX_DOWNLOAD_SIZE),
        "-o", output_template
    ]

    if quality == "audio" or output_format == "mp3":
        args += [
            "-x",
            "--audio-format", "mp3",
            "--audio-quality", "192K"
        ]
        output_format = "mp3"
    else:
        if quality == "best":
            format_selector = "bv*+ba/b"
        else:
            format_selector = (
                f"bv*[height<={quality.replace('p', '')}]+ba/"
                f"b[height<={quality.replace('p', '')}]"
            )

        args += ["-f", format_selector]

        if output_format == "mp4":
            args += ["--merge-output-format", "mp4"]
        elif output_format == "webm":
            args += ["--merge-output-format", "webm"]
        elif output_format == "gif":
            raise HTTPException(
                400,
                "GIF conversion is not supported by this endpoint yet."
            )

    args.append(request.url)

    run_ytdlp(args)

    files = list(DOWNLOAD_DIR.glob(f"{job_id}.*"))
    files = [f for f in files if f.is_file()]

    if not files:
        raise HTTPException(500, "Download completed but no output file was found.")

    output_file = files[0]

    if output_file.stat().st_size > MAX_DOWNLOAD_SIZE:
        output_file.unlink(missing_ok=True)
        raise HTTPException(413, "Downloaded file exceeds the size limit.")

    try:
        info = get_video_info(request.url)
        title = clean_filename(info.get("title"))
    except Exception:
        title = "video"

    extension = output_file.suffix.lstrip(".") or "mp4"

    return FileResponse(
        path=output_file,
        filename=f"{title}.{extension}",
        media_type="application/octet-stream",
        background=BackgroundTask(output_file.unlink, missing_ok=True)
    )
