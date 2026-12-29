"""Offline contract between the Orca host and Moonraker's upload method."""

import os
import tempfile
import unittest
import warnings
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from crealitycontrol import agent, stored_permissions, transfer
from crealitycontrol.control import Device, Store
from crealitycontrol.protocol import Fault, Printer


class TransferTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.root = self.folder / "orcaslicer_model"
        self.path = self.root / "Mon_Dec_28/11_25_31#325#1/Metadata/.325.1.3mf"
        self.path.parent.mkdir(parents=True)
        self.enterContext(patch.object(transfer, "model_root", return_value=self.root))
        self.enterContext(patch("socket.socket", side_effect=AssertionError("offline")))
        self.printer = Device(
            "a" * 32, "Bench", "10.1.2.3", "moonraker", 7125, "", 0, False, True
        )
        self.params = SimpleNamespace(
            project_name="D:/sample folder/mounting bracket.gcode.3mf",
            filename=str(self.path),
            connection_type="lan",
            plate_index=2,
        )
        self.update = Mock()
        self.cancelled = Mock(return_value=False)
        self.upload = self.enterContext(
            patch.object(Printer, "upload", return_value=True)
        )

    def write(self, entries, compression=ZIP_DEFLATED):
        with warnings.catch_warnings(), ZipFile(self.path, "w", compression) as archive:
            warnings.simplefilter("ignore", UserWarning)
            for name, contents in entries:
                archive.writestr(name, contents)

    def send(self):
        return transfer.send(self.printer, self.params, self.update, self.cancelled)

    def test_scoped_grants_require_agent_and_saved_opt_in(self):
        path = self.folder / "printers.json"
        with (
            patch("crealitycontrol.installed_storage", return_value=path),
            patch.object(agent, "CrealityAgent", object),
        ):
            self.assertEqual(stored_permissions(), {"threading": True, "network": []})
            for flag in (False, True):
                device = replace(self.printer, send_enabled=flag)
                store = Store(path)
                store.save({device.id: device}, device.id, store.page_revision)
                grants = stored_permissions().get("fs_read", [])
                if flag:
                    self.assertTrue(grants)
                    self.assertTrue(
                        all(g.endswith("/orcaslicer_model/*") for g in grants)
                    )
                    self.assertIn(self.root.resolve().as_posix() + "/*", grants)
                else:
                    self.assertFalse(grants)
            with patch.object(agent, "CrealityAgent", None):
                self.assertNotIn("fs_read", stored_permissions())

    def test_selects_original_plate_and_sends_only_gcode_once(self):
        content = b"; HEADER_BLOCK_START\nG90\nG1 X3.5\n"
        self.write(
            [
                ("Metadata/plate_1.gcode", b"G0 X1\n"),
                ("Metadata/plate_2.gcode", content),
                ("Metadata/plate_2.png", b"image"),
            ]
        )
        sent = []

        def upload(device, name, stream, size, cancelled, progress):
            sent.append((device, name, stream.read(), size, cancelled()))
            progress(size // 2)
            progress(size)
            return True

        self.upload.side_effect = upload
        self.assertEqual(self.send(), 0)
        self.upload.assert_called_once()
        self.assertEqual(len(sent), 1)
        self.assertRegex(sent[0][1], r"^mounting-bracket-[0-9a-f]{16}\.gcode$")
        self.assertEqual(
            sent[0], (self.printer, sent[0][1], content, len(content), False)
        )
        events = [call.args for call in self.update.call_args_list]
        self.assertEqual(events[0], (0, 0, ""))
        self.assertEqual(events[-2:], [(1, 99, "99%"), (6, 100, "3")])
        self.assertNotIn("sample folder", str(events))

    def test_generated_names_stay_safe_and_do_not_reuse_the_project_name(self):
        for name in (
            "...",
            "ü/⚙.gcode.3mf",
            "part",
            "a" * 512,
            r"c:\private\name.gcode",
        ):
            value = transfer._remote_name(name)
            self.assertRegex(value, r"^[A-Za-z0-9][A-Za-z0-9_-]{0,87}\.gcode$")
            self.assertNotEqual(value, transfer._remote_name(name))
            self.assertNotIn("private", value)

    def test_index_zero_needs_one_plate_and_raw_source_is_bounded(self):
        self.params.plate_index = 0
        self.write([("Metadata/plate_3.gcode", b"G90\n")])
        self.assertEqual(self.send(), 0)
        raw = self.path.with_suffix(".gcode")
        self.params.filename = str(raw)
        raw.write_bytes(b"M140 S0\n")
        self.assertEqual(self.send(), 0)
        self.params.plate_index = 2
        self.assertEqual(self.send(), transfer.FAILED)
        self.params.plate_index = 1
        raw.write_bytes(b"\x00\x00BGCODE")
        self.assertEqual(self.send(), transfer.FAILED)
        self.assertEqual(self.upload.call_count, 2)

    def test_ambiguous_malformed_or_missing_plate_never_uploads(self):
        key = "Metadata/plate_2.gcode"
        plain = (key, b"G28\n")
        for index, entries in (
            (0, [plain, ("Metadata/plate_1.gcode", b"M105\n")]),
            (1, [plain]),
            (2, []),
            (2, [plain, plain]),
            (2, [("../" + key, b"G1 X0")]),
            (2, [("plate_2.gcode", b"G1")]),
            (2, [(key, b"")]),
            (2, [(key, b"unknown")]),
            (2, [(key, b"G90\n\x00")]),
            (-1, [plain]),
            (True, [("Metadata/plate_1.gcode", b"G1")]),
            ("2", [plain]),
        ):
            with self.subTest(index=index, entries=entries):
                self.write(entries)
                self.params.plate_index = index
                self.assertEqual(self.send(), transfer.FAILED)
        self.params.plate_index = 2
        self.write([(key, b"G90\n" * 1000)])
        with patch.object(transfer, "UPLOAD_LIMIT", 1024):
            self.assertEqual(self.send(), transfer.FAILED)
        self.write([plain], ZIP_STORED)
        self.path.write_bytes(self.path.read_bytes().replace(b"G28\n", b"G27\n"))
        self.assertEqual(self.send(), transfer.FAILED)
        self.upload.assert_not_called()

    def test_outside_files_links_and_traversal_are_not_sent(self):
        self.write([("Metadata/plate_2.gcode", b"G90\n")])
        actual = self.path.rename(self.folder / "print.3mf")
        for path in (
            actual,
            self.root / ".." / actual.name,
            self.root / "file.3mf",
            self.path.parent / "unrelated.3mf",
        ):
            self.params.filename = str(path)
            self.assertEqual(self.send(), transfer.FAILED)
        if os.name != "nt":
            self.path.symlink_to(actual)
            self.params.filename = str(self.path)
            self.assertEqual(self.send(), transfer.FAILED)
        self.upload.assert_not_called()

    def test_unsupported_and_cancelled_before_open(self):
        with patch.object(transfer, "_source") as source:
            self.params.project_name = "verify_job"
            self.assertEqual(self.send(), transfer.UNSUPPORTED)
            self.params.project_name = "bracket"
            for changed in ({"protocol": "native"}, {"send_enabled": False}):
                device = replace(self.printer, **changed)
                self.assertEqual(
                    transfer.send(device, self.params, None, self.cancelled),
                    transfer.UNSUPPORTED,
                )
            self.params.connection_type = "cloud"
            self.assertEqual(self.send(), transfer.UNSUPPORTED)
            self.params.connection_type = "lan"
            self.cancelled.return_value = True
            self.assertEqual(self.send(), transfer.CANCELLED)
            source.assert_not_called()
        self.upload.assert_not_called()

    def test_cancel_after_open_during_or_after_upload_never_retries(self):
        self.write([("Metadata/plate_2.gcode", b"G90\n")])
        self.cancelled.side_effect = [False, True]
        self.assertEqual(self.send(), transfer.CANCELLED)
        self.upload.assert_not_called()
        self.cancelled.side_effect = [False, False, True]
        self.assertEqual(self.send(), transfer.CANCELLED)
        self.upload.assert_called_once()
        self.cancelled.side_effect = None
        self.upload.side_effect = Fault("upload_cancelled")
        self.assertEqual(self.send(), transfer.CANCELLED)
        self.assertEqual(self.upload.call_count, 2)
        self.assertFalse(any(c.args[0] == 6 for c in self.update.call_args_list))

    def test_lost_acknowledgment_never_reports_success_or_retries(self):
        self.write([("Metadata/plate_2.gcode", b"G90\n")])
        self.upload.return_value = False
        self.assertEqual(self.send(), transfer.FAILED)
        self.upload.assert_called_once()
        self.upload.side_effect = OSError("sensitive data")
        self.assertEqual(self.send(), transfer.FAILED)
        self.assertEqual(self.upload.call_count, 2)
        self.assertNotIn("sensitive", str(self.update.call_args_list))
        self.update.assert_called_with(7, transfer.FAILED, "")
