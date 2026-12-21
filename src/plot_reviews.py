"""Draw the review-history figures for the README."""
from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt
import pandas as pd

matplotlib.use("Agg")

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed"
FIGURES = ROOT / "reports" / "figures"

# Example game: Medieval Dynasty, made by Render Cube (a ~20 person studio)
EXAMPLE_APPID = 1129580
EXAMPLE_NAME = "Medieval Dynasty"
# Hand-picked from its announcements: the updates that launched content, not pre-announcements.
# The rule-based classifier (src/classify_updates.py) finds none of these, an example of why
# its recall is low (notebook 02).
EXAMPLE_UPDATES = {
    "2021-09": "1.0 release",
    "2022-10": "Fall update",
    "2023-12": "Co-op update",
    "2025-06": "Plant a Tree\nupdate + DLC",
}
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


def example_timeline(panel):
    game = panel[panel["appid"] == EXAMPLE_APPID].copy()
    game["month"] = pd.PeriodIndex(game["month"], freq="M").to_timestamp()
    usual = game["reviews"].median()

    fig, ax = plt.subplots(figsize=(11, 4.6))
    ax.bar(game["month"], game["reviews"], width=24, color=BLUE, linewidth=0)
    ax.axhline(usual, color=TEXT_2, linewidth=1, linestyle=(0, (4, 3)))
    ax.text(game["month"].iloc[-1] + pd.Timedelta(days=25), usual * 1.25, f"usual month: {usual:,.0f}",
            va="bottom", ha="left", fontsize=8.5, color=TEXT_2)
    first = game.iloc[0]
    ax.text(first["month"] + pd.Timedelta(days=25), first["reviews"], "  Early Access\n  launch",
            va="top", ha="left", fontsize=8.5, color=TEXT)

    top = game["reviews"].max()
    for month, label in EXAMPLE_UPDATES.items():
        x = pd.Period(month, "M").to_timestamp()
        y = game.loc[game["month"] == x, "reviews"].iloc[0]
        ax.plot([x, x], [y + top * 0.03, top * 1.02], color=ORANGE, linewidth=1.5)
        ax.plot(x, top * 1.02, "o", color=ORANGE, markersize=7,
                markeredgecolor="white", markeredgewidth=1.5)
        ax.text(x, top * 1.07, f"{label}\n{y:,} reviews", ha="center", va="bottom",
                fontsize=8.5, color=TEXT, linespacing=1.15)

    ax.set_ylim(0, top * 1.32)
    ax.set_xlim(game["month"].iloc[0] - pd.Timedelta(days=40), game["month"].iloc[-1] + pd.Timedelta(days=330))
    ax.set_axisbelow(True)
    ax.set_ylabel("Reviews per month")
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:,.0f}")
    ax.set_title(f"{EXAMPLE_NAME}: some big updates bring review spikes, others barely register", pad=26)
    ax.text(0, 1.045, "Monthly Steam reviews (all languages). Orange marks = big updates I picked by hand. "
            "Smaller November bumps line up with Steam's Autumn Sale.",
            transform=ax.transAxes, fontsize=9, color=TEXT_2)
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

    year1 = df[df["months_since_first_review"] == 12]["pct_of_launch"].median()
    ax.set_xlim(1, MONTHS_SHOWN + 10)
    ax.set_axisbelow(True)
    ax.set_xticks(range(0, MONTHS_SHOWN + 1, 12))
    ax.set_xticklabels([f"{m // 12} yr" if m else "Launch" for m in range(0, MONTHS_SHOWN + 1, 12)])
    ax.set_ylim(0, 160)
    ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
    ax.set_ylabel("Reviews vs first 3 months")
    ax.set_title(f"A typical game is down to {year1:.0f}% of its launch review pace after one year",
                 pad=40)
    ax.text(0, 1.03, "Median game, monthly reviews as a % of its first 3 months (games first reviewed 2014 or later, "
            "with 5+ years of reviews). "
            "\nThis natural decline is why an update can't be judged by a simple before/after.",
            transform=ax.transAxes, fontsize=9, color=TEXT_2)
    ax.tick_params(axis="both", length=0)
    fig.tight_layout()
    fig.savefig(FIGURES / "review_decay.png")
    plt.close(fig)


def main():
    FIGURES.mkdir(parents=True, exist_ok=True)
    panel = pd.read_csv(DATA / "monthly_reviews.csv")
    games = pd.read_csv(DATA / "study_games.csv")
    example_timeline(panel)
    review_decay(panel, games)
    print(f"Saved figures to {FIGURES}")


if __name__ == "__main__":
    main()
