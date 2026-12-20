-- Build the game-month table the event study runs on: one row per game per month with
-- its reviews and what the developer posted that month.
-- A view, so it always reflects the current tables. Steam-wide sales are marked here
-- because they lift every game's reviews in the same months (risk 2 in the README).

CREATE OR REPLACE VIEW steam.game_months AS
WITH monthly_posts AS (
    SELECT
        appid,
        DATE_TRUNC('month', posted_at)::date AS month,
        COUNT(*) AS posts,
        COUNT(*) FILTER (WHERE is_update) AS updates,
        COUNT(*) FILTER (WHERE is_update AND mentions_major) AS major_word_updates,
        COUNT(*) FILTER (WHERE mentions_discount) AS discount_posts,
        COALESCE(SUM(n_words) FILTER (WHERE is_update), 0) AS update_words
    FROM steam.announcements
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
    COALESCE(p.major_word_updates, 0) AS major_word_updates,
    COALESCE(p.discount_posts, 0) AS discount_posts,
    COALESCE(p.update_words, 0) AS update_words,
    -- Steam's seasonal sales: Summer (late Jun - early Jul), Autumn (late Nov),
    -- Winter (late Dec - early Jan). Spring sales are shorter and vary, so left out.
    EXTRACT(MONTH FROM m.month) IN (6, 7, 11, 12, 1) AS steam_sale_month,
    g.is_free,
    g.size_bucket
FROM steam.monthly_reviews AS m
JOIN steam.games AS g USING (appid)
LEFT JOIN monthly_posts AS p USING (appid, month);
