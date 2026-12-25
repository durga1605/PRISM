"""Scheduled SAP work-order reconciliation for first-stage entries."""

import logging
from datetime import datetime, timezone

from core.Callbapi import call_bapi
from core.mongo_connection import get_db_connection_machine
from core.utility.shift_utils import (
    get_business_day,
    get_shift_windows_for_business_day,
)

logger = logging.getLogger(__name__)

SAP_WORKCENTER_LOOKUP_FM = "ZPP_FM_MATWORKCENTER_DET"
SAP_RECONCILIATION_FLAG = "W"
SAP_FIRST_STAGE_WORK_ORDER = "O"
RECONCILIATION_COLLECTION = "first_stage_sap_reconciliation"

WORK_ORDER_KEYS = (
    "WONUM",
    "WO_ORDER",
    "WORK_ORDER",
    "WO",
    "WO_NUM",
    "AUFNR",
)
OLD_MATERIAL_KEYS = ("OLD_MATERIAL", "OLDMATERIAL", "BISMT", "OLD_MAT")


def _text(value):
    return "" if value is None else str(value).strip()


def _sap_plant_code(db, plant_code):
    plant_data = db["sapplant"].find_one({}, {"sap_plant_code": 1}) or {}
    return _text(plant_data.get("sap_plant_code") or plant_code)


def _canonical_work_order(value):
    text = _text(value)
    return text.lstrip("0") or "0"


def _canonical_old_material(value):
    return _text(value).casefold()


def _canonical_material_work_order(old_material, work_order):
    return (
        _canonical_old_material(old_material),
        _canonical_work_order(work_order),
    )


def _value_for_keys(row, keys):
    if not isinstance(row, dict):
        return ""
    for key in keys:
        value = _text(row.get(key))
        if value:
            return value
    return ""


def _walk_sap_rows(value):
    if isinstance(value, dict):
        if _value_for_keys(value, WORK_ORDER_KEYS):
            yield value
        for nested in value.values():
            yield from _walk_sap_rows(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from _walk_sap_rows(nested)


def _sap_work_order_rows(response):
    if not isinstance(response, dict) or not response.get("status"):
        return []
    return list(_walk_sap_rows(response.get("data") or {}))


def _sap_error_message(response):
    data = response.get("data") if isinstance(response, dict) else {}
    if not isinstance(data, dict):
        return _text(data)
    sap_return = data.get("RETURN")
    if isinstance(sap_return, dict):
        sap_type = _text(sap_return.get("TYPE")).upper()
        if sap_type and sap_type != "S":
            return _text(sap_return.get("MESSAGE")) or "SAP returned an error."
    return ""


def _current_shift_window(plant_code, db, now):
    business_day = get_business_day(now, plant_code)
    windows = get_shift_windows_for_business_day(business_day, plant_code, db=db)
    shift_1_start = next(
        (start for name, start, _ in windows if name.strip().casefold() == "shift 1"),
        None,
    )
    shift_3_end = next(
        (end for name, _, end in windows if name.strip().casefold() == "shift 3"),
        None,
    )
    if shift_1_start is None or shift_3_end is None or shift_3_end <= shift_1_start:
        raise ValueError(
            "PMS_shift_config must define valid Shift 1 and Shift 3 windows."
        )
    return shift_1_start, shift_3_end


def reconcile_first_stage_sap_work_orders(plant_code, now=None, db=None):
    """Call SAP for each distinct old material in the current production window."""
    db = db or get_db_connection_machine(plant_code)
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    start, end = _current_shift_window(plant_code, db, now)
    documents = list(
        db["work_order_entry"].find(
            {"timestamp": {"$gte": start, "$lt": end}},
            {"old_material": 1, "work_order": 1},
        )
    )
    old_materials = sorted(
        {
            _text(document.get("old_material"))
            for document in documents
            if _text(document.get("old_material"))
        }
    )
    sap_plant = _sap_plant_code(db, plant_code)
    sap_rows = []
    errors = []

    for old_material in old_materials:
        try:
            response = call_bapi(
                SAP_WORKCENTER_LOOKUP_FM,
                {
                    "PLANT": sap_plant,
                    "OLD_MATERIAL": old_material,
                    "LV_FLAG": SAP_RECONCILIATION_FLAG,
                    "FIRST_STAGE_WO": SAP_FIRST_STAGE_WORK_ORDER,
                },
            )
            print(f"SAP response for old_material={old_material}: {response}")
        except Exception as exc:
            logger.exception(
                "First-stage SAP reconciliation call failed: plant=%s old_material=%s",
                plant_code,
                old_material,
            )
            errors.append({"old_material": old_material, "message": str(exc)})
            continue

        sap_error = _sap_error_message(response)
        if sap_error:
            errors.append({"old_material": old_material, "message": sap_error})
            continue

        if not isinstance(response, dict) or not response.get("status"):
            errors.append(
                {
                    "old_material": old_material,
                    "message": _text(
                        response.get("data") if isinstance(response, dict) else response
                    )
                    or "SAP call failed.",
                }
            )
            continue

        for row in _sap_work_order_rows(response):
            work_order = _value_for_keys(row, WORK_ORDER_KEYS)
            sap_rows.append(
                {
                    "work_order": work_order,
                    "old_material": _value_for_keys(row, OLD_MATERIAL_KEYS)
                    or old_material,
                    "raw": row,
                }
            )

    unique_rows = {}
    for row in sap_rows:
        key = _canonical_material_work_order(row["old_material"], row["work_order"])
        if key and key not in unique_rows:
            unique_rows[key] = row

    result = {
        "plant_code": _text(plant_code),
        "sap_plant": sap_plant,
        "run_at": now,
        "window_start": start,
        "window_end": end,
        "old_materials": old_materials,
        "sap_rows": list(unique_rows.values()),
        "sap_material_work_orders": [
            {
                "old_material": row["old_material"],
                "work_order": row["work_order"],
            }
            for row in unique_rows.values()
        ],
        "sap_work_orders": [row["work_order"] for row in unique_rows.values()],
        "errors": errors,
        "status": "completed" if not errors else "completed_with_errors",
    }
    db[RECONCILIATION_COLLECTION].update_one(
        {"plant_code": _text(plant_code)},
        {"$set": result},
        upsert=True,
    )
    return result


def get_latest_first_stage_reconciliation(db, plant_code):
    """Return the latest reconciliation snapshot for a plant."""
    return db[RECONCILIATION_COLLECTION].find_one(
        {"plant_code": _text(plant_code)},
        {"_id": 0},
    )
