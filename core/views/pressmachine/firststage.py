"""First stage work order entry views."""

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.Callbapi import call_bapi
from core.mongo_connection import get_db_connection_machine
from core.utils import log_event
from core.views.mainviews import mongo_login_required

logger = logging.getLogger(__name__)

ist = ZoneInfo("Asia/Kolkata")

SAP_PRODENT_FM = "ZBAPI_PRODENT_OT"
SAP_ENT_TYPE = "NEW DATE"
SAP_STAGE = "FIRST STAGE"
SAP_FLAG = "S"


def _today_str():
    """Today's date as YYYY-MM-DD in IST."""
    return datetime.now(ist).strftime("%Y-%m-%d")


def _parse_date(value):
    """Parse YYYY-MM-DD into an IST-aware datetime (midnight)."""
    return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=ist)


def _as_datetime(value):
    """Mongo datetime, `$date` dict, or ISO string → datetime."""
    if isinstance(value, datetime):
        return value
    if isinstance(value, dict) and "$date" in value:
        return _as_datetime(value["$date"])
    if isinstance(value, str) and value.strip():
        raw = value.strip().replace("Z", "+00:00")
        try:
            return datetime.fromisoformat(raw)
        except ValueError:
            return None
    return None


def _sap_date_time(value):
    """SAP DATE dd.mm.yyyy and TIME HH:MM:SS from timestamp (IST)."""
    dt = _as_datetime(value)
    if dt is None:
        dt = datetime.now(ist)
    elif dt.tzinfo is None:
        dt = dt.replace(tzinfo=ist)
    else:
        dt = dt.astimezone(ist)
    return dt.strftime("%d.%m.%Y"), dt.strftime("%H:%M:%S")


def _txt(value):
    if value is None:
        return ""
    return str(value).strip()


def _qty(value):
    if value is None or value == "":
        return "0"
    return str(value)


def _sap_plant_code(db, session_plant):
    """SAP plant from sapplant collection, else login/session plant."""
    plant_data = db["sapplant"].find_one({}) or {}
    code = plant_data.get("sap_plant_code")
    if code not in (None, ""):
        return str(code).strip()
    return _txt(session_plant)


def _build_prodent_row(doc, sap_plant):
    """Map work_order_entry → ZBAPI_PRODENT_OT INPUT2 row."""
    sap_date, sap_time = _sap_date_time(doc.get("timestamp"))
    coil_code = _txt(doc.get("coil_code"))
    return {
        "ENT_TYPE": SAP_ENT_TYPE,
        "STAGE": SAP_STAGE,
        "PLANT": sap_plant,
        "DATE": sap_date,
        "TIME": sap_time,
        "WO_ORDER": _txt(doc.get("work_order")),
        "RM_COIL_BATCH": coil_code,
        "INP_MAT": _txt(doc.get("input_material")),
        # INP_LOC / INP_STK_QTY not in DB — pending
        "INP_LOC": "",
        "INP_BATCH": coil_code,
        "INP_STK_QTY": 0,
        "OP_MAT": _txt(doc.get("material")),
        "ALT_BOM": "",
        "TOOL_CODE": _txt(doc.get("tool_code")),
        "WORK_CENTER": _txt(doc.get("machine_id")),
        "EMPNO": _txt(doc.get("operator_id")),
        "PROD_QTY": _qty(doc.get("work_order_count")),
        "LOT_QTY": _qty(doc.get("planned_qty")),
        "REJ_QTY": _qty(doc.get("rejected_count")),
        "FLAG": SAP_FLAG,
    }


def _tag_sap(message):
    msg = str(message or "").strip() or "Unknown SAP response"
    if msg.upper().startswith("[SAP"):
        return msg
    return f"[SAP · {SAP_PRODENT_FM}] {msg}"


def _post_prodent_ot(row):
    """Post one first-stage production row to ZBAPI_PRODENT_OT."""
    payload = {"INPUT2": [row]}
    logger.info(
        "%s WO=%s STAGE=%s PLANT=%s FLAG=%s",
        SAP_PRODENT_FM,
        row.get("WO_ORDER"),
        row.get("STAGE"),
        row.get("PLANT"),
        row.get("FLAG"),
    )
    response = call_bapi(SAP_PRODENT_FM, payload)
    if not response:
        return {"status": False, "message": _tag_sap("No response from SAP")}

    sap_data = response.get("data")
    if not response.get("status") or not isinstance(sap_data, dict):
        return {
            "status": False,
            "message": _tag_sap(sap_data or "No response from SAP"),
        }

    sap_return = sap_data.get("RETURN") or {}
    sap_type = sap_return.get("TYPE")
    sap_message = sap_return.get("MESSAGE")
    if not sap_message:
        errors = sap_data.get("IT_ERROR1") or []
        if errors:
            sap_type = errors[0].get("TYPE")
            sap_message = errors[0].get("MESSAGE")
    if not sap_message:
        sap_message = "Unknown SAP response"

    return {"status": sap_type == "S", "message": _tag_sap(sap_message)}


@mongo_login_required
def first_stage_entry(request):
    """List work order entry records from MongoDB for first stage approval."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    collection = db["work_order_entry"]

    from_date = (request.GET.get("from_date") or "").strip() or _today_str()
    to_date = (request.GET.get("to_date") or "").strip() or _today_str()

    start = _parse_date(from_date)
    end_exclusive = _parse_date(to_date) + timedelta(days=1)
    query = {"timestamp": {"$gte": start, "$lt": end_exclusive}}

    sap_plant = _sap_plant_code(db, plant_code)
    records = []
    for doc in collection.find(query).sort("timestamp", -1):
        doc["sap"] = _build_prodent_row(doc, sap_plant)
        doc["id"] = str(doc.pop("_id"))
        records.append(doc)

    return render(
        request,
        "pressmachine/firststageentry.html",
        {
            "work_orders": records,
            "from_date": from_date,
            "to_date": to_date,
            "total_count": len(records),
        },
    )


@mongo_login_required
def first_stage_approve(request):
    """Approve first stage: post ZBAPI_PRODENT_OT, then set Mongo flag=1."""
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request method"}, status=405)

    reference_id = request.POST.get("reference_id")
    if not reference_id:
        return JsonResponse({"error": "Missing reference_id"}, status=400)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse(
            {"error": "Your session has expired. Please log in again."},
            status=400,
        )

    try:
        ref_id = int(reference_id)
    except (TypeError, ValueError):
        return JsonResponse({"error": "Invalid reference_id"}, status=400)

    db = get_db_connection_machine(plant_code)
    collection = db["work_order_entry"]
    doc = collection.find_one({"reference_id": ref_id})
    if not doc:
        return JsonResponse({"error": "Record not found"}, status=404)

    if doc.get("flag") == 1 or doc.get("approved"):
        return JsonResponse({"error": "This entry is already approved."}, status=400)

    sap_plant = _sap_plant_code(db, plant_code)
    if not sap_plant:
        return JsonResponse(
            {"error": "SAP plant not found for this login."}, status=400
        )

    row = _build_prodent_row(doc, sap_plant)
    if not row.get("WO_ORDER") or not row.get("WORK_CENTER"):
        return JsonResponse(
            {"error": "Missing work_order or machine_id on this record."},
            status=400,
        )

    try:
        sap_result = _post_prodent_ot(row)
    except Exception:
        logger.exception("ZBAPI_PRODENT_OT crashed reference_id=%s", ref_id)
        return JsonResponse(
            {"error": _tag_sap("Production entry SAP post failed.")},
            status=400,
        )

    if not sap_result.get("status"):
        log_event(
            request,
            0,
            f"First stage SAP post failed: reference_id={ref_id} {sap_result.get('message')}",
        )
        return JsonResponse(
            {
                "error": sap_result.get("message")
                or _tag_sap("Production entry SAP post failed."),
                "from_sap": True,
                "sap_bapi": SAP_PRODENT_FM,
            },
            status=400,
        )

    collection.update_one(
        {"reference_id": ref_id},
        {"$set": {"flag": 1, "approved": True, "sap_flag": SAP_FLAG}},
    )

    log_event(request, 1, f"First stage entry approved: reference_id={ref_id}")
    return JsonResponse({"success": True, "reference_id": ref_id})
