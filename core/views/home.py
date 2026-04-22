# views.py
from django.shortcuts import render
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from core.mongo_connection import get_db_connection_machine


def plant_data_screen(request):
    return render(request, "Home/home.html")


def get_plant_data(request):
    plant_code = request.GET.get("plant_code") or request.session.get("plant_code")
    if not plant_code:
        return JsonResponse({"error": "No plant code provided"}, status=400)

    try:
        db = get_db_connection_machine(plant_code)
        collection = db["your_collection_name"]  # Replace with actual collection name
        data = list(collection.find({}, {"_id": 0}))
        return JsonResponse({"data": data})
    except Exception as e:
        return JsonResponse({"error": str(e)}, status=500)


@csrf_exempt
def set_plant_code(request):
    if request.method == "POST":
        plant_code = request.POST.get("plant_code")
        plant_name = (request.POST.get("plant_name") or "").strip()
        if plant_code:
            request.session["plant_code"] = plant_code
            if plant_name:
                request.session["plant_name"] = plant_name
            return JsonResponse({"success": True})
        else:
            return JsonResponse({"error": "No plant code provided"}, status=400)
    return JsonResponse({"error": "Invalid request method"}, status=405)
