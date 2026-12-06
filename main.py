import hmac
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.request
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from obd_codes.db import ensure_db, get_conn
from obd_codes.lookup import extract_codes, makes_payload, search
from obd_codes.notices import DISCLAIMER, MODEL_NOT_SUPPLIED, SAFETY_STOP
from obd_codes.sources import ATTRIBUTION

STATIC = Path(__file__).resolve().parent / "static"
PAGE = STATIC / "codes.html"
COST_NOTE = "Not priced in the fault-code sources"
logger = logging.getLogger(__name__)
_UK_REGISTRATION = re.compile(r"^[A-Z0-9]{1,8}$")

VEHICLE_LOOKUP_ERROR = (
    "We couldn't look up that registration just now. You can enter the vehicle details yourself."
)
VEHICLE_RATE_LIMITED = (
    "Too many vehicle lookups from this network. Please wait a moment and try again."
)
VEHICLE_UNAUTHORISED = "Vehicle lookup is not available for this request."

_rate_lock = threading.Lock()
_rate_buckets: dict[str, deque[float]] = {}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_db()
    yield


def _docs_enabled() -> bool:
    return os.environ.get("ENABLE_API_DOCS", "1").strip().lower() not in {"0", "false", "no", "off"}


def _allowed_origins() -> set[str]:
    """Origins from CORS_ORIGINS. A bare * is ignored so the default is not open."""
    raw = os.environ.get("CORS_ORIGINS", "")
    origins = set()
    for part in raw.split(","):
        item = part.strip().rstrip("/")
        if item and item != "*":
            origins.add(item)
    return origins


def _origin_header(scope) -> str | None:
    for key, value in scope.get("headers") or []:
        if key.lower() == b"origin":
            text = value.decode("latin-1").strip().rstrip("/")
            return text or None
    return None


def _cors_header_pairs(origin: str) -> list[tuple[bytes, bytes]]:
    allow_headers = b"Accept, Authorization, Content-Type, X-App-Token"
    return [
        (b"access-control-allow-origin", origin.encode("latin-1")),
        (b"access-control-allow-methods", b"GET, POST, OPTIONS"),
        (b"access-control-allow-headers", allow_headers),
        (b"access-control-max-age", b"600"),
        (b"vary", b"Origin"),
    ]


class OriginCORSMiddleware:
    """Allow only origins listed in CORS_ORIGINS. Reads the env var per request."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        origin = _origin_header(scope)
        allowed = origin is not None and origin in _allowed_origins()
        if scope["method"] == "OPTIONS" and origin is not None:
            headers = _cors_header_pairs(origin) if allowed else [(b"vary", b"Origin")]
            await send({"type": "http.response.start", "status": 204, "headers": headers})
            await send({"type": "http.response.body", "body": b""})
            return

        async def send_with_cors(message):
            if allowed and message["type"] == "http.response.start":
                headers = list(message.get("headers") or [])
                headers.extend(_cors_header_pairs(origin))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_cors)


def _positive_int(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def clear_vehicle_rate_limits() -> None:
    with _rate_lock:
        _rate_buckets.clear()


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        first = forwarded.split(",", 1)[0].strip()
        if first:
            return first
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def _vehicle_rate_ok(ip: str) -> bool:
    limit = _positive_int("VEHICLE_RATE_LIMIT", 30)
    window = _positive_int("VEHICLE_RATE_WINDOW_SECONDS", 3600)
    now = time.monotonic()
    with _rate_lock:
        bucket = _rate_buckets.setdefault(ip, deque())
        while bucket and now - bucket[0] > window:
            bucket.popleft()
        if not bucket:
            # Drop idle addresses so the process does not keep them.
            _rate_buckets.pop(ip, None)
            bucket = deque()
            _rate_buckets[ip] = bucket
        if len(bucket) >= limit:
            return False
        bucket.append(now)
        return True


def _presented_app_token(request: Request) -> str:
    direct = request.headers.get("x-app-token", "").strip()
    if direct:
        return direct
    auth = request.headers.get("authorization", "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return ""


def _app_token_ok(request: Request) -> bool:
    expected = os.environ.get("VEHICLE_APP_TOKEN", "").strip()
    if not expected:
        return True
    presented = _presented_app_token(request)
    presented_bytes = presented.encode("utf-8")
    expected_bytes = expected.encode("utf-8")
    if len(presented_bytes) != len(expected_bytes):
        return False
    return hmac.compare_digest(presented_bytes, expected_bytes)


def _wants_html(request: Request) -> bool:
    return "text/html" in request.headers.get("accept", "").lower()


def _severity_bucket(text: str) -> str:
    """Map a sourced severity sentence. Unsourced or unrecognised text is unknown."""
    lowered = (text or "").lower()
    if "serious" in lowered:
        return "high"
    if "caution" in lowered:
        return "medium"
    if "info" in lowered or "normally safe" in lowered:
        return "low"
    return "unknown"


def _section(title: str, description: str, fix: str = "") -> dict:
    return {
        "title": title,
        "description": description,
        "likelihood": None,
        "fix": fix,
        "cost_guidance": COST_NOTE,
    }


def _general_section(title: str, description: str, fix: str) -> dict:
    item = _section(title, description, fix)
    item["guidance_label"] = "General guidance"
    return item


def _reference_sources(entries: list[dict]) -> list[dict]:
    sources = [
        {
            "title": "OBD Codes List",
            "snippet": ATTRIBUTION["required_notice"],
            "url": "https://obdcodeslist.com/code-data.html",
            "type": "reference",
        }
    ]
    seen = {sources[0]["url"]}
    for entry in entries:
        for src in entry.get("sources") or []:
            url = src.get("url") or ""
            key = url or src.get("name")
            if not key or key in seen:
                continue
            seen.add(key)
            sources.append(
                {
                    "title": src.get("name") or "Source",
                    "snippet": src.get("licence") or "Fault-code source",
                    "url": url or None,
                    "type": "reference",
                }
            )
    return sources


def _causes_from_entry(entry: dict) -> list[dict]:
    fields = entry["fields"]
    fixes = fields["fixes"]["text"]
    fix_line = fixes or "No typical fix is recorded in the collected sources."
    items: list[dict] = []
    meaning = fields["meaning"]["text"]
    if meaning:
        items.append(_section("What it means", meaning))
    cause_lines = fields["causes"]["items"]
    if cause_lines:
        for line in cause_lines:
            items.append(_section(line[:160], line, fix_line))
    elif not entry["guidance_available"]:
        items.append(
            _section(
                entry["description"],
                "Meaning, causes, diagnosis, fixes and severity are not available from the collected sources for this entry.",
                "No typical fix is recorded in the collected sources.",
            )
        )
    else:
        items.append(_section(entry["description"], meaning or entry["description"], fix_line))
    for key, title in (
        ("symptoms", "Symptoms"),
        ("diagnosis", "Diagnosis steps"),
        ("fixes", "Typical fixes"),
        ("drive_advice", "Can I drive?"),
        ("severity", "Severity"),
    ):
        text = fields[key]["text"]
        if text:
            items.append(_section(title, text, fix_line if key == "fixes" else ""))
    return items


def _summarise_entry(entry: dict, vehicle_bit: str) -> str:
    fields = entry["fields"]
    meaning = fields["meaning"]["text"] or entry["description"]
    where = f" on the {vehicle_bit}" if vehicle_bit else ""
    summary = f"{entry['code']}{where}: {meaning}"
    drive = fields["drive_advice"]["text"]
    if drive:
        if not summary.endswith("."):
            summary += "."
        summary += " " + drive
    if entry.get("safety_notice"):
        summary += " " + entry["safety_notice"]
    if entry["original_language"]:
        summary += " The collected description is in the source's original language, not English."
    if entry["unverified_fields"] or entry.get("notes_unverified"):
        summary += " A source marked part of this guidance unverified."
    return summary


def _explicit_overheating(problem: str) -> bool:
    return "overheat" in (problem or "").lower()


def diagnose_from_codes(codes: list[str], vehicle: dict, problem: str = "") -> dict:
    make_name = str(vehicle.get("make") or "").strip()
    model = str(vehicle.get("model") or "").strip()
    vehicle_bit = " ".join(part for part in (make_name, model) if part)
    results = [search(code, make=make_name or None) for code in codes]
    primary = results[0]
    entries = primary["entries"]
    focus = next((entry for entry in entries if entry["relation"] == "selected"), None)
    if focus is None:
        focus = next((entry for entry in entries if entry["make"] == "GENERIC"), None)
    if focus is None and len(entries) == 1:
        focus = entries[0]

    if not entries:
        summary = primary["message"] or f"No entry for {primary['normalised_code']} in the fault-code database."
        if primary.get("hint"):
            summary = f"{summary} {primary['hint']}"
        causes = [
            _section(
                "Code not in the collected lists",
                summary,
                "Confirm the code and the vehicle make. Manufacturer codes differ by make.",
            )
        ]
        severity = "unknown"
    elif focus is None:
        summary = primary["warning"] or (
            f"{primary['normalised_code']} has more than one manufacturer definition."
        )
        if vehicle_bit:
            summary = f"For the {vehicle_bit}: {summary}"
        causes = [
            _section(f"{entry['code']} · {entry['make_label']}", entry["description"])
            for entry in entries
        ]
        severity = "unknown"
    else:
        summary = _summarise_entry(focus, vehicle_bit)
        if primary.get("make_missing"):
            summary = f"{primary['make_missing']} {summary}"
        causes = _causes_from_entry(focus)
        severity = _severity_bucket(focus["fields"]["severity"]["text"])

    if len(codes) > 1:
        summary += " Also mentioned: " + ", ".join(codes[1:]) + "."

    safety_notice = next((entry.get("safety_notice") for entry in entries if entry.get("safety_notice")), None)
    if _explicit_overheating(problem):
        safety_notice = SAFETY_STOP
        if not summary.endswith(SAFETY_STOP):
            summary += " " + SAFETY_STOP

    return {
        "summary": summary,
        "severity": severity,
        "estimated_cost_min": None,
        "estimated_cost_max": None,
        "likely_causes": causes,
        "sources": _reference_sources(entries),
        "fault_code": primary,
        "fault_codes": results,
        "guidance_label": "Fault-code record",
        "disclaimer": DISCLAIMER,
        "safety_notice": safety_notice,
    }


def _general_diagnosis(summary: str, severity: str, causes: list[dict], safety: bool) -> dict:
    return {
        "summary": summary,
        "severity": severity,
        "estimated_cost_min": None,
        "estimated_cost_max": None,
        "likely_causes": causes,
        "sources": [],
        "guidance_label": "General guidance",
        "disclaimer": DISCLAIMER,
        "safety_notice": SAFETY_STOP if safety else None,
    }


def _vehicle_name(make: object, model: object) -> str:
    return " ".join(part for part in (str(make or "").strip(), str(model or "").strip()) if part) or "this vehicle"


def _normalise_registration(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    registration = re.sub(r"\s+", "", value).upper()
    if not _UK_REGISTRATION.fullmatch(registration):
        return None
    return registration


def _post_dvla(url: str, api_key: str, registration: str) -> tuple[int, str]:
    payload = json.dumps({"registrationNumber": registration}).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "x-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            raw = response.read()
            return response.status, raw.decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        text = raw.decode("utf-8", errors="replace") if raw else ""
        return exc.code, text


def _model_from_dvla(vehicle: dict) -> tuple[str, bool]:
    """DVLA Vehicle Enquiry Service does not return model. Keep one if a caller adds it."""
    model = vehicle.get("model")
    if isinstance(model, str) and model.strip():
        return model.strip(), True
    return MODEL_NOT_SUPPLIED, False


def _vehicle_from_dvla(registration: str, vehicle: dict) -> dict:
    capacity = vehicle.get("engineCapacity")
    model, model_supplied = _model_from_dvla(vehicle)
    return {
        "registration": registration,
        "make": vehicle.get("make"),
        "model": model,
        "model_supplied": model_supplied,
        "year": vehicle.get("yearOfManufacture"),
        "fuel": vehicle.get("fuelType"),
        "engineSize": None if capacity is None else f"{capacity}cc",
        "colour": vehicle.get("colour"),
    }


def _attribution_payload() -> dict:
    return {"attribution": ATTRIBUTION, "disclaimer": DISCLAIMER}


def create_app() -> FastAPI:
    docs = _docs_enabled()
    application = FastAPI(
        lifespan=lifespan,
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    application.add_middleware(OriginCORSMiddleware)

    @application.get("/")
    def root(request: Request):
        if _wants_html(request):
            return FileResponse(PAGE)
        count = get_conn().execute("SELECT count(*) FROM codes").fetchone()[0]
        return {
            "status": "DA PERFORMANCE backend running",
            "fault_codes": "/codes",
            "fault_code_search": "/api/codes?q=P0420",
            "fault_code_rows": count,
            "attribution": "/api/attribution",
            "disclaimer": DISCLAIMER,
        }

    @application.get("/codes")
    def codes_page():
        return FileResponse(PAGE)

    @application.get("/api/attribution")
    @application.get("/api/sources")
    def api_attribution():
        return _attribution_payload()

    @application.get("/api/codes/makes")
    def api_makes():
        return makes_payload()

    @application.get("/api/codes")
    def api_codes(q: str, make: str | None = None, limit: int = 30):
        if not q.strip():
            raise HTTPException(status_code=400, detail="Enter a code or a keyword.")
        return search(q, make=make or None, limit=max(1, min(limit, 50)))

    @application.get("/api/codes/{code}")
    def api_code(code: str, make: str | None = None):
        return search(code, make=make or None)

    @application.post("/diagnose")
    async def diagnose(data: dict):
        raw_problem = data.get("problem") or ""
        vehicle = data.get("vehicle") or {}
        if not isinstance(vehicle, dict):
            vehicle = {}
        problem = str(raw_problem)
        codes = extract_codes(problem, vehicle.get("make"))
        if codes:
            return diagnose_from_codes(codes, vehicle, problem)

        lowered = problem.lower()
        vehicle_name = _vehicle_name(vehicle.get("make") or "Unknown", vehicle.get("model") or "")
        lead = f"General guidance only, for a {vehicle_name}. "

        if any(word in lowered for word in ("grind", "click", "cv", "full lock", "turning", "driveshaft")):
            return _general_diagnosis(
                lead + "Grinding or clicking on full lock is often a worn outer CV joint. This is not a diagnosis for this vehicle.",
                "unknown",
                [
                    _general_section(
                        "Worn outer CV joint",
                        "General guidance: a clicking or grinding noise on full lock is often a worn outer joint, sometimes with a split boot.",
                        "A mechanic can check the joint and the other side.",
                    ),
                    _general_section(
                        "Wheel bearing",
                        "General guidance: a wheel bearing can sound similar, and often changes more with road speed than with steering.",
                        "A mechanic can check for play in the hub.",
                    ),
                ],
                safety=False,
            )
        if any(word in lowered for word in ("start", "crank", "battery", "won't start", "no start")):
            return _general_diagnosis(
                lead + "Starting problems are often the battery, the connections, or the starter. This is not a diagnosis for this vehicle.",
                "unknown",
                [
                    _general_section(
                        "Battery or poor connections",
                        "General guidance: a slow crank or a single click is often the battery or a poor connection.",
                        "A mechanic can load-test the battery and check the terminals.",
                    ),
                    _general_section(
                        "Starter motor",
                        "General guidance: a loud click or a grinding noise with no turnover can be the starter.",
                        "A mechanic can test the starter.",
                    ),
                ],
                safety=False,
            )
        if any(word in lowered for word in ("overheat", "hot", "temperature", "coolant")):
            return _general_diagnosis(
                lead + "Overheating can be related to the thermostat, water pump, coolant, or cooling fan. "
                + SAFETY_STOP
                + " This is not a diagnosis for this vehicle.",
                "high",
                [
                    _general_section(
                        "Cooling system",
                        "General guidance: a temperature that climbs can be related to the thermostat, water pump, coolant level, or cooling fan.",
                        "Stop driving safely and let a mechanic check the cooling system.",
                    )
                ],
                safety=True,
            )
        return _general_diagnosis(
            lead + "The symptoms described are not enough to match a fault code. This is not a diagnosis for this vehicle.",
            "unknown",
            [
                _general_section(
                    "More detail needed",
                    "General guidance: add when it happens, any noises, warning lights, or recent work.",
                    "Have a qualified mechanic inspect the vehicle.",
                )
            ],
            safety=False,
        )

    @application.post("/api/vehicle")
    def api_vehicle(data: dict, request: Request):
        if not _vehicle_rate_ok(_client_ip(request)):
            logger.error("DVLA vehicle lookup rate limited")
            return JSONResponse(
                status_code=429,
                content={"error": VEHICLE_RATE_LIMITED},
                headers={"Retry-After": str(_positive_int("VEHICLE_RATE_WINDOW_SECONDS", 3600))},
            )
        if not _app_token_ok(request):
            logger.error("DVLA vehicle lookup rejected: app token missing or wrong")
            return JSONResponse(status_code=401, content={"error": VEHICLE_UNAUTHORISED})

        registration = _normalise_registration(data.get("registration"))
        if registration is None:
            return JSONResponse(
                status_code=400,
                content={"error": "Please provide a valid UK registration."},
            )

        api_key = os.environ.get("DVLA_API_KEY")
        if not api_key:
            logger.error("DVLA vehicle lookup is not configured")
            return JSONResponse(status_code=503, content={"error": VEHICLE_LOOKUP_ERROR})

        url = os.environ.get(
            "DVLA_API_URL",
            "https://driver-vehicle-licensing.api.gov.uk/vehicle-enquiry/v1/vehicles",
        )
        try:
            status, body = _post_dvla(url, api_key, registration)
        except Exception:
            logger.exception("DVLA vehicle lookup failed")
            return JSONResponse(status_code=503, content={"error": VEHICLE_LOOKUP_ERROR})

        if status == 404:
            return JSONResponse(status_code=404, content={"error": "Vehicle not found."})
        if status < 200 or status >= 300:
            logger.error("DVLA vehicle lookup failed status=%s", status)
            return JSONResponse(status_code=502, content={"error": VEHICLE_LOOKUP_ERROR})

        try:
            vehicle = json.loads(body) if body else {}
        except json.JSONDecodeError:
            logger.error("DVLA vehicle lookup returned invalid JSON status=%s", status)
            return JSONResponse(status_code=502, content={"error": VEHICLE_LOOKUP_ERROR})
        if not isinstance(vehicle, dict):
            logger.error("DVLA vehicle lookup returned a non-object status=%s", status)
            return JSONResponse(status_code=502, content={"error": VEHICLE_LOOKUP_ERROR})
        return _vehicle_from_dvla(registration, vehicle)

    return application


app = create_app()
