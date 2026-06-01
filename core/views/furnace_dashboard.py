"""Package/module `core.views.furnace_dashboard`."""

from django.shortcuts import render
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from core.mongo_connection import get_db_connection_machine
from datetime import datetime, timedelta, timezone
import json
import calendar


def get_plant_code(request):
    """Get Plant Code."""
    return request.session.get('plant_code', '')


def utilization_analysis(request):
    """Get Plant Code."""
    plant_code = get_plant_code(request)
    return render(request, "Furnace/utilization_analysis.html", {"plant_code": plant_code})


def energy_monitoring(request):
    """Utilization Analysis."""
    plant_code = get_plant_code(request)
    return render(request, "Furnace/energy_monitoring.html", {"plant_code": plant_code})


def charge_analysis(request):
    """Energy Monitoring."""
    plant_code = get_plant_code(request)
    return render(request, "Furnace/charge_analysis.html", {"plant_code": plant_code})


def loading_time_analysis(request):
    """Charge Analysis."""
    plant_code = get_plant_code(request)
    return render(request, "Furnace/loading_time_analysis.html", {"plant_code": plant_code})


def cycle_time_analysis(request):
    """Loading Time Analysis."""
    plant_code = get_plant_code(request)
    return render(request, "Furnace/cycle_time_analysis.html", {"plant_code": plant_code})


def _to_epoch_seconds(value):
    """Cycle Time Analysis."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, datetime):
        dt = value
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.timestamp()


def _safe_datetime(value):
    """Safe Datetime."""
    if isinstance(value, datetime):
        return value
    return None


def _display_dt(value):
    """Display Dt."""
    dt = _safe_datetime(value)
    if not dt:
        return "-"
    return dt.strftime("%d/%m/%Y, %H:%M:%S")


def _normalize_machine(machine_name):
    """Normalize Machine."""
    return (machine_name or "").strip().upper()


def _month_bounds(month_key):
    """Normalize Machine."""
    if not month_key:
        return None, None
    try:
        year, month = month_key.split("-")
        year = int(year)
        month = int(month)
        start = datetime(year, month, 1, 0, 0, 0)
        _, last_day = calendar.monthrange(year, month)
        end = datetime(year, month, last_day, 23, 59, 59, 999999)
        return start, end
    except Exception:
        return None, None


def _find_opc_collection(db):
    """Find Opc Collection."""
    preferred = [
        "opcua_data",
        "mqtt_data",
        "mqtt_messages",
        "opcua_messages",
        "machine_telemetry",
        "telemetry",
    ]
    all_names = set(db.list_collection_names())
    names = [name for name in preferred if name in all_names]
    probe_names = names if names else [name for name in all_names if "opc" in name.lower() or "mqtt" in name.lower()]
    for name in names:
        collection = db[name]
        sample = collection.find_one(
            {"topic": {"$in": ["factory/opcua/SQF_1", "factory/opcua/SQF_2"]}, "message.name": {"$exists": True}},
            {"_id": 0, "topic": 1, "message.name": 1},
            max_time_ms=1200,
        )
        if sample:
            return collection
    for name in probe_names:
        collection = db[name]
        sample = collection.find_one(
            {"topic": {"$in": ["factory/opcua/SQF_1", "factory/opcua/SQF_2"]}, "message.name": {"$exists": True}},
            {"_id": 0, "topic": 1, "message.name": 1},
            max_time_ms=1200,
        )
        if sample:
            return collection
    return None


def _classify_charge_doc(doc, opc_collection, config):
    """Classify Charge Doc."""
    machine = _normalize_machine(doc.get("scanned_machine"))
    topic_map = {
        "SQF-01": "factory/opcua/SQF_1",
        "SQF-02": "factory/opcua/SQF_2",
    }
    tag_map = {
        "SQF-01": {"pv": "SQF1A_CP_PV", "sp": "SQF1A_CP_SP"},
        "SQF-02": {"pv": "SQF2A_CP_PV", "sp": "SQF2A_CP_SP"},
    }

    topic = topic_map.get(machine)
    tags = tag_map.get(machine)
    start_dt = _safe_datetime(doc.get("start_time"))
    end_dt = _safe_datetime(doc.get("end_time")) or _safe_datetime(doc.get("updatedat"))
    if start_dt and not end_dt:
        end_dt = start_dt + timedelta(minutes=10)
    if start_dt and end_dt and end_dt < start_dt:
        end_dt = start_dt

    result = {
        "charge_no": (doc.get("chargeno") or "").strip(),
        "machine": machine or "-",
        "start": _display_dt(start_dt),
        "end": _display_dt(end_dt),
        "status": "GREEN",
        "violations": 0,
        "violated_kpis": [],
        "why": "No CP breach found in charge window.",
        "work_orders": [wo.get("workorder_no", "") for wo in doc.get("work_orders", []) if isinstance(wo, dict)],
    }

    if not topic or not tags or not start_dt or not end_dt or opc_collection is None:
        result["why"] = "Insufficient machine/window/opc mapping."
        return result

    start_epoch = _to_epoch_seconds(start_dt)
    end_epoch = _to_epoch_seconds(end_dt)
    if start_epoch is None or end_epoch is None:
        result["why"] = "Invalid time window."
        return result

    cursor = (
        opc_collection.find(
            {
                "topic": topic,
                "message.name": {"$in": [tags["pv"], tags["sp"]]},
                "message.timestamp": {"$gte": start_epoch, "$lte": end_epoch},
            },
            {"_id": 0, "message": 1},
        )
        .sort("message.timestamp", 1)
        .max_time_ms(3000)
    )
    points = list(cursor)
    if not points:
        result["why"] = "No CP telemetry found in charge window."
        return result

    cp_threshold = float(config.get("cp_threshold", 90.0))
    breach_window_sec = int(config.get("window_minutes", 10)) * 60
    default_sp = float(config.get("default_sp", 90.0))

    current_sp = default_sp
    breach_start = None
    max_pv = None
    samples = 0

    for row in points:
        message = row.get("message", {}) if isinstance(row, dict) else {}
        tag = message.get("name")
        ts = message.get("timestamp")
        value = message.get("value")
        if ts is None:
            continue
        try:
            ts = float(ts)
            value = float(value)
        except Exception:
            continue
        samples += 1

        if tag == tags["sp"]:
            current_sp = value
            continue
        if tag != tags["pv"]:
            continue

        max_pv = value if max_pv is None else max(max_pv, value)
        threshold = max(current_sp, cp_threshold)
        if value > threshold:
            if breach_start is None:
                breach_start = ts
            if ts - breach_start >= breach_window_sec:
                result["status"] = "RED"
                result["violations"] = 1
                result["violated_kpis"] = [tags["pv"]]
                result["why"] = (
                    f"{tags['pv']} exceeded threshold {threshold:.2f} for >= {int(config.get('window_minutes', 10))} minutes "
                    f"(PV {value:.2f}, SP {current_sp:.2f})."
                )
                return result
        else:
            breach_start = None

    result["why"] = (
        f"No {int(config.get('window_minutes', 10))} minute continuous breach. "
        f"Samples={samples}, peak PV={max_pv if max_pv is not None else '-'}."
    )
    return result


@csrf_exempt
def furnace_utilization_data(request):
    """Furnace Utilization Data."""
    plant_code = get_plant_code(request)
    try:
        db = get_db_connection_machine(plant_code)
        collection = db["furnace_utilization"]
        data = list(collection.find({}, {"_id": 0}))
        return JsonResponse({"data": data})
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def furnace_energy_data(request):
    """Furnace Energy Data."""
    plant_code = get_plant_code(request)
    try:
        db = get_db_connection_machine(plant_code)
        collection = db["furnace_energy"]
        data = list(collection.find({}, {"_id": 0}))
        return JsonResponse({"data": data})
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def furnace_charge_data(request):
    """Furnace Charge Data."""
    plant_code = get_plant_code(request)
    try:
        db = get_db_connection_machine(plant_code)
        collection = db["heat_treatment"]
        opc_collection = _find_opc_collection(db)

        payload = {}
        if request.method == "POST":
            try:
                payload = json.loads(request.body.decode("utf-8") or "{}")
            except Exception:
                payload = {}
        else:
            payload = request.GET.dict()

        month_key = payload.get("month")
        machine_filter = _normalize_machine(payload.get("machine") or "ALL")
        status_filter = (payload.get("status") or "ALL").upper()
        config = {
            "cp_threshold": payload.get("cp_threshold", 90),
            "window_minutes": payload.get("window_minutes", 10),
            "default_sp": payload.get("default_cp_sp", 90),
        }

        query = {"scanned_machine": {"$in": ["SQF-01", "SQF-02"]}}
        if machine_filter in {"SQF-01", "SQF-02"}:
            query["scanned_machine"] = machine_filter

        start_dt, end_dt = _month_bounds(month_key)
        if start_dt and end_dt:
            query["start_time"] = {"$gte": start_dt, "$lte": end_dt}

        docs = list(
            collection.find(
                query,
                {
                    "_id": 0,
                    "chargeno": 1,
                    "scanned_machine": 1,
                    "start_time": 1,
                    "end_time": 1,
                    "updatedat": 1,
                    "work_orders": 1,
                },
            )
            .sort("start_time", -1)
            .limit(80)
        )

        rows = []
        red_count = 0
        green_count = 0

        for doc in docs:
            row = _classify_charge_doc(doc, opc_collection, config)
            if status_filter in {"RED", "GREEN"} and row["status"] != status_filter:
                continue
            if row["status"] == "RED":
                red_count += 1
            else:
                green_count += 1
            rows.append(row)

        total = len(rows)
        red_pct = round((red_count / total) * 100, 2) if total else 0.0
        meta = {
            "processed": len(docs),
            "written": total,
            "skipped_invalid": max(len(docs) - total, 0),
            "failed": 0,
            "opc_collection": opc_collection.name if opc_collection else "",
        }

        return JsonResponse(
            {
                "summary": {
                    "red": red_count,
                    "green": green_count,
                    "red_pct": red_pct,
                },
                "meta": meta,
                "rows": rows,
            }
        )
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def furnace_loading_data(request):
    """Furnace Loading Data."""
    plant_code = get_plant_code(request)
    try:
        db = get_db_connection_machine(plant_code)
        collection = db["furnace_loading"]
        data = list(collection.find({}, {"_id": 0}))
        return JsonResponse({"data": data})
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def furnace_cycle_data(request):
    """Furnace Cycle Data."""
    plant_code = get_plant_code(request)
    try:
        db = get_db_connection_machine(plant_code)
        collection = db["furnace_cycle"]
        data = list(collection.find({}, {"_id": 0}))
        return JsonResponse({"data": data})
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)