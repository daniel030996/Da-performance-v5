"""Named sources for the fault-code dataset.

Only sources with a licence that allows this app to redistribute the text are
listed. Field text from anywhere else is not shipped. See DATA_SOURCES.md.
"""

from __future__ import annotations

from obd_codes.licensing import ALLOWED_SOURCE_IDS, CANONICAL_URLS

SOURCES: dict[str, dict[str, str]] = {
    "ocl_csv": {
        "name": "OBD Codes List",
        "url": CANONICAL_URLS["ocl_csv"],
        "licence": "Free with attribution (code, description, category, warning lamp)",
        "used_for": "Generic code, short description, category and warning lamp",
    },
    "wal33d": {
        "name": "Wal33D/dtc-database",
        "url": CANONICAL_URLS["wal33d"],
        "licence": "MIT",
        "used_for": "Generic and manufacturer descriptions",
    },
    "autodiag": {
        "name": "autodiag2/database",
        "url": CANONICAL_URLS["autodiag"],
        "licence": "ODbL-1.0 / DbCL-1.0",
        "used_for": "Manufacturer descriptions and PSA ECU-specific codes",
    },
}

# Notices the app and the API must be able to show.
ATTRIBUTION = {
    "required_notice": "Code data from OBD Codes List, https://obdcodeslist.com/code-data.html",
    "odbl_notice": (
        "The compiled fault-code database includes autodiag2/database and is a "
        "derivative database offered under the Open Database License (ODbL-1.0): "
        "https://opendatacommons.org/licenses/odbl/1-0/ . "
        "Database contents are used under the Database Contents License (DbCL-1.0): "
        "https://opendatacommons.org/licenses/dbcl/1-0/ . "
        "Source database: https://github.com/autodiag2/database"
    ),
    "mit_notice": (
        "Also includes Wal33D/dtc-database, MIT. "
        "Copyright (c) 2024 Wal33D (Waleed Judah). "
        "The MIT permission notice is in LICENSES/Wal33D-MIT.txt and at "
        "https://github.com/Wal33D/dtc-database ."
    ),
    "dataset_license": "ODbL-1.0 (compiled database) / DbCL-1.0 (contents)",
    "sources": [
        {
            "id": sid,
            "name": meta["name"],
            "url": meta["url"],
            "licence": meta["licence"],
            "used_for": meta["used_for"],
        }
        for sid, meta in SOURCES.items()
    ],
}


def source_meta(source_id: str | None) -> dict[str, str]:
    if not source_id or source_id not in ALLOWED_SOURCE_IDS:
        return {"id": "", "name": "", "url": "", "licence": ""}
    meta = SOURCES.get(source_id, {})
    return {
        "id": source_id,
        "name": meta.get("name", source_id),
        "url": meta.get("url", ""),
        "licence": meta.get("licence", ""),
    }


def parse_field_source(raw: str | None) -> dict | None:
    """Turn 'wal33d: https://…' into a name, url and licence.

    Unknown or disallowed source ids are omitted so the API does not present
    them as a citation.
    """
    if not raw or not str(raw).strip():
        return None
    sid, _, url = str(raw).partition(": ")
    sid = sid.strip()
    if sid not in ALLOWED_SOURCE_IDS:
        return None
    meta = source_meta(sid)
    if url.strip() and any(url.strip().startswith(prefix) for prefix in CANONICAL_URLS.values()):
        meta["url"] = url.strip()
    return meta


def describe_url(url: str) -> dict[str, str] | None:
    """Label a stored URL. Disallowed URLs are not labelled."""
    u = url or ""
    for sid, prefix in CANONICAL_URLS.items():
        if u.startswith(prefix):
            meta = source_meta(sid)
            meta["url"] = u
            return meta
    return None
