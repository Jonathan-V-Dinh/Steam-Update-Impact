# Steam Update Impact: Analysis Plan

The point of this file is to lock in how I'm testing this before I look at any results, so I can't tweak things later to get a better looking answer. Once everything is done I'll move this into the README.

## Business Question
Small studios put a lot of time into big free updates, and the hope is usually that it brings new people into the game. Steam only lets each account review a game once, so if a game suddenly gets more reviews, that's mostly new players and not old ones coming back.

I'm treating each major update like the treatment group in an A/B test, and games that didn't update at the same time as the control.

**Do big free updates actually bring in new players, how long does it last, and is it worth it in extra sales?**

## Brief Summary
Will fill this in once the tests are done.

## Dataset
Data comes from Steam's public APIs: the News API for every announcement, the review histogram for monthly reviews, and SteamSpy + Steam search to find games. More detail in the README.

- 2,336 games with 2,000 to 200,000 reviews (428 free to play)
- 350,433 announcements, 166,743 of them are updates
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

## Methodology/Work

### Why test this?
A big update can take a small team months. People say updates bring players back, but if it only gets current owners to play again, the studio doesn't sell any more copies. So it's worth knowing if updates actually bring in new players before a studio plans around that.

### Not a real A/B test
Studios decide when they update, nobody randomly assigned it. A studio might push an update right when the game is already growing or already dying, which would mess with the comparison. Because of that I added two extra checks (a balance check and an A/A test, both below) that you wouldn't need with real randomization.

There's also a measurement problem. The rules I wrote to find major updates are right about 69% of the time and only catch about 26% of them (from hand checking, see `notebooks/02_major_update_check.ipynb`). So some of my "treatment" games didn't really get a major update, and some control games did. That makes the two groups look more alike than they really are, so whatever effect I find is probably smaller than the real one.

I also hand checked 50 of the 732 updates in the main test itself (picked with a fixed seed by `src/sample_event_check.py`, labels in `data/checks/event_check.csv`). **36 of 50 (72%)** were real major updates, 95% CI 58% to 83%. The misses were mostly routine patches, cosmetic or merch posts, and 2 posts written before the update came out, which puts the update in the wrong month. 2 of the real ones were a 1.0 launch and a paid expansion that my rules didn't catch, so they ended up in the main test instead of their own tests. Claude read and labeled these posts, and 5 of them were close calls.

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
- No 1.0 launches or paid DLC. A 1.0 launch usually comes with press and front page features so it's a different kind of thing, and DLC reviews mostly go on the DLC's own page. Both get tested on their own instead
- If the update was posted on the 16th or later, I count it as starting the next month, since otherwise most of that month happened before the update

That gives **732 games** (570 paid, 162 free to play).

### Which Statistical Test?

- **Primary:** Stacked event study, which is basically a difference in differences done for each update and then combined. Each update game gets lined up with its control games from 6 months before to 5 months after. Regression on log(reviews + 1) with a fixed effect for each game and each calendar month, standard errors clustered by game. α = 0.05, two tailed, with a 95% CI.
  - The baseline is 2 months before the update. I skip the month right before because studios usually hype updates ahead of time, and because about half the updates were posted late in that month (the 16th or later rule above).
  - The main number is the average effect over the update month and the 5 months after it.
- **Secondary:**
  - Same model but with % positive reviews as the outcome, weighted by review count so a month with 5 reviews can't swing it
  - Same model on 1.0 launches (252) and paid DLC (163), first one per game
  - Same model on big bug fix / balance updates (165 games, first one per game). These are bug fix or balance posts with 1,500+ words that are at least 4x longer than the game's normal update post, with no major update within 6 months. This one matters because it's the actual decision a studio makes: new content or a big round of fixes.

How to read the result: an effect of 0.10 on the log scale is about 10.5% more reviews per month. I'll also turn that into extra reviews per month for a typical game.

### MDE / Power Analysis
I can't change the sample size, but I can check how small of an effect it's able to catch. I took 124,177 game months that had no major update within a year, looked at how much reviews normally move between 2 months before and the 6 months after (after removing the calendar month), and got SD = 0.452 on the log scale. With 80% power:

| Test | Games | α | Smallest increase it can catch |
|---|---|---|---|
| Main test | 732 | 0.05 | 4.8% more reviews per month |
| 1.0 launches | 252 | 0.05 | 8.3% |
| Paid DLC | 163 | 0.05 | 10.4% |
| Big bug fix / balance | 165 | 0.05 | 10.4% |
| Paid segment | 570 | 0.00625 | 7.0% |
| Free to play segment | 162 | 0.00625 | 13.5% |
| Smallest segment (50,000 to 200,000 reviews) | 96 | 0.00625 | 17.9% |

Since only about 72% of the updates in the main test are actually major (hand check above), a real major update would need to bring in around **7%** more reviews for the main test to find it. The segments are a lot smaller, so they can only catch big effects. If a segment isn't significant, that doesn't mean the update did nothing for those games.

### Balance Check
With real randomization you'd run an SRM check to make sure the split worked. Here the closest thing is making sure the update games and control games looked similar before the update: size, % free to play, how old the game is, and average reviews per month in the 6 months before. If any of these is off by more than 0.1 (standardized difference), I'll add it as a control.

### A/A Test
Two ways to check the test isn't finding things that aren't there:

1. **Fake update dates:** pick random games that didn't have a major update around then, in the same months as the real updates, and run the exact same test. A game can get picked more than once. I first tried using each game only once, but that kept picking younger games, since older games qualify in more months and get used up. Do this 200 times. Since nothing actually happened, only around 10 of the 200 should come out significant at α = 0.05. If way more do, something's wrong with the test.
2. **Before the update:** update games and control games should be moving the same way before the update happens. I'll test that months 3 to 6 before the update are all 0 (α = 0.05). When I looked at the raw numbers earlier, reviews were dropping a little before updates, so this might fail. If it does, I'll rerun it accounting for each game's own trend before the update, show both results, and be upfront that the main result is weaker.

### Primary Test: New Reviews per Month
Results go here once it's run.

### Secondary Tests
Results go here.

### Segmentation
Rerunning the main test in 8 groups with a Bonferroni correction (α = 0.05 / 8 = 0.00625). Size uses Steam's own review count, and game age is counted at the month the update counts from.

| Segment | Games |
|---|---|
| Free to play | 162 |
| Paid | 570 |
| 2,000 to 10,000 reviews | 389 |
| 10,000 to 50,000 reviews | 247 |
| 50,000 to 200,000 reviews | 96 |
| Update during Early Access | 143 |
| Game under 2 years old | 326 |
| Game 2+ years old | 406 |

Free to play games are the cleanest group since they can't be discounted, so a bump there isn't just a sale.

### Robustness Checks
Making sure the result doesn't only show up because of one choice I made:
- Use all 1,065 free major updates (735 games), not just each game's first
- Drop updates that had a sale post within 14 days (88 of the 732)
- Drop updates that had another major update 7 to 12 months before, since it could still be affecting the baseline (leaves 592)
- Drop updates where there was a review bomb in the 6 months before (leaves 723). Review bombs after the update stay in, because that's part of what the update caused
- Count every update from the month it was posted, without the 16th or later rule (717)
- Only compare each update game to control games that are like it: same size group, both free or both paid, and both under 2 years old or both older

### Exploratory, not tests
These are things I want to look at to understand the result better, but they aren't part of the test. I won't call anything here significant or base the recommendation on it.

- **Does a bigger update bring more?** Split the 732 updates by how many "Added" or "New" lines the post has: none listed (230 of them, usually because the post is written as paragraphs), 1 to 5, and 6 or more. Then run the main model on each group
- **How long does it last?** Follow updates out to 11 months after instead of 5. Only updates with no other major update in that time count (554 of them), against control games that stay clean the whole time
- **What goes with a bigger bump?** Take each update's own effect and regress it on things about the update: post length, added lines, game size, game age, free to play, Early Access, a major update in the year before, a sale post nearby, and October to December. One update's effect on its own is noisy and none of these were randomized, so this only shows what goes together

## Business Recommendation

### ROI
Steam doesn't share sales numbers, so devs usually estimate them by multiplying reviews by a "sales per review" number (the Boxleiter method). Most estimates land somewhere between 20 and 60, and it's been dropping over the years, closer to 30 for newer games.

- Extra sales = extra reviews × sales per review
- Studio revenue = extra sales × price × 70% (Steam keeps 30%)
- Prices are each game's full US price from its store page. The median paid game in the main test is **$19.99**. Free to play games just get the review numbers since there's no price

| Sales per review | Extra sales per update | Studio revenue |
|---|---|---|
| 20 | | |
| 30 | | |
| 50 | | |

This is revenue, not profit. I don't know what each update cost to make, so the table shows what the update brought in, and a studio could compare that to what they spent on it.

### Recommendation
Will write this after the results.

## Limitations
- Not randomized. Studios choose when to update. The balance check and A/A test help but can't fully fix that
- The update rules are 69% accurate and catch about 26% of major updates, so the real effect is probably bigger than what I find
- I picked games by their review count today, which is the same thing I'm measuring
- Games whose first review came after December 2024 aren't in here, so the newest games are missing
- Prices are today's full price. Some games were cheaper or on sale when the update came out
- Reviews only show new players who actually write one. Returning players don't show up at all
- I'm the only one who hand checked the update labels (with AI help), there's no second person
- Sales per review is a rough estimate, not real sales

## Before Running the Test
Done:
- Hand checked 50 of the 732 updates: 36 were real major updates (72%)
- Screened games down to 500 reviews instead of 2,000, and picked games by their first review month instead of Steam's release date. That took the main test from 527 to 732 updates
- Pulled prices from the store pages
