"""Turn one XML message into one flat, normalised dict.

This is the only module that knows the message format (documented in
docs/ARCHITECTURE.md). Everything downstream works on the normalised dict, so
supporting another source system means rewriting this file, not the KPIs.
"""
import re
from datetime import datetime

import pytz
from lxml import etree

from kpi_core import config

SITE_TZ = pytz.timezone(config.SITE_TIMEZONE)
CAR_PREFIX = "RC"

# First character of the ISO 6346 size code -> (TEU, size class)
_SIZE = {"2": (1.0, "20ft"), "4": (2.0, "40ft"), "L": (2.0, "45ft")}


# ---- Clock --------------------------------------------------------------------
def parse_utc(value):
    """Event time as aware UTC. Raises ValueError when it cannot be trusted.

    Wall-clock times that daylight saving makes ambiguous (or that never
    existed) are refused instead of guessed: a wrong guess is an error of one
    hour in a KPI measured in minutes."""
    if not value:
        raise ValueError("no event time")
    parsed = datetime.fromisoformat(value.strip())
    if parsed.tzinfo is None:
        try:
            parsed = SITE_TZ.localize(parsed, is_dst=None)
        except pytz.InvalidTimeError as exc:
            raise ValueError(f"ambiguous or non-existent local time {value}") from exc
    return parsed.astimezone(pytz.utc)


def to_local(ts):
    """Aware time -> naive site time, the form used by the dashboard tables."""
    return None if ts is None else ts.astimezone(SITE_TZ).replace(tzinfo=None)


def _optional_local(value):
    try:
        return to_local(parse_utc(value))
    except ValueError:
        return None


# ---- Small XML helpers ------------------------------------------------------------
_ROOT_TAG = re.compile(r"<\?xml[^>]*\?>\s*<([\w.-]+(?::[\w.-]+)?)")


def extract_xml(entry):
    """The XML document inside a log entry, or None.

    Loggers can append their own text after the message. Without trimming them the
    document is not well formed and its event would silently disappear."""
    start = entry.find("<?xml")
    if start == -1:
        return None
    xml = entry[start:].strip()
    match = _ROOT_TAG.match(xml)
    if not match:
        return xml
    close = f"</{match.group(1)}>"
    end = xml.rfind(close)
    if end != -1:
        return xml[:end + len(close)]
    end = xml.find("/>", match.end())
    if end != -1 and "<" not in xml[match.end():end]:
        return xml[:end + 2]
    return xml


def _child(parent, name):
    return None if parent is None else parent.find(f"{{{config.NAMESPACE}}}{name}")


def _children(parent, name):
    return parent.findall(f"{{{config.NAMESPACE}}}{name}")


def _attr(parent, child, attribute):
    element = _child(parent, child)
    return None if element is None else (element.get(attribute) or None)


def _text(parent, name):
    element = _child(parent, name)
    return (element.text or "").strip() or None if element is not None else None


def _number(value):
    return float(value) if value not in (None, "") else None


# ---- Positions --------------------------------------------------------------------
def format_position(element):
    """Yard slot -> 'YA/014/C/2'; railcar slot -> 'RC/WGN0101/1/A20/1'.

    A field the sender left out becomes '?', so a partial position stays
    visible and loses to a complete one when two copies are compared."""
    if element is None:
        return None
    if element.get("car"):
        return "/".join([CAR_PREFIX] + [element.get(k) or "?" for k in ("car", "well", "cell", "tier")])
    if element.get("area"):
        return "/".join(element.get(k) or "?" for k in ("area", "bay", "row", "tier"))
    return None


def car_of(location):
    """Railcar id of a railcar position, None for any other position."""
    if isinstance(location, str) and location.startswith(CAR_PREFIX + "/"):
        return location.split("/")[1]
    return None


def area_of(location):
    if isinstance(location, str) and not location.startswith(CAR_PREFIX + "/"):
        return location.split("/")[0]
    return None


def location_rank(location):
    """Sort key that prefers complete positions."""
    return ("?" not in location, location)


# ---- Type-specific details -----------------------------------------------------------
def _unit_details(root):
    unit = _child(root, "Unit")
    size_type = unit.get("sizeType")
    teu, size_class = _SIZE.get((size_type or " ")[0], (None, None))
    return {"size_type": size_type, "teu": teu, "size_class": size_class,
            "weight_kg": _number(unit.get("weightKg")), "height_mm": _number(unit.get("heightMm")),
            "direction": unit.get("direction"), "load_state": unit.get("load")}


def _job_details(root):
    steps = [{"step_id": s.get("id"), "step_type": s.get("type"),
              "unit_no": _attr(s, "Unit", "no"), "location": format_position(_child(s, "Position"))}
             for s in _children(root, "Step")]
    return {"steps": steps}


def _announcement(root):
    return {"visit_id": _attr(root, "Visit", "id"), "service": _attr(root, "Visit", "service"),
            "eta": _optional_local(_attr(root, "Visit", "eta")),
            "cars": [c.get("id") for c in _children(root, "Car")]}


def _placement(root):
    """Railcars placed on a track, with each slot's coordinate along it.

    slot = track origin + length and gap of every railcar ahead + offset of the
    slot inside its own railcar."""
    slots, cars = [], []
    start = _number(_attr(root, "Track", "originMm")) or 0.0
    for car in sorted(_children(root, "Car"), key=lambda c: int(c.get("seq") or 0)):
        cars.append(car.get("id"))
        for cell in _children(car, "Cell"):
            slots.append({"car_id": car.get("id"), "sequence": int(car.get("seq") or 0),
                          "well_id": cell.get("well"), "cell_id": cell.get("id"),
                          "track_mm": start + (_number(cell.get("centreMm")) or 0.0)})
        start += (_number(car.get("lengthMm")) or 0.0) + (_number(car.get("gapMm")) or 0.0)
    return {"visit_id": _attr(root, "Visit", "id"), "track_id": _attr(root, "Track", "id"),
            "planned_departure_ts": _optional_local(_attr(root, "Visit", "plannedDeparture")),
            "cars": cars, "slots": slots}


def _removal(root):
    # The sender does not name the visit; trains.py works it out from the cars.
    return {"track_id": _attr(root, "Track", "id"), "cars": [c.get("id") for c in _children(root, "Car")]}


_DETAILS = {
    "MoveOrdered": lambda r: {"order_id": _attr(r, "Move", "order"), "move_type": _attr(r, "Move", "kind"),
                              "flow": _attr(r, "Move", "flow")},
    "UnitReported": _unit_details,
    "JobIssued": _job_details,
    "CranePhaseChanged": lambda r: {"phase": _text(r, "Phase")},
    "CraneModeReported": lambda r: {"mode": _text(r, "Mode"), "available": _text(r, "Available") == "true"},
    "TrainAnnounced": _announcement,
    "ConsistPlaced": _placement,
    "ConsistRemoved": _removal,
    "UnitBlocked": lambda r: {"blocking_unit_no": _attr(r, "Blocker", "no")},
}


def parse(xml):
    """Normalise one message. Raises on malformed XML or a foreign namespace.

    A bad event time does not raise: the message is kept, with `at` empty and
    the reason in `time_error`, so it can be reported and still be linked."""
    root = etree.fromstring(xml.encode("utf-8"), etree.XMLParser(
        resolve_entities=False, no_network=True, recover=False))
    name = etree.QName(root)
    if name.namespace != config.NAMESPACE:
        raise ValueError(f"unknown namespace {name.namespace!r}")
    time_error = at = None
    try:
        at = parse_utc(root.get("at"))
    except ValueError as exc:
        time_error = str(exc)
    reported_crane = _attr(root, "Crane", "id")
    message = {
        "type": name.localname, "at": at, "at_raw": root.get("at"), "time_error": time_error,
        "source": root.get("source"),
        "move_id": _attr(root, "Move", "id"), "job_id": _attr(root, "Job", "id"),
        "unit_no": _attr(root, "Unit", "no"),
        "reported_crane_id": reported_crane, "crane_id": config.canonical_crane(reported_crane),
        "status": _text(root, "State"), "action": root.get("action"),
        "location": format_position(_child(root, "Position")),
    }
    details = _DETAILS.get(name.localname)
    if details:
        message.update(details(root))
    return message
