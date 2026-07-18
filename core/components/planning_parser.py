"""
Parser for Machine Planning Excel files.
Extracts: Machine Number, Planned Part No, Schedule Qty, Output/day, Dates, Total Qty
"""

import re
import traceback
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import pandas as pd

from core.utility.log import log_traceability


def find_planning_sheet(excel_file) -> Tuple[Optional[str], Optional[int]]:
    """
    Find the sheet with planning data and detect header row.
    Looks for columns like Machine, Part, Schedule, Output, Total, Date
    """
    # Keywords that indicate planning data
    keywords = ["machine", "part", "schedule", "output", "total", "date", "planned"]

    for sheet_name in excel_file.sheet_names:
        # Skip generic names
        if sheet_name.lower() in ["readme", "cover", "instructions", "note", "notes"]:
            continue

        try:
            df_raw = pd.read_excel(
                excel_file, sheet_name=sheet_name, header=None, nrows=15
            )
            if df_raw.empty:
                continue

            # Search for header row
            for row_idx in range(len(df_raw)):
                row_text = " ".join(
                    [
                        str(v).lower() if pd.notna(v) else ""
                        for v in df_raw.iloc[row_idx].values
                    ]
                )

                # Count matching keywords
                matches = sum(1 for kw in keywords if kw in row_text)
                if matches >= 2:  # At least 2 keywords found
                    print(
                        f"[DEBUG] Found planning sheet: '{sheet_name}' at row {row_idx}"
                    )
                    return sheet_name, row_idx

        except Exception as e:
            print(f"[DEBUG] Error checking sheet '{sheet_name}': {e}")
            continue

    # Fallback to first sheet
    if excel_file.sheet_names:
        return excel_file.sheet_names[0], 0
    return None, None


def parse_machine_planning_file(  # pylint: disable=too-many-branches,too-many-statements
    file_path: str, planning_month: str = None, planning_year: int = None
) -> Tuple[Optional[List[Dict]], Dict]:
    """
    Parse machine planning Excel file.

    Extracts:
    - Machine Number
    - Planned Part No
    - Schedule Qty
    - Output / day
    - Dates
    - Total Qty

    Returns data with structure:
    [
        {
            "Machine_Number": "MC-001",
            "Planned_Part_No": "ABC123",
            "Schedule_Qty": 1000,
            "Output_Per_Day": 100,
            "Total_Qty": 3000,
            "Dates": ["2026-03-01", "2026-03-02", ...]
        },
        ...
    ]
    """

    metadata = {
        "file_path": file_path,
        "status": "pending",
        "error": None,
        "detected_sheet": None,
        "header_row": None,
        "total_rows": 0,
        "valid_rows": 0,
    }

    # Extract month/year from filename
    if not planning_month or not planning_year:
        filename = file_path.split("/")[-1].split("\\")[-1]
        # Support both space and hyphen between month and year (e.g., "MARCH 2026", "MARCH-2026")
        match = re.search(r"([A-Za-z]+)\s*[-]?\s*(\d{4})", filename)
        if match:
            if not planning_month:
                planning_month = match.group(1).upper()
            if not planning_year:
                planning_year = int(match.group(2))

    if not planning_month:
        planning_month = datetime.now().strftime("%b").upper()
    if not planning_year:
        planning_year = datetime.now().year

    # Normalize month to 3-letter abbreviation
    month_abbrev = {
        "JANUARY": "JAN",
        "FEBRUARY": "FEB",
        "MARCH": "MAR",
        "APRIL": "APR",
        "MAY": "MAY",
        "JUNE": "JUN",
        "JULY": "JUL",
        "AUGUST": "AUG",
        "SEPTEMBER": "SEP",
        "OCTOBER": "OCT",
        "NOVEMBER": "NOV",
        "DECEMBER": "DEC",
    }
    planning_month = month_abbrev.get(
        planning_month.upper(),
        (
            planning_month.upper()[:3]
            if len(planning_month) > 3
            else planning_month.upper()
        ),
    )

    try:
        # Determine engine
        if file_path.lower().endswith(".xls") and not file_path.lower().endswith(
            ".xlsx"
        ):
            engine = "xlrd"
        else:
            engine = "openpyxl"

        print(f"[DEBUG MACHINE] Reading file: {file_path}")

        excel_file = pd.ExcelFile(file_path, engine=engine)
        print(f"[DEBUG MACHINE] Sheets: {excel_file.sheet_names}")

        # Find the sheet with planning data
        sheet_name, header_row = find_planning_sheet(excel_file)

        if sheet_name is None:
            metadata["error"] = "Could not find planning data sheet"
            return None, metadata

        print(
            f"[DEBUG MACHINE] Using sheet: '{sheet_name}', header at row: {header_row}"
        )
        metadata["detected_sheet"] = sheet_name
        metadata["header_row"] = header_row

        # Read the data
        df = pd.read_excel(excel_file, sheet_name=sheet_name, header=header_row)
        print(f"[DEBUG MACHINE] Data shape: {df.shape}")
        print(f"[DEBUG MACHINE] Columns: {df.columns.tolist()}")

        # Clean column names
        df.columns = (
            df.columns.astype(str).str.replace("\n", " ", regex=False).str.strip()
        )

        # Find column mappings
        col_map = {}
        for col in df.columns:
            col_lower = str(col).lower()

            # Machine Number
            if any(
                x in col_lower
                for x in ["machine", "mc no", "machine no", "machine number", "m/c"]
            ):
                col_map["machine"] = col
            # Planned Part No
            elif any(
                x in col_lower
                for x in ["part", "planned part", "part no", "material", "product"]
            ):
                col_map["part"] = col
            # Schedule Qty
            elif any(
                x in col_lower
                for x in [
                    "schedule qty",
                    "schedule",
                    "sch qty",
                    "target",
                    "planned qty",
                ]
            ):
                col_map["schedule"] = col
            # Output / day
            elif any(
                x in col_lower
                for x in ["output", "output/day", "output per", "per day", "daily"]
            ):
                col_map["output"] = col
            # Total Qty
            elif any(x in col_lower for x in ["total", "total qty", "total planned"]):
                col_map["total"] = col

        print(f"[DEBUG MACHINE] Column map: {col_map}")

        # Extract dates from columns (columns that look like dates: 01-Mar, 02-Mar, 1, 2, 3, etc.)
        date_cols = []
        date_pattern = re.compile(r"^\d{1,2}-[A-Za-z]{3}$|^\d{1,2}/\d{1,2}/\d{2,4}$")
        for col in df.columns:
            col_str = str(col).strip()
            # Check for date patterns like "01-Mar", "02-Mar"
            if date_pattern.match(col_str):
                date_cols.append(col)
            # Check for numeric columns (days of month: 1, 2, 3, ... 31)
            elif col_str.isdigit() and 1 <= int(col_str) <= 31:
                date_cols.append(col)

        print(f"[DEBUG MACHINE] Date columns found: {len(date_cols)}")

        # Parse the data
        parsed_data = []
        summary_row = None  # Store the SUM/total row separately

        month_map = {
            "JAN": 1,
            "FEB": 2,
            "MAR": 3,
            "APR": 4,
            "MAY": 5,
            "JUN": 6,
            "JUL": 7,
            "AUG": 8,
            "SEP": 9,
            "OCT": 10,
            "NOV": 11,
            "DEC": 12,
        }
        month_num = month_map.get(planning_month.upper(), 3)

        for idx, row in df.iterrows():
            # Get Machine Number
            machine_col = col_map.get("machine")
            machine = str(row.get(machine_col, "")).strip() if machine_col else ""

            # Get Total Qty to check if this is the summary row (last row with totals)
            total_col = col_map.get("total")
            try:
                total_qty_check = row.get(total_col, 0)
                if pd.notna(total_qty_check):
                    if isinstance(total_qty_check, str):
                        total_qty_check = int(total_qty_check.replace(",", "").strip())
                    else:
                        total_qty_check = int(total_qty_check)
                else:
                    total_qty_check = 0
            except Exception:
                log_traceability(
                    request=None,
                    level=2,
                    message=(
                        f"Error parsing total qty in row {idx + header_row + 1}: "
                        f"{traceback.format_exc()}"
                    ),
                )
                total_qty_check = 0

            # Check if this is the last row (summary/total row with no machine but has total)
            is_last_row = idx == len(df) - 1
            machine_lower = machine.lower() if machine else ""
            is_summary = (
                is_last_row
                and total_qty_check > 0
                and machine_lower in ["nan", "none", "", "NaN"]
            )

            # Skip empty rows (but capture summary row)
            if machine_lower in [
                "nan",
                "none",
                "",
                "NaN",
            ]:
                # If this is the last row with totals, capture it
                if is_summary and total_qty_check > 0:
                    pass  # Continue processing to capture summary
                else:
                    log_traceability(
                        request=None,
                        level=2,
                        message=f"Skipping empty row {idx + header_row + 1}",
                    )

            # Get Planned Part No
            part_col = col_map.get("part")
            part_no = str(row.get(part_col, "")).strip() if part_col else ""

            # Skip if no part number (but capture summary rows)
            if not is_summary and (
                not part_no or part_no.lower() in ["nan", "none", ""]
            ):
                log_traceability(
                    request=None,
                    level=2,
                    message=f"Skipping row {idx + header_row + 1} with no part number",
                )
                continue

            # Get Schedule Qty
            schedule_col = col_map.get("schedule")
            try:
                schedule_qty = row.get(schedule_col, 0)
                if pd.notna(schedule_qty):
                    if isinstance(schedule_qty, str):
                        schedule_qty = int(schedule_qty.replace(",", "").strip())
                    else:
                        schedule_qty = int(schedule_qty)
                else:
                    schedule_qty = 0
            except Exception:
                log_traceability(
                    request=None,
                    level=2,
                    message=(
                        f"Error parsing schedule qty in row {idx + header_row + 1}: "
                        f"{traceback.format_exc()}"
                    ),
                )
                schedule_qty = 0

            # Get Output / day
            output_col = col_map.get("output")
            try:
                output_day = row.get(output_col, 0)
                if pd.notna(output_day):
                    if isinstance(output_day, str):
                        output_day = int(output_day.replace(",", "").strip())
                    else:
                        output_day = int(output_day)
                else:
                    output_day = 0
            except Exception:
                log_traceability(
                    request=None,
                    level=2,
                    message=(
                        f"Error parsing output day in row {idx + header_row + 1}: "
                        f"{traceback.format_exc()}"
                    ),
                )
                output_day = 0

            # Get Total Qty
            total_col = col_map.get("total")
            try:
                total_qty = row.get(total_col, 0)
                if pd.notna(total_qty):
                    if isinstance(total_qty, str):
                        total_qty = int(total_qty.replace(",", "").strip())
                    else:
                        total_qty = int(total_qty)
                else:
                    total_qty = 0
            except Exception:
                log_traceability(
                    request=None,
                    level=2,
                    message=(
                        f"Error parsing total qty in row {idx + header_row + 1}: "
                        f"{traceback.format_exc()}"
                    ),
                )
                total_qty = 0

            # Extract date values if available
            dates_list = []
            date_values = (
                {}
            )  # Store date-specific values like {"17-Mar": 100, "18-Mar": 150}
            for date_col in date_cols:
                try:
                    val = row.get(date_col)
                    if pd.notna(val) and val > 0:
                        dates_list.append(str(date_col))
                        date_values[str(date_col)] = (
                            int(val) if isinstance(val, (int, float)) else 0
                        )
                except Exception:
                    log_traceability(
                        request=None,
                        level=2,
                        message=(
                            f"Error parsing date value in row {idx} for column "
                            f"{date_col}: {traceback.format_exc()}"
                        ),
                    )

            # Calculate correct Output_Per_Day from Date_Values if available
            # Otherwise, use the value from Excel column
            if date_values:
                # Get the actual daily value from Date_Values (use first date's value as reference)
                first_date_val = next(iter(date_values.values()), None)
                if first_date_val and first_date_val > 0:
                    output_day = first_date_val

            # If total_qty is 0, calculate from schedule_qty
            if total_qty == 0 and schedule_qty > 0:
                total_qty = schedule_qty

            # Skip rows with no valid data (but capture summary row)
            if not machine or (schedule_qty <= 0 and total_qty <= 0 and not is_summary):
                continue

            # For summary/total rows, store separately in metadata
            if is_summary:
                summary_row = {
                    "Total_Qty": total_qty,
                    "Date_Values": date_values,  # Contains daily totals
                }
                continue

            record = {
                "row_number": len(parsed_data) + 1,
                "planning_month": planning_month.upper(),
                "planning_year": str(planning_year),
                "Date": f"{planning_year}-{month_num:02d}-01",
                "Machine_Number": machine,
                "Planned_Part_No": part_no,
                "Schedule_Qty": schedule_qty,
                "Output_Per_Day": output_day,
                "Total_Qty": total_qty,
                "Dates": dates_list,
                "Date_Values": date_values,  # Dictionary of date-specific values
            }

            parsed_data.append(record)

        metadata["valid_rows"] = len(parsed_data)
        metadata["total_rows"] = len(df)
        metadata["status"] = "success"

        # Store summary row data (totals from Excel)
        if summary_row:
            metadata["summary_row"] = summary_row

        print(f"[DEBUG MACHINE] Successfully parsed {len(parsed_data)} rows")
        return parsed_data, metadata

    except Exception as e:
        metadata["error"] = str(e)
        metadata["status"] = "error"
        traceback.print_exc()
        return None, metadata
