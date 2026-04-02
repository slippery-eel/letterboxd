# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Running the app

```bash
# Launch the UI (opens at http://localhost:8501)
python -m streamlit run app.py
```

## Running the CLI scripts (still work independently)

```bash
# 1. Refresh movies_input.csv from Letterboxd export (opens real browser, watches ~/Downloads)
python letterboxd_export.py

# 2. Scrape average ratings — always use a limit for testing, omit for full run
python letterboxd_scraper.py movies_input.csv movies_with_ratings.csv 1.0 5   # test (5 movies)
python letterboxd_scraper.py movies_input.csv movies_with_ratings.csv 1.0     # full run

# 3. Combine into final output
python combine.py
```

## Architecture

### Streamlit UI (`app.py`)

The primary interface. Connects directly to the SQLite database (`letterboxd.db`) via `db.py`. Key sections:

- **Sync ratings** — opens Letterboxd export page in real browser, polls Downloads for ZIP, calls `upsert_movies()`. Deletes DB entries for movies no longer rated on Letterboxd.
- **Fill gaps / Refresh all** — runs `LetterboxdScraper` on movies missing avg rating, genres, cast, or directors.
- **My Ratings table** — filterable by genre, director, cast, status, popularity tier. Click-to-filter from summary tables below. Export button per table.
- **Directors / Cast / Genres summary tables** — aggregated stats; clicking a row filters the main table. Cast threshold is 3+ films.
- **Taste Profile + Watch Later** — AI-generated section at the bottom (see below).

### AI features (`ai_summary.py`)

Two-call OpenAI pipeline triggered by a single button:

1. **Taste Profile** — `build_taste_prompt(conn)` queries top/bottom-rated films, top directors, genre extremes, genre pairs, and contrarian picks, then `generate_taste_summary(prompt, api_key)` calls GPT-4o-mini (temperature=0.7, max_tokens=550) to produce a ~250-word themed profile.
2. **Watch Later** — `build_recs_prompt(taste_summary, watched_names)` passes the taste profile + full watched list as context, then `generate_watch_later(prompt, api_key)` calls GPT-4o-mini (temperature=0.5, max_tokens=1200) to generate 12 personalised recommendations excluding already-watched films.

Both outputs are stored in `st.session_state` and displayed in bordered containers. The OpenAI API key is read from the `OPENAI_API_KEY` environment variable, or entered via a password input in the UI (never stored).

### Database (`db.py`)

SQLite at `letterboxd.db` (gitignored). Tables:

- `movies` — one row per rated film; `input_url` (boxd.it short URL) is the primary key
- `movie_genres`, `movie_cast`, `movie_directors` — junction tables keyed on `input_url`

Key functions: `upsert_movies`, `update_avg`, `upsert_genres/cast/directors`, `get_genre_summary`, `get_genre_pair_summary`, `get_director_summary`, `get_cast_summary`.

### Legacy CSV pipeline

**`letterboxd_export.py`** → `movies_input.csv`
Opens the Letterboxd data export page in the system's real browser, polls `~/Downloads` for a new `letterboxd-*.zip`, and writes `movies_input.csv`.

**`letterboxd_scraper.py`** → `movies_with_ratings.csv`
`LetterboxdScraper` class uses `requests` + `BeautifulSoup` to fetch each movie page and extract average rating from JSON-LD structured data. Accepts an optional `limit` CLI arg for test runs.

**`combine.py`** → `movies_combined.csv`
Simple left join producing the final CSV output.

## Key constraints

- **Letterboxd blocks headless browsers** (Cloudflare Turnstile). The export script uses `subprocess` to open the real browser — do not switch back to Playwright for the login/export step.
- **Rate limiting**: default delay between scraper requests is 1 second. Don't remove it.
- **Git**: CSV and XLSX data files are gitignored. The `.claude/` directory is gitignored (may contain credentials). Only scripts are committed. Always commit and push after meaningful changes.
- **OpenAI**: `ai_summary.py` uses `gpt-4o-mini`. Never store the API key — read from env or UI input only.
