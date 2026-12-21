# Do Major Updates Bring Steam Games New Players?

## The question
Small and mid-size live game studios constantly decide where to spend limited developer time: fixing bugs, or building big new content. They usually make that call by instinct.

**Do major updates bring a Steam game more reviews, and better ones, than it would have had otherwise? How many, and for how long?**

Reviews are the outcome because Steam's API only gives a game's current player count, with no history to look back on. Steam allows one review per account, so a lapsed player who comes back for an update can't add a new one. Monthly review volume therefore tracks **new players** (people buying or trying the game), and the share of positive reviews tracks how those players feel about it. It does not measure whether old players return.

The project is in progress. The data pipeline and update labels are built and checked; the event study, and so the actual answer, is next.

## Data

| Source | What it provides |
|---|---|
| SteamSpy and Steam store search | Candidate games and their review counts, for picking the sample |
| Steam News API (`ISteamNews/GetNewsForApp`) | Every announcement with date, title, full text and tags (257k posts) |
| Steam review histogram | Monthly positive and negative reviews over each game's life, all languages |
| `ISteamUserStats/GetNumberOfCurrentPlayers` | Players online, collected 4 times a day since December 2026 on GitHub Actions |

The player counts only start in December 2026, so they can't measure past updates. They're there to check how closely reviews track players, and to measure updates from now on.

## The sample

| Step | Games |
|---|---|
| SteamSpy and Steam search, combined | 74,477 |
| 2,000 to 200,000 reviews at screening | 3,532 |
| 5+ posts Steam tagged as patch notes | 1,945 |
| A game (not DLC or software) with a known release date | 1,943 |
| Released before 2024-12-15, so 2+ years of history | 1,546 |
| Still 2,000 to 200,000 on Steam's own all-language count | **1,534** (290 free-to-play) |

The review range is about **how many people a game reaches**, not studio size. About 150 games (10%) come from large publishers such as Paradox, Ubisoft, Square Enix and Valve. The study's appids are in `data/daily/games.csv`.

Two selection limits the analysis has to work around:
- Games are picked on their review count **today**, which is also the outcome. A game whose updates pushed it past 200,000 reviews is left out, and so is one that never reached 2,000.
- Steam's release date is the **1.0 date** for games that left Early Access. So a game with years of Early Access history that reached 1.0 after 2024-12-15 was left out, while games still in Early Access were kept.

## Pipeline

| Step | File | What it does |
|---|---|---|
| 1 | `src/select_games.py` | Picks the games |
| 2 | `src/collect_patch_notes.py` | Downloads every announcement and flags which ones are updates |
| 3 | `src/collect_reviews.py` | Builds the monthly review panel (137,391 game-months) and flags negative review spikes |
| 4 | `src/classify_updates.py` | Types each update (major, content, balance, bug fix) and builds the list of major-update events |
| 5 | `src/load_postgres.py` + `sql/01` to `03` | Loads everything into PostgreSQL, runs load checks, builds the `steam.game_months` view |
| 6 | `src/plot_reviews.py` | Draws the figures below |
| | `src/collect_daily.py` | Player and review snapshots (runs on GitHub Actions, saved to the `daily-data` branch) |

## How accurate the update labels are

I read and judged 500 posts to check the rules (one rater, with AI help). Each estimate comes from a sample that wasn't used to write the rules. Later fixes from outside reviews were scored on those same samples. Each checked post is weighted by how many posts it stands for, and the ranges are 95% bootstrap intervals.

| Label | Precision: flagged posts that are right | Recall: real ones the rules catch | Notebook |
|---|---|---|---|
| Is this post an update? | **90%** (82 to 98) | **87%** (78 to 95) | `notebooks/01_update_flag_check.ipynb` |
| Is this update major? | **69%** (56 to 81) | **26%** (18 to 40) | `notebooks/02_major_update_check.ipynb` |

The update flag is solid. The major-update label is not: about 2 in 3 flagged major updates are real, but the rules find only about 1 in 4 major updates, because many are named updates with no "big update" words in the title ("Combat Update II now live!"). That recall counts only posts the update flag kept, so across all announcements it is lower still. False hits pull the measured effect toward zero, and missed updates make the comparison windows less clean. Fixing recall is the next thing before the event study.

**1,084 major-update events** in 685 games have no other detected major update within 6 months and a full 6 months of reviews on both sides. Of those, 836 also have no detected major update 7 to 12 months before, whose effect could still be in the baseline.

## Early findings

![Medieval Dynasty review history](reports/figures/example_game_reviews.png)

On one game, the rules catch the 1.0 release and the Heir and Crossplay updates, but miss the Co-op update, the biggest spike since launch. They also count a balance pass that added a few features, a borderline call. Some big updates bring a spike in reviews and others barely register.

![Review decay](reports/figures/review_decay.png)

Games lose reviews naturally as they age. A typical paid game gets about **half** its launch review pace from year 1 to year 3, then slides to **42%** by year 5. Free-to-play games drop to **40%** after a year and keep falling to **23%**. That's why an update can't be judged by a simple before and after.

## Next steps
1. Write the analysis plan before running the event study: outcomes, windows, how 1.0 launches, paid DLC, sales and late-month updates are handled, and results in reviews gained per month and how long the bump lasts
2. Event study comparing each game with its own expected path, plus the same study on large bug fix and balance updates, so the comparison matches the real choice studios face
3. Robustness checks: free-to-play only, games still in Early Access, dropping review spikes **before** the update (never after, since backlash is part of the effect), placebo dates

## Reproducing

Python 3.14 and PostgreSQL 18.

```
pip install -r requirements.txt
python src/select_games.py
python src/collect_patch_notes.py
python src/collect_reviews.py
python src/classify_updates.py
python src/load_postgres.py      # asks for your Postgres password, never saves it
python src/plot_reviews.py
```

Raw and processed data aren't in the repo (about 750 MB together). The scripts rebuild them in a few hours of rate-limited downloads, and each one caches what it downloads so a rerun is fast. The notebooks read the processed CSVs, so run the scripts first; `ipykernel` is included for opening them in Jupyter or VS Code. Steam's data keeps changing, so a fresh download on another day will differ slightly. Selection dates are fixed in the scripts (`RELEASED_BEFORE = 2024-12-15`, panel ends 2026-11).
