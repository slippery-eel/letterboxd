#!/usr/bin/env python3
"""
Letterboxd Data Exporter
Opens the Letterboxd export page in your real browser, waits for you to
log in and click the export button, then processes the downloaded ZIP
into movies_input.csv for the scraper.
"""

import csv
import io
import subprocess
import sys
import time
import zipfile
from pathlib import Path


EXPORT_URL = "https://letterboxd.com/user/exportdata/"
DOWNLOADS_DIR = Path.home() / "Downloads"


def open_browser(url: str):
    """Open a URL in the default browser."""
    subprocess.Popen(["cmd", "/c", "start", "", url], shell=False)


def wait_for_zip_download(timeout: int = 300) -> Path:
    """Watch Downloads folder for a new letterboxd ZIP file."""
    # Snapshot existing ZIPs before we start
    existing = {f for f in DOWNLOADS_DIR.glob("letterboxd-*.zip")}
    print(f"Watching {DOWNLOADS_DIR} for a Letterboxd export ZIP...")

    deadline = time.time() + timeout
    while time.time() < deadline:
        current = {f for f in DOWNLOADS_DIR.glob("letterboxd-*.zip")}
        new_files = current - existing
        # Ignore partial downloads (.crdownload / .part)
        complete = [f for f in new_files if f.suffix == ".zip"]
        if complete:
            zip_path = sorted(complete, key=lambda f: f.stat().st_mtime)[-1]
            print(f"  Found: {zip_path.name}")
            return zip_path
        time.sleep(2)

    raise RuntimeError(
        f"No Letterboxd ZIP appeared in {DOWNLOADS_DIR} within {timeout}s. "
        "Make sure you clicked the Export button on the page."
    )


def extract_ratings(zip_path: Path) -> list[dict]:
    with zipfile.ZipFile(zip_path) as zf:
        names = zf.namelist()
        ratings_file = next((n for n in names if n.endswith("ratings.csv")), None)
        if not ratings_file:
            raise RuntimeError(f"ratings.csv not found in ZIP. Files: {names}")
        with zf.open(ratings_file) as f:
            reader = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8"))
            return list(reader)


def write_movies_input(ratings: list[dict], output_path: str):
    with open(output_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["movie_name", "letterboxd_url", "my_rating"])
        writer.writeheader()
        for row in ratings:
            writer.writerow({
                "movie_name": row.get("Name") or row.get("Film", ""),
                "letterboxd_url": row.get("Letterboxd URI", ""),
                "my_rating": row.get("Rating", ""),
            })
    print(f"  Saved {len(ratings)} movies to: {output_path}")


if __name__ == "__main__":
    output_csv = sys.argv[1] if len(sys.argv) > 1 else "movies_input.csv"

    print(f"Opening: {EXPORT_URL}")
    print("  -> Log in if needed, then click the Export button.")
    print("  -> The script will continue automatically once the ZIP downloads.\n")
    open_browser(EXPORT_URL)

    zip_path = wait_for_zip_download()
    ratings = extract_ratings(zip_path)
    print(f"  Found {len(ratings)} rated movies.")
    write_movies_input(ratings, output_csv)
    print("Done.")
