import argparse
import json
import re
import ssl
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urljoin, urlparse
from urllib.request import Request, urlopen


TARGET_URL = "https://www.xgcartoon.com/video/touwenzidinitial_ddi1-6jiovaguoyu-zhongyexiuyi/hXszKC8gym.html"
OUTPUT_FILE = "episodes.json"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0 Safari/537.36"
)


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def fetch_text(url: str) -> str:
    request = Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
        },
    )
    # The target site currently fails local CA verification in this environment.
    context = ssl._create_unverified_context()
    with urlopen(request, timeout=30, context=context) as response:
        charset = response.headers.get_content_charset() or "utf-8"
        return response.read().decode(charset, errors="replace")


def resolve_episode_url(base_url: str, href: str) -> str:
    absolute = urljoin(base_url, href)
    parsed = urlparse(absolute)

    if parsed.path != "/user/page_direct":
        return absolute

    query = parse_qs(parsed.query)
    cartoon_id = query.get("cartoon_id", [""])[0]
    chapter_id = query.get("chapter_id", [""])[0]
    if not cartoon_id or not chapter_id:
        return absolute

    return f"{parsed.scheme}://{parsed.netloc}/video/{cartoon_id}/{chapter_id}.html"


class EpisodeParser(HTMLParser):
    def __init__(self, base_url: str):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.episodes = []
        self._current = None
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)

        if tag == "a":
            class_names = attrs_dict.get("class", "").split()
            if "goto-chapter" in class_names:
                self._current = {
                    "href": attrs_dict.get("href", ""),
                    "title_parts": [],
                }

        if self._current and tag == "span":
            class_names = attrs_dict.get("class", "").split()
            if "title" in class_names:
                self._in_title = True

    def handle_data(self, data):
        if self._current and self._in_title:
            self._current["title_parts"].append(data)

    def handle_endtag(self, tag):
        if tag == "span" and self._in_title:
            self._in_title = False
            return

        if tag == "a" and self._current:
            title = normalize_text("".join(self._current["title_parts"]))
            href = self._current["href"]
            if title and href:
                self.episodes.append(
                    {
                        "name": title,
                        "url": resolve_episode_url(self.base_url, href),
                    }
                )
            self._current = None


def scrape_episodes(url: str):
    html = fetch_text(url)
    parser = EpisodeParser(url)
    parser.feed(html)

    seen = set()
    episodes = []
    for episode in parser.episodes:
        key = (episode["name"], episode["url"])
        if key not in seen:
            seen.add(key)
            episodes.append(episode)

    return episodes


def main():
    arg_parser = argparse.ArgumentParser(description="Scrape episode names and URLs from xgcartoon.")
    arg_parser.add_argument("--url", default=TARGET_URL, help="Target video page URL.")
    arg_parser.add_argument("--output", default=OUTPUT_FILE, help="Output JSON file path.")
    args = arg_parser.parse_args()

    episodes = scrape_episodes(args.url)
    output_path = Path(args.output)
    output_path.write_text(
        json.dumps(episodes, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"Saved {len(episodes)} episodes to {output_path}")


if __name__ == "__main__":
    main()
