"""Snapshot current players and recent daily reviews for every study game, run on a schedule."""
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

ROOT = Path(__file__).resolve().parents[1]
GAMES = ROOT / "data" / "daily" / "games.csv"   # appid list, kept in git so a scheduled run can find it
OUT = ROOT / "data" / "daily"

PLAYERS_URL = "https://api.steampowered.com/ISteamUserStats/GetNumberOfCurrentPlayers/v1/"
HISTOGRAM_URL = "https://store.steampowered.com/appreviewhistogram/{appid}"
PLAYERS_DELAY = 0.1   # Steam Web API, fast and lightly limited
REVIEWS_DELAY = 1.6   # Steam store: about 200 requests per 5 minutes
MIN_COVERAGE = 0.9    # every game answers on a normal run, so fewer means Steam was failing

session = requests.Session()
session.headers["User-Agent"] = "steam-update-impact research project"


def get(url, params, retries=4):
    """Return the JSON response, or None when the game has no data (404) or keeps failing."""
    for attempt in range(retries):
        try:
            r = session.get(url, params=params, timeout=30)
            if r.status_code == 404:
                return None
            if r.status_code == 429 or r.status_code >= 500:
                time.sleep(30 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError):
            time.sleep(10 * (attempt + 1))
    return None


def snapshot_players(appids, out):
    """Players online right now. Counts swing with the time of day, so this runs several
    times a day at fixed UTC hours and the analysis uses each day's average."""
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    rows = []
    for appid in appids:
        data = get(PLAYERS_URL, {"appid": appid})
        count = (data or {}).get("response", {}).get("player_count")
        rows.append({"appid": appid, "collected_at_utc": now.isoformat(), "player_count": count})
        time.sleep(PLAYERS_DELAY)
    df = pd.DataFrame(rows)
    coverage = df["player_count"].notna().mean()
    if coverage < MIN_COVERAGE:
        # Exit with an error so the scheduled run shows as failed instead of saving a mostly empty file
        raise SystemExit(f"Only {coverage:.0%} of games returned a player count, nothing saved")
    path = out / "players" / f"{now:%Y-%m-%d_%H%M}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    print(f"{now:%Y-%m-%d %H:%M} UTC: players for {df['player_count'].notna().sum():,}/{len(df):,} games "
          f"({int(df['player_count'].sum()):,} online) -> {path.name}")


def snapshot_reviews(appids, out):
    """Daily reviews for the last 30 days. Running weekly overlaps each window, so a
    missed run leaves no gap. Today is dropped because it isn't over yet."""
    today = datetime.now(timezone.utc).date()
    rows, answered = [], 0
    for i, appid in enumerate(appids, 1):
        data = get(HISTOGRAM_URL.format(appid=appid), {"l": "english", "review_score_preference": 0})
        results = (data or {}).get("results") or {}
        answered += bool(results)  # a quiet game still answers, just with no recent reviews
        for day in results.get("recent") or []:
            rows.append({"appid": appid,
                         "day": datetime.fromtimestamp(day["date"], timezone.utc).date(),
                         "reviews_up": day["recommendations_up"],
                         "reviews_down": day["recommendations_down"]})
        time.sleep(REVIEWS_DELAY)
        if i % 250 == 0:
            print(f"  {i:,}/{len(appids):,}")
    coverage = answered / len(appids)
    if coverage < MIN_COVERAGE:
        raise SystemExit(f"Only {coverage:.0%} of games returned review data, nothing saved")
    df = pd.DataFrame(rows, columns=["appid", "day", "reviews_up", "reviews_down"])
    if df.empty:
        raise SystemExit("No review data came back from Steam, nothing saved")
    df = df[df["day"] < today]
    path = out / "reviews" / f"{today:%Y-%m-%d}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    print(f"{today}: {len(df):,} game-days from {df['appid'].nunique():,} games, "
          f"{df['day'].min()} to {df['day'].max()} -> {path.name}")


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "players"
    appids = pd.read_csv(GAMES)["appid"].tolist()
    out = OUT
    if len(sys.argv) > 2:  # e.g. "python collect_daily.py players 5" to test on 5 games
        appids = appids[: int(sys.argv[2])]
        out = OUT / "test"  # so a test run never mixes with the real snapshots
    if mode == "players":
        snapshot_players(appids, out)
    elif mode == "reviews":
        snapshot_reviews(appids, out)
    else:
        sys.exit("Usage: python collect_daily.py [players|reviews] [n_games]")


if __name__ == "__main__":
    main()
