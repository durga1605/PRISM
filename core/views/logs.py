import logging
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from bson.errors import InvalidId
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_GET
from pymongo import ASCENDING, DESCENDING

from core.mongo_connection import get_db_connection_machine
from core.views.mainviews import mongo_login_required

LOG_COLLECTION = "PMS_logs"
PAGE_SIZES = (10, 25, 50, 100)
LEVEL_VALUES = {
    "INFO": (0, "INFO", "info"),
    "WARNING": (2, "WARNING", "warning", "WARN"),
    "ERROR": (3, "ERROR", "error"),
    "DEBUG": (4, "DEBUG", "debug"),
}
logger = logging.getLogger(__name__)
IST = timezone(timedelta(hours=5, minutes=30))


def _session_plant(request):
    plant_code = str(request.session.get("plant_code") or "").strip()
    if not plant_code:
        return None, redirect("plant_data_screen")
    return plant_code, None


def _timestamp_field(collection):
    document = collection.find_one(
        {
            "$or": [
                {"timestamp": {"$exists": True}},
                {"created_at": {"$exists": True}},
                {"datetime": {"$exists": True}},
            ]
        },
        {"timestamp": 1, "created_at": 1, "datetime": 1, "_id": 0},
    )
    if document:
        for field in ("timestamp", "created_at", "datetime"):
            if field in document:
                return field
    return "timestamp"


def _parse_date(value, end=False):
    value = str(value or "").strip()
    if not value:
        return None
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        return "invalid"
    if end:
        parsed += timedelta(days=1)
    return parsed.replace(tzinfo=IST)


def _level_filter(level):
    level = str(level or "ALL").strip().upper()
    if level not in LEVEL_VALUES:
        return None
    values = LEVEL_VALUES[level]
    return {
        "$or": [
            {field: {"$in": list(values)}}
            for field in ("level", "log_level", "severity")
        ]
    }


def _build_filter(request, timestamp_field):
    query = {}
    date_from = _parse_date(request.GET.get("date_from"))
    date_to = _parse_date(request.GET.get("date_to"), end=True)
    if date_from == "invalid" or date_to == "invalid":
        raise ValueError("Invalid date parameter")
    if date_from or date_to:
        date_query = {}
        if date_from:
            date_query["$gte"] = date_from
        if date_to:
            date_query["$lt"] = date_to
        query[timestamp_field] = date_query

    level = str(request.GET.get("level") or "ALL").strip().upper()
    if level != "ALL":
        level_query = _level_filter(level)
        if level_query is None:
            raise ValueError("Invalid log level")
        query.update(level_query)

    module = str(request.GET.get("module") or "").strip()
    if module:
        query["$and"] = [
            {
                "$or": [
                    {"module": module},
                    {"component": module},
                    {"logger": module},
                    {"service": module},
                ]
            }
        ]

    search = str(request.GET.get("search") or "").strip()
    if search:
        import re

        pattern = re.escape(search)
        query["$and"] = query.get("$and", []) + [
            {
                "$or": [
                    {field: {"$regex": pattern, "$options": "i"}}
                    for field in (
                        "message",
                        "msg",
                        "description",
                        "error",
                        "exception",
                        "module",
                        "component",
                        "logger",
                        "service",
                        "username",
                        "user",
                        "name",
                        "employee_code",
                        "ip",
                    )
                ]
            }
        ]
    return query


def _available_modules(collection):
    modules = set()
    for field in ("module", "component", "logger", "service"):
        try:
            for value in collection.distinct(field):
                if value is not None and str(value).strip():
                    modules.add(str(value).strip())
        except Exception:
            continue
    return sorted(modules)


def _ensure_indexes(collection, timestamp_field, module_field_exists):
    try:
        existing = {tuple(index["key"].items()) for index in collection.list_indexes()}
        if ((timestamp_field, DESCENDING),) not in existing:
            collection.create_index([(timestamp_field, DESCENDING)])
        if (("level", ASCENDING), (timestamp_field, DESCENDING)) not in existing:
            collection.create_index(
                [("level", ASCENDING), (timestamp_field, DESCENDING)]
            )
        if (
            module_field_exists
            and (("module", ASCENDING), (timestamp_field, DESCENDING)) not in existing
        ):
            collection.create_index(
                [("module", ASCENDING), (timestamp_field, DESCENDING)]
            )
    except Exception:
        # Index creation is an optimization; never block log retrieval.
        return


def _json_value(value):
    if isinstance(value, ObjectId):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", errors="replace")
    return value


def _get_field(document, fields, default=""):
    for field in fields:
        if field in document and document[field] not in (None, ""):
            return document[field]
    return default


def _log_path(document, request):
    log_url = _get_field(document, ("url", "request_url"), "")
    if log_url:
        return str(log_url)

    request_path = _get_field(document, ("url_path", "request_path", "path"), "")
    if (
        not isinstance(request_path, str)
        or not request_path.startswith("/")
        or request_path.startswith("//")
    ):
        return "-"
    return request.build_absolute_uri(request_path)


def _serialize_log(document, timestamp_field, request):
    level_value = _get_field(document, ("level", "log_level", "severity"), "")
    level_text = str(level_value).upper()
    level_map = {0: "INFO", 1: "SUCCESS", 2: "WARNING", 3: "ERROR", 4: "DEBUG"}
    if isinstance(level_value, int) and level_value in level_map:
        level_text = level_map[level_value]
    elif level_text not in ("INFO", "SUCCESS", "WARNING", "WARN", "ERROR", "DEBUG"):
        level_text = "UNKNOWN"
    if level_text == "WARN":
        level_text = "WARNING"

    timestamp = _get_field(
        document, (timestamp_field, "timestamp", "created_at", "datetime"), ""
    )
    message = _get_field(
        document,
        ("message", "msg", "description", "error", "exception", "traceback"),
        "",
    )
    return {
        "_id": str(document.get("_id", "")),
        "timestamp": _json_value(timestamp),
        "path": _json_value(_log_path(document, request)),
        "level": level_text,
        "module": _json_value(
            _get_field(document, ("module", "component", "logger", "service"), "")
        ),
        "username": _json_value(
            _get_field(document, ("username", "user", "employee_code", "name"), "")
        ),
        "message": _json_value(message),
    }


def PMS_logs(
    module,
    level,
    message,
    request=None,
    extra_data=None,
):
    try:
        plant_code = str(request.session.get("plant_code") or "").strip()

        if not plant_code:
            return False

        db = get_db_connection_machine(plant_code)
        collection = db[LOG_COLLECTION]
        log_document = {
            "timestamp": datetime.now(timezone.utc),
            "level": level.upper(),
            "module": module,
            "username": (
                request.session.get("username")
                or request.session.get("user_name")
                or request.session.get("employee_code")
                or ""
            ),
            "message": message,
            "url": request.build_absolute_uri(request.path),
            "url_path": getattr(request, "path", ""),
        }

        if extra_data:
            log_document["extra_data"] = extra_data

        collection.insert_one(log_document)

        return True

    except Exception:
        logger.exception("Unable to insert system log")
        return False


@mongo_login_required
@require_GET
def logs_page(request):
    plant_code, redirect_response = _session_plant(request)
    if redirect_response:
        return redirect_response
    try:
        db = get_db_connection_machine(plant_code)
        db.command("ping")
        mongo_status = "connected"
    except Exception:
        mongo_status = "disconnected"
    return render(
        request,
        "logs/logs.html",
        {
            "plant_code": plant_code,
            "plant_name": request.session.get("plant_name") or "",
            "mongo_status": mongo_status,
        },
    )


@mongo_login_required
@require_GET
def logs_api(request):
    plant_code, redirect_response = _session_plant(request)
    if redirect_response:
        return JsonResponse(
            {"status": "error", "error": "No plant selected"}, status=400
        )

    try:
        page = max(1, int(request.GET.get("page", "1")))
        page_size = int(request.GET.get("page_size", "10"))
        if page_size not in PAGE_SIZES:
            page_size = 10
    except (TypeError, ValueError):
        return JsonResponse(
            {"status": "error", "error": "Invalid pagination parameters"}, status=400
        )

    try:
        db = get_db_connection_machine(plant_code)
        collection = db[LOG_COLLECTION]
        db.command("ping")
        timestamp_field = _timestamp_field(collection)
        query = _build_filter(request, timestamp_field)

        module_field_exists = any(
            collection.find_one({field: {"$exists": True}}, {"_id": 1}) is not None
            for field in ("module", "component", "logger", "service")
        )
        _ensure_indexes(collection, timestamp_field, module_field_exists)

        total_records = collection.count_documents(query)
        total_pages = max(1, (total_records + page_size - 1) // page_size)
        page = min(page, total_pages)
        skip = (page - 1) * page_size

        documents = list(
            collection.find(
                query,
                {
                    "_id": 1,
                    timestamp_field: 1,
                    "timestamp": 1,
                    "created_at": 1,
                    "datetime": 1,
                    "level": 1,
                    "log_level": 1,
                    "severity": 1,
                    "module": 1,
                    "component": 1,
                    "logger": 1,
                    "service": 1,
                    "username": 1,
                    "user": 1,
                    "employee_code": 1,
                    "name": 1,
                    "message": 1,
                    "msg": 1,
                    "description": 1,
                    "error": 1,
                    "exception": 1,
                    "traceback": 1,
                    "url": 1,
                    "request_url": 1,
                    "url_path": 1,
                    "request_path": 1,
                    "path": 1,
                },
            )
            .sort([(timestamp_field, DESCENDING), ("_id", DESCENDING)])
            .skip(skip)
            .limit(page_size)
        )

        warning_query = dict(query)
        warning_query["$and"] = warning_query.get("$and", []) + [
            _level_filter("WARNING")
        ]
        error_query = dict(query)
        error_query["$and"] = error_query.get("$and", []) + [_level_filter("ERROR")]

        warning_count = collection.count_documents(warning_query)
        error_count = collection.count_documents(error_query)

        return JsonResponse(
            {
                "status": "success",
                "logs": [
                    _serialize_log(document, timestamp_field, request)
                    for document in documents
                ],
                "total_records": total_records,
                "current_page": page,
                "page_size": page_size,
                "total_pages": total_pages,
                "summary": {
                    "total": total_records,
                    "error": error_count,
                    "warning": warning_count,
                },
                "modules": _available_modules(collection),
                "mongo_status": "connected",
                "pagination_strategy": "offset",
            }
        )
    except ValueError as exc:
        return JsonResponse({"status": "error", "error": str(exc)}, status=400)
    except Exception:
        return JsonResponse(
            {
                "status": "error",
                "error": "Unable to retrieve system logs.",
                "mongo_status": "disconnected",
            },
            status=500,
        )


@mongo_login_required
@require_GET
def log_detail_api(request, log_id):
    plant_code, redirect_response = _session_plant(request)
    if redirect_response:
        return JsonResponse(
            {"status": "error", "error": "No plant selected"}, status=400
        )
    try:
        object_id = ObjectId(log_id)
    except (InvalidId, TypeError):
        return JsonResponse(
            {"status": "error", "error": "Invalid log identifier"}, status=400
        )

    try:
        db = get_db_connection_machine(plant_code)
        document = db[LOG_COLLECTION].find_one({"_id": object_id})
        if not document:
            return JsonResponse(
                {"status": "error", "error": "Log not found"}, status=404
            )
        return JsonResponse(
            {
                "status": "success",
                "log": _json_value(document),
            }
        )
    except Exception:
        return JsonResponse(
            {
                "status": "error",
                "error": "Unable to retrieve log details.",
            },
            status=500,
        )
