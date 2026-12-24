# Reel: a private Letterboxd ledger

A local web app for your Letterboxd history. It imports your data export, fills in details from each film's Letterboxd page, and lets you browse, chart and get recommendations from it. Everything is stored in a SQLite file on your own machine.

- **Library:** every film you've rated, watched, liked or saved, as a poster wall or a table, with filters for almost anything.
- **Watchlist:** pick a length and get the films you're most likely to love, each with a predicted rating and the reasons for it.
- **Overview:** charts of how you rate against the crowd, by genre, director and decade.
- **Insights:** an AI-written taste profile, a roast of your taste, and 12 recommendations for films you haven't seen (needs an OpenAI API key).

## Setup

Needs Python 3.11+ and [Node.js](https://nodejs.org) 20+ (Node is only used to build the interface).

```bash
git clone https://github.com/slippery-eel/letterboxd.git
cd letterboxd
pip install -r requirements.txt
python run.py --build     # first time: builds the interface, then starts the app
```

After that, `python run.py` starts it and opens http://127.0.0.1:8000. Run `python run.py --build` again after pulling interface changes.

## Getting your data in

1. **Sync Letterboxd** (sidebar): opens Letterboxd's export page in your normal browser, where you're already signed in. Click *Export your data*. When the ZIP lands in Downloads, the app imports it. You can also drop the ZIP anywhere on the page, or use **Upload**.
2. **Fetch** (sidebar): visits each film's Letterboxd page for the community rating, runtime, poster, cast, genres, countries and so on. The first run takes a while (one page per second, to be polite to Letterboxd); later runs only fetch new films, failed ones, and stats older than 30 days. You can leave the page while it runs.

What the import reads:
- **Films:** ratings, watched (including unrated), watchlist, likes and favourites.
- **Your writing:** diary entries, reviews and lists.
- **Profile:** from `profile.csv`, only your username and favourite films are read. It also holds your name and email, which are ignored.

Each export is a full snapshot, so importing one replaces what's stored: a film you've since unrated or removed from your watchlist is updated to match. An export older than the newest one already imported is refused, because it would roll back newer ratings.

## The app

### Library
- **Scopes:** Rated, Watched, Watchlist, Liked or Everything.
- **Filters:** search, genre, director, cast, country, decade, popularity and runtime (e.g. "Under 1 hr"). Choosing several values in one filter matches any of them; different filters must all match.
- **Popularity score:** ratings + 5 × reviews. Letterboxd doesn't publish its popularity formula; this one was fitted against its all-time popularity ranking (170 films, three release years) and orders films the same way 96% of the time.
- **Pop Δ (you vs popularity):** where a film sits among your ratings minus where it sits in popularity, as percentiles of your rated films (−100 to +100). Positive = you rate it above its popularity (underrated), negative = overrated.
- **Shareable URLs:** every view is a URL, so you can bookmark it and the back button works.
- **Film drawer:** click a film for its backdrop, your rating against the crowd, cast in billing order, and your review, diary entries and lists. Click a director, genre or actor there to filter by them. **Refresh** re-fetches that film's page.

### Watchlist
- **Controls:** pick a length (Under 1 hr, ≈ 90 min … Epic) and films, series or both.
- **Picks:** your three best fits for that choice, with a Shuffle button for more ideas, then the whole list below, sorted by fit.
- **Fit score:** a predicted rating for any film you haven't rated. It starts from the community average, adjusts for how you usually rate, then for how you've rated films with the same director, genres, lead actors, countries and decade. Each prediction lists its main reasons, e.g. "▲ 0.48 David Lynch · director · 10 films".
- **Accuracy:** tested by hiding each of 607 rated films in turn and predicting it. The fit score was off by 0.44 stars on average, against 0.49 for the community average alone. Check it on your own data with `python -m core.fit`.

### Overview
- **Headline:** hours watched and a few key numbers.
- **Charts:** you vs the crowd (one dot per rated film), how often you give each rating, genres you rate above or below the crowd, your most-rated directors, and your films by decade.
- **Interaction:** hover any mark for its numbers. Click a dot, genre, director or decade to open those films in the Library. Every chart has a table view.

### Insights (needs an OpenAI API key)
- **Taste profile:** a ~250-word read of what you love and why.
- **Roast:** the same data, played for laughs.
- **Watch later:** 12 films you haven't seen. The app first boils your ratings down to abstract taste signals with no titles or names, so the recommender isn't steered toward films you've already seen. Then it asks for 20 candidates and drops anything you've watched, retrying until it has 12. Picks already on your watchlist are flagged and open in the app; the rest link to a Letterboxd search.

Set `OPENAI_API_KEY` before starting the app, or paste a key on the Insights page. A pasted key stays in that browser tab's memory and is sent with each request; it's never saved. Results are saved, and marked once you've imported newer ratings. They use `gpt-4o-mini`, at a fraction of a cent per run.

## Command line

The same import and fetch work without the interface:

```bash
python -m core.cli status                         # counts, and how many films need fetching
python -m core.cli import --sync                  # open the export page, import the ZIP when it arrives
python -m core.cli import                         # import the newest letterboxd-*.zip in Downloads
python -m core.cli scrape --limit 5               # fetch film pages; omit --limit for everything queued
python -m core.cli watchlist --max-runtime 60     # short films on your watchlist, best rated first
python -m core.cli check                          # check the page parser still works (one request)
python -m core.fit                                # how accurate the fit score is on your ratings
```

Add `--db path.db` to any of them to use another database file.

## Development

- **Layout:** `core/` is the data layer: schema, import, scraping, fit score, AI and queries. `api/app.py` is the FastAPI server. `frontend/` is the React app (Vite, TypeScript, Tailwind).
- **Live reload:** run `python run.py --no-browser --reload` and `npm run dev` (in `frontend/`) together, then open http://localhost:5173.
- **Tests:** offline, using synthetic pages and exports; they never call Letterboxd or OpenAI. Install `pytest` and `httpx`, then run `python -m pytest tests -q`.
- **API:** interactive docs at http://127.0.0.1:8000/docs. Example, short films on your watchlist, best rated first: `/api/films?scope=watchlist&runtime_max=59&sort=avg_rating&order=desc`.

## Upgrading from the Streamlit version

The Streamlit app (`app.py`) and the CSV scripts have been removed. The first time the new app opens an existing `letterboxd.db`, it copies across your ratings and scraped data. The old tables and any CSV files are left in place but no longer used. To get the old app back, check out the `streamlit-final` tag.

## Privacy

- **Stored locally:** your data lives in `letterboxd.db` on your machine.
- **Letterboxd:** the app reads public film pages and shows posters from Letterboxd's image servers. Your Letterboxd password is never involved: the export happens in your own browser.
- **OpenAI:** only when you generate an insight, and only a summary of your ratings (top and bottom films, directors, genres, favourites). For Watch Later, the request that picks the films only sees abstract taste signals, never your watched titles.
- **Network:** the server only listens on `127.0.0.1` and has no login, so don't expose it to a network.
