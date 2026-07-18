"""Furnace Data Logger Report views (`core.views.furnace.furnace_report`)."""

import io
import json
import re
from datetime import datetime, time, timedelta, timezone

from bson import ObjectId
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

try:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import (
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )
except ImportError:
    colors = None
    landscape = letter = getSampleStyleSheet = None
    Paragraph = SimpleDocTemplate = Spacer = Table = TableStyle = None

from core.mongo_connection import get_db_connection_machine
from core.plants import PLANT_NAMES, get_plant_display
from core.views.mainviews import mongo_login_required, resolve_plant_code

IST = timezone(timedelta(hours=5, minutes=30))
DEFAULT_PAGE_SIZE = 50
MAX_EXPORT_ROWS = 5000
MAX_FETCH_DOCS = 2500
QUERY_MAX_TIME_MS = 20000

FURNACE_FALLBACK_NUMBERS = (1, 2, 3)

PERIOD_CHOICES = ("hour", "day", "week", "month")

_TAG_SQF_RE = re.compile(r"^SQF(\d+)_", re.I)
_SCANNED_SQF_RE = re.compile(r"^SQF[-_]?(\d+)", re.I)


def _parse_date(value):
    """Parse YYYY-MM-DD to date."""
    if not value:
        return None
    try:
        return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _parse_timestamp(value, source_is_ist=False):
    """Normalize Mongo / epoch timestamps to timezone-aware datetime."""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST if source_is_ist else timezone.utc)
        return dt
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, tz=timezone.utc)
    if isinstance(value, str):
        cleaned = value.strip()
        if cleaned.endswith("Z"):
            cleaned = cleaned[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(cleaned)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=IST if source_is_ist else timezone.utc)
            return dt
        except ValueError:
            return None
    return None


def _doc_timestamp_ist(doc):
    """Resolve row timestamp in IST (primary filter field)."""
    for key, ist in (("timestamp_ist", True), ("timestamp", False)):
        ts = _parse_timestamp(doc.get(key), source_is_ist=ist)
        if ts:
            return ts.astimezone(IST)
    msg = doc.get("message")
    if isinstance(msg, dict):
        for key, ist in (("timestamp_ist", True), ("timestamp", False)):
            ts = _parse_timestamp(msg.get(key), source_is_ist=ist)
            if ts:
                return ts.astimezone(IST)
    return None


def _format_timestamp_display(dt):
    """Display format: DD-MM-YYYY HH:MM AM/PM."""
    if not dt:
        return "-"
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=IST)
    else:
        dt = dt.astimezone(IST)
    return dt.strftime("%d-%m-%Y %I:%M %p")


def _resolve_period_range(selected_date, period, hour_value=None):
    """
    Build IST [start, end) window from date + period.
    hour_value: 0-23 when period is hour.
    """
    if not selected_date:
        selected_date = datetime.now(IST).date()

    period = (period or "day").lower()
    if period not in PERIOD_CHOICES:
        period = "day"

    if period == "hour":
        hour = 0
        if hour_value is not None and str(hour_value).strip().isdigit():
            hour = max(0, min(23, int(hour_value)))
        start = datetime.combine(selected_date, time(hour, 0, 0), tzinfo=IST)
        end = start + timedelta(hours=1)
        return start, end

    if period == "day":
        start = datetime.combine(selected_date, time(0, 0, 0), tzinfo=IST)
        end = start + timedelta(days=1)
        return start, end

    if period == "week":
        start = datetime.combine(selected_date, time(0, 0, 0), tzinfo=IST)
        start = start - timedelta(days=start.weekday())
        end = start + timedelta(days=7)
        return start, end

    # month
    start = datetime.combine(selected_date.replace(day=1), time(0, 0, 0), tzinfo=IST)
    if start.month == 12:
        end = datetime(start.year + 1, 1, 1, tzinfo=IST)
    else:
        end = datetime(start.year, start.month + 1, 1, tzinfo=IST)
    return start, end


def _normalize_furnace_number(value):
    """Return SQF furnace number or None for ALL."""
    raw = (value or "ALL").strip().upper()
    if raw in ("ALL", ""):
        return None
    if raw.startswith("SQF"):
        match = re.search(r"(\d+)", raw)
        return int(match.group(1)) if match else None
    match = re.search(r"(\d+)", raw)
    if not match:
        return None
    number = int(match.group(1))
    return number if number > 0 else None


def _furnace_label(number):
    return f"SQF {number}" if number else "All"


def _sqf_number_from_topic(topic):
    if not topic:
        return None
    match = re.search(r"SQF[-_]?(\d+)", str(topic), re.I)
    return int(match.group(1)) if match else None


def _discover_sqf_furnaces(db):
    """
    Discover SQF units from sqf_data topics/tags and heat_treatment scanned_machine.
    """
    numbers = set()
    sqf_col = _get_sqf_collection(db)

    try:
        topics = sqf_col.distinct(
            "topic",
            {"topic": {"$regex": r"factory/opcua/SQF", "$options": "i"}},
            maxTimeMS=8000,
        )
        for topic in topics:
            n = _sqf_number_from_topic(topic)
            if n:
                numbers.add(n)
    except Exception:
        pass

    try:
        cursor = (
            sqf_col.find(
                {
                    "$or": [
                        {"message.name": {"$regex": r"^SQF\d+_", "$options": "i"}},
                        {"name": {"$regex": r"^SQF\d+_", "$options": "i"}},
                    ]
                },
                {"message.name": 1, "name": 1},
            )
            .limit(3000)
            .max_time_ms(8000)
        )
        for doc in cursor:
            record = _record_from_doc(doc)
            tag = (record or doc).get("name") or ""
            tag_match = _TAG_SQF_RE.match(str(tag))
            if tag_match:
                numbers.add(int(tag_match.group(1)))
    except Exception:
        pass

    if "heat_treatment" in set(db.list_collection_names()):
        try:
            scanned = db["heat_treatment"].distinct("scanned_machine", maxTimeMS=8000)
            for name in scanned:
                n = _sqf_number_from_scanned(name)
                if n:
                    numbers.add(n)
        except Exception:
            pass

    if not numbers:
        numbers.update(FURNACE_FALLBACK_NUMBERS)
    return sorted(numbers)


def _furnace_options_for_plant(plant_code):
    """Build furnace dropdown from sqf_data + heat_treatment for the plant."""
    options = [{"value": "ALL", "label": "All"}]
    numbers = list(FURNACE_FALLBACK_NUMBERS)
    if plant_code:
        try:
            db = get_db_connection_machine(plant_code)
            numbers = _discover_sqf_furnaces(db)
        except Exception:
            pass
    for n in numbers:
        options.append({"value": str(n), "label": f"SQF {n}"})
    return options


def _machine_topics(furnace_number):
    """Mongo topic strings for one SQF furnace."""
    n = int(furnace_number)
    return [
        f"factory/opcua/SQF{n}",
        f"factory/opcua/SQF_{n}",
        f"factory/opcua/SQF-{n:02d}",
    ]


def _machine_topic_query(furnace_number):
    """Mongo filter for one SQF furnace topic (exact + regex spellings)."""
    n = int(furnace_number)
    topics = _machine_topics(n)
    return {
        "$or": [
            {"topic": {"$in": topics}},
            {
                "topic": {
                    "$regex": rf"SQF[-_]?0?{n}(?:[^0-9]|$)",
                    "$options": "i",
                }
            },
        ]
    }


def _topic_matches_furnace(topic, furnace_number):
    """True when Mongo topic belongs to the selected SQF."""
    if not furnace_number:
        return bool(_sqf_number_from_topic(topic))
    return _sqf_number_from_topic(topic) == int(furnace_number)


def _doc_projection():
    return {
        "_id": 1,
        "message": 1,
        "name": 1,
        "value": 1,
        "timestamp": 1,
        "timestamp_ist": 1,
        "topic": 1,
    }


def _all_furnace_topic_query():
    """Mongo filter for any SQF furnace topic."""
    return {"topic": {"$regex": r"factory/opcua/SQF", "$options": "i"}}


def _timestamp_ist_query(range_start, range_end):
    """Primary timestamp filter using timestamp (UTC)."""
    range_start_utc = range_start.astimezone(timezone.utc)
    range_end_utc = range_end.astimezone(timezone.utc)
    return {"timestamp": {"$gte": range_start_utc, "$lt": range_end_utc}}


def _get_sqf_collection(db):
    """Return sqf_data telemetry collection for the plant."""
    names = set(db.list_collection_names())
    if "sqf_data" in names:
        return db["sqf_data"]
    for name in ("sfq_data", "mqtt_data", "opcua_data"):
        if name in names:
            return db[name]
    return db["sqf_data"]


def _parameter_catalog(furnace_numbers=None):
    """Known logger parameters for dropdown (tags from sqf_data naming)."""
    suffixes = [
        "FURNACE_TEMP_PV",
        "FURNACE_TEMP_SP",
        "FURNACE_CP_PV",
        "FURNACE_CP_SP",
        "OIL_TEMP_L_PV",
        "OIL_TEMP_R_PV",
        "OIL_TEMP_SP",
        "CHARGE_NUMBER",
        "Furnace_RPM",
        "Agt1_RPM",
        "Agt2_RPM",
        "AGIT_SPEED_PV",
        "AGIT_SPEED_SP",
        "IDEAL_AGIT_SPEED",
        "Alarm1",
        "Alarm2",
        "Alarm3",
        "Alarm4",
    ]
    if furnace_numbers is None:
        numbers = list(FURNACE_FALLBACK_NUMBERS)
    elif isinstance(furnace_numbers, int):
        numbers = [furnace_numbers]
    else:
        numbers = list(furnace_numbers) or list(FURNACE_FALLBACK_NUMBERS)
    tags = []
    seen = set()
    for n in numbers:
        machine_id = f"SQF{n}"
        legacy = f"SQF{n}A"
        candidates = [f"{machine_id}_{s}" for s in suffixes]
        candidates.extend(
            [
                f"{legacy}_CP_PV",
                f"{legacy}_CP_SP",
                f"{legacy}_TP_PV",
                f"{legacy}_OIL_TEMP_PV",
            ]
        )
        for tag in candidates:
            if tag not in seen:
                seen.add(tag)
                tags.append(tag)
    tags.sort()
    return tags


def _record_from_doc(doc):
    """Extract tag record from nested or flat Mongo document."""
    if not doc:
        return None
    msg = doc.get("message")
    if isinstance(msg, dict) and msg.get("name"):
        return msg
    if doc.get("name") is not None:
        return doc
    return None


def _record_value(record):
    if not record:
        return None
    value = record.get("value")
    if value is None:
        return None
    try:
        if isinstance(value, (int, float)):
            num = float(value)
        else:
            num = float(str(value).strip())
        if num.is_integer():
            return int(num)
        return round(num, 3)
    except (TypeError, ValueError):
        return str(value)


def _furnace_number_from_doc(doc):
    topic = doc.get("topic") or ""
    match = re.search(r"SQF[-_]?(\d+)", str(topic), re.I)
    if match:
        return int(match.group(1))
    record = _record_from_doc(doc)
    if record:
        tag = record.get("name") or ""
        tag_match = _TAG_SQF_RE.match(str(tag))
        if tag_match:
            return int(tag_match.group(1))
    return None


def _load_charge_windows(db, range_start, range_end, furnace_number=None):
    """Load heat_treatment charge windows overlapping the query range."""
    if "heat_treatment" not in db.list_collection_names():
        return []

    query = {
        "start_time": {"$lt": range_end},
        "$or": [
            {"end_time": {"$gte": range_start}},
            {"updatedat": {"$gte": range_start}},
            {"end_time": None},
            {"end_time": {"$exists": False}},
        ],
    }
    if furnace_number:
        scanned = f"SQF-{int(furnace_number):02d}"
        query["scanned_machine"] = scanned

    rows = []
    cursor = (
        db["heat_treatment"]
        .find(
            query,
            {
                "_id": 0,
                "chargeno": 1,
                "scanned_machine": 1,
                "start_time": 1,
                "end_time": 1,
                "updatedat": 1,
            },
        )
        .max_time_ms(10000)
        .limit(500)
    )

    for doc in cursor:
        start = _parse_timestamp(doc.get("start_time"))
        end = _parse_timestamp(doc.get("end_time")) or _parse_timestamp(
            doc.get("updatedat")
        )
        if not start:
            continue
        if not end:
            end = start + timedelta(hours=12)
        if start.tzinfo is None:
            start = start.replace(tzinfo=IST)
        else:
            start = start.astimezone(IST)
        if end.tzinfo is None:
            end = end.replace(tzinfo=IST)
        else:
            end = end.astimezone(IST)
        number = _sqf_number_from_scanned(doc.get("scanned_machine"))
        rows.append(
            {
                "charge_no": (doc.get("chargeno") or "").strip(),
                "furnace_number": number,
                "start": start,
                "end": end,
            }
        )
    return rows


def _sqf_number_from_scanned(name):
    if not name:
        return None
    match = _SCANNED_SQF_RE.match(str(name).strip())
    return int(match.group(1)) if match else None


def _charge_for_row(charge_windows, furnace_number, ts):
    if not ts or not furnace_number:
        return "-"
    for window in charge_windows:
        if window.get("furnace_number") != furnace_number:
            continue
        if window["start"] <= ts <= window["end"]:
            return window.get("charge_no") or "-"
    return "-"


def _parse_filters(payload):
    """Normalize request filters from GET/POST/JSON."""
    if hasattr(payload, "get"):
        data = payload
    else:
        data = {}

    plant_code = resolve_plant_code(
        (data.get("plant") or data.get("plant_code") or "").strip()
    )
    furnace_number = _normalize_furnace_number(data.get("furnace"))
    parameter = (data.get("parameter") or "ALL").strip()
    charge_number = (data.get("charge_number") or "").strip()
    selected_date = _parse_date(data.get("date"))
    period = (data.get("period") or "day").strip().lower()
    hour_value = data.get("hour")

    try:
        page = max(1, int(data.get("page") or 1))
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = max(1, min(200, int(data.get("page_size") or DEFAULT_PAGE_SIZE)))
    except (TypeError, ValueError):
        page_size = DEFAULT_PAGE_SIZE

    range_start, range_end = _resolve_period_range(selected_date, period, hour_value)
    return {
        "plant_code": plant_code,
        "furnace_number": furnace_number,
        "parameter": parameter,
        "charge_number": charge_number,
        "selected_date": selected_date,
        "period": period,
        "hour": hour_value,
        "range_start": range_start,
        "range_end": range_end,
        "page": page,
        "page_size": page_size,
    }


def _build_fast_query(filters):
    """
    Fast sqf_data query: _id time window + topic (+ optional tag name).
    Avoids slow timestamp field scans that hit MaxTimeMSExpired.
    """
    range_start = filters["range_start"]
    range_end = filters["range_end"]
    oid_start = ObjectId.from_datetime(
        range_start.astimezone(timezone.utc).replace(tzinfo=None)
    )
    oid_end = ObjectId.from_datetime(
        range_end.astimezone(timezone.utc).replace(tzinfo=None)
    )

    clauses = [{"_id": {"$gte": oid_start, "$lt": oid_end}}]

    furnace_number = filters["furnace_number"]
    if furnace_number:
        clauses.append(_machine_topic_query(furnace_number))
    else:
        clauses.append(_all_furnace_topic_query())

    parameter = (filters.get("parameter") or "ALL").strip()
    if parameter.upper() != "ALL":
        clauses.append(
            {
                "$or": [
                    {"message.name": parameter},
                    {"name": parameter},
                ]
            }
        )

    return {"$and": clauses}


def _fetch_limit_for_filters(filters, *, paginate=True, export=False):
    """Cap Mongo fetch size for the requested page/export."""
    page_size = filters["page_size"]
    if export:
        return min(MAX_EXPORT_ROWS, MAX_FETCH_DOCS)
    if paginate:
        return min(MAX_FETCH_DOCS, max(page_size * 4, filters["page"] * page_size * 3))
    return MAX_FETCH_DOCS


def _row_from_doc(  # pylint: disable=too-many-arguments
    doc,
    plant_name,
    plant_code,
    charge_windows,
    charge_filter,
    furnace_filter,
    parameter_filter,
    range_start,
    range_end,
):
    """Map one sqf_data document to a table row, or None if filtered out."""
    ts = _doc_timestamp_ist(doc)
    if not ts or ts < range_start or ts >= range_end:
        return None

    topic = doc.get("topic") or ""
    furnace_number = furnace_filter or _sqf_number_from_topic(topic)
    if not furnace_number or not _topic_matches_furnace(topic, furnace_filter):
        return None

    record = _record_from_doc(doc)
    tag = (record or {}).get("name") or doc.get("name") or "-"

    if parameter_filter and parameter_filter.upper() != "ALL":
        if parameter_filter.lower() != tag.lower():
            return None

    value = _record_value(record or doc)
    charge_no = _charge_for_row(charge_windows, furnace_number, ts)

    if charge_filter and charge_filter.lower() not in (charge_no or "").lower():
        return None

    return {
        "plant": plant_name,
        "plant_code": plant_code,
        "furnace": _furnace_label(furnace_number),
        "furnace_number": furnace_number,
        "charge_number": charge_no or "-",
        "parameter": tag,
        "value": value if value is not None else "-",
        "timestamp": _format_timestamp_display(ts),
        "timestamp_sort": ts.isoformat(),
        "remarks": "",
    }


def _fetch_logger_rows(filters, *, paginate=True, export=False):
    """Query sqf_data via fast _id+topic window; map charge_no from heat_treatment."""
    plant_code = filters["plant_code"]
    if not plant_code:
        raise ValueError("Plant is required.")

    db = get_db_connection_machine(plant_code)
    collection = _get_sqf_collection(db)
    charge_windows = _load_charge_windows(
        db, filters["range_start"], filters["range_end"], filters["furnace_number"]
    )

    if filters["charge_number"]:
        charge_windows = [
            w
            for w in charge_windows
            if filters["charge_number"].lower() in (w.get("charge_no") or "").lower()
        ]
        if not charge_windows:
            return [], 0, False

    query = _build_fast_query(filters)
    fetch_limit = _fetch_limit_for_filters(filters, paginate=paginate, export=export)

    try:
        docs = list(
            collection.find(query, _doc_projection())
            .sort("_id", -1)
            .limit(fetch_limit)
            .max_time_ms(QUERY_MAX_TIME_MS)
        )
    except Exception as exc:
        raise RuntimeError(f"MongoDB query failed: {exc}") from exc

    plant_name = get_plant_display(plant_code, "")
    charge_filter = filters["charge_number"]
    furnace_filter = filters["furnace_number"]
    matched = []

    for doc in docs:
        row = _row_from_doc(
            doc,
            plant_name,
            plant_code,
            charge_windows,
            charge_filter,
            furnace_filter,
            filters["parameter"],
            filters["range_start"],
            filters["range_end"],
        )
        if row:
            matched.append(row)

    truncated = len(docs) >= fetch_limit
    total = len(matched)

    if paginate and not export:
        start_idx = (filters["page"] - 1) * filters["page_size"]
        page_rows = matched[start_idx : start_idx + filters["page_size"]]
    else:
        page_rows = matched[:MAX_EXPORT_ROWS]

    for idx, row in enumerate(page_rows, start=1):
        row["row_num"] = (filters["page"] - 1) * filters["page_size"] + idx

    return page_rows, total, truncated


def _request_payload(request):
    if request.method == "POST":
        if request.content_type and "application/json" in request.content_type:
            try:
                return json.loads(request.body.decode("utf-8") or "{}")
            except json.JSONDecodeError:
                return {}
        return request.POST
    return request.GET


def _plant_options(session_plant_code="", session_plant_name=""):
    """Return only the plant matching the session plant code."""
    options = []
    if session_plant_code in PLANT_NAMES:
        options.append(
            {"code": session_plant_code, "name": PLANT_NAMES[session_plant_code]}
        )
    elif session_plant_code:
        options.append(
            {
                "code": session_plant_code,
                "name": get_plant_display(session_plant_code, session_plant_name),
            }
        )
    return options


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------


@mongo_login_required
@require_GET
def data_logger_report_page(request):
    """Render Furnace Data Logger Report page."""
    session_plant = (request.session.get("plant_code") or "").strip()
    session_name = (request.session.get("plant_name") or "").strip()
    default_date = datetime.now(IST).date().isoformat()
    default_hour = datetime.now(IST).hour

    furnace_options = _furnace_options_for_plant(session_plant)
    furnace_numbers = [
        int(opt["value"]) for opt in furnace_options if opt["value"] != "ALL"
    ]

    return render(
        request,
        "Furnace/data_logger_report/report.html",
        {
            "plant_options": _plant_options(session_plant, session_name),
            "default_plant_code": session_plant,
            "default_date": default_date,
            "default_hour": default_hour,
            "furnace_options": furnace_options,
            "parameter_options": ["ALL"] + _parameter_catalog(furnace_numbers),
            "period_choices": PERIOD_CHOICES,
            "hour_options": list(range(24)),
        },
    )


@mongo_login_required
@require_POST
def data_logger_report_query(request):
    """AJAX endpoint — paginated logger rows."""
    payload = _request_payload(request)
    filters = _parse_filters(payload)

    if not filters["plant_code"]:
        filters["plant_code"] = resolve_plant_code(
            (request.session.get("plant_code") or "").strip()
        )

    if not filters["plant_code"]:
        return JsonResponse({"error": "Plant is required."}, status=400)

    try:
        rows, total, truncated = _fetch_logger_rows(filters, paginate=True)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)

    total_pages = max(1, (total + filters["page_size"] - 1) // filters["page_size"])
    return JsonResponse(
        {
            "rows": rows,
            "page": filters["page"],
            "page_size": filters["page_size"],
            "total": total,
            "total_pages": total_pages,
            "truncated": truncated,
            "range_start": filters["range_start"].isoformat(),
            "range_end": filters["range_end"].isoformat(),
        }
    )


def _export_rows(filters):
    filters = dict(filters)
    filters["page"] = 1
    filters["page_size"] = MAX_EXPORT_ROWS
    return _fetch_logger_rows(filters, paginate=False, export=True)[0]


@mongo_login_required
@require_GET
def data_logger_report_export_excel(request):
    """Export filtered rows to Excel."""
    filters = _parse_filters(request.GET)
    if not filters["plant_code"]:
        filters["plant_code"] = resolve_plant_code(
            (request.session.get("plant_code") or "").strip()
        )
    if not filters["plant_code"]:
        return JsonResponse({"error": "Plant is required."}, status=400)

    try:
        rows = _export_rows(filters)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)

    wb = Workbook()
    ws = wb.active
    ws.title = "Data Logger"
    headers = [
        "#",
        "Plant",
        "SQF",
        "Charge Number",
        "Parameter",
        "Value",
        "Timestamp",
        "Remarks",
    ]
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(color="FFFFFF", bold=True)
    for col, title in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col, value=title)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for row_idx, row in enumerate(rows, start=2):
        ws.cell(row=row_idx, column=1, value=row_idx - 1)
        ws.cell(row=row_idx, column=2, value=row.get("plant"))
        ws.cell(row=row_idx, column=3, value=row.get("furnace"))
        ws.cell(row=row_idx, column=4, value=row.get("charge_number"))
        ws.cell(row=row_idx, column=5, value=row.get("parameter"))
        ws.cell(row=row_idx, column=6, value=row.get("value"))
        ws.cell(row=row_idx, column=7, value=row.get("timestamp"))
        ws.cell(row=row_idx, column=8, value=row.get("remarks"))

    for col in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 40)

    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    filename = f"furnace_data_logger_{filters['plant_code']}.xlsx"
    response = HttpResponse(
        stream.getvalue(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@mongo_login_required
@require_GET
def data_logger_report_export_pdf(request):
    """Export filtered rows — PDF via reportlab, or JSON fallback for client PDF."""
    filters = _parse_filters(request.GET)
    if not filters["plant_code"]:
        filters["plant_code"] = resolve_plant_code(
            (request.session.get("plant_code") or "").strip()
        )
    if not filters["plant_code"]:
        return JsonResponse({"error": "Plant is required."}, status=400)

    try:
        rows = _export_rows(filters)
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)

    if request.GET.get("format") == "json":
        return JsonResponse({"rows": rows})

    if colors is None:
        return JsonResponse(
            {
                "rows": rows,
                "fallback": "client",
                "message": "Server PDF library unavailable; use client export.",
            }
        )

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=landscape(letter), title="Furnace Data Logger"
    )
    styles = getSampleStyleSheet()
    story = [
        Paragraph("Furnace Data Logger Report", styles["Title"]),
        Spacer(1, 12),
    ]

    table_data = [
        [
            "#",
            "Plant",
            "SQF",
            "Charge",
            "Parameter",
            "Value",
            "Timestamp",
            "Remarks",
        ]
    ]
    for idx, row in enumerate(rows, start=1):
        table_data.append(
            [
                str(idx),
                row.get("plant", ""),
                row.get("furnace", ""),
                row.get("charge_number", ""),
                row.get("parameter", ""),
                str(row.get("value", "")),
                row.get("timestamp", ""),
                row.get("remarks", ""),
            ]
        )

    table = Table(table_data, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4E79")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 7),
                ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -1),
                    [colors.white, colors.HexColor("#F4F8FC")],
                ),
            ]
        )
    )
    story.append(table)
    doc.build(story)
    buffer.seek(0)

    filename = f"furnace_data_logger_{filters['plant_code']}.pdf"
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
