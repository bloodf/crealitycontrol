import json
import multiprocessing
import stat
import tempfile
import unittest
from pathlib import Path
from queue import Queue
from unittest.mock import Mock, patch

from crealitycontrol import PageBridge
from crealitycontrol.control import MAX_CONFIG_BYTES, Control, Device, Fault, Store
from crealitycontrol.protocol import Printer, moonraker_view, native_view


class FakePrinter:
    def __init__(self):
        self.started = 420
        self.state = 1
        self.job = "jobs/gear.gcode"
        self.calls = []

    def sample(self, device, authorize=None, action=None):
        data = native_view(
            {
                "state": self.state,
                "printFileName": self.job,
                "printStartTime": self.started,
            }
        )
        if authorize:
            authorize(data)
            self.calls.append((device.id, action))
        return data


def mutate(control, kind, args):
    return control.handle(kind, {**args, "revision": control.store.page_revision})


def concurrent_save(path, barrier, replies, index):
    control = Control(Store(path))
    barrier.wait(timeout=10)
    try:
        mutate(
            control, "save", {"label": f"Bench {index}", "host": f"192.168.2.{index}"}
        )
    except Fault as exc:
        replies.put(str(exc))
    else:
        replies.put("saved")


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "printers.json"
        self.store = Store(self.path)
        self.printer = FakePrinter()
        self.control = Control(self.store, self.printer)
        self.saved = mutate(
            self.control, "save", {"label": "Workshop", "host": "192.168.2.100"}
        )
        self.id = self.saved["selected"]

    def moonraker(self):
        saved = mutate(
            self.control,
            "save",
            {
                "device": self.id,
                "label": "Bench",
                "protocol": "moonraker",
                "api_key": "SECRET",
                "send_enabled": True,
                "enabled": True,
            },
        )
        self.assertFalse(saved["printers"][0]["send_enabled"])
        self.assertFalse(saved["printers"][0]["enabled"])
        return {"device": self.id}

    def test_send_is_separate_persistent_and_target_specific(self):
        with self.assertRaisesRegex(Fault, "unsupported"):
            mutate(self.control, "send_settings", {"device": self.id, "enabled": True})
        args = self.moonraker()
        mutate(self.control, "send_settings", {**args, "enabled": True})
        device = Store(self.path).devices[self.id]
        self.assertTrue(device.send_enabled)
        self.assertFalse(device.enabled)
        edits = {**args, "label": "New label", "protocol": "moonraker"}
        mutate(self.control, "save", edits)
        self.assertTrue(Store(self.path).devices[self.id].send_enabled)
        for change in (
            {"host": "10.1.2.3"},
            {"port": 7126},
            {"api_key": "another"},
            {"clear_key": True},
            {"protocol": "native"},
        ):
            self.assertFalse(Device.create({**edits, **change}, device).send_enabled)
        mutate(self.control, "controls", {**args, "enabled": True})
        mutate(self.control, "send_settings", {**args, "enabled": False})
        restored = Store(self.path).devices[self.id]
        self.assertTrue(restored.enabled)
        self.assertFalse(restored.send_enabled)
        mutate(self.control, "save", {"host": "10.1.2.3", "label": "Other"})
        with self.assertRaisesRegex(Fault, "target_changed"):
            mutate(self.control, "send_settings", {**args, "enabled": True})

    def test_send_setting_missing_or_malformed(self):
        old = json.loads(self.path.read_text())
        del old["devices"][0]["send_enabled"]
        self.path.write_text(json.dumps(old))
        self.assertFalse(Store(self.path).devices[self.id].send_enabled)
        for invalid in (True, "true", 1, None):
            old["devices"][0]["send_enabled"] = invalid
            self.path.write_text(json.dumps(old))
            with self.assertRaisesRegex(Fault, "storage"):
                Store(self.path)

    def test_metadata_is_read_only_for_current_unredacted_listing(self):
        args = self.moonraker()
        path = "jobs/plate.gcode"
        file = {**args, "path": path}
        self.printer.files = Mock(
            return_value={
                "truncated": False,
                "files": [
                    {"path": "SECRET.gcode"},
                    {"path": "192.168.2.100.gcode"},
                    {"path": path},
                ],
            }
        )
        self.printer.file_metadata = Mock(
            return_value={"path": path, "slicer": "SECRET"}
        )
        with self.assertRaisesRegex(Fault, "invalid_file"):
            self.control.handle("metadata", file)
        listing = self.control.handle("files", args)
        self.assertEqual(listing, {"truncated": False, "files": [{"path": path}]})
        with self.assertRaisesRegex(Fault, "invalid_file"):
            self.control.handle("metadata", {**file, "path": "SECRET.gcode"})
        metadata = self.control.handle("metadata", file)
        self.assertEqual(metadata, {"path": path, "slicer": "[redacted]"})
        with (
            patch.object(self.printer, "sample", side_effect=Fault("offline")),
            self.assertRaisesRegex(Fault, "offline"),
        ):
            self.control.handle("status", args)
        with self.assertRaisesRegex(Fault, "invalid_file"):
            self.control.handle("metadata", file)
        self.printer.file_metadata.assert_called_once()
        self.assertEqual(self.printer.calls, [])

    def test_project_on_caller_thread_and_private_echoes(self):
        args = self.moonraker()
        self.printer.info = Mock(return_value={"model": "SECRET-192.168.2.100"})
        self.assertEqual(
            self.control.handle("info", args), {"model": "[redacted]-[redacted]"}
        )
        self.printer.job = "SECRET-192.168.2.100.gcode"
        status = self.control.handle("status", args)
        self.assertNotIn("SECRET", str(status))
        self.assertNotIn("192.168.2.100", str(status))
        messages = []
        bridge = PageBridge(messages.append, self.control)
        with (
            patch("crealitycontrol.Thread", side_effect=AssertionError),
            patch("crealitycontrol.project.read", return_value={"slots": []}) as read,
        ):
            bridge.receive({"type": "project", "id": 1, "args": args})
            bridge.receive({"type": "project", "id": 2, "args": {"device": "xyz"}})
            read.assert_called_once()
        self.assertEqual(messages[0]["result"], {"slots": []})
        self.assertEqual(messages[1]["error"], "select_printer")
        self.assertFalse(bridge.busy.locked())

    def test_sync_on_host_thread_and_profile_readout_redacts_echoes(self):
        args = self.moonraker()
        messages = Queue()
        bridge = PageBridge(messages.put, self.control)
        with (
            patch("crealitycontrol.Thread", side_effect=AssertionError),
            patch(
                "crealitycontrol.agent.sync_status", return_value="syncMatch"
            ) as read,
        ):
            bridge.receive({"type": "sync_status", "id": 1, "args": args})
            bridge.receive({"type": "sync_status", "id": 2, "args": {"device": "bad"}})
            read.assert_called_once_with(
                self.store.devices[self.id], self.store.devices
            )
        self.assertEqual(messages.get(timeout=1)["result"], "syncMatch")
        self.assertEqual(messages.get(timeout=1)["error"], "select_printer")
        slot = {"id": 1, "state": 1, "type": "PETG", "color": "#010203"}
        echo = "SECRET-192.168.2.100"
        self.printer.sample = Mock(
            return_value={
                "boxes": [{"slots": [slot, dict(slot, id=2, name=echo)]}],
                "external": dict(slot, name=echo),
            }
        )
        bridge.receive({"type": "status", "id": 3, "args": args})
        result = messages.get(timeout=2)["result"]
        self.assertNotIn("SECRET", str(result))
        self.assertNotIn("192.168.2.100", str(result))
        first, second = result["boxes"][0]["slots"]
        self.assertEqual(first["profile"]["name"], "Generic PETG @System")
        self.assertEqual(first["profile"]["material"], "PETG")
        self.assertEqual(second["profile"]["status"], "unknown")
        self.assertNotIn("profile", result["external"])
        self.assertNotIn("profile", slot)
        self.assertFalse(bridge.busy.locked())

    def test_address_validation(self):
        for host in (
            "127.0.0.1",
            "8.8.8.8",
            "169.254.169.254",
            "printer.lan",
            "http://192.168.2.100",
            "192.168.2.100:80",
            "10.1.2.255",
            "10.1.2.0",
        ):
            with self.subTest(host=host), self.assertRaises(Fault):
                Device.create({"label": "A", "host": host})
        self.assertEqual(
            Device.create({"label": "A", "host": "172.16.12.7"}).port, 9999
        )

    def test_names_compare_like_spoolman_locations(self):
        saved = mutate(
            self.control, "save", {"label": " Oficina  K2 ", "host": "192.168.2.101"}
        )
        twin = saved["selected"]
        self.assertEqual(saved["printers"][1]["label"], "Oficina  K2")
        stored = self.path.read_text()
        for label in ("oficina k2", "OFICINA   K2", "  oficina k2  "):
            with self.subTest(label=label):
                with self.assertRaisesRegex(Fault, "^duplicate_printer$"):
                    mutate(
                        self.control, "save", {"label": label, "host": "192.168.2.102"}
                    )
                with self.assertRaisesRegex(Fault, "^duplicate_printer$"):
                    mutate(self.control, "save", {"device": self.id, "label": label})
                self.assertEqual(self.path.read_text(), stored)
        renamed = mutate(
            self.control, "save", {"device": twin, "label": "oficina   k2"}
        )
        self.assertEqual(renamed["printers"][1]["label"], "oficina   k2")

    def test_stored_twin_names_load_unchanged_and_rename_resolves(self):
        twin = "c" * 32
        old = json.loads(self.path.read_text())
        old["devices"][0]["label"] = "K2 Oficina"
        old["devices"].append(
            {
                **old["devices"][0],
                "id": twin,
                "label": "k2   oficina",
                "host": "192.168.2.101",
            }
        )
        data = json.dumps(old)
        self.path.write_text(data)
        control = Control(Store(self.path), self.printer)
        self.assertEqual(
            [p["label"] for p in control.handle("config", {})["printers"]],
            ["K2 Oficina", "k2   oficina"],
        )
        with self.assertRaisesRegex(Fault, "^duplicate_printer$"):
            mutate(
                control, "save", {"device": twin, "label": "k2   oficina", "port": 9998}
            )
        self.assertEqual(self.path.read_text(), data)
        mutate(control, "save", {"device": twin, "label": "K2 Bancada"})
        devices = Store(self.path).devices
        self.assertEqual(
            json.loads(self.path.read_text())["devices"][0], old["devices"][0]
        )
        self.assertEqual(
            {k: (d.label, d.host) for k, d in devices.items()},
            {
                self.id: ("K2 Oficina", "192.168.2.100"),
                twin: ("K2 Bancada", "192.168.2.101"),
            },
        )

    def test_concurrent_processes_cannot_overwrite_each_other(self):
        ctx = multiprocessing.get_context("spawn")
        barrier, replies = ctx.Barrier(2), ctx.Queue()
        workers = [
            ctx.Process(target=concurrent_save, args=(self.path, barrier, replies, i))
            for i in (1, 2)
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=15)
            self.assertEqual(worker.exitcode, 0)
        self.assertCountEqual(
            [replies.get(timeout=1) for _ in workers], ["saved", "config_changed"]
        )
        self.assertEqual(len(Store(self.path).devices), 2)

    def test_legacy_file_without_revision_is_preserved_until_a_successful_save(self):
        legacy = json.loads(self.path.read_text())
        del legacy["revision"]
        self.path.write_text(json.dumps(legacy))
        first, second = Control(Store(self.path)), Control(Store(self.path))
        view = first.handle("config", {})
        self.assertNotEqual(view["revision"], self.saved["revision"])
        self.assertEqual(view, {**self.saved, "revision": first.store.page_revision})
        self.assertEqual(json.loads(self.path.read_text()), legacy)
        mutate(first, "save", {"label": "New", "host": "192.168.2.101"})
        updated = self.path.read_bytes()
        self.assertTrue(json.loads(updated)["revision"])
        with self.assertRaisesRegex(Fault, "^config_changed$"):
            mutate(second, "remove", {"device": self.id})
        self.assertEqual(self.path.read_bytes(), updated)
        self.assertEqual(second.store.public(), first.store.public())

    def test_lost_conflict_cannot_authorize_or_edit_a_replacement(self):
        self.moonraker()
        legacy = json.loads(self.path.read_text())
        del legacy["revision"]
        self.path.write_text(json.dumps(legacy))
        shown = self.control.handle("config", {})
        self.assertRegex(shown["revision"], "^[0-9a-f]{64}$")
        self.assertNotIn("SECRET", repr(shown))
        other = Control(Store(self.path))
        replacement = mutate(
            other,
            "save",
            {
                "device": self.id,
                "protocol": "moonraker",
                "label": "Replacement",
                "host": "192.168.2.101",
            },
        )
        unchanged = self.path.read_bytes()
        replies = Queue()
        bridge = PageBridge(replies.put, self.control)
        args = {"revision": shown["revision"], "device": self.id, "enabled": True}
        bridge.receive({"id": 1, "type": "controls", "args": args})
        # The worker adopts the new file. The page never receives its conflict.
        self.assertEqual(replies.get(timeout=3)["error"], "config_changed")
        self.assertEqual(self.store.public(), replacement)
        edit = {"label": "Old edit", "protocol": "moonraker"}
        for kind, values in (
            ("controls", args),
            ("send_settings", args),
            ("save", {**args, **edit}),
            ("save", {**edit, "host": "192.168.2.102", "revision": shown["revision"]}),
            ("remove", args),
            ("select", args),
            ("controls", {"device": self.id, "enabled": True}),
        ):
            with (
                self.subTest(kind=kind),
                self.assertRaisesRegex(Fault, "^config_changed$"),
            ):
                self.control.handle(kind, values)
            self.assertEqual(self.path.read_bytes(), unchanged)
        device = Store(self.path).devices[self.id]
        self.assertEqual((device.host, device.label), ("192.168.2.101", "Replacement"))
        self.assertFalse(device.enabled or device.send_enabled)
        current = self.control.handle("config", {})
        self.assertNotEqual(current["revision"], shown["revision"])
        updated = self.control.handle(
            "controls", {**args, "revision": current["revision"]}
        )
        self.assertTrue(updated["printers"][0]["enabled"])

    def test_stale_edit_checks_disk_before_host_prompt(self):
        other = Control(Store(self.path))
        current = mutate(other, "save", {
            "device": self.id, "label": "Replacement", "host": "192.168.2.101",
        })
        before = self.path.read_bytes()
        replies = Queue()
        bridge = PageBridge(replies.put, self.control)
        edit = {"device": self.id, "label": "Old edit", "revision": self.saved["revision"]}
        with patch.object(Device, "ask_access") as ask:
            bridge.receive({"id": 1, "type": "save", "args": edit})
            self.assertEqual(replies.get(timeout=3)["error"], "config_changed")
            ask.assert_not_called()
        self.assertEqual(self.store.public(), current)
        self.assertEqual(self.path.read_bytes(), before)

    def test_stale_selection_reloads_without_restoring_removed_printer(self):
        other = Control(Store(self.path))
        mutate(other, "remove", {"device": self.id})
        with self.assertRaisesRegex(Fault, "^config_changed$"):
            mutate(self.control, "select", {"device": self.id})
        self.assertEqual(self.control.handle("config", {}), other.store.public())
        self.assertFalse(Store(self.path).devices)
        mutate(self.control, "save", {"label": "New", "host": "192.168.2.101"})
        self.assertEqual(len(Store(self.path).devices), 1)

    def test_prepare_checks_persisted_controls_before_reading_printer(self):
        args = {"device": self.id}
        mutate(self.control, "controls", {**args, "enabled": True})
        mutate(Control(Store(self.path)), "controls", {**args, "enabled": False})
        with patch.object(self.printer, "sample") as sample:
            with self.assertRaisesRegex(Fault, "^config_changed$"):
                self.control.handle("prepare", {**args, "action": "pause"})
            sample.assert_not_called()
        self.assertFalse(self.store.devices[self.id].enabled)

    def test_removal_or_revocation_invalidates_confirmation(self):
        for kind, restore in (
            ("controls", False),
            ("controls", True),
            ("remove", False),
        ):
            with self.subTest(kind=kind, restore=restore):
                token = self.prepare()["token"]
                other = Control(Store(self.path))
                mutate(other, kind, {"device": self.id, "enabled": False})
                if restore:
                    # Even restoring the same permissions must not restore the ticket.
                    mutate(other, kind, {"device": self.id, "enabled": True})
                with self.assertRaisesRegex(Fault, "^config_changed$"):
                    self.control.handle("run", {"device": self.id, "token": token})
                self.assertIsNone(self.control.confirmation)
                self.assertEqual(self.store.public(), other.store.public())
                self.assertFalse(self.printer.calls)

    def test_revocation_during_last_sample_blocks_dispatch(self):
        token = self.prepare()["token"]
        sample = self.printer.sample

        def revoke(*args):
            mutate(
                Control(Store(self.path)),
                "controls",
                {"device": self.id, "enabled": False},
            )
            return sample(*args)

        with (
            patch.object(self.printer, "sample", side_effect=revoke),
            self.assertRaisesRegex(Fault, "^config_changed$"),
        ):
            self.control.handle("run", {"device": self.id, "token": token})
        self.assertFalse(self.printer.calls)

    def test_private_storage_and_config(self):
        self.assertNotIn("192.168.2.100", repr(self.saved))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(Store(self.path).selected, self.id)

    def test_malformed_storage_preserves_original(self):
        invalid = (
            "{invalid",
            '{"schema":1,"selected":"","devices":{}}',
            '{"schema":true,"selected":"","devices":[]}',
            '{"schema":1,"selected":[],"devices":[]}',
            json.dumps(
                {
                    "schema": 1,
                    "selected": self.id,
                    "devices": [
                        {
                            "id": self.id,
                            "label": "Printer",
                            "host": "192.168.2.100",
                            "enabled": 1,
                        }
                    ],
                }
            ),
            '{"schema":1,"selected":"","devices":[]}'.ljust(MAX_CONFIG_BYTES + 1),
        )
        for data in invalid:
            with self.subTest(data=data[:90]):
                self.path.write_text(data, encoding="utf-8")
                with self.assertRaisesRegex(Fault, "^storage$"):
                    Store(self.path)
                self.assertEqual(self.path.read_text(), data)

    def prepare(self, action="pause"):
        mutate(self.control, "controls", {"device": self.id, "enabled": True})
        return self.control.handle("prepare", {"device": self.id, "action": action})

    def test_command_off_and_single_use(self):
        args = {"device": self.id, "action": "pause"}
        with self.assertRaises(Fault):
            self.control.handle("prepare", args)
        ticket = self.prepare()["token"]
        self.control.handle("run", {"device": self.id, "token": ticket})
        with self.assertRaises(Fault):
            self.control.handle("run", {"device": self.id, "token": ticket})
        self.assertEqual(self.printer.calls, [(self.id, "pause")])

    def test_revocation_during_final_read(self):
        replies = []
        bridge = PageBridge(replies.append, self.control)
        token = self.prepare()["token"]
        sample = self.printer.sample

        def revoke(*args):
            bridge.receive({"id": 10, "type": "dismiss"})
            return sample(*args)

        with (
            patch.object(self.printer, "sample", side_effect=revoke),
            bridge.busy,
            self.assertRaisesRegex(Fault, "confirmation"),
        ):
            self.control.handle("run", {"device": self.id, "token": token})
        self.assertEqual(replies[-1]["error"], "busy")
        self.assertFalse(self.printer.calls)

    def test_expired_confirmation_never_dispatches(self):
        self.control.clock = lambda: 10
        token = self.prepare()["token"]
        self.control.clock = lambda: 30
        with self.assertRaisesRegex(Fault, "confirmation"):
            self.control.handle("run", {"device": self.id, "token": token})
        self.assertFalse(self.printer.calls)

    def test_same_filename_new_job_rejected(self):
        self.printer.started = 2**53
        ticket = self.prepare()["token"]
        self.printer.started += 1
        with self.assertRaises(Fault):
            self.control.handle("run", {"device": self.id, "token": ticket})
        self.assertEqual(self.printer.calls, [])

    def test_switch_clears_confirmation(self):
        ticket = self.prepare()["token"]
        mutate(self.control, "save", {"label": "Second", "host": "192.168.2.101"})
        mutate(self.control, "select", {"device": self.id})
        with self.assertRaises(Fault):
            self.control.handle("run", {"device": self.id, "token": ticket})
        self.assertEqual(self.printer.calls, [])

    def test_cancel_rejects_job_state_changes(self):
        for before, after in ((1, 5), (5, 1)):
            with self.subTest(before=before, after=after):
                self.printer.state = before
                ticket = self.prepare("cancel")["token"]
                self.printer.state = after
                with self.assertRaisesRegex(Fault, "^job_changed$"):
                    self.control.handle("run", {"device": self.id, "token": ticket})
                self.assertEqual(self.printer.calls, [])

    def test_native_job_and_cfs_formats(self):
        sample = native_view(
            {
                "state": 5,
                "printProgress": "49",
                "printFileName": "/data/part.gcode",
                "printStartTime": "1500",
                "repoPlrStatus": 1,
                "boxsInfo": {
                    "materialBoxs": [
                        {
                            "type": 0,
                            "id": 0,
                            "humidity": 31,
                            "materials": [
                                {"id": 2, "type": "PETG", "color": "#00BBCCFF"}
                            ],
                        }
                    ]
                },
            }
        )
        self.assertEqual(sample["state"], "paused")
        self.assertEqual(sample["job"], "part.gcode")
        self.assertEqual(sample["progress"], 49)
        self.assertEqual(sample["actions"], ["cancel"])
        self.assertEqual(sample["boxes"][0]["slots"][0]["type"], "PETG")
        self.assertNotIn("/data", repr(sample["job"]))
        self.assertNotIn("run", repr(native_view({"state": 1})))

    def test_cfs_preserves_physical_positions_and_discards_stale_rfid(self):
        slot = {"id": 2, "state": 2, "color": "#0abc123", "type": "PLA", "percent": 72}
        unit = {
            "type": 0,
            "state": 1,
            "id": 1,
            "materials": [
                slot,
                dict(slot, id=0, state=0, name="Old RFID spool"),
                dict(slot, id=3, color="0000000", state=1),
            ],
        }
        raw = {
            "state": 0,
            "cfsConnect": 1,
            "boxsInfo": {
                "enable": 1,
                "materialBoxs": [
                    {"type": 1, "id": 0, "materials": [slot]},
                    dict(unit, id=4),
                    unit,
                    dict(unit, id=2, state=0),
                ],
            },
        }
        a, d = native_view(raw)["boxes"]
        self.assertEqual((a["id"], d["id"]), (0, 3))
        empty, loaded, black = a["slots"]
        self.assertEqual(
            empty,
            {"id": 0, "state": 0, "type": "", "name": "", "color": "", "percent": None},
        )
        self.assertEqual(
            (loaded["id"], loaded["color"], loaded["percent"]), (2, "#ABC123", 72)
        )
        self.assertEqual(black["color"], "#000000")
        self.assertFalse(native_view(dict(raw, cfsConnect=0))["boxes"])
        raw["boxsInfo"]["enable"] = 0
        self.assertFalse(native_view(raw)["boxes"])

    def test_cfs_never_picks_a_winner_for_conflicting_addresses(self):
        slot = {"id": 1, "state": 1, "type": "PLA", "color": "#112233FF"}
        unit = {
            "type": 0,
            "state": 1,
            "id": 3,
            "materials": [
                slot,
                dict(slot, id="1", type="ABS"),
                dict(slot, id=0),
                dict(slot, id=2, state=True),
                dict(slot, id=3, state=99),
            ],
        }
        raw = {
            "boxsInfo": {
                "materialBoxs": [
                    unit,
                    dict(unit, id=4),
                    dict(unit, id=4, materials=[]),
                ]
            }
        }
        (box,) = native_view(raw)["boxes"]
        self.assertEqual(box["id"], 2)
        (only,) = box["slots"]
        self.assertEqual((only["id"], only["color"]), (0, "#112233"))
        unit["materials"] = [slot] + [None] * 7 + [slot]
        self.assertEqual(native_view(raw)["boxes"][0]["slots"], [])

    def test_cfs_color_needs_a_complete_rgb_rgba_or_native_value(self):
        for color in [
            "##112233",
            "#1abcdef",
            "#0G01010",
            "112233\n",
            "000000000",
            123456,
            None,
        ]:
            with self.subTest(color=color):
                raw = {
                    "boxsInfo": {
                        "materialBoxs": [
                            {
                                "type": 0,
                                "id": 1,
                                "materials": [{"id": 1, "color": color}],
                            }
                        ]
                    }
                }
                self.assertEqual(native_view(raw)["boxes"][0]["slots"][0]["color"], "")

    def test_moonraker_uses_total_duration_for_job_identity(self):
        result = {
            "eventtime": 120,
            "status": {
                "print_stats": {
                    "state": "paused",
                    "filename": "folder/part.gcode",
                    "total_duration": 43,
                },
                "virtual_sdcard": {"progress": 0.49},
                "extruder": {"temperature": 205, "target": 210},
            },
        }
        sample = moonraker_view(result)
        self.assertEqual(sample["job_id"], ("folder/part.gcode", 77.0, 120.0, 43.0))
        self.assertEqual(sample["progress"], 49)
        self.assertEqual(sample["temps"]["nozzle"], [205, 210])

    def test_moonraker_confirmation_requires_fresh_same_job(self):
        saved = mutate(
            self.control,
            "save",
            {"label": "Moonraker", "host": "192.168.2.101", "protocol": "moonraker"},
        )
        self.id = saved["selected"]
        self.control.printer = Printer()

        def report(tick, start):
            return json.dumps(
                {
                    "result": {
                        "eventtime": tick,
                        "status": {
                            "print_stats": {
                                "state": "printing",
                                "filename": "folder/part.gcode",
                                "total_duration": tick - start,
                            }
                        },
                    }
                }
            ).encode()

        first = report(104.125, 100.03125)
        for current in (
            first,
            report(103.125, 100.03125),
            report(106.875, 104.75),
            report(106.875, 100.031250001),
        ):
            with patch(
                "crealitycontrol.protocol.http_request", side_effect=[first, current]
            ) as request:
                token = self.prepare()["token"]
                with self.assertRaisesRegex(Fault, "^job_changed$"):
                    self.control.handle("run", {"device": self.id, "token": token})
                self.assertEqual(request.call_count, 2)
        second = report(106.875, 100.03125)
        with patch(
            "crealitycontrol.protocol.http_request",
            side_effect=[first, second, b'{"result":"ok"}'],
        ) as request:
            token = self.prepare()["token"]
            self.control.handle("run", {"device": self.id, "token": token})
            self.assertEqual(request.call_count, 3)
            self.assertEqual(request.call_args.args[2], "/printer/print/pause")
            self.assertEqual(request.call_args.kwargs["method"], "POST")

    def test_malformed_job_telemetry_disables_commands(self):
        for name, start in (
            (42, 1),
            ("bad\x00.gcode", 1),
            ("folder/", 1),
            ("part.gcode", True),
            ("part.gcode", float("nan")),
            ("part.gcode", 17.25),
        ):
            with self.subTest(name=name, start=start):
                sample = native_view(
                    {"state": 1, "printFileName": name, "printStartTime": start}
                )
                self.assertIsNone(sample["job_id"])
                self.assertEqual(sample["actions"], [])
        for elapsed in (-1, 0, 100, 101, "nan", True):
            with self.subTest(elapsed=elapsed):
                sample = moonraker_view(
                    {
                        "eventtime": 100,
                        "status": {
                            "print_stats": {
                                "state": "printing",
                                "filename": "part.gcode",
                                "total_duration": elapsed,
                            }
                        },
                    }
                )
                self.assertIsNone(sample["job_id"])
                self.assertEqual(sample["actions"], [])

    def test_native_resume_guard_formats(self):
        status = {"state": 5, "printFileName": "part.gcode", "printStartTime": 1500}
        for blocked in (True, 1, 1.0, "1", " true ", "invalid", {}):
            with self.subTest(blocked=blocked):
                self.assertEqual(
                    native_view({**status, "sdCardResumeBlocked": blocked})["actions"],
                    ["cancel"],
                )
        for clear in (None, False, 0, "0", "false"):
            with self.subTest(clear=clear):
                self.assertEqual(
                    native_view({**status, "sdCardResumeBlocked": clear})["actions"],
                    ["resume", "cancel"],
                )


if __name__ == "__main__":
    unittest.main()
