"""DownTime Reports — charts and tables from PMS_unplanneddowntime."""

from __future__ import annotations

import io
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import Any

from django.http import HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required

from . import wo_utils

DT_COL = "PMS_unplanneddowntime"
QUERY_MAX_TIME_MS = 30000

REPORT_KEYS = (
    "downtime_statics",
    "downtime_report",
    "downtime_single_day",
    "downtime_hour_basic",
)

REPORT_LABELS = {
    "downtime_statics": "DownTime Statics",
    "downtime_report": "DownTime Report",
    "downtime_single_day": "Single Day DownTime Report",
    "downtime_hour_basic": "DownTime Hour Basic",
}

REASON_COLORS = [
    "#3b82f6",
    "#14b8a6",
    "#eab308",
    "#22c55e",
    "#ef4444",
    "#a855f7",
    "#f97316",
    "#64748b",
]


def _parse_date(value: str | None) -> date | None:
    """Parse date string into date object."""
    return wo_utils.parse_date(value)


def _parse_report_datetime(value):
    """Return MongoDB datetime exactly as stored, without +05:30 conversion."""
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)

    return None


def _fmt_hm(mins: float) -> str:
    """Format minutes as HH:MM."""
    total = max(0, int(round(mins or 0)))
    h, m = divmod(total, 60)
    return f"{h}h {m}m"


def _fmt_hhmm(mins: float) -> str:
    """Format minutes as HH:MM."""
    total = max(0, int(round(mins or 0)))
    h, m = divmod(total, 60)
    return f"{h:02d}:{m:02d}"


def _fmt_hrs_decimal(mins: float) -> str:
    """Format minutes as decimal hours."""
    return f"{(mins or 0) / 60.0:.2f} hrs"


def _fmt_ts(value: Any) -> str:
    """Format datetime as DD-MM-YY HH:MM:SS."""
    if not value:
        return "-"
    if isinstance(value, datetime):
        dt = value.replace(tzinfo=wo_utils.IST) if value.tzinfo is None else value
        return dt.strftime("%d-%m-%Y %H:%M:%S")
    return str(value)[:19]


def _reason_label(item: dict) -> str:
    """Get reason label from item."""
    return (
        str(
            item.get("short_text")
            or item.get("code_group")
            or item.get("code")
            or "Others"
        ).strip()
        or "Others"
    )


def _get_filters(request) -> dict[str, Any]:
    """Get filters from request."""
    plant_code = (request.session.get("plant_code") or "").strip()
    today = wo_utils.production_day(plant_code=plant_code)
    report = (request.GET.get("report") or "downtime_statics").strip()
    if report not in REPORT_KEYS:
        report = "downtime_statics"

    from_date = _parse_date(request.GET.get("from_date")) or today
    to_date = _parse_date(request.GET.get("to_date")) or from_date
    if report in ("downtime_single_day",):
        to_date = from_date

    shift = (request.GET.get("shift") or "ALL").strip()
    machine = (request.GET.get("machine") or "").strip()
    reason = (request.GET.get("reason") or "").strip()
    employee = (request.GET.get("employee") or "").strip()
    work_order = (request.GET.get("work_order") or "").strip()
    from_time = (request.GET.get("from_time") or "00:00").strip()[:5]
    to_time = (request.GET.get("to_time") or "23:59").strip()[:5]

    start, end = wo_utils.date_range_bounds(
        from_date, to_date, shift, plant_code=plant_code
    )
    start_n, end_n = wo_utils.naive_bounds(start, end)

    return {
        "report": report,
        "from_date": from_date.strftime("%Y-%m-%d"),
        "to_date": to_date.strftime("%Y-%m-%d"),
        "shift": shift,
        "machine": machine,
        "reason": reason,
        "employee": employee,
        "work_order": work_order,
        "from_time": from_time,
        "to_time": to_time,
        "start": start,
        "end": end,
        "start_n": start_n,
        "end_n": end_n,
        "plant_code": plant_code,
    }


def _base_dt(doc: dict, date_str: str, plant_code: str = "") -> datetime:
    """Get base datetime from document."""
    for key in ("createdat", "created_at", "createdAt", "timestamp"):
        val = doc.get(key)
        if isinstance(val, datetime):
            return (
                val.replace(tzinfo=wo_utils.IST)
                if val.tzinfo is None
                else val.astimezone(wo_utils.IST)
            )
    try:
        d = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        d = wo_utils.production_day(plant_code=plant_code)
    from core.utility.shift_utils import get_daily_window

    start, _, _ = get_daily_window(d, plant_code)
    return start


def _in_time_window(ts: datetime, from_time: str, to_time: str) -> bool:
    """Check if timestamp is in time window."""
    try:
        fh, fm = map(int, from_time.split(":")[:2])
        th, tm = map(int, to_time.split(":")[:2])
    except (ValueError, TypeError):
        return True
    mins = ts.hour * 60 + ts.minute
    start_m = fh * 60 + fm
    end_m = th * 60 + tm
    if end_m >= start_m:
        return start_m <= mins <= end_m
    return mins >= start_m or mins <= end_m


def _load_events(db, f: dict) -> list[dict[str, Any]]:
    """Load downtime events for the selected production date range."""

    from_date = _parse_date(f["from_date"])
    to_date = _parse_date(f["to_date"])

    if not from_date or not to_date:
        return []

    # ---------------------------------------------------------
    # MongoDB calendar-date query
    # ---------------------------------------------------------
    query_start_date = from_date.strftime("%Y-%m-%d")
    query_end_date = to_date.strftime("%Y-%m-%d")

    query: dict[str, Any] = {
        "date": {
            "$gte": query_start_date,
            "$lte": query_end_date,
        }
    }

    # ---------------------------------------------------------
    # Machine filter
    # ---------------------------------------------------------
    if f.get("machine"):
        m = f["machine"]

        query = {
            "$and": [
                {
                    "date": {
                        "$gte": query_start_date,
                        "$lte": query_end_date,
                    }
                },
                {
                    "$or": [
                        {"process_name": m},
                        {"machine_name": m},
                        {"machine_id": m},
                    ]
                },
            ]
        }

    events = []

    cursor = db[DT_COL].find(query).max_time_ms(QUERY_MAX_TIME_MS)

    # ---------------------------------------------------------
    # Process MongoDB documents
    # ---------------------------------------------------------
    for doc in cursor:

        machine = str(
            doc.get("process_name")
            or doc.get("machine_name")
            or doc.get("machine_id")
            or "-"
        ).strip()

        emp = str(doc.get("operator_id") or doc.get("employee_code") or "-").strip()

        wo = str(doc.get("work_order") or "-").strip()

        date_str = str(doc.get("date") or "")

        # -----------------------------------------------------
        # Work-order / employee filters
        # -----------------------------------------------------
        if f.get("work_order") and wo != f["work_order"]:
            continue

        if f.get("employee") and emp != f["employee"]:
            continue

        # -----------------------------------------------------
        # Get created_at
        # -----------------------------------------------------
        created_at = None

        for key in (
            "created_at",
            "createdat",
            "createdAt",
        ):
            val = doc.get(key)

            if isinstance(val, datetime):
                created_at = val.replace(tzinfo=None)
                break

        if created_at is None:
            continue

        # -----------------------------------------------------
        # Process downtime entries
        # -----------------------------------------------------
        for item in doc.get("unplanned_downtime") or []:

            reason = _reason_label(item)

            # Reason filter
            if f.get("reason") and reason != f["reason"]:
                continue

            mins = wo_utils.num(item.get("minutes"))

            # Ignore zero/negative duration
            if mins <= 0:
                continue

            # -------------------------------------------------
            # Actual stored start/end values
            # -------------------------------------------------
            start_raw = item.get("start_time") or item.get("from_time")

            end_raw = item.get("end_time") or item.get("to_time")

            start = None
            end = None

            if isinstance(start_raw, datetime):
                start = start_raw.replace(tzinfo=None)

            if isinstance(end_raw, datetime):
                end = end_raw.replace(tzinfo=None)

            # -------------------------------------------------
            # Both actual times exist
            # -------------------------------------------------
            if start is not None and end is not None:
                pass

            # -------------------------------------------------
            # Only end time exists
            # -------------------------------------------------
            elif end is not None:
                start = end - timedelta(minutes=mins)

            # -------------------------------------------------
            # Only start time exists
            # -------------------------------------------------
            elif start is not None:
                end = start + timedelta(minutes=mins)

            # -------------------------------------------------
            # No start/end
            # Use created_at as END
            # -------------------------------------------------
            else:
                end = created_at
                start = created_at - timedelta(minutes=mins)

            # -------------------------------------------------
            # Shift filter
            # -------------------------------------------------
            # _get_filters() already calculates the selected shift
            # boundaries in start_n/end_n. Apply them here so every
            # report (especially downtime_statics) receives only events
            # belonging to the selected shift.
            # -------------------------------------------------
            # Production-day / Shift filter
            # -------------------------------------------------
            if f.get("shift") == "ALL":
                production_start = datetime.combine(from_date, time(8, 0))
                production_end = datetime.combine(
                    to_date + timedelta(days=1), time(8, 0)
                )
            else:
                production_start = f["start_n"]
                production_end = f["end_n"]

            if not (production_start <= start < production_end):
                continue
            # -------------------------------------------------
            # Hour Basic report time filter
            # -------------------------------------------------
            if f["report"] == "downtime_hour_basic":

                if not _in_time_window(
                    start,
                    f["from_time"],
                    f["to_time"],
                ):
                    continue

            # -------------------------------------------------
            # Add event
            # -------------------------------------------------
            events.append(
                {
                    "machine": machine,
                    "work_order": wo,
                    "employee": emp,
                    "reason": reason,
                    "minutes": mins,
                    "start": start,
                    "end": end,
                    "date": date_str,
                }
            )

    # ---------------------------------------------------------
    # Sort
    # ---------------------------------------------------------
    events.sort(
        key=lambda e: (
            e["date"],
            e["machine"],
            e["start"],
        )
    )

    return events


def _chart_statics(events: list[dict]) -> dict[str, Any]:
    """Build statics chart."""
    by_reason: dict[str, float] = defaultdict(float)
    by_emp: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))

    for ev in events:
        by_reason[ev["reason"]] += ev["minutes"]
        by_emp[ev["employee"]][ev["reason"]] += ev["minutes"]

    reason_sorted = sorted(by_reason.items(), key=lambda x: -x[1])
    total_mins = sum(by_reason.values())
    reason_cats = [k for k, _ in reason_sorted]
    reason_vals = [int(round(v)) for _, v in reason_sorted]
    reason_labels = [_fmt_hm(v) for v in reason_vals]

    emp_sorted = sorted(by_emp.items(), key=lambda x: -sum(x[1].values()))
    all_reasons = sorted({r for rs in by_emp.values() for r in rs})
    emp_cats = []
    for emp, reasons in emp_sorted:
        total = sum(reasons.values())
        emp_cats.append(f"{emp} {_fmt_hm(total)}")

    series = []
    for idx, reason in enumerate(all_reasons):
        series.append(
            {
                "name": reason,
                "color": REASON_COLORS[idx % len(REASON_COLORS)],
                "data": [
                    int(round(reasons.get(reason, 0))) for _, reasons in emp_sorted
                ],
                "labels": [
                    _fmt_hm(reasons.get(reason, 0)) if reasons.get(reason, 0) else ""
                    for _, reasons in emp_sorted
                ],
            }
        )

    return {
        "view": "statics",
        "total_label": _fmt_hm(total_mins),
        "total_minutes": int(round(total_mins)),
        "reason_chart": {
            "categories": reason_cats,
            "values": reason_vals,
            "labels": reason_labels,
            "x_title": "Work Orders",
            "y_title": "Duration (hrs:min)",
        },
        "employee_chart": {
            "categories": emp_cats,
            "series": series,
            "x_title": "Employee",
            "y_title": "Duration (hrs:min)",
        },
    }


def _chart_single_day(events: list[dict]) -> dict[str, Any]:
    """Build single day chart."""
    by_machine: dict[str, float] = defaultdict(float)
    for ev in events:
        by_machine[ev["machine"]] += ev["minutes"]

    ranked = sorted(by_machine.items(), key=lambda x: (-x[1], x[0].lower()))
    cats = [m for m, _ in ranked]
    vals = [int(round(v)) for _, v in ranked]
    labels = [_fmt_hm(v) for v in vals]
    total = sum(vals)

    return {
        "view": "chart",
        "total_label": _fmt_hrs_decimal(total),
        "total_minutes": total,
        "chart": {
            "categories": cats,
            "values": vals,
            "labels": labels,
            "x_title": "Machines",
            "y_title": "Duration (Minutes)",
        },
    }


def _table_rows(events: list[dict]) -> dict[str, Any]:
    """Build table rows."""
    headers = [
        "S.No",
        "Machine Name",
        "Work Order No",
        "Employee No",
        "Downtime Reason",
        "Start Time",
        "End Time",
        "Duration (HH:MM)",
    ]
    rows = []
    for idx, ev in enumerate(events, start=1):
        rows.append(
            [
                idx,
                ev["machine"],
                ev["work_order"],
                ev["employee"],
                ev["reason"],
                _fmt_ts(ev["start"]),
                _fmt_ts(ev["end"]),
                _fmt_hhmm(ev["minutes"]),
            ]
        )
    return {
        "view": "table",
        "headers": headers,
        "rows": rows,
        "count": len(rows),
    }


def _build_payload(db, f: dict) -> dict[str, Any]:
    events = _load_events(db, f)

    report = f["report"]
    title = REPORT_LABELS.get(report, report)

    if report == "downtime_statics":
        body = _chart_statics(events)
    elif report == "downtime_single_day":
        body = _chart_single_day(events)
    else:
        body = _table_rows(events)

    return {
        "ok": True,
        "title": title,
        "report": report,
        **body,
    }


@mongo_login_required
def downtime_reports_page(request):
    """Render the downtime reports page."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return redirect("signin")
    today = wo_utils.production_day(plant_code=plant_code).strftime("%Y-%m-%d")

    month_start = (
        wo_utils.production_day(plant_code=plant_code)
        .replace(day=1)
        .strftime("%Y-%m-%d")
    )
    shift_options = wo_utils.get_shift_options(plant_code)
    return render(
        request,
        "pressmachine/downtime_reports.html",
        {
            "default_from_date": month_start,
            "default_to_date": today,
            "shift_options": shift_options,
        },
    )


@mongo_login_required
@require_GET
def downtime_reports_api_filters(request):
    """API endpoint for downtime reports filters."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "No plant"}, status=401)

    db = get_db_connection_machine(plant_code)
    f = _get_filters(request)
    events = _load_events(
        db, {**f, "machine": "", "reason": "", "employee": "", "work_order": ""}
    )

    machines = sorted({e["machine"] for e in events if e["machine"] != "-"})
    reasons = sorted({e["reason"] for e in events})
    employees = sorted({e["employee"] for e in events if e["employee"] != "-"})
    work_orders = sorted({e["work_order"] for e in events if e["work_order"] != "-"})
    shift_options = wo_utils.get_shift_options(plant_code)

    return JsonResponse(
        {
            "machines": machines,
            "reasons": reasons,
            "employees": employees,
            "work_orders": work_orders,
            "shift_options": shift_options,
        }
    )


@mongo_login_required
@require_GET
def downtime_reports_api_data(request):
    """API endpoint for downtime reports data."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "No plant"}, status=401)

    db = get_db_connection_machine(plant_code)
    f = _get_filters(request)
    return JsonResponse(_build_payload(db, f))


def _excel_file(headers: list[str], rows: list[list], title: str) -> HttpResponse:
    """Build an .xlsx download response."""
    wb = Workbook()
    ws = wb.active
    ws.title = (title or "Report")[:31]
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(color="FFFFFF", bold=True)
    center = Alignment(horizontal="center", vertical="center")
    for col, heading in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col, value=heading)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center
    for row_idx, row in enumerate(rows, start=2):
        for col_idx, value in enumerate(row, start=1):
            cell = ws.cell(row=row_idx, column=col_idx, value=value)
            cell.alignment = center
    for col in ws.columns:
        max_len = max(len(str(cell.value or "")) for cell in col)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 2, 40)
    stream = io.BytesIO()
    wb.save(stream)
    stream.seek(0)
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in title)[:60]
    filename = f"downtime_{safe or 'report'}.xlsx"
    response = HttpResponse(
        stream.getvalue(),
        content_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@mongo_login_required
@require_GET
def downtime_reports_api_export(request):
    """Excel download for the active downtime chart or table."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "No plant"}, status=401)

    db = get_db_connection_machine(plant_code)
    f = _get_filters(request)
    payload = _build_payload(db, f)
    source = (request.GET.get("source") or "").strip().lower()
    title = payload.get("title") or "Downtime"

    headers = payload.get("headers") or []
    rows = payload.get("rows") or []

    if payload.get("view") == "statics":
        if source == "employee":
            emp_chart = payload.get("employee_chart") or {}
            cats = emp_chart.get("categories") or []
            series = emp_chart.get("series") or []
            headers = ["S.No", "Employee No", "Downtime Reason", "Duration (minutes)"]
            rows = []
            n = 1
            for i, emp in enumerate(cats):
                for ser in series:
                    mins = ser.get("data") or [0] * len(cats)
                    val = mins[i] if i < len(mins) else 0
                    if not val:
                        continue
                    rows.append([n, emp, ser.get("name") or "-", val])
                    n += 1
            title = "DownTime Statics Employee"
        else:
            rc = payload.get("reason_chart") or {}
            headers = ["S.No", "Reason", "Duration (minutes)"]
            rows = [
                [i + 1, rc["categories"][i], rc["values"][i]]
                for i in range(len(rc.get("categories") or []))
            ]
            title = "DownTime Statics Reason"
    elif payload.get("view") == "chart":
        ch = payload.get("chart") or {}
        headers = ["S.No", "Machine", "Duration (minutes)"]
        rows = [
            [i + 1, ch["categories"][i], ch["values"][i]]
            for i in range(len(ch.get("categories") or []))
        ]

    return _excel_file(headers, rows, title)
