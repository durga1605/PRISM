"""Package/module `core.views.revtracereport`."""

from django.shortcuts import render

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required


@mongo_login_required
def reverse_traceability_view(request):
    """Reverse Traceability View."""
    context = {}
    plant_code = request.session.get("plant_code")

    if not plant_code:
        context["error"] = "Plant code not found in session"
        return render(request, "Reversetraceability/revtracereport.html", context)

    db = get_db_connection_machine(plant_code)

    packing_col = db["Packing_Trace"]
    pre_packing_col = db["pre_packing"]
    assembly_col = db["assembly_process"]
    pcb_trace_col = db["PCB_Trace"]

    if request.method == "POST":
        qr_input = request.POST.get("qr", "").strip()

        if not qr_input:
            context["error"] = "Please enter a QR code"
            return render(request, "Reversetraceability/revtracereport.html", context)

        trace_results = []

        # ---------- PACKING LEVEL ----------
        packing_doc = packing_col.find_one({"gen_label_qr": qr_input})

        if packing_doc:
            scanned_codes = packing_doc.get("scanned_codes", [])

            for code in scanned_codes:
                trace = process_traceability_recursive(
                    code,
                    pre_packing_col,
                    assembly_col,
                    pcb_trace_col,
                    packing_col,
                )
                if trace:
                    trace_results.append(trace)

            context.update(
                {
                    "qr": qr_input,
                    "gen_label_qr": qr_input,
                    "scanned_codes": scanned_codes,
                    "traceability": trace_results,
                }
            )

        else:
            # ---------- DIRECT TRACE ----------
            trace = process_traceability_recursive(
                qr_input,
                pre_packing_col,
                assembly_col,
                pcb_trace_col,
                packing_col,
            )

            if trace:
                context.update(
                    {
                        "qr": qr_input,
                        "gen_label_qr": qr_input,
                        "scanned_codes": [qr_input],
                        "traceability": [trace],
                    }
                )
            else:
                context["error"] = f"No data found for QR : {qr_input}"

    return render(request, "Reversetraceability/revtracereport.html", context)


def process_traceability_recursive(  # pylint: disable=too-many-arguments
    code, pre_packing_col, assembly_col, pcb_trace_col, packing_col, visited_codes=None
):
    """Process Traceability Recursive."""
    if visited_codes is None:
        visited_codes = set()

    if code in visited_codes:
        return None

    visited_codes.add(code)

    result = {
        "scanned_code": code,
        "operator_id": None,
        "machine_id": None,
        "prepacking_operator_id": None,
        "prepacking_machine_id": None,
        "assembly_operator_id": None,
        "assembly_machine_id": None,
        "pre_packing_subprocess_data": None,
        "assembly_matches": [],
        "pcb_matches": [],
    }

    # ---------- PCB TRACE ----------
    pcb_docs = pcb_trace_col.find({"work_order": code, "flag": {"$in": [0, 1]}})

    for doc in pcb_docs:
        doc.pop("_id", None)
        doc.pop("rejection_details", None)
        result["pcb_matches"].append(doc)

    # ---------- ASSEMBLY ----------
    assembly_doc = assembly_col.find_one({"work_order": code})
    if assembly_doc:
        result["assembly_operator_id"] = assembly_doc.get("operator_id")
        result["assembly_machine_id"] = assembly_doc.get("machine_id")

        result["operator_id"] = result["operator_id"] or assembly_doc.get("operator_id")
        result["machine_id"] = result["machine_id"] or assembly_doc.get("machine_id")

        asm_entry = {
            "work_order": code,
            "process_name": assembly_doc.get("process_name"),
            "operator_id": assembly_doc.get("operator_id"),
            "machine_id": assembly_doc.get("machine_id"),
            "subprocess_data": assembly_doc.get("subprocess_data", {}),
        }

        result["assembly_matches"].append(asm_entry)

        for sub_wo in assembly_doc.get("subprocess_data", {}).values():
            child = process_traceability_recursive(
                sub_wo,
                pre_packing_col,
                assembly_col,
                pcb_trace_col,
                packing_col,
                visited_codes.copy(),
            )
            if child:
                result["pcb_matches"].extend(child.get("pcb_matches") or [])
                result["assembly_matches"].extend(child.get("assembly_matches") or [])

    # ---------- PRE-PACKING ----------
    pre_doc = pre_packing_col.find_one({"qr_code": code})
    if pre_doc:
        result["prepacking_operator_id"] = pre_doc.get("operator_id")
        result["prepacking_machine_id"] = pre_doc.get("machine_id")

        result["operator_id"] = result["operator_id"] or pre_doc.get("operator_id")
        result["machine_id"] = result["machine_id"] or pre_doc.get("machine_id")

        result["pre_packing_subprocess_data"] = pre_doc.get("subprocess_data")

        for wo in pre_doc.get("subprocess_data", {}).values():
            child = process_traceability_recursive(
                wo,
                pre_packing_col,
                assembly_col,
                pcb_trace_col,
                packing_col,
                visited_codes.copy(),
            )
            if child:
                result["pcb_matches"].extend(child.get("pcb_matches") or [])
                result["assembly_matches"].extend(child.get("assembly_matches") or [])

    # ---------- PACKING ----------
    packing_doc = packing_col.find_one({"gen_label_qr": code})
    if packing_doc:
        result["operator_id"] = result["operator_id"] or packing_doc.get("operator_id")
        result["machine_id"] = result["machine_id"] or packing_doc.get("machine_id")

        for scanned in packing_doc.get("scanned_codes", []):
            child = process_traceability_recursive(
                scanned,
                pre_packing_col,
                assembly_col,
                pcb_trace_col,
                packing_col,
                visited_codes.copy(),
            )
            if child:
                result["pcb_matches"].extend(child.get("pcb_matches") or [])
                result["assembly_matches"].extend(child.get("assembly_matches") or [])
                if child.get("pre_packing_subprocess_data"):
                    result["pre_packing_subprocess_data"] = child[
                        "pre_packing_subprocess_data"
                    ]

    # ---------- CLEANUP ----------
    result["pcb_matches"] = result["pcb_matches"] or None
    result["assembly_matches"] = result["assembly_matches"] or None

    if (
        result["pcb_matches"]
        or result["assembly_matches"]
        or result["pre_packing_subprocess_data"]
    ):
        return result

    return None
