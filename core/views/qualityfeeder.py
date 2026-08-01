"""Quality Feeder views — list, filter, and dual SAP approval."""

import calendar
import logging
import re
import traceback
from datetime import date, datetime

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render

from core.Callbapi import call_bapi
from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability

logger = logging.getLogger(__name__)

# UI / Mongo field names for ZBAPI_QUALITY_FEEDER_OT row (passed inside SAP table param).
# Tuple: sap_name, db_fallback_keys, always_editable, always_required
SAP_QUALITY_FIELD_SPECS = [
    ("EMPNO", [], False, True),  # AMS login only — never from DB
    ("PLANT", ["PLANT", "sap_plant_code", "plant"], False, True),
    ("LOCATION", ["LOCATION", "location"], False, False),
    ("TYPE", ["TYPE", "type"], True, False),
    ("PARTNO", ["PARTNO", "partno", "part_name", "OP_OLDMATERIAL"], False, True),
    ("MATERIAL", ["MATERIAL", "material_code", "material"], False, True),
    ("WONO", ["WONO", "wono", "work_order"], False, True),
    ("DATE", ["DATE", "date"], False, True),
    (
        "MATERIAL_DESCRIPTION",
        [
            "MATERIAL_DESCRIPTION",
            "material_description",
            "machine_description",
            "MAKTX",
        ],
        False,
        True,
    ),
    ("QUALITY", ["wo_qty", "work_order_count"], False, False),  # WO qty
    ("OKQTY", ["OKQTY", "ok_qty", "production_count"], False, True),
    ("QTU", ["QTU", "qtu"], True, True),
    ("DEF", ["DEF", "def", "defect", "defect_code"], True, False),
    ("CAUSE", ["CAUSE", "cause", "CAUS", "caus", "cause_code"], True, False),
    ("REASON", ["REASON", "reason"], True, False),
    ("CFLAG", ["CFLAG", "cflag"], True, False),
]

# Posted to SAP; REJECTION/REWORK are UI helpers that feed REJREW.
SAP_QUALITY_ALL_FIELDS = [name for name, *_rest in SAP_QUALITY_FIELD_SPECS] + ["REJREW"]
SAP_ALWAYS_REQUIRED = {
    name for name, _keys, _edit, required in SAP_QUALITY_FIELD_SPECS if required
}
QTU_CHOICES = ("OK", "REJECTION", "REWORK")


def _rejection_reason_text(rejection_details):
    """Join rejection reason strings for display / SAP REASON."""
    if not rejection_details:
        return ""
    reasons = []
    for item in rejection_details:
        if not isinstance(item, dict):
            continue
        reason = (item.get("reason") or "").strip()
        if reason:
            reasons.append(reason)
    return ", ".join(reasons)


def _format_operator_no(operator_id):
    """SAP expects last 6 digits of employee number."""
    raw_emp = str(operator_id or "").strip()
    if not raw_emp:
        return ""
    return raw_emp[-6:] if len(raw_emp) >= 6 else raw_emp.zfill(6)


def _session_login_empno(request):
    """
    AMS SignIn employee code only (request.session['employee_code']).
    Never use Quality_Feeder operator_id / DB EMPNO / employee_name.
    Backfills session when older SignIn omitted employee_code.
    """
    emp = str(request.session.get("employee_code") or "").strip()
    if emp:
        return emp

    user_id = request.session.get("user_id")
    plant_code = request.session.get("plant_code")
    if not user_id or not plant_code:
        return ""

    try:
        from bson import ObjectId

        db = get_db_connection_machine(plant_code)
        if db is None:
            return ""
        user = db["users"].find_one({"_id": ObjectId(str(user_id))}, {"username": 1})
        emp = str((user or {}).get("username") or "").strip()
        if emp:
            request.session["employee_code"] = emp
        return emp
    except Exception:
        logger.exception("Failed to resolve login employee_code from session user_id")
        return ""


def _doc_date_time(doc):
    """DATE / TIME strings for SAP from doc timestamp (fallback now)."""
    ts = doc.get("timestamp") if doc else None
    if isinstance(ts, datetime):
        return ts.strftime("%d.%m.%Y"), ts.strftime("%H:%M:%S")
    if isinstance(ts, str) and ts.strip():
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(ts.strip()[:19], fmt)
                return parsed.strftime("%d.%m.%Y"), parsed.strftime("%H:%M:%S")
            except ValueError:
                continue
    now = datetime.now()
    return now.strftime("%d.%m.%Y"), now.strftime("%H:%M:%S")


def _lookup_doc_value(doc, keys):
    """Return first non-empty value for any of the given keys."""
    for key in keys:
        value = doc.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text != "":
            return text
    return ""


def _safe_int(value, default=0):
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return default


def _default_qtu(doc):
    """Suggest QTU from Quality_Feeder quantities."""
    rejected = _safe_int(doc.get("rejected_count"))
    rework = _safe_int(doc.get("rework_count"))
    if rework > 0:
        return "REWORK"
    if rejected > 0:
        return "REJECTION"
    return "OK"


def _build_sap_fields(doc, session_empno=""):
    """
    Build SAP field cells for UI.
    EMPNO = AMS login only. QUALITY = WO qty.
    After OKQTY: REJECTION (readonly) + REWORK (always editable).
    """
    date_str, _time_str = _doc_date_time(doc)
    reason_default = _rejection_reason_text(doc.get("rejection_details") or [])
    total_rejected = _safe_int(doc.get("rejected_count"))
    rework_default = _safe_int(doc.get("rework_count"))
    if rework_default > total_rejected:
        rework_default = total_rejected
    rejection_balance = max(total_rejected - rework_default, 0)

    fields = []
    for sap_name, keys, always_edit, _required in SAP_QUALITY_FIELD_SPECS:
        value = _lookup_doc_value(doc, keys)

        if sap_name == "EMPNO":
            # AMS login employee code only — ignore DB operator_id
            value = _format_operator_no(session_empno)
            editable = False
        elif sap_name == "QUALITY":
            value = str(_safe_int(doc.get("wo_qty") or doc.get("work_order_count")))
            editable = False
        elif sap_name == "DATE" and not value:
            value = date_str
            editable = always_edit or not value
        elif sap_name == "PLANT" and value:
            value = str(value)
            editable = always_edit or not value
        elif sap_name == "WONO" and not value:
            value = str(doc.get("work_order") or "")
            editable = always_edit or not value
        elif sap_name == "REASON" and not value:
            value = reason_default
            editable = always_edit or not value
        elif sap_name == "QTU" and not value:
            value = _default_qtu(doc)
            editable = True
        elif sap_name == "CFLAG":
            # Blank = fetch DEF/CAUSE/REASON from SAP; S = save on Approval
            value = value or ""
            editable = (doc.get("status") or "").strip() != "Approved"
        else:
            editable = always_edit or not value

        fields.append(
            {
                "name": sap_name,
                "value": value,
                "editable": editable,
                "is_qtu": sap_name == "QTU",
                "is_rejection": False,
                "is_rework": False,
            }
        )

        # Insert REJECTION + REWORK UI columns right after OKQTY
        if sap_name == "OKQTY":
            fields.append(
                {
                    "name": "REJECTION",
                    "value": str(rejection_balance),
                    "editable": False,
                    "is_qtu": False,
                    "is_rejection": True,
                    "is_rework": False,
                    "total_rejected": total_rejected,
                }
            )
            fields.append(
                {
                    "name": "REWORK",
                    "value": str(rework_default),
                    "editable": True,
                    "is_qtu": False,
                    "is_rejection": False,
                    "is_rework": True,
                    "total_rejected": total_rejected,
                }
            )

    return fields


def _enrich_feeder_rows(data, session_empno=""):
    """Add display helpers used by the Quality Feeder table."""
    login_empno = _format_operator_no(session_empno)
    for item in data:
        if isinstance(item.get("timestamp"), datetime):
            item["timestamp"] = item["timestamp"].strftime("%Y-%m-%d %H:%M:%S")
        item["rejection_reason"] = _rejection_reason_text(
            item.get("rejection_details") or []
        )
        if item.get("ok_qty") is None:
            item["ok_qty"] = item.get("production_count", 0)
        item["total_rejected"] = _safe_int(item.get("rejected_count"))
        # Never expose DB operator as EMPNO to the UI
        item["login_empno"] = login_empno
        item["EMPNO"] = login_empno
        item["sap_fields"] = _build_sap_fields(item, session_empno=session_empno)
    return data


def _collect_sap_input_from_request(request):
    """
    Read SAP fields from POST and validate per SAP sheet rules.
    EMPNO forced from AMS session.
    REJECTION (readonly balance) + REWORK (editable) → REJREW for SAP by QTU.
    """
    sap_input = {}
    for field_name in SAP_QUALITY_FIELD_SPECS:
        name = field_name[0]
        sap_input[name] = (request.POST.get(name) or "").strip()

    # AMS login only — never trust POST / DB operator_id
    sap_input["EMPNO"] = _format_operator_no(_session_login_empno(request))

    if not sap_input.get("CFLAG"):
        sap_input["CFLAG"] = "S"

    qtu = (sap_input.get("QTU") or "").strip().upper()
    sap_input["QTU"] = qtu

    total_rejected = _safe_int(
        request.POST.get("total_rejected") or request.POST.get("rejected_count")
    )
    rework_count = _safe_int(request.POST.get("REWORK"))
    if rework_count > total_rejected:
        return None, "REWORK cannot be greater than total rejected qty"
    rejection_qty = max(total_rejected - rework_count, 0)
    # Prefer posted REJECTION if present (should match balance)
    posted_rejection = request.POST.get("REJECTION")
    if posted_rejection is not None and str(posted_rejection).strip() != "":
        rejection_qty = _safe_int(posted_rejection)

    if qtu == "REWORK":
        sap_input["REJREW"] = str(rework_count)
    elif qtu == "REJECTION":
        sap_input["REJREW"] = str(rejection_qty)
    else:
        sap_input["REJREW"] = "0"

    missing = [name for name in SAP_ALWAYS_REQUIRED if not sap_input.get(name)]
    if qtu not in QTU_CHOICES:
        missing.append("QTU")

    if qtu in ("REJECTION", "REWORK"):
        for name in ("DEF", "CAUSE", "REASON"):
            if not sap_input.get(name):
                missing.append(name)
        if _safe_int(sap_input.get("REJREW")) <= 0 and total_rejected > 0:
            # Still allow if total was 0; otherwise require qty
            if qtu == "REWORK" and rework_count <= 0:
                missing.append("REWORK")
            if qtu == "REJECTION" and rejection_qty <= 0:
                missing.append("REJECTION")
    elif qtu == "OK":
        sap_input["DEF"] = ""
        sap_input["CAUSE"] = ""
        sap_input["REASON"] = ""

    missing = list(dict.fromkeys(missing))
    if missing:
        return None, f"Required SAP fields missing: {', '.join(missing)}"

    sap_input["_rework_count"] = rework_count
    sap_input["_rejection_qty"] = rejection_qty
    sap_input["_total_rejected"] = total_rejected
    return sap_input, None


def fetch_process_details(work_order, sap_plant_code):
    """Fetch process details for a work order using BAPI."""
    try:
        bapi_params = {
            "LV_WONO": work_order,
            "PLANT": str(sap_plant_code),
            "LV_FLAG": "Q",
        }
        bapi_response = call_bapi("ZPP_FM_MATWORKCENTER_DET", bapi_params)

        if not isinstance(bapi_response, dict):
            return None, False, "Invalid response from BAPI", 0, []

        process_data = bapi_response.get("data", {})
        if not isinstance(process_data, dict):
            return None, False, str(process_data), 0, []
        process_data = process_data.get("IT_WOSTK_DET", [])

        if not process_data:
            return (
                None,
                False,
                "Work order not found or already completed in SAP.",
                0,
                [],
            )

        woqty = 0
        if process_data and isinstance(process_data, list):
            try:
                first_qty = next(
                    (
                        item.get("IP_STOCKQTY")
                        for item in process_data
                        if item.get("IP_STOCKQTY") not in (None, "")
                    ),
                    0,
                )
                woqty = float(first_qty or 0)
            except Exception:
                woqty = 0

        material_plant_list = [
            {
                "MATERIAL": item.get("OP_MATERIAL"),
                "PLANT": item.get("PLANT"),
                "OP_DESCRIPTION": item.get("OP_DESCRIPTION"),
                "WOQTY": item.get("WOQTY"),
                "IP_MATERIAL": item.get("IP_MATERIAL", ""),
                "IP_DESCRIPTION": item.get("IP_DESCRIPTION", ""),
                "IP_SLOC": item.get("IP_SLOC", ""),
                "ALT_BOM": item.get("ALT_BOM", ""),
                "IP_STOCKQTY": item.get("IP_STOCKQTY", 0),
                "LOT_QTY": item.get("LOT_QTY", 0),
            }
            for item in process_data
        ]

        process_result = [
            {
                "MATERIAL": item.get("OP_MATERIAL"),
                "WORK_CENTER": item.get("IDNRK"),
                "PLANT": item.get("PLANT"),
                "OP_DESCRIPTION": item.get("OP_DESCRIPTION", ""),
                "WOQTY": item.get("WOQTY"),
                "IP_MATERIAL": item.get("IP_MATERIAL", ""),
                "IP_DESCRIPTION": item.get("IP_DESCRIPTION", ""),
                "IP_SLOC": item.get("IP_SLOC", ""),
                "ALT_BOM": item.get("ALT_BOM", ""),
                "IP_STOCKQTY": item.get("IP_STOCKQTY", 0),
                "LOT_QTY": item.get("LOT_QTY", 0),
                "OP_OLDMATERIAL": item.get("OP_OLDMATERIAL", ""),
            }
            for item in process_data
        ]
        return (
            process_result,
            bapi_response.get("status", "unknown"),
            None,
            woqty,
            material_plant_list,
        )

    except ValueError:
        logger.exception("Value error during BAPI fetch.")
        return None, False, "Invalid value encountered.", 0, []
    except Exception as exc:
        logger.error("Error fetching process details for WO %s: %s", work_order, exc)
        return None, False, str(exc), 0, []


def post_to_sap_prodent_ot(
    sap_code,
    work_order,
    machine_id,
    operator_id,
    rejected_count,
    ok_qty,
    material_record,
):
    """Post production entry to SAP using ZBAPI_PRODENT_OT BAPI."""
    try:
        current_date = datetime.now().strftime("%d.%m.%Y")
        current_time = datetime.now().strftime("%H:%M:%S")

        if not material_record:
            material_record = {}

        operator_no = _format_operator_no(operator_id)

        payload = {
            "INPUT2": [
                {
                    "ENT_TYPE": "NEW DATE",
                    "STAGE": "WIP STAGE",
                    "PLANT": str(sap_code),
                    "DATE": current_date,
                    "TIME": current_time,
                    "WO_ORDER": work_order,
                    "RM_COIL_BATCH": "",
                    "INP_MAT": material_record.get("IP_MATERIAL") or "",
                    "INP_LOC": material_record.get("IP_SLOC") or "",
                    "INP_BATCH": "",
                    "INP_STK_QTY": float(material_record.get("IP_STOCKQTY", 0) or 0),
                    "OP_MAT": material_record.get("MATERIAL") or "",
                    "ALT_BOM": material_record.get("ALT_BOM") or "",
                    "TOOL_CODE": "",
                    "WORK_CENTER": (machine_id or "").strip(),
                    "EMPNO": operator_no,
                    "PROD_QTY": str(ok_qty or 0),
                    "LOT_QTY": str(material_record.get("LOT_QTY", 0) or 0),
                    "REJ_QTY": str(rejected_count or 0),
                    "FLAG": "S",
                }
            ]
        }

        logger.debug("SAP payload for ZBAPI_PRODENT_OT: %s", payload)
        response = call_bapi("ZBAPI_PRODENT_OT", payload)

        if not response or "data" not in response:
            return {"status": False, "message": "No response from SAP"}

        sap_data = response.get("data", {})
        sap_return = sap_data.get("RETURN", {})
        sap_type = sap_return.get("TYPE")
        sap_message = sap_return.get("MESSAGE")

        if not sap_message:
            errors = sap_data.get("IT_ERROR1", [])
            if errors:
                sap_type = errors[0].get("TYPE")
                sap_message = errors[0].get("MESSAGE")

        if not sap_message:
            sap_message = "Unknown SAP response"

        return {"status": sap_type == "S", "message": sap_message}

    except Exception as exc:
        logging.exception("SAP production posting crashed")
        return {"status": False, "message": str(exc)}


# ZBAPI_PRODENT_OT uses INPUT2; quality feeder FM uses a sibling table import.
_QUALITY_FEEDER_TABLE_CANDIDATES = (
    "INPUT1",
    "INPUT3",
    "IT_INPUT",
    "T_INPUT",
    "INPUT",
)
_QUALITY_FEEDER_TABLE_PARAM = None


def _quality_feeder_row(sap_row):
    """One quality-feeder row (EMPNO, PLANT, CFLAG, …) for the SAP table import."""
    return {name: str(sap_row.get(name) or "") for name in SAP_QUALITY_ALL_FIELDS}


def _call_quality_feeder_bapi(sap_row):
    """
    Call ZBAPI_QUALITY_FEEDER_OT with the row wrapped in a table parameter.

    Flat RFC params are invalid (EMPNO/INPUT not found). Same pattern as PRODENT INPUT2.
    """
    global _QUALITY_FEEDER_TABLE_PARAM  # pylint: disable=global-statement

    row = _quality_feeder_row(sap_row)
    candidates = []
    if _QUALITY_FEEDER_TABLE_PARAM:
        candidates.append(_QUALITY_FEEDER_TABLE_PARAM)
    for name in _QUALITY_FEEDER_TABLE_CANDIDATES:
        if name not in candidates:
            candidates.append(name)

    last_response = None
    last_error = "SAP call failed"
    for table_name in candidates:
        payload = {table_name: [row]}
        logger.debug(
            "SAP payload for ZBAPI_QUALITY_FEEDER_OT (%s): %s", table_name, payload
        )
        response = call_bapi("ZBAPI_QUALITY_FEEDER_OT", payload)
        last_response = response
        if response and response.get("status"):
            _QUALITY_FEEDER_TABLE_PARAM = table_name
            return response

        last_error = _sap_call_error(response, "SAP call failed")
        if "not found" not in last_error.lower():
            break

    return last_response


def _sap_call_error(response, default="SAP call failed"):
    """Short user-facing message from call_bapi failure payload."""
    data = response.get("data") if isinstance(response, dict) else None
    if not isinstance(data, str):
        return default
    match = re.search(r"message=([^,\[]+)", data)
    if match:
        return match.group(1).strip()
    if "RFC_INVALID_PARAMETER" in data:
        return "SAP parameter mismatch — contact support with BAPI field list."
    return data[:300] if len(data) > 300 else data


def _table_codes(table_rows, code_keys):
    """Normalize SAP table rows to {value, label} dropdown entries."""
    items = []
    for row in table_rows or []:
        if not isinstance(row, dict):
            continue
        code = ""
        for key in code_keys:
            val = row.get(key)
            if val not in (None, ""):
                code = str(val).strip()
                break
        if not code:
            continue
        text = ""
        for key in (
            "TEXT",
            "DESCRIPTION",
            "DESC",
            "DEF_TEXT",
            "CAUSE_TEXT",
            "REASON_TEXT",
            "REASON_DESC",
        ):
            val = row.get(key)
            if val not in (None, ""):
                text = str(val).strip()
                break
        label = f"{code} - {text}" if text else code
        items.append({"value": code, "label": label})

    seen = set()
    deduped = []
    for item in items:
        if item["value"] in seen:
            continue
        seen.add(item["value"])
        deduped.append(item)
    return deduped


def _pick_sap_table(sap_data, *names):
    """Return first non-empty list table from a SAP BAPI response."""
    if not isinstance(sap_data, dict):
        return []
    for name in names:
        val = sap_data.get(name)
        if isinstance(val, list) and val:
            return val
    return []


def _scan_response_lists(sap_data, code_field_names):
    """Scan every list in the BAPI response for rows that look like code tables."""
    if not isinstance(sap_data, dict):
        return []
    code_names_upper = {n.upper() for n in code_field_names}
    merged = []
    for val in sap_data.values():
        if not isinstance(val, list) or not val:
            continue
        first = val[0]
        if not isinstance(first, dict):
            continue
        row_keys = {str(k).upper() for k in first.keys()}
        if row_keys & code_names_upper:
            merged.extend(_table_codes(val, code_field_names))
    return merged


def _parse_sap_quality_lookups(sap_data):
    """Extract DEF / CAUSE / REASON lists from ZBAPI_QUALITY_FEEDER_OT fetch mode."""
    lookups = {
        "DEF": _table_codes(
            _pick_sap_table(
                sap_data,
                "IT_DEF",
                "ET_DEF",
                "DEF",
                "IT_DEFECT",
                "T_DEF",
                "OT_DEF",
                "DEF_LIST",
            ),
            ("DEF", "CODE", "DEFECT", "DEFECT_CODE", "FEGRP", "FCODE"),
        ),
        "CAUSE": _table_codes(
            _pick_sap_table(
                sap_data,
                "IT_CAUSE",
                "ET_CAUSE",
                "CAUSE",
                "IT_CAUS",
                "T_CAUSE",
                "OT_CAUSE",
                "CAUSE_LIST",
            ),
            ("CAUSE", "CAUS", "CODE", "CAUSE_CODE", "FENUM"),
        ),
        "REASON": _table_codes(
            _pick_sap_table(
                sap_data,
                "IT_REASON",
                "ET_REASON",
                "REASON",
                "T_REASON",
                "OT_REASON",
                "REASON_LIST",
            ),
            ("REASON", "CODE", "REASON_CODE", "GRUND"),
        ),
    }
    for field, code_keys in (
        ("DEF", ("DEF", "CODE", "DEFECT", "DEFECT_CODE", "FEGRP", "FCODE")),
        ("CAUSE", ("CAUSE", "CAUS", "CODE", "CAUSE_CODE", "FENUM")),
        ("REASON", ("REASON", "CODE", "REASON_CODE", "GRUND")),
    ):
        if lookups[field]:
            continue
        val = sap_data.get(field)
        if isinstance(val, list) and val:
            lookups[field] = _table_codes(val, code_keys)
        if not lookups[field]:
            lookups[field] = _scan_response_lists(sap_data, code_keys)
    return lookups


def fetch_sap_quality_lookups(sap_context):
    """
    Fetch DEF/CAUSE/REASON from SAP (CFLAG blank per SAP entry sheet).
    """
    try:
        row = {name: (sap_context.get(name) or "") for name in SAP_QUALITY_ALL_FIELDS}
        row["CFLAG"] = ""
        row["DEF"] = ""
        row["CAUSE"] = ""
        row["REASON"] = ""

        response = _call_quality_feeder_bapi(row)

        if not response or not response.get("status"):
            return None, _sap_call_error(response, "SAP lookup call failed")

        sap_data = response.get("data", {})
        if not isinstance(sap_data, dict):
            return None, "Invalid SAP lookup response"

        sap_return = sap_data.get("RETURN", {})
        if isinstance(sap_return, dict) and sap_return.get("TYPE") == "E":
            return None, sap_return.get("MESSAGE") or "SAP lookup error"

        lookups = _parse_sap_quality_lookups(sap_data)
        if not any(lookups.values()):
            keys = list(sap_data.keys()) if isinstance(sap_data, dict) else []
            logger.warning(
                "SAP quality lookup returned no codes; response keys: %s", keys
            )
            hint = ", ".join(keys[:15]) if keys else "none"
            return None, (
                "SAP returned no DEF/CAUSE/REASON codes "
                f"(response keys: {hint}). Type codes manually."
            )

        return lookups, None

    except Exception as exc:
        logging.exception("SAP quality feeder lookup failed")
        return None, str(exc)


def post_to_sap_quality_feeder_ot(sap_input):
    """Post QA disposition to SAP using ZBAPI_QUALITY_FEEDER_OT."""
    try:
        row = {name: (sap_input.get(name) or "") for name in SAP_QUALITY_ALL_FIELDS}
        if not row.get("CFLAG"):
            row["CFLAG"] = "S"
        response = _call_quality_feeder_bapi(row)

        if not response or "data" not in response:
            return {
                "status": False,
                "message": _sap_call_error(response, "No response from SAP"),
            }

        sap_data = response.get("data", {})
        sap_return = sap_data.get("RETURN", {})
        sap_type = sap_return.get("TYPE")
        sap_message = sap_return.get("MESSAGE")

        if not sap_message:
            errors = sap_data.get("IT_ERROR1", []) or sap_data.get("IT_ERROR", [])
            if errors:
                sap_type = errors[0].get("TYPE")
                sap_message = errors[0].get("MESSAGE")

        if not sap_message:
            sap_message = "Unknown SAP response"

        return {"status": sap_type == "S", "message": sap_message}

    except Exception as exc:
        logging.exception("SAP quality feeder posting crashed")
        return {"status": False, "message": str(exc)}


def _resolve_material_record(material_list, machine_description):
    """Pick SAP material row matching machine description (with fallbacks)."""
    resolved = (machine_description or "").strip()
    material_record = next(
        (
            m
            for m in (material_list or [])
            if (m.get("OP_DESCRIPTION") or "").strip() == resolved
        ),
        None,
    )
    if not material_record and material_list:
        material_record = material_list[0]
    return material_record


def quality_feeder(request):
    """Quality Feeder."""
    plant_code = request.session.get("plant_code") or ""

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)

    today = date.today()
    start_date = datetime(today.year, today.month, 1)
    last_day = calendar.monthrange(today.year, today.month)[1]
    end_date = datetime(today.year, today.month, last_day, 23, 59, 59)

    filters = {"timestamp": {"$gte": start_date, "$lte": end_date}}
    data = list(db["Quality_Feeder"].find(filters, {"_id": 0}).sort("timestamp", -1))
    session_empno = _session_login_empno(request)
    _enrich_feeder_rows(data, session_empno=session_empno)

    return render(
        request,
        "Quality/qualityfeeder.html",
        {
            "wipreport": data,
            "start_date": start_date.strftime("%Y-%m-%d"),
            "end_date": end_date.strftime("%Y-%m-%d"),
            "login_empno": _format_operator_no(session_empno),
        },
    )


def qualityfeeder_lookups(request):
    """Fetch DEF/CAUSE/REASON from SAP (CFLAG blank)."""
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request"}, status=400)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse(
            {"error": "Your session has expired. Please log in again."},
            status=400,
        )

    sap_context = {}
    for field_name in SAP_QUALITY_FIELD_SPECS:
        name = field_name[0]
        sap_context[name] = (request.POST.get(name) or "").strip()
    sap_context["EMPNO"] = _format_operator_no(_session_login_empno(request))
    sap_context["REJREW"] = (request.POST.get("REJREW") or "").strip()
    # Blank CFLAG triggers SAP fetch mode for DEF/CAUSE/REASON lists.
    sap_context["CFLAG"] = ""
    sap_context["DEF"] = ""
    sap_context["CAUSE"] = ""
    sap_context["REASON"] = ""

    qtu = (sap_context.get("QTU") or "").strip().upper()
    if qtu not in ("REJECTION", "REWORK"):
        return JsonResponse(
            {"error": "DEF/CAUSE/REASON are only required for REJECTION or REWORK"},
            status=400,
        )

    lookups, error = fetch_sap_quality_lookups(sap_context)
    if error:
        return JsonResponse({"error": error}, status=400)

    return JsonResponse({"lookups": lookups})


def qualityfeeder_filter(request):
    """Qualityfeeder Filter."""
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request"}, status=400)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    collection = db["Quality_Feeder"]

    filters = {}
    start_date = request.POST.get("start_date")
    end_date = request.POST.get("end_date")
    work_order = request.POST.get("work_order")

    if start_date or end_date:
        date_filter = {}
        if start_date:
            start_dt = datetime.strptime(start_date, "%Y-%m-%d")
            start_dt = start_dt.replace(hour=0, minute=0, second=0, microsecond=0)
            date_filter["$gte"] = start_dt
        if end_date:
            end_dt = datetime.strptime(end_date, "%Y-%m-%d")
            end_dt = end_dt.replace(hour=23, minute=59, second=59, microsecond=999999)
            date_filter["$lte"] = end_dt
        filters["timestamp"] = date_filter

    if work_order:
        filters["work_order"] = work_order

    data = list(collection.find(filters, {"_id": 0}))
    session_empno = _session_login_empno(request)
    _enrich_feeder_rows(data, session_empno=session_empno)
    return JsonResponse(
        {
            "wipreport": data,
            "login_empno": _format_operator_no(session_empno),
        }
    )


def approve_workorder(request):
    """Approve work order: post quality + production BAPIs, then update Mongo."""
    try:
        if request.method != "POST":
            return JsonResponse({"error": "Invalid request method"}, status=400)

        plant_code = request.session.get("plant_code")
        if not plant_code:
            return JsonResponse(
                {"error": "Your session has expired. Please log in again."},
                status=400,
            )

        work_order = request.POST.get("work_order") or request.POST.get("WONO")
        wo_qty = request.POST.get("wo_qty")
        machine_id = request.POST.get("machine_id")
        plant = request.POST.get("plant") or request.POST.get("PLANT")
        material = request.POST.get("material") or request.POST.get("MATERIAL")
        order_date = request.POST.get("date") or request.POST.get("DATE")
        rejected_count = int(request.POST.get("rejected_count", 0) or 0)
        partial_qty = request.POST.get("partial_qty", 0)

        sap_input, sap_field_error = _collect_sap_input_from_request(request)
        if sap_field_error:
            return JsonResponse({"error": sap_field_error}, status=400)

        work_order = work_order or sap_input.get("WONO")
        plant = plant or sap_input.get("PLANT")
        material = material or sap_input.get("MATERIAL")
        order_date = order_date or sap_input.get("DATE")

        qtu = sap_input.get("QTU") or "OK"
        rework_count = _safe_int(sap_input.get("_rework_count"))
        rejection_qty = _safe_int(sap_input.get("_rejection_qty"))
        rejrew = _safe_int(sap_input.get("REJREW"))

        if not all([work_order, plant, material, order_date, machine_id]):
            return JsonResponse({"error": "Missing required fields"}, status=400)

        employee_code = request.session.get("employee_name", "Unknown")
        db = get_db_connection_machine(plant_code)
        quality_collection = db["Quality_Feeder"]
        pcb_collection = db["PCB_Trace"]

        feeder_doc = quality_collection.find_one(
            {
                "work_order": work_order,
                "machine_id": machine_id,
                "status": {"$ne": "Approved"},
            }
        )
        if not feeder_doc:
            feeder_doc = quality_collection.find_one(
                {"work_order": work_order, "machine_id": machine_id}
            )
        if not feeder_doc:
            return JsonResponse(
                {"error": "Quality Feeder record not found for this work order."},
                status=400,
            )
        if (feeder_doc.get("status") or "").strip() == "Approved":
            return JsonResponse(
                {"error": "This work order is already approved."},
                status=400,
            )

        sap_code = sap_input.get("PLANT") or feeder_doc.get("sap_plant_code") or plant
        operator_id = sap_input.get("EMPNO") or ""
        machine_description = (
            sap_input.get("MATERIAL_DESCRIPTION")
            or feeder_doc.get("machine_description")
            or ""
        ).strip()
        ok_qty = _safe_int(sap_input.get("OKQTY"))
        if ok_qty <= 0 and qtu == "OK":
            ok_qty = _safe_int(
                feeder_doc.get("ok_qty") or feeder_doc.get("production_count")
            )

        # Strip internal helpers before SAP post
        sap_payload = {k: v for k, v in sap_input.items() if not str(k).startswith("_")}

        # 1) Quality feeder BAPI — SAP sheet fields
        quality_result = post_to_sap_quality_feeder_ot(sap_payload)
        if not quality_result.get("status"):
            return JsonResponse(
                {
                    "error": quality_result.get("message")
                    or "Quality feeder SAP post failed."
                },
                status=400,
            )

        # 2) Production entry BAPI
        result, status, error_msg, _woqty, material_list = fetch_process_details(
            work_order, sap_code
        )
        if not status or result is None:
            log_traceability(
                request=request,
                level=0,
                message=(
                    f"Quality feeder SAP OK but process fetch failed for WO "
                    f"{work_order}: {error_msg or 'unknown'}\n{traceback.format_exc()}"
                ),
                plant_code=plant_code,
            )
            return JsonResponse(
                {
                    "error": (
                        error_msg
                        or "SAP process fetch failed after quality post. "
                        "Contact support before retrying."
                    )
                },
                status=400,
            )

        material_record = _resolve_material_record(material_list, machine_description)
        if not material_record:
            log_traceability(
                request=request,
                level=0,
                message=(
                    f"Quality feeder SAP OK but no material record for WO "
                    f"{work_order} / {machine_description}"
                ),
                plant_code=plant_code,
            )
            return JsonResponse(
                {
                    "error": (
                        "Unable to retrieve matching SAP material details after "
                        "quality post. Contact support before retrying."
                    )
                },
                status=400,
            )

        prodent_result = post_to_sap_prodent_ot(
            sap_code=sap_code,
            work_order=work_order,
            machine_id=machine_id,
            operator_id=operator_id,
            rejected_count=rejection_qty if qtu != "OK" else 0,
            ok_qty=ok_qty,
            material_record=material_record,
        )
        if not prodent_result.get("status"):
            log_traceability(
                request=request,
                level=0,
                message=(
                    f"Quality feeder SAP OK but PRODENT failed for WO {work_order}: "
                    f"{prodent_result.get('message')}"
                ),
                plant_code=plant_code,
            )
            return JsonResponse(
                {
                    "error": (
                        prodent_result.get("message")
                        or "Production entry SAP post failed after quality post. "
                        "Contact support before retrying."
                    )
                },
                status=400,
            )

        # 3) DB updates only after both SAP posts succeed
        pcb_trace_filter = {
            "work_order": work_order,
            "machine_id": machine_id,
        }
        pcb_trace_update = {
            "$set": {
                "wo_qty": int(float(wo_qty or 0)),
                "partial_qty": int(float(partial_qty or 0)),
                "rework_count": rework_count,
                "rejected_count": rejection_qty if qtu == "REJECTION" else rejrew,
                "approval_timestamp": datetime.now(),
                "approved_by": employee_code,
                "sap_plant_code": sap_code,
                "rejection_count": rejected_count,
            }
        }
        pcb_result = pcb_collection.update_one(pcb_trace_filter, pcb_trace_update)

        quality_collection.update_one(
            {"_id": feeder_doc["_id"]},
            {
                "$set": {
                    "status": "Approved",
                    "approved_at": datetime.now(),
                    "approved_by": employee_code,
                    "rework_count": rework_count,
                    "rejected_count": int(float(feeder_doc.get("rejected_count") or 0)),
                    "rejection_by_qa": rejection_qty,
                    "QTU": sap_input.get("QTU"),
                    "DEF": sap_input.get("DEF"),
                    "CAUSE": sap_input.get("CAUSE"),
                    "REASON": sap_input.get("REASON"),
                    "REJREW": sap_payload.get("REJREW"),
                    "OKQTY": sap_payload.get("OKQTY"),
                    "CFLAG": sap_payload.get("CFLAG"),
                    "TYPE": sap_payload.get("TYPE"),
                    "LOCATION": sap_payload.get("LOCATION"),
                    "QUALITY": sap_payload.get("QUALITY"),
                    "PARTNO": sap_payload.get("PARTNO"),
                    "sap_quality_input": sap_payload,
                }
            },
        )

        sap_message = (
            prodent_result.get("message")
            or quality_result.get("message")
            or "Work order approved and posted to SAP."
        )
        return JsonResponse(
            {
                "message": sap_message,
                "sap_message": sap_message,
                "quality_message": quality_result.get("message"),
                "prodent_message": prodent_result.get("message"),
                "modified_count": pcb_result.modified_count,
            }
        )
    except Exception as exc:
        logging.exception("Quality feeder approval failed")
        return JsonResponse({"error": f"Server error: {str(exc)}"}, status=500)
