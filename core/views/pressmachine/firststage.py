"""First stage work order entry views."""

import logging
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from bson import ObjectId
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.Callbapi import call_bapi
from core.mongo_connection import get_db_connection_machine
from core.utility.shift_utils import (
    ShiftConfigurationError,
    get_business_day,
    get_shift_windows_for_report_date,
)
from core.utils import log_event
from core.views.mainviews import mongo_login_required
from core.views.pressmachine.firststage_reconciliation import (
    _canonical_work_order,
    get_latest_first_stage_reconciliation,
    reconcile_first_stage_sap_work_orders,
)

logger = logging.getLogger(__name__)

ist = ZoneInfo("Asia/Kolkata")

SAP_PRODENT_FM = "ZBAPI_PRODENT_OT"
SAP_WORKCENTER_LOOKUP_FM = "ZPP_FM_MATWORKCENTER_DET"
SAP_ENT_TYPE = "NEW DATE"
SAP_STAGE = "FIRST STAGE"
SAP_FLAG = "S"
SAP_LOOKUP_FLAG = "L"
FIRST_STAGE_QUALITY = "first_stage_quality"
WORK_ORDER_ENTRY = "work_order_entry"
# Table columns → SAP INPUT2 (no DB keys)
TABLE_SAP_FIELDS = (
    ("ENT_TYPE", "Ent Type"),
    ("STAGE", "Stage"),
    ("PLANT", "Plant"),
    ("DATE", "Date"),
    ("TIME", "Time"),
    ("WO_ORDER", "WO Order"),
    ("RM_COIL_BATCH", "RM Coil Batch"),
    ("INP_MAT", "Inp Mat"),
    ("INP_LOC", "Inp Prod Loc"),
    ("INP_BATCH", "Inp Batch"),
    ("INP_STK_QTY", "Inp Mat Stock"),
    ("OP_MAT", "OP Mat"),
    ("ALT_BOM", "Alt Bom"),
    ("TOOL_CODE", "Tool Code"),
    ("WORK_CENTER", "Work Center"),
    ("EMPNO", "EmpNo"),
    ("PROD_QTY", "Prod Qty"),
    ("LOT_QTY", "Wo Qty"),
    ("REJ_QTY", "Rej Qty"),
    ("FLAG", "Flag"),
)

TABLE_SAP_KEYS = tuple(key for key, _ in TABLE_SAP_FIELDS)
NUMERIC_TABLE_SAP_KEYS = frozenset({"INP_STK_QTY", "PROD_QTY", "LOT_QTY", "REJ_QTY"})
OPTIONAL_TABLE_SAP_KEYS = frozenset({"ALT_BOM", "REJ_QTY"})


def _now_ist():
    """Return current time in plant display timezone."""
    return datetime.now(ist)


def _shift_bounds(report_date, plant_code, db):
    """Return a report date's Shift 1 start and Shift 3 end from plant config."""
    windows = get_shift_windows_for_report_date(report_date, plant_code, db=db)
    shift1_start = next(
        (start for name, start, _ in windows if name.strip().casefold() == "shift 1"),
        None,
    )
    shift3_end = next(
        (end for name, _, end in windows if name.strip().casefold() == "shift 3"),
        None,
    )
    if shift1_start is None or shift3_end is None or shift3_end <= shift1_start:
        raise ShiftConfigurationError(
            "PMS_shift_config must define valid Shift 1 and Shift 3 windows."
        )
    return shift1_start, shift3_end


def _parse_entry_datetime(date_value, time_value):
    """Convert HTML date + time to IST-aware datetime."""
    date_value = _txt(date_value)
    time_value = _txt(time_value)

    if not date_value or not time_value:
        return None

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(f"{date_value} {time_value}", fmt).replace(
                tzinfo=ist
            )
        except ValueError:
            continue

    return None


def _html_date_time(value):
    """Return timestamp as HTML date/time values."""
    dt = _as_datetime(value)

    if dt is None:
        dt = datetime.now(ist)
    elif dt.tzinfo is None:
        dt = dt.replace(tzinfo=ist)
    else:
        dt = dt.astimezone(ist)

    return (
        dt.strftime("%Y-%m-%d"),
        dt.strftime("%H:%M:%S"),
    )


def _timestamp_time(value):
    """Return the stored timestamp's clock time without timezone conversion."""
    dt = _as_datetime(value)
    return dt.strftime("%H:%M:%S") if dt is not None else ""


def _timestamp_sort_value(value):
    """Return a sortable UTC timestamp string."""
    dt = _as_datetime(value)
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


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
    text = _txt(value)
    if not text:
        return "0"
    try:
        num = float(text)
    except (TypeError, ValueError):
        return text
    if abs(num - round(num)) < 1e-9:
        return str(int(round(num)))
    return text


def _sap_rej_qty(value):
    """Blank rejection qty when zero; send actual count when > 0."""
    text = _txt(value)
    if not text:
        return ""
    try:
        if float(text) == 0:
            return ""
    except (TypeError, ValueError):
        pass
    return text


def _sap_empno(value):
    """Send only last 10 digits of employee number to SAP."""
    return _txt(value)[-10:]


def _sap_plant_code(db, session_plant):
    """SAP plant from sapplant collection, else login/session plant."""
    plant_data = db["sapplant"].find_one({}) or {}
    code = plant_data.get("sap_plant_code")
    if code not in (None, ""):
        return str(code).strip()
    return _txt(session_plant)


def _pick_field(*sources):
    """First non-null/non-empty value among dicts/keys or raw values."""
    for item in sources:
        if isinstance(item, tuple) and len(item) == 2:
            doc, key = item
            if not isinstance(doc, dict):
                continue
            raw = doc.get(key)
        else:
            raw = item
        if raw is None:
            continue
        text = _txt(raw)
        if text != "":
            return text
    return ""


def _manual_fields(
    wo_doc=None, quality_doc=None, inp_prodloc="", inp_mat_stock="", alt_bom=""
):
    """Resolve manual fields from POST, first_stage_quality, or WO doc."""
    wo_doc = wo_doc or {}
    quality_doc = quality_doc or {}
    loc = _pick_field(
        inp_prodloc,
        (quality_doc, "inp_prodloc"),
        (quality_doc, "INP_LOC"),
        (wo_doc, "inp_prodloc"),
        (wo_doc, "INP_LOC"),
    )
    stk = _pick_field(
        inp_mat_stock,
        (quality_doc, "inp_mat_stock"),
        (quality_doc, "INP_STK_QTY"),
        (wo_doc, "inp_mat_stock"),
        (wo_doc, "INP_STK_QTY"),
    )
    bom = _pick_field(
        alt_bom,
        (quality_doc, "alt_bom"),
        (quality_doc, "ALT_BOM"),
        (wo_doc, "alt_bom"),
        (wo_doc, "ALT_BOM"),
    )
    return loc, stk, bom


def _stk_qty(value):
    """Parse stock qty for SAP INP_STK_QTY."""
    text = _txt(value)
    if not text:
        return 0
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _sap_lookup_value(row, keys):
    """Pick the first non-empty SAP value from a list of candidate keys."""
    if not isinstance(row, dict):
        return ""
    for key in keys:
        value = row.get(key)
        if value is None:
            continue
        text = _txt(value)
        if text:
            return text
    return ""


def _collect_sap_rows(sap_data):
    """Extract the first table/list payload from SAP response data."""
    if not isinstance(sap_data, dict):
        return []

    flat_row_keys = {
        "WONUM",
        "WOQTY",
        "MATERIAL",
        "OLD_MATERIAL",
        "TOOLCODE",
        "COIL_NO",
        "INPUT_MATERIAL",
        "INP_PRODLOC",
        "INP_MATSTOCK",
        "ALT_BOM",
        "WORK_CENTER",
    }
    if flat_row_keys.intersection(sap_data.keys()):
        return [sap_data]

    for key in (
        "IT_MACHINE_LOAD_DET",
        "IT_MATWORKCENTER_DET",
        "IT_OUTPUT",
        "IT_OUT",
        "IT_RESULT",
        "ET_RESULT",
        "RESULT",
        "TABLE",
        "IT_DATA",
        "DATA",
        "OUTTAB",
    ):
        value = sap_data.get(key)
        if isinstance(value, list):
            return value
        if isinstance(value, dict):
            for nested_key in (
                "IT_MATWORKCENTER_DET",
                "IT_OUTPUT",
                "IT_OUT",
                "IT_RESULT",
                "ET_RESULT",
                "RESULT",
                "TABLE",
                "IT_DATA",
                "OUTTAB",
                "ROWS",
            ):
                nested_value = value.get(nested_key)
                if isinstance(nested_value, list):
                    return nested_value
    for value in sap_data.values():
        if isinstance(value, list):
            return value
    return []


def _lookup_work_order_master_by_sap(db, sap_plant, work_order, work_center):
    """Call ZPP_FM_MATWORKCENTER_DET and return normalized SAP master row data."""
    wo = _txt(work_order)
    wc = _txt(work_center)
    if not wo:
        return {"status": False, "message": "WO Order is required."}
    if not wc:
        return {"status": False, "message": "Work Center is required."}

    try:
        response = call_bapi(
            SAP_WORKCENTER_LOOKUP_FM,
            {
                "PLANT": sap_plant,
                "LV_FLAG": SAP_LOOKUP_FLAG,
                "LV_WONO": wo,
                "LV_WORKCENTER": wc,
            },
        )
        print("SAP LOOKUP RESPONSE →", response)
    except Exception as exc:
        logger.exception("SAP lookup failed for WO=%s WC=%s", wo, wc)
        return {
            "status": False,
            "message": "SAP lookup failed for the entered Work Order and Work Center.",
        }

    if not isinstance(response, dict):
        return {"status": False, "message": "Invalid response from SAP."}

    if not response.get("status"):
        sap_data = response.get("data") or "No response from SAP"
        return {
            "status": False,
            "message": str(sap_data).strip() or "No response from SAP.",
        }

    sap_data = response.get("data") or {}
    sap_return = sap_data.get("RETURN") or {}
    if isinstance(sap_return, dict):
        sap_message = _txt(sap_return.get("MESSAGE"))
        sap_type = _txt(sap_return.get("TYPE"))
        if sap_type and sap_type.upper() != "S" and sap_message:
            return {"status": False, "message": sap_message}

    rows = _collect_sap_rows(sap_data)
    if not rows:
        return {
            "status": False,
            "message": "No matching data found for the entered Work Order and Work Center.",
        }

    filtered_rows = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        row_wo = _txt(
            row.get("WONUM")
            or row.get("WO_ORDER")
            or row.get("WO")
            or row.get("WO_NUM")
        )
        row_wc = _txt(
            row.get("WORK_CENTER")
            or row.get("WORKCENTER")
            or row.get("WC")
            or row.get("WORKCENTRE")
        )
        if row_wo == wo and (not wc or row_wc == wc):
            filtered_rows.append(row)

    if filtered_rows:
        row = filtered_rows[0]
    else:
        row = rows[0]

    if not isinstance(row, dict):
        return {
            "status": False,
            "message": "No matching data found for the entered Work Order and Work Center.",
        }

    lookup = {
        "coil_code": _sap_lookup_value(row, ("COIL_NO", "COILNO", "COIL_CODE", "COIL")),
        "input_material": _sap_lookup_value(
            row, ("INPUT_MATERIAL", "IP_MATERIAL", "MATERIAL", "MATNR")
        ),
        "inp_prodloc": _sap_lookup_value(
            row, ("INP_PRODLOC", "IP_PRODLOC", "LOCATION", "LGORT", "SLOC")
        ),
        "inp_mat_stock": _sap_lookup_value(
            row, ("INP_MATSTOCK", "INP_MAT_STOCK", "IP_STOCKQTY", "STOCK_QTY")
        ),
        "output_material": _sap_lookup_value(
            row, ("MATERIAL", "OP_MATERIAL", "MATNR", "INPUT_MATERIAL")
        ),
        "alt_bom": _sap_lookup_value(row, ("ALT_BOM", "ALTBOM", "BOM")),
        "tool_code": _sap_lookup_value(row, ("TOOLCODE", "TOOL_CODE", "TOOL", "IDNRK")),
        "planned_qty": _sap_lookup_value(row, ("LOT_QTY", "WOQTY", "WO_QTY", "QTY")),
    }

    if (
        not lookup["coil_code"]
        and not lookup["input_material"]
        and not lookup["output_material"]
    ):
        return {
            "status": False,
            "message": "No matching data found for the entered Work Order and Work Center.",
        }

    return {"status": True, "data": lookup}


def _build_prodent_row(doc, sap_plant, inp_prodloc="", inp_mat_stock="", alt_bom=""):
    """Map work_order_entry → ZBAPI_PRODENT_OT INPUT2 row."""
    sap_date, sap_time = _sap_date_time(doc.get("timestamp"))
    coil_code = _pick_field((doc, "coil_code"), (doc, "RM_COIL_BATCH"))
    stk_text = _txt(inp_mat_stock)
    stk = _stk_qty(inp_mat_stock) if stk_text else None
    return {
        "ENT_TYPE": SAP_ENT_TYPE,
        "STAGE": SAP_STAGE,
        "PLANT": sap_plant,
        "DATE": sap_date,
        "TIME": sap_time,
        "WO_ORDER": _pick_field((doc, "work_order"), (doc, "WO_ORDER")),
        "RM_COIL_BATCH": coil_code,
        "INP_MAT": _pick_field((doc, "input_material"), (doc, "input_material")),
        "INP_LOC": _txt(inp_prodloc),
        "INP_BATCH": _pick_field(
            (doc, "INP_BATCH"), (doc, "coil_code"), (doc, "RM_COIL_BATCH")
        ),
        "INP_STK_QTY": stk,
        "OP_MAT": _pick_field(
            (doc, "output_material"), (doc, "material"), (doc, "OP_MAT")
        ),
        "ALT_BOM": _txt(alt_bom),
        "TOOL_CODE": _pick_field((doc, "tool_code"), (doc, "TOOL_CODE")),
        "WORK_CENTER": _pick_field((doc, "machine_id"), (doc, "WORK_CENTER")),
        "EMPNO": _sap_empno(_pick_field((doc, "operator_id"), (doc, "EMPNO"))),
        "PROD_QTY": _qty(_pick_field((doc, "work_order_count"), (doc, "PROD_QTY"))),
        "LOT_QTY": _qty(_pick_field((doc, "planned_qty"), (doc, "LOT_QTY"))),
        "REJ_QTY": _sap_rej_qty(_pick_field((doc, "rejected_count"), (doc, "REJ_QTY"))),
        "FLAG": SAP_FLAG,
    }


def _sap_post_row(row):
    """Table SAP fields only — reference_id stays DB-only."""
    out = {key: row.get(key) for key in TABLE_SAP_KEYS}
    out["REJ_QTY"] = _sap_rej_qty(out.get("REJ_QTY"))
    return out


def _table_field_missing(key, value):
    if key in NUMERIC_TABLE_SAP_KEYS:
        return value is None or value == ""
    return _txt(value) == ""


def _validate_table_sap_row(row):
    """All table columns must be present before SAP post."""
    missing = [
        label
        for key, label in TABLE_SAP_FIELDS
        if key not in OPTIONAL_TABLE_SAP_KEYS
        and _table_field_missing(key, row.get(key))
    ]
    if missing:
        return False, "Missing required fields: " + ", ".join(missing)
    return True, None


MASTER_FIELDS = (
    ("work_order", "WO Order"),
    ("coil_code", "RM Coil Batch"),
    ("input_material", "Inp Mat"),
    ("inp_prodloc", "Inp Prod Loc"),
    ("inp_batch", "Inp Batch"),
    ("inp_mat_stock", "Inp Mat Stock"),
    ("output_material", "OP Mat"),
    ("alt_bom", "Alt Bom"),
    ("tool_code", "Tool Code"),
    ("machine_id", "Work Center"),
    ("operator_id", "EmpNo"),
    ("work_order_count", "Prod Qty"),
    ("planned_qty", "Wo Qty"),
    ("rejected_count", "Rej Qty"),
)
MASTER_REQUIRED_FIELDS = frozenset(
    key for key, _ in MASTER_FIELDS if key not in {"alt_bom", "rejected_count"}
)
MASTER_NUMERIC_FIELDS = frozenset(
    {"inp_mat_stock", "work_order_count", "planned_qty", "rejected_count"}
)


def _master_value(request, key):
    return _txt(request.POST.get(key))


def _master_doc(request, sap_plant):
    """Build one manual row using server-side UTC timestamp for new records."""
    values = {key: _master_value(request, key) for key, _ in MASTER_FIELDS}
    if not values.get("inp_batch"):
        values["inp_batch"] = values.get("coil_code", "")
    if not values.get("coil_code"):
        values["coil_code"] = values.get("inp_batch", "")
    for key in ("work_order_count", "planned_qty", "rejected_count", "inp_mat_stock"):
        if values.get(key) not in (None, ""):
            values[key] = _qty(values[key])
    values["timestamp"] = datetime.now(timezone.utc)
    return values


def _validate_master_doc(doc):
    missing = [
        label
        for key, label in MASTER_FIELDS
        if key in MASTER_REQUIRED_FIELDS and not doc[key]
    ]
    if missing:
        return "Missing required fields: " + ", ".join(missing)
    for key in MASTER_NUMERIC_FIELDS:
        if not doc[key]:
            continue
        try:
            if float(doc[key]) < 0:
                return f"{key} must be zero or more."
        except ValueError:
            return f"{key} must be a number."
    return None


def _find_work_order_entry(collection, reference_id="", work_order="", work_center=""):
    """Find WO row by reference_id, else WO + work center."""
    ref_text = _txt(reference_id)
    if ref_text:
        try:
            doc = collection.find_one({"reference_id": int(ref_text)})
            if doc:
                return doc
        except (TypeError, ValueError):
            pass

    wo = _txt(work_order)
    wc = _txt(work_center)
    if wo and wc:
        return collection.find_one(
            {
                "$or": [
                    {"work_order": wo, "machine_id": wc},
                    {"WO_ORDER": wo, "WORK_CENTER": wc},
                ]
            },
            sort=[("timestamp", -1)],
        )
    return None


def _quality_lookup(db, reference_ids):
    """Map reference_id → first_stage_quality doc."""
    if not reference_ids:
        return {}
    out = {}
    for row in db[FIRST_STAGE_QUALITY].find(
        {"reference_id": {"$in": list(reference_ids)}},
        {"_id": 0},
    ):
        out[row.get("reference_id")] = row
    return out


def _save_first_stage_quality(db, wo_doc, sap_row, approved_by=""):
    """Upsert SAP payload + source WO fields into first_stage_quality."""
    ref_id = wo_doc.get("reference_id")
    now = datetime.now(timezone.utc)
    payload = {
        "reference_id": ref_id,
        "source_collection": WORK_ORDER_ENTRY,
        "work_order": _txt(wo_doc.get("work_order")),
        "operator_id": _txt(wo_doc.get("operator_id")),
        "machine_id": _txt(wo_doc.get("machine_id")),
        "machine_name": _txt(wo_doc.get("machine_name")),
        "process_name": _txt(wo_doc.get("process_name")),
        "input_material": _txt(wo_doc.get("input_material")),
        "material": _txt(wo_doc.get("material")),
        "tool_code": _txt(wo_doc.get("tool_code")),
        "coil_code": _txt(wo_doc.get("coil_code")),
        "planned_qty": _qty(wo_doc.get("planned_qty")),
        "work_order_count": _qty(wo_doc.get("work_order_count")),
        "rejected_count": (
            _qty(wo_doc.get("rejected_count"))
            if _txt(wo_doc.get("rejected_count"))
            else ""
        ),
        "timestamp": wo_doc.get("timestamp"),
        "inp_prodloc": _txt(sap_row.get("INP_LOC")),
        "inp_mat_stock": sap_row.get("INP_STK_QTY"),
        "alt_bom": _txt(sap_row.get("ALT_BOM")),
        "sap": _sap_post_row(sap_row),
        "flag": 1,
        "approved": True,
        "approved_by": approved_by,
        "approved_at": now,
        "updated_at": now,
    }
    if ref_id is not None:
        quality_filter = {"reference_id": ref_id}
    else:
        quality_filter = {
            "work_order": _txt(wo_doc.get("work_order")),
            "machine_id": _txt(wo_doc.get("machine_id")),
            "timestamp": wo_doc.get("timestamp"),
        }
    db[FIRST_STAGE_QUALITY].update_one(
        quality_filter,
        {"$set": payload, "$setOnInsert": {"created_at": now}},
        upsert=True,
    )


def _tag_sap(message):
    msg = str(message or "").strip() or "Unknown SAP response"
    if msg.upper().startswith("[SAP"):
        return msg
    return f"[SAP · {SAP_PRODENT_FM}] {msg}"


def _post_prodent_ot(row):
    """Post one first-stage production row to ZBAPI_PRODENT_OT."""

    print("hiiiiiiiiiiiiii")
    sap_row = _sap_post_row(row)
    payload = {"INPUT2": [sap_row]}
    print("SAP PAYLOAD →", payload)
    response = call_bapi(SAP_PRODENT_FM, payload)
    if not response:
        return {"status": False, "message": _tag_sap("No response from SAP")}

    sap_data = response.get("data")
    print("SAP DATA →", sap_data)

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

    # Only from_date / to_date / work_center / op_mat are valid GET params.
    # Any other params mean the modal form submitted as GET (JS failed to
    # intercept). Redirect to clean URL so form data never appears in the URL.
    allowed_params = {"from_date", "to_date", "work_center", "op_mat"}
    if set(request.GET.keys()) - allowed_params:
        from_date_clean = (request.GET.get("from_date") or "").strip()
        to_date_clean = (request.GET.get("to_date") or "").strip()
        work_center_clean = (request.GET.get("work_center") or "").strip()
        op_mat_clean = (request.GET.get("op_mat") or "").strip()
        from django.urls import reverse

        base = reverse("first_stage_entry")
        parts = [
            f"from_date={from_date_clean}" if from_date_clean else "",
            f"to_date={to_date_clean}" if to_date_clean else "",
            f"work_center={work_center_clean}" if work_center_clean else "",
            f"op_mat={op_mat_clean}" if op_mat_clean else "",
        ]
        qs = "&".join(filter(None, parts))
        return redirect(f"{base}?{qs}" if qs else base)

    db = get_db_connection_machine(plant_code)
    collection = db[WORK_ORDER_ENTRY]

    now = _now_ist()
    business_day = get_business_day(now, plant_code)
    default_report_date = business_day - timedelta(days=1)
    today_str = default_report_date.strftime("%Y-%m-%d")
    from_date = (request.GET.get("from_date") or "").strip() or today_str
    to_date = (request.GET.get("to_date") or "").strip() or today_str
    work_center = (request.GET.get("work_center") or "").strip()
    op_mat = (request.GET.get("op_mat") or "").strip()

    try:
        from_day = datetime.strptime(from_date, "%Y-%m-%d").date()
        to_day = datetime.strptime(to_date, "%Y-%m-%d").date()
        if to_day < from_day:
            raise ValueError("End date is before start date")
    except ValueError:
        messages.error(request, "Choose a valid date range. Showing today's shifts.")
        from_date = to_date = today_str
        from_day = to_day = default_report_date

    start, _ = _shift_bounds(from_day, plant_code, db)
    _, end_exclusive = _shift_bounds(to_day, plant_code, db)
    query = {"timestamp": {"$gte": start, "$lt": end_exclusive}}
    if work_center:
        query["$or"] = [
            {"machine_id": work_center},
            {"WORK_CENTER": work_center},
        ]
    if op_mat:
        query["$and"] = query.get("$and", []) + [
            {
                "$or": [
                    {"output_material": op_mat},
                    {"material": op_mat},
                    {"OP_MAT": op_mat},
                ]
            }
        ]

    base_query = {"timestamp": {"$gte": start, "$lt": end_exclusive}}
    work_center_options = sorted(
        {
            v
            for v in collection.distinct("machine_id", base_query)
            + collection.distinct("WORK_CENTER", base_query)
            if v
        }
    )
    op_mat_options = sorted(
        {
            v
            for v in collection.distinct("output_material", base_query)
            + collection.distinct("material", base_query)
            + collection.distinct("OP_MAT", base_query)
            if v
        }
    )

    sap_plant = _sap_plant_code(db, plant_code)
    master_date = today_str
    master_time = now.strftime("%H:%M:%S")
    raw_docs = list(collection.find(query).sort("timestamp", 1))
    quality_map = _quality_lookup(
        db,
        [d.get("reference_id") for d in raw_docs if d.get("reference_id") is not None],
    )

    records = []
    for doc in raw_docs:
        quality = quality_map.get(doc.get("reference_id")) or {}
        loc, stk, bom = _manual_fields(wo_doc=doc, quality_doc=quality)
        sap_row = _build_prodent_row(doc, sap_plant, loc, stk, bom)
        sap_row["INP_LOC"] = loc
        doc["sap"] = sap_row
        doc["inp_prodloc"] = loc
        doc["inp_mat_stock"] = stk
        doc["alt_bom"] = bom
        doc["has_inp_prodloc"] = loc != ""
        doc["has_inp_mat_stock"] = stk != ""
        doc["has_alt_bom"] = bom != ""
        # ADD THIS
        entry_date, entry_time = _html_date_time(doc.get("timestamp"))

        doc["entry_date"] = entry_date
        doc["entry_time"] = entry_time
        doc["timestamp_time"] = _timestamp_time(doc.get("timestamp"))
        doc["timestamp_sort"] = _timestamp_sort_value(doc.get("timestamp"))
        doc["id"] = str(doc.pop("_id"))
        records.append(doc)

    reconciliation = get_latest_first_stage_reconciliation(db, plant_code) or {}
    reconciliation_start = reconciliation.get("window_start")
    reconciliation_end = reconciliation.get("window_end")
    reconciliation_matches_window = (
        reconciliation_start == start and reconciliation_end == end_exclusive
    )
    sap_work_orders = (
        {
            _canonical_work_order(work_order)
            for work_order in reconciliation.get("sap_work_orders", [])
        }
        if reconciliation_matches_window
        else set()
    )

    approved = []
    pending = []
    for row in records:
        is_local_approved = row.get("flag") == 1 or row.get("approved")
        is_sap_approved = (
            _canonical_work_order(row.get("work_order") or row.get("WO_ORDER"))
            in sap_work_orders
        )
        if is_local_approved or is_sap_approved:
            approved.append(row)
        else:
            pending.append(row)

    if reconciliation_matches_window:
        db_work_orders = {
            _canonical_work_order(row.get("work_order") or row.get("WO_ORDER"))
            for row in records
        }
        for sap_row in reconciliation.get("sap_rows", []):
            work_order = _txt(sap_row.get("work_order"))
            if not work_order or _canonical_work_order(work_order) in db_work_orders:
                continue
            raw = sap_row.get("raw") or {}
            sap_data = {
                "WO_ORDER": work_order,
                "RM_COIL_BATCH": _pick_field(
                    (raw, "COIL_NO"), (raw, "COIL_CODE"), (raw, "COIL")
                ),
                "INP_MAT": _pick_field(
                    (raw, "INPUT_MATERIAL"), (raw, "MATERIAL"), (raw, "MATNR")
                ),
                "INP_BATCH": _pick_field(
                    (raw, "INP_BATCH"), (raw, "COIL_NO"), (raw, "COIL_CODE")
                ),
                "INP_STK_QTY": _pick_field(
                    (raw, "INP_MATSTOCK"), (raw, "INP_MAT_STOCK"), (raw, "STOCK_QTY")
                ),
                "OP_MAT": _pick_field(
                    (raw, "OP_MATERIAL"), (raw, "MATERIAL"), (raw, "MATNR")
                ),
                "ALT_BOM": _pick_field((raw, "ALT_BOM"), (raw, "ALTBOM")),
                "TOOL_CODE": _pick_field(
                    (raw, "TOOLCODE"), (raw, "TOOL_CODE"), (raw, "TOOL")
                ),
                "WORK_CENTER": _pick_field(
                    (raw, "WORK_CENTER"), (raw, "WORKCENTER"), (raw, "WC")
                ),
                "EMPNO": _pick_field((raw, "EMPNO"), (raw, "EMP_NO")),
                "PROD_QTY": _pick_field((raw, "PROD_QTY"), (raw, "PROD_QTY")),
                "LOT_QTY": _pick_field((raw, "LOT_QTY"), (raw, "WOQTY")),
                "REJ_QTY": "",
                "DATE": _pick_field((raw, "DATE"), (raw, "WO_DATE")),
                "FLAG": "W",
            }
            approved.append(
                {
                    "id": f"sap-{_canonical_work_order(work_order)}",
                    "sap": sap_data,
                    "work_order": work_order,
                    "approved": True,
                    "sap_only": True,
                    "entry_date": "",
                    "timestamp_time": "",
                    "timestamp_sort": "",
                }
            )

    return render(
        request,
        "pressmachine/firststageentry.html",
        {
            "approved_records": approved,
            "pending_records": pending,
            "from_date": from_date,
            "to_date": to_date,
            "work_center": work_center,
            "op_mat": op_mat,
            "work_center_options": work_center_options,
            "op_mat_options": op_mat_options,
            "approved_count": len(approved),
            "pending_count": len(pending),
            "total_count": len(records),
            "reconciliation_status": reconciliation.get("status", "not_run"),
            "reconciliation_run_at": reconciliation.get("run_at"),
            "master_ent_type": SAP_ENT_TYPE,
            "master_stage": SAP_STAGE,
            "master_plant": sap_plant,
            "master_date": master_date,
            "master_time": master_time,
            "shift_window_start": start.strftime("%Y-%m-%d %H:%M"),
            "shift_window_end": end_exclusive.strftime("%Y-%m-%d %H:%M"),
            "master_flag": SAP_FLAG,
        },
    )


@mongo_login_required
def lookup_work_order_master_details(request):
    """Fetch SAP master data for the selected WO and work center."""
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request method."}, status=405)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Your session has expired."}, status=400)

    db = get_db_connection_machine(plant_code)
    sap_plant = _sap_plant_code(db, plant_code)
    if not sap_plant:
        return JsonResponse(
            {"error": "SAP plant not found for this login."}, status=400
        )

    work_order = _txt(request.POST.get("work_order") or request.POST.get("WO"))
    work_center = _txt(
        request.POST.get("machine_id")
        or request.POST.get("work_center")
        or request.POST.get("WORK_CENTER")
    )
    lookup = _lookup_work_order_master_by_sap(db, sap_plant, work_order, work_center)
    print("LOOKUP RESULT →", lookup)
    if not lookup.get("status"):
        return JsonResponse(
            {"success": False, "error": lookup.get("message")}, status=400
        )

    return JsonResponse({"success": True, "data": lookup.get("data", {})})


@mongo_login_required
def reconcile_work_order_master_details(request):
    """Run the SAP work-order reconciliation for the current shift window."""
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request method."}, status=405)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Your session has expired."}, status=400)

    try:
        result = reconcile_first_stage_sap_work_orders(plant_code)
    except Exception:
        logger.exception(
            "Manual first-stage SAP reconciliation failed for plant=%s",
            plant_code,
        )
        return JsonResponse(
            {"success": False, "error": "SAP reconciliation failed."},
            status=400,
        )

    return JsonResponse(
        {
            "success": True,
            "status": result["status"],
            "old_material_count": len(result["old_materials"]),
            "sap_work_order_count": len(result["sap_work_orders"]),
            "error_count": len(result["errors"]),
            "errors": result["errors"],
        }
    )


@mongo_login_required
def work_order_master_save(request):
    """Insert or update a manual SAP production row in work_order_entry."""
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request method."}, status=405)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Your session has expired."}, status=400)

    db = get_db_connection_machine(plant_code)
    sap_plant = _sap_plant_code(db, plant_code)
    if not sap_plant:
        return JsonResponse(
            {"error": "SAP plant not found for this login."}, status=400
        )
    try:
        doc = _master_doc(request, sap_plant)
    except ValueError as exc:
        return JsonResponse({"error": str(exc)}, status=400)

    sap_lookup = _lookup_work_order_master_by_sap(
        db,
        sap_plant,
        doc.get("work_order"),
        doc.get("machine_id"),
    )
    if not sap_lookup.get("status"):
        return JsonResponse({"error": sap_lookup.get("message")}, status=400)

    sap_values = sap_lookup.get("data", {}) or {}
    for key, value in sap_values.items():
        if key not in doc or not _txt(doc.get(key)):
            doc[key] = value

    if not doc.get("inp_batch"):
        doc["inp_batch"] = doc.get("coil_code", "")
    if not doc.get("coil_code"):
        doc["coil_code"] = doc.get("inp_batch", "")

    error = _validate_master_doc(doc)
    if error:
        return JsonResponse({"error": error}, status=400)

    entry_id = _txt(request.POST.get("entry_id"))
    try:
        if entry_id:
            if not ObjectId.is_valid(entry_id):
                return JsonResponse({"error": "Invalid work order id."}, status=400)
            result = db[WORK_ORDER_ENTRY].update_one(
                {"_id": ObjectId(entry_id)}, {"$set": doc}
            )
            if result.matched_count != 1:
                return JsonResponse({"error": "Work order not found."}, status=404)
            log_event(request, 1, f"Manual work order updated: id={entry_id}")
            return JsonResponse({"success": True, "message": "Work order updated."})

        result = db[WORK_ORDER_ENTRY].insert_one(doc)
        log_event(request, 1, f"Manual work order saved: id={result.inserted_id}")
    except Exception:
        logger.exception("Manual work order master save failed")
        return JsonResponse({"error": "Database save failed."}, status=400)

    return JsonResponse({"success": True, "message": "Work order saved."})


@mongo_login_required
def first_stage_approve(request):
    """Approve first stage: post ZBAPI_PRODENT_OT, then save first_stage_quality."""
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request method"}, status=405)

    reference_id = (request.POST.get("reference_id") or "").strip()
    work_order = (request.POST.get("work_order") or "").strip()
    work_center = (request.POST.get("work_center") or "").strip()
    if not reference_id and not (work_order and work_center):
        return JsonResponse(
            {"error": "Missing work order details for approval."},
            status=400,
        )

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse(
            {"error": "Your session has expired. Please log in again."},
            status=400,
        )

    db = get_db_connection_machine(plant_code)
    collection = db[WORK_ORDER_ENTRY]
    doc = _find_work_order_entry(collection, reference_id, work_order, work_center)
    if not doc:
        return JsonResponse({"error": "Record not found"}, status=404)

    ref_id = doc.get("reference_id")

    if doc.get("flag") == 1 or doc.get("approved"):
        return JsonResponse({"error": "This entry is already approved."}, status=400)

    sap_plant = _sap_plant_code(db, plant_code)
    if not sap_plant:
        return JsonResponse(
            {"error": "SAP plant not found for this login."}, status=400
        )

    quality = {}
    if ref_id is not None:
        quality = db[FIRST_STAGE_QUALITY].find_one({"reference_id": ref_id}) or {}
    elif doc.get("work_order") and doc.get("machine_id"):
        quality = (
            db[FIRST_STAGE_QUALITY].find_one(
                {
                    "work_order": _txt(doc.get("work_order")),
                    "machine_id": _txt(doc.get("machine_id")),
                },
                sort=[("timestamp", -1)],
            )
            or {}
        )
    loc, stk, bom = _manual_fields(
        wo_doc=doc,
        quality_doc=quality,
        inp_prodloc=request.POST.get("inp_prodloc"),
        inp_mat_stock=request.POST.get("inp_mat_stock"),
        alt_bom=request.POST.get("alt_bom"),
    )
    if _stk_qty(stk) is None and stk:
        return JsonResponse({"error": "Inp Mat Stock must be a number."}, status=400)

    row = _build_prodent_row(doc, sap_plant, loc, stk, bom)
    ok, err = _validate_table_sap_row(row)
    if not ok:
        return JsonResponse({"error": err}, status=400)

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

    approved_by = (
        request.session.get("employee_name")
        or request.session.get("employee_code")
        or "Unknown"
    )
    _save_first_stage_quality(db, doc, row, approved_by=approved_by)

    saved_work_order = _pick_field((doc, "work_order"), (doc, "WO_ORDER"))
    saved_work_center = _pick_field((doc, "machine_id"), (doc, "WORK_CENTER"))
    wo_filter = (
        {"reference_id": ref_id}
        if ref_id is not None
        else {
            "$or": [
                {"work_order": saved_work_order, "machine_id": saved_work_center},
                {"WO_ORDER": saved_work_order, "WORK_CENTER": saved_work_center},
            ],
            "timestamp": doc.get("timestamp"),
        }
    )
    collection.update_one(
        wo_filter,
        {"$set": {"flag": 1, "approved": True, "sap_flag": SAP_FLAG}},
    )

    log_event(
        request,
        1,
        f"First stage entry approved: WO={doc.get('work_order')} ref={ref_id}",
    )
    return JsonResponse(
        {
            "success": True,
            "reference_id": ref_id,
            "inp_prodloc": loc,
            "inp_mat_stock": stk,
            "alt_bom": bom,
            "message": sap_result.get("message") or _tag_sap("Approved"),
        }
    )
