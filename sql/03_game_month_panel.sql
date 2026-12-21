-- Build the game-month table the event study runs on: one row per game per month with
-- its reviews and what the developer posted that month.
-- A view, so it always reflects the current tables. Major updates come from
-- steam.updates (src/classify_updates.py), the definition checked in notebook 02.

-- Dropped first so the file can be rerun on its own after columns change
DROP VIEW IF EXISTS steam.game_months;
CREATE VIEW steam.game_months AS
WITH monthly_posts AS (
    SELECT
        appid,
        DATE_TRUNC('month', posted_at)::date AS month,
        COUNT(*) AS posts,
        COUNT(*) FILTER (WHERE is_update) AS updates,
        COUNT(*) FILTER (WHERE mentions_discount) AS discount_posts,
        COALESCE(SUM(n_words) FILTER (WHERE is_update), 0) AS update_words
    FROM steam.announcements
    GROUP BY appid, DATE_TRUNC('month', posted_at)::date
),
monthly_types AS (
    SELECT
        appid,
        DATE_TRUNC('month', posted_at)::date AS month,
        COUNT(*) FILTER (WHERE is_major) AS major_updates,
        COUNT(*) FILTER (WHERE update_type = 'content') AS content_updates
    FROM steam.updates
    GROUP BY appid, DATE_TRUNC('month', posted_at)::date
)
SELECT
    m.appid,
    m.month,
    m.months_since_first_review,
    m.reviews,
    m.reviews_up,
    m.reviews_down,
    m.share_positive,
    m.is_first_month,
    m.negative_spike,
    COALESCE(p.posts, 0) AS posts,
    COALESCE(p.updates, 0) AS updates,
    COALESCE(t.major_updates, 0) AS major_updates,
    COALESCE(t.content_updates, 0) AS content_updates,
    e.usable AS usable_event,              -- NULL when the month has no major update
    COALESCE(p.discount_posts, 0) AS discount_posts,
    COALESCE(p.update_words, 0) AS update_words,
    -- Steam's seasonal sales: Summer (late Jun to early Jul), Autumn (late Nov),
    -- Winter (late Dec to early Jan). Spring sales are shorter and vary, so left out.
    -- These months are 41% of all game-months, so the analysis uses calendar-month
    -- effects; this flag is for description only.
    EXTRACT(MONTH FROM m.month) IN (6, 7, 11, 12, 1) AS steam_sale_month,
    g.is_free,
    g.size_bucket
FROM steam.monthly_reviews AS m
JOIN steam.games AS g USING (appid)
LEFT JOIN monthly_posts AS p USING (appid, month)
LEFT JOIN monthly_types AS t USING (appid, month)
LEFT JOIN steam.major_update_events AS e USING (appid, month);
