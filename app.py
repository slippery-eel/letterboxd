#!/usr/bin/env python3
"""
Letterboxd Ratings UI
Run with: streamlit run app.py
"""

import csv
import io
import subprocess
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import streamlit as st

from db import DB_PATH, get_all, get_pending, init_db, last_synced_at, update_avg, upsert_movies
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
                    "letterboxd_url": row.get("Letterboxd URI", ""),
                    "my_rating": row.get("Rating", ""),
                }
                for row in reader
            ]


def rows_to_df(rows) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([dict(r) for r in rows])
    # Rename for display
    df = df.rename(columns={
        "movie_name": "Movie",
        "input_url": "Input URL",
        "letterboxd_url": "Letterboxd URL",
        "my_rating": "My Rating",
        "average_rating": "Avg Rating",
        "rating_difference": "Difference",
        "rating_count": "# Ratings",
        "review_count": "# Reviews",
        "scrape_status": "Status",
        "error_message": "Error",
        "my_rating_synced_at": "Synced At",
        "avg_scraped_at": "Avg Scraped At",
    })
    return df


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
div[data-testid="column"]:nth-child(1) button {
    background-color: #00B021 !important;
    color: #FFFFFF !important;
    border: none !important;
    font-weight: 600;
}
div[data-testid="column"]:nth-child(1) button:hover {
    background-color: #00901A !important;
}

/* Third button (Refresh all) — orange */
div[data-testid="column"]:nth-child(3) button {
    background-color: #14171C !important;
    color: #F27405 !important;
    border: 1px solid #F27405 !important;
}
div[data-testid="column"]:nth-child(3) button:hover {
    background-color: #F27405 !important;
    color: #FFFFFF !important;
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
hr { border-color: #556678 !important; opacity: 0.4; }

/* ── Caption / footer text ── */
[data-testid="stCaptionContainer"] { color: #556678 !important; }
</style>
""", unsafe_allow_html=True)

st.title("Letterboxd Ratings")

conn = init_db(DB_PATH)

synced = last_synced_at(conn)
if synced:
    utc_dt = datetime.fromisoformat(synced).replace(tzinfo=timezone.utc)
    local_dt = utc_dt.astimezone()
    synced_str = local_dt.strftime("%d %b %Y at %I:%M %p").lstrip("0")
    st.info(f"**My ratings last synced:** {synced_str}", icon="🕐")
else:
    st.warning("No data yet — click **Sync my ratings** to get started.", icon="👋")

# ── Action buttons ────────────────────────────────────────────────────────────

pending_count = len(get_pending(conn))

col1, col2, col3 = st.columns(3)

sync_clicked = col1.button("⬇ Sync my ratings", use_container_width=True)

fetch_label = f"▶ Fetch missing averages ({pending_count})" if pending_count else "▶ Fetch missing averages (0)"
fetch_clicked = col2.button(fetch_label, disabled=(pending_count == 0), use_container_width=True)

all_count = len(get_all(conn))
refresh_label = f"↺ Refresh all averages ({all_count}) ⚠"
refresh_clicked = col3.button(refresh_label, disabled=(all_count == 0), use_container_width=True)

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
        new_pending = len(get_pending(conn))
        status_box.success(
            f"Synced **{len(ratings)} movies**. "
            f"{new_pending} movie(s) don't have average ratings yet — click **Fetch missing averages** to get them.",
            icon="✅",
        )
        st.rerun()

# ── Fetch missing averages ────────────────────────────────────────────────────

if fetch_clicked or refresh_clicked:
    if refresh_clicked:
        # Mark everything as pending so it gets re-scraped
        conn.execute("UPDATE movies SET avg_scraped_at = NULL, scrape_status = 'pending'")
        conn.commit()

    to_scrape = get_pending(conn)
    total = len(to_scrape)
    est_minutes = round(total / 60)
    status_box.info(f"Scraping {total} movies (~{max(1, est_minutes)} min)… You can leave this running.")

    scraper = LetterboxdScraper(delay=1.0)
    bar = progress_bar.progress(0, text="Starting…")

    for i, row in enumerate(to_scrape):
        bar.progress((i + 1) / total, text=f"[{i+1}/{total}] {row['movie_name']}")
        result = scraper.get_rating(row["movie_name"], row["input_url"])
        update_avg(conn, row["input_url"], result)

    bar.empty()
    status_box.success(f"Done! Scraped {total} movies.")
    st.rerun()

# ── Table ─────────────────────────────────────────────────────────────────────

st.divider()

rows = get_all(conn)
if rows:
    df = rows_to_df(rows)

    # Display columns — hide raw URLs and timestamps from the main view
    display_cols = ["Movie", "My Rating", "Avg Rating", "Difference", "# Ratings", "# Reviews", "Status"]
    st.dataframe(
        df[display_cols],
        use_container_width=True,
        hide_index=True,
        column_config={
            "My Rating": st.column_config.NumberColumn(format="%.1f"),
            "Avg Rating": st.column_config.NumberColumn(format="%.2f"),
            "Difference": st.column_config.NumberColumn(format="%.2f"),
            "# Ratings": st.column_config.NumberColumn(format="%d"),
            "# Reviews": st.column_config.NumberColumn(format="%d"),
        },
    )
    st.caption(f"{len(df)} movies total · {df['Avg Rating'].notna().sum()} with average ratings")
else:
    st.info("No movies yet. Click **Sync my ratings** to get started.")
