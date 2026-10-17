"""The generated udev rule must cover every spec's USB ids."""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class UdevRuleTests(unittest.TestCase):
    def test_rules_file_is_current(self):
        spec = importlib.util.spec_from_file_location("gen", ROOT / "tools/gen_udev_rules.py")
        gen = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(gen)
        self.assertEqual(gen.RULES.read_text(encoding="utf-8"), gen.render(),
                         "run tools/gen_udev_rules.py")
        self.assertEqual(gen.INPUT_RULES.read_text(encoding="utf-8"), gen.render_input(),
                         "run tools/gen_udev_rules.py")


if __name__ == "__main__":
    unittest.main()
