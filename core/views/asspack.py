from django.shortcuts import render, redirect
from django.contrib import messages
from django.http import JsonResponse
from datetime import datetime, time
from core.mongo_connection import get_db_connection_machine
from django.contrib import messages


def _packing_qr_key(value):
    """Return a hashable QR string from gen_label_qr or a scanned_codes entry."""
    if value is None:
        return None
    if isinstance(value, dict):
        for field in ("scanned_code", "qr", "code", "gen_label_qr", "barcode"):
            raw = value.get(field)
            if raw is not None:
                text = str(raw).strip()
                if text:
                    return text
        return None
    text = str(value).strip()
    return text or None


def _packing_iter_scanned_qrs(doc):
    for entry in doc.get("scanned_codes") or []:
        key = _packing_qr_key(entry)
        if key:
            yield key


def _packing_doc_has_scanned_qr(doc, qr_search):
    needle = (qr_search or "").strip()
    if not needle:
        return False
    return needle in set(_packing_iter_scanned_qrs(doc))


def _packing_build_qr_maps(docs):
    qr_map = {}
    parent_map = {}
    for doc in docs:
        parent = _packing_qr_key(doc.get("gen_label_qr"))
        if not parent:
            continue
        qr_map[parent] = doc
        for code in _packing_iter_scanned_qrs(doc):
            parent_map[code] = parent
    return qr_map, parent_map


def assemblyreport_filter(request):
    """AJAX filter"""
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request"}, status=400)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["assembly_process"]

    operator_id = request.POST.get("operator_id", "").strip()
    machine_id = request.POST.get("machine_id", "").strip()
    work_order = request.POST.get("work_order", "").strip()
    shift = request.POST.get("shift", "").strip()
    startdate = request.POST.get("startdate", "").strip()
    enddate = request.POST.get("enddate", "").strip()

    query = {}

    if operator_id:
        query["operator_id"] = operator_id
    if machine_id:
        query["machine_id"] = machine_id
    if work_order:
        query["work_order"] = work_order
    if shift:
        query["shift"] = shift

    date_filter = {}

    if startdate:
        sd = datetime.strptime(startdate, "%Y-%m-%d")
        date_filter["$gte"] = sd.replace(hour=0, minute=0, second=0)

    if enddate:
        ed = datetime.strptime(enddate, "%Y-%m-%d")
        date_filter["$lte"] = ed.replace(hour=23, minute=59, second=59)

    if not date_filter and not any([operator_id, machine_id, work_order, shift]):
        today = datetime.now().date()
        date_filter = {
            "$gte": datetime.combine(today, time(0, 0, 0)),
            "$lte": datetime.combine(today, time(23, 59, 59)),
        }

    if date_filter:
        query["createddate"] = date_filter

    data = list(collection.find(query, {"_id": 0}))
    for r in data:
        if isinstance(r.get("createddate"), datetime):
            r["createddate"] = r["createddate"].strftime("%Y-%m-%d")

    return JsonResponse({"report_data": data})


def asspack(request):
    """
    Initial page load – shows TODAY data
    Combines:
      - assembly_process
      - pre_packing
    """

    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Session expired. Please login again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)

    today = datetime.now().date()
    start_dt = datetime.combine(today, time(0, 0, 0))
    end_dt = datetime.combine(today, time(23, 59, 59))

    # ---------------- Assembly collection ----------------
    assembly_collection = db["assembly_process"]
    assembly_query = {
        "createddate": {
            "$gte": start_dt,
            "$lte": end_dt,
        }
    }

    assembly_data = list(assembly_collection.find(assembly_query, {"_id": 0}))
    # print(assembly_data, "rrrrrrrrrrrrrrrrrrrrr")

    for row in assembly_data:
        if isinstance(row.get("createddate"), datetime):
            row["createddate"] = row["createddate"].strftime("%Y-%m-%d")

    # ---------------- Pre-packing collection ----------------
    prepacking_collection = db["pre_packing"]
    prepacking_query = {
        "submitted_at": {
            "$gte": start_dt,
            "$lte": end_dt,
        }
    }

    prepacking_data = list(
        prepacking_collection.find(prepacking_query).sort("submitted_at", -1)
    )

    for doc in prepacking_data:
        if isinstance(doc.get("submitted_at"), datetime):
            doc["submitted_at"] = doc["submitted_at"].strftime("%d-%m-%Y %H:%M")

    # ---------------- Render single template ----------------
    return render(
        request,
        "PackingAssemblyreport/askpack.html",
        {
            "assembly_data": assembly_data,
            "prepacking_data": prepacking_data,
        },
    )


def prepackingreport_filter(request):
    """
    AJAX POST filter
    """
    if request.method != "POST":
        return JsonResponse({"error": "Invalid request"}, status=400)

    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["pre_packing"]

    operator_id = request.POST.get("operator_id", "").strip()
    machine_id = request.POST.get("machine_id", "").strip()
    part_qr = request.POST.get("part_qr", "").strip()
    process_name = request.POST.get("process_name", "").strip()
    startdate = request.POST.get("startdate", "").strip()
    starttime = request.POST.get("starttime", "").strip()
    enddate = request.POST.get("enddate", "").strip()
    endtime = request.POST.get("endtime", "").strip()

    query = {}

    if operator_id:
        query["operator_id"] = operator_id
    if machine_id:
        query["machine_id"] = machine_id
    if part_qr:
        query["qr_code"] = part_qr
    if process_name:
        query["process_name"] = process_name

    date_filter = {}
    try:
        start_dt = None
        end_dt = None

        if startdate:
            sd = datetime.strptime(startdate, "%Y-%m-%d").date()
            if starttime:
                st = datetime.strptime(starttime, "%H:%M").time()
            else:
                st = time(0, 0, 0)
            start_dt = datetime.combine(sd, st)

        if enddate:
            ed = datetime.strptime(enddate, "%Y-%m-%d").date()
            if endtime:
                et = datetime.strptime(endtime, "%H:%M").time()
            else:
                et = time(23, 59, 59)
            end_dt = datetime.combine(ed, et)

        if start_dt and end_dt:
            date_filter["$gte"] = start_dt
            date_filter["$lte"] = end_dt
        elif start_dt:
            date_filter["$gte"] = start_dt
        elif end_dt:
            date_filter["$lte"] = end_dt

    except ValueError:
        pass

    # ✅ Default → today
    if not date_filter and not any([operator_id, machine_id, part_qr, process_name]):
        today = datetime.now().date()
        date_filter = {
            "$gte": datetime.combine(today, time(0, 0, 0)),
            "$lte": datetime.combine(today, time(23, 59, 59)),
        }

    if date_filter:
        query["submitted_at"] = date_filter

    documents = list(collection.find(query, {"_id": 0}).sort("submitted_at", -1))

    for doc in documents:
        if isinstance(doc.get("submitted_at"), datetime):
            doc["submitted_at"] = doc["submitted_at"].strftime("%d-%m-%Y %H:%M")

    return JsonResponse({"documents": documents})


from datetime import datetime
from django.core.paginator import Paginator
from django.shortcuts import render, redirect
from django.contrib import messages
from django.utils.dateparse import parse_date
from django.utils import timezone
from core.mongo_connection import get_db_connection_machine


def packing_report_page(request):
    # --------------------------------------------------
    # Session check
    # --------------------------------------------------
    plant_code = request.session.get("plant_code")
    if not plant_code:
        messages.error(request, "Session expired. Please login again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)
    collection = db["Packing_Trace"]
    db_packing = ["packing"]
    weight = db["camera_inspection_tvs"]

    # --------------------------------------------------
    # Fetch raw data
    # --------------------------------------------------
    raw_docs = list(collection.find({}, {"_id": 0}))

    # --------------------------------------------------
    # Normalize datetime
    # --------------------------------------------------
    for doc in raw_docs:
        dt = doc.get("created_date") or doc.get("submitted_at")

        if isinstance(dt, dict) and "$date" in dt:
            try:
                doc["created_date"] = datetime.fromisoformat(
                    dt["$date"].replace("Z", "+00:00")
                )
            except Exception:
                doc["created_date"] = None

        elif isinstance(dt, str):
            try:
                doc["created_date"] = datetime.fromisoformat(dt)
            except Exception:
                doc["created_date"] = None

    # --------------------------------------------------
    # Read filters
    # --------------------------------------------------
    operator_id = request.POST.get("operator_id", "").strip()
    process_name = request.POST.get("process_name", "").strip()
    start_date = request.POST.get("start_date", "").strip()
    end_date = request.POST.get("end_date", "").strip()
    qr_search = request.POST.get("qr_search", "").strip()

    # --------------------------------------------------
    # Default date logic
    # --------------------------------------------------
    start_dt = None
    end_dt = None

    if request.method == "GET":
        today = timezone.localdate()
        start_dt = datetime.combine(today, datetime.min.time())
        end_dt = datetime.combine(today, datetime.max.time())
    else:
        if start_date:
            parsed = parse_date(start_date)
            if parsed:
                start_dt = datetime.combine(parsed, datetime.min.time())

        if end_date:
            parsed = parse_date(end_date)
            if parsed:
                end_dt = datetime.combine(parsed, datetime.max.time())

    # --------------------------------------------------
    # Base filter (WITHOUT QR)
    # --------------------------------------------------
    def base_match(doc):
        if operator_id and operator_id not in str(doc.get("operator_id", "")):
            return False

        if (
            process_name
            and process_name.lower() not in str(doc.get("process_name", "")).lower()
        ):
            return False

        created = doc.get("created_date")
        if created:
            if start_dt and created < start_dt:
                return False
            if end_dt and created > end_dt:
                return False

        return True

    filtered_docs = [doc for doc in raw_docs if base_match(doc)]

    # --------------------------------------------------
    # Sort latest first
    # --------------------------------------------------
    filtered_docs.sort(
        key=lambda x: x.get("created_date") or datetime.min,
        reverse=True,
    )

    # --------------------------------------------------
    # Build QR maps
    # --------------------------------------------------
    qr_map, parent_map = _packing_build_qr_maps(filtered_docs)

    # --------------------------------------------------
    # QR SEARCH (BOX → ALL COVERS → ALL ITEMS)
    # --------------------------------------------------
    if qr_search:
        included_qrs = set()

        # Collect all descendants (Box → Cover → Item)
        def collect_descendants(qr):
            included_qrs.add(qr)
            doc = qr_map.get(qr)
            if not doc:
                return
            for child_qr in _packing_iter_scanned_qrs(doc):
                if child_qr not in included_qrs:
                    collect_descendants(child_qr)

        # Case 1: Box or Cover QR search
        if qr_search in qr_map:
            collect_descendants(qr_search)

            # Also include parents (for safety)
            current = parent_map.get(qr_search)
            while current:
                included_qrs.add(current)
                current = parent_map.get(current)

        # Case 2: Item QR search
        for doc in filtered_docs:
            if _packing_doc_has_scanned_qr(doc, qr_search):
                current = _packing_qr_key(doc.get("gen_label_qr"))
                while current:
                    included_qrs.add(current)
                    current = parent_map.get(current)

        # Reduce dataset
        filtered_docs = [
            doc
            for doc in filtered_docs
            if _packing_qr_key(doc.get("gen_label_qr")) in included_qrs
        ]

        qr_map, parent_map = _packing_build_qr_maps(filtered_docs)

    # --------------------------------------------------
    # Recursive tree builder
    # --------------------------------------------------
    def build_tree(doc):
        children = []
        for code in _packing_iter_scanned_qrs(doc):
            child = qr_map.get(code)
            if child:
                children.append(build_tree(child))

        children.sort(
            key=lambda d: d.get("created_date") or datetime.min,
            reverse=True,
        )

        doc["children"] = children
        return doc

    # --------------------------------------------------
    # Identify root QRs
    # --------------------------------------------------
    all_gen = set(qr_map.keys())
    all_scanned = set()
    for d in filtered_docs:
        all_scanned.update(_packing_iter_scanned_qrs(d))

    root_qrs = all_gen - all_scanned

    # --------------------------------------------------
    # Build nested structure
    # --------------------------------------------------
    nested_docs = [build_tree(qr_map[qr]) for qr in root_qrs]

    nested_docs.sort(
        key=lambda d: d.get("created_date") or datetime.min,
        reverse=True,
    )

    # --------------------------------------------------
    # Pagination
    # --------------------------------------------------
    page_number = request.GET.get("page", 1)
    paginator = Paginator(nested_docs, 10)
    page_obj = paginator.get_page(page_number)

    # --------------------------------------------------
    # Render
    # --------------------------------------------------
    return render(
        request,
        "PackingAssemblyreport/packing.html",
        {
            "nested_docs": page_obj.object_list,
            "filters": {
                "operator_id": operator_id,
                "process_name": process_name,
                "start_date": start_date,
                "end_date": end_date,
                "qr_search": qr_search,
            },
        },
    )


# -------------------------- AJAX filter --------------------------
from django.views.decorators.http import require_POST


@require_POST
def packing_report_filter(request):
    """AJAX POST filter for packing report (returns JSON)."""
    plant_code = request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "Session expired"}, status=401)

    db = get_db_connection_machine(plant_code)
    collection = db["Packing_Trace"]

    # Fetch raw data and normalize datetimes (same as page logic)
    raw_docs = list(collection.find({}, {"_id": 0}))

    for doc in raw_docs:
        dt = doc.get("created_date") or doc.get("submitted_at")

        if isinstance(dt, dict) and "$date" in dt:
            try:
                doc["created_date"] = datetime.fromisoformat(
                    dt["$date"].replace("Z", "+00:00")
                )
            except Exception:
                doc["created_date"] = None

        elif isinstance(dt, str):
            try:
                doc["created_date"] = datetime.fromisoformat(dt)
            except Exception:
                doc["created_date"] = None

    operator_id = request.POST.get("operator_id", "").strip()
    process_name = request.POST.get("process_name", "").strip()
    start_date = request.POST.get("start_date", "").strip()
    end_date = request.POST.get("end_date", "").strip()
    qr_search = request.POST.get("qr_search", "").strip()

    # Parse dates
    start_dt = None
    end_dt = None
    from django.utils.dateparse import parse_date

    if start_date:
        parsed = parse_date(start_date)
        if parsed:
            start_dt = datetime.combine(parsed, datetime.min.time())
    if end_date:
        parsed = parse_date(end_date)
        if parsed:
            end_dt = datetime.combine(parsed, datetime.max.time())

    # Default to today's data when no filters are provided (matches page behavior)
    if (
        start_dt is None
        and end_dt is None
        and not any([operator_id, process_name, qr_search])
    ):
        today = timezone.localdate()
        start_dt = datetime.combine(today, datetime.min.time())
        end_dt = datetime.combine(today, datetime.max.time())

    # Base filter
    def base_match(doc):
        if operator_id and operator_id not in str(doc.get("operator_id", "")):
            return False

        if (
            process_name
            and process_name.lower() not in str(doc.get("process_name", "")).lower()
        ):
            return False

        created = doc.get("created_date")
        if created:
            if start_dt and created < start_dt:
                return False
            if end_dt and created > end_dt:
                return False

        return True

    filtered_docs = [doc for doc in raw_docs if base_match(doc)]

    # Sort
    filtered_docs.sort(
        key=lambda x: x.get("created_date") or datetime.min, reverse=True
    )

    # Build QR maps
    qr_map, parent_map = _packing_build_qr_maps(filtered_docs)

    # QR search
    if qr_search:
        included_qrs = set()

        def collect_descendants(qr):
            included_qrs.add(qr)
            doc = qr_map.get(qr)
            if not doc:
                return
            for child_qr in _packing_iter_scanned_qrs(doc):
                if child_qr not in included_qrs:
                    collect_descendants(child_qr)

        if qr_search in qr_map:
            collect_descendants(qr_search)
            current = parent_map.get(qr_search)
            while current:
                included_qrs.add(current)
                current = parent_map.get(current)

        for doc in filtered_docs:
            if _packing_doc_has_scanned_qr(doc, qr_search):
                current = _packing_qr_key(doc.get("gen_label_qr"))
                while current:
                    included_qrs.add(current)
                    current = parent_map.get(current)

        filtered_docs = [
            doc
            for doc in filtered_docs
            if _packing_qr_key(doc.get("gen_label_qr")) in included_qrs
        ]
        qr_map, parent_map = _packing_build_qr_maps(filtered_docs)

    # Recursive build
    def build_tree(doc):
        children = []
        for code in _packing_iter_scanned_qrs(doc):
            child = qr_map.get(code)
            if child:
                children.append(build_tree(child))

        children.sort(key=lambda d: d.get("created_date") or datetime.min, reverse=True)
        node = {
            "gen_label_qr": doc.get("gen_label_qr"),
            "packing_type": doc.get("packing_type"),
            "process_name": doc.get("process_name"),
            "operator_id": doc.get("operator_id"),
            "created_date": doc.get("created_date"),
            "scanned_codes": doc.get("scanned_codes", []),
            "children": children,
        }
        return node

    all_gen = set(qr_map.keys())
    all_scanned = set()
    for d in filtered_docs:
        all_scanned.update(_packing_iter_scanned_qrs(d))

    root_qrs = all_gen - all_scanned
    nested_docs = [build_tree(qr_map[qr]) for qr in root_qrs]

    nested_docs.sort(key=lambda d: d.get("created_date") or datetime.min, reverse=True)

    # Convert datetimes to strings
    def format_node(node):
        out = {
            "gen_label_qr": node.get("gen_label_qr"),
            "packing_type": node.get("packing_type"),
            "process_name": node.get("process_name"),
            "operator_id": node.get("operator_id"),
            "created_date": (
                node.get("created_date").strftime("%d-%m-%Y %H:%M")
                if node.get("created_date")
                else ""
            ),
            "scanned_codes": node.get("scanned_codes", []),
            "children": [format_node(c) for c in node.get("children", [])],
        }
        return out

    formatted = [format_node(n) for n in nested_docs]

    return JsonResponse({"nested_docs": formatted})
