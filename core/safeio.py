"""Bezpieczny zapis danych: podglad diff, backupy transakcyjne, zapis atomowy.

Przeplyw pracy:
1. zbuduj obiekty `Change` (stare bajty z pliku, nowe bajty po edycji),
2. `apply_changes(..., dry_run=True)` pokazuje diff bez dotykania dysku,
3. `apply_changes(..., backup_root=...)` robi kopie oryginalow w
   `<backup_root>/<stamp>/files/...` + `manifest.json`, zapisuje kazdy plik
   przez tymczasowy plik w tym samym katalogu i `os.replace` (atomowo), a przy
   bledzie w trakcie podmiany przywraca juz podmienione pliki z oryginalow.

Przed zapisem sprawdzane jest, czy plik na dysku nadal ma bajty `old_bytes`
(ochrona przed rownolegla edycja / zmiana w edytorze map).
"""

from __future__ import annotations

import difflib
import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from .inifile import IniFile


class SafeIOError(RuntimeError):
    """Bazowy blad bezpiecznego zapisu."""


class ConflictError(SafeIOError):
    """Plik na dysku zmienil sie od czasu wczytania (old_bytes nie pasuje)."""


class WriteError(SafeIOError):
    """Blad zapisu / rollbacku transakcji."""


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def make_diff(
    old_bytes: bytes,
    new_bytes: bytes,
    label: str = "plik",
    *,
    encoding: str = "cp1250",
) -> str:
    """Czytelny diff unified dla tekstu; dla binariow zwraca podsumowanie."""
    if old_bytes == new_bytes:
        return ""
    if b"\x00" in old_bytes or b"\x00" in new_bytes:
        return (
            f"--- a/{label} (binarny, {len(old_bytes)} B, SHA256 {sha256_hex(old_bytes)[:16]}...)\n"
            f"+++ b/{label} (binarny, {len(new_bytes)} B, SHA256 {sha256_hex(new_bytes)[:16]}...)"
        )
    old_text = old_bytes.decode(encoding, errors="replace")
    new_text = new_bytes.decode(encoding, errors="replace")
    return make_text_diff(old_text, new_text, label)


def make_text_diff(old_text: str, new_text: str, label: str = "plik") -> str:
    if old_text == new_text:
        return ""
    diff = list(
        difflib.unified_diff(
            old_text.splitlines(),
            new_text.splitlines(),
            fromfile=f"a/{label}",
            tofile=f"b/{label}",
            lineterm="",
        )
    )
    if not diff:
        # Roznica tylko w koncowych znakach nowej linii / bialych znakach.
        diff = [
            f"--- a/{label}",
            f"+++ b/{label}",
            f"@@ zmiana bialych znakow / konca linii ({len(old_text)} -> {len(new_text)} znakow) @@",
        ]
    return "\n".join(diff) + "\n"


@dataclass
class Change:
    """Plan zmiany jednego pliku: `old_bytes` -> `new_bytes` (lub nowy plik)."""

    path: Path
    old_bytes: bytes
    new_bytes: bytes
    diff_old_text: str | None = None
    diff_new_text: str | None = None
    is_new: bool = False

    def __post_init__(self) -> None:
        self.path = Path(self.path)

    @classmethod
    def new_file(
        cls,
        path: str | Path,
        new_bytes: bytes,
        *,
        diff_new_text: str | None = None,
    ) -> "Change":
        return cls(
            Path(path),
            b"",
            bytes(new_bytes),
            diff_old_text="" if diff_new_text is not None else None,
            diff_new_text=diff_new_text,
            is_new=True,
        )

    @classmethod
    def from_new_bytes(cls, path: str | Path, new_bytes: bytes) -> "Change":
        p = Path(path)
        return cls(p, p.read_bytes(), bytes(new_bytes))

    @classmethod
    def from_ini(cls, ini: IniFile, path: str | Path | None = None) -> "Change":
        if path is None:
            if not ini.source:
                raise ValueError("IniFile nie ma sciezki zrodla - podaj path")
            path = ini.source
        return cls(Path(path), ini.original_bytes, ini.to_bytes())

    @property
    def noop(self) -> bool:
        return (not self.is_new) and self.old_bytes == self.new_bytes

    def diff(self, label: str | None = None, *, encoding: str = "cp1250") -> str:
        if self.diff_old_text is not None or self.diff_new_text is not None:
            return make_text_diff(
                self.diff_old_text or "",
                self.diff_new_text or "",
                label or self.path.name,
            )
        if self.is_new and (b"\x00" in self.new_bytes or not self.new_bytes):
            return (
                f"--- /dev/null\n"
                f"+++ b/{label or self.path.name} (nowy binarny, {len(self.new_bytes)} B, "
                f"SHA256 {sha256_hex(self.new_bytes)[:16]}...)"
            )
        return make_diff(
            self.old_bytes,
            self.new_bytes,
            label or self.path.name,
            encoding=encoding,
        )

    def metadata(self, rel_path: str) -> dict:
        meta = {
            "path": str(self.path),
            "rel_path": rel_path,
            "old_size": 0 if self.is_new else len(self.old_bytes),
            "new_size": len(self.new_bytes),
            "old_sha256": None if self.is_new else sha256_hex(self.old_bytes),
            "new_sha256": sha256_hex(self.new_bytes),
        }
        if self.is_new:
            meta["is_new"] = True
        return meta


def _replace_file(src: Path, dst: Path) -> None:
    """Wlasciwa atomowa podmiana (wydzielona, by test mogl zasymulowac blad)."""
    os.replace(src, dst)


def _stage_file(target_dir: Path, data: bytes, name_hint: str) -> Path:
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{name_hint}.",
        suffix=".tmp",
        dir=str(target_dir),
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise
    return tmp_path


def _atomic_write_no_backup(path: Path, data: bytes) -> None:
    if not path.parent.is_dir():
        raise FileNotFoundError(f"brak katalogu docelowego: {path.parent}")
    tmp = _stage_file(path.parent, data, path.name)
    try:
        _replace_file(tmp, path)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def write_atomic(path: str | Path, data: bytes) -> None:
    """Atomowy zapis pojedynczego pliku (bez backupu; do uzytku wewnetrznego)."""
    _atomic_write_no_backup(Path(path), bytes(data))


def _rel_path(path: Path, base_dir: Path | None) -> str:
    if base_dir is not None:
        try:
            return path.resolve().relative_to(base_dir.resolve()).as_posix()
        except ValueError:
            pass
    return path.name


def _reserve_backup_dir(root: Path, stamp: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    candidate = root / stamp
    suffix = 1
    while True:
        try:
            candidate.mkdir(parents=False, exist_ok=False)
            return candidate
        except FileExistsError:
            candidate = root / f"{stamp}_{suffix}"
            suffix += 1


def apply_changes(
    changes: list[Change] | tuple[Change, ...],
    *,
    backup_root: str | Path | None = None,
    base_dir: str | Path | None = None,
    stamp: str | None = None,
    dry_run: bool = False,
    encoding: str = "cp1250",
) -> dict:
    """Waliduje i (opcjonalnie) zapisuje liste zmian jako transakcje.

    `dry_run=True` nie tworzy backupu ani nie zmienia plikow - zwraca raport
    z diffami. Zapis wymaga `backup_root`.
    """
    base = Path(base_dir) if base_dir is not None else None
    stamp = stamp or datetime.now().strftime("%Y%m%d_%H%M%S")

    normalized: list[tuple[Change, Path, str, str]] = []
    seen_paths: set[Path] = set()
    seen_rels: set[str] = set()
    changed: list[tuple[Change, Path, str]] = []
    unchanged = 0
    for index, change in enumerate(changes):
        if not isinstance(change, Change):
            raise TypeError(f"oczekiwano Change, dostano {type(change)!r}")
        path = Path(change.path).resolve()
        if path in seen_paths:
            raise SafeIOError(f"ten sam plik wystepuje dwa razy w transakcji: {path}")
        seen_paths.add(path)
        if change.is_new:
            if path.exists():
                raise ConflictError(f"nowy plik juz istnieje na dysku: {path}")
        else:
            if not path.is_file():
                raise FileNotFoundError(f"brak pliku do edycji: {path}")
            current = path.read_bytes()
            if current != change.old_bytes:
                raise ConflictError(
                    f"plik zmienil sie od czasu wczytania: {path} "
                    f"(na dysku {len(current)} B / {sha256_hex(current)[:12]}, "
                    f"oczekiwano {len(change.old_bytes)} B / {sha256_hex(change.old_bytes)[:12]})"
                )
        rel = _rel_path(path, base)
        if rel in seen_rels:
            # dwa pliki o tej samej nazwie bazowej przy braku base_dir
            rel = f"{index}_{rel}"
        seen_rels.add(rel)
        normalized.append((change, path, rel, str(path)))
        if change.noop:
            unchanged += 1
        else:
            changed.append((change, path, rel))

    report_changes = []
    for change, path, rel, _ in normalized:
        meta = change.metadata(rel)
        meta["diff"] = change.diff(label=rel, encoding=encoding)
        report_changes.append(meta)

    if not changed:
        return {
            "status": "unchanged",
            "stamp": stamp,
            "backup_dir": None,
            "base_dir": str(base) if base is not None else None,
            "changes": report_changes,
            "unchanged": unchanged,
        }

    if dry_run:
        return {
            "status": "dry-run",
            "stamp": stamp,
            "backup_dir": None,
            "base_dir": str(base) if base is not None else None,
            "changes": report_changes,
            "unchanged": unchanged,
        }

    if backup_root is None:
        raise SafeIOError("zapis wymaga backup_root (kopie zapasowe przed podmiana)")
    backup_path = _reserve_backup_dir(Path(backup_root), stamp)

    # 1. kopie zapasowe + manifest (przed jakakolwiek zmiana plikow danych)
    backup_entries = []
    try:
        for change, path, rel in changed:
            if not change.is_new:
                dest = backup_path / "files" / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(change.old_bytes)
            meta = change.metadata(rel)
            backup_entries.append(meta)
        manifest = {
            "stamp": stamp,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "base_dir": str(base) if base is not None else None,
            "files": backup_entries,
        }
        (backup_path / "manifest.json").write_bytes(
            (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        )
    except Exception as exc:
        raise WriteError(
            f"nie udalo sie zapisac backupu w {backup_path}: {exc}"
        ) from exc

    # 2. przygotowanie plikow tymczasowych (jeszcze bez podmiany)
    staged: list[tuple[Change, Path, Path]] = []
    try:
        for change, path, rel in changed:
            if change.is_new:
                path.parent.mkdir(parents=True, exist_ok=True)
            tmp = _stage_file(path.parent, change.new_bytes, path.name)
            staged.append((change, path, tmp))
    except Exception as exc:
        for _, _, tmp in staged:
            try:
                tmp.unlink()
            except OSError:
                pass
        raise WriteError(f"nie udalo sie przygotowac plikow tymczasowych: {exc}") from exc

    # 3. atomowe podmiany z rollbackiem w razie bledu
    replaced: list[tuple[Path, bytes, bool]] = []
    try:
        for change, path, tmp in staged:
            _replace_file(tmp, path)
            replaced.append((path, change.old_bytes, change.is_new))
    except Exception as exc:
        for _, _, tmp in staged:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        rollback_errors: list[str] = []
        for path, old_bytes, was_new in reversed(replaced):
            try:
                if was_new:
                    if path.exists():
                        path.unlink()
                else:
                    _atomic_write_no_backup(path, old_bytes)
            except Exception as rb_exc:  # pragma: no cover - awaryjne
                rollback_errors.append(f"{path}: {rb_exc}")
        if rollback_errors:
            raise WriteError(
                f"blad zapisu transakcji ({exc}); rollback nieudany dla: "
                f"{'; '.join(rollback_errors)}; kopie w {backup_path}"
            ) from exc
        raise WriteError(
            f"blad zapisu transakcji ({exc}); przywrocono pliki z rollbacku; "
            f"kopie w {backup_path}"
        ) from exc

    return {
        "status": "written",
        "stamp": stamp,
        "backup_dir": str(backup_path),
        "base_dir": str(base) if base is not None else None,
        "changes": report_changes,
        "unchanged": unchanged,
    }
