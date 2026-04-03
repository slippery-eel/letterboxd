#!/usr/bin/env python3
"""
Letterboxd Ratings UI
Run with: streamlit run app.py
"""

import csv
import io
import os
import subprocess
import threading
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import streamlit as st

from ai_summary import (build_recs_prompt, build_recommender_context_from_db,
                        build_roast_prompt, build_taste_prompt,
                        generate_roast_summary, generate_taste_summary, generate_watch_later)
from db import (DB_PATH, get_all, get_cast_for_display, get_cast_summary,
                get_director_summary, get_directors_for_display, get_genre_summary,
                get_genres_for_display, get_movies_needing_update, init_db,
                last_synced_at, update_avg, upsert_movies)
from letterboxd_scraper import LetterboxdScraper

DOWNLOADS_DIR = Path.home() / "Downloads"
EXPORT_URL = "https://letterboxd.com/user/exportdata/"


# ── Helpers ──────────────────────────────────────────────────────────────────

def open_browser(url: str):
    subprocess.Popen(["cmd", "/c", "start", "", url], shell=False)


def wait_for_zip(existing: set, timeout: int = 300) -> Path | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        current = {f for f in DOWNLOADS_DIR.glob("letterboxd-*.zip")}
        new = [f for f in (current - existing) if f.suffix == ".zip"]
        if new:
            return sorted(new, key=lambda f: f.stat().st_mtime)[-1]
        time.sleep(2)
    return None


def extract_ratings_from_zip(zip_path: Path) -> list[dict]:
    with zipfile.ZipFile(zip_path) as zf:
        ratings_file = next(n for n in zf.namelist() if n.endswith("ratings.csv"))
        with zf.open(ratings_file) as f:
            reader = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8"))
            return [
                {
                    "movie_name": row.get("Name") or row.get("Film", ""),
                    "year": row.get("Year", ""),
                    "letterboxd_url": row.get("Letterboxd URI", ""),
                    "my_rating": row.get("Rating", ""),
                }
                for row in reader
            ]


# ── Color helpers ─────────────────────────────────────────────────────────────

_ORANGE = (242, 116,  5)   # #F27405
_WHITE  = (255, 255, 255)  # #FFFFFF
_GREEN  = (  0, 176, 33)   # #00B021


def _lerp_rgb(a, b, t):
    t = max(0.0, min(1.0, t))
    return tuple(int(a[i] + t * (b[i] - a[i])) for i in range(3))


def _to_hex(rgb):
    return "#{:02X}{:02X}{:02X}".format(*rgb)


def _text_color(bg_rgb):
    # Relative luminance — use dark text on light backgrounds
    r, g, b = (c / 255 for c in bg_rgb)
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return "#1A2330" if lum > 0.45 else "#E8EEF3"


def _rating_cell(val):
    """orange(0.5) → white(2.5) → green(5.0)"""
    if pd.isna(val):
        return ""
    v = max(0.5, min(5.0, float(val)))
    if v <= 2.5:
        bg = _lerp_rgb(_ORANGE, _WHITE, (v - 0.5) / 2.0)
    else:
        bg = _lerp_rgb(_WHITE, _GREEN, (v - 2.5) / 2.5)
    return f"background-color: {_to_hex(bg)}; color: {_text_color(bg)}"


def _make_diff_styler(min_val, max_val):
    def _diff_cell(val):
        """orange(min) → white(0) → green(max)"""
        if pd.isna(val):
            return ""
        v = float(val)
        if v < 0 and min_val < 0:
            bg = _lerp_rgb(_WHITE, _ORANGE, v / min_val)
        elif v > 0 and max_val > 0:
            bg = _lerp_rgb(_WHITE, _GREEN, v / max_val)
        else:
            bg = _WHITE
        return f"background-color: {_to_hex(bg)}; color: {_text_color(bg)}"
    return _diff_cell


_STATUS_ICONS = {
    "success":     "✅",
    "failed":      "❌",
    "pending":     "⏳",
    "not_scraped": "⏳",
}

_STATUS_LABELS = {
    "✅": "success",
    "❌": "failed",
    "⏳": "pending",
}

# ── Filter constants ──────────────────────────────────────────────────────────

_POPULARITY_TIERS = [
    ("Niche (< 10K)",          0,          10_000),
    ("Emerging (10K–100K)",    10_000,    100_000),
    ("Mainstream (100K–500K)", 100_000,   500_000),
    ("Hit (500K–1M)",          500_000, 1_000_000),
    ("Blockbuster (1M+)",    1_000_000, float("inf")),
]

_STATUS_FILTER_OPTIONS = ["Success", "Failed", "Pending"]
_STATUS_LABEL_TO_ICON  = {"Success": "✅", "Failed": "❌", "Pending": "⏳"}



def rows_to_df(rows, genre_map: dict | None = None, cast_map: dict | None = None, director_map: dict | None = None) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([dict(r) for r in rows])
    df["scrape_status"] = df["scrape_status"].map(
        lambda v: _STATUS_ICONS.get(str(v), str(v))
    )
    # Embed movie name in URL hash so LinkColumn can display it as the link label.
    # Regex display_text="#n=(.+)$" extracts the name; # chars in titles are stripped.
    def _movie_link(row):
        url = row.get("letterboxd_url") or row.get("input_url") or ""
        name = str(row.get("movie_name") or "").replace("#", "")
        return f"{url}#n={name}" if url else ""
    df["movie_link"] = df.apply(_movie_link, axis=1)

    df["genres"]   = df["input_url"].map(lambda u: genre_map.get(u, "")    if genre_map    else "")
    df["cast"]     = df["input_url"].map(lambda u: cast_map.get(u, "")     if cast_map     else "")
    df["director"] = df["input_url"].map(lambda u: director_map.get(u, "") if director_map else "")

    df = df.rename(columns={
        "movie_link":          "Movie",
        "input_url":           "Input URL",
        "letterboxd_url":      "Letterboxd URL",
        "my_rating":           "My Rating",
        "average_rating":      "Avg Rating",
        "rating_difference":   "Difference",
        "rating_count":        "# Ratings",
        "review_count":        "# Reviews",
        "scrape_status":       "Status",
        "error_message":       "Error",
        "my_rating_synced_at": "Synced At",
        "avg_scraped_at":      "Avg Scraped At",
        "genres":              "Genres",
        "cast":                "Cast",
        "director":            "Director",
    })
    return df


def style_table(df: pd.DataFrame):
    diff_min = df["Difference"].min()
    diff_max = df["Difference"].max()
    diff_styler = _make_diff_styler(diff_min, diff_max)

    return (
        df.style
        .format({
            "My Rating":  "{:.1f}",
            "Avg Rating": "{:.2f}",
            "Difference": "{:.2f}",
            "# Ratings":  "{:,.0f}",
            "# Reviews":  "{:,.0f}",
        }, na_rep="")
        .map(_rating_cell, subset=["My Rating", "Avg Rating"])
        .map(diff_styler,  subset=["Difference"])
        .set_properties(subset=["My Rating", "Avg Rating", "Difference", "# Ratings", "# Reviews"],
                        **{"text-align": "right"})
        .set_properties(subset=["Movie", "Status", "Genres", "Cast", "Director"], **{"text-align": "left"})
    )


# ── Page setup ────────────────────────────────────────────────────────────────

st.set_page_config(page_title="Letterboxd Ratings", layout="wide")

st.markdown("""
<style>
/* ── Base ── */
html, body, [data-testid="stAppViewContainer"] {
    background-color: #2C343F;
}
[data-testid="stHeader"] {
    background-color: #14171C;
    border-bottom: 1px solid #556678;
}
/* Reduce top padding so title sits near the top */
[data-testid="stAppViewContainer"] > .main > .block-container {
    padding-top: 1rem !important;
    padding-bottom: 1rem !important;
}

/* ── Title ── */
h1 { color: #FFFFFF !important; letter-spacing: 0.03em; }

/* ── Info / warning / success banners ── */
[data-testid="stAlert"] {
    border-radius: 6px;
    border-left-width: 4px;
}
/* info → green left border */
[data-testid="stAlert"][data-baseweb="notification"] {
    background-color: #1E2830 !important;
}
div[data-testid="stAlert"] > div { color: #99AABB !important; }

/* ── Buttons ── */
button[kind="secondary"] {
    background-color: #14171C !important;
    color: #99AABB !important;
    border: 1px solid #556678 !important;
    border-radius: 5px !important;
}
button[kind="secondary"]:hover {
    border-color: #00B021 !important;
    color: #FFFFFF !important;
}

/* First button (Sync) — green */
div.action-buttons div[data-testid="column"]:nth-child(1) button {
    background-color: #00B021 !important;
    color: #FFFFFF !important;
    border: none !important;
    font-weight: 600;
}
div.action-buttons div[data-testid="column"]:nth-child(1) button:hover {
    background-color: #00901A !important;
}

/* Third button (Refresh all) — orange */
div.action-buttons div[data-testid="column"]:nth-child(3) button {
    background-color: #14171C !important;
    color: #F27405 !important;
    border: 1px solid #F27405 !important;
}
div.action-buttons div[data-testid="column"]:nth-child(3) button:hover {
    background-color: #F27405 !important;
    color: #FFFFFF !important;
}

/* ── Export buttons ── */
div.export-btn button {
    background-color: #14171C !important;
    color: #556678 !important;
    border: 1px solid #3A4452 !important;
    border-radius: 5px !important;
    font-size: 0.8rem !important;
    padding: 0.2rem 0.3rem !important;
    white-space: nowrap !important;
}
div.export-btn button:hover {
    border-color: #00B021 !important;
    color: #C8D4DF !important;
}

/* ── Progress bar ── */
[data-testid="stProgressBar"] > div > div {
    background-color: #00B021 !important;
}

/* ── Dataframe ── */
[data-testid="stDataFrame"] {
    border: 1px solid #556678;
    border-radius: 6px;
    overflow: hidden;
}

/* ── Divider ── */
hr { border-color: #556678 !important; opacity: 0.4; margin-top: 0.5rem !important; margin-bottom: 0.5rem !important; }

/* ── Compact vertical spacing ── */
[data-testid="stVerticalBlock"] { gap: 0.4rem !important; }
h3 { margin-top: 0 !important; margin-bottom: 0 !important; }

/* ── Caption / footer text ── */
[data-testid="stCaptionContainer"] { color: #556678 !important; }

/* ── Taste Profile output box ── */
div.taste-profile-output {
    background-color: #1E2830;
    border: 1px solid #556678;
    border-radius: 6px;
    padding: 1.2rem 1.5rem;
    color: #C8D4DF;
    line-height: 1.7;
    font-size: 0.97rem;
}
div.taste-profile-output strong { color: #FFFFFF; }
div.taste-profile-output em     { color: #99AABB; }

/* ── Compact filter row — hide labels, tighten multiselect padding ── */
div.filter-row [data-testid="stMultiSelect"] {
    padding-bottom: 0 !important;
}
</style>
""", unsafe_allow_html=True)

st.title("Letterboxd Ratings")

conn = init_db(DB_PATH)

synced = last_synced_at(conn)

# ── Action buttons ────────────────────────────────────────────────────────────

gaps_count = len(get_movies_needing_update(conn))
all_count  = len(get_all(conn))

st.markdown('<div class="action-buttons">', unsafe_allow_html=True)
_btn_col, _ = st.columns([6, 6])
with _btn_col:
    col1, col2, col3 = st.columns(3)
    sync_clicked    = col1.button("⬇ Sync ratings", use_container_width=True)
    gaps_clicked    = col2.button(f"▶ Fill gaps ({gaps_count})", disabled=(gaps_count == 0), use_container_width=True)
    refresh_clicked = col3.button(f"↺ Refresh all ({all_count}) ⚠", disabled=(all_count == 0), use_container_width=True)
st.markdown('</div>', unsafe_allow_html=True)

if synced:
    utc_dt = datetime.fromisoformat(synced).replace(tzinfo=timezone.utc)
    local_dt = utc_dt.astimezone()
    synced_str = local_dt.strftime("%d %b %Y at %I:%M %p").lstrip("0")
    st.caption(f"🕐 Last synced: {synced_str}")
else:
    st.caption("No data yet — click **Sync my ratings** to get started.")

status_box = st.empty()
progress_bar = st.empty()

# ── Sync my ratings ───────────────────────────────────────────────────────────

if sync_clicked:
    existing_zips = {f for f in DOWNLOADS_DIR.glob("letterboxd-*.zip")}
    open_browser(EXPORT_URL)
    status_box.info(
        "**Step 1 done** — your browser is opening Letterboxd's export page.\n\n"
        "**Step 2** — log in if needed, then click the **Export your data** button on that page.\n\n"
        "**Step 3** — come back here. This page will update automatically once the file downloads.",
        icon="👆",
    )

    # Live countdown so the user knows the app is actively waiting
    deadline = time.time() + 300
    zip_path = None
    while time.time() < deadline:
        current = {f for f in DOWNLOADS_DIR.glob("letterboxd-*.zip")}
        new = [f for f in (current - existing_zips) if f.suffix == ".zip"]
        if new:
            zip_path = sorted(new, key=lambda f: f.stat().st_mtime)[-1]
            break
        elapsed = int(time.time() - (deadline - 300))
        remaining = int(deadline - time.time())
        progress_bar.progress(
            elapsed / 300,
            text=f"⏳ Waiting for download… ({remaining}s remaining — come back after clicking Export)"
        )
        time.sleep(2)

    progress_bar.empty()

    if zip_path is None:
        status_box.error(
            "No export file appeared within 5 minutes. "
            "Make sure you clicked **Export your data** on the Letterboxd page, then try again.",
            icon="❌",
        )
    else:
        status_box.info("Download detected — importing your ratings…", icon="⏳")
        ratings = extract_ratings_from_zip(zip_path)
        upsert_movies(conn, ratings)
        new_gaps = len(get_movies_needing_update(conn))
        status_box.success(
            f"Synced **{len(ratings)} movies**. "
            f"{new_gaps} movie(s) are missing data — click **Fill gaps** to fetch ratings, genres, cast and directors.",
            icon="✅",
        )
        st.rerun()

# ── Fill gaps / Refresh all ───────────────────────────────────────────────────

if gaps_clicked or refresh_clicked:
    if refresh_clicked:
        conn.execute("""
            UPDATE movies SET
                avg_scraped_at      = NULL,
                genres_scraped_at   = NULL,
                cast_scraped_at     = NULL,
                director_scraped_at = NULL,
                scrape_status       = 'pending'
        """)
        conn.commit()

    to_scrape = get_movies_needing_update(conn)
    total = len(to_scrape)
    est_minutes = max(1, round(total / 60))
    status_box.info(f"Scraping {total} movies (~{est_minutes} min)… You can leave this running.")

    scraper = LetterboxdScraper(delay=1.0)
    bar = progress_bar.progress(0, text="Starting…")
    for i, row in enumerate(to_scrape):
        bar.progress((i + 1) / total, text=f"[{i+1}/{total}] {row['movie_name']}")
        result = scraper.get_rating(row["movie_name"], row["input_url"])
        update_avg(conn, row["input_url"], result)
    bar.empty()
    status_box.success(f"Done — {total} movies updated.")
    st.rerun()

# ── Table ─────────────────────────────────────────────────────────────────────

st.divider()

rows = get_all(conn)
if rows:
    genre_map    = get_genres_for_display(conn)
    cast_map     = get_cast_for_display(conn)
    director_map = get_directors_for_display(conn)
    df = rows_to_df(rows, genre_map, cast_map, director_map)

    # Load summary data early — needed both for click resolution and for rendering below
    director_rows = get_director_summary(conn)
    cast_rows     = get_cast_summary(conn)
    genre_rows    = get_genre_summary(conn)

    # Resolve any click-selections from the summary tables.
    # Streamlit stores the dataframe widget state in session_state[key] *before*
    # the script reruns, so we can read the selection here and apply it as a
    # filter before the main table renders — eliminating any double-rerun flicker.
    def _apply_summary_click(df_key: str, rows: list, label_col: str, filter_key: str):
        if not rows:
            return
        state = st.session_state.get(df_key)
        if state is None:
            return
        try:
            sel_rows = list(state.selection.rows)
        except AttributeError:
            return
        click_flag = f"__{df_key}_click_active"
        if sel_rows:
            sdf = pd.DataFrame([dict(r) for r in rows])
            if sel_rows[0] >= len(sdf):
                return
            selected_label = sdf.iloc[sel_rows[0]][label_col]
            if st.session_state.get(filter_key) != [selected_label]:
                st.session_state[filter_key] = [selected_label]
            st.session_state[click_flag] = True
        else:
            # Row was deselected — clear the filter only if it was set by a click
            if st.session_state.get(click_flag):
                st.session_state[filter_key] = []
                st.session_state[click_flag] = False

    _apply_summary_click("_dir_summary_sel",  director_rows, "director", "filter_director")
    _apply_summary_click("_cast_summary_sel", cast_rows,     "actor",    "filter_cast")
    _apply_summary_click("_genre_summary_sel", genre_rows,  "genre",    "filter_genres")

    # ── Build filter options ──────────────────────────────────────────────
    all_genres = sorted({
        g.strip()
        for genres in genre_map.values()
        for g in genres.split(",")
        if g.strip()
    })
    all_cast = sorted({
        a.strip()
        for cast in cast_map.values()
        for a in cast.split(",")
        if a.strip()
    })
    all_directors = sorted({
        d.strip()
        for dirs in director_map.values()
        for d in dirs.split(",")
        if d.strip()
    })

    # Apply filters (before rendering so download has access to filtered view)
    fdf = df.copy()

    sel_genres = st.session_state.get("filter_genres", [])
    if sel_genres:
        fdf = fdf[fdf["Genres"].apply(
            lambda g: bool(g) and bool({x.strip() for x in g.split(",")} & set(sel_genres))
        )]

    sel_statuses = st.session_state.get("filter_statuses", [])
    if sel_statuses:
        icons = {_STATUS_LABEL_TO_ICON[s] for s in sel_statuses}
        fdf = fdf[fdf["Status"].isin(icons)]

    sel_popularity = st.session_state.get("filter_popularity", [])
    if sel_popularity:
        tier_map = {t[0]: (t[1], t[2]) for t in _POPULARITY_TIERS}
        ratings = pd.to_numeric(fdf["# Ratings"], errors="coerce")
        pop_mask = pd.Series(False, index=fdf.index)
        for tier in sel_popularity:
            lo, hi = tier_map[tier]
            pop_mask |= (ratings >= lo) & (ratings < hi)
        fdf = fdf[pop_mask]

    sel_cast = st.session_state.get("filter_cast", [])
    if sel_cast:
        fdf = fdf[fdf["Cast"].apply(
            lambda c: bool(c) and bool({x.strip() for x in c.split(",")} & set(sel_cast))
        )]

    sel_director = st.session_state.get("filter_director", [])
    if sel_director:
        fdf = fdf[fdf["Director"].apply(
            lambda d: bool(d) and bool({x.strip() for x in d.split(",")} & set(sel_director))
        )]

    fdf = fdf.reset_index(drop=True)

    display_cols = ["Movie", "My Rating", "Avg Rating", "Difference", "# Ratings", "# Reviews", "Genres", "Director", "Cast", "Status"]
    view = fdf[display_cols].copy()
    for col in ["My Rating", "Avg Rating", "Difference", "# Ratings", "# Reviews"]:
        view[col] = pd.to_numeric(view[col], errors="coerce")

    # ── Table title + export ──────────────────────────────────────────────
    n_active = (
        len(st.session_state.get("filter_genres", [])) +
        len(st.session_state.get("filter_statuses", [])) +
        len(st.session_state.get("filter_popularity", [])) +
        len(st.session_state.get("filter_cast", [])) +
        len(st.session_state.get("filter_director", []))
    )

    title_col, export_col = st.columns([11, 1])
    with title_col:
        st.subheader("My Ratings")
    with export_col:
        st.markdown('<div class="export-btn">', unsafe_allow_html=True)
        _dl_df = view.copy()
        _dl_df["Movie"] = fdf["movie_name"].values
        _dl_df["Status"] = _dl_df["Status"].map(lambda v: _STATUS_LABELS.get(str(v), str(v)))
        st.download_button("Export ⬇", data=_dl_df.to_csv(index=False),
                           file_name="letterboxd_ratings.csv", mime="text/csv",
                           use_container_width=True)
        st.markdown('</div>', unsafe_allow_html=True)

    # ── Compact filters (always visible, left-aligned) ────────────────────
    filters_col, _ = st.columns([6, 6])
    with filters_col:
        fc1, fc2, fc3, fc4, fc5 = st.columns(5)
        with fc1:
            st.multiselect("Genre", options=all_genres, placeholder="Genre",
                           label_visibility="collapsed", key="filter_genres")
        with fc2:
            st.multiselect("Director", options=all_directors, placeholder="Director",
                           label_visibility="collapsed", key="filter_director")
        with fc3:
            st.multiselect("Cast", options=all_cast, placeholder="Cast",
                           label_visibility="collapsed", key="filter_cast")
        with fc4:
            st.multiselect("Status", options=_STATUS_FILTER_OPTIONS,
                           placeholder="Status", label_visibility="collapsed",
                           key="filter_statuses")
        with fc5:
            st.multiselect("Popularity", options=[t[0] for t in _POPULARITY_TIERS],
                           placeholder="Popularity", label_visibility="collapsed",
                           key="filter_popularity")

    event = st.dataframe(
        style_table(view),
        use_container_width=True,
        hide_index=True,
        height=600,
        column_config={
            "Movie": st.column_config.LinkColumn(
                "Movie",
                display_text=r"#n=(.+)$",
                width="medium",
            ),
            "Genres":   st.column_config.TextColumn("Genres",   width="medium"),
            "Director": st.column_config.TextColumn("Director", width="small"),
            "Cast":     st.column_config.TextColumn("Cast",     width="medium"),
            "My Rating":  st.column_config.NumberColumn("My Rating",  width="small"),
            "Avg Rating": st.column_config.NumberColumn("Avg Rating", width="small"),
            "Difference": st.column_config.NumberColumn("Difference", width="small"),
            "# Ratings":  st.column_config.NumberColumn("# Ratings",  width="small"),
            "# Reviews":  st.column_config.NumberColumn("# Reviews",  width="small"),
            "Status": st.column_config.TextColumn(
                "Status",
                help="✅ success · ❌ failed · ⏳ pending",
                width="small",
            ),
        },
        on_select="rerun",
        selection_mode="single-row",
    )
    shown = len(fdf)
    total = len(df)
    rated = fdf["Avg Rating"].notna().sum()
    caption = f"{shown} of {total} movies" if n_active else f"{total} movies"
    st.caption(f"{caption} · {rated} with average ratings")

    # ── Row action panel ──────────────────────────────────────────────────
    sel = event.selection.rows
    if sel:
        sel_idx = sel[0]
        sel_row = fdf.iloc[sel_idx]
        sel_name = sel_row["movie_name"]
        sel_input_url = sel_row["Input URL"]
        icon = sel_row["Status"]
        status_label = _STATUS_LABELS.get(str(icon), str(icon))
        err = sel_row.get("Error", "")
        err_str = str(err) if err and str(err) not in ("nan", "None", "") else ""

        with st.container(border=True):
            c_info, c_btn = st.columns([4, 1])
            with c_info:
                st.markdown(f"**{sel_name}** — {icon} {status_label}")
                if err_str:
                    st.caption(f"Error: {err_str}")
            with c_btn:
                if st.button("↺ Refresh", key="refresh_single", use_container_width=True):
                    with st.spinner(f"Refreshing {sel_name}…"):
                        scraper = LetterboxdScraper(delay=1.0)
                        result = scraper.get_rating(sel_name, sel_input_url)
                        update_avg(conn, sel_input_url, result)
                    st.rerun()

    def _render_summary(rows: list, label_col: str, heading: str,
                        df_key: str | None = None, download_filename: str | None = None,
                        caption_text: str | None = None):
        """Render a summary section: divider, title+export row, caption, styled table."""
        if not rows:
            return
        sdf = pd.DataFrame([dict(r) for r in rows])
        sdf = sdf.rename(columns={
            label_col:       heading,
            "film_count":    "# Films",
            "my_avg":        "My Avg",
            "community_avg": "Community Avg",
            "avg_diff":      "Diff",
        })
        diff_styler = _make_diff_styler(sdf["Diff"].min(), sdf["Diff"].max())
        styled = (
            sdf.style
            .format({"My Avg": "{:.2f}", "Community Avg": "{:.2f}", "Diff": "{:.2f}"}, na_rep="")
            .map(diff_styler, subset=["Diff"])
            .set_properties(subset=["# Films", "My Avg", "Community Avg", "Diff"],
                            **{"text-align": "right"})
            .set_properties(subset=[heading], **{"text-align": "left"})
        )
        # Header row: title left, export button right
        st.divider()
        title_col, export_col = st.columns([11, 1])
        with title_col:
            st.subheader(heading)
            if caption_text:
                st.caption(caption_text)
        if download_filename:
            with export_col:
                st.markdown('<div class="export-btn">', unsafe_allow_html=True)
                st.download_button("Export ⬇", data=sdf.to_csv(index=False),
                                   file_name=download_filename, mime="text/csv",
                                   use_container_width=True)
                st.markdown('</div>', unsafe_allow_html=True)
        if df_key:
            st.dataframe(styled, use_container_width=True, hide_index=True,
                         on_select="rerun", selection_mode="single-row", key=df_key)
        else:
            st.dataframe(styled, use_container_width=True, hide_index=True)

    # ── Directors ─────────────────────────────────────────────────────────
    _render_summary(director_rows, "director", "Directors",
                    df_key="_dir_summary_sel", download_filename="directors.csv",
                    caption_text="2+ films · click a row to filter the table above")

    # ── Cast ──────────────────────────────────────────────────────────────
    _render_summary(cast_rows, "actor", "Cast",
                    df_key="_cast_summary_sel", download_filename="cast.csv",
                    caption_text="3+ films · click a row to filter the table above")

    # ── Genres ────────────────────────────────────────────────────────────
    _render_summary(genre_rows, "genre", "Genres",
                    df_key="_genre_summary_sel", download_filename="genres.csv",
                    caption_text="Click a row to filter the table above")

    # ── AI Section ─────────────────────────────────────────────────────────────
    st.divider()

    api_key = os.environ.get("OPENAI_API_KEY", "")
    if not api_key:
        api_key = st.text_input(
            "OpenAI API key",
            type="password",
            placeholder="sk-...",
            help="Never stored — used only for this request.",
        )

    def _run_with_progress(fn, bar, start: float, end: float, expected_secs: float, text: str = ""):
        """Run fn() in a background thread; animate bar from start→end over expected_secs."""
        result = [None]
        exc = [None]
        def _worker():
            try:
                result[0] = fn()
            except Exception as e:
                exc[0] = e
        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        t0 = time.time()
        while t.is_alive():
            frac = start + (end - start) * min(0.95, (time.time() - t0) / expected_secs)
            bar.progress(frac, text=text)
            time.sleep(0.1)
        t.join()
        bar.progress(end, text=text)
        if exc[0] is not None:
            raise exc[0]
        return result[0]

    def _handle_api_error(e: Exception):
        msg = str(e).lower()
        if "auth" in msg or "401" in msg:
            st.error("Invalid API key. Check your OpenAI key and try again.", icon="🔑")
        elif "rate" in msg or "429" in msg:
            st.error("Rate limit reached — wait a moment and retry.", icon="⏱")
        elif "quota" in msg:
            st.error("Insufficient OpenAI quota. Check your usage at platform.openai.com.", icon="💳")
        else:
            st.error(f"API error: {e}", icon="❌")

    # ── Taste Profile ──────────────────────────────────────────────────────
    st.subheader("Taste Profile")
    st.caption("AI-generated summary of your film taste · powered by GPT-4o-mini")

    _taste_col, _roast_col, _ = st.columns([1, 1, 4])

    taste_btn = "Regenerate" if "taste_summary" in st.session_state else "Generate taste profile"
    if _taste_col.button(taste_btn, disabled=not bool(api_key), use_container_width=True):
        try:
            with st.status("Generating taste profile…", expanded=True) as _status:
                t0 = time.time()
                st.write("Reading your ratings from the database…")
                prompt = build_taste_prompt(conn)
                bar = st.progress(0.0, text="Calling GPT-4o-mini…")
                summary = _run_with_progress(
                    lambda: generate_taste_summary(prompt, api_key),
                    bar, 0.0, 1.0, 13.0, text="Calling GPT-4o-mini…",
                )
                bar.empty()
                elapsed = time.time() - t0
                _status.update(label=f"Taste profile ready ({elapsed:.1f}s)", state="complete", expanded=False)
            st.session_state["taste_summary"] = summary
        except RuntimeError as e:
            st.error(str(e), icon="⚠️")
        except Exception as e:
            _handle_api_error(e)

    roast_btn = "Regenerate roast" if "roast_summary" in st.session_state else "🔥 Generate ROAST profile 🔥"
    if _roast_col.button(roast_btn, disabled=not bool(api_key), use_container_width=True):
        try:
            with st.status("Loading up the burns…", expanded=True) as _status:
                t0 = time.time()
                st.write("Reading your ratings from the database…")
                prompt = build_roast_prompt(conn)
                bar = st.progress(0.0, text="Calling GPT-4o-mini…")
                roast = _run_with_progress(
                    lambda: generate_roast_summary(prompt, api_key),
                    bar, 0.0, 1.0, 13.0, text="Calling GPT-4o-mini…",
                )
                bar.empty()
                elapsed = time.time() - t0
                _status.update(label=f"Roast profile ready ({elapsed:.1f}s)", state="complete", expanded=False)
            st.session_state["roast_summary"] = roast
        except RuntimeError as e:
            st.error(str(e), icon="⚠️")
        except Exception as e:
            _handle_api_error(e)

    if "taste_summary" in st.session_state:
        with st.container(border=True):
            st.markdown(st.session_state["taste_summary"])

    if "roast_summary" in st.session_state:
        with st.container(border=True):
            st.markdown(st.session_state["roast_summary"])

    # ── Watch Later ────────────────────────────────────────────────────────
    st.subheader("Watch Later")
    st.caption("12 personalised recommendations · powered by GPT-4o-mini")

    watch_btn = "Regenerate" if "watch_later" in st.session_state else "Generate recommendations"
    if st.button(watch_btn, disabled=not bool(api_key)):
        try:
            with st.status("Generating recommendations…", expanded=True) as _status:
                t0 = time.time()
                watched_rows = conn.execute("SELECT movie_name, year FROM movies").fetchall()
                watched_names = [
                    f"{r['movie_name']} ({r['year']})" if r["year"] else r["movie_name"]
                    for r in watched_rows
                ]
                bar = st.progress(0.0, text="Building recommender context…")
                rec_context = _run_with_progress(
                    lambda: build_recommender_context_from_db(init_db(DB_PATH), api_key),
                    bar, 0.0, 0.15, 8.0, text="Building recommender context…",
                )
                recs_prompt = build_recs_prompt(rec_context)
                recs = _run_with_progress(
                    lambda: generate_watch_later(recs_prompt, api_key, watched_names),
                    bar, 0.15, 1.0, 47.0, text="Generating recommendations…",
                )
                bar.empty()
                elapsed = time.time() - t0
                _status.update(label=f"12 recommendations ready ({elapsed:.1f}s)", state="complete", expanded=False)
            st.session_state["watch_later"] = recs
        except RuntimeError as e:
            st.error(str(e), icon="⚠️")
        except Exception as e:
            _handle_api_error(e)

    if "watch_later" in st.session_state:
        with st.container(border=True):
            st.markdown(st.session_state["watch_later"])

else:
    st.info("No movies yet. Click **Sync my ratings** to get started.")
