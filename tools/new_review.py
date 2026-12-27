#!/usr/bin/env python3
"""
Create a new album review or song spotlight for the blog.

Looks up the release on the iTunes Search API (cover art, genre) and
MusicBrainz (original release year, genre tags), downloads the cover into
assets/img/albums/, and writes a post with the front matter filled in.

No API keys and no extra packages needed: standard library only.
The browser form (tools/review_form.py) uses the same code.

Usage (run from the blog folder):
  python3 tools/new_review.py "Chelsea Wolfe" "The Dark"
  python3 tools/new_review.py "Youth Code" "No Consequence" --song --youtube oqRh-tRkKu0
  python3 tools/new_review.py "Garbage" "Garbage" --rating 5 --rank 1 --draft --open

Options:
  --song            Song spotlight instead of an album review
  --youtube ID      YouTube video ID or URL
  --rating N        Star rating, e.g. 4 or 4.5
  --rank N          Position on the Top 10 page
  --tags a,b,c      Use these tags instead of the looked-up genres
  --draft           Save to _drafts/ (shows with `jekyll serve --drafts`, not published)
  --first           Take the first search match without asking
  --no-image        Skip downloading cover art
  --open            Open the new post when done
"""

import argparse
import json
import re
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

# MusicBrainz asks for a way to contact you: your site URL or an email.
# Fill this in; requests without one are more likely to be turned away.
CONTACT = "https://jessrepanshek.github.io"

USER_AGENT = f"MusicBlogNewReview/1.2 ( {CONTACT or 'personal Jekyll blog script'} )"
IMG_DIR = Path("assets/img/albums")

# Genres too vague to be useful as tags
SKIP_TAGS = {"music", "seen live", "albums i own", "favorites", "favourite"}


# ---------------------------------------------------------------- helpers

def get_json(url, tries=4):
    """Fetch JSON, waiting and retrying when the service says it's busy."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.load(resp)
        except urllib.error.HTTPError as e:
            if e.code in (429, 503) and attempt < tries:
                wait = 2 * attempt
                print(f"  (busy, retrying in {wait}s ...)")
                time.sleep(wait)
                continue
            raise


def download(url):
    """Return (bytes, file extension) for an image URL."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = resp.read()
        ctype = resp.headers.get("Content-Type", "")
    ext = {"image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}.get(
        ctype.split(";")[0].strip(), "")
    if not ext:
        m = re.search(r"\.(png|webp|gif|jpe?g)(\?|$)", url, re.I)
        ext = "." + m.group(1).lower().replace("jpeg", "jpg") if m else ".jpg"
    return data, ext


def ascii_fold(text):
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()


def image_name_part(text):
    """'Chelsea Wolfe' -> 'Chelsea_Wolfe' (matches the existing image names)."""
    text = ascii_fold(text).replace("&", "and")
    text = re.sub(r"[^\w\s-]", "", text)
    return re.sub(r"\s+", "_", text.strip())


def slugify(text):
    """'Chelsea Wolfe - The Dark' -> 'chelsea-wolfe-the-dark'."""
    text = ascii_fold(text).lower().replace("&", "and")
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")


def clean_title(name):
    """Drop store suffixes like ' (Deluxe Edition)' or ' - Single'."""
    name = re.sub(r"\s*[\(\[][^)\]]*(edition|remaster|deluxe|version|expanded|anniversary)[^)\]]*[\)\]]",
                  "", name, flags=re.I)
    name = re.sub(r"\s*-\s*(single|ep)$", "", name, flags=re.I)
    return name.strip()


def youtube_id(value):
    """Accept a bare ID or any common YouTube URL."""
    if not value:
        return ""
    value = value.strip()
    m = re.search(r"(?:v=|youtu\.be/|embed/|shorts/)([\w-]{11})", value)
    return m.group(1) if m else value


def yaml_str(value):
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"') + '"'


def existing_tags():
    """All tags already used in _posts and _drafts, most used first."""
    counts = {}
    for folder in ("_posts", "_drafts"):
        for f in Path(folder).glob("*.md"):
            text = f.read_text(errors="ignore")
            m = re.search(r"^tags:\s*\[(.*?)\]", text, re.M)
            if m:
                for t in m.group(1).split(","):
                    t = t.strip().strip("'\"").lower()
                    if t:
                        counts[t] = counts.get(t, 0) + 1
    return sorted(counts, key=lambda t: (-counts[t], t))


# ---------------------------------------------------------------- lookups

def search_itunes(artist, title, song):
    params = {
        "term": f"{artist} {title}",
        "media": "music",
        "entity": "song" if song else "album",
        "limit": 8,
    }
    url = "https://itunes.apple.com/search?" + urllib.parse.urlencode(params)
    try:
        return get_json(url).get("results", [])
    except Exception as e:
        print(f"  (iTunes lookup failed: {e})")
        return []


def simplify_itunes(r, song):
    """Pull out the fields the blog uses from one iTunes result."""
    art = r.get("artworkUrl100", "")
    return {
        "artist": r.get("artistName", ""),
        "album": clean_title(r.get("collectionName", "")),
        "song": r.get("trackName", "") if song else "",
        "year": (r.get("releaseDate") or "")[:4],
        "genre": r.get("primaryGenreName", ""),
        "art": art.replace("100x100bb", "600x600bb") if art else "",
        "thumb": art,
    }


def search_musicbrainz(artist, title, song):
    """Return (original_year, tags, release_group_id) or (None, [], None)."""
    if song:
        query = f'recording:"{title}" AND artist:"{artist}"'
        url = "https://musicbrainz.org/ws/2/recording/?" + urllib.parse.urlencode(
            {"query": query, "fmt": "json", "limit": 1})
        key = "recordings"
    else:
        query = f'releasegroup:"{title}" AND artist:"{artist}"'
        url = "https://musicbrainz.org/ws/2/release-group/?" + urllib.parse.urlencode(
            {"query": query, "fmt": "json", "limit": 1})
        key = "release-groups"
    try:
        items = get_json(url).get(key, [])
    except Exception as e:
        print(f"  (MusicBrainz lookup failed: {e})")
        return None, [], None
    if not items or items[0].get("score", 0) < 80:
        return None, [], None
    item = items[0]
    year = (item.get("first-release-date") or "")[:4] or None
    tags = sorted(item.get("tags", []), key=lambda t: -t.get("count", 0))
    tags = [t["name"].lower() for t in tags if t["name"].lower() not in SKIP_TAGS]
    return year, tags[:4], item.get("id") if not song else None


# ---------------------------------------------------------------- writing

def save_cover(art_url, artist, album):
    """Download the cover unless it's already there. Returns the site path or ''."""
    if not art_url:
        return ""
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    base = f"{image_name_part(artist)}-{image_name_part(album)}"
    for existing in IMG_DIR.glob(base + ".*"):
        print(f"  Cover already exists: {existing}")
        return "/" + existing.as_posix()
    try:
        data, ext = download(art_url)
    except Exception as e:
        print(f"  (Couldn't download cover: {e})")
        return ""
    img_file = IMG_DIR / (base + ext)
    img_file.write_bytes(data)
    print(f"  Saved cover: {img_file}")
    return "/" + img_file.as_posix()


def default_body(song):
    if song:
        return "## Thoughts\n\n\n"
    return "## First impressions\n\n\n\n## Favorite tracks\n\n- \n"


def write_post(artist, title, album="", song=False, released="", tags=(),
               rating=None, rank=None, youtube="", image="", description="",
               body=None, draft=False, date=None, embed_video=False):
    """Write the Markdown file. Returns its Path. Raises FileExistsError."""
    date = date or datetime.now().astimezone()
    post_title = f"{artist} - {title}"
    slug = slugify(post_title)
    if draft:
        folder, filename = Path("_drafts"), f"{slug}.md"
    else:
        folder, filename = Path("_posts"), f"{date:%Y-%m-%d}-{slug}.md"
    folder.mkdir(exist_ok=True)
    post_file = folder / filename
    if post_file.exists():
        raise FileExistsError(f"{post_file} already exists — not overwriting it.")

    youtube = youtube_id(youtube)
    fm = [
        "---",
        f"title: {yaml_str(post_title)}",
        f"date: {date:%Y-%m-%d %H:%M:%S %z}",
        "",
        f"categories: [{'Song Spotlight' if song else 'Album Review'}]",
        f"tags: [{', '.join(tags)}]",
        "",
    ]
    if image:
        fm.append(f"image: {image}")
    if youtube:
        fm.append(f"youtube: {youtube}")
    fm += ["", f"artist: {yaml_str(artist)}", f"album: {yaml_str(album)}"]
    if song:
        fm.append(f"song: {yaml_str(title)}")
    fm.append(f"released: {released or ''}")
    fm += ["", f"rating: {rating:g}" if rating else "rating:"]
    if rank:
        fm.append(f"rank: {rank}")
    desc = description.strip().replace("\n", " ")
    fm += ["", f"description: {yaml_str(desc) if desc else ''}", "toc: false", "---", "", ""]

    text = "\n".join(fm) + (body if body is not None else default_body(song))
    if youtube and embed_video:
        text = text.rstrip() + (
            f'\n\n<iframe width="560" height="315" src="https://www.youtube.com/embed/{youtube}" '
            'title="YouTube video player" frameborder="0" allow="accelerometer; autoplay; '
            'clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" '
            'referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe>\n')
    post_file.write_text(text)
    return post_file


# ---------------------------------------------------------------- command line

def choose(results, song, take_first):
    if not results:
        return None
    if take_first or len(results) == 1:
        return results[0]
    print("\nMatches:")
    for i, r in enumerate(results, 1):
        name = r.get("trackName") if song else r.get("collectionName")
        year = (r.get("releaseDate") or "")[:4]
        extra = f" — from {r.get('collectionName')}" if song else ""
        print(f"  {i}. {r.get('artistName')} - {name}{extra} ({year})")
    print("  0. None of these (fill in by hand)")
    while True:
        pick = input("Pick one [1]: ").strip() or "1"
        if pick.isdigit() and 0 <= int(pick) <= len(results):
            return results[int(pick) - 1] if int(pick) else None


def main():
    p = argparse.ArgumentParser(description="Create a new review post.")
    p.add_argument("artist")
    p.add_argument("title", help="Album title (or song title with --song)")
    p.add_argument("--song", action="store_true")
    p.add_argument("--youtube")
    p.add_argument("--rating", type=float)
    p.add_argument("--rank", type=int)
    p.add_argument("--tags")
    p.add_argument("--draft", action="store_true")
    p.add_argument("--first", action="store_true")
    p.add_argument("--no-image", action="store_true")
    p.add_argument("--open", action="store_true")
    args = p.parse_args()

    if not Path("_config.yml").exists():
        sys.exit("Run this from the blog folder (the one with _config.yml).")

    print(f"Looking up {args.artist} - {args.title} ...")
    raw = choose(search_itunes(args.artist, args.title, args.song), args.song, args.first)
    info = simplify_itunes(raw, args.song) if raw else {}

    artist = info.get("artist") or args.artist
    album = info.get("album") or ("" if args.song else args.title)
    title = (info.get("song") or args.title) if args.song else album
    year = info.get("year") or None
    art_url = info.get("art") or None

    time.sleep(1)  # be polite to MusicBrainz's one-request-per-second limit
    mb_year, mb_tags, rg_id = search_musicbrainz(artist, title, args.song)
    if mb_year:
        year = mb_year  # MusicBrainz has the original year, not the reissue
    if not art_url and rg_id:
        art_url = f"https://coverartarchive.org/release-group/{rg_id}/front-500"

    if args.tags:
        tags = [t.strip().lower() for t in args.tags.split(",") if t.strip()]
    else:
        genre = info.get("genre")
        tags = mb_tags or ([genre.lower()] if genre else [])

    image = "" if args.no_image else save_cover(art_url, artist, album or title)

    try:
        post_file = write_post(artist, title, album=album, song=args.song, released=year,
                               tags=tags, rating=args.rating, rank=args.rank,
                               youtube=args.youtube or "", image=image, draft=args.draft)
    except FileExistsError as e:
        sys.exit(str(e))

    print(f"\nCreated {post_file}")
    print(f"  {artist} | {album or '-'} | {year or 'year unknown'} | tags: {', '.join(tags) or 'none'}")
    if not image and not args.no_image:
        print("  No cover found — add one to assets/img/albums/ and set `image:` by hand.")

    if args.open:
        subprocess.run(["open", str(post_file)])


if __name__ == "__main__":
    main()
