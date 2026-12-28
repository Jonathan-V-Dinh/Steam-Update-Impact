"""Download every Steam announcement for the selected games and flag which ones are updates."""
import gzip
import html
import json
import re
import sys
import time
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
GAMES = ROOT / "data" / "processed" / "eligible_games.csv"
CACHE = ROOT / "data" / "raw" / "patch_notes"
OUT = ROOT / "data" / "processed"

NEWS_URL = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
NEWS_DELAY = 0.3
MAX_POSTS = 5000  # largest count the API accepts; a game hitting it would be cut off

# The patchnotes tag alone misses many updates ("MORDHAU Patch #26" is untagged) and
# catches some non-updates (a reseller notice is tagged), so three signals are combined.
UPDATE_TITLE = re.compile(
    r"patch|hot\s?fix|bug\s?fix|changelog|change\s?log|release notes|"
    r"\bupdate\b|\bupdated\b|\bbuild\b|\bv\s?\d|\bver\.?\s?\d|\bversion\s?\d|"
    r"\b\d+\.\d+|"  # version numbers like 0.15.32 or 1.1
    r"out now|now live|live now|is live|is now live",  # "New Hero Out Now!" was being missed
    flags=re.I,
)
NOT_UPDATE_TITLE = re.compile(
    r"\bsale\b|% off|discount|livestream|\bstream\b|twitch|giveaway|maintenance|"
    r"dev(eloper)? diary|devlog|roadmap|survey|wallpaper|soundtrack|coming soon|upcoming|"
    r"\bban\b|banned|ban list|sanction|suspension|\bvideo\b",
    flags=re.I,
)
# Dates in titles ("User Sanction: 02.21.2024", "2024.05.02 (KST)") look like version numbers,
# so they are removed before the title is checked for versions.
DATE_IN_TITLE = re.compile(
    r"(?<![\d.])(?:\d{1,2}[./]\d{1,2}[./](?:19|20)\d\d|(?:19|20)\d\d[./]\d{1,2}[./]\d{1,2})(?![\d.])")
CHANGE_LINE = re.compile(
    r"^\s*(?:[-•*]\s*)?(fixed|fix|added|add|changed|change|improved|removed|adjusted|"
    r"reduced|increased|updated|tweaked|rebalanced|nerfed|buffed)\b",
    flags=re.I | re.M,
)
MIN_CHANGE_LINES = 3  # a post listing 3+ fixes or changes reads like patch notes

# Hand check of 100 posts (milestone 6): all 3 false updates were posts about changes that
# weren't out yet ("More story in the next patch", "Weekly Dev Update", "A Final Update
# Before Release"). These titles cancel the update flag unless the post lists real changes.
PREANNOUNCE_TITLE = re.compile(
    r"next (patch|update)|before (the )?release|\bcoming\b|upcoming|incoming|arriving|"
    r"sneak peek|preview|release date|ahead of|dev update|weekly update|working on|"
    r"teaser|trailer|roadmap|dev(eloper)? (diary|log|blog)|devlog|postponed|delayed",
    flags=re.I,
)

# Developers often discount the game on the day of a big update, which would blur the
# update's own effect. Flag posts that talk about a price drop so those updates can be
# separated out later.
# A bare "sale" also matched in-game shop text ("Fixed missing sale price"), so only
# Steam-style sale wording counts.
DISCOUNT = re.compile(
    r"\d+\s?% off|\b(?:summer|winter|autumn|spring|halloween|lunar|weekend|midweek|weeklong|daily|"
    r"publisher|franchise|seasonal|steam|holiday|anniversary|launch|flash|mega|big) sale\b|"
    r"\bon sale\b|sale (?:ends|starts|is live|now)|discount(?:ed)? (?:on|of|for|price)|"
    r"free weekend|free to play weekend|play for free|lowest price|price drop",
    flags=re.I,
)
# Words that point to a big update rather than a hotfix. A first pass only: update
# types are classified properly in a later step.
MAJOR_WORDS = re.compile(
    r"major update|content update|big update|free update|expansion|\bdlc\b|new season|"
    r"season \d|chapter \d|new (map|maps|character|characters|mode|modes|area|biome|boss|weapons?)|"
    r"(?<![\d.])1\.0(?![\d.])|full release|out of early access|leaves? early access",
    flags=re.I,
)
VERSION = re.compile(r"\bv(?:er(?:sion)?)?\.?\s?(\d+(?:\.\d+)+)|\b(\d+\.\d+(?:\.\d+)*)\b", flags=re.I)

session = requests.Session()
session.headers["User-Agent"] = "steam-update-impact research project"


def get_news(appid, retries=5):
    """Every announcement for one game, using the cached copy when one exists."""
    cache_file = CACHE / f"{appid}.json.gz"
    if cache_file.exists():
        return json.loads(gzip.decompress(cache_file.read_bytes()))
    params = {"appid": appid, "count": MAX_POSTS, "maxlength": 0,
              "feeds": "steam_community_announcements"}
    for attempt in range(retries):
        try:
            r = session.get(NEWS_URL, params=params, timeout=60)
            if r.status_code == 429 or r.status_code >= 500:
                print(f"    {r.status_code} from server, waiting {30 * (attempt + 1)}s")
                time.sleep(30 * (attempt + 1))
                continue
            r.raise_for_status()
            items = r.json().get("appnews", {}).get("newsitems", [])
            break
        except (requests.RequestException, ValueError) as e:
            print(f"    request failed ({e}), waiting {10 * (attempt + 1)}s")
            time.sleep(10 * (attempt + 1))
    else:
        raise RuntimeError(f"Gave up on app {appid}")
    keep = ["gid", "date", "title", "author", "url", "tags", "contents"]
    items = [{k: it.get(k) for k in keep} for it in items]
    CACHE.mkdir(parents=True, exist_ok=True)
    cache_file.write_bytes(gzip.compress(json.dumps(items).encode("utf-8")))
    time.sleep(NEWS_DELAY)
    return items


def clean_text(raw):
    """Turn Steam's BBCode/HTML post body into plain text, keeping list items on their own lines."""
    text = raw or ""
    text = re.sub(r"\[img\].*?\[/img\]|\[previewyoutube.*?\[/previewyoutube\]", " ", text, flags=re.I | re.S)
    text = re.sub(r"\[\*\]|<li[^>]*>", "\n- ", text, flags=re.I)
    text = re.sub(r"<br\s*/?>|</p>|\[/?(h\d|p|list|olist)\]", "\n", text, flags=re.I)
    text = re.sub(r"\[/?[a-z0-9]+(=[^\]]*)?\]|<[^>]+>", "", text, flags=re.I)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def describe_post(appid, it):
    title = (it.get("title") or "").strip()
    text = clean_text(it.get("contents"))
    tags = it.get("tags") or []
    tagged = "patchnotes" in tags
    title_no_dates = DATE_IN_TITLE.sub(" ", title)
    title_update = bool(UPDATE_TITLE.search(title_no_dates)) and not NOT_UPDATE_TITLE.search(title)
    n_change_lines = len(CHANGE_LINE.findall(text))
    preannounce = bool(PREANNOUNCE_TITLE.search(title)) and n_change_lines < MIN_CHANGE_LINES
    version = VERSION.search(title_no_dates)
    return {
        "appid": appid,
        "gid": it["gid"],
        "date": pd.to_datetime(it["date"], unit="s"),
        "title": title,
        "author": it.get("author"),
        "url": it.get("url"),
        "tags": "|".join(tags),
        "tagged_patchnotes": tagged,
        "title_says_update": title_update,
        "n_change_lines": n_change_lines,
        "preannounce_title": preannounce,
        "is_update": (tagged or title_update or n_change_lines >= MIN_CHANGE_LINES) and not preannounce,
        "n_words": len(text.split()),
        "version": (version.group(1) or version.group(2)) if version else None,
        "mentions_major": bool(MAJOR_WORDS.search(title + " " + text[:1000])),
        "mentions_discount": bool(DISCOUNT.search(title + " " + text)),
        "text": text,
    }


def main():
    games = pd.read_csv(GAMES)
    out = OUT
    if len(sys.argv) > 1:  # e.g. "python collect_patch_notes.py 5" to test on 5 games
        games = games.head(int(sys.argv[1]))
        out = OUT / "test"  # so a test run never replaces the full results
    print(f"Collecting announcements for {len(games):,} games")

    rows, capped = [], []
    for i, appid in enumerate(games["appid"], 1):
        items = get_news(appid)
        if len(items) >= MAX_POSTS:
            capped.append(appid)
        rows.extend(describe_post(appid, it) for it in items)
        if i % 100 == 0:
            print(f"  {i:,}/{len(games):,} games, {len(rows):,} posts")

    posts = pd.DataFrame(rows).drop_duplicates("gid")
    # Some games have every post twice under two different ids (same second, same title), so
    # those copies go too. Otherwise an update counts as its own nearby sale post. Usually one copy
    # is Steam's migrated one carrying the patch notes tag and the other has no tags, so the copy
    # with the most information is the one kept
    before = len(posts)
    posts = (posts.sort_values(["tagged_patchnotes", "is_update", "n_words", "gid"], ascending=[False, False, False, True])
             .drop_duplicates(["appid", "date", "title"]).sort_values(["appid", "date"]))
    print(f"Dropped {before - len(posts):,} repeated posts (same game, time and title, different id)")
    out.mkdir(parents=True, exist_ok=True)
    # Full text goes in its own compressed file so the main table stays easy to open
    posts.drop(columns="text").to_csv(out / "announcements.csv", index=False)
    posts[["appid", "gid", "text"]].to_csv(out / "announcement_text.csv.gz", index=False)

    n = len(posts)
    tag, title, body = posts["tagged_patchnotes"], posts["title_says_update"], posts["n_change_lines"] >= MIN_CHANGE_LINES
    print(f"\n{n:,} announcements from {posts['appid'].nunique():,} games")
    print(f"  tagged patchnotes:      {tag.sum():,} ({tag.mean():.0%})")
    print(f"  title says update:      {title.sum():,} ({title.mean():.0%})")
    print(f"  {MIN_CHANGE_LINES}+ change lines:        {body.sum():,} ({body.mean():.0%})")
    print(f"  flagged as update:      {posts['is_update'].sum():,} ({posts['is_update'].mean():.0%})")
    print(f"  update but not tagged:  {(posts['is_update'] & ~tag).sum():,}")
    updates = posts[posts["is_update"]]
    print(f"Of the updates: {updates['mentions_major'].mean():.0%} use big-update words, "
          f"{updates['mentions_discount'].mean():.0%} mention a sale or discount")
    per_game = posts.groupby("appid")["is_update"].sum()
    print(f"Updates per game: median {per_game.median():.0f}, max {per_game.max():,}")
    if capped:
        print(f"Warning: {len(capped)} games hit the {MAX_POSTS:,} post limit: {capped}")
    print(f"Saved to {out / 'announcements.csv'} and {out / 'announcement_text.csv.gz'}")


if __name__ == "__main__":
    main()
