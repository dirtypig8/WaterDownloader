import argparse
import json
import subprocess
import sys
from pathlib import Path

from DownloadEpisode import EPISODES_FILE, OUTPUT_DIR, safe_filename


def has_finished_output(output_dir: Path, episode_name: str, output_format: str) -> bool:
    name_prefix = safe_filename(episode_name)
    for output_path in output_dir.glob(f"{name_prefix}_*.{output_format}"):
        if output_path.is_file() and output_path.stat().st_size > 0:
            return True
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Download missing episodes from episodes.json one by one.")
    parser.add_argument("--episodes", default=EPISODES_FILE, help="Path to episodes.json.")
    parser.add_argument("--output-dir", default=OUTPUT_DIR, help="Output directory.")
    parser.add_argument("--start", type=int, default=1, help="First episode index to check. Default: 1.")
    parser.add_argument("--end", type=int, default=0, help="Last episode index to check. 0 means all.")
    parser.add_argument("--quality", default="best", help="Video quality passed to DownloadEpisode.py.")
    parser.add_argument("--format", choices=("mp4", "ts"), default="mp4", help="Expected output format.")
    parser.add_argument("--workers", type=int, default=2, help="Parallel segment downloads.")
    parser.add_argument("--retries", type=int, default=10, help="Retries per segment.")
    parser.add_argument("--request-delay", type=float, default=1.5, help="Minimum delay between request starts.")
    parser.add_argument("--request-jitter", type=float, default=1.0, help="Random extra delay added to each request.")
    parser.add_argument("--ffmpeg", default=None, help="Path to ffmpeg.exe.")
    parser.add_argument("--keep-ts", action="store_true", help="Keep intermediate .ts files.")
    parser.add_argument("--force", action="store_true", help="Download even when an output file already exists.")
    args = parser.parse_args()

    episodes_path = Path(args.episodes)
    output_dir = Path(args.output_dir)
    episodes = json.loads(episodes_path.read_text(encoding="utf-8"))
    if not episodes:
        raise ValueError(f"No episodes found in {episodes_path}")

    start = max(1, args.start)
    end = len(episodes) if args.end <= 0 else min(args.end, len(episodes))
    if start > end:
        raise ValueError(f"Start index must be <= end index ({end})")

    script_path = Path(__file__).resolve().with_name("DownloadEpisode.py")
    for index in range(start, end + 1):
        episode = episodes[index - 1]
        episode_name = episode.get("name", f"episode_{index}")

        if not args.force and has_finished_output(output_dir, episode_name, args.format):
            print(f"[{index}/{len(episodes)}] Skip existing: {episode_name}")
            continue

        print(f"[{index}/{len(episodes)}] Downloading: {episode_name}")
        command = [
            sys.executable,
            str(script_path),
            "--episodes",
            str(episodes_path),
            "--index",
            str(index),
            "--quality",
            args.quality,
            "--output-dir",
            str(output_dir),
            "--format",
            args.format,
            "--workers",
            str(max(1, args.workers)),
            "--retries",
            str(max(1, args.retries)),
            "--request-delay",
            str(max(0.0, args.request_delay)),
            "--request-jitter",
            str(max(0.0, args.request_jitter)),
        ]
        if args.ffmpeg:
            command.extend(["--ffmpeg", args.ffmpeg])
        if args.keep_ts:
            command.append("--keep-ts")

        result = subprocess.run(command)
        if result.returncode != 0:
            raise SystemExit(result.returncode)


if __name__ == "__main__":
    main()
