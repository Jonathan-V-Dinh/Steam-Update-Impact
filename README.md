# Do Game Updates Win Players Back?

## The question
Small and mid-size live game studios constantly decide where to spend limited developer time: fixing bugs, or building big new content. They usually make that call by instinct.

**Do major updates bring a Steam game more reviews, and better ones, than it would have had otherwise?**

Reviews are the outcome because Steam has no public history of player counts. Monthly review volume stands in for how many people are playing and buying, and the share of positive reviews stands in for how they feel about the game.

The project is in progress: the data pipeline and update classification are done and checked; the event study is next.

## Data

| Source | What it provides |
|---|---|
| SteamSpy and Steam store search | Candidate games and their review counts, for picking the sample |
| Steam News API (`ISteamNews/GetNewsForApp`) | Every announcement with date, title, full text and tags (257k posts) |
| Steam review histogram | Monthly positive and negative reviews over each game's life, all languages |
| `ISteamUserStats/GetNumberOfCurrentPlayers` | Players online, collected 4 times a day since December 2026 on GitHub Actions |

The player counts only start in December 2026, so they can't measure past updates. They're there to check how well reviews track players, and to measure updates from now on.

## The sample

| Step | Games |
|---|---|
| Steam games with 2,000 to 200,000 reviews at screening, 5+ patch notes, released before 2024-12-15 | 1,546 |
| Still 2,000 to 200,000 on Steam's own all-language count | **1,534** (290 free-to-play) |

The review range is about **how many people a game reaches**, not studio size: a few big-publisher titles are in the range too.

## Pipeline

| Step | File | What it does |
|---|---|---|
| 1 | `src/select_games.py` | Picks the games |
| 2 | `src/collect_patch_notes.py` | Downloads every announcement and flags which ones are updates |
| 3 | `src/collect_reviews.py` | Builds the monthly review panel (137,391 game-months) and flags negative review spikes |
| 4 | `src/classify_updates.py` | Types each update (major, content, balance, bug fix) and builds the list of major-update events |
| 5 | `src/load_postgres.py` + `sql/01` to `03` | Loads everything into PostgreSQL, runs load checks, builds the `steam.game_months` view |
| 6 | `src/plot_reviews.py` | Draws the figures below |
| | `src/collect_daily.py` | Daily player and review snapshots (runs on GitHub Actions, saved to the `daily-data` branch) |

## How accurate the update labels are

I read and judged 500 posts by hand to check the rules, always scoring them on a fresh sample that wasn't used to write the rules.

| Label | Precision | Recall | Notebook |
|---|---|---|---|
| Is this post an update? | **90%** | **87%** | `notebooks/01_update_flag_check.ipynb` |
| Is this update major? | **67%** | **25%** | `notebooks/02_major_update_check.ipynb` |

The update flag is solid. The major-update label is not: the rules find only about 1 in 4 major updates, because many are named updates with no "big update" words in the title ("Combat Update II now live!"). That limits how clean the comparison windows can be, and it's the next thing to fix before the event study.

**1,095 major-update events** in 689 games have no other detected major update within 6 months and a full 6 months of reviews on both sides.

## Early findings

![Medieval Dynasty review history](reports/figures/example_game_reviews.png)

Some big updates bring a spike in reviews and others barely register. The update dates on this chart were picked by hand from the game's announcements.

![Review decay](reports/figures/review_decay.png)

Games lose reviews naturally as they age: a typical game is at **48%** of its launch pace after a year. Paid games level off around **42%**, while free-to-play games keep falling to **23%** by year five. That's why an update can't be judged by a simple before and after.

## Next steps
1. Write the analysis plan before running the event study (outcomes, windows, how 1.0 launches, sales and late-month updates are handled)
2. Event study comparing each game with its own expected path
3. Robustness checks: free-to-play only, with and without review spikes, placebo dates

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

Raw and processed data aren't in the repo. The scripts rebuild them, and each one caches what it downloads so a rerun is fast. Steam's data keeps changing, so a fresh download on another day will differ slightly. Selection dates are fixed in the scripts (`RELEASED_BEFORE = 2024-12-15`, panel ends 2026-11).
