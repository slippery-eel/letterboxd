"""Import a Letterboxd data-export ZIP into the new schema.

The export is a full snapshot, so an import *replaces* your user state (ratings, watched,
watchlist, likes, diary, reviews, lists). Scraped film data in `films` is kept as a cache:
films you no longer have any relationship with simply drop out of `user_films`.

Identity rules (checked against a real export):
  * ratings.csv / watched.csv / watchlist.csv / likes/films.csv / profile favourites and list
    rows carry the *film's* boxd.it URL  -> used directly as film_id.
  * diary.csv / reviews.csv carry the boxd.it URL of the *entry*, not the film  -> matched to a
    film by (title, year).
  * profile.csv also holds name/email: only the username and favourite films are read.
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from core.db import utcnow

DOWNLOADS_DIR = Path.home() / "Downloads"


@dataclass
class ExportData:
    username: str | None = None
    exported_at: str | None = None
    films: dict[str, dict] = field(default_factory=dict)   # film_id -> {title, year}
    user: dict[str, dict] = field(default_factory=dict)    # film_id -> user_films columns
    diary: list[dict] = field(default_factory=list)
    reviews: list[dict] = field(default_factory=list)
    lists: list[dict] = field(default_factory=list)        # {list_id, name, ..., films: [...]}


# Letterboxd blocks headless browsers (Cloudflare), so the export is always requested in the
# user's own browser, signed in as themselves; we only watch Downloads for the ZIP.
EXPORT_URL = "https://letterboxd.com/user/exportdata/"


def latest_export_zip(folder: Path = DOWNLOADS_DIR) -> Path | None:
    zips = sorted(folder.glob("letterboxd-*.zip"), key=lambda p: p.stat().st_mtime)
    return zips[-1] if zips else None


def _int(v: str | None) -> int | None:
    try:
        return int(v) if v not in (None, "") else None
    except ValueError:
        return None


def _float(v: str | None) -> float | None:
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def _csv_rows(zf: zipfile.ZipFile, name: str) -> list[dict]:
    if name not in zf.namelist():
        return []
    with zf.open(name) as f:
        return list(csv.DictReader(io.TextIOWrapper(f, encoding="utf-8")))


def _exported_at_from_name(zip_name: str) -> str | None:
    # letterboxd-<user>-YYYY-MM-DD-HH-MM-utc.zip
    parts = Path(zip_name).stem.split("-")
    if len(parts) >= 7 and parts[-1] == "utc":
        y, mo, d, h, mi = parts[-6:-1]
        return f"{y}-{mo}-{d}T{h}:{mi}:00+00:00"
    return None


def _parse_list(zf: zipfile.ZipFile, name: str) -> dict | None:
    """List CSVs are two tables in one file: list metadata, blank line, then the films."""
    with zf.open(name) as f:
        rows = list(csv.reader(io.TextIOWrapper(f, encoding="utf-8")))
    try:
        meta_header = rows[1]
        meta = dict(zip(meta_header, rows[2]))
        film_header_idx = next(i for i in range(3, len(rows)) if rows[i] and rows[i][0] == "Position")
    except (IndexError, StopIteration):
        return None
    film_header = rows[film_header_idx]
    films = [dict(zip(film_header, r)) for r in rows[film_header_idx + 1:] if r]
    list_id = meta.get("URL") or f"local:{Path(name).stem}"
    return {
        "list_id": list_id,
        "name": meta.get("Name") or Path(name).stem,
        "description": meta.get("Description") or None,
        "tags": meta.get("Tags") or None,
        "created_at": meta.get("Date") or None,
        "films": [
            {"position": _int(r.get("Position")), "film_id": r.get("URL") or None,
             "title": r.get("Name"), "year": _int(r.get("Year")), "note": r.get("Description") or None}
            for r in films
        ],
    }


def read_export(zip_path: Path) -> ExportData:
    data = ExportData(exported_at=_exported_at_from_name(zip_path.name))

    def film(row: dict) -> str | None:
        fid = row.get("Letterboxd URI")
        if not fid:
            return None
        data.films.setdefault(fid, {"title": row.get("Name") or "", "year": _int(row.get("Year"))})
        return fid

    def user(fid: str) -> dict:
        return data.user.setdefault(fid, {})

    with zipfile.ZipFile(zip_path) as zf:
        for row in _csv_rows(zf, "watched.csv"):
            if fid := film(row):
                user(fid).update(watched=1, watched_at=row.get("Date") or None)
        for row in _csv_rows(zf, "ratings.csv"):
            if fid := film(row):
                user(fid).update(rating=_float(row.get("Rating")), rated_at=row.get("Date") or None,
                                 watched=1)
        for row in _csv_rows(zf, "watchlist.csv"):
            if fid := film(row):
                user(fid).update(in_watchlist=1, watchlist_added_at=row.get("Date") or None)
        for row in _csv_rows(zf, "likes/films.csv"):
            if fid := film(row):
                user(fid).update(liked=1)

        profile = _csv_rows(zf, "profile.csv")
        if profile:
            data.username = profile[0].get("Username") or None
            for fid in (profile[0].get("Favorite Films") or "").split(","):
                fid = fid.strip()
                if fid:
                    # Favourites carry no title; only flag films we already know from other files.
                    if fid in data.films:
                        user(fid).update(favorite=1)

        for kind, target in (("diary.csv", data.diary), ("reviews.csv", data.reviews)):
            for row in _csv_rows(zf, kind):
                target.append({
                    "entry_id": row.get("Letterboxd URI"),
                    "title": row.get("Name"),
                    "year": _int(row.get("Year")),
                    "watched_date": row.get("Watched Date") or None,
                    "logged_at": row.get("Date") or None,
                    "rating": _float(row.get("Rating")),
                    "rewatch": 1 if (row.get("Rewatch") or "").lower() == "yes" else 0,
                    "tags": row.get("Tags") or None,
                    "review": row.get("Review"),
                })

        for name in zf.namelist():
            if name.startswith("lists/") and name.endswith(".csv"):
                if parsed := _parse_list(zf, name):
                    data.lists.append(parsed)

    return data


class StaleExportError(Exception):
    """The ZIP is older than data already in the database; importing it would lose changes."""


def import_export(conn: sqlite3.Connection, zip_path: Path, force: bool = False) -> dict:
    """Read a ZIP and replace user state with it. Returns a summary of counts.

    Refuses (StaleExportError) an export older than the newest one already imported, unless
    force=True, because the import is a full snapshot and would roll back newer ratings.
    """
    data = read_export(zip_path)
    newest = conn.execute("SELECT MAX(exported_at) FROM sync_runs").fetchone()[0]
    if not force and newest and data.exported_at and data.exported_at < newest:
        raise StaleExportError(
            f"{zip_path.name} was exported {data.exported_at[:10]}, but the database already holds "
            f"data from {newest[:10]}. Export a fresh ZIP from Letterboxd, or pass force=True."
        )
    started = utcnow()
    before = {r[0] for r in conn.execute("SELECT film_id FROM films")}

    # (title, year) -> film_id, for diary/review entries
    by_title = {(f["title"].casefold(), f["year"]): fid for fid, f in data.films.items()}

    def match(title: str | None, year: int | None) -> str | None:
        return by_title.get(((title or "").casefold(), year))

    with conn:
        conn.executemany("""
            INSERT INTO films (film_id, title, year) VALUES (?, ?, ?)
            ON CONFLICT(film_id) DO UPDATE SET
                title = CASE WHEN films.scrape_status = 'ok' THEN films.title ELSE excluded.title END,
                year  = COALESCE(films.year, excluded.year)
        """, [(fid, f["title"], f["year"]) for fid, f in data.films.items()])

        conn.execute("DELETE FROM user_films")
        cols = ("rating", "rated_at", "watched", "watched_at", "in_watchlist",
                "watchlist_added_at", "liked", "favorite")
        conn.executemany(
            f"INSERT INTO user_films (film_id, {', '.join(cols)}) VALUES (?, {', '.join('?' * len(cols))})",
            [(fid, *(u.get(c, 0 if c in ("watched", "in_watchlist", "liked", "favorite") else None)
                     for c in cols))
             for fid, u in data.user.items()],
        )

        conn.execute("DELETE FROM diary")
        conn.executemany("""
            INSERT OR REPLACE INTO diary (entry_id, film_id, title, year, watched_date, logged_at,
                                          rating, rewatch, tags)
            VALUES (:entry_id, :film_id, :title, :year, :watched_date, :logged_at, :rating, :rewatch, :tags)
        """, [{**e, "film_id": match(e["title"], e["year"])} for e in data.diary if e["entry_id"]])

        conn.execute("DELETE FROM reviews")
        conn.executemany("""
            INSERT OR REPLACE INTO reviews (entry_id, film_id, title, year, watched_date, logged_at,
                                            rating, rewatch, review, tags)
            VALUES (:entry_id, :film_id, :title, :year, :watched_date, :logged_at, :rating, :rewatch,
                    :review, :tags)
        """, [{**e, "film_id": match(e["title"], e["year"])} for e in data.reviews if e["entry_id"]])

        conn.execute("DELETE FROM lists")  # cascades to list_films
        for lst in data.lists:
            conn.execute("INSERT OR REPLACE INTO lists VALUES (?, ?, ?, ?, ?)",
                         (lst["list_id"], lst["name"], lst["description"], lst["tags"], lst["created_at"]))
            for f in lst["films"]:
                if f["film_id"] and f["film_id"] not in data.films:
                    # Film only appears in a list: create a stub so it can be scraped later if wanted.
                    conn.execute("INSERT OR IGNORE INTO films (film_id, title, year) VALUES (?, ?, ?)",
                                 (f["film_id"], f["title"] or "", f["year"]))
                conn.execute("INSERT OR REPLACE INTO list_films VALUES (?, ?, ?, ?, ?, ?)",
                             (lst["list_id"], f["position"], f["film_id"], f["title"], f["year"], f["note"]))

        summary = {
            "username": data.username,
            "films_in_export": len(data.films),
            "new_films": len(set(data.films) - before),
            "rated": sum(1 for u in data.user.values() if u.get("rating") is not None),
            "watched": sum(1 for u in data.user.values() if u.get("watched")),
            "watchlist": sum(1 for u in data.user.values() if u.get("in_watchlist")),
            "liked": sum(1 for u in data.user.values() if u.get("liked")),
            "favorites": sum(1 for u in data.user.values() if u.get("favorite")),
            "diary_entries": len(data.diary),
            "diary_unmatched": sum(1 for e in data.diary if not match(e["title"], e["year"])),
            "reviews": len(data.reviews),
            "lists": len(data.lists),
        }
        conn.execute("INSERT INTO sync_runs (source, exported_at, started_at, finished_at, summary) "
                     "VALUES (?, ?, ?, ?, ?)",
                     (zip_path.name, data.exported_at, started, utcnow(), json.dumps(summary)))
    return summary
