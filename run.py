"""Start the new app at http://127.0.0.1:8000 (API under /api, docs at /docs).

    python run.py                 # serve the app (frontend/dist) + API and open the browser
    python run.py --no-browser
    python run.py --reload        # auto-restart on code changes (development)
    python run.py --db path.db    # use another database file

Binds to 127.0.0.1 only: this is a personal, local app with no authentication.
"""

import argparse
import os
import threading
import webbrowser

from pathlib import Path

import uvicorn

FRONTEND_BUILT = (Path(__file__).resolve().parent / "frontend" / "dist" / "index.html").exists()


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--db", help="database file (default: letterboxd.db)")
    p.add_argument("--reload", action="store_true")
    p.add_argument("--no-browser", action="store_true")
    a = p.parse_args()

    if a.db:
        os.environ["LETTERBOXD_DB"] = a.db
    url = f"http://127.0.0.1:{a.port}/" if FRONTEND_BUILT else f"http://127.0.0.1:{a.port}/docs"
    if not a.no_browser:
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    print(f"Serving on http://127.0.0.1:{a.port}  (API docs: /docs)")
    if not FRONTEND_BUILT:
        print("Frontend not built yet: cd frontend && npm install && npm run build")
    uvicorn.run("api.app:create_app", factory=True, host="127.0.0.1", port=a.port, reload=a.reload,
                log_level="info")


if __name__ == "__main__":
    main()
