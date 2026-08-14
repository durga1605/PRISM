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


def _iso_z(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")


def _fetch_api_logs_for_machine(machine, start_utc, end_utc, timeout=None):
    """Fetch PartsNum + PartCounter (both). Match machinedashboard behaviour."""
    urls = [
        f"{settings.MTLINK_API_BASE_URL}/{machine}/monitorings/PartsNum_path1_{machine}/logs",
        f"{settings.MTLINK_API_BASE_URL}/{machine}/monitorings/PartCounter_{machine}/logs",
    ]
    req_timeout = timeout or getattr(settings, "MTLINK_API_TIMEOUT", 10)
    params = {
        "start": _iso_z(start_utc),
        "end": _iso_z(end_utc),
    }

    logs_all = []
    for url in urls:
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
            if logs:
                logs_all.extend(logs)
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


def _part_count_for_window(logs, window_start_ist, window_end_ist, ist):
    """
    Same rules as machinedashboard.calculate_mtlink_shift_part_count:
    skip value 0, counter resets, UTC→IST overlap.
    """
    if not logs:
        return 0
    rows = []
    for log in logs:
        if not _log_overlaps_local_window(log, window_start_ist, window_end_ist, ist):
            continue
        ts_dt = _event_datetime_for_log(log)
        if not ts_dt:
            continue
        v = _parse_part_value(log.get("value"))
        if v is None or v == 0:
            continue
        rows.append((ts_dt.isoformat(), v))
    if not rows:
        return 0
    rows.sort(key=lambda x: x[0])
    return _count_counter_values([v for _, v in rows])


def _hourly_counts_from_logs(logs, start_utc, end_utc, ist):
    """Split logs into IST hour buckets → part counts."""
    if not logs:
        return {}
    start_ist = start_utc.astimezone(ist)
    end_ist = end_utc.astimezone(ist)
    hour_start = start_ist.replace(minute=0, second=0, microsecond=0)
    counts = {}
    cur = hour_start
    for _ in range(48):
        if cur >= end_ist:
            break
        nxt = cur + timedelta(hours=1)
        window_end = min(nxt, end_ist)
        n = _part_count_for_window(logs, cur, window_end, ist)
        if n:
            counts[cur.strftime("%Y-%m-%d %H:00")] = n
        cur = nxt
    return counts


def _build_hourly_counts(machine, start_utc, end_utc, ist, timeout=None):
    try:
        logs = _fetch_api_logs_for_machine(machine, start_utc, end_utc, timeout=timeout)
        return _hourly_counts_from_logs(logs, start_utc, end_utc, ist)
    except Exception:
        logger.exception("Hourly count build failed for %s", machine)
        return {}


def _get_hourly_data_api(machines, start_utc, end_utc, ist, overall_timeout=40):
    """Live MT-Link for listed machines. Collect whatever finishes in budget."""
    if not machines:
        return {}
    max_workers = min(12, max(1, len(machines)))
    api_timeout = min(8, int(getattr(settings, "MTLINK_API_TIMEOUT", 10)))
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
                break
            done, pending = wait(
                pending, timeout=min(remaining, 2.0), return_when=FIRST_COMPLETED
            )
            if not done:
                continue
            for fut in done:
                machine = futures[fut]
                try:
                    machine_hour_map[machine] = fut.result(timeout=0) or {}
                except Exception:
                    logger.exception("Hourly count fetch failed for %s", machine)
                    machine_hour_map[machine] = {}
        # Drain any already-finished after deadline without waiting on hung ones
        for fut in list(pending):
            if fut.done():
                machine = futures[fut]
                try:
                    machine_hour_map[machine] = fut.result(timeout=0) or {}
                except Exception:
                    machine_hour_map[machine] = {}
            else:
                fut.cancel()
    return machine_hour_map


def _hour_spine(start_utc, end_utc, ist):
    """
    Hour keys from start → end (IST), clipped to now.
    At 09:30 IST → include 08:00 and 09:00 only (no future hours).
    """
    now_ist = datetime.now(ist)
    start_ist = start_utc.astimezone(ist).replace(minute=0, second=0, microsecond=0)
    end_ist = end_utc.astimezone(ist)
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


def _map_has_counts(hour_map):
    return bool(hour_map) and any(v for v in hour_map.values())


def _merge_hour_maps(*maps):
    """Merge sources left→right; later non-zero wins (prefer Mbd over API)."""
    out = {}
    for mp in maps:
        for hour, val in (mp or {}).items():
            try:
                n = int(val or 0)
            except (TypeError, ValueError):
                n = 0
            if n <= 0:
                continue
            out[hour] = n
    return out


def _norm_machine_key(name):
    return (name or "").strip().upper()


def _normalize_machine_code(value):
    text = str(value or "").strip().upper()
    return "".join(ch for ch in text if ch.isalnum())


def _build_alias_map(db, machines):
    """Map source / machine_name / machine_id variants → canonical PMS name."""
    alias = {}
    for m in machines:
        alias[m] = m
        alias[_norm_machine_key(m)] = m
        alias[_normalize_machine_code(m)] = m
    try:
        for doc in db["PMS_machine_info"].find(
            {"machine_name": {"$in": list(machines)}},
            {"machine_name": 1, "machine_id": 1, "cell_id": 1},
        ):
            canon = doc.get("machine_name")
            if not canon:
                continue
            for field in ("machine_name", "machine_id", "cell_id"):
                val = doc.get(field)
                if not val:
                    continue
                alias[str(val)] = canon
                alias[_norm_machine_key(val)] = canon
                alias[_normalize_machine_code(val)] = canon
    except Exception:
        logger.debug("alias map build failed", exc_info=True)
    return alias


def _source_names_for_query(alias, machines):
    """All name variants to query in Mbd/machine_data for PMS machines."""
    names = set(machines)
    for key, canon in alias.items():
        if canon in machines and key:
            names.add(key)
    return list(names)


def _canon_machine(alias, raw):
    if not raw:
        return None
    if raw in alias:
        return alias[raw]
    return alias.get(_norm_machine_key(raw)) or alias.get(_normalize_machine_code(raw))


def _as_ist_wall(value, ist):
    """
    Mbd / machine_data timestamps treated as IST wall clocks.
    Do NOT convert UTC→IST (that shifted hours and hid rows).
    """
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        raw = str(value).strip()
        if not raw:
            return None
        try:
            cleaned = raw.replace("Z", "").split("+")[0].split(".")[0]
            dt = datetime.fromisoformat(cleaned[:19])
        except (TypeError, ValueError):
            return None
    return datetime(
        dt.year,
        dt.month,
        dt.day,
        dt.hour,
        dt.minute,
        dt.second,
        dt.microsecond,
        tzinfo=ist,
    )


def _mongo_ts_query(start_ist, end_ist, start_utc, end_utc):
    """Match IST-wall and BSON-UTC timestamp storage styles."""
    start_naive = start_ist.replace(tzinfo=None)
    end_naive = end_ist.replace(tzinfo=None)
    return {
        "$or": [
            {"timestamp": {"$gte": start_ist, "$lt": end_ist}},
            {"timestamp": {"$gte": start_naive, "$lt": end_naive}},
            {"timestamp": {"$gte": start_utc, "$lt": end_utc}},
        ]
    }


def _get_hourly_from_mbd(machines, start_utc, end_utc, ist, db, alias):
    """
    Mbd counts per IST hour (latest reading in hour):
    - tag OK PART COUNT / TOTAL PART COUNT → `value`
    - structured docs → ok_part_count / total_part_count
    """
    start_ist = start_utc.astimezone(ist)
    end_ist = end_utc.astimezone(ist)
    min_hour = start_ist.strftime("%Y-%m-%d %H:00")
    result = {m: {} for m in machines}
    events = {m: [] for m in machines}
    names = _source_names_for_query(alias, machines)
    ts_q = _mongo_ts_query(start_ist, end_ist, start_utc, end_utc)
    part_tags = ["OK PART COUNT", "TOTAL PART COUNT"]

    def _add(raw_name, ts, val):
        m = _canon_machine(alias, raw_name)
        if not m or m not in events:
            return
        dt = _as_ist_wall(ts, ist)
        if dt is None or dt < start_ist or dt >= end_ist:
            return
        try:
            v = int(val)
        except (TypeError, ValueError):
            return
        if v < 0:
            return
        events[m].append((dt, v))

    try:
        for doc in (
            db["Mbd"]
            .find(
                {
                    "$and": [
                        ts_q,
                        {
                            "$or": [
                                {
                                    "tag": {"$in": part_tags},
                                    "source": {"$in": names},
                                },
                                {
                                    "tag": {"$in": part_tags},
                                    "machine_name": {"$in": names},
                                },
                                {
                                    "machine_name": {"$in": names},
                                    "total_part_count": {"$ne": None},
                                },
                                {
                                    "machine_name": {"$in": names},
                                    "ok_part_count": {"$ne": None},
                                },
                            ]
                        },
                    ]
                },
                {
                    "source": 1,
                    "machine_name": 1,
                    "timestamp": 1,
                    "value": 1,
                    "tag": 1,
                    "total_part_count": 1,
                    "ok_part_count": 1,
                },
            )
            .sort("timestamp", 1)
            .limit(150000)
            .max_time_ms(15000)
        ):
            name = doc.get("source") or doc.get("machine_name")
            tag = (doc.get("tag") or "").strip().upper()
            if tag in ("OK PART COUNT", "TOTAL PART COUNT"):
                val = doc.get("value")
            else:
                val = doc.get("ok_part_count")
                if val is None:
                    val = doc.get("total_part_count")
            _add(name, doc.get("timestamp"), val)
    except Exception:
        logger.debug("Mbd hourly query failed", exc_info=True)

    for m in machines:
        evts = events[m]
        if not evts:
            continue
        evts.sort(key=lambda x: x[0])
        hour_last = {}
        for dt, val in evts:
            hk = dt.strftime("%Y-%m-%d %H:00")
            if not _hour_key_in_range(hk, min_hour, end_ist):
                continue
            hour_last[hk] = val
        for hk, val in hour_last.items():
            if val:
                result[m][hk] = val
    return result


def _get_hourly_from_machine_data(machines, start_utc, end_utc, ist, db, alias):
    """
    machine_data per IST hour (latest in hour).
    Prefer ok_part_count, else total_part_count, else part_count.
    """
    start_ist = start_utc.astimezone(ist)
    end_ist = end_utc.astimezone(ist)
    min_hour = start_ist.strftime("%Y-%m-%d %H:00")
    result = {m: {} for m in machines}
    events = {m: [] for m in machines}
    names = _source_names_for_query(alias, machines)
    ts_q = _mongo_ts_query(start_ist, end_ist, start_utc, end_utc)

    try:
        for doc in (
            db["machine_data"]
            .find(
                {
                    "$and": [
                        ts_q,
                        {"machine_name": {"$in": names}},
                        {
                            "$or": [
                                {"ok_part_count": {"$ne": None}},
                                {"total_part_count": {"$ne": None}},
                                {"part_count": {"$ne": None}},
                            ]
                        },
                    ]
                },
                {
                    "machine_name": 1,
                    "timestamp": 1,
                    "ok_part_count": 1,
                    "total_part_count": 1,
                    "part_count": 1,
                },
            )
            .sort("timestamp", 1)
            .limit(100000)
            .max_time_ms(15000)
        ):
            m = _canon_machine(alias, doc.get("machine_name"))
            if not m or m not in events:
                continue
            dt = _as_ist_wall(doc.get("timestamp"), ist)
            if dt is None or dt < start_ist or dt >= end_ist:
                continue
            val = doc.get("ok_part_count")
            if val is None:
                val = doc.get("total_part_count")
            if val is None:
                val = doc.get("part_count")
            try:
                v = int(val)
            except (TypeError, ValueError):
                continue
            if v < 0:
                continue
            events[m].append((dt, v))
    except Exception:
        logger.debug("machine_data hourly query failed", exc_info=True)

    for m in machines:
        evts = events[m]
        if not evts:
            continue
        evts.sort(key=lambda x: x[0])
        hour_last = {}
        for dt, val in evts:
            hk = dt.strftime("%Y-%m-%d %H:00")
            if not _hour_key_in_range(hk, min_hour, end_ist):
                continue
            hour_last[hk] = val
        for hk, val in hour_last.items():
            if val:
                result[m][hk] = val
    return result


def _get_hourly_from_api_sources(machines, start_utc, end_utc, ist, db):
    """
    API path: cached mtlink_data first, then live MT-Link for still-empty.
    API times are UTC → hour buckets in IST.
    """
    result = {m: {} for m in machines}
    if not machines:
        return result

    # 1) mtlink_data (collected API events)
    mtlink_result = _get_hourly_from_mtlink_data(machines, start_utc, end_utc, ist, db)
    for m in machines:
        result[m] = dict(mtlink_result.get(m) or {})

    # 2) Live API for machines still without counts
    missing = [m for m in machines if not _map_has_counts(result.get(m))]
    if missing:
        # Single machine: more time. All: short parallel burst.
        budget = 45 if len(machines) == 1 else min(55, 10 + len(missing) * 2)
        api_result = _get_hourly_data_api(
            missing, start_utc, end_utc, ist, overall_timeout=budget
        )
        for m in missing:
            if _map_has_counts(api_result.get(m)):
                result[m] = api_result[m]
    return result


def _get_hourly_from_mtlink_data(machines, start_utc, end_utc, ist, db):
    """mtlink_data: try IST + legacy UTC string windows; bucket hours in IST."""
    result = {m: {} for m in machines}
    machine_set = set(machines)
    start_ist = start_utc.astimezone(ist).isoformat()
    end_ist = end_utc.astimezone(ist).isoformat()
    start_iso_utc = (
        start_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    )
    end_iso_utc = end_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    logs_by_machine = {m: [] for m in machines}

    try:
        cursor = (
            db["mtlink_data"]
            .find(
                {
                    "machine": {"$in": list(machine_set)},
                    "$or": [
                        {
                            "start": {"$lt": end_ist},
                            "$or": [
                                {"end": None},
                                {"end": {"$exists": False}},
                                {"end": {"$gte": start_ist}},
                            ],
                        },
                        {
                            "start": {"$lt": end_iso_utc},
                            "$or": [
                                {"end": None},
                                {"end": {"$exists": False}},
                                {"end": {"$gte": start_iso_utc}},
                            ],
                        },
                    ],
                },
                {"machine": 1, "start": 1, "end": 1, "value": 1},
            )
            .limit(100000)
            .max_time_ms(10000)
        )
        for doc in cursor:
            m = doc.get("machine")
            if m not in machine_set:
                continue
            logs_by_machine[m].append(
                {
                    "start": doc.get("start"),
                    "end": doc.get("end"),
                    "value": doc.get("value"),
                    "timestamp": doc.get("end") or doc.get("start"),
                }
            )
    except Exception:
        logger.debug("mtlink_data hourly query failed", exc_info=True)
        return result

    for m in machines:
        result[m] = _hourly_counts_from_logs(
            logs_by_machine[m], start_utc, end_utc, ist
        )
    return result


def _get_hourly_data(machines, start_utc, end_utc, db, ist):
    """
    Columns = every machine in PMS_machine_info (zeros if no data).
    Counts from Mbd + machine_data + API, hour-wise IST.
    """
    now_utc = datetime.now(timezone.utc)
    if end_utc > now_utc:
        end_utc = now_utc
    if start_utc >= end_utc:
        return [], [], machines

    pms_machines = list(machines)
    cache_key = (
        f"hourly:v8:{','.join(sorted(pms_machines))}:"
        f"{start_utc.isoformat()}:{end_utc.isoformat()}"
    )
    try:
        cached = cache.get(cache_key)
        if cached is not None:
            return cached
    except Exception:
        pass

    alias = _build_alias_map(db, pms_machines)

    # Always: Mbd + machine_data for all PMS machines
    mbd_result = _get_hourly_from_mbd(pms_machines, start_utc, end_utc, ist, db, alias)
    md_result = _get_hourly_from_machine_data(
        pms_machines, start_utc, end_utc, ist, db, alias
    )

    # API only for machines still empty after mongo
    need_api = [
        m
        for m in pms_machines
        if not _map_has_counts(mbd_result.get(m))
        and not _map_has_counts(md_result.get(m))
    ]
    if len(pms_machines) == 1 and pms_machines[0] not in need_api:
        need_api = list(pms_machines)

    api_result = (
        _get_hourly_from_api_sources(need_api, start_utc, end_utc, ist, db)
        if need_api
        else {}
    )

    machine_hour_map = {}
    for m in pms_machines:
        # Priority: Mbd > machine_data > API
        machine_hour_map[m] = _merge_hour_maps(
            api_result.get(m),
            md_result.get(m),
            mbd_result.get(m),
        )

    # Always show ALL PMS machines (0 if no source has data)
    machines_out = pms_machines
    all_hours = _hour_spine(start_utc, end_utc, ist)

    rows = []
    for hour in all_hours:
        row = {"hour": hour}
        for machine in machines_out:
            row[machine] = machine_hour_map.get(machine, {}).get(hour, 0)
        rows.append(row)

    result = (rows, all_hours, machines_out)
    try:
        ttl = 30 if abs((end_utc - now_utc).total_seconds()) < 120 else 90
        cache.set(cache_key, result, timeout=ttl)
    except Exception:
        pass
    return result


def _get_machines(db):
    """Machine columns come only from PMS_machine_info."""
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
