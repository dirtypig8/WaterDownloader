import argparse
import json
import random
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


EPISODES_FILE = "episodes.json"
OUTPUT_DIR = "downloads"
DEFAULT_FFMPEG_PATH = (
    Path(__file__).resolve().parent
    / "ffmpeg-2026-05-21-git-0857141823-essentials_build"
    / "bin"
    / "ffmpeg.exe"
)
EPISODE_PAGE_HOSTS = (
    "cn.xgcartoon.com",
    "www.twxgct.com",
    "www.xgcartoon.com",
)
VIDEO_DOMAINS = (
    "xgct-video.bzcdn.net",
    "xgct-video.vzcdn.net",
)
VIDEO_RESOLUTIONS = (
    "1280x720",
    "842x480",
    "640x360",
    "352x240",
)
SEGMENT_TIMEOUT = 30
RANGE_TIMEOUT = 30
FFMPEG_TIMEOUT = 300
DEFAULT_REQUEST_DELAY = 1.25
DEFAULT_REQUEST_JITTER = 0.75
DEFAULT_WORKERS = 2
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0 Safari/537.36"
)


class RequestPacer:
    def __init__(self, delay: float, jitter: float):
        self.delay = max(0.0, delay)
        self.jitter = max(0.0, jitter)
        self._lock = threading.Lock()
        self._next_at = 0.0

    def configure(self, delay: float, jitter: float) -> None:
        with self._lock:
            self.delay = max(0.0, delay)
            self.jitter = max(0.0, jitter)
            self._next_at = 0.0

    def wait(self) -> None:
        spacing = self.delay
        if self.jitter:
            spacing += random.uniform(0.0, self.jitter)

        with self._lock:
            now = time.monotonic()
            wait_for = max(0.0, self._next_at - now)
            self._next_at = max(now, self._next_at) + spacing

        if wait_for:
            time.sleep(wait_for)


REQUEST_PACER = RequestPacer(DEFAULT_REQUEST_DELAY, DEFAULT_REQUEST_JITTER)


def configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def safe_filename(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)
    cleaned = normalize_text(cleaned).strip(" .")
    return cleaned or "episode"


def find_ffmpeg(ffmpeg_arg: str | None = None) -> Path | None:
    if ffmpeg_arg:
        path = Path(ffmpeg_arg)
        return path if path.exists() else None

    if DEFAULT_FFMPEG_PATH.exists():
        return DEFAULT_FFMPEG_PATH

    for path in sorted(Path(__file__).resolve().parent.glob("ffmpeg-*/*/ffmpeg.exe")):
        if path.exists():
            return path

    system_ffmpeg = shutil.which("ffmpeg")
    return Path(system_ffmpeg) if system_ffmpeg else None


def request_headers(referer: str | None = None) -> dict[str, str]:
    headers = {
        "User-Agent": USER_AGENT,
        "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
    }
    if referer:
        headers["Referer"] = referer
    return headers


def fetch_bytes(
    url: str,
    referer: str | None = None,
    timeout: int = 30,
    retries: int = 3,
    extra_headers: dict[str, str] | None = None,
) -> bytes:
    headers = request_headers(referer)
    if extra_headers:
        headers.update(extra_headers)
    request = Request(url, headers=headers)
    context = ssl._create_unverified_context()
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            REQUEST_PACER.wait()
            with urlopen(request, timeout=timeout, context=context) as response:
                return response.read()
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            last_error = exc
            if attempt < retries:
                time.sleep(retry_sleep_seconds(attempt, exc, cap=30))
    raise last_error


def retry_sleep_seconds(attempt: int, exc: Exception, cap: int = 30) -> float:
    retry_after = None
    if isinstance(exc, HTTPError):
        retry_after_header = exc.headers.get("Retry-After")
        if retry_after_header and retry_after_header.isdigit():
            retry_after = int(retry_after_header)

    if retry_after is not None:
        return min(max(1, retry_after), cap)

    return min(cap, (2**attempt) + random.uniform(0.5, 2.0))


def describe_error(exc: Exception | None) -> str:
    if exc is None:
        return "unknown error"
    if isinstance(exc, HTTPError):
        return f"HTTP {exc.code} {exc.reason}"
    return type(exc).__name__


def fetch_text(
    url: str,
    referer: str | None = None,
    timeout: int = 30,
    retries: int = 3,
) -> str:
    data = fetch_bytes(url, referer=referer, timeout=timeout, retries=retries)
    return data.decode("utf-8", errors="replace")


def load_episode(index: int, episodes_file: Path) -> dict[str, str]:
    episodes = json.loads(episodes_file.read_text(encoding="utf-8"))
    if not episodes:
        raise ValueError(f"No episodes found in {episodes_file}")
    if index < 1 or index > len(episodes):
        raise ValueError(f"Episode index must be between 1 and {len(episodes)}")
    return episodes[index - 1]


def extract_player_url(page_html: str, page_url: str) -> str:
    match = re.search(r"https://pframe\.xgcartoon\.com/player\.htm\?[^\"'<>\s]+", page_html)
    if not match:
        raise ValueError("Could not find player iframe URL in the episode page")
    return urljoin(page_url, match.group(0).replace("&amp;", "&"))


def episode_url_candidates(url: str) -> list[str]:
    parsed = urlparse(url)
    candidates = []

    for host in EPISODE_PAGE_HOSTS:
        candidate = parsed._replace(netloc=host).geturl()
        if candidate not in candidates:
            candidates.append(candidate)

    if url not in candidates:
        candidates.append(url)

    return candidates


def fetch_episode_page(episode_url: str) -> tuple[str, str]:
    errors = []
    for candidate in episode_url_candidates(episode_url):
        try:
            page_html = fetch_text(candidate, referer=candidate, timeout=20, retries=2)
            extract_player_url(page_html, candidate)
            return page_html, candidate
        except Exception as exc:
            errors.append(f"{candidate}: {type(exc).__name__}: {exc}")

    raise RuntimeError("Could not fetch episode page from any mirror:\n" + "\n".join(errors))


def extract_video_id(player_url: str) -> str:
    query = parse_qs(urlparse(player_url).query)
    video_id = query.get("vid", [""])[0]
    if not video_id:
        raise ValueError("Could not find vid in player URL")
    return video_id


def fetch_video_info(video_id: str) -> tuple[dict, str]:
    last_error = None
    for domain in VIDEO_DOMAINS:
        url = f"https://{domain}/{video_id}/video_info.json"
        try:
            info = json.loads(fetch_text(url, referer="https://pframe.xgcartoon.com/"))
            info["video_domain"] = domain
            return info, domain
        except Exception as exc:
            last_error = exc
    raise RuntimeError(f"Could not fetch video_info.json: {last_error}")


def parse_master_playlist(master_text: str, master_url: str) -> list[dict]:
    variants = []
    stream_info = None

    for raw_line in master_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        if line.startswith("#EXT-X-STREAM-INF:"):
            stream_info = line.split(":", 1)[1]
            continue

        if line.startswith("#"):
            continue

        if stream_info is None:
            continue

        bandwidth_match = re.search(r"BANDWIDTH=(\d+)", stream_info)
        resolution_match = re.search(r"RESOLUTION=(\d+)x(\d+)", stream_info)
        width, height = (0, 0)
        if resolution_match:
            width = int(resolution_match.group(1))
            height = int(resolution_match.group(2))

        variants.append(
            {
                "url": urljoin(master_url, line),
                "bandwidth": int(bandwidth_match.group(1)) if bandwidth_match else 0,
                "width": width,
                "height": height,
            }
        )
        stream_info = None

    if not variants:
        raise ValueError("No video variants found in master playlist")
    return variants


def choose_variant(variants: list[dict], quality: str) -> dict:
    if quality == "best":
        return max(variants, key=lambda item: (item["height"], item["bandwidth"]))

    requested_height = int(quality.rstrip("p"))
    matching = [variant for variant in variants if variant["height"] == requested_height]
    if matching:
        return max(matching, key=lambda item: item["bandwidth"])

    lower = [variant for variant in variants if variant["height"] <= requested_height]
    if lower:
        return max(lower, key=lambda item: (item["height"], item["bandwidth"]))

    return min(variants, key=lambda item: (item["height"], item["bandwidth"]))


def parse_media_playlist(media_text: str, media_url: str) -> list[str]:
    if "#EXT-X-KEY" in media_text:
        raise ValueError("Encrypted HLS streams are not supported by this simple downloader")

    segments = []
    for raw_line in media_text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        segments.append(urljoin(media_url, line))

    if not segments:
        raise ValueError("No TS segments found in media playlist")
    return segments


def segment_url_candidates(url: str) -> list[str]:
    parsed = urlparse(url)
    candidates = [url]

    for domain in VIDEO_DOMAINS:
        candidate = parsed._replace(netloc=domain).geturl()
        if candidate not in candidates:
            candidates.append(candidate)

    return candidates


def lower_quality_segment_urls(url: str) -> list[str]:
    urls = []
    for index, resolution in enumerate(VIDEO_RESOLUTIONS):
        marker = f"/{resolution}/"
        if marker not in url:
            continue

        for fallback_resolution in VIDEO_RESOLUTIONS[index + 1 :]:
            fallback_url = url.replace(marker, f"/{fallback_resolution}/", 1)
            if fallback_url not in urls:
                urls.append(fallback_url)
        break

    return urls


def discover_stream(episode_url: str, quality: str) -> tuple[dict, dict, str, list[str]]:
    page_html, working_episode_url = fetch_episode_page(episode_url)
    player_url = extract_player_url(page_html, working_episode_url)
    video_id = extract_video_id(player_url)
    video_info, video_domain = fetch_video_info(video_id)

    master_url = f"https://{video_domain}/{video_id}/playlist.m3u8"
    master_text = fetch_text(master_url, referer=player_url)
    variants = parse_master_playlist(master_text, master_url)
    variant = choose_variant(variants, quality)

    media_text = fetch_text(variant["url"], referer=player_url)
    segments = parse_media_playlist(media_text, variant["url"])
    return video_info, variant, player_url, segments


def download_segment(
    segment_url: str,
    segment_path: Path,
    referer: str,
    retries: int,
) -> int:
    if segment_path.exists() and segment_path.stat().st_size > 0:
        return segment_path.stat().st_size

    last_error = None
    for attempt in range(1, retries + 1):
        for candidate_url in segment_url_candidates(segment_url):
            try:
                data = fetch_bytes(candidate_url, referer=referer, timeout=SEGMENT_TIMEOUT, retries=1)
                segment_path.write_bytes(data)
                return len(data)
            except (HTTPError, URLError, TimeoutError, OSError) as exc:
                last_error = exc

        if attempt < retries:
            print(
                f"\nRetrying segment {segment_path.name} "
                f"(attempt {attempt + 1}/{retries}) after {describe_error(last_error)}"
            )
            time.sleep(retry_sleep_seconds(attempt, last_error, cap=20))

    try:
        print(f"\nUsing range fallback for segment {segment_path.name}")
        return download_segment_by_ranges(segment_url, segment_path, referer, retries)
    except Exception as range_error:
        fallback_error = range_error

    for fallback_url in lower_quality_segment_urls(segment_url):
        last_error = None
        print(f"\nUsing lower-quality fallback for segment {segment_path.name}: {fallback_url}")
        for attempt in range(1, retries + 1):
            for candidate_url in segment_url_candidates(fallback_url):
                try:
                    data = fetch_bytes(candidate_url, referer=referer, timeout=SEGMENT_TIMEOUT, retries=1)
                    segment_path.write_bytes(data)
                    return len(data)
                except (HTTPError, URLError, TimeoutError, OSError) as exc:
                    last_error = exc

            if attempt < retries:
                time.sleep(retry_sleep_seconds(attempt, last_error, cap=20))

        try:
            return download_segment_by_ranges(fallback_url, segment_path, referer, retries)
        except Exception as exc:
            fallback_error = exc

    raise RuntimeError(
        f"Failed to download {segment_url}: {describe_error(last_error)}; "
        f"range/lower-quality fallback failed: {fallback_error}"
    )


def probe_segment_size(segment_url: str, referer: str, retries: int) -> int:
    headers = request_headers(referer)
    headers["Range"] = "bytes=0-0"
    context = ssl._create_unverified_context()

    last_error = None
    for attempt in range(1, retries + 1):
        for candidate_url in segment_url_candidates(segment_url):
            try:
                request = Request(candidate_url, headers=headers)
                REQUEST_PACER.wait()
                with urlopen(request, timeout=RANGE_TIMEOUT, context=context) as response:
                    content_range = response.headers.get("Content-Range", "")
                    response.read()
                if "/" not in content_range:
                    raise RuntimeError(f"Missing Content-Range: {content_range}")
                return int(content_range.rsplit("/", 1)[1])
            except (HTTPError, URLError, TimeoutError, OSError, RuntimeError) as exc:
                last_error = exc

        if attempt < retries:
            time.sleep(retry_sleep_seconds(attempt, last_error, cap=20))

    raise RuntimeError(f"Could not probe segment size: {last_error}")


def download_segment_by_ranges(
    segment_url: str,
    segment_path: Path,
    referer: str,
    retries: int,
) -> int:
    total_size = probe_segment_size(segment_url, referer, retries)
    chunk_size = 256 * 1024
    temp_path = segment_path.with_suffix(segment_path.suffix + ".part")
    if temp_path.exists():
        temp_path.unlink()

    with temp_path.open("wb") as output_file:
        start = 0
        while start < total_size:
            end = min(start + chunk_size - 1, total_size - 1)
            expected_size = end - start + 1
            last_error = None

            for attempt in range(1, retries + 1):
                for candidate_url in segment_url_candidates(segment_url):
                    try:
                        data = fetch_bytes(
                            candidate_url,
                            referer=referer,
                            timeout=RANGE_TIMEOUT,
                            retries=1,
                            extra_headers={"Range": f"bytes={start}-{end}"},
                        )
                        if len(data) != expected_size:
                            raise RuntimeError(f"Expected {expected_size} bytes, got {len(data)}")
                        output_file.write(data)
                        break
                    except (HTTPError, URLError, TimeoutError, OSError, RuntimeError) as exc:
                        last_error = exc
                else:
                    if attempt < retries:
                        time.sleep(retry_sleep_seconds(attempt, last_error, cap=20))
                    continue

                break
            else:
                raise RuntimeError(f"Failed range {start}-{end}: {last_error}")

            start = end + 1

    temp_path.replace(segment_path)
    return total_size


def count_existing_segments(temp_dir: Path, total: int) -> int:
    existing = 0
    for index in range(1, total + 1):
        segment_path = temp_dir / f"{index:06d}.ts"
        if segment_path.exists() and segment_path.stat().st_size > 0:
            existing += 1
    return existing


def download_segments(
    segments: list[str],
    output_path: Path,
    referer: str,
    workers: int,
    retries: int,
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    temp_dir = output_path.with_name(output_path.name + ".parts")
    temp_dir.mkdir(parents=True, exist_ok=True)

    total = len(segments)
    already_done = count_existing_segments(temp_dir, total)
    if already_done:
        print(f"Resuming with {already_done}/{total} existing segments")

    futures = {}
    with ThreadPoolExecutor(max_workers=workers) as executor:
        for index, segment_url in enumerate(segments, start=1):
            segment_path = temp_dir / f"{index:06d}.ts"
            if segment_path.exists() and segment_path.stat().st_size > 0:
                continue
            future = executor.submit(download_segment, segment_url, segment_path, referer, retries)
            futures[future] = index

        done = already_done
        if not futures:
            print(f"Downloaded {done}/{total} segments (100.0%)")

        for future in as_completed(futures):
            future.result()
            segment_index = futures[future]
            segment_path = temp_dir / f"{segment_index:06d}.ts"
            if segment_path.exists() and segment_path.stat().st_size > 0:
                done += 1
            percent = done / total * 100
            print(f"\rDownloaded {done}/{total} segments ({percent:5.1f}%)", end="")
            sys.stdout.flush()

    print()
    temp_path = output_path.with_suffix(output_path.suffix + ".part")
    if temp_path.exists():
        temp_path.unlink()

    with temp_path.open("wb") as output_file:
        for index in range(1, total + 1):
            segment_path = temp_dir / f"{index:06d}.ts"
            output_file.write(segment_path.read_bytes())

    if output_path.exists():
        output_path.unlink()
    temp_path.rename(output_path)
    shutil.rmtree(temp_dir)


def remux_ts_to_mp4(ts_path: Path, mp4_path: Path, ffmpeg_path: Path) -> None:
    temp_path = mp4_path.with_name(f"{mp4_path.stem}.part{mp4_path.suffix}")
    if temp_path.exists():
        temp_path.unlink()

    command = [
        str(ffmpeg_path),
        "-y",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-i",
        str(ts_path),
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(temp_path),
    ]
    try:
        result = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=FFMPEG_TIMEOUT,
        )
    except subprocess.TimeoutExpired as exc:
        if temp_path.exists():
            temp_path.unlink()
        output = exc.stderr or exc.stdout or ""
        if isinstance(output, bytes):
            output = output.decode("utf-8", errors="replace")
        detail = output.strip()
        message = f"ffmpeg timed out after {FFMPEG_TIMEOUT} seconds during remux"
        if detail:
            message = f"{message}: {detail}"
        raise RuntimeError(message) from exc
    if result.returncode != 0:
        message = (result.stderr or "").strip() or (result.stdout or "").strip() or "ffmpeg failed"
        raise RuntimeError(message)

    if mp4_path.exists():
        mp4_path.unlink()
    temp_path.rename(mp4_path)


def main():
    configure_stdio()
    parser = argparse.ArgumentParser(description="Download one episode from episodes.json.")
    parser.add_argument("--episodes", default=EPISODES_FILE, help="Path to episodes.json.")
    parser.add_argument("--index", type=int, default=1, help="1-based episode index. Default: 1.")
    parser.add_argument(
        "--quality",
        default="best",
        help="Video quality, e.g. best, 720p, 480p, 360p, 240p. Default: best.",
    )
    parser.add_argument("--output-dir", default=OUTPUT_DIR, help="Output directory.")
    parser.add_argument(
        "--format",
        choices=("mp4", "ts"),
        default="mp4",
        help="Output container. Default: mp4.",
    )
    parser.add_argument("--ffmpeg", default=None, help="Path to ffmpeg.exe. Auto-detected by default.")
    parser.add_argument(
        "--keep-ts",
        action="store_true",
        help="Keep the intermediate .ts file when outputting MP4.",
    )
    parser.add_argument(
        "--limit-segments",
        type=int,
        default=0,
        help="Download only the first N segments for a quick test. 0 means full episode.",
    )
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS, help="Parallel segment downloads.")
    parser.add_argument("--retries", type=int, default=5, help="Retries per segment.")
    parser.add_argument(
        "--request-delay",
        type=float,
        default=DEFAULT_REQUEST_DELAY,
        help="Minimum delay between request starts, shared by all workers. Default: 1.25.",
    )
    parser.add_argument(
        "--request-jitter",
        type=float,
        default=DEFAULT_REQUEST_JITTER,
        help="Random extra delay added to each request. Default: 0.75.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Only print detected stream info without downloading.",
    )
    args = parser.parse_args()
    REQUEST_PACER.configure(args.request_delay, args.request_jitter)

    episode = load_episode(args.index, Path(args.episodes))
    video_info, variant, player_url, segments = discover_stream(episode["url"], args.quality)

    if args.limit_segments > 0:
        segments = segments[: args.limit_segments]

    output_name = safe_filename(episode["name"])
    if args.limit_segments > 0:
        output_name += f"_sample_{args.limit_segments}_segments"
    output_dir = Path(args.output_dir)
    ts_path = output_dir / f"{output_name}_{variant['height']}p.ts"
    output_path = output_dir / f"{output_name}_{variant['height']}p.{args.format}"

    ffmpeg_path = None
    if args.format == "mp4":
        ffmpeg_path = find_ffmpeg(args.ffmpeg)
        if not ffmpeg_path:
            raise FileNotFoundError("ffmpeg.exe not found. Use --ffmpeg to provide its path.")

    print(f"Episode: {episode['name']}")
    print(f"Source title: {video_info.get('title', '')}")
    print(f"Quality: {variant['width']}x{variant['height']}")
    print(f"Segments: {len(segments)}")
    if ffmpeg_path:
        print(f"FFmpeg: {ffmpeg_path}")
    print(
        "Request pacing: "
        f"{max(0.0, args.request_delay):.2f}s + 0-{max(0.0, args.request_jitter):.2f}s jitter, "
        f"{max(1, args.workers)} workers"
    )
    print(f"Output: {output_path}")

    if args.dry_run:
        return

    download_segments(
        segments,
        ts_path,
        referer=player_url,
        workers=max(1, args.workers),
        retries=max(1, args.retries),
    )

    if args.format == "mp4":
        print("Remuxing TS to MP4...")
        remux_ts_to_mp4(ts_path, output_path, ffmpeg_path)
        if not args.keep_ts:
            ts_path.unlink()
    else:
        output_path = ts_path

    print(f"Saved: {output_path}")


if __name__ == "__main__":
    main()
