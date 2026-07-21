"""
Furnace SQF/SCADA Parameter Spec + Alert Rule Master.

Collections (Mongo):
  furnace_scada_param_specs   — parameter master + structured spec/alert rules (per part_no)
  furnace_scada_alert_state   — live out-of-spec timers
  furnace_scada_alert_history — fired alerts

Validation engine: scada_rule_engine.py
"""

import json
from datetime import datetime, timedelta, timezone

from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET, require_POST

from core.mongo_connection import get_db_connection_machine
from core.views.furnace.scada_rule_engine import (
    ALERT_RULE_TYPES,
    SPEC_RULE_TYPES,
    duration_threshold_seconds,
    effective_spec_for_time_relative,
    evaluate_spec,
    now_ist,
    should_evaluate_alert,
    summarize_alert,
    summarize_spec,
)
from core.views.mainviews import mongo_login_required, resolve_plant_code

IST = timezone(timedelta(hours=5, minutes=30))
SPECS_COLLECTION = "furnace_scada_param_specs"
STATE_COLLECTION = "furnace_scada_alert_state"
HISTORY_COLLECTION = "furnace_scada_alert_history"
PARTS_COLLECTION = "furnace_part_details"

# Excel sheet "19.06.26" — 41 parameters (S.No 6 = Dryer temperature fills sheet gap)
SCADA_PARAMETERS = [
    "Endo Gas dew point",
    "Endo Generator Main Temperature °C",
    "Endo Generator Safety Temperature °C",
    "Exhaust Gas / Post cooler temperature",
    "Washing Bath temperature",
    "Dryer temperature",
    "Washing Bath Level",
    "Spray Pressure",
    "Preheating temperature",
    "Preheating Time",
    "Preheating Fan - RPM",
    "Boost temperature",
    "Boost CP%",
    "Boost time",
    "Diffusion temperature",
    "Diffusion CP%",
    "Diffusion time",
    "Hardening temperature",
    "Hardening CP%",
    "Hardening time",
    "Endo Gas flow in entire Process (If digital Flow meter Available)",
    "Methanol flow in entire Process (If digital Flow meter Available) (Alternative for Endo gas)",
    "LPG gas flow in entire Process (If digital Flow meter Available)",
    "NH3 Gas flow in entire Process (If digital Flow meter Available)",
    "N2 Gas flow (If digital Flow meter Available)",
    "Quench Oil Level Right",
    "Quench Oil Level Left",
    "Quench Oil temperature",
    "Quench Oil temperature-Right Side",
    "Quench Oil temperature-Left Side",
    "Quench Oil Agitation RPM",
    "Quench Oil Agitation RPM Right Side",
    "Quench Oil Agitation RPM Left Side",
    "Heating chamber Fan RPM",
    "Quench delay",
    "Washing Bath temperature",
    "Washing Bath Level",
    "Spray Pressure",
    "Tempering temperature",
    "Tempering Time",
    "Tempering furnace Fan - RPM",
]


def _param_key(sno):
    return f"p{int(sno):02d}"


def _plant_code(request, payload=None):
    raw = ""
    if payload and hasattr(payload, "get"):
        raw = (payload.get("plant") or payload.get("plant_code") or "").strip()
    if not raw:
        raw = (
            request.GET.get("plant_code") or request.session.get("plant_code") or ""
        ).strip()
    return resolve_plant_code(raw)


def _request_payload(request):
    if request.content_type and "application/json" in (request.content_type or ""):
        try:
            return json.loads(request.body.decode("utf-8") or "{}")
        except json.JSONDecodeError:
            return {}
    return request.POST


def _db(plant_code):
    return get_db_connection_machine(plant_code)


def _list_parts(plant_code):
    if not plant_code:
        return []
    try:
        cursor = (
            _db(plant_code)[PARTS_COLLECTION]
            .find({}, {"part_no": 1, "part_name": 1})
            .sort("part_no", 1)
            .limit(2000)
            .max_time_ms(8000)
        )
        parts = []
        for doc in cursor:
            part_no = (doc.get("part_no") or "").strip()
            if part_no:
                parts.append(
                    {
                        "part_no": part_no,
                        "part_name": (doc.get("part_name") or "").strip(),
                    }
                )
        return parts
    except Exception:
        return []


def _empty_spec_rule():
    return {
        "rule_type": "none",
        "min_value": None,
        "max_value": None,
        "center_value": None,
        "tolerance": None,
        "expected_value": None,
        "operator": "eq",
        "allowed_values": [],
        "reference_source": "fixed",
        "ht_sheet_key": "",
        "unit": "",
    }


def _empty_alert_rule():
    return {
        "rule_type": "duration_out_of_spec",
        "enabled": True,
        "duration_minutes": None,
        "process_stage": "",
        "dependencies": [],
        "time_relative": {
            "event": "",
            "window_minutes": None,
            "tolerance": None,
            "spec_overrides": [],
        },
    }


def _sanitize_spec_rule(raw):
    base = _empty_spec_rule()
    if not isinstance(raw, dict):
        return base
    base.update({k: raw.get(k, base.get(k)) for k in base})
    rule_type = (base.get("rule_type") or "none").lower()
    if rule_type not in SPEC_RULE_TYPES:
        rule_type = "none"
    base["rule_type"] = rule_type
    for num_key in ("min_value", "max_value", "center_value", "tolerance"):
        val = base.get(num_key)
        if val == "" or val is None:
            base[num_key] = None
        else:
            try:
                base[num_key] = float(val)
            except (TypeError, ValueError):
                base[num_key] = None
    allowed = base.get("allowed_values") or []
    if isinstance(allowed, str):
        allowed = [x.strip() for x in allowed.split(",") if x.strip()]
    base["allowed_values"] = list(allowed)
    base["expected_value"] = (
        None if base.get("expected_value") in ("", None) else base.get("expected_value")
    )
    base["operator"] = (base.get("operator") or "eq").lower()
    base["reference_source"] = (base.get("reference_source") or "fixed").lower()
    base["ht_sheet_key"] = (base.get("ht_sheet_key") or "").strip()
    base["unit"] = (base.get("unit") or "").strip()
    return base


def _sanitize_alert_rule(raw):
    base = _empty_alert_rule()
    if not isinstance(raw, dict):
        return base
    base["rule_type"] = (raw.get("rule_type") or "duration_out_of_spec").lower()
    if base["rule_type"] not in ALERT_RULE_TYPES:
        base["rule_type"] = "duration_out_of_spec"
    base["enabled"] = bool(raw.get("enabled", True))
    dur = raw.get("duration_minutes")
    if dur in ("", None):
        base["duration_minutes"] = None
    else:
        try:
            base["duration_minutes"] = float(dur)
        except (TypeError, ValueError):
            base["duration_minutes"] = None
    base["process_stage"] = (raw.get("process_stage") or "").strip()
    deps = raw.get("dependencies") or []
    clean_deps = []
    if isinstance(deps, list):
        for dep in deps:
            if not isinstance(dep, dict):
                continue
            key = (dep.get("param_key") or "").strip()
            if not key:
                continue
            clean_deps.append(
                {
                    "param_key": key,
                    "operator": (dep.get("operator") or "eq").lower(),
                    "value": dep.get("value"),
                }
            )
    base["dependencies"] = clean_deps
    rel = raw.get("time_relative") or {}
    if not isinstance(rel, dict):
        rel = {}
    window = rel.get("window_minutes")
    tol = rel.get("tolerance")
    try:
        window = float(window) if window not in ("", None) else None
    except (TypeError, ValueError):
        window = None
    try:
        tol = float(tol) if tol not in ("", None) else None
    except (TypeError, ValueError):
        tol = None
    overrides = rel.get("spec_overrides") or []
    clean_overrides = []
    if isinstance(overrides, list):
        for item in overrides:
            if isinstance(item, dict):
                clean_overrides.append(item)
    base["time_relative"] = {
        "event": (rel.get("event") or "").strip(),
        "window_minutes": window,
        "tolerance": tol,
        "spec_overrides": clean_overrides,
    }
    return base


def _blank_rows():
    rows = []
    for idx, parameter in enumerate(SCADA_PARAMETERS, start=1):
        spec_rule = _empty_spec_rule()
        alert_rule = _empty_alert_rule()
        rows.append(
            {
                "sno": idx,
                "param_key": _param_key(idx),
                "parameter": parameter,
                "set_point": "",
                "spec_rule": spec_rule,
                "alert_rule": alert_rule,
                "specification": "",
                "abnormal_condition": "",
            }
        )
    return rows


def _row_from_doc(base_row, doc):
    spec_rule = _sanitize_spec_rule(doc.get("spec_rule"))
    alert_rule = _sanitize_alert_rule(doc.get("alert_rule"))
    set_point = doc.get("set_point")
    if set_point is None:
        set_point = ""
    base_row.update(
        {
            "set_point": set_point,
            "spec_rule": spec_rule,
            "alert_rule": alert_rule,
            "specification": summarize_spec(spec_rule, set_point),
            "abnormal_condition": summarize_alert(alert_rule),
            "unit": (spec_rule.get("unit") or doc.get("unit") or ""),
        }
    )
    return base_row


def _rows_for_part(plant_code, part_no):
    rows = _blank_rows()
    if not plant_code or not part_no:
        return rows
    saved = {}
    try:
        cursor = (
            _db(plant_code)[SPECS_COLLECTION]
            .find({"part_no": part_no})
            .limit(200)
            .max_time_ms(8000)
        )
        for doc in cursor:
            key = doc.get("param_key")
            if key:
                saved[key] = doc
    except Exception:
        return rows

    for row in rows:
        doc = saved.get(row["param_key"])
        if doc:
            _row_from_doc(row, doc)
    return rows


def _catalog_by_key():
    return {_param_key(idx): name for idx, name in enumerate(SCADA_PARAMETERS, start=1)}


# ---------------------------------------------------------------------------
# Pages / CRUD
# ---------------------------------------------------------------------------


@mongo_login_required
@require_GET
def furnace_scada_params_page(request):
    """Render parameter + alert rule master page."""
    plant_code = _plant_code(request)
    return render(
        request,
        "Furnace/furnace_scada_params.html",
        {
            "plant_code": plant_code,
            "parts": _list_parts(plant_code),
            "param_count": len(SCADA_PARAMETERS),
            "spec_rule_types": list(SPEC_RULE_TYPES),
            "alert_rule_types": list(ALERT_RULE_TYPES),
            "param_catalog_json": json.dumps(
                [
                    {"sno": i, "param_key": _param_key(i), "parameter": name}
                    for i, name in enumerate(SCADA_PARAMETERS, start=1)
                ]
            ),
        },
    )


@mongo_login_required
@require_GET
def furnace_scada_params_list(request):
    """JSON rows for selected part_no."""
    plant_code = _plant_code(request)
    if not plant_code:
        return JsonResponse({"error": "Plant is required."}, status=400)
    part_no = (request.GET.get("part_no") or "").strip()
    if not part_no:
        return JsonResponse({"error": "Part No is required."}, status=400)
    rows = _rows_for_part(plant_code, part_no)
    return JsonResponse({"rows": rows, "total": len(rows), "part_no": part_no})


@mongo_login_required
@require_POST
def furnace_scada_params_save(request):
    """Save structured set_point + spec_rule + alert_rule for a part."""
    payload = _request_payload(request)
    plant_code = _plant_code(request, payload)
    if not plant_code:
        return JsonResponse({"error": "Plant is required."}, status=400)
    part_no = (payload.get("part_no") or "").strip()
    if not part_no:
        return JsonResponse({"error": "Part No is required."}, status=400)

    rows = payload.get("rows") or []
    if not isinstance(rows, list) or not rows:
        return JsonResponse({"error": "No rows to save."}, status=400)

    catalog = _catalog_by_key()
    collection = _db(plant_code)[SPECS_COLLECTION]
    now = now_ist()
    username = request.session.get("username") or ""
    saved = 0

    try:
        for row in rows:
            key = (row.get("param_key") or "").strip().lower()
            if not key or key not in catalog:
                continue
            parameter = catalog[key]
            sno = int(row.get("sno") or 0) or int(key.replace("p", "") or 0)
            set_point = row.get("set_point")
            if set_point == "":
                set_point = None
            else:
                try:
                    set_point = float(set_point)
                except (TypeError, ValueError):
                    set_point = (
                        str(set_point).strip() if set_point is not None else None
                    )

            spec_rule = _sanitize_spec_rule(row.get("spec_rule"))
            alert_rule = _sanitize_alert_rule(row.get("alert_rule"))

            collection.update_one(
                {"part_no": part_no, "param_key": key},
                {
                    "$set": {
                        "part_no": part_no,
                        "param_key": key,
                        "parameter": parameter,
                        "sno": sno,
                        "set_point": set_point,
                        "spec_rule": spec_rule,
                        "alert_rule": alert_rule,
                        "specification_label": summarize_spec(spec_rule, set_point),
                        "abnormal_label": summarize_alert(alert_rule),
                        "updated_at": now,
                        "updated_by": username,
                        "plant_code": plant_code,
                    },
                    "$setOnInsert": {"created_at": now, "created_by": username},
                },
                upsert=True,
            )
            saved += 1
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)

    return JsonResponse(
        {
            "success": True,
            "message": f"Saved {saved} rule(s) for Part {part_no}.",
            "saved": saved,
            "part_no": part_no,
        }
    )


# ---------------------------------------------------------------------------
# Live validation + duration tracking
# ---------------------------------------------------------------------------


def _reset_state(state_col, part_no, param_key, plant_code, now):
    state_col.update_one(
        {"part_no": part_no, "param_key": param_key},
        {
            "$set": {
                "part_no": part_no,
                "param_key": param_key,
                "plant_code": plant_code,
                "is_abnormal": False,
                "abnormal_start": None,
                "last_actual": None,
                "alert_fired": False,
                "updated_at": now,
            }
        },
        upsert=True,
    )


def _fire_alert(history_col, payload):
    history_col.insert_one(payload)


@mongo_login_required
@require_POST
def furnace_scada_params_validate(request):
    """
    Validate live PLC/SCADA actuals for a part.

    Body:
      {
        "part_no": "PN-1",
        "process_stage": "hardening",          # optional
        "event_context": {"event": "before_quench", "minutes_to_event": 5},
        "ht_sheet_values": {"p12": 920},       # optional
        "actuals": {"p01": 12.5, "p02": 1015, ...}
           OR [{"param_key":"p01","actual":12.5}, ...]
      }
    """
    payload = _request_payload(request)
    plant_code = _plant_code(request, payload)
    if not plant_code:
        return JsonResponse({"error": "Plant is required."}, status=400)
    part_no = (payload.get("part_no") or "").strip()
    if not part_no:
        return JsonResponse({"error": "Part No is required."}, status=400)

    raw_actuals = payload.get("actuals") or {}
    actuals = {}
    if isinstance(raw_actuals, dict):
        actuals = {str(k).strip().lower(): v for k, v in raw_actuals.items()}
    elif isinstance(raw_actuals, list):
        for item in raw_actuals:
            if isinstance(item, dict) and item.get("param_key"):
                actuals[str(item["param_key"]).strip().lower()] = item.get("actual")

    if not actuals:
        return JsonResponse({"error": "actuals required."}, status=400)

    process_stage = payload.get("process_stage")
    event_context = payload.get("event_context") or {}
    ht_sheet_values = payload.get("ht_sheet_values") or {}
    now = now_ist()

    db = _db(plant_code)
    specs = list(
        db[SPECS_COLLECTION].find({"part_no": part_no}).limit(200).max_time_ms(10000)
    )
    if not specs:
        return JsonResponse(
            {"error": f"No parameter rules saved for Part {part_no}."}, status=404
        )

    state_col = db[STATE_COLLECTION]
    history_col = db[HISTORY_COLLECTION]
    results = []
    alerts_triggered = []

    for doc in specs:
        param_key = (doc.get("param_key") or "").strip().lower()
        if not param_key or param_key not in actuals:
            continue

        actual = actuals[param_key]
        set_point = doc.get("set_point")
        alert_rule = _sanitize_alert_rule(doc.get("alert_rule"))
        spec_rule = _sanitize_spec_rule(doc.get("spec_rule"))
        spec_rule = (
            effective_spec_for_time_relative(spec_rule, alert_rule, event_context)
            or spec_rule
        )

        gate_ok, gate_reason = should_evaluate_alert(
            alert_rule, process_stage, actuals, event_context
        )

        ctx = {
            "param_key": param_key,
            "set_point": set_point,
            "ht_sheet_values": ht_sheet_values,
        }
        in_spec, spec_reason = evaluate_spec(actual, spec_rule, set_point, ctx)

        # If gate closed, treat as not counting toward abnormal timer
        out_of_spec = gate_ok and (not in_spec)
        state = state_col.find_one({"part_no": part_no, "param_key": param_key}) or {}
        abnormal_start = state.get("abnormal_start")
        alert_fired = bool(state.get("alert_fired"))
        duration_sec = 0.0
        alert_now = False
        status = "OK"

        if out_of_spec:
            if not abnormal_start:
                abnormal_start = now
                alert_fired = False
            if isinstance(abnormal_start, datetime):
                if abnormal_start.tzinfo is None:
                    abnormal_start = abnormal_start.replace(tzinfo=IST)
                duration_sec = (now - abnormal_start).total_seconds()
            threshold = duration_threshold_seconds(alert_rule)
            if duration_sec >= threshold and not alert_fired:
                alert_now = True
                alert_fired = True
                alert_doc = {
                    "part_no": part_no,
                    "plant_code": plant_code,
                    "param_key": param_key,
                    "parameter": doc.get("parameter"),
                    "sno": doc.get("sno"),
                    "actual_value": actual,
                    "set_point": set_point,
                    "specification": summarize_spec(spec_rule, set_point),
                    "spec_rule": spec_rule,
                    "abnormal_condition": summarize_alert(alert_rule),
                    "alert_rule": alert_rule,
                    "abnormal_start": abnormal_start,
                    "alert_triggered_at": now,
                    "duration_seconds": duration_sec,
                    "duration_minutes": round(duration_sec / 60.0, 2),
                    "process_stage": process_stage,
                    "status": "TRIGGERED",
                    "spec_reason": spec_reason,
                    "created_at": now,
                }
                _fire_alert(history_col, alert_doc)
                alerts_triggered.append(
                    {
                        "param_key": param_key,
                        "parameter": doc.get("parameter"),
                        "actual": actual,
                        "duration_minutes": alert_doc["duration_minutes"],
                    }
                )
            status = "ABNORMAL" if not alert_now else "ALERT"
            state_col.update_one(
                {"part_no": part_no, "param_key": param_key},
                {
                    "$set": {
                        "part_no": part_no,
                        "param_key": param_key,
                        "parameter": doc.get("parameter"),
                        "plant_code": plant_code,
                        "is_abnormal": True,
                        "abnormal_start": abnormal_start,
                        "last_actual": actual,
                        "last_reason": spec_reason,
                        "alert_fired": alert_fired,
                        "updated_at": now,
                    }
                },
                upsert=True,
            )
        else:
            # Returned to normal (or gate inactive) → reset timer
            if state.get("is_abnormal"):
                status = "RECOVERED"
            _reset_state(state_col, part_no, param_key, plant_code, now)
            # keep last actual for audit
            state_col.update_one(
                {"part_no": part_no, "param_key": param_key},
                {
                    "$set": {
                        "last_actual": actual,
                        "last_reason": (
                            spec_reason if in_spec else f"gate:{gate_reason}"
                        ),
                        "updated_at": now,
                    }
                },
                upsert=True,
            )

        results.append(
            {
                "param_key": param_key,
                "parameter": doc.get("parameter"),
                "actual": actual,
                "in_spec": in_spec,
                "out_of_spec": out_of_spec,
                "spec_reason": spec_reason,
                "gate_active": gate_ok,
                "gate_reason": gate_reason,
                "status": status,
                "abnormal_start": (
                    abnormal_start.isoformat()
                    if isinstance(abnormal_start, datetime) and out_of_spec
                    else None
                ),
                "duration_seconds": round(duration_sec, 1) if out_of_spec else 0,
                "alert_triggered": alert_now,
            }
        )

    return JsonResponse(
        {
            "success": True,
            "part_no": part_no,
            "evaluated_at": now.isoformat(),
            "results": results,
            "alerts_triggered": alerts_triggered,
            "alert_count": len(alerts_triggered),
        }
    )


@mongo_login_required
@require_GET
def furnace_scada_alert_history(request):
    """List alert history for a part (optional filters)."""
    plant_code = _plant_code(request)
    if not plant_code:
        return JsonResponse({"error": "Plant is required."}, status=400)
    part_no = (request.GET.get("part_no") or "").strip()
    query = {}
    if part_no:
        query["part_no"] = part_no
    try:
        limit = max(1, min(500, int(request.GET.get("limit") or 100)))
    except (TypeError, ValueError):
        limit = 100

    rows = []
    try:
        cursor = (
            _db(plant_code)[HISTORY_COLLECTION]
            .find(query)
            .sort("alert_triggered_at", -1)
            .limit(limit)
            .max_time_ms(10000)
        )
        for doc in cursor:
            rows.append(
                {
                    "part_no": doc.get("part_no"),
                    "param_key": doc.get("param_key"),
                    "parameter": doc.get("parameter"),
                    "actual_value": doc.get("actual_value"),
                    "set_point": doc.get("set_point"),
                    "specification": doc.get("specification"),
                    "abnormal_condition": doc.get("abnormal_condition"),
                    "abnormal_start": (
                        doc.get("abnormal_start").isoformat()
                        if isinstance(doc.get("abnormal_start"), datetime)
                        else doc.get("abnormal_start")
                    ),
                    "alert_triggered_at": (
                        doc.get("alert_triggered_at").isoformat()
                        if isinstance(doc.get("alert_triggered_at"), datetime)
                        else doc.get("alert_triggered_at")
                    ),
                    "duration_minutes": doc.get("duration_minutes"),
                    "status": doc.get("status"),
                    "process_stage": doc.get("process_stage"),
                }
            )
    except Exception as exc:
        return JsonResponse({"error": str(exc)}, status=500)

    return JsonResponse({"rows": rows, "total": len(rows)})
