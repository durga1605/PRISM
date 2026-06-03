"""Package/module `core.views.powerconsumption`."""

from datetime import datetime, timedelta
from django.shortcuts import render, redirect
from django.contrib import messages
from core.mongo_connection import get_db_connection_machine
from django.utils import timezone
import json
import calendar
from django.http import JsonResponse
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
import math


def power_consumption(request):
    """Power Consumption."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Session expired. Please login again.")
        return redirect("signin")

    return render(request, "PowerConsumption/powerdashboard.html")


def _to_float(v):
    """Safely convert DB value (possibly string) to float, returning 0.0 on failure."""
    try:
        if v is None:
            return 0.0
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, str):
            return float(v.replace(",", "").strip())
        return float(v)
    except Exception:
        return 0.0


def _sanitize_number(value, default=0.0, ndigits=None):
    """Return a finite float or default. Optionally round to ndigits."""
    try:
        n = float(value)
    except Exception:
        return float(default)
    if not math.isfinite(n):
        return float(default)
    if ndigits is not None:
        n = round(n, ndigits)
    return n


def power_kpi_data(request):

    """Power Kpi Data."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    col = db["energy_consumption"]

    machine = request.GET.get("machine")

    today = timezone.now().date()
    start_dt = datetime.combine(today, datetime.min.time())
    end_dt = start_dt + timedelta(days=1)

    match = {"created_at": {"$gte": start_dt, "$lt": end_dt}}

    if machine and machine != "All Machines":
        match["machine_name"] = machine

    # ✅ latest snapshot
    doc = col.find_one(match, sort=[("created_at", -1)])

    if not doc:
        return JsonResponse(
            {
                "today_units": 0,
                "today_kva": 0,
                "today_kvarh": 0,
                "avg_pf": 0,
            }
        )

    return JsonResponse(
        {
            "today_units": round(_to_float(doc.get("wh_received")), 2),
            "today_kva": round(_to_float(doc.get("total_KVA")), 2),
            "today_kvarh": round(_to_float(doc.get("KVARH")), 2),
            "avg_pf": round(_to_float(doc.get("average_PF")), 2),
        }
    )


def power_ajax_machine(request):
    """Power Ajax Machine."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    energy_col = db["energy_consumption"]
    machine_col = db["PMS_machine_info"]

    machines = list(machine_col.find({}, {"machine_name": 1}))
    machine_names = [m["machine_name"] for m in machines if m.get("machine_name")]

    today = timezone.now().date()
    start_dt = datetime.combine(today, datetime.min.time())
    end_dt = start_dt + timedelta(days=1)

    result = []
    summary_docs = []

    for name in machine_names:
        doc = energy_col.find_one(
            {"machine_name": name, "created_at": {"$gte": start_dt, "$lt": end_dt}},
            sort=[("created_at", -1)],
        )

        if doc:
            wh = _sanitize_number(_to_float(doc.get("wh_received")), 0, 2)
            kva = _to_float(doc.get("total_KVA"))
            kvarh = _to_float(doc.get("KVARH"))
            pf = _to_float(doc.get("average_PF"))

            result.append(
                {
                    "id": name,
                    "name": name,
                    "y": wh,
                    "kva": kva,
                    "kvarh": kvarh,
                    "pf": pf,
                }
            )
            summary_docs.append(doc)
        else:
            result.append({"id": name, "name": name, "y": 0})

    total_today = _sanitize_number(
        sum(_to_float(d.get("wh_received")) for d in summary_docs), 0, 2
    )
    total_kvar = _sanitize_number(
        sum(_to_float(d.get("total_KVA")) for d in summary_docs), 0, 2
    )
    total_kvarh = _sanitize_number(
        sum(_to_float(d.get("KVARH")) for d in summary_docs), 0, 2
    )

    pf_vals = [
        _to_float(d.get("average_PF")) for d in summary_docs if d.get("average_PF")
    ]
    avg_pf = _sanitize_number(sum(pf_vals) / len(pf_vals) if pf_vals else 0, 0, 2)

    return JsonResponse(
        {
            "machines": result,
            "machine_names": machine_names,
            "total_today": total_today,
            "total_KVAR": total_kvar,
            "total_KVARH": total_kvarh,
            "avg_pf": avg_pf,
        }
    )


def power_ajax_hourly(request):
    """Power Ajax Hourly."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    energy_col = db["energy_consumption"]
    machine_col = db["PMS_machine_info"]

    machines = list(machine_col.find({}, {"machine_name": 1}))
    machine_names = [m["machine_name"] for m in machines if m.get("machine_name")]

    # Parse optional 'day' param (YYYY-MM-DD). Default = today.
    day_param = request.GET.get("day")
    try:
        if day_param:
            day = datetime.strptime(day_param, "%Y-%m-%d").date()
        else:
            day = timezone.now().date()
    except Exception:
        day = timezone.now().date()

    day_start = datetime.combine(day, datetime.min.time()).replace(
        tzinfo=dt_timezone.utc
    )
    day_end = (datetime.combine(day, datetime.min.time()) + timedelta(days=1)).replace(
        tzinfo=dt_timezone.utc
    )

    # fetch only records for that exact day (UTC)
    raw = list(
        energy_col.find(
            {"created_at": {"$gte": day_start, "$lt": day_end}},
            {"machine_name": 1, "wh_received": 1, "created_at": 1},
        )
    )

    hour_labels = [f"{h:02d}:00" for h in range(24)]
    hour_values = [0] * 24
    machine_hours = {name: [0] * 24 for name in machine_names}

    day_total = 0

    for d in raw:
        ts = d.get("created_at")
        name = d.get("machine_name")
        val = _to_float(d.get("wh_received"))
        val = _sanitize_number(val, 0.0, 2)  # avoid inf/nan

        if not ts:
            continue

        hour = ts.hour if getattr(ts, "hour", None) is not None else None
        if hour is None:
            continue

        # same aggregation logic but using total_kilowatt
        if name in machine_hours:
            machine_hours[name][hour] += val
        else:
            if name not in machine_hours:
                machine_hours[name] = [0] * 24
            machine_hours[name][hour] += val

        hour_values[hour] += val
        day_total += val

    print(f"TOTAL POWER FOR {day} : {day_total}")

    for nm in list(machine_hours.keys()):
        if nm not in machine_names:

            machine_names.append(nm)

    return JsonResponse(
        {
            "hour_labels": hour_labels,
            "hour_values": hour_values,
            "machine_hours": machine_hours,
            "machine_names": machine_names,
        }
    )


def power_ajax_daily(request):
    """Power Ajax Daily."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    col = db["energy_consumption"]

    start_param = request.GET.get("start")
    end_param = request.GET.get("end")

    now = timezone.now().date()

    try:
        if start_param and end_param:
            start_date = datetime.strptime(start_param, "%Y-%m-%d").date()
            end_date = datetime.strptime(end_param, "%Y-%m-%d").date()
        else:
            end_date = now
            start_date = end_date - timedelta(days=4)
    except Exception:
        end_date = now
        start_date = end_date - timedelta(days=4)

    labels = []
    values = []

    day_count = (end_date - start_date).days

    for i in range(day_count + 1):
        day = start_date + timedelta(days=i)

        day_start = datetime.combine(day, datetime.min.time()).replace(
            tzinfo=dt_timezone.utc
        )
        day_end = day_start + timedelta(days=1)

        total = _sanitize_number(
            sum(
                _to_float(d.get("wh_received"))
                for d in col.find(
                    {"created_at": {"$gte": day_start, "$lt": day_end}},
                    {"wh_received": 1},
                )
            ),
            0.0,
            2,
        )
        labels.append(day.strftime("%Y-%m-%d"))
        values.append(total)

    return JsonResponse(
        {
            "daily_labels": labels,
            "daily_values": values,
        }
    )


def power_ajax_seconds(request):
    """Power Ajax Seconds."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    col = db["energy_consumption"]

    # Date filter
    day_param = request.GET.get("day")
    try:
        day = datetime.strptime(day_param, "%Y-%m-%d").date()
    except Exception:
        day = timezone.now().date()

    start_dt = datetime.combine(day, datetime.min.time())
    end_dt = start_dt + timedelta(days=1)

    # Fetch data ordered by time
    raw = list(
        col.find(
            {"created_at": {"$gte": start_dt, "$lt": end_dt}},
            {
                "_id": 0,
                "machine_name": 1,
                "total_kilowatt": 1,
                "total_KVA": 1,
                "KVARH": 1,
                "KVAR": 1,
                "average_PF": 1,
                "created_at": 1,
                "wh_received": 1,  # <-- include wh_received from DB
            },
        ).sort("created_at", 1)
    )

    labels = []
    machine_data = {}

    for d in raw:
        ts = d.get("created_at")
        if not ts:
            continue

        label = ts.strftime("%H:%M:%S")
        labels.append(label)

        machine = d.get("machine_name")
        if not machine:
            continue

        machine_data.setdefault(machine, []).append(
            {
                "time": ts.strftime("%Y-%m-%d %H:%M:%S"),
                "kw": round(float(d.get("total_kilowatt", 0)), 2),
                "kva": round(float(d.get("total_KVA", 0)), 2),
                "kvarh": round(float(d.get("KVARH", 0)), 2),
                "kvar": round(float(d.get("KVAR", 0)), 2),
                "pf": round(float(d.get("average_PF", 0)), 2),
                "wh_received": round(
                    float(d.get("wh_received", 0)), 2
                ),  # <-- new field
            }
        )

    return JsonResponse({"labels": labels, "machine_data": machine_data})
