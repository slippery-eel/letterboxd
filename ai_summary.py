#!/usr/bin/env python3
"""
AI-powered film taste summary using OpenAI GPT-4o-mini.

Public API:
    build_taste_prompt(conn) -> str          # human-facing taste profile input
    generate_taste_summary(prompt, api_key) -> str

    build_recommender_context(conn) -> str   # abstract, title-free machine context
    build_recs_prompt(recommender_context, watched_names) -> str
    generate_watch_later(prompt, api_key, watched_names) -> str
"""

import json
import re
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


def _get_top_directors(conn: sqlite3.Connection, n: int = 8) -> list[dict]:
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


def _normalize_title(title: str) -> str:
    """Lowercase, strip year suffix, remove punctuation for fuzzy comparison."""
    title = re.sub(r'\s*\(\d{4}\)$', '', title)
    return re.sub(r'[^\w\s]', '', title.lower()).strip()


def _recs_to_markdown(recs: list[dict]) -> str:
    """Convert validated JSON recommendation objects to display markdown."""
    lines = []
    for rec in recs:
        lines.append(f"**{rec['title']}** ({rec['year']}) — *{rec['director']}*")
        lines.append(rec["description"])
        lines.append(f"*Why it fits:* {rec['why_it_fits']}")
        lines.append("")
    return "\n".join(lines).strip()


# ── Public API ────────────────────────────────────────────────────────────────

def _build_ratings_data(conn: sqlite3.Connection) -> tuple:
    """Fetch and return all rating data used by taste/roast prompts. Raises if < 10 films."""
    row = conn.execute(
        "SELECT COUNT(*) AS n FROM movies WHERE my_rating IS NOT NULL"
    ).fetchone()
    total_rated = row["n"] if row else 0
    if total_rated < 10:
        raise RuntimeError(
            f"Only {total_rated} rated film(s) in the database. "
            "Sync and scrape at least 10 films before generating a profile."
        )
    return (
        _get_top_rated_films(conn, min_rating=4.5),
        _get_bottom_rated_films(conn, n=15),
        _get_top_directors(conn, n=5),
        *_get_genre_extremes(conn, n=5),
        *_get_genre_pair_extremes(conn, n=5),
        *_get_contrarian_picks(conn, n=5),
    )


def _ratings_data_section(
    top_films, bottom_films, top_directors,
    top_genres, bot_genres, top_pairs, bot_pairs,
    overrated, underrated,
) -> str:
    return f"""## Films rated 4.5 or 5 stars ({len(top_films)} films)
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
{_fmt_simple_list(underrated, "movie_name", ["my_rating", "average_rating", "rating_difference"])}"""


def build_taste_prompt(conn: sqlite3.Connection) -> str:
    """Query the DB and return a structured prompt for the human-facing taste profile."""
    data = _build_ratings_data(conn)
    data_section = _ratings_data_section(*data)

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

{data_section}
""".strip()


def build_roast_prompt(conn: sqlite3.Connection) -> str:
    """Query the DB and return a structured prompt for the playful roast profile."""
    data = _build_ratings_data(conn)
    data_section = _ratings_data_section(*data)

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

{data_section}
""".strip()


def build_recommender_context(conn: sqlite3.Connection) -> str:
    """
    Build an abstract, title-free taste signal context for the recommender.
    Contains only genre, director, and pattern signals — no specific film titles
    that could prime the model to re-recommend watched films.
    """
    top_directors           = _get_top_directors(conn, n=8)
    top_genres, bot_genres  = _get_genre_extremes(conn, n=5)
    top_pairs,  bot_pairs   = _get_genre_pair_extremes(conn, n=5)

    return f"""## Viewer taste signals

### Highest-rated genres (personal avg, min. 2 films)
{_fmt_simple_list(top_genres, "genre", ["film_count", "my_avg"])}

### Lowest-rated genres
{_fmt_simple_list(bot_genres, "genre", ["film_count", "my_avg"])}

### Best genre combinations (min. 2 films)
{_fmt_simple_list(top_pairs, "genre_pair", ["film_count", "my_avg"])}

### Worst genre combinations
{_fmt_simple_list(bot_pairs, "genre_pair", ["film_count", "my_avg"])}

### Favourite directors (personal avg, min. 2 films)
{_fmt_simple_list(top_directors, "director", ["film_count", "my_avg"])}""".strip()


def build_recs_prompt(recommender_context: str, n: int = 20) -> str:
    """Build the recommendations prompt from taste signals.

    Requests more than 12 so Python can filter watched films without relying on the model.
    """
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
{recommender_context}""".strip()


def _call_api(client: OpenAI, prompt: str, temperature: float) -> list[dict]:
    """Single fresh API call. Returns parsed JSON list."""
    raw = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "system",
                "content": (
                    "You are a film curator making personalised recommendations. "
                    "Output only valid JSON — no markdown fences, no commentary."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        temperature=temperature,
        max_tokens=2500,
    ).choices[0].message.content.strip()
    raw = re.sub(r'^```[a-z]*\n?', '', raw, flags=re.MULTILINE)
    raw = re.sub(r'\n?```$', '', raw, flags=re.MULTILINE)
    result = json.loads(raw)
    if isinstance(result, dict) and "recommendations" in result:
        return result["recommendations"]
    return result


def generate_watch_later(
    prompt: str,
    api_key: str,
    watched_names: list[str],
    target: int = 12,
    on_progress: callable = None,
) -> str:
    """
    Call GPT-4o-mini for watch later recommendations.

    Oversamples (asks for more than target) so Python can filter watched films
    without relying on the model to do exclusion work. Retries only when there
    aren't enough clean candidates, accumulating results across attempts.
    Raises RuntimeError if target cannot be reached after MAX_RETRIES.

    on_progress(msg): optional callback called at each meaningful step.
    """
    def _report(msg: str):
        if on_progress:
            on_progress(msg)

    client = OpenAI(api_key=api_key)
    watched_normalized = {_normalize_title(n) for n in watched_names}

    BATCH_SIZE = target + 8   # oversample headroom
    MAX_RETRIES = 3
    clean: list[dict] = []
    seen_clean: set[str] = set()

    print(f"[watch_later] context length: {len(prompt)} chars")

    for attempt in range(MAX_RETRIES):
        temperature = 0.7 + attempt * 0.1
        attempt_label = f"attempt {attempt + 1} of {MAX_RETRIES}" if attempt > 0 else "attempt 1"
        _report(f"Asking GPT for {BATCH_SIZE} candidates ({attempt_label})…")

        try:
            batch = _call_api(client, prompt, temperature)
        except (json.JSONDecodeError, Exception):
            if attempt == MAX_RETRIES - 1:
                raise RuntimeError(
                    f"Model did not return valid JSON after {MAX_RETRIES} attempts."
                )
            _report("Invalid response — retrying…")
            continue

        print(f"[watch_later] attempt {attempt + 1}: got {len(batch)} candidates")
        before = len(clean)
        for rec in batch:
            key = _normalize_title(rec.get("title", ""))
            if not key:
                continue
            if key in watched_normalized:
                continue
            if key in seen_clean:
                continue
            clean.append(rec)
            seen_clean.add(key)
            if len(clean) >= target:
                _report(f"Found {target} clean picks — done.")
                print(f"[watch_later] done after {attempt + 1} attempt(s), {len(clean)} clean picks")
                return _recs_to_markdown(clean[:target])

        added = len(clean) - before
        skipped = len(batch) - added
        print(f"[watch_later] filtered: {added} added, {skipped} skipped, {len(clean)}/{target} accumulated")
        _report(f"Got {len(batch)} candidates — {added} new, {skipped} already watched or duplicate. {len(clean)}/{target} collected.")

    print(f"[watch_later] FAILED: only {len(clean)}/{target} after {MAX_RETRIES} attempts")
    raise RuntimeError(
        f"Could only find {len(clean)} unwatched recommendations after {MAX_RETRIES} attempts "
        f"(need {target}). Try regenerating."
    )


def build_recommender_context_from_db(conn: sqlite3.Connection, api_key: str) -> str:
    """
    Build a title-free, abstract recommender context directly from the DB.

    Stateless — does not depend on session state or a prior taste profile call.
    Uses the same raw rating data as the taste profile but distils it into
    abstract thematic signals via GPT (no proper nouns in the output).
    """
    data = _build_ratings_data(conn)
    data_section = _ratings_data_section(*data)

    client = OpenAI(api_key=api_key)
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "system",
                "content": (
                    "You extract abstract thematic signals from film rating data. "
                    "Output only structured signals — no film titles, no director names, "
                    "no actor names, no proper nouns, no commentary, no intro or sign-off."
                ),
            },
            {
                "role": "user",
                "content": (
                    "From the Letterboxd rating data below, extract this viewer's core taste "
                    "preferences as abstract signals for a personalised film recommender.\n\n"
                    "Output ONLY structured bullet points under exactly these five headers:\n"
                    "### Themes & moods\n"
                    "### Narrative preferences\n"
                    "### Stylistic tendencies\n"
                    "### Pacing preferences\n"
                    "### What to avoid\n\n"
                    "Rules:\n"
                    "- No film titles, director names, actor names, or any other proper nouns\n"
                    "- Every bullet must be specific — avoid generic descriptors like 'enjoys drama' "
                    "unless immediately qualified with a precise distinguishing trait\n"
                    "- Preserve nuance: if the viewer has contradictory preferences (e.g. loves both "
                    "slow-burn and tightly-plotted thrillers), capture both\n\n"
                    f"## Rating data\n{data_section}"
                ),
            },
        ],
        temperature=0.3,
        max_tokens=500,
    )
    return response.choices[0].message.content.strip()


def distil_recommender_context(taste_summary: str, api_key: str) -> str:
    """
    Distil the human-facing taste prose into abstract, title-free thematic
    signals for use as the recommender context.
    """
    client = OpenAI(api_key=api_key)
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "system",
                "content": (
                    "You extract abstract thematic signals from film taste profiles. "
                    "Output only structured signals — no film titles, no director names, "
                    "no commentary, no intro or sign-off."
                ),
            },
            {
                "role": "user",
                "content": (
                    "From the taste profile below, extract the viewer's core thematic "
                    "preferences as abstract signals for a film recommender.\n\n"
                    "Output bullet points under exactly these five headers:\n"
                    "### Themes & moods\n"
                    "### Narrative preferences\n"
                    "### Stylistic tendencies\n"
                    "### Pacing preferences\n"
                    "### What to avoid\n\n"
                    "Each bullet describes a pattern abstractly — no film titles, no director "
                    "names. Examples of good bullets: "
                    "'slow-burn tension with psychological depth', "
                    "'non-linear narratives that reward close attention', "
                    "'broad crowd-pleasing comedies without dramatic weight'. "
                    "Preserve specific and distinguishing traits. Avoid generic descriptors "
                    "like 'enjoys drama' unless paired with a more precise qualifier. "
                    "If the viewer has contradictory preferences, capture both.\n\n"
                    f"## Taste profile\n{taste_summary}"
                ),
            },
        ],
        temperature=0.3,
        max_tokens=500,
    )
    return response.choices[0].message.content.strip()


def generate_taste_summary(prompt: str, api_key: str) -> str:
    """Send the taste prompt to GPT-4o-mini and return the markdown response."""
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


def generate_roast_summary(prompt: str, api_key: str) -> str:
    """Send the roast prompt to GPT-4o-mini and return the markdown response."""
    client = OpenAI(api_key=api_key)
    response = client.chat.completions.create(
        model="gpt-4o-mini",
        messages=[
            {
                "role": "system",
                "content": (
                    "You roast Letterboxd users' film taste — playfully savage, deeply specific, genuinely funny. "
                    "You know film well enough that your burns land because they're accurate, not just mean. "
                    "Output only the roast itself — no intro, no sign-off, no disclaimers."
                ),
            },
            {"role": "user", "content": prompt},
        ],
        temperature=0.9,
        max_tokens=600,
    )
    return response.choices[0].message.content.strip()
