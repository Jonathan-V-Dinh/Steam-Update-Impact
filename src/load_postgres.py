"""Load the processed CSVs into PostgreSQL, build the views and run the load checks."""
import os
from getpass import getpass
from pathlib import Path

import pandas as pd
import psycopg
from psycopg import sql

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "processed"
SQL = ROOT / "sql"

DATABASE = "steam_update_impact"
# Connection settings come from the standard Postgres environment variables when set;
# the password is asked for at run time so it is never saved in the project
SETTINGS = {
    "host": os.environ.get("PGHOST", "localhost"),
    "port": os.environ.get("PGPORT", "5432"),
    "user": os.environ.get("PGUSER", "postgres"),
}


def connect(dbname, password):
    return psycopg.connect(dbname=dbname, password=password, **SETTINGS)


def create_database(password):
    with connect("postgres", password) as conn:
        conn.autocommit = True  # CREATE DATABASE can't run inside a transaction
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", [DATABASE]).fetchone()
        if not exists:
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(DATABASE)))
            print(f"Created database {DATABASE}")


def copy_rows(conn, table, df):
    """Bulk load a DataFrame with COPY, turning NaN into NULL."""
    df = df.astype(object).where(df.notna(), None)
    columns = sql.SQL(", ").join(map(sql.Identifier, df.columns))
    query = sql.SQL("COPY steam.{} ({}) FROM STDIN").format(sql.Identifier(table), columns)
    with conn.cursor().copy(query) as copy:
        for row in df.itertuples(index=False):
            copy.write_row(row)
    print(f"  {table}: {len(df):,} rows")


def load_tables(conn):
    games = pd.read_csv(DATA / "study_games.csv").rename(columns={
        "total_reviews": "screening_reviews",
        "histogram_reviews": "total_reviews",
        "histogram_bucket": "size_bucket",
    })
    games = games.drop(columns="screening_bucket")
    games["first_review_month"] = games["first_review_month"] + "-01"
    for col in ["screening_reviews", "steamspy_reviews", "search_reviews"]:
        games[col] = games[col].astype("Int64")
    copy_rows(conn, "games", games)

    # Selection already applies the size rule on Steam's own counts, so this should keep
    # every game; it stays as a guard in case the files get out of step
    study = set(games["appid"])
    posts = pd.read_csv(DATA / "announcements.csv", dtype={"gid": str, "version": str})
    posts = posts[posts["appid"].isin(study)].rename(columns={"date": "posted_at"})
    copy_rows(conn, "announcements", posts)

    text = pd.read_csv(DATA / "announcement_text.csv.gz", dtype={"gid": str})
    text = text[text["gid"].isin(set(posts["gid"]))].rename(columns={"text": "body"})
    copy_rows(conn, "announcement_text", text[["gid", "body"]])

    reviews = pd.read_csv(DATA / "monthly_reviews.csv").drop(columns="rollup_type")
    reviews["month"] = reviews["month"] + "-01"
    copy_rows(conn, "monthly_reviews", reviews)

    updates = pd.read_csv(DATA / "updates.csv", dtype={"gid": str}).rename(columns={"date": "posted_at"})
    copy_rows(conn, "updates", updates[["gid", "appid", "posted_at", "update_type", "is_major", "major_title",
                                        "major_version", "long_post", "hotfix_title", "test_branch", "is_dlc",
                                        "is_launch", "size_vs_game", "n_fix_lines", "n_add_lines",
                                        "n_balance_lines"]])

    events = pd.read_csv(DATA / "major_update_events.csv", dtype={"gid": str})
    events = events.rename(columns={"first_date": "first_posted_at"})
    events["month"] = events["month"] + "-01"
    for col in ["months_since_last_major", "months_to_next_major"]:
        events[col] = events[col].astype("Int64")
    copy_rows(conn, "major_update_events", events)


def split_checks(text):
    """Split the check file into (title, query) pairs; a query ends at a code line ending in ';'."""
    checks, comments, code = [], [], []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            # the title is the comment block right above a query; results under a query end at a blank line
            if not code:
                comments = []
        elif stripped.startswith("--"):
            if not code:
                comments.append(stripped.lstrip("- "))
        else:
            code.append(line)
            if stripped.endswith(";"):
                titles = [c for c in comments if c]
                checks.append((titles[0] if titles else "", "\n".join(code)))
                comments, code = [], []
    return checks


def run_checks(conn):
    """Run each query in 02_validate_load.sql and print its result."""
    text = (SQL / "02_validate_load.sql").read_text(encoding="utf-8")
    for title, query in split_checks(text):
        cur = conn.execute(query)
        result = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
        print(f"\n-- {title}\n{result.to_string(index=False)}")


def main():
    password = os.environ.get("PGPASSWORD") or getpass(f"Postgres password for {SETTINGS['user']}: ")
    create_database(password)
    with connect(DATABASE, password) as conn:
        print("Creating tables")
        conn.execute((SQL / "01_create_tables.sql").read_text(encoding="utf-8"))
        print("Loading data")
        load_tables(conn)
        print("Building views")
        conn.execute((SQL / "03_game_month_panel.sql").read_text(encoding="utf-8"))
        conn.commit()
        print("\nLoad checks (sql/02_validate_load.sql)")
        run_checks(conn)
        rows = conn.execute("SELECT COUNT(*) FROM steam.game_months").fetchone()[0]
        print(f"\nsteam.game_months view: {rows:,} rows")


if __name__ == "__main__":
    main()
