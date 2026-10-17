#!/usr/bin/env python3
"""Check input and vendor subregister writes using genuine host instructions.

These are lab regressions, not report-reference fixtures. No vendor bytes
are patched and neither binary is started as a native executable.
"""
from copy import deepcopy
from pathlib import Path

from reference_trace import load_case, run_case


def execute(source, case):
    return run_case(source, case, ghidra=Path("/opt/ghidra"),
                    scratch=Path("/mnt/storage/qindamouse-re/verification-lab"), timeout=600)


def main():
    base = Path(__file__).parent
    source, case = load_case(base / "cases/logitech.json", "key-left-ctrl-a")
    case = deepcopy(case)
    # Only CH initializes the input pointer. The vendor's MOV RSI,RCX must
    # see 0x1000, rather than erase CH while reading initially absent CL.
    case["registers"].pop("RCX")
    case["registers"]["CH"] = "0x10"
    case["memory"][0]["address"] = "0x1000"
    fixture = execute(source, case)
    assert fixture["observations"][0]["data"] == "80020104"
    print("high-byte input followed by vendor full-register read: preserved", flush=True)

    source, case = load_case(base / "cases/holtek.json", "active-profile-3")
    case = deepcopy(case)
    # Actual vendor MOV CL,[ESI+0x58], then stop before the next instruction.
    # A full ECX observation must retain CH=0x10 alongside the new CL=3.
    case.update(entry="0x41016f", stop="0x410172", execution=[["0x41016f", "0x410172"]],
                registers={"ESI": "0x10000000", "CH": "0x10"}, hooks=[], stubs=[],
                expected_reports=0,
                observations=[{"id": "partial-register-address", "kind": "record",
                               "address": {"reg": "ECX"}, "length": 1}])
    case["memory"].append({"address": "0x1003", "data": "aa"})
    fixture = execute(source, case)
    assert fixture["observations"][0]["address"] == "0x1003"
    assert fixture["observations"][0]["data"] == "aa"
    print("vendor partial-register write preserves initialized high byte: preserved", flush=True)


if __name__ == "__main__":
    main()
