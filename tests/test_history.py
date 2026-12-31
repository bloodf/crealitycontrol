import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import MagicMock, Mock, patch

from crealitycontrol import PageBridge
from crealitycontrol.control import Control, Device, Store
from crealitycontrol.protocol import HISTORY_LIMIT, Fault, Printer, history_list


class HistoryTests(unittest.TestCase):
    def test_moonraker_get_and_minimal_history(self):
        device = Device.create(
            {
                "host": "192.168.2.100",
                "label": "Bench",
                "protocol": "moonraker",
                "api_key": "secret",
            }
        )
        job = {
            "filename": "private/plate.gcode",
            "status": "completed",
            "start_time": 1700000000.5,
            "print_duration": 95,
            "job_id": "internal",
            "user": "private user",
            "metadata": {"private": True},
            "auxiliary_data": [{"private": True}],
        }
        records = [job, {**job, "filename": "secret/hidden.gcode", "status": []}]
        records.extend([job] * HISTORY_LIMIT)
        response = json.dumps(
            {"result": {"count": len(records), "jobs": records}}
        ).encode()
        with patch(
            "crealitycontrol.protocol.http_request", return_value=response
        ) as read:
            result = Printer().history(device)
        read.assert_called_once_with(
            device, device.port, "/server/history/list?limit=51&order=desc"
        )
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["jobs"]), HISTORY_LIMIT)
        self.assertEqual(
            result["jobs"][0],
            {
                "name": "plate.gcode",
                "state": "complete",
                "started_at": 1700000000.5,
                "duration_seconds": 95,
            },
        )
        self.assertEqual(result["jobs"][1]["name"], "[redacted]")
        self.assertEqual(result["jobs"][1]["state"], "unknown")

    def test_native_requests_only_read_history_and_ignores_telemetry(self):
        device = Device.create({"host": "192.168.2.100", "label": "Bench"})
        client = MagicMock()
        client.__enter__.return_value = client
        client.read_message.side_effect = [
            b"ok",
            b'{"state":1}',
            (
                b'{"historyList":[{"filename":"/usr/data/plate.gcode","id":12,"printfinish":0,'
                b'"starttime":"1700000000","usagetime":90,"thumbnail":"private"}]}'
            ),
        ]
        with patch(
            "crealitycontrol.protocol.NativeSocket", return_value=client
        ) as open_socket:
            result = Printer().history(device)
        open_socket.assert_called_once_with(device.host, device.port)
        sent = [call.args[0] for call in client.send.call_args_list]
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0]["ModeCode"], "heart_beat")
        self.assertEqual(sent[1], {"method": "get", "params": {"reqHistory": 1}})
        self.assertEqual(
            result,
            {
                "jobs": [
                    {
                        "name": "plate.gcode",
                        "state": "historyFailed",
                        "started_at": 1700000000,
                        "duration_seconds": 90,
                    }
                ],
                "truncated": False,
            },
        )

    def test_native_order_and_limit_apply_to_valid_jobs(self):
        device = Device.create({"host": "192.168.2.100", "label": "Bench"})
        records = [{"filename": "unknown.gcode"}, {"filename": "/"}]
        records.extend(
            {"filename": f"{i}.gcode", "starttime": i} for i in range(1, HISTORY_LIMIT)
        )
        result = history_list({"historyList": records}, device)
        self.assertFalse(result["truncated"])
        self.assertEqual(result["jobs"][-1]["name"], "unknown.gcode")
        records.append({"filename": "latest.gcode", "starttime": HISTORY_LIMIT})
        result = history_list({"historyList": records}, device)
        self.assertTrue(result["truncated"])
        self.assertEqual(len(result["jobs"]), HISTORY_LIMIT)
        self.assertEqual(result["jobs"][0]["name"], "latest.gcode")
        self.assertEqual(result["jobs"][-1]["name"], "1.gcode")

    def test_closed_page_does_not_start_network_reads(self):
        control = Control(Mock(), Mock())
        control.closed.set()
        for kind in ("history", "live"):
            with self.assertRaisesRegex(Fault, "closed"):
                control.read_extra(None, kind, {})
        control.printer.history.assert_not_called()

    def test_malformed_history_never_looks_empty(self):
        device = Device.create(
            {"host": "192.168.2.100", "label": "Bench", "protocol": "moonraker"}
        )
        for jobs in ({}, [42], [{"filename": "/"}]):
            with (
                self.subTest(jobs=jobs),
                patch.object(Printer, "_read_result", return_value={"jobs": jobs}),
                self.assertRaisesRegex(Fault, "incompatible"),
            ):
                Printer().history(device)
        with patch.object(Printer, "_read_result", return_value={"jobs": []}):
            self.assertEqual(
                Printer().history(device), {"jobs": [], "truncated": False}
            )

    def test_pending_history_does_not_block_status_or_selection(self):
        with TemporaryDirectory() as directory:
            store = Store(Path(directory) / "printers.json")
            printer = Mock()
            control = Control(store, printer)
            first = control.handle(
                "save",
                {
                    "revision": control.store.page_revision,
                    "host": "192.168.2.100",
                    "label": "Bench",
                },
            )["selected"]
            second = control.handle(
                "save",
                {
                    "revision": control.store.page_revision,
                    "host": "192.168.2.101",
                    "label": "Other",
                },
            )["selected"]
            control.handle("select", {"revision": store.page_revision, "device": first})
            entered, release = Event(), Event()
            answered = {i: Event() for i in range(1, 5)}
            replies = {}

            def read(device):
                entered.set()
                if not release.wait(3):
                    raise RuntimeError("stalled test")
                return {"jobs": [{"name": "private.gcode"}], "truncated": False}

            def post(reply):
                replies[reply["id"]] = reply
                answered[reply["id"]].set()

            printer.history.side_effect = read
            printer.sample.return_value = {"state": "idle"}
            bridge = PageBridge(post, control)

            def send(id, kind, device):
                bridge.receive(
                    {
                        "id": id,
                        "type": kind,
                        "args": {"revision": store.page_revision, "device": device},
                    }
                )

            send(1, "history", first)
            try:
                self.assertTrue(entered.wait(2))
                send(2, "history", first)
                self.assertTrue(answered[2].wait(2))
                self.assertEqual(replies[2]["error"], "busy")
                send(3, "status", first)
                self.assertTrue(answered[3].wait(2))
                self.assertEqual(
                    replies[3]["result"],
                    {"state": "idle", "spooler": {"state": "absent"}},
                )
                send(4, "select", second)
                self.assertTrue(answered[4].wait(2))
                self.assertEqual(replies[4]["result"]["selected"], second)
            finally:
                release.set()
            self.assertTrue(answered[1].wait(2))
            self.assertEqual(replies[1]["error"], "target_changed")
            printer.history.assert_called_once()
