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
                            "id": 0,
                            "state": 0,
                            "type": "",
                            "name": "",
                            "color": "",
                            "percent": None,
                        },
                        {
                            "id": 1,
                            "state": 1,
                            "type": "PETG",
                            "name": "",
                            "color": "#000000",
                            "percent": None,
                        },
                        {
                            "id": 2,
                            "state": None,
                            "type": "",
                            "name": "",
                            "color": "",
                            "percent": None,
                        },
                        {
                            "id": 3,
                            "state": 1,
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
        self.assertEqual([box["id"] for box in view["boxes"]], [0, 2, 3])
        self.assertEqual(view["boxes"][0]["slots"], [])
        t3, t4 = (box["slots"] for box in view["boxes"][1:])
        self.assertEqual(
            [(slot["id"], slot["state"]) for slot in t3],
            [(0, None), (1, 1), (2, None), (3, None)],
        )
        self.assertEqual(
            [(slot["id"], slot["state"]) for slot in t4],
            [(0, 0), (1, 1), (2, 0), (3, 0)],
        )
        self.assertEqual((t3[1]["type"], t4[1]["type"]), ("PETG", "PLA"))
        self.assertTrue(all(slot["color"] == "" for slot in t3 + t4))

    def test_empty_t1_remains_present_alongside_loaded_t2_and_clears_on_disconnect(
        self,
    ):
        box = {
            "state": "connect",
            "T1": {
                "state": "connect",
                "material_type": ["-1"] * 4,
                "color_value": ["0DEAD00"] * 4,
            },
            "T2": {
                "state": "connect",
                "material_type": ["-1", "000001", "-1", "000001"],
                "color_value": ["-1", "0111122", "-1", "0333344"],
            },
        }
        first, second = moonraker_view(status(box))["boxes"]
        self.assertEqual((first["id"], second["id"]), (0, 1))
        self.assertEqual(
            [(slot["id"], slot["state"], slot["color"]) for slot in first["slots"]],
            [(0, 0, ""), (1, 0, ""), (2, 0, ""), (3, 0, "")],
        )
        self.assertEqual(
            [(slot["id"], slot["type"], slot["color"]) for slot in second["slots"]],
            [(0, "", ""), (1, "PLA", "#111122"), (2, "", ""), (3, "PLA", "#333344")],
        )
        box["T1"]["state"] = "disconnect"
        self.assertEqual(moonraker_view(status(box))["boxes"], [second])
        box["T2"]["material_type"] = ["-1"] * 4
        (empty,) = moonraker_view(status(box))["boxes"]
        self.assertEqual(empty["id"], 1)
        self.assertTrue(
            all(slot["state"] == 0 and not slot["color"] for slot in empty["slots"])
        )
