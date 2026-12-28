import unittest

from crealitycontrol.protocol import native_view


def external_report(*materials, **box):
    return {"type": 1, "id": 0, "state": 0, "materials": list(materials), **box}


def sample(*reports, cfs_connect=0, enable=1):
    return native_view(
        {
            "cfsConnect": cfs_connect,
            "boxsInfo": {"enable": enable, "materialBoxs": list(reports)},
        }
    )


class NativeExternalTests(unittest.TestCase):
    def setUp(self):
        self.slot = {
            "id": 0,
            "state": 1,
            "name": "Generic PETG",
            "type": "PETG",
            "color": "#01234AB",
            "percent": 75,
        }

    def test_external_is_separate_even_when_cfs_is_off(self):
        cfs = {"type": 0, "id": 1, "state": 1, "materials": [self.slot]}
        ext = external_report(self.slot)
        for cfs_connect, enable in ((0, 1), (1, 0), (1, 1)):
            with self.subTest(cfs_connect=cfs_connect, enable=enable):
                view = sample(cfs, ext, cfs_connect=cfs_connect, enable=enable)
                self.assertEqual(view["external"], {**self.slot, "color": "#1234AB"})
                self.assertEqual(
                    [box["id"] for box in view["boxes"]],
                    [0] if cfs_connect and enable else [],
                )
        self.assertEqual(sample(ext, cfs_connect=1)["boxes"], [])

    def test_factory_placeholder_empty_and_absent_are_distinct(self):
        placeholder = {
            "id": 0,
            "state": 1,
            "type": "",
            "name": "",
            "color": "",
            "percent": 100,
        }
        blank = {
            "id": 0,
            "state": None,
            "type": "",
            "name": "",
            "color": "",
            "percent": None,
        }
        self.assertEqual(sample(external_report(placeholder))["external"], blank)
        self.assertEqual(
            sample(external_report({**self.slot, "state": 0}))["external"],
            {**blank, "state": 0},
        )
        self.assertEqual(
            sample(external_report({**self.slot, "state": 2}))["external"]["type"],
            "PETG",
        )
        self.assertIsNone(sample()["external"])

    def test_invalid_or_ambiguous_reports_do_not_choose_an_external_slot(self):
        ext = external_report(self.slot)
        for reports in (
            (ext, {**ext, "id": "0"}),
            (ext, {**ext, "type": 0}),
            (external_report(self.slot, self.slot),),
            (external_report({**self.slot, "id": 1}),),
            (external_report({**self.slot, "state": True}),),
            (external_report(self.slot, state="disconnect"),),
            (external_report(self.slot, type=True),),
            (external_report(self.slot, id=1),),
        ):
            with self.subTest(reports=reports):
                self.assertIsNone(sample(*reports)["external"])
        self.assertIsNone(sample(ext, enable="unknown")["external"])
