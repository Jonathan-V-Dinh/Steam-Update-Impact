-- Confirm the load matches the CSVs and the data has the shape the analysis expects.
-- Each query's result is written underneath it after running.

-- Row counts per table
SELECT 'games' AS table_name, COUNT(*) AS row_count FROM steam.games
UNION ALL SELECT 'announcements', COUNT(*) FROM steam.announcements
UNION ALL SELECT 'announcement_text', COUNT(*) FROM steam.announcement_text
UNION ALL SELECT 'monthly_reviews', COUNT(*) FROM steam.monthly_reviews;
-- games 1,534 / announcements 256,989 / announcement_text 256,989 / monthly_reviews 137,391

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

-- Monthly totals should add up to each game's total_reviews
SELECT COUNT(*) AS games_where_totals_disagree
FROM steam.games AS g
JOIN (
    SELECT appid, SUM(reviews) AS summed
    FROM steam.monthly_reviews
    GROUP BY appid
) AS m USING (appid)
WHERE m.summed <> g.total_reviews;
-- 0 games disagree

-- Impossible values
SELECT
    COUNT(*) FILTER (WHERE reviews <> reviews_up + reviews_down) AS bad_sums,
    COUNT(*) FILTER (WHERE reviews_up < 0 OR reviews_down < 0) AS negative_counts,
    COUNT(*) FILTER (WHERE share_positive NOT BETWEEN 0 AND 1) AS bad_shares
FROM steam.monthly_reviews;
-- 0 bad sums, 0 negative counts, 0 shares outside 0-1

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

-- How the update flag breaks down
SELECT
    COUNT(*) AS announcements,
    COUNT(*) FILTER (WHERE is_update) AS updates,
    COUNT(*) FILTER (WHERE is_update AND NOT tagged_patchnotes) AS updates_steam_did_not_tag,
    COUNT(*) FILTER (WHERE is_update AND mentions_major) AS major_word_updates,
    COUNT(*) FILTER (WHERE is_update AND mentions_discount) AS updates_mentioning_discount
FROM steam.announcements;
-- 256,989 announcements, 118,146 updates (46%)
-- 68,085 updates Steam did not tag, 19,587 use big-update words, 6,260 mention a discount

-- Announcement dates should fall in a sensible range
SELECT MIN(posted_at) AS first_post, MAX(posted_at) AS last_post
FROM steam.announcements;
-- 2008-10-14 to 2026-12-19. Posts after 2026-11 have no review month yet; the panel ends there
