"""Offline tests for core/: parser, importer, schema/migration, scrape queue and jobs.

Run:  python -m pytest tests -q
The live parser check is separate (`python -m core.cli check`) so tests never hit the network.
"""

import csv
import io
import sqlite3
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

from core import db
from core.importer import StaleExportError, import_export, read_export
from core.jobs import Job, run_scrape
from core.scraper import FetchError, FilmPage, ParseError, _iso_duration_minutes, parse_film_page

# ── Parser ────────────────────────────────────────────────────────────────────

FILM_HTML = """<html><head>
<meta property="og:image" content="https://img.example/backdrop.jpg">
<script type="application/ld+json">
/* <![CDATA[ */
{"@type":"Movie","name":"Test Film","url":"https://letterboxd.com/film/test-film-2001/",
 "dateCreated":"2001-05-04","duration":"PT1H35M","image":"https://img.example/poster.jpg",
 "genre":["Drama","Thriller"],
 "actor":[{"@type":"Person","name":"Lead Actor"},{"@type":"Person","name":"Second Actor"}],
 "director":{"@type":"Person","name":"Some Director"},
 "productionCompany":[{"@type":"Organization","name":"Studio A"}],
 "countryOfOrigin":[{"@type":"Country","name":"France"}],
 "inLanguage":["fr"],
 "aggregateRating":{"ratingValue":3.91,"ratingCount":12345,"reviewCount":678}}
/* ]]> */
</script></head><body data-tmdb-id="4242" data-tmdb-type="movie">
<a href="http://www.imdb.com/title/tt0000042/maindetails">IMDb</a>
<p class="text-link text-footer">95&nbsp;mins</p></body></html>"""


def test_parse_film_page_extracts_everything():
    p = parse_film_page(FILM_HTML, "https://boxd.it/x")
    assert (p.title, p.year, p.slug) == ("Test Film", 2001, "test-film-2001")
    assert (p.avg_rating, p.rating_count, p.review_count) == (3.91, 12345, 678)
    assert p.genres == ["Drama", "Thriller"]
    assert p.cast == ["Lead Actor", "Second Actor"]          # billing order kept
    assert p.directors == ["Some Director"]                   # single dict normalised to list
    assert (p.studios, p.countries, p.languages) == (["Studio A"], ["France"], ["fr"])
    assert p.runtime_min == 95
    assert (p.poster_url, p.backdrop_url) == ("https://img.example/poster.jpg", "https://img.example/backdrop.jpg")
    assert (p.tmdb_id, p.tmdb_type, p.imdb_id) == (4242, "movie", "tt0000042")


def test_parse_accepts_legacy_actors_key_and_missing_rating():
    html = FILM_HTML.replace('"actor":', '"actors":').replace(
        ',\n "aggregateRating":{"ratingValue":3.91,"ratingCount":12345,"reviewCount":678}', "")
    p = parse_film_page(html, "u")
    assert p.cast == ["Lead Actor", "Second Actor"]
    assert p.avg_rating is None and p.rating_count is None


def test_runtime_falls_back_to_footer_text():
    p = parse_film_page(FILM_HTML.replace('"duration":"PT1H35M",', ""), "u")
    assert p.runtime_min == 95


def test_series_detected_from_tmdb_link():
    # Letterboxd marks series as data-tmdb-type="movie" with an empty id; the TMDB link is right.
    html = FILM_HTML.replace('data-tmdb-id="4242" data-tmdb-type="movie"', 'data-tmdb-id="" data-tmdb-type="movie"').replace(
        "</body>", '<a href="https://www.themoviedb.org/tv/30991/">TMDB</a></body>')
    p = parse_film_page(html, "u")
    assert (p.tmdb_id, p.tmdb_type) == (30991, "tv")


def test_schema_v1_to_v2_requeues_only_films_without_tmdb_id(tmp_path):
    path = tmp_path / "v1.db"
    conn = db.connect(path)
    conn.executescript("""
        INSERT INTO films (film_id, title, scrape_status, parser_version, tmdb_id, scraped_at)
        VALUES ('https://boxd.it/M', 'Movie', 'ok', 1, 5, '2099-01-01'),
               ('https://boxd.it/T', 'Series', 'ok', 1, NULL, '2099-01-01');
        INSERT INTO user_films (film_id, watched) VALUES ('https://boxd.it/M', 1), ('https://boxd.it/T', 1);
        PRAGMA user_version = 1;
    """)
    conn.commit(); conn.close()
    conn = db.connect(path)
    assert [r["film_id"] for r in db.films_to_scrape(conn)] == ["https://boxd.it/T"]
    conn.close()


def test_parse_rejects_page_without_json_ld():
    with pytest.raises(ParseError):
        parse_film_page("<html><body>Just a moment...</body></html>", "u")


@pytest.mark.parametrize("value,expected", [("PT2H50M", 170), ("PT45M", 45), ("PT1H", 60), ("", None), (None, None), ("junk", None)])
def test_iso_duration(value, expected):
    assert _iso_duration_minutes(value) == expected


# ── Export fixtures ───────────────────────────────────────────────────────────

def _csv(rows: list[list[str]]) -> str:
    buf = io.StringIO()
    csv.writer(buf).writerows(rows)
    return buf.getvalue()


def make_export(tmp_path, stamp="2026-06-01-12-00", watchlist_extra=()):
    path = tmp_path / f"letterboxd-someone-{stamp}-utc.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("profile.csv", _csv([
            ["Date Joined", "Username", "Given Name", "Family Name", "Email Address", "Favorite Films"],
            ["2025-01-01", "someone", "Private", "Person", "private@example.com", "https://boxd.it/A, https://boxd.it/ZZ"]]))
        z.writestr("watched.csv", _csv([
            ["Date", "Name", "Year", "Letterboxd URI"],
            ["2025-02-01", "Alpha", "2001", "https://boxd.it/A"],
            ["2025-02-02", "Bravo", "2002", "https://boxd.it/B"]]))
        z.writestr("ratings.csv", _csv([
            ["Date", "Name", "Year", "Letterboxd URI", "Rating"],
            ["2025-02-03", "Alpha", "2001", "https://boxd.it/A", "4.5"]]))
        z.writestr("watchlist.csv", _csv([
            ["Date", "Name", "Year", "Letterboxd URI"],
            ["2025-03-01", "Short One", "2010", "https://boxd.it/S"],
            ["2025-03-02", "Long One", "1999", "https://boxd.it/L"], *watchlist_extra]))
        z.writestr("likes/films.csv", _csv([
            ["Date", "Name", "Year", "Letterboxd URI"], ["2025-02-04", "Bravo", "2002", "https://boxd.it/B"]]))
        z.writestr("diary.csv", _csv([
            ["Date", "Name", "Year", "Letterboxd URI", "Rating", "Rewatch", "Tags", "Watched Date"],
            ["2025-02-03", "Alpha", "2001", "https://boxd.it/entry1", "4.5", "Yes", "", "2025-02-02"],
            ["2025-02-03", "Unknown", "1950", "https://boxd.it/entry2", "", "", "", "2025-02-02"]]))
        z.writestr("reviews.csv", _csv([
            ["Date", "Name", "Year", "Letterboxd URI", "Rating", "Rewatch", "Review", "Tags", "Watched Date"],
            ["2025-02-03", "Alpha", "2001", "https://boxd.it/rev1", "4.5", "", "Great.", "", "2025-02-02"]]))
        z.writestr("lists/my-list.csv", _csv([
            ["Letterboxd list export v7"], ["Date", "Name", "Tags", "URL", "Description"],
            ["2025-04-01", "My List", "", "https://boxd.it/LIST", "desc"], [],
            ["Position", "Name", "Year", "URL", "Description"],
            ["1", "Alpha", "2001", "https://boxd.it/A", ""],
            ["2", "Only In List", "1980", "https://boxd.it/O", "a note"]]))
    return path


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "test.db")
    yield c
    c.close()


# ── Importer ──────────────────────────────────────────────────────────────────

def test_read_export_identity_and_privacy(tmp_path):
    data = read_export(make_export(tmp_path))
    assert data.username == "someone"
    assert data.exported_at == "2026-06-01T12:00:00+00:00"
    assert data.user["https://boxd.it/A"]["rating"] == 4.5
    assert data.user["https://boxd.it/A"]["favorite"] == 1
    assert "https://boxd.it/ZZ" not in data.user          # favourite with no title is ignored
    assert data.user["https://boxd.it/B"] == {"watched": 1, "watched_at": "2025-02-02", "liked": 1}
    assert data.user["https://boxd.it/S"]["in_watchlist"] == 1
    assert "private@example.com" not in repr(data)          # email/name never read


def test_import_populates_tables(conn, tmp_path):
    summary = import_export(conn, make_export(tmp_path))
    assert summary["rated"] == 1 and summary["watched"] == 2 and summary["watchlist"] == 2
    assert summary["diary_entries"] == 2 and summary["diary_unmatched"] == 1
    diary = {r["entry_id"]: r for r in conn.execute("SELECT * FROM diary")}
    assert diary["https://boxd.it/entry1"]["film_id"] == "https://boxd.it/A"   # matched by title+year
    assert diary["https://boxd.it/entry1"]["rewatch"] == 1
    assert diary["https://boxd.it/entry2"]["film_id"] is None
    assert conn.execute("SELECT film_id FROM reviews").fetchone()[0] == "https://boxd.it/A"
    lf = conn.execute("SELECT * FROM list_films ORDER BY position").fetchall()
    assert [r["film_id"] for r in lf] == ["https://boxd.it/A", "https://boxd.it/O"]
    # list-only film exists as a stub but isn't "yours", so it isn't queued for scraping
    assert conn.execute("SELECT 1 FROM films WHERE film_id='https://boxd.it/O'").fetchone()
    queued = {r["film_id"] for r in db.films_to_scrape(conn)}
    assert queued == {"https://boxd.it/A", "https://boxd.it/B", "https://boxd.it/S", "https://boxd.it/L"}


def test_reimport_is_a_snapshot(conn, tmp_path):
    first, later = tmp_path / "first", tmp_path / "later"
    first.mkdir(); later.mkdir()
    import_export(conn, make_export(first, stamp="2026-06-01-12-00"))
    import_export(conn, make_export(later, stamp="2026-07-01-12-00",
                                    watchlist_extra=[["2025-05-01", "New", "2020", "https://boxd.it/N"]]))
    wl = {r[0] for r in conn.execute("SELECT film_id FROM user_films WHERE in_watchlist")}
    assert wl == {"https://boxd.it/S", "https://boxd.it/L", "https://boxd.it/N"}
    assert conn.execute("SELECT COUNT(*) FROM diary").fetchone()[0] == 2  # replaced, not duplicated


def test_older_export_is_refused_unless_forced(conn, tmp_path):
    new_dir, old_dir = tmp_path / "new", tmp_path / "old"
    new_dir.mkdir(); old_dir.mkdir()
    import_export(conn, make_export(new_dir, stamp="2026-07-01-12-00"))
    with pytest.raises(StaleExportError):
        import_export(conn, make_export(old_dir, stamp="2026-01-01-12-00"))
    import_export(conn, make_export(old_dir, stamp="2026-01-01-12-00"), force=True)


# ── Legacy migration ──────────────────────────────────────────────────────────

def test_legacy_tables_are_copied_once(tmp_path):
    path = tmp_path / "legacy.db"
    raw = sqlite3.connect(path)
    raw.executescript("""
        CREATE TABLE movies (input_url TEXT PRIMARY KEY, movie_name TEXT, year INTEGER, letterboxd_url TEXT,
            my_rating REAL, average_rating REAL, rating_difference REAL, rating_count INTEGER, review_count INTEGER,
            my_rating_synced_at TEXT, avg_scraped_at TEXT, scrape_status TEXT, error_message TEXT);
        CREATE TABLE movie_genres (input_url TEXT, genre TEXT);
        CREATE TABLE movie_cast (input_url TEXT, actor TEXT);
        CREATE TABLE movie_directors (input_url TEXT, director TEXT);
        INSERT INTO movies VALUES ('https://boxd.it/A','Alpha',2001,'https://letterboxd.com/film/alpha/',4.5,3.9,0.6,
            1000,10,'2026-04-14T00:00:00+00:00','2026-04-02T00:00:00+00:00','success',NULL);
        INSERT INTO movie_genres VALUES ('https://boxd.it/A','Drama');
        INSERT INTO movie_cast VALUES ('https://boxd.it/A','Someone');
        INSERT INTO movie_directors VALUES ('https://boxd.it/A','Director');
    """)
    raw.commit(); raw.close()

    conn = db.connect(path)
    f = conn.execute("SELECT * FROM films").fetchone()
    assert (f["title"], f["slug"], f["avg_rating"], f["scrape_status"], f["parser_version"]) == \
        ("Alpha", "alpha", 3.9, "ok", 0)
    assert conn.execute("SELECT rating FROM user_films").fetchone()[0] == 4.5
    assert conn.execute("SELECT COUNT(*) FROM film_people").fetchone()[0] == 2
    # copied films are re-queued (old parser) and the copy guards against older exports
    assert [r["priority"] for r in db.films_to_scrape(conn)] == [1]
    with pytest.raises(StaleExportError):
        import_export(conn, make_export(tmp_path, stamp="2026-01-28-23-41"))
    conn.close()
    conn = db.connect(path)  # second connect must not duplicate anything
    assert conn.execute("SELECT COUNT(*) FROM films").fetchone()[0] == 1
    conn.close()


# ── Scrape queue + job ────────────────────────────────────────────────────────

class FakeClient:
    def __init__(self, fail=()):
        self.fail, self.calls = set(fail), []

    def get_film(self, url):
        self.calls.append(url)
        if url in self.fail:
            raise FetchError("HTTP 404")
        return FilmPage(url=f"https://letterboxd.com/film/{url[-1]}/", slug=url[-1], title=f"T{url[-1]}",
                        year=2000, avg_rating=3.5, rating_count=10, review_count=1, genres=["Drama"],
                        cast=["X", "Y"], directors=["D"], runtime_min=50 if url.endswith("S") else 150)


def test_scrape_job_saves_results_and_tracks_failures(conn, tmp_path):
    import_export(conn, make_export(tmp_path))
    dbfile = tmp_path / "test.db"
    job = Job(kind="scrape")
    run_scrape(job, db_path=dbfile, client=FakeClient(fail={"https://boxd.it/B"}))
    assert (job.status, job.ok, job.failed) == ("done", 3, 1)

    conn = db.connect(dbfile)
    a = conn.execute("SELECT * FROM films WHERE film_id='https://boxd.it/A'").fetchone()
    assert (a["scrape_status"], a["parser_version"], a["title"], a["year"]) == ("ok", db.PARSER_VERSION, "TA", 2001)
    billing = conn.execute("SELECT name, billing FROM film_people WHERE film_id='https://boxd.it/A' AND role='actor' ORDER BY billing").fetchall()
    assert [tuple(r) for r in billing] == [("X", 0), ("Y", 1)]
    # Only the failed film is still queued; fresh successes are not stale.
    assert [r["film_id"] for r in db.films_to_scrape(conn)] == ["https://boxd.it/B"]
    # Short-film watchlist query
    assert [r["title"] for r in db.watchlist(conn, max_runtime=60)] == ["TS"]

    # After MAX_ATTEMPTS failures the film stops being retried
    conn.execute("UPDATE films SET scrape_attempts=? WHERE film_id='https://boxd.it/B'", (db.MAX_ATTEMPTS,))
    conn.commit()
    assert db.films_to_scrape(conn) == []

    # Stale community stats get re-queued
    old = (datetime.now(timezone.utc) - timedelta(days=db.STALE_AFTER_DAYS + 1)).isoformat()
    conn.execute("UPDATE films SET scraped_at=? WHERE film_id='https://boxd.it/A'", (old,))
    conn.commit()
    assert [r["film_id"] for r in db.films_to_scrape(conn)] == ["https://boxd.it/A"]
    assert db.films_to_scrape(conn, include_stale=False) == []
    conn.close()


def test_scrape_job_stops_after_consecutive_failures(conn, tmp_path):
    import_export(conn, make_export(tmp_path, watchlist_extra=[
        ["2025-05-01", f"F{i}", "2020", f"https://boxd.it/F{i}"] for i in range(8)]))
    client = FakeClient(fail={f"https://boxd.it/{x}" for x in ["A", "B", "S", "L"] + [f"F{i}" for i in range(8)]})
    job = Job(kind="scrape")
    run_scrape(job, db_path=tmp_path / "test.db", client=client)
    assert job.status == "failed" and len(client.calls) == 5


def test_cancel_leaves_remaining_films_queued(conn, tmp_path):
    import_export(conn, make_export(tmp_path))
    job = Job(kind="scrape")

    class CancelAfterOne(FakeClient):
        def get_film(self, url):
            job.cancel()
            return super().get_film(url)

    run_scrape(job, db_path=tmp_path / "test.db", client=CancelAfterOne())
    assert job.status == "cancelled" and job.done == 1
    assert len(db.films_to_scrape(db.connect(tmp_path / "test.db"))) == 3
