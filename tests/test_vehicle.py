"""DVLA registration lookup. The live call is stubbed; no API key is stored here."""

import io
import json
import logging
import urllib.error
from email.message import Message

import pytest
from fastapi.testclient import TestClient

import main
from main import VEHICLE_LOOKUP_ERROR, app

client = TestClient(app)


@pytest.fixture(autouse=True)
def _reset_vehicle_guards(monkeypatch):
    monkeypatch.delenv("VEHICLE_APP_TOKEN", raising=False)
    monkeypatch.setenv("VEHICLE_RATE_LIMIT", "1000")
    main.clear_vehicle_rate_limits()


class _Response:
    def __init__(self, status: int, body: str):
        self.status = status
        self._body = body.encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def _http_error(status: int, body: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError(
        "https://driver-vehicle-licensing.api.gov.uk/vehicle-enquiry/v1/vehicles",
        status,
        "error",
        Message(),
        io.BytesIO(body.encode("utf-8")),
    )


def test_rejects_registrations_that_are_not_uk_plates(monkeypatch):
    monkeypatch.delenv("DVLA_API_KEY", raising=False)
    for payload in (
        {},
        {"registration": ""},
        {"registration": "   "},
        {"registration": "AB12-CDE"},
        {"registration": "AB12CDEFG"},
        {"registration": "AB12 CDÉ"},
        {"registration": 123},
        {"registration": None},
    ):
        response = client.post("/api/vehicle", json=payload)
        assert response.status_code == 400
        assert response.json() == {"error": "Please provide a valid UK registration."}


def test_missing_key_is_a_friendly_error_and_does_not_call_dvla(monkeypatch, caplog):
    monkeypatch.delenv("DVLA_API_KEY", raising=False)
    called = {"count": 0}

    def urlopen(*args, **kwargs):
        called["count"] += 1
        raise AssertionError("DVLA must not be called without a key")

    monkeypatch.setattr(main.urllib.request, "urlopen", urlopen)
    with caplog.at_level(logging.ERROR):
        response = client.post("/api/vehicle", json={"registration": " ab12 cde "})
    assert response.status_code == 503
    assert response.json() == {"error": VEHICLE_LOOKUP_ERROR}
    assert "DVLA_API_KEY" not in response.text
    assert "AB12CDE" not in caplog.text
    assert "ab12 cde" not in caplog.text
    assert called["count"] == 0


def test_success_maps_the_dvla_payload(monkeypatch):
    monkeypatch.setenv("DVLA_API_KEY", "test-key")
    monkeypatch.delenv("DVLA_API_URL", raising=False)
    captured = {}

    def urlopen(request, timeout):
        captured["url"] = request.full_url
        captured["timeout"] = timeout
        captured["data"] = json.loads(request.data.decode("utf-8"))
        captured["headers"] = {key.lower(): value for key, value in request.header_items()}
        return _Response(
            200,
            json.dumps(
                {
                    "registrationNumber": "AB12CDE",
                    "make": "FORD",
                    "yearOfManufacture": 2012,
                    "fuelType": "PETROL",
                    "engineCapacity": 999,
                    "colour": "BLUE",
                }
            ),
        )

    monkeypatch.setattr(main.urllib.request, "urlopen", urlopen)
    response = client.post("/api/vehicle", json={"registration": "ab12 cde"})
    assert response.status_code == 200
    assert response.json() == {
        "registration": "AB12CDE",
        "make": "FORD",
        "model": "Not supplied by DVLA",
        "model_supplied": False,
        "year": 2012,
        "fuel": "PETROL",
        "engineSize": "999cc",
        "colour": "BLUE",
    }
    assert captured["url"] == "https://driver-vehicle-licensing.api.gov.uk/vehicle-enquiry/v1/vehicles"
    assert captured["timeout"] == 15
    assert captured["data"] == {"registrationNumber": "AB12CDE"}
    assert captured["headers"]["x-api-key"] == "test-key"
    assert captured["headers"]["content-type"] == "application/json"
    assert captured["headers"]["accept"] == "application/json"


def test_null_engine_capacity_stays_null(monkeypatch):
    monkeypatch.setenv("DVLA_API_KEY", "test-key")

    def urlopen(request, timeout):
        return _Response(200, json.dumps({"make": "NISSAN", "engineCapacity": None, "colour": "RED"}))

    monkeypatch.setattr(main.urllib.request, "urlopen", urlopen)
    response = client.post("/api/vehicle", json={"registration": "A1"})
    assert response.status_code == 200
    body = response.json()
    assert body["engineSize"] is None
    assert body["model"] == "Not supplied by DVLA"
    assert body["model_supplied"] is False
    assert body["registration"] == "A1"
    assert body["make"] == "NISSAN"
    assert body["colour"] == "RED"


def test_dvla_404_is_vehicle_not_found(monkeypatch):
    monkeypatch.setenv("DVLA_API_KEY", "test-key")

    def urlopen(request, timeout):
        raise _http_error(404, '{"message":"Vehicle not found"}')

    monkeypatch.setattr(main.urllib.request, "urlopen", urlopen)
    response = client.post("/api/vehicle", json={"registration": "AB12CDE"})
    assert response.status_code == 404
    assert response.json() == {"error": "Vehicle not found."}


def test_other_dvla_errors_are_logged_and_returned_as_502(monkeypatch, caplog):
    monkeypatch.setenv("DVLA_API_KEY", "test-key")

    def urlopen(request, timeout):
        raise _http_error(403, "forbidden-body")

    monkeypatch.setattr(main.urllib.request, "urlopen", urlopen)
    with caplog.at_level(logging.ERROR):
        response = client.post("/api/vehicle", json={"registration": "AB12CDE"})
    assert response.status_code == 502
    assert response.json() == {"error": VEHICLE_LOOKUP_ERROR}
    assert "403" in caplog.text
    assert "forbidden-body" not in caplog.text
    assert "AB12CDE" not in caplog.text
    assert "test-key" not in caplog.text


def test_transport_errors_are_500(monkeypatch):
    monkeypatch.setenv("DVLA_API_KEY", "test-key")

    def urlopen(request, timeout):
        raise urllib.error.URLError("timed out")

    monkeypatch.setattr(main.urllib.request, "urlopen", urlopen)
    response = client.post("/api/vehicle", json={"registration": "AB12CDE"})
    assert response.status_code == 503
    assert response.json() == {"error": VEHICLE_LOOKUP_ERROR}
    assert "AB12CDE" not in response.text


def test_custom_dvla_url_is_read_per_request(monkeypatch):
    monkeypatch.setenv("DVLA_API_KEY", "test-key")
    monkeypatch.setenv("DVLA_API_URL", "https://example.test/vehicles")
    captured = {}

    def urlopen(request, timeout):
        captured["url"] = request.full_url
        return _Response(200, json.dumps({"make": "VAUXHALL"}))

    monkeypatch.setattr(main.urllib.request, "urlopen", urlopen)
    response = client.post("/api/vehicle", json={"registration": "KY64ABC"})
    assert response.status_code == 200
    assert captured["url"] == "https://example.test/vehicles"
    assert response.json()["make"] == "VAUXHALL"
    assert response.json()["model"] == "Not supplied by DVLA"
    assert response.json()["model_supplied"] is False


def test_a_model_from_the_payload_is_kept(monkeypatch):
    monkeypatch.setenv("DVLA_API_KEY", "test-key")

    def urlopen(request, timeout):
        return _Response(200, json.dumps({"make": "FORD", "model": "FOCUS"}))

    monkeypatch.setattr(main.urllib.request, "urlopen", urlopen)
    response = client.post("/api/vehicle", json={"registration": "AB12CDE"})
    assert response.status_code == 200
    assert response.json()["model"] == "FOCUS"
    assert response.json()["model_supplied"] is True


def test_app_token_is_required_only_when_configured(monkeypatch):
    monkeypatch.setenv("DVLA_API_KEY", "test-key")
    monkeypatch.setenv("VEHICLE_APP_TOKEN", "app-secret")
    called = {"count": 0}

    def urlopen(request, timeout):
        called["count"] += 1
        return _Response(200, json.dumps({"make": "FORD", "model": "FOCUS"}))

    monkeypatch.setattr(main.urllib.request, "urlopen", urlopen)
    missing = client.post("/api/vehicle", json={"registration": "AB12CDE"})
    assert missing.status_code == 401
    assert "app-secret" not in missing.text
    assert called["count"] == 0

    wrong = client.post("/api/vehicle", json={"registration": "AB12CDE"}, headers={"X-App-Token": "nope"})
    assert wrong.status_code == 401
    assert called["count"] == 0

    allowed = client.post(
        "/api/vehicle",
        json={"registration": "AB12CDE"},
        headers={"Authorization": "Bearer app-secret"},
    )
    assert allowed.status_code == 200
    assert allowed.json()["make"] == "FORD"
    assert called["count"] == 1


def test_vehicle_lookup_is_rate_limited_per_ip(monkeypatch, caplog):
    monkeypatch.setenv("DVLA_API_KEY", "test-key")
    monkeypatch.setenv("VEHICLE_RATE_LIMIT", "2")
    monkeypatch.setenv("VEHICLE_RATE_WINDOW_SECONDS", "3600")
    main.clear_vehicle_rate_limits()
    called = {"count": 0}

    def urlopen(request, timeout):
        called["count"] += 1
        return _Response(200, json.dumps({"make": "FORD"}))

    monkeypatch.setattr(main.urllib.request, "urlopen", urlopen)
    headers = {"X-Forwarded-For": "203.0.113.50"}
    for _ in range(2):
        ok = client.post("/api/vehicle", json={"registration": "AB12CDE"}, headers=headers)
        assert ok.status_code == 200
    with caplog.at_level(logging.ERROR):
        limited = client.post("/api/vehicle", json={"registration": "AB12CDE"}, headers=headers)
    assert limited.status_code == 429
    assert "wait" in limited.json()["error"].lower()
    assert "AB12CDE" not in limited.text
    assert "AB12CDE" not in caplog.text
    assert called["count"] == 2


def test_cors_allows_only_configured_origins(monkeypatch):
    open_response = client.get("/api/codes", params={"q": "P0300"}, headers={"Origin": "https://evil.example"})
    assert open_response.headers.get("access-control-allow-origin") is None

    monkeypatch.setenv("CORS_ORIGINS", "*")
    wildcard = client.get("/api/codes", params={"q": "P0300"}, headers={"Origin": "https://evil.example"})
    assert wildcard.headers.get("access-control-allow-origin") is None

    monkeypatch.setenv("CORS_ORIGINS", "https://app.example, https://other.example")
    allowed = client.get("/api/codes", params={"q": "P0300"}, headers={"Origin": "https://app.example"})
    assert allowed.headers["access-control-allow-origin"] == "https://app.example"
    blocked = client.options(
        "/api/vehicle",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert blocked.headers.get("access-control-allow-origin") is None
    preflight = client.options(
        "/api/vehicle",
        headers={
            "Origin": "https://other.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert preflight.status_code == 204
    assert preflight.headers["access-control-allow-origin"] == "https://other.example"
