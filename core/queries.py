"""Read-side queries for the API: film lists with filters, film detail, summaries, overview.

Plain functions over a sqlite3 connection returning JSON-ready dicts, so they're testable
without the web layer. Filtering semantics: several values for one filter match *any* of them
(genre=Drama&genre=Horror → either); different filters combine with AND.
"""

from __future__ import annotations

import sqlite3
import threading
from collections import defaultdict
from dataclasses import asdict, dataclass, field

from core.fit import FitModel

BOXD = "https://boxd.it/"

# Community rating-count tiers (same thresholds as the Streamlit app).
POPULARITY_TIERS = {
    "niche":       (0, 10_000),
    "emerging":    (10_000, 100_000),
    "mainstream":  (100_000, 500_000),
    "hit":         (500_000, 1_000_000),
    "blockbuster": (1_000_000, None),
}

SCOPES = {
    "rated":     "u.rating IS NOT NULL",
    "watched":   "u.watched = 1",
    "watchlist": "u.in_watchlist = 1",
    "liked":     "u.liked = 1",
    "favorites": "u.favorite = 1",
    "all":       "1 = 1",
}

SORTS = {
    "title":        "f.title COLLATE NOCASE",
    "year":         "f.year",
    "rating":       "u.rating",
    "avg_rating":   "f.avg_rating",
    "diff":         "(u.rating - f.avg_rating)",
    "rating_count": "f.rating_count",
    "popularity":   "f.rating_count + 5 * COALESCE(f.review_count, 0)",   # = popularity_score()
    "pop_gap":      "pg.pop_gap",
    "runtime":      "f.runtime_min",
    "added":        "u.watchlist_added_at",
    "rated_at":     "u.rated_at",
    "watched_at":   "u.watched_at",
    "fit":          None,   # predicted rating; sorted in Python (see list_films)
    # Table columns: genres sort by the alphabetically first one, cast by the top-billed actor.
    "genre":        "(SELECT MIN(g.genre) FROM film_genres g WHERE g.film_id = f.film_id)",
    "lead":         ("(SELECT p.name FROM film_people p WHERE p.film_id = f.film_id AND p.role = 'actor'"
                     " ORDER BY p.billing IS NULL, p.billing LIMIT 1)"),
}

KINDS = {"film": "COALESCE(f.tmdb_type, 'movie') != 'tv'", "series": "f.tmdb_type = 'tv'"}

SUMMARY_DIMENSIONS = {
    # name: (FROM/JOIN fragment yielding a `label` column, default min_films)
    "genres":    ("JOIN film_genres x ON x.film_id = f.film_id", "x.genre", 1),
    "directors": ("JOIN film_people x ON x.film_id = f.film_id AND x.role = 'director'", "x.name", 2),
    "actors":    ("JOIN film_people x ON x.film_id = f.film_id AND x.role = 'actor'", "x.name", 3),
    "countries": ("JOIN film_countries x ON x.film_id = f.film_id", "x.name", 1),
    "studios":   ("JOIN film_studios x ON x.film_id = f.film_id", "x.name", 2),
    "decades":   ("", "(f.year / 10) * 10", 1),
}


def film_id_from_code(code: str) -> str:
    return code if code.startswith("http") else BOXD + code


def code_from_film_id(film_id: str) -> str:
    return film_id[len(BOXD):] if film_id.startswith(BOXD) else film_id


# Popularity score = ratings + 5 x reviews. Fitted (Dec 2026) against Letterboxd's own all-time
# popularity ranking for 170 films across three release years: it orders same-year films the way
# Letterboxd does 96% of the time (Spearman 0.98). Letterboxd's ranking also weighs likes and list
# adds (watches + 10 x (likes + lists + reviews) did better still), but those counts come from an
# endpoint that refuses scripts, so the app uses the two counts on the film page.
POPULARITY_REVIEW_WEIGHT = 5


def popularity_score(rating_count: int | None, review_count: int | None) -> int | None:
    if rating_count is None:
        return None
    return rating_count + POPULARITY_REVIEW_WEIGHT * (review_count or 0)


# Rating vs popularity: where a film sits among your ratings minus where it sits in popularity,
# both as percentiles over every film you've rated that has a popularity score (ties share
# the middle percentile). +60 = you rate it far higher than its popularity would suggest
# (underrated); -60 = popular but you rate it low (overrated). Same scale for every filter.
_POP_GAP_CTE = """
WITH pr AS (
    SELECT u.film_id, u.rating, f.rating_count + 5 * COALESCE(f.review_count, 0) AS pop
    FROM user_films u JOIN films f ON f.film_id = u.film_id
    WHERE u.rating IS NOT NULL AND f.rating_count IS NOT NULL
), pg AS (
    SELECT film_id, CAST(ROUND(100.0 * (
             (RANK() OVER (ORDER BY rating) - 1 + (COUNT(*) OVER (PARTITION BY rating) - 1) / 2.0)
           - (RANK() OVER (ORDER BY pop)    - 1 + (COUNT(*) OVER (PARTITION BY pop)    - 1) / 2.0)
         ) / CASE WHEN COUNT(*) OVER () > 1 THEN COUNT(*) OVER () - 1 ELSE 1 END) AS INTEGER) AS pop_gap
    FROM pr
)
"""


def popularity_tier(rating_count: int | None) -> str | None:
    if rating_count is None:
        return None
    for name, (lo, hi) in POPULARITY_TIERS.items():
        if rating_count >= lo and (hi is None or rating_count < hi):
            return name
    return None


@dataclass
class FilmFilters:
    scope: str = "rated"
    q: str | None = None
    genres: list[str] = field(default_factory=list)
    directors: list[str] = field(default_factory=list)
    actors: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    decades: list[int] = field(default_factory=list)
    popularity: list[str] = field(default_factory=list)
    status: list[str] = field(default_factory=list)        # ok | failed | pending
    kinds: list[str] = field(default_factory=list)         # film | series
    runtime_min: int | None = None
    runtime_max: int | None = None
    rating_min: float | None = None
    rating_max: float | None = None
    avg_min: float | None = None
    avg_max: float | None = None
    year_min: int | None = None
    year_max: int | None = None


def _where(flt: FilmFilters) -> tuple[str, list]:
    if flt.scope not in SCOPES:
        raise ValueError(f"Unknown scope {flt.scope!r}; expected one of {sorted(SCOPES)}")
    clauses, params = [SCOPES[flt.scope]], []

    def any_of(sql_one: str, values: list) -> None:
        if values:
            clauses.append("(" + " OR ".join([sql_one] * len(values)) + ")")
            params.extend(values)

    if flt.q:
        clauses.append("f.title LIKE ? COLLATE NOCASE")
        params.append(f"%{flt.q}%")
    any_of("EXISTS (SELECT 1 FROM film_genres g WHERE g.film_id = f.film_id AND g.genre = ?)", flt.genres)
    any_of("EXISTS (SELECT 1 FROM film_people p WHERE p.film_id = f.film_id AND p.role = 'director' AND p.name = ?)", flt.directors)
    any_of("EXISTS (SELECT 1 FROM film_people p WHERE p.film_id = f.film_id AND p.role = 'actor' AND p.name = ?)", flt.actors)
    any_of("EXISTS (SELECT 1 FROM film_countries c WHERE c.film_id = f.film_id AND c.name = ?)", flt.countries)
    any_of("(',' || f.languages || ',') LIKE '%,' || ? || ',%'", flt.languages)
    any_of("(f.year / 10) * 10 = ?", [int(d) for d in flt.decades])
    any_of("f.scrape_status = ?", flt.status)
    if flt.kinds:
        bad = set(flt.kinds) - set(KINDS)
        if bad:
            raise ValueError(f"Unknown kind {sorted(bad)!r}; expected film or series")
        clauses.append("(" + " OR ".join(KINDS[k] for k in flt.kinds) + ")")

    if flt.popularity:
        parts = []
        for tier in flt.popularity:
            if tier not in POPULARITY_TIERS:
                raise ValueError(f"Unknown popularity tier {tier!r}")
            lo, hi = POPULARITY_TIERS[tier]
            parts.append("(f.rating_count >= ?" + (" AND f.rating_count < ?)" if hi else ")"))
            params.extend([lo, hi] if hi else [lo])
        clauses.append("(" + " OR ".join(parts) + ")")

    for col, lo, hi in (("f.runtime_min", flt.runtime_min, flt.runtime_max),
                        ("u.rating", flt.rating_min, flt.rating_max),
                        ("f.avg_rating", flt.avg_min, flt.avg_max),
                        ("f.year", flt.year_min, flt.year_max)):
        if lo is not None:
            clauses.append(f"{col} >= ?"); params.append(lo)
        if hi is not None:
            clauses.append(f"{col} <= ?"); params.append(hi)
    return " AND ".join(clauses), params


def _attach_relations(conn: sqlite3.Connection, items: list[dict], cast_limit: int | None) -> None:
    """Add genres/directors/cast/countries/studios lists to film dicts (one query per table)."""
    if not items:
        return
    by_id = {i["film_id"]: i for i in items}
    for i in items:
        i.update(genres=[], directors=[], cast=[], countries=[], studios=[])
    ids = list(by_id)
    # SQLite caps bound parameters; chunk to be safe.
    for start in range(0, len(ids), 900):
        chunk = ids[start:start + 900]
        ph = ",".join("?" * len(chunk))
        for r in conn.execute(f"SELECT film_id, genre FROM film_genres WHERE film_id IN ({ph}) ORDER BY genre", chunk):
            by_id[r[0]]["genres"].append(r[1])
        for r in conn.execute(f"SELECT film_id, name FROM film_countries WHERE film_id IN ({ph})", chunk):
            by_id[r[0]]["countries"].append(r[1])
        for r in conn.execute(f"SELECT film_id, name FROM film_studios WHERE film_id IN ({ph})", chunk):
            by_id[r[0]]["studios"].append(r[1])
        for r in conn.execute(f"""
                SELECT film_id, name, role FROM film_people WHERE film_id IN ({ph})
                ORDER BY film_id, role, billing IS NULL, billing, name""", chunk):
            target = by_id[r[0]]["directors" if r[2] == "director" else "cast"]
            if r[2] == "director" or cast_limit is None or len(target) < cast_limit:
                target.append(r[1])


def _film_dict(r: sqlite3.Row) -> dict:
    d = dict(r)
    rating, avg = d.get("rating"), d.get("avg_rating")
    d["id"] = code_from_film_id(d["film_id"])
    d["diff"] = round(rating - avg, 2) if rating is not None and avg is not None else None
    d["popularity"] = popularity_tier(d.get("rating_count"))
    d["popularity_score"] = popularity_score(d.get("rating_count"), d.get("review_count"))
    d["languages"] = d["languages"].split(",") if d.get("languages") else []
    for k in ("watched", "in_watchlist", "liked", "favorite"):
        if k in d and d[k] is not None:
            d[k] = bool(d[k])
    return d


_FILM_COLUMNS = """
    f.film_id, f.title, f.year, f.slug, f.letterboxd_url, f.tmdb_id, f.tmdb_type, f.imdb_id,
    f.runtime_min, f.release_date, f.poster_url, f.backdrop_url, f.languages,
    f.avg_rating, f.rating_count, f.review_count,
    f.scrape_status, f.scrape_error, f.scraped_at,
    u.rating, u.rated_at, u.watched, u.watched_at, u.in_watchlist, u.watchlist_added_at,
    u.liked, u.favorite
"""


# ── Fit model cache ───────────────────────────────────────────────────────────

_fit_lock = threading.Lock()
_fit_cache: dict[str, tuple[tuple, FitModel]] = {}


def fit_model(conn: sqlite3.Connection) -> FitModel:
    """The fit model for this database, rebuilt only when ratings or scraped data change."""
    db_file = conn.execute("PRAGMA database_list").fetchone()[2]
    signature = tuple(conn.execute("""
        SELECT (SELECT COUNT(*) FROM user_films WHERE rating IS NOT NULL),
               (SELECT TOTAL(rating) FROM user_films),
               (SELECT MAX(scraped_at) FROM films),
               (SELECT MAX(id) FROM sync_runs)""").fetchone())
    with _fit_lock:
        cached = _fit_cache.get(db_file)
        if cached and cached[0] == signature:
            return cached[1]
    model = FitModel(conn)
    with _fit_lock:
        _fit_cache[db_file] = (signature, model)
    return model


def _attach_fit(conn: sqlite3.Connection, items: list[dict]) -> None:
    """Add `fit` (predicted rating, vs_crowd, reasons) to unrated films; None otherwise."""
    preds = fit_model(conn).predict_films(conn, items) if any(i.get("rating") is None for i in items) else {}
    for i in items:
        p = preds.get(i["film_id"])
        i["fit"] = asdict(p) if p else None


def list_films(conn: sqlite3.Connection, flt: FilmFilters, sort: str = "title", order: str = "asc",
               limit: int | None = None, offset: int = 0, cast_limit: int | None = 5) -> dict:
    if sort not in SORTS:
        raise ValueError(f"Unknown sort {sort!r}; expected one of {sorted(SORTS)}")
    direction = "DESC" if order.lower() == "desc" else "ASC"
    where, params = _where(flt)
    base = f"FROM films f JOIN user_films u ON u.film_id = f.film_id LEFT JOIN pg ON pg.film_id = f.film_id WHERE {where}"
    total = conn.execute(f"{_POP_GAP_CTE} SELECT COUNT(*) {base}", params).fetchone()[0]
    by_fit = sort == "fit"
    order_sql = "f.title COLLATE NOCASE" if by_fit else f"{SORTS[sort]} {direction} NULLS LAST, f.title COLLATE NOCASE"
    sql = f"{_POP_GAP_CTE} SELECT {_FILM_COLUMNS}, pg.pop_gap {base} ORDER BY {order_sql}"
    page_params = list(params)
    if limit is not None and not by_fit:
        sql += " LIMIT ? OFFSET ?"
        page_params += [limit, offset]
    items = [_film_dict(r) for r in conn.execute(sql, page_params)]

    if by_fit:
        # Predictions aren't in SQL: score every match, sort (no prediction = last), then page.
        _attach_fit(conn, items)
        scored = [i for i in items if i["fit"]]
        scored.sort(key=lambda i: i["fit"]["rating"], reverse=direction == "DESC")
        items = scored + [i for i in items if not i["fit"]]
        if limit is not None:
            items = items[offset:offset + limit]
    else:
        _attach_fit(conn, items)
    _attach_relations(conn, items, cast_limit)
    return {"total": total, "items": items}


def get_film(conn: sqlite3.Connection, film_id: str) -> dict | None:
    row = conn.execute(f"""{_POP_GAP_CTE}
        SELECT {_FILM_COLUMNS}, pg.pop_gap FROM films f LEFT JOIN user_films u ON u.film_id = f.film_id
        LEFT JOIN pg ON pg.film_id = f.film_id
        WHERE f.film_id = ?""", (film_id,)).fetchone()
    if row is None:
        return None
    film = _film_dict(row)
    _attach_relations(conn, [film], cast_limit=None)
    _attach_fit(conn, [film])
    film["diary"] = [dict(r) for r in conn.execute(
        "SELECT watched_date, logged_at, rating, rewatch, tags FROM diary WHERE film_id = ? "
        "ORDER BY watched_date DESC", (film_id,))]
    film["reviews"] = [dict(r) for r in conn.execute(
        "SELECT watched_date, logged_at, rating, review FROM reviews WHERE film_id = ? "
        "ORDER BY logged_at DESC", (film_id,))]
    film["lists"] = [dict(r) for r in conn.execute(
        "SELECT l.list_id, l.name, lf.position FROM list_films lf JOIN lists l USING (list_id) "
        "WHERE lf.film_id = ? ORDER BY l.name", (film_id,))]
    return film


def summary(conn: sqlite3.Connection, dimension: str, scope: str = "rated",
            min_films: int | None = None, top_billed: int | None = None,
            limit: int | None = None) -> list[dict]:
    """Per-genre/director/actor/... stats over films in `scope`, most films first.

    For actors, top_billed=N counts only roles billed in the first N (e.g. leads only).
    """
    if dimension not in SUMMARY_DIMENSIONS:
        raise ValueError(f"Unknown dimension {dimension!r}; expected one of {sorted(SUMMARY_DIMENSIONS)}")
    join, label, default_min = SUMMARY_DIMENSIONS[dimension]
    where, params = _where(FilmFilters(scope=scope))
    if dimension == "actors" and top_billed:
        join += " AND x.billing < ?"
        params = [top_billed] + params
    if dimension == "decades":
        where += " AND f.year IS NOT NULL"
    sql = f"""
        SELECT {label} AS label,
               COUNT(*)                                   AS film_count,
               COUNT(u.rating)                            AS rated_count,
               ROUND(AVG(u.rating), 2)                    AS my_avg,
               ROUND(AVG(f.avg_rating), 2)                AS community_avg,
               ROUND(AVG(u.rating - f.avg_rating), 2)     AS diff,
               ROUND(AVG(f.runtime_min))                  AS avg_runtime
        FROM films f JOIN user_films u ON u.film_id = f.film_id {join}
        WHERE {where}
        GROUP BY label
        HAVING COUNT(*) >= ?
        ORDER BY film_count DESC, my_avg DESC, label
    """
    params = params + [default_min if min_films is None else min_films]
    if limit:
        sql += " LIMIT ?"
        params.append(limit)
    return [dict(r) for r in conn.execute(sql, params)]


def filter_options(conn: sqlite3.Connection, scope: str = "rated", people_limit: int = 500) -> dict:
    """Values (with film counts) for the frontend's filter dropdowns."""
    where, params = _where(FilmFilters(scope=scope))
    base = f"FROM films f JOIN user_films u ON u.film_id = f.film_id"

    def counted(join: str, col: str, extra: str = "", limit: int | None = None) -> list[dict]:
        sql = (f"SELECT {col} AS value, COUNT(*) AS count {base} {join} WHERE {where} {extra} "
               f"GROUP BY value ORDER BY count DESC, value")
        if limit:
            sql += f" LIMIT {int(limit)}"
        return [dict(r) for r in conn.execute(sql, params)]

    rng = conn.execute(f"""SELECT MIN(f.runtime_min), MAX(f.runtime_min), MIN(f.year), MAX(f.year)
                           {base} WHERE {where}""", params).fetchone()
    langs: dict[str, int] = defaultdict(int)
    for (value,) in conn.execute(f"SELECT f.languages {base} WHERE {where}", params):
        for lang in (value or "").split(","):
            if lang:
                langs[lang] += 1
    return {
        "genres": counted("JOIN film_genres x ON x.film_id = f.film_id", "x.genre"),
        "directors": counted("JOIN film_people x ON x.film_id = f.film_id AND x.role = 'director'", "x.name",
                             limit=people_limit),
        "actors": counted("JOIN film_people x ON x.film_id = f.film_id AND x.role = 'actor'", "x.name",
                          limit=people_limit),
        "countries": counted("JOIN film_countries x ON x.film_id = f.film_id", "x.name"),
        "decades": counted("", "(f.year / 10) * 10", "AND f.year IS NOT NULL"),
        "languages": [{"value": k, "count": v} for k, v in sorted(langs.items(), key=lambda kv: -kv[1])],
        "popularity": list(POPULARITY_TIERS),
        "kinds": [{"value": k, "count": conn.execute(
            f"SELECT COUNT(*) {base} WHERE {where} AND {KINDS[k]}", params).fetchone()[0]} for k in KINDS],
        "status": ["ok", "failed", "pending"],
        "runtime": {"min": rng[0], "max": rng[1]},
        "year": {"min": rng[2], "max": rng[3]},
    }


OVERVIEW_MIN_GENRE_FILMS = 8


def overview(conn: sqlite3.Connection) -> dict:
    """Headline numbers and distributions for the Overview page."""
    one = lambda sql, *p: conn.execute(sql, p).fetchone()  # noqa: E731
    rated = one("""SELECT COUNT(*), ROUND(AVG(u.rating), 2), ROUND(AVG(f.avg_rating), 2),
                          ROUND(AVG(u.rating - f.avg_rating), 2)
                   FROM user_films u JOIN films f USING (film_id) WHERE u.rating IS NOT NULL""")
    watched = one("""SELECT COUNT(*), SUM(f.runtime_min), COUNT(f.runtime_min)
                     FROM user_films u JOIN films f USING (film_id) WHERE u.watched""")
    wl = one("""SELECT COUNT(*), SUM(f.runtime_min), COUNT(f.runtime_min),
                       SUM(f.runtime_min IS NOT NULL AND f.runtime_min < 60),
                       SUM(f.tmdb_type = 'tv')
                FROM user_films u JOIN films f USING (film_id) WHERE u.in_watchlist""")

    buckets = [x / 2 for x in range(1, 11)]   # 0.5 … 5.0
    mine = dict(conn.execute("SELECT rating, COUNT(*) FROM user_films WHERE rating IS NOT NULL GROUP BY rating").fetchall())
    crowd = dict(conn.execute("""
        SELECT ROUND(f.avg_rating * 2) / 2.0 AS b, COUNT(*) FROM user_films u JOIN films f USING (film_id)
        WHERE u.rating IS NOT NULL AND f.avg_rating IS NOT NULL GROUP BY b""").fetchall())
    return {
        "rated": {"count": rated[0], "my_avg": rated[1], "community_avg": rated[2], "avg_diff": rated[3]},
        "watched": {"count": watched[0], "hours": round((watched[1] or 0) / 60),
                    "runtime_known": watched[2]},
        "watchlist": {"count": wl[0], "hours": round((wl[1] or 0) / 60), "runtime_known": wl[2],
                      "under_60_min": wl[3] or 0, "series": wl[4] or 0},
        "liked": one("SELECT COUNT(*) FROM user_films WHERE liked")[0],
        "rating_distribution": [{"rating": b, "mine": mine.get(b, 0), "crowd": crowd.get(b, 0)} for b in buckets],
        "decades": summary(conn, "decades", scope="watched"),
        # Genres with enough rated films for an average to mean something, for the you-vs-crowd chart.
        "genres": summary(conn, "genres", scope="rated", min_films=OVERVIEW_MIN_GENRE_FILMS),
        "directors": summary(conn, "directors", scope="rated", min_films=3, limit=15),
        # One point per rated film that has a crowd average: you vs the crowd.
        "scatter": [
            {"id": code_from_film_id(r[0]), "title": r[1], "year": r[2], "rating": r[3], "avg_rating": r[4]}
            for r in conn.execute("""
                SELECT f.film_id, f.title, f.year, u.rating, f.avg_rating
                FROM user_films u JOIN films f USING (film_id)
                WHERE u.rating IS NOT NULL AND f.avg_rating IS NOT NULL ORDER BY f.title""")
        ],
    }
