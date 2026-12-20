"""Load the processed CSVs into PostgreSQL, build the views and run the load checks."""
import os
import re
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
    for col in ["screening_reviews", "steamspy_reviews", "search_reviews"]:
        games[col] = games[col].astype("Int64")
    copy_rows(conn, "games", games)

    # Announcements and reviews were collected for all 1,546 eligible games;
    # keep only the 1,534 that passed the size rule on Steam's own counts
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


def run_checks(conn):
    """Run each query in 02_validate_load.sql and print its result."""
    text = (SQL / "02_validate_load.sql").read_text(encoding="utf-8")
    for statement in text.split(";"):
        lines = [l for l in statement.strip().splitlines() if l.strip()]
        query = "\n".join(l for l in lines if not l.lstrip().startswith("--"))
        if not query:
            continue
        comments = [l.lstrip("- ") for l in lines if l.lstrip().startswith("--")]
        title = comments[-1] if comments else ""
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
