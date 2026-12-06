"""User-facing safety copy shared by the API and the fault-code page.

These sentences are labels, not measurements. They do not add a cost, a
probability, or a source the dataset does not contain.
"""

from __future__ import annotations

DISCLAIMER = (
    "Diagnostic information only. Have a qualified mechanic inspect the vehicle."
)
SAFETY_STOP = "Stop driving safely and get it checked."

# DVLA's Vehicle Enquiry Service does not return a model. A blank string is
# what the phone app was rendering; this label is the stand-in.
MODEL_NOT_SUPPLIED = "Not supplied by DVLA"


def _lower(value: object) -> str:
    return str(value or "").lower()


def needs_safety_stop(
    *,
    letter: str = "",
    description: str = "",
    warning_lamp: str = "",
    severity_text: str = "",
) -> bool:
    """True for airbag/SRS, brake/ABS and chassis codes, and overheating.

    Body (B) codes are not all airbags, so a B code is included only when the
    description or the warning lamp says it is a restraint system. Chassis (C)
    codes cover brakes, ABS and steering, so every C code is included.
    """
    code_letter = (letter or "").upper()[:1]
    lamp = _lower(warning_lamp)
    desc = _lower(description)
    severity = _lower(severity_text)
    if "airbag" in lamp or "abs light" in lamp:
        return True
    if any(word in desc for word in ("airbag", "srs", "pretensioner", "squib")):
        return True
    if "overheat" in desc or "overtemperature" in desc:
        return True
    if code_letter == "C":
        return True
    if "serious" in severity:
        return True
    return False


def safety_notice_text(
    *,
    letter: str = "",
    description: str = "",
    warning_lamp: str = "",
    severity_text: str = "",
) -> str | None:
    if needs_safety_stop(
        letter=letter,
        description=description,
        warning_lamp=warning_lamp,
        severity_text=severity_text,
    ):
        return SAFETY_STOP
    return None
