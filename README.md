# Do Major Updates Bring Steam Games New Players?

**[Try the interactive Tableau dashboard](https://public.tableau.com/app/profile/jonathan.dinh6231/viz/SteamUpdateImpact/SteamUpdateImpact)**

## Business Question
Small studios can spend months on a big free update, usually hoping it brings new people into the game. If it only gets current owners to play again, the studio doesn't sell any more copies.

Steam doesn't share sales, but it only lets each account review a game once. So if a game suddenly gets more reviews, that's mostly new players and not old ones coming back.

**Do big free updates actually bring in new players, how long does it last, and is it worth it in extra sales?**

## Brief Summary
Yes, but it's a small, short burst. Games got **6.2% more new reviews per month** over the 6 months from a major update than games that didn't update (95% CI 2.0% to 10.6%, p = 0.004). Compared only to games like them, it's about **+10%**.

Almost all of it comes right away: **+33%** in the update month, **+8%** the month after, and gone by month 3.

For a typical $20 paid game that's roughly **$33,000** in extra revenue, or about **0.4 months of its usual sales**. That usually won't pay for a few months of a team's time.

**Recommendation:** Don't count on new sales to pay for a big update. Make them for the players you already have, and put a sale or DLC in the update month, since that's when the new players show up.

![Event study](reports/figures/event_study.png)

## Dataset
Everything comes from Steam's public APIs, plus SteamSpy to help find games.

| Source | What I used it for |
|---|---|
| SteamSpy and Steam store search | Finding games and their review counts |
| Steam News API | Every announcement with its date, title and full text (303,306 posts) |
| Steam review histogram | Positive and negative reviews per month for each game (201,405 months) |
| Steam current players API | Players online, saved 4 times a day since December 2026 with GitHub Actions *(too recent to use here)* |

How I picked the games:

| Step | Games left |
|---|---|
| Every game from SteamSpy and Steam search | 74,477 |
| 500 to 200,000 reviews when I screened them | 12,033 |
| 5+ patch notes | 5,478 |
| 2,000 to 200,000 reviews on Steam's own count | 2,790 |
| First review in December 2024 or earlier | **2,336** (428 free to play) |

I left out giant games like CS2 on purpose, since they already have huge player bases who come back no matter what.

## Methodology/Work
I set this up like an A/B test and wrote the plan before running it. The full plan, every result, and everything that changed along the way is in [ANALYSIS_PLAN.md](ANALYSIS_PLAN.md).

### Finding the major updates
Steam doesn't label which updates are major, so I wrote rules that use the title, version number and length of each post. That gave 144,036 updates, and 6,688 of them are major.

To see how good the rules are, 500 posts were read and labeled one by one. Claude (an AI model) did the labeling, not a person. The numbers below come from posts that weren't used to write the rules.

| Label | When the rules say yes, how often they're right | How many of the real ones they catch |
|---|---|---|
| Is this post an update? | **90%** (82% to 98%) | **89%** (81% to 98%) |
| Is this update major? | **69%** (56% to 81%) | **26%** (18% to 41%) |

The rules miss a lot of major updates, because many just have a name and nothing in the title saying they're big. In this example they catch the 1.0 release but miss Co-op, the biggest spike since launch.

![Medieval Dynasty review history](reports/figures/example_game_reviews.png)

### Why not just compare before and after?
Games lose reviews as they get older no matter what. A typical paid game is down to about half its launch pace after a year. So every update game has to be compared to other games in the same months.

![Review decay](reports/figures/review_decay.png)

### Hypothesis

- **H₀:** A major free update has no effect on how many new reviews a game gets per month
- **H₁:** A major free update changes how many new reviews a game gets per month

### Metrics

- **Primary:** New reviews per month, in the update month and the 5 months after
- **Secondary:** How long the bump lasts
- **Guardrail:** % of positive reviews shouldn't go down. *(Refunds and wishlists would be good ones too, but only the studio can see those)*

### Treatment and Control

- **Treatment:** 486 games, each with its first major free update that has no other major update within 6 months. 1.0 launches and paid DLC are tested separately. *(One had too few control games, so 485 are in the regression)*
- **Control:** games in the same month with no major update from 6 months before to 6 months after
- Both need 2,000 reviews before the update

### Which Statistical Test?
A stacked event study, which is a difference in differences done for each update and then combined. It's a regression on log(reviews + 1) with a fixed effect for each game and month, and standard errors clustered by game. α = 0.05, two tailed.

With 486 games, the smallest increase it can reliably catch is about **6%** (80% power).

### Is the test working?
Studios choose when to update, so this isn't a real randomized test. I checked it a few ways:

| Check | Result |
|---|---|
| **A/A test:** 200 runs with fake update dates | 10 came out significant, exactly what α = 0.05 should give |
| **Known effect:** add a fake 0.10 bump and try to find it | Found 0.0999 |
| **Before the update:** were both groups moving the same way? | Passed (p = 0.18), but update games were sliding a little |
| **Balance check:** did both groups look alike? | No, update games were younger (40 vs 63 months), more active and a bit bigger |

Because the balance check failed, I also ran it with those differences controlled for. That gives **+10.1%** (95% CI 5.7% to 14.7%), and the slide before the update goes away.

### Primary Test: New Reviews per Month
**+6.2%, z = 2.89, p = 0.004**, reject H₀. It was also bigger than all 200 fake update runs.

The plain version depends on which month I compare to. It's +6.2% against 2 months before, which was the plan, but only +1.0% (not significant) against the average of 3 to 6 months before. The controlled version stays between **+7.7% and +10.1%**, so about 10% is my best estimate and 6.2% is the safer number.

### Secondary Tests

| Test | Updates | Effect | 95% CI | p |
|---|---|---|---|---|
| 1.0 launches | 165 | **+64%** | 50% to 79% | < 0.0001 |
| Paid DLC | 119 | **+13.9%** | 5.4% to 23.0% | 0.001 |
| Big bug fix / balance updates | 138 | +5.4% | −0.8% to 11.9% | 0.09 |
| % positive reviews (guardrail) | 486 | −0.6 points | −2.2 to 1.0 | 0.45 |

I also followed 354 updates for almost a full year, and nothing was left after month 3.

### Segmentation
Retested in 8 groups with a Bonferroni correction (α = 0.00625).

| Segment | Games | Effect | Significant? |
|---|---|---|---|
| Free to play | 114 | +0.8% | No |
| Paid | 371 | **+7.9%** | Yes |
| 2,000 to 10,000 reviews | 297 | **+8.7%** | Yes |
| 10,000 to 50,000 reviews | 157 | +4.2% | No |
| 50,000 to 200,000 reviews | 31 | −6.7% | No |
| Update during Early Access | 71 | **+17.7%** | Yes |
| Game under 2 years old | 160 | −2.0% | No |
| Game 2+ years old | 325 | **+10.5%** | Yes |

Older games got more than younger ones, and that difference holds up when I test it directly (p = 0.005). Part of it is probably that younger games were already sliding faster. Free to play has a wide range (99.4% CI −12% to +15%), so I can't say updates don't work there.

### The mistake I caught
My first run said **+12.8%**, and it was too high. I had picked games by their review count today, but today's count includes the reviews the update brought in. So small games whose updates worked made it into the study, and ones whose updates flopped didn't.

I tested this with fake updates, where nothing really happened. Games that grew past 2,000 reviews later still showed **+3.8%**. Now every game needs 2,000 reviews **before** the update. I also fixed some 1.0 launches that were being counted as normal updates, which brought the result down too.

## Business Recommendation

### ROI Summary
Devs usually estimate sales by multiplying reviews by a "sales per review" number. Most estimates are between 20 and 60, and closer to 30 for newer games. Steam keeps 30% of each sale.

For a typical paid game in the test ($19.99, about 169 reviews a month), an update brings in about **70 extra reviews**:

| Sales per review | Extra sales | Studio revenue | 95% CI | At half price |
|---|---|---|---|---|
| 20 | 1,391 | $22,200 | $9,400 to $34,400 | $11,100 |
| 30 | 2,087 | **$33,200** | $14,000 to $51,600 | $16,600 |
| 50 | 3,478 | $55,400 | $23,400 to $86,000 | $27,700 |

This is revenue, not profit. As an example, a 3 person team for 3 months costs around $54,000 (assuming $6,000 a month each). To make that back from new sales alone, the game would already need to bring in about $135,000 a month.

### Recommendation
1. **Don't count on new sales to pay for a big update.** The reason to make one has to be the players who already own the game, which this data can't measure.
2. **Use the update month.** The new players come in that month and the one after, so that's when a sale or DLC should go live. Updates near a sale post got a bigger bump, but I didn't test that on its own.
3. **It's not too late for older games.** Games 2+ years old got +10.5%.
4. **Treat the 1.0 launch as the big moment.** It brought +64%, though launches also get press and front page features.

## Limitations
- Not randomized. The checks help, but they can't rule out things like a studio also spending more on marketing that month
- Only about 7 in 10 of the "major" updates really are major, so the effect of a real one is probably a bit bigger than what I found
- The labels were done by an AI model, with no person checking them
- Reviews only count new players who write one, and don't show returning players at all
- Sales per review is a rough estimate, and prices are today's full price
- Games that started after 2024 or have over 200,000 reviews aren't included

## Files

| File | What it does |
|---|---|
| `src/select_games.py` | Picks the games |
| `src/collect_patch_notes.py` | Downloads every announcement and flags the updates |
| `src/collect_reviews.py` | Builds the monthly review counts |
| `src/classify_updates.py` | Finds the major updates |
| `src/load_postgres.py`, `sql/` | Loads everything into PostgreSQL and checks it |
| `src/plot_reviews.py` | Draws the review history charts |
| `src/event_study.py` | All the functions for the test |
| `src/sample_event_check.py` | Picks the 50 test updates that got labeled |
| `src/collect_daily.py` | Saves player counts and reviews on GitHub Actions |
| `notebooks/01_update_flag_check.ipynb`, `02_major_update_check.ipynb` | How accurate the update rules are |
| `notebooks/03_event_study.ipynb` | The full test, with every check and chart |
| `reports/event_study_results.csv` | Main results in one table |
| `tableau/Steam Update Impact.twbx` | The Tableau dashboard |

## Tech Stack
- Python (pandas, NumPy, matplotlib) for collecting the data and running the test
- PostgreSQL for storage and checks
- GitHub Actions for the daily snapshots
- Tableau Public for the dashboard

## Running It
Needs Python 3.14 and PostgreSQL 18.

```
pip install -r requirements.txt
python src/select_games.py
python src/collect_patch_notes.py
python src/collect_reviews.py
python src/classify_updates.py
python src/load_postgres.py      # asks for your Postgres password, never saves it
python src/plot_reviews.py
```

Then open `notebooks/03_event_study.ipynb`.

### Small Note
The raw and processed data are excluded from git because they're too large. The scripts download it all again, which takes a few hours, and the numbers will be a little different since Steam's data keeps changing.
