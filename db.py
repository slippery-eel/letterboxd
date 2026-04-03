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
            year                INTEGER,
            letterboxd_url      TEXT,
            my_rating           REAL,
            average_rating      REAL,
            rating_difference   REAL,
            rating_count        INTEGER,
            review_count        INTEGER,
            my_rating_synced_at TEXT,
            avg_scraped_at      TEXT,
            scrape_status       TEXT DEFAULT 'pending',
            error_message       TEXT,
            genres_scraped_at   TEXT
        )
    """)
    # Add columns to existing DBs that predate them
    for col in ("genres_scraped_at TEXT", "year INTEGER"):
        try:
            conn.execute(f"ALTER TABLE movies ADD COLUMN {col}")
        except sqlite3.OperationalError:
            pass

    conn.execute("""
        CREATE TABLE IF NOT EXISTS movie_genres (
            input_url TEXT,
            genre     TEXT,
            PRIMARY KEY (input_url, genre)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS movie_cast (
            input_url TEXT,
            actor     TEXT,
            PRIMARY KEY (input_url, actor)
        )
    """)
    try:
        conn.execute("ALTER TABLE movies ADD COLUMN cast_scraped_at TEXT")
    except sqlite3.OperationalError:
        pass
    conn.execute("""
        CREATE TABLE IF NOT EXISTS movie_directors (
            input_url TEXT,
            director  TEXT,
            PRIMARY KEY (input_url, director)
        )
    """)
    try:
        conn.execute("ALTER TABLE movies ADD COLUMN director_scraped_at TEXT")
    except sqlite3.OperationalError:
        pass
    conn.commit()
    return conn


def upsert_movies(conn: sqlite3.Connection, rows: list[dict]):
    """Insert or update user ratings, and delete any that are no longer in the export."""
    now = datetime.now(timezone.utc).isoformat()
    current_urls = []
    for row in rows:
        url = row["letterboxd_url"]
        current_urls.append(url)
        conn.execute("""
            INSERT INTO movies (input_url, movie_name, year, my_rating, my_rating_synced_at, scrape_status)
            VALUES (:input_url, :movie_name, :year, :my_rating, :synced_at, 'pending')
            ON CONFLICT(input_url) DO UPDATE SET
                movie_name          = excluded.movie_name,
                year                = excluded.year,
                my_rating           = excluded.my_rating,
                my_rating_synced_at = excluded.my_rating_synced_at,
                rating_difference   = CASE
                    WHEN average_rating IS NOT NULL
                    THEN ROUND(excluded.my_rating - average_rating, 2)
                    ELSE NULL
                END
        """, {
            "input_url": url,
            "movie_name": row["movie_name"],
            "year": int(row["year"]) if row.get("year") else None,
            "my_rating": float(row["my_rating"]) if row["my_rating"] else None,
            "synced_at": now,
        })

    # Remove movies that were un-rated (no longer in the export)
    if current_urls:
        placeholders = ",".join("?" * len(current_urls))
        for table in ("movie_genres", "movie_cast", "movie_directors"):
            conn.execute(
                f"DELETE FROM {table} WHERE input_url NOT IN ({placeholders})",
                current_urls,
            )
        conn.execute(
            f"DELETE FROM movies WHERE input_url NOT IN ({placeholders})",
            current_urls,
        )
    conn.commit()


def get_pending(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Movies with no average rating yet."""
    return conn.execute("""
        SELECT input_url, movie_name FROM movies
        WHERE avg_scraped_at IS NULL
        ORDER BY movie_name
    """).fetchall()


def update_avg(conn: sqlite3.Connection, input_url: str, data: dict):
    """Write scraped average rating result (and genres) for one movie."""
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
        upsert_genres(conn, input_url, data.get("genres", []))
        upsert_cast(conn, input_url, data.get("cast", []))
        upsert_directors(conn, input_url, data.get("director", []))
    else:
        conn.execute("""
            UPDATE movies SET
                letterboxd_url = COALESCE(:url, letterboxd_url),
                avg_scraped_at = :now,
                scrape_status  = 'failed',
                error_message  = :error
            WHERE input_url = :input_url
        """, {"url": data.get("url"), "now": now, "error": data["error"], "input_url": input_url})
        upsert_genres(conn, input_url, data.get("genres", []))
        upsert_cast(conn, input_url, data.get("cast", []))
        upsert_directors(conn, input_url, data.get("director", []))


def get_movies_without_genres(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Movies that have been avg-scraped (so letterboxd_url is resolved) but lack genres."""
    return conn.execute("""
        SELECT input_url, letterboxd_url, movie_name FROM movies
        WHERE genres_scraped_at IS NULL
          AND letterboxd_url IS NOT NULL
          AND avg_scraped_at IS NOT NULL
        ORDER BY movie_name
    """).fetchall()


def upsert_genres(conn: sqlite3.Connection, input_url: str, genres: list[str]):
    """Replace genre rows for a movie and mark as scraped."""
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("DELETE FROM movie_genres WHERE input_url = ?", (input_url,))
    for genre in genres:
        conn.execute(
            "INSERT OR IGNORE INTO movie_genres (input_url, genre) VALUES (?, ?)",
            (input_url, genre),
        )
    conn.execute(
        "UPDATE movies SET genres_scraped_at = ? WHERE input_url = ?",
        (now, input_url),
    )
    conn.commit()


def get_genres_for_display(conn: sqlite3.Connection) -> dict[str, str]:
    """Returns {input_url: 'Animation, Family, Fantasy'} for all movies with genres."""
    rows = conn.execute(
        "SELECT input_url, GROUP_CONCAT(genre, ', ') as genres "
        "FROM movie_genres GROUP BY input_url"
    ).fetchall()
    return {r["input_url"]: r["genres"] for r in rows}


def upsert_cast(conn: sqlite3.Connection, input_url: str, cast: list[str]):
    """Replace cast rows for a movie and mark as scraped."""
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("DELETE FROM movie_cast WHERE input_url = ?", (input_url,))
    for actor in cast:
        if actor:
            conn.execute(
                "INSERT OR IGNORE INTO movie_cast (input_url, actor) VALUES (?, ?)",
                (input_url, actor),
            )
    conn.execute(
        "UPDATE movies SET cast_scraped_at = ? WHERE input_url = ?",
        (now, input_url),
    )
    conn.commit()


def get_cast_for_display(conn: sqlite3.Connection) -> dict[str, str]:
    """Returns {input_url: 'Actor1, Actor2, ...'} for all movies with cast."""
    rows = conn.execute(
        "SELECT input_url, GROUP_CONCAT(actor, ', ') as cast "
        "FROM movie_cast GROUP BY input_url"
    ).fetchall()
    return {r["input_url"]: r["cast"] for r in rows}


def upsert_directors(conn: sqlite3.Connection, input_url: str, directors: list[str]):
    """Replace director rows for a movie and mark as scraped."""
    now = datetime.now(timezone.utc).isoformat()
    conn.execute("DELETE FROM movie_directors WHERE input_url = ?", (input_url,))
    for director in directors:
        if director:
            conn.execute(
                "INSERT OR IGNORE INTO movie_directors (input_url, director) VALUES (?, ?)",
                (input_url, director),
            )
    conn.execute(
        "UPDATE movies SET director_scraped_at = ? WHERE input_url = ?",
        (now, input_url),
    )
    conn.commit()


def get_directors_for_display(conn: sqlite3.Connection) -> dict[str, str]:
    """Returns {input_url: 'Director1, Director2'} for all movies with directors."""
    rows = conn.execute(
        "SELECT input_url, GROUP_CONCAT(director, ', ') as directors "
        "FROM movie_directors GROUP BY input_url"
    ).fetchall()
    return {r["input_url"]: r["directors"] for r in rows}


def get_movies_needing_update(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """All movies missing any scraped field — drives the Fill gaps button."""
    return conn.execute("""
        SELECT input_url, letterboxd_url, movie_name FROM movies
        WHERE avg_scraped_at IS NULL
           OR genres_scraped_at IS NULL
           OR cast_scraped_at IS NULL
           OR director_scraped_at IS NULL
        ORDER BY movie_name
    """).fetchall()


def get_genre_summary(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Per-genre aggregates: count, my avg rating, community avg, difference."""
    return conn.execute("""
        SELECT
            mg.genre,
            COUNT(DISTINCT mg.input_url)                        AS film_count,
            ROUND(AVG(m.my_rating), 2)                          AS my_avg,
            ROUND(AVG(m.average_rating), 2)                     AS community_avg,
            ROUND(AVG(m.my_rating) - AVG(m.average_rating), 2)  AS avg_diff
        FROM movie_genres mg
        JOIN movies m ON mg.input_url = m.input_url
        WHERE m.my_rating IS NOT NULL
        GROUP BY mg.genre
        ORDER BY film_count DESC
    """).fetchall()


def get_genre_pair_summary(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Genre co-occurrence pairs with avg user rating (min 2 films), ordered best first."""
    return conn.execute("""
        SELECT
            g1.genre || ' / ' || g2.genre AS genre_pair,
            COUNT(*)                        AS film_count,
            ROUND(AVG(m.my_rating), 2)      AS my_avg
        FROM movie_genres g1
        JOIN movie_genres g2
            ON g1.input_url = g2.input_url AND g1.genre < g2.genre
        JOIN movies m ON g1.input_url = m.input_url
        WHERE m.my_rating IS NOT NULL
        GROUP BY genre_pair
        HAVING film_count >= 2
        ORDER BY my_avg DESC
    """).fetchall()


def get_director_summary(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Per-director aggregates: count, my avg rating, community avg, difference."""
    return conn.execute("""
        SELECT
            md.director,
            COUNT(DISTINCT md.input_url)                        AS film_count,
            ROUND(AVG(m.my_rating), 2)                          AS my_avg,
            ROUND(AVG(m.average_rating), 2)                     AS community_avg,
            ROUND(AVG(m.my_rating) - AVG(m.average_rating), 2)  AS avg_diff
        FROM movie_directors md
        JOIN movies m ON md.input_url = m.input_url
        WHERE m.my_rating IS NOT NULL
        GROUP BY md.director
        HAVING film_count >= 2
        ORDER BY film_count DESC, my_avg DESC
    """).fetchall()


def get_cast_summary(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Per-actor aggregates: count, my avg rating, community avg, difference."""
    return conn.execute("""
        SELECT
            mc.actor,
            COUNT(DISTINCT mc.input_url)                        AS film_count,
            ROUND(AVG(m.my_rating), 2)                          AS my_avg,
            ROUND(AVG(m.average_rating), 2)                     AS community_avg,
            ROUND(AVG(m.my_rating) - AVG(m.average_rating), 2)  AS avg_diff
        FROM movie_cast mc
        JOIN movies m ON mc.input_url = m.input_url
        WHERE m.my_rating IS NOT NULL
        GROUP BY mc.actor
        HAVING film_count >= 3
        ORDER BY film_count DESC, my_avg DESC
    """).fetchall()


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
