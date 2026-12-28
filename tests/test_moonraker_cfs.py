import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from crealitycontrol.protocol import Printer, moonraker_view


def status(box):
    return {
        "eventtime": 100,
        "status": {
            "print_stats": {
                "state": "printing",
                "filename": "sample.gcode",
                "total_duration": 10,
            },
            "box": box,
        },
    }


class MoonrakerCfsTests(unittest.TestCase):
    def test_status_get_includes_box_fields_and_preserves_physical_positions(self):
        raw = status(
            {
                "state": "connect",
                "T2": {
                    "state": "connect",
                    "material_type": ["-1", "000003", "unrecognized", "000001"],
                    "color_value": ["-1", "0000000", "0aaaaaa", "01234ab"],
                },
            }
        )
        device = SimpleNamespace(protocol="moonraker", port=7125)
        with patch("crealitycontrol.protocol.http_request") as request:
            request.return_value = json.dumps({"result": raw}).encode()
            view = Printer().sample(device)
            request.assert_called_once_with(
                device,
                7125,
                "/printer/objects/query?print_stats&virtual_sdcard&extruder&heater_bed&webhooks"
                "&box=state,T1,T2,T3,T4",
            )
        self.assertEqual(view["actions"], ["pause", "cancel"])
        self.assertEqual(view["job_id"], ("sample.gcode", 90, 100, 10))
        self.assertEqual(
            view["boxes"],
            [
                {
                    "id": 1,
                    "temperature": None,
                    "humidity": None,
                    "slots": [
                        {
                            "id": 1,
                            "type": "PETG",
                            "name": "",
                            "color": "#000000",
                            "percent": None,
                        },
                        {
                            "id": 3,
                            "type": "PLA",
                            "name": "",
                            "color": "#1234AB",
                            "percent": None,
                        },
                    ],
                }
            ],
        )

    def test_absent_unknown_and_disconnected_box_do_not_change_standard_status(self):
        normal = status(None)
        normal["status"].pop("box")
        baseline = moonraker_view(normal)
        self.assertEqual(baseline["boxes"], [])
        for box in (
            {},
            {"state": None, "T1": None},
            "connect",
            {"state": "disconnect"},
        ):
            with self.subTest(box=box):
                self.assertEqual(moonraker_view(status(box)), baseline)

    def test_malformed_arrays_cannot_assign_colors_to_shortened_or_unknown_slots(self):
        view = moonraker_view(
            status(
                {
                    "state": "connect",
                    "T1": {
                        "state": "connect",
                        "material_type": ["000001"],
                        "color_value": ["0FF0101"],
                    },
                    "T2": {
                        "state": "disconnect",
                        "material_type": ["000001"] * 4,
                        "color_value": ["0FF0101"] * 4,
                    },
                    "T3": {
                        "state": "connect",
                        "material_type": [{}, "000003", [], "000004"],
                        "color_value": ["0FF0101"],
                    },
                    "T4": {
                        "state": "connect",
                        "material_type": ["-1", "000001", "-1", "-1"],
                        "color_value": ["-1", "F123456", "-1", "-1"],
                    },
                }
            )
        )
        self.assertEqual([box["id"] for box in view["boxes"]], [2, 3])
        slots = [slot for box in view["boxes"] for slot in box["slots"]]
        self.assertEqual(
            [(slot["id"], slot["type"], slot["color"]) for slot in slots],
            [(1, "PETG", ""), (1, "PLA", "")],
        )
