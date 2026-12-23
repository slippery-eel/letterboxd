"""Background jobs: scrape films and import exports without blocking the UI.

Jobs run in a daemon thread with their own SQLite connection and report progress through a
thread-safe snapshot (`Job.snapshot()`), which the API layer will stream to the frontend.
Scraping is resumable for free: each film's result is committed as soon as it's fetched, so a
cancelled or crashed job just leaves the remaining films queued.

Only one job runs at a time (they'd share the same rate limit and database rows).
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from core import db
from core.importer import DOWNLOADS_DIR, import_export
from core.scraper import FetchError, FilmPageClient, ParseError

# Abort a scrape after this many failures in a row: Letterboxd is probably blocking us, and
# carrying on would just burn every film's retry budget.
MAX_CONSECUTIVE_FAILURES = 5


@dataclass
class Job:
    kind: str                                   # scrape | import
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    status: str = "running"                     # running | done | cancelled | failed
    message: str = ""
    total: int = 0
    done: int = 0
    ok: int = 0
    failed: int = 0
    current: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    errors: list[dict] = field(default_factory=list)   # most recent last, capped
    result: dict | None = None
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def update(self, **kw) -> None:
        with self._lock:
            for k, v in kw.items():
                setattr(self, k, v)

    def add_error(self, title: str, error: str) -> None:
        with self._lock:
            self.errors = (self.errors + [{"title": title, "error": error}])[-50:]

    def snapshot(self) -> dict:
        with self._lock:
            elapsed = (self.finished_at or time.time()) - self.started_at
            eta = None
            if self.status == "running" and self.done and self.total:
                eta = round(elapsed / self.done * (self.total - self.done))
            return {
                "id": self.id, "kind": self.kind, "status": self.status, "message": self.message,
                "total": self.total, "done": self.done, "ok": self.ok, "failed": self.failed,
                "current": self.current, "elapsed_s": round(elapsed), "eta_s": eta,
                "errors": list(self.errors), "result": self.result,
            }


# ── Job bodies (also callable synchronously, e.g. from the CLI) ───────────────

def run_scrape(job: Job, db_path: Path = db.DB_PATH, limit: int | None = None,
               include_stale: bool = True, full_refresh: bool = False,
               client: FilmPageClient | None = None) -> None:
    conn = db.connect(db_path)
    client = client or FilmPageClient()
    try:
        if full_refresh:
            db.reset_for_full_refresh(conn)
        queue = db.films_to_scrape(conn, limit=limit, include_stale=include_stale)
        job.update(total=len(queue), message=f"Scraping {len(queue)} films")
        streak = 0
        for row in queue:
            if job.cancelled:
                job.update(status="cancelled", message=f"Cancelled after {job.done} of {job.total}")
                return
            label = f"{row['title']} ({row['year']})" if row["year"] else row["title"]
            job.update(current=label)
            try:
                page = client.get_film(row["film_id"])
            except (FetchError, ParseError) as e:
                db.mark_scrape_failed(conn, row["film_id"], str(e))
                job.add_error(label, str(e))
                job.update(done=job.done + 1, failed=job.failed + 1)
                streak += 1
                if streak >= MAX_CONSECUTIVE_FAILURES:
                    job.update(status="failed",
                               message=f"Stopped: {streak} failures in a row (last: {e}). "
                                       "Letterboxd may be rate-limiting; try again later.")
                    return
                continue
            db.save_film_page(conn, row["film_id"], page)
            streak = 0
            job.update(done=job.done + 1, ok=job.ok + 1)
        job.update(status="done", current=None,
                   message=f"Scraped {job.ok} films" + (f", {job.failed} failed" if job.failed else ""))
    except Exception as e:  # unexpected bug: surface it rather than dying silently in a thread
        job.update(status="failed", message=f"{type(e).__name__}: {e}")
        raise
    finally:
        job.update(finished_at=time.time())
        conn.close()


def run_import(job: Job, db_path: Path = db.DB_PATH, zip_path: Path | None = None,
               wait_seconds: int = 300, force: bool = False,
               downloads: Path = DOWNLOADS_DIR) -> None:
    """Import `zip_path`, or wait up to `wait_seconds` for a new export ZIP in Downloads."""
    conn = db.connect(db_path)
    try:
        if zip_path is None:
            existing = set(downloads.glob("letterboxd-*.zip"))
            deadline = time.time() + wait_seconds
            job.update(message="Waiting for the export ZIP in Downloads…", total=wait_seconds)
            while zip_path is None:
                if job.cancelled:
                    job.update(status="cancelled", message="Cancelled while waiting for the export")
                    return
                if time.time() > deadline:
                    job.update(status="failed", message="No new export ZIP appeared in Downloads")
                    return
                new = sorted(set(downloads.glob("letterboxd-*.zip")) - existing,
                             key=lambda p: p.stat().st_mtime)
                # A ZIP that is still being written can't be opened yet; wait for it to settle.
                if new and time.time() - new[-1].stat().st_mtime > 1:
                    zip_path = new[-1]
                else:
                    job.update(done=int(wait_seconds - (deadline - time.time())))
                    time.sleep(1)
        job.update(current=zip_path.name, message=f"Importing {zip_path.name}")
        summary = import_export(conn, zip_path, force=force)
        job.update(status="done", result=summary, done=job.total,
                   message=f"Imported {summary['films_in_export']} films "
                           f"({summary['watchlist']} on your watchlist)")
    except Exception as e:
        job.update(status="failed", message=str(e))
    finally:
        job.update(finished_at=time.time())
        conn.close()


# ── Manager ───────────────────────────────────────────────────────────────────

class JobBusyError(Exception):
    pass


class JobManager:
    def __init__(self, db_path: Path = db.DB_PATH):
        self.db_path = db_path
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}
        self._active: Job | None = None

    def start(self, kind: str, target: Callable[..., None], **kwargs) -> Job:
        """Run target(job, db_path=..., **kwargs) in a thread. Raises JobBusyError if one is running."""
        with self._lock:
            if self._active and self._active.status == "running":
                raise JobBusyError(f"A {self._active.kind} job is already running ({self._active.id})")
            job = Job(kind=kind)
            self._jobs[job.id] = job
            self._active = job
        threading.Thread(target=self._run, args=(target, job), kwargs=kwargs,
                         name=f"job-{kind}-{job.id}", daemon=True).start()
        return job

    def _run(self, target, job: Job, **kwargs) -> None:
        try:
            target(job, db_path=self.db_path, **kwargs)
        except Exception:
            pass  # already recorded on the job by the job body

    def start_scrape(self, **kwargs) -> Job:
        return self.start("scrape", run_scrape, **kwargs)

    def start_import(self, **kwargs) -> Job:
        return self.start("import", run_import, **kwargs)

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    @property
    def active(self) -> Job | None:
        return self._active
