import traceback
from datetime import datetime, timedelta
from datetime import timezone as dt_timezone
from urllib.parse import quote

import requests
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.http import require_GET

from core.mongo_connection import get_db_connection_machine
from core.utility.log import log_traceability

INSPECTION_COLLECTION = "PMS_pic2light_inspection"
SHIFT_CONFIG_COLLECTION = "PMS_shift_config"


def pic2light_report(request):
    return render(request, "Pick2light/pick2light.html")


def get_shift_by_time(created_at, shift_docs):
    """
    Calculate shift using created_at converted to IST.
    Does not use MongoDB shift_id.
    """

    if not created_at:
        return "N/A"

    try:
        # MongoDB naive datetime is treated as UTC
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=dt_timezone.utc)

        # Convert UTC to IST
        ist_timezone = dt_timezone(timedelta(hours=5, minutes=30))
        ist_time = created_at.astimezone(ist_timezone)

        current_time = ist_time.time()

        for shift in shift_docs:

            start_time = datetime.strptime(shift["start_time"], "%H:%M").time()

            end_time = datetime.strptime(shift["end_time"], "%H:%M").time()

            # Normal shift: e.g. 08:00 to 16:40
            if start_time < end_time:
                matched = start_time <= current_time < end_time

            # Overnight shift: e.g. 16:40 to 01:20
            else:
                matched = current_time >= start_time or current_time < end_time

            if matched:
                return {
                    1: "I",
                    2: "II",
                    3: "III",
                }.get(shift.get("display_order"), shift.get("name", "N/A"))

        return "N/A"

    except Exception as exc:
        log_traceability(
            message="Pick2light function error",
            request=None,
            level="ERROR",
            error=str(exc),
            traceback=traceback.format_exc(),
        )
        return "N/A"


def convert_to_ist(value):
    """Convert MongoDB datetime (UTC) to IST."""

    if not value:
        return None

    if value.tzinfo is None:
        value = value.replace(tzinfo=dt_timezone.utc)

    ist_timezone = dt_timezone(timedelta(hours=5, minutes=30))

    return value.astimezone(ist_timezone)


def get_shift_by_time(created_at, shift_docs):
    """Determine shift using created_at converted to IST."""

    if not created_at:
        return "N/A"

    try:
        ist_time = convert_to_ist(created_at)
        current_time = ist_time.time()

        for shift in shift_docs:

            start_time = datetime.strptime(shift["start_time"], "%H:%M").time()

            end_time = datetime.strptime(shift["end_time"], "%H:%M").time()

            if start_time < end_time:
                matched = start_time <= current_time < end_time
            else:
                # Overnight shift
                matched = current_time >= start_time or current_time < end_time

            if matched:
                return {
                    1: "I",
                    2: "II",
                    3: "III",
                }.get(shift.get("display_order"), shift.get("name", "N/A"))

        return "N/A"

    except Exception as exc:
        log_traceability(
            message="Pick2light function error",
            request=None,
            level="ERROR",
            error=str(exc),
            traceback=traceback.format_exc(),
        )
        return "N/A"


@require_GET
def pic2light_report_api(request):

    try:
        # --------------------------------
        # PLANT CODE
        # --------------------------------
        plant_code = request.session.get("plant_code", "")

        if not plant_code:
            return JsonResponse(
                {"status": "error", "message": "Plant code not found in session."},
                status=400,
            )

        db = get_db_connection_machine(plant_code)

        collection = db["PMS_pic2light_inspection"]

        # --------------------------------
        # DATE FILTERS
        # --------------------------------
        today = timezone.localdate().isoformat()

        start_date = request.GET.get("start_date", "").strip() or today

        end_date = request.GET.get("end_date", "").strip() or today

        # --------------------------------
        # STATUS FILTER
        # ALL / OK / NOT OK
        # --------------------------------
        status_filter = request.GET.get("status", "ALL").strip().upper()

        if status_filter not in ("ALL", "OK", "NOT OK"):
            status_filter = "ALL"

        # --------------------------------
        # SHIFT FILTER
        # ALL / I / II / III
        # --------------------------------
        shift_filter = request.GET.get("shift", "ALL").strip().upper()

        if shift_filter not in ("ALL", "I", "II", "III"):
            shift_filter = "ALL"

        # --------------------------------
        # MONGODB DATE QUERY
        # --------------------------------
        query = {"business_date": {"$gte": start_date, "$lte": end_date}}

        # --------------------------------
        # FETCH SHIFT CONFIGURATION
        # --------------------------------
        shift_docs = list(
            db["PMS_shift_config"].find({"is_active": True}).sort("display_order", 1)
        )

        shift_options = [
            {
                "value": {1: "I", 2: "II", 3: "III"}.get(
                    shift.get("display_order"), "ALL"
                ),
                "name": shift.get("name", f"Shift {shift.get('display_order', '')}"),
            }
            for shift in shift_docs
        ]

        # --------------------------------
        # FETCH INSPECTION RECORDS
        # --------------------------------
        records = list(
            collection.find(
                query,
                {
                    "_id": 1,
                    "station_code": 1,
                    "employee_code": 1,
                    "business_date": 1,
                    "cam1": 1,
                    "cam1_response": 1,
                    "cam2": 1,
                    "cam2_response": 1,
                    "cam1_completed_at": 1,
                    "cam2_completed_at": 1,
                    "created_at": 1,
                    "updated_at": 1,
                    "cycle_id": 1,
                },
            ).sort("created_at", -1)
        )

        # --------------------------------
        # BUILD REPORT ROWS
        # --------------------------------
        report_rows = []

        for doc in records:

            # --------------------------------
            # CAMERA 1 STATUS
            # --------------------------------
            cam1_response = str(doc.get("cam1_response") or "").strip().upper()

            if cam1_response in ("OK", "PASS"):
                cam1_status = "OK"

            elif cam1_response in ("NG", "NOT OK", "FAIL"):
                cam1_status = "NOT OK"

            else:
                # Exclude pending / processing records
                continue

            # --------------------------------
            # CAMERA 2 STATUS
            # --------------------------------
            cam2_response = str(doc.get("cam2_response") or "").strip().upper()

            if cam2_response in ("OK", "PASS"):
                cam2_status = "OK"

            elif cam2_response in ("NG", "NOT OK", "FAIL"):
                cam2_status = "NOT OK"

            else:
                # Exclude pending / processing records
                continue

            # --------------------------------
            # OVERALL STATUS
            # --------------------------------
            if cam1_status == "NOT OK" or cam2_status == "NOT OK":
                overall_status = "NOT OK"
            else:
                overall_status = "OK"

            # --------------------------------
            # STATUS FILTER
            # --------------------------------
            if status_filter != "ALL" and overall_status != status_filter:
                continue

            # --------------------------------
            # CREATED AT
            # Used for shift mapping
            # --------------------------------
            created_at = doc.get("created_at")

            shift_value = get_shift_by_time(created_at, shift_docs)

            # --------------------------------
            # SHIFT FILTER
            # --------------------------------
            if shift_filter != "ALL" and shift_value != shift_filter:
                continue

            # --------------------------------
            # INSPECTION START AND END TIME
            # --------------------------------
            start_datetime = doc.get("cam1_completed_at")
            end_datetime = doc.get("cam2_completed_at")

            start_ist = convert_to_ist(start_datetime)
            end_ist = convert_to_ist(end_datetime)

            start_time_display = (
                start_ist.strftime("%d-%m-%Y %H:%M:%S") if start_ist else "N/A"
            )

            end_time_display = (
                end_ist.strftime("%d-%m-%Y %H:%M:%S") if end_ist else "N/A"
            )

            # --------------------------------
            # INSPECTION DURATION
            # CAM1 COMPLETION TO CAM2 COMPLETION
            # --------------------------------
            if start_datetime and end_datetime:

                duration_seconds = int((end_datetime - start_datetime).total_seconds())

                if duration_seconds < 0:
                    inspection_duration = "N/A"
                else:
                    hours, remainder = divmod(duration_seconds, 3600)

                    minutes, seconds = divmod(remainder, 60)

                    inspection_duration = f"{hours:02}:{minutes:02}:{seconds:02}"

            else:
                inspection_duration = "N/A"

            # --------------------------------
            # APPEND REPORT ROW
            # --------------------------------
            report_rows.append(
                {
                    "sno": len(report_rows) + 1,
                    "station_code": doc.get("station_code", "N/A"),
                    "employee_code": doc.get("employee_code", "N/A"),
                    "shift": shift_value,
                    "cam1_status": cam1_status,
                    "cam2_status": cam2_status,
                    "overall_status": overall_status,
                    "start_time": start_time_display,
                    "end_time": end_time_display,
                    "inspection_duration": inspection_duration,
                    "business_date": doc.get("business_date", ""),
                    "cycle_id": str(doc.get("cycle_id") or ""),
                }
            )

        # --------------------------------
        # API RESPONSE
        # --------------------------------
        return JsonResponse(
            {
                "status": "success",
                "total_count": len(report_rows),
                "data": report_rows,
                "shifts": shift_options,
            }
        )

    except Exception as exc:

        log_traceability(
            message="Pick2light function error",
            request=request,
            level="ERROR",
            error=str(exc),
            traceback=traceback.format_exc(),
        )

        return JsonResponse({"status": "error", "message": str(exc)}, status=500)


import re
import uuid
from urllib.parse import quote

import requests
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.views.decorators.http import require_GET

PICK2LIGHT_URL = "http://10.100.6.142:8080"


@login_required
@require_GET
def pic2light_camera_image(request):

    camera = request.GET.get("camera", "").upper()
    cycle_id = request.GET.get("cycle_id", "")
    business_date = request.GET.get("business_date", "")

    if camera not in ("CAM1", "CAM2"):
        return JsonResponse({"error": "Invalid camera"}, status=400)

    try:
        cycle_id = str(uuid.UUID(cycle_id))
    except (ValueError, AttributeError):
        return JsonResponse({"error": "Invalid cycle ID"}, status=400)

    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", business_date):
        return JsonResponse({"error": "Invalid business date"}, status=400)

    camera_number = "cam1" if camera == "CAM1" else "cam2"

    filename = f"{cycle_id}_{camera_number}.jpg"

    image_path = f"OTInspectionImages/{business_date}/{filename}"

    image_url = f"{PICK2LIGHT_URL}/{quote(image_path, safe='/')}"

    try:
        response = requests.get(image_url, timeout=15)
        response.raise_for_status()

        content_type = response.headers.get("Content-Type", "")

        if not content_type.startswith("image/"):
            return JsonResponse({"error": "Invalid image"}, status=404)

        return HttpResponse(response.content, content_type=content_type)

    except requests.RequestException:
        return JsonResponse({"error": "Inspection image not found"}, status=404)
