"""Offline checks for lab recipe provenance and genuine saved reference bytes."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from lab.reference_trace import load_case, run_case, validate_fixture


ROOT = Path(__file__).resolve().parent.parent


class ReferenceTraceTests(unittest.TestCase):
    def setUp(self):
        self.path = ROOT / "lab/cases/holtek.json"
        self.source, self.case = load_case(self.path, "active-profile-3-commit")
        self.fixture = json.loads((ROOT / "tests/fixtures/holtek/active-profile-3-commit.json").read_text())

    def test_all_committed_native_fixtures_match_their_case_provenance(self):
        found = 0
        for manifest in sorted((ROOT / "lab/cases").glob("*.json")):
            data = json.loads(manifest.read_text())
            if data.get("scope") != "host-report-builder":
                continue
            for case in data["cases"]:
                with self.subTest(family=data["family"], case=case["id"]):
                    source, case = load_case(manifest, case["id"])
                    fixture = ROOT / "tests/fixtures" / data["family"] / f"{case['id']}.json"
                    validate_fixture(json.loads(fixture.read_text()), source, case)
                    found += 1
        self.assertGreaterEqual(found, 2)

    def test_holtek_active_profile_and_optional_commit(self):
        self.assertEqual([r["data"] for r in self.fixture["reports"]], [
            "02f32c00020000000300000000000000",
            "02f10201000000000000000000000000",
        ])
        no_commit = json.loads((ROOT / "tests/fixtures/holtek/active-profile-3.json").read_text())
        self.assertEqual(no_commit["reports"], self.fixture["reports"][:1])
        self.assertEqual(self.fixture["oracle"]["language"], "x86:LE:32:default")

    def test_changed_input_invalidates_fixture(self):
        changed = deepcopy(self.case)
        changed["inputs"]["active_profile"] = 4
        with self.assertRaisesRegex(ValueError, "provenance"):
            validate_fixture(self.fixture, self.source, changed)

    def test_changed_source_invalidates_fixture(self):
        changed = dict(self.source, sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "provenance"):
            validate_fixture(self.fixture, changed, self.case)

    def test_missing_report_is_rejected(self):
        changed = deepcopy(self.fixture)
        changed["reports"].pop()
        with self.assertRaises(ValueError):
            validate_fixture(changed, self.source, self.case)

    def test_handcrafted_static_fixture_is_not_a_native_trace(self):
        changed = deepcopy(self.fixture)
        changed["oracle"]["kind"] = "static-table"
        with self.assertRaisesRegex(ValueError, "not a host p-code"):
            validate_fixture(changed, self.source, self.case)

    def test_malformed_trace_bytes_are_rejected(self):
        changed = deepcopy(self.fixture)
        changed["reports"][0]["data"] = "02f"
        with self.assertRaisesRegex(ValueError, "hexadecimal"):
            validate_fixture(changed, self.source, self.case)

    def test_capture_contract_mutations_are_rejected(self):
        mutations = [
            lambda f: f["reports"][0].update(call="0xdeadbeef"),
            lambda f: f["reports"][0].update(buffer="0xdeadbeef"),
            lambda f: f["reports"][0].update(kind="output"),
            lambda f: f["oracle"].update(language="x86:LE:64:default"),
            lambda f: f["oracle"].pop("dispatches"),
            lambda f: f["oracle"]["stub_calls"][0].update(dest="0xdeadbeef"),
        ]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                changed = deepcopy(self.fixture)
                mutate(changed)
                with self.assertRaises(ValueError):
                    validate_fixture(changed, self.source, self.case)

    def test_record_observation_mutations_are_rejected(self):
        source, case = load_case(ROOT / "lab/cases/logitech.json", "key-left-ctrl-a")
        fixture = json.loads((ROOT / "tests/fixtures/logitech/key-left-ctrl-a.json").read_text())
        for fields in [{"id": "wrong"}, {"address": "0xdeadbeef"},
                       {"kind": "feature"}, {"data": "80"}]:
            with self.subTest(fields=fields):
                changed = deepcopy(fixture)
                changed["observations"][0].update(fields)
                with self.assertRaises(ValueError):
                    validate_fixture(changed, source, case)

    def test_unreviewed_binary_fails_before_ghidra_launch(self):
        with tempfile.NamedTemporaryFile() as binary:
            binary.write(b"different source")
            binary.flush()
            source = dict(self.source, binary=binary.name)
            with self.assertRaisesRegex(ValueError, "SHA256"):
                run_case(source, self.case, ghidra=Path("/does/not/exist"),
                         scratch=Path("/tmp/forbidden"), timeout=1)

    def test_out_of_scope_or_unbounded_recipes_are_rejected(self):
        original = json.loads(self.path.read_text())
        mutations = [
            lambda m: m.update(scope="firmware"),
            lambda m: m["cases"][1].update(max_steps=2000001),
            lambda m: m["cases"][1].update(execution=[["0x410200", "0x41020e"]]),
            lambda m: m["cases"][1]["stubs"][0].update(kind="load-library"),
            lambda m: m["cases"][1]["memory"].append({"address": "0x410140", "data": "c3"}),
            lambda m: m["cases"][1]["memory"].append({"address": "0xffffffff", "data": "0000"}),
        ]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                changed = deepcopy(original)
                mutate(changed)
                with tempfile.NamedTemporaryFile(mode="w", suffix=".json") as manifest:
                    json.dump(changed, manifest)
                    manifest.flush()
                    with self.assertRaises(ValueError):
                        load_case(Path(manifest.name), "active-profile-3-commit")


if __name__ == "__main__":
    unittest.main()
