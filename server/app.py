"""Lokalny serwer HTTP dla CNMX Toolkit (M0, read-only).

Uruchomienie:
    python server\\app.py --open
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

REPO_ROOT = Path(__file__).resolve().parents[1]
WEB_DIR = REPO_ROOT / "web"
CACHE_DIR = REPO_ROOT / ".cache"

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.inventory import VERSION, build_report, build_table_detail  # noqa: E402
from core.tables import TABLES  # noqa: E402

CONFIG_PATH = REPO_ROOT / "config.json"


def load_config() -> dict:
    cfg = {"game_dir": "", "lang": "pol", "port": 8765}
    if CONFIG_PATH.is_file():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            print(f"[config] nie mozna wczytac {CONFIG_PATH}: {exc}", file=sys.stderr)
    return cfg


class AppState:
    def __init__(self, game_dir: Path, lang: str):
        self.game_dir = game_dir
        self.lang = lang
        self._report_lock = threading.Lock()

    def report(self) -> dict:
        with self._report_lock:
            return build_report(self.game_dir, self.lang, CACHE_DIR)

    def table(self, name: str) -> dict:
        if name not in TABLES:
            raise KeyError(f"nieznana tabela: {name}")
        return build_table_detail(self.game_dir, name, self.lang, CACHE_DIR)


class Handler(BaseHTTPRequestHandler):
    state: AppState
    server_version = "cnmx-toolkit/" + VERSION

    # --- narzedzia odpowiedzi -------------------------------------------------
    def _send(self, status: int, body: bytes, content_type: str):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _error(self, status: int, message: str):
        self._json(status, {"error": message})

    # --- routing --------------------------------------------------------------
    def do_GET(self):  # noqa: N802 (API http.server)
        parts = urlsplit(self.path)
        path = parts.path
        try:
            if path == "/api/health":
                self._json(
                    200,
                    {
                        "ok": True,
                        "version": VERSION,
                        "game_dir": str(self.state.game_dir),
                        "lang": self.state.lang,
                    },
                )
            elif path == "/api/report":
                self._json(200, self.state.report())
            elif path == "/api/table":
                query = parse_qs(parts.query)
                name = (query.get("name") or [""])[0]
                self._json(200, self.state.table(name))
            elif path == "/api/tables":
                self._json(
                    200,
                    {
                        "tables": [
                            {"name": key, "label": cfg["label"]}
                            for key, cfg in TABLES.items()
                        ]
                    },
                )
            else:
                self._static(path)
        except KeyError as exc:
            self._error(404, str(exc))
        except FileNotFoundError as exc:
            self._error(404, str(exc))
        except Exception as exc:  # pragma: no cover - diagnostyka
            traceback.print_exc()
            self._error(500, f"{type(exc).__name__}: {exc}")

    def _static(self, path: str):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        target = (WEB_DIR / rel).resolve()
        try:
            target.relative_to(WEB_DIR.resolve())
        except ValueError:
            self._error(403, "sciezka poza katalogiem web/")
            return
        if not target.is_file():
            self._error(404, f"brak pliku: {rel}")
            return
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in (
            "application/javascript",
            "application/json",
        ):
            content_type += "; charset=utf-8"
        self._send(200, target.read_bytes(), content_type)

    def log_message(self, fmt, *args):  # ciszej niz domyslnie
        sys.stderr.write("[http] " + (fmt % args) + "\n")


def parse_args(argv: list[str]) -> argparse.Namespace:
    cfg = load_config()
    parser = argparse.ArgumentParser(description="CNMX Toolkit - inwentarz danych (read-only)")
    parser.add_argument("--game-dir", default=cfg.get("game_dir") or "")
    parser.add_argument("--lang", default=cfg.get("lang") or "pol")
    parser.add_argument("--port", type=int, default=int(cfg.get("port") or 8765))
    parser.add_argument("--open", action="store_true", help="otworz przegladarke po starcie")
    parser.add_argument("--no-browser", action="store_true", help="nie otwieraj przegladarki")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    if not args.game_dir:
        print(
            "Brak katalogu gry. Ustaw \"game_dir\" w config.json albo podaj --game-dir.",
            file=sys.stderr,
        )
        return 2
    game_dir = Path(args.game_dir).expanduser().resolve()
    if not game_dir.is_dir():
        print(f"Katalog gry nie istnieje: {game_dir}", file=sys.stderr)
        return 2

    Handler.state = AppState(game_dir, args.lang)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"CNMX Toolkit {VERSION} (read-only)")
    print(f"  gra:     {game_dir}")
    print(f"  adres:   {url}")
    print("  stop:    Ctrl+C")
    if args.open and not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n[stop] zamkniecie serwera")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
