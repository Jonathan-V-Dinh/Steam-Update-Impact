-- Confirm the load matches the CSVs and the data has the shape the analysis expects.
-- Each query's result is written underneath it after running.

-- Row counts per table
SELECT 'games' AS table_name, COUNT(*) AS row_count FROM steam.games
UNION ALL SELECT 'announcements', COUNT(*) FROM steam.announcements
UNION ALL SELECT 'announcement_text', COUNT(*) FROM steam.announcement_text
UNION ALL SELECT 'monthly_reviews', COUNT(*) FROM steam.monthly_reviews;
-- games 2,336 / announcements 350,433 / announcement_text 350,433 / monthly_reviews 201,405

-- Every game should have review months and announcements
SELECT
    COUNT(*) FILTER (WHERE NOT EXISTS (
        SELECT 1 FROM steam.monthly_reviews AS m WHERE m.appid = g.appid
    )) AS games_without_reviews,
    COUNT(*) FILTER (WHERE NOT EXISTS (
        SELECT 1 FROM steam.announcements AS a WHERE a.appid = g.appid
    )) AS games_without_announcements
FROM steam.games AS g;
-- 0 games without reviews, 0 games without announcements

-- No gaps: each game should have exactly one row per month from its first to last month
SELECT COUNT(*) AS games_with_gaps
FROM (
    SELECT appid
    FROM steam.monthly_reviews
    GROUP BY appid
    HAVING COUNT(*) <> (
        (EXTRACT(YEAR FROM AGE(MAX(month), MIN(month))) * 12
         + EXTRACT(MONTH FROM AGE(MAX(month), MIN(month))) + 1)
    )
) AS gaps;
-- 0 games with gaps (the collector filled every zero-review month)

-- Steam's own total vs the count used to pick games
-- total_reviews is built from the monthly rows, so it can't be checked against them. The selection-time count is the
-- independent number. Large gaps mean the screening count was one language only.
SELECT
    COUNT(*) AS games,
    COUNT(*) FILTER (WHERE total_reviews >= 2 * screening_reviews) AS steam_count_2x_higher,
    COUNT(*) FILTER (WHERE total_reviews * 2 <= screening_reviews) AS steam_count_2x_lower,
    ROUND((PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY total_reviews::numeric / screening_reviews))::numeric, 2)
        AS median_ratio
FROM steam.games;
-- 2,336 games: Steam's total is at least twice the screening count for 678, never half or less,
-- median ratio 1.50. No game was picked on a count bigger than Steam's own

-- Impossible values
SELECT
    COUNT(*) FILTER (WHERE reviews <> reviews_up + reviews_down) AS bad_sums,
    COUNT(*) FILTER (WHERE reviews_up < 0 OR reviews_down < 0) AS negative_counts,
    COUNT(*) FILTER (WHERE share_positive NOT BETWEEN 0 AND 1) AS bad_shares
FROM steam.monthly_reviews;
-- 0 bad sums, 0 negative counts, 0 shares outside 0 to 1

-- Study games by size and price model
SELECT
    size_bucket,
    COUNT(*) AS games,
    COUNT(*) FILTER (WHERE is_free) AS free_to_play,
    MIN(total_reviews) AS min_reviews,
    MAX(total_reviews) AS max_reviews
FROM steam.games
GROUP BY size_bucket
ORDER BY MIN(total_reviews);
-- 2k to 5k: 928 games (150 free) / 5k to 10k: 503 (107) / 10k to 25k: 438 (77)
-- 25k to 50k: 239 (48) / 50k to 100k: 130 (29) / 100k to 200k: 98 (17). 428 free to play in all

-- How the update flag breaks down
SELECT
    COUNT(*) AS announcements,
    COUNT(*) FILTER (WHERE is_update) AS updates,
    COUNT(*) FILTER (WHERE is_update AND NOT tagged_patchnotes) AS updates_steam_did_not_tag,
    COUNT(*) FILTER (WHERE is_update AND mentions_major) AS big_words_in_first_1000_chars,
    COUNT(*) FILTER (WHERE is_update AND mentions_discount) AS updates_mentioning_discount
FROM steam.announcements;
-- 350,433 announcements, 167,725 flagged as updates: 92,474 without Steam's patch notes tag,
-- 26,922 with big words near the top, 5,242 mentioning a discount

-- Updates and events from src/classify_updates.py should all match an announcement
SELECT
    (SELECT COUNT(*) FROM steam.updates) AS updates,
    (SELECT COUNT(*) FROM steam.updates WHERE is_major) AS major_updates,
    (SELECT COUNT(*) FROM steam.major_update_events) AS events,
    (SELECT COUNT(*) FROM steam.major_update_events WHERE usable) AS usable_events,
    (SELECT COUNT(*) FROM steam.updates AS u JOIN steam.announcements AS a USING (gid)
     WHERE NOT a.is_update) AS updates_not_flagged_as_update;
-- 166,743 updates, 7,259 major, 5,988 events, 1,541 usable, 0 not flagged as an update.
-- The other 982 flagged updates were posted in Dec 2026, after the review panel ends

-- Announcement dates should fall in a sensible range
SELECT MIN(posted_at) AS first_post, MAX(posted_at) AS last_post
FROM steam.announcements;
-- 2008-10-14 to 2026-12-21. Posts after 2026-11 have no review month yet, the panel ends there

-- Major-update months with no review month, which the game_months view leaves out
-- (major posts made before a game's first review)
SELECT COUNT(*) AS events_without_review_month
FROM steam.major_update_events AS e
LEFT JOIN steam.monthly_reviews AS m USING (appid, month)
WHERE m.appid IS NULL;
-- 72 events in 56 games, all before the game's first review month, none of them usable
