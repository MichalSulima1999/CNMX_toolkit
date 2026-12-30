"""Inwentarz: uzyte/wolne ID, duplikaty, nazwy, grafiki, odwolania krzyzowe."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path

from .limits import describe_limits
from .names import load_good_graphics, load_names
from .tables import TABLES, int0, load_table_records

VERSION = "0.2.0-m1"


def _id_of(record: dict, id_key: str) -> int | None:
    return int0(record.get(id_key, [[]])[0])


def _field_name(record: dict, id_key: str) -> tuple[int | None, str | None]:
    """Nazwa z pola `name` w rekordzie (fallback, gdy brak `stringn`)."""
    item_id = _id_of(record, id_key)
    tokens = record.get("name", [[]])[0]
    name = " ".join(tokens).strip() if tokens else None
    return item_id, (name or None)


def _names_for_table(
    game_dir: Path,
    cfg: dict,
    lang: str,
    cache_dir: Path,
    records: list[dict],
) -> dict[int, str]:
    names: dict[int, str] = {}
    for name_table in cfg["names"]:
        names.update(load_names(game_dir, name_table, lang, cache_dir))
    if cfg["names"]:
        for record in records:
            item_id, field_name = _field_name(record, cfg["id_key"])
            if item_id is not None and item_id not in names and field_name:
                names[item_id] = field_name
    return names


def _summarize(
    records: list[dict],
    cfg: dict,
    limit: dict,
    names: dict[int, str],
    graphics: dict[int, str] | None,
) -> dict:
    ids: list[int] = []
    invalid_records: list[int] = []
    for index, record in enumerate(records):
        item_id = _id_of(record, cfg["id_key"])
        if item_id is None:
            invalid_records.append(index)
        else:
            ids.append(item_id)

    counts = Counter(ids)
    duplicates = {str(k): v for k, v in sorted(counts.items()) if v > 1}
    used = set(ids)
    max_id = limit["max_id"]
    out_of_range = sorted(i for i in used if i < 1 or i > max_id)
    free_ids = [i for i in range(1, max_id + 1) if i not in used]

    summary = {
        "label": cfg["label"],
        "id_key": cfg["id_key"],
        "records": len(records),
        "unique_ids": len(used),
        "max_used_id": max(used) if used else None,
        "declared_limit": limit["declared"],
        "effective_limit": limit["effective"],
        "max_id": max_id,
        "duplicates": duplicates,
        "invalid_records": invalid_records,
        "out_of_range": out_of_range,
        "free_ids": free_ids,
    }

    if cfg["names"]:
        missing_names = sorted(i for i in used if i not in names)
        orphan_names = sorted(i for i in set(names) - used if i > 0)
        summary["names"] = {
            "have": len(used) - len(missing_names),
            "missing": missing_names,
            "orphans": orphan_names,
        }

    if graphics is not None:
        missing_gfx = sorted(i for i in used if i not in graphics)
        summary["graphics"] = {
            "have": len(used) - len(missing_gfx),
            "missing": missing_gfx,
        }

    return summary


def _crossrefs(houses: list[dict], goods_ids: set[int], job_ids: set[int]) -> dict:
    stock_goods: set[int] = set()
    prod_goods: set[int] = set()
    worker_jobs: set[int] = set()
    for record in houses:
        for toks in record.get("logicstock", []):
            good = int0(toks)
            if good is not None:
                stock_goods.add(good)
        for toks in record.get("logicproduction", []):
            good = int0(toks)
            if good is not None:
                prod_goods.add(good)
        for toks in record.get("logicworker", []):
            job = int0(toks)
            if job is not None:
                worker_jobs.add(job)
    referenced = stock_goods | prod_goods
    return {
        "house_stock_goods": sorted(stock_goods),
        "house_production_goods": sorted(prod_goods),
        "unknown_goods": sorted(referenced - goods_ids),
        "unused_goods": sorted(goods_ids - referenced),
        "unknown_jobs": sorted(worker_jobs - job_ids),
    }


def build_report(game_dir: Path, lang: str, cache_dir: Path) -> dict:
    limits = describe_limits(game_dir)
    tables: dict[str, dict] = {}
    records_by_table: dict[str, list[dict]] = {}
    sources: dict[str, str] = {}

    for name, cfg in TABLES.items():
        try:
            records, _lines, source = load_table_records(game_dir, name, cache_dir)
        except FileNotFoundError as exc:
            tables[name] = {"label": cfg["label"], "status": "missing", "error": str(exc)}
            continue
        except Exception as exc:  # pragma: no cover - diagnostyka
            tables[name] = {"label": cfg["label"], "status": "error", "error": str(exc)}
            continue

        names: dict[int, str] = _names_for_table(game_dir, cfg, lang, cache_dir, records)

        records_by_table[name] = records
        sources[name] = source
        tables[name] = _summarize(
            records,
            cfg,
            limits[cfg["maxdef"]],
            names,
            graphics=load_good_graphics(game_dir, cache_dir) if name == "goods" else None,
        )
        tables[name]["status"] = "ok"
        tables[name]["source"] = source

    goods_ids: set[int] = set()
    if "goods" in records_by_table:
        cfg = TABLES["goods"]
        goods_ids = {
            item_id
            for record in records_by_table["goods"]
            if (item_id := _id_of(record, cfg["id_key"])) is not None
        }
    job_ids: set[int] = set()
    if "jobs" in records_by_table:
        cfg = TABLES["jobs"]
        job_ids = {
            item_id
            for record in records_by_table["jobs"]
            if (item_id := _id_of(record, cfg["id_key"])) is not None
        }

    crossrefs = (
        _crossrefs(records_by_table["houses"], goods_ids, job_ids)
        if "houses" in records_by_table
        else {}
    )

    warnings: list[str] = []
    goods = tables.get("goods", {})
    if goods.get("duplicates"):
        dup = ", ".join(f"type {k} ×{v}" for k, v in goods["duplicates"].items())
        warnings.append(f"Duplikaty type w goodtypes.ini: {dup}")
    if goods.get("names", {}).get("missing"):
        warnings.append(
            f"Dobra bez nazwy: {len(goods['names']['missing'])} "
            f"(np. {goods['names']['missing'][:8]})"
        )
    if goods.get("graphics", {}).get("missing"):
        miss = goods["graphics"]["missing"]
        warnings.append(f"Dobra bez grafiki w goodgraphics.cif: {len(miss)} (np. {miss[:8]})")
    if crossrefs.get("unknown_goods"):
        warnings.append(
            f"Budynki wskazuja nieistniejace dobra: {crossrefs['unknown_goods']}"
        )
    if crossrefs.get("unknown_jobs"):
        warnings.append(f"Budynki wskazuja nieistniejace zawody: {crossrefs['unknown_jobs']}")
    for name, summary in tables.items():
        if summary.get("out_of_range"):
            warnings.append(
                f"{summary['label']}: ID poza limitem {summary['max_id']} "
                f"(sprawdz, czy CNMX podniosl limit): {summary['out_of_range']}"
            )

    return {
        "tool": "cnmx-toolkit",
        "version": VERSION,
        "scope": "inventory + safe creators (M1/M2)",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "game_dir": str(game_dir),
        "lang": lang,
        "limits": limits,
        "tables": tables,
        "crossrefs": crossrefs,
        "warnings": warnings,
    }


def build_table_detail(game_dir: Path, table: str, lang: str, cache_dir: Path) -> dict:
    cfg = TABLES[table]
    records, lines, source = load_table_records(game_dir, table, cache_dir)
    names = _names_for_table(game_dir, cfg, lang, cache_dir, records)

    rows = []
    for index, record in enumerate(records):
        item_id = _id_of(record, cfg["id_key"])
        rows.append(
            {
                "index": index,
                "line": lines[index] if index < len(lines) else None,
                "id": item_id,
                "name": names.get(item_id) if item_id is not None else None,
                "fields": record,
            }
        )
    return {
        "table": table,
        "label": cfg["label"],
        "id_key": cfg["id_key"],
        "source": source,
        "rows": rows,
    }
