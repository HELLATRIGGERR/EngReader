from __future__ import annotations

import argparse
import threading
import time
import webbrowser

import uvicorn


def _open_browser_later(url: str) -> None:
    time.sleep(1.1)
    webbrowser.open(url)


def main() -> None:
    parser = argparse.ArgumentParser(description="EngReader — Parallel PDF & Markdown Reader")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--web", action="store_true", help="Run in browser mode instead of desktop app")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    if not args.web:
        from desktop import launch_desktop

        raise SystemExit(launch_desktop(port=args.port))

    url = f"http://{args.host}:{args.port}"
    print(f"\n  EngReader (web) запущено: {url}\n")

    if not args.no_browser:
        threading.Thread(target=_open_browser_later, args=(url,), daemon=True).start()

    uvicorn.run("app.main:app", host=args.host, port=args.port, reload=False, log_level="info")


if __name__ == "__main__":
    main()
