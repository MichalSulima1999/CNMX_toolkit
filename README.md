# CNMX Toolkit

Lokalne narzędzie moderskie do danych **CNMX** (*Ósmy Cud Świata* / CnMod 1.2).

**Status: M0 — inwentarz read-only + Faza 1 — rdzeń bezpiecznego I/O.** Aplikacja
czyta tabele gry i pokazuje je w przeglądarce; **UI nadal nic nie zapisuje** i nie
modyfikuje plików gry. Gotowy jest rdzeń edycji/zapisu (`core/inifile.py`,
`core/cif.py`, `core/safeio.py`) z testami, na którym budowane będą kreatory dobra
i budynku.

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

## Rdzeń bezpiecznego I/O (Faza 1)

* **`core/inifile.py`** — edytor plików liniowych (`.ini` / tekst CIF) z zachowaniem
  niezmienionych linii **bajt w bajt** (CP1250, CRLF, bez BOM); sekcje `[sekcja]`
  i `%01%sekcja`, wpisy `klucz wartość` / `%02%klucz wartość`, dodawanie/usuwanie
  sekcji, automatyczne przeliczanie licznika w nagłówku
  `<CULTURES_CIF_BEGIN><...><XXXXXXXX>`. Nowe linie z niedozwolonym znakiem
  (np. `U+FFFD`, emoji) są odrzucane.
* **`core/cif.py`** — dekodowanie/kodowanie `.cif` przez `mapper tools/cif2txt.exe C/T`,
  round-trip bajt w bajt, `CifEditor` (edycja tekstu przez `IniFile` + przeliczenie
  nagłówka + weryfikacja round-trip) i `make_change()`.
* **`core/safeio.py`** — `Change` (stare/nowe bajty), `apply_changes(...)`:
  podgląd `diff` (`dry_run=True`), ochrona przed równoległą edycją (`ConflictError`,
  porównanie bajtów na dysku), backup transakcyjny
  `<backup_root>/<stamp>/files/...` + `manifest.json` (SHA-256), atomowy zapis przez
  plik tymczasowy w tym samym katalogu i `os.replace`, rollback przy błędzie podmiany.
* Testy: `python -m unittest discover -s tests -v` (38 testów: inwentarz, serwer,
  `test_inifile.py`, `test_cif.py`, `test_safeio.py`). Testy nigdy nie modyfikują
  prawdziwych danych gry — edycje idą na kopiach w katalogu tymczasowym.

## Struktura

```
core/    parsowanie INI/CIF, tabele, nazwy, limity, inwentarz,
         inifile.py (edycja linii), cif.py (cif2txt), safeio.py (diff/backup/zapis)
server/  lokalny serwer HTTP + API JSON
web/     interfejs (HTML/CSS/JS, bez zależności zewnętrznych)
tests/   testy na prawdziwych danych z instalacji gry + testy I/O na kopiach
```

Logika parsowania pochodzi z zamrożonego prototypu `modkit.py`
(`G:\Games\CnMod 1.2\.ai\scripts\modkit.py`) — patrz
`.ai/docs/PLAN-narzedzia-gui.md` w repo gry.

## Bezpieczeństwo

* Serwer wiąże wyłącznie `127.0.0.1`.
* Otwierane są tylko pliki w `game_dir` i katalogu `web/`.
* Odczyt nie zmienia plików; dekodowane `.cif` lądują w `.cache/` obok narzędzia.
