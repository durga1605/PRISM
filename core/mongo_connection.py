"""MongoDB connection utility for the Production Management System."""

from datetime import timezone

from django.conf import settings
from pymongo import MongoClient

_CLIENTS = {}


def get_db_connection_machine(plant_code):
    """
    Establish and return a secure connection to the MongoDB database
    based on plant code.
    """

    if plant_code == "002":
        print("im into COE (002) database")
        uri = settings.COE_CONNECTION
        db_name = "Testdb"

    elif plant_code == "034":
        print("im into pongalur (034) database")
        uri = settings.PGR_CONNECTION
        db_name = "pgr_trace"

    elif plant_code == "143":
        print("im into vallam (143) database")
        uri = settings.VLM_CONNECTION
        db_name = "trace"

    elif plant_code == "003":
        print("im into annur (003) database")
        uri = settings.ANNUR_CONNECTION
        db_name = "LGB_DB"

    elif plant_code == "004":
        print("im into vaiyampalayam (004) database")
        uri = settings.VYM_CONNECTION
        db_name = "factory_db"

    elif plant_code == "123":
        print("im into ppalayam (123) database")
        uri = settings.PPM_CONNECTION
        db_name = "trace"

    elif plant_code == "120":
        print("im into PMD2 (120) database")
        uri = settings.PMD2_CONNECTION
        db_name = "trace"

    elif plant_code == "041":
        print("im into k-palayam (041) database")

        username = settings.MONGO_USERNAME
        password = settings.MONGO_PASSWORD
        auth_db = settings.MONGO_AUTH_DB
        host = settings.MONGO_HOST

        uri = (
            f"mongodb://{username}:{password}"
            f"@{host}:27017/trace?authSource={auth_db}"
        )

        db_name = "trace"

    else:
        raise ValueError(f"Unsupported plant code: {plant_code}")

    if uri not in _CLIENTS:
        _CLIENTS[uri] = MongoClient(
            uri,
            serverSelectionTimeoutMS=15000,
            tz_aware=True,
            tzinfo=timezone.utc,
        )

    client = _CLIENTS[uri]

    client.admin.command("ping")

    return client[db_name]
