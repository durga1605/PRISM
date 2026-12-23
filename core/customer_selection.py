"""Mongo-backed active customer (cell) selection helpers."""

from core.mongo_connection import get_db_connection_machine

COLLECTION = "PMS_user_selected_customer"


def _user_key(request):
    return str(
        request.session.get("employee_code") or request.session.get("user_id") or ""
    ).strip()


def set_selected_customer_for_user(request, customer_name):
    plant_code = str(request.session.get("plant_code") or "").strip()
    user_key = _user_key(request)
    customer_name = str(customer_name or "").strip()
    if not plant_code or not user_key or not customer_name:
        return False

    db = get_db_connection_machine(plant_code)
    db[COLLECTION].update_one(
        {"plant_code": plant_code, "employee_code": user_key},
        {
            "$set": {
                "customer_name": customer_name,
                "employee_code": user_key,
                "plant_code": plant_code,
            }
        },
        upsert=True,
    )
    request.session["selected_customer_name"] = customer_name
    return True


def get_selected_customer_for_user(request):
    plant_code = str(request.session.get("plant_code") or "").strip()
    user_key = _user_key(request)
    if not plant_code or not user_key:
        return ""

    row = get_db_connection_machine(plant_code)[COLLECTION].find_one(
        {"plant_code": plant_code, "employee_code": user_key},
        {"_id": 0, "customer_name": 1},
    )
    return str((row or {}).get("customer_name") or "").strip()
