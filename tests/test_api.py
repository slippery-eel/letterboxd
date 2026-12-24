"""Offline tests for the FastAPI layer (api/app.py) and core/queries.py.

Run:  python -m pytest tests -q
"""

import time

import pytest
from fastapi.testclient import TestClient

from core import db
from core.importer import import_export
from core.scraper import FetchError, FilmPage
from test_core import make_export

import core.jobs
from api.app import EXPORT_URL, create_app


def page(title, year, avg, count, runtime, genres, cast, directors, countries=("USA",), langs=("en",)):
    return FilmPage(url=f"https://letterboxd.com/film/{title.lower()}/", slug=title.lower(), title=title,
                    year=year, avg_rating=avg, rating_count=count, review_count=1, genres=list(genres),
                    cast=list(cast), directors=list(directors), countries=list(countries),
                    languages=list(langs), runtime_min=runtime, poster_url=f"https://img/{title}.jpg")


@pytest.fixture
def setup(tmp_path):
    """Imported export + scraped data:  A rated 4.5 (watched), B watched unrated & liked,
    S (short) and L on the watchlist."""
    dbfile = tmp_path / "api.db"
    conn = db.connect(dbfile)
    import_export(conn, make_export(tmp_path))
    pages = {
        "https://boxd.it/A": page("Alpha", 2001, 3.5, 2_000_000, 120, ["Drama", "Thriller"],
                                  ["Lead", "Support"], ["Dir One"]),
        "https://boxd.it/B": page("Bravo", 2002, 3.0, 50_000, 95, ["Comedy"], ["Lead"], ["Dir One"],
                                  countries=["France"], langs=["fr"]),
        "https://boxd.it/S": page("Short", 2010, 4.2, 5_000, 22, ["Animation"], ["Voice"], ["Dir Two"]),
        "https://boxd.it/L": page("Long", 1999, 4.4, 300_000, 180, ["Drama"], ["Support", "Lead"], ["Dir Three"]),
    }
    for fid, p in pages.items():
        db.save_film_page(conn, fid, p)
    conn.close()
    opened = []
    app = create_app(dbfile, open_browser=opened.append)
    return TestClient(app), opened, tmp_path


def wait_for(client, job_id, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        snap = client.get(f"/api/jobs/{job_id}").json()
        if snap["status"] != "running":
            return snap
        time.sleep(0.05)
    raise AssertionError("job did not finish")


# ── Reads ─────────────────────────────────────────────────────────────────────

def test_stats_and_overview(setup):
    client, _, _ = setup
    s = client.get("/api/stats").json()
    assert (s["rated"], s["watched"], s["watchlist"]) == (1, 2, 2)
    assert s["last_import"]["summary"]["username"] == "someone"
    o = client.get("/api/overview").json()
    assert o["rated"] == {"count": 1, "my_avg": 4.5, "community_avg": 3.5, "avg_diff": 1.0}
    assert o["watchlist"] == {"count": 2, "hours": 3, "runtime_known": 2, "under_60_min": 1, "series": 0}
    dist = {d["rating"]: d for d in o["rating_distribution"]}
    assert dist[4.5]["mine"] == 1 and dist[3.5]["crowd"] == 1
    assert o["scatter"] == [{"id": "A", "title": "Alpha", "year": 2001, "rating": 4.5, "avg_rating": 3.5}]
    assert o["genres"] == []   # under the minimum film count


def test_films_scopes_and_shape(setup):
    client, _, _ = setup
    rated = client.get("/api/films").json()
    assert rated["total"] == 1
    a = rated["items"][0]
    assert (a["id"], a["title"], a["rating"], a["diff"], a["popularity"]) == ("A", "Alpha", 4.5, 1.0, "blockbuster")
    assert a["genres"] == ["Drama", "Thriller"] and a["directors"] == ["Dir One"]
    assert a["cast"] == ["Lead", "Support"] and a["watched"] is True and a["favorite"] is True
    assert {f["title"] for f in client.get("/api/films?scope=watched").json()["items"]} == {"Alpha", "Bravo"}
    assert client.get("/api/films?scope=liked").json()["items"][0]["title"] == "Bravo"


def test_watchlist_short_films_sorted_by_rating(setup):
    client, _, _ = setup
    r = client.get("/api/films", params={"scope": "watchlist", "sort": "avg_rating", "order": "desc"}).json()
    assert [f["title"] for f in r["items"]] == ["Long", "Short"]
    r = client.get("/api/films", params={"scope": "watchlist", "runtime_max": 59}).json()
    assert [f["title"] for f in r["items"]] == ["Short"]


def test_sort_by_genre_and_lead_actor(setup):
    client, _, _ = setup
    for key in ("genre", "lead"):
        for order in ("asc", "desc"):
            r = client.get(f"/api/films?scope=all&sort={key}&order={order}")
            assert r.status_code == 200 and r.json()["total"] >= 1


def test_popularity_score_and_sort(setup):
    from core.queries import popularity_score
    assert popularity_score(1000, 100) == 1500 and popularity_score(None, 5) is None
    client, _, _ = setup
    items = client.get("/api/films?scope=all&sort=popularity&order=desc").json()["items"]
    scores = [f["popularity_score"] for f in items if f["popularity_score"] is not None]
    assert scores and scores == sorted(scores, reverse=True)


def test_rating_vs_popularity_gap(setup):
    client, _, _ = setup
    items = client.get("/api/films?scope=rated&sort=pop_gap&order=desc").json()["items"]
    gaps = [f["pop_gap"] for f in items if f["pop_gap"] is not None]
    assert gaps and gaps == sorted(gaps, reverse=True) and all(-100 <= g <= 100 for g in gaps)
    assert all(f["pop_gap"] is None for f in items if f["rating"] is None)


def test_filters_combine(setup):
    client, _, _ = setup
    q = lambda **p: [f["title"] for f in client.get("/api/films", params={"scope": "all", "sort": "title", **p}).json()["items"]]  # noqa: E731
    assert q(genre=["Drama"]) == ["Alpha", "Long"]
    assert q(genre=["Drama", "Comedy"]) == ["Alpha", "Bravo", "Long"]           # any-of within a filter
    assert q(genre=["Drama"], director=["Dir One"]) == ["Alpha"]                 # AND across filters
    assert q(actor=["Support"]) == ["Alpha", "Long"]
    assert q(country=["France"]) == ["Bravo"] and q(language=["fr"]) == ["Bravo"]
    assert q(decade=[1990]) == ["Long"]
    assert q(popularity=["niche"]) == ["Short"]
    assert q(popularity=["emerging", "mainstream"]) == ["Bravo", "Long"]
    assert q(q="lon") == ["Long"]
    assert q(avg_min=4.3) == ["Long"]
    assert q(year_min=2001, year_max=2002) == ["Alpha", "Bravo"]


def test_sorting_and_paging(setup):
    client, _, _ = setup
    r = client.get("/api/films", params={"scope": "all", "sort": "runtime", "order": "desc", "limit": 2, "offset": 1}).json()
    assert r["total"] == 4 and [f["title"] for f in r["items"]] == ["Alpha", "Bravo"]
    # nulls last regardless of direction: only Alpha has a rating
    r = client.get("/api/films", params={"scope": "all", "sort": "rating", "order": "asc"}).json()
    assert r["items"][0]["title"] == "Alpha"


def test_bad_params_are_400(setup):
    client, _, _ = setup
    assert client.get("/api/films?scope=nope").status_code == 400
    assert client.get("/api/films?sort=nope").status_code == 400
    assert client.get("/api/films?popularity=huge").status_code == 400
    assert client.get("/api/summary/nope").status_code == 400
    assert client.get("/api/films?order=sideways").status_code == 422


def test_film_detail(setup):
    client, _, _ = setup
    f = client.get("/api/films/A").json()
    assert f["title"] == "Alpha" and f["cast"] == ["Lead", "Support"]
    assert f["diary"][0]["rewatch"] == 1 and f["reviews"][0]["review"] == "Great."
    assert f["lists"] == [{"list_id": "https://boxd.it/LIST", "name": "My List", "position": 1}]
    assert client.get("/api/films/nope").status_code == 404


def test_summaries(setup):
    client, _, _ = setup
    g = client.get("/api/summary/genres?scope=all").json()
    drama = next(x for x in g if x["label"] == "Drama")
    assert (drama["film_count"], drama["rated_count"], drama["my_avg"], drama["community_avg"]) == (2, 1, 4.5, 3.95)
    d = client.get("/api/summary/directors?scope=all").json()
    assert d == [{"label": "Dir One", "film_count": 2, "rated_count": 1, "my_avg": 4.5,
                  "community_avg": 3.25, "diff": 1.0, "avg_runtime": 108.0}]
    # actors: Lead is in 3 films (A, B billed 0; L billed 1)
    assert client.get("/api/summary/actors?scope=all&min_films=3").json()[0]["label"] == "Lead"
    assert client.get("/api/summary/actors?scope=all&min_films=3&top_billed=1").json() == []
    decades = {x["label"]: x["film_count"] for x in client.get("/api/summary/decades?scope=all").json()}
    assert decades == {2000: 2, 2010: 1, 1990: 1}


def test_filter_options(setup):
    client, _, _ = setup
    o = client.get("/api/filters?scope=watchlist").json()
    assert {g["value"] for g in o["genres"]} == {"Drama", "Animation"}
    assert o["runtime"] == {"min": 22, "max": 180}
    assert "blockbuster" in o["popularity"]


# ── Writes / jobs ─────────────────────────────────────────────────────────────

class FakeClient:
    def __init__(self, *a, **kw):
        pass

    def get_film(self, url):
        if url.endswith("/B"):
            raise FetchError("HTTP 404")
        return page("Fresh", 2001, 3.9, 10, 99, ["Drama"], ["New Lead"], ["Dir One"])


def test_scrape_job_lifecycle(setup, monkeypatch):
    client, _, _ = setup
    monkeypatch.setattr(core.jobs, "FilmPageClient", FakeClient)
    r = client.post("/api/jobs/scrape", json={"full_refresh": True})
    assert r.status_code == 202
    snap = wait_for(client, r.json()["id"])
    assert (snap["status"], snap["ok"], snap["failed"]) == ("done", 3, 1)
    assert snap["errors"][0]["error"] == "HTTP 404"
    assert client.get("/api/films/A").json()["cast"] == ["New Lead"]
    assert client.get("/api/jobs/active").json()["id"] == snap["id"]


def test_only_one_job_at_a_time(setup, monkeypatch):
    client, _, _ = setup

    class Slow(FakeClient):
        def get_film(self, url):
            time.sleep(0.3)
            return super().get_film(url)

    monkeypatch.setattr(core.jobs, "FilmPageClient", Slow)
    first = client.post("/api/jobs/scrape", json={"full_refresh": True}).json()
    assert client.post("/api/jobs/scrape", json={}).status_code == 409
    cancelled = client.post(f"/api/jobs/{first['id']}/cancel").json()
    assert cancelled["id"] == first["id"]
    assert wait_for(client, first["id"])["status"] == "cancelled"


def test_job_events_stream(setup, monkeypatch):
    client, _, _ = setup
    monkeypatch.setattr(core.jobs, "FilmPageClient", FakeClient)
    job = client.post("/api/jobs/scrape", json={"full_refresh": True}).json()
    wait_for(client, job["id"])
    with client.stream("GET", f"/api/jobs/{job['id']}/events") as r:
        body = "".join(r.iter_text())
    assert r.headers["content-type"].startswith("text/event-stream")
    assert body.startswith("event: end\n") and '"status": "done"' in body
    assert client.get("/api/jobs/nope").status_code == 404


def test_upload_import(setup):
    client, _, tmp_path = setup
    later = tmp_path / "later"; later.mkdir()
    zip_path = make_export(later, stamp="2026-08-01-00-00",
                           watchlist_extra=[["2025-05-01", "New", "2020", "https://boxd.it/N"]])
    with zip_path.open("rb") as f:
        r = client.post("/api/import/upload", files={"file": (zip_path.name, f, "application/zip")})
    assert r.status_code == 202
    snap = wait_for(client, r.json()["id"])
    assert snap["status"] == "done" and snap["result"]["watchlist"] == 3
    assert client.get("/api/stats").json()["watchlist"] == 3

    # the earlier (older) export is now refused
    old = tmp_path / "old"; old.mkdir()
    zip_path = make_export(old, stamp="2026-01-01-00-00")
    with zip_path.open("rb") as f:
        snap = wait_for(client, client.post("/api/import/upload", files={"file": (zip_path.name, f)}).json()["id"])
    assert snap["status"] == "failed" and "Export a fresh ZIP" in snap["message"]
    assert client.post("/api/import/upload", files={"file": ("notes.txt", b"x")}).status_code == 400


def test_import_job_opens_export_page_and_can_be_cancelled(setup):
    client, opened, _ = setup
    job = client.post("/api/jobs/import", json={"wait_seconds": 10}).json()
    assert opened == [EXPORT_URL] and job["kind"] == "import"
    client.post(f"/api/jobs/{job['id']}/cancel")
    assert wait_for(client, job["id"])["status"] == "cancelled"


def test_single_film_scrape(setup, monkeypatch):
    client, _, _ = setup
    import api.app
    monkeypatch.setattr(api.app, "FilmPageClient", FakeClient)
    assert client.post("/api/films/A/scrape").json()["cast"] == ["New Lead"]
    assert client.post("/api/films/B/scrape").status_code == 502
    assert client.get("/api/films/B").json()["scrape_status"] == "failed"
    assert client.post("/api/films/nope/scrape").status_code == 404



def test_real_server_handles_concurrent_requests(setup):
    """Regression: under uvicorn, FastAPI opened the per-request SQLite connection on one worker
    thread and used it on another ("SQLite objects created in a thread…"). TestClient doesn't
    reproduce that, so this runs a real server."""
    import socket
    import threading
    from concurrent.futures import ThreadPoolExecutor

    import httpx
    import uvicorn

    client, _, _ = setup
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(client.app, host="127.0.0.1", port=port, log_level="error", ws="none"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.time() + 10
        while not server.started and time.time() < deadline:
            time.sleep(0.05)
        base = f"http://127.0.0.1:{port}"
        paths = ["/api/stats", "/api/films?scope=all", "/api/overview", "/api/filters", "/api/films/A"] * 10
        with httpx.Client(base_url=base, timeout=10) as http, ThreadPoolExecutor(8) as pool:
            codes = list(pool.map(lambda p: http.get(p).status_code, paths))
        assert codes == [200] * len(paths)
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_fit_scores_on_watchlist(setup):
    """Alpha (rated 4.5, crowd 3.5, Drama, Dir One, Lead/Support) teaches the model you like Drama,
    Dir One and Lead, so Long (Drama, Lead) should be predicted above its crowd average."""
    client, _, _ = setup
    items = client.get("/api/films", params={"scope": "watchlist", "sort": "fit", "order": "desc"}).json()["items"]
    long_ = next(f for f in items if f["title"] == "Long")
    assert long_["fit"]["rating"] > long_["avg_rating"] and long_["fit"]["vs_crowd"] > 0
    rated = client.get("/api/films").json()["items"][0]
    assert rated["fit"] is None                                   # only unrated films get a prediction
    assert client.get("/api/films/L").json()["fit"]["rating"] == long_["fit"]["rating"]


def test_kind_filter(setup, tmp_path):
    client, _, _ = setup
    conn = db.connect(client.app.state.db_path)
    conn.execute("UPDATE films SET tmdb_type = 'tv' WHERE film_id = 'https://boxd.it/S'")
    conn.commit(); conn.close()
    q = lambda **p: [f["title"] for f in client.get("/api/films", params={"scope": "watchlist", "sort": "title", **p}).json()["items"]]  # noqa: E731
    assert q(kind=["series"]) == ["Short"]
    assert q(kind=["film"]) == ["Long"]
    assert client.get("/api/films?kind=opera").status_code == 400
    assert {k["value"]: k["count"] for k in client.get("/api/filters?scope=watchlist").json()["kinds"]} == {"film": 1, "series": 1}
