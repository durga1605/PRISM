#!/usr/bin/env python
"""
Simple test to check if Excel file can be read.
Run this from your server after uploading the file.
"""
import os
import sys

# Add the project path
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

# Try to read the Excel file directly
print("Testing Excel file reading...")

# Check what files exist
print("\nFiles in current directory:")
for f in os.listdir(BASE_DIR):
    if f.endswith((".xls", ".xlsx")):
        print(f"  {f}")

# Try to find any .xls or .xlsx file
import glob

print("\nAll Excel files found:")
for f in glob.glob(os.path.join(BASE_DIR, "**/*.xls"), recursive=True):
    print(f"  {f}")
for f in glob.glob(os.path.join(BASE_DIR, "**/*.xlsx"), recursive=True):
    print(f"  {f}")

# Try importing pandas and xlrd
print("\n" + "=" * 50)
print("Testing library imports...")

try:
    import pandas as pd

    print(f"  pandas version: {pd.__version__}")
except ImportError as e:
    print(f"  pandas not available: {e}")

try:
    import xlrd

    print(f"  xlrd version: {xlrd.__VERSION__}")
except ImportError as e:
    print(f"  xlrd not available: {e}")

try:
    import openpyxl

    print(f"  openpyxl version: {openpyxl.__version__}")
except ImportError as e:
    print(f"  openpyxl not available: {e}")

# If we have an xls file, try to read it
xls_files = [f for f in os.listdir(BASE_DIR) if f.endswith(".xls")]
if xls_files:
    test_file = os.path.join(BASE_DIR, xls_files[0])
    print(f"\nTrying to read: {test_file}")

    try:
        # Try with xlrd
        df = pd.read_excel(test_file, engine="xlrd", header=None, nrows=5)
        print(f"\n  SUCCESS with xlrd!")
        print(f"  Shape: {df.shape}")
        print(f"\n  First few rows:")
        print(df)
    except Exception as e:
        print(f"  xlrd failed: {e}")

        # Try with openpyxl
        try:
            df = pd.read_excel(test_file, engine="openpyxl", header=None, nrows=5)
            print(f"\n  SUCCESS with openpyxl!")
            print(f"  Shape: {df.shape}")
            print(f"\n  First few rows:")
            print(df)
        except Exception as e2:
            print(f"  openpyxl also failed: {e2}")
else:
    print("\nNo .xls files found in current directory")
