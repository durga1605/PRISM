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
        "cmbf.html",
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
    selected_date = now.date() + timedelta(days=now.time() >= time(23, 46))
    business_start, business_end = _business_day_window(selected_date)
    for index, shift in enumerate(shifts, start=1):
        ranges = _shift_ranges(
            selected_date, index, shifts, business_start, business_end
        )
        if any(start <= now < end for start, end in ranges):
            return {"date": selected_date.isoformat(), "value": str(index)}
    return None


def _business_day_window(selected_date):
    """Return the production day from 23:46 IST on the previous date."""
    end = datetime.combine(selected_date, time(23, 46), tzinfo=IST)
    return end - timedelta(days=1), end


def _shift_ranges(selected_date, shift_index, shifts, business_start, business_end):
    """Return this configured shift's intervals clipped to the business day."""
    shift = shifts[shift_index - 1]
    start_time = time.fromisoformat(shift["start_time"])
    end_time = time.fromisoformat(shift["end_time"])
    ranges = []
    for shift_date in (selected_date - timedelta(days=1), selected_date):
        start = datetime.combine(shift_date, start_time, tzinfo=IST)
        end_date = shift_date + timedelta(days=end_time <= start_time)
        end = datetime.combine(end_date, end_time, tzinfo=IST)
        clipped_start = max(start, business_start)
        clipped_end = min(end, business_end)
        if clipped_start < clipped_end:
            ranges.append((clipped_start, clipped_end))
    return ranges


def _window_for_request(request, shifts):
    """Resolve selected shift or full production day using configured shifts."""
    date_value = (request.GET.get("date") or "").strip()
    shift = (request.GET.get("shift") or "1").strip().upper()
    shift = LEGACY_SHIFT_KEYS.get(shift, shift)
    full_day = request.GET.get("full_day") in {"1", "true", "yes"}
    if not date_value:
        error = "Date is required for full-day filter." if full_day else None
        return None, None, [], error, []
    try:
        selected_date = date.fromisoformat(date_value)
    except ValueError:
        return None, None, [], "Date must use YYYY-MM-DD format.", []

    windows = _shift_windows(selected_date, shifts)
    business_start, business_end = _business_day_window(selected_date)
    if full_day:
        if len(shifts) < 3:
            return None, None, windows, "Full day requires three configured shifts.", []
        return (
            business_start,
            business_end,
            windows,
            None,
            [(business_start, business_end)],
        )
    try:
        shift_index = int(shift)
        if shift_index < 1 or shift_index > len(shifts):
            raise IndexError
    except (ValueError, IndexError):
        return None, None, windows, "Select a valid shift.", []
    return (
        business_start,
        business_end,
        windows,
        None,
        _shift_ranges(selected_date, shift_index, shifts, business_start, business_end),
    )


def _window_query(ranges):
    """Build timestamp predicates using record-level IST timestamps."""
    return {
        "$or": [
            {
                "message.timestamp_ist": {
                    "$gte": start.isoformat(),
                    "$lt": end.isoformat(),
                }
            }
            for start, end in ranges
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


def _append_section_trends(section, table, snapshot, trends, ranges):
    tags = table.get("tags")
    if not isinstance(tags, dict):
        return
    stamp = _timestamp(
        snapshot.get("timestamp_ist")
        or (snapshot.get("timestamp") if ranges is None else None)
    )
    if not stamp:
        return
    point_time = datetime.fromisoformat(stamp)
    if ranges is not None and not any(
        start <= point_time < end for start, end in ranges
    ):
        return
    for field in TREND_FIELDS_BY_SECTION.get(section, ()):
        value = tags.get(field)
        if isinstance(value, Real) and not isinstance(value, bool):
            trends[f"{section}.{field}"].append(
                {"timestamp": stamp, "value": float(value)}
            )


def _append_trend_points(documents, trends, ranges):
    for document in reversed(documents):
        snapshot = document.get("message")
        if not isinstance(snapshot, dict):
            continue
        tables = snapshot.get("tables")
        if not isinstance(tables, dict):
            continue
        for name, table in tables.items():
            if isinstance(table, dict):
                _append_section_trends(name, table, snapshot, trends, ranges)


def _dashboard_payload(
    documents, machine="1", filtered=False, window=None, shifts=None, ranges=None
):
    latest = documents[0] if documents else {}
    message = latest.get("message")
    if not isinstance(message, dict):
        message = {}
    start, end = window or (None, None)
    message_timestamp = _timestamp(
        message.get("timestamp_ist")
        or (message.get("timestamp") if not filtered else None)
    )
    message_time = (
        datetime.fromisoformat(message_timestamp) if message_timestamp else None
    )
    included_in_ranges = (
        any(
            range_start <= message_time < range_end
            for range_start, range_end in (ranges or [])
        )
        if message_time
        else False
    )
    outside_window = bool(filtered and documents and not included_in_ranges)
    trends = {name: [] for name in TREND_TAGS}
    _append_trend_points(documents, trends, ranges if filtered else None)
    for points in trends.values():
        points.sort(key=lambda point: datetime.fromisoformat(point["timestamp"]))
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
    """Read historical CMBF records or current snapshots."""
    collection = db["cmbf_data"] if filtered else _collection(db, pattern)
    cursor = collection.find(query, {"_id": 0, "topic": 1, "message": 1}).sort(
        "message.timestamp_ist", -1
    )
    if not filtered:
        cursor = cursor.limit(120)
    return list(cursor)


@require_GET
def cmbf_data(request):
    """Return live or filtered CMBF snapshot and temperature trends."""
    plant_code = (request.session.get("plant_code") or "").strip()
    if not plant_code:
        return JsonResponse({"error": "Select a plant first."}, status=400)

    machine = (request.GET.get("machine") or "1").strip()
    if machine not in {"1", "2", "3"}:
        return JsonResponse({"error": "Furnace must be 1, 2, or 3."}, status=400)

    pattern = TOPIC_PATTERN.format(machine=machine)
    try:
        db = get_db_connection_machine(plant_code)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    active_shifts = get_active_shifts(plant_code, db=db)[:3]
    configured_shifts = active_shifts or list(DEFAULT_SHIFTS)
    start, end, shift_options, error, ranges = _window_for_request(
        request, configured_shifts
    )
    if error:
        return JsonResponse({"error": error}, status=400)

    query = {"topic": {"$regex": pattern, "$options": "i"}}
    filtered = start is not None and end is not None
    if filtered:
        if not ranges:
            payload = _dashboard_payload(
                [],
                machine,
                filtered=True,
                window=(start, end),
                shifts=shift_options,
                ranges=ranges,
            )
            payload["plant_code"] = plant_code
            payload["current_shift"] = _current_shift_info(configured_shifts)
            return JsonResponse(payload)
        query.update(_window_query(ranges))

    documents = _read_documents(db, pattern, query, filtered)
    payload = _dashboard_payload(
        documents,
        machine,
        filtered=filtered,
        window=(start, end),
        shifts=shift_options,
        ranges=ranges if filtered else None,
    )
    payload["plant_code"] = plant_code
    payload["current_shift"] = _current_shift_info(configured_shifts)
    return JsonResponse(payload)
