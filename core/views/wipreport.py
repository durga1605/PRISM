"""Package/module `core.views.wipreport`."""

from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme

from core.mongo_connection import get_db_connection_machine

FIRST_STAGE_COLLECTION = "first_stage_pre_production"
FIRST_STAGE_PRODUCTION_COLLECTION = "first_stage_production"
REPORT_TIMEZONE = ZoneInfo("Asia/Kolkata")


def _report_day_utc_bounds(day):
    start_local = datetime.combine(day, time.min, tzinfo=REPORT_TIMEZONE)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(timezone.utc), end_local.astimezone(timezone.utc)


def _first_stage_datetime(value):
    value = _coerce_trace_datetime(value)

    if value is None:
        return None

    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)

    return value.astimezone(REPORT_TIMEZONE)


def _first_stage_work_order_number(item):
    return (
        item.get("work_order")
        or item.get("work_order_no")
        or item.get("wo_order")
        or item.get("wonum")
        or item.get("WO_ORDER")
        or ""
    )


def _first_stage_report_row(document, work_order, status, production_details=None):
    """Map one production work order to the report table schema."""

    item = dict(document)
    production_details = production_details or {}
    sap_data = item.get("sap_data") or {}
    report_timestamp = _first_stage_datetime(
        item.get("timestamp") or item.get("created_at")
    )
    work_order_number = _first_stage_work_order_number(work_order)

    def first_value(*values):
        return next((value for value in values if value not in (None, "")), None)

    completed_at = _first_stage_datetime(
        item.get("updated_at")
        or item.get("completed_time")
        or item.get("end_time")
        or item.get("timestamp")
    )
    is_approved = work_order.get("approved") or work_order.get("flag") in (1, "1")
    coil_changed = production_details.get(
        "coil_changed",
        document.get("coil_changed"),
    )
    if coil_changed is None or coil_changed == "":
        coil_changed_label = "-"
    elif isinstance(coil_changed, str):
        coil_changed_label = (
            "Yes" if coil_changed.strip().casefold() in {"true", "1", "yes"} else "No"
        )
    else:
        coil_changed_label = "Yes" if coil_changed else "No"

    item.update(
        {
            "timestamp": (
                report_timestamp.strftime("%Y-%m-%d %H:%M:%S")
                if report_timestamp
                else "-"
            ),
            "machine_id": item.get("machine_id") or sap_data.get("WORK_CENTER") or "-",
            "work_order": work_order_number or "-",
            "work_order_status": (
                status
                or work_order.get("status")
                or ("Approved" if is_approved else "-")
            ),
            "coil_no": (
                work_order.get("coil_no")
                or work_order.get("coil_code")
                or work_order.get("RM_COIL_BATCH")
                or item.get("coil_no")
                or item.get("coil_code")
            ),
            "coil_changed": coil_changed_label,
            "changed_coil": (
                production_details.get("changed_coil")
                or document.get("changed_coil")
                or "-"
            ),
            "tool_id": (
                work_order.get("tool_id")
                or work_order.get("tool_code")
                or work_order.get("TOOL_CODE")
                or item.get("tool_id")
                or item.get("tool_code")
            ),
            "work_order_count": first_value(
                work_order.get("allocated_qty"),
                work_order.get("consumed_qty"),
                work_order.get("qty"),
                work_order.get("work_order_count"),
                work_order.get("PROD_QTY"),
                work_order.get("production_count"),
                item.get("allocated_qty"),
                item.get("work_order_count"),
                item.get("PROD_QTY"),
                item.get("production_count"),
                0,
            ),
            "lot_qty": first_value(
                work_order.get("lot_qty"),
                work_order.get("planned_qty"),
                work_order.get("LOT_QTY"),
                item.get("lot_qty"),
                item.get("planned_qty"),
            ),
            "completed_time": (
                completed_at.strftime("%Y-%m-%d %H:%M:%S") if completed_at else "-"
            ),
        }
    )

    return item


def _first_stage_report_rows(db, documents, work_order_filter=""):
    """Expand production batches and join each WO's current status."""

    work_orders = []
    for document in documents:
        nested = document.get("work_orders")
        if isinstance(nested, list) and nested:
            work_orders.extend(
                (document, order) for order in nested if isinstance(order, dict)
            )
        else:
            work_orders.append((document, document))

    transaction_ids = {
        str(document["transaction_id"]).strip()
        for document, _ in work_orders
        if document.get("transaction_id")
    }
    production_by_transaction = {}
    if transaction_ids:
        production_documents = (
            db[FIRST_STAGE_PRODUCTION_COLLECTION]
            .find(
                {"transaction_id": {"$in": list(transaction_ids)}},
                {
                    "_id": 0,
                    "transaction_id": 1,
                    "coil_changed": 1,
                    "changed_coil": 1,
                    "updated_at": 1,
                },
            )
            .sort("updated_at", -1)
        )
        for production_document in production_documents:
            transaction_id = str(
                production_document.get("transaction_id") or ""
            ).strip()
            if transaction_id and transaction_id not in production_by_transaction:
                production_by_transaction[transaction_id] = production_document

    numbers = {
        str(_first_stage_work_order_number(order)).strip()
        for _, order in work_orders
        if _first_stage_work_order_number(order)
    }
    status_by_number = {}
    if numbers:
        status_query = {
            "$or": [
                {field: {"$in": list(numbers)}}
                for field in ("work_order", "work_order_no", "wo_order", "wonum")
            ]
        }
        status_documents = (
            db["first_stage_work_orders"]
            .find(
                status_query,
                {"_id": 0},
            )
            .sort("updated_at", -1)
        )
        for status_document in status_documents:
            number = str(_first_stage_work_order_number(status_document)).strip()
            if number and number not in status_by_number:
                status_by_number[number] = status_document.get("status")

    filter_value = (work_order_filter or "").strip().casefold()
    rows = []
    for document, order in work_orders:
        number = str(_first_stage_work_order_number(order)).strip()
        if filter_value and filter_value not in number.casefold():
            continue
        transaction_id = str(document.get("transaction_id") or "").strip()
        rows.append(
            _first_stage_report_row(
                document,
                order,
                status_by_number.get(number),
                production_by_transaction.get(transaction_id),
            )
        )

    return rows


def wipreport(request):
    """Wipreport."""

    plant_code = ""

    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)

    # Default: show today's data on initial page load
    today = datetime.now(REPORT_TIMEZONE).date()

    start_of_today = datetime.combine(today, time(0, 0, 0))
    end_of_today = datetime.combine(today, time(23, 59, 59))

    filters = {
        "timestamp": {
            "$gte": start_of_today,
            "$lte": end_of_today,
        }
    }

    data = list(db["PCB_Trace"].find(filters, {"_id": 0}))

    print("data", data)

    work_orders = sorted(
        {
            str(value).strip()
            for field in ("work_order", "Wo")
            for value in db["PCB_Trace"].distinct(field)
            if value is not None and str(value).strip() and str(value).strip() != "-"
        },
        key=str.casefold,
    )
    machines = sorted(
        {
            str(value).strip()
            for value in db["PCB_Trace"].distinct("machine_id")
            if value is not None and str(value).strip() and str(value).strip() != "-"
        },
        key=str.casefold,
    )

    for item in data:
        item.setdefault(
            "work_order",
            item.get("work_order", item.get("Wo", "-")),
        )

        raw = next(
            (
                item[k]
                for k in (
                    "woqty",
                    "wo_qty",
                    "work_order_count",
                    "production_count",
                )
                if item.get(k) is not None
            ),
            0,
        )

        try:
            item["woqty"] = int(raw)
        except Exception:
            item["woqty"] = 0

        item.setdefault(
            "ok_qty",
            item.get("ok_qty", item.get("production_count", 0)),
        )

        item.setdefault(
            "rejected_count",
            item.get("rejected_count", item.get("rejection_count", 0)),
        )

        item.setdefault(
            "machine_description",
            item.get("machine_description", item.get("process_name", "-")),
        )

        item.setdefault(
            "start_time",
            item.get("start_time", "-"),
        )

        item.setdefault(
            "completed_time",
            item.get("completed_time", item.get("end_time", "-")),
        )

        item.setdefault(
            "timestamp",
            item.get("timestamp", "-"),
        )

        item.setdefault(
            "shift",
            item.get("shift", "-"),
        )

        item.setdefault(
            "machine_id",
            item.get("machine_id", "-"),
        )

        item.setdefault(
            "time_difference",
            item.get("time_difference", "-"),
        )

        if isinstance(item.get("timestamp"), datetime):
            item["timestamp"] = item["timestamp"].strftime("%Y-%m-%d %H:%M:%S")

        if isinstance(item.get("start_time"), datetime):
            item["start_time"] = item["start_time"].strftime("%Y-%m-%d %H:%M:%S")

        if isinstance(item.get("completed_time"), datetime):
            item["completed_time"] = item["completed_time"].strftime(
                "%Y-%m-%d %H:%M:%S"
            )

        start = _coerce_trace_datetime(item.get("start_time"))
        completed = _coerce_trace_datetime(item.get("completed_time"))

        if start and completed:
            diff = completed - start

            total_seconds = int(diff.total_seconds())

            hours = total_seconds // 3600
            minutes = (total_seconds % 3600) // 60
            seconds = total_seconds % 60

            item["time_difference"] = f"{hours:02}:{minutes:02}:{seconds:02}"
        else:
            item["time_difference"] = "-"

    total_count = sum(int(item.get("ok_qty") or 0) for item in data)

    return render(
        request,
        "WipReport/wipreport.html",
        {
            "wipreport": data,
            "total_count": total_count,
            "work_orders": work_orders,
            "machines": machines,
        },
    )


def firststagereport(request):
    """First Stage Report."""

    plant_code = request.session.get("plant_code", "")

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)

    today = datetime.now(REPORT_TIMEZONE).date()

    day_start, next_day_start = _report_day_utc_bounds(today)

    filters = {
        "created_at": {
            "$gte": day_start,
            "$lt": next_day_start,
        }
    }

    documents = list(
        db[FIRST_STAGE_COLLECTION].find(
            filters,
            {"_id": 0},
        )
    )
    data = _first_stage_report_rows(db, documents)

    # Calculate total OK qty for initial load
    total_count = len(data)

    print("first stage data", total_count)

    return render(
        request,
        "Report/firststageentry.html",
        {
            "wipreport": data,
            "total_count": total_count,
        },
    )


def _report_filter(request, collection_name):
    """Filter one report collection using the shared report controls."""

    if request.method != "POST":
        return JsonResponse(
            {"error": "Invalid request"},
            status=400,
        )

    plant_code = ""

    if not plant_code:
        plant_code = request.session.get("plant_code")

    if not plant_code:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)

    collection = db[collection_name]

    filters = {}

    start_date = request.POST.get("start_date")
    end_date = request.POST.get("end_date")
    process_name = request.POST.get("process_name")
    machine_id = request.POST.get("machine_id")
    work_order = request.POST.get("work_order")
    shift = (request.POST.get("shift") or "").strip()

    is_first_stage = collection_name == FIRST_STAGE_COLLECTION

    # If user provided any non-date filter and did not provide dates,
    # do not restrict by date so the user can see all related data
    # for that criteria.
    has_non_date_filter = any(
        [process_name, machine_id, work_order] + ([] if is_first_stage else [shift])
    )

    date_filter = {}

    if is_first_stage:
        if start_date:
            date_filter["$gte"] = _report_day_utc_bounds(
                datetime.strptime(
                    start_date,
                    "%Y-%m-%d",
                ).date()
            )[0]

        if end_date:
            date_filter["$lt"] = _report_day_utc_bounds(
                datetime.strptime(
                    end_date,
                    "%Y-%m-%d",
                ).date()
            )[1]

    else:
        # Preserve PCB_Trace's existing naive timestamp bounds.
        if start_date:
            sd = datetime.strptime(
                start_date,
                "%Y-%m-%d",
            )

            date_filter["$gte"] = sd.replace(
                hour=0,
                minute=0,
                second=0,
                microsecond=0,
            )

        if end_date:
            ed = datetime.strptime(
                end_date,
                "%Y-%m-%d",
            )

            date_filter["$lte"] = ed.replace(
                hour=23,
                minute=59,
                second=59,
                microsecond=999999,
            )

    # If no dates provided and no non-date filters,
    # default to today's data.
    if not start_date and not end_date and not has_non_date_filter:

        today = (
            datetime.now(REPORT_TIMEZONE).date()
            if is_first_stage
            else datetime.now().date()
        )

        if is_first_stage:
            date_filter["$gte"], date_filter["$lt"] = _report_day_utc_bounds(today)
        else:
            date_filter["$gte"] = datetime.combine(
                today,
                time(0, 0, 0),
            )

            date_filter["$lte"] = datetime.combine(
                today,
                time(23, 59, 59),
            )

    # Only add timestamp filter if we have at least one bound.
    if date_filter:
        filters["created_at" if is_first_stage else "timestamp"] = date_filter

    if process_name:
        filters["process_name"] = process_name

    if machine_id:
        filters["machine_id"] = machine_id

    if work_order and is_first_stage:
        filters["$or"] = [
            {field: work_order}
            for field in (
                "work_order",
                "work_order_no",
                "wonum",
                "work_orders.wo_order",
                "work_orders.wonum",
                "work_orders.work_order_no",
            )
        ]
    elif work_order:
        filters["work_order"] = work_order

    if shift and not is_first_stage:
        filters["shift"] = shift

    data = list(
        collection.find(
            filters,
            {"_id": 0},
        )
    )

    if is_first_stage:
        data = _first_stage_report_rows(db, data, work_order)

    for item in data:

        # First-stage rows have already been converted
        # to the report schema above.
        if is_first_stage:
            continue

        item.setdefault(
            "work_order",
            item.get("work_order", item.get("Wo", "-")),
        )

        raw = next(
            (
                item[k]
                for k in (
                    "woqty",
                    "wo_qty",
                    "work_order_count",
                    "production_count",
                )
                if item.get(k) is not None
            ),
            0,
        )

        try:
            item["woqty"] = int(raw)
        except Exception:
            item["woqty"] = 0

        item.setdefault(
            "ok_qty",
            item.get("ok_qty", item.get("production_count", 0)),
        )

        item.setdefault(
            "rejected_count",
            item.get("rejected_count", item.get("rejection_count", 0)),
        )

        item.setdefault(
            "machine_description",
            item.get(
                "machine_description",
                item.get("process_name", "-"),
            ),
        )

        item.setdefault(
            "start_time",
            item.get("start_time", "-"),
        )

        item.setdefault(
            "completed_time",
            item.get(
                "completed_time",
                item.get("end_time", "-"),
            ),
        )

        item.setdefault(
            "timestamp",
            item.get("timestamp", "-"),
        )

        item.setdefault(
            "shift",
            item.get("shift", "-"),
        )

        item.setdefault(
            "machine_id",
            item.get("machine_id", "-"),
        )

        item.setdefault(
            "time_difference",
            item.get("time_difference", "-"),
        )

        if isinstance(item.get("timestamp"), datetime):
            item["timestamp"] = item["timestamp"].strftime("%Y-%m-%d %H:%M:%S")

        if isinstance(item.get("start_time"), datetime):
            item["start_time"] = item["start_time"].strftime("%Y-%m-%d %H:%M:%S")

        if isinstance(item.get("completed_time"), datetime):
            item["completed_time"] = item["completed_time"].strftime(
                "%Y-%m-%d %H:%M:%S"
            )

        start = _coerce_trace_datetime(item.get("start_time"))

        completed = _coerce_trace_datetime(item.get("completed_time"))

        if start and completed:

            diff = completed - start

            total_seconds = int(diff.total_seconds())

            hours = total_seconds // 3600
            minutes = (total_seconds % 3600) // 60
            seconds = total_seconds % 60

            item["time_difference"] = f"{hours:02}:{minutes:02}:{seconds:02}"

        else:
            item["time_difference"] = "-"

    # Calculate total count.
    total_count = len(data)

    return JsonResponse(
        {
            "wipreport": data,
            "total_count": total_count,
        }
    )


def wipreport_filter(request):
    """Filter the standard WIP report from PCB_Trace."""

    return _report_filter(
        request,
        "PCB_Trace",
    )


def firststage_report_filter(request):
    """Filter the First Stage report from first_stage_pre_production."""

    return _report_filter(
        request,
        FIRST_STAGE_COLLECTION,
    )


def _coerce_trace_datetime(value):
    """Normalize PCB_Trace datetime fields for status checks and templates."""

    if value is None:
        return None

    if isinstance(value, datetime):
        return value

    if isinstance(value, dict) and "$date" in value:
        try:
            return datetime.fromisoformat(value["$date"].replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None

    if isinstance(value, str):

        text = value.strip()

        if not text:
            return None

        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00"))

        except ValueError:

            for fmt in (
                "%Y-%m-%d %H:%M:%S",
                "%Y-%m-%d %H:%M",
                "%Y-%m-%d",
            ):
                try:
                    return datetime.strptime(
                        text[:19],
                        fmt,
                    )
                except ValueError:
                    continue

    return None


def _parttrace_status(item, start_time, completed_time):
    """Derive timeline badge from actual start/complete timestamps."""

    if completed_time is not None:
        return "completed"

    if item.get("rejected_count") is not None:
        return "completed"

    if start_time is not None or item.get("timestamp"):
        return "in progress"

    return "pending"


def parttrace(request):
    """Parttrace."""

    plant_code = request.session.get(
        "plant_code",
        "",
    )

    if not plant_code:
        messages.error(
            request,
            "Your session has expired. Please log in again.",
        )
        return redirect("signin")

    db = get_db_connection_machine(plant_code)

    # Read filters from POST params when the form is submitted
    # (initial page load is GET)
    if request.method == "POST":

        start_date = request.POST.get(
            "start_date",
            "",
        ).strip()

        end_date = request.POST.get(
            "end_date",
            "",
        ).strip()

        work_order = request.POST.get(
            "work_order",
            "",
        ).strip()

    else:
        start_date = ""
        end_date = ""
        work_order = ""

    # Build timestamp filter bounds.
    date_filter = {}

    try:

        if start_date:
            sd = datetime.strptime(
                start_date,
                "%Y-%m-%d",
            )

            date_filter["$gte"] = sd.replace(
                hour=0,
                minute=0,
                second=0,
                microsecond=0,
            )

        if end_date:
            ed = datetime.strptime(
                end_date,
                "%Y-%m-%d",
            )

            date_filter["$lte"] = ed.replace(
                hour=23,
                minute=59,
                second=59,
                microsecond=999999,
            )

    except ValueError:

        messages.error(
            request,
            "Invalid date format. Use YYYY-MM-DD",
        )

        if url_has_allowed_host_and_scheme(
            request.path,
            allowed_hosts={request.get_host()},
            require_https=request.is_secure(),
        ):
            return redirect(request.path)

        return redirect("wipreport")

    # Default to today's data if no date filters
    # and no workorder provided.
    if not start_date and not end_date and not work_order:

        today = datetime.now().date()

        date_filter["$gte"] = datetime.combine(
            today,
            time.min,
        )

        date_filter["$lte"] = datetime.combine(
            today,
            time.max,
        )

    # Build Mongo filters.
    filters = {}

    if date_filter:
        filters["timestamp"] = date_filter

    if work_order:
        filters["$or"] = [
            {"Wo": work_order},
            {"work_order": work_order},
        ]

    # Query DB.
    raw_data = list(db["PCB_Trace"].find(filters))

    timeline = {}

    for item in raw_data:

        part = item.get(
            "Wo",
            item.get(
                "work_order",
                "Unknown Part",
            ),
        )

        start_time = _coerce_trace_datetime(item.get("start_time"))

        completed_time = _coerce_trace_datetime(item.get("completed_time"))

        status = _parttrace_status(
            item,
            start_time,
            completed_time,
        )

        process = {
            "process_name": item.get(
                "machine_description",
                "",
            ),
            "machine": item.get(
                "machine_id",
                "",
            ),
            "status": status,
            "start_time": start_time,
            "completed_time": completed_time,
            "date": _coerce_trace_datetime(item.get("timestamp")),
            "operator": item.get(
                "operator_id",
                "",
            ),
        }

        if part not in timeline:
            timeline[part] = {
                "Wo": part,
                "machines": [],
            }

        timeline[part]["machines"].append(process)

    # Sort machines by datetime
    # (use datetime.min when missing).
    for part_data in timeline.values():

        part_data["machines"].sort(key=lambda x: x["date"] or datetime.min)

    context = {
        "timeline": list(timeline.values()),
        "start_date": start_date,
        "end_date": end_date,
        "work_order": work_order,
    }

    return render(
        request,
        "WipReport/wiptrace.html",
        context,
    )
