"""Fetch and parse Letterboxd film pages.

One request per film gives everything: the JSON-LD block (title, genres, cast in billing order,
directors, studios, countries, languages, poster, community rating) plus a few HTML attributes
(TMDB id, IMDb id, runtime, backdrop). Parsing is separate from fetching so it can be tested
offline and checked live against a known film (`python -m core.cli check`).

Letterboxd blocks headless browsers but serves film pages to plain HTTP clients. Keep the delay
between requests (default 1 s) to stay polite.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field

import requests
from bs4 import BeautifulSoup

USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


class ParseError(Exception):
    """The page loaded but didn't contain the data we expect (layout change?)."""


class FetchError(Exception):
    """Network/HTTP failure. `retryable` is True for timeouts, 429 and 5xx."""

    def __init__(self, message: str, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


@dataclass
class FilmPage:
    url: str
    slug: str | None
    title: str | None
    year: int | None
    avg_rating: float | None
    rating_count: int | None
    review_count: int | None
    genres: list[str] = field(default_factory=list)
    cast: list[str] = field(default_factory=list)          # billing order
    directors: list[str] = field(default_factory=list)
    studios: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    runtime_min: int | None = None
    release_date: str | None = None
    poster_url: str | None = None
    backdrop_url: str | None = None
    tmdb_id: int | None = None
    tmdb_type: str | None = None
    imdb_id: str | None = None


# ── Parsing ───────────────────────────────────────────────────────────────────

def _as_list(v) -> list:
    if v is None:
        return []
    return v if isinstance(v, list) else [v]


def _names(v) -> list[str]:
    """JSON-LD people/orgs/countries come as dicts with 'name' (or occasionally plain strings)."""
    out = []
    for item in _as_list(v):
        name = item.get("name") if isinstance(item, dict) else item
        if isinstance(name, str) and name.strip() and name.strip() not in out:
            out.append(name.strip())
    return out


def _iso_duration_minutes(v: str | None) -> int | None:
    """'PT2H50M' -> 170."""
    if not isinstance(v, str):
        return None
    m = re.fullmatch(r"P(?:\d+D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:\d+S)?", v.strip())
    if not m or not (m.group(1) or m.group(2)):
        return None
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)


def _movie_json_ld(soup: BeautifulSoup) -> dict | None:
    for script in soup.find_all("script", type="application/ld+json"):
        text = re.sub(r"/\*.*?\*/", "", script.string or "", flags=re.S).strip()
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            continue
        for item in _as_list(data.get("@graph") if isinstance(data, dict) and "@graph" in data else data):
            if isinstance(item, dict) and item.get("@type") in ("Movie", "TVSeries", "CreativeWork"):
                return item
    return None


def parse_film_page(html: str, url: str) -> FilmPage:
    soup = BeautifulSoup(html, "html.parser")
    ld = _movie_json_ld(soup)
    if ld is None:
        raise ParseError("No Movie JSON-LD block found on the page")

    final_url = ld.get("url") or ld.get("@id") or url
    slug_match = re.search(r"/film/([^/]+)/?", final_url)

    agg = ld.get("aggregateRating") or {}
    rating = agg.get("ratingValue")

    # Year: JSON-LD has no release year field; the release date is under releasedEvent or
    # dateCreated (which Letterboxd fills with the earliest release date).
    release_date = None
    for ev in _as_list(ld.get("releasedEvent")):
        if isinstance(ev, dict) and ev.get("startDate"):
            release_date = ev["startDate"]
            break
    release_date = release_date or ld.get("dateCreated")
    year = int(release_date[:4]) if isinstance(release_date, str) and release_date[:4].isdigit() else None

    runtime = _iso_duration_minutes(ld.get("duration"))
    if runtime is None:
        m = re.search(r"(\d+)(?:&nbsp;|\s|\u00a0)mins", html)
        runtime = int(m.group(1)) if m else None

    # TMDB link is the reliable source: for series Letterboxd sets data-tmdb-type="movie" with an
    # empty data-tmdb-id, but links to themoviedb.org/tv/<id>.
    tmdb_link = re.search(r"themoviedb\.org/(movie|tv)/(\d+)", html)
    tmdb = soup.find(attrs={"data-tmdb-id": True})
    tmdb_attr_id = tmdb["data-tmdb-id"] if tmdb and tmdb["data-tmdb-id"].isdigit() else None
    imdb = re.search(r"imdb\.com/title/(tt\d+)", html)
    og_image = soup.find("meta", property="og:image")
    image = ld.get("image")
    if isinstance(image, dict):
        image = image.get("url")

    page = FilmPage(
        url=final_url,
        slug=slug_match.group(1) if slug_match else None,
        title=ld.get("name"),
        year=year,
        avg_rating=float(rating) if rating is not None else None,
        rating_count=int(agg["ratingCount"]) if agg.get("ratingCount") is not None else None,
        review_count=int(agg["reviewCount"]) if agg.get("reviewCount") is not None else None,
        genres=_names(ld.get("genre")),
        # Letterboxd renamed this key from 'actors' to 'actor' in 2026; accept both.
        cast=_names(ld.get("actor") or ld.get("actors")),
        directors=_names(ld.get("director")),
        studios=_names(ld.get("productionCompany")),
        countries=_names(ld.get("countryOfOrigin")),
        languages=[l for l in _as_list(ld.get("inLanguage")) if isinstance(l, str)],
        runtime_min=runtime,
        release_date=release_date,
        poster_url=image if isinstance(image, str) else None,
        backdrop_url=og_image.get("content") if og_image else None,
        tmdb_id=int(tmdb_link.group(2)) if tmdb_link else (int(tmdb_attr_id) if tmdb_attr_id else None),
        tmdb_type=tmdb_link.group(1) if tmdb_link else (tmdb.get("data-tmdb-type") if tmdb else None),
        imdb_id=imdb.group(1) if imdb else None,
    )
    if not page.title:
        raise ParseError("Movie JSON-LD block has no title")
    return page


# ── Fetching ──────────────────────────────────────────────────────────────────

class FilmPageClient:
    """Polite, retrying HTTP client. Sleeps `delay` seconds before every request."""

    def __init__(self, delay: float = 1.0, timeout: float = 15.0, retries: int = 2):
        self.delay = delay
        self.timeout = timeout
        self.retries = retries
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9",
        })

    def fetch(self, url: str) -> tuple[str, str]:
        """Return (html, final_url). Retries timeouts / 429 / 5xx with backoff."""
        last: FetchError | None = None
        for attempt in range(self.retries + 1):
            time.sleep(self.delay if attempt == 0 else self.delay * 5 * attempt)
            try:
                resp = self.session.get(url, timeout=self.timeout, allow_redirects=True)
            except requests.RequestException as e:
                last = FetchError(f"Request failed: {e}", retryable=True)
                continue
            if resp.status_code == 200:
                return resp.text, resp.url
            retryable = resp.status_code == 429 or resp.status_code >= 500
            last = FetchError(f"HTTP {resp.status_code} for {url}", retryable=retryable)
            if not retryable:
                break
        raise last  # type: ignore[misc]

    def get_film(self, url: str) -> FilmPage:
        html, final_url = self.fetch(url)
        return parse_film_page(html, final_url)


# A film whose page is used as a live smoke test of the parser.
CANARY_URL = "https://boxd.it/2bg8"   # Heat (1995)


def check_live(client: FilmPageClient | None = None) -> list[str]:
    """Fetch the canary film and return a list of problems (empty = parser still works)."""
    page = (client or FilmPageClient(delay=0)).get_film(CANARY_URL)
    checks = {
        "title": page.title == "Heat",
        "year": page.year == 1995,
        "avg_rating": page.avg_rating is not None and 3 < page.avg_rating <= 5,
        "rating_count": (page.rating_count or 0) > 100_000,
        "genres": "Crime" in page.genres,
        "cast": page.cast[:2] == ["Al Pacino", "Robert De Niro"],
        "directors": page.directors == ["Michael Mann"],
        "runtime_min": page.runtime_min == 170,
        "poster_url": bool(page.poster_url),
        "tmdb_id": page.tmdb_id == 949,
        "imdb_id": page.imdb_id == "tt0113277",
    }
    return [f"{k}: got {getattr(page, k)!r}" for k, ok in checks.items() if not ok]
