# DA PERFORMANCE Backend

FastAPI server the mobile app calls for diagnosis, plus a searchable OBD-II / EOBD fault-code database.

## Fault codes

Licensed descriptions are stored in a local SQLite file. The copy that ships in git is the gzipped CSV, `data/codes.csv.gz`. The first startup builds `data/codes.db` with a full-text index. That file is not committed, and it is never sent to the browser: a search returns one code, or a short list of keyword matches.

The CSV is rebuilt with `scripts/rebuild_licensed_codes.py`. It keeps only text from sources whose licence allows this app to redistribute it (see `DATA_SOURCES.md`):

- OBD Codes List CSV: code, short description, category and warning lamp, with the required attribution
- Wal33D/dtc-database (MIT)
- autodiag2/database (ODbL-1.0 / DbCL-1.0)

Causes, diagnosis steps, fixes and a sourced severity are not in those files, so those fields are empty and the API reports them as unavailable. No replacement text is invented. Rows in French, Czech or Chinese are left out. A description with a short non-English fragment is kept and flagged.

Some manufacturer lists from the previous build are gone, including the Vauxhall/Opel list and the VAG 5-digit list, because the only copy was an unlicensed repository. Typing `00532` still normalises to `VAG00532`, and the lookup then says the code is not in the database.

Lookups follow the usual workshop habits:

- `PO420`, `p0420` and `P0 420` all resolve to `P0420`
- `audi`, `skoda`, `seat` and `vw` are the VW group; `vauxhall` also shows the related GM and Peugeot/Citroën lists when those rows exist
- a bare 5-digit code such as `00532` is read as the VAG / VCDS number `VAG00532`

Open the search page at `/codes` (or `/` in a browser). The page shows the diagnostic disclaimer and the licence notices. The phone app can keep calling `POST /diagnose`: a problem that contains a fault code is answered from this database. Any other description gets general guidance, labelled as such, with no prices, percentages or invented sources. Every code and diagnosis response includes a `disclaimer` field. Airbag, brake/ABS, chassis and overheating results also include `safety_notice`.

```bash
curl 'http://localhost:8000/api/codes?q=P0420'
curl 'http://localhost:8000/api/codes?q=P1000&make=ford'
curl 'http://localhost:8000/api/attribution'
curl 'http://localhost:8000/api/codes?q=misfire'
```

Code data from OBD Codes List, https://obdcodeslist.com/code-data.html. The compiled database also includes autodiag2/database under the Open Database License (ODbL-1.0), with contents under the Database Contents License (DbCL-1.0), and Wal33D/dtc-database (MIT). Copyright (c) 2024 Wal33D (Waleed Judah); the MIT notice is in `LICENSES/Wal33D-MIT.txt`.

`GET /api/attribution` and `GET /api/sources` return the same notices for the app to display.

Where severity was not published by a licensed source, the diagnosis severity is `unknown` rather than a default of medium or low.

## Vehicle lookup

`POST /api/vehicle` sends a UK registration to the DVLA Vehicle Enquiry Service and returns make, year, fuel, engine size and colour. DVLA does not return the model. When `model` is absent the response uses `Not supplied by DVLA` and `model_supplied: false`, so the app does not show a blank.

The registration is not written to the database and is not written to the application log. See `PRIVACY.md` (a draft for review).

## Environment variables

| Variable | Purpose |
| --- | --- |
| `DVLA_API_KEY` | DVLA Vehicle Enquiry Service key. If it is unset, the lookup returns a short message telling the driver to enter the vehicle details, and the server logs that lookup is not configured. |
| `DVLA_API_URL` | Optional override. Defaults to `https://driver-vehicle-licensing.api.gov.uk/vehicle-enquiry/v1/vehicles`. |
| `VEHICLE_APP_TOKEN` | Optional. When set, `POST /api/vehicle` requires header `X-App-Token: <token>` or `Authorization: Bearer <token>`. Leave unset to disable the check. |
| `VEHICLE_RATE_LIMIT` | Lookups allowed per IP per window. Default `30`. |
| `VEHICLE_RATE_WINDOW_SECONDS` | Length of that window. Default `3600`. |
| `CORS_ORIGINS` | Comma-separated browser origins allowed to call the API, for example `https://app.example.com`. Unset means no cross-origin access. A value of `*` is ignored. |
| `ENABLE_API_DOCS` | Set to `0` to turn off `/docs`, `/redoc` and `/openapi.json`. Defaults to on for local use. Set `0` in production. |
| `OBD_CSV_PATH` / `OBD_DB_PATH` | Optional paths for the fault-code CSV and the built SQLite file. |

Set `DVLA_API_KEY`, `VEHICLE_APP_TOKEN`, `CORS_ORIGINS` and `ENABLE_API_DOCS=0` on the host. Do not commit the key or the app token.

## Hosting

An always-on plan is the right choice for App Review. A free web service that sleeps after a few minutes of inactivity will often fail review, because the reviewer opens the app once and the first request can time out while the process starts.

1. Go to https://render.com and sign up.
2. Click **New +** → **Web Service**.
3. Connect the GitHub repo.
4. On Render set:
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn main:app --host 0.0.0.0 --port $PORT`
5. Set the environment variables in the table above. Use an always-on instance.
6. Deploy. Copy the URL Render gives you (e.g. `https://da-performance-xxxx.onrender.com`).
7. In the phone app HTML, find the line:
   `const LIVE_SEARCH_ENDPOINT = "..."`
   and change it to:
   `const LIVE_SEARCH_ENDPOINT = "https://your-render-url.onrender.com/diagnose";`

The phone client should show `disclaimer` and, when present, `safety_notice` from `/diagnose` and the fault-code responses. The `/codes` page in this repo already shows them.

## Local test

```bash
pip install -r requirements-dev.txt
pytest
uvicorn main:app --reload
```

Then open http://localhost:8000/codes for fault codes, or http://localhost:8000/docs for the API (unless `ENABLE_API_DOCS=0`).
