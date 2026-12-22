"""Draw the label check sample: 50 of the updates in the main event study test, with a fixed seed.
The saved check was drawn from the plan's first sample (games picked by today's review count),
before the sample fix and the wider 1.0 rule, so a fresh draw today won't give the same 50."""
import sys
from pathlib import Path

import pandas as pd

from event_study import DATA, Panel, build_event_sets

SAMPLE_SIZE = 50
SEED = 2026
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "checks" / "event_check.csv"


def main():
    if OUT.exists() and pd.read_csv(OUT)["is_major"].notna().any() and "--force" not in sys.argv:
        raise SystemExit(f"{OUT.name} already has verdicts in it, not overwriting (use --force)")

    games = pd.read_csv(DATA / "study_games.csv")
    reviews = pd.read_csv(DATA / "monthly_reviews.csv")
    updates = pd.read_csv(DATA / "updates.csv", dtype={"gid": str}, parse_dates=["date"])
    events = pd.read_csv(DATA / "major_update_events.csv", dtype={"gid": str})
    main_events = build_event_sets(Panel(reviews, games, updates, corrected=False), events, updates, games)["main"]
    sample = main_events.sample(SAMPLE_SIZE, random_state=SEED)

    # every post the rules called major in that month, since the month is what gets tested
    updates["month"] = updates["date"].dt.to_period("M").astype(str)
    major = updates[updates["is_major"]].sort_values("date")
    titles = major.groupby(["appid", "month"])["title"].agg(" || ".join)

    out = pd.DataFrame({
        "appid": sample["appid"],
        "game": sample["appid"].map(games.set_index("appid")["name"]),
        "month": sample["month"],
        "gid": sample["gid"],
        "major_posts_that_month": [titles.get((a, m), "") for a, m in zip(sample["appid"], sample["month"])],
        "link": [f"https://store.steampowered.com/news/app/{a}/view/{g}" for a, g in zip(sample["appid"], sample["gid"])],
        "is_major": pd.NA,
        "note": pd.NA,
    }).sort_values(["game", "month"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUT, index=False)
    print(f"Saved {len(out)} updates to check in {OUT}")


if __name__ == "__main__":
    main()
