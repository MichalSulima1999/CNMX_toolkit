"""Limity tabel: `logicdefines.inc` + efektywne limity CNMX."""

from __future__ import annotations

import re
from pathlib import Path

LIMITS_FILE = "logicdefines.inc"
_DEFINE_RE = re.compile(r"^\s*#define\s+([A-Za-z0-9_]+)\s+(\d+)", re.M)

# Wartosci z oryginalnego exe (potwierdzone disasemblacja) — fallback.
FALLBACK_LIMITS = {
    "HOUSE_TYPE_MAXIMUM": 55,
    "GOOD_TYPE_MAXIMUM": 66,
    "WEAPON_TYPE_MAXIMUM": 22,
    "VEHICLE_TYPE_MAXIMUM": 7,
    "JOB_TYPE_MAXIMUM": 56,
    "ARMOR_TYPE_MAXIMUM": 5,
    "TRIBE_TYPE_MAXIMUM": 42,
    "LANDSCAPE_TYPE_MAXIMUM": 88,
    "HOUSE_MAIN_TYPE_MAXIMUM": 8,
}

# Efektywne limity po patchach CNMX (EtapC). Tylko to, co jest udokumentowane
# i przetestowane; reszta = wartosci z logicdefines.inc.
CNMX_OVERRIDES = {
    # S1/S3-B/P-B: walidator dobr 0x42 -> 0x7F; indeks dobra 127 zakazany,
    # wiec poprawne indeksy to 0..126.
    "GOOD_TYPE_MAXIMUM": 127,
    # `NEW_HOUSE_MAX 0x7F` w etapc (alloc 127 rekordow, stride 0x624).
    "HOUSE_TYPE_MAXIMUM": 127,
    # Job 56 (Smolarz): tablica jobtypes 57 rekordow (0x1e48 / 0x88).
    "JOB_TYPE_MAXIMUM": 57,
}


def load_defines(game_dir: Path) -> dict[str, int]:
    out: dict[str, int] = {}
    for rel in (LIMITS_FILE, "Data\\GameSourceIncludes\\" + LIMITS_FILE):
        path = game_dir / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in _DEFINE_RE.finditer(text):
            out[match.group(1)] = int(match.group(2))
        break
    return out


def describe_limits(game_dir: Path) -> dict[str, dict]:
    defines = load_defines(game_dir)
    out: dict[str, dict] = {}
    for name, fallback in FALLBACK_LIMITS.items():
        base = defines.get(name, fallback)
        effective = CNMX_OVERRIDES.get(name, base)
        out[name] = {
            "declared": base,
            "effective": effective,
            # loader przyjmuje id < maximum; 0 = "brak".
            "max_id": effective - 1,
            "source": "logicdefines.inc" if name in defines else "fallback (exe)",
            "cnmx": name in CNMX_OVERRIDES,
        }
    return out
