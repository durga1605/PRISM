"""CMBAF dashboard page and telemetry API."""

from datetime import datetime, timezone

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine

PARAMETERS = (
    "COF",
    "CPPV",
    "CPSV",
    "DPOINT",
    "DRYCONPV",
    "DRYCONSV",
    "DRYTEMPPV",
    "DRYTEMPSV",
    "FWCONPV",
    "FWCONSV",
    "FWTEMPPV",
    "FWTEMPSV",
    "HFBELT",
    "HFCONPV",
    "HFCONSV",
    "HFZ1TEMPPV",
    "HFZ1TEMPSV",
    "HFZ2TEMPPV",
    "HFZ2TEMPSV",
    "HFZ3TEMPPV",
    "HFZ3TEMPSV",
    "LEVELLERPV",
    "MGCONPV",
    "MGCONSV",
    "MVOLT",
    "PROPTEMP",
    "Q1TEMPPV",
    "Q1TEMPSV",
    "Q2TEMPPV",
    "Q2TEMPSV",
    "QCONTEMPPV",
    "QCONTEMPSV",
    "QUENCONPV",
    "QUENCONSV",
    "RWCONPV",
    "RWCONSV",
    "RWTEMPPV",
    "RWTEMPSV",
)


def cmbaf_dashboard(request):
    """Render CMBAF shell. Data loads in browser after paint."""
    return render(request, "Furnace/cmbaf.html", {"plant_code": "003"})


def _parse_date(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _collection(db):
    names = set(db.list_collection_names())
    for name in ("cmbaf_data", "mqtt_data", "opcua_data", "telemetry"):
        if name in names:
            return db[name]
    return db["cmbaf_data"]


def _value(doc):
    message = doc.get("message")
    record = message if isinstance(message, dict) else doc
    return (
        record.get("value"),
        record.get("name"),
        record.get("timestamp_ist") or record.get("timestamp"),
    )


def _stamp_datetime(value):
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        timestamp = value / 1000 if abs(value) >= 100000000000 else value
        return datetime.fromtimestamp(timestamp, tz=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def _trend_docs(collection, query, start, end):
    cursor = collection.find(query, {"_id": 1, "message": 1})
    if not (start and end):
        docs = list(cursor.sort("message.timestamp", -1).limit(10000))
        return list(reversed(docs))

    bucket_count = 1200
    window_seconds = max((end - start).total_seconds(), 1)
    buckets = {}
    for doc in cursor.sort("message.timestamp", 1):
        _, name, stamp = _value(doc)
        if name not in PARAMETERS:
            continue
        stamp_dt = _stamp_datetime(stamp)
        if stamp_dt is None or not start <= stamp_dt <= end:
            continue
        bucket = min(
            int((stamp_dt - start).total_seconds() / window_seconds * bucket_count),
            bucket_count - 1,
        )
        buckets[(name, bucket)] = doc

    return sorted(
        buckets.values(),
        key=lambda doc: _stamp_datetime(_value(doc)[2]) or start,
    )


@require_GET
def cmbaf_data(request):
    start = _parse_date(request.GET.get("from"))
    end = _parse_date(request.GET.get("to"))

    db = get_db_connection_machine("003")

    collection = _collection(db)

    query = {
        "topic": {
            "$regex": r"^annur/furnace/cmbaf",
            "$options": "i",
        }
    }

    machine = request.GET.get("machine")
    if machine:
        machine = machine.strip().upper()
        if machine == "CMBAF-1":
            query["topic"]["$regex"] = r"^annur/furnace/cmbaf"
        elif machine == "CMBF-1":
            query["topic"]["$regex"] = r"^annur/furnace/cmbf"

    if start and end:
        query["message.timestamp"] = {
            "$gte": start.timestamp(),
            "$lte": end.timestamp(),
        }

    docs = _trend_docs(collection, query, start, end)

    latest = {}

    trends = {name: [] for name in PARAMETERS}

    for doc in docs:

        try:
            value, name, stamp = _value(doc)

        except Exception as exc:
            print("Error reading document:", exc)
            continue

        if name not in PARAMETERS:
            continue

        if value is None:
            continue

        if stamp is None:
            continue

        try:
            numeric = float(value)

        except (TypeError, ValueError):
            continue

        try:

            stamp_dt = _stamp_datetime(stamp)

            if stamp_dt is None:
                continue

        except Exception as exc:
            print("Timestamp conversion error:", exc)
            continue

        point = {
            "x": (stamp_dt.isoformat() if hasattr(stamp_dt, "isoformat") else stamp_dt),
            "y": numeric,
        }

        latest[name] = numeric

        trends[name].append(point)

    response = {
        "parameters": latest,
        "trends": trends,
        "from": request.GET.get("from", ""),
        "to": request.GET.get("to", ""),
    }

    return JsonResponse(response)
