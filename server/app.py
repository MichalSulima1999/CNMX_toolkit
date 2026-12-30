"""Lokalny serwer HTTP dla CNMX Toolkit (inwentarz + bezpieczne kreatory).

Uruchomienie:
    python server\\app.py --open
"""

from __future__ import annotations

import argparse
import base64
import binascii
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
    CustomGoodGraphicSpec,
    MAX_MODDED_GOODS,
    ModdedGoodRegistrySpec,
    ValidationError,
    apply_create_good,
    list_good_palettes,
    list_landscape_types,
    list_modded_goods_registry,
)
from core.graphics import (  # noqa: E402
    GraphicsError,
    MAX_PCX_UPLOAD_BYTES,
    extract_pcx_palette,
    list_house_palette_names,
    list_pcx_files,
    list_pile_templates as list_landscape_pile_templates,
    list_randompalette_patch_colors,
    recolor_pcx_bytes,
    resolve_pcx_path,
)
from core.houses import (  # noqa: E402
    CreateHouseRequest,
    CustomHouseGraphicSpec,
    apply_create_house,
    find_single_level_gfx_house_ids,
)
from core.inventory import VERSION, build_report, build_table_detail  # noqa: E402
from core.names import load_names  # noqa: E402
from core.safeio import ConflictError, SafeIOError  # noqa: E402
from core.tables import TABLES  # noqa: E402
from core.templates import (  # noqa: E402
    house_template_spec,
    list_pile_templates as list_png_pile_templates,
    render_frame_png,
    render_house_template_png,
)

CONFIG_PATH = REPO_ROOT / "config.json"

LOGIC_MAIN_TYPES = [
    {"id": 1, "label": "Kwatera / Magazyn"},
    {"id": 2, "label": "Dom mieszkalny"},
    {"id": 3, "label": "Budynek produkcyjny"},
    {"id": 4, "label": "Szkoła / Koszary"},
    {"id": 5, "label": "Wieża / Obrona"},
    {"id": 6, "label": "Pojazdy / Transport"},
    {"id": 7, "label": "Cud świata"},
]

GOOD_CATEGORIES = [
    {"id": 1, "label": "Zakładka 1"},
    {"id": 2, "label": "Zakładka 2"},
    {"id": 3, "label": "Zakładka 3"},
    {"id": 4, "label": "Zakładka 4"},
    {"id": 5, "label": "Zakładka 5"},
    {"id": 6, "label": "Zakładka 6"},
]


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


def _opt_float(payload: dict, key: str, default: float) -> float:
    raw = payload.get(key)
    if raw is None or raw == "":
        return default
    try:
        return float(raw)
    except (TypeError, ValueError) as exc:
        raise ValidationError([f"pole '{key}' musi byc liczba: {raw!r}"]) from exc


def _req_int(payload: dict, key: str) -> int:
    value = _opt_int(payload, key, default=None)
    if value is None:
        raise ValidationError([f"brak wymaganego pola liczbowego '{key}'"])
    return value


def _decode_base64(raw: str | None, *, max_bytes: int = MAX_PCX_UPLOAD_BYTES, label: str = "PCX") -> bytes | None:
    if not raw:
        return None
    text = str(raw).strip()
    if "," in text and text.lower().startswith("data:"):
        text = text.split(",", 1)[1]
    if len(text) > (max_bytes * 2):
        raise ValidationError([f"plik {label} przekracza limit {max_bytes} B"])
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError([f"niepoprawne dane base64 pliku {label}: {exc}"]) from exc


def _decode_pcx_base64(raw: str | None) -> bytes | None:
    return _decode_base64(raw, max_bytes=MAX_PCX_UPLOAD_BYTES, label="PCX")


def _decode_png_base64_list(raw) -> list[bytes] | None:
    if raw is None:
        return None
    if isinstance(raw, str):
        items = [raw] if raw.strip() else []
    elif isinstance(raw, list):
        items = raw
    else:
        raise ValidationError(["pole 'sprite_pngs_base64' musi byc lista"])
    out: list[bytes] = []
    for i, item in enumerate(items):
        if not isinstance(item, str):
            raise ValidationError([f"sprite_pngs_base64[{i}] musi byc tekstem base64"])
        blob = _decode_base64(item, max_bytes=1024 * 1024, label=f"PNG #{i + 1}")
        if blob:
            out.append(blob)
    return out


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

    cg_raw = payload.get("custom_graphic")
    custom_graphic: CustomGoodGraphicSpec | None = None
    if isinstance(cg_raw, dict) and cg_raw.get("mode") in ("recolor", "upload", "sprite"):
        mode = str(cg_raw["mode"])
        custom_graphic = CustomGoodGraphicSpec(
            mode=mode,
            palette_name=str(cg_raw.get("palette_name") or ""),
            human_palette_name=str(cg_raw.get("human_palette_name") or ""),
            carry_color=str(cg_raw.get("carry_color") or "colors grey"),
            source_pcx=str(cg_raw.get("source_pcx") or "goods_stone.pcx"),
            hex_color=str(cg_raw.get("hex_color") or "#6b7280"),
            strength=_opt_float(cg_raw, "strength", 0.85),
            brightness=_opt_float(cg_raw, "brightness", 1.0),
            pcx_bytes=_decode_pcx_base64(cg_raw.get("pcx_base64")) if mode == "upload" else None,
            sprite_pngs=(
                _decode_png_base64_list(cg_raw.get("sprite_pngs_base64"))
                if mode == "sprite"
                else None
            ),
            create_landscape=bool(cg_raw.get("create_landscape", False)),
            pile_template=str(cg_raw.get("pile_template") or "stone pile 01"),
            pile_editname=str(cg_raw.get("pile_editname") or ""),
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
        custom_graphic=custom_graphic,
        allow_duplicate_source=bool(payload.get("allow_duplicate_source", False)),
    )


def parse_house_request(payload: dict) -> CreateHouseRequest:
    if not isinstance(payload, dict):
        raise ValidationError(["oczekiwano obiektu JSON"])
    workers_raw = _parse_tuples(payload.get("workers"), "workers", 2)
    stocks_raw = _parse_tuples(payload.get("stocks"), "stocks", 3)

    cg_raw = payload.get("custom_graphic")
    custom_graphic: CustomHouseGraphicSpec | None = None
    if isinstance(cg_raw, dict) and cg_raw.get("mode") in ("existing", "recolor", "upload", "sprite"):
        mode = str(cg_raw["mode"])
        pal_names_raw = cg_raw.get("palette_names")
        if isinstance(pal_names_raw, str):
            pal_names = [pal_names_raw.strip()] if pal_names_raw.strip() else []
        elif isinstance(pal_names_raw, list):
            pal_names = [str(p).strip() for p in pal_names_raw if str(p).strip()]
        else:
            pal_names = None
        custom_graphic = CustomHouseGraphicSpec(
            mode=mode,
            palette_names=pal_names,
            palette_name=str(cg_raw.get("palette_name") or ""),
            source_pcx=str(cg_raw.get("source_pcx") or "haus01.pcx"),
            hex_color=str(cg_raw.get("hex_color") or "#8b5e3c"),
            strength=_opt_float(cg_raw, "strength", 0.75),
            brightness=_opt_float(cg_raw, "brightness", 1.0),
            pcx_bytes=_decode_pcx_base64(cg_raw.get("pcx_base64")) if mode == "upload" else None,
            sprite_pngs=(
                _decode_png_base64_list(cg_raw.get("sprite_pngs_base64"))
                if mode == "sprite"
                else None
            ),
        )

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
        custom_graphic=custom_graphic,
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
            good_name_strings = load_names(self.game_dir, "goods", self.lang, CACHE_DIR)
            house_name_strings = load_names(self.game_dir, "houses", self.lang, CACHE_DIR)
            single_gfx = find_single_level_gfx_house_ids(self.game_dir)
            lt_map = list_landscape_types(self.game_dir)
            reg_rows = list_modded_goods_registry(self.game_dir)
            free_goods = report["tables"]["goods"].get("free_ids", [])
            free_houses = report["tables"]["houses"].get("free_ids", [])
            house_templates = []
            for row in houses_detail["rows"]:
                hid = row["id"]
                if hid is None or hid not in single_gfx:
                    continue
                try:
                    spec = house_template_spec(self.game_dir, hid)
                except (FileNotFoundError, ValueError):
                    continue
                house_templates.append(
                    {
                        "house_id": hid,
                        "name": row["name"] or spec["edit_name"],
                        "file": spec["file"],
                        "frame": spec["frame"],
                        "palette": spec["palette"],
                        "url": spec["url"],
                        "filename": f"szablon_budynek_{hid}.png",
                    }
                )
            return {
                "backup_root": str(self.backup_root),
                "templates": {
                    "piles": list_png_pile_templates(self.game_dir),
                    "houses": house_templates,
                },
                "goods": [
                    {
                        "id": row["id"],
                        "name": row["name"] or "",
                        "duplicate": str(row["id"]) in dup_goods,
                    }
                    for row in goods_detail["rows"]
                    if row["id"] is not None
                ],
                "free_good_ids": free_goods,
                "free_good_entries": [
                    {"id": gid, "existing_name": good_name_strings.get(gid) or ""}
                    for gid in free_goods
                ],
                "houses": [
                    {
                        "id": row["id"],
                        "name": row["name"] or "",
                        "single_level_gfx": row["id"] in single_gfx,
                    }
                    for row in houses_detail["rows"]
                    if row["id"] is not None
                ],
                "free_house_ids": free_houses,
                "free_house_entries": [
                    {"id": hid, "existing_name": house_name_strings.get(hid) or ""}
                    for hid in free_houses
                ],
                "jobs": [
                    {"id": row["id"], "name": row["name"] or ""}
                    for row in jobs_detail["rows"]
                    if row["id"] is not None
                ],
                "palettes": list_good_palettes(self.game_dir),
                "good_pcx_files": list_pcx_files(self.game_dir, "goods"),
                "house_pcx_files": list_pcx_files(self.game_dir, "houses"),
                "house_palettes": list_house_palette_names(self.game_dir),
                "carry_colors": list_randompalette_patch_colors(self.game_dir),
                "pile_templates": list_landscape_pile_templates(self.game_dir),
                "logicmaintypes": LOGIC_MAIN_TYPES,
                "categories": GOOD_CATEGORIES,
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

    def palette_preview(
        self,
        kind: str,
        filename: str,
        *,
        color: str | None = None,
        strength: float = 0.85,
        brightness: float = 1.0,
    ) -> dict:
        if kind not in ("goods", "houses"):
            raise GraphicsError(f"niepoprawny rodzaj palety: {kind!r}")
        path = resolve_pcx_path(self.game_dir, kind, filename)
        raw = path.read_bytes()
        original = [list(rgb) for rgb in extract_pcx_palette(raw)]
        payload: dict = {"kind": kind, "file": filename, "original": original}
        if color:
            recolored_raw = recolor_pcx_bytes(
                raw, color, strength=strength, brightness=brightness
            )
            payload["recolored"] = [list(rgb) for rgb in extract_pcx_palette(recolored_raw)]
        return payload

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
            elif path == "/api/palette":
                query = parse_qs(parts.query)
                kind = (query.get("kind") or ["goods"])[0]
                filename = (query.get("file") or [""])[0]
                color = (query.get("color") or [None])[0]
                strength = float((query.get("strength") or ["0.85"])[0])
                brightness = float((query.get("brightness") or ["1.0"])[0])
                self._json(
                    200,
                    self.state.palette_preview(
                        kind, filename, color=color, strength=strength, brightness=brightness
                    ),
                )
            elif path == "/api/template/frame.png":
                query = parse_qs(parts.query)
                filename = (query.get("file") or [""])[0]
                index_raw = (query.get("index") or ["0"])[0]
                palette = (query.get("palette") or [None])[0]
                try:
                    index = int(index_raw)
                except ValueError as exc:
                    raise ValidationError([f"niepoprawny indeks klatki: {index_raw!r}"]) from exc
                png = render_frame_png(self.state.game_dir, filename, index, palette or None)
                self._send(200, png, "image/png")
            elif path == "/api/template/house.png":
                query = parse_qs(parts.query)
                id_raw = (query.get("id") or [""])[0]
                try:
                    house_id = int(id_raw)
                except ValueError as exc:
                    raise ValidationError([f"niepoprawny id budynku: {id_raw!r}"]) from exc
                png = render_house_template_png(self.state.game_dir, house_id)
                self._send(200, png, "image/png")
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
        except GraphicsError as exc:
            self._error(400, str(exc))
        except ValueError as exc:
            self._error(400, str(exc))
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
