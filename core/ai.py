"""AI insights over the new tables: taste profile, roast, and Watch Later picks (GPT-4o-mini).

Same prompts and settings as the Streamlit-era `ai_summary.py` (which still reads the legacy
tables until phase 7), with these changes:
  * reads `films` / `user_films` / `film_genres` / `film_people`, and adds your profile favourites;
  * Watch Later uses JSON mode and returns structured picks, flagging any already on your watchlist;
  * results are saved in `ai_results` so they survive a reload. The API key never is.

Every call is stateless: each reads straight from the DB. The model never sees the list of
watched films; Watch Later filters them out in Python by normalised title.
"""
from __future__ import annotations

import json
import re
import sqlite3
from datetime import datetime, timezone
from typing import Callable

from core.queries import code_from_film_id

MODEL = "gpt-4o-mini"
MIN_RATED = 10
KINDS = ("taste", "roast", "watch_later")
WATCH_LATER_TARGET = 12
WATCH_LATER_BATCH = 20
WATCH_LATER_RETRIES = 3
TOP_FILMS_CAP = 80   # 4.5★+ films sent; keeps the prompt bounded for big libraries


class NotEnoughRatings(RuntimeError):
    pass


# ── OpenAI ───────────────────────────────────────────────────────────────────

def _chat(api_key: str, system: str, user: str, temperature: float, max_tokens: int,
          json_mode: bool = False) -> str:
    """One chat completion. Tests replace this function."""
    from openai import OpenAI   # imported lazily so the rest of the app runs without it

    kw = {"response_format": {"type": "json_object"}} if json_mode else {}
    resp = OpenAI(api_key=api_key, timeout=90).chat.completions.create(
        model=MODEL,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=temperature,
        max_tokens=max_tokens,
        **kw,
    )
    return (resp.choices[0].message.content or "").strip()


# ── Data ─────────────────────────────────────────────────────────────────────

_FILM_COLS = """
    f.title, f.year, u.rating, f.avg_rating,
    (SELECT GROUP_CONCAT(genre, ', ') FROM film_genres g WHERE g.film_id = f.film_id) AS genres,
    (SELECT GROUP_CONCAT(name, ', ') FROM film_people p
      WHERE p.film_id = f.film_id AND p.role = 'director') AS directors
"""


def _rows(conn: sqlite3.Connection, sql: str, *params) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, params)]


def _extremes(rows: list[dict], n: int) -> tuple[list[dict], list[dict]]:
    """Top n and bottom n (worst first), never overlapping."""
    top = rows[:n]
    bottom = rows[max(n, len(rows) - n):][::-1]
    return top, bottom


def ratings_data(conn: sqlite3.Connection) -> dict:
    rated = conn.execute("SELECT COUNT(*) FROM user_films WHERE rating IS NOT NULL").fetchone()[0]
    if rated < MIN_RATED:
        raise NotEnoughRatings(
            f"Only {rated} rated film(s). Sync your export and fetch film details for at least {MIN_RATED}.")
    genre_rows = _rows(conn, """
        SELECT g.genre, COUNT(*) AS film_count, ROUND(AVG(u.rating), 2) AS my_avg
        FROM film_genres g JOIN user_films u USING (film_id)
        WHERE u.rating IS NOT NULL GROUP BY g.genre ORDER BY my_avg DESC, film_count DESC""")
    pair_rows = _rows(conn, """
        SELECT g1.genre || ' / ' || g2.genre AS genre_pair, COUNT(*) AS film_count,
               ROUND(AVG(u.rating), 2) AS my_avg
        FROM film_genres g1
        JOIN film_genres g2 ON g2.film_id = g1.film_id AND g1.genre < g2.genre
        JOIN user_films u ON u.film_id = g1.film_id
        WHERE u.rating IS NOT NULL GROUP BY genre_pair HAVING film_count >= 2
        ORDER BY my_avg DESC, film_count DESC""")
    contrarian = """
        SELECT f.title, f.year, u.rating AS my_rating, f.avg_rating AS average_rating,
               ROUND(u.rating - f.avg_rating, 2) AS rating_difference
        FROM user_films u JOIN films f USING (film_id)
        WHERE u.rating IS NOT NULL AND f.avg_rating IS NOT NULL
        ORDER BY rating_difference {} LIMIT 5"""
    return {
        "favourites": _rows(conn, f"SELECT {_FILM_COLS} FROM user_films u JOIN films f USING (film_id) "
                                  "WHERE u.favorite ORDER BY f.title"),
        "top_films": _rows(conn, f"""SELECT {_FILM_COLS} FROM user_films u JOIN films f USING (film_id)
                                     WHERE u.rating >= 4.5
                                     ORDER BY u.rating DESC, u.rated_at DESC, f.title LIMIT ?""", TOP_FILMS_CAP),
        "bottom_films": _rows(conn, f"""SELECT {_FILM_COLS} FROM user_films u JOIN films f USING (film_id)
                                        WHERE u.rating IS NOT NULL ORDER BY u.rating, f.title LIMIT 15"""),
        "top_directors": _rows(conn, """
            SELECT p.name AS director, COUNT(DISTINCT p.film_id) AS film_count, ROUND(AVG(u.rating), 2) AS my_avg
            FROM film_people p JOIN user_films u USING (film_id)
            WHERE p.role = 'director' AND u.rating IS NOT NULL
            GROUP BY p.name HAVING film_count >= 2 ORDER BY my_avg DESC, film_count DESC LIMIT 5"""),
        "genres": _extremes(genre_rows, 5),
        "pairs": _extremes(pair_rows, 5),
        "overrated": _rows(conn, contrarian.format("DESC")),
        "underrated": _rows(conn, contrarian.format("ASC")),
    }


def _title(f: dict) -> str:
    return f"{f['title']} ({f['year']})" if f.get("year") else f["title"]


def _fmt_films(films: list[dict], crowd: bool = False) -> str:
    if not films:
        return "  (none)"
    out = []
    for i, f in enumerate(films, 1):
        line = (f"  {i}. {_title(f)}" + (f" ({f['rating']}/5)" if f.get("rating") is not None else "")
                + f" — {f.get('directors') or 'unknown director'} — {f.get('genres') or 'unknown genres'}")
        if crowd and f.get("avg_rating"):
            line += f" [community avg: {f['avg_rating']:.2f}]"
        out.append(line)
    return "\n".join(out)


def _fmt_simple(items: list[dict], name_key: str, extra: list[str]) -> str:
    if not items:
        return "  (none)"
    return "\n".join(
        f"  {i}. {_title(it) if name_key == 'title' else it[name_key]} — "
        + ", ".join(f"{k.replace('_', ' ')}: {it[k]}" for k in extra if it.get(k) is not None)
        for i, it in enumerate(items, 1))


def data_section(d: dict) -> str:
    (top_g, bot_g), (top_p, bot_p) = d["genres"], d["pairs"]
    fav = f"## All-time favourites (pinned on their profile)\n{_fmt_films(d['favourites'])}\n\n" if d["favourites"] else ""
    return f"""{fav}## Films rated 4.5 or 5 stars ({len(d['top_films'])} films)
{_fmt_films(d['top_films'], crowd=True)}

## 15 lowest-rated films
{_fmt_films(d['bottom_films'])}

## Top 5 directors (by your average rating, min. 2 films)
{_fmt_simple(d['top_directors'], "director", ["film_count", "my_avg"])}

## Favourite genres (top 5 by your average rating)
{_fmt_simple(top_g, "genre", ["film_count", "my_avg"])}

## Least favourite genres (bottom 5)
{_fmt_simple(bot_g, "genre", ["film_count", "my_avg"])}

## Favourite genre combinations (top 5 pairs, min. 2 films)
{_fmt_simple(top_p, "genre_pair", ["film_count", "my_avg"])}

## Least favourite genre combinations (bottom 5 pairs)
{_fmt_simple(bot_p, "genre_pair", ["film_count", "my_avg"])}

## Films rated much higher than the community
(rating_difference = your rating minus community average)
{_fmt_simple(d['overrated'], "title", ["my_rating", "average_rating", "rating_difference"])}

## Films rated much lower than the community
{_fmt_simple(d['underrated'], "title", ["my_rating", "average_rating", "rating_difference"])}"""


# ── Prompts (unchanged from ai_summary.py) ───────────────────────────────────

TASTE_SYSTEM = ("You write film taste profiles for Letterboxd users — smart, warm, and specific. "
                "You sound like someone who loves film and has actually seen these movies, not a summariser. "
                "Output only the profile itself — no intro, no sign-off.")

ROAST_SYSTEM = ("You roast Letterboxd users' film taste — playfully savage, deeply specific, genuinely funny. "
                "You know film well enough that your burns land because they're accurate, not just mean. "
                "Output only the roast itself — no intro, no sign-off, no disclaimers.")

CONTEXT_SYSTEM = ("You extract abstract thematic signals from film rating data. "
                  "Output only structured signals — no film titles, no director names, "
                  "no actor names, no proper nouns, no commentary, no intro or sign-off.")

RECS_SYSTEM = ("You are a film curator making personalised recommendations. "
               "Output only valid JSON — no markdown fences, no commentary.")


def taste_prompt(d: dict) -> str:
    return f"""Using the Letterboxd rating data below, write a film taste profile for this user.

This profile will be used to power personalised film recommendations, so it should capture genuine taste signals — not just what they've seen, but what seems to excite them.

Structure it as 4–5 short themed sections, each with a one-line header (using ###) and 2–3 tight bullets or a sentence + bullets. Suggested sections (adapt based on what the data actually supports):
- **Genres & combinations** — what genre territory do they gravitate toward, and which combos land best
- **Directors** — any auteur patterns; what does their favourite directors' work have in common
- **What draws them in** — recurring themes, moods, or storytelling modes (e.g. slow-burn tension, unreliable narrators, non-linear structure) — infer from the film/genre patterns, be specific
- **Contrarian radar** — where they diverge from consensus; frame these as interesting, not as hot takes
- End with a single italicised *taste fingerprint* sentence — the kind of thing you'd write in a Letterboxd bio

Tone: warm, curious, and specific. Like a knowledgeable friend writing about your taste, not a critic filing a review. Second person ("You…"). No clichés — ban phrases like "masterful storytelling", "cinematic journey", "keen eye for", or anything implying the mundane becomes magical.

Use **bold** for film titles, *italics* for director names. Aim for ~250 words total.

---

{data_section(d)}"""


def roast_prompt(d: dict) -> str:
    return f"""Using the Letterboxd rating data below, write a savage but affectionate roast of this person's film taste.

You are the evil twin of a thoughtful film critic — you genuinely know film, but you're here to tease, not educate. Dig into the specific data: mock their genre obsessions, call out their contrarian ratings, gently destroy their taste in a way that only lands because it's so accurate.

Structure it as 4–5 short sections with punchy one-line headers (using ###). Go after:
- Their genre comfort zone (do they have range, or are they basically a one-trick pony?)
- Their director loyalties (are they a disciple or just obsessed?)
- Their contrarian picks — where they dramatically over or underrated films vs the community
- Any glaring blind spots or embarrassing patterns in the lowest-rated films
- End with a single italicised *roast verdict* sentence — the kind of thing their film-snob friend would text them

Tone: playful, specific, witty. Punch at the taste, not the person. Second person ("You…"). No generic jabs — every burn should be grounded in the actual data. The goal is that they read it and laugh because it's true.

Use **bold** for film titles, *italics* for director names. Aim for ~250 words total.

---

{data_section(d)}"""


def context_prompt(d: dict) -> str:
    return ("From the Letterboxd rating data below, extract this viewer's core taste "
            "preferences as abstract signals for a personalised film recommender.\n\n"
            "Output ONLY structured bullet points under exactly these five headers:\n"
            "### Themes & moods\n### Narrative preferences\n### Stylistic tendencies\n"
            "### Pacing preferences\n### What to avoid\n\n"
            "Rules:\n"
            "- No film titles, director names, actor names, or any other proper nouns\n"
            "- Every bullet must be specific — avoid generic descriptors like 'enjoys drama' "
            "unless immediately qualified with a precise distinguishing trait\n"
            "- Preserve nuance: if the viewer has contradictory preferences (e.g. loves both "
            "slow-burn and tightly-plotted thrillers), capture both\n\n"
            f"## Rating data\n{data_section(d)}")


def recs_prompt(context: str, n: int = WATCH_LATER_BATCH) -> str:
    return f"""You are a film curator. Using the viewer taste signals below, recommend {n} films.

Return ONLY a JSON object with a single key "recommendations" whose value is an array of exactly {n} objects. Each object must have these keys:
  "title"       — string, the film's exact title (no year appended)
  "year"        — integer, release year
  "director"    — string, primary director
  "description" — string, one sentence describing what the film is
  "why_it_fits" — string, one sentence connecting specifically to the taste signals

Do not include any text outside the JSON object.

Priorities:
- Prioritise films that match tone, structure, and emotional texture — not just genre overlap.
- Do NOT default to widely popular or critically acclaimed films unless they strongly match these specific taste signals.
- If you are uncertain whether a film might already be in the viewer's history, choose a different film.

## Viewer taste signals
{context}"""


# ── Generation ───────────────────────────────────────────────────────────────

def generate_taste(conn: sqlite3.Connection, api_key: str) -> str:
    return _chat(api_key, TASTE_SYSTEM, taste_prompt(ratings_data(conn)), 0.7, 550)


def generate_roast(conn: sqlite3.Connection, api_key: str) -> str:
    return _chat(api_key, ROAST_SYSTEM, roast_prompt(ratings_data(conn)), 0.9, 600)


def normalize_title(title: str) -> str:
    """Lowercase, drop a trailing (year) and punctuation, for matching titles."""
    title = re.sub(r"\s*\(\d{4}\)$", "", title or "")
    return re.sub(r"[^\w\s]", "", title.lower()).strip()


def _parse_recs(raw: str) -> list[dict]:
    raw = re.sub(r"^```[a-z]*\n?|\n?```$", "", raw.strip(), flags=re.MULTILINE)
    data = json.loads(raw)
    recs = data.get("recommendations", []) if isinstance(data, dict) else data
    return [r for r in recs if isinstance(r, dict) and r.get("title")]


def generate_watch_later(conn: sqlite3.Connection, api_key: str, target: int = WATCH_LATER_TARGET,
                         on_progress: Callable[[str], None] | None = None) -> dict:
    """Distil title-free taste signals, then ask for candidates until `target` unwatched ones.

    Watched or rated films are dropped in Python by normalised title. Picks already on your
    watchlist are kept and flagged with the film's id, so the UI can open them.
    """
    report = on_progress or (lambda _m: None)
    d = ratings_data(conn)
    report("Distilling your taste into signals…")
    context = _chat(api_key, CONTEXT_SYSTEM, context_prompt(d), 0.3, 500)

    seen_titles = {normalize_title(r[0]) for r in conn.execute(
        "SELECT f.title FROM user_films u JOIN films f USING (film_id) WHERE u.watched OR u.rating IS NOT NULL")}
    watchlist = {}
    for fid, title, year in conn.execute(
            "SELECT f.film_id, f.title, f.year FROM user_films u JOIN films f USING (film_id) WHERE u.in_watchlist"):
        watchlist.setdefault(normalize_title(title), []).append((fid, year))

    prompt = recs_prompt(context)
    picks: list[dict] = []
    taken: set[str] = set()
    for attempt in range(WATCH_LATER_RETRIES):
        report(f"Asking for {WATCH_LATER_BATCH} candidates (attempt {attempt + 1} of {WATCH_LATER_RETRIES})…")
        try:
            batch = _parse_recs(_chat(api_key, RECS_SYSTEM, prompt, 0.7 + attempt * 0.1, 2500, json_mode=True))
        except (json.JSONDecodeError, AttributeError, TypeError):
            continue
        for r in batch:
            key = normalize_title(str(r["title"]))
            if not key or key in seen_titles or key in taken:
                continue
            taken.add(key)
            year = r.get("year") if isinstance(r.get("year"), int) else None
            match = next((fid for fid, y in watchlist.get(key, [])
                          if year is None or y is None or abs(y - year) <= 1), None)
            picks.append({
                "title": str(r["title"]), "year": year, "director": r.get("director") or None,
                "description": r.get("description") or "", "why_it_fits": r.get("why_it_fits") or "",
                "id": code_from_film_id(match) if match else None, "on_watchlist": match is not None,
            })
            if len(picks) >= target:
                return {"picks": picks, "signals": context}
    if not picks:
        raise RuntimeError("The model didn't return any usable picks. Try again.")
    return {"picks": picks, "signals": context}   # fewer than target: still worth showing


# ── Saved results ────────────────────────────────────────────────────────────

def save_result(conn: sqlite3.Connection, kind: str, content: str | dict) -> dict:
    created = datetime.now(timezone.utc).isoformat(timespec="seconds")
    body = json.dumps(content) if isinstance(content, dict) else content
    with conn:
        conn.execute("INSERT INTO ai_results (kind, created_at, model, content) VALUES (?, ?, ?, ?)",
                     (kind, created, MODEL, body))
    return latest_results(conn)[kind]


def latest_results(conn: sqlite3.Connection) -> dict:
    """Newest result per kind, flagged stale if an import landed after it."""
    last_sync = conn.execute("SELECT MAX(started_at) FROM sync_runs").fetchone()[0]
    out: dict = {k: None for k in KINDS}
    for kind, created, model, content in conn.execute("""
            SELECT kind, created_at, model, content FROM ai_results a
            WHERE id = (SELECT MAX(id) FROM ai_results b WHERE b.kind = a.kind)"""):
        if kind in out:
            out[kind] = {
                "created_at": created, "model": model,
                "content": json.loads(content) if kind == "watch_later" else content,
                "stale": bool(last_sync and last_sync > created),
            }
    return out
