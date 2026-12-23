"""Tests for core/fit.py on a synthetic history with a known taste."""

import random

import pytest

from core import db
from core.fit import FitModel, evaluate
from core.scraper import FilmPage


@pytest.fixture
def conn(tmp_path):
    """200 rated films. The viewer loves director 'Auteur' (+1 vs crowd), dislikes genre 'Horror'
    (−1), and is otherwise noisy around the crowd. Plus 3 unrated watchlist films."""
    c = db.connect(tmp_path / "fit.db")
    rng = random.Random(7)
    directors = ["Auteur", "Hack", "Journeyman", "Other"]
    genres = ["Drama", "Horror", "Comedy", "Thriller"]

    def add(fid, title, year, avg, director, genre, rating=None, watchlist=False):
        c.execute("INSERT INTO films (film_id, title, year) VALUES (?, ?, ?)", (fid, title, year))
        c.execute("INSERT INTO user_films (film_id, rating, watched, in_watchlist) VALUES (?, ?, ?, ?)",
                  (fid, rating, int(rating is not None), int(watchlist)))
        db.save_film_page(c, fid, FilmPage(url=fid, slug=fid, title=title, year=year, avg_rating=avg,
                                           rating_count=1000, review_count=1, genres=[genre],
                                           directors=[director], cast=[f"Actor{rng.randint(0, 40)}"]))

    for i in range(200):
        d, g = rng.choice(directors), rng.choice(genres)
        avg = round(rng.uniform(2.5, 4.2), 2)
        taste = (1.0 if d == "Auteur" else 0) + (-1.0 if g == "Horror" else 0)
        r = min(5, max(0.5, round((avg + taste + rng.gauss(0, 0.3)) * 2) / 2))
        add(f"https://boxd.it/r{i}", f"Rated {i}", 1990 + i % 30, avg, d, g, rating=r)
    add("https://boxd.it/w1", "Auteur Drama", 2000, 3.5, "Auteur", "Drama", watchlist=True)
    add("https://boxd.it/w2", "Hack Horror", 2000, 3.5, "Hack", "Horror", watchlist=True)
    add("https://boxd.it/w3", "Unknown", 2000, 3.5, "Newcomer", "Western", watchlist=True)
    c.commit()
    yield c
    c.close()


def test_learns_known_taste_and_explains_it(conn):
    m = FitModel(conn)
    preds = m.predict_films(conn, [{"film_id": f"https://boxd.it/w{i}", "avg_rating": 3.5, "rating": None} for i in (1, 2, 3)])
    loved, hated, neutral = preds["https://boxd.it/w1"], preds["https://boxd.it/w2"], preds["https://boxd.it/w3"]
    assert loved.rating > neutral.rating > hated.rating
    assert loved.vs_crowd > 0.4 and hated.vs_crowd < -0.4
    assert abs(neutral.vs_crowd) < 0.3           # nothing known: stays near crowd + bias
    assert loved.reasons[0]["label"] == "Auteur" and loved.reasons[0]["effect"] > 0
    assert any(r["label"] == "Horror" and r["effect"] < 0 for r in hated.reasons)
    assert not [r for r in neutral.reasons if r["kind"] in ("director", "genre")]  # unseen director/genre


def test_leave_one_out_beats_baselines(conn):
    r = evaluate(conn)
    assert r["films"] == 200
    assert r["mae_model"] < r["mae_crowd_plus_bias"] - 0.15


def test_no_prediction_without_crowd_average(conn):
    assert FitModel(conn).predict(None, {"director": {"Auteur"}}) is None
