"""Draw the review-history figures for the README."""
from pathlib import Path

import matplotlib
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import pandas as pd

matplotlib.use("Agg")

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed"
FIGURES = ROOT / "reports" / "figures"

# Example game: Medieval Dynasty, made by Render Cube (a ~20 person studio)
EXAMPLE_APPID = 1129580
EXAMPLE_NAME = "Medieval Dynasty"
# Short names for its major updates found by src/classify_updates.py (month: label)
FOUND_LABELS = {
    "2021-02": "Balance pass\n(borderline)",
    "2021-09": "1.0 release",
    "2022-08": "Heir",
    "2024-06": "Crossplay",
    "2025-06": "DLC + free\nupdate",
    "2025-12": "Update\n+ DLC",
}
# Big updates the classifier misses, found by reading the game's announcements.
# Co-op is typed "content" and the Fall update "balance" (notebook 02 explains why recall is low)
MISSED_UPDATES = {
    "2022-10": "Fall update",
    "2023-12": "Co-op",
}
# Labels close together go on a second row so they don't overlap
SECOND_ROW = {"2021-02", "2022-10", "2025-12"}
MONTHS_SHOWN = 60  # first five years of each game in the decay chart
# Steam reviews started in late 2013, so for older games the first review isn't the launch
FIRST_REVIEW_FROM = "2014-01"

# Reference palette (dataviz skill): slot 1 blue, slot 2 orange, text inks, white surface
BLUE, ORANGE = "#257de0", "#f47230"
TEXT, TEXT_2, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "text.color": TEXT,
    "axes.edgecolor": GRID, "axes.labelcolor": TEXT_2, "axes.titlesize": 13,
    "axes.titleweight": "bold", "axes.titlelocation": "left",
    "xtick.color": TEXT_2, "ytick.color": TEXT_2, "xtick.labelsize": 9, "ytick.labelsize": 9,
    "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
    "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "grid.linewidth": 0.8,
    "figure.facecolor": "white", "axes.facecolor": "white", "savefig.dpi": 200,
})


def example_timeline(panel, events):
    game = panel[panel["appid"] == EXAMPLE_APPID].copy()
    game["month"] = pd.PeriodIndex(game["month"], freq="M").to_timestamp()
    median = game["reviews"].median()
    found = sorted(events.loc[events["appid"] == EXAMPLE_APPID, "month"])
    unlabelled = set(found) - set(FOUND_LABELS)
    if unlabelled:
        raise SystemExit(f"Classifier found major updates with no label, add them to FOUND_LABELS: {unlabelled}")

    fig, ax = plt.subplots(figsize=(11, 5.0))
    ax.bar(game["month"], game["reviews"], width=24, color=BLUE, linewidth=0)
    ax.axhline(median, color=TEXT_2, linewidth=1, linestyle=(0, (4, 3)))
    ax.text(game["month"].iloc[-1] + pd.Timedelta(days=25), median, f"median\n{median:,.0f}",
            va="center", ha="left", fontsize=8.5, color=TEXT_2, linespacing=1.1)

    top = game["reviews"].max()
    marks = [(m, FOUND_LABELS[m], True) for m in found] + [(m, l, False) for m, l in MISSED_UPDATES.items()]
    for month, label, was_found in marks:
        x = pd.Period(month, "M").to_timestamp()
        y = game.loc[game["month"] == x, "reviews"].iloc[0]
        row = top * (1.30 if month in SECOND_ROW else 1.02)
        color = ORANGE if was_found else TEXT_2
        ax.plot([x, x], [y + top * 0.03, row], color=color, linewidth=1.2)
        ax.plot(x, row, "o", markersize=7, color=color if was_found else "white",
                markeredgecolor=color if not was_found else "white", markeredgewidth=1.5)
        ax.text(x, row + top * 0.05, f"{label}\n{y:,}", ha="center", va="bottom",
                fontsize=8, color=TEXT, linespacing=1.1)

    ax.set_ylim(0, top * 1.55)
    ax.set_yticks([t for t in ax.get_yticks() if t <= top])
    last = game["month"].iloc[-1]
    ax.set_xlim(game["month"].iloc[0] - pd.Timedelta(days=40), last + pd.Timedelta(days=110))
    ax.set_xticks([t for t in pd.date_range(game["month"].iloc[0], last, freq="YS")])
    ax.xaxis.set_major_formatter(lambda v, _: f"{mdates.num2date(v).year}")
    ax.set_axisbelow(True)
    ax.set_ylabel("Reviews per month")
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:,.0f}")
    ax.set_title(f"{EXAMPLE_NAME}: the update rules catch some big updates and miss the biggest spike",
                 pad=26)
    ax.text(0, 1.045, "Monthly Steam reviews (all languages); the number is that month's reviews. "
            "The first bar is the Early Access launch (Sep 2020).",
            transform=ax.transAxes, fontsize=9, color=TEXT_2)
    handles = [Line2D([], [], marker="o", linestyle="", markersize=7, color=ORANGE, markeredgecolor="white",
                      label="Major update found by the rules"),
               Line2D([], [], marker="o", linestyle="", markersize=7, color="white", markeredgecolor=TEXT_2,
                      markeredgewidth=1.5, label="Big update the rules miss (found by hand)")]
    ax.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.42, 1.0), frameon=False, fontsize=8.5,
              borderaxespad=0)  # the empty space above 2023 to 2024
    ax.tick_params(axis="both", length=0)
    fig.tight_layout()
    fig.savefig(FIGURES / "example_game_reviews.png")
    plt.close(fig)


def review_decay(panel, games):
    """Monthly reviews as a % of each game's first 3 full months, by game age."""
    first = panel.groupby("appid")["month"].min()
    # Only games with all 5 years, so the same games are behind every point on the line
    full = panel.groupby("appid")["months_since_first_review"].max() >= MONTHS_SHOWN
    keep = first[(first >= FIRST_REVIEW_FROM) & full].index
    df = panel[panel["appid"].isin(keep)].merge(games[["appid", "is_free"]], on="appid")
    df = df[df["months_since_first_review"].between(1, MONTHS_SHOWN)]
    launch = df[df["months_since_first_review"] <= 3].groupby("appid")["reviews"].mean()
    df["pct_of_launch"] = 100 * df["reviews"] / df["appid"].map(launch)
    df = df[df["appid"].map(launch) > 0]

    fig, ax = plt.subplots(figsize=(11, 4.6))
    for is_free, color, name in [(False, BLUE, "Paid"), (True, ORANGE, "Free-to-play")]:
        part = df[df["is_free"] == is_free]
        g = part.groupby("months_since_first_review")["pct_of_launch"]
        median = g.median()
        ax.plot(median.index, median, color=color, linewidth=2)
        n = part["appid"].nunique()
        ax.text(MONTHS_SHOWN + 0.8, median.iloc[-1], f"{name}\n{median.iloc[-1]:.0f}% (n={n:,})",
                va="center", fontsize=9, color=TEXT)

    year1 = df[df["months_since_first_review"] == 12].groupby("is_free")["pct_of_launch"].median()
    ax.set_xlim(1, MONTHS_SHOWN + 10)
    ax.set_axisbelow(True)
    ax.set_xticks(range(0, MONTHS_SHOWN + 1, 12))
    ax.set_xticklabels([f"{m // 12} yr" if m else "Launch" for m in range(0, MONTHS_SHOWN + 1, 12)])
    ax.axhline(100, color=TEXT_2, linewidth=1, linestyle=(0, (4, 3)))
    ax.set_ylim(0, 160)
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.set_ylabel("Reviews vs first 3 months")
    ax.set_title(f"After one year a typical paid game gets {year1[False]:.0f}% of its launch review pace, "
                 f"a free-to-play game {year1[True]:.0f}%", pad=40)
    ax.text(0, 1.03, "Median game, monthly reviews as a % of its first 3 months (dashed line = 100%). Launch = first "
            "month with a review, the Early Access launch for EA games.\nGames first reviewed 2014 or later, with "
            "5+ years of reviews. This natural decline is why an update can't be judged by a simple before/after.",
            transform=ax.transAxes, fontsize=9, color=TEXT_2)
    ax.tick_params(axis="both", length=0)
    fig.tight_layout()
    fig.savefig(FIGURES / "review_decay.png")
    plt.close(fig)


def main():
    FIGURES.mkdir(parents=True, exist_ok=True)
    panel = pd.read_csv(DATA / "monthly_reviews.csv")
    games = pd.read_csv(DATA / "study_games.csv")
    events = pd.read_csv(DATA / "major_update_events.csv")
    example_timeline(panel, events)
    review_decay(panel, games)
    print(f"Saved figures to {FIGURES}")


if __name__ == "__main__":
    main()
