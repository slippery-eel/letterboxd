#!/usr/bin/env python3
"""
SQLite helpers for the Letterboxd UI.
"""

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).parent / "letterboxd.db"


def init_db(path: Path = DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS movies (
            input_url           TEXT PRIMARY KEY,
            movie_name          TEXT,
            letterboxd_url      TEXT,
            my_rating           REAL,
            average_rating      REAL,
            rating_difference   REAL,
            rating_count        INTEGER,
            review_count        INTEGER,
            my_rating_synced_at TEXT,
            avg_scraped_at      TEXT,
            scrape_status       TEXT DEFAULT 'pending',
            error_message       TEXT
        )
    """)
    conn.commit()
    return conn


def upsert_movies(conn: sqlite3.Connection, rows: list[dict]):
    """Insert or update user ratings. Preserves existing avg data."""
    now = datetime.now(timezone.utc).isoformat()
    for row in rows:
        conn.execute("""
            INSERT INTO movies (input_url, movie_name, my_rating, my_rating_synced_at, scrape_status)
            VALUES (:input_url, :movie_name, :my_rating, :synced_at, 'pending')
            ON CONFLICT(input_url) DO UPDATE SET
                movie_name          = excluded.movie_name,
                my_rating           = excluded.my_rating,
                my_rating_synced_at = excluded.my_rating_synced_at,
                rating_difference   = CASE
                    WHEN average_rating IS NOT NULL
                    THEN ROUND(excluded.my_rating - average_rating, 2)
                    ELSE NULL
                END
        """, {
            "input_url": row["letterboxd_url"],
            "movie_name": row["movie_name"],
            "my_rating": float(row["my_rating"]) if row["my_rating"] else None,
            "synced_at": now,
        })
    conn.commit()


def get_pending(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Movies with no average rating yet."""
    return conn.execute("""
        SELECT input_url, movie_name FROM movies
        WHERE avg_scraped_at IS NULL
        ORDER BY movie_name
    """).fetchall()


def update_avg(conn: sqlite3.Connection, input_url: str, data: dict):
    """Write scraped average rating result for one movie."""
    now = datetime.now(timezone.utc).isoformat()
    if data["success"]:
        conn.execute("""
            UPDATE movies SET
                letterboxd_url    = :url,
                average_rating    = :rating,
                rating_difference = ROUND(COALESCE(my_rating, 0) - :rating, 2),
                rating_count      = :rating_count,
                review_count      = :review_count,
                avg_scraped_at    = :now,
                scrape_status     = 'success',
                error_message     = NULL
            WHERE input_url = :input_url
        """, {
            "url": data["url"],
            "rating": data["rating"],
            "rating_count": data["rating_count"],
            "review_count": data["review_count"],
            "now": now,
            "input_url": input_url,
        })
    else:
        conn.execute("""
            UPDATE movies SET
                avg_scraped_at = :now,
                scrape_status  = 'failed',
                error_message  = :error
            WHERE input_url = :input_url
        """, {"now": now, "error": data["error"], "input_url": input_url})
    conn.commit()


def get_all(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("""
        SELECT
            movie_name,
            input_url,
            letterboxd_url,
            my_rating,
            average_rating,
            rating_difference,
            rating_count,
            review_count,
            scrape_status,
            error_message,
            my_rating_synced_at,
            avg_scraped_at
        FROM movies
        ORDER BY movie_name
    """).fetchall()


def last_synced_at(conn: sqlite3.Connection) -> str | None:
    row = conn.execute(
        "SELECT MAX(my_rating_synced_at) as t FROM movies"
    ).fetchone()
    return row["t"] if row else None
