"""Package/module `core.views.devicestatus`."""

import platform
import subprocess
from concurrent.futures import ThreadPoolExecutor

from django.shortcuts import render, redirect
from django.views.decorators.csrf import csrf_protect
from django.contrib import messages
from django.contrib.auth import logout

from core.mongo_connection import get_db_connection_machine
from core.utils import log_event
from core.views.mainviews import mongo_login_required


# ---------------------------------------------------
# Ping device
# ---------------------------------------------------
def check_device_online(device):
    """Check Device Online."""
    is_windows = platform.system().lower() == "windows"
    param = "-n" if is_windows else "-c"

    try:
        result = subprocess.run(
            ["ping", param, "1", device["hostname"]],
            capture_output=True,
            text=True,
            timeout=3,
        )

        output = result.stdout.lower()

        if "unreachable" in output or "timed out" in output or "100% loss" in output:
            device["status"] = "Offline"
        else:
            device["status"] = "Online"

    except Exception:
        device["status"] = "Offline"

    return device


# ---------------------------------------------------
# Device List Page
# ---------------------------------------------------


def DeviceList(request):

    """Devicelist."""
    plant_code = request.session.get("plant_code")
    role_id = request.session.get("role_id")

    if not plant_code or not role_id:
        messages.error(request, "Your session has expired. Please log in again.")
        return redirect("signin")

    db = get_db_connection_machine(plant_code)

    devices_col = db["device_configs"]
    plants_col = db["sapplant"]

    plants = list(plants_col.find({}, {"_id": 0}))

    # Allowed roles
    if role_id in ["2", "6"]:

        # Admin → all plants
        if role_id == "2":
            devices = list(devices_col.find({}, {"_id": 0}))
        else:
            # Normal user → own plant only (SAP PLANT CODE)
            devices = list(devices_col.find({"plant": plant_code}, {"_id": 0}))

        with ThreadPoolExecutor(max_workers=10) as executor:
            devices = list(executor.map(check_device_online, devices))

        return render(
            request,
            "Devicestatus/devicestatus.html",
            {
                "devices": devices,
                "plants": plants,
            },
        )

    log_event(request, 1, "Unauthorized Role")
    logout(request)
    return redirect("signin")


# ---------------------------------------------------
# Add Device
# ---------------------------------------------------
@mongo_login_required
@csrf_protect
def add_device(request):

    """Add Device."""
    if request.method == "POST":
        plant_code = request.session.get("plant_code")
        role_id = request.session.get("role_id")

        if not plant_code or role_id not in ["2", "6"]:
            messages.error(request, "Unauthorized access.")
            return redirect("signin")

        db = get_db_connection_machine(plant_code)
        devices_col = db["device_configs"]

        hostname = request.POST.get("hostname")

        # Prevent duplicate hostnames
        if devices_col.find_one({"hostname": hostname}):
            messages.error(request, "Device already exists.")
            return redirect("devicelist")

        data = {
            "plant": request.POST.get("SelectPlant"),  # SAP PLANT CODE
            "hostname": hostname,
            "device_name": request.POST.get("device_name"),
            "username": request.POST.get("username"),
            "password": request.POST.get("password"),
            "command": request.POST.get("command"),
            "status": "Unknown",
        }

        devices_col.insert_one(data)

        log_event(request, 1, f"Device added: {hostname}")
        messages.success(request, "Device added successfully.")

    return redirect("devicelist")
