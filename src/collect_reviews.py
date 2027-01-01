"""Download each game's monthly review history and build the outcome table for the event study."""
import json
import sys
import time
from pathlib import Path

import pandas as pd
import requests

MIN_REVIEWS = 2_000           # same size rule as selection, now applied to Steam's own counts
MAX_REVIEWS = 200_000
LAST_MONTH = "2026-11"        # last full month before the selection date (2026-12-15)

# Steam's histogram keeps bursts of negative reviews. Some are review bombs about something
# outside the game (Mirror 2, Sep 2022: 40,905 negatives), others are real backlash to a bad
# launch or update (Total War: WARHAMMER III DLC, Aug 2023). Backlash is part of what we want
# to measure, so spikes are flagged, not removed, and checked both ways later.
SPIKE_MULTIPLE = 5             # negatives at least 5x the game's usual month
SPIKE_MIN_NEGATIVE = 100       # and at least 100 of them
SPIKE_SCORE_DROP = 0.25        # and share positive 25+ points below the game's lifetime share

ROOT = Path(__file__).resolve().parents[1]
GAMES = ROOT / "data" / "processed" / "eligible_games.csv"
CACHE = ROOT / "data" / "raw" / "reviews"
OUT = ROOT / "data" / "processed"

HISTOGRAM_URL = "https://store.steampowered.com/appreviewhistogram/{appid}"
DELAY = 1.6                   # Steam store: about 200 requests per 5 minutes

session = requests.Session()
session.headers["User-Agent"] = "steam-update-impact research project"


def get_histogram(appid, retries=5):
    """Steam's review histogram for one game, using the cached copy when one exists.
    The counts cover every language, whatever the l parameter says."""
    cache_file = CACHE / f"{appid}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text(encoding="utf-8"))
    params = {"l": "english", "review_score_preference": 0}
    for attempt in range(retries):
        try:
            r = session.get(HISTOGRAM_URL.format(appid=appid), params=params, timeout=30)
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
        raise RuntimeError(f"Gave up on app {appid}")
    if data.get("success") == 1:  # a failed answer isn't cached, so the next run asks Steam again
        CACHE.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(data), encoding="utf-8")
    time.sleep(DELAY)
    return data


def monthly_reviews(appid, data):
    """One row per month from the first review to LAST_MONTH. Steam leaves out months
    with no reviews, so those are filled in as zeros."""
    results = data.get("results") or {}
    rollups = results.get("rollups") or []
    if not data.get("success") or not rollups:
        return None
    df = pd.DataFrame(rollups)
    df["month"] = pd.to_datetime(df["date"], unit="s").dt.to_period("M")
    # Young games come back in weeks instead of months; adding up makes both the same
    df = df.groupby("month")[["recommendations_up", "recommendations_down"]].sum()
    months = pd.period_range(df.index.min(), pd.Period(LAST_MONTH, "M"), freq="M")
    df = df.reindex(months, fill_value=0).rename_axis("month").reset_index()
    df = df.rename(columns={"recommendations_up": "reviews_up", "recommendations_down": "reviews_down"})
    df.insert(0, "appid", appid)
    df["reviews"] = df["reviews_up"] + df["reviews_down"]
    df["share_positive"] = (df["reviews_up"] / df["reviews"]).where(df["reviews"] > 0)
    df["months_since_first_review"] = range(len(df))
    df["is_first_month"] = df["months_since_first_review"] == 0  # usually a partial month
    df["rollup_type"] = results.get("rollup_type")
    return df


def flag_negative_spikes(panel):
    g = panel.groupby("appid")
    usual_negative = g["reviews_down"].transform("median").clip(lower=1)
    lifetime_share = g["reviews_up"].transform("sum") / g["reviews"].transform("sum")
    panel["negative_spike"] = (
        (panel["reviews_down"] >= SPIKE_MULTIPLE * usual_negative)
        & (panel["reviews_down"] >= SPIKE_MIN_NEGATIVE)
        & (panel["share_positive"] <= lifetime_share - SPIKE_SCORE_DROP)
    )
    return panel


def size_bucket(reviews):
    edges = [0, MIN_REVIEWS, 5_000, 10_000, 25_000, 50_000, 100_000, MAX_REVIEWS, float("inf")]
    labels = ["under 2k", "2k-5k", "5k-10k", "10k-25k", "25k-50k", "50k-100k", "100k-200k", "over 200k"]
    return pd.cut(reviews, edges, labels=labels, right=False)


def main():
    games = pd.read_csv(GAMES)
    out = OUT
    if len(sys.argv) > 1:  # e.g. "python collect_reviews.py 5" to test on 5 games
        games = games.head(int(sys.argv[1]))
        out = OUT / "test"  # so a test run never replaces the full results
    print(f"Collecting review histograms for {len(games):,} games")

    frames, missing = [], []
    for i, appid in enumerate(games["appid"], 1):
        df = monthly_reviews(appid, get_histogram(appid))
        if df is None:
            missing.append(appid)
        else:
            frames.append(df)
        if i % 100 == 0:
            print(f"  {i:,}/{len(games):,}")
    panel = flag_negative_spikes(pd.concat(frames, ignore_index=True))
    print(f"  {len(missing)} games returned no histogram: {missing}")

    # Steam's own all-language totals replace the screening counts, which were sometimes
    # one language only (Tale of Immortal: 3,829 in search vs 206k on Steam). Selection
    # already used these counts, so the range check below should drop nothing.
    totals = panel.groupby("appid")["reviews"].sum().rename("histogram_reviews")
    games = games.drop(columns="histogram_reviews", errors="ignore").merge(totals, on="appid", how="left")
    games["screening_bucket"] = size_bucket(games["total_reviews"])
    games["histogram_bucket"] = size_bucket(games["histogram_reviews"])
    ratio = games["histogram_reviews"] / games["total_reviews"]

    print("\nScreening count vs Steam's all-language count")
    print(f"  median ratio {ratio.median():.2f}, games undercounted 2x or more: {(ratio >= 2).sum()}")
    print(pd.crosstab(games["screening_bucket"], games["histogram_bucket"]).to_string())

    study = games[games["histogram_reviews"].between(MIN_REVIEWS, MAX_REVIEWS)].copy()
    dropped = games[~games["appid"].isin(study["appid"])]
    print(f"\n{len(study):,} games stay in range, {len(dropped)} leave it "
          f"({(dropped['histogram_reviews'] > MAX_REVIEWS).sum()} too big, "
          f"{dropped['histogram_reviews'].isna().sum()} no data)")

    panel = panel[panel["appid"].isin(study["appid"])]
    panel["month"] = panel["month"].astype(str)
    out.mkdir(parents=True, exist_ok=True)
    panel.to_csv(out / "monthly_reviews.csv", index=False)
    study.to_csv(out / "study_games.csv", index=False)

    spikes = panel[panel["negative_spike"]]
    print(f"\n{len(panel):,} game-months, {panel['reviews'].sum():,} reviews")
    print(f"Months per game: median {panel.groupby('appid').size().median():.0f}")
    print(f"Negative review spikes: {len(spikes)} months in {spikes['appid'].nunique()} games")
    print(f"Study games by size:\n{study['histogram_bucket'].value_counts().sort_index().to_string()}")
    print(f"Free-to-play: {int(study['is_free'].sum())}, paid: {int((study['is_free'] == False).sum())}")
    print(f"Saved to {out / 'monthly_reviews.csv'} and {out / 'study_games.csv'}")


if __name__ == "__main__":
    main()
