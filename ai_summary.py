#!/usr/bin/env python3
"""
AI-powered film taste summary using OpenAI GPT-4o-mini.

Public API:
    build_taste_prompt(conn) -> str
    generate_taste_summary(prompt, api_key) -> str
"""

import sqlite3

from openai import OpenAI


# ── Data helpers ──────────────────────────────────────────────────────────────

def _get_top_rated_films(conn: sqlite3.Connection, min_rating: float = 4.5) -> list[dict]:
    rows = conn.execute("""
        SELECT
            m.movie_name,
            m.my_rating,
            m.average_rating,
            GROUP_CONCAT(DISTINCT mg.genre) AS genres,
            GROUP_CONCAT(DISTINCT md.director) AS directors
        FROM movies m
        LEFT JOIN movie_genres    mg ON m.input_url = mg.input_url
        LEFT JOIN movie_directors md ON m.input_url = md.input_url
        WHERE m.my_rating >= ?
        GROUP BY m.input_url
        ORDER BY m.my_rating DESC, m.movie_name
    """, (min_rating,)).fetchall()
    return [dict(r) for r in rows]


def _get_bottom_rated_films(conn: sqlite3.Connection, n: int = 15) -> list[dict]:
    rows = conn.execute("""
        SELECT
            m.movie_name,
            m.my_rating,
            GROUP_CONCAT(DISTINCT mg.genre) AS genres,
            GROUP_CONCAT(DISTINCT md.director) AS directors
        FROM movies m
        LEFT JOIN movie_genres    mg ON m.input_url = mg.input_url
        LEFT JOIN movie_directors md ON m.input_url = md.input_url
        WHERE m.my_rating IS NOT NULL
        GROUP BY m.input_url
        ORDER BY m.my_rating ASC, m.movie_name
        LIMIT ?
    """, (n,)).fetchall()
    return [dict(r) for r in rows]


def _get_top_directors(conn: sqlite3.Connection, n: int = 5) -> list[dict]:
    rows = conn.execute("""
        SELECT
            md.director,
            COUNT(DISTINCT md.input_url)  AS film_count,
            ROUND(AVG(m.my_rating), 2)    AS my_avg
        FROM movie_directors md
        JOIN movies m ON md.input_url = m.input_url
        WHERE m.my_rating IS NOT NULL
        GROUP BY md.director
        HAVING film_count >= 2
        ORDER BY my_avg DESC, film_count DESC
        LIMIT ?
    """, (n,)).fetchall()
    return [dict(r) for r in rows]


def _get_genre_extremes(conn: sqlite3.Connection, n: int = 5) -> tuple[list[dict], list[dict]]:
    rows = conn.execute("""
        SELECT
            mg.genre,
            COUNT(DISTINCT mg.input_url) AS film_count,
            ROUND(AVG(m.my_rating), 2)   AS my_avg
        FROM movie_genres mg
        JOIN movies m ON mg.input_url = m.input_url
        WHERE m.my_rating IS NOT NULL
        GROUP BY mg.genre
        ORDER BY my_avg DESC
    """).fetchall()
    data = [dict(r) for r in rows]
    return data[:n], data[-n:][::-1] if len(data) >= n else (data, [])


def _get_genre_pair_extremes(conn: sqlite3.Connection, n: int = 5) -> tuple[list[dict], list[dict]]:
    rows = conn.execute("""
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
    data = [dict(r) for r in rows]
    return data[:n], data[-n:][::-1] if len(data) >= n else (data, [])


def _get_contrarian_picks(conn: sqlite3.Connection, n: int = 5) -> tuple[list[dict], list[dict]]:
    overrated = conn.execute("""
        SELECT movie_name, my_rating, average_rating, rating_difference
        FROM movies
        WHERE rating_difference IS NOT NULL
          AND my_rating IS NOT NULL AND average_rating IS NOT NULL
        ORDER BY rating_difference DESC
        LIMIT ?
    """, (n,)).fetchall()
    underrated = conn.execute("""
        SELECT movie_name, my_rating, average_rating, rating_difference
        FROM movies
        WHERE rating_difference IS NOT NULL
          AND my_rating IS NOT NULL AND average_rating IS NOT NULL
        ORDER BY rating_difference ASC
        LIMIT ?
    """, (n,)).fetchall()
    return [dict(r) for r in overrated], [dict(r) for r in underrated]


# ── Format helpers ────────────────────────────────────────────────────────────

def _fmt_film_list(films: list[dict], include_community: bool = False) -> str:
    if not films:
        return "  (none)"
    lines = []
    for i, f in enumerate(films, 1):
        genres    = f.get("genres")    or "unknown genres"
        directors = f.get("directors") or "unknown director"
        rating    = f.get("my_rating")
        line = f"  {i}. {f['movie_name']} ({rating}/5) — {directors} — {genres}"
        if include_community and f.get("average_rating"):
            line += f" [community avg: {f['average_rating']:.2f}]"
        lines.append(line)
    return "\n".join(lines)


def _fmt_simple_list(items: list[dict], name_key: str, extra_keys: list[str]) -> str:
    if not items:
        return "  (none)"
    lines = []
    for i, item in enumerate(items, 1):
        extras = ", ".join(
            f"{k.replace('_', ' ')}: {item[k]}"
            for k in extra_keys
            if item.get(k) is not None
        )
        lines.append(f"  {i}. {item[name_key]} — {extras}")
    return "\n".join(lines)


# ── Public API ────────────────────────────────────────────────────────────────

def build_taste_prompt(conn: sqlite3.Connection) -> str:
    """
    Query the DB and return a structured prompt string for the OpenAI API.
    Raises RuntimeError if there are fewer than 10 rated films.
    """
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM movies WHERE my_rating IS NOT NULL"
    ).fetchone()
    total_rated = row["n"] if row else 0
    if total_rated < 10:
        raise RuntimeError(
            f"Only {total_rated} rated film(s) in the database. "
            "Sync and scrape at least 10 films before generating a taste summary."
        )

    top_films               = _get_top_rated_films(conn, min_rating=4.5)
    bottom_films            = _get_bottom_rated_films(conn, n=15)
    top_directors           = _get_top_directors(conn, n=5)
    top_genres, bot_genres  = _get_genre_extremes(conn, n=5)
    top_pairs,  bot_pairs   = _get_genre_pair_extremes(conn, n=5)
    overrated, underrated   = _get_contrarian_picks(conn, n=5)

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

## Films rated 4.5 or 5 stars ({len(top_films)} films)
{_fmt_film_list(top_films, include_community=True)}

## 15 lowest-rated films
{_fmt_film_list(bottom_films)}

## Top 5 directors (by your average rating, min. 2 films)
{_fmt_simple_list(top_directors, "director", ["film_count", "my_avg"])}

## Favourite genres (top 5 by your average rating)
{_fmt_simple_list(top_genres, "genre", ["film_count", "my_avg"])}

## Least favourite genres (bottom 5)
{_fmt_simple_list(bot_genres, "genre", ["film_count", "my_avg"])}

## Favourite genre combinations (top 5 pairs, min. 2 films)
{_fmt_simple_list(top_pairs, "genre_pair", ["film_count", "my_avg"])}

## Least favourite genre combinations (bottom 5 pairs)
{_fmt_simple_list(bot_pairs, "genre_pair", ["film_count", "my_avg"])}

## Films rated much higher than the community
(rating_difference = your rating minus community average)
{_fmt_simple_list(overrated, "movie_name", ["my_rating", "average_rating", "rating_difference"])}

## Films rated much lower than the community
{_fmt_simple_list(underrated, "movie_name", ["my_rating", "average_rating", "rating_difference"])}
""".strip()


def build_recs_prompt(taste_summary: str, watched_names: list[str]) -> str:
    """Build the recommendations prompt using the taste summary as context."""
    watched_list = ", ".join(watched_names)
    n = len(watched_names)
    return f"""You are a film curator. Based on the taste profile and already-watched list below, recommend 12 films this person should watch next.

For each film use exactly this format:

**Film Title** (Year) — *Director*
One sentence describing what the film is.
*Why it fits:* One sentence connecting it specifically to something in their taste profile.

Rules:
- Do NOT recommend any film from the Already Watched list
- Ground each "Why it fits" in something concrete from the taste profile — no generic praise
- Mix well-known and less-obvious picks; vary the eras
- No filler — every recommendation should genuinely fit

## Taste profile
{taste_summary}

## Already watched ({n} films — do not recommend any of these)
{watched_list}""".strip()


def generate_watch_later(prompt: str, api_key: str) -> str:
    """Call GPT-4o-mini for watch later recommendations, return markdown."""
    client = OpenAI(api_key=api_key)
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "system",
                "content": (
                    "You are a film curator making personalised recommendations. "
                    "Be specific and direct. "
                    "Output only the formatted recommendation list — no intro, no sign-off."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.5,
        max_tokens=1200,
    )
    return response.choices[0].message.content.strip()


def generate_taste_summary(prompt: str, api_key: str) -> str:
    """
    Send the prompt to GPT-4o-mini and return the markdown response.

    Raises openai.OpenAIError subclasses on API failures.
    """
    client = OpenAI(api_key=api_key)
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "system",
                "content": (
                    "You write film taste profiles for Letterboxd users — smart, warm, and specific. "
                    "You sound like someone who loves film and has actually seen these movies, not a summariser. "
                    "Output only the profile itself — no intro, no sign-off."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.7,
        max_tokens=550,
    )
    return response.choices[0].message.content.strip()
