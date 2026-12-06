#!/usr/bin/env python3
"""Rebuild data/codes.csv.gz so it only contains redistributable text.

Inputs
------
The previous gzipped CSV (source ids on each field) and, optionally, the
official OBD Codes List CSV (code, description, category, severity). Generic
codes missing from the previous file are filled from that official file.
Nothing in this script writes new causes, fixes, or other prose.

Usage
-----
    python scripts/rebuild_licensed_codes.py
    python scripts/rebuild_licensed_codes.py --ocl-csv /path/to/obd2-codes.csv
    python scripts/rebuild_licensed_codes.py --download-ocl

The official file is the one linked from
https://obdcodeslist.com/code-data.html (currently /data/obd2-codes.csv).
Link the page, not the file, when attributing it.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from obd_codes.db import COLUMNS  # noqa: E402
from obd_codes.licensing import (  # noqa: E402
    CANONICAL_URLS,
    clean_record,
    language_class,
)

OCL_PAGE = "https://obdcodeslist.com/code-data.html"
OCL_CSV_URL = "https://obdcodeslist.com/data/obd2-codes.csv"
LETTER_SYSTEM = {"P": "Powertrain", "B": "Body", "C": "Chassis", "U": "Network"}


def _read_gzip_csv(path: Path) -> list[dict[str, str]]:
    with gzip.open(path, "rt", encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def _read_ocl_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = {"code", "description", "category", "severity"} - set(reader.fieldnames or [])
        if missing:
            raise SystemExit(f"Official CSV is missing columns: {', '.join(sorted(missing))}")
        return list(reader)


def _download_ocl(dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(OCL_CSV_URL, dest)


def _official_row(item: dict[str, str]) -> dict[str, str]:
    code = (item.get("code") or "").strip().upper()
    letter = code[:1]
    row = {column: "" for column in COLUMNS}
    row.update(
        {
            "code": code,
            "letter": letter,
            "system": LETTER_SYSTEM.get(letter, ""),
            "subsystem": (item.get("category") or "").strip(),
            "scope": "generic",
            "make": "GENERIC",
            "code_format": "OBD-II",
            "description": (item.get("description") or "").strip(),
            "description_source": "ocl_csv",
            "warning_lamp": (item.get("severity") or "").strip(),
            "warning_lamp_source": "ocl_csv",
            "alt_descriptions": "[]",
            "source_urls": '["' + CANONICAL_URLS["ocl_csv"] + '"]',
        }
    )
    return row


def rebuild(source_rows: list[dict[str, str]], official_rows: list[dict[str, str]] | None) -> tuple[list[dict[str, str]], dict[str, int]]:
    stats = {
        "input_rows": len(source_rows),
        "kept": 0,
        "non_english": 0,
        "unlicensed": 0,
        "flagged": 0,
        "official_added": 0,
    }
    kept: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for row in source_rows:
        status, cleaned = clean_record(row, COLUMNS)
        if cleaned is None:
            stats[status] += 1
            continue
        key = (cleaned["code"], cleaned["make"])
        if key in seen:
            stats["unlicensed"] += 1
            continue
        seen.add(key)
        if language_class(cleaned["description"]) == "flag":
            stats["flagged"] += 1
        kept.append(cleaned)
        stats["kept"] += 1

    for item in official_rows or []:
        code = (item.get("code") or "").strip().upper()
        description = (item.get("description") or "").strip()
        if not code or not description:
            continue
        if language_class(description) == "drop":
            stats["non_english"] += 1
            continue
        key = (code, "GENERIC")
        if key in seen:
            continue
        row = _official_row(item)
        status, cleaned = clean_record(row, COLUMNS)
        if cleaned is None:
            stats[status if status in stats else "unlicensed"] += 1
            continue
        seen.add(key)
        kept.append(cleaned)
        stats["official_added"] += 1
        stats["kept"] += 1

    kept.sort(key=lambda record: (record["code"], record["make"]))
    return kept, stats


def _write_gzip_csv(path: Path, rows: list[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(temporary, "wt", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({column: row.get(column, "") for column in COLUMNS})
    temporary.replace(path)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "data" / "codes.csv.gz")
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "codes.csv.gz")
    parser.add_argument("--ocl-csv", type=Path, default=None)
    parser.add_argument("--download-ocl", action="store_true")
    args = parser.parse_args()

    ocl_path = args.ocl_csv
    if args.download_ocl:
        ocl_path = ROOT / "data" / "obd2-codes.csv"
        print(f"Downloading {OCL_CSV_URL}", flush=True)
        _download_ocl(ocl_path)

    official = _read_ocl_csv(ocl_path) if ocl_path else None
    # Rebuilding in place: read the whole input before writing the output.
    source_rows = _read_gzip_csv(args.input)
    rows, stats = rebuild(source_rows, official)
    _write_gzip_csv(args.output, rows)
    print(
        "Rebuilt {output}: {kept} rows "
        "(dropped {non_english} non-English, {unlicensed} unlicensed or duplicate; "
        "flagged {flagged}; added {official_added} from the OBD Codes List CSV). "
        "Attribution page: {page}".format(output=args.output, page=OCL_PAGE, **stats),
        flush=True,
    )


if __name__ == "__main__":
    main()
