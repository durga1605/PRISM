"""
Utility script for importing downtime reasons from Excel into MongoDB
Automatically detects header row and inserts ONLY Excel data
"""

from datetime import datetime
import pandas as pd
from pymongo import MongoClient

# Excel file path
excel_file_path = "downtimereasons.xlsx"  # <-- ensure correct path

# Step 1: Read Excel without headers
raw_df = pd.read_excel(excel_file_path, header=None)

# Drop fully empty rows and columns
raw_df.dropna(axis=0, how="all", inplace=True)
raw_df.dropna(axis=1, how="all", inplace=True)

print("🔍 Scanning Excel to detect header row...")

# Step 2: Detect header row
header_row_index = None
required_headers = {"code", "text_for_code", "codegroup"}

for idx, row in raw_df.iterrows():
    row_values = {str(cell).strip().lower() for cell in row if pd.notna(cell)}
    if required_headers.issubset(row_values):
        header_row_index = idx
        break

if header_row_index is None:
    raise ValueError(
        "❌ Header row not found. Required columns: code, text_for_code, codegroup"
    )

print(f"✅ Header row detected at row index: {header_row_index}")

# Step 3: Read Excel again using detected header
df = pd.read_excel(excel_file_path, header=header_row_index)

# Normalize column names
df.columns = df.columns.str.strip().str.lower()

print("📌 Detected columns:", df.columns.tolist())

# Step 4: Keep only required columns
df = df[["code", "text_for_code", "codegroup"]]

# Drop empty or invalid rows
df.dropna(subset=["code", "text_for_code", "codegroup"], inplace=True)

print(f"📊 Total valid rows found: {len(df)}")

# Step 5: MongoDB connection
client = MongoClient(
    "mongodb://otuser:0t123admin@10.100.5.4:27017/trace?authSource=admin"
)

db = client["trace"]
collection = db["PMS_unplannedreason"]

documents = []

for _, row in df.iterrows():
    documents.append(
        {
            "Client": 999,
            "Category": "D",
            "CodeGroup": str(row["codegroup"]).strip(),
            "Code": str(row["code"]).strip(),
            "Text_for_Code": str(row["text_for_code"]).strip(),
            "created_at": datetime.utcnow(),
        }
    )

# Step 6: Insert into MongoDB
if documents:
    result = collection.insert_many(documents)
    print(f"✅ Successfully inserted {len(result.inserted_ids)} records.")
else:
    print("⚠️ No valid downtime reasons found.")
