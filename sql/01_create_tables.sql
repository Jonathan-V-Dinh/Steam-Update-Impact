-- Create the tables the Python collectors feed into.
-- One schema (steam) keeps the project separate from anything else in the database.
-- Tables are dropped and rebuilt so a reload always matches the CSVs in data/processed.

CREATE SCHEMA IF NOT EXISTS steam;

DROP TABLE IF EXISTS steam.monthly_reviews;
DROP TABLE IF EXISTS steam.announcement_text;
DROP TABLE IF EXISTS steam.announcements;
DROP TABLE IF EXISTS steam.games;

-- One row per study game (1,534 games with 2,000-200,000 all-language reviews)
CREATE TABLE steam.games (
    appid               INTEGER PRIMARY KEY,
    name                TEXT NOT NULL,
    developers          TEXT,           -- pipe separated, e.g. 'Offworld|Joint Venture'
    publishers          TEXT,
    genres              TEXT,
    is_free             BOOLEAN NOT NULL,
    release_date        DATE,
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
    last_patch_note     DATE
);

-- One row per Steam announcement. Update flags come from src/collect_patch_notes.py
CREATE TABLE steam.announcements (
    gid                 TEXT PRIMARY KEY,
    appid               INTEGER NOT NULL REFERENCES steam.games (appid),
    posted_at           TIMESTAMP NOT NULL,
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

CREATE INDEX announcements_game_time ON steam.announcements (appid, posted_at);
CREATE INDEX announcements_updates ON steam.announcements (appid, posted_at) WHERE is_update;
