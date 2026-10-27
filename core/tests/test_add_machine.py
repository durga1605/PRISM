from datetime import datetime
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.http import QueryDict
from django.test import SimpleTestCase

from core.views.addmachine import add_machine


class AddMachineTests(SimpleTestCase):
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
                "enabled": True,
            }
        )
