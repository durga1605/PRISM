"""MongoDB connection utility for the Production Management System."""

from django.conf import settings
from pymongo import MongoClient


def get_db_connection_machine(plant_code):
    """
    Establish and return a secure connection to the MongoDB 'trace' database based on plant code.
    """
    if plant_code == "002":
        print("im into COE (002) database")
        uri = "mongodb://adminuser:securepassword123@192.168.54.93:27017/trace?authSource=admin"
        db_name = "Testdb"

    elif plant_code == "034":
        print("im into pongalur (034) database")
        uri = "mongodb://pgruser:pgr2200@10.100.4.100:27017/?directConnection=true&serverSelectionTimeoutMS=2000&authSource=admin&appName=mongosh+2.5.6"
        db_name = "pgr_trace"

    elif plant_code == "143":
        print("im into vallam (143) database")
        uri = "mongodb://python_admin:LGBchnpythonPass2026@192.168.121.219:27017/LGB_DB?authSource=LGB_DB"
        db_name = "LGB_DB"

    elif plant_code == "003":
        print("im into annur (003) database")
        uri = "mongodb://python_admin:LGBpythonPass2026@10.100.2.100:27017/LGB_DB?authSource=LGB_DB"
        db_name = "LGB_DB"

    # elif plant_code == "004":
    #     print("im into annur (004) database")
    #     uri = "mongodb://python_admin:LGBpythonPass2026@10.100.2.100:27017/LGB_DB?authSource=LGB_DB"
    #     db_name = "LGB_DB"

    elif plant_code == "123":
        print("im into ppalayam (123) database")
        uri = "mongodb://adminuser:securepassword123@172.21.1.108:27017/trace?authSource=admin"
        db_name = "trace"

    elif plant_code == "041":
        print("im into k-palayam (041) database")
        username = settings.MONGO_USERNAME
        password = settings.MONGO_PASSWORD
        auth_db = settings.MONGO_AUTH_DB
        host = settings.MONGO_HOST
        uri = f"mongodb://{username}:{password}@{host}:27017/trace?authSource={auth_db}"
        db_name = "trace"
        # db_name = "kpmqa_trace"

    else:
        raise ValueError(f"Unsupported plant code: {plant_code}")

    client = MongoClient(uri, serverSelectionTimeoutMS=15000)
    client.admin.command("ping")
    db = client[db_name]
    return db


# def connect_mtlinki():
#       uri = "mongodb://OTBMW01:KpmBmw01@10.100.5.2/MTLINKi"
#       client = MongoClient(uri, serverSelectionTimeoutMS=2000)
#       db = client["MTLINKi"]
#       print(db,"connected")
#       return db
