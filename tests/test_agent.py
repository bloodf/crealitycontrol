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
            PrinterAgentBase=type("Base", (), {}), AgentInfo=AgentInfo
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
        Store(self.folder / "printers.json").save(devices, FIRST)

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
        store.save(store.devices, FIRST)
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
