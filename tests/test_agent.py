import importlib.util
import json
import queue
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

PACKAGE = Path(__file__).resolve().parents[1] / "crealitycontrol"
FIRST = "1" * 32
SECOND = "2" * 32


class AgentInfo:
    def __init__(self, id, name, version, description):
        self.id = id
        self.name = name
        self.version = version
        self.description = description


class DetectResult:
    __slots__ = (
        "bind_state",
        "connect_type",
        "dev_id",
        "dev_name",
        "model_id",
        "version",
    )


class AgentTests(unittest.TestCase):
    def setUp(self):
        sockets = patch(
            "socket.socket",
            side_effect=AssertionError("Agent tests do not open sockets"),
        )
        sockets.start()
        self.addCleanup(sockets.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.orca = types.ModuleType("orca")
        self.orca.host = types.SimpleNamespace(
            plugin=types.SimpleNamespace(storage=lambda: str(self.folder))
        )
        self.orca.printer_agent = types.SimpleNamespace(
            PrinterAgentBase=type("Base", (), {}),
            AgentInfo=AgentInfo,
            FilamentSyncMode=types.SimpleNamespace(Subscription=object()),
        )
        self.module = self.load_agent(self.orca)
        self.module.SEND_REGISTERED = True
        self.save_devices()
        network = patch.object(
            self.module.Printer, "sample", side_effect=self.module.Fault("offline")
        )
        network.start()
        self.addCleanup(network.stop)
        self.agent = self.module.CrealityAgent()
        self.agent.on_load()
        self.view = {
            "state": "printing",
            "job": "private-code.gcode",
            "progress": 25,
            "temps": {"nozzle": [195, 200]},
            "timing": {},
        }

        self.transfer = types.ModuleType("_crealitycontrol_isolated.transfer")
        self.transfer.send = Mock(return_value=0)
        self.addCleanup(sys.modules.pop, self.transfer.__name__, None)
        # Tests load the module on demand to exercise old and minimal host layouts.
        sys.modules[self.transfer.__name__] = self.transfer
        firmware = patch.object(
            self.module.Printer, "info", return_value={"firmware_version": "2.0"}
        )
        self.firmware = firmware.start()
        self.addCleanup(firmware.stop)
        storage = patch.object(
            self.module.Printer, "files", side_effect=self.module.Fault("offline")
        )
        self.files = storage.start()
        self.addCleanup(storage.stop)

    def tearDown(self):
        self.finish_worker()

    def load_agent(self, host):
        package = types.ModuleType("_crealitycontrol_isolated")
        package.__path__ = [str(PACKAGE)]
        package.VERSION = "1.2.3"
        snapshot = patch.dict(sys.modules, {package.__name__: package, "orca": host})
        snapshot.start()
        self.addCleanup(snapshot.stop)
        spec = importlib.util.spec_from_file_location(
            package.__name__ + ".agent", PACKAGE / "agent.py"
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def finish_worker(self):
        worker = self.agent._worker
        self.agent.on_unload()
        if worker is not None:
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())

    def connect(self, dev_id=FIRST, host="10.8.0.1", port=""):
        return self.agent.connect_printer(
            types.SimpleNamespace(
                dev_id=dev_id,
                host=host,
                port=port,
                use_ssl=False,
            )
        )

    def job(self, dev_id=FIRST, address="10.8.0.1", project="verify_job"):
        return types.SimpleNamespace(
            dev_id=dev_id,
            dev_ip=address,
            connection_type="lan",
            project_name=project,
            filename="/missing/artifact.gcode.3mf",
        )

    def test_agent_requires_complete_embedded_capability(self):
        self.assertIsNone(self.load_agent(types.ModuleType("orca")).CrealityAgent)
        minimal = types.SimpleNamespace(
            printer_agent=types.SimpleNamespace(PrinterAgentBase=object)
        )
        self.assertIsNone(self.load_agent(minimal).CrealityAgent)
        self.assertEqual(self.agent.get_agent_info().id, "crealitycontrol")
        self.assertEqual(self.agent.get_agent_info().version, "1.2.3")
        self.assertIs(
            self.agent.get_filament_sync_mode(),
            self.orca.printer_agent.FilamentSyncMode.Subscription,
        )

    def cfs_status(self, view, device_id=SECOND):
        device = self.agent._devices()[device_id]
        return json.loads(self.module._status(device, view, False))["print"]["ams"]

    def test_native_cfs_reports_each_address_once_and_clears_missing_modules(self):
        from _crealitycontrol_isolated.protocol import native_view

        slot = {
            "id": 0,
            "type": "PLA",
            "name": "Generic PLA-Silk",
            "color": "#0f7b30f",
            "state": 2,
        }
        unit = {
            "id": 1,
            "state": 1,
            "type": 0,
            "materials": [
                slot,
                dict(slot, id=2, state=0),
                dict(
                    slot,
                    id=3,
                    type="PETG",
                    name="Generic PETG",
                    color="#0000000",
                    state=1,
                ),
            ],
        }
        raw = {"state": 0, "boxsInfo": {"materialBoxs": [unit, dict(unit, id=4)]}}
        data = self.cfs_status(native_view(raw))
        self.assertEqual(
            (data["ams_exist_bits"], data["tray_exist_bits"]), ("9", "9009")
        )
        first, fourth = data["ams"]
        self.assertEqual(
            [first["id"], fourth["id"], fourth["display_name"]], ["0", "3", "CFS 4"]
        )
        a, b, c, d = fourth["tray"]
        self.assertEqual([tray["id"] for tray in fourth["tray"]], list("0123"))
        self.assertEqual(
            (a["tray_type"], a["tray_info_idx"], a["tray_color"]),
            ("PLA", "OFesA6rF", "F7B30FFF"),
        )
        self.assertEqual((d["tray_info_idx"], d["cols"]), ("OFYPdQJh", ["000000FF"]))
        self.assertNotIn("tray_slot_placeholder", a)
        for tray in [b, c]:
            self.assertEqual(
                (tray["tray_slot_placeholder"], tray["tray_color"]), ("1", "00000000")
            )
        raw["boxsInfo"]["materialBoxs"] = [dict(unit, materials=[])]
        empty = self.cfs_status(native_view(raw))
        self.assertEqual(
            (empty["ams_exist_bits"], empty["tray_exist_bits"]), ("1", "0")
        )
        self.assertEqual(
            self.cfs_status(native_view({"state": 0})),
            {
                "ams": [],
                "ams_exist_bits": "0",
                "tray_exist_bits": "0",
                "calibrate_remain_flag": False,
            },
        )

    def test_unknown_or_conflicting_cfs_reports_cannot_pick_a_preset(self):
        from _crealitycontrol_isolated.protocol import native_view

        slot = {"id": 0, "type": "PLA", "color": "#00ff00"}
        unit = {
            "id": 1,
            "type": 0,
            "state": 1,
            "materials": [
                slot,
                dict(slot, id=1, state=1, name="PLA+"),
                dict(slot, id=2, state=2, name="PETG"),
                dict(slot, id=3, state=1, color=""),
            ],
        }
        raw = {"state": 0, "boxsInfo": {"materialBoxs": [unit]}}
        data = self.cfs_status(native_view(raw))
        self.assertEqual(data["tray_exist_bits"], "E")
        trays = data["ams"][0]["tray"]
        self.assertTrue(all(t["tray_info_idx"] == "" for t in trays))
        self.assertTrue(all(t["tray_slot_placeholder"] == "1" for t in trays))
        self.assertEqual(
            [t["tray_color"] for t in trays],
            ["00000000", "00FF00FF", "00FF00FF", "00000000"],
        )
        unit.pop("state")
        self.assertEqual(self.cfs_status(native_view(raw))["ams"], [])
        unit.update(id=0, state=1)
        self.assertEqual(self.cfs_status(native_view(raw))["ams"], [])

    def test_invalid_labels_do_not_turn_into_a_generic_profile(self):
        from _crealitycontrol_isolated.protocol import native_view

        slot = {"id": 0, "state": 1, "type": "PLA", "color": "#FFFFFF"}
        unit = {
            "id": 1,
            "type": 0,
            "state": 1,
            "materials": [
                dict(slot, name="P\nLA"),
                dict(slot, id=1, name=8),
                dict(slot, id=2, name="PLA" + " " * 78 + "CF"),
                dict(slot, id=3, type="P\nLA"),
            ],
        }
        data = self.cfs_status(
            native_view({"state": 0, "boxsInfo": {"materialBoxs": [unit]}})
        )
        self.assertEqual(data["tray_exist_bits"], "F")
        self.assertTrue(all(t["tray_info_idx"] == "" for t in data["ams"][0]["tray"]))

    def test_cfs_profile_resolves_only_recognized_labels(self):
        cases = [
            ("PETG", "Creality PETG", "PETG", "OFYPdQJh", "matched"),
            ("PETG", "Generic PETG", "PETG", "OFYPdQJh", "matched"),
            ("PETG", "Creality PETG-CF", "PETG-CF", "OFoYSJKi", "matched"),
            ("PETG-CF", "", "PETG-CF", "OFoYSJKi", "matched"),
            ("PETG", "PETG-HF", "PETG", "OF7lOgYF", "matched"),
            ("PLA-SILK", "", "PLA", "OFesA6rF", "matched"),
            ("PLA", "Generic PLA Matte", "PLA", "OFmY0l6t", "matched"),
            ("PLA", "Creality PETG", "", "", "conflict"),
            ("PLA Silk", "Generic PLA Matte", "", "", "conflict"),
            ("PETG-CF", "Creality PETG", "", "", "conflict"),
            ("PLA", "Creality Hyper PLA", "", "", "unknown"),
            ("PETG", "Acme PETG", "", "", "unknown"),
            ("PPS", "Generic PPS", "", "", "unknown"),
            ("", "Creality PETG", "", "", "unknown"),
        ]
        for kind, name, expected_type, expected_id, status in cases:
            with self.subTest(kind=kind, name=name):
                profile = self.module.material_profile(
                    {"state": 1, "type": kind, "name": name, "color": "#000000"}
                )
                self.assertEqual(
                    (profile["type"], profile["id"], profile["status"]),
                    (expected_type, expected_id, status),
                )

        slot = {"state": 1, "type": "PETG", "name": "Creality PETG", "color": "#000000"}
        self.assertEqual(
            self.module.material_profile(dict(slot, name="Creality PETG-HF"))["material"],
            "PETG HF",
        )
        self.assertEqual(
            self.module.material_profile(slot)["name"], "Generic PETG @System"
        )
        for fields, status in [
            ({"state": 0}, "empty"),
            ({"state": None}, "unreported"),
            ({"color": ""}, "missing_color"),
            ({"color": "#invalid"}, "missing_color"),
            ({"labels_valid": False, "name": ""}, "unknown"),
        ]:
            with self.subTest(fields=fields):
                profile = self.module.material_profile(dict(slot, **fields))
                self.assertEqual((profile["status"], profile["id"]), (status, ""))

    def test_native_cfs_updates_branded_black_and_clears_a_removed_spool(self):
        from _crealitycontrol_isolated.protocol import native_view

        black_petg = {
            "id": 3,
            "state": 1,
            "type": "PETG",
            "name": "Creality PETG",
            "color": "0000000",
        }
        t2 = {"id": 2, "type": 0, "state": 1, "materials": [black_petg]}
        t4 = dict(t2, id=4, materials=[dict(black_petg, id=0, name="Creality PETG-CF")])
        raw = {"state": 0, "boxsInfo": {"materialBoxs": [t4, t2]}}
        data = self.cfs_status(native_view(raw))
        self.assertEqual(
            (data["ams_exist_bits"], data["tray_exist_bits"]), ("A", "1080")
        )
        second, fourth = data["ams"]
        self.assertEqual((second["id"], fourth["id"]), ("1", "3"))
        tray = second["tray"][3]
        self.assertEqual(
            (tray["tray_type"], tray["tray_info_idx"], tray["tray_color"]),
            ("PETG", "OFYPdQJh", "000000FF"),
        )
        tray = fourth["tray"][0]
        self.assertEqual(
            (tray["tray_type"], tray["tray_info_idx"]), ("PETG-CF", "OFoYSJKi")
        )

        black_petg["state"] = 0
        data = self.cfs_status(native_view(raw))
        self.assertEqual(
            (data["ams_exist_bits"], data["tray_exist_bits"]), ("A", "1000")
        )
        tray = data["ams"][0]["tray"][3]
        self.assertEqual(
            (tray["tray_info_idx"], tray["tray_color"], tray["tray_slot_placeholder"]),
            ("", "00000000", "1"),
        )

        black_petg.update(state=2, name="Creality PLA")
        data = self.cfs_status(native_view(raw))
        self.assertEqual(data["tray_exist_bits"], "1080")
        tray = data["ams"][0]["tray"][3]
        self.assertEqual((tray["tray_info_idx"], tray["tray_color"]), ("", "000000FF"))

    def test_moonraker_cfs_keeps_connected_empty_t2_and_loaded_t4(self):
        slot = {"id": 0, "type": "PETG", "name": "", "color": "#000000"}
        t2 = {"id": 1, "slots": [dict(slot, state=0)]}
        t4 = {
            "id": 3,
            "slots": [dict(slot, state=None), dict(slot, state=1, id=1)],
        }
        data = self.cfs_status(dict(self.view, boxes=[t2, t4]), FIRST)
        self.assertEqual(
            (data["ams_exist_bits"], data["tray_exist_bits"]), ("A", "2000")
        )
        second, fourth = data["ams"]
        self.assertEqual((second["id"], fourth["id"]), ("1", "3"))
        self.assertEqual(second["tray"][0]["tray_color"], "00000000")
        self.assertEqual(fourth["tray"][0]["tray_info_idx"], "")
        self.assertEqual(fourth["tray"][1]["tray_info_idx"], "OFYPdQJh")

        t4["slots"][1]["state"] = None
        data = self.cfs_status(dict(self.view, boxes=[t2, t4]), FIRST)
        self.assertEqual((data["ams_exist_bits"], data["tray_exist_bits"]), ("A", "0"))
        self.assertEqual(data["ams"][1]["tray"][1]["tray_info_idx"], "")

    def test_hi_connected_t2_retains_position_without_a_t1(self):
        from _crealitycontrol_isolated.protocol import moonraker_view

        box = {
            "state": "connect",
            "T2": {
                "state": "connect",
                "material_type": ["-1", "000003", "unknown", "000001"],
                "color_value": ["-1", "0000000", "0AAAAAA", "0abcdef"],
            },
        }
        status = {"status": {"box": box, "print_stats": {"state": "standby"}}}
        data = self.cfs_status(moonraker_view(status), FIRST)
        self.assertEqual((data["ams_exist_bits"], data["tray_exist_bits"]), ("2", "A0"))
        (unit,) = data["ams"]
        self.assertEqual(
            [t["tray_color"] for t in unit["tray"]],
            ["00000000", "000000FF", "00000000", "ABCDEFFF"],
        )
        box["state"] = "disconnect"
        self.assertEqual(self.cfs_status(moonraker_view(status), FIRST)["ams"], [])

    def test_saved_discovery_and_manual_bind(self):
        rows = []
        self.agent.set_on_ssdp_msg_fn(lambda raw: rows.append(json.loads(raw)))
        with patch.object(self.module, "_probe", return_value=self.view) as probe:
            self.assertTrue(self.agent.start_discovery(False, False))
            self.assertTrue(self.agent.start_discovery(True, False))
            self.assertEqual([row["dev_id"] for row in rows], [FIRST, SECOND])
            self.assertEqual(rows[0]["dev_ip"], "10.8.0.1:7125")
            self.assertTrue(all(row["connect_type"] == "lan" for row in rows))
            probe.assert_not_called()
            detect = DetectResult()
            self.assertEqual(self.agent.bind_detect("10.8.0.3", "secure", detect), -1)
            probe.assert_not_called()
            self.assertEqual(self.agent.bind_detect("10.8.0.1", "secure", detect), 0)
            self.assertEqual(
                (detect.dev_id, detect.connect_type, detect.bind_state),
                (FIRST, "lan", "free"),
            )
            probe.assert_called_once()

    def test_cloud_binding_and_certificate_checks_are_unsupported(self):
        devices = self.agent._devices()
        update = Mock()
        self.assertEqual(self.agent.check_cert(), -7020)
        self.assertEqual(self.agent.ping_bind("123456"), -7020)
        self.assertEqual(
            self.agent.bind("10.8.0.1", FIRST, "", "secure", "UTC", False, update),
            -7020,
        )
        self.assertEqual(self.agent.unbind(FIRST), -7020)
        update.assert_not_called()
        self.assertEqual(self.agent._devices(), devices)

    def test_sync_status_checks_preset_without_requiring_transfers(self):
        from dataclasses import replace

        devices = self.agent._devices()
        selected = devices[FIRST]
        check = self.module.sync_status
        self.assertEqual(check(selected, devices), "syncUnavailable")
        fields = {}
        self.orca.host.preset_bundle = lambda: types.SimpleNamespace(
            current_printer_preset=lambda: types.SimpleNamespace(
                config_value=fields.get
            )
        )
        self.assertEqual(check(selected, devices), "syncNone")
        fields.update(printer_agent="another")
        self.assertEqual(check(selected, devices), "syncOther")
        fields.update(printer_agent=self.module.AGENT_ID)
        self.assertEqual(check(selected, devices), "syncAddress")
        fields.update(print_host="http://10.8.0.1:7125")
        self.assertEqual(check(selected, devices), "syncMatch")
        self.assertEqual(check(devices[SECOND], devices), "syncMismatch")
        fields.update(printhost_port="9999")
        self.assertEqual(check(selected, devices), "syncAddress")
        fields.update(print_host="10.8.0.2")
        self.assertEqual(check(devices[SECOND], devices), "syncMatch")
        fields.update(print_host="10.8.0.1", printhost_port="")
        selected = devices[FIRST] = replace(selected, send_enabled=False)
        self.module.SEND_REGISTERED = False
        self.assertEqual(check(selected, devices), "syncMatch")
        devices[SECOND] = replace(devices[SECOND], host=selected.host)
        self.assertEqual(check(selected, devices), "syncAddress")
        fields.update(printhost_port="7125")
        self.assertEqual(check(selected, devices), "syncMatch")
        devices[SECOND] = replace(devices[SECOND], port=selected.port)
        self.assertEqual(check(selected, devices), "syncAddress")
        with patch.object(self.orca.printer_agent, "FilamentSyncMode", None):
            self.assertEqual(check(selected, devices), "syncUnavailable")

    def test_preset_binding_and_unsupported_commands(self):
        fields = {
            "printer_agent": "crealitycontrol",
            "print_host": "http://10.8.0.1:7125",
        }
        self.orca.host.preset_bundle = lambda: types.SimpleNamespace(
            current_printer_preset=lambda: types.SimpleNamespace(
                config_value=fields.get
            )
        )
        observed = []
        self.agent.set_on_ssdp_msg_fn(
            lambda raw: observed.append(json.loads(raw)["dev_id"])
        )
        self.assertTrue(self.agent.start_discovery(True, False))
        self.assertEqual(observed, [SECOND])
        with patch.object(self.module, "_probe", return_value=self.view):
            self.assertEqual(self.connect(FIRST, "10.8.0.2"), -1)
            self.assertEqual(self.connect(FIRST, "10.8.0.1", "8080"), -1)
            self.assertEqual(self.connect("10.8.0.1:7125", port="7125"), 0)
            self.assertEqual(self.agent.get_user_selected_machine(), "10.8.0.1:7125")
            self.assertEqual(
                self.agent.start_local_print(self.job(), None, None), -7020
            )
            self.assertEqual(
                self.agent.start_sdcard_print(self.job(), None, None), -7020
            )
            self.assertEqual(
                self.agent.send_message_to_printer(FIRST, "{}", 0, 0), -7010
            )

    def test_late_queue_and_lan_reselection_cannot_report_old_printer(self):
        scheduled = queue.Queue()
        connection = []
        emitted = []
        self.agent.set_queue_on_main_fn(scheduled.put)
        self.agent.set_on_local_connect_fn(lambda *args: connection.append(args))
        self.agent.set_on_local_message_fn(
            lambda dev_id, raw: emitted.append((dev_id, json.loads(raw)["print"]))
        )
        with patch.object(self.module, "_probe", return_value=self.view):
            self.assertEqual(self.connect(), 0)
            stale_connection = scheduled.get(timeout=2)
            stale_status = scheduled.get(timeout=2)
            self.assertEqual(self.agent.disconnect_printer(), 0)
            self.assertEqual(self.connect(SECOND, "10.8.0.2"), 0)
            stale_connection()
            stale_status()
            self.assertEqual(connection, [])
            self.assertEqual(emitted, [])
            scheduled.get(timeout=2)()
            scheduled.get(timeout=2)()
        self.assertEqual(connection, [(0, SECOND, "")])
        self.assertEqual(emitted[0][0], SECOND)
        status = emitted[0][1]
        self.assertEqual(status["gcode_state"], "RUNNING")
        self.assertEqual(status["mc_percent"], 25)
        self.assertEqual(status["nozzle_temper"], 195)
        self.assertFalse(status["sdcard"])
        self.assertFalse(status["support_send_to_sd"])
        self.assertEqual(status["home_flag"], 0)
        self.assertEqual(status["gcode_file"], "private-code.gcode")
        keyed_printer = self.agent._devices()[FIRST]
        keyed_status = json.loads(self.module._status(keyed_printer, self.view, False))
        self.assertEqual(keyed_status["print"]["gcode_file"], "[redacted].gcode")
        self.firmware.return_value = {"firmware_version": "2.0-private-code"}
        self.assertEqual(self.module._firmware_version(keyed_printer), "2.0-[redacted]")

    def test_queued_callbacks_are_dropped_when_saved_credential_changes(self):
        scheduled = queue.Queue()
        emitted = Mock()
        self.agent.set_queue_on_main_fn(scheduled.put)
        self.agent.set_on_local_connect_fn(emitted)
        self.agent.set_on_local_message_fn(emitted)
        with patch.object(self.module, "_probe", return_value=self.view):
            self.assertEqual(self.connect(), 0)
            stale_connection = scheduled.get(timeout=2)
            stale_status = scheduled.get(timeout=2)
            self.save_devices(credential="replacement")
            stale_connection()
            stale_status()
        emitted.assert_not_called()

    def test_probe_in_flight_dropped_on_unload(self):
        entered = threading.Event()
        release = threading.Event()
        emitted = Mock()

        def probe(device):
            entered.set()
            self.assertTrue(release.wait(2))
            return self.view

        self.agent.set_on_local_connect_fn(emitted)
        self.agent.set_on_local_message_fn(emitted)
        with patch.object(self.module, "_probe", side_effect=probe):
            try:
                self.assertEqual(self.connect(), 0)
                self.assertTrue(entered.wait(2))
                self.agent.on_unload()
            finally:
                release.set()
                self.finish_worker()
        emitted.assert_not_called()
        self.assertEqual(self.connect(), -1)

    def save_devices(self, credential="private-code"):
        from dataclasses import replace

        from _crealitycontrol_isolated.control import Device, Store

        first = Device.create(
            {
                "label": "Bench",
                "host": "10.8.0.1",
                "protocol": "moonraker",
                "api_key": credential,
            }
        )
        second = Device.create(
            {"label": "Desk", "host": "10.8.0.2", "protocol": "native"}
        )
        devices = {
            FIRST: replace(first, id=FIRST, send_enabled=True),
            SECOND: replace(second, id=SECOND),
        }
        store = Store(self.folder / "printers.json")
        store.save(devices, FIRST, store.page_revision)

    def test_verify_is_read_only_and_native_send_is_unavailable(self):
        with patch.object(
            self.module.Printer, "sample", return_value=self.view
        ) as sample:
            self.assertEqual(self.connect(), 0)
            self.assertEqual(
                self.agent.start_send_gcode_to_sdcard(self.job(), None, None, None), 0
            )
            self.transfer.send.assert_not_called()
            self.assertGreaterEqual(sample.call_count, 1)
            self.assertEqual(self.agent.disconnect_printer(), 0)
            self.assertEqual(self.connect(SECOND, "10.8.0.2"), 0)
            self.assertEqual(
                self.agent.start_send_gcode_to_sdcard(
                    self.job(SECOND, "10.8.0.2", "part"), None, None, None
                ),
                -7020,
            )
            self.transfer.send.assert_not_called()

    def test_moonraker_send_and_reselection_cancel(self):
        self.files.side_effect = None
        self.files.return_value = {"files": [], "truncated": False}
        with patch.object(self.module, "_probe", return_value=self.view):
            self.assertEqual(self.connect(), 0)
            job = self.job(project="part")
            self.assertEqual(
                self.agent.start_send_gcode_to_sdcard(job, None, lambda: True, None),
                -18,
            )
            self.transfer.send.assert_not_called()

            def send(device, params, update, cancelled):
                self.assertEqual(device.id, FIRST)
                self.assertIs(params, job)
                self.assertFalse(cancelled())
                self.assertEqual(self.agent.set_user_selected_machine(SECOND), 0)
                self.assertTrue(cancelled())
                return -18

            self.transfer.send.side_effect = send
            self.assertEqual(
                self.agent.start_send_gcode_to_sdcard(job, None, None, None), -18
            )
            self.transfer.send.assert_called_once()

    def test_moonraker_send_cancels_when_saved_key_changes(self):
        self.files.side_effect = None
        self.files.return_value = {"files": [], "truncated": False}
        progress = Mock()

        def send(device, params, update, cancelled):
            self.assertFalse(cancelled())
            self.save_devices(credential="replacement")
            self.assertTrue(cancelled())
            update(1, 25, "")
            return -18

        self.transfer.send.side_effect = send
        with patch.object(self.module, "_probe", return_value=self.view):
            self.assertEqual(self.connect(), 0)
            self.assertEqual(
                self.agent.start_send_gcode_to_sdcard(
                    self.job(project="part"), progress, None, None
                ),
                -18,
            )
        self.transfer.send.assert_called_once()
        progress.assert_not_called()

    def test_moonraker_storage_requires_a_verified_backend_and_transfer_module(self):
        device = self.agent._devices()[FIRST]
        self.files.side_effect = None
        self.files.return_value = {"files": [], "truncated": False}
        with patch.object(self.module, "SEND_REGISTERED", False):
            self.assertFalse(self.module._storage_ready(device))
        self.assertTrue(self.module._storage_ready(device))
        payload = json.loads(self.module._status(device, self.view, True))["print"]
        self.assertEqual(
            (payload["sdcard"], payload["home_flag"], payload["support_send_to_sd"]),
            (True, 256, True),
        )
        with patch.dict(sys.modules, {self.transfer.__name__: None}):
            self.assertFalse(self.module._storage_ready(device))
            with patch.object(self.module, "_probe", return_value=self.view):
                self.assertEqual(self.connect(), 0)
                self.assertEqual(
                    self.agent.start_send_gcode_to_sdcard(
                        self.job(project="part"), None, None, None
                    ),
                    -7020,
                )
        self.transfer.send.assert_not_called()

    def test_moonraker_send_requires_opt_in(self):
        from dataclasses import replace

        store = self.module.Store(self.folder / "printers.json")
        store.devices[FIRST] = replace(store.devices[FIRST], send_enabled=False)
        store.save(store.devices, FIRST, store.page_revision)
        with patch.object(self.module, "_probe", return_value=self.view):
            self.assertEqual(self.connect(), 0)
            self.assertEqual(
                self.agent.start_send_gcode_to_sdcard(
                    self.job(project="part"), None, None, None
                ),
                -7020,
            )
            self.assertFalse(self.module._storage_ready(store.devices[FIRST]))
        self.files.assert_not_called()
        self.transfer.send.assert_not_called()

    def test_pushall_rereads_the_active_preset_for_spooler_presets(self):
        updates = queue.Queue()
        self.agent.set_on_local_message_fn(
            lambda dev_id, raw: updates.put(json.loads(raw))
        )
        contexts = [("Creality Hi", "0.4"), ("Creality Hi", "0.6")]
        seen = []

        def spooler_ids(device, view, devices, folder, context):
            seen.append(context)
            return {}

        with (
            patch.object(self.module, "_probe", return_value=self.view),
            patch.object(self.module, "_preset_context", side_effect=contexts),
            patch.object(self.module, "_spooler_candidates", side_effect=spooler_ids),
        ):
            self.assertEqual(self.connect(), 0)
            self.assertIn("print", updates.get(timeout=2))
            self.assertEqual(
                self.agent.send_message_to_printer(
                    FIRST, '{"pushing":{"command":"pushall"}}', 0, 0
                ),
                0,
            )
            self.assertIn("print", updates.get(timeout=2))
        self.assertEqual(seen[0], contexts[0])
        self.assertEqual(seen[-1], contexts[1])

    def host_preset(self, **values):
        """OrcaSlicer's edited printer preset, bound to the Hi at 10.8.0.1, and the threads that read it."""
        fields = {
            "printer_agent": self.module.AGENT_ID,
            "print_host": "http://10.8.0.1:7125",
            "printer_model": "Creality Hi",
            "nozzle_diameter": "0.4",
            "inherits": "Creality Hi 0.4 nozzle",
            **values,
        }
        readers = []

        def read(key):
            readers.append(threading.current_thread())
            return fields.get(key)

        preset = types.SimpleNamespace(name="My Hi", is_system=False, config_value=read)
        roots, filaments = {}, {}
        for nozzle in ("0.4", "0.6"):
            root = f"Creality Hi {nozzle} nozzle"
            roots[root] = types.SimpleNamespace(
                name=root,
                is_system=True,
                config_value={
                    "printer_model": "Creality Hi",
                    "nozzle_diameter": nozzle,
                }.get,
            )
            name = f"_local/spooler/Hi {nozzle} PLA"
            filaments[name] = types.SimpleNamespace(
                name=name,
                is_compatible=True,
                config_value={"compatible_printers": json.dumps(root)}.get,
            )
        self.orca.host.preset_bundle = lambda: types.SimpleNamespace(
            current_printer_preset=lambda: preset,
            printers=types.SimpleNamespace(find_preset=roots.get),
            filaments=types.SimpleNamespace(
                find_preset=filaments.get, get_selected_preset_name=lambda: ""
            ),
        )
        return fields, readers

    def cfs_view(self):
        slot = {"id": 0, "state": 1, "type": "PLA", "name": "", "color": "#FFFFFF"}
        return {**self.view, "boxes": [{"id": 0, "slots": [slot]}]}

    @staticmethod
    def spooler_by_nozzle(device, view, devices, folder, context, *, cached_only=False):
        # Spooler labels with the nozzle when it knows two Hi presets: "Creality Hi 0.4" and "Creality Hi 0.6".
        if not context:
            return {}
        _, nozzle, _, _ = context
        return {
            (0, 0): (f"_local/spooler/Hi {nozzle} PLA", "SPL000000000" + nozzle[-1], 1)
        }

    def test_nozzle_change_without_reconnect_or_pushall_reaches_the_device_tab(self):
        # OrcaSlicer 2.5.4 changes the printer preset on its UI thread. For the same agent and address it calls
        # neither connect_printer nor pushall, so only the UI queue it gave the plugin sees the new preset.
        ui_jobs = queue.Queue()
        ui = threading.Thread(
            target=lambda: [job() for job in iter(ui_jobs.get, None)], daemon=True
        )
        ui.start()
        self.addCleanup(lambda: (ui_jobs.put(None), ui.join(timeout=2)))
        delivered = queue.Queue()
        self.agent.set_queue_on_main_fn(ui_jobs.put)
        self.agent.set_on_local_message_fn(
            lambda dev_id, raw: delivered.put(
                json.loads(raw)["print"]["ams"]["ams"][0]["tray"][0]["tray_info_idx"]
            )
        )
        connect = Mock(wraps=self.agent.connect_printer)
        pushall = Mock(wraps=self.agent.send_message_to_printer)
        self.agent.connect_printer, self.agent.send_message_to_printer = connect, pushall

        def on_ui(job):
            done = queue.Queue()
            ui_jobs.put(lambda: done.put(job()))
            return done.get(timeout=2)

        def change(new):
            # Statuses already queued before the change are delivered after it, as wx CallAfter does.
            def run():
                fields.update(new)
                return delivered.qsize()

            for _ in range(on_ui(run)):
                delivered.get()  # delivered before the change
            self.agent._wake.set()  # the next 3 s poll, sooner
            return delivered.get(timeout=5)

        want = {"0.4": "SPL0000000004", "0.6": "SPL0000000006"}
        for scenario, change_root in (
            ("user copy per nozzle", True),
            ("user copy with just the nozzle edited", False),
        ):
            with (
                self.subTest(scenario),
                patch.object(self.module, "_probe", return_value=self.cfs_view()),
                patch.object(
                    self.module,
                    "_spooler_candidates",
                    side_effect=self.spooler_by_nozzle,
                ),
            ):
                fields, readers = self.host_preset()
                try:
                    self.assertEqual(on_ui(self.connect), 0)
                    self.assertEqual(delivered.get(timeout=2), want["0.4"])
                    for new in ("0.6", "0.4"):
                        values = {"nozzle_diameter": new}
                        if change_root:
                            values["inherits"] = f"Creality Hi {new} nozzle"
                        expected = (
                            want[new] if change_root or new == "0.4" else "OFDSrzZ8"
                        )
                        self.assertEqual(change(values), expected)
                    self.assertEqual(connect.call_count, 1)
                    pushall.assert_not_called()
                    self.assertEqual({t.name for t in readers}, {ui.name})
                finally:
                    self.agent.disconnect_printer()
                    on_ui(lambda: None)
                    while not delivered.empty():
                        delivered.get()
                    connect.reset_mock()

    def test_late_ui_queue_runs_no_extra_calls_and_drops_old_preset_statuses(self):
        fields, readers = self.host_preset()
        scheduled = queue.Queue()
        delivered = []
        self.agent.set_queue_on_main_fn(scheduled.put)
        self.agent.set_on_local_message_fn(
            lambda dev_id, raw: delivered.append(
                json.loads(raw)["print"]["ams"]["ams"][0]["tray"][0]["tray_info_idx"]
            )
        )
        polled = threading.Semaphore(0)

        def spooler_ids(*args, cached_only=False):
            if not cached_only:
                polled.release()
            return self.spooler_by_nozzle(*args, cached_only=cached_only)

        with (
            patch.object(self.module, "_probe", return_value=self.cfs_view()),
            patch.object(self.module, "_spooler_candidates", side_effect=spooler_ids),
        ):
            self.assertEqual(self.connect(), 0)
            self.assertTrue(polled.acquire(timeout=2))
            fields.update(nozzle_diameter="0.6")  # the UI changes preset, then stalls
            reads = len(readers)
            for _ in range(3):
                self.agent._wake.set()
                self.assertTrue(polled.acquire(timeout=2))
            # One callable per poll (connection, then four statuses): no queued preset reads pile up.
            self.assertEqual(len(readers), reads)  # nothing read off the UI thread
            stalled = [scheduled.get(timeout=2) for _ in range(5)]
            for job in stalled:
                job()
            self.assertEqual(delivered, [])  # all four were built for the 0.4 preset
            self.assertTrue(polled.acquire(timeout=2))
            scheduled.get(timeout=2)()
            self.assertEqual(delivered, ["OFDSrzZ8"])
            # A status queued before unload or reconnection is dropped without reading the preset.
            self.agent._wake.set()
            late = scheduled.get(timeout=2)
            fields.update(nozzle_diameter="0.4")
            self.assertEqual(self.agent.disconnect_printer(), 0)
            reads = len(readers)
            late()
            self.assertEqual((delivered, len(readers)), (["OFDSrzZ8"], reads))

    def test_held_status_revalidates_spool_and_profile_id_per_slot(self):
        from test_spools import hi_view, row, source

        spools = self.module.spools
        peer = spools._mesh.Mesh("spooler", "Spooler", "0.48.5")
        self.addCleanup(peer.leave)

        def stock(sid, filament):
            return {
                "spool_source": source(
                    [
                        row(8, "Bench S1", colour="3DDF57"),
                        row(sid, "Bench S2", colour="FFFFFF", filament=filament),
                    ]
                )
            }

        peer.join(caps=stock(9, 32))
        _, readers = self.host_preset()
        bundle = self.orca.host.preset_bundle()
        self.orca.host.preset_bundle = lambda: bundle
        names = {sid: f"_local/spooler/Hi roll {sid}" for sid in (8, 9, 10)}
        filaments = {
            name: types.SimpleNamespace(
                name=name,
                is_compatible=True,
                config_value={"compatible_printers": '"Creality Hi 0.4 nozzle"'}.get,
            )
            for name in names.values()
        }
        bundle.filaments.find_preset = filaments.get
        ids = {
            # Spooler v0.48.5 IDs for (filament, "Creality Hi 0.4 nozzle", spool).
            names[8]: "SPL2EBE09DF93",
            names[9]: "SPLFDD4F7C9ED",
            names[10]: "SPL8BF6D4F714",
        }
        nozzle = "Creality Hi 0.4"
        by_filament = {"31": {nozzle: names[8]}, "32": {nozzle: names[9]}}
        by_spool = {"8": {nozzle: names[8]}, "9": {nozzle: names[9]}}
        self.agent._folder = (
            self.folder / "orca_plugins" / "plugin_data" / "crealitycontrol"
        )
        self.agent._folder.mkdir(parents=True)
        (self.agent._folder / "printers.json").write_bytes(
            (self.folder / "printers.json").read_bytes()
        )
        (self.folder / "system").mkdir()
        profiles = self.folder / "spooler" / "profiles.json"
        profiles.parent.mkdir()

        def publish():
            staged = profiles.with_suffix(".new")
            staged.write_text(
                json.dumps(
                    {
                        "version": 1,
                        "updated": int(peer.started),
                        "filaments": by_filament,
                        **({"spools": by_spool} if by_spool else {}),
                        "ids": ids,
                    }
                )
            )
            staged.replace(profiles)

        publish()
        scheduled = queue.Queue()
        delivered = []
        self.agent.set_queue_on_main_fn(scheduled.put)
        self.agent.set_on_local_message_fn(
            lambda dev_id, raw: delivered.append(
                [
                    tray["tray_info_idx"]
                    for tray in json.loads(raw)["print"]["ams"]["ams"][0]["tray"][:2]
                ]
            )
        )

        def held():
            self.agent._wake.set()
            return scheduled.get(timeout=2)

        def open_on_worker(*args, **kwargs):
            self.assertIsNot(threading.current_thread(), threading.main_thread())
            return open(*args, **kwargs)

        unchanged = ids[names[8]]
        generic = "OFDSrzZ8"
        with patch.object(self.module, "_probe", side_effect=lambda _: hi_view()):
            self.assertEqual(self.connect(), 0)
            scheduled.get(timeout=2)()  # connection
            scheduled.get(timeout=2)()
            self.assertEqual(delivered, [[unchanged, ids[names[9]]]])

            late = held()
            peer.update(caps=stock(9, 33))
            late()
            self.assertEqual(delivered[-1], [unchanged, generic])
            scheduled.get(timeout=2)()
            self.assertEqual(delivered[-1], [unchanged, generic])
            fresh = held()
            fresh()
            self.assertEqual(delivered[-1], [unchanged, generic])

            ids[names[9]] = "SPLC59397CE40"  # Same spool and name, now for filament 33.
            by_filament["33"] = by_filament.pop("32")
            publish()
            fresh = held()
            fresh()
            self.assertEqual(delivered[-1], [unchanged, ids[names[9]]])

            late = held()
            peer.update(caps=stock(10, 33))
            late()
            self.assertEqual(delivered[-1], [unchanged, generic])
            scheduled.get(timeout=2)()  # the stale slot wakes the worker
            self.assertEqual(delivered[-1], [unchanged, generic])
            held()()
            self.assertEqual(delivered[-1], [unchanged, generic])

            other_nozzle = "_local/spooler/Hi 0.6 roll 10"
            ids[other_nozzle] = "SPLF3C726D1E7"
            by_spool["10"] = {"Creality Hi 0.6": other_nozzle}
            publish()
            held()()
            self.assertEqual(delivered[-1], [unchanged, generic])

            by_spool["10"][nozzle] = names[10]
            publish()
            held()()
            self.assertEqual(delivered[-1], [unchanged, ids[names[10]]])

            by_spool.clear()
            by_filament["33"] = {nozzle: names[10]}
            ids[names[8]] = "SPL5AFF5B66DB"
            ids[names[10]] = "SPL5622CDF864"
            unchanged = ids[names[8]]
            publish()
            held()()
            self.assertEqual(delivered[-1], [unchanged, ids[names[10]]])

            peer.update(caps=stock(9, 33))
            held()()
            self.assertEqual(delivered[-1], [unchanged, ids[names[10]]])

            late = held()
            ids[names[10]] = "SPLABCDE12345"
            publish()
            self.assertIsNotNone(spools.read_profiles(self.agent._folder, peer.started))
            late()
            self.assertEqual(delivered[-1], [unchanged, generic])
            scheduled.get(timeout=2)()
            self.assertEqual(delivered[-1], [unchanged, "SPLABCDE12345"])

            late = held()
            ids[names[10]] = "SPLABCDE54321"
            publish()
            before = len(delivered)
            with patch.object(spools, "open", side_effect=open_on_worker, create=True):
                late()
                self.assertEqual(len(delivered), before)
                scheduled.get(timeout=2)()
            self.assertEqual(delivered[before:], [[unchanged, "SPLABCDE54321"]])
            self.assertEqual(set(readers), {threading.current_thread()})

    def test_without_a_ui_queue_the_worker_never_reads_the_preset(self):
        fields, readers = self.host_preset()
        updates = queue.Queue()
        self.agent.set_on_local_message_fn(
            lambda dev_id, raw: updates.put(
                json.loads(raw)["print"]["ams"]["ams"][0]["tray"][0]["tray_info_idx"]
            )
        )
        with (
            patch.object(self.module, "_probe", return_value=self.cfs_view()),
            patch.object(
                self.module, "_spooler_candidates", side_effect=self.spooler_by_nozzle
            ),
        ):
            self.assertEqual(self.connect(), 0)
            self.assertEqual(updates.get(timeout=2), "OFDSrzZ8")
            fields.update(nozzle_diameter="0.6", inherits="Creality Hi 0.6 nozzle")
            reads = len(readers)
            self.agent._wake.set()
            self.assertEqual(updates.get(timeout=2), "OFDSrzZ8")
            self.assertEqual(len(readers), reads)
            self.assertEqual(
                self.agent.send_message_to_printer(
                    FIRST, '{"pushing":{"command":"pushall"}}', 0, 0
                ),
                0,
            )
            self.assertEqual(updates.get(timeout=2), "OFDSrzZ8")

    def test_orca_automatic_lan_commands_use_only_status(self):
        updates = queue.Queue()
        self.agent.set_on_local_message_fn(
            lambda dev_id, raw: updates.put(json.loads(raw))
        )
        with patch.object(self.module, "_probe", return_value=self.view):
            self.assertEqual(self.connect(), 0)
            self.assertIn("print", updates.get(timeout=2))
            self.assertEqual(
                self.agent.send_message_to_printer(
                    FIRST, '{"info":{"command":"get_version"}}', 0, 0
                ),
                0,
            )
            version = updates.get(timeout=2)["info"]
            self.assertEqual(version["module"], [{"name": "ota", "sw_ver": "2.0"}])
            self.assertEqual(
                self.agent.send_message_to_printer(
                    FIRST, '{"pushing":{"command":"pushall"}}', 0, 0
                ),
                0,
            )
            self.assertIn("print", updates.get(timeout=2))
            self.assertEqual(
                self.agent.send_message_to_printer(
                    FIRST, '{"print":{"command":"gcode_line","param":"G28"}}', 0, 0
                ),
                -7010,
            )
