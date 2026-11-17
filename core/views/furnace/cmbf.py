"""CMBF furnace dashboard and telemetry API."""

from datetime import date, datetime, time, timedelta, timezone
from numbers import Real

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine
from core.utility.shift_utils import get_active_shifts

TOPIC_PATTERN = r"^.*?/furnace/cmbf{machine}$"
IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_SHIFTS = (
    {"name": "Shift 1", "start_time": "08:00", "end_time": "16:00"},
    {"name": "Shift 2", "start_time": "16:00", "end_time": "00:00"},
    {"name": "Shift 3", "start_time": "00:00", "end_time": "08:00"},
)
COLLECTION_NAMES = ("cmbf_data", "mqtt_data", "opcua_data", "telemetry")
TREND_TAGS = (
    "HF.Z1PV",
    "HF.Z2PV",
    "HF.Z3PV",
    "HF.Z4PV",
    "HF1.Z1PV",
    "HF1.Z2PV",
    "HF1.Z3PV",
    "TF.Z1PV",
    "TF.Z2PV",
    "TF.Z3PV",
)
TREND_FIELDS_BY_SECTION = {
    section: tuple(
        tag.split(".", 1)[1] for tag in TREND_TAGS if tag.startswith(f"{section}.")
    )
    for section in ("HF", "HF1", "TF")
}
LEGACY_SHIFT_KEYS = {"A": "1", "B": "2", "C": "3"}


def cmbf_dashboard(request):
    """Render CMBF monitoring dashboard."""
    return render(
        request,
        "Furnace/cmbf.html",
        {
            "plant_code": (request.session.get("plant_code") or "").strip(),
            "plant_name": (request.session.get("plant_name") or "").strip(),
        },
    )


def _collection(db, topic_pattern):
    """Find collection that contains requested CMBF topic."""
    names = set(db.list_collection_names())
    for name in COLLECTION_NAMES:
        if name in names and db[name].find_one(
            {"topic": {"$regex": topic_pattern, "$options": "i"}},
            {"_id": 1},
        ):
            return db[name]
    for name in COLLECTION_NAMES:
        if name in names:
            return db[name]
    return db["cmbf_data"]


def _timestamp(value):
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, Real):
        seconds = value / 1000 if abs(value) >= 100000000000 else value
        parsed = datetime.fromtimestamp(seconds, tz=timezone.utc)
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.isoformat()


def _shift_windows(selected_date, shifts):
    """Return configured shift windows and their filter keys for one date."""
    first_start = time.fromisoformat(shifts[0]["start_time"])
    result = []
    for index, shift in enumerate(shifts, start=1):
        start_time = time.fromisoformat(shift["start_time"])
        end_time = time.fromisoformat(shift["end_time"])
        start_date = selected_date + timedelta(days=start_time < first_start)
        start = datetime.combine(start_date, start_time, tzinfo=IST)
        end_date = start_date + timedelta(days=end_time <= start_time)
        end = datetime.combine(end_date, end_time, tzinfo=IST)
        result.append(
            {
                "value": str(index),
                "name": shift["name"],
                "start": start.isoformat(),
                "end": end.isoformat(),
            }
        )
    return result


def _current_shift_info(shifts):
    """Find active shift and production date using configured shift windows."""
    now = datetime.now(IST)
    today = now.date()
    for selected_date in (today - timedelta(days=1), today):
        for shift in _shift_windows(selected_date, shifts):
            start = datetime.fromisoformat(shift["start"])
            end = datetime.fromisoformat(shift["end"])
            if start <= now < end:
                return {"date": selected_date.isoformat(), "value": shift["value"]}
    return None


def _window_for_request(request, shifts):
    """Resolve selected shift or full production day using configured shifts."""
    date_value = (request.GET.get("date") or "").strip()
    shift = (request.GET.get("shift") or "1").strip().upper()
    shift = LEGACY_SHIFT_KEYS.get(shift, shift)
    full_day = request.GET.get("full_day") in {"1", "true", "yes"}
    if not date_value:
        error = "Date is required for full-day filter." if full_day else None
        return None, None, [], error
    try:
        selected_date = date.fromisoformat(date_value)
    except ValueError:
        return None, None, [], "Date must use YYYY-MM-DD format."

    windows = _shift_windows(selected_date, shifts)
    if full_day:
        if len(windows) < 3:
            return None, None, windows, "Full day requires three configured shifts."
        return (
            datetime.fromisoformat(windows[0]["start"]),
            datetime.fromisoformat(windows[2]["end"]),
            windows,
            None,
        )
    try:
        selected = windows[int(shift) - 1]
    except (ValueError, IndexError):
        return None, None, windows, "Select a valid shift."
    return (
        datetime.fromisoformat(selected["start"]),
        datetime.fromisoformat(selected["end"]),
        windows,
        None,
    )


def _window_query(start, end):
    """Build timestamp predicates for ISO and epoch-based MQTT snapshots."""
    return {
        "$or": [
            {
                "message.timestamp_ist": {
                    "$gte": start.isoformat(),
                    "$lt": end.isoformat(),
                }
            },
            {
                "message.timestamp": {
                    "$gte": start.timestamp(),
                    "$lt": end.timestamp(),
                }
            },
        ]
    }


def _read_sections(message):
    tables = message.get("tables")
    if not isinstance(tables, dict):
        return {}

    snapshot_timestamp = _timestamp(
        message.get("timestamp_ist") or message.get("timestamp")
    )
    snapshot_datetime = (
        datetime.fromisoformat(snapshot_timestamp) if snapshot_timestamp else None
    )
    if snapshot_datetime:
        snapshot_datetime = snapshot_datetime.astimezone(IST)

    sections = {}
    for name, table in tables.items():
        if not isinstance(table, dict):
            continue
        tags = table.get("tags")
        table_timestamp = _timestamp(
            table.get("timestamp_ist") or table.get("timestamp")
        )
        table_datetime = (
            datetime.fromisoformat(table_timestamp) if table_timestamp else None
        )
        display_datetime = snapshot_datetime or table_datetime
        sections[name] = {
            "date": (
                display_datetime.strftime("%d-%b-%y")
                if display_datetime
                else table.get("date")
            ),
            "time": (
                display_datetime.strftime("%H:%M")
                if display_datetime
                else table.get("time")
            ),
            "timestamp_ist": snapshot_timestamp or table_timestamp,
            "tags": tags if isinstance(tags, dict) else {},
        }
    return sections


def _append_section_trends(section, table, snapshot, trends, window):
    tags = table.get("tags")
    if not isinstance(tags, dict):
        return
    stamp = _timestamp(snapshot.get("timestamp_ist") or snapshot.get("timestamp"))
    start, end = window
    point_time = datetime.fromisoformat(stamp) if stamp else None
    if start and end and (point_time is None or not start <= point_time < end):
        return
    for field in TREND_FIELDS_BY_SECTION.get(section, ()):
        value = tags.get(field)
        if isinstance(value, Real) and stamp:
            trends[f"{section}.{field}"].append(
                {"timestamp": stamp, "value": float(value)}
            )


def _append_trend_points(documents, trends, window):
    for document in reversed(documents):
        snapshot = document.get("message")
        if not isinstance(snapshot, dict):
            continue
        tables = snapshot.get("tables")
        if not isinstance(tables, dict):
            continue
        for name in tables:
            table = tables[name]
            if not isinstance(table, dict):
                continue
            _append_section_trends(name, table, snapshot, trends, window)


def _dashboard_payload(
    documents, machine="1", filtered=False, window=None, shifts=None
):
    latest = documents[0] if documents else {}
    message = latest.get("message")
    if not isinstance(message, dict):
        message = {}
    start, end = window or (None, None)
    message_timestamp = _timestamp(
        message.get("timestamp_ist") or message.get("timestamp")
    )
    message_time = (
        datetime.fromisoformat(message_timestamp) if message_timestamp else None
    )
    outside_window = bool(
        filtered
        and documents
        and (message_time is None or not start <= message_time < end)
    )
    trends = {name: [] for name in TREND_TAGS}
    _append_trend_points(documents, trends, (start, end))
    return {
        "topic": latest.get("topic", f"furnace/cmbf{machine}"),
        "machine": machine,
        "server": message.get("server", ""),
        "timestamp_ist": message_timestamp,
        "sections": _read_sections(message),
        "trends": trends,
        "filtered": filtered,
        "snapshot_outside_window": outside_window,
        "window": {
            "start": start.isoformat() if start else None,
            "end": end.isoformat() if end else None,
        },
        "shift_options": shifts or [],
    }


def _read_documents(db, pattern, query, filtered):
    """Read current snapshots or latest snapshot when filtered window is empty."""
    collection = _collection(db, pattern)
    limit = 2000 if filtered else 120
    documents = list(
        collection.find(query, {"_id": 0, "topic": 1, "message": 1})
        .sort("message.timestamp_ist", -1)
        .limit(limit)
    )
    if filtered and not documents:
        documents = list(
            collection.find(
                {"topic": {"$regex": pattern, "$options": "i"}},
                {"_id": 0, "topic": 1, "message": 1},
            )
            .sort("message.timestamp_ist", -1)
            .limit(1)
        )
    return documents


@require_GET
def cmbf_data(request):
    """Return live or filtered CMBF snapshot and temperature trends."""
    plant_code = (request.session.get("plant_code") or "").strip()
    if not plant_code:
        return JsonResponse({"error": "Select a plant first."}, status=400)

    machine = (request.GET.get("machine") or "1").strip()
    if machine not in {"1", "2", "3"}:
        return JsonResponse({"error": "Furnace must be 1, 2, or 3."}, status=400)

    try:
        db = get_db_connection_machine(plant_code)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)
    configured_shifts = get_active_shifts(plant_code, db=db)[:3] or list(DEFAULT_SHIFTS)
    start, end, shift_options, error = _window_for_request(request, configured_shifts)
    if error:
        return JsonResponse({"error": error}, status=400)

    pattern = TOPIC_PATTERN.format(machine=machine)
    query = {"topic": {"$regex": pattern, "$options": "i"}}
    filtered = start is not None and end is not None
    if filtered:
        if end <= start:
            payload = _dashboard_payload(
                [],
                machine,
                filtered=True,
                window=(start, end),
                shifts=shift_options,
            )
            payload["plant_code"] = plant_code
            payload["current_shift"] = _current_shift_info(configured_shifts)
            return JsonResponse(payload)
        query.update(_window_query(start, end))

    documents = _read_documents(db, pattern, query, filtered)
    payload = _dashboard_payload(
        documents,
        machine,
        filtered=filtered,
        window=(start, end),
        shifts=shift_options,
    )
    payload["plant_code"] = plant_code
    payload["current_shift"] = _current_shift_info(configured_shifts)
    return JsonResponse(payload)
