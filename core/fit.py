"""Fit score: how much you'd likely rate an unwatched film, with reasons.

Model (deliberately simple and explainable):

    predicted = crowd_avg + your_bias + Σ_type  weight[type] × mean(effect[value] for values of that type)

* your_bias      — how far above/below the crowd you rate on average.
* effect[value]  — your average residual (rating − crowd − bias) on rated films with that
                   director / genre / lead actor / country / decade, shrunk toward 0 by
                   SHRINK[type] pseudo-films, so one-off opinions count for little.

Check it with `python -m core.fit` (leave-one-out over your rated films). On 607 rated films
(Dec 2026) mean absolute error was 0.436 stars vs 0.493 for "crowd average + your bias", about
12% better. `--tune` found only 0.429 by pushing weights to the grid edges, so the more
conservative hand-set values below are kept to avoid overfitting.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass

TYPES = ("director", "genre", "actor", "country", "decade")
LEAD_BILLING = 5        # actors billed in the top N count as "leads"; unknown billing counts too

# Tuned by leave-one-out (see evaluate()). Re-tune if you change features.
WEIGHTS = {"director": 0.8, "genre": 0.6, "actor": 0.5, "country": 0.3, "decade": 0.3}
SHRINK = {"director": 2.0, "genre": 6.0, "actor": 3.0, "country": 6.0, "decade": 8.0}

MIN_REASON_FILMS = 2
MIN_REASON_EFFECT = 0.1


@dataclass
class Prediction:
    rating: float                 # predicted rating, 0.5–5
    vs_crowd: float               # rating − crowd average
    reasons: list[dict]           # strongest drivers first: kind, label, effect, films


def _features(conn: sqlite3.Connection, film_ids: list[str] | None = None) -> dict[str, dict[str, set]]:
    """film_id -> {type: set(values)} for the model's feature types."""
    feats: dict[str, dict[str, set]] = defaultdict(lambda: {t: set() for t in TYPES})
    where, params = "", []
    if film_ids is not None:
        if not film_ids:
            return {}
        where = f"WHERE film_id IN ({','.join('?' * len(film_ids))})"
        params = film_ids
    for fid, g in conn.execute(f"SELECT film_id, genre FROM film_genres {where}", params):
        feats[fid]["genre"].add(g)
    for fid, c in conn.execute(f"SELECT film_id, name FROM film_countries {where}", params):
        feats[fid]["country"].add(c)
    for fid, name, role, billing in conn.execute(
            f"SELECT film_id, name, role, billing FROM film_people {where}", params):
        if role == "director":
            feats[fid]["director"].add(name)
        elif billing is None or billing < LEAD_BILLING:
            feats[fid]["actor"].add(name)
    for fid, year in conn.execute(f"SELECT film_id, year FROM films {where}", params):
        if year:
            feats[fid]["decade"].add(f"{year // 10 * 10}s")
    return feats


class FitModel:
    def __init__(self, conn: sqlite3.Connection, weights=WEIGHTS, shrink=SHRINK):
        self.weights, self.shrink = weights, shrink
        rows = conn.execute("""
            SELECT u.film_id, u.rating, f.avg_rating FROM user_films u JOIN films f USING (film_id)
            WHERE u.rating IS NOT NULL AND f.avg_rating IS NOT NULL""").fetchall()
        self.rated = {r[0]: (r[1], r[2]) for r in rows}
        self.feats = _features(conn, list(self.rated)) if self.rated else {}
        diffs = [r - a for r, a in self.rated.values()]
        self.n = len(diffs)
        self.diff_sum = sum(diffs)
        self.bias = self.diff_sum / self.n if self.n else 0.0
        # residual sums and counts per (type, value)
        self.sums: dict[tuple[str, str], float] = defaultdict(float)
        self.counts: dict[tuple[str, str], int] = defaultdict(int)
        for fid, (r, a) in self.rated.items():
            resid = r - a - self.bias
            for t, values in self.feats.get(fid, {}).items():
                for v in values:
                    self.sums[(t, v)] += resid
                    self.counts[(t, v)] += 1

    def _effect(self, t: str, v: str, exclude: tuple[float, int] = (0.0, 0)) -> tuple[float, int]:
        n = self.counts.get((t, v), 0) - exclude[1]
        if n <= 0:
            return 0.0, 0
        return (self.sums[(t, v)] - exclude[0]) / (n + self.shrink[t]), n

    def predict(self, crowd_avg: float | None, feats: dict[str, set] | None,
                _exclude: tuple[str, float] | None = None) -> Prediction | None:
        """_exclude=(film_id, residual) removes a rated film from its own stats (leave-one-out)."""
        if crowd_avg is None or not self.n:
            return None
        bias = self.bias
        if _exclude:
            fid, resid = _exclude
            r, a = self.rated[fid]
            bias = (self.diff_sum - (r - a)) / (self.n - 1)
        total, reasons = 0.0, []
        for t in TYPES:
            values = (feats or {}).get(t) or set()
            effects = []
            for v in values:
                ex = (resid, 1) if _exclude and v in self.feats.get(_exclude[0], {}).get(t, ()) else (0.0, 0)
                e, n = self._effect(t, v, ex)
                if n:
                    effects.append((e, n, v))
            if not effects:
                continue
            contrib = self.weights[t] * sum(e for e, _, _ in effects) / len(effects)
            total += contrib
            for e, n, v in effects:
                if n >= MIN_REASON_FILMS and abs(e) >= MIN_REASON_EFFECT:
                    impact = self.weights[t] * e / len(effects)   # this value's share of the prediction
                    reasons.append(({"kind": t, "label": v, "effect": round(e, 2), "films": n}, impact))
        rating = max(0.5, min(5.0, crowd_avg + bias + total))
        reasons.sort(key=lambda ri: -abs(ri[1]))
        return Prediction(rating=round(rating, 2), vs_crowd=round(rating - crowd_avg, 2),
                          reasons=[r for r, _ in reasons[:5]])

    def predict_films(self, conn: sqlite3.Connection, films: list[dict]) -> dict[str, Prediction]:
        """Predictions for film dicts with film_id + avg_rating (unrated films only)."""
        ids = [f["film_id"] for f in films if f.get("rating") is None]
        feats = _features(conn, ids)
        out = {}
        for f in films:
            if f.get("rating") is None:
                p = self.predict(f.get("avg_rating"), feats.get(f["film_id"]))
                if p:
                    out[f["film_id"]] = p
        return out


# ── Evaluation ────────────────────────────────────────────────────────────────

def evaluate(conn: sqlite3.Connection, weights=WEIGHTS, shrink=SHRINK) -> dict:
    """Leave-one-out over your rated films: mean absolute error of the fit model vs baselines."""
    m = FitModel(conn, weights, shrink)
    if m.n < 10:
        return {"films": m.n}
    err_model = err_bias = err_crowd = 0.0
    for fid, (r, a) in m.rated.items():
        bias_loo = (m.diff_sum - (r - a)) / (m.n - 1)
        resid = r - a - m.bias   # residual as it was added to the sums
        p = m.predict(a, m.feats.get(fid), _exclude=(fid, resid))
        err_model += abs(p.rating - r)
        err_bias += abs(max(0.5, min(5.0, a + bias_loo)) - r)
        err_crowd += abs(a - r)
    n = m.n
    return {"films": n, "mae_model": round(err_model / n, 3), "mae_crowd_plus_bias": round(err_bias / n, 3),
            "mae_crowd": round(err_crowd / n, 3)}


def tune(conn: sqlite3.Connection) -> tuple[dict, dict, dict]:
    """Coordinate search over weights and shrinkage minimising leave-one-out error."""
    w, s = dict(WEIGHTS), dict(SHRINK)
    best = evaluate(conn, w, s)["mae_model"]
    for _ in range(3):
        for t in TYPES:
            for grid, key in ((w, [0.0, 0.2, 0.3, 0.5, 0.6, 0.8, 1.0]), (s, [1.0, 2.0, 3.0, 4.0, 6.0, 8.0, 12.0])):
                for val in key:
                    trial = dict(grid)
                    trial[t] = val
                    score = evaluate(conn, trial if grid is w else w, trial if grid is s else s)["mae_model"]
                    if score < best - 1e-4:
                        best = score
                        grid[t] = val
    return w, s, evaluate(conn, w, s)


if __name__ == "__main__":
    import argparse
    import json

    from core import db

    p = argparse.ArgumentParser(prog="python -m core.fit")
    p.add_argument("--db", default=str(db.DB_PATH))
    p.add_argument("--tune", action="store_true", help="search weights/shrinkage (slow-ish)")
    a = p.parse_args()
    conn = db.connect(a.db)
    if a.tune:
        w, s, result = tune(conn)
        print(json.dumps({"weights": w, "shrink": s, "result": result}, indent=2))
    else:
        print(json.dumps(evaluate(conn), indent=2))
