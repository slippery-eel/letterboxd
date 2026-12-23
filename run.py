"""Start the new app at http://127.0.0.1:8000 (API under /api, docs at /docs).

    python run.py                 # serve the app (frontend/dist) + API and open the browser
    python run.py --no-browser
    python run.py --reload        # auto-restart on code changes (development)
    python run.py --db path.db    # use another database file
    python run.py --build         # (re)build the frontend first (needs Node.js)

Binds to 127.0.0.1 only: this is a personal, local app with no authentication.
"""

import argparse
import os
import shutil
import subprocess
import sys
import threading
import webbrowser

from pathlib import Path

import uvicorn

FRONTEND = Path(__file__).resolve().parent / "frontend"


def build_frontend() -> bool:
    npm = shutil.which("npm")
    if not npm:
        print("Node.js (npm) isn't installed: get it from https://nodejs.org, then run python run.py --build")
        return False
    for args in (["install"], ["run", "build"]):
        print(f"$ npm {' '.join(args)}")
        if subprocess.run([npm, *args], cwd=FRONTEND).returncode != 0:
            return False
    return True


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--db", help="database file (default: letterboxd.db)")
    p.add_argument("--reload", action="store_true")
    p.add_argument("--no-browser", action="store_true")
    p.add_argument("--build", action="store_true", help="npm install + build the frontend before serving")
    a = p.parse_args()

    if a.build and not build_frontend():
        sys.exit(1)
    built = (FRONTEND / "dist" / "index.html").exists()

    if a.db:
        os.environ["LETTERBOXD_DB"] = a.db
    url = f"http://127.0.0.1:{a.port}/" if built else f"http://127.0.0.1:{a.port}/docs"
    if not a.no_browser:
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    print(f"Serving on http://127.0.0.1:{a.port}  (API docs: /docs)")
    if not built:
        print("The frontend isn't built yet, so only the API is up. Run: python run.py --build")
    uvicorn.run("api.app:create_app", factory=True, host="127.0.0.1", port=a.port, reload=a.reload,
                log_level="info")


if __name__ == "__main__":
    main()
