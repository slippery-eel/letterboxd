# Letterboxd Ratings

A local web app that syncs your Letterboxd ratings, enriches them with community data, and generates AI-powered taste profiles and film recommendations — all stored privately on your own machine.

## What it does

- **Sync** your rated films directly from Letterboxd's data export (no credentials stored)
- **Scrape** community average ratings, genres, cast, and director data for each film
- **Explore** your ratings in a filterable, colour-coded table with per-genre, per-director, and per-cast breakdowns
- **Discover** your taste patterns and get 12 personalised film recommendations via GPT-4o-mini

## Prerequisites

- Python 3.11+
- A [Letterboxd](https://letterboxd.com) account with at least a few rated films
- An [OpenAI API key](https://platform.openai.com/api-keys) *(optional — only needed for the AI features)*

## Installation

```bash
git clone https://github.com/slippery-eel/letterboxd.git
cd letterboxd
pip install -r requirements.txt
```

## Running the app

```bash
streamlit run app.py
```

Opens at [http://localhost:8501](http://localhost:8501).

---

## Full UI walkthrough

### Top action bar

Three buttons sit at the top of the page:

| Button | What it does |
|---|---|
| **⬇ Sync ratings** | Opens Letterboxd's export page in your real browser, waits up to 5 minutes for the ZIP to land in `~/Downloads`, then imports all rated films into the local database. Removes films you've since unrated. |
| **▶ Fill gaps (N)** | Scrapes community average ratings, genres, cast, and directors for films that are missing any of that data. N shows how many are pending. Disabled when there's nothing to do. |
| **↺ Refresh all (N) ⚠** | Clears all scraped data and re-scrapes everything — useful after bulk rating changes or to refresh community averages. |

A timestamp below the buttons shows when ratings were last synced.

Both scrape operations display a live animated progress bar (`[i/N] Film Title`) and an estimated time remaining. You can leave the page and come back.

---

### My Ratings table

The main table shows every rated film with the following columns:

| Column | Description |
|---|---|
| **Movie** | Clickable link to the film's Letterboxd page |
| **My Rating** | Your star rating (0.5–5.0), colour-coded orange → white → green |
| **Avg Rating** | Community average from Letterboxd, same colour scale |
| **Difference** | Your rating minus the community average — positive means you rated higher than the crowd (green), negative means lower (orange) |
| **# Ratings** | Total number of community ratings |
| **# Reviews** | Total number of written reviews |
| **Genres** | Comma-separated genres scraped from the film's page |
| **Director** | Director(s) |
| **Cast** | Top-billed cast members |
| **Status** | ✅ scraped successfully · ❌ scrape failed · ⏳ pending |

An **Export ⬇** button in the top-right corner downloads the current filtered view as a CSV.

A caption below the table shows how many films are displayed out of your total, and how many have community averages.

#### Filters

Five multiselect dropdowns sit above the table. All filters stack (AND logic):

- **Genre** — filter by one or more genres (e.g. Horror, Drama)
- **Director** — filter by director name
- **Cast** — filter by actor name
- **Status** — filter by scrape status (Success / Failed / Pending)
- **Popularity** — filter by community rating count tier:
  - Niche (< 10K)
  - Emerging (10K–100K)
  - Mainstream (100K–500K)
  - Hit (500K–1M)
  - Blockbuster (1M+)

#### Row selection and single-film refresh

Click any row to select it. A panel appears below the table showing the film name, scrape status, and any error message. A **↺ Refresh** button re-scrapes just that film immediately.

---

### Directors / Cast / Genres summary tables

Three aggregated tables appear below the main table, each showing stats across all your rated films:

| Column | Description |
|---|---|
| **# Films** | Number of films you've rated featuring this director / actor / genre |
| **My Avg** | Your average rating across those films |
| **Community Avg** | Community average across those films |
| **Diff** | Your avg minus the community avg, colour-coded the same way as the main table |

- **Directors** — 2+ films threshold
- **Cast** — 3+ films threshold
- **Genres** — no threshold

**Click any row** in a summary table to instantly filter the main ratings table to only films matching that director, actor, or genre. Click the same row again to clear the filter.

Each summary table also has its own **Export ⬇** CSV button.

---

### AI features *(requires OpenAI API key)*

Set your key as an environment variable to skip the prompt:

```bash
export OPENAI_API_KEY=sk-...   # Mac/Linux
set OPENAI_API_KEY=sk-...      # Windows
```

Or paste it into the password field in the app — it is never stored anywhere.

All three AI features display an animated progress bar while the API call is in flight, and show elapsed time when complete.

#### Taste Profile

A ~250-word written analysis of your film taste, covering:
- Genre territory and preferences
- Directorial patterns and recurring collaborators
- Themes and tonal tendencies
- Where you diverge from the crowd (contrarian picks)

Click **Generate taste profile** to run it. Click **Regenerate** to get a fresh version.

#### Roast Profile 🔥

The same analysis played entirely for laughs — a comedic takedown of your cinematic taste. Click **Generate ROAST profile** to run it independently.

#### Watch Later

12 personalised film recommendations. It works in two steps: first, GPT distils your rating data into abstract taste signals (themes, narrative style, pacing, what to avoid) with no film or people names, so it isn't nudged towards films you've already seen. Then it asks for 20 candidates, and the app itself filters out anything you've already rated, retrying up to 3 times until it has 12 new picks. Your watched list is never sent to the model.

It runs independently of the Taste Profile — you don't need to generate that first.

Each recommendation includes the title, year, director, a one-line description, and a short reason why it matches your taste.

Click **Generate recommendations** to run it. Click **Regenerate** for a fresh list.

---

## New data layer (in progress)

The app is being rebuilt (FastAPI + React, see the revamp plan). Phase 1, a new data layer in `core/`, is done and can be used from the command line. The Streamlit app is unaffected: it keeps using its own tables in the same `letterboxd.db`.

What's new:
- **Full export import:** reads ratings, watched (including unrated), **watchlist**, likes, favourites, diary, reviews and lists from the export ZIP. Only your username and favourite films are read from `profile.csv`.
- **Richer scraping:** each film page now also gives runtime, poster and backdrop, TMDB/IMDb IDs, release date, studios, countries, languages, and cast in billing order.
- **Incremental scraping:** only new films, films scraped by an older parser, failed films (up to 3 tries) and community stats older than 30 days are fetched. Every result is saved straight away, so stopping part-way loses nothing.
- **Safety:** an export older than the data already imported is refused (it would roll back newer ratings) unless `--force` is passed.

The first time `core` opens `letterboxd.db` it adds its own tables and copies across your existing ratings and scraped data.

```bash
python -m core.cli status                         # counts + how many films need scraping
python -m core.cli import                         # import newest letterboxd-*.zip from Downloads
python -m core.cli scrape --limit 5               # test scrape; omit --limit for everything queued
python -m core.cli watchlist --max-runtime 60     # short films on your watchlist, best rated first
python -m core.cli check                          # live check that the parser still works (1 request)
```

### App (phase 3): Reel

The new interface: a dark, poster-led React app served by the API.

```bash
cd frontend
npm install        # once
npm run build      # after frontend changes
cd ..
python run.py      # opens http://127.0.0.1:8000
```

So far it has:
- **Library:** your films as a poster wall or a sortable table, switchable between Rated, Watched, Watchlist, Liked and Everything.
  - **Filters:** search, plus genre, director, cast, country, decade, popularity and runtime (e.g. "Under 1 hr"), each searchable.
  - **Shareable URLs:** every view is a URL, so it can be bookmarked and the back button works.
  - **TV:** series on your watchlist are tagged.
- **Film drawer:** backdrop, poster, your rating against the crowd, cast in billing order, your review, diary and lists. Click a director, genre or actor to filter by them, or refresh the film's data.
- **Sync panel** (sidebar):
  - **Sync Letterboxd:** opens the export page and imports the ZIP when it lands in Downloads.
  - **Upload:** you can also drop the ZIP anywhere on the page.
  - **Fetch:** scrapes missing details, with live progress and a cancel button.
- **Watchlist** (phase 4): "What's on tonight?"
  - **Length and type:** pick a length (Under 1 hr, ≈ 90 min … Epic) and films, series or both.
  - **Top 3 picks:** your three best fits for that choice, with a Shuffle button for more ideas, then the whole list below, sorted by fit.
  - **Fit score:** a predicted rating for any film you haven't rated. It starts from the community average, adjusts for how you usually rate, then for how you've rated films with the same director, genres, lead actors, countries and decade. Each prediction lists its main reasons, e.g. "▲ 0.48 David Lynch · director · 10 films".
  - **Accuracy:** checked by leaving each of your 607 rated films out in turn and predicting it. The fit score was off by 0.44 stars on average, against 0.49 for the community average alone. Re-check any time with `python -m core.fit`.
- **Overview** (phase 5): "A life in the dark". Hours watched and headline numbers, then five charts:
  - **You vs the crowd:** a dot per rated film, your stars against the Letterboxd average, with the films you disagree with most named.
  - **How you rate:** how often you give each rating, against the crowd's averages for the same films.
  - **Genres you rate against the grain:** your average minus the crowd's, per genre.
  - **Directors you return to** and **When your films were made** (by decade).
  - Hover any mark for the numbers; click a dot, genre, director or decade to open those films in the Library. Every chart has a table view.
- **Insights** (phase 6): Taste profile, Roast and Watch later, the same three AI features as the Streamlit app.
  - **Key:** uses `OPENAI_API_KEY` if it's set; otherwise paste a key on the page. It's held in that browser tab's memory only and sent with each request; it's never saved.
  - **Saved results:** each result is saved, so it's still there next time. You'll see a note when you've imported new ratings since.
  - **Watch later:** shows 12 picks as cards. Any pick already on your watchlist is flagged and opens in the app; the rest link to a Letterboxd search. You can also see the taste signals the picks were chosen from.
  - **What's sent:** a summary of your ratings (top and bottom films, directors, genres, your profile favourites) goes to OpenAI when you generate.

For live-reload development, run `python run.py --no-browser` and `npm run dev` (in `frontend/`) together, then open http://localhost:5173.

### API (phase 2)

A local FastAPI server over the new data layer. The new frontend will be built on it; for now you can explore it in the interactive docs.

```bash
python run.py              # http://127.0.0.1:8000, opens the API docs at /docs
```

| Endpoint | What it does |
|---|---|
| `GET /api/stats`, `GET /api/overview` | Counts, averages, your vs community rating distribution, decades, top genres |
| `GET /api/films` | Films in a `scope` (`rated`, `watched`, `watchlist`, `liked`, `favorites`, `all`), filterable by genre, director, actor, country, language, decade, popularity, status, runtime, your rating, community rating, year and title search; sortable and pageable |
| `GET /api/films/{id}` | One film (id = boxd.it code) with full cast, diary entries, reviews and lists |
| `GET /api/summary/{genres\|directors\|actors\|countries\|studios\|decades}` | Aggregated stats per scope (`top_billed=N` counts leads only) |
| `GET /api/filters` | Values and counts for filter dropdowns |
| `POST /api/jobs/scrape`, `POST /api/jobs/import`, `POST /api/import/upload` | Start a background scrape, wait for an export in Downloads, or import an uploaded ZIP |
| `GET /api/jobs/{id}/events` | Live progress as server-sent events; also `GET /api/jobs/{id}`, `POST /api/jobs/{id}/cancel` |
| `POST /api/films/{id}/scrape` | Re-scrape one film immediately |

Example: short films on your watchlist, best rated first:
`/api/films?scope=watchlist&runtime_max=59&sort=avg_rating&order=desc`

The server only listens on `127.0.0.1` and has no login, so don't expose it to a network.

Tests (offline, `pip install pytest httpx`):

```bash
python -m pytest tests -q
```

---

## Privacy

All data is stored in a local SQLite database (`letterboxd.db`) on your machine. Nothing is sent to any server other than the OpenAI API when you use the AI features. Your Letterboxd credentials are never touched — the export uses your own browser session.
