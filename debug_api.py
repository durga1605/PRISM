"""Debug MTLink machine API part/cycle-time calls."""

import traceback
from datetime import datetime, timedelta, timezone

import requests
from django.conf import settings
from requests.auth import HTTPBasicAuth

from core.script_django_setup import READY
from core.views.machinedashboard import get_api_part_and_cycle_time


def debug_machine_api(machine):
    """Call and print MTLink API results for one machine."""
    if not READY:
        raise RuntimeError("Django is not configured")

    print(f"--- Debugging API for machine: {machine} ---")

    # Setup dates similar to the view
    IST = timezone(timedelta(hours=5, minutes=30))
    local_now = datetime.now(IST)
    start_date_obj = datetime.now(timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    print(f"Local Now (IST): {local_now}")
    print(f"Start Date (UTC): {start_date_obj}")

    # We'll also manually construct the URL to see it clearly
    api_url = (
        f"{settings.MTLINK_API_BASE_URL}/{machine}/monitorings/"
        f"PartsNum_path1_{machine}/logs"
    )
    api_url2 = (
        f"{settings.MTLINK_API_BASE_URL}/{machine}/monitorings/"
        f"PartCounter_{machine}/logs"
    )

    print(f"Target URL 1: {api_url}")
    print(f"Target URL 2: {api_url2}")

    params = {
        "start": start_date_obj.isoformat().replace("+00:00", "Z"),
        "end": (start_date_obj + timedelta(days=1)).isoformat().replace("+00:00", "Z"),
    }
    print(f"Params: {params}")

    print("\n--- Attempting get_api_part_and_cycle_time ---")
    try:
        result = get_api_part_and_cycle_time(
            machine, start_date_obj, IST, local_now, settings
        )
        print(f"Function Result: {result}")
    except Exception as e:
        print(f"Function raised exception: {e}")
        traceback.print_exc()

    print("\n--- Manual Request Test ---")
    for url in [api_url, api_url2]:
        print(f"Testing URL: {url}")
        try:
            response = requests.get(
                url,
                auth=HTTPBasicAuth(
                    settings.MTLINK_API_USERNAME,
                    settings.MTLINK_API_PASSWORD,
                ),
                params=params,
                timeout=settings.MTLINK_API_TIMEOUT,
            )
            print(f"Status Code: {response.status_code}")
            if response.status_code == 200:
                print("Response Body (first 500 chars):")
                print(response.text[:500])
            else:
                print(f"Response Error: {response.text[:500]}")
        except Exception as e:
            print(f"Manual Request failed: {e}")


if __name__ == "__main__":
    debug_machine_api("KM-TU-26")
