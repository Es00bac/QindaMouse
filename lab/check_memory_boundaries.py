#!/usr/bin/env python3
"""Integration negatives: real p-code must reject missing memory, never save a trace.

Run on qinda with installed Ghidra and the reviewed Venus MMO host binary.
No instruction bytes are patched and no vendor executable is started.
"""
from copy import deepcopy
from pathlib import Path

from reference_trace import load_case, run_case


def main():
    source, original = load_case(Path(__file__).parent / "cases/holtek.json", "active-profile-3")
    mutations = {
        "vendor-load": lambda c: c["registers"].update(ECX="0x31000000"),
        "vendor-store": lambda c: c["registers"].update(ESP="0x20000010"),
        "hook-read": lambda c: c["hooks"][0].update(buffer={"value": "0x31000000"}),
        "helper-read": lambda c: c["stubs"][0].update(kind="memcpy", src={"value": "0x31000000"}),
        "helper-store": lambda c: c["stubs"][0].update(dest={"value": "0x31000000"}),
    }
    for name, mutate in mutations.items():
        case = deepcopy(original)
        mutate(case)
        try:
            run_case(source, case, ghidra=Path("/opt/ghidra"),
                     scratch=Path("/mnt/storage/qindamouse-re/verification-lab"), timeout=600)
        except RuntimeError as exc:
            if not any(message in str(exc) for message in
                       ["uninitialized memory read", "write outside declared memory"]):
                raise
            print(f"{name}: rejected at memory boundary", flush=True)
        else:
            raise AssertionError(f"{name}: unsafe run produced a fixture")


if __name__ == "__main__":
    main()
