"""Utilization Analysis dashboard — views and MongoDB data layer."""

from __future__ import annotations

import calendar
import json
from datetime import datetime, timedelta

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt

from core.mongo_connection import get_db_connection_machine

from .dashboard import (
    IST,
    _get_sqf_collection,
    _parse_timestamp,
    _scan_machine_docs_in_range,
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

# Per production-day scan budget. Month-wide DESC scan + hard limit was
# starving older days (only newest ~today survived the cap).
_PER_DAY_DOC_LIMIT = 8000
_PER_DAY_MAX_TIME_MS = 20000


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


def _collect_minute_timestamps(
    docs,
    range_start: datetime,
    range_end: datetime,
    seen_minutes: set[str],
    timestamps: list[datetime],
) -> None:
    for doc in docs:
        ts = _timestamp_from_doc(doc)
        if not ts or not (range_start <= ts < range_end):
            continue
        ts = ts.astimezone(IST)
        minute_key = ts.strftime("%Y-%m-%dT%H:%M")
        if minute_key in seen_minutes:
            continue
        seen_minutes.add(minute_key)
        timestamps.append(ts)


def fetch_machine_timestamps(
    collection,
    machine_id: str,
    range_start: datetime,
    range_end: datetime,
    max_time_ms: int = 45000,
) -> list[datetime]:
    """
    Fetch minute-deduped timestamps across [range_start, range_end).

    Scans one production day at a time. A single month-wide scan sorts by
    ``_id`` DESC and applies a hard limit, so only the newest docs (often
    today) were returned and earlier days showed 0% despite DB data.
    """
    timestamps: list[datetime] = []
    seen_minutes: set[str] = set()

    if range_end <= range_start:
        return timestamps

    day_start = range_start
    while day_start < range_end:
        day_end = min(day_start + timedelta(days=1), range_end)
        try:
            docs = _scan_machine_docs_in_range(
                collection,
                machine_id,
                day_start,
                day_end,
                limit=_PER_DAY_DOC_LIMIT,
                max_time_ms=min(max_time_ms, _PER_DAY_MAX_TIME_MS),
            )
            _collect_minute_timestamps(
                docs, day_start, day_end, seen_minutes, timestamps
            )
        except Exception:
            # Keep other days even if one day scan fails / times out.
            pass
        day_start = day_end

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
