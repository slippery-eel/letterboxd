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
import plotly.graph_objects as go
from plotly.subplots import make_subplots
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
    "success":     "✅ success",
    "failed":      "❌ failed",
    "pending":     "⏳ pending",
    "not_scraped": "⏳ pending",
}



def rows_to_df(rows) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame([dict(r) for r in rows])
    df["scrape_status"] = df["scrape_status"].map(
        lambda v: _STATUS_ICONS.get(str(v), str(v))
    )
    # Embed movie name in URL hash so LinkColumn can display it as the link label.
    # Regex display_text="#n=(.+)$" extracts the name; # chars in titles are stripped.
    def _movie_link(row):
        url = row.get("letterboxd_url") or ""
        name = str(row.get("movie_name") or "").replace("#", "")
        return f"{url}#n={name}" if url else ""
    df["movie_link"] = df.apply(_movie_link, axis=1)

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
        .set_properties(subset=["Movie", "Status"], **{"text-align": "left"})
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
    padding-top: 1.5rem !important;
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
    display_cols = ["Movie", "My Rating", "Avg Rating", "Difference", "# Ratings", "# Reviews", "Status"]
    view = df[display_cols].copy()
    # Ensure numeric columns are float so Styler formats/colors them correctly
    for col in ["My Rating", "Avg Rating", "Difference", "# Ratings", "# Reviews"]:
        view[col] = pd.to_numeric(view[col], errors="coerce")

    st.dataframe(
        style_table(view),
        use_container_width=True,
        hide_index=True,
        height=600,
        column_config={
            "Movie": st.column_config.LinkColumn(
                "Movie",
                display_text=r"#n=(.+)$",
            ),
        },
    )
    st.caption(f"{len(df)} movies total · {df['Avg Rating'].notna().sum()} with average ratings")

    # ── Histograms ────────────────────────────────────────────────────────
    st.divider()
    st.subheader("Rating Distributions")

    my_vals  = pd.to_numeric(df["My Rating"],  errors="coerce").dropna()
    avg_vals = pd.to_numeric(df["Avg Rating"], errors="coerce").dropna()

    # My ratings: discrete — compute exact value counts at each 0.5 step
    all_steps = [x / 2 for x in range(1, 11)]  # 0.5, 1.0, … 5.0
    my_counts = my_vals.value_counts()
    my_pct = {v: my_counts.get(v, 0) / len(my_vals) * 100 for v in all_steps}

    fig = make_subplots(
        rows=2, cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        subplot_titles=("My Ratings", "Avg Ratings (Letterboxd community)"),
    )

    # Top: exact discrete bars
    fig.add_trace(
        go.Bar(
            x=all_steps,
            y=[my_pct[v] for v in all_steps],
            name="My Rating",
            marker_color="#00B021",
        ),
        row=1, col=1,
    )

    # Bottom: continuous histogram, finer bins
    fig.add_trace(
        go.Histogram(
            x=avg_vals,
            name="Avg Rating",
            xbins=dict(start=0.25, end=5.25, size=0.25),
            histnorm="percent",
            marker_color="#F27405",
        ),
        row=2, col=1,
    )

    shared_axis = dict(
        range=[0.25, 5.25],
        tickvals=all_steps,
        gridcolor="#556678",
        zerolinecolor="#556678",
    )
    fig.update_layout(
        showlegend=False,
        paper_bgcolor="#14171C",
        plot_bgcolor="#2C343F",
        font=dict(color="#C8D4DF"),
        margin=dict(t=40, b=40, l=50, r=20),
        height=480,
        bargap=0.1,
    )
    fig.update_xaxes(**shared_axis)
    fig.update_xaxes(title_text="Rating", row=2, col=1)
    fig.update_yaxes(title_text="% of movies", gridcolor="#556678", zerolinecolor="#556678")

    st.plotly_chart(fig, use_container_width=True)

else:
    st.info("No movies yet. Click **Sync my ratings** to get started.")
