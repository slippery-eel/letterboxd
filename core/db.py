"""SQLite schema and queries for the new data layer.

Tables (all keyed on `film_id`, the film's boxd.it short URL from the Letterboxd export):

    films          one row per film: Letterboxd metadata + community stats + scrape bookkeeping
    film_genres    film_id, genre
    film_people    film_id, name, role ('actor' | 'director'), billing (actor order, 0-based)
    film_studios   film_id, name
    film_countries film_id, name
    user_films     your relationship with each film: rating, watched, watchlist, liked, favourite
    diary          diary entries (one per logged watch, includes rewatches)
    reviews        your written reviews
    lists          your lists;  list_films  their films in order
    sync_runs      history of imports

The legacy Streamlit tables (`movies`, `movie_genres`, `movie_cast`, `movie_directors`) live in the
same database file and are left untouched; their data is copied into the new tables once, the
first time the new schema is created.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "letterboxd.db"

SCHEMA_VERSION = 3   # 3: ai_results

# Bump when the scraper starts extracting new fields; films scraped by an older parser are
# then re-queued so they pick up the new fields.
PARSER_VERSION = 2   # 2: TMDB id/type from the TMDB link (series were stored as movies)

# Community averages drift slowly; re-check them after this long.
STALE_AFTER_DAYS = 30

# Give up on a film after this many consecutive failed scrapes (until the next full refresh).
MAX_ATTEMPTS = 3


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Connection & schema ───────────────────────────────────────────────────────

def connect(path: Path | str = DB_PATH, check_same_thread: bool = True) -> sqlite3.Connection:
    """Open a connection with the new schema in place.

    Never share a connection between concurrent users. check_same_thread=False is for the API,
    where FastAPI may open a request's connection on one worker thread and use it on another
    (still one request at a time).
    """
    conn = sqlite3.connect(path, timeout=30, check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")  # lets the UI read while a scrape job writes
    _migrate(conn)
    return conn


_SCHEMA = """
CREATE TABLE IF NOT EXISTS films (
    film_id         TEXT PRIMARY KEY,          -- https://boxd.it/xxxx
    title           TEXT NOT NULL,
    year            INTEGER,
    slug            TEXT,                      -- heat-1995
    letterboxd_url  TEXT,                      -- https://letterboxd.com/film/heat-1995/
    tmdb_id         INTEGER,
    tmdb_type       TEXT,                      -- movie | tv
    imdb_id         TEXT,
    runtime_min     INTEGER,
    release_date    TEXT,
    poster_url      TEXT,
    backdrop_url    TEXT,
    languages       TEXT,                      -- comma-separated ISO codes
    avg_rating      REAL,
    rating_count    INTEGER,
    review_count    INTEGER,
    scrape_status   TEXT NOT NULL DEFAULT 'pending',   -- pending | ok | failed
    scrape_error    TEXT,
    scrape_attempts INTEGER NOT NULL DEFAULT 0,
    scraped_at      TEXT,
    parser_version  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS film_genres (
    film_id TEXT NOT NULL REFERENCES films(film_id) ON DELETE CASCADE,
    genre   TEXT NOT NULL,
    PRIMARY KEY (film_id, genre)
);

CREATE TABLE IF NOT EXISTS film_people (
    film_id TEXT NOT NULL REFERENCES films(film_id) ON DELETE CASCADE,
    name    TEXT NOT NULL,
    role    TEXT NOT NULL,                     -- actor | director
    billing INTEGER,                           -- 0 = top billed; NULL if unknown
    PRIMARY KEY (film_id, role, name)
);
CREATE INDEX IF NOT EXISTS idx_film_people_name ON film_people(role, name);

CREATE TABLE IF NOT EXISTS film_studios (
    film_id TEXT NOT NULL REFERENCES films(film_id) ON DELETE CASCADE,
    name    TEXT NOT NULL,
    PRIMARY KEY (film_id, name)
);

CREATE TABLE IF NOT EXISTS film_countries (
    film_id TEXT NOT NULL REFERENCES films(film_id) ON DELETE CASCADE,
    name    TEXT NOT NULL,
    PRIMARY KEY (film_id, name)
);

CREATE TABLE IF NOT EXISTS user_films (
    film_id            TEXT PRIMARY KEY REFERENCES films(film_id) ON DELETE CASCADE,
    rating             REAL,
    rated_at           TEXT,
    watched            INTEGER NOT NULL DEFAULT 0,
    watched_at         TEXT,
    in_watchlist       INTEGER NOT NULL DEFAULT 0,
    watchlist_added_at TEXT,
    liked              INTEGER NOT NULL DEFAULT 0,
    favorite           INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_user_films_watchlist ON user_films(in_watchlist);

CREATE TABLE IF NOT EXISTS diary (
    entry_id     TEXT PRIMARY KEY,             -- boxd.it URL of the diary entry
    film_id      TEXT REFERENCES films(film_id) ON DELETE SET NULL,
    title        TEXT,
    year         INTEGER,
    watched_date TEXT,
    logged_at    TEXT,
    rating       REAL,
    rewatch      INTEGER NOT NULL DEFAULT 0,
    tags         TEXT
);

CREATE TABLE IF NOT EXISTS reviews (
    entry_id     TEXT PRIMARY KEY,
    film_id      TEXT REFERENCES films(film_id) ON DELETE SET NULL,
    title        TEXT,
    year         INTEGER,
    watched_date TEXT,
    logged_at    TEXT,
    rating       REAL,
    rewatch      INTEGER NOT NULL DEFAULT 0,
    review       TEXT,
    tags         TEXT
);

CREATE TABLE IF NOT EXISTS lists (
    list_id     TEXT PRIMARY KEY,              -- boxd.it URL of the list
    name        TEXT NOT NULL,
    description TEXT,
    tags        TEXT,
    created_at  TEXT
);

CREATE TABLE IF NOT EXISTS list_films (
    list_id  TEXT NOT NULL REFERENCES lists(list_id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    film_id  TEXT REFERENCES films(film_id) ON DELETE SET NULL,
    title    TEXT,
    year     INTEGER,
    note     TEXT,
    PRIMARY KEY (list_id, position)
);

CREATE TABLE IF NOT EXISTS sync_runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source      TEXT NOT NULL,                 -- e.g. export ZIP filename
    exported_at TEXT,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    summary     TEXT                           -- JSON counts
);

-- Saved AI insights (core/ai.py); newest per kind is shown. The API key is never stored.
CREATE TABLE IF NOT EXISTS ai_results (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,                  -- taste | roast | watch_later
    created_at TEXT NOT NULL,
    model      TEXT NOT NULL,
    content    TEXT NOT NULL                   -- markdown, or JSON for watch_later
);
"""


def _migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version >= SCHEMA_VERSION:
        return
    with conn:
        conn.executescript(_SCHEMA)
        if version == 0:
            _copy_legacy(conn)
        if version == 1:
            # Parser v2 only changed TMDB id/type, which v1 got right whenever it found an id.
            # Re-queue just the films v1 left without one (mostly series), not the whole library.
            conn.execute("UPDATE films SET parser_version = 2 WHERE parser_version = 1 AND tmdb_id IS NOT NULL")
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone() is not None


def _copy_legacy(conn: sqlite3.Connection) -> None:
    """One-off copy of the Streamlit app's data so the new tables start populated.

    Copied films keep parser_version 0, so the scraper re-queues them to pick up the fields
    the old scraper never stored (runtime, poster, TMDB id, ...).
    """
    if not _table_exists(conn, "movies"):
        return
    if conn.execute("SELECT COUNT(*) FROM films").fetchone()[0]:
        return

    conn.execute("""
        INSERT INTO films (film_id, title, year, letterboxd_url, avg_rating, rating_count,
                           review_count, scrape_status, scrape_error, scraped_at, parser_version)
        SELECT input_url, movie_name, year,
               CASE WHEN letterboxd_url LIKE 'https://letterboxd.com/film/%' THEN letterboxd_url END,
               average_rating, rating_count, review_count,
               CASE scrape_status WHEN 'success' THEN 'ok' WHEN 'failed' THEN 'failed' ELSE 'pending' END,
               error_message, avg_scraped_at, 0
        FROM movies
    """)
    conn.execute("""
        UPDATE films SET slug = rtrim(substr(letterboxd_url, length('https://letterboxd.com/film/') + 1), '/')
        WHERE letterboxd_url IS NOT NULL
    """)
    conn.execute("""
        INSERT INTO user_films (film_id, rating, rated_at, watched)
        SELECT input_url, my_rating, my_rating_synced_at, 1 FROM movies
    """)
    # Record the copy as a sync so older export ZIPs can't silently roll it back.
    synced = conn.execute("SELECT MAX(my_rating_synced_at) FROM movies").fetchone()[0]
    conn.execute("INSERT INTO sync_runs (source, exported_at, started_at, finished_at, summary) "
                 "VALUES ('legacy-streamlit-db', ?, ?, ?, '{}')", (synced, utcnow(), utcnow()))
    if _table_exists(conn, "movie_genres"):
        conn.execute("INSERT OR IGNORE INTO film_genres SELECT input_url, genre FROM movie_genres")
    if _table_exists(conn, "movie_directors"):
        conn.execute("""INSERT OR IGNORE INTO film_people (film_id, name, role)
                        SELECT input_url, director, 'director' FROM movie_directors""")
    if _table_exists(conn, "movie_cast"):
        conn.execute("""INSERT OR IGNORE INTO film_people (film_id, name, role)
                        SELECT input_url, actor, 'actor' FROM movie_cast""")


# ── Writes ────────────────────────────────────────────────────────────────────

def save_film_page(conn: sqlite3.Connection, film_id: str, page: "FilmPage") -> None:  # noqa: F821
    """Store a successful scrape result (core.scraper.FilmPage) for one film."""
    with conn:
        conn.execute("""
            UPDATE films SET
                title          = COALESCE(:title, title),
                year           = COALESCE(year, :year),   -- export year is canonical
                slug           = :slug,
                letterboxd_url = :url,
                tmdb_id        = :tmdb_id,
                tmdb_type      = :tmdb_type,
                imdb_id        = :imdb_id,
                runtime_min    = :runtime_min,
                release_date   = :release_date,
                poster_url     = :poster_url,
                backdrop_url   = :backdrop_url,
                languages      = :languages,
                avg_rating     = :avg_rating,
                rating_count   = :rating_count,
                review_count   = :review_count,
                scrape_status  = 'ok',
                scrape_error   = NULL,
                scrape_attempts = 0,
                scraped_at     = :now,
                parser_version = :parser_version
            WHERE film_id = :film_id
        """, {
            "film_id": film_id,
            "title": page.title,
            "year": page.year,
            "slug": page.slug,
            "url": page.url,
            "tmdb_id": page.tmdb_id,
            "tmdb_type": page.tmdb_type,
            "imdb_id": page.imdb_id,
            "runtime_min": page.runtime_min,
            "release_date": page.release_date,
            "poster_url": page.poster_url,
            "backdrop_url": page.backdrop_url,
            "languages": ",".join(page.languages) or None,
            "avg_rating": page.avg_rating,
            "rating_count": page.rating_count,
            "review_count": page.review_count,
            "now": utcnow(),
            "parser_version": PARSER_VERSION,
        })
        for table in ("film_genres", "film_people", "film_studios", "film_countries"):
            conn.execute(f"DELETE FROM {table} WHERE film_id = ?", (film_id,))
        conn.executemany("INSERT OR IGNORE INTO film_genres VALUES (?, ?)",
                         [(film_id, g) for g in page.genres])
        conn.executemany("INSERT OR IGNORE INTO film_people VALUES (?, ?, 'director', NULL)",
                         [(film_id, d) for d in page.directors])
        conn.executemany("INSERT OR IGNORE INTO film_people VALUES (?, ?, 'actor', ?)",
                         [(film_id, a, i) for i, a in enumerate(page.cast)])
        conn.executemany("INSERT OR IGNORE INTO film_studios VALUES (?, ?)",
                         [(film_id, s) for s in page.studios])
        conn.executemany("INSERT OR IGNORE INTO film_countries VALUES (?, ?)",
                         [(film_id, c) for c in page.countries])


def mark_scrape_failed(conn: sqlite3.Connection, film_id: str, error: str) -> None:
    with conn:
        conn.execute("""
            UPDATE films SET scrape_status = 'failed', scrape_error = ?,
                             scrape_attempts = scrape_attempts + 1, scraped_at = ?
            WHERE film_id = ?
        """, (error[:500], utcnow(), film_id))


def reset_for_full_refresh(conn: sqlite3.Connection) -> None:
    """Re-queue every film (keeps existing data visible until each one is re-scraped)."""
    with conn:
        conn.execute("UPDATE films SET parser_version = 0, scrape_attempts = 0")


# ── Reads ─────────────────────────────────────────────────────────────────────

def films_to_scrape(conn: sqlite3.Connection, limit: int | None = None,
                    include_stale: bool = True) -> list[sqlite3.Row]:
    """Films you have a relationship with that need a (re-)scrape, most urgent first:

    0. never scraped successfully   1. scraped by an older parser
    2. community stats older than STALE_AFTER_DAYS
    Films that have failed MAX_ATTEMPTS times in a row are skipped.
    """
    stale_before = (datetime.now(timezone.utc) - timedelta(days=STALE_AFTER_DAYS)).isoformat()
    sql = """
        SELECT f.film_id, f.title, f.year,
               CASE
                   WHEN f.scrape_status != 'ok'         THEN 0
                   WHEN f.parser_version < :pv          THEN 1
                   ELSE 2
               END AS priority
        FROM films f
        JOIN user_films u ON u.film_id = f.film_id
        WHERE f.scrape_attempts < :max_attempts
          AND (   f.scrape_status != 'ok'
               OR f.parser_version < :pv
               OR (:include_stale AND (f.scraped_at IS NULL OR f.scraped_at < :stale_before)))
        ORDER BY priority, u.in_watchlist DESC, f.title
    """
    params = {"pv": PARSER_VERSION, "max_attempts": MAX_ATTEMPTS,
              "include_stale": int(include_stale), "stale_before": stale_before}
    if limit:
        sql += " LIMIT :limit"
        params["limit"] = limit
    return conn.execute(sql, params).fetchall()


def stats(conn: sqlite3.Connection) -> dict:
    q = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
    return {
        "films": q("SELECT COUNT(*) FROM films"),
        "rated": q("SELECT COUNT(*) FROM user_films WHERE rating IS NOT NULL"),
        "watched": q("SELECT COUNT(*) FROM user_films WHERE watched"),
        "watchlist": q("SELECT COUNT(*) FROM user_films WHERE in_watchlist"),
        "liked": q("SELECT COUNT(*) FROM user_films WHERE liked"),
        "diary_entries": q("SELECT COUNT(*) FROM diary"),
        "reviews": q("SELECT COUNT(*) FROM reviews"),
        "lists": q("SELECT COUNT(*) FROM lists"),
        "scraped_ok": q("SELECT COUNT(*) FROM films WHERE scrape_status = 'ok'"),
        "scrape_failed": q("SELECT COUNT(*) FROM films WHERE scrape_status = 'failed'"),
        "needs_scrape": len(films_to_scrape(conn)),
        "with_runtime": q("SELECT COUNT(*) FROM films WHERE runtime_min IS NOT NULL"),
        "last_sync": q("SELECT MAX(finished_at) FROM sync_runs"),
    }


def watchlist(conn: sqlite3.Connection, max_runtime: int | None = None,
              order_by: str = "avg_rating") -> list[sqlite3.Row]:
    """Watchlist films, optionally capped by runtime, best community rating first."""
    orders = {"avg_rating": "f.avg_rating DESC NULLS LAST",
              "runtime": "f.runtime_min ASC NULLS LAST",
              "added": "u.watchlist_added_at DESC",
              "popularity": "f.rating_count DESC NULLS LAST"}
    sql = f"""
        SELECT f.*, u.watchlist_added_at FROM films f
        JOIN user_films u ON u.film_id = f.film_id
        WHERE u.in_watchlist
          AND (:max_runtime IS NULL OR f.runtime_min <= :max_runtime)
        ORDER BY {orders[order_by]}, f.title
    """
    return conn.execute(sql, {"max_runtime": max_runtime}).fetchall()
