"""Lokalny serwer HTTP dla CNMX Toolkit (inwentarz + bezpieczne kreatory).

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
MAX_BODY_BYTES = 1024 * 1024

if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from core.goods import (  # noqa: E402
    CreateGoodRequest,
    MAX_MODDED_GOODS,
    ModdedGoodRegistrySpec,
    ValidationError,
    apply_create_good,
    list_good_palettes,
    list_landscape_types,
    list_modded_goods_registry,
)
from core.houses import (  # noqa: E402
    CreateHouseRequest,
    apply_create_house,
    find_single_level_gfx_house_ids,
)
from core.inventory import VERSION, build_report, build_table_detail  # noqa: E402
from core.safeio import ConflictError, SafeIOError  # noqa: E402
from core.tables import TABLES  # noqa: E402

CONFIG_PATH = REPO_ROOT / "config.json"


def load_config() -> dict:
    cfg = {"game_dir": "", "lang": "pol", "port": 8765, "backup_root": ""}
    if CONFIG_PATH.is_file():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (OSError, ValueError) as exc:
            print(f"[config] nie mozna wczytac {CONFIG_PATH}: {exc}", file=sys.stderr)
    return cfg


def default_backup_root(game_dir: Path) -> Path:
    return game_dir.parent / "CnMod-backups" / "cnmx-toolkit"


def _opt_int(payload: dict, key: str, *, default: int | None = None) -> int | None:
    if key not in payload or payload[key] is None or payload[key] == "":
        return default
    raw = payload[key]
    if isinstance(raw, bool):
        raise ValidationError([f"pole '{key}' musi byc liczba calkowita"])
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return default
        try:
            return int(text)
        except ValueError as exc:
            raise ValidationError([f"pole '{key}' musi byc liczba calkowita: {raw!r}"]) from exc
    raise ValidationError([f"pole '{key}' musi byc liczba calkowita"])


def _req_int(payload: dict, key: str) -> int:
    value = _opt_int(payload, key, default=None)
    if value is None:
        raise ValidationError([f"brak wymaganego pola liczbowego '{key}'"])
    return value


def _parse_int_list(raw, key: str) -> list[int] | None:
    if raw is None or raw == "":
        return None
    if isinstance(raw, list):
        out: list[int] = []
        for item in raw:
            if isinstance(item, bool):
                raise ValidationError([f"pole '{key}' zawiera wartosc logiczna"])
            try:
                out.append(int(item))
            except (TypeError, ValueError) as exc:
                raise ValidationError([f"pole '{key}' musi zawierac liczby: {item!r}"]) from exc
        return out
    if isinstance(raw, str):
        parts = [p.strip() for p in raw.replace(";", ",").split(",") if p.strip()]
        if not parts:
            return []
        try:
            return [int(p) for p in parts]
        except ValueError as exc:
            raise ValidationError([f"pole '{key}' musi zawierac liste liczb po przecinku"]) from exc
    raise ValidationError([f"niepoprawny format pola '{key}'"])


def _parse_tuples(raw, key: str, arity: int) -> list[tuple[int, ...]] | None:
    if raw is None or raw == "":
        return None
    rows: list[tuple[int, ...]] = []
    if isinstance(raw, str):
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
        if not lines:
            return []
        for ln in lines:
            parts = ln.replace(",", " ").replace(";", " ").split()
            if len(parts) != arity:
                raise ValidationError(
                    [f"pole '{key}': linia {ln!r} musi miec dokladnie {arity} liczby"]
                )
            try:
                rows.append(tuple(int(p) for p in parts))
            except ValueError as exc:
                raise ValidationError(
                    [f"pole '{key}': linia {ln!r} zawiera nieliczbe"]
                ) from exc
        return rows
    if isinstance(raw, list):
        for item in raw:
            if not isinstance(item, (list, tuple)) or len(item) != arity:
                raise ValidationError(
                    [f"pole '{key}': kazdy element musi miec {arity} liczby"]
                )
            try:
                rows.append(tuple(int(x) for x in item))
            except (TypeError, ValueError) as exc:
                raise ValidationError([f"pole '{key}' zawiera nieliczbe: {item!r}"]) from exc
        return rows
    raise ValidationError([f"niepoprawny format pola '{key}'"])


def parse_good_request(payload: dict) -> CreateGoodRequest:
    if not isinstance(payload, dict):
        raise ValidationError(["oczekiwano obiektu JSON"])
    registry_raw = payload.get("registry")
    registry: ModdedGoodRegistrySpec | None = None
    if isinstance(registry_raw, dict) and registry_raw.get("enabled", True):
        registry = ModdedGoodRegistrySpec(
            landscapetype=_opt_int(registry_raw, "landscapetype"),
            job=_opt_int(registry_raw, "job", default=0) or 0,
            house=_opt_int(registry_raw, "house", default=0) or 0,
            carry_type=_opt_int(registry_raw, "carry_type", default=0) or 0,
            carry_source=_opt_int(registry_raw, "carry_source", default=0) or 0,
            icon_fallback=_opt_int(registry_raw, "icon_fallback", default=3) or 0,
        )
    return CreateGoodRequest(
        good_id=_req_int(payload, "good_id"),
        source_id=_req_int(payload, "source_id"),
        engine_name=str(payload.get("engine_name") or ""),
        display_name_sg=str(payload.get("display_name_sg") or ""),
        display_name_pl=str(payload.get("display_name_pl") or ""),
        palette=str(payload.get("palette") or ""),
        landscapetype=_opt_int(payload, "landscapetype"),
        is_input=1 if payload.get("is_input", True) else 0,
        is_house=1 if payload.get("is_house", True) else 0,
        is_map=1 if payload.get("is_map", False) else 0,
        production_input_goods=_parse_int_list(
            payload.get("production_input_goods"), "production_input_goods"
        ),
        atomic_for_production=_opt_int(payload, "atomic_for_production"),
        clear_harvest_fields=bool(payload.get("clear_harvest_fields", True)),
        category=_opt_int(payload, "category"),
        register_landscape_map=bool(payload.get("register_landscape_map", False)),
        replace_name=bool(payload.get("replace_name", False)),
        registry=registry,
        allow_duplicate_source=bool(payload.get("allow_duplicate_source", False)),
    )


def parse_house_request(payload: dict) -> CreateHouseRequest:
    if not isinstance(payload, dict):
        raise ValidationError(["oczekiwano obiektu JSON"])
    workers_raw = _parse_tuples(payload.get("workers"), "workers", 2)
    stocks_raw = _parse_tuples(payload.get("stocks"), "stocks", 3)
    return CreateHouseRequest(
        house_id=_req_int(payload, "house_id"),
        source_id=_req_int(payload, "source_id"),
        debugname=str(payload.get("debugname") or ""),
        display_name_sg=str(payload.get("display_name_sg") or ""),
        display_name_pl=str(payload.get("display_name_pl") or ""),
        edit_name=str(payload.get("edit_name") or ""),
        logicmaintype=_opt_int(payload, "logicmaintype"),
        workers=[(a, b) for a, b in workers_raw] if workers_raw is not None else None,
        productions=_parse_int_list(payload.get("productions"), "productions"),
        stocks=[(a, b, c) for a, b, c in stocks_raw] if stocks_raw is not None else None,
        replace_name=bool(payload.get("replace_name", False)),
    )


class AppState:
    def __init__(self, game_dir: Path, lang: str, backup_root: Path | None = None):
        self.game_dir = game_dir
        self.lang = lang
        self.backup_root = backup_root or default_backup_root(game_dir)
        self._lock = threading.Lock()

    def report(self) -> dict:
        with self._lock:
            return build_report(self.game_dir, self.lang, CACHE_DIR)

    def table(self, name: str) -> dict:
        if name not in TABLES:
            raise KeyError(f"nieznana tabela: {name}")
        return build_table_detail(self.game_dir, name, self.lang, CACHE_DIR)

    def options(self) -> dict:
        with self._lock:
            report = build_report(self.game_dir, self.lang, CACHE_DIR)
            goods_detail = build_table_detail(self.game_dir, "goods", self.lang, CACHE_DIR)
            houses_detail = build_table_detail(self.game_dir, "houses", self.lang, CACHE_DIR)
            jobs_detail = build_table_detail(self.game_dir, "jobs", self.lang, CACHE_DIR)
            dup_goods = set(report["tables"]["goods"].get("duplicates", {}).keys())
            single_gfx = find_single_level_gfx_house_ids(self.game_dir)
            lt_map = list_landscape_types(self.game_dir)
            reg_rows = list_modded_goods_registry(self.game_dir)
            return {
                "backup_root": str(self.backup_root),
                "goods": [
                    {
                        "id": row["id"],
                        "name": row["name"] or "",
                        "duplicate": str(row["id"]) in dup_goods,
                    }
                    for row in goods_detail["rows"]
                    if row["id"] is not None
                ],
                "free_good_ids": report["tables"]["goods"].get("free_ids", []),
                "houses": [
                    {
                        "id": row["id"],
                        "name": row["name"] or "",
                        "single_level_gfx": row["id"] in single_gfx,
                    }
                    for row in houses_detail["rows"]
                    if row["id"] is not None
                ],
                "free_house_ids": report["tables"]["houses"].get("free_ids", []),
                "jobs": [
                    {"id": row["id"], "name": row["name"] or ""}
                    for row in jobs_detail["rows"]
                    if row["id"] is not None
                ],
                "palettes": list_good_palettes(self.game_dir),
                "landscape_types": [
                    {"id": k, "name": v} for k, v in sorted(lt_map.items())
                ],
                "free_landscape_ids": [i for i in range(88, 127) if i not in lt_map],
                "cnmx_registry": {
                    "count": len(reg_rows),
                    "max": MAX_MODDED_GOODS,
                    "entries": reg_rows,
                },
            }

    def goods_tx(self, payload: dict, *, dry_run: bool) -> dict:
        req = parse_good_request(payload)
        with self._lock:
            return apply_create_good(
                self.game_dir,
                req,
                lang=self.lang,
                backup_root=None if dry_run else self.backup_root,
                dry_run=dry_run,
            )

    def houses_tx(self, payload: dict, *, dry_run: bool) -> dict:
        req = parse_house_request(payload)
        with self._lock:
            return apply_create_house(
                self.game_dir,
                req,
                backup_root=None if dry_run else self.backup_root,
                dry_run=dry_run,
            )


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

    def _error(self, status: int, message: str, extra: dict | None = None):
        payload: dict = {"ok": False, "error": message}
        if extra:
            payload.update(extra)
        self._json(status, payload)

    def _read_json_body(self) -> dict:
        raw_len = self.headers.get("Content-Length")
        if raw_len is None:
            raise ValidationError(["brak naglowka Content-Length"])
        try:
            length = int(raw_len)
        except ValueError as exc:
            raise ValidationError(["niepoprawny Content-Length"]) from exc
        if length < 0 or length > MAX_BODY_BYTES:
            raise ValidationError([f"rozmiar zadania poza limitem ({MAX_BODY_BYTES} B)"])
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if ctype != "application/json":
            raise ValidationError(["oczekiwano Content-Type: application/json"])
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise ValidationError([f"niepoprawny JSON: {exc}"]) from exc
        if not isinstance(data, dict):
            raise ValidationError(["oczekiwano obiektu JSON"])
        return data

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
                        "backup_root": str(self.state.backup_root),
                        "lang": self.state.lang,
                    },
                )
            elif path == "/api/report":
                self._json(200, self.state.report())
            elif path == "/api/options":
                self._json(200, self.state.options())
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

    def do_POST(self):  # noqa: N802 (API http.server)
        parts = urlsplit(self.path)
        path = parts.path
        try:
            if path == "/api/goods/preview":
                payload = self._read_json_body()
                result = self.state.goods_tx(payload, dry_run=True)
                self._json(200, {"ok": True, **result})
            elif path == "/api/goods/apply":
                payload = self._read_json_body()
                result = self.state.goods_tx(payload, dry_run=False)
                self._json(200, {"ok": True, **result})
            elif path == "/api/houses/preview":
                payload = self._read_json_body()
                result = self.state.houses_tx(payload, dry_run=True)
                self._json(200, {"ok": True, **result})
            elif path == "/api/houses/apply":
                payload = self._read_json_body()
                result = self.state.houses_tx(payload, dry_run=False)
                self._json(200, {"ok": True, **result})
            else:
                self._error(404, f"nieznany endpoint: {path}")
        except ValidationError as exc:
            self._error(400, str(exc), {"errors": exc.errors, "warnings": exc.warnings})
        except ConflictError as exc:
            self._error(409, str(exc))
        except SafeIOError as exc:
            self._error(500, str(exc))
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
    parser = argparse.ArgumentParser(
        description="CNMX Toolkit - inwentarz i bezpieczne kreatory danych"
    )
    parser.add_argument("--game-dir", default=cfg.get("game_dir") or "")
    parser.add_argument("--backup-root", default=cfg.get("backup_root") or "")
    parser.add_argument("--lang", default=cfg.get("lang") or "pol")
    parser.add_argument("--port", type=int, default=int(cfg.get("port") or 8765))
    parser.add_argument("--open", action="store_true", help="otworz przegladarke po starcie")
    parser.add_argument("--no-browser", action="store_true", help="nie otwieraj przegladarki")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    if not args.game_dir:
        print(
            'Brak katalogu gry. Ustaw "game_dir" w config.json albo podaj --game-dir.',
            file=sys.stderr,
        )
        return 2
    game_dir = Path(args.game_dir).expanduser().resolve()
    if not game_dir.is_dir():
        print(f"Katalog gry nie istnieje: {game_dir}", file=sys.stderr)
        return 2
    backup_root = (
        Path(args.backup_root).expanduser().resolve()
        if args.backup_root
        else default_backup_root(game_dir)
    )

    Handler.state = AppState(game_dir, args.lang, backup_root=backup_root)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    url = f"http://127.0.0.1:{args.port}/"
    print(f"CNMX Toolkit {VERSION}")
    print(f"  gra:     {game_dir}")
    print(f"  backupy: {backup_root}")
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
