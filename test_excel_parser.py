#!/usr/bin/env python
"""
Test script to debug Excel parsing issues.
Run from the project root directory.
"""
import os
import sys

# Setup path
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

# Set Django settings
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "PMS.settings")

import django

django.setup()

# Now import the parser
from core.components.excel_parser import parse_planning_file

# Find the file
file_path = "Plan performance plan for MARCH-2026..xls"

print(f"Testing with file: {file_path}")
print("=" * 60)
print(f"File exists: {os.path.exists(file_path)}")

if os.path.exists(file_path):
    data, metadata = parse_planning_file(
        file_path, planning_month="MAR", planning_year=2026
    )

    print("\n=== METADATA ===")
    for key, value in metadata.items():
        print(f"  {key}: {value}")

    print(f"\n=== RESULT ===")
    print(f"Parsed {len(data) if data else 0} rows")

    if data:
        print("\nFirst 3 rows:")
        for row in data[:3]:
            print(f"  {row}")
else:
    print("\nSearching for .xls/.xlsx files:")
    for f in os.listdir(BASE_DIR):
        if f.endswith(".xls") or f.endswith(".xlsx"):
            print(f"  Found: {f}")
