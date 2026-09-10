"""
Quality Feeder — list Mongo rows, filter, approve to SAP.

"""

import builtins
import calendar
import json
import logging
import re
import traceback
from datetime import date, datetime
from decimal import Decimal

import requests
from bson import ObjectId
from django.conf import settings
from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from pyrfc import Connection

from core.Callbapi import call_bapi
from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability

# --- SAP field list (name, mongo keys, editable?, required?) ---
SAP_QUALITY_FIELD_SPECS = [
    ("EMPNO", ["EMPNO", "operator_id"], True, True),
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
    ("QUALITY", ["wo_qty", "work_order_count"], False, False),
    ("OKQTY", ["OKQTY", "ok_qty", "production_count"], False, True),
    ("QTU", ["QTU", "qtu"], True, True),
    ("DEF", ["DEF", "def", "defect", "defect_code"], True, False),
    ("CAUSE", ["CAUSE", "cause", "CAUS", "caus", "cause_code"], True, False),
    ("REASON", ["REASON", "reason"], True, False),
    ("CFLAG", ["CFLAG", "cflag"], True, False),
]
SAP_QUALITY_ALL_FIELDS = [name for name, *_ in SAP_QUALITY_FIELD_SPECS] + ["REJREW"]
SAP_REQUIRED = {name for name, _k, _e, req in SAP_QUALITY_FIELD_SPECS if req}
QTU_CHOICES = ("OK", "REJECTION", "REWORK")
NUMERIC_SAP_FIELDS = {"OKQTY", "QUALITY", "REJREW"}

# Cached after first successful SAP call or FM introspection (no Callbapi changes).
_QUALITY_FEEDER_FM = "ZBAPI_QUALITY_FEEDER_OT"
_QUALITY_FEEDER_WRAP = None  # e.g. ("INPUT1", "table")
_DISCOVERED_FM_IMPORTS = None
_FALLBACK_WRAP_NAMES = (
    "INPUT2",  # live FM — exists; needs quality-shaped cols not PRODENT keys
    "INPUT",  # original Prism spec / SAP entry sheet wrapper
    "INPUT1",
    "IT_INPUT",
    "T_INPUT",
    "IT_INPUT1",
    "T_INPUT1",
    "INPUT3",
)
# Map entry-sheet / UI names ↔ SAP INPUT2 structure columns (from FM introspection)
_SAP_FIELD_ALIASES = {
    "MATERIAL_DESCRIPTION": ("MAT_DESC", "MAKTX", "MATERIALDESC"),
    "WONO": ("WO_ORDER", "AUFNR"),
    "PLANT": ("WERKS",),
    "OKQTY": ("OK_QTY",),
    "CAUSE": ("CAUS",),
}
# UI / Mongo field names to try for each SAP INPUT2 column
_INPUT2_FIELD_SOURCES = {
    "EMPNO": ("EMPNO", "login_empno"),
    "PLANT": ("PLANT", "sap_plant_code", "plant"),
    "LOCATION": ("LOCATION", "location"),
    "TYPE": ("TYPE", "type"),
    "PARTNO": ("PARTNO", "partno", "part_name"),
    "MATERIAL": ("MATERIAL", "material_code", "material"),
    "WONO": ("WONO", "work_order", "wono"),
    "DATE": ("DATE", "date"),
    "MATERIAL_DESCRIPTION": (
        "MATERIAL_DESCRIPTION",
        "material_description",
        "machine_description",
    ),
    "QUALITY": ("QUALITY", "wo_qty", "work_order_count"),
    "OK_QTY": ("OKQTY", "ok_qty", "production_count"),
    "REJREW": ("REJREW",),
    "QTU": ("QTU", "qtu"),
    "DEF": ("DEF", "def"),
    "CAUS": ("CAUSE", "CAUS", "cause"),
    "REASON": ("REASON", "reason"),
    "CFLAG": ("CFLAG", "cflag"),
}
_QUALITY_FEEDER_INPUT_TABLE = "INPUT2"
BOSCH_INTERNAL_PLANTS = {"041"}
BOSCH_SAP_PLANTS = {"2400"}


def is_bosch_quality_plant(internal_plant, sap_plant):
    """Bosch may use internal plant 041 and SAP plant 2400."""
    return (
        str(internal_plant or "").strip() in BOSCH_INTERNAL_PLANTS
        or str(sap_plant or "").strip() in BOSCH_SAP_PLANTS
    )


def safe_int(value, default=0):
    """Convert value to int, return default if conversion fails."""
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return default


def login_empno(request):
    """Logged-in user employee code from session (full number, not operator_id from DB)."""
    emp = str(request.session.get("employee_code") or "").strip()
    if emp:
        return emp

    user_id = request.session.get("user_id")
    plant_code = request.session.get("plant_code")
    if not user_id or not plant_code:
        return ""

    try:

        db = get_db_connection_machine(plant_code)
        if db is None:
            return ""
        user = db["users"].find_one({"_id": ObjectId(str(user_id))}, {"username": 1})
        emp = str((user or {}).get("username") or "").strip()
        if emp:
            request.session["employee_code"] = emp
        return emp
    except Exception:
        log_traceability("login_empno", "Failed to retrieve employee_code for user_id=%s", user_id)
        return ""


def quality_feeder_plant_codes(request):
    """Return internal plant and SAP plant from the sapplant collection."""
    internal_plant = str(request.session.get("plant_code") or "").strip()
    if not internal_plant:
        return "", ""
    db = get_db_connection_machine(internal_plant)
    plant_doc = db["sapplant"].find_one({}, {"sap_plant_code": 1}) or {}
    sap_plant = str(plant_doc.get("sap_plant_code") or "").strip()
    return internal_plant, sap_plant


def sap_today_date_str():
    """SAP entry DATE as dd.mm.yyyy (always today)."""
    return date.today().strftime("%d.%m.%Y")


def apply_sap_core_defaults(sap, feeder_doc=None):
    """
    Force DATE=today and fill PLANT / LOCATION / MATERIAL for SAP.
    Prefer posted values, then Quality_Feeder Mongo doc.
    """
    feeder_doc = feeder_doc or {}
    sap["DATE"] = sap_today_date_str()

    if not sap.get("PLANT"):
        sap["PLANT"] = str(
            feeder_doc.get("sap_plant_code")
            or feeder_doc.get("PLANT")
            or feeder_doc.get("plant")
            or ""
        ).strip()
    if not str(sap.get("LOCATION") or "").strip():
        sap["LOCATION"] = str(
            feeder_doc.get("LOCATION") or feeder_doc.get("location") or ""
        ).strip()
    if not sap.get("MATERIAL"):
        sap["MATERIAL"] = str(
            feeder_doc.get("MATERIAL")
            or feeder_doc.get("material_code")
            or feeder_doc.get("material")
            or ""
        ).strip()
    return sap


def add_ui_fields_to_rows(rows, session_empno):
    """Add sap_fields[] and display helpers for each Quality_Feeder document."""
    for doc in rows:
        if isinstance(doc.get("timestamp"), datetime):
            doc["timestamp"] = doc["timestamp"].strftime("%Y-%m-%d %H:%M:%S")

        # Rejection reason text from nested array
        reasons = []
        for item in doc.get("rejection_details") or []:
            if isinstance(item, dict) and (item.get("reason") or "").strip():
                reasons.append(item["reason"].strip())
        doc["rejection_reason"] = ", ".join(reasons)

        if doc.get("ok_qty") is None:
            doc["ok_qty"] = doc.get("production_count", 0)

        total_rejected = safe_int(doc.get("rejected_count"))
        # QA REJ/REW is independent of operator rejection
        qa_qty = safe_int(
            doc.get("REJREW")
            if doc.get("REJREW") not in (None, "")
            else (
                doc.get("rejection_by_qa")
                if doc.get("rejection_by_qa") not in (None, "")
                else doc.get("rework_count")
            )
        )

        doc["total_rejected"] = total_rejected
        doc["login_empno"] = session_empno
        doc["EMPNO"] = session_empno

        # SAP date from timestamp
        ts = doc.get("timestamp")
        sap_date = ""
        if isinstance(ts, datetime):
            sap_date = ts.strftime("%d.%m.%Y")
        elif isinstance(ts, str) and ts.strip():
            for fmt in (
                "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%dT%H:%M:%S",
                "%Y-%m-%d",
                "%Y%m%d",
                "%d.%m.%Y",
            ):
                try:
                    sap_date = datetime.strptime(ts.strip()[:19], fmt).strftime(
                        "%d.%m.%Y"
                    )
                    break
                except ValueError:
                    continue
        if not sap_date:
            sap_date = datetime.now().strftime("%d.%m.%Y")

        doc["DATE"] = sap_date
        default_qtu = "OK"
        if safe_int(doc.get("rework_count")) > 0:
            default_qtu = "REWORK"
        elif total_rejected > 0:
            default_qtu = "REJECTION"

        is_approved = (doc.get("status") or "").strip() == "Approved"
        sap_fields = []

        for sap_name, mongo_keys, always_edit, _required in SAP_QUALITY_FIELD_SPECS:
            # First non-empty value from mongo keys
            value = ""
            for key in mongo_keys:
                raw = doc.get(key)
                if raw is not None and str(raw).strip():
                    value = str(raw).strip()
                    break

            if sap_name == "EMPNO":
                value = value or session_empno
                editable = not is_approved
            elif sap_name == "QUALITY":
                value = str(safe_int(doc.get("wo_qty") or doc.get("work_order_count")))
                editable = False
            elif sap_name == "DATE":
                value = doc.get("DATE") or sap_today_date_str()
                editable = False
            elif sap_name == "LOCATION":
                # Default location to 2000 regardless of DB value; still editable when not approved
                value = "2000"
                editable = not is_approved
            elif sap_name == "WONO" and not value:
                value = str(doc.get("work_order") or "")
                editable = not is_approved
            elif sap_name == "REASON" and not value:
                value = doc["rejection_reason"]
                editable = not is_approved
            elif sap_name == "QTU" and not value:
                if doc.get("source") != "SAP":
                    value = default_qtu
                editable = not is_approved
            elif sap_name == "CFLAG":
                value = value or ""
                editable = not is_approved
            else:
                editable = (always_edit or not value) and not is_approved

            sap_fields.append(
                {
                    "name": sap_name,
                    "value": value,
                    "editable": editable,
                    "is_qtu": sap_name == "QTU",
                    "is_rejection": False,
                    "is_rework": False,
                }
            )

            if sap_name == "OKQTY":
                sap_fields.append(
                    {
                        "name": "REJECTION",
                        "value": str(qa_qty),
                        "editable": False,
                        "is_qtu": False,
                        "is_rejection": True,
                        "is_rework": False,
                        "total_rejected": total_rejected,
                    }
                )
                sap_fields.append(
                    {
                        "name": "REWORK",
                        "value": str(qa_qty),
                        "editable": not is_approved,
                        "is_qtu": False,
                        "is_rejection": False,
                        "is_rework": True,
                        "total_rejected": total_rejected,
                    }
                )

        doc["sap_fields"] = sap_fields

    return rows


def read_sap_fields_from_post(request):
    """Read approval POST body, validate, return (sap_dict, error_message)."""
    sap = {}
    for name, *_ in SAP_QUALITY_FIELD_SPECS:
        sap[name] = (request.POST.get(name) or "").strip()

    if not sap.get("EMPNO"):
        sap["EMPNO"] = login_empno(request)
    if not sap.get("CFLAG"):
        sap["CFLAG"] = "S"
    apply_sap_core_defaults(sap)
    sap["DATE"] = sap_today_date_str()

    qtu = (sap.get("QTU") or "").strip().upper()
    sap["QTU"] = qtu

    # Operator rejection is display-only. QA REJ/REW is independent.
    total_rejected = safe_int(
        request.POST.get("total_rejected") or request.POST.get("rejected_count")
    )
    qa_qty = safe_int(request.POST.get("REWORK"))
    quality = safe_int(sap.get("QUALITY") or request.POST.get("QUALITY"))
    if quality > 0 and qa_qty > quality:
        return None, "REJ/REW cannot be greater than quality (WO) qty"

    if qtu == "REWORK":
        sap["REJREW"] = str(qa_qty)
        rework = qa_qty
        rejection_qty = 0
    elif qtu == "REJECTION":
        sap["REJREW"] = str(qa_qty)
        rework = 0
        rejection_qty = qa_qty
    else:
        sap["REJREW"] = "0"
        rework = 0
        rejection_qty = 0

    missing = [n for n in SAP_REQUIRED if not sap.get(n)]
    if qtu not in QTU_CHOICES:
        missing.append("QTU")
    if qtu in ("REJECTION", "REWORK"):
        for n in ("DEF", "CAUSE", "REASON"):
            if not sap.get(n):
                missing.append(n)
        if qa_qty <= 0:
            missing.append("REWORK")
    elif qtu == "OK":
        sap["DEF"] = sap["CAUSE"] = sap["REASON"] = ""

    missing = list(dict.fromkeys(missing))
    if missing:
        return None, f"Required SAP fields missing: {', '.join(missing)}"

    sap["_rework"] = rework
    sap["_rejection_qty"] = rejection_qty
    sap["_total_rejected"] = total_rejected
    return sap, None


def sap_error_message(response, default="SAP call failed"):
    """Turn call_bapi error blob into a short message for the UI."""
    data = response.get("data") if isinstance(response, dict) else None
    if not isinstance(data, str):
        return default

    data_lower = data.lower()
    if "fillvariable" in data_lower or "fillVariable" in data:
        detail = data.strip()
        if len(detail) > 500:
            detail = detail[:500] + "..."
        return (
            "SAP INPUT2 row rejected by RFC layer (field type/length mismatch). "
            f"Detail: {detail}"
        )

    if "RFC_INVALID_PARAMETER" in data:
        field_match = re.search(r"field ['\"]?(\w+)['\"]?", data, re.I)
        field = field_match.group(1) if field_match else "unknown"
        sap_fields = set(SAP_QUALITY_ALL_FIELDS)
        if field in sap_fields:
            return (
                f"SAP rejected flat parameter '{field}'. "
                f"{_QUALITY_FEEDER_FM} expects EMPNO/PLANT/WONO inside an "
                "import table or structure — not as top-level RFC params."
            )
        return (
            f"SAP import parameter '{field}' not found on {_QUALITY_FEEDER_FM}. "
            "Check server logs for discovered FM import names."
        )

    match = re.search(r"message=([^,\[\n]+)", data)
    if match:
        msg = match.group(1).strip().strip("'\"")
        if "fillVariable" in data or "fillvariable" in data.lower():
            return (
                "SAP row columns do not match the FM import table (likely INPUT2). "
                "Fields must match SE37 structure exactly. "
                f"Detail: {msg}"
            )
        return msg

    match = re.search(r"field ['\"]?(\w+)['\"]? not found", data, re.I)
    if match:
        return (
            f"SAP parameter '{match.group(1)}' not found on {_QUALITY_FEEDER_FM}. "
            "Row may need a different import wrapper — see server logs."
        )

    return data[:400] if len(data) > 400 else data


def _sap_return_message(process_data):
    """Extract first error from SAP RETURN table if present."""
    ret = process_data.get("RETURN")
    if isinstance(ret, list):
        for item in ret:
            if isinstance(item, dict) and (item.get("TYPE") or "").upper() in (
                "E",
                "A",
                "X",
            ):
                return item.get("MESSAGE") or item.get("TEXT") or str(item)
    if isinstance(ret, dict) and (ret.get("TYPE") or "").upper() in ("E", "A", "X"):
        return ret.get("MESSAGE") or ret.get("TEXT") or str(ret)
    return None


def tag_sap_message(message, fm=None):
    """Prefix SAP text so UI can tell SAP vs Prism errors."""
    msg = str(message or "").strip() or "Unknown SAP response"
    if msg.upper().startswith("[SAP"):
        return msg
    if fm:
        return f"[SAP · {fm}] {msg}"
    return f"[SAP] {msg}"


def _ensure_pyrfc_py3_compat():
    """pyrfc 2.x Cython still refs long/unicode — patch for Python 3 introspection."""

    if not hasattr(builtins, "long"):
        builtins.long = int  # noqa: A001
    if not hasattr(builtins, "unicode"):
        builtins.unicode = str  # noqa: A001


def _quality_feeder_entry_field_specs():
    """INPUT2 SAP column names when introspection unavailable."""
    return [
        {"name": name, "type": "RFCTYPE_CHAR"} for name in _INPUT2_FIELD_SOURCES.keys()
    ]


_INPUT2_NUMERIC_DEFAULTS = frozenset({"OK_QTY", "REJREW", "QUALITY"})
_INPUT2_CHAR_DEFAULTS = {"TYPE": " ", "LOCATION": " "}


def _sap_connection_params():
    """SAP login params (same flow as Callbapi — kept here for FM introspection)."""
    bapi_api = settings.BAPI_API
    token_response = requests.post(
        bapi_api, json={"apitype": "accesstoken"}, timeout=10
    )
    token_response.raise_for_status()
    token = token_response.json().get("token")
    headers = {"Authorization": f"Bearer {token}"}

    login_response = requests.post(
        bapi_api,
        headers=headers,
        json={"apitype": "login", "client": "RQS"},
        timeout=10,
    )
    login_response.raise_for_status()
    login = login_response.json()
    return {
        "ashost": login["ip"],
        "sysnr": login["sysnr"],
        "client": login["client"],
        "user": login["user_name"],
        "passwd": login["password"],
    }


def _pyrfc_param_attr(param, key, default=None):
    if isinstance(param, dict):
        return param.get(key, default)
    return getattr(param, key, default)


def _pyrfc_param_type(param):
    for key in ("parameter_type", "type", "field_type"):
        val = _pyrfc_param_attr(param, key)
        if val is not None:
            return str(val).upper()
    return ""


def _pyrfc_param_direction(param):
    return str(_pyrfc_param_attr(param, "direction") or "").upper()


def _pyrfc_is_import_direction(param):
    direction = _pyrfc_param_direction(param)
    if (
        "EXPORT" in direction
        and "IMPORT" not in direction
        and "CHANGING" not in direction
    ):
        return False
    return any(token in direction for token in ("IMPORT", "CHANGING", "TABLE"))


def _parse_type_description_fields(type_desc):
    if type_desc is None:
        return []
    fields = _pyrfc_param_attr(type_desc, "fields") or []
    specs = []
    for field in fields:
        name = _pyrfc_param_attr(field, "name")
        if not name:
            continue
        ftype = str(
            _pyrfc_param_attr(field, "field_type")
            or _pyrfc_param_attr(field, "type")
            or ""
        ).upper()
        length = (
            _pyrfc_param_attr(field, "nuc_length")
            or _pyrfc_param_attr(field, "uc_length")
            or 0
        )
        try:
            length = int(length or 0)
        except (TypeError, ValueError):
            length = 0
        decimals = _pyrfc_param_attr(field, "decimals")
        try:
            decimals = int(decimals or 0)
        except (TypeError, ValueError):
            decimals = 0
        specs.append(
            {
                "name": str(name).upper(),
                "type": ftype,
                "length": length,
                "decimals": decimals,
            }
        )
    return specs


def _pyrfc_structure_field_specs(param, conn=None):
    """Field name + RFC type for a table/structure import param."""
    type_desc = _pyrfc_param_attr(param, "type_description")
    specs = _parse_type_description_fields(type_desc)
    if specs or not conn or type_desc is None:
        return specs
    type_name = _pyrfc_param_attr(type_desc, "name")
    if not type_name:
        return []
    try:
        _ensure_pyrfc_py3_compat()
        return _parse_type_description_fields(conn.get_type_description(type_name))
    except Exception:
        log_traceability("get_type_description", "Failed to retrieve type description for %s", type_name)
        return []


def _field_names(field_specs):
    return [s["name"] for s in (field_specs or [])]


def _is_prodent_shaped_fields(field_specs):
    names = set(_field_names(field_specs))
    return "ENT_TYPE" in names or "WO_ORDER" in names


def _is_quality_shaped_fields(field_specs):
    names = set(_field_names(field_specs))
    return "CFLAG" in names or ("EMPNO" in names and "QTU" in names)


def _param_attempt_kind(param_type):
    ptype = (param_type or "").upper()
    if "TABLE" in ptype:
        return "table"
    if "STRUCT" in ptype:
        return "struct"
    return None


def _format_sap_field_value(raw, spec):
    """Format one INPUT2 cell to match SAP RFC type/length (avoids fillVariable)."""
    name = spec["name"]
    ftype = (spec.get("type") or "").upper()
    length = int(spec.get("length") or 0)

    if "DATE" in ftype or name == "DATE":
        return _parse_sap_rfc_date(raw)

    if raw in (None, ""):
        if "BCD" in ftype or "DEC" in ftype:
            return Decimal("0")
        if "FLOAT" in ftype and "STRING" not in ftype:
            return 0.0
        if "INT" in ftype and "NUM" not in ftype and "STRING" not in ftype:
            return 0
        if name in _INPUT2_CHAR_DEFAULTS:
            text = _INPUT2_CHAR_DEFAULTS[name]
        elif name in _INPUT2_NUMERIC_DEFAULTS:
            text = "0"
        else:
            text = ""
        if length and text.isdigit():
            return text.zfill(length)
        return text

    if "BCD" in ftype or "DEC" in ftype:
        try:
            return Decimal(str(raw).strip())
        except Exception:
            return Decimal("0")
    if "FLOAT" in ftype and "STRING" not in ftype:
        try:
            return float(raw)
        except (TypeError, ValueError):
            return 0.0
    if "INT" in ftype and "NUM" not in ftype and "STRING" not in ftype:
        return safe_int(raw)

    text = str(raw).strip()
    if length and ("NUM" in ftype or name in _INPUT2_NUMERIC_DEFAULTS):
        if text.isdigit() or (text.startswith("-") and text[1:].isdigit()):
            text = text.zfill(length)
    if length and len(text) > length:
        text = text[:length]
    return text


def _row_for_input2_table(sap_row, field_specs):
    """Build one INPUT2 table row using introspected SAP field specs."""
    source = build_quality_feeder_row(sap_row)
    if not field_specs:
        return source
    if isinstance(field_specs[0], str):
        field_specs = [
            {"name": n, "type": "RFCTYPE_CHAR", "length": 0} for n in field_specs
        ]
    mapped = {}
    for spec in field_specs:
        key = spec["name"]
        raw = _source_value_for_structure_field(source, key)
        mapped[key] = _format_sap_field_value(raw, spec)
    return mapped


def _quality_feeder_lookup_payload(mapped_row, discovered):
    """INPUT2 row + empty lookup export/changing tables for one RFC call."""
    payload = {_QUALITY_FEEDER_INPUT_TABLE: [mapped_row]}
    for entry in discovered.get("tables", []):
        name = entry.get("name")
        if not name or name == _QUALITY_FEEDER_INPUT_TABLE:
            continue
        if name in {
            "IT_DEFECT",
            "IT_CAUSE",
            "IT_REASON",
            "IT_TYPE",
            "IT_DATA",
            "IT_ERROR1",
        }:
            payload.setdefault(name, [])
    return payload


def _invoke_quality_feeder_rfc(payload):
    """Direct pyrfc call — keeps full traceback for fillVariable diagnosis."""
    try:
        _ensure_pyrfc_py3_compat()

        conn = Connection(**_sap_connection_params())
        result = conn.call(_QUALITY_FEEDER_FM, **payload)

        def decimal_to_str(obj):
            if isinstance(obj, Decimal):
                return str(obj)
            if isinstance(obj, date):
                return obj.isoformat()
            raise TypeError

        return {
            "status": True,
            "data": json.loads(json.dumps(result, default=decimal_to_str)),
        }
    except Exception:
        return {"status": False, "data": traceback.format_exc()}


def _coerce_sap_field_value(value, field_type):
    ftype = (field_type or "").upper()
    if value in (None, ""):
        if "FLOAT" in ftype or "BCD" in ftype:
            return 0.0
        if "INT" in ftype and "NUM" not in ftype and "PRINT" not in ftype:
            return 0
        return ""
    if "FLOAT" in ftype or "BCD" in ftype:
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0
    if "INT" in ftype and "NUM" not in ftype and "STRING" not in ftype:
        return safe_int(value)
    return str(value).strip()


def _source_value_for_structure_field(source, structure_field):
    """Resolve entry-sheet value for an SAP structure column (incl. aliases)."""
    key = structure_field.upper()
    if key in source and source[key] not in (None, ""):
        return source[key]

    for src_key in _INPUT2_FIELD_SOURCES.get(key, ()):
        raw = source.get(src_key)
        if raw not in (None, ""):
            return raw

    for sap_name, aliases in _SAP_FIELD_ALIASES.items():
        if key == sap_name or key in aliases:
            if sap_name in source and source[sap_name] not in (None, ""):
                return source[sap_name]
            for alias in aliases:
                if alias in source and source[alias] not in (None, ""):
                    return source[alias]
    return source.get(key)


def _row_for_sap_structure(sap_row, field_specs):
    """
    Map quality-feeder row onto FM table/structure columns (avoids fillVariable).
    field_specs: list of {name, type} from introspection, or [] for full entry-sheet row.
    """
    source = build_quality_feeder_row(sap_row)
    if not field_specs:
        return source

    if isinstance(field_specs[0], str):
        field_specs = [{"name": n, "type": ""} for n in field_specs]

    mapped = {}
    for spec in field_specs:
        key = spec["name"]
        raw = _source_value_for_structure_field(source, key)
        if key == "DATE":
            mapped[key] = _parse_sap_rfc_date(raw)
        else:
            mapped[key] = _coerce_sap_field_value(raw, spec.get("type"))
    return mapped


def _normalize_sap_date(value):
    """Display / entry-sheet DATE as dd.mm.yyyy."""
    raw = str(value or "").strip()
    if not raw:
        return datetime.now().strftime("%d.%m.%Y")
    if re.match(r"^\d{2}\.\d{2}\.\d{4}$", raw):
        return raw
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw[:19], fmt).strftime("%d.%m.%Y")
        except ValueError:
            continue
    return raw


def _parse_sap_rfc_date(value):
    """Python date for pyrfc RFCTYPE_DATE (INPUT2.DATE)."""
    raw = str(value or "").strip()
    if not raw:
        return date.today()
    if re.match(r"^\d{2}\.\d{2}\.\d{4}$", raw):
        return datetime.strptime(raw, "%d.%m.%Y").date()
    if re.match(r"^\d{2}\.\d{2}\.\d{2}$", raw):
        return datetime.strptime(raw, "%d.%m.%y").date()
    if re.match(r"^\d{8}$", raw):
        return datetime.strptime(raw, "%Y%m%d").date()
    for fmt in ("%Y-%m-%d", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(raw[:19], fmt).date()
        except ValueError:
            continue
    return date.today()


def _row_all_strings(sap_row, field_specs):
    """Map row onto SAP structure columns; keep every value as str."""
    source = build_quality_feeder_row(sap_row)
    if not field_specs:
        return source
    if isinstance(field_specs[0], str):
        field_specs = [{"name": n, "type": "RFCTYPE_CHAR"} for n in field_specs]
    mapped = {}
    for spec in field_specs:
        key = spec["name"]
        raw = _source_value_for_structure_field(source, key)
        if key == "DATE":
            mapped[key] = _parse_sap_rfc_date(raw)
        elif raw in (None, ""):
            if key in _INPUT2_CHAR_DEFAULTS:
                mapped[key] = _INPUT2_CHAR_DEFAULTS[key]
            else:
                mapped[key] = "0" if key in _INPUT2_NUMERIC_DEFAULTS else ""
        else:
            mapped[key] = str(raw).strip()
    return mapped


def discover_quality_feeder_imports():
    """
    Read ZBAPI_QUALITY_FEEDER_OT import table/structure names via pyrfc (SE37 substitute).
    Works with pyrfc 2.x (param.type) and 3.x (param['parameter_type'] strings).
    Result cached for the process lifetime.
    """
    global _DISCOVERED_FM_IMPORTS  # pylint: disable=global-statement

    if _DISCOVERED_FM_IMPORTS is not None:
        return _DISCOVERED_FM_IMPORTS

    tables = []
    structures = []
    scalars = []
    all_imports = []
    try:
        _ensure_pyrfc_py3_compat()

        conn = Connection(**_sap_connection_params())
        desc = conn.get_function_description(_QUALITY_FEEDER_FM)
        for param in desc.parameters:
            if not _pyrfc_is_import_direction(param):
                continue

            name = str(_pyrfc_param_attr(param, "name") or "").upper()
            if not name:
                continue

            ptype = _pyrfc_param_type(param)
            field_specs = _pyrfc_structure_field_specs(param, conn)
            attempt_kind = _param_attempt_kind(ptype)
            entry = {
                "name": name,
                "fields": _field_names(field_specs),
                "field_specs": field_specs,
                "type": ptype,
                "kind": attempt_kind,
            }
            all_imports.append(entry)

            if attempt_kind == "table":
                tables.append(entry)
            elif attempt_kind == "struct":
                structures.append(entry)
            else:
                scalars.append(entry)

        log_traceability(
            "introspect_imports",
            "%s FM imports — tables: %s, structures: %s, scalars: %s",
            _QUALITY_FEEDER_FM,
            [t["name"] for t in tables],
            [s["name"] for s in structures],
            [s["name"] for s in scalars],
        )
        for entry in all_imports:
            log_traceability(
                "introspect_imports",
                "%s import %s (%s) fields: %s",
                _QUALITY_FEEDER_FM,
                entry["name"],
                entry["type"],
                entry["fields"][:25],
            )
            if entry["name"] == _QUALITY_FEEDER_INPUT_TABLE:
                log_traceability(
                    "introspect_imports",
                    "%s INPUT2 field specs: %s",
                    _QUALITY_FEEDER_FM,
                    entry.get("field_specs"),
                )
    except Exception:
        log_traceability(
            "introspect_imports",
            "Could not introspect %s import parameters", _QUALITY_FEEDER_FM
        )

    _DISCOVERED_FM_IMPORTS = {
        "tables": tables,
        "structures": structures,
        "scalars": scalars,
        "all_imports": all_imports,
    }
    return _DISCOVERED_FM_IMPORTS


def build_quality_feeder_row(sap_row):
    """One SAP row: EMPNO, PLANT, CFLAG, DEF, … — DATE always today."""
    row = {}
    for name, *_ in SAP_QUALITY_FIELD_SPECS:
        raw = sap_row.get(name)
        if name in NUMERIC_SAP_FIELDS and raw not in (None, ""):
            row[name] = str(safe_int(raw))
        else:
            row[name] = str(raw or "")
    row["DATE"] = sap_today_date_str()
    if sap_row.get("REJREW") not in (None, ""):
        row["REJREW"] = str(safe_int(sap_row.get("REJREW")))
    return row


def _should_retry_sap_wrap_error(error_text, raw_data=None):
    text = f"{error_text or ''} {raw_data or ''}".lower()
    return any(
        token in text
        for token in (
            "not found",
            "fillvariable",
            "functioncontainerset",
            "rfc_invalid_parameter",
            "does not match",
            "rejected flat",
            "unhandled error",
        )
    )


def _quality_feeder_input2_specs(discovered):
    """INPUT2 import table cols from FM introspection."""
    for entry in discovered.get("tables", []):
        if entry.get(
            "name"
        ) == _QUALITY_FEEDER_INPUT_TABLE and _is_quality_shaped_fields(
            entry.get("field_specs")
        ):
            return entry.get("field_specs") or []
    return []


def _is_lookup_row(row):
    return not str(row.get("CFLAG") or "").strip()


def _sap_response_has_quality_lookups(sap_data):
    if not isinstance(sap_data, dict):
        return False
    for name in (
        "IT_DEFECT",
        "IT_DEF",
        "IT_CAUSE",
        "IT_REASON",
        "ET_DEF",
        "ET_CAUSE",
        "ET_REASON",
    ):
        rows = sap_data.get(name)
        if isinstance(rows, list) and rows:
            return True
    return False


def _quality_feeder_bapi_rows(response):
    """Find row tables in quality-feeder BAPI response."""
    data = response.get("data") if isinstance(response, dict) else None
    if not isinstance(data, dict):
        return []

    preferred = (
        "IT_QUALITY_DET",
        "OUTPUT",
        "ET_OUTPUT",
        "IT_OUTPUT",
        "DATA",
        "ITEMS",
        "RESULT",
    )
    for name in preferred:
        rows = data.get(name)
        if (
            isinstance(rows, list)
            and rows
            and all(isinstance(item, dict) for item in rows)
        ):
            return rows

    for rows in data.values():
        if not isinstance(rows, list) or not rows:
            continue
        if not all(isinstance(item, dict) for item in rows):
            continue
        if any(
            key in rows[0]
            for key in ("MATNR", "WONUM", "WONO", "DATUM", "MAKTX", "REJ_REW")
        ):
            return rows
    return []


def _quality_feeder_bapi_value(item, *names):
    """Get first non-empty BAPI value by field name."""
    for name in names:
        value = item.get(name)
        if value not in (None, ""):
            return value
    return ""


def _map_quality_feeder_bapi_row(
    item, session_empno, plant_code, location, fetched_partno
):
    """Map one ZBAPI_QUALITY_FEEDER_OT F row to current UI row shape."""
    material = _quality_feeder_bapi_value(
        item, "MATERIAL", "MATNR", "MATNR_1", "IP_MATERIAL"
    )
    work_order = _quality_feeder_bapi_value(item, "WONO", "WONUM", "WO_ORDER", "AUFNR")
    raw_date = _quality_feeder_bapi_value(item, "DATE", "DATUM", "BUDAT", "timestamp")
    description = _quality_feeder_bapi_value(
        item, "MATERIAL_DESCRIPTION", "MAKTX", "MAT_DESC", "IP_DESCRIPTION"
    )
    quality = _quality_feeder_bapi_value(item, "QUALITY", "WOQTY", "INSME", "LABST")
    ok_qty = _quality_feeder_bapi_value(item, "OKQTY", "OK_QTY", "INSME")
    rejected = _quality_feeder_bapi_value(item, "REJREW", "REJ_REW")
    qtu = _quality_feeder_bapi_value(item, "QTU")
    defect = _quality_feeder_bapi_value(item, "DEF")
    cause = _quality_feeder_bapi_value(item, "CAUSE", "CAUS")
    reason = _quality_feeder_bapi_value(item, "REASON", "REAS")
    return {
        "machine_id": _quality_feeder_bapi_value(
            item, "MACHINE", "MACHINE_ID", "ARBPL"
        ),
        "work_order": str(work_order or "").strip(),
        "WONO": str(work_order or "").strip(),
        "sap_plant_code": str(
            _quality_feeder_bapi_value(item, "PLANT", "WERKS") or plant_code
        ).strip(),
        "material_code": str(material or "").strip(),
        "MATERIAL": str(material or "").strip(),
        "PARTNO": str(fetched_partno or "").strip(),
        "machine_description": str(description or "").strip(),
        "wo_qty": quality,
        "QUALITY": quality,
        "ok_qty": ok_qty,
        "OKQTY": ok_qty,
        "production_count": ok_qty,
        "rejected_count": _quality_feeder_bapi_value(
            item, "OP_REJECTION", "REJECTED_COUNT", "REJ_QTY"
        ),
        "REJREW": rejected,
        "rework_count": rejected,
        "REJECTION": _quality_feeder_bapi_value(item, "SPEME"),
        "LABST": _quality_feeder_bapi_value(item, "LABST"),
        "INSME": _quality_feeder_bapi_value(item, "INSME"),
        "SPEME": _quality_feeder_bapi_value(item, "SPEME"),
        "LABST_1": _quality_feeder_bapi_value(item, "LABST_1"),
        "INSME_1": _quality_feeder_bapi_value(item, "INSME_1"),
        "SPEME_1": _quality_feeder_bapi_value(item, "SPEME_1"),
        "QTU": str(qtu or "").strip(),
        "DEF": str(defect or "").strip(),
        "CAUSE": str(cause or "").strip(),
        "REASON": str(reason or "").strip(),
        "CFLAG": "",
        "LOCATION": str(
            location or _quality_feeder_bapi_value(item, "LOCATION", "LGORT", "SLOC")
        ).strip(),
        "timestamp": raw_date,
        "DATE": _normalize_sap_date(raw_date),
        "EMPNO": session_empno,
        "login_empno": session_empno,
        "source": "SAP",
        "status": str(_quality_feeder_bapi_value(item, "STATUS") or "").strip(),
        "MATNR": str(item.get("MATNR") or "").strip(),
        "WONUM": str(item.get("WONUM") or "").strip(),
        "DATUM": str(item.get("DATUM") or "").strip(),
        "MAKTX": str(item.get("MAKTX") or "").strip(),
        "REJ_REW": str(item.get("REJ_REW") or "").strip(),
        "CAUS": str(item.get("CAUS") or "").strip(),
        "REAS": str(item.get("REAS") or "").strip(),
    }


def save_quality_feeder_bapi_rows(request, rows):
    """Persist SAP feeder rows for the existing approval flow."""
    internal_plant, _sap_plant = quality_feeder_plant_codes(request)
    if not internal_plant:
        return
    collection = get_db_connection_machine(internal_plant)["Quality_Feeder"]
    for row in rows:
        key = {
            "work_order": row.get("work_order", ""),
            "material_code": row.get("material_code", ""),
            "DATE": row.get("DATE", ""),
        }
        if not key["work_order"]:
            continue
        collection.update_one(
            key,
            {
                "$set": {
                    **row,
                    "timestamp": row.get("DATE", ""),
                    "source": "SAP",
                }
            },
            upsert=True,
        )


def fetch_quality_feeder_bapi(
    request, start_date=None, end_date=None, work_order="", location=""
):
    """Fetch Quality Feeder rows from SAP. Date/WO filters run after BAPI call."""
    internal_plant, sap_plant = quality_feeder_plant_codes(request)
    plant_code = sap_plant
    if not plant_code:
        plant_code = str(request.POST.get("PLANT") or "").strip()
    empno = (request.POST.get("EMPNO") or login_empno(request)).strip()
    plant = plant_code
    partno = (request.POST.get("PARTNO") or "").strip()
    bapi_location = (request.POST.get("LOCATION") or "").strip()
    sap_row = {
        "EMPNO": empno,
        "PLANT": plant,
        "LOCATION": bapi_location,
        "PARTNO": partno,
        "CFLAG": "F",
    }
    if not is_bosch_quality_plant(internal_plant, plant_code):
        sap_row["TYPE"] = (request.POST.get("TYPE") or "").strip()

    response = call_quality_feeder_sap(sap_row)
    print(response)
    if not response or not response.get("status"):
        return [], sap_error_message(response, "Quality Feeder SAP call failed")

    rows = [
        _map_quality_feeder_bapi_row(item, empno, plant, bapi_location, partno)
        for item in _quality_feeder_bapi_rows(response)
    ]
    log_traceability("fetch_quality_feeder_bapi", "Quality Feeder SAP rows received: %s", len(rows))
    save_quality_feeder_bapi_rows(request, rows)
    start = datetime.strptime(start_date, "%Y-%m-%d").date() if start_date else None
    end = datetime.strptime(end_date, "%Y-%m-%d").date() if end_date else None
    filtered = []
    for row in rows:
        if location and location != row.get("LOCATION"):
            continue
        if work_order and work_order not in {row.get("work_order"), row.get("WONO")}:
            continue
        row_date = row.get("timestamp")
        if isinstance(row_date, datetime):
            row_date = row_date.date()
        elif isinstance(row_date, date):
            pass
        else:
            row_date = str(row_date or "").strip()
            try:
                row_date = next(
                    datetime.strptime(row_date[:length], fmt).date()
                    for fmt, length in (
                        ("%Y-%m-%d", 10),
                        ("%d.%m.%Y", 10),
                        ("%Y%m%d", 8),
                    )
                    if len(row_date) >= length
                )
            except (ValueError, StopIteration):
                row_date = None
        if start and (row_date is None or row_date < start):
            continue
        if end and (row_date is None or row_date > end):
            continue
        filtered.append(row)
    return filtered, None


def _build_quality_feeder_attempts(discovered):
    """INPUT2 typed row, then all-string row."""
    input2_specs = _quality_feeder_input2_specs(discovered)
    if input2_specs:
        return [
            (_QUALITY_FEEDER_INPUT_TABLE, "typed", input2_specs),
            (_QUALITY_FEEDER_INPUT_TABLE, "table_str", input2_specs),
        ]
    log_traceability("build_attempts", "INPUT2 quality input table not found via introspection")
    return []


def call_quality_feeder_sap(row):
    """
    Call ZBAPI_QUALITY_FEEDER_OT via INPUT2 import table (from FM introspection).
    """
    global _QUALITY_FEEDER_WRAP  # pylint: disable=global-statement

    discovered = discover_quality_feeder_imports()
    input2_specs = _quality_feeder_input2_specs(discovered)
    if not input2_specs:
        return {
            "status": False,
            "data": (
                f"{_QUALITY_FEEDER_FM} INPUT2 import table could not be resolved. "
                "Restart the app and check SAP FM introspection logs."
            ),
        }

    attempts = []
    if (
        _QUALITY_FEEDER_WRAP
        and _QUALITY_FEEDER_WRAP[0] == _QUALITY_FEEDER_INPUT_TABLE
        and len(_QUALITY_FEEDER_WRAP) > 2
        and _QUALITY_FEEDER_WRAP[2]
    ):
        attempts.append(_QUALITY_FEEDER_WRAP)
    attempts.extend(_build_quality_feeder_attempts(discovered))

    seen = set()
    unique_attempts = []
    for item in attempts:
        param_name, kind = item[0], item[1]
        field_specs = item[2] if len(item) > 2 else input2_specs
        spec_key = tuple(
            (s["name"], s.get("type", "")) if isinstance(s, dict) else (s, "")
            for s in field_specs
        )
        key = (param_name, kind, spec_key)
        if key not in seen:
            seen.add(key)
            unique_attempts.append((param_name, kind, field_specs))

    last_response = None
    last_error = "SAP call failed"
    tried_labels = []

    for param_name, kind, field_specs in unique_attempts:
        if kind == "table_str":
            mapped_row = {}
            for k, v in _row_for_input2_table(row, field_specs).items():
                if isinstance(v, date):
                    mapped_row[k] = v
                elif v in (None, ""):
                    mapped_row[k] = ""
                else:
                    mapped_row[k] = str(v)
            label = f"{param_name}(table,all-str)"
        else:
            mapped_row = _row_for_input2_table(row, field_specs)
            label = f"{param_name}(table,typed)"

        payload = _quality_feeder_lookup_payload(mapped_row, discovered)

        log_traceability(
            "build_attempts",
            "%s attempt: %s values=%s",
            _QUALITY_FEEDER_FM,
            label,
            mapped_row,
        )
        tried_labels.append(label)

        response = _invoke_quality_feeder_rfc(payload)
        last_response = response

        if response and response.get("status"):
            sap_data = response.get("data") if isinstance(response, dict) else None
            if _is_lookup_row(row) and not _sap_response_has_quality_lookups(sap_data):
                last_error = (
                    f"{label} RFC ok but SAP returned no DEF/CAUSE/REASON tables"
                )
                log_traceability("build_attempts", "%s failed (%s)", _QUALITY_FEEDER_FM, last_error)
                continue
            _QUALITY_FEEDER_WRAP = (param_name, kind, field_specs)
            log_traceability("build_attempts", "%s succeeded with %s", _QUALITY_FEEDER_FM, label)
            return response

        raw_data = response.get("data") if isinstance(response, dict) else None
        last_error = sap_error_message(response, "SAP call failed")
        log_traceability("build_attempts", "%s failed (%s): %s", _QUALITY_FEEDER_FM, label, raw_data or last_error)
        if not _should_retry_sap_wrap_error(last_error, raw_data):
            break

    if last_response and not last_response.get("status"):
        hint = ", ".join(tried_labels[:10])
        last_response = {
            **last_response,
            "data": f"{last_error} (tried: {hint})",
        }

    return last_response


def parse_lookup_dropdowns(sap_data):
    """Pull DEF / CAUSE / REASON code lists from SAP BAPI response."""

    def rows_to_options(table_rows, code_keys):
        options = []
        seen = set()
        for row in table_rows or []:
            if not isinstance(row, dict):
                continue
            code = ""
            for key in code_keys:
                if row.get(key) not in (None, ""):
                    code = str(row[key]).strip()
                    break
            if not code or code in seen:
                continue
            seen.add(code)
            text = ""
            for key in (
                "KURZTEXT",
                "LTEXTV",
                "TEXT",
                "DESCRIPTION",
                "DESC",
                "DEF_TEXT",
                "CAUSE_TEXT",
                "REASON_TEXT",
            ):
                if row.get(key) not in (None, ""):
                    text = str(row[key]).strip()
                    break
            options.append(
                {"value": code, "label": f"{code} - {text}" if text else code}
            )
        return options

    def first_table(*names):
        for name in names:
            val = sap_data.get(name) if isinstance(sap_data, dict) else None
            if isinstance(val, list) and val:
                return val
        return []

    if isinstance(sap_data, dict):
        log_traceability("parse_lookup_dropdowns", "QF lookup SAP response keys: %s", list(sap_data.keys()))
        sap_return = sap_data.get("RETURN")
        if sap_return:
            log_traceability("parse_lookup_dropdowns", "QF lookup SAP RETURN: %s", sap_return)

    lookups = {
        "DEF": rows_to_options(
            first_table("IT_DEF", "ET_DEF", "DEF", "IT_DEFECT", "T_DEF"),
            ("DEF", "CODE", "DEFECT", "DEFECT_CODE", "FEGRP", "FCODE"),
        ),
        "CAUSE": rows_to_options(
            first_table("IT_CAUSE", "ET_CAUSE", "CAUSE", "IT_CAUS", "T_CAUSE"),
            ("CAUSE", "CAUS", "CODE", "CAUSE_CODE", "FENUM"),
        ),
        "REASON": rows_to_options(
            first_table("IT_REASON", "ET_REASON", "REASON", "T_REASON"),
            ("REASON", "CODE", "REASON_CODE", "GRUND"),
        ),
    }

    # Fallback: scan any list in response that looks like a code table
    for field, code_keys in (
        ("DEF", ("DEF", "CODE", "DEFECT")),
        ("CAUSE", ("CAUSE", "CAUS", "CODE")),
        ("REASON", ("REASON", "CODE", "GRUND")),
    ):
        if lookups[field]:
            continue
        if isinstance(sap_data.get(field), list):
            lookups[field] = rows_to_options(sap_data[field], code_keys)

    log_traceability("parse_lookup_dropdowns", "QF lookup parsed counts — DEF: %s CAUSE: %s REASON: %s", len(lookups["DEF"]), len(lookups["CAUSE"]), len(lookups["REASON"]))
    if lookups["DEF"]:
        log_traceability("parse_lookup_dropdowns", "QF lookup DEF sample: %s", lookups["DEF"][:3])
    if lookups["CAUSE"]:
        log_traceability("parse_lookup_dropdowns", "QF lookup CAUSE sample: %s", lookups["CAUSE"][:3])
    if lookups["REASON"]:
        log_traceability("parse_lookup_dropdowns", "QF lookup REASON sample: %s", lookups["REASON"][:3])

    return lookups


def fetch_sap_quality_lookups(sap_context):
    """CFLAG blank → SAP returns DEF/CAUSE/REASON dropdown codes."""
    try:
        log_traceability("fetch_sap_quality_lookups", "QF lookup fetch started, context: %s", sap_context)
        row = {name: (sap_context.get(name) or "") for name in SAP_QUALITY_ALL_FIELDS}
        row.update(CFLAG="", DEF="", CAUSE="", REASON="")
        qtu = (row.get("QTU") or "").strip().upper()
        if qtu == "REWORK":
            row["REJREW"] = str(safe_int(sap_context.get("REWORK")))
        elif qtu == "REJECTION":
            row["REJREW"] = str(
                safe_int(sap_context.get("REJECTION") or sap_context.get("REJREW"))
            )
        log_traceability("fetch_sap_quality_lookups", "QF lookup row sent to SAP: %s", row)

        response = call_quality_feeder_sap(row)
        if not response or not response.get("status"):
            err = sap_error_message(response, "SAP lookup call failed")
            log_traceability("fetch_sap_quality_lookups", "QF lookup error: %s", err)
            return None, err

        sap_data = response.get("data", {})
        if not isinstance(sap_data, dict):
            log_traceability("fetch_sap_quality_lookups", "QF lookup invalid response type: %s", type(sap_data))
            return None, "Invalid SAP lookup response"

        sap_return = sap_data.get("RETURN", {})
        if isinstance(sap_return, dict) and sap_return.get("TYPE") == "E":
            msg = sap_return.get("MESSAGE") or "SAP lookup error"
            log_traceability("fetch_sap_quality_lookups", "QF lookup SAP RETURN error: %s", msg)
            return None, msg

        lookups = parse_lookup_dropdowns(sap_data)
        if not any(lookups.values()):
            keys = ", ".join(list(sap_data.keys())[:15]) or "none"
            log_traceability("fetch_sap_quality_lookups", "QF lookup no codes in response, keys: %s", keys)
            return (
                None,
                f"SAP returned no DEF/CAUSE/REASON codes (keys: {keys}). Type manually.",
            )

        log_traceability("fetch_sap_quality_lookups", "QF lookup fetch success")
        return lookups, None
    except Exception as exc:
        log_traceability("fetch_sap_quality_lookups", "QF lookup exception: %s", exc)
        return None, str(exc)


def post_to_sap_quality_feeder_ot(sap_input):
    """Post QA row to ZBAPI_QUALITY_FEEDER_OT (CFLAG S on approval)."""
    fm = _QUALITY_FEEDER_FM
    try:
        row = {name: (sap_input.get(name) or "") for name in SAP_QUALITY_ALL_FIELDS}
        if not row.get("CFLAG"):
            row["CFLAG"] = "S"

        response = call_quality_feeder_sap(row)
        if not response or "data" not in response:
            return {
                "status": False,
                "message": tag_sap_message(
                    sap_error_message(response, "No SAP response"), fm
                ),
                "from_sap": True,
                "sap_bapi": fm,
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

        log_traceability("post_to_sap_quality_feeder_ot", "SAP quality feeder message: %s", sap_message)

        return {
            "status": sap_type == "S",
            "message": tag_sap_message(sap_message, fm),
            "from_sap": True,
            "sap_bapi": fm,
        }
    except Exception as exc:
        log_traceability("post_to_sap_quality_feeder_ot", "SAP quality feeder posting crashed: %s", exc)
        return {
            "status": False,
            "message": tag_sap_message(str(exc), fm),
            "from_sap": True,
            "sap_bapi": fm,
        }


def _sap_sloc_from_item(item):
    """Storage location from MATWORKCENTER / material row (SAP key variants)."""
    if not isinstance(item, dict):
        return ""
    for key in (
        "IP_SLOC",
        "INP_LOC",
        "LGORT",
        "SLOC",
        "STORAGE_LOCATION",
        "LOCATION",
        "OP_SLOC",
    ):
        val = str(item.get(key) or "").strip()
        if val:
            return val
    return ""


def _pick_material_record(material_list, machine_description=None, material_code=None):
    """Pick best MATWORKCENTER row — prefer OP match, then material, then row with SLOC."""
    rows = list(material_list or [])
    if not rows:
        return None

    desc = (machine_description or "").strip()
    if desc:
        for row in rows:
            if (row.get("OP_DESCRIPTION") or "").strip() == desc:
                return row

    mat = (material_code or "").strip()
    if mat:
        for row in rows:
            if mat in {
                str(row.get("MATERIAL") or "").strip(),
                str(row.get("IP_MATERIAL") or "").strip(),
            }:
                return row

    with_sloc = [row for row in rows if _sap_sloc_from_item(row)]
    if with_sloc:
        return with_sloc[0]
    return rows[0]


def _build_fallback_material_record(material, feeder_doc, sap_payload):
    """Build minimal material_record from feeder doc when SAP BAPI returns no rows."""
    if not material:
        return None
    ip_sloc = str(
        (feeder_doc or {}).get("LOCATION")
        or (feeder_doc or {}).get("location")
        or (sap_payload or {}).get("LOCATION")
        or ""
    ).strip()
    if not ip_sloc:
        ip_sloc = "2000"
    return {
        "MATERIAL": material,
        "OP_MATERIAL": material,
        "IP_MATERIAL": material,
        "IP_DESCRIPTION": str(
            (feeder_doc or {}).get("machine_description") or material or ""
        ).strip(),
        "IP_SLOC": ip_sloc,
        "IP_STOCKQTY": 0,
        "LOT_QTY": 0,
        "ALT_BOM": "",
    }


def fetch_process_details(work_order, sap_plant_code):
    """ZPP_FM_MATWORKCENTER_DET — material / routing for PRODENT post."""
    wo_candidates = [work_order]
    padded = work_order.zfill(12)
    if padded != work_order:
        wo_candidates.append(padded)

    last_error = None
    for wo in wo_candidates:
        try:
            bapi_response = call_bapi(
                "ZPP_FM_MATWORKCENTER_DET",
                {"LV_WONO": wo, "PLANT": str(sap_plant_code), "LV_FLAG": "Q"},
            )
            if not isinstance(bapi_response, dict):
                last_error = "Invalid response from BAPI"
                continue

            process_data = bapi_response.get("data", {})
            if not isinstance(process_data, dict):
                last_error = str(process_data)
                continue

            rows = process_data.get("IT_WOSTK_DET", [])
            if not rows:
                sap_msg = _sap_return_message(process_data)
                last_error = (
                    sap_msg or "Work order not found or already completed in SAP."
                )
                continue

            woqty = 0
            try:
                first_qty = next(
                    (
                        item.get("IP_STOCKQTY")
                        for item in rows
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
                    "IP_SLOC": _sap_sloc_from_item(item),
                    "ALT_BOM": item.get("ALT_BOM", ""),
                    "IP_STOCKQTY": item.get("IP_STOCKQTY", 0),
                    "LOT_QTY": item.get("LOT_QTY", 0),
                }
                for item in rows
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
                    "IP_SLOC": _sap_sloc_from_item(item),
                    "ALT_BOM": item.get("ALT_BOM", ""),
                    "IP_STOCKQTY": item.get("IP_STOCKQTY", 0),
                    "LOT_QTY": item.get("LOT_QTY", 0),
                    "OP_OLDMATERIAL": item.get("OP_OLDMATERIAL", ""),
                }
                for item in rows
            ]
            return (
                process_result,
                bapi_response.get("status", "unknown"),
                None,
                woqty,
                material_plant_list,
            )
        except ValueError:
            log_traceability("fetch_sap_process_details", "Value error during BAPI fetch.")
            last_error = "Invalid value encountered."
        except Exception as exc:
            log_traceability("fetch_sap_process_details", "Error fetching process details for WO %s: %s", wo, exc)
            last_error = str(exc)

    return (
        None,
        False,
        last_error or "Work order not found or already completed in SAP.",
        0,
        [],
    )


def post_to_sap_prodent_ot(
    sap_code,
    work_order,
    machine_id,
    operator_id,
    rejected_count,
    ok_qty,
    material_record,
    storage_location=None,
):
    """ZBAPI_PRODENT_OT — production entry (uses INPUT2 table, not flat params)."""
    try:
        material_record = material_record or {}
        inp_loc = (
            _sap_sloc_from_item(material_record) or str(storage_location or "").strip()
        )
        now = datetime.now()
        payload = {
            "INPUT2": [
                {
                    "ENT_TYPE": "NEW DATE",
                    "STAGE": "WIP STAGE",
                    "PLANT": str(sap_code),
                    "DATE": now.strftime("%d.%m.%Y"),
                    "TIME": now.strftime("%H:%M:%S"),
                    "WO_ORDER": work_order,
                    "RM_COIL_BATCH": "",
                    "INP_MAT": material_record.get("IP_MATERIAL") or "",
                    "INP_LOC": inp_loc,
                    "INP_BATCH": "",
                    "INP_STK_QTY": float(material_record.get("IP_STOCKQTY", 0) or 0),
                    "OP_MAT": material_record.get("MATERIAL") or "",
                    "ALT_BOM": material_record.get("ALT_BOM") or "",
                    "TOOL_CODE": "",
                    "WORK_CENTER": (machine_id or "").strip(),
                    "EMPNO": operator_id,
                    "PROD_QTY": str(ok_qty or 0),
                    "LOT_QTY": str(material_record.get("LOT_QTY", 0) or 0),
                    "REJ_QTY": str(rejected_count or 0),
                    "FLAG": "S",
                }
            ]
        }

        log_traceability(
            "post_to_sap_prodent_ot",
            "ZBAPI_PRODENT_OT WO=%s INP_LOC=%r INP_MAT=%r",
            work_order,
            inp_loc,
            material_record.get("IP_MATERIAL"),
        )
        response = call_bapi("ZBAPI_PRODENT_OT", payload)
        fm = "ZBAPI_PRODENT_OT"
        if not response or "data" not in response:
            return {
                "status": False,
                "message": tag_sap_message("No response from SAP", fm),
                "from_sap": True,
                "sap_bapi": fm,
            }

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

        return {
            "status": sap_type == "S",
            "message": tag_sap_message(sap_message, fm),
            "from_sap": True,
            "sap_bapi": fm,
        }
    except Exception as exc:
        log_traceability("post_to_sap_prodent_ot", "SAP production posting crashed: %s", exc)
        return {
            "status": False,
            "message": tag_sap_message(str(exc), "ZBAPI_PRODENT_OT"),
            "from_sap": True,
            "sap_bapi": "ZBAPI_PRODENT_OT",
        }


# --- Views ---


def quality_feeder(request):
    """Main page — current month Quality Feeder rows from SAP."""
    internal_plant, sap_plant = quality_feeder_plant_codes(request)
    if not internal_plant or not sap_plant:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    today = date.today()
    start = datetime(today.year, today.month, 1)
    last_day = calendar.monthrange(today.year, today.month)[1]
    end = datetime(today.year, today.month, last_day, 23, 59, 59)
    emp = login_empno(request)
    rows = []

    return render(
        request,
        "Quality/qualityfeeder.html",
        {
            "wipreport": rows,
            "start_date": start.strftime("%Y-%m-%d"),
            "end_date": end.strftime("%Y-%m-%d"),
            "login_empno": emp,
            "plant_code": sap_plant,
            "is_bosch": is_bosch_quality_plant(internal_plant, sap_plant),
        },
    )


def qualityfeeder_filter(request):
    """AJAX filter by date range / work order using SAP data."""
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request"}, status=400)

    internal_plant, sap_plant = quality_feeder_plant_codes(request)
    if not internal_plant or not sap_plant:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    start_date = request.POST.get("start_date")
    end_date = request.POST.get("end_date")
    work_order = (request.POST.get("work_order") or "").strip()
    empno = (request.POST.get("EMPNO") or login_empno(request)).strip()
    plant = sap_plant
    partno = (request.POST.get("PARTNO") or "").strip()
    location = (
        request.POST.get("LOCATION") or request.POST.get("location") or ""
    ).strip()
    if not empno or not plant or not partno or not location:
        return JsonResponse(
            {"error": "EMPNO, PLANT, LOCATION and PARTNO are required."}, status=400
        )
    if (
        not is_bosch_quality_plant(internal_plant, sap_plant)
        and not (request.POST.get("TYPE") or "").strip()
    ):
        return JsonResponse(
            {"error": "TYPE is required for non-Bosch plants."}, status=400
        )
    rows, error = fetch_quality_feeder_bapi(
        request, start_date, end_date, work_order, location
    )
    if error:
        return JsonResponse({"error": error, "from_sap": True}, status=400)
    emp = login_empno(request)
    add_ui_fields_to_rows(rows, emp)
    return JsonResponse({"wipreport": rows, "login_empno": emp})


def qualityfeeder_lookups(request):
    """AJAX — fetch DEF/CAUSE/REASON from SAP (CFLAG must be blank)."""
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request"}, status=400)

    if not request.session.get("plant_code"):
        return JsonResponse(
            {"error": "Your session has expired. Please log in again."}, status=400
        )

    sap_context = {
        name: (request.POST.get(name) or "").strip()
        for name, *_ in SAP_QUALITY_FIELD_SPECS
    }
    if not sap_context.get("EMPNO"):
        sap_context["EMPNO"] = login_empno(request)
    sap_context["REJREW"] = (request.POST.get("REJREW") or "").strip()
    sap_context.update(CFLAG="", DEF="", CAUSE="", REASON="")
    apply_sap_core_defaults(sap_context)

    qtu = (sap_context.get("QTU") or "").strip().upper()
    log_traceability(
        "fetch_sap_quality_lookups",
        "QF lookup endpoint hit, QTU: %s WONO: %s",
        qtu,
        sap_context.get("WONO"),
    )
    if qtu not in ("REJECTION", "REWORK"):
        return JsonResponse(
            {"error": "DEF/CAUSE/REASON are only required for REJECTION or REWORK"},
            status=400,
        )

    lookups, error = fetch_sap_quality_lookups(sap_context)
    if error:
        log_traceability("fetch_sap_quality_lookups", "QF lookup returning error to UI: %s", error)
        return JsonResponse(
            {
                "error": tag_sap_message(error, _QUALITY_FEEDER_FM),
                "from_sap": True,
                "sap_bapi": _QUALITY_FEEDER_FM,
            },
            status=400,
        )
    log_traceability("fetch_sap_quality_lookups", "QF lookup returning lookups to UI")
    return JsonResponse({"lookups": lookups})


def approve_workorder(request):
    """Approve: SAP quality BAPI → SAP PRODENT → update Mongo."""
    try:
        if request.method != "POST":
            return JsonResponse({"error": "Invalid request method"}, status=400)

        plant_code = request.session.get("plant_code")
        if not plant_code:
            return JsonResponse(
                {"error": "Your session has expired. Please log in again."}, status=400
            )

        sap_input, err = read_sap_fields_from_post(request)
        if err:
            return JsonResponse({"error": err}, status=400)

        work_order = (
            request.POST.get("work_order")
            or request.POST.get("WONO")
            or sap_input.get("WONO")
        )
        machine_id = request.POST.get("machine_id")
        plant = (
            request.POST.get("plant")
            or request.POST.get("PLANT")
            or sap_input.get("PLANT")
        )
        material = (
            request.POST.get("material")
            or request.POST.get("MATERIAL")
            or sap_input.get("MATERIAL")
        )
        order_date = (
            request.POST.get("date")
            or request.POST.get("DATE")
            or sap_input.get("DATE")
        )
        wo_qty = request.POST.get("wo_qty")
        partial_qty = request.POST.get("partial_qty", 0)
        rejected_count = int(request.POST.get("rejected_count", 0) or 0)

        qtu = sap_input.get("QTU") or "OK"
        rework_count = safe_int(sap_input.get("_rework"))
        rejection_qty = safe_int(sap_input.get("_rejection_qty"))
        rejrew = safe_int(sap_input.get("REJREW"))

        if not work_order:
            return JsonResponse(
                {"error": "Missing required field: work_order"},
                status=400,
            )

        db = get_db_connection_machine(plant_code)
        quality_collection = db["Quality_Feeder"]
        pcb_collection = db["PCB_Trace"]
        approved_by = request.session.get("employee_name", "Unknown")

        feeder_query = {"work_order": work_order}
        if machine_id:
            feeder_query["machine_id"] = machine_id
        feeder_doc = quality_collection.find_one(
            {**feeder_query, "status": {"$ne": "Approved"}}
        ) or quality_collection.find_one(feeder_query)

        if not feeder_doc:
            return JsonResponse(
                {"error": "Quality Feeder record not found for this work order."},
                status=400,
            )
        if (feeder_doc.get("status") or "").strip() == "Approved":
            return JsonResponse(
                {"error": "This work order is already approved."}, status=400
            )

        sap_code = sap_input.get("PLANT") or feeder_doc.get("sap_plant_code") or plant
        apply_sap_core_defaults(sap_input, feeder_doc)
        sap_input["PLANT"] = sap_input.get("PLANT") or str(sap_code or "").strip()
        sap_code = sap_input["PLANT"]
        operator_id = sap_input.get("EMPNO") or ""
        machine_description = (
            sap_input.get("MATERIAL_DESCRIPTION")
            or feeder_doc.get("machine_description")
            or ""
        ).strip()
        ok_qty = safe_int(sap_input.get("OKQTY"))
        if ok_qty <= 0 and qtu == "OK":
            ok_qty = safe_int(
                feeder_doc.get("ok_qty") or feeder_doc.get("production_count")
            )

        order_date = sap_input["DATE"]
        plant = sap_input.get("PLANT") or plant
        material = sap_input.get("MATERIAL") or material

        if not all([work_order, plant, material, order_date]):
            return JsonResponse(
                {
                    "error": "Missing required fields: "
                    + ", ".join(
                        n
                        for n, v in (
                            ("work_order", work_order),
                            ("PLANT", plant),
                            ("MATERIAL", material),
                            ("DATE", order_date),
                        )
                        if not v
                    )
                },
                status=400,
            )

        sap_payload = {k: v for k, v in sap_input.items() if not str(k).startswith("_")}
        # Ensure SAP gets today's date and CFLAG='S' for posting
        sap_payload["DATE"] = sap_today_date_str()
        sap_payload["CFLAG"] = (sap_payload.get("CFLAG") or "").strip() or "S"
        log_traceability("approve_quality_feeder", "Quality feeder approve sap_payload: %s", sap_payload)

        # Step 0 — resolve storage location before any SAP write
        _result, status, error_msg, _woqty, material_list = fetch_process_details(
            work_order, sap_code
        )
        if not status or _result is None:
            log_traceability(
                "approve_quality_feeder",
                "ZPP_FM_MATWORKCENTER_DET failed for WO=%s plant=%s: %s",
                work_order,
                sap_code,
                error_msg,
            )
            material_record = _build_fallback_material_record(
                material, feeder_doc, sap_payload
            )
            if not material_record:
                return JsonResponse(
                    {
                        "error": tag_sap_message(
                            error_msg or "SAP process fetch failed.",
                            "ZPP_FM_MATWORKCENTER_DET",
                        ),
                        "from_sap": True,
                        "sap_bapi": "ZPP_FM_MATWORKCENTER_DET",
                    },
                    status=400,
                )
            material_list = [material_record]
            log_traceability(
                request=request,
                level=1,
                message=f"Approving WO {work_order} without SAP material details: {error_msg}",
                plant_code=plant_code,
            )
        else:
            material_record = _pick_material_record(
                material_list,
                machine_description=machine_description,
                material_code=material,
            )
            if not material_record:
                return JsonResponse(
                    {"error": "Unable to retrieve matching SAP material details."},
                    status=400,
                )

        storage_location = (
            str(sap_payload.get("LOCATION") or "").strip()
            or _sap_sloc_from_item(material_record)
            or str(
                feeder_doc.get("LOCATION") or feeder_doc.get("location") or ""
            ).strip()
        )
        if not storage_location:
            log_traceability(
                "approve_quality_feeder",
                "No storage location for WO=%s plant=%s material=%s rows=%s",
                work_order,
                sap_code,
                material,
                [
                    {
                        "OP_DESCRIPTION": m.get("OP_DESCRIPTION"),
                        "IP_MATERIAL": m.get("IP_MATERIAL"),
                        "IP_SLOC": m.get("IP_SLOC"),
                        "MATERIAL": m.get("MATERIAL"),
                    }
                    for m in (material_list or [])
                ],
            )
            return JsonResponse(
                {
                    "error": (
                        "Enter the Storage Location — SAP returned no IP_SLOC "
                        "for this work order. Check stock location in SAP."
                    )
                },
                status=400,
            )

        sap_payload["LOCATION"] = storage_location
        if material_record.get("IP_SLOC") in (None, ""):
            material_record = dict(material_record)
            material_record["IP_SLOC"] = storage_location

        # Step 1 — quality disposition
        quality_result = post_to_sap_quality_feeder_ot(sap_payload)
        log_traceability("approve_quality_feeder", "Quality feeder SAP result: %s", quality_result)
        if not quality_result.get("status"):
            return JsonResponse(
                {
                    "error": quality_result.get("message")
                    or tag_sap_message(
                        "Quality feeder SAP post failed.", _QUALITY_FEEDER_FM
                    ),
                    "from_sap": True,
                    "sap_bapi": quality_result.get("sap_bapi") or _QUALITY_FEEDER_FM,
                },
                status=400,
            )

        # Step 2 — Mongo update after quality approval succeeds
        pcb_collection.update_one(
            {"work_order": work_order, "machine_id": machine_id},
            {
                "$set": {
                    "wo_qty": int(float(wo_qty or 0)),
                    "partial_qty": int(float(partial_qty or 0)),
                    "rework_count": rework_count,
                    "rejected_count": rejection_qty if qtu == "REJECTION" else rejrew,
                    "approval_timestamp": datetime.now(),
                    "approved_by": approved_by,
                    "sap_plant_code": sap_code,
                    "rejection_count": rejected_count,
                }
            },
        )

        quality_collection.update_one(
            {"_id": feeder_doc["_id"]},
            {
                "$set": {
                    "status": "Approved",
                    "approved_at": datetime.now(),
                    "approved_by": approved_by,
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

        sap_message = quality_result.get("message") or tag_sap_message(
            "Work order approved and posted to SAP."
        )
        print(sap_message)
        return JsonResponse(
            {
                "message": sap_message,
                "sap_message": sap_message,
                "quality_message": quality_result.get("message"),
                "from_sap": True,
            }
        )
    except Exception as exc:
        logging.exception("Quality feeder approval failed")
        return JsonResponse({"error": f"Server error: {str(exc)}"}, status=500)
