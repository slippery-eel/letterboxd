"""Command line for the new data layer (until the API/UI exist).

    python -m core.cli status                       # counts + what needs scraping
    python -m core.cli import [ZIP] [--force]       # import a ZIP (default: newest in Downloads)
    python -m core.cli scrape [--limit N] [--no-stale] [--full]
    python -m core.cli watchlist [--max-runtime 60] [--sort avg_rating|runtime|added|popularity]
    python -m core.cli check                        # live parser smoke test (1 request)

Add --db PATH to any command to use a different database file.
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from pathlib import Path

from core import db
from core.importer import EXPORT_URL, StaleExportError, import_export, latest_export_zip
from core.jobs import Job, run_scrape
from core.scraper import check_live


def _print_progress(job: Job, stop: threading.Event) -> None:
    while not stop.wait(1):
        s = job.snapshot()
        eta = f" · ~{s['eta_s'] // 60}m{s['eta_s'] % 60:02d}s left" if s["eta_s"] is not None else ""
        print(f"\r[{s['done']}/{s['total']}] ok {s['ok']} · failed {s['failed']}{eta} · "
              f"{(s['current'] or '')[:40]:<40}", end="", flush=True)


def _wait_for_new_export(timeout: int = 300) -> Path | None:
    """Open the export page in the real browser, then wait for a new ZIP to settle in Downloads."""
    import webbrowser

    before = latest_export_zip()
    since = before.stat().st_mtime if before else 0
    webbrowser.open(EXPORT_URL)
    print(f"Opened {EXPORT_URL}. Click Export in your browser; waiting for the ZIP in Downloads…")
    deadline = time.time() + timeout
    while time.time() < deadline:
        z = latest_export_zip()
        if z and z.stat().st_mtime > since:
            size = -1
            while size != z.stat().st_size:   # still downloading?
                size = z.stat().st_size
                time.sleep(1)
            return z
        time.sleep(1)
    print("No new export arrived within 5 minutes.")
    return None


def main(argv: list[str] | None = None) -> int:
    # Film titles are often non-Latin; on Windows, redirected output defaults to cp1252 and would
    # crash on them (e.g. "Shin Godzilla" credits). Never let printing kill a command.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="python -m core.cli")
    p.add_argument("--db", type=Path, default=db.DB_PATH)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    pi = sub.add_parser("import"); pi.add_argument("zip", nargs="?", type=Path); pi.add_argument("--force", action="store_true")
    pi.add_argument("--sync", action="store_true",
                    help="open Letterboxd's export page in your browser and import the ZIP once it downloads")
    ps = sub.add_parser("scrape")
    ps.add_argument("--limit", type=int); ps.add_argument("--no-stale", action="store_true")
    ps.add_argument("--full", action="store_true", help="re-queue every film")
    ps.add_argument("--delay", type=float, default=1.0)
    pw = sub.add_parser("watchlist")
    pw.add_argument("--max-runtime", type=int)
    pw.add_argument("--sort", default="avg_rating", choices=["avg_rating", "runtime", "added", "popularity"])
    pw.add_argument("--top", type=int, default=25)
    sub.add_parser("check")
    a = p.parse_args(argv)

    if a.cmd == "check":
        problems = check_live()
        print("Parser OK" if not problems else "Parser problems:\n  " + "\n  ".join(problems))
        return 1 if problems else 0

    conn = db.connect(a.db)

    if a.cmd == "status":
        print(json.dumps(db.stats(conn), indent=2))
    elif a.cmd == "import":
        zip_path = a.zip or (_wait_for_new_export() if a.sync else latest_export_zip())
        if not zip_path:
            print("No letterboxd-*.zip found in Downloads"); return 1
        try:
            print(json.dumps(import_export(conn, zip_path, force=a.force), indent=2))
        except StaleExportError as e:
            print(e); return 1
    elif a.cmd == "scrape":
        from core.scraper import FilmPageClient
        job, stop = Job(kind="scrape"), threading.Event()
        t = threading.Thread(target=_print_progress, args=(job, stop), daemon=True); t.start()
        try:
            run_scrape(job, db_path=a.db, limit=a.limit, include_stale=not a.no_stale,
                       full_refresh=a.full, client=FilmPageClient(delay=a.delay))
        except KeyboardInterrupt:
            job.cancel()
        stop.set(); t.join()
        s = job.snapshot()
        print(f"\n{s['status']}: {s['message']}")
        for e in s["errors"][-10:]:
            print(f"  ✗ {e['title']}: {e['error']}")
    elif a.cmd == "watchlist":
        rows = db.watchlist(conn, max_runtime=a.max_runtime, order_by=a.sort)
        print(f"{len(rows)} films")
        for r in rows[:a.top]:
            rt = f"{r['runtime_min']}m" if r["runtime_min"] else "?"
            avg = f"{r['avg_rating']:.2f}" if r["avg_rating"] else " -  "
            print(f"  {avg}  {rt:>5}  {r['title']} ({r['year']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
