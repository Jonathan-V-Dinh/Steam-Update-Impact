-- Create the tables the Python collectors feed into.
-- One schema (steam) keeps the project separate from anything else in the database.
-- Tables are dropped and rebuilt so a reload always matches the CSVs in data/processed.

CREATE SCHEMA IF NOT EXISTS steam;

DROP VIEW IF EXISTS steam.game_months;
DROP TABLE IF EXISTS steam.major_update_events;
DROP TABLE IF EXISTS steam.updates;
DROP TABLE IF EXISTS steam.monthly_reviews;
DROP TABLE IF EXISTS steam.announcement_text;
DROP TABLE IF EXISTS steam.announcements;
DROP TABLE IF EXISTS steam.games;

-- One row per study game (2,336 games with 2,000-200,000 all-language reviews)
CREATE TABLE steam.games (
    appid               INTEGER PRIMARY KEY,
    name                TEXT NOT NULL,
    developers          TEXT,           -- pipe separated, e.g. 'Offworld|Joint Venture'
    publishers          TEXT,
    genres              TEXT,
    is_free             BOOLEAN NOT NULL,
    release_date        DATE,           -- Steam store date; for games that left Early Access it's the 1.0 date
    first_review_month  DATE NOT NULL,  -- first month with a review; selection uses this, not release_date
    total_reviews       INTEGER NOT NULL,  -- Steam's own count, all languages, through 2026-11
    size_bucket         TEXT NOT NULL,
    screening_reviews   INTEGER,        -- count used during selection (sometimes one language only)
    steamspy_reviews    INTEGER,
    search_reviews      INTEGER,
    in_steamspy         BOOLEAN,
    in_search           BOOLEAN,
    owners              TEXT,           -- SteamSpy owner range, e.g. '1,000,000 .. 2,000,000'
    n_announcements     INTEGER,
    n_patch_notes       INTEGER,        -- posts Steam tagged 'patchnotes'
    first_patch_note    DATE,
    last_patch_note     DATE,
    price_usd           NUMERIC(7, 2)   -- full US price when the store page was saved (Dec 2026); NULL if free or unlisted
);

-- One row per Steam announcement. Update flags come from src/collect_patch_notes.py
CREATE TABLE steam.announcements (
    gid                 TEXT PRIMARY KEY,
    appid               INTEGER NOT NULL REFERENCES steam.games (appid),
    posted_at           TIMESTAMP NOT NULL,  -- UTC
    title               TEXT,
    author              TEXT,
    url                 TEXT,
    tags                TEXT,
    tagged_patchnotes   BOOLEAN NOT NULL,
    title_says_update   BOOLEAN NOT NULL,
    n_change_lines      INTEGER NOT NULL,  -- lines starting with Fixed/Added/Changed/...
    preannounce_title   BOOLEAN NOT NULL,  -- "next patch", "coming", "dev update"... with no real change list
    is_update           BOOLEAN NOT NULL,  -- (tag OR title OR 3+ change lines) AND NOT preannounce_title
    n_words             INTEGER NOT NULL,
    version             TEXT,              -- version number from the title, e.g. '0.17.14'
    mentions_major      BOOLEAN NOT NULL,  -- big-update words (expansion, new map, 1.0, ...)
    mentions_discount   BOOLEAN NOT NULL   -- sale, % off, free weekend, ...
);

-- Full post text lives in its own table so everyday queries on announcements stay fast
CREATE TABLE steam.announcement_text (
    gid                 TEXT PRIMARY KEY REFERENCES steam.announcements (gid),
    body                TEXT
);

-- One row per game per month, from the first review through 2026-11. Months with no
-- reviews are included as zeros.
CREATE TABLE steam.monthly_reviews (
    appid                       INTEGER NOT NULL REFERENCES steam.games (appid),
    month                       DATE NOT NULL,     -- first day of the month
    reviews_up                  INTEGER NOT NULL,
    reviews_down                INTEGER NOT NULL,
    reviews                     INTEGER NOT NULL,
    share_positive              NUMERIC(5, 4),     -- NULL when a month has no reviews
    months_since_first_review   INTEGER NOT NULL,
    is_first_month              BOOLEAN NOT NULL,  -- usually a partial month
    negative_spike              BOOLEAN NOT NULL,  -- review bomb or real backlash, checked both ways later
    PRIMARY KEY (appid, month)
);

-- One row per update post, with its type from src/classify_updates.py.
-- is_major is the definition the event study uses (checked by hand in notebook 02).
CREATE TABLE steam.updates (
    gid                 TEXT PRIMARY KEY REFERENCES steam.announcements (gid),
    appid               INTEGER NOT NULL REFERENCES steam.games (appid),
    posted_at           TIMESTAMP NOT NULL,  -- UTC
    update_type         TEXT NOT NULL,     -- major / content / balance / bug fix
    is_major            BOOLEAN NOT NULL,
    major_title         BOOLEAN NOT NULL,  -- big-update words, or a DLC that is out now
    major_version       BOOLEAN NOT NULL,  -- new round major version, e.g. 1.9 -> 2.0
    long_post           BOOLEAN NOT NULL,  -- 1,500+ words, 4x the game's median, 5+ Added lines
    hotfix_title        BOOLEAN NOT NULL,
    test_branch         BOOLEAN NOT NULL,
    is_dlc              BOOLEAN NOT NULL,  -- paid DLC or expansion release
    is_launch           BOOLEAN NOT NULL,  -- 1.0 or leaving Early Access
    size_vs_game        NUMERIC,           -- words / the game's median update post
    n_fix_lines         INTEGER NOT NULL,
    n_add_lines         INTEGER NOT NULL,
    n_balance_lines     INTEGER NOT NULL
);

-- One row per game-month with a major update: the events for the event study.
-- usable = no other major update within 6 months and reviews for the whole window.
CREATE TABLE steam.major_update_events (
    appid                   INTEGER NOT NULL REFERENCES steam.games (appid),
    month                   DATE NOT NULL,
    first_posted_at         TIMESTAMP NOT NULL,  -- UTC
    gid                     TEXT NOT NULL REFERENCES steam.announcements (gid),  -- first major post
    title                   TEXT,
    n_major_posts           INTEGER NOT NULL,
    is_dlc                  BOOLEAN NOT NULL,
    is_launch               BOOLEAN NOT NULL,
    post_mentions_sale      BOOLEAN NOT NULL,  -- the update post itself talks about a sale
    discount_nearby         BOOLEAN NOT NULL,  -- another sale post within 14 days
    posted_day              INTEGER NOT NULL,
    late_in_month           BOOLEAN NOT NULL,  -- posted on the 16th or later
    months_since_last_major INTEGER,
    months_to_next_major    INTEGER,
    clean_window            BOOLEAN NOT NULL,  -- no other major update within 6 months
    major_in_year_before    BOOLEAN NOT NULL,  -- another major update 7 to 12 months before
    months_before           INTEGER NOT NULL,  -- also the game's age, from its first review month
    months_after            INTEGER NOT NULL,
    enough_history          BOOLEAN NOT NULL,
    age_known               BOOLEAN NOT NULL,  -- first reviewed 2014 or later, so first review = launch
    before_store_release    BOOLEAN NOT NULL,  -- during Early Access
    steam_sale_month        BOOLEAN NOT NULL,
    negative_spike          BOOLEAN NOT NULL,
    is_free                 BOOLEAN NOT NULL,
    usable                  BOOLEAN NOT NULL,
    PRIMARY KEY (appid, month)
);

CREATE INDEX announcements_game_time ON steam.announcements (appid, posted_at);
CREATE INDEX announcements_updates ON steam.announcements (appid, posted_at) WHERE is_update;
