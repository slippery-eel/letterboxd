"""FastAPI app over the core/ data layer (revamp phase 2).

Local, single-user: bind to 127.0.0.1 only (run.py does). All routes live under /api; if a built
frontend exists in frontend/dist it is served at / with SPA fallback.

Film ids in URLs are the boxd.it short code (`aNGk` for https://boxd.it/aNGk).
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
import tempfile
import webbrowser
from pathlib import Path
from typing import Iterator, Literal

from fastapi import Depends, FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from core import ai, db, queries
from core.jobs import Job, JobBusyError, JobManager, run_import
from core.scraper import FetchError, FilmPageClient, ParseError

EXPORT_URL = "https://letterboxd.com/user/exportdata/"
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
TERMINAL = {"done", "cancelled", "failed"}


# ── Request bodies ────────────────────────────────────────────────────────────

class ScrapeRequest(BaseModel):
    limit: int | None = Field(None, ge=1)
    include_stale: bool = True
    full_refresh: bool = False


class ImportRequest(BaseModel):
    open_export_page: bool = True      # open Letterboxd's export page in the real browser
    wait_seconds: int = Field(300, ge=10, le=1800)
    force: bool = False                # allow importing an export older than current data


def create_app(db_path: Path | str | None = None, open_browser=webbrowser.open) -> FastAPI:
    db_path = Path(db_path or os.environ.get("LETTERBOXD_DB") or db.DB_PATH)
    db.connect(db_path).close()        # create/migrate schema up front
    jobs = JobManager(db_path)

    app = FastAPI(title="Letterboxd Ratings API", version="2.0")
    app.state.jobs = jobs
    app.state.db_path = db_path
    # Vite dev server (phase 3) runs on another port.
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["*"], allow_headers=["*"])

    def get_conn() -> Iterator[sqlite3.Connection]:
        # FastAPI may run this dependency and the endpoint on different threadpool threads.
        conn = db.connect(db_path, check_same_thread=False)
        try:
            yield conn
        finally:
            conn.close()

    def bad_request(fn, *a, **kw):
        try:
            return fn(*a, **kw)
        except ValueError as e:
            raise HTTPException(400, str(e))

    # ── Read endpoints ────────────────────────────────────────────────────────

    @app.get("/api/health")
    def health():
        return {"ok": True}

    @app.get("/api/stats")
    def stats(conn=Depends(get_conn)):
        s = db.stats(conn)
        last = conn.execute("SELECT source, exported_at, finished_at, summary FROM sync_runs "
                            "ORDER BY id DESC LIMIT 1").fetchone()
        s["last_import"] = ({**dict(last), "summary": json.loads(last["summary"] or "{}")} if last else None)
        return s

    @app.get("/api/overview")
    def overview(conn=Depends(get_conn)):
        return queries.overview(conn)

    @app.get("/api/films")
    def films(
        conn=Depends(get_conn),
        scope: str = "rated",
        q: str | None = None,
        genre: list[str] = Query([]),
        director: list[str] = Query([]),
        actor: list[str] = Query([]),
        country: list[str] = Query([]),
        language: list[str] = Query([]),
        decade: list[int] = Query([]),
        popularity: list[str] = Query([]),
        status: list[str] = Query([]),
        kind: list[str] = Query([]),
        runtime_min: int | None = None,
        runtime_max: int | None = None,
        rating_min: float | None = None,
        rating_max: float | None = None,
        avg_min: float | None = None,
        avg_max: float | None = None,
        year_min: int | None = None,
        year_max: int | None = None,
        sort: str = "title",
        order: Literal["asc", "desc"] = "asc",
        limit: int | None = Query(None, ge=1, le=5000),
        offset: int = Query(0, ge=0),
        cast_limit: int = Query(5, ge=0, le=200),
    ):
        flt = queries.FilmFilters(
            scope=scope, q=q, genres=genre, directors=director, actors=actor, countries=country,
            languages=language, decades=decade, popularity=popularity, status=status, kinds=kind,
            runtime_min=runtime_min, runtime_max=runtime_max, rating_min=rating_min,
            rating_max=rating_max, avg_min=avg_min, avg_max=avg_max, year_min=year_min, year_max=year_max)
        return bad_request(queries.list_films, conn, flt, sort=sort, order=order,
                           limit=limit, offset=offset, cast_limit=cast_limit)

    @app.get("/api/films/{code}")
    def film(code: str, conn=Depends(get_conn)):
        f = queries.get_film(conn, queries.film_id_from_code(code))
        if f is None:
            raise HTTPException(404, "Film not found")
        return f

    @app.get("/api/summary/{dimension}")
    def summary(dimension: str, conn=Depends(get_conn), scope: str = "rated",
                min_films: int | None = Query(None, ge=1), top_billed: int | None = Query(None, ge=1),
                limit: int | None = Query(None, ge=1)):
        return bad_request(queries.summary, conn, dimension, scope=scope, min_films=min_films,
                           top_billed=top_billed, limit=limit)

    @app.get("/api/filters")
    def filters(conn=Depends(get_conn), scope: str = "rated"):
        return bad_request(queries.filter_options, conn, scope=scope)

    # ── Single-film refresh ───────────────────────────────────────────────────

    @app.post("/api/films/{code}/scrape")
    def scrape_one(code: str, conn=Depends(get_conn)):
        film_id = queries.film_id_from_code(code)
        if not conn.execute("SELECT 1 FROM films WHERE film_id = ?", (film_id,)).fetchone():
            raise HTTPException(404, "Film not found")
        try:
            page = FilmPageClient(delay=0, retries=1).get_film(film_id)
        except (FetchError, ParseError) as e:
            db.mark_scrape_failed(conn, film_id, str(e))
            raise HTTPException(502, f"Scrape failed: {e}")
        db.save_film_page(conn, film_id, page)
        return queries.get_film(conn, film_id)

    # ── Jobs ──────────────────────────────────────────────────────────────────

    def started(job: Job) -> dict:
        return job.snapshot()

    def guard_busy(fn, *a, **kw) -> Job:
        try:
            return fn(*a, **kw)
        except JobBusyError as e:
            raise HTTPException(409, str(e))

    @app.post("/api/jobs/scrape", status_code=202)
    def start_scrape(req: ScrapeRequest):
        return started(guard_busy(jobs.start_scrape, limit=req.limit, include_stale=req.include_stale,
                                  full_refresh=req.full_refresh))

    @app.post("/api/jobs/import", status_code=202)
    def start_import(req: ImportRequest):
        """Wait for a new export ZIP to land in Downloads, then import it."""
        job = guard_busy(jobs.start_import, wait_seconds=req.wait_seconds, force=req.force)
        if req.open_export_page:
            open_browser(EXPORT_URL)
        return started(job)

    @app.post("/api/import/upload", status_code=202)
    def upload_import(file: UploadFile = File(...), force: bool = False):
        """Import an export ZIP sent from the browser (drag and drop)."""
        if not (file.filename or "").lower().endswith(".zip"):
            raise HTTPException(400, "Expected a Letterboxd export .zip")
        tmpdir = Path(tempfile.mkdtemp(prefix="lbx-upload-"))
        # Keep the original name: it carries the export timestamp used by the stale-export guard.
        dest = tmpdir / Path(file.filename).name
        size = 0
        with dest.open("wb") as out:
            while chunk := file.file.read(1 << 20):
                size += len(chunk)
                if size > MAX_UPLOAD_BYTES:
                    out.close(); shutil.rmtree(tmpdir, ignore_errors=True)
                    raise HTTPException(413, "File too large")
                out.write(chunk)

        def import_then_clean(job: Job, db_path: Path, **kw) -> None:
            try:
                run_import(job, db_path=db_path, zip_path=dest, force=force)
            finally:
                shutil.rmtree(tmpdir, ignore_errors=True)

        try:
            job = jobs.start("import", import_then_clean)
        except JobBusyError as e:
            shutil.rmtree(tmpdir, ignore_errors=True)
            raise HTTPException(409, str(e))
        return started(job)

    # ── AI insights (OpenAI key from the env, or per request; never stored or logged) ──

    @app.get("/api/ai")
    def ai_status(conn=Depends(get_conn)):
        rated = conn.execute("SELECT COUNT(*) FROM user_films WHERE rating IS NOT NULL").fetchone()[0]
        return {"env_key": bool(os.environ.get("OPENAI_API_KEY")), "model": ai.MODEL,
                "rated": rated, "min_rated": ai.MIN_RATED, "results": ai.latest_results(conn)}

    @app.post("/api/ai/{kind}")
    def ai_generate(kind: Literal["taste", "roast", "watch_later"], conn=Depends(get_conn),
                    x_openai_key: str | None = Header(default=None)):
        key = (x_openai_key or "").strip() or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise HTTPException(400, "Add an OpenAI API key to generate insights.")
        try:
            import openai
        except ImportError:
            raise HTTPException(500, "The openai package isn't installed (pip install -r requirements.txt).")
        gen = {"taste": ai.generate_taste, "roast": ai.generate_roast, "watch_later": ai.generate_watch_later}[kind]
        try:
            content = gen(conn, key)
        except ai.NotEnoughRatings as e:
            raise HTTPException(400, str(e))
        except openai.AuthenticationError:
            raise HTTPException(401, "OpenAI rejected that API key.")
        except openai.RateLimitError:
            raise HTTPException(429, "OpenAI rate limit or quota reached. Try again shortly, or check your billing.")
        except (openai.APIError, RuntimeError) as e:
            raise HTTPException(502, f"OpenAI request failed: {getattr(e, 'message', None) or e}")
        return ai.save_result(conn, kind, content)

    @app.get("/api/jobs/active")
    def active_job():
        job = jobs.active
        return job.snapshot() if job else None

    def get_job(job_id: str) -> Job:
        job = jobs.get(job_id)
        if job is None:
            raise HTTPException(404, "Job not found")
        return job

    @app.get("/api/jobs/{job_id}")
    def job_status(job_id: str):
        return get_job(job_id).snapshot()

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str):
        job = get_job(job_id)
        job.cancel()
        return job.snapshot()

    @app.get("/api/jobs/{job_id}/events")
    async def job_events(job_id: str, request: Request, interval: float = Query(1.0, ge=0.1, le=10)):
        """Server-sent events: one `progress` event per interval, then a final `end` event."""
        job = get_job(job_id)

        async def stream():
            while True:
                if await request.is_disconnected():
                    return
                snap = job.snapshot()
                final = snap["status"] in TERMINAL
                yield f"event: {'end' if final else 'progress'}\ndata: {json.dumps(snap)}\n\n"
                if final:
                    return
                await asyncio.sleep(interval)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ── Frontend (once built) ─────────────────────────────────────────────────

    if FRONTEND_DIST.is_dir():
        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str):
            if path.startswith("api/"):
                raise HTTPException(404)
            target = (FRONTEND_DIST / path).resolve()
            if path and target.is_file() and FRONTEND_DIST.resolve() in target.parents:
                return FileResponse(target)
            return FileResponse(FRONTEND_DIST / "index.html")

    return app
