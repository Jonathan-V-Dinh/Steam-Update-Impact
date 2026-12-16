"""
Select the games to study.

Pipeline (cheapest filter first, so slow requests only run on games that are still in play):
  1. SteamSpy: list of Steam apps with review totals
  2. Review range: keep games with MIN_REVIEWS..MAX_REVIEWS total reviews
  3. Steam News API: keep games with at least MIN_PATCH_NOTES posts tagged "patchnotes"
  4. Steam Store API: keep real games (not DLC, demos, software) released before RELEASED_BEFORE

Every response is cached in data/raw/selection/, so the script can be stopped and
re-run without downloading anything twice.

Outputs:
  data/processed/eligible_games.csv   every game that passes all rules
  data/processed/selection_funnel.csv how many games each rule removed

Run from the project root:
  .venv/Scripts/python src/select_games.py
"""

import json
import time
from datetime import date
from pathlib import Path

import pandas as pd
import requests

# ---------------------------------------------------------------- selection rules
MIN_REVIEWS = 2_000        # fewer reviews -> monthly counts too noisy to detect effects
MAX_REVIEWS = 200_000      # "giant" cutoff: excludes games like CS2, Dota 2, PUBG
MIN_PATCH_NOTES = 5        # games must actually update
RELEASED_BEFORE = date(2024, 12, 15)  # at least 2 years of history as of 2026-12-15

# ---------------------------------------------------------------- paths
ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "raw" / "selection"
OUT = ROOT / "data" / "processed"

STEAMSPY_URL = "https://steamspy.com/api.php"
NEWS_URL = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
DETAILS_URL = "https://store.steampowered.com/api/appdetails"

# SteamSpy asks for at most 1 "all" request per 60 seconds.
STEAMSPY_DELAY = 61
# The Steam store allows roughly 200 requests per 5 minutes.
DETAILS_DELAY = 1.6
NEWS_DELAY = 0.3

session = requests.Session()
session.headers["User-Agent"] = "steam-update-impact research project"


def get_json(url, params, cache_file, delay, retries=5):
    """Return JSON for a request, using the cached copy if it exists."""
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))

    for attempt in range(retries):
        try:
            r = session.get(url, params=params, timeout=30)
            if r.status_code == 429 or r.status_code >= 500:
                wait = 30 * (attempt + 1)
                print(f"    {r.status_code} from server, waiting {wait}s")
                time.sleep(wait)
                continue
            r.raise_for_status()
            data = r.json()
            break
        except (requests.RequestException, ValueError) as e:
            wait = 10 * (attempt + 1)
            print(f"    request failed ({e}), waiting {wait}s")
            time.sleep(wait)
    else:
        raise RuntimeError(f"Gave up on {url} {params}")

    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(data), encoding="utf-8")
    time.sleep(delay)
    return data


# ---------------------------------------------------------------- step 1: SteamSpy
def load_steamspy():
    """Download SteamSpy pages (sorted by owners) until games are too small to matter."""
    rows, page = [], 0
    while True:
        data = get_json(
            STEAMSPY_URL,
            {"request": "all", "page": page},
            CACHE / "steamspy" / f"page_{page:03d}.json",
            STEAMSPY_DELAY,
        )
        if not data:
            break
        page_rows = list(data.values())
        rows.extend(page_rows)
        big_enough = sum(r["positive"] + r["negative"] >= MIN_REVIEWS for r in page_rows)
        print(f"  SteamSpy page {page}: {len(page_rows)} apps, {big_enough} with {MIN_REVIEWS}+ reviews")
        # Pages are sorted by owners, so once almost nothing on a page has enough
        # reviews, later pages won't either.
        if big_enough < 10:
            break
        page += 1

    df = pd.DataFrame(rows).drop_duplicates("appid")
    df["total_reviews"] = df["positive"] + df["negative"]
    return df


# ---------------------------------------------------------------- step 3: patch notes
def patch_note_stats(appid):
    data = get_json(
        NEWS_URL,
        {"appid": appid, "count": 5000, "maxlength": 1, "feeds": "steam_community_announcements"},
        CACHE / "news" / f"{appid}.json",
        NEWS_DELAY,
    )
    items = data.get("appnews", {}).get("newsitems", [])
    dates = [it["date"] for it in items if "patchnotes" in (it.get("tags") or [])]
    return {
        "n_announcements": len(items),
        "n_patch_notes": len(dates),
        "first_patch_note": pd.to_datetime(min(dates), unit="s").date() if dates else None,
        "last_patch_note": pd.to_datetime(max(dates), unit="s").date() if dates else None,
    }


# ---------------------------------------------------------------- step 4: store details
def store_details(appid):
    data = get_json(
        DETAILS_URL,
        {"appids": appid, "cc": "us", "l": "english"},
        CACHE / "appdetails" / f"{appid}.json",
        DETAILS_DELAY,
    )
    entry = data.get(str(appid)) or {}
    if not entry.get("success"):
        return {"type": None}
    d = entry["data"]
    release = d.get("release_date") or {}
    return {
        "type": d.get("type"),
        "is_free": d.get("is_free"),
        "coming_soon": release.get("coming_soon"),
        "release_date_raw": release.get("date"),
        "genres": "|".join(g["description"] for g in d.get("genres", [])),
        "developers": "|".join(d.get("developers", [])),
        "publishers": "|".join(d.get("publishers", [])),
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    funnel = []

    print("Step 1: SteamSpy app list")
    spy = load_steamspy()
    funnel.append(("SteamSpy apps downloaded", len(spy)))

    print("Step 2: review range")
    games = spy[spy["total_reviews"].between(MIN_REVIEWS, MAX_REVIEWS)].copy()
    funnel.append((f"{MIN_REVIEWS:,}-{MAX_REVIEWS:,} total reviews", len(games)))
    print(f"  {len(games)} games in range")

    print("Step 3: patch notes")
    stats = []
    for i, appid in enumerate(games["appid"], 1):
        stats.append(patch_note_stats(appid))
        if i % 250 == 0:
            print(f"  {i}/{len(games)}")
    games = pd.concat([games.reset_index(drop=True), pd.DataFrame(stats)], axis=1)
    games = games[games["n_patch_notes"] >= MIN_PATCH_NOTES]
    funnel.append((f"{MIN_PATCH_NOTES}+ patch notes", len(games)))
    print(f"  {len(games)} games with {MIN_PATCH_NOTES}+ patch notes")

    print("Step 4: store details")
    details = []
    for i, appid in enumerate(games["appid"], 1):
        details.append(store_details(appid))
        if i % 100 == 0:
            print(f"  {i}/{len(games)}")
    games = pd.concat([games.reset_index(drop=True), pd.DataFrame(details)], axis=1)

    games = games[games["type"] == "game"]
    funnel.append(("Is a game (not DLC, demo, software)", len(games)))

    games["release_date"] = pd.to_datetime(games["release_date_raw"], errors="coerce", format="mixed")
    games = games[(games["coming_soon"] != True) & games["release_date"].notna()]
    funnel.append(("Has a known release date", len(games)))

    games = games[games["release_date"].dt.date < RELEASED_BEFORE]
    funnel.append((f"Released before {RELEASED_BEFORE}", len(games)))

    cols = [
        "appid", "name", "developers", "publishers", "genres", "is_free",
        "release_date", "total_reviews", "positive", "negative", "owners",
        "n_announcements", "n_patch_notes", "first_patch_note", "last_patch_note",
    ]
    games = games[cols].sort_values("total_reviews", ascending=False)
    games.to_csv(OUT / "eligible_games.csv", index=False)

    funnel_df = pd.DataFrame(funnel, columns=["step", "games_remaining"])
    funnel_df.to_csv(OUT / "selection_funnel.csv", index=False)

    print("\nSelection funnel")
    print(funnel_df.to_string(index=False))
    print(f"\nFree-to-play: {int(games['is_free'].sum())}, paid: {int((~games['is_free'].astype(bool)).sum())}")
    print(f"Saved {len(games)} games to {OUT / 'eligible_games.csv'}")


if __name__ == "__main__":
    main()
