"""Package/module `core.components.excel_parser`."""

import re
import pandas as pd
import numpy as np
from typing import Dict, List, Optional, Tuple, Any

from tomlkit import datetime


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
        "customer:",
        "customers",
        "customer  ",
    ],
    "project": [
        "project",
        "project name",
        "project_name",
        "proj",
        "proj name",
        "project ",
        "project  name",
        "project:",
        "projects",
        "product",
        "part name",
        "part description",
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
        "mktg",
        "scheduled qty",
        "scheduled qty (no's)",
        "scheduled quantity",
        "mktg schedule (no's) ",
        "marketing schedule ",
        "mktg schedule (nos) ",
        "mktg schedule (no's)",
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
        "production commit (no's)",
        "production",
        "planned qty per day",
        "planned qty/day",
        "production commit  (no's)",
        "production commit   (no's)",
        "production commit\n(no's)",
    ],
    "value_mktg": [
        "value (rs. in lakhs)",
        "value (rs.in lakhs)",
        "value rs in lakhs",
        "value",
        "value (lakhs)",
        "value (rs.)",
        "market value",
        "value rs.",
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
        "no.",
        "no ",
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
    # Remove newlines, carriage returns, and other special characters
    return (
        str(col)
        .replace("\n", " ")
        .replace("\r", " ")
        .replace("\t", " ")
        .lower()
        .strip()
    )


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
    df: pd.DataFrame, required_columns: List[str], search_rows: int = 10
) -> Tuple[int, pd.DataFrame]:
    """
    Automatically detect the header row in the DataFrame.

    The header row typically contains column names like Customer, Project, etc.
    It can be at row 3 (index 2) or row 4 (index 3) based on the Excel structure.

    Args:
        df: Raw DataFrame from Excel
        required_columns: List of canonical column names that should be in header
        search_rows: Number of rows to search for header (default 10)

    Returns:
        Tuple of (header_row_index, DataFrame with header set)
    """
    if df.empty:
        return 0, df

    best_match_row = 0
    best_match_count = 0
    best_row_idx = 0

    # Get column names as strings
    for row_idx in range(min(search_rows, len(df))):
        row_values = [
            str(v).lower().strip() for v in df.iloc[row_idx].values if pd.notna(v)
        ]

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

    # Return the index to use as header (don't slice the dataframe here)
    if best_match_count >= 1:  # At least 1 required column found
        return best_row_idx, df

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

    # First, try to find sheet by looking for required columns in any row
    for sheet_name in excel_file.sheet_names:
        # Skip very generic names that are unlikely to contain data
        if sheet_name.lower() in ["readme", "cover", "instructions", "note", "notes"]:
            continue

        try:
            # Read sheet without header first to check raw content
            df_raw = pd.read_excel(
                excel_file, sheet_name=sheet_name, header=None, nrows=15
            )

            if df_raw.empty:
                continue

            # Convert all values to strings and search for keywords
            all_text = ""
            for _, row in df_raw.iterrows():
                row_text = " ".join([str(v).lower() for v in row.values if pd.notna(v)])
                all_text += row_text + " "

            # Check if this sheet contains planning-related keywords
            keywords = [
                "customer",
                "project",
                "mktg",
                "schedule",
                "production",
                "commit",
            ]
            keyword_count = sum(1 for kw in keywords if kw in all_text)

            # If we found at least 2 keywords, this is likely the planning sheet
            if keyword_count >= 2:
                return sheet_name, None

        except Exception as e:
            continue

    # Fallback: return the first sheet that has data
    for sheet_name in excel_file.sheet_names:
        try:
            df = pd.read_excel(excel_file, sheet_name=sheet_name, header=None, nrows=5)
            if not df.empty and df.shape[1] > 3:
                return sheet_name, None
        except:
            continue

    # Last resort: return first sheet
    if excel_file.sheet_names:
        return excel_file.sheet_names[0], None

    return None, None


def read_excel_file(file_path: str) -> Tuple[Optional[pd.DataFrame], Dict[str, Any]]:
    """
    Read Excel file with automatic detection of format, sheet, and header.
    Also reads the Week Commit sheet for dates.

    Args:
        file_path: Path to the Excel file (.xls or .xlsx)

    Returns:
        Tuple of (DataFrame, metadata_dict) or (None, error_info)
    """
    metadata = {
        "file_path": file_path,
        "sheets": [],
        "detected_sheet": None,
        "week_commit_sheet": None,
        "header_row": None,
        "columns_found": [],
        "dates": [],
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

        print(f"[DEBUG] Reading file: {file_path}")
        print(f"[DEBUG] Using engine: {engine}")

        # Read Excel file
        excel_file = pd.ExcelFile(file_path, engine=engine)
        metadata["sheets"] = excel_file.sheet_names
        print(f"[DEBUG] Found sheets: {excel_file.sheet_names}")

        # First, try to find the Week Commit sheet for dates
        week_commit_sheet = None
        for sheet in excel_file.sheet_names:
            if "week" in sheet.lower() and "commit" in sheet.lower():
                week_commit_sheet = sheet
                break

        dates = []
        if week_commit_sheet:
            print(f"[DEBUG] Found Week Commit sheet: {week_commit_sheet}")
            metadata["week_commit_sheet"] = week_commit_sheet

            # Read Week Commit sheet to get dates
            try:
                df_week = pd.read_excel(
                    excel_file, sheet_name=week_commit_sheet, header=None
                )
                print(f"[DEBUG] Week Commit sheet shape: {df_week.shape}")

                # Try to find date columns - look for rows containing date-like values
                for row_idx in range(min(15, len(df_week))):
                    row_values = df_week.iloc[row_idx].tolist()
                    # Look for datetime values or date strings
                    date_cols = []
                    for col_idx, val in enumerate(row_values):
                        if pd.notna(val):
                            # Check if it's a date - use hasattr instead of isinstance
                            try:
                                if hasattr(val, "year"):  # datetime-like object
                                    date_cols.append(col_idx)
                                else:
                                    # Try to parse as date
                                    parsed = pd.to_datetime(val)
                                    if pd.notna(parsed):
                                        date_cols.append(col_idx)
                            except:
                                pass

                    if len(date_cols) >= 3:  # At least 3 dates found
                        # Extract dates from this row
                        dates = []
                        for col_idx in date_cols:
                            val = row_values[col_idx]
                            try:
                                if hasattr(val, "year"):
                                    dates.append(val)
                                else:
                                    parsed = pd.to_datetime(val)
                                    if pd.notna(parsed):
                                        dates.append(parsed)
                            except:
                                pass
                        print(
                            f"[DEBUG] Found {len(dates)} dates in row {row_idx}: {dates[:3]}"
                        )
                        break

                # If no dates found with row search, try column search
                if not dates:
                    print("[DEBUG] Trying column search for dates...")
                    # Try each column to find one with mostly date values
                    for col in df_week.columns[:10]:  # Check first 10 columns
                        col_values = df_week[col].dropna().tolist()
                        if not col_values:
                            continue
                        # Check if most values can be parsed as dates
                        valid_dates = []
                        for val in col_values[:15]:  # Check first 15 values
                            try:
                                parsed = pd.to_datetime(val)
                                if pd.notna(parsed):
                                    valid_dates.append(parsed)
                            except:
                                pass
                        if len(valid_dates) >= 5:  # At least 5 dates found
                            dates = valid_dates
                            print(f"[DEBUG] Found {len(dates)} dates in column {col}")
                            break

            except Exception as e:
                print(f"[DEBUG] Error reading Week Commit sheet: {e}")

        metadata["dates"] = dates

        # Check the Week Commit sheet first - it has more columns including "Total planned qty"
        week_commit_sheet = None
        for sheet in excel_file.sheet_names:
            if "week" in sheet.lower() and "commit" in sheet.lower():
                week_commit_sheet = sheet
                break

        # Check if Week Commit has the Total planned qty column
        if week_commit_sheet:
            df_week_check = pd.read_excel(
                excel_file, sheet_name=week_commit_sheet, header=None, nrows=10
            )
            print(f"[DEBUG] Week Commit sheet has {df_week_check.shape[1]} columns")

            # Look for "total" and "planned" in the header row
            header_row = None
            for row_idx in range(min(10, len(df_week_check))):
                row_vals = [
                    str(v).lower() if pd.notna(v) else ""
                    for v in df_week_check.iloc[row_idx].values
                ]
                if any("total" in v and "planned" in v for v in row_vals):
                    header_row = row_idx
                    break

            if header_row is not None:
                # Use Week Commit sheet - it has the Total planned qty column!
                sheet_name = week_commit_sheet
                print(f"[DEBUG] Using Week Commit sheet for Total planned qty")

        # If not found in Week Commit, detect the planning sheet
        if sheet_name is None or sheet_name == "":
            sheet_name, _ = detect_planning_sheet(excel_file)

        print(f"[DEBUG] Detected sheet: {sheet_name}")

        if sheet_name is None:
            metadata["error"] = "Could not find planning data in any sheet"
            return None, metadata

        metadata["detected_sheet"] = sheet_name

        # First, check the Week Commit sheet for more columns (it has 47 columns)
        # The Sales plan sheet may not have all columns visible
        week_commit_sheet = None
        for sheet in excel_file.sheet_names:
            if "week" in sheet.lower() and "commit" in sheet.lower():
                week_commit_sheet = sheet
                break

        # Check if Week Commit has more columns with the data we need
        if week_commit_sheet:
            df_week_header = pd.read_excel(
                excel_file, sheet_name=week_commit_sheet, header=None, nrows=5
            )
            print(f"[DEBUG] Week Commit sheet columns: {df_week_header.shape[1]}")

            # Check if Week Commit has the Total planned qty column
            week_cols = (
                df_week_header.iloc[4].tolist() if len(df_week_header) > 4 else []
            )
            print(
                f"[DEBUG] Week Commit header row (row 4): {[c for c in week_cols if pd.notna(c)]}"
            )

        # Read with automatic header detection
        # First read raw to detect header
        df_raw = pd.read_excel(excel_file, sheet_name=sheet_name, header=None)
        print(f"[DEBUG] Raw data shape: {df_raw.shape}")
        print(f"[DEBUG] First few rows:\n{df_raw.head()}")

        # Detect header row
        required_cols = ["customer", "project", "mktg_schedule", "production_commit"]
        header_row, df = detect_header_row(df_raw, required_cols, search_rows=10)

        print(f"[DEBUG] Header row detected at index: {header_row}")

        # Re-read the Excel file with the correct header row
        # Use usecols=None to read ALL columns including "Total planned qty"
        # First, determine the max columns by reading without header
        df_all = pd.read_excel(excel_file, sheet_name=sheet_name, header=None, nrows=5)
        max_cols = df_all.shape[1]
        print(f"[DEBUG] Total columns in Excel: {max_cols}")

        # Now read with header and all columns
        df = pd.read_excel(
            excel_file,
            sheet_name=sheet_name,
            header=header_row,
            usecols=range(max_cols),
        )
        print(f"[DEBUG] Data after setting header - shape: {df.shape}")
        print(f"[DEBUG] All columns: {df.columns.tolist()}")  # Show ALL columns
        print(f"[DEBUG] Columns: {df.columns.tolist()[:10]}")  # Show first 10 columns

        # Store header row in metadata
        metadata["header_row"] = header_row

        # Clean column names - remove newlines and other special characters
        df.columns = (
            df.columns.astype(str)
            .str.replace("\n", " ", regex=False)
            .str.replace("\r", " ", regex=False)
            .str.strip()
        )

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
    df: pd.DataFrame,
    planning_month: str = None,
    planning_year: int = None,
    dates: List = None,
) -> List[Dict]:
    """
    Parse the planning data DataFrame into the required format.

    Returns only unique Customer-Project combinations with monthly totals:
    - Customer
    - Project
    - Mktg Schedule (Scheduled Qty)
    - Total planned qty

    Args:
        df: DataFrame with planning data
        planning_month: Month abbreviation (e.g., 'JAN', 'FEB')
        planning_year: Year (e.g., 2026)
        dates: List of dates from Week Commit sheet (ignored - we only want monthly totals)

    Returns:
        List of dictionaries with parsed planning data
    """
    if df is None or df.empty:
        return []
    # Fill merged customer cells

    # Get column names
    columns = df.columns.tolist()
    print(f"[DEBUG] Columns in DataFrame: {columns}")

    # Try to find column mappings
    customer_col = None
    project_col = None
    mktg_schedule_col = None
    production_commit_col = None
    total_planned_qty_col = None

    # Find columns using matching
    customer_col = find_matching_column(columns, "customer")
    project_col = find_matching_column(columns, "project")
    mktg_schedule_col = find_matching_column(columns, "mktg_schedule")
    production_commit_col = find_matching_column(columns, "production_commit")

    # Also try to find Total planned qty column directly
    # NOTE: In this Excel format, "Production Commit (No's)" IS the Total Planned Qty
    # So we'll use production_commit_col as the source for Total Planned Qty
    # If there's a separate "Total planned qty" column, use that instead
    for col in columns:
        col_lower = re.sub(r"\s+", " ", str(col).lower()).strip()

        # Check for various patterns
        if (
            ("total" in col_lower and "planned" in col_lower)
            or ("total" in col_lower and "plan" in col_lower)
            or ("planned" in col_lower and "qty" in col_lower and "total" in col_lower)
        ):
            total_planned_qty_col = col
            print(f"[DEBUG] Found Total Planned Qty column: {col}")
            break
    else:
        # If no separate Total planned qty column, use Production Commit as Total Planned Qty
        total_planned_qty_col = production_commit_col
        print(
            f"[DEBUG] Using Production Commit as Total Planned Qty: {total_planned_qty_col}"
        )

    print(f"[DEBUG] Detected Total Planned Qty column: {total_planned_qty_col}")
    print(f"[DEBUG] Column mapping:")
    print(f"  customer_col: {customer_col}")
    print(f"  project_col: {project_col}")
    print(f"  mktg_schedule_col: {mktg_schedule_col}")
    print(f"  production_commit_col: {production_commit_col}")
    print(f"  total_planned_qty_col: {total_planned_qty_col}")

    # Strategy 2: If not found, try partial match on all columns
    if not customer_col or not project_col:
        for col in columns:
            col_lower = str(col).lower().strip()
            if not customer_col and ("customer" in col_lower or "cust" in col_lower):
                if "name" in col_lower or col_lower == "customer":
                    customer_col = col
            if not project_col and ("project" in col_lower or "proj" in col_lower):
                if "name" in col_lower or col_lower == "project":
                    project_col = col
            if not mktg_schedule_col and (
                "mktg" in col_lower or "schedule" in col_lower
            ):
                mktg_schedule_col = col
            if not production_commit_col and (
                "production" in col_lower
                or "commit" in col_lower
                or "planned" in col_lower
            ):
                production_commit_col = col

    # Strategy 3: Use first two text columns as customer/project if still not found
    if not customer_col or not project_col:
        text_cols = []
        for col in columns:
            col_lower = str(col).lower().strip()
            # Skip columns that look like numbers or are very short
            if col_lower and len(col_lower) > 2 and not col_lower.isdigit():
                # Skip columns that are clearly not customer/project
                skip_words = [
                    "sl.no",
                    "sl no",
                    "s.no",
                    "serial",
                    "no.",
                    "no ",
                    "material",
                    "part",
                    "price",
                    "value",
                    "date",
                ]
                if not any(sw in col_lower for sw in skip_words):
                    text_cols.append(col)

        if len(text_cols) >= 2 and not customer_col:
            customer_col = text_cols[0]
        if len(text_cols) >= 2 and not project_col:
            project_col = text_cols[1]

    print(f"[DEBUG] Column mapping - customer: {customer_col}, project: {project_col}")
    print(
        f"[DEBUG] Column mapping - mktg_schedule: {mktg_schedule_col}, production_commit: {production_commit_col}"
    )

    if customer_col:
        df[customer_col] = df[customer_col].ffill()
    # If we still don't have customer and project, we can't proceed
    if not customer_col or not project_col:
        # Return empty but don't fail silently - log the issue
        print("[DEBUG] Failed to find customer/project columns - returning empty")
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

        if not project or project.lower() in ["nan", "none", ""]:
            continue

        # Skip rows that look like headers or totals
        if customer.lower() in ["customer", "total", "grand total", "summary"]:
            continue
        if project.lower() in ["project", "total", "grand total"]:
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

        # Get Total planned qty from the column if available
        total_planned_qty_val = 0
        if total_planned_qty_col:
            try:
                val = row.get(total_planned_qty_col, 0)
                if pd.notna(val):
                    if isinstance(val, str):
                        val = val.replace(",", "").strip()
                    total_planned_qty_val = int(float(val))
            except (ValueError, TypeError):
                total_planned_qty_val = 0

        # Use Total planned qty if available, otherwise fall back to Production Commit
        final_planned_qty = total_planned_qty_val

        # Create record with monthly totals - NO daily dates
        record = {
            "row_number": row_counter,
            "planning_month": planning_month.upper() if planning_month else "JAN",
            "planning_year": str(year),
            "Date": f"{year}-{month_number:02d}-01",
            "Customer": customer,
            "Project": project,
            "Scheduled_Qty": scheduled_qty,
            "Planned_Qty": final_planned_qty,
            # Legacy field names for compatibility
            "Mktg Schedule": scheduled_qty,
            "Production Commit": planned_qty if planned_qty > 0 else scheduled_qty,
            "Total Planned Qty": total_planned_qty_val,
            "planned_qty_per_day": planned_qty if planned_qty > 0 else scheduled_qty,
            "total_planned_qty": final_planned_qty,
        }
        processed_data.append(record)
        row_counter += 1

    print(f"[DEBUG] Successfully parsed {len(processed_data)} rows")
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
    import re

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
        match = re.search(r"([A-Za-z]+)-(\d{4})", filename)
        if match:
            if not planning_month:
                planning_month = match.group(1).upper()
            if not planning_year:
                planning_year = int(match.group(2))

    # Set defaults
    if not planning_month:
        from datetime import datetime

        planning_month = datetime.now().strftime("%b").upper()
    if not planning_year:
        from datetime import datetime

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

    # Get dates from metadata
    dates = read_metadata.get("dates", [])
    print(f"[DEBUG] Dates from Week Commit: {dates[:5] if dates else 'No dates found'}")

    # Parse the data
    parsed_data = parse_planning_data(df, planning_month, planning_year, dates)

    metadata["valid_rows"] = len(parsed_data)
    metadata["status"] = "success"

    return parsed_data, metadata


# Robust parser for production planning Excel files
def find_sheet_with_columns(
    excel_file: pd.ExcelFile, required_columns: List[str]
) -> Tuple[Optional[str], Optional[int]]:
    """
    Find the sheet and header row that contains the required columns.

    Args:
        excel_file: pd.ExcelFile object
        required_columns: List of canonical column names to find

    Returns:
        Tuple of (sheet_name, header_row_index) or (None, None)
    """
    # Expanded column mappings for flexible matching
    all_column_mappings = {
        "customer": [
            "customer",
            "customer name",
            "cust",
            "cust name",
            "customer_name",
            "customers",
            "customer:",
        ],
        "project": [
            "project",
            "project name",
            "proj",
            "proj name",
            "project_name",
            "product",
            "part name",
            "part description",
        ],
        "mktg_schedule": [
            "mktg schedule",
            "marketing schedule",
            "mktg",
            "schedule",
            "scheduled qty",
            "scheduled quantity",
            "mktg schedule (no's)",
            "marketing schedule (qty)",
        ],
        "total_planned_qty": [
            "total planned qty",
            "total planned quantity",
            "total plan qty",
            "total planned",
            "total plan",
            "production commit",
            "prod commit",
            "planned qty",
            "planned quantity",
            "planned production",
            "production commit (no's)",
            "production commit (nos)",
        ],
    }

    # Canonical names we're looking for
    target_columns = ["customer", "project", "mktg_schedule", "total_planned_qty"]

    for sheet_name in excel_file.sheet_names:
        # Skip very generic names
        if sheet_name.lower() in [
            "readme",
            "cover",
            "instructions",
            "note",
            "notes",
            "sheet1",
        ]:
            continue

        try:
            # Read first 15 rows without header to search for column names
            df_raw = pd.read_excel(
                excel_file, sheet_name=sheet_name, header=None, nrows=15
            )

            if df_raw.empty:
                continue

            # Search each row for the required columns
            for row_idx in range(len(df_raw)):
                row_values = [
                    str(v).lower().strip() if pd.notna(v) else ""
                    for v in df_raw.iloc[row_idx].values
                ]

                found_columns = {}
                missing_columns = list(target_columns)

                # Check each column in this row
                for col_idx, row_val in enumerate(row_values):
                    for target in target_columns:
                        if target not in found_columns:
                            variations = all_column_mappings.get(target, [target])
                            for variation in variations:
                                if variation in row_val or row_val in variation:
                                    found_columns[target] = col_idx
                                    if target in missing_columns:
                                        missing_columns.remove(target)
                                    break

                # If we found at least 3 of the 4 required columns, this is likely the header
                if len(found_columns) >= 3:
                    print(
                        f"[DEBUG] Found required columns in sheet '{sheet_name}' at row {row_idx}: {found_columns}"
                    )
                    return sheet_name, row_idx

        except Exception as e:
            print(f"[DEBUG] Error checking sheet '{sheet_name}': {e}")
            continue

    return None, None


def parse_planning_file_robust(
    file_path: str, planning_month: str = None, planning_year: int = None
) -> Tuple[Optional[List[Dict]], Dict]:
    """
    Robust parser for production planning Excel files.

    This parser:
    - Scans ALL sheets to find the one with required columns
    - Automatically detects header row
    - Handles merged cells
    - Returns only Customer, Project, Mktg Schedule, Total Planned Qty

    Args:
        file_path: Path to the Excel file
        planning_month: Month abbreviation (e.g., 'JAN', 'FEB')
        planning_year: Year (e.g., 2026)

    Returns:
        Tuple of (parsed_data_list, metadata_dict)
    """
    from datetime import datetime
    import re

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
        match = re.search(r"([A-Za-z]+)-(\\d{4})", filename)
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

    try:
        # Determine the engine based on file extension
        if file_path.lower().endswith(".xls") and not file_path.lower().endswith(
            ".xlsx"
        ):
            engine = "xlrd"
        else:
            engine = "openpyxl"

        print(f"[DEBUG ROBUST] Reading file: {file_path}")

        # Read Excel file
        excel_file = pd.ExcelFile(file_path, engine=engine)
        print(f"[DEBUG ROBUST] Found sheets: {excel_file.sheet_names}")

        # Find sheet with required columns
        sheet_name, header_row = find_sheet_with_columns(
            excel_file, ["customer", "project"]
        )

        if sheet_name is None:
            metadata["error"] = (
                "Could not find sheet with required columns (Customer, Project, Mktg Schedule, Total Planned Qty)"
            )
            metadata["status"] = "error"
            return None, metadata

        print(
            f"[DEBUG ROBUST] Using sheet: '{sheet_name}', header at row: {header_row}"
        )
        metadata["detected_sheet"] = sheet_name
        metadata["header_row"] = header_row

        # Read the sheet with the detected header
        df = pd.read_excel(excel_file, sheet_name=sheet_name, header=header_row)

        # Handle merged cells - forward fill Customer column
        if "Customer" in df.columns:
            df["Customer"] = df["Customer"].ffill()

        print(f"[DEBUG ROBUST] Data shape: {df.shape}")
        print(f"[DEBUG ROBUST] Columns: {df.columns.tolist()}")

        # Find column mappings with flexible matching
        column_map = {}
        all_mappings = {
            "customer": ["customer", "cust", "customer name"],
            "project": ["project", "proj", "part name", "product"],
            "mktg_schedule": [
                "mktg schedule",
                "marketing schedule",
                "scheduled qty",
                "schedule",
            ],
            "total_planned_qty": [
                "total planned qty",
                "total planned",
                "production commit",
                "planned qty",
            ],
        }

        for col in df.columns:
            col_lower = str(col).lower().replace("\\n", " ").replace("\\r", " ").strip()
            for canonical, variations in all_mappings.items():
                if canonical not in column_map:
                    for var in variations:
                        if var in col_lower or col_lower in var:
                            column_map[canonical] = col
                            break

        print(f"[DEBUG ROBUST] Column map: {column_map}")

        # Extract the data
        customer_col = column_map.get("customer")
        project_col = column_map.get("project")
        mktg_col = column_map.get("mktg_schedule")
        planned_col = column_map.get("total_planned_qty")

        if not all([customer_col, project_col, mktg_col, planned_col]):
            metadata["error"] = (
                f"Could not find all required columns. Found: {column_map}"
            )
            metadata["status"] = "error"
            return None, metadata

        # Parse the data
        parsed_data = []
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
        month_number = month_map.get(planning_month.upper(), 1)

        for idx, row in df.iterrows():
            customer = str(row.get(customer_col, "")).strip()
            project = str(row.get(project_col, "")).strip()

            # Skip empty or header-like rows
            if not customer or customer.lower() in [
                "nan",
                "none",
                "",
                "customer",
                "project",
            ]:
                continue
            if not project or project.lower() in ["nan", "none", "", "project"]:
                continue

            # Get scheduled qty
            try:
                mktg_val = row.get(mktg_col, 0)
                if pd.notna(mktg_val):
                    if isinstance(mktg_val, str):
                        mktg_val = mktg_val.replace(",", "").strip()
                    scheduled_qty = int(float(mktg_val))
                else:
                    scheduled_qty = 0
            except:
                scheduled_qty = 0

            # Get planned qty
            try:
                planned_val = row.get(planned_col, 0)
                if pd.notna(planned_val):
                    if isinstance(planned_val, str):
                        planned_val = planned_val.replace(",", "").strip()
                    planned_qty = int(float(planned_val))
                else:
                    planned_qty = 0
            except:
                planned_qty = 0

            # Skip rows with no valid data
            if scheduled_qty <= 0 and planned_qty <= 0:
                continue

            # Use planned qty as Total Planned Qty, fallback to scheduled if not available
            final_planned_qty = planned_qty if planned_qty > 0 else scheduled_qty

            record = {
                "row_number": len(parsed_data) + 1,
                "planning_month": planning_month.upper(),
                "planning_year": str(planning_year),
                "Date": f"{planning_year}-{month_number:02d}-01",
                "Customer": customer,
                "Project": project,
                "Mktg Schedule": scheduled_qty,
                "Total Planned Qty": final_planned_qty,
            }
            parsed_data.append(record)

        metadata["valid_rows"] = len(parsed_data)
        metadata["total_rows"] = len(df)
        metadata["status"] = "success"

        print(f"[DEBUG ROBUST] Successfully parsed {len(parsed_data)} rows")
        return parsed_data, metadata

    except Exception as e:
        metadata["error"] = str(e)
        metadata["status"] = "error"
        import traceback

        traceback.print_exc()
        return None, metadata


# Convenience function for quick testing - now uses robust parser
def quick_parse(
    file_path: str, planning_month: str = None, planning_year: int = None
) -> Tuple[Optional[List[Dict]], str]:
    """
    Quick parsing function that returns data and status message.
    Uses the robust parser that auto-detects sheets and columns.

    Args:
        file_path: Path to Excel file
        planning_month: Optional month (e.g., 'JAN', 'FEB')
        planning_year: Optional year (e.g., 2026)

    Returns:
        Tuple of (data_list, status_message)
    """
    data, metadata = parse_planning_file_robust(
        file_path, planning_month, planning_year
    )

    if data is None:
        return [], f"Error: {metadata.get('error', 'Unknown error')}"

    return (
        data,
        f"Success: {metadata.get('valid_rows', 0)} rows parsed from sheet '{metadata.get('detected_sheet')}'",
    )


def get_clean_datatable_data(parsed_data: List[Dict]) -> List[Dict]:
    """
    Convert parsed planning data to clean format for DataTable display.

    Returns only the essential columns (as per user requirement):
    - Customer
    - Project
    - Mktg Schedule
    - Total Planned Qty

    Args:
        parsed_data: List of parsed planning records

    Returns:
        Clean list of dictionaries for DataTable
    """
    clean_data = []

    for record in parsed_data:
        clean_record = {
            "Customer": record.get("Customer", ""),
            "Project": record.get("Project", ""),
            "Mktg Schedule": record.get("Scheduled_Qty", 0),
            "Total Planned Qty": record.get(
                "Total Planned Qty", record.get("Planned_Qty", 0)
            ),
        }
        clean_data.append(clean_record)

    return clean_data
