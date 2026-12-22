"""Sort every update into major / content / balance / bug fix and build the list of major-update events."""
import re
from pathlib import Path

import numpy as np
import pandas as pd

LAST_MONTH = "2026-11"          # same end as the review panel

# A major update is the event the study measures. Any one of three signals counts:
#   1. big-update words in the title ("Major Update", "New Season", "1.0", a DLC that is out now)
#   2. a new major version number (1.9 -> 2.0)
#   3. a post far longer than the game's usual update notes that adds things
# Words in the body were too loose: hotfix notes often mention a DLC or "the major update".
# Hand check round 1 (50 posts): only 23 were really major. Long dev blogs, maintenance
# notices, "Announcing..." posts and fixes for a DLC were counted, so those are now excluded.
LONG_POST_WORDS = 1_500         # at least this many words
LONG_POST_MULTIPLE = 4          # and 4x the game's median update post
LONG_POST_ADDED = 5             # and 5+ "Added/New" lines, so it adds things rather than fixing them
MAX_MAJOR_VERSION = 30          # bigger "versions" are dates or build numbers (19.12.24, 119.5)

# Event windows. Fixed here, before looking at any review numbers around the events.
EVENT_MONTHS = 6                # the event study looks 6 months before and after each event
CLEAN_MONTHS = EVENT_MONTHS     # so no other major update may fall inside that window
MIN_MONTHS_BEFORE = EVENT_MONTHS  # and the game needs reviews for the whole window
MIN_MONTHS_AFTER = EVENT_MONTHS
LATE_IN_MONTH = 16              # updates posted from the 16th on leave most of month 0 untreated
DISCOUNT_DAYS = 14              # a sale post this close to the update is flagged
# Steam's review data starts in late 2010 and was thin before 2014, so for games first reviewed
# earlier the first review month isn't their launch and their age is unknown
AGE_KNOWN_FROM = "2014-01"

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed"

MAJOR_TITLE = re.compile(
    r"major update|content update|big(?:gest)? update|huge update|massive update|free update|"
    r"\bnew season|\bseason \d|\bchapter \d|\bact \d|"  # \b so "Artifact 1.1" is not "act 1"
    r"(?<![\d.])1\.0(?:\.0)*(?![\d.])|(?<![\d.])1\.00(?![\d.])|full release|out of early access|"
    r"leav(?:es?|ing) early access|anniversary update|overhaul",
    flags=re.I,
)
# A DLC or expansion title only counts when it's the release itself, not a later patch for it
# ("OUT NOW! ... DLC Tropican Shores" yes, "Fixes in the Zombie Case DLC" no)
DLC_TITLE = re.compile(r"\bdlc\b|expansion|season pass|add-on|addon", flags=re.I)
RELEASE_WORDS = re.compile(
    r"out now|now available|available now|released|launch|is live|live now|now live|arrives|is here",
    flags=re.I)
PATCH_WORDS = re.compile(r"update|patch|fix", flags=re.I)
# Posts about an update rather than the update itself
NOT_MAJOR_TITLE = re.compile(
    r"announc|\bnews\b|community update|dev\s?blog|dev(?:eloper)? diary|dev\s?log|q&a|overview|"
    r"preview|teaser|trailer|roadmap|testing grounds|alpha\s?test|maintenance|"
    r"tournament|\bcup\b|release candidate|\bvideo\b",
    flags=re.I,
)
# Posts written before the release ("Major Update Reveal on Oct 5th", "1.0 release soon!").
# These put the event in the wrong month. A post that is out now and teases the next thing
# ("V1.4 is Now Live, DLC Coming Soon") still counts.
COMING_TITLE = re.compile(
    r"reveal|coming soon|\bsoon\b|sneak peek|forthcoming|upcoming|incoming|to be released|"
    r"will be released|will (?:launch|release|arrive)|releasing on|launching on|release date|"
    r"\bon (?:the )?\d{1,2}(?:st|nd|rd|th)\b|\bon (?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]* \d",
    flags=re.I,
)
OUT_NOW_TITLE = re.compile(r"out now|now live|is live|live now|is here|available now|now available",
                           flags=re.I)
# Hotfixes and test builds of a big update are follow-ups, not the update itself
HOTFIX_TITLE = re.compile(
    r"hot\s?fix|bug\s?fix|quick fix|\bfix(?:es)?\b|small patch|minor|patch #|update \d+ patch \d|"
    r"mid-season",
    flags=re.I,
)
TEST_TITLE = re.compile(
    r"\bbeta\b|experimental|test (?:branch|server|build)|public test|\bptr\b|\bpts\b|"
    r"preliminary|unstable|opt-in",
    flags=re.I,
)
FREE_TITLE = re.compile(r"\bfree\b", flags=re.I)
# 1.0, 1.0.0 and 1.00 but not 1.0.1 or 11.0
LAUNCH_TITLE = re.compile(
    r"(?<![\d.])1\.0(?:\.0)*(?![\d.])|(?<![\d.])1\.00(?![\d.])|full (?:release|version)|"
    r"out of early access|leav(?:es?|ing) early access", flags=re.I)
CONTENT_TITLE = re.compile(
    r"\bnew (?:maps?|levels?|characters?|heroes|hero|weapons?|modes?|areas?|zones?|quests?|missions?|"
    r"factions?|class(?:es)?|units?|ships?|vehicles?|cars?|tracks?|bosses|boss|enemies|enemy|items?|"
    r"biomes?|story|chapter|content|features?)\b",
    flags=re.I,
)
BALANCE_TITLE = re.compile(r"balanc|\bbuffs?\b|\bnerfs?\b|tuning", flags=re.I)

# Line starts used to tell what a post mostly does
FIX_LINE = re.compile(r"^\s*(?:[-•*]\s*)?(fixed|fix|fixes|resolved|addressed)\b", flags=re.I | re.M)
ADD_LINE = re.compile(r"^\s*(?:[-•*]\s*)?(added|adds|new|introduced|introducing)\b", flags=re.I | re.M)
BALANCE_LINE = re.compile(
    r"^\s*(?:[-•*]\s*)?(increased|reduced|decreased|lowered|raised|buffed|nerfed|rebalanced)\b|"
    r"\bbuff|\bnerf|rebalanc", flags=re.I | re.M)
MIN_LINES = 3


def major_version_bump(posts):
    """True for round versions like 2.0 or 3.0.0 whose first number is higher than any
    version the game posted before."""
    parts = posts["version"].fillna("").str.split(".")
    major = pd.to_numeric(parts.str[0], errors="coerce")
    is_round = parts.apply(lambda p: len(p) >= 2 and all(x.strip("0") == "" for x in p[1:]))
    usable = major.between(1, MAX_MAJOR_VERSION)
    seen = major.where(usable).groupby(posts["appid"]).transform(lambda s: s.shift().cummax())
    return usable & is_round & (major > seen.fillna(0))


def classify(updates):
    title, text = updates["title"].fillna(""), updates["text"].fillna("")
    out = updates[["appid", "gid", "date", "title", "n_words", "n_change_lines",
                   "mentions_discount"]].copy()
    out["n_fix_lines"] = text.str.count(FIX_LINE)
    out["n_add_lines"] = text.str.count(ADD_LINE)
    out["n_balance_lines"] = text.str.count(BALANCE_LINE)

    game_median = updates.groupby("appid")["n_words"].transform("median").clip(lower=50)
    out["size_vs_game"] = (updates["n_words"] / game_median).round(2)
    dlc_release = title.str.contains(DLC_TITLE) & (title.str.contains(RELEASE_WORDS)
                                                    | ~title.str.contains(PATCH_WORDS))
    out["major_title"] = title.str.contains(MAJOR_TITLE) | dlc_release
    out["major_version"] = major_version_bump(updates)
    # Long notes for a patch version (0.83.6, 1.31.5) were mostly long fix lists
    patch_version = updates["version"].fillna("").str.split(".").apply(
        lambda p: len(p) >= 3 and p[-1].strip("0") != "")
    out["long_post"] = ((updates["n_words"] >= LONG_POST_WORDS) & (out["size_vs_game"] >= LONG_POST_MULTIPLE)
                        & (out["n_add_lines"] >= LONG_POST_ADDED) & ~patch_version)
    out["hotfix_title"] = title.str.contains(HOTFIX_TITLE)
    out["test_branch"] = title.str.contains(TEST_TITLE)
    out["is_dlc"] = dlc_release & ~title.str.contains(FREE_TITLE)
    out["is_launch"] = title.str.contains(LAUNCH_TITLE)  # 1.0 / leaving early access

    out["is_major"] = ((out["major_title"] | out["major_version"] | out["long_post"])
                       & ~out["hotfix_title"] & ~out["test_branch"] & ~title.str.contains(NOT_MAJOR_TITLE)
                       & ~(title.str.contains(COMING_TITLE) & ~title.str.contains(OUT_NOW_TITLE)))
    content = (out["n_add_lines"] >= MIN_LINES) | title.str.contains(CONTENT_TITLE)
    balance = (((out["n_balance_lines"] >= MIN_LINES) & (out["n_balance_lines"] >= out["n_fix_lines"]))
               | title.str.contains(BALANCE_TITLE))
    # Each post gets its biggest type: major > content > balance > bug fix
    out["update_type"] = np.select([out["is_major"], content, balance],
                                   ["major", "content", "balance"], default="bug fix")
    return out


def build_events(updates, posts, reviews, games):
    """One row per game-month with a major update, plus the checks the event study needs."""
    major = updates[updates["is_major"]].copy()
    major["month"] = major["date"].dt.to_period("M")
    events = (major.sort_values("date").groupby(["appid", "month"])
              .agg(first_date=("date", "first"), gid=("gid", "first"), title=("title", "first"),
                   n_major_posts=("gid", "size"), is_dlc=("is_dlc", "any"), is_launch=("is_launch", "any"),
                   post_mentions_sale=("mentions_discount", "first"))
              .reset_index())
    events["posted_day"] = events["first_date"].dt.day
    events["late_in_month"] = events["posted_day"] >= LATE_IN_MONTH

    # Other major updates nearby: months to the previous and next major-update month
    month_num = events["month"].apply(lambda m: m.ordinal)
    by_game = month_num.groupby(events["appid"])
    events["months_since_last_major"] = month_num - by_game.shift()
    events["months_to_next_major"] = by_game.shift(-1) - month_num
    events["clean_window"] = (events["months_since_last_major"].fillna(99) > CLEAN_MONTHS) & \
                             (events["months_to_next_major"].fillna(99) > CLEAN_MONTHS)
    # A major update 7 to 12 months earlier is outside the window but its own 6 months after
    # overlap this event's months before, so the baseline may still carry its effect
    events["major_in_year_before"] = events["months_since_last_major"].fillna(99) <= 2 * EVENT_MONTHS

    # Review history on each side of the event month
    span = reviews.groupby("appid")["month"].agg(first_month="min", last_month="max")
    events = events.merge(span, on="appid", how="left")
    events["months_before"] = month_num - events["first_month"].apply(lambda m: m.ordinal)
    events["months_after"] = events["last_month"].apply(lambda m: m.ordinal) - month_num
    events["enough_history"] = (events["months_before"] >= MIN_MONTHS_BEFORE) & \
                               (events["months_after"] >= MIN_MONTHS_AFTER)
    # Game age at the event, counted from the first review month (months_before is that age)
    events["age_known"] = events["first_month"] >= pd.Period(AGE_KNOWN_FROM, "M")
    # Steam's release_date is the 1.0 date for games that left Early Access, so an event
    # before it happened during Early Access
    store_release = pd.to_datetime(games.set_index("appid")["release_date"]).dt.to_period("M")
    events["before_store_release"] = events["month"] < events["appid"].map(store_release)
    # A major update in the store release month of a game that already had reviews is the game
    # leaving Early Access, even when the title doesn't say 1.0 ("Blood West Full Version is here!")
    leaves_ea = (events["month"] == events["appid"].map(store_release)) & \
                (events["first_month"] < events["appid"].map(store_release))
    events["is_launch"] = events["is_launch"] | leaves_ea

    # A separate sale or discount post within 14 days of the update (risk R2). The update
    # post itself is left out here; its own sale mention is post_mentions_sale.
    sales = posts.loc[posts["mentions_discount"], ["appid", "gid", "date"]].rename(
        columns={"date": "sale_date", "gid": "sale_gid"})
    near = events[["appid", "month", "first_date", "gid"]].merge(sales, on="appid")
    near = near[near["sale_gid"] != near["gid"]]
    near = near[(near["sale_date"] - near["first_date"]).abs() <= pd.Timedelta(days=DISCOUNT_DAYS)]
    events["discount_nearby"] = events.set_index(["appid", "month"]).index.isin(
        near.set_index(["appid", "month"]).index)

    events["steam_sale_month"] = events["month"].dt.month.isin([6, 7, 11, 12, 1])
    spikes = reviews.loc[reviews["negative_spike"], ["appid", "month"]]
    events["negative_spike"] = events.set_index(["appid", "month"]).index.isin(
        spikes.set_index(["appid", "month"]).index)
    events = events.merge(games[["appid", "is_free"]], on="appid", how="left")
    events["usable"] = events["clean_window"] & events["enough_history"]
    return events.drop(columns=["first_month", "last_month"])


def main():
    games = pd.read_csv(DATA / "study_games.csv")
    posts = pd.read_csv(DATA / "announcements.csv", dtype={"gid": str, "version": str}, parse_dates=["date"])
    posts = posts[posts["appid"].isin(games["appid"])]
    text = pd.read_csv(DATA / "announcement_text.csv.gz", dtype={"gid": str}, usecols=["gid", "text"])
    reviews = pd.read_csv(DATA / "monthly_reviews.csv", parse_dates=["month"])
    reviews["month"] = reviews["month"].dt.to_period("M")
    print(f"Loaded {len(posts):,} posts from {posts['appid'].nunique():,} games")

    updates = posts[posts["is_update"]].merge(text, on="gid", how="left").sort_values(["appid", "date"])
    updates = classify(updates)
    updates = updates[updates["date"].dt.to_period("M") <= pd.Period(LAST_MONTH, "M")]
    updates.to_csv(DATA / "updates.csv", index=False)

    print(f"\n{len(updates):,} updates up to {LAST_MONTH}")
    for kind, n in updates["update_type"].value_counts().items():
        print(f"  {kind:<8} {n:>7,} ({n / len(updates):.0%})")
    m = updates[updates["is_major"]]
    print(f"Major updates by signal (a post can have more than one): title words {m['major_title'].sum():,}, "
          f"new major version {m['major_version'].sum():,}, long post {m['long_post'].sum():,}")
    print(f"  of which paid DLC {m['is_dlc'].sum():,}, 1.0 launches {m['is_launch'].sum():,}")

    events = build_events(updates, posts, reviews, games)
    events.to_csv(DATA / "major_update_events.csv", index=False)
    print(f"\n{len(events):,} game-months with a major update, in {events['appid'].nunique():,} games")
    print(f"  no other major update within {CLEAN_MONTHS} months: {events['clean_window'].sum():,}")
    print(f"  {MIN_MONTHS_BEFORE}+ months of reviews before and after:  {events['enough_history'].sum():,}")
    usable = events[events["usable"]]
    print(f"  usable (both):                           {len(usable):,} in {usable['appid'].nunique():,} games")
    print(f"    update post mentions a sale: {usable['post_mentions_sale'].mean():.0%}, "
          f"other sale post within {DISCOUNT_DAYS} days: {usable['discount_nearby'].mean():.0%}, "
          f"posted on day {LATE_IN_MONTH}+: {usable['late_in_month'].mean():.0%}, "
          f"1.0 launch: {usable['is_launch'].mean():.0%}, "
          f"free-to-play: {usable['is_free'].mean():.0%}, paid DLC: {usable['is_dlc'].mean():.0%}")
    print(f"    another major update 7 to 12 months before: {usable['major_in_year_before'].mean():.0%}, "
          f"during Early Access: {usable['before_store_release'].mean():.0%}, "
          f"game age unknown (first reviewed before {AGE_KNOWN_FROM}): {(~usable['age_known']).mean():.0%}, "
          f"median game age {usable['months_before'].median():.0f} months")
    print(f"Saved to {DATA / 'updates.csv'} and {DATA / 'major_update_events.csv'}")


if __name__ == "__main__":
    main()
