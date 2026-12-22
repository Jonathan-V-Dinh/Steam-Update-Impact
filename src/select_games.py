"""Select the Steam games to study and record how many each rule removes."""
import html
import json
import re
import time
from pathlib import Path

import pandas as pd
import requests

from collect_reviews import get_histogram, monthly_reviews

MIN_REVIEWS = 2_000          # below this, monthly review counts are too noisy
MAX_REVIEWS = 200_000        # "giant" cutoff: excludes games like CS2, Dota 2, PUBG, etc
MIN_PATCH_NOTES = 5          # games must actually update
# The screening counts undercount, sometimes by a lot (search can count one language only).
# In the first sample Steam's own count was 2x the screening count or more for 33% of the
# smallest games, but 4x or more for only 2%. So games screened at 500+ can still turn out
# to have 2,000+ reviews, and Steam's own count makes the final call.
SCREEN_MIN_REVIEWS = 500
# 2+ years of reviews by the end of the panel (Nov 2026). The first review month is used
# instead of the store release date, which is the 1.0 date for games that left Early Access.
FIRST_REVIEW_BY = "2024-12"

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "raw" / "selection"
OUT = ROOT / "data" / "processed"

STEAMSPY_URL = "https://steamspy.com/api.php"
SEARCH_URL = "https://store.steampowered.com/search/results/"
NEWS_URL = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
DETAILS_URL = "https://store.steampowered.com/api/appdetails"

# Delays follow each site's rate limits (SteamSpy: 1 "all" request per minute,
# Steam store: about 200 requests per 5 minutes)
STEAMSPY_DELAY = 61
SEARCH_DELAY = 3  
DETAILS_DELAY = 1.6
NEWS_DELAY = 0.3

session = requests.Session()
session.headers["User-Agent"] = "steam-update-impact research project"


def get_json(url, params, cache_file, delay, keep=None, retries=5):
    """Return a JSON response, using the cached copy when one exists."""
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    for attempt in range(retries):
        try:
            r = session.get(url, params=params, timeout=30)
            if r.status_code == 429 or r.status_code >= 500:
                print(f"    {r.status_code} from server, waiting {30 * (attempt + 1)}s")
                time.sleep(30 * (attempt + 1))
                continue
            r.raise_for_status()
            data = r.json()
            break
        except (requests.RequestException, ValueError) as e:
            print(f"    request failed ({e}), waiting {10 * (attempt + 1)}s")
            time.sleep(10 * (attempt + 1))
    else:
        raise RuntimeError(f"Gave up on {url} {params}")
    if keep:
        data = keep(data)
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps(data), encoding="utf-8")
    time.sleep(delay)
    return data


def load_steamspy():
    """SteamSpy app list. Only returns about 2,000 apps, mostly larger games."""
    rows, page = [], 0
    while True:
        data = get_json(STEAMSPY_URL, {"request": "all", "page": page},
                        CACHE / "steamspy" / f"page_{page:03d}.json", STEAMSPY_DELAY)
        if not data:
            break
        page_rows = list(data.values())
        rows.extend(page_rows)
        big_enough = sum(r["positive"] + r["negative"] >= MIN_REVIEWS for r in page_rows)
        print(f"  SteamSpy page {page}: {len(page_rows)} apps, {big_enough} with {MIN_REVIEWS}+ reviews")
        if big_enough < 10:
            break
        page += 1
    df = pd.DataFrame(rows).drop_duplicates("appid")
    df["steamspy_reviews"] = df["positive"] + df["negative"]
    return df[["appid", "name", "steamspy_reviews", "owners"]]


def parse_search_page(results_html):
    """Pull app ids, names and review counts out of one page of search results."""
    rows = []
    for item in re.findall(r"<a href=.*?</a>", results_html, flags=re.S):
        appid = re.search(r'data-ds-appid="(\d+)"', item)  # bundles have no single app id
        if not appid:
            continue
        name = re.search(r'<span class="title">(.*?)</span>', item, flags=re.S)
        tip = re.search(r'data-tooltip-html="([^"]*)"', item)
        count = re.search(r"of the ([\d,]+) user reviews", html.unescape(tip.group(1))) if tip else None
        rows.append({
            "appid": int(appid.group(1)),
            "name": html.unescape(name.group(1)).strip() if name else None,
            "search_reviews": int(count.group(1).replace(",", "")) if count else 0,
        })
    return rows


def load_steam_search():
    """Every game in Steam's store search, with its review count."""
    params = {"query": "", "count": 100, "sort_by": "Reviews_DESC",
              "category1": 998, "infinite": 1}  # category 998 = games only
    rows, start, total = [], 0, None
    while total is None or start < total:
        data = get_json(SEARCH_URL, {**params, "start": start},
                        CACHE / "steam_search" / f"start_{start:06d}.json", SEARCH_DELAY)
        total = data.get("total_count", 0)
        rows.extend(parse_search_page(data.get("results_html", "")))
        start += 100
        if start % 5_000 == 0:
            print(f"  Steam search: {start:,}/{total:,}")
    df = pd.DataFrame(rows).drop_duplicates("appid")
    print(f"  Steam search: {len(df):,} games")
    return df


def trim_news(data):
    """Keep only the fields we use, so the cache stays small."""
    items = data.get("appnews", {}).get("newsitems", [])
    return {"appnews": {"newsitems": [
        {"date": it["date"], "title": it.get("title"), "tags": it.get("tags")} for it in items
    ]}}


def patch_note_stats(appid):
    data = get_json(NEWS_URL, {"appid": appid, "count": 5000, "maxlength": 1,
                               "feeds": "steam_community_announcements"},
                    CACHE / "news" / f"{appid}.json", NEWS_DELAY, keep=trim_news)
    items = data.get("appnews", {}).get("newsitems", [])
    dates = [it["date"] for it in items if "patchnotes" in (it.get("tags") or [])]
    return {
        "n_announcements": len(items),
        "n_patch_notes": len(dates),
        "first_patch_note": pd.to_datetime(min(dates), unit="s").date() if dates else None,
        "last_patch_note": pd.to_datetime(max(dates), unit="s").date() if dates else None,
    }


def store_details(appid):
    data = get_json(DETAILS_URL, {"appids": appid, "cc": "us", "l": "english"},
                    CACHE / "appdetails" / f"{appid}.json", DETAILS_DELAY)
    entry = data.get(str(appid)) or {}
    if not entry.get("success"):
        return {"type": None}
    d = entry["data"]
    release = d.get("release_date") or {}
    price = d.get("price_overview") or {}
    return {
        "type": d.get("type"),
        "is_free": d.get("is_free"),
        "coming_soon": release.get("coming_soon"),
        "release_date_raw": release.get("date"),
        "genres": "|".join(g["description"] for g in d.get("genres", [])),
        "developers": "|".join(d.get("developers", [])),
        "publishers": "|".join(d.get("publishers", [])),
        # full price in US dollars when the page was saved (Dec 2026), not the sale price
        "price_usd": price["initial"] / 100 if price.get("currency") == "USD" else None,
    }


def steam_review_stats(appid):
    """Steam's own all-language review count up to the end of the panel, and the first review month."""
    df = monthly_reviews(appid, get_histogram(appid))
    if df is None:
        return {"histogram_reviews": None, "first_review_month": None}
    return {"histogram_reviews": int(df["reviews"].sum()), "first_review_month": str(df["month"].min())}


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    funnel = []

    print("Step 1: candidate lists")
    spy = load_steamspy()
    search = load_steam_search()
    funnel.append(("SteamSpy apps", len(spy)))
    funnel.append(("Steam search games", len(search)))

    # Combine both sources. Each one undercounts reviews in a different way (SteamSpy
    # lags behind, search sometimes counts one language), so use the larger count.
    games = spy.merge(search, on="appid", how="outer", suffixes=("_spy", "_search"))
    games["name"] = games["name_search"].fillna(games["name_spy"])
    games["in_steamspy"] = games["steamspy_reviews"].notna()
    games["in_search"] = games["search_reviews"].notna()
    games["total_reviews"] = games[["steamspy_reviews", "search_reviews"]].max(axis=1)
    funnel.append(("Combined unique apps", len(games)))

    print("Step 2: screening range")
    games = games[games["total_reviews"].between(SCREEN_MIN_REVIEWS, MAX_REVIEWS)].reset_index(drop=True)
    funnel.append((f"{SCREEN_MIN_REVIEWS:,} to {MAX_REVIEWS:,} reviews at screening", len(games)))
    print(f"  {len(games):,} games in range")

    print("Step 3: patch notes")
    stats = []
    for i, appid in enumerate(games["appid"], 1):
        stats.append(patch_note_stats(appid))
        if i % 500 == 0:
            print(f"  {i:,}/{len(games):,}", flush=True)
    games = pd.concat([games, pd.DataFrame(stats)], axis=1)
    games = games[games["n_patch_notes"] >= MIN_PATCH_NOTES].reset_index(drop=True)
    funnel.append((f"{MIN_PATCH_NOTES}+ patch notes", len(games)))
    print(f"  {len(games):,} games with {MIN_PATCH_NOTES}+ patch notes")

    print("Step 4: Steam's own review counts")
    stats = []
    for i, appid in enumerate(games["appid"], 1):
        stats.append(steam_review_stats(appid))
        if i % 250 == 0:
            print(f"  {i:,}/{len(games):,}", flush=True)
    games = pd.concat([games, pd.DataFrame(stats)], axis=1)
    games = games[games["histogram_reviews"].between(MIN_REVIEWS, MAX_REVIEWS)].reset_index(drop=True)
    funnel.append((f"{MIN_REVIEWS:,} to {MAX_REVIEWS:,} on Steam's own count", len(games)))
    games = games[games["first_review_month"] <= FIRST_REVIEW_BY].reset_index(drop=True)
    funnel.append((f"First review by {FIRST_REVIEW_BY} (2+ years of reviews)", len(games)))
    print(f"  {len(games):,} games in range with 2+ years of reviews")

    print("Step 5: store details")
    details = []
    for i, appid in enumerate(games["appid"], 1):
        details.append(store_details(appid))
        if i % 250 == 0:
            print(f"  {i:,}/{len(games):,}", flush=True)
    games = pd.concat([games, pd.DataFrame(details)], axis=1)
    games = games[(games["type"] == "game") & (games["coming_soon"] != True)]
    funnel.append(("A game (not DLC, demo or software)", len(games)))

    # Kept for reference only. For games that left Early Access it's the 1.0 date.
    games["release_date"] = pd.to_datetime(games["release_date_raw"], errors="coerce", format="mixed")

    cols = ["appid", "name", "developers", "publishers", "genres", "is_free", "release_date",
            "total_reviews", "steamspy_reviews", "search_reviews", "in_steamspy", "in_search",
            "owners", "n_announcements", "n_patch_notes", "first_patch_note", "last_patch_note",
            "histogram_reviews", "first_review_month", "price_usd"]
    games = games[cols].sort_values("histogram_reviews", ascending=False)
    games.to_csv(OUT / "eligible_games.csv", index=False)

    funnel_df = pd.DataFrame(funnel, columns=["step", "games_remaining"])
    funnel_df.to_csv(OUT / "selection_funnel.csv", index=False)

    print("\nSelection funnel")
    print(funnel_df.to_string(index=False))
    print(f"\nFree-to-play: {int(games['is_free'].sum())}, paid: {int((games['is_free'] == False).sum())}")
    print(f"Only found by Steam search: {int((~games['in_steamspy']).sum())}")
    print(f"Screened under {MIN_REVIEWS:,}: {int((games['total_reviews'] < MIN_REVIEWS).sum())}")
    print(f"Saved {len(games):,} games to {OUT / 'eligible_games.csv'}")


if __name__ == "__main__":
    main()
