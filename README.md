# CNMX Toolkit

Lokalne narzędzie moderskie do danych **CNMX** (*Ósmy Cud Świata* / CnMod 1.2).

**Status: M0 — inwentarz read-only.** Aplikacja czyta tabele gry i pokazuje je
w przeglądarce; **nic nie zapisuje** i nie modyfikuje plików gry.

## Uruchomienie

```bat
run.bat
```

albo:

```bat
python server\app.py --open
```

Domyślnie serwer nasłuchuje na `127.0.0.1:8765` i otwiera przeglądarkę.
Wymagania: Python 3.11+ (testowane na 3.15), tylko biblioteka standardowa.

## Konfiguracja

`config.json`:

```json
{
  "game_dir": "G:\\Games\\CnMod 1.2",
  "lang": "pol",
  "port": 8765
}
```

Ścieżkę do gry można też podać argumentem `--game-dir`.

## Co pokazuje M0

* **Dobra** (`Data/logic/goodtypes.ini`): użyte / wolne ID do 126 (limit CNMX),
  duplikaty `type`, braki nazw, braki grafiki (`goodgraphics.cif`).
* **Budynki** (`CN.PLMOD/types/houses.ini`): ID, nazwy, liczba wpisów
  `logicstock` / `logicproduction` / `logicworker`, odwołania do nieistniejących dóbr i zawodów.
* **Zawody, pojazdy, plemiona, bronie, zbroje, krajobrazy** — inwentarz ID i nazw.
* Panel szczegółów rekordu (wszystkie pola z pliku).

## Czego M0 nie robi

* nie zapisuje niczego (edycja i zapis to M1),
* nie uruchamia gry i nie modyfikuje DLL/EXE,
* nie naprawia danych — tylko je pokazuje.

## Struktura

```
core/    parsowanie INI/CIF, tabele, nazwy, limity, inwentarz
server/  lokalny serwer HTTP + API JSON
web/     interfejs (HTML/CSS/JS, bez zależności zewnętrznych)
tests/   testy na prawdziwych danych z instalacji gry
```

Logika parsowania pochodzi z zamrożonego prototypu `modkit.py`
(`G:\Games\CnMod 1.2\.ai\scripts\modkit.py`) — patrz
`.ai/docs/PLAN-narzedzia-gui.md` w repo gry.

## Bezpieczeństwo

* Serwer wiąże wyłącznie `127.0.0.1`.
* Otwierane są tylko pliki w `game_dir` i katalogu `web/`.
* Odczyt nie zmienia plików; dekodowane `.cif` lądują w `.cache/` obok narzędzia.
