"""Creality Control and the real Spooler plugin in one process, one fake OrcaSlicer and one data folder.

Run by tests/test_spooler_joint.py in its own interpreter: Spooler's test loader replaces the `orca` module and
guards the network for the whole process. SPOOLER_SRC names a Spooler checkout or `git archive` of v0.48.5.
Spooler is the real producer: its mesh, spool_source capability, Spoolman read and profiles.json writer.
Spoolman and the printer are fakes on loopback or in memory. Every spool and printer here is synthetic.
"""

import copy
import importlib.util
import json
import os
import queue
import shutil
import sys
import tempfile
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"
SPOOLER_ROOT = Path(os.environ["SPOOLER_SRC"]).resolve()
# CI runs v0.48.5; SPOOLER_VERSION names another release when SPOOLER_SRC holds one.
SPOOLER_VERSION = os.environ.get("SPOOLER_VERSION") or "0.48.5"
FIRST, SECOND = "a" * 32, "b" * 32
TARGET = "Creality K2 Pro (0.4 nozzle)"


def load(name, path, **spec):
    found = importlib.util.spec_from_file_location(name, path, **spec)
    module = importlib.util.module_from_spec(found)
    sys.modules[name] = module
    found.loader.exec_module(module)
    return module


class FakeSpoolman:
    def __init__(self):
        self.spools = []
        self.calls = []
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self):
                fake.calls.append((self.command, self.path))
                if self.command == "GET" and self.path.split("?")[0] == "/api/v1/spool":
                    body = json.dumps(fake.spools).encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = answer

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()

    def writes(self):
        return [call for call in self.calls if call[0] != "GET"]


def spool(sid, fid, name, material, location, colour, remaining=650.0):
    return {
        "id": sid,
        "archived": False,
        "remaining_weight": remaining,
        "initial_weight": 1000.0,
        "location": location,
        "extra": {},
        "filament": {
            "id": fid,
            "name": name,
            "material": material,
            "color_hex": colour,
            "weight": 1000.0,
            "vendor": {"name": "Generic"},
        },
    }


def printer_presets(*nozzles):
    """Spooler's view of the printer presets: a Creality K2 Pro system preset per nozzle, each behind a user
    preset with its own host, the first one selected. Spooler's target_printers() labels them."""
    presets, users = [], []
    for n, nozzle in enumerate(nozzles):
        name = f"Creality K2 Pro ({nozzle} nozzle)"
        values = {"printer_model": "Creality K2 Pro", "nozzle_diameter": nozzle}
        presets.append(
            types.SimpleNamespace(
                name=name, is_system=True, is_visible=True, config_value=values.get
            )
        )
        values = {"inherits": name, "print_host": f"10.8.0.{n + 1}", "host_type": ""}
        users.append(
            types.SimpleNamespace(
                name="My " + name,
                is_system=False,
                is_visible=True,
                is_user=lambda: True,
                config_value=values.get,
            )
        )
    every = presets + users
    printers = types.SimpleNamespace(
        size=lambda: len(every),
        preset=every.__getitem__,
        find_preset=lambda name: next((p for p in every if p.name == name), None),
        selected_preset=lambda: users[0],
    )
    return types.SimpleNamespace(printers=printers)


class FakePrinter:
    """Answers status reads only. Any other call is a failure."""

    def __init__(self, view):
        self.view = view
        self.calls = []

    def sample(self, device, authorize=None, action=None):
        self.calls.append(("sample", device.id, authorize is not None))
        if authorize is not None:
            raise AssertionError("no printer command in this test")
        return copy.deepcopy(self.view)

    def __getattr__(self, name):
        raise AssertionError("unexpected printer call: " + name)


class JointTest(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="creality-joint-")).resolve()
        cls.data = cls.tmp / "OrcaSlicer"
        (cls.data / "system").mkdir(parents=True)
        cls.storage = cls.data / "orca_plugins" / "plugin_data" / "crealitycontrol"
        cls.storage.mkdir(parents=True)
        plugin_dir = cls.data / "orca_plugins" / "spooler"
        shutil.copytree(
            SPOOLER_ROOT / "plugin" / "spooler",
            plugin_dir,
            ignore=shutil.ignore_patterns("__pycache__"),
        )
        loader = load(
            "spooler_test_loader", SPOOLER_ROOT / "tests" / "plugin_loader.py"
        )
        loader.install_network_guard()
        for key in ("HOME", "APPDATA", "XDG_CONFIG_HOME"):
            os.environ[key] = str(cls.tmp / "home")
        cls.orca = orca = loader._stub_orca()
        # OrcaSlicer's edited printer preset; a test may change it as the UI does.
        cls.fields = {
            "printer_agent": "crealitycontrol",
            "print_host": "10.8.0.1",
            "printhost_port": "",
            "printer_model": "Creality K2 Pro",
            "nozzle_diameter": "0.4",
            "inherits": TARGET,
        }
        preset = types.SimpleNamespace(
            name="My K2 Pro", is_system=False, config_value=cls.fields.get
        )
        cls.filaments = {}
        printers = printer_presets("0.4", "0.6").printers
        orca.host.plugin = types.SimpleNamespace(storage=lambda: str(cls.storage))
        orca.host.app_info = lambda: {"language": "en"}
        orca.host.preset_bundle = lambda: types.SimpleNamespace(
            current_printer_preset=lambda: preset,
            printers=printers,
            filaments=types.SimpleNamespace(
                find_preset=cls.filaments.get, get_selected_preset_name=lambda: ""
            ),
        )
        orca.request_permissions = lambda **values: None
        orca.printer_agent = types.SimpleNamespace(
            PrinterAgentBase=type("Base", (), {}),
            AgentInfo=lambda *a: a,
            FilamentSyncMode=types.SimpleNamespace(Subscription=object()),
        )
        package = load(
            "spooler_plugin_joint",
            plugin_dir / "__init__.py",
            submodule_search_locations=[str(plugin_dir)],
        )
        cls.sp = loader.Plugin(package)
        sys.path.insert(0, str(ROOT))
        import crealitycontrol

        cls.cc = crealitycontrol

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.filaments.clear()
        self.assertEqual(self.sp.PLUGIN_VERSION, SPOOLER_VERSION)
        self.assertEqual(Path(self.sp._orca_data_dir()), self.data)
        self.fake = FakeSpoolman()
        self.addCleanup(self.fake.close)
        settings = mock.patch.object(
            self.sp,
            "get_settings",
            return_value={
                "spool_source": "spoolman",
                "spoolman_url": self.fake.url,
                "low_stock_grams": 100,
            },
        )
        settings.start()
        self.addCleanup(settings.stop)
        beat = mock.patch.object(self.sp, "PEER_BEAT", 3600.0)
        beat.start()
        self.addCleanup(beat.stop)
        for name in ("printers.json",):
            (self.storage / name).write_text(
                json.dumps(
                    {
                        "schema": 1,
                        "selected": FIRST,
                        "devices": [
                            {
                                "id": FIRST,
                                "label": "Workshop K2",
                                "host": "10.8.0.1",
                                "protocol": "native",
                                "port": 9999,
                                "api_key": "",
                                "camera_port": 0,
                                "enabled": False,
                                "send_enabled": False,
                            },
                            {
                                "id": SECOND,
                                "label": "Bench Hi",
                                "host": "10.8.0.2",
                                "protocol": "moonraker",
                                "port": 7125,
                                "api_key": "",
                                "camera_port": 0,
                                "enabled": False,
                                "send_enabled": False,
                            },
                        ],
                    }
                )
            )
        raw = json.loads((FIXTURES / "multi_cfs_sample.json").read_text())
        self.view = self.cc.protocol.native_view({"state": 0, **raw})
        self.fake.spools = [
            # Colours are the ones the sample reports at each position (#0RRGGBB on the K2).
            spool(11, 31, "Matte Black", "PLA", "Workshop K2 S1", "FF5500"),
            spool(12, 32, "Orange", "PLA", "workshop k2  s2", "00AA55"),
            spool(13, 33, "Clear", "PETG", "Workshop K2 S14", "00FF00"),
            spool(14, 34, "Grey", "ABS", "Workshop K2 S5", "808080"),  # unit 2 is off
            spool(15, 35, "Blue", "PLA", "Workshop K2 S9", "FFFFFF"),
            spool(16, 36, "Blue", "PLA", "Workshop K2 S9", "FFFFFF"),  # two at S9
            spool(17, 37, "Bench", "PLA", "Bench Hi S1", "FFFFFF"),
            spool(18, 38, "Shelf", "PLA", "Shelf 3", "222222"),
        ]

    def start_spooler(self):
        self.sp._peer.update(users=0, thread=None, stop=None)
        self.sp.start_presence()
        self.addCleanup(lambda: self.sp._peer["users"] and self.sp.stop_presence())
        self.assertTrue(self.sp.get_spools(self.fake.url)["ok"])

    def open_page(self):
        page = self.cc.CrealityPage()
        posted = []
        page.post_message = posted.append
        page.on_load()
        self.addCleanup(page.on_unload)
        printer = FakePrinter(self.view)
        page.bridge.control.printer = printer
        return page, posted, printer

    def status(self, page, posted, device=FIRST):
        ident = len(posted) + 100
        page.on_message({"id": ident, "type": "status", "args": {"device": device}})
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            reply = next((m for m in posted if m.get("id") == ident), None)
            if reply:
                self.assertNotIn("error", reply)
                return reply["result"]
            time.sleep(0.01)
        self.fail("no status reply")

    def test_spooler_stock_reaches_physical_cfs_positions(self):
        self.start_spooler()
        page, posted, printer = self.open_page()
        result = self.status(page, posted)
        self.assertEqual(result["spooler"], {"state": "ok", "age": 0, "unplaced": 1})
        shown = {
            4 * box["id"] + slot["id"] + 1: slot
            for box in result["boxes"]
            for slot in box["slots"]
        }
        self.assertEqual(
            shown[1]["spool"], {"id": 11, "name": "Matte Black", "grams": 650}
        )
        self.assertEqual(shown[2]["spool"]["id"], 12)
        self.assertEqual(shown[14]["spool"]["id"], 13)
        self.assertEqual(shown[9]["spool_state"], "ambiguous")
        self.assertNotIn("spool", shown[9])
        text = json.dumps(result)
        for private in (self.fake.url, "Shelf", "Bench", "location", "10.8.0.1"):
            self.assertNotIn(private, text)
        # Spooler reads Creality Control's printers from the mesh and never binds their names elsewhere.
        peer = self.sp._read_peer("crealitycontrol")
        self.assertEqual(
            sorted(name for _, name in self.sp.peer_locations(peer, "crealitycontrol")),
            ["Bench Hi", "Workshop K2"],
        )
        self.assertEqual(peer["printers"], [])
        self.assertEqual(self.fake.writes(), [])
        self.assertEqual({call[2] for call in printer.calls}, {False})

    def test_device_reports_spooler_preset_from_real_profiles(self):
        self.start_spooler()
        name = "Generic Matte Black @Creality K2 Pro"
        fid = self.sp.spooler_filament_id((31, TARGET))
        # Spooler names the nozzle only when it knows two presets of the model.
        printers = self.sp.target_printers(printer_presets("0.4", "0.6"))
        labels = {p["target"]: p["label"] for p in printers}
        self.assertEqual(labels[TARGET], "Creality K2 Pro 0.4")
        self.sp.publish_profiles(
            {(31, TARGET): name}, printers, {name + ".json": {"filament_id": fid}}
        )
        loaded_name = "_local/spooler/" + name
        self.filaments[loaded_name] = types.SimpleNamespace(
            name=loaded_name,
            is_compatible=True,
            config_value={"compatible_printers": json.dumps(TARGET)}.get,
        )
        agent = self.cc.agent
        devices = self.cc.control.Store(self.storage / "printers.json").devices
        device = devices[FIRST]
        context = agent._preset_context(device)
        self.assertEqual(context, ("Creality K2 Pro", "0.4", "My K2 Pro", TARGET))
        view = copy.deepcopy(self.view)
        candidates = agent._spooler_candidates(
            device, view, devices, self.storage, context
        )
        self.assertEqual(candidates, {(0, 0): (loaded_name, fid, 11)})
        ids = agent._compatible_spooler_ids(candidates, context)
        self.assertEqual(ids, {(0, 0): fid})
        trays = agent._ams(device, view, ids)["ams"][0]["tray"]
        self.assertEqual(
            [t["tray_info_idx"] for t in trays],
            [fid, "OFDSrzZ8", "OFYPdQJh", "OFY9muEs"],
        )
        self.assertIsNone(
            agent._preset_context(devices[SECOND])
        )  # the preset points at the other printer
        self.assertEqual(
            agent._spooler_candidates(
                device, copy.deepcopy(self.view), devices, self.storage, None
            ),
            {},
        )
        # In per-spool mode the filament table carries only the lowest spool ID.
        by_spool = {(31, TARGET, 7): name + " #7", (31, TARGET, 11): name + " #11"}
        files = {
            preset + ".json": {"filament_id": self.sp.spooler_filament_id(key)}
            for key, preset in by_spool.items()
        }
        self.sp.publish_profiles(by_spool, printers, files)
        spool_name = "_local/spooler/" + by_spool[31, TARGET, 11]
        spool_id = self.sp.spooler_filament_id((31, TARGET, 11))
        self.filaments[spool_name] = types.SimpleNamespace(
            name=spool_name,
            is_compatible=True,
            config_value={"compatible_printers": json.dumps(TARGET)}.get,
        )
        candidates = agent._spooler_candidates(
            device, copy.deepcopy(self.view), devices, self.storage, context
        )
        self.assertEqual(candidates, {(0, 0): (spool_name, spool_id, 11)})
        self.assertEqual(
            agent._compatible_spooler_ids(candidates, context), {(0, 0): spool_id}
        )
        other_spool = {(31, TARGET, 7): by_spool[31, TARGET, 7]}
        self.sp.publish_profiles(other_spool, printers, files)
        self.assertEqual(
            agent._spooler_candidates(device, view, devices, self.storage, context), {}
        )
        # One K2 Pro preset: the label is the model alone and proves no nozzle, so Generic stays.
        printers = self.sp.target_printers(printer_presets("0.4"))
        self.assertEqual(printers[0]["label"], "Creality K2 Pro")
        self.sp.publish_profiles(
            {(31, TARGET): name}, printers, {name + ".json": {"filament_id": fid}}
        )
        profiles = json.loads((self.data / "spooler" / "profiles.json").read_text())
        self.assertEqual(
            profiles["filaments"], {"31": {"Creality K2 Pro": "_local/spooler/" + name}}
        )
        view = copy.deepcopy(self.view)
        self.assertEqual(
            agent._spooler_candidates(device, view, devices, self.storage, context), {}
        )
        trays = agent._ams(device, view)["ams"][0]["tray"]
        self.assertEqual(trays[0]["tray_info_idx"], "OFDSrzZ8")

    def test_device_tab_follows_a_nozzle_change_without_reconnect_or_pushall(self):
        # OrcaSlicer changes the printer preset on its UI thread and, for the same agent and address, neither
        # reconnects nor asks for pushall. The agent's statuses go through the UI queue the host gave it.
        self.start_spooler()
        printers = self.sp.target_printers(printer_presets("0.4", "0.6"))
        targets = {p["label"]: p["target"] for p in printers}
        self.assertEqual(sorted(targets), ["Creality K2 Pro 0.4", "Creality K2 Pro 0.6"])
        names, files, want = {}, {}, {}
        for nozzle in ("0.4", "0.6"):
            key = (31, targets["Creality K2 Pro " + nozzle])
            names[key] = f"Generic Matte Black {nozzle} @Creality K2 Pro"
            want[nozzle] = self.sp.spooler_filament_id(key)
            files[names[key] + ".json"] = {"filament_id": want[nozzle]}
            name = "_local/spooler/" + names[key]
            self.filaments[name] = types.SimpleNamespace(
                name=name,
                is_compatible=True,
                config_value={"compatible_printers": json.dumps(key[1])}.get,
            )
        self.assertNotEqual(want["0.4"], want["0.6"])
        self.sp.publish_profiles(names, printers, files)
        fields = dict(self.fields)
        self.addCleanup(self.fields.update, fields)

        ui_jobs = queue.Queue()
        ui = threading.Thread(
            target=lambda: [job() for job in iter(ui_jobs.get, None)], daemon=True
        )
        ui.start()
        self.addCleanup(lambda: (ui_jobs.put(None), ui.join(timeout=2)))

        def on_ui(job):
            done = queue.Queue()
            ui_jobs.put(lambda: done.put(job()))
            return done.get(timeout=5)

        delivered = queue.Queue()
        agent = self.cc.agent.CrealityAgent()
        agent.on_load()
        self.addCleanup(agent.on_unload)
        agent.set_queue_on_main_fn(ui_jobs.put)
        agent.set_on_local_message_fn(
            lambda dev_id, raw: delivered.put(
                json.loads(raw)["print"]["ams"]["ams"][0]["tray"][0]["tray_info_idx"]
            )
        )
        probe = mock.patch.object(
            self.cc.agent, "_probe", side_effect=lambda d: copy.deepcopy(self.view)
        )
        probe.start()
        self.addCleanup(probe.stop)
        firmware = mock.patch.object(self.cc.agent, "_firmware_version", return_value="")
        firmware.start()
        self.addCleanup(firmware.stop)
        params = types.SimpleNamespace(
            dev_id=FIRST, host="10.8.0.1", port="", use_ssl=False
        )
        self.assertEqual(on_ui(lambda: agent.connect_printer(params)), 0)
        self.assertEqual(delivered.get(timeout=5), want["0.4"])
        for old, new in (("0.4", "0.6"), ("0.6", "0.4")):

            def change(nozzle=new):
                self.fields.update(
                    nozzle_diameter=nozzle,
                    inherits=targets["Creality K2 Pro " + nozzle],
                )
                return delivered.qsize()

            for _ in range(on_ui(change)):
                delivered.get()  # delivered before the change
            agent._wake.set()  # the next 3 s poll, sooner
            self.assertEqual(
                delivered.get(timeout=5), want[new], f"after {old} to {new}"
            )

        def update_filaments(update, expected):
            def change():
                update()
                return delivered.qsize()

            for _ in range(on_ui(change)):
                delivered.get()
            agent._wake.set()
            self.assertEqual(delivered.get(timeout=5), expected)

        name = "_local/spooler/" + names[(31, TARGET)]
        saved = self.filaments[name]
        update_filaments(lambda: self.filaments.pop(name), "OFDSrzZ8")
        other_root = types.SimpleNamespace(
            name=name,
            is_compatible=True,
            config_value={
                "compatible_printers": '"Creality K2 Pro HF (0.4 nozzle)"'
            }.get,
        )
        update_filaments(lambda: self.filaments.update({name: other_root}), "OFDSrzZ8")
        update_filaments(lambda: self.filaments.update({name: saved}), want["0.4"])
        self.assertEqual(self.fake.writes(), [])

    def test_fallback_unload_and_reload(self):
        page, posted, _ = self.open_page()
        self.assertEqual(self.status(page, posted)["spooler"], {"state": "absent"})
        self.start_spooler()
        self.assertEqual(self.status(page, posted)["spooler"]["state"], "ok")
        self.sp.stop_presence()
        result = self.status(page, posted)
        self.assertEqual(result["spooler"], {"state": "absent"})
        self.assertFalse(
            any("spool" in s for box in result["boxes"] for s in box["slots"])
        )
        self.start_spooler()
        page.on_unload()
        self.assertIsNone(self.sp._read_peer("crealitycontrol"))
        again, posted, _ = self.open_page()
        self.assertIsNotNone(self.sp._read_peer("crealitycontrol"))
        self.assertEqual(self.status(again, posted)["spooler"]["state"], "ok")
        # Stale stock is refused: Spooler's last read is more than 120 s old.
        with mock.patch("time.time", return_value=time.time() + 121):
            self.assertEqual(self.status(again, posted)["spooler"]["state"], "stale")
        self.assertEqual(
            json.loads((self.storage / "printers.json").read_text())["selected"], FIRST
        )
        self.assertEqual(
            sorted(p.name for p in self.storage.iterdir()), ["printers.json"]
        )
        self.assertFalse((self.data / "crealitycontrol").exists())
        self.assertEqual(self.fake.writes(), [])

    def test_current_spooler_before_its_first_read_is_waiting(self):
        page, posted, _ = self.open_page()
        self.sp._peer.update(users=0, thread=None, stop=None)
        self.sp.start_presence()
        self.addCleanup(lambda: self.sp._peer["users"] and self.sp.stop_presence())
        result = self.status(page, posted)
        self.assertEqual(result["spooler"], {"state": "waiting"})
        self.assertFalse(
            any("spool" in s for box in result["boxes"] for s in box["slots"])
        )
        self.assertTrue(self.sp.get_spools(self.fake.url)["ok"])
        self.assertEqual(self.status(page, posted)["spooler"]["state"], "ok")
        self.assertEqual(self.fake.writes(), [])

    def test_stored_twin_names_keep_spools_hidden(self):
        path = self.storage / "printers.json"
        data = json.loads(path.read_text())
        data["devices"][1].update(label="workshop   k2", protocol="native", port=9999)
        path.write_text(json.dumps(data))
        stored = path.read_text()
        self.start_spooler()
        page, posted, _ = self.open_page()
        result = self.status(page, posted)
        self.assertEqual(result["spooler"]["state"], "collision")
        self.assertFalse(
            any("spool" in s for box in result["boxes"] for s in box["slots"])
        )
        self.assertEqual(path.read_text(), stored)
        self.assertEqual(self.fake.writes(), [])

    def test_other_printer_and_a_name_used_by_two_plugins(self):
        self.start_spooler()
        page, posted, _ = self.open_page()
        args = {"device": SECOND, "revision": page.bridge.control.store.page_revision}
        page.on_message({"id": 1, "type": "select", "args": args})
        deadline = time.monotonic() + 5
        while not any(m.get("id") == 1 for m in posted) and time.monotonic() < deadline:
            time.sleep(0.01)
        hi = {
            "state": "connect",
            "T1": {
                "state": "connect",
                "material_type": ["000001"] * 4,
                "color_value": ["0FFFFFF"] * 4,
            },
        }
        page.bridge.control.printer.view = self.cc.protocol.moonraker_view(
            {"eventtime": 1, "status": {"print_stats": {"state": "standby"}, "box": hi}}
        )
        result = self.status(page, posted, SECOND)
        self.assertEqual(result["boxes"][0]["slots"][0]["spool"]["id"], 17)
        self.assertEqual(sum("spool" in s for s in result["boxes"][0]["slots"]), 1)
        other = self.sp._mesh.Mesh("kobracontrol", "Kobra Control", "0.37.0")
        other.join(
            printers=[{"host": "10.8.0.9", "name": "Bench Hi", "family": "kobra-lan"}]
        )
        self.addCleanup(other.leave)
        result = self.status(page, posted, SECOND)
        self.assertEqual(result["spooler"]["state"], "collision")
        self.assertFalse(any("spool" in s for s in result["boxes"][0]["slots"]))


if __name__ == "__main__":
    unittest.main()
