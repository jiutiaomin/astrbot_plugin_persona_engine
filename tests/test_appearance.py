import tempfile
import unittest
from pathlib import Path
import appearance


class AppearanceTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.prefs = dict(mode="dark", character="whale", colors={"whale": {"accent":"#123456"}},
                          wall="sand", mask=88, glass=25, glow=19, tint=23, wallBlur=5)

    def test_motion_roundtrip_and_validation(self):
        motion = dict(speed=1.05, stiffness=380, damping=32, mass=.95, amplitude=.6,
                      preset="custom", reduced=True)
        prefs = self.prefs | {"motion": motion}
        appearance.save(self.folder, {"prefs": prefs})
        for patch in [dict(speed=True), dict(stiffness=801), dict(damping=11),
                      dict(mass=float("nan")), dict(amplitude=0), dict(preset="none"),
                      dict(reduced=1), dict(foo=[])]:
            with self.assertRaises(ValueError):
                appearance.save(self.folder, {"prefs": self.prefs | {"motion": motion | patch}})
        self.assertEqual(appearance.read(self.folder)["prefs"], prefs)
        for bad in [None, [], {}, {"speed": 1}]:
            with self.assertRaises(ValueError):
                appearance.validate(self.prefs | {"motion": bad})

    def test_transparency_range(self):
        for value in (0, 14, 30, 31, 75, 100):
            appearance.save(self.folder, {"prefs":self.prefs | {"tint":value}})
            self.assertEqual(appearance.read(self.folder)["prefs"]["tint"],value)
        for value in (-1,101,True):
            with self.assertRaises(ValueError):
                appearance.save(self.folder, {"prefs":self.prefs | {"tint":value}})

    def test_roundtrip_and_validation(self):
        self.assertIsNone(appearance.read(self.folder)["prefs"])
        appearance.save(self.folder, {"prefs":self.prefs})
        for patch in ({"mask":2},{"glass":True},{"wall":"url()"},{"character":"constructor"},
                      {"colors":{"whale":{"accent":"url(file)"}}},{"mode":"other"},{"growth":True}):
            with self.assertRaises(ValueError):
                appearance.save(self.folder, {"prefs":self.prefs | patch})
        self.assertEqual(appearance.read(self.folder)["prefs"], self.prefs)

    def test_wall_requires_explicit_payload_and_survives_color_changes(self):
        data = {"prefs":self.prefs | {"wall":"custom"}}
        for image in ("", "data:image/svg+xml;base64,eA==", appearance.JPEG+"*"):
            with self.assertRaises(ValueError):
                appearance.save(self.folder, data | {"image":image})
        sample = appearance.JPEG + "/9j/2Q=="
        appearance.save(self.folder, data | {"image":sample})
        appearance.save(self.folder, {"prefs":self.prefs})
        self.assertEqual(appearance.read(self.folder)["image"], sample)
        appearance.save(self.folder, {"prefs":self.prefs,"image":""})
        self.assertEqual(appearance.read(self.folder)["image"], "")

