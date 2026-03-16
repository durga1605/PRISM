#!/usr/bin/env python
"""
Test parsing with explicit file path.
Usage: python test_excel_path.py /path/to/your/file.xls
"""
import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

# Setup Django
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "PMS.settings")

import django

django.setup()

from core.components.excel_parser import parse_planning_file

# Get file path from command line or ask
if len(sys.argv) > 1:
    file_path = sys.argv[1]
else:
    # Common paths to check
    possible_paths = [
        "media/planning/",
        "/opt/devops/ProductionManagement/media/planning/",
        os.path.expanduser("~/media/planning/"),
    ]

    print("No file path provided.")
    print("Please provide the path to your uploaded Excel file.")
    print("Usage: python test_excel_path.py /path/to/file.xls")

    # List files in media/planning if it exists
    for path in possible_paths:
        if os.path.exists(path):
            print(f"\nFiles in {path}:")
            for f in os.listdir(path):
                print(f"  {f}")
    sys.exit(1)

print(f"Testing with: {file_path}")
print("=" * 60)

if not os.path.exists(file_path):
    print(f"ERROR: File not found: {file_path}")
    sys.exit(1)

data, metadata = parse_planning_file(
    file_path, planning_month="MAR", planning_year=2026
)

print("\n=== METADATA ===")
for key, value in metadata.items():
    print(f"  {key}: {value}")

print(f"\n=== RESULT ===")
if data:
    print(f"SUCCESS! Parsed {len(data)} rows")
    print("\nFirst 3 rows:")
    for row in data[:3]:
        print(f"  {row}")
else:
    print("FAILED - No data parsed")
