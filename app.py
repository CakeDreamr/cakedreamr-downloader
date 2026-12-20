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
    allow_origins=["https://cakedreamr.com", "https://www.cakedreamr.com"],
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

