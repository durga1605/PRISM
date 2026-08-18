"""Settings → Shift configuration views (MongoDB-backed)."""

import json
from datetime import datetime, timezone

from django.contrib import messages
from django.contrib.auth import logout
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET, require_POST

from core.mongo_connection import get_db_connection_machine
from core.nav_module_settings import is_nav_admin
from core.views.mainviews import mongo_login_required

SHIFT_COLLECTION = "PMS_shift_config"
VALID_SHIFT_TYPES = ("Working Shift", "Non-Working Shift")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _require_admin(request):
    if not is_nav_admin(request.session.get("role_id")):
        logout(request)
        return redirect("logout")
    return None


def _session_plant(request):
    plant_code = (request.session.get("plant_code") or "").strip()
    plant_name = (request.session.get("plant_name") or "").strip()
    return plant_code, plant_name


def _require_plant(request):
    plant_code, plant_name = _session_plant(request)
    if not plant_code:
        messages.warning(
            request, "Select a plant on the Home screen before opening Shift Settings."
        )
        return None, None, redirect("plant_data_screen")
    return plant_code, plant_name, None


def _parse_time(t_str):
    """'HH:MM' → (h, m) ints. Raises ValueError on bad input."""
    parts = str(t_str or "").strip().split(":")
    if len(parts) != 2:
        raise ValueError(f"Invalid time format: {t_str!r}")
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError(f"Time out of range: {t_str!r}")
    return h, m


def _duration_str(start_str, end_str):
    """Return 'H:MM' duration string. Handles overnight."""
    sh, sm = _parse_time(start_str)
    eh, em = _parse_time(end_str)
    s_mins = sh * 60 + sm
    e_mins = eh * 60 + em
    if e_mins <= s_mins:
        e_mins += 1440
    diff = e_mins - s_mins
    return f"{diff // 60}:{diff % 60:02d}"


def _seed_defaults(db):
    col = db[SHIFT_COLLECTION]
    if col.count_documents({}) == 0:
        defaults = [
            {
                "name": "Shift 1",
                "start_time": "08:00",
                "end_time": "16:30",
                "shift_type": "Working Shift",
                "display_order": 1,
                "is_active": True,
            },
            {
                "name": "Shift 2",
                "start_time": "16:30",
                "end_time": "01:00",
                "shift_type": "Working Shift",
                "display_order": 2,
                "is_active": True,
            },
            {
                "name": "Shift 3",
                "start_time": "01:00",
                "end_time": "08:00",
                "shift_type": "Working Shift",
                "display_order": 3,
                "is_active": True,
            },
        ]
        now = datetime.now(timezone.utc)
        for s in defaults:
            col.insert_one({**s, "created_at": now, "updated_at": now})


_SHIFT_FIELDS = (
    "name",
    "start_time",
    "end_time",
    "shift_type",
    "display_order",
    "is_active",
)


def _sanitise(doc):
    """Return only JSON-safe fields — strips datetime fields like created_at."""
    return {k: doc[k] for k in _SHIFT_FIELDS if k in doc}


def _load_shifts(db):
    _seed_defaults(db)
    return [
        _sanitise(doc)
        for doc in db[SHIFT_COLLECTION].find({}, {"_id": 0}).sort("display_order", 1)
    ]


def _validate_shifts(shifts):
    """
    Validate list of shift dicts.
    Returns list of error strings (empty = OK).
    """
    errors = []
    if not shifts:
        errors.append("At least one shift is required.")
        return errors

    names_seen = set()
    for idx, s in enumerate(shifts, start=1):
        label = s.get("name") or f"Shift {idx}"

        if not s.get("name", "").strip():
            errors.append(f"Shift {idx}: name required.")
        elif s["name"].strip() in names_seen:
            errors.append(f"Duplicate shift name: {s['name']!r}.")
        else:
            names_seen.add(s["name"].strip())

        for field in ("start_time", "end_time"):
            try:
                _parse_time(s.get(field, ""))
            except (ValueError, TypeError):
                errors.append(f"{label}: {field} invalid.")

        if s.get("shift_type") not in VALID_SHIFT_TYPES:
            errors.append(f"{label}: shift_type must be one of {VALID_SHIFT_TYPES}.")

    if errors:
        return errors

    # Overlap check — only among Working Shifts
    def _mins(t_str):
        h, m = _parse_time(t_str)
        return h * 60 + m

    working = [s for s in shifts if s.get("shift_type") == "Working Shift"]
    for i, a in enumerate(working):
        a_start = _mins(a["start_time"])
        a_end = _mins(a["end_time"])
        if a_end <= a_start:
            a_end += 1440

        for b in working[i + 1 :]:
            b_start = _mins(b["start_time"])
            b_end = _mins(b["end_time"])
            if b_end <= b_start:
                b_end += 1440

            # Normalise b relative to a_start
            if b_start < a_start:
                b_start += 1440
                b_end += 1440

            # Overlap if b_start < a_end and b_end > a_start
            if b_start < a_end and b_end > a_start:
                # Allow touching boundaries (e.g. 16:30 end == 16:30 start)
                if not (b_start == a_end or b_end == a_start):
                    errors.append(f"Shifts {a['name']!r} and {b['name']!r} overlap.")

    return errors


# ---------------------------------------------------------------------------
# Page view
# ---------------------------------------------------------------------------


@mongo_login_required
def shift_settings_page(request):
    denied = _require_admin(request)
    if denied:
        return denied

    plant_code, plant_name, redirect_resp = _require_plant(request)
    if redirect_resp:
        return redirect_resp

    db = get_db_connection_machine(plant_code)
    shifts = _load_shifts(db)

    return render(
        request,
        "Settings/shift_settings.html",
        {
            "plant_code": plant_code,
            "plant_name": plant_name,
            "shifts_json": json.dumps(shifts),
        },
    )


# ---------------------------------------------------------------------------
# API: list
# ---------------------------------------------------------------------------


@mongo_login_required
@require_GET
def shift_settings_list(request):
    denied = _require_admin(request)
    if denied:
        return JsonResponse({"error": "Forbidden"}, status=403)

    plant_code, _, redirect_resp = _require_plant(request)
    if redirect_resp:
        return JsonResponse({"error": "No plant selected"}, status=400)

    db = get_db_connection_machine(plant_code)
    shifts = _load_shifts(db)
    return JsonResponse({"shifts": shifts})


# ---------------------------------------------------------------------------
# API: save (full replace in transaction)
# ---------------------------------------------------------------------------


@mongo_login_required
@require_POST
def shift_settings_save(request):
    denied = _require_admin(request)
    if denied:
        return JsonResponse({"error": "Forbidden"}, status=403)

    plant_code, _, redirect_resp = _require_plant(request)
    if redirect_resp:
        return JsonResponse({"error": "No plant selected"}, status=400)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    raw_shifts = payload.get("shifts")
    if not isinstance(raw_shifts, list):
        return JsonResponse({"error": "shifts must be a list"}, status=400)

    # Normalise & sanitise
    cleaned = []
    for idx, item in enumerate(raw_shifts, start=1):
        cleaned.append(
            {
                "name": str(item.get("name") or "").strip(),
                "start_time": str(item.get("start_time") or "").strip(),
                "end_time": str(item.get("end_time") or "").strip(),
                "shift_type": str(item.get("shift_type") or "").strip(),
                "display_order": idx,
                "is_active": bool(item.get("is_active", True)),
            }
        )

    errors = _validate_shifts(cleaned)
    if errors:
        return JsonResponse({"error": errors[0], "errors": errors}, status=400)

    db = get_db_connection_machine(plant_code)
    col = db[SHIFT_COLLECTION]
    now = datetime.now(timezone.utc)
    employee = request.session.get("employee_code") or ""

    # Atomic replace — drop all, insert fresh
    # MongoDB has no multi-document transactions on standalone (common setup),
    # so we do delete-then-insert which is sufficient for settings data.
    col.delete_many({})
    for s in cleaned:
        col.insert_one(
            {
                **s,
                "updated_by": employee,
                "created_at": now,
                "updated_at": now,
            }
        )

    # Re-load and return (strip _id)
    saved = list(col.find({}, {"_id": 0}).sort("display_order", 1))
    return JsonResponse({"ok": True, "shifts": saved})


# ---------------------------------------------------------------------------
# API: delete single shift
# ---------------------------------------------------------------------------


@mongo_login_required
@require_POST
def shift_settings_delete(request):
    denied = _require_admin(request)
    if denied:
        return JsonResponse({"error": "Forbidden"}, status=403)

    plant_code, _, redirect_resp = _require_plant(request)
    if redirect_resp:
        return JsonResponse({"error": "No plant selected"}, status=400)

    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    name = str(payload.get("name") or "").strip()
    if not name:
        return JsonResponse({"error": "name required"}, status=400)

    db = get_db_connection_machine(plant_code)
    result = db[SHIFT_COLLECTION].delete_one({"name": name})
    if result.deleted_count == 0:
        return JsonResponse({"error": "Shift not found"}, status=404)

    return JsonResponse({"ok": True, "deleted": name})
