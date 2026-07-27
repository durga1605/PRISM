"""
Robust Excel Parser for Production Planning Data.

This module provides utilities to parse Excel files containing production planning data
with flexible column matching and automatic header detection.

Features:
- Reads all sheets in the workbook
- Detects the correct sheet containing planning data
- Automatically detects header row (row 3 or 4)
- Handles flexible column name variations
- Supports both .xls and .xlsx files
"""

import re
import traceback
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from core.utility.log import log_traceability

# Column name variations mapping
# Maps canonical names to possible variations in Excel files
COLUMN_MAPPINGS = {
    "customer": [
        "customer",
        "customer name",
        "cust",
        "cust name",
        "customer_name",
        "customer name ",
        "customer  name",
    ],
    "project": [
        "project",
        "project name",
        "project_name",
        "proj",
        "proj name",
        "project ",
        "project  name",
    ],
    "material_no": [
        "material no",
        "material no.",
        "material number",
        "material_no",
        "material",
        "mat no",
        "mat.no",
        "part no",
        "part number",
        "material no ",
        "material no. ",
    ],
    "part_price": [
        "part price/pcs (new)",
        "part price",
        "price/pcs",
        "price per piece",
        "part price/pcs",
        "price/pcs (new)",
    ],
    "mktg_schedule": [
        "mktg schedule",
        "mktg schedule ",
        "marketing schedule",
        "mktg. schedule",
        "schedule",
        "mktg schedule (no's)",
        "mktg schedule (nos)",
        "marketing schedule (qty)",
    ],
    "production_commit": [
        "production commit (no's)",
        "production commit (nos)",
        "production commit",
        "production commit (no's) ",
        "prod commit",
        "production commit (no's)",
        "production commit (nos)",
        "planned production",
        "planned qty",
        "planning qty",
    ],
    "value_mktg": [
        "value (rs. in lakhs)",
        "value (rs.in lakhs)",
        "value rs in lakhs",
        "value",
        "value (lakhs)",
        "value (rs.)",
        "market value",
    ],
    "value_prod": [
        "value (rs. in lakhs).1",
        "value (rs. in lakhs) 1",
        "production value",
        "prod value",
        "value prod",
    ],
    "sl_no": [
        "sl.no",
        "sl.no.",
        "sl.no ",
        "sl no",
        "sl.no",
        "s.no",
        "s.no.",
        "s.no ",
        "serial no",
        "serial number",
    ],
}


def normalize_column_name(col: str) -> str:
    """
    Normalize column name for matching.

    Args:
        col: Raw column name from Excel

    Returns:
        Normalized lowercase column name with extra spaces removed
    """
    if pd.isna(col):
        return ""
    return str(col).lower().strip()


def find_matching_column(columns: List[str], canonical_name: str) -> Optional[str]:
    """
    Find a column that matches the canonical name using flexible matching.

    Args:
        columns: List of column names from Excel
        canonical_name: The canonical name to match against

    Returns:
        The actual column name from the Excel file that matches, or None
    """
    normalized_cols = {normalize_column_name(c): c for c in columns}

    # Get possible variations for this canonical name
    variations = COLUMN_MAPPINGS.get(canonical_name.lower(), [canonical_name.lower()])

    # First try exact match with variations
    for variation in variations:
        if variation in normalized_cols:
            return normalized_cols[variation]

    # Try partial match for more flexible matching
    for col_lower, original_col in normalized_cols.items():
        # Skip empty or very short columns
        if not col_lower or len(col_lower) < 3:
            continue

        # Check if variation is contained in the column name
        for variation in variations:
            if variation in col_lower or col_lower in variation:
                return original_col

    return None


def detect_header_row(
    df: pd.DataFrame, required_columns: List[str], search_rows: int = 5
) -> Tuple[int, pd.DataFrame]:
    """
    Automatically detect the header row in the DataFrame.

    The header row typically contains column names like Customer, Project, etc.
    It can be at row 3 (index 2) or row 4 (index 3) based on the Excel structure.

    Args:
        df: Raw DataFrame from Excel
        required_columns: List of canonical column names that should be in header
        search_rows: Number of rows to search for header (default 5)

    Returns:
        Tuple of (header_row_index, DataFrame with header set)
    """
    best_match_count = 0
    best_row_idx = 0

    for row_idx in range(min(search_rows, len(df))):
        row_values = [str(v).lower().strip() for v in df.iloc[row_idx].values]

        # Count how many required columns are found in this row
        match_count = 0
        for req_col in required_columns:
            variations = COLUMN_MAPPINGS.get(req_col.lower(), [req_col.lower()])
            for variation in variations:
                if any(variation in rv for rv in row_values):
                    match_count += 1
                    break

        if match_count > best_match_count:
            best_match_count = match_count
            best_row_idx = row_idx

    # If we found a good match, re-read with proper header
    if best_match_count >= 2:  # At least 2 required columns found
        return best_row_idx, df.iloc[best_match_count:].reset_index(drop=True)

    # Fallback: assume row 0 is header
    return 0, df


def detect_planning_sheet(
    excel_file: pd.ExcelFile, required_columns: List[str] = None
) -> Tuple[Optional[str], Optional[pd.DataFrame]]:
    """
    Detect which sheet contains the planning data.

    Args:
        excel_file: pd.ExcelFile object
        required_columns: List of canonical column names that should be present

    Returns:
        Tuple of (sheet_name, DataFrame) or (None, None) if not found
    """
    if required_columns is None:
        required_columns = ["customer", "project", "mktg_schedule"]

    for sheet_name in excel_file.sheet_names:
        # Skip empty or summary sheets
        if sheet_name.lower() in [
            "summary",
            "dashboard",
            "instructions",
            "template",
            "cover",
        ]:
            continue

        # Read sheet without header first to check raw content
        df_raw = pd.read_excel(excel_file, sheet_name=sheet_name, header=None, nrows=10)

        if df_raw.empty:
            continue

        # Check if any row contains the required columns
        found_columns = 0
        for _, row in df_raw.iterrows():
            row_str = " ".join([str(v).lower() for v in row.values if pd.notna(v)])

            for req_col in required_columns:
                variations = COLUMN_MAPPINGS.get(req_col.lower(), [req_col.lower()])
                if any(variation in row_str for variation in variations):
                    found_columns += 1
                    break

        # If we found at least 2 required columns, this is likely the planning sheet
        if found_columns >= 2:
            return sheet_name, None  # Return sheet name, will read properly later

    # Fallback: try each sheet with header detection
    for sheet_name in excel_file.sheet_names:
        try:
            df = pd.read_excel(excel_file, sheet_name=sheet_name, header=None, nrows=10)
            if not df.empty:
                return sheet_name, None
        except Exception:
            log_traceability(f"Error reading Excel file: {traceback.format_exc()}")

    return None, None


def read_excel_file(file_path: str) -> Tuple[Optional[pd.DataFrame], Dict[str, Any]]:
    """
    Read Excel file with automatic detection of format, sheet, and header.

    Args:
        file_path: Path to the Excel file (.xls or .xlsx)

    Returns:
        Tuple of (DataFrame, metadata_dict) or (None, error_info)
    """
    metadata = {
        "file_path": file_path,
        "sheets": [],
        "detected_sheet": None,
        "header_row": None,
        "columns_found": [],
        "error": None,
    }

    try:
        # Determine the engine based on file extension
        if file_path.lower().endswith(".xls") and not file_path.lower().endswith(
            ".xlsx"
        ):
            engine = "xlrd"
        else:
            engine = "openpyxl"

        # Read Excel file
        excel_file = pd.ExcelFile(file_path, engine=engine)
        metadata["sheets"] = excel_file.sheet_names

        # Detect the correct sheet
        sheet_name, _ = detect_planning_sheet(excel_file)

        if sheet_name is None:
            metadata["error"] = "Could not find planning data in any sheet"
            return None, metadata

        metadata["detected_sheet"] = sheet_name

        # Read with automatic header detection
        # First read raw to detect header
        df_raw = pd.read_excel(excel_file, sheet_name=sheet_name, header=None)

        # Detect header row
        required_cols = ["customer", "project", "mktg_schedule", "production_commit"]
        header_row, df = detect_header_row(df_raw, required_cols, search_rows=6)

        metadata["header_row"] = header_row

        # Clean column names
        df.columns = df.columns.astype(str).str.strip()

        # Find actual column mappings
        actual_columns = df.columns.tolist()
        column_map = {}

        for canonical in required_cols:
            matched = find_matching_column(actual_columns, canonical)
            if matched:
                column_map[canonical] = matched

        metadata["columns_found"] = list(column_map.keys())

        return df, metadata

    except Exception as e:
        metadata["error"] = str(e)
        return None, metadata


def parse_planning_data(
    df: pd.DataFrame, planning_month: str = None, planning_year: int = None
) -> List[Dict]:
    """
    Parse the planning data DataFrame into the required format.

    Args:
        df: DataFrame with planning data
        planning_month: Month abbreviation (e.g., 'JAN', 'FEB')
        planning_year: Year (e.g., 2026)

    Returns:
        List of dictionaries with parsed planning data
    """
    if df is None or df.empty:
        return []

    # Find column mappings
    columns = df.columns.tolist()

    customer_col = find_matching_column(columns, "customer")
    project_col = find_matching_column(columns, "project")
    mktg_schedule_col = find_matching_column(columns, "mktg_schedule")
    production_commit_col = find_matching_column(columns, "production_commit")

    # Also try alternative names
    if mktg_schedule_col is None:
        mktg_schedule_col = find_matching_column(columns, "schedule")
    if production_commit_col is None:
        production_commit_col = find_matching_column(columns, "planned qty")

    # If critical columns not found, return empty
    if not all([customer_col, project_col]):
        return []

    # Process each row
    processed_data = []
    row_counter = 1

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

    month_number = month_map.get(planning_month.upper() if planning_month else "", 1)
    year = planning_year if planning_year else 2026

    for _, row in df.iterrows():
        # Extract values
        customer = str(row.get(customer_col, "")).strip() if customer_col else ""
        project = str(row.get(project_col, "")).strip() if project_col else ""

        # Skip empty rows
        if not customer or customer.lower() in ["nan", "none", ""]:
            continue
        if not project or project.lower() in ["nan", "none", ""]:
            continue

        # Get scheduled qty (Mktg Schedule)
        scheduled_qty = 0
        if mktg_schedule_col:
            try:
                val = row.get(mktg_schedule_col, 0)
                if pd.notna(val):
                    # Handle string numbers with commas
                    if isinstance(val, str):
                        val = val.replace(",", "").strip()
                    scheduled_qty = int(float(val))
            except (ValueError, TypeError):
                scheduled_qty = 0

        # Get planned qty (Production Commit)
        planned_qty = 0
        if production_commit_col:
            try:
                val = row.get(production_commit_col, 0)
                if pd.notna(val):
                    if isinstance(val, str):
                        val = val.replace(",", "").strip()
                    planned_qty = int(float(val))
            except (ValueError, TypeError):
                planned_qty = 0

        # Skip rows with no valid quantity data
        if scheduled_qty <= 0 and planned_qty <= 0:
            continue

        # Create record in required format
        record = {
            "row_number": row_counter,
            "planning_month": planning_month.upper() if planning_month else "JAN",
            "planning_year": str(year),
            "Date": f"{year}-{month_number:02d}-01",
            "Customer": customer,
            "Project": project,
            "Scheduled_Qty": scheduled_qty,
            "planned_qty_per_day": planned_qty if planned_qty > 0 else scheduled_qty,
            "total_planned_qty": planned_qty if planned_qty > 0 else scheduled_qty,
        }

        processed_data.append(record)
        row_counter += 1

    return processed_data


def parse_planning_file(
    file_path: str, planning_month: str = None, planning_year: int = None
) -> Tuple[Optional[List[Dict]], Dict]:
    """
    Complete parser for production planning Excel files.

    This is the main entry point that handles all the parsing logic.

    Args:
        file_path: Path to the Excel file
        planning_month: Month abbreviation (e.g., 'JAN', 'FEB')
        planning_year: Year (e.g., 2026)

    Returns:
        Tuple of (parsed_data_list, metadata_dict)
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

    # Extract month/year from filename if not provided
    if not planning_month or not planning_year:
        filename = file_path.split("/")[-1].split("\\")[-1]
        # Support both space and hyphen between month and year (e.g., "MARCH 2026", "MARCH-2026")
        match = re.search(r"([A-Za-z]+)\s*[-]?\s*(\d{4})", filename)
        if match:
            if not planning_month:
                planning_month = match.group(1).upper()
            if not planning_year:
                planning_year = int(match.group(2))

    # Set defaults
    if not planning_month:
        planning_month = datetime.now().strftime("%b").upper()
    if not planning_year:
        planning_year = datetime.now().year

    # Read and parse the file
    df, read_metadata = read_excel_file(file_path)

    if read_metadata.get("error"):
        metadata["error"] = read_metadata["error"]
        metadata["status"] = "error"
        return None, metadata

    metadata["detected_sheet"] = read_metadata.get("detected_sheet")
    metadata["header_row"] = read_metadata.get("header_row")

    if df is None:
        metadata["error"] = "Failed to read Excel file"
        metadata["status"] = "error"
        return None, metadata

    metadata["total_rows"] = len(df)

    # Parse the data
    parsed_data = parse_planning_data(df, planning_month, planning_year)

    metadata["valid_rows"] = len(parsed_data)
    metadata["status"] = "success"

    return parsed_data, metadata


# Convenience function for quick testing
def quick_parse(file_path: str) -> Tuple[Optional[List[Dict]], str]:
    """
    Quick parsing function that returns data and status message.

    Args:
        file_path: Path to Excel file

    Returns:
        Tuple of (data_list, status_message)
    """
    data, metadata = parse_planning_file(file_path)

    if data is None:
        return [], f"Error: {metadata.get('error', 'Unknown error')}"

    return (
        data,
        (
            f"Success: {metadata.get('valid_rows', 0)} rows parsed from sheet "
            f"'{metadata.get('detected_sheet')}'"
        ),
    )
