"""Utilization Analysis dashboard — views and MongoDB data layer."""

from __future__ import annotations

import calendar
import json
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt

from core.mongo_connection import get_db_connection_machine

from .dashboard import (
    IST,
    _get_sqf_collection,
    _machine_tag_queries,
    _machine_topic_query,
    _parse_timestamp,
    _timestamp_from_doc,
    get_plant_code,
)
from .utilization_calculator import (
    DEFAULT_GAP_MINUTES,
    FURNACE_LABELS,
    calc_month_utilization,
    label_to_machine_id,
    machine_id_to_label,
    month_key,
    month_production_range,
    parse_month_key,
)

# Fast full-range minute presence (past days = whole 08:00→08:00).
# Per-day agg + slice fallback was timing out → empty timestamps → all 0%.
_MONTH_AGG_MAX_TIME_MS = 45000
_MAX_MINUTES = 31 * 24 * 60
_HOUR_PROBE_LIMIT = 200
_HOUR_PROBE_MAX_TIME_MS = 4000


def _rolling_month_keys(count: int = 12, anchor: datetime | None = None) -> list[str]:
    anchor = anchor or datetime.now(IST)
    year, month = anchor.year, anchor.month
    keys: list[str] = []
    for _ in range(count):
        keys.append(month_key(year, month))
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    return keys


def utilization_analysis_view(request):
    plant_code = get_plant_code(request) or (request.session.get("plant_code") or "")
    now_ist = datetime.now(IST)
    return render(
        request,
        "Furnace/utilization_analysis.html",
        {
            "plant_code": plant_code,
            "default_month": month_key(now_ist.year, now_ist.month),
        },
    )


def _oid_bounds(range_start: datetime, range_end: datetime):
    """ObjectId time bounds for [range_start, range_end)."""
    start_utc = range_start.astimezone(timezone.utc).replace(tzinfo=None)
    end_utc = range_end.astimezone(timezone.utc).replace(tzinfo=None)
    return ObjectId.from_datetime(start_utc), ObjectId.from_datetime(end_utc)


def _primary_machine_query(machine_id: str) -> dict:
    """Prefer topic filter only (indexed / selective)."""
    return _machine_topic_query(machine_id) or {}


def _add_minute_timestamp(
    ts: datetime | None,
    range_start: datetime,
    range_end: datetime,
    seen_minutes: set[str],
    timestamps: list[datetime],
) -> bool:
    """Append one minute-bucketed timestamp. True if a new minute was added."""
    if not ts:
        return False
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=IST)
    else:
        ts = ts.astimezone(IST)
    if ts < range_start or ts >= range_end:
        return False
    minute_key = ts.strftime("%Y-%m-%dT%H:%M")
    if minute_key in seen_minutes:
        return False
    seen_minutes.add(minute_key)
    timestamps.append(ts.replace(second=0, microsecond=0))
    return True


def _agg_minutes_for_range(
    collection,
    match_query: dict,
    range_start: datetime,
    range_end: datetime,
    seen_minutes: set[str],
    timestamps: list[datetime],
    max_time_ms: int,
) -> int:
    """One $group-by-minute pass over the full window (covers whole past days)."""
    if not match_query:
        return 0
    oid_start, oid_end = _oid_bounds(range_start, range_end)
    pipeline = [
        {
            "$match": {
                "$and": [
                    match_query,
                    {"_id": {"$gte": oid_start, "$lt": oid_end}},
                ]
            }
        },
        {
            "$group": {
                "_id": {
                    "$dateToString": {
                        "format": "%Y-%m-%dT%H:%M",
                        "date": {"$toDate": "$_id"},
                        "timezone": "Asia/Kolkata",
                    }
                }
            }
        },
        {"$limit": _MAX_MINUTES},
    ]
    added = 0
    try:
        for row in collection.aggregate(
            pipeline, maxTimeMS=max_time_ms, allowDiskUse=True
        ):
            minute_key = row.get("_id")
            if not minute_key:
                continue
            try:
                ts = datetime.strptime(minute_key, "%Y-%m-%dT%H:%M").replace(tzinfo=IST)
            except ValueError:
                continue
            if _add_minute_timestamp(
                ts, range_start, range_end, seen_minutes, timestamps
            ):
                added += 1
    except Exception:
        return added
    return added


def _probe_hour_minutes(
    collection,
    match_query: dict,
    hour_start: datetime,
    hour_end: datetime,
    seen_minutes: set[str],
    timestamps: list[datetime],
) -> int:
    """
    Light ASC+DESC probe for one hour when month aggregation is empty/sparse.
    Still samples both ends of the hour so full-day coverage is possible.
    """
    if not match_query:
        return 0
    oid_start, oid_end = _oid_bounds(hour_start, hour_end)
    query = {
        "$and": [
            match_query,
            {"_id": {"$gte": oid_start, "$lt": oid_end}},
        ]
    }
    projection = {"_id": 1, "timestamp_ist": 1, "timestamp": 1, "message": 1}
    added = 0

    def _ingest(docs):
        nonlocal added
        for doc in docs:
            ts = _timestamp_from_doc(doc)
            if ts is None and doc.get("_id") is not None:
                ts = doc["_id"].generation_time.replace(tzinfo=timezone.utc)
            if _add_minute_timestamp(
                ts, hour_start, hour_end, seen_minutes, timestamps
            ):
                added += 1

    try:
        _ingest(
            list(
                collection.find(query, projection)
                .sort("_id", 1)
                .limit(_HOUR_PROBE_LIMIT)
                .max_time_ms(_HOUR_PROBE_MAX_TIME_MS)
            )
        )
        _ingest(
            list(
                collection.find(query, projection)
                .sort("_id", -1)
                .limit(_HOUR_PROBE_LIMIT)
                .max_time_ms(_HOUR_PROBE_MAX_TIME_MS)
            )
        )
    except Exception:
        return added
    return added


def fetch_machine_timestamps(
    collection,
    machine_id: str,
    range_start: datetime,
    range_end: datetime,
    max_time_ms: int = _MONTH_AGG_MAX_TIME_MS,
) -> list[datetime]:
    """
    Fetch minute-deduped timestamps across [range_start, range_end).

    Uses one month-wide aggregation so each past production day keeps its
    full 08:00→08:00 coverage without DESC-tail bias or request timeouts.
    """
    timestamps: list[datetime] = []
    seen_minutes: set[str] = set()

    if range_end <= range_start:
        return timestamps

    match_query = _primary_machine_query(machine_id)
    added = _agg_minutes_for_range(
        collection,
        match_query,
        range_start,
        range_end,
        seen_minutes,
        timestamps,
        max_time_ms,
    )

    # Sparse / no topic hits: try first tag query once (still one pass).
    if added == 0:
        tag_queries = _machine_tag_queries(machine_id)
        if tag_queries:
            added = _agg_minutes_for_range(
                collection,
                tag_queries[0],
                range_start,
                range_end,
                seen_minutes,
                timestamps,
                max_time_ms,
            )

    # Last resort only when aggregation found nothing.
    if added == 0:
        hour_start = range_start
        while hour_start < range_end:
            hour_end = min(hour_start + timedelta(hours=1), range_end)
            _probe_hour_minutes(
                collection,
                match_query,
                hour_start,
                hour_end,
                seen_minutes,
                timestamps,
            )
            hour_start = hour_end

    timestamps.sort()
    return timestamps


def _normalize_pipeline_timestamp(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            return value.replace(tzinfo=IST)
        return value.astimezone(IST)
    return _parse_timestamp(value, source_is_ist=True) or _parse_timestamp(value)


def _discover_available_months(collection, max_time_ms: int = 5000) -> list[str]:
    """Rolling 12 calendar months ending at current IST month."""
    now = datetime.now(IST)
    months = set(_rolling_month_keys(12, now))

    # Use _id sort first as it is always indexed and fast to find the latest doc
    try:
        newest = collection.find_one(
            {},
            {"timestamp_ist": 1, "timestamp": 1, "message": 1},
            sort=[("_id", -1)],
            maxTimeMS=max_time_ms,
        )
        if newest:
            ts = _timestamp_from_doc(newest)
            if ts:
                months.add(month_key(ts.year, ts.month))
    except Exception:
        pass

    # Fallback to other fields if _id didn't yield a valid timestamp
    if len(months) <= 12:  # If we only have the rolling months, try to find more
        for sort_field in ("timestamp_ist", "message.timestamp_ist", "timestamp"):
            try:
                filter_doc = {sort_field: {"$exists": True, "$ne": None}}
                newest = collection.find_one(
                    filter_doc,
                    {sort_field: 1, "timestamp_ist": 1, "message": 1},
                    sort=[(sort_field, -1)],
                    maxTimeMS=max_time_ms,
                )
                if not newest:
                    continue
                raw = newest.get(sort_field)
                if sort_field == "message.timestamp_ist" and isinstance(
                    newest.get("message"), dict
                ):
                    raw = newest["message"].get("timestamp_ist")
                ts = _normalize_pipeline_timestamp(raw) or _timestamp_from_doc(newest)
                if ts:
                    months.add(month_key(ts.year, ts.month))
                    break
            except Exception:
                continue

    return sorted(months, reverse=True)


def _month_label(month_key_str: str) -> str:
    parsed = parse_month_key(month_key_str)
    if not parsed:
        return month_key_str
    year, month = parsed
    return f"{calendar.month_name[month]} {year}"


def _build_machine_payload(
    collection,
    machine_label: str,
    year: int,
    month: int,
    gap_minutes: float,
    now_ist: datetime,
) -> dict:
    machine_id = label_to_machine_id(machine_label)
    range_start, range_end = month_production_range(year, month)
    if range_end > now_ist:
        range_end = now_ist

    timestamps = fetch_machine_timestamps(
        collection, machine_id, range_start, range_end
    )
    result = calc_month_utilization(
        timestamps,
        year,
        month,
        gap_minutes=gap_minutes,
        now_ist=now_ist,
    )
    result["machine"] = machine_label
    result["machine_id"] = machine_id
    result["month"] = month_key(year, month)
    return result


def _side_from_cached_data(
    data: dict,
    machine_label: str,
    month_key_str: str,
) -> dict:
    block = data.get(month_key_str, {}).get(machine_label, {})
    return {
        "machine": machine_label,
        "month": month_key_str,
        "month_label": _month_label(month_key_str),
        "summary": block.get("summary", {}),
        "daily": block.get("daily", []),
    }


def _parse_request_payload(request) -> dict:
    if request.method == "POST":
        try:
            return json.loads(request.body.decode("utf-8") or "{}")
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}
    return request.GET.dict()


@csrf_exempt
def furnace_utilization_data(request):
    """
    JSON API for Utilization Analysis calendar + compare.

    Query/body params:
      month          YYYY-MM (required unless months provided)
      months         comma-separated YYYY-MM for batch fetch
      machine        SQF-01 .. SQF-05 (optional; default all five)
      machines       comma-separated labels (optional)
      gap_minutes    timestamp gap threshold (default 5)
      compare        1 -> include side-by-side summary for two machine/month pairs
      first_month, second_month, first_machine, second_machine
    """
    plant_code = get_plant_code(request) or (request.session.get("plant_code") or "")
    if not plant_code:
        return JsonResponse({"error": "Invalid plant code"}, status=400)

    payload = _parse_request_payload(request)
    gap_minutes = float(payload.get("gap_minutes") or DEFAULT_GAP_MINUTES)
    is_compare = payload.get("compare") in ("1", "true", "True", True)

    month_param = (payload.get("month") or "").strip()
    months_param = (payload.get("months") or "").strip()
    month_keys: list[str] = []
    if months_param:
        month_keys = [m.strip() for m in months_param.split(",") if m.strip()]
    elif month_param:
        month_keys = [month_param]

    machine_param = (payload.get("machine") or "").strip()
    machines_param = (payload.get("machines") or "").strip()
    if machines_param:
        machine_labels = [m.strip() for m in machines_param.split(",") if m.strip()]
    elif machine_param:
        machine_labels = [machine_param]
    else:
        machine_labels = list(FURNACE_LABELS)

    if is_compare:
        first_month = (payload.get("first_month") or "").strip()
        second_month = (payload.get("second_month") or "").strip()
        first_machine = (payload.get("first_machine") or machine_labels[0]).strip()
        second_machine = (payload.get("second_machine") or first_machine).strip()
        for mk in (first_month, second_month):
            if mk and mk not in month_keys:
                month_keys.append(mk)
        for ml in (first_machine, second_machine):
            if ml and ml not in machine_labels:
                machine_labels.append(ml)

    try:
        db = get_db_connection_machine(plant_code)
        collection = _get_sqf_collection(db)
        now_ist = datetime.now(IST)
        current_month = month_key(now_ist.year, now_ist.month)
        available_months = _discover_available_months(collection)

        if not month_keys:
            month_keys = [current_month]

        response: dict = {
            "gap_minutes": gap_minutes,
            "current_month": current_month,
            "available_months": [
                {"key": key, "label": _month_label(key)} for key in available_months
            ],
            "machines": FURNACE_LABELS,
            "data": {},
        }

        for mk in month_keys:
            parsed = parse_month_key(mk)
            if not parsed:
                continue
            year, month = parsed
            response["data"][mk] = {}
            for label in machine_labels:
                if label not in FURNACE_LABELS:
                    label = machine_id_to_label(label_to_machine_id(label))
                response["data"][mk][label] = _build_machine_payload(
                    collection,
                    label,
                    year,
                    month,
                    gap_minutes,
                    now_ist,
                )

        if is_compare:
            first_month = (payload.get("first_month") or month_keys[0]).strip()
            second_month = (payload.get("second_month") or month_keys[0]).strip()
            first_machine = (payload.get("first_machine") or machine_labels[0]).strip()
            second_machine = (
                payload.get("second_machine") or machine_labels[0]
            ).strip()
            if first_machine not in FURNACE_LABELS:
                first_machine = machine_id_to_label(label_to_machine_id(first_machine))
            if second_machine not in FURNACE_LABELS:
                second_machine = machine_id_to_label(
                    label_to_machine_id(second_machine)
                )

            left = _side_from_cached_data(response["data"], first_machine, first_month)
            right = _side_from_cached_data(
                response["data"], second_machine, second_month
            )
            response["comparison"] = {
                "left": left,
                "right": right,
                "diff": _comparison_diff(left["summary"], right["summary"]),
            }

        return JsonResponse(response)

    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)


def _comparison_diff(left: dict, right: dict) -> dict:
    def _delta(key, suffix=""):
        lv = float(left.get(key, 0) or 0)
        rv = float(right.get(key, 0) or 0)
        diff = rv - lv
        sign = "+" if diff > 0 else ""
        if suffix == "%":
            return f"{sign}{diff:.2f}%"
        if key.endswith("_days"):
            return f"{sign}{int(diff)}"
        return f"{sign}{diff:.2f}"

    return {
        "avg_utilization": _delta("avg_utilization", "%"),
        "total_active_hours": _delta("total_active_hours"),
        "active_days": _delta("active_days"),
        "downtime_days": _delta("downtime_days"),
    }
