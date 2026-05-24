# HLS Episode Archiver

Small Python tools for collecting episode links from an xgcartoon page and downloading one episode at a time from its HLS stream.

The downloader reads `episodes.json`, fetches the player metadata, downloads all `.ts` segments, then uses FFmpeg to remux the result into an `.mp4` file without re-encoding.

## Requirements

- Python 3.10+
- FFmpeg

This project uses only the Python standard library. No pip packages are required.

The downloader auto-detects FFmpeg in either of these places:

- `ffmpeg-*/bin/ffmpeg.exe` inside this project folder
- `ffmpeg` available on `PATH`

You can also pass FFmpeg manually:

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --ffmpeg "E:\path\to\ffmpeg.exe"
```

## Setup

Create and use a virtual environment:

```powershell
python -m venv .venv
```

Run scripts through the venv Python:

```powershell
.\.venv\Scripts\python.exe --version
```

## Build Episode List

`Main.py` scrapes the episode names and page URLs into `episodes.json`.

```powershell
.\.venv\Scripts\python.exe Main.py
```

Optional custom target:

```powershell
.\.venv\Scripts\python.exe Main.py --url "https://www.xgcartoon.com/video/..." --output episodes.json
```

The JSON format is:

```json
[
  {
    "name": "第01話 究極豆腐店漂移",
    "url": "https://www.xgcartoon.com/video/.../hXszKC8gym.html"
  }
]
```

## Download One Episode

Episode indexes are 1-based:

- `--index 1` downloads the first item in `episodes.json`
- `--index 2` downloads the second item

Recommended stable command:

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --workers 3 --retries 10
```

Default output goes to:

```text
downloads\
```

Default output format is MP4:

```text
downloads\第03話 下山專家登場_720p.mp4
```

## Useful Commands

Preview stream info without downloading:

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --dry-run
```

Use a specific quality:

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --quality 480p
```

Output raw TS instead of MP4:

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --format ts
```

Keep the intermediate `.ts` file after MP4 remuxing:

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --keep-ts
```

Download only the first few segments for testing:

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --limit-segments 3
```

## Resume Behavior

You can stop a download with `Ctrl+C` and run the same command again later.

The downloader stores partial segment files in a folder like:

```text
downloads\第03話 下山專家登場_720p.ts.parts\
```

When restarted, existing segment files are skipped and only missing segments are downloaded. Do not delete the `.ts.parts` folder if you want to resume.

After a successful MP4 is created, the temporary `.ts` and `.ts.parts` files are removed unless `--keep-ts` is used.

## Stability Notes

The site can be flaky. If downloads appear stuck, it usually means one or more segments are timing out. The downloader now:

- skips already-downloaded segments
- retries failed segments
- switches between known CDN domains
- falls back to small HTTP Range requests for difficult segments

If the CLI stays at the same percentage for a long time, press `Ctrl+C` and rerun with lower parallelism:

```powershell
.\.venv\Scripts\python.exe DownloadEpisode.py --index 3 --workers 2 --retries 12
```

## Common Options

```text
--index N          Episode number in episodes.json, starting at 1
--quality best     best, 720p, 480p, 360p, or 240p
--workers N        Parallel segment downloads, default 6
--retries N        Retry count per segment, default 5
--format mp4       mp4 or ts
--dry-run          Print stream info only
```

## Notes

Downloaded videos, temporary segments, virtual environments, Python caches, and local FFmpeg builds are ignored by Git.
