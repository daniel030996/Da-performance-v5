"""Fault-code lookup, API and the existing symptom diagnosis."""

from fastapi.testclient import TestClient

from obd_codes.db import COLUMNS, get_conn
from obd_codes.lookup import (
    extract_codes,
    make_group,
    normalise_code,
    search,
    serialise_entry,
)
from main import app

client = TestClient(app)


def test_normalise_letter_o_spaces_and_vag_digits():
    assert normalise_code("PO420") == "P0420"
    assert normalise_code("po420") == "P0420"
    assert normalise_code("P0 420") == "P0420"
    assert normalise_code("p-0420") == "P0420"
    assert normalise_code("00532") == "VAG00532"
    assert normalise_code("VAG 00532") == "VAG00532"
    assert normalise_code("boost pressure") is None


def test_make_aliases_match_the_reference_lookup():
    assert make_group("audi") == "VW_GROUP"
    assert make_group("skoda") == "VW_GROUP"
    assert make_group("seat") == "VW_GROUP"
    assert make_group("vauxhall") == "VAUXHALL_OPEL"
    assert make_group("land rover") == "JLR"
    assert make_group("mercedes-benz") == "MERCEDES"
    assert make_group("alfa romeo") == "FIAT"


def test_database_ships_only_licensed_rows():
    count = get_conn().execute("SELECT count(*) FROM codes").fetchone()[0]
    assert count == 23808
    forbidden = get_conn().execute(
        """
        SELECT count(*) FROM codes WHERE
            source_urls LIKE '%carparts.com%'
            OR source_urls LIKE '%opendtc.net%'
            OR source_urls LIKE '%Automotive-9%'
            OR source_urls LIKE '%python-OBD%'
            OR source_urls LIKE '%scribd.com%'
            OR source_urls LIKE '%obdcodeslist.com/code/%'
            OR description_source IN ('auto9', 'pyobd', 'opendtc', 'carparts', 'ocl_pg')
            OR alt_descriptions LIKE '%"pyobd"%'
            OR alt_descriptions LIKE '%"auto9"%'
            OR meaning != '' OR causes != '' OR symptoms != ''
            OR diagnosis != '' OR fixes != '' OR severity != '' OR drive_advice != ''
        """
    ).fetchone()[0]
    assert forbidden == 0


def test_p0300_keeps_the_licensed_description_only():
    result = search("P0300")
    assert result["normalised_code"] == "P0300"
    assert len(result["entries"]) == 1
    entry = result["entries"][0]
    assert entry["make"] == "GENERIC"
    assert "Misfire" in entry["description"]
    assert entry["warning_lamp"] == "Check Engine Light"
    for key in ("meaning", "causes", "symptoms", "diagnosis", "fixes", "severity", "drive_advice"):
        assert entry["fields"][key]["available"] is False, key
    urls = " ".join(entry["source_urls"])
    assert "obdcodeslist.com/code-data.html" in urls
    assert "carparts.com" not in urls
    assert "opendtc.net" not in urls
    assert result["disclaimer"].startswith("Diagnostic information only")
    assert result["safety_notice"] is None
    assert result["attribution"]["required_notice"].startswith("Code data from OBD Codes List")


def test_p0420_and_mistyped_po420():
    result = search("po420")
    assert result["normalised_code"] == "P0420"
    entry = result["entries"][0]
    assert "Catalyst" in entry["description"]
    assert entry["fields"]["meaning"]["available"] is False
    assert entry["fields"]["causes"]["available"] is False
    assert entry["fields"]["diagnosis"]["available"] is False
    assert entry["fields"]["fixes"]["available"] is False
    assert entry["fields"]["severity"]["available"] is False
    assert entry["fields"]["drive_advice"]["available"] is False


def test_ford_manufacturer_code_and_unfiltered_warning():
    ford = search("P1000", make="ford")
    assert ford["make_group"] == "FORD"
    selected = next(entry for entry in ford["entries"] if entry["make"] == "FORD")
    assert selected["relation"] == "selected"
    assert "Readiness" in selected["description"]
    assert selected["guidance_available"] is False

    wide = search("P1000")
    assert wide["warning"]
    assert "differs by make" in wide["warning"]
    assert len(wide["entries"]) > 1


def test_vag_five_digit_code_is_recognised_but_not_in_the_licensed_data():
    result = search("00532", make="vw")
    assert result["normalised_code"] == "VAG00532"
    assert result["entries"] == []
    assert result["message"]
    assert "VAG00532" in result["message"]


def test_jlr_also_returns_the_related_ford_list():
    result = search("P1000", make="jaguar")
    by_make = {entry["make"]: entry["relation"] for entry in result["entries"]}
    assert by_make["JLR"] == "selected"
    assert by_make["FORD"] == "related"
    assert by_make["GENERIC"] == "generic"


def test_keyword_search_leads_with_the_generic_code():
    misfire = search("misfire")
    assert misfire["mode"] == "keyword"
    assert misfire["matches"][0]["code"] == "P0300"
    assert misfire["matches"][0]["make"] == "GENERIC"
    catalyst = search("catalyst")
    assert catalyst["matches"][0]["code"] == "P0420"
    ford = search("random misfire", make="Ford")
    assert all(match["make"] in {"FORD", "GENERIC"} for match in ford["matches"])
    assert ford["matches"][0]["code"] == "P0300"


def test_original_language_note_is_flagged():
    french = search("B1417", make="honda")
    assert french["entries"] == []
    flagged = search("P1510", make="peugeot")
    entry = next(item for item in flagged["entries"] if item["make"] == "PEUGEOT_CITROEN")
    assert entry["original_language"] is True
    assert "original language" in entry["notes"].lower()


def test_unverified_wording_is_flagged_when_a_source_says_so():
    row = {column: "" for column in COLUMNS}
    row.update(
        {
            "code": "P0000",
            "letter": "P",
            "system": "Powertrain",
            "scope": "generic",
            "make": "GENERIC",
            "description": "Example",
            "description_source": "ocl_csv",
            "causes": "Loose connector",
            "causes_source": "ocl_pg: https://obdcodeslist.com/code/P0000.html",
            "notes": "No source recorded. unverified: written from the code definition alone",
            "source_urls": "[]",
        }
    )
    entry = serialise_entry(row, "generic")
    assert entry["notes_unverified"] is True
    row["causes"] = "unverified: written from the code definition alone\nLoose connector"
    flagged = serialise_entry(row, "generic")
    assert flagged["fields"]["causes"]["unverified"] is True
    assert "causes" in flagged["unverified_fields"]


def test_extract_codes_from_a_sentence_and_a_vag_make():
    assert extract_codes("The light came on with PO420") == ["P0420"]
    assert extract_codes("00532", make="Audi") == ["VAG00532"]
    assert extract_codes("mileage 00532", make="Ford") == []
    assert extract_codes("fault 00532 on the scan tool", make="Skoda") == ["VAG00532"]


def test_api_returns_p0300_p0420_and_a_make_code():
    p0300 = client.get("/api/codes", params={"q": "P0300"}).json()
    assert p0300["entries"][0]["fields"]["meaning"]["available"] is False
    assert p0300["entries"][0]["fields"]["fixes"]["available"] is False
    assert "Misfire" in p0300["entries"][0]["description"]
    assert p0300["disclaimer"].startswith("Diagnostic information only")

    p0420 = client.get("/api/codes/P0420").json()
    assert p0420["normalised_code"] == "P0420"
    assert "Catalyst" in p0420["entries"][0]["description"]
    assert p0420["entries"][0]["fields"]["meaning"]["available"] is False

    ford = client.get("/api/codes", params={"q": "P1000", "make": "ford"}).json()
    selected = next(entry for entry in ford["entries"] if entry["make"] == "FORD")
    assert "Readiness" in selected["description"]
    assert ford["attribution"]["odbl_notice"]
    assert "ODbL" in ford["attribution"]["odbl_notice"]
    assert "MIT" in ford["attribution"]["mit_notice"]


def test_pages_and_general_symptom_guidance():
    html = client.get("/codes")
    assert html.status_code == 200
    assert "Code data from OBD Codes List, https://obdcodeslist.com/code-data.html" in html.text
    assert "Diagnostic information only. Have a qualified mechanic inspect the vehicle." in html.text
    assert "stop driving safely" in html.text.lower()
    assert "ODbL" in html.text
    assert "MIT" in html.text
    assert "carparts.com" not in html.text.lower()
    assert "python-OBD" not in html.text
    assert "Automotive-9" not in html.text

    browser = client.get("/", headers={"accept": "text/html"})
    assert "Fault codes" in browser.text
    health = client.get("/")
    assert health.json()["status"] == "DA PERFORMANCE backend running"
    assert health.json()["fault_code_rows"] == 23808
    assert health.json()["disclaimer"].startswith("Diagnostic information only")

    grind = client.post("/diagnose", json={"problem": "grinding on full lock", "vehicle": {"make": "Ford", "model": "Focus"}})
    body = grind.json()
    assert "CV joint" in body["summary"]
    assert body["guidance_label"] == "General guidance"
    assert body["severity"] == "unknown"
    assert body["estimated_cost_min"] is None
    assert body["estimated_cost_max"] is None
    assert body["sources"] == []
    assert body["safety_notice"] is None
    assert body["disclaimer"].startswith("Diagnostic information only")
    assert all(item["likelihood"] is None for item in body["likely_causes"])
    assert "fault_code" not in body
    rendered = grind.text.lower()
    assert "£" not in grind.text
    assert "owner forums" not in rendered
    assert "technical guides" not in rendered
    assert "%" not in grind.text

    overheat = client.post("/diagnose", json={"problem": "overheating", "vehicle": {"make": "VW", "model": "Golf"}}).json()
    assert overheat["severity"] == "high"
    assert overheat["guidance_label"] == "General guidance"
    assert "thermostat" in overheat["summary"].lower()
    assert overheat["estimated_cost_min"] is None
    assert overheat["sources"] == []
    assert overheat["safety_notice"] == "Stop driving safely and get it checked."
    assert overheat["disclaimer"].startswith("Diagnostic information only")


def test_diagnose_uses_the_dataset_for_a_fault_code():
    p0300 = client.post(
        "/diagnose",
        json={"problem": "P0300", "vehicle": {"make": "Audi", "model": "A4"}},
    ).json()
    assert "misfir" in p0300["summary"].lower()
    assert p0300["severity"] == "unknown"
    assert p0300["estimated_cost_min"] is None
    assert p0300["estimated_cost_max"] is None
    assert p0300["fault_code"]["normalised_code"] == "P0300"
    assert p0300["guidance_label"] == "Fault-code record"
    assert p0300["disclaimer"].startswith("Diagnostic information only")
    assert p0300["safety_notice"] is None
    assert any("obdcodeslist.com/code-data.html" in (source.get("url") or "") for source in p0300["sources"])
    assert p0300["sources"][0]["snippet"].startswith("Code data from OBD Codes List")
    assert all("carparts" not in (source.get("url") or "") for source in p0300["sources"])
    assert any("not available" in item["description"].lower() for item in p0300["likely_causes"])

    mistyped = client.post("/diagnose", json={"problem": "po420", "vehicle": {"make": "Ford"}}).json()
    assert mistyped["fault_code"]["normalised_code"] == "P0420"
    assert "catalyst" in mistyped["summary"].lower()

    ford = client.post("/diagnose", json={"problem": "P1000", "vehicle": {"make": "Ford", "model": "Focus"}}).json()
    assert "Readiness" in ford["summary"]
    selected = next(entry for entry in ford["fault_code"]["entries"] if entry["make"] == "FORD")
    assert selected["relation"] == "selected"


def test_safety_notice_for_airbag_and_chassis_codes():
    airbag = client.post("/diagnose", json={"problem": "B0001", "vehicle": {"make": "Ford"}}).json()
    assert airbag["severity"] == "unknown"
    assert airbag["safety_notice"] == "Stop driving safely and get it checked."
    assert airbag["fault_code"]["entries"][0]["warning_lamp"] == "Airbag Light"

    battery = search("B1317")
    assert battery["entries"][0]["description"] == "Battery Voltage High"
    assert battery["entries"][0]["safety_notice"] is None

    chassis = search("C1200")
    assert chassis["entries"][0]["letter"] == "C"
    assert chassis["safety_notice"] == "Stop driving safely and get it checked."


def test_attribution_endpoint_lists_only_licensed_sources():
    for path in ("/api/attribution", "/api/sources"):
        body = client.get(path).json()
        notice = body["attribution"]["required_notice"]
        assert notice.startswith("Code data from OBD Codes List")
        ids = {source["id"] for source in body["attribution"]["sources"]}
        assert ids == {"ocl_csv", "wal33d", "autodiag"}
        assert "ODbL" in body["attribution"]["odbl_notice"]
        assert "MIT" in body["attribution"]["mit_notice"]
        assert body["disclaimer"].startswith("Diagnostic information only")


def test_language_filter_drops_non_english_and_keeps_english_words():
    from obd_codes.licensing import language_class

    assert language_class("Alimentation du relais du démarreur : Voltage too low", "") == "drop"
    assert language_class("电池电压", "") == "drop"
    assert language_class("Snímač teploty", "") == "drop"
    assert language_class("Driver Seat Belt Tension Sensor", "") == "ok"
    assert language_class("Aux Heater Overheat Fault", "") == "ok"
    assert language_class("TPMS Sensor Pressure Range Bit Incorrect State", "") == "ok"
    assert (
        language_class(
            "plain English",
            "description is in the source's original language (not English); no English wording found",
        )
        == "drop"
    )


def test_api_docs_can_be_disabled(monkeypatch):
    import main
    from fastapi.testclient import TestClient

    assert client.get("/docs").status_code == 200
    monkeypatch.setenv("ENABLE_API_DOCS", "0")
    hidden = TestClient(main.create_app())
    assert hidden.get("/docs").status_code == 404
    assert hidden.get("/redoc").status_code == 404
    assert hidden.get("/openapi.json").status_code == 404
