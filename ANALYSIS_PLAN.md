# Steam Update Impact: Analysis Plan

The point of this file is to lock in how I'm testing this before I look at any results, so I can't tweak things later to get a better looking answer. The first version was committed before I wrote the test code (commit 41f3e54). Anything that changed after that is listed under **What changed after the first plan**, with the reason. Once everything is done I'll move this into the README.

## Business Question
Small studios put a lot of time into big free updates, and the hope is usually that it brings new people into the game. Steam only lets each account review a game once, so if a game suddenly gets more reviews, that's mostly new players and not old ones coming back.

I'm treating each major update like the treatment group in an A/B test, and games that didn't update at the same time as the control.

**Do big free updates actually bring in new players, how long does it last, and is it worth it in extra sales?**

## Brief Summary
Yes, major free updates bring in new players, but it's a small, short burst. Over the update month and the 5 months after, games got **6.2% more new reviews per month** than games that didn't update (95% CI **2.0% to 10.6%**, p = 0.004). Comparing each update game to control games like it, which is what the plan says to do when the balance check fails, gives about **+10%**, and **+8% to +10%** whatever baseline month is used. Almost all of it comes right away: **+33%** in the update month, **+8%** the month after, and gone by month 3.

The first run of this test said +12.8%, but games were picked by today's review count, which let in small games that only made the study because their update worked. Fixing that (and catching more 1.0 launches) brought it down to the numbers above. % positive didn't detectably change. 1.0 launches bring **+64%**, paid DLC **+13.9%**, and big bug fix rounds **+5.4%** (not significant).

For a typical paid game ($19.99, about 169 reviews a month) that's about **70 extra reviews, 2,100 extra sales and $33,200** for the studio at full price and 30 sales per review, or about **0.4 months of the game's usual sales**. For most small games that won't pay for a few months of a team's time on its own. Full results are in `notebooks/03_event_study.ipynb`.

## Dataset
Data comes from Steam's public APIs: the News API for every announcement, the review histogram for monthly reviews, and SteamSpy + Steam search to find games. More detail in the README.

- 2,336 games with 2,000 to 200,000 reviews (428 free to play)
- 303,306 announcements, 144,036 of them are updates through November 2026 (and 982 more from December 2026, after the review data ends)
- 201,405 months of reviews across all the games, up to November 2026

How I picked the games:

| Step | Games left |
|---|---|
| Every game from SteamSpy and Steam search | 74,477 |
| 500 to 200,000 reviews when I screened them | 12,033 |
| 5+ patch notes | 5,478 |
| 2,000 to 200,000 reviews on Steam's own count | 2,790 |
| First review in December 2024 or earlier | 2,336 |

- I screened from 500 reviews even though the study starts at 2,000, because the screening counts are often way too low. **693** of the final games screened under 2,000
- Every game needs its first review by December 2024 so there's at least 2 years of reviews. I use the first review month instead of Steam's release date, since for games that were in Early Access Steam's release date is the 1.0 date and that would have thrown out good games
- Some games have every announcement twice under two different ids (same second, same title). The repeats are removed, keeping the copy with Steam's patch notes tag (47,127 posts)

## Methodology/Work

### Why test this?
A big update can take a small team months. People say updates bring players back, but if it only gets current owners to play again, the studio doesn't sell any more copies. So it's worth knowing if updates actually bring in new players before a studio plans around that.

### Not a real A/B test
Studios decide when they update, nobody randomly assigned it. A studio might push an update right when the game is already growing or already dying, which would mess with the comparison. Because of that I added two extra checks (a balance check and an A/A test, both below) that you wouldn't need with real randomization.

There's also a measurement problem. The rules I wrote to find major updates are right about 69% of the time and only catch about 26% of them (from labeled checks, see `notebooks/02_major_update_check.ipynb`). So some of my "treatment" games didn't really get a major update, which pulls the effect toward 0, and some control games did, which mostly adds noise.

50 of the updates in the main test were also labeled one by one (picked with a fixed seed by `src/sample_event_check.py`, labels in `data/checks/event_check.csv`). **36 of 50 (72%)** were real major updates, 95% CI 58% to 83%. The misses were mostly routine patches, cosmetic or merch posts, and 2 posts written before the update came out, which puts the update in the wrong month. 2 of the real ones were a 1.0 launch and a paid expansion that my rules didn't catch. These labels were done by Claude (an AI model) reading each post, not by me or a second person, and 5 of them were close calls.

### Hypothesis

- **H₀:** A major free update has no effect on how many new reviews a game gets per month
- **H₁:** A major free update changes how many new reviews a game gets per month

### Metrics

- **Primary:** New reviews per month in the 6 months after the update vs. the game's normal level before it. I use the log of reviews so the result is a percent change, otherwise the huge games would drown out the small ones.
- **Secondary:** % of positive reviews in those months; how many months the bump lasts; players online *(Steam only shows the current player count. I started saving it 4 times a day in December 2026, but that's too recent to use here)*
- **Guardrail:** % positive reviews shouldn't go down. A bad update can bring in a bunch of negative reviews, and if I only looked at review count it would look like a win. Refunds, wishlists and uninstalls would be good guardrails too, but only the studio can see those.

### Unit of Treatment
Unit = one game in one month.

- **Treatment:** games that put out their first free major update that month
- **Control:** games in the same month that didn't have a major update anywhere from 6 months before to 6 months after

Comparing games in the same month means things like Steam sales or the holidays hit both groups the same.

Which updates count for the main test:
- Only each game's first major update that has no other major update within 6 months on either side, and the game needs at least 6 months of reviews before and after
- The 6 months before can't include the game's first month of reviews, since that month is usually only part of a month
- No 1.0 launches or paid DLC. A 1.0 launch usually comes with press and front page features so it's a different kind of thing, and DLC reviews mostly go on the DLC's own page. Both get tested on their own instead. A major update in the month a game left Early Access counts as a 1.0 launch even if the title doesn't say 1.0
- If the update was posted on the 16th or later, I count it as starting the next month, since otherwise most of that month happened before the update
- *(added after the plan)* The game, and every control game, needs **2,000 reviews by the baseline month**, so what happened after the update can't decide which games are in the study

That gives **486 games** (371 paid, 115 free to play). The plan as written had 715.

### Which Statistical Test?

- **Primary:** Stacked event study, which is basically a difference in differences done for each update and then combined. Each update game gets lined up with its control games from 6 months before to 5 months after. Regression on log(reviews + 1) with a fixed effect for each game and each calendar month, standard errors clustered by game. α = 0.05, two tailed, with a 95% CI.
  - The baseline is 2 months before the update. I skip the month right before because about half the updates were posted late in that month (the 16th or later rule above).
  - The main number is the average effect over the update month and the 5 months after it.
- **Secondary:**
  - Same model but with % positive reviews as the outcome, weighted by review count so a month with 5 reviews can't swing it
  - Same model on 1.0 launches (165) and paid DLC (119), first one per game
  - Same model on big bug fix / balance updates (138 games, first one per game). These are bug fix or balance posts with 1,500+ words that are at least 4x longer than the game's normal update post, with no major update within 6 months. This one matters because it's the actual decision a studio makes: new content or a big round of fixes.

How to read the result: an effect of 0.10 on the log scale is about 10.5% more reviews per month. I'll also turn that into extra reviews per month for a typical game.

### MDE / Power Analysis
I can't change the sample size, but I can check how small of an effect it's able to catch. I took 96,648 game months that had no major update within a year, looked at how much reviews normally move between 2 months before and the 6 months after (after removing the calendar month), and got SD = 0.414 on the log scale. With 80% power:

| Test | Games | α | Smallest increase it can catch |
|---|---|---|---|
| Main test | 486 | 0.05 | 5.4% more reviews per month |
| 1.0 launches | 165 | 0.05 | 9.5% |
| Paid DLC | 119 | 0.05 | 11.2% |
| Big bug fix / balance | 138 | 0.05 | 10.4% |
| Paid segment | 371 | 0.00625 | 8.0% |
| Free to play segment | 115 | 0.00625 | 14.8% |
| Smallest segment (50,000 to 200,000 reviews) | 31 | 0.00625 | 30.5% |

With the noise the main test actually had, it could reliably catch about **6.0%**, a bit worse than planned. Since only about 72% of the updates in the main test are actually major, a real major update would need to bring in around **8%** more reviews for the main test to find it. The segments are a lot smaller, so they can only catch big effects. If a segment isn't significant, that doesn't mean the update did nothing for those games.

### Balance Check
With real randomization you'd run an SRM check to make sure the split worked. Here the closest thing is making sure the update games and control games looked similar before the update: size (reviews by the baseline month), % free to play, how old the game is, and average reviews per month in months 6 to 2 before. If any of these is off by more than 0.1 (standardized difference), I'll add it as a control.

**Result:** 3 of 4 were off. Update games were much younger (**40 vs 63 months**, standardized difference −0.70), getting more reviews before (0.60), and a bit bigger (0.16). Free to play was fine (0.06). Adding them as controls gives **+10.1%** (95% CI 5.7% to 14.7%).

### A/A Test
Two ways to check the test isn't finding things that aren't there:

1. **Fake update dates:** pick random games that didn't have a major update around then, in the same months as the real updates, and run them through the same comparison (the simple per update version, which gives the same answer as the regression). A game can get picked more than once. I first tried using each game only once, but that kept picking younger games, since older games qualify in more months and get used up. Do this 200 times. Since nothing actually happened, only around 10 of the 200 should come out significant at α = 0.05. If way more do, something's wrong with the test.
2. **Before the update:** update games and control games should be moving the same way before the update happens. I'll test that months 3 to 6 before the update are all 0 (α = 0.05). When I looked at the raw numbers earlier, reviews were dropping a little before updates, so this might fail. If it does, I'll rerun it accounting for each game's own trend before the update, show both results, and be upfront that the main result is weaker.

**Result:** 10 of 200 fake runs were significant, and the spread of the fake effects (0.0182) matched the standard error the fake runs reported (0.0190). A known +0.10 bump added to fake updates came back as 0.0999. The before-update test passed (**p = 0.18**), but the update games were sliding a little before the update, so the answer depends on which month is the baseline (+6.2% against 2 months before, +1.0% against the average of 3 to 6 months before). That slide goes away once they're compared to control games like them (p = 0.82), and that version stays at +7.7% to +10.1% whatever the baseline.

### Primary Test: New Reviews per Month
**Reject H₀.** +6.2% new reviews per month (95% CI 2.0% to 10.6%), z = 2.89, p = 0.004. Also bigger than all 200 fake update runs.

| Months from update | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| New reviews vs control games | **+33.3%** | **+8.0%** | +2.9% | −1.8% | −1.6% | +0.2% |

![Event study](reports/figures/event_study.png)

The month before the update is +13%, but that's all updates posted on the 16th or later (+26%). Updates posted earlier in the month show −1.3%, so there's no sign of players showing up early.

### Secondary Tests

| Test | Updates | Effect | 95% CI | p |
|---|---|---|---|---|
| % positive reviews (guardrail) | 486 | −0.6 points | −2.2 to +1.0 | 0.45 |
| 1.0 launches | 165 | **+64%** | 50% to 79% | < 0.0001 |
| Paid DLC | 119 | **+13.9%** | 5.4% to 23.0% | 0.001 |
| Big bug fix / balance | 138 | +5.4% | −0.8% to +11.9% | 0.09 |

### Segmentation
Rerunning the main test in 8 groups with a Bonferroni correction (α = 0.05 / 8 = 0.00625). Size is the game's review count at the baseline month, and game age is counted at the month the update counts from. The last column (added after the plan) tests each group against all the other updates.

| Segment | Games | Effect | p | Significant at 0.00625 | vs the rest p |
|---|---|---|---|---|---|
| Free to play | 114 | +0.8% | 0.87 | No | 0.19 |
| Paid | 371 | **+7.9%** | 0.0008 | Yes | 0.19 |
| 2,000 to 10,000 reviews | 297 | **+8.7%** | 0.002 | Yes | 0.16 |
| 10,000 to 50,000 reviews | 157 | +4.2% | 0.28 | No | 0.54 |
| 50,000 to 200,000 reviews | 31 | −6.7% | 0.23 | No | 0.03 |
| Update during Early Access | 71 | **+17.7%** | 0.006 | Yes | 0.06 |
| Game under 2 years old | 160 | −2.0% | 0.55 | No | 0.005 |
| Game 2+ years old | 325 | **+10.5%** | 0.0001 | Yes | 0.005 |

Older games got more than younger ones, and that gap is real. Part of it is probably the slide before the update, which hits young games harder. Free to play came out about 0, but its interval is wide (−12% to +15%) and it isn't different from paid.

### Robustness Checks
Making sure the result doesn't only show up because of one choice I made:
- Use all 760 free major updates (544 games), not just each game's first
- Drop updates that had a sale post within 14 days (67 of the 486)
- Drop updates that had another major update 7 to 12 months before, since it could still be affecting the baseline (leaves 385)
- Drop updates where there was a review bomb in the 6 months before (leaves 476). Review bombs after the update stay in, because that's part of what the update caused
- Count every update from the month it was posted, without the 16th or later rule (478)
- Only compare each update game to control games that are like it: same size group, both free or both paid, and both under 2 years old or both older

**Result:** all of them land between **+4.5% and +13.5%**, every one significant at 0.05. The weakest are dropping sale posts (+4.5%, p = 0.04) and dropping a major update the year before (+5.1%, p = 0.04). Matched controls give +10.2%.

![All results](reports/figures/all_results.png)

### Exploratory, not tests
These are things I want to look at to understand the result better, but they aren't part of the test. I won't call anything here significant or base the recommendation on it.

- **Does a bigger update bring more?** Split the updates by how many "Added" or "New" lines the post has: none listed (usually because the post is written as paragraphs), 1 to 5, and 6 or more. Then run the main model on each group
- **How long does it last?** Follow updates out to 11 months after instead of 5. Only updates with no other major update in that time count, against control games that stay clean the whole time
- **What goes with a bigger bump?** Take each update's own effect and regress it on things about the update: post length, added lines, game size, game age, free to play, Early Access, a major update in the year before, a sale post nearby, and October to December. One update's effect on its own is noisy and none of these were randomized, so this only shows what goes together

**What came out:** no added lines listed **+0.9%**, 1 to 5 **+7.3%**, 6 or more **+9.6%**. Following 354 updates for a year, every month from 3 on is between −4% and +2% and none are significant, so nothing lasts. In the regression, bigger games got less (−5.9% per standard deviation of size) and older games got more (+6.0% per standard deviation of age), with R² = 0.06.

### Added after the plan
These came up after seeing the results, so they're extra and not part of the test:
- **Sample fix:** the plan as written gives +10.3%, but the effect falls from +30.5% for games under 1,000 reviews before the update to +1.0% for games over 10,000. Fake updates in games that later grew past 2,000 show +3.8% from nothing, which is selection, not an update effect
- **Baseline choice:** the main test gives +6.2%, +3.0% or +1.0% depending on the baseline month. The balance adjusted version gives +10.1%, +7.9% or +7.7%
- **Randomization check:** the real effect is bigger than all 200 fake runs (the biggest was 5.3%), p = 0.005
- **Label check split:** the 24 real major updates in the main test averaged +4.6%, the 9 that weren't averaged −16.2% (p = 0.18, too few to say much)
- **Content vs fixes:** major updates and big bug fix updates came out about the same (p = 0.83)
- **Sales:** on the adjusted version, updates with a sale post nearby got +21.8% and ones without got +8.3%
- **Total reviews:** counting every review the same, so big games count for more, the effect is +1.8% and not significant. The bump is mostly a small and mid size game thing
- **Over time:** +3.2% for 2013 to 2019, +6.7% for 2020 to 2022, +7.1% for 2023 to 2026, no sign it's fading
- **Spread:** 57% of updates beat their controls, median **+5.9%**, and dropping the top and bottom 5% gives +6.5%

## Business Recommendation

### ROI
Steam doesn't share sales numbers, so devs usually estimate them by multiplying reviews by a "sales per review" number (the Boxleiter method). Most estimates land somewhere between 20 and 60, and it's been dropping over the years, closer to 30 for newer games.

- Extra reviews = what each game actually got after its update × the share the update added (if it added 7.9%, the game would have had 7.9% fewer without it)
- Extra sales = extra reviews × sales per review
- Studio revenue = extra sales × price × 70% (Steam keeps 30%)
- Prices are each game's full US price from its store page. The median paid game in the main test is **$19.99**. Free to play games just get the review numbers since there's no price

For a typical paid game in the main test (**$19.99**, about **169 reviews a month** before the update), the +7.9% paid effect is about **70 extra reviews** over 6 months.

| Sales per review | Extra sales per update | Studio revenue | Revenue range (95% CI) | At half price |
|---|---|---|---|---|
| 20 | 1,391 | **$22,200** | $9,400 to $34,400 | $11,100 |
| 30 | 2,087 | **$33,200** | $14,000 to $51,600 | $16,600 |
| 50 | 3,478 | **$55,400** | $23,400 to $86,000 | $27,700 |

Each column is a median over games, so revenue isn't exactly sales × $19.99 × 70%. This is revenue, not profit, and it's at full price.

**Rule of thumb:** one major update brought in about **0.4 months' worth** of a game's usual reviews, so roughly 0.4 months of its usual sales. A 3 person team for 3 months (about $54,000) only pays back in new sales if the game was already bringing the studio about $135,000 a month.

### Recommendation
A major update brings in some new players, but for most small games that's not enough to justify it by itself.

- **Don't count on new sales to pay for the update.** About 0.4 months of usual sales is a few people's time at most. The case for an update has to come from the players who already own the game, which this study doesn't measure
- **Use the update month.** Basically all the extra reviews come in the update month and the one after, and updates with a sale post nearby got a lot more. So a sale, a DLC, or a sequel's wishlist page should go live then (a suggestion that fits the data, not something I tested)
- **Old games aren't too late.** Games 2+ years old got +10.5%, more than younger games
- **The 1.0 launch is the big moment.** Leaving Early Access brought +64%, though that also comes with press and Steam's front page
- *(exploratory)* Updates that list more new things went with bigger bumps (+9.6% for 6+ vs +0.9% for none)

## Limitations
- Not randomized. Studios choose when to update. The balance check and A/A test help but can't fully fix that
- The update rules are 69% accurate (72% in the main test) and catch about 26% of major updates, so the effect of a real major update is probably bigger than what I find (about +8.7% on the plan's test, with a wide range)
- Update games were younger and more active than the controls, and the plain test depends on the baseline month because of it. The adjusted version fixes what I can measure, but not things like how much a studio spent on marketing
- Games are in the study because of their review count today. Requiring 2,000 reviews before the update fixes most of that, but games that later passed 200,000 still aren't here
- Some updates came with a sale or discount that only shows on the store page, so the sale check only catches news posts
- Games whose first review came after December 2024 aren't in here, so the newest games are missing
- Prices are today's full price. Some games were cheaper or on sale when the update came out
- Reviews only show new players who actually write one. Returning players don't show up at all
- The 50 labels came from an AI model (Claude), with no second person checking them
- Sales per review is a rough estimate, not real sales

## What changed after the first plan
Before running the real test:
- Screened games down to 500 reviews instead of 2,000, and picked games by their first review month instead of Steam's release date (commit 65a7285). That took the main test from 527 to 732 updates at the time
- Fake updates can now pick the same game more than once (commit 0d7c6a3), because picking each game once skewed them toward younger games. This came from the A/A test, not the real updates
- Split the update size question by value instead of equal thirds (commit 0d7c6a3), because 230 updates tied at 0 added lines
- Added matched controls and the Exploratory section (commit 9bbb53d)
- Labeled 50 main test updates (commit ddbfb1f)
- Pulled prices from the store pages

After the first run of the test, from a review of the results and the code:
- **Sample fix:** games, update and control alike, need 2,000 reviews by the baseline month, and game size is measured at that month instead of today. The first run used today's count, which includes the outcome. The plan as written is still shown in the notebook next to the corrected result
- **Wider 1.0 rule:** also catches "1.0.0", "1.00", "Full Version", and any major update in the month a game left Early Access. The first run had 11 launches the rules missed in the main test
- **Repeated posts removed:** 47,127 announcements were the same post twice, which made some updates count as their own nearby sale post
- **No game is its own control:** a big bug fix or fake update game could be in its own control group, since those aren't major updates
- **Balance check uses months 6 to 2 before,** not 6 to 1, since month 1 before is partly after the update for late posts
- **Extra reviews and ROI** are built from what each game actually got after the update, instead of from its level before
