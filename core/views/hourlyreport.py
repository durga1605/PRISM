"""Hourly machine part count report via MT-Link API."""

import logging
import time as time_mod
import traceback
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests
from django.conf import settings
from django.contrib import messages
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect, render
from requests.auth import HTTPBasicAuth

from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability
from core.views.mainviews import mongo_login_required

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)


def _ensure_aware(dt, default_tz=timezone.utc):
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=default_tz)
    return dt


def _parse_api_datetime(value):
    if value is None:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return _ensure_aware(dt)
    except (TypeError, ValueError):
        return None


def _parse_part_value(raw):
    if raw is None:
        return None
    try:
        if isinstance(raw, (int, float)):
            return int(raw)
        s = str(raw).strip()
        if s == "":
            return None
        return int(float(s)) if "." in s else int(s)
    except (ValueError, TypeError):
        return None


def _event_datetime_for_log(log):
    return _parse_api_datetime(
        log.get("end") or log.get("timestamp") or log.get("start")
    )


def _log_overlaps_local_window(log, local_start, local_end, local_tz):
    if local_tz is None or local_start is None or local_end is None:
        return True

    start_dt = _parse_api_datetime(log.get("start"))
    end_dt = _parse_api_datetime(log.get("end"))
    timestamp_dt = _parse_api_datetime(log.get("timestamp"))

    if start_dt is not None and end_dt is not None:
        start_local = start_dt.astimezone(local_tz)
        end_local = end_dt.astimezone(local_tz)
        return start_local < local_end and end_local >= local_start

    if timestamp_dt is not None:
        ts_local = timestamp_dt.astimezone(local_tz)
        return local_start <= ts_local < local_end

    if start_dt is not None:
        start_local = start_dt.astimezone(local_tz)
        return start_local < local_end

    return False


def _count_counter_values(values):
    if not values:
        return 0
    segments = []
    cur = [values[0]]
    for i in range(1, len(values)):
        if values[i] < values[i - 1]:
            segments.append(cur)
            cur = [values[i]]
        else:
            cur.append(values[i])
    segments.append(cur)
    total_count = 0
    for seg in segments:
        if len(seg) == 1:
            total_count += 1
        else:
            total_count += seg[-1] - seg[0] + 1
    return max(0, total_count)


def _hour_key_for_log(log, ist):
    dt = _event_datetime_for_log(log)
    if dt is None:
        return None
    dt_ist = dt.astimezone(ist)
    return dt_ist.strftime("%Y-%m-%d %H:00")


def _fetch_api_logs_for_machine(machine, start_utc, end_utc, timeout=None):
    api_url = f"{settings.MTLINK_API_BASE_URL}/{machine}/monitorings/PartsNum_path1_{machine}/logs"
    api_url2 = f"{settings.MTLINK_API_BASE_URL}/{machine}/monitorings/PartCounter_{machine}/logs"
    req_timeout = timeout or getattr(settings, "MTLINK_API_TIMEOUT", 10)

    params = {
        "start": start_utc.isoformat().replace("+00:00", "Z"),
        "end": end_utc.isoformat().replace("+00:00", "Z"),
    }

    logs_all = []
    for url in (api_url, api_url2):
        try:
            response = requests.get(
                url,
                auth=HTTPBasicAuth(
                    settings.MTLINK_API_USERNAME,
                    settings.MTLINK_API_PASSWORD,
                ),
                params=params,
                timeout=req_timeout,
            )
            response.raise_for_status()
            logs_json = response.json()
            logs = logs_json if isinstance(logs_json, list) else []
            if not logs:
                continue
            logs_all.extend(logs)
            # First URL with data is enough — skip 2nd slow call.
            break
        except Exception:
            log_traceability(
                f"Hourly report API error for {machine} at {url}: {traceback.format_exc()}"
            )
    return logs_all


def _hour_key_in_range(hour_key, min_hour, end_ist):
    """True if hour bucket started before end (includes current hour when end=now)."""
    if not hour_key or hour_key < min_hour:
        return False
    try:
        hour_start = datetime.strptime(hour_key, "%Y-%m-%d %H:00").replace(
            tzinfo=end_ist.tzinfo
        )
    except ValueError:
        return False
    return hour_start < end_ist


def _build_hourly_counts(machine, start_utc, end_utc, ist, timeout=None):
    try:
        logs = _fetch_api_logs_for_machine(machine, start_utc, end_utc, timeout=timeout)
        if not logs:
            return {}

        hour_map = {}
        for log in logs:
            hour = _hour_key_for_log(log, ist)
            if not hour:
                continue
            hour_map.setdefault(hour, [])
            hour_map[hour].append(log)

        start_ist = start_utc.astimezone(ist)
        end_ist = end_utc.astimezone(ist)
        min_hour = start_ist.strftime("%Y-%m-%d %H:00")

        counts = {}
        for hour, hour_logs in hour_map.items():
            if not _hour_key_in_range(hour, min_hour, end_ist):
                continue
            values = []
            for log in hour_logs:
                if _log_overlaps_local_window(log, start_utc, end_utc, ist):
                    v = _parse_part_value(log.get("value"))
                    if v is not None:
                        values.append(v)
            counts[hour] = _count_counter_values(values)
        return counts
    except Exception:
        logger.exception("Hourly count build failed for %s", machine)
        return {}


def _get_hourly_data_api(machines, start_utc, end_utc, ist, overall_timeout=22):
    """Fetch MT-Link logs (UTC) → hour buckets in IST. Hard overall deadline."""
    if not machines:
        return {}
    max_workers = min(10, max(1, len(machines)))
    api_timeout = min(6, int(getattr(settings, "MTLINK_API_TIMEOUT", 10)))
    machine_hour_map = {m: {} for m in machines}
    deadline = time_mod.monotonic() + overall_timeout

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(
                _build_hourly_counts,
                machine,
                start_utc,
                end_utc,
                ist,
                api_timeout,
            ): machine
            for machine in machines
        }
        pending = set(futures.keys())
        while pending:
            remaining = deadline - time_mod.monotonic()
            if remaining <= 0:
                for fut in pending:
                    fut.cancel()
                break
            done, pending = wait(
                pending, timeout=min(remaining, 2.0), return_when=FIRST_COMPLETED
            )
            if not done:
                continue
            for fut in done:
                machine = futures[fut]
                try:
                    machine_hour_map[machine] = fut.result(timeout=0)
                except Exception:
                    logger.exception("Hourly count fetch failed for %s", machine)
                    machine_hour_map[machine] = {}
    return machine_hour_map


def _hour_spine(start_utc, end_utc, ist):
    """
    Hour keys from start → end (IST), clipped to now.
    At 09:30 IST → include 08:00 and 09:00 only (no future hours).
    """
    now_ist = datetime.now(ist)
    start_ist = start_utc.astimezone(ist).replace(minute=0, second=0, microsecond=0)
    end_ist = end_utc.astimezone(ist)
    # Never show hours after "now"
    cutoff = min(end_ist, now_ist)
    last_included = cutoff.replace(minute=0, second=0, microsecond=0)

    hours = []
    cur = start_ist
    for _ in range(48):
        if cur > last_included:
            break
        if cur >= end_ist:
            break
        hours.append(cur.strftime("%Y-%m-%d %H:00"))
        cur += timedelta(hours=1)
    return hours


def _merge_hour_maps(primary, secondary):
    """Keep primary; fill empty hours from secondary (no double-count)."""
    out = dict(primary or {})
    for hour, val in (secondary or {}).items():
        if hour not in out or not out[hour]:
            out[hour] = val
    return out


def _get_hourly_from_mongo(machines, start_utc, end_utc, ist, db):
    start_ist = start_utc.astimezone(ist)
    end_ist = end_utc.astimezone(ist)
    min_hour = start_ist.strftime("%Y-%m-%d %H:00")
    machine_set = set(machines)
    result = {m: {} for m in machines}
    events = {m: [] for m in machines}

    def _ingest(docs, m_field, ts_field, val_field):
        for doc in docs:
            m = doc.get(m_field)
            if m not in machine_set:
                continue
            ts = doc.get(ts_field)
            val = doc.get(val_field)
            if ts is None or val is None:
                continue
            dt = _parse_api_datetime(ts) if not isinstance(ts, datetime) else ts
            if dt is None:
                continue
            try:
                events[m].append((_ensure_aware(dt), int(val)))
            except (TypeError, ValueError):
                pass

    # Mbd collection
    try:
        _ingest(
            db["Mbd"]
            .find(
                {
                    "source": {"$in": list(machine_set)},
                    "timestamp": {"$gte": start_utc, "$lt": end_utc},
                    "tag": "TOTAL PART COUNT",
                },
                {"source": 1, "timestamp": 1, "value": 1},
            )
            .sort("timestamp", 1)
            .limit(80000)
            .max_time_ms(10000),
            "source",
            "timestamp",
            "value",
        )
    except Exception:
        logger.debug("Mbd hourly query failed", exc_info=True)

    # machine_data collection
    try:
        _ingest(
            db["machine_data"]
            .find(
                {
                    "machine_name": {"$in": list(machine_set)},
                    "timestamp": {"$gte": start_utc, "$lt": end_utc},
                    "total_part_count": {"$ne": None},
                },
                {"machine_name": 1, "timestamp": 1, "total_part_count": 1},
            )
            .sort("timestamp", 1)
            .limit(80000)
            .max_time_ms(10000),
            "machine_name",
            "timestamp",
            "total_part_count",
        )
    except Exception:
        logger.debug("machine_data hourly query failed", exc_info=True)

    for m in machines:
        evts = events[m]
        if not evts:
            continue
        evts.sort(key=lambda x: x[0])
        hour_map = {}
        for dt, val in evts:
            dt_ist = dt.astimezone(ist)
            hk = dt_ist.strftime("%Y-%m-%d %H:00")
            if not _hour_key_in_range(hk, min_hour, end_ist):
                continue
            hour_map.setdefault(hk, [])
            hour_map[hk].append(val)
        for hk, vals in hour_map.items():
            result[m][hk] = _count_counter_values(vals)

    return result


def _get_hourly_data(machines, start_utc, end_utc, db, ist):
    # Clip end to now — no future hours / smaller API window
    now_utc = datetime.now(timezone.utc)
    if end_utc > now_utc:
        end_utc = now_utc
    if start_utc >= end_utc:
        return [], [], machines

    cache_key = (
        f"hourly:v3:{','.join(sorted(machines))}:"
        f"{start_utc.isoformat()}:{end_utc.isoformat()}"
    )
    try:
        cached = cache.get(cache_key)
        if cached is not None:
            return cached
    except Exception:
        pass

    # 1) Mongo: Mbd + machine_data (IST buckets from stored timestamps)
    mongo_result = _get_hourly_from_mongo(machines, start_utc, end_utc, ist, db)

    # 2) MT-Link API (UTC logs → IST hours) for machines missing mongo data
    missing = [m for m in machines if not mongo_result.get(m)]
    api_result = {}
    if missing:
        # Budget: single machine more time; all machines short parallel burst
        budget = 28 if len(machines) == 1 else 20
        api_result = _get_hourly_data_api(
            missing, start_utc, end_utc, ist, overall_timeout=budget
        )

    machine_hour_map = {}
    for m in machines:
        machine_hour_map[m] = _merge_hour_maps(
            mongo_result.get(m, {}), api_result.get(m, {})
        )

    all_hours = _hour_spine(start_utc, end_utc, ist)

    rows = []
    for hour in all_hours:
        row = {"hour": hour}
        for machine in machines:
            row[machine] = machine_hour_map.get(machine, {}).get(hour, 0)
        rows.append(row)

    result = (rows, all_hours, machines)
    try:
        # Short TTL when window ends "now" (live day)
        ttl = 45 if abs((end_utc - now_utc).total_seconds()) < 120 else 120
        cache.set(cache_key, result, timeout=ttl)
    except Exception:
        pass
    return result


def _get_machines(db):
    try:
        names = [
            m
            for m in db["PMS_machine_info"].distinct("machine_name")
            if m and str(m).strip()
        ]
        return sorted(names)
    except Exception:
        logger.exception("Failed to load machine list")
        return []


def _resolve_machines(db, machine_param):
    """Return machine list — one machine if filtered, else all."""
    all_machines = _get_machines(db)
    selected = (machine_param or "").strip()
    if not selected or selected.upper() in ("ALL", "*"):
        return all_machines
    if selected in all_machines:
        return [selected]
    lower_map = {m.lower(): m for m in all_machines}
    matched = lower_map.get(selected.lower())
    if matched:
        return [matched]
    return [selected]


@mongo_login_required
def hourly_report_page(request):
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    machines = _get_machines(db)
    # Default: All machines
    default_machine = ""

    now_ist = datetime.now(IST)
    start_ist = now_ist.replace(hour=8, minute=0, second=0, microsecond=0)
    if now_ist < start_ist:
        start_ist -= timedelta(days=1)
    # Default To = now (not next-day 08:00) so UI matches existing hours
    end_ist = now_ist.replace(second=0, microsecond=0)

    default_start = start_ist.strftime("%Y-%m-%dT%H:%M")
    default_end = end_ist.strftime("%Y-%m-%dT%H:%M")

    return render(
        request,
        "Machinedashboard/hourlyreport.html",
        {
            "machines": machines,
            "default_machine": default_machine,
            "default_start": default_start,
            "default_end": default_end,
        },
    )


@mongo_login_required
def hourly_report_api(request):
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    from_str = (request.GET.get("from") or "").strip()
    to_str = (request.GET.get("to") or "").strip()
    machine_param = (request.GET.get("machine") or "").strip()

    if not from_str or not to_str:
        return JsonResponse({"error": "Missing from/to parameters"}, status=400)

    try:
        from_dt = datetime.fromisoformat(from_str)
        to_dt = datetime.fromisoformat(to_str)
    except ValueError:
        return JsonResponse(
            {"error": "Invalid datetime format. Use ISO format."}, status=400
        )

    if from_dt.tzinfo is None:
        from_dt = from_dt.replace(tzinfo=IST)
    if to_dt.tzinfo is None:
        to_dt = to_dt.replace(tzinfo=IST)

    from_dt_ist = from_dt.astimezone(IST)
    to_dt_ist = to_dt.astimezone(IST)
    now_ist = datetime.now(IST)
    # Clip To to now — never query / show future hours
    if to_dt_ist > now_ist:
        to_dt_ist = now_ist

    if from_dt_ist >= to_dt_ist:
        return JsonResponse(
            {"error": "From datetime must be before To datetime."}, status=400
        )

    span_hours = (to_dt_ist - from_dt_ist).total_seconds() / 3600.0
    if not machine_param and span_hours > 48:
        return JsonResponse(
            {
                "error": "All machines: keep range ≤ 48 hours, or pick one machine.",
            },
            status=400,
        )

    from_utc = from_dt_ist.astimezone(timezone.utc)
    to_utc = to_dt_ist.astimezone(timezone.utc)

    try:
        db = get_db_connection_machine(plant_code)
        machines = _resolve_machines(db, machine_param)

        if not machines:
            return JsonResponse({"rows": [], "columns": [], "machines": []})

        rows, _all_hours, machines = _get_hourly_data(
            machines, from_utc, to_utc, db, IST
        )

        for row in rows:
            row["_total"] = sum(row.get(m, 0) or 0 for m in machines)

        columns = [
            {
                "title": "Hour (IST)",
                "field": "hour",
                "hozAlign": "left",
                "width": 160,
                "frozen": True,
            }
        ]
        for machine in machines:
            columns.append(
                {
                    "title": machine,
                    "field": machine,
                    "hozAlign": "center",
                    "formatter": "number",
                    "width": 130,
                    "headerWordWrap": False,
                }
            )
        columns.append(
            {
                "title": "Total",
                "field": "_total",
                "hozAlign": "center",
                "formatter": "number",
                "width": 100,
                "frozen": True,
                "headerHozAlign": "center",
            }
        )

        return JsonResponse(
            {
                "rows": rows,
                "columns": columns,
                "machines": machines,
                "from": from_dt_ist.isoformat(),
                "to": to_dt_ist.isoformat(),
            }
        )
    except Exception as exc:
        logger.exception("Hourly report API failed")
        return JsonResponse({"error": f"Server error: {str(exc)}"}, status=500)
