"""Furnace Trend Analysis Dashboard — SQF multi-chart grid for selected furnace."""

import hashlib
import re
import time as time_mod
import traceback
from collections import defaultdict
from datetime import datetime, time, timedelta, timezone

from bson import ObjectId
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine
from core.plants import PLANT_NAMES, get_plant_display
from core.utility.log import log_traceability
from core.views.furnace.dashboard import (
    FURNACE_CANONICAL_SUFFIX,
    TREND_DOWNSAMPLE_MAX,
    _bare_tag_suffixes,
    _canonical_tag_name,
    _doc_chart_ms,
    _downsample_points,
    _format_dt,
    _furnace_metric_tag_variants,
    _get_sqf_collection,
    _legacy_tag_prefix,
    _machine_display_label,
    _machine_tag_variants,
    _machine_topics,
    _normalize_cp_value,
    _normalize_machine_id,
    _record_from_doc,
    _record_numeric_value,
    _scan_machine_docs,
    _scan_machine_docs_in_range,
    _topic_matches_machine,
    get_plant_code,
    get_plant_sqf_options,
)
from core.views.mainviews import mongo_login_required, resolve_plant_code

IST = timezone(timedelta(hours=5, minutes=30))

# Charts downsample to 400 pts, but raw docs must cover full time window first.
_TREND_SCAN_LIMIT = 1000000
_TREND_SCAN_SLICES = 3
_TREND_SCAN_MAX_MS = 30000
_LONG_WINDOW_SECONDS = 6 * 3600
_TREND_SAMPLE_INTERVAL_SECONDS = 30

# Cache TTL (seconds). Past shifts frozen → long. Today live → short.
_CACHE_TTL_PAST = 3600  # 1 hr — past windows never change
_CACHE_TTL_TODAY = 30  # 30 s — matches auto-refresh interval

_MEM_CACHE = {}
_MEM_CACHE_MAX = 48


def _cache_get_safe(key):
    try:
        value = cache.get(key)
        if value is not None:
            return value
    except Exception:
        pass
    entry = _MEM_CACHE.get(key)
    if not entry:
        return None
    expires_at, payload = entry
    if time_mod.time() > expires_at:
        _MEM_CACHE.pop(key, None)
        return None
    return payload


def _cache_set_safe(key, value, ttl):
    try:
        cache.set(key, value, ttl)
    except Exception:
        pass
    if len(_MEM_CACHE) >= _MEM_CACHE_MAX:
        oldest_key = min(_MEM_CACHE, key=lambda item: _MEM_CACHE[item][0])
        _MEM_CACHE.pop(oldest_key, None)
    _MEM_CACHE[key] = (time_mod.time() + ttl, value)


def _scan_limit_for_duration(duration_seconds, total_limit=_TREND_SCAN_LIMIT):
    """Scale Mongo doc cap to window length."""
    if duration_seconds <= 600:
        return min(total_limit, 500)
    if duration_seconds <= 1800:
        return min(total_limit, 1000)
    if duration_seconds <= 3600:
        return min(total_limit, 15000)
    # Plant 034 can write over 12k SQF docs per hour. Keep full range before
    # per-tag downsampling; a small cap makes charts show only one time slice.
    return min(total_limit, max(30000, int(duration_seconds / 3600 * 30000)))


def _trend_cache_key(plant_code, machine_id, range_start, range_end, chart_key=""):
    # For past windows use exact end time — they're immutable, no bucketing needed.
    # For live windows (today) round to 30s so consecutive auto-refresh hits cache.
    now_ist = datetime.now(IST)
    is_today = range_end is not None and range_end.date() >= now_ist.date()
    if is_today and range_end is not None:
        import math

        bucket = math.floor(range_end.timestamp() / 30) * 30
    else:
        bucket = int(range_end.timestamp()) if range_end else None
    raw = f"ftd|v9|{plant_code}|{machine_id}|{range_start}|{bucket}|{chart_key}"
    return "ftd_" + hashlib.md5(raw.encode()).hexdigest()


def _is_today_window(range_start, range_end):
    """True when the requested window includes today's IST date."""
    if not range_start or not range_end:
        return False
    now_ist = datetime.now(IST)
    return range_start.date() <= now_ist.date() <= range_end.date()


def _has_any_data_today(collection, machine_id, max_time_ms=3000):
    """Fast check: does this machine have any telemetry for today (IST)?"""
    if collection is None or not machine_id:
        return True
    match = re.match(r"^SQF(\d+)$", _normalize_machine_id(machine_id))
    n = int(match.group(1)) if match else 1
    topics = {
        f"factory/opcua/SQF{n}",
        f"factory/opcua/SQF_{n}",
        f"factory/opcua/SQF-{n:02d}",
    }
    now_ist = datetime.now(IST)
    today_start = datetime.combine(now_ist.date(), time(0, 0, 0), tzinfo=IST)
    today_end = today_start + timedelta(days=1)
    query = {"topic": {"$in": list(topics)}}
    try:
        oid_start = ObjectId.from_datetime(
            today_start.astimezone(timezone.utc).replace(tzinfo=None)
        )
        oid_end = ObjectId.from_datetime(
            today_end.astimezone(timezone.utc).replace(tzinfo=None)
        )
        query["_id"] = {"$gte": oid_start, "$lt": oid_end}
        return collection.count_documents(query, maxTimeMS=max_time_ms) > 0
    except Exception:
        return True


SHIFT_LABELS = {
    "A": "A — 08:00 to 16:00",
    "B": "B — 16:00 to 00:00",
    "C": "C — 00:00 to 08:00",
    "FULL": "Full shift (08:00 to 08:00)",
}

CHART_COLORS = {
    "pv": "#f5a623",
    "sp": "#e2e8f0",
    "cp_pv": "#26d07c",
    "agit": "#38bdf8",
    "oil": "#22d3ee",
    "rpm": "#a78bfa",
    "alarm": "#f87171",
    "power": "#facc15",
}


def _parse_date_param(value):
    if not value:
        return None
    try:
        return datetime.strptime(str(value).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _parse_time_param(value):
    """Parse HH:MM or HH:MM:SS → time, else None."""
    if value is None:
        return None
    raw = str(value).strip()
    if not raw:
        return None
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(raw, fmt).time()
        except ValueError:
            continue
    return None


def _shift_times(shift_code):
    """Return (start_time, end_time) for a shift letter. end may be next day."""
    shift_code = (shift_code or "A").upper()
    if shift_code == "B":
        return time(16, 0, 0), time(0, 0, 0)
    if shift_code == "C":
        return time(0, 0, 0), time(8, 0, 0)
    if shift_code == "FULL":
        return time(8, 0, 0), time(8, 0, 0)
    return time(8, 0, 0), time(16, 0, 0)


def _range_from_date_times(selected_date, start_t, end_t):
    """IST window from calendar date + from/to times (overnight OK)."""
    if not selected_date or start_t is None or end_t is None:
        return None, None

    range_start = datetime.combine(selected_date, start_t, tzinfo=IST)
    range_end = datetime.combine(selected_date, end_t, tzinfo=IST)
    # Overnight / full-day: end <= start → roll end to next day
    if range_end <= range_start:
        range_end += timedelta(days=1)

    if range_start >= range_end:
        return None, None
    return range_start, range_end


def _shift_range_from_date_shift(selected_date, shift_code):
    """IST window for one calendar date + shift letter."""
    if not selected_date:
        return None, None
    start_t, end_t = _shift_times(shift_code)
    return _range_from_date_times(selected_date, start_t, end_t)


def _live_hour_range():
    """Default live window — last 60 minutes (matches reference UI)."""
    now_ist = datetime.now(IST)
    return now_ist - timedelta(hours=1), now_ist


def _resolve_trend_window(request):
    # Support both single `date` and explicit `start_date`/`end_date` (charge no mode)
    start_date = _parse_date_param(
        request.GET.get("start_date") or request.GET.get("date")
    )
    end_date = _parse_date_param(request.GET.get("end_date")) or start_date
    selected_date = start_date  # backward compat alias

    shift_code = (request.GET.get("shift") or "A").strip().upper()
    time_from = _parse_time_param(
        request.GET.get("time_from") or request.GET.get("from_time")
    )
    time_to = _parse_time_param(
        request.GET.get("time_to") or request.GET.get("to_time")
    )

    # 1. start_date + end_date + explicit times: cross-date window (charge no)
    if start_date and end_date and time_from is not None and time_to is not None:
        range_start = datetime.combine(start_date, time_from, tzinfo=IST)
        range_end = datetime.combine(end_date, time_to, tzinfo=IST)
        if range_end <= range_start:
            range_end += timedelta(days=1)
        if range_start >= range_end:
            return None, None
        return range_start, range_end

    # 2. Explicit date range (multi-day or full day) without specific times
    if start_date and end_date and start_date != end_date:
        range_start = datetime.combine(start_date, time(0, 0, 0), tzinfo=IST)
        range_end = datetime.combine(end_date, time(23, 59, 59), tzinfo=IST)
        if range_start >= range_end:
            return None, None
        return range_start, range_end

    # 3. Single date + shift preset
    if selected_date:
        return _shift_range_from_date_shift(selected_date, shift_code)

    if request.GET.get("today_shift") == "1":
        now_ist = datetime.now(IST)
        range_start = datetime.combine(now_ist.date(), time(8, 0, 0), tzinfo=IST)
        if now_ist < range_start:
            range_start -= timedelta(days=1)
        return range_start, now_ist

    return _live_hour_range()


def _scan_trend_docs_across_window(
    collection,
    machine_id,
    range_start,
    range_end,
    total_limit=_TREND_SCAN_LIMIT,
    slices=_TREND_SCAN_SLICES,
    max_time_ms=_TREND_SCAN_MAX_MS,
    plant_code=None,
    tag_names=None,
):
    """
    Fetch SQF docs for the filter window with minimal round-trips.
    One indexed _id-range query handles typical shift windows; 3+ slices only
    for very long ranges (full day / overnight / multi-shift charge windows).
    """
    if not range_start or not range_end or range_end <= range_start:
        return []

    duration = (range_end - range_start).total_seconds()
    doc_limit = _scan_limit_for_duration(duration, total_limit)

    if duration <= _LONG_WINDOW_SECONDS:
        return _scan_machine_docs_in_range(
            collection,
            machine_id,
            range_start,
            range_end,
            limit=doc_limit,
            max_time_ms=max_time_ms,
            plant_code=plant_code,
            tag_names=tag_names,
        )

    # For long windows (charge reports spanning overnight, full-day, etc.)
    # use more slices with higher per-slice timeout so early parts of the
    # window are not starved by the low default max_time_ms.
    if duration > 24 * 3600:
        n = 4
    elif duration > 12 * 3600:
        n = 3
    else:
        n = min(max(2, int(slices)), 3)

    per_slice = max(500, doc_limit // n)
    # 10s per slice is enough for indexed topic+_id queries.
    # Paths 2/3 only run when path 1 finds nothing so no cascade penalty.
    slice_ms = min(30000, max_time_ms)
    seen = set()
    docs = []

    for i in range(n):
        t0 = range_start + timedelta(seconds=duration * i / n)
        t1 = range_start + timedelta(seconds=duration * (i + 1) / n)
        if t1 <= t0:
            continue
        try:
            batch = _scan_machine_docs_in_range(
                collection,
                machine_id,
                t0,
                t1,
                limit=per_slice,
                max_time_ms=slice_ms,
                plant_code=plant_code,
                tag_names=tag_names,
            )
        except Exception:
            continue
        for doc in batch or []:
            oid = doc.get("_id")
            if oid in seen:
                continue
            seen.add(oid)
            docs.append(doc)
            if len(docs) >= doc_limit:
                return docs
    return docs


def _build_trend_point_cache(  # pylint: disable=too-many-arguments
    trend_docs,
    tag_variant_lists,
    machine_id,
    machine_topics,
    range_start,
    range_end,
    max_points=TREND_DOWNSAMPLE_MAX,
    sample_interval_seconds=None,
):
    """One Mongo doc scan → sampled or downsampled points per tag."""
    tag_set = set()
    for variants in tag_variant_lists:
        for tag in variants or []:
            if tag:
                tag_set.add(tag)
    if not tag_set:
        return {}

    machine_id = _normalize_machine_id(machine_id)
    start_ms = int(range_start.timestamp() * 1000) if range_start else None
    end_ms = int(range_end.timestamp() * 1000) if range_end else None
    filtered = start_ms is not None and end_ms is not None
    cp_tags = {
        tag
        for variants in tag_variant_lists
        for tag in variants or []
        if tag and tag.upper().endswith(("_CP_PV", "_CP_SP"))
    }
    bare_suffixes = _bare_tag_suffixes(tag_set, machine_id)
    topic_set = set(machine_topics) if machine_topics else None
    by_tag = defaultdict(list)

    for doc in trend_docs:
        doc_topic = doc.get("topic")
        if (
            doc_topic
            and topic_set
            and not _topic_matches_machine(doc_topic, machine_id, topic_set)
        ):
            continue

        record = _record_from_doc(doc)
        if not record:
            continue

        tag = record.get("name") or ""
        cache_key = tag if tag in tag_set else None
        if not cache_key:
            cache_key = _canonical_tag_name(tag, machine_id, tag_set, bare_suffixes)
            if not cache_key:
                continue
            legacy = _legacy_tag_prefix(machine_id)
            if (
                not doc_topic
                and tag in bare_suffixes
                and not tag.startswith(f"{machine_id}_")
                and not (legacy and str(tag).startswith(legacy))
            ):
                continue

        ts = _doc_chart_ms(doc, record=record)
        val = _record_numeric_value(record)
        if ts is None or val is None:
            continue
        if cache_key in cp_tags:
            val = _normalize_cp_value(val)
            if val is None:
                continue
        if filtered and (ts < start_ms or ts >= end_ms):
            continue
        by_tag[cache_key].append({"x": ts, "y": val})

    cache = {}
    for tag, points in by_tag.items():
        points = sorted(points, key=lambda item: item["x"])
        if sample_interval_seconds and start_ms is not None and end_ms is not None:
            step_ms = sample_interval_seconds * 1000
            first_tick = ((start_ms + step_ms - 1) // step_ms) * step_ms
            sampled = []
            index = 0
            latest = None
            for tick in range(first_tick, end_ms, step_ms):
                while index < len(points) and points[index]["x"] < tick:
                    index += 1
                if index < len(points) and points[index]["x"] < tick + step_ms:
                    latest = points[index]["y"]
                    index += 1
                if latest is not None:
                    sampled.append({"x": tick, "y": latest})
            cache[tag] = sampled
        else:
            cache[tag] = _downsample_points(points, max_points=max_points)
    return cache


def _pick_from_cache(cache, tag_variants):
    for tag in tag_variants or []:
        points = cache.get(tag)
        if points:
            return points
    return []


def _trend_series(
    cache,
    tag_variants,
):
    return _pick_from_cache(cache, tag_variants)


def _chart_entry(key, title, unit, series):
    valid = [s for s in series if s.get("data")]
    if not valid:
        return None
    return {
        "key": key,
        "title": title,
        "unit": unit,
        "series": valid,
    }


def _line_series(name, data, color, dash_style="Solid"):
    return {
        "name": name,
        "data": data,
        "color": color,
        "dashStyle": dash_style,
    }


def _build_chart_grid(
    machine_id,
    trend_cache,
    metric_variants,
    matched_metrics,
    tag_lookup,
    requested_chart=None,
):
    machine_id = _normalize_machine_id(machine_id)

    def tags_for(metric_keys, canonical_suffix):
        if isinstance(metric_keys, str):
            metric_keys = [metric_keys]
        seen = set()
        ordered = []

        def add(items):
            for tag in items or []:
                if tag and tag not in seen:
                    seen.add(tag)
                    ordered.append(tag)

        for key in metric_keys:
            matched = matched_metrics.get(key)
            if matched:
                add([matched])
            add(metric_variants.get(key))
        if not ordered:
            add(tag_lookup.get(f"{machine_id}_{canonical_suffix}", []))
        return ordered

    def pv_sp_chart(  # pylint: disable=too-many-arguments
        key, title, unit, pv_key, sp_key, pv_suffix, sp_suffix, pv_color
    ):
        pv_data = _trend_series(cache, tags_for(pv_key, pv_suffix))
        sp_data = _trend_series(cache, tags_for(sp_key, sp_suffix))
        return _chart_entry(
            key,
            title,
            unit,
            [
                _line_series("PV", pv_data, pv_color),
                _line_series("SP", sp_data, CHART_COLORS["sp"], "Dash"),
            ],
        )

    cache = trend_cache
    charts = []

    build_temp = requested_chart in (None, "", "temp")
    build_cp = requested_chart in (None, "", "cp")
    build_agit = requested_chart in (None, "", "agit")
    build_oil_temp = requested_chart in (None, "", "oil_temp")
    build_rpm = requested_chart in (None, "", "rpm")
    build_alarms = requested_chart in (None, "", "alarms")
    build_optional = requested_chart in (None, "") or requested_chart in {
        "oil_level",
        "gas_pressure",
        "intake_air",
        "stack_temp",
        "diff_pressure",
        "power",
    }

    if build_temp:
        charts.append(
            pv_sp_chart(
                "temp",
                "Furnace Temperature",
                "°C",
                "temp_pv",
                "temp_sp",
                "FURNACE_TEMP_PV",
                "FURNACE_TEMP_SP",
                CHART_COLORS["pv"],
            )
        )
    if build_cp:
        charts.append(
            pv_sp_chart(
                "cp",
                "Carbon Potential",
                "%",
                "cp_pv",
                "cp_sp",
                "FURNACE_CP_PV",
                "FURNACE_CP_SP",
                CHART_COLORS["cp_pv"],
            )
        )
    if build_agit:
        agit_pv = _trend_series(
            cache, tag_lookup.get(f"{machine_id}_AGIT_SPEED_PV", [])
        )
        agit_sp = _trend_series(
            cache, tag_lookup.get(f"{machine_id}_AGIT_SPEED_SP", [])
        )
        charts.append(
            _chart_entry(
                "agit",
                "Agitator Speed",
                "RPM",
                [
                    _line_series("PV", agit_pv, CHART_COLORS["agit"]),
                    _line_series("SP", agit_sp, CHART_COLORS["sp"], "Dash"),
                ],
            )
        )
    if build_oil_temp:
        oil_l = _trend_series(
            cache, tags_for(["oil_temp_l_pv", "oil_temp_pv"], "OIL_TEMP_L_PV")
        )
        oil_r = _trend_series(cache, tags_for("oil_temp_r_pv", "OIL_TEMP_R_PV"))
        oil_sp = _trend_series(cache, tags_for("oil_temp_sp", "OIL_TEMP_SP"))
        charts.append(
            _chart_entry(
                "oil_temp",
                "Oil Temperature",
                "°C",
                [
                    _line_series("Left PV", oil_l, CHART_COLORS["oil"]),
                    _line_series("Right PV", oil_r, "#38bdf8"),
                    _line_series("SP", oil_sp, CHART_COLORS["sp"], "Dash"),
                ],
            )
        )
    if build_rpm:
        rpm_data = _trend_series(cache, tag_lookup.get(f"{machine_id}_Furnace_RPM", []))
        charts.append(
            _chart_entry(
                "rpm",
                "Furnace RPM",
                "RPM",
                [_line_series("PV", rpm_data, CHART_COLORS["rpm"])],
            )
        )

    optional_charts = [
        (
            "oil_level",
            "Oil Level",
            "%",
            ["OIL_LEVEL_PV", "OIL_LEVEL"],
            CHART_COLORS["power"],
        ),
        (
            "gas_pressure",
            "Gas Pressure",
            "mbar",
            ["GAS_PRESSURE_PV", "GAS_PRESSURE"],
            "#f472b6",
        ),
        ("intake_air", "Intake Air Temp", "°C", ["INTAKE_AIR_TEMP_PV"], "#84cc16"),
        ("stack_temp", "Stack Temp", "°C", ["STACK_TEMP_PV"], "#ef4444"),
        (
            "diff_pressure",
            "Differential Pressure",
            "Pa",
            ["DIFF_PRESSURE_PV", "DIFFERENTIAL_PRESSURE_PV"],
            "#60a5fa",
        ),
        (
            "power",
            "Power Consumption",
            "kW",
            ["POWER_KW", "POWER_CONSUMPTION", "FURNACE_POWER_KW"],
            CHART_COLORS["power"],
        ),
    ]

    if build_optional:
        for key, title, unit, suffixes, color in optional_charts:
            if requested_chart not in (None, "") and requested_chart != key:
                continue
            tag_names = _machine_tag_variants(machine_id, suffixes)
            data = _trend_series(cache, tag_names)
            charts.append(
                _chart_entry(
                    key,
                    title,
                    unit,
                    [_line_series("PV", data, color)],
                )
            )

    if build_alarms:
        alarm_series = []
        alarm_colors = ["#f87171", "#fb923c", "#60a5fa", "#4ade80"]
        for idx, alarm in enumerate(["Alarm1", "Alarm2", "Alarm3", "Alarm4"], start=1):
            alarm_data = _trend_series(
                cache,
                tag_lookup.get(
                    f"{machine_id}_{alarm}", [alarm, f"{machine_id}_{alarm}"]
                ),
            )
            if alarm_data:
                alarm_series.append(
                    _line_series(
                        f"Alarm {idx}",
                        alarm_data,
                        alarm_colors[idx - 1],
                    )
                )

        charts.append(
            _chart_entry(
                "alarms",
                "Alarm Status",
                "",
                alarm_series,
            )
        )

    return [chart for chart in charts if chart and chart["series"]]


@mongo_login_required
@require_GET
def furnace_trend_charge_nos(request):
    """Return charge nos from heat_treatment for a given date range and machine."""
    plant_code = resolve_plant_code(
        (request.GET.get("plant_code") or request.GET.get("plant") or "").strip()
    )
    if not plant_code:
        plant_code = (request.session.get("plant_code") or "").strip()
    if not plant_code:
        return JsonResponse({"error": "Plant required."}, status=400)

    start_date = _parse_date_param(
        request.GET.get("start_date") or request.GET.get("date")
    )
    end_date = _parse_date_param(request.GET.get("end_date")) or start_date
    machine_id = (request.GET.get("machine") or "").strip()

    if not start_date:
        return JsonResponse({"charges": []})

    try:
        import re as _re

        db = get_db_connection_machine(plant_code)
        collection = db["heat_treatment"]

        # start_time is stored as UTC datetime (MongoDB $date).
        # Convert IST day window → UTC for the query.
        # IST = UTC + 5:30, so midnight IST = UTC 18:30 previous day.
        ist_offset = timedelta(hours=5, minutes=30)
        day_start_utc = datetime.combine(start_date, time(0, 0, 0)) - ist_offset
        day_end_utc = datetime.combine(end_date, time(23, 59, 59)) - ist_offset

        query: dict = {"start_time": {"$gte": day_start_utc, "$lte": day_end_utc}}

        docs = list(
            collection.find(
                query,
                {
                    "chargeno": 1,
                    "start_time": 1,
                    "end_time": 1,
                    "scanned_machine": 1,
                    "_id": 0,
                },
            )
            .sort("start_time", 1)
            .limit(500)
        )

        # Build machine number variants for soft-filtering.
        # machine_id from UI: "SQF1","SQF4" etc.
        # DB stores: "SQF-01","SQF-04","SQF-1" etc.
        def _machine_variants(mid):
            if not mid:
                return set()
            mid_up = mid.upper().replace("-", "").replace("_", "")
            variants = {mid_up}
            m = _re.search(r"([A-Z]+)(\d+)$", mid_up)
            if m:
                prefix, digits = m.group(1), m.group(2)
                num = int(digits)
                for pfx in [prefix, prefix + "-", prefix + "_"]:
                    variants.add(f"{pfx}{num}")
                    variants.add(f"{pfx}{num:02d}")
            return variants

        machine_variants = _machine_variants(machine_id)

        def _matches_machine(scanned_raw):
            if not scanned_raw:
                return True  # no field → include all
            if not machine_variants:
                return True  # no filter → include all
            scanned_norm = scanned_raw.upper().replace("-", "").replace("_", "")
            return any(v in scanned_norm or scanned_norm in v for v in machine_variants)

        def _utc_to_ist(v):
            """Naive UTC datetime → naive IST datetime."""
            if not isinstance(v, datetime):
                return None
            return v + ist_offset

        charges = []
        seen: set = set()
        for doc in docs:
            cno = str(doc.get("chargeno") or "").strip()
            if not cno or cno in seen:
                continue
            if not _matches_machine(doc.get("scanned_machine")):
                continue
            seen.add(cno)

            st_ist = _utc_to_ist(doc.get("start_time"))
            et_ist = _utc_to_ist(doc.get("end_time"))

            charges.append(
                {
                    "chargeno": cno,
                    "start_time": st_ist.strftime("%H:%M") if st_ist else "",
                    "end_time": et_ist.strftime("%H:%M") if et_ist else "",
                    "start_dt": st_ist.strftime("%Y-%m-%dT%H:%M:%S") if st_ist else "",
                    "end_dt": et_ist.strftime("%Y-%m-%dT%H:%M:%S") if et_ist else "",
                }
            )

        return JsonResponse({"charges": charges, "total": len(charges)})

    except Exception as exc:
        return JsonResponse({"error": str(exc), "charges": []}, status=500)


@mongo_login_required
@require_GET
def furnace_trend_dashboard_page(request):
    """Render SQF trend grid dashboard."""
    # Resolve plant code from request (GET or session) so page respects
    # explicit `plant_code` query params and matches other dashboards.
    session_plant = (get_plant_code(request) or "").strip()
    session_name = (request.session.get("plant_name") or "").strip()

    furnace_options = [{"id": "SQF1", "label": "SQF-1"}]
    default_machine = "SQF1"

    # Respect explicit machine query parameter when building options
    requested = _normalize_machine_id(request.GET.get("machine"))

    if session_plant:
        try:
            opts = get_plant_sqf_options(session_plant, selected=requested)
            if opts:
                # Pass full option dicts so templates or client can access
                # metadata like `selected` if needed.
                furnace_options = opts
                default_machine = next(
                    (o["id"] for o in opts if o.get("selected")),
                    opts[0]["id"],
                )
        except Exception:
            log_traceability(
                f"Error discovering SQF machines: {traceback.format_exc()}"
            )

    plant_options = []
    if session_plant:
        plant_options.append(
            {
                "code": session_plant,
                "name": get_plant_display(session_plant, session_name),
            }
        )
    for code, name in sorted(PLANT_NAMES.items()):
        if code != session_plant:
            plant_options.append({"code": code, "name": name})

    today_ist = datetime.now(IST)
    default_date = today_ist.date().isoformat()
    default_time_from = "08:00"
    default_time_to = today_ist.strftime("%H:%M")

    return render(
        request,
        "Furnace/furnace_trend_dashboard.html",
        {
            "plant_options": plant_options,
            "default_plant_code": session_plant,
            "furnace_options": furnace_options,
            "default_machine": default_machine,
            "default_date": default_date,
            "default_time_from": default_time_from,
            "default_time_to": default_time_to,
            "shift_options": [
                {"code": code, "label": label} for code, label in SHIFT_LABELS.items()
            ],
        },
    )


@mongo_login_required
@require_GET
def furnace_trend_dashboard_data(request):
    """GET trend grid data for one SQF furnace."""
    plant_code = resolve_plant_code(
        (request.GET.get("plant_code") or request.GET.get("plant") or "").strip()
    )
    if not plant_code:
        plant_code = (request.session.get("plant_code") or "").strip()
    if not plant_code:
        return JsonResponse({"error": "Plant is required."}, status=400)

    machine_id = _normalize_machine_id(request.GET.get("machine", "SQF1"))

    try:
        range_start, range_end = _resolve_trend_window(request)
        requested_chart = (request.GET.get("chart") or "").strip()

        # Past shifts immutable → long cache. Today live → short.
        now_ist = datetime.now(IST)
        is_past = range_end is not None and range_end.date() < now_ist.date()
        cache_ttl = _CACHE_TTL_PAST if is_past else _CACHE_TTL_TODAY
        cache_key = _trend_cache_key(
            plant_code, machine_id, range_start, range_end, requested_chart
        )

        cached = _cache_get_safe(cache_key)
        if cached:
            return JsonResponse(cached, safe=False)

        db = get_db_connection_machine(plant_code)
        sqf_data = _get_sqf_collection(db, plant_code=plant_code)
        machine_topics = _machine_topics(machine_id)
        metric_variants = _furnace_metric_tag_variants(machine_id)

        auxiliary_tag_suffixes = {
            "AGIT_SPEED_PV": ["AGIT_SPEED_PV"],
            "AGIT_SPEED_SP": ["AGIT_SPEED_SP"],
            "Furnace_RPM": ["FURNACE_RPM", "Furnace_RPM"],
        }
        alarm_tags = ["Alarm1", "Alarm2", "Alarm3", "Alarm4"]
        requested_chart = (request.GET.get("chart") or "").strip()

        tag_lookup = {}
        for metric_key, variants in metric_variants.items():
            suffix = FURNACE_CANONICAL_SUFFIX.get(metric_key)
            if suffix:
                tag_lookup[f"{machine_id}_{suffix}"] = variants
            elif metric_key == "oil_temp_pv":
                tag_lookup[f"{machine_id}_OIL_TEMP_L_PV"] = variants

        for suffix, variants in auxiliary_tag_suffixes.items():
            names = _machine_tag_variants(machine_id, variants)
            tag_lookup[f"{machine_id}_{suffix}"] = names

        for alarm in alarm_tags:
            canonical = f"{machine_id}_{alarm}"
            tag_lookup[canonical] = [canonical, alarm]

        optional_tag_suffixes = [
            ["OIL_LEVEL_PV", "OIL_LEVEL"],
            ["GAS_PRESSURE_PV", "GAS_PRESSURE"],
            ["INTAKE_AIR_TEMP_PV"],
            ["STACK_TEMP_PV"],
            ["DIFF_PRESSURE_PV", "DIFFERENTIAL_PRESSURE_PV"],
            ["POWER_KW", "POWER_CONSUMPTION", "FURNACE_POWER_KW"],
        ]
        optional_tag_variants = [
            _machine_tag_variants(machine_id, suffixes)
            for suffixes in optional_tag_suffixes
        ]
        all_chart_tags = list(
            dict.fromkeys(
                tag
                for variants in [
                    *metric_variants.values(),
                    *tag_lookup.values(),
                    *optional_tag_variants,
                ]
                for tag in variants
            )
        )

        chart_tag_groups = {
            "temp": metric_variants.get("temp_pv", [])
            + metric_variants.get("temp_sp", []),
            "cp": metric_variants.get("cp_pv", []) + metric_variants.get("cp_sp", []),
            "agit": tag_lookup.get(f"{machine_id}_AGIT_SPEED_PV", [])
            + tag_lookup.get(f"{machine_id}_AGIT_SPEED_SP", []),
            "oil_temp": tag_lookup.get(f"{machine_id}_OIL_TEMP_L_PV", [])
            + tag_lookup.get(f"{machine_id}_OIL_TEMP_R_PV", [])
            + tag_lookup.get(f"{machine_id}_OIL_TEMP_SP", []),
            "rpm": tag_lookup.get(f"{machine_id}_Furnace_RPM", []),
            "alarms": alarm_tags + [f"{machine_id}_{alarm}" for alarm in alarm_tags],
        }
        scan_tags = chart_tag_groups.get(requested_chart)
        if not requested_chart:
            scan_tags = all_chart_tags

        # Always run the window scan — the topic+_id indexed query is fast
        # enough that a pre-check gate adds more latency than it saves.
        # The skip-today gate was causing the "last 5 minutes" bug: when
        # _has_any_data_today returned False (clock skew in _id), the scan
        # was bypassed and only the latest 1500 docs were used.
        fallback = False
        if range_start and range_end:
            duration_s = (range_end - range_start).total_seconds()
            # Tight timeout — topic+_id indexed queries are fast.
            adaptive_max_ms = 10000 if duration_s > 6 * 3600 else _TREND_SCAN_MAX_MS
            trend_docs = _scan_trend_docs_across_window(
                sqf_data,
                machine_id,
                range_start,
                range_end,
                max_time_ms=adaptive_max_ms,
                plant_code=plant_code,
                tag_names=scan_tags,
            )
            if not trend_docs and _is_today_window(range_start, range_end):
                try:
                    latest_docs = _scan_machine_docs(
                        sqf_data,
                        machine_id,
                        limit=400,
                        max_time_ms=8000,
                        plant_code=plant_code,
                    )
                    if latest_docs:
                        trend_docs = latest_docs
                        fallback = True
                        # Keep the original requested window — do NOT override
                        # range_start/range_end with the data extent, as that
                        # causes the "last 5 minutes" bug on the chart x-axis.
                except Exception:
                    pass
        else:
            # No explicit range — use latest docs as live fallback
            trend_docs = _scan_machine_docs(
                sqf_data,
                machine_id,
                limit=1500,
                max_time_ms=8000,
                plant_code=plant_code,
            )

        if not range_start or not range_end:
            range_start, range_end = _live_hour_range()

        tag_variant_lists = list(tag_lookup.values())
        for metric_key, variants in metric_variants.items():
            tag_variant_lists.append(variants)
        tag_variant_lists.extend(optional_tag_variants)

        trend_cache = _build_trend_point_cache(
            trend_docs,
            tag_variant_lists,
            machine_id,
            machine_topics,
            range_start,
            range_end,
            sample_interval_seconds=(
                _TREND_SAMPLE_INTERVAL_SECONDS
                if (range_end - range_start).total_seconds() <= 24 * 60 * 60
                else None
            ),
        )

        charts = _build_chart_grid(
            machine_id,
            trend_cache,
            metric_variants,
            {},
            tag_lookup,
            requested_chart=requested_chart,
        )

        if not charts:
            try:
                log_traceability(
                    request=request,
                    message=(
                        f"No charts for machine={machine_id} plant={plant_code} "
                        f"window={range_start}..{range_end} docs={len(trend_docs)}"
                    ),
                    level=0,
                    plant_code=plant_code,
                )
            except Exception:
                pass

        payload = {
            "machine_id": machine_id,
            "machine_label": _machine_display_label(machine_id),
            "last_update": _format_dt(range_end),
            "window": {
                "start": _format_dt(range_start),
                "end": _format_dt(range_end),
                "start_ms": int(range_start.timestamp() * 1000),
                "end_ms": int(range_end.timestamp() * 1000),
            },
            "charts": charts,
            "fallback": fallback,
        }
        if fallback:
            payload["fallback_message"] = (
                "No data for selected window — showing latest available telemetry."
            )
        _cache_set_safe(cache_key, payload, cache_ttl)
        return JsonResponse(payload)

    except Exception as exc:
        try:
            log_traceability(
                request=request,
                message=f"furnace_trend_dashboard_data failed: {traceback.format_exc()}",
                level=0,
                plant_code=plant_code,
            )
        except Exception:
            pass
        return JsonResponse({"error": str(exc)}, status=500)
