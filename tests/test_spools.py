import copy
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from crealitycontrol import agent, mesh, spools
from crealitycontrol.control import Device
from crealitycontrol.protocol import moonraker_view, native_view

FIXTURES = Path(__file__).resolve().parent / "fixtures"
NAME = "Workshop K2"
ORIGIN = "http://192.0.2.20:7912"


def device(label=NAME, protocol="native", ident="1" * 32, host="10.8.0.1"):
    return Device(
        ident,
        label,
        host,
        protocol,
        9999 if protocol == "native" else 7125,
        "",
        0,
        False,
    )


def row(
    sid,
    location,
    material="PLA",
    name="Matte Black",
    remaining=742.4,
    filament=31,
    colour="111111",
    colours=(),
):
    return {
        "id": sid,
        "filament_id": filament,
        "name": name,
        "vendor": "Generic",
        "material": material,
        "colour": colour,
        "colours": list(colours),
        "remaining": remaining,
        "initial": 1000.0,
        "location": location,
        "low": False,
        "use_first": False,
        "u1_bound": False,
    }


def source(rows, **values):
    cap = {
        "v": 1,
        "source": "spoolman",
        "origin": ORIGIN,
        "gen": 3,
        "count": len(rows),
        "ts": time.time(),
        "low_stock_grams": 100,
        "rows": rows,
        "error": "",
    }
    return {**cap, **values}


def native_fixture(name):
    raw = json.loads((FIXTURES / name).read_text())
    return native_view(
        {**raw.get("statusSnippet", {"state": 0}), "boxsInfo": raw["boxsInfo"]}
    )


# Adapted on 2026-12-28 from Ruivalim/orca-creality-cfs-sync@3bf8520a5eeb1ba5e73538cbad9262c35ebc0f71,
# tests/test_creality_cfs_sync.py lines 61-76 (MIT, copyright 2026 Rui Valim; tests/fixtures/README.md).
def tray(materials, colours, state="connect"):
    return {"state": state, "material_type": materials, "color_value": colours}


HI_BOX = {
    "state": "connect",
    "T1": tray(
        ["000001", "000001", "000003", "000003"],
        ["03DDF57", "0FFFFFF", "0000000", "0FFFFFF"],
    ),
    "T2": tray(["-1"] * 4, ["-1"] * 4, state="None"),
    "T3": tray(["-1"] * 4, ["-1"] * 4, state="None"),
    "T4": tray(["-1"] * 4, ["-1"] * 4, state="None"),
}


def hi_view():
    return moonraker_view(
        {
            "eventtime": 100,
            "status": {
                "print_stats": {"state": "standby", "filename": ""},
                "box": HI_BOX,
            },
        }
    )


def slots(view):
    return {
        4 * box["id"] + slot["id"] + 1: slot
        for box in view["boxes"]
        for slot in box["slots"]
    }


class SpoolsTests(unittest.TestCase):
    def setUp(self):
        sys.modules.pop(mesh.REGISTRY, None)
        self.addCleanup(sys.modules.pop, mesh.REGISTRY, None)
        self.addCleanup(spools._state.update, mesh=None, users=0)
        self.spooler = mesh.Mesh("spooler", "Spooler", "0.48.4")
        self.addCleanup(self.spooler.leave)
        self.devices = {d.id: d for d in (device(),)}

    def publish(self, rows, **values):
        self.spooler.join(
            caps={"spool_source": source(rows, **values), "stock": {"v": 1}}
        )

    def matched(self, view, target=None, devices=None):
        target = target or device()
        return spools.match(
            view, target, devices or {target.id: target}, spools.read_source()
        )

    def test_multiple_modules_use_physical_positions_without_renumbering(self):
        view = native_fixture("multi_cfs_sample.json")
        # Module 2 is disconnected in the sample: S5..S8 are never shifted onto modules 3 and 4.
        self.publish(
            [
                row(1, "workshop  k2 s1", colour="FF5500"),
                row(2, "WORKSHOP K2 S9", colour="FFFFFF"),
                row(3, "Workshop K2 S13", "ASA", colour="2244AA"),
                row(4, "Workshop K2 S5"),
                row(5, "Workshop K2 S14", "PETG", colour="00FF00"),
            ]
        )
        summary, accepted = self.matched(view)
        found = slots(view)
        self.assertEqual(summary, {"state": "ok", "age": 0, "unplaced": 1})
        self.assertEqual(
            found[1]["spool"], {"id": 1, "name": "Matte Black", "grams": 742}
        )
        self.assertEqual(found[9]["spool"]["id"], 2)
        self.assertEqual(found[13]["spool"]["id"], 3)
        self.assertEqual(found[14]["spool"]["id"], 5)
        self.assertEqual(sorted(accepted), [(0, 0), (2, 0), (3, 0), (3, 1)])
        self.assertNotIn(5, found)

    def test_k2_pro_sample_and_creality_hi_reply(self):
        view = native_fixture("k2pro_box_sample.json")
        self.publish(
            [
                row(7, "Workshop K2 S1", colour="F7B30F"),
                row(8, "Workshop K2 S4", "PETG", colour="000000"),
            ]
        )
        self.matched(view)
        self.assertEqual(
            [slots(view)[n].get("spool", {}).get("id") for n in (1, 4)], [7, 8]
        )
        hi = hi_view()
        self.publish(
            [
                row(9, "Workshop K2 S2", colour="FFFFFF"),
                row(10, "Workshop K2 S3", "PETG", colour="000000"),
                row(11, "Workshop K2 S5"),
            ]
        )
        summary, _ = self.matched(hi, device(protocol="moonraker"))
        self.assertEqual(
            [slots(hi)[n].get("spool", {}).get("id") for n in (2, 3)], [9, 10]
        )
        self.assertEqual(summary["unplaced"], 1)

    def test_refused_readings_never_show_a_spool(self):
        view = native_fixture("multi_cfs_sample.json")
        view["boxes"][1]["slots"][1]["state"] = None  # S10
        view["boxes"][2]["connected"] = False  # S13..S16
        self.publish(
            [
                row(1, "Workshop K2 S1"),
                row(2, "Workshop K2 S1"),  # two spools, one slot
                row(3, "Workshop K2 S2"),
                row(3, "Workshop K2 S2"),  # one ID listed twice
                row(4, "Workshop K2 S11"),  # empty slot
                row(5, "Workshop K2 S10"),  # uncertain reading
                row(6, "Workshop K2 S3", "ABS"),  # printer reports PETG
                row(7, "Workshop K2 S13"),  # unconfirmed module
                row(8, "Workshop K2 S0"),
                row(9, "Workshop K2 S17"),
                row(10, "Workshop K2 S01"),
                row(11, "Workshop K2  S4 extra"),
                row(12, "Other K2 S4"),
                row(13, "Workshop K2S4"),
            ]
        )
        self.matched(view)
        found = slots(view)
        states = {n: found[n].get("spool_state") for n in (1, 2, 11, 10, 3, 13)}
        self.assertEqual(
            states,
            {
                1: "ambiguous",
                2: "duplicate",
                11: "empty",
                10: "uncertain",
                3: "mismatch",
                13: "module",
            },
        )
        self.assertFalse(any("spool" in slot for slot in found.values()))

    def test_partial_module_report_is_refused(self):
        view = native_fixture("k2pro_box_sample.json")
        del view["boxes"][0]["slots"][2]
        self.publish([row(1, "Workshop K2 S1")])
        self.matched(view)
        self.assertEqual(slots(view)[1]["spool_state"], "partial")

    def test_source_states(self):
        now = time.time()
        cases = [
            ({}, "ok"),
            ({"ts": now - 121}, "stale"),
            ({"ts": now + 30}, "stale"),
            ({"ts": 0}, "waiting"),
            ({"source": "bambu"}, "not_spoolman"),
            ({"origin": "http://user:secret@192.0.2.20"}, "invalid"),
            ({"origin": ""}, "invalid"),
            ({"gen": True}, "invalid"),
            ({"error": "refused"}, "error"),
            ({"count": 5}, "incompatible"),
        ]
        for values, state in cases:
            with self.subTest(values=values):
                self.publish([row(1, "Workshop K2 S1")], **values)
                self.assertEqual(spools.read_source(now)["state"], state)
        self.spooler.join(caps={"spool_source": {**source([]), "rows": "x"}})
        self.assertEqual(spools.read_source(now)["state"], "incompatible")
        self.publish([row(n, "") for n in range(1, spools.ROWS_MAX + 1)])
        self.assertEqual(spools.read_source(now)["state"], "partial")
        self.spooler.join(caps={"spool_source": {**source([]), "v": 2}})
        self.assertEqual(spools.read_source(now)["state"], "newer")
        self.spooler.join(caps={"stock": {"v": 1}})
        self.assertEqual(spools.read_source(now)["state"], "waiting")
        self.publish([])
        self.spooler.clock = lambda: now - 61
        self.spooler.touch()
        self.assertEqual(spools.read_source(now)["state"], "stopped")
        self.spooler.leave()
        self.assertEqual(spools.read_source(now)["state"], "absent")

    def test_missing_capability_waits_only_for_a_spooler_that_publishes_it(self):
        # Spooler 0.39.17+ publishes spool_source with its first Spoolman read, up to one beat after loading.
        cases = [
            ("0.48.4", {}, "waiting"),
            ("0.39.17", {}, "waiting"),
            ("1.2", {}, "waiting"),
            ("0.39.16", {}, "update"),
            ("", {}, "update"),
            ("dev", {}, "update"),
            ("0.48.4", {"spool_source": {"v": 2}}, "newer"),
            ("0.39.16", {"spool_source": {"v": 2}}, "newer"),
        ]
        for version, caps, state in cases:
            with self.subTest(version=version, caps=caps):
                self.spooler.leave()
                self.spooler = mesh.Mesh("spooler", "Spooler", version)
                self.addCleanup(self.spooler.leave)
                self.spooler.join(caps={"stock": {"v": 1}, **caps})
                self.assertEqual(spools.read_source()["state"], state)
                view = native_fixture("k2pro_box_sample.json")
                self.assertEqual(self.matched(view), ({"state": state}, {}))
                self.assertFalse(any("spool" in s for s in slots(view).values()))

    def test_session_change_drops_the_old_key(self):
        self.publish([row(1, "Workshop K2 S1")])
        first = spools.read_source()["key"]
        self.spooler.leave()
        self.spooler = mesh.Mesh("spooler", "Spooler", "0.48.4")
        self.publish([row(1, "Workshop K2 S1")], gen=4)
        self.assertNotEqual(spools.read_source()["key"], first)

    def test_name_collisions_disable_matching(self):
        view = native_fixture("k2pro_box_sample.json")
        self.publish([row(1, "Workshop K2 S1")])
        twin = device("workshop  K2", ident="2" * 32, host="10.8.0.2")
        own = device()
        summary, accepted = self.matched(view, own, {own.id: own, twin.id: twin})
        self.assertEqual((summary["state"], accepted), ("collision", {}))
        self.assertNotIn("spool", slots(view)[1])
        kobra = mesh.Mesh("kobracontrol", "Kobra Control", "0.37.0")
        kobra.join(
            printers=[
                {
                    "host": "10.8.0.9",
                    "name": "x",
                    "link_name": "Workshop K2",
                    "family": "kobra-lan",
                }
            ]
        )
        self.addCleanup(kobra.leave)
        view = native_fixture("k2pro_box_sample.json")
        self.assertEqual(self.matched(view)[0]["state"], "collision")
        self.assertNotIn("spool", slots(view)[1])

    def test_page_data_has_no_location_origin_or_catalog(self):
        view = native_fixture("k2pro_box_sample.json")
        secret = row(
            1,
            "Workshop K2 S1",
            name="Black\x07" + "x" * 200,
            remaining="742",
            colour="F7B30F",
        )
        self.publish([secret] + [row(n, "Shelf") for n in range(2, 50)])
        summary, _ = self.matched(view)
        text = json.dumps([summary, view])
        for value in (ORIGIN, "Shelf", "location", "filament_id", "colour", "vendor"):
            self.assertNotIn(value, text)
        self.assertEqual(
            slots(view)[1]["spool"],
            {"id": 1, "name": "Black" + "x" * 74, "grams": None},
        )

    def test_join_publishes_saved_printers_and_leave_reload_are_clean(self):
        moon = device("Bench", "moonraker", "2" * 32, "10.8.0.2")
        self.assertTrue(spools.join("0.1.0", {moon.id: moon}))
        self.assertTrue(spools.join("0.1.0", {}))
        entry = self.spooler.entry("crealitycontrol")
        self.assertEqual(
            entry["printers"],
            [
                {
                    "host": "10.8.0.2:7125",
                    "name": "Bench",
                    "link_name": "Bench",
                    "family": "creality-moonraker",
                }
            ],
        )
        self.assertEqual(entry["caps"], {})
        spools.publish(self.devices)
        self.assertEqual(
            self.spooler.entry("crealitycontrol")["printers"][0]["family"],
            "creality-lan",
        )
        beat = spools._state["mesh"]._beat
        session = entry["session"]
        spools.leave()
        self.assertIsNotNone(self.spooler.entry("crealitycontrol"))
        spools.leave()
        self.assertIsNone(self.spooler.entry("crealitycontrol"))
        beat.join(2)
        self.assertFalse(beat.is_alive())
        spools.leave()
        self.assertEqual(spools._state["users"], 0)
        self.assertTrue(spools.join("0.1.0", {}))
        self.assertNotEqual(self.spooler.entry("crealitycontrol")["session"], session)
        spools.leave()

    def test_profiles_pick_from_the_table_for_the_current_mode_and_label(self):
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp)
            (data / "system").mkdir()
            storage = data / "orca_plugins" / "plugin_data" / "crealitycontrol"
            storage.mkdir(parents=True)
            (data / "spooler").mkdir()
            started = time.time() - 10
            doc = {
                "version": 1,
                "updated": int(time.time()),
                "filaments": {
                    "31": {
                        "Creality K2 Pro 0.4": "_local/spooler/Black 0.4",
                        "Creality K2 Pro 0.6": "_local/spooler/Black 0.6",
                    },
                    "32": {"Creality K2 Pro": "_local/spooler/White"},
                    "33": {
                        "Creality K2 Pro": "_local/spooler/Red",
                        "creality k2 pro": "_local/spooler/Other",
                    },
                    "34": {"Creality K2 Pro": "Not Spooler"},
                },
                "spools": {"5": {"Creality K2 Pro 0.4": "_local/spooler/Spool 5"}},
                "ids": {
                    "_local/spooler/Black 0.4": "SPA1",
                    "_local/spooler/Black 0.6": "SPA2",
                    "_local/spooler/White": "SPB",
                    "_local/spooler/Red": "SPC",
                    "_local/spooler/Spool 5": "SPLFDD16D5C81",
                    "Not Spooler": "SPD",
                },
            }
            (data / "spooler" / "profiles.json").write_text(json.dumps(doc))
            profiles = spools.read_profiles(storage, started)
            context = (
                "Creality  K2 Pro", "0.4", "Workshop", "Creality K2 Pro 0.4 nozzle"
            )
            self.assertEqual(
                spools.tray_preset(profiles, 5, row(5, "", filament=31), context),
                ("_local/spooler/Spool 5", "SPLFDD16D5C81"),
            )
            legacy = {
                **profiles,
                "ids": {**profiles["ids"], "_local/spooler/Spool 5": "SPS5"},
            }
            self.assertIsNone(
                spools.tray_preset(legacy, 5, row(5, "", filament=31), context)
            )
            self.assertIsNone(
                spools.tray_preset(profiles, 6, row(6, "", filament=31), context)
            )
            by_filament = {key: value for key, value in profiles.items() if key != "spools"}
            self.assertEqual(
                spools.tray_preset(by_filament, 6, row(6, "", filament=31), context),
                ("_local/spooler/Black 0.4", "SPA1"),
            )
            profiles = by_filament
            self.assertEqual(
                spools.tray_preset(
                    profiles,
                    6,
                    row(6, "", filament=31),
                    ("Creality K2 Pro", "0.8", "Workshop", "Creality K2 Pro 0.8 nozzle"),
                ),
                None,
            )
            # "Creality K2 Pro" alone does not name the nozzle: Generic stays, for any nozzle.
            for nozzle in ("0.4", "0.6", ""):
                self.assertEqual(
                    spools.tray_preset(
                        profiles,
                        6,
                        row(6, "", filament=32),
                        (
                            "Creality K2 Pro",
                            nozzle,
                            "Workshop",
                            f"Creality K2 Pro {nozzle} nozzle",
                        ),
                    ),
                    None,
                )
            self.assertEqual(
                spools.tray_preset(
                    profiles,
                    6,
                    row(6, "", filament=32),
                    ("Creality K2", "0.4", "Workshop", "Creality K2 0.4 nozzle"),
                ),
                None,
            )
            self.assertEqual(
                spools.tray_preset(profiles, 6, row(6, "", filament=33), context), None
            )
            self.assertEqual(
                spools.tray_preset(profiles, 6, row(6, "", filament=34), context), None
            )
            self.assertEqual(
                spools.tray_preset(profiles, 6, row(6, "", filament=None), context),
                None,
            )
            self.assertIsNone(
                spools.read_profiles(storage, time.time() + 60)
            )  # from an earlier Spooler run
            self.assertIsNone(spools.read_profiles(storage, None))
            (data / "spooler" / "profiles.json").write_text(
                json.dumps({**doc, "version": 2})
            )
            self.assertIsNone(spools.read_profiles(storage, started))
            (data / "spooler" / "profiles.json").write_text("{")
            self.assertIsNone(spools.read_profiles(storage, started))
            (data / "system").rmdir()
            self.assertIsNone(spools.read_profiles(storage, started))

    def test_device_reports_spooler_preset_only_for_a_confirmed_slot(self):
        view = native_fixture("k2pro_box_sample.json")
        view["boxes"][0]["slots"][1]["color"] = ""
        target = device()
        ams = agent._ams(target, copy.deepcopy(view), {(0, 0): "SPA1", (0, 1): "SPB"})
        trays = ams["ams"][0]["tray"]
        self.assertEqual(
            [t["tray_info_idx"] for t in trays], ["SPA1", "", "OFYPdQJh", "OFYPdQJh"]
        )
        self.assertEqual(trays[0]["tray_type"], "PLA")
        generic = agent._ams(target, copy.deepcopy(view))["ams"][0]["tray"]
        self.assertEqual(generic[0]["tray_info_idx"], "OFesA6rF")

    def test_spooler_candidates_fall_back_to_generic_without_profiles_or_context(self):
        view = native_fixture("k2pro_box_sample.json")
        self.publish([row(1, "Workshop K2 S1")])
        target = device()
        self.assertEqual(
            agent._spooler_candidates(
                target, copy.deepcopy(view), {target.id: target}, None, ("K2", "0.4")
            ),
            {},
        )
        self.assertEqual(
            agent._spooler_candidates(
                target, copy.deepcopy(view), {target.id: target}, None, None
            ),
            {},
        )

    def test_unexpected_spooler_data_keeps_status_and_generic_profiles(self):
        view = native_fixture("k2pro_box_sample.json")
        self.publish([row(1, "Workshop K2 S1")])
        target = device()
        with patch.object(spools, "match", side_effect=KeyError("boom")):
            self.assertEqual(
                agent._spooler_candidates(
                    target, view, {target.id: target}, None, ("K2", "0.4")
                ),
                {},
            )

    def test_preset_context_requires_the_bound_preset(self):
        target = device()
        preset = SimpleNamespace(
            name="K2",
            is_system=True,
            config_value=lambda key: {
                "printer_agent": "crealitycontrol",
                "print_host": "10.8.0.1",
                "printhost_port": "",
                "printer_model": " Creality  K2 Pro ",
                "nozzle_diameter": "0.4,0.4",
            }.get(key)
        )
        host = SimpleNamespace(
            host=SimpleNamespace(
                preset_bundle=lambda: SimpleNamespace(
                    current_printer_preset=lambda: preset,
                    printers=SimpleNamespace(get_selected_preset=lambda: preset),
                )
            )
        )
        with patch.object(agent, "orca", host):
            self.assertEqual(
                agent._preset_context(target), ("Creality K2 Pro", "0.4", "K2", "K2")
            )
            self.assertIsNone(agent._preset_context(device(host="10.8.0.5")))
            saved = SimpleNamespace(
                name=preset.name,
                is_system=True,
                config_value={
                    "printer_model": "Creality K2 Pro",
                    "nozzle_diameter": "0.6",
                }.get,
            )
            bundle = host.host.preset_bundle()
            host.host.preset_bundle = lambda: bundle
            bundle.printers.get_selected_preset = lambda: saved
            self.assertIsNone(agent._preset_context(target))

    def test_live_spooler_validation_uses_the_saved_preset_and_falls_back_per_slot(
        self,
    ):
        context = ("Creality Hi", "0.6", "Workshop", 'Creality Hi "HF" (0.6 nozzle)')
        name = "_local/spooler/PLA"
        candidates = {
            (0, 0): (name, "SPPLA", 1),
            (0, 1): ("_local/spooler/PETG", "SPPETG", 2),
        }
        saved = SimpleNamespace(
            name=name,
            is_compatible=True,
            config_value={"compatible_printers": json.dumps(context[-1])}.get,
        )
        filaments = SimpleNamespace(
            get_selected_preset_name=lambda: name,
            get_selected_preset=lambda: saved,
            find_preset=lambda _: None,
        )
        host = SimpleNamespace(
            host=SimpleNamespace(
                preset_bundle=lambda: SimpleNamespace(filaments=filaments)
            )
        )
        with patch.object(agent, "orca", host):
            self.assertEqual(
                agent._compatible_spooler_ids(candidates, context), {(0, 0): "SPPLA"}
            )
            saved.is_compatible = False
            self.assertEqual(agent._compatible_spooler_ids(candidates, context), {})
            del filaments.get_selected_preset_name
            self.assertEqual(agent._compatible_spooler_ids(candidates, context), {})

    def test_installed_filament_id_must_agree_even_for_selected_preset(self):
        context = ("K2", "0.4", "Workshop", "K2 0.4")
        name, fid = "_local/spooler/PLA", "SPL0000000001"
        candidates = {(0, 0): (name, fid, 1)}
        fields = {"compatible_printers": context[-1]}
        preset = SimpleNamespace(name=name, is_compatible=True, config_value=fields.get)
        filaments = SimpleNamespace()
        bundle = SimpleNamespace(filaments=filaments)
        host = SimpleNamespace(host=SimpleNamespace(preset_bundle=lambda: bundle))
        with patch.object(agent, "orca", host):
            for selected in (False, True):
                filaments.get_selected_preset_name = Mock(return_value=name if selected else "")
                filaments.get_selected_preset = Mock(return_value=preset if selected else None)
                filaments.find_preset = Mock(return_value=None if selected else preset)
                for installed in (None, fid, "SPL0000000002", ""):
                    with self.subTest(selected=selected, installed=installed):
                        fields["filament_id"] = installed
                        ids = agent._compatible_spooler_ids(candidates, context)
                        trays = agent._ams(device(), native_fixture("k2pro_box_sample.json"), ids)
                        expected = fid if installed in (None, fid) else "OFesA6rF"
                        self.assertEqual(trays["ams"][0]["tray"][0]["tray_info_idx"], expected)

    def write_profiles(self, temp, doc):
        data = Path(temp)
        (data / "system").mkdir(exist_ok=True)
        storage = data / "orca_plugins" / "plugin_data" / "crealitycontrol"
        storage.mkdir(parents=True, exist_ok=True)
        (data / "spooler").mkdir(exist_ok=True)
        (data / "spooler" / "profiles.json").write_text(json.dumps(doc))
        return storage

    def test_model_only_label_never_proves_the_nozzle(self):
        # Spooler 0.48.4 labels a printer by its model alone when it knows one preset of that model
        # (filament_profiles.target_printers). The label, the preset name and "ids" carry no nozzle size.
        doc = {
            "version": 1,
            "updated": int(time.time()),
            "filaments": {
                "41": {"Creality Hi": "_local/spooler/Hi Grey"},
                "42": {
                    "Creality Hi 0.4": "_local/spooler/Hi Red 0.4",
                    "Creality Hi 0.6": "_local/spooler/Hi Red 0.6",
                },
                "43": {
                    "Creality Hi 0.4": "_local/spooler/A",
                    "creality  hi 0.4": "_local/spooler/B",
                },
            },
            "spools": {"81": {"Creality Hi": "_local/spooler/Spool 81"}},
            "ids": {
                "_local/spooler/Hi Grey": "SPHG",
                "_local/spooler/Hi Red 0.4": "SPR4",
                "_local/spooler/Hi Red 0.6": "SPR6",
                "_local/spooler/A": "SPA",
                "_local/spooler/B": "SPB",
                "_local/spooler/Spool 81": "SPHIF81A",
            },
        }
        with tempfile.TemporaryDirectory() as temp:
            profiles = spools.read_profiles(self.write_profiles(temp, doc), 0)
        by_filament = {key: value for key, value in profiles.items() if key != "spools"}
        for nozzle in ("0.4", "0.6", ""):
            with self.subTest(nozzle=nozzle):
                context = (
                    "Creality Hi", nozzle, "Workshop", f"Creality Hi {nozzle} nozzle"
                )
                self.assertEqual(
                    spools.tray_preset(profiles, 81, row(81, "", filament=41), context),
                    None,
                )
                self.assertEqual(
                    spools.tray_preset(by_filament, 82, row(82, "", filament=43), context),
                    None,
                )
        hi = [
            ("Creality Hi", nozzle, "Workshop", f"Creality Hi {nozzle} nozzle")
            for nozzle in ("0.4", "0.6")
        ]
        self.assertEqual(
            [spools.tray_preset(by_filament, 82, row(82, "", filament=42), c) for c in hi],
            [
                ("_local/spooler/Hi Red 0.4", "SPR4"),
                ("_local/spooler/Hi Red 0.6", "SPR6"),
            ],
        )

    def test_colour_only_vetoes_a_clearly_different_spool(self):
        # Creality Hi on Moonraker reports 0RRGGBB codes. S1 reads PLA #7A2BD0 (purple).
        box = copy.deepcopy(HI_BOX)
        box["T1"]["color_value"][0] = "07A2BD0"
        hi = moonraker_view(
            {
                "eventtime": 1,
                "status": {"print_stats": {"state": "standby"}, "box": box},
            }
        )
        self.publish(
            [
                row(1, "Workshop K2 S1", colour="808080"),  # grey spool, purple slot
                row(
                    2, "Workshop K2 S2", colour="F4F4F4"
                ),  # near white: not proof, not vetoed
                row(3, "Workshop K2 S3", "PETG", colour="00000080"),  # alpha ignored
                row(
                    4, "Workshop K2 S4", "PETG", colour="", colours=["FF0000", "FFFFFF"]
                ),
            ]
        )
        _, accepted = self.matched(hi, device(protocol="moonraker"))
        found = slots(hi)
        self.assertEqual(found[1]["spool_state"], "colour")
        self.assertNotIn("spool", found[1])
        self.assertEqual([found[n]["spool"]["id"] for n in (2, 3, 4)], [2, 3, 4])
        self.assertEqual(sorted(accepted), [(0, 1), (0, 2), (0, 3)])

        cases = [
            ("", [], True),  # no declared colour: nothing to compare
            ("zz", [], True),  # malformed: no evidence either way
            ("#12345", [], True),
            (
                "",
                ["FF0000", "0000FF"],
                False,
            ),  # multicolour, every colour far from white
            ("", ["FF0000", 808080], True),  # a non-text entry is not evidence
            ("#FFFFFF", [], True),
            ("FFFFFF00", [], True),  # fully transparent alpha still compares RGB
            ("7A2BD0", [], False),
        ]
        for colour, colours, shown in cases:
            with self.subTest(colour=colour, colours=colours):
                hi = moonraker_view(
                    {
                        "eventtime": 1,
                        "status": {"print_stats": {"state": "standby"}, "box": HI_BOX},
                    }
                )
                self.publish([row(2, "Workshop K2 S2", colour=colour, colours=colours)])
                self.matched(hi, device(protocol="moonraker"))
                slot = slots(hi)[2]
                self.assertEqual("spool" in slot, shown)
                self.assertEqual(slot.get("spool_state"), None if shown else "colour")

    def test_missing_slot_colour_keeps_the_material_match(self):
        # The firmware sent no usable colour (a 1-element vector): the colour check is unsupported there,
        # so the spool still shows by material, and the Device tab keeps no preset without a colour.
        box = copy.deepcopy(HI_BOX)
        box["T1"]["color_value"] = ["07A2BD0"]
        hi = moonraker_view(
            {
                "eventtime": 1,
                "status": {"print_stats": {"state": "standby"}, "box": box},
            }
        )
        self.publish([row(1, "Workshop K2 S1", colour="808080")])
        moon = device(protocol="moonraker")
        self.matched(hi, moon)
        self.assertEqual(slots(hi)[1]["spool"]["id"], 1)
        tray = agent._ams(moon, hi, {(0, 0): "SPHIF81A"})["ams"][0]["tray"][0]
        self.assertEqual(tray["tray_info_idx"], "")

    def test_native_codes_and_device_tab_share_the_colour_decision(self):
        # Native K2 CFS reports #0RRGGBB: S1 #FF5500 (PLA), S2 #00AA55 (PLA).
        view = native_fixture("multi_cfs_sample.json")
        self.publish(
            [
                row(1, "Workshop K2 S1", colour="FF5500", filament=51),
                row(2, "Workshop K2 S2", colour="7A2BD0", filament=52),
            ]
        )
        doc = {
            "version": 1,
            "updated": int(time.time()) + 1,
            "filaments": {
                "51": {"Creality K2 Pro 0.4": "_local/spooler/Orange"},
                "52": {"Creality K2 Pro 0.4": "_local/spooler/Purple"},
            },
            "ids": {"_local/spooler/Orange": "SPOR", "_local/spooler/Purple": "SPPU"},
        }
        target = device()
        with tempfile.TemporaryDirectory() as temp:
            storage = self.write_profiles(temp, doc)
            candidates = agent._spooler_candidates(
                target,
                copy.deepcopy(view),
                {target.id: target},
                storage,
                ("Creality K2 Pro", "0.4", "Workshop", "Creality K2 Pro 0.4 nozzle"),
            )
        self.matched(view)
        self.assertEqual(slots(view)[1]["spool"]["id"], 1)
        self.assertEqual(slots(view)[2]["spool_state"], "colour")
        self.assertEqual(candidates, {(0, 0): ("_local/spooler/Orange", "SPOR", 1)})
        trays = agent._ams(target, view, {(0, 0): candidates[(0, 0)][1]})["ams"][0][
            "tray"
        ]
        self.assertEqual(trays[0]["tray_info_idx"], "SPOR")
        self.assertNotEqual(trays[1]["tray_info_idx"], "SPPU")


if __name__ == "__main__":
    unittest.main()
