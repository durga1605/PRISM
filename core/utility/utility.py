"""Utility script for importing unplanned reason data from Excel into MongoDB."""

import os
import pandas as pd
from pymongo import MongoClient

# Path to the Excel file
excel_path = r"D:\IT Repos\HopeUI\ui\unplannedreason.xls"

# Check if the file exists
if os.path.exists(excel_path):
    print(f"File found: {excel_path}")

    # Read Excel file using xlrd engine for .xls files
    df = pd.read_excel(excel_path, engine='xlrd')

    def clean_text(value):
        """Clean text columns by encoding/decoding as utf-8."""
        if isinstance(value, str):
            return value.encode("utf-8", "ignore").decode("utf-8")
        return value

    df = df.applymap(clean_text)

    # Connect to MongoDB and insert data
    client = MongoClient("mongodb://localhost:27017/")
    db = client["trace"]
    collection = db["PMS_unplannedreason"]

    # Convert DataFrame to a list of dictionaries and insert into MongoDB
    data = df.to_dict(orient='records')
    collection.insert_many(data)

    print("Data imported successfully!")
else:
    print(f"File not found: {excel_path}")
