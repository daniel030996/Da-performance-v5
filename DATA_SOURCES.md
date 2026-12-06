# Fault-code data sources

This file is the attribution for `data/codes.csv.gz`. The same notices are
served by `GET /api/attribution` and `GET /api/sources`, and on the `/codes`
page, so the app can show them.

The compiled database is offered under the **Open Database License (ODbL-1.0)**
because it includes a substantial part of an ODbL database. Database contents
are under the **Database Contents License (DbCL-1.0)**. Other notices below
still apply to the rows they came from.

Nothing in the shipped file was written to fill a gap. If causes, diagnosis,
fixes, severity or "can I drive?" are empty, the app says they are unavailable.

## Included

### OBD Codes List — free CSV, attribution required

- Page (link this, not the file): https://obdcodeslist.com/code-data.html
- Licence checked December 2026: free to use, including commercially. The only
  condition is to keep this line in the product or the documentation:

  **Code data from OBD Codes List, https://obdcodeslist.com/code-data.html**

- What the licence covers: the file's four columns — code, description,
  category, and severity. On that site, severity is the warning lamp that
  lights (Check Engine Light, Airbag Light, ABS Light, and so on). It is stored
  here as `warning_lamp`, not as a high/medium/low score.
- What it does not cover: the per-code pages (meaning, causes, diagnosis steps,
  fixes). Those pages are not in this file.

### Wal33D/dtc-database — MIT

- https://github.com/Wal33D/dtc-database
- Licence checked December 2026: MIT. Copyright (c) 2024 Wal33D (Waleed Judah).
- The MIT copyright and permission notice is copied in
  `LICENSES/Wal33D-MIT.txt`, which must stay with any copy of this dataset.
- Used for short code descriptions, including manufacturer-specific rows.

### autodiag2/database — ODbL-1.0 / DbCL-1.0

- https://github.com/autodiag2/database
- Licence checked December 2026, from that repository's README:
  - Database (`*.sqlite`, `*.yml`, `*.yaml`, `*.json`, `*.csv`, DTC definitions): **ODbL-1.0**
  - Database contents: **DbCL-1.0**
  - Source code (Python and SQL tooling): **GPL-3.0-or-later** — not copied
- Full texts: https://opendatacommons.org/licenses/odbl/1-0/ and
  https://opendatacommons.org/licenses/dbcl/1-0/
- You must attribute this database, and if you publish a derivative database
  you must offer that database under ODbL-1.0.
- Used for manufacturer descriptions and PSA ECU-specific notes. A row's
  `notes` field may name the ECU (for example "ECU-specific: PSA AL4"). That
  is a label from the ODbL database, not a repair procedure.

## Not included

These were in older builds of this file. They are not in the file this
commit ships. The reasons were checked against the licences, not assumed:

| Source | Why it was removed |
| --- | --- |
| OBD Codes List per-code pages | The free licence covers the CSV fields only, not causes, diagnosis or fixes scraped from the pages. |
| CarParts.com blog posts | Copyrighted articles. No licence granting redistribution was found. |
| OpenDTC (opendtc.net) | The site is a public lookup. Its about page does not grant a licence to copy the database into another product. |
| Automotive-9/dtc-codes | Public GitHub repository with no licence file (GitHub returns no licence). That includes the VAG 5-digit list, which had no other source. |
| python-OBD `obd/codes.py` | GNU GPL v2. Those alternate descriptions are not shipped, so this app is not distributed under the GPL. |
| mytrile/obd-trouble-codes | MIT, but this dataset never contained its rows. It is not shipped. The old source note also said some of its rows are mis-keyed, so it was not added back to fill gaps. |
| Scribd and other evidence links | Dropped. autodiag2 descriptions that remain are attributed to autodiag2 under ODbL/DbCL, not to Scribd. |

Non-English descriptions (French, Czech, Chinese, and rows the previous build
marked as having no English wording) are removed. A description that is
English with a short non-English fragment is kept and flagged in `notes`.

## Older git history

`data/codes.csv.gz` in commits before this rebuild still contains the removed
text. Deleting it from the current file does not delete it from history. Purging
the public history is a separate step and is intentionally not done here.
