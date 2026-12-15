# Do Game Updates Win Players Back?

## The question
Live game studios constantly decide where to spend limited developer time: fixing bugs and balance, or building new content. Small and mid-size studios usually make that call by instinct.

This project estimates the **causal effect of game updates on player engagement** across Steam titles, and asks:

- Which **types** of updates (bug fixes, balance changes, new content, major expansions) actually bring players back?
- How **big** is the effect, and how **long** does it last?
- Does update **frequency** matter, and is there a point of diminishing returns?
- Does **timing** (Steam sales, holidays, the game's age) change the effect?
- Which kinds of updates **backfire** and trigger negative reviews?

## Data

All data comes from Steam's public endpoints:

| Source | What it provides |
|---|---|
| Steam News API (`ISteamNews/GetNewsForApp`) | Patch notes with dates, titles, full text, and tags |
| Steam review histogram | Monthly positive/negative review counts over each game's lifetime |

Review counts are used as a proxy for player engagement.

## Planned approach

1. Select a sample of long-running Steam games that update regularly
2. Collect patch notes and review history, and store them in PostgreSQL
3. Classify each update by type, size, frequency, and timing
4. Estimate update effects with an event study (staggered difference-in-differences), comparing each game against its expected baseline
5. Test robustness with placebo tests and alternative specifications
6. Build an interactive dashboard for exploring expected update effects

## Project structure

```
steam_update_impact/
├── data/raw/          # downloaded data (not tracked in git)
├── data/processed/    # cleaned data (not tracked in git)
├── sql/               # database schema and queries
├── src/               # data collection and processing scripts
├── notebooks/         # analysis
├── reports/figures/   # charts
└── dashboard/         # interactive app
```

## Tools

Python, pandas, PostgreSQL, statsmodels
