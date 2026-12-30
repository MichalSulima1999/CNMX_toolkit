# CNMX Toolkit

Lokalne narzędzie moderskie do danych **CNMX** (*Ósmy Cud Świata* / CnMod 1.2).

**Status: M0 (inwentarz) + Faza 1 (bezpieczne I/O) + M1/M2 (kreatory dobra i budynku).**
Narzędzie udostępnia podgląd tabel gry oraz bezpieczne formularze dodawania nowego
dobra i klonowania budynku — zawsze przez obowiązkowy podgląd `diff` (`dry-run`),
walidacje znanych pułapek silnika, kopię zapasową z `manifest.json` (SHA-256)
i atomowy zapis z rollbackiem.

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
  "port": 8765,
  "backup_root": ""
}
```

* Ścieżkę do gry można też podać argumentem `--game-dir`.
* Katalog kopii zapasowych (`--backup-root` lub `backup_root` w `config.json`)
  domyślnie wskazuje na `<katalog_nadrzędny_gry>\CnMod-backups\cnmx-toolkit`.

## Funkcje

### Inwentarz (M0)

* **Dobra** (`Data/logic/goodtypes.ini`): użyte / wolne ID do 126 (limit CNMX),
  duplikaty `type`, braki nazw, braki grafiki (`goodgraphics.cif`).
* **Budynki** (`CN.PLMOD/types/houses.ini`): ID, nazwy, liczba wpisów
  `logicstock` / `logicproduction` / `logicworker`, odwołania do nieistniejących dóbr i zawodów.
* **Zawody, pojazdy, plemiona, bronie, zbroje, krajobrazy** — inwentarz ID i nazw.
* Panel szczegółów rekordu (wszystkie pola z pliku).

### Kreator dobra (`core/goods.py`)

* Klonuje rekord `[goodtype]` z wybranego jednoznacznego wzorca (odrzuca duplikaty
  `type` 27/49/59/60).
* Dopisuje lub (z flagą `replace_name`) nadpisuje parę `stringn <id>` / `string`
  w `Data/text/<lang>/strings/gameobjects/goods.ini` i przelicza nagłówek CIF.
* Opcjonalnie dopisuje `[goodgraphics]` w `Data/engine2d/inis/goods/goodgraphics.cif`
  (re-use istniejącej palety `good_*` z `randompalette.cif`, weryfikacja round-trip).
* Opcjonalnie dopisuje `[modded_good]` w `CN.PLMOD/types/cnmx_goods.ini` (limit 32),
  kategorię `1..6` w `CN.PLMOD/types/goodcategories.ini` (kategoria `0` zabroniona)
  oraz mapowanie `<landscapetype> = <id>` w `CN.PLMOD/types/landscape_good_map.ini`.
* Walidacje: ID `1..126` (`127` jest wyłącznie granicą), zakaz `landscapetype=1`
  dla dóbr `> 66` (błąd planisty S2-1), spójność `carry_type`/`carry_source`,
  istnienie składników `productionInputGoods`, ścisłe CP1250 bez cudzysłowów i `U+FFFD`.

### Kreator budynku (`core/houses.py`)

* Klonuje `[logichousetype]` w `CN.PLMOD/types/houses.ini` (unikalne `logictype` i
  `debugname`, opcjonalne nadpisania `logicmaintype`, `logicworker`, `logicproduction`,
  `logicstock` z walidacją zawodów i dóbr).
* Dopisuje/nadpisuje nazwę PL w `CN.PLMOD/stringstext/gameobjects/houses.ini`.
* Klonuje 1-poziomowy blok `[GfxHouse]` w `CN.PLMOD/budynki12/houses/houses.ini`
  (unikalne `EditName`, `LogicType 0 <house_id>`).
* Przypomina o ręcznym wpisie `allowhouse`/`needforhouse` w `tribetypes.ini`
  oraz (jeśli istnieje) `EdytorByRemik\ejkfhsnkjehbhouses.ini`.

### API HTTP (`server/app.py`)

* `GET /api/health`, `/api/report`, `/api/tables`, `/api/table?name=...`
* `GET /api/options` — wzorce, wolne ID, palety `good_*`, typy krajobrazu, stan `cnmx_goods.ini`
* `POST /api/goods/preview` / `POST /api/goods/apply`
* `POST /api/houses/preview` / `POST /api/houses/apply`

### Rdzeń bezpiecznego I/O (Faza 1)

* **`core/inifile.py`** — edytor plików liniowych (`.ini` / tekst CIF) z zachowaniem
  niezmienionych linii **bajt w bajt** (CP1250, CRLF, bez BOM).
* **`core/cif.py`** — dekodowanie/kodowanie `.cif` przez `mapper tools/cif2txt.exe C/T`
  z weryfikacją round-trip.
* **`core/safeio.py`** — `Change`, `apply_changes(...)`: `dry_run` diff,
  ochrona przed równoległą edycją (`ConflictError`), backup transakcyjny
  `<backup_root>/<stamp>/files/...` + `manifest.json` (SHA-256), zapis atomowy
  i rollback przy błędzie.

## Testy

```bat
python -m unittest discover -s tests -v
```

47 testów: inwentarz, serwer (smoke + endpointy kreatorów na kopiach),
`test_inifile.py`, `test_cif.py`, `test_safeio.py`, `test_goods.py`,
`test_houses.py`. **Testy nigdy nie modyfikują prawdziwych danych gry** — wszystkie
edycje wykonywane są na kopiach w katalogu tymczasowym.

## Struktura

```
core/    parsowanie INI/CIF, tabele, nazwy, limity, inwentarz,
         inifile.py, cif.py, safeio.py, goods.py, houses.py
server/  lokalny serwer HTTP + API JSON (inwentarz + preview/apply kreatorów)
web/     interfejs (HTML/CSS/JS, bez zależności zewnętrznych)
tests/   testy read-only na grze + testy I/O/kreatorów/API na kopiach
```

## Bezpieczeństwo

* Serwer wiąże wyłącznie `127.0.0.1`.
* Zapis wymaga jawnego `backup_root` oraz przejścia przez podgląd `diff` w UI.
* Przed zapisem sprawdzane są oryginalne bajty pliku (`ConflictError`).
* Nie uruchamia gry i nie modyfikuje DLL/EXE.
