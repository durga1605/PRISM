from datetime import timezone
from urllib.parse import quote_plus, unquote

from django.conf import settings
from pymongo import MongoClient

_CLIENTS = {}


def normalize_mongo_uri(uri):

    if not uri:
        raise ValueError("MongoDB URI is empty")

    if not uri.startswith(("mongodb://", "mongodb+srv://")):
        raise ValueError("Invalid MongoDB URI")

    scheme, remainder = uri.split("://", 1)

    if "/" in remainder:
        authority, suffix = remainder.split("/", 1)
        suffix = "/" + suffix
    else:
        authority = remainder
        suffix = ""

    if "@" not in authority:
        return uri

    userinfo, host = authority.rsplit("@", 1)

    if ":" not in userinfo:
        raise ValueError("Invalid MongoDB credentials")

    username, password = userinfo.split(":", 1)

    username = quote_plus(unquote(username))
    password = quote_plus(unquote(password))

    return f"{scheme}://{username}:{password}@{host}{suffix}"


def get_db_connection_machine(plant_code):

    plant_code = str(plant_code).strip().zfill(3)

    connections = {
        "002": (settings.COE_CONNECTION, "Testdb"),
        "034": (settings.PGR_CONNECTION, "pgr_trace"),
        "143": (settings.VLM_CONNECTION, "trace"),
        "003": (settings.ANNUR_CONNECTION, "LGB_DB"),
        "004": (settings.VYM_CONNECTION, "factory_db"),
        "123": (settings.PPM_CONNECTION, "trace"),
        "120": (settings.PMD2_CONNECTION, "trace"),
        "174": (settings.PONDY_CONNECTION, "trace"),
    }

    if plant_code == "041":

        username = quote_plus(str(settings.MONGO_USERNAME))
        password = quote_plus(str(settings.MONGO_PASSWORD))
        auth_db = quote_plus(str(settings.MONGO_AUTH_DB))

        uri = (
            f"mongodb://{username}:{password}"
            f"@{settings.MONGO_HOST}:"
            f"{getattr(settings, 'MONGO_PORT', 27017)}"
            f"/trace?authSource={auth_db}"
        )

        db_name = "trace"

    elif plant_code in connections:

        uri, db_name = connections[plant_code]
        uri = normalize_mongo_uri(uri)

    else:
        raise ValueError(f"Unsupported plant code: {plant_code}")

    if uri not in _CLIENTS:

        _CLIENTS[uri] = MongoClient(
            uri,
            maxPoolSize=50,
            minPoolSize=5,
            serverSelectionTimeoutMS=15000,
            connectTimeoutMS=10000,
            socketTimeoutMS=30000,
            tz_aware=True,
            tzinfo=timezone.utc,
            retryReads=True,
            retryWrites=True,
        )

    return _CLIENTS[uri][db_name]
