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

Three independent scripts forming a pipeline:

**`letterboxd_export.py`** → `movies_input.csv`
Opens the Letterboxd data export page (`/user/exportdata/`) in the system's real browser (via `subprocess`), then polls `~/Downloads` for a new `letterboxd-*.zip`. Extracts `ratings.csv` from the ZIP and writes `movies_input.csv` with columns: `movie_name`, `letterboxd_url` (always a `boxd.it` short URL), `my_rating`.

**`letterboxd_scraper.py`** → `movies_with_ratings.csv`
`LetterboxdScraper` class uses `requests` + `BeautifulSoup` to fetch each movie page and extract average rating from JSON-LD structured data (`aggregateRating`). For movies without a URL it searches by name. Accepts an optional 4th CLI arg `limit` to process only the first N rows (use this for all test runs). Outputs both the original `input_url` and the resolved `letterboxd_url`.

**`combine.py`** → `movies_combined.csv`
Simple left join: reads `movies_input.csv` as the base, looks up each `letterboxd_url` (boxd.it URL) in `movies_with_ratings.csv` (keyed on `input_url`), and adds `average_rating`, `rating_difference` (`my_rating - average_rating`), counts, and status. Movies not yet scraped show `status=not_scraped`.

## Key constraints

- **Letterboxd blocks headless browsers** (Cloudflare Turnstile). The export script uses `subprocess` to open the real browser — do not switch back to Playwright for the login/export step.
- **Rate limiting**: default delay between scraper requests is 1 second. Don't remove it.
- **Git**: CSV and XLSX data files are gitignored. Only scripts are committed. Always commit and push after meaningful changes.
