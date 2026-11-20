from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.http import QueryDict
from django.test import SimpleTestCase

from core.views.addmachine import Machinelist, add_machine, edit_machine


class AddMachineTests(SimpleTestCase):
    @patch("core.views.addmachine.render")
    @patch("core.views.addmachine.get_db_connection_machine")
    def test_machine_list_uses_cell_names_from_cellmaster(self, get_db, render):
        machine_collection = Mock()
        machine_collection.find.return_value = []
        machine_collection.distinct.return_value = [
            "BMW BLOCK C",
            "BMW BLOCK B",
            "BOSCH BLOCK A",
        ]
        cell_collection = Mock()
        cell_collection.distinct.return_value = ["BOSCH", "BMW", "BMW", None]
        get_db.return_value = {
            "PMS_machine_info": machine_collection,
            "PMS_cellmaster": cell_collection,
        }
        request = SimpleNamespace(
            headers={},
            session={"user_id": "test-user", "plant_code": "plant-1"},
        )

        Machinelist(request)

        render.assert_called_once_with(
            request,
            "Machine/machinelist.html",
            {
                "machine": [],
                "cells": [
                    "BMW",
                    "BMW BLOCK B",
                    "BMW BLOCK C",
                    "BOSCH",
                    "BOSCH BLOCK A",
                ],
            },
        )
        cell_collection.distinct.assert_called_once_with("cell_name")
        machine_collection.distinct.assert_called_once_with("cell_id")

    @patch("core.views.addmachine.get_db_connection_machine")
    def test_saves_machine_when_serial_number_is_not_submitted(self, get_db):
        machine_collection = Mock()
        db = {
            "PMS_machine_info": machine_collection,
            "sapplant": Mock(find=Mock(return_value=[])),
            "PMS_cellmaster": Mock(find=Mock(return_value=[])),
        }
        get_db.return_value = db

        post_data = QueryDict("", mutable=True)
        post_data.setlist("line[]", ["HELICAL"])
        post_data.setlist("machine_name[]", ["GR-01"])
        post_data.setlist("machine_type[]", ["GRINDING"])
        post_data.setlist("status[]", ["Active"])
        post_data.setlist("installation_date[]", ["2026-10-01"])
        post_data.setlist("last_maintenance_date[]", ["2026-10-15"])
        post_data.setlist("cell_name[]", ["test"])
        post_data.setlist("ip_address[]", ["192.168.1.10"])
        post_data.setlist("interlock_seconds[]", ["30"])
        request = SimpleNamespace(
            method="POST",
            POST=post_data,
            session={"user_id": "test-user", "plant_code": "plant-1"},
        )

        response = add_machine(request)

        self.assertEqual(response.status_code, 302)
        machine_collection.insert_one.assert_called_once_with(
            {
                "serial_number": None,
                "line": "HELICAL",
                "machine_name": "GR-01",
                "machine_type": "GRINDING",
                "status": "Active",
                "installation_date": datetime(2026, 10, 1),
                "last_maintenance_date": datetime(2026, 10, 15),
                "cell_name": "test",
                "ip_address": "192.168.1.10",
                "interlock_seconds": 30,
                "enabled": True,
            }
        )

    @patch("core.views.addmachine.get_db_connection_machine")
    def test_edit_machine_saves_ip_address_and_interlock_seconds(self, get_db):
        machine_collection = Mock()
        machine_collection.update_one.return_value.matched_count = 1
        get_db.return_value = {"PMS_machine_info": machine_collection}

        post_data = QueryDict("", mutable=True)
        post_data["serial_number"] = "MACHINE-01"
        post_data["ip_address"] = "192.168.1.20"
        post_data["interlock_seconds"] = "45"
        request = SimpleNamespace(
            method="POST",
            POST=post_data,
            session={"user_id": "test-user", "plant_code": "plant-1"},
        )

        response = edit_machine(request)

        self.assertEqual(response.status_code, 200)
        machine_collection.update_one.assert_called_once_with(
            {
                "$or": [
                    {"serial_number": {"$in": ["MACHINE-01"]}},
                    {"machine_id": {"$in": ["MACHINE-01"]}},
                ]
            },
            {
                "$set": {
                    "ip_address": "192.168.1.20",
                    "interlock_seconds": 45,
                }
            },
        )

    @patch("core.views.addmachine.get_db_connection_machine")
    def test_edit_machine_saves_text_cell_id(self, get_db):
        machine_collection = Mock()
        machine_collection.update_one.return_value.matched_count = 1
        get_db.return_value = {"PMS_machine_info": machine_collection}

        post_data = QueryDict("", mutable=True)
        post_data["serial_number"] = "MACHINE-01"
        post_data["cell_id"] = "BMW"
        request = SimpleNamespace(
            method="POST",
            POST=post_data,
            session={"user_id": "test-user", "plant_code": "plant-1"},
        )

        response = edit_machine(request)

        self.assertEqual(response.status_code, 200)
        machine_collection.update_one.assert_called_once_with(
            {
                "$or": [
                    {"serial_number": {"$in": ["MACHINE-01"]}},
                    {"machine_id": {"$in": ["MACHINE-01"]}},
                ]
            },
            {"$set": {"cell_id": "BMW"}},
        )
