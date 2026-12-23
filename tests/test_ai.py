"""Tests for core/ai.py and the /api/ai endpoints. OpenAI is never called: `ai._chat` is faked."""

import json

import pytest
from fastapi.testclient import TestClient

from api.app import create_app
from core import ai, db
from core.scraper import FilmPage

KEY = "sk-test-not-a-real-key"


def _fill(c):
    def add(n, title, year, rating=None, avg=3.5, watched=False, watchlist=False, fav=False, genre="Drama"):
        fid = f"https://boxd.it/{n}"
        c.execute("INSERT INTO films (film_id, title, year) VALUES (?, ?, ?)", (fid, title, year))
        c.execute("INSERT INTO user_films (film_id, rating, watched, in_watchlist, favorite) VALUES (?, ?, ?, ?, ?)",
                  (fid, rating, int(watched or rating is not None), int(watchlist), int(fav)))
        db.save_film_page(c, fid, FilmPage(url=fid, slug=n, title=title, year=year, avg_rating=avg, rating_count=10,
                                           review_count=1, genres=[genre, "Mystery"], directors=[f"Dir {n}"], cast=[]))

    for i in range(12):
        add(f"r{i}", f"Rated {i}", 2000 + i, rating=0.5 + (i % 10) / 2, genre="Horror" if i % 3 else "Drama")
    add("fav", "Favourite One", 1999, rating=5, fav=True)
    add("seen", "Seen It: The Movie", 2010, watched=True)
    add("wl", "Wanted Film", 1985, watchlist=True)
    c.commit()


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "ai.db")
    _fill(c)
    yield c
    c.close()


def fake_chat(batches):
    """Returns canned replies; records every call."""
    calls = []

    def chat(api_key, system, user, temperature, max_tokens, json_mode=False):
        calls.append({"key": api_key, "system": system, "user": user, "json": json_mode, "t": temperature})
        if system == ai.CONTEXT_SYSTEM:
            return "### Themes & moods\n- dread that builds slowly"
        if system == ai.RECS_SYSTEM:
            return json.dumps({"recommendations": batches.pop(0)})
        return "### Section\n- You like **things**."
    chat.calls = calls
    return chat


def rec(title, year=2001):
    return {"title": title, "year": year, "director": "D", "description": "d", "why_it_fits": "w"}


def test_prompt_reads_new_tables(conn):
    p = ai.taste_prompt(ai.ratings_data(conn))
    assert "All-time favourites" in p and "Favourite One (1999)" in p
    assert "Films rated 4.5 or 5 stars" in p and "Dir fav" in p
    assert "Horror / Mystery" in p or "Drama / Mystery" in p    # genre pairs


def test_needs_ten_ratings(tmp_path):
    c = db.connect(tmp_path / "empty.db")
    with pytest.raises(ai.NotEnoughRatings):
        ai.ratings_data(c)


def test_watch_later_filters_seen_flags_watchlist_and_retries(conn, monkeypatch):
    first = [rec("Rated 3"), rec("Seen It: The Movie"), rec("Wanted Film", 1985), rec("New A"), rec("new a")]
    second = [rec(f"Fresh {i}") for i in range(20)]
    chat = fake_chat([first, second])
    monkeypatch.setattr(ai, "_chat", chat)
    out = ai.generate_watch_later(conn, KEY, target=6)
    titles = [p["title"] for p in out["picks"]]
    assert titles == ["Wanted Film", "New A", "Fresh 0", "Fresh 1", "Fresh 2", "Fresh 3"]
    wanted = out["picks"][0]
    assert wanted["on_watchlist"] and wanted["id"] == "wl"
    recs_calls = [c for c in chat.calls if c["system"] == ai.RECS_SYSTEM]
    assert len(recs_calls) == 2 and all(c["json"] for c in recs_calls)
    assert recs_calls[1]["t"] > recs_calls[0]["t"]
    # The recommender never sees what you've watched: only the distilled signals.
    assert all("Rated 3" not in c["user"] and "Seen It" not in c["user"] for c in recs_calls)


def test_api_generates_saves_and_never_stores_key(tmp_path, monkeypatch):
    path = tmp_path / "api.db"
    c = db.connect(path)
    _fill(c)
    c.close()
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    chat = fake_chat([])
    monkeypatch.setattr(ai, "_chat", chat)
    client = TestClient(create_app(path, open_browser=lambda u: None))

    s = client.get("/api/ai").json()
    assert s["env_key"] is False and s["rated"] == 13 and s["results"]["taste"] is None
    assert client.post("/api/ai/taste").status_code == 400          # no key anywhere
    r = client.post("/api/ai/taste", headers={"X-OpenAI-Key": KEY})
    assert r.status_code == 200 and r.json()["content"].startswith("### Section") and not r.json()["stale"]
    assert chat.calls[-1]["key"] == KEY
    assert client.get("/api/ai").json()["results"]["taste"]["content"].startswith("### Section")
    assert KEY.encode() not in path.read_bytes()
    assert client.post("/api/ai/nonsense", headers={"X-OpenAI-Key": KEY}).status_code == 422

    monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
    assert client.post("/api/ai/roast").status_code == 200 and chat.calls[-1]["key"] == "sk-env"

    # A newer import marks saved insights as stale.
    c = db.connect(path)
    c.execute("INSERT INTO sync_runs (source, started_at) VALUES ('x.zip', '2999-01-01T00:00:00+00:00')")
    c.commit()
    c.close()
    assert client.get("/api/ai").json()["results"]["roast"]["stale"] is True
