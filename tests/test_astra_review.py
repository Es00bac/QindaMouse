"""Review-input selection must keep related but distinct families separate."""
from pathlib import Path
import tempfile
import unittest

from lab.astra_review import _paths


class ReviewInputTests(unittest.TestCase):
    def test_explicit_family_members_and_no_prefix_collision(self):
        with tempfile.TemporaryDirectory() as folder:
            repo = Path(folder)
            (repo / "qindamouse/devices").mkdir(parents=True)
            (repo / "tests").mkdir()
            names = ("test_driver_holtek.py", "test_driver_holtek_redragon.py",
                     "test_driver_areson.py", "test_driver_areson_oem.py",
                     "test_driver_hidpp.py", "test_driver_logitech_g600.py",
                     "test_driver_corsair.py", "test_driver_corsair_unrelated.py")
            for name in names:
                (repo / "tests" / name).touch()
            for family, wanted in {
                "holtek": names[:1], "holtek-redragon": names[1:2],
                "areson": names[2:4], "logitech": names[4:6],
                "corsair": names[6:7],
            }.items():
                with self.subTest(family=family):
                    self.assertEqual([p.name for p in _paths(family, repo)["tests"]],
                                     sorted(wanted))


if __name__ == "__main__":
    unittest.main()
