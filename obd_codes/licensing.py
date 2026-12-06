"""Rules for what the fault-code dataset is allowed to ship.

The free OBD Codes List file covers code, description, category and the
warning lamp only. Page text, blog posts, and repositories with no licence
(or a copyleft licence we are not distributing under) are dropped.
"""

from __future__ import annotations

import json
import re

# Source ids whose text we may redistribute. Verified December 2026:
# ocl_csv — obdcodeslist.com/code-data.html, free including commercial use
#           with attribution. Columns are code, description, category, severity
#           (the warning lamp). Page text is not included.
# wal33d — github.com/Wal33D/dtc-database, MIT.
# autodiag — github.com/autodiag2/database, database ODbL-1.0, contents DbCL-1.0.
#            Their Python tooling is GPL-3.0-or-later and is not copied.
ALLOWED_SOURCE_IDS = frozenset({"ocl_csv", "wal33d", "autodiag"})

CANONICAL_URLS = {
    "ocl_csv": "https://obdcodeslist.com/code-data.html",
    "wal33d": "https://github.com/Wal33D/dtc-database",
    "autodiag": "https://github.com/autodiag2/database",
}

# Guidance columns. None of the allowed sources publish these, so they ship
# empty unless a future allowed source id is recorded on the cell.
GUIDANCE_FIELDS = (
    "meaning",
    "causes",
    "symptoms",
    "diagnosis",
    "fixes",
    "severity",
    "drive_advice",
)

FLAG_NOTE = (
    "description contains wording in the source's original language (not English)"
)

_CJK = re.compile(r"[\u3400-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]")
_CZECH = re.compile(r"[ěščřžůďťňĚŠČŘŽŮĎŤŇ]")
_FRENCH_MARK = re.compile(r"[àâäçéèêëîïôöùûüÿœæÀÂÄÇÉÈÊËÎÏÔÖÙÛÜŸŒÆ]")
# Whole words that are French in this dataset and not ordinary English DTC wording.
# "incorrect", "tension" and "aux" are English here and must not flag a row.
_FRENCH_WORD = re.compile(
    r"\b(le|la|les|des|du|une|dans|pour|avec|alimentation|relais|démarreur|"
    r"installé|côté|bloqué|défaut|capteur|conducteur|passager|vérrou)\b",
    re.IGNORECASE,
)


def source_id(raw: str | None) -> str:
    if not raw:
        return ""
    return str(raw).split(":", 1)[0].strip()


def language_class(text: str, notes: str = "") -> str:
    """Return 'drop', 'flag', or 'ok'.

    Rows already marked by the old build as having no English wording are
    dropped. French, Czech and Chinese descriptions are dropped. A short
    non-English fragment inside an otherwise English line is flagged.
    """
    if "no english wording found" in (notes or "").lower():
        return "drop"
    sample = text or ""
    if _CJK.search(sample) or _CZECH.search(sample):
        return "drop"
    marks = len(_FRENCH_MARK.findall(sample))
    words = len(_FRENCH_WORD.findall(sample))
    if marks >= 3 or words >= 3 or (marks >= 1 and words >= 2):
        return "drop"
    if marks or words:
        return "flag"
    return "ok"


def _load_json_list(raw: str | None) -> list:
    if not raw or not str(raw).strip():
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return data if isinstance(data, list) else []


def clean_alt_descriptions(raw: str | None) -> str:
    kept = []
    for item in _load_json_list(raw):
        if not isinstance(item, dict):
            continue
        sid = source_id(str(item.get("source") or ""))
        text = str(item.get("text") or "").strip()
        if sid not in ALLOWED_SOURCE_IDS or not text:
            continue
        if language_class(text) != "ok":
            continue
        kept.append({"text": text, "source": sid})
    return json.dumps(kept, ensure_ascii=False)


def clean_source_urls(raw: str | None, description_source: str) -> str:
    urls: list[str] = []
    for item in _load_json_list(raw):
        if not isinstance(item, str):
            continue
        url = item.strip()
        if any(url.startswith(prefix) for prefix in CANONICAL_URLS.values()):
            if url not in urls:
                urls.append(url)
    canonical = CANONICAL_URLS.get(source_id(description_source))
    if canonical and canonical not in urls:
        urls.insert(0, canonical)
    return json.dumps(urls, ensure_ascii=False)


def clean_record(row: dict[str, str], columns: list[str]) -> tuple[str, dict[str, str] | None]:
    """Return ('keep', row), or ('non_english'|'unlicensed', None)."""
    description = (row.get("description") or "").strip()
    notes = row.get("notes") or ""
    if not description:
        return "unlicensed", None
    if language_class(description, notes) == "drop":
        return "non_english", None
    desc_sid = source_id(row.get("description_source"))
    if desc_sid not in ALLOWED_SOURCE_IDS:
        return "unlicensed", None

    cleaned = {column: (row.get(column) or "").strip() for column in columns}
    cleaned["description"] = description
    cleaned["description_source"] = desc_sid

    for field in GUIDANCE_FIELDS:
        sid = source_id(cleaned.get(field + "_source"))
        text = cleaned.get(field) or ""
        if sid not in ALLOWED_SOURCE_IDS or not text or language_class(text) != "ok":
            cleaned[field] = ""
            cleaned[field + "_source"] = ""

    lamp_sid = source_id(cleaned.get("warning_lamp_source"))
    if lamp_sid not in ALLOWED_SOURCE_IDS or not cleaned.get("warning_lamp"):
        cleaned["warning_lamp"] = ""
        cleaned["warning_lamp_source"] = ""
    else:
        cleaned["warning_lamp_source"] = lamp_sid

    cleaned["alt_descriptions"] = clean_alt_descriptions(cleaned.get("alt_descriptions"))
    cleaned["source_urls"] = clean_source_urls(cleaned.get("source_urls"), desc_sid)

    # Drop a stale flag, then add it back only when this description still needs it.
    # Re-running the rebuild on an already cleaned file must not keep false flags.
    note_parts = [part.strip() for part in (cleaned.get("notes") or "").split(";")]
    note_parts = [part for part in note_parts if part and part != FLAG_NOTE and "no english wording found" not in part.lower()]
    if language_class(description) == "flag":
        note_parts.append(FLAG_NOTE)
    cleaned["notes"] = "; ".join(note_parts)
    return "keep", cleaned
