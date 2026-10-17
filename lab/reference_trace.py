#!/usr/bin/env python3
"""Regenerate reference bytes by emulating a vendor host report builder.

This launches Ghidra, never the input binary. The Java script executes p-code
on emulated memory, intercepts explicitly declared HID sinks, and fails on
unlisted execution addresses. No QindaMouse driver is imported.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent.parent
LAB = Path(__file__).resolve().parent
KINDS = {"feature", "output", "record"}


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def number(value) -> int:
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise ValueError("address/number must be an integer or integer string")
    return int(value, 0) if isinstance(value, str) else int(value)


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def case_digest(source: dict, case: dict) -> str:
    return hashlib.sha256(canonical({"source": source, "case": case}).encode()).hexdigest()


def span(address, size, bits) -> tuple[int, int]:
    address, size = number(address), number(size)
    if not 0 <= address < 2 ** bits or size <= 0 or address + size > 2 ** bits:
        raise ValueError("memory span overflows its ABI address space")
    # The runner supports positive user-space addresses in native long values.
    if address + size > 2 ** 63 - 1:
        raise ValueError("memory span exceeds supported user address space")
    return address, address + size


def within_memory(address, size, case: dict) -> bool:
    start, end = span(address, size, case["bits"])
    spans = sorted(span(m["address"], m.get("size", len(_hex(m.get("data", "")))),
                        case["bits"]) for m in case["memory"])
    for lo, hi in spans:
        if lo <= start < hi:
            start = hi
        if start >= end:
            return True
    return False


def _hex(value: str) -> bytes:
    if not isinstance(value, str) or not re.fullmatch(r"(?:[0-9a-fA-F]{2})*", value):
        raise ValueError("memory/report data must contain complete hexadecimal bytes")
    return bytes.fromhex(value)


def load_case(path: Path, case_id: str) -> tuple[dict, dict]:
    manifest = json.loads(path.read_text())
    if manifest.get("version") != 1 or manifest.get("scope") != "host-report-builder":
        raise ValueError("only version 1 host-report-builder manifests are supported")
    source = manifest["source"]
    if not re.fullmatch(r"[0-9a-f]{64}", source["sha256"]):
        raise ValueError("source SHA256 is required")
    if not Path(source["binary"]).is_absolute() or not source.get("description"):
        raise ValueError("source needs an absolute host configuration binary and description")
    cases = manifest["cases"]
    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate case ids")
    case = next((c for c in cases if c["id"] == case_id), None)
    if case is None:
        raise ValueError(f"no case {case_id!r}")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", case_id):
        raise ValueError("case id must be a safe filename component")
    bits = case["bits"]
    if bits not in (32, 64):
        raise ValueError("only x86 32/64-bit host builders are supported")
    if not 0 < case.get("max_steps", 100000) <= 2000000:
        raise ValueError("max_steps must be 1..2000000")
    entry, stop = number(case["entry"]), number(case["stop"])
    span(entry, 1, bits)
    span(stop, 1, bits)
    ranges = [(number(r[0]), number(r[1])) for r in case["execution"]]
    if any(lo >= hi for lo, hi in ranges):
        raise ValueError("execution intervals are half-open [start, end)")
    if not any(lo <= entry < hi for lo, hi in ranges) or entry == stop:
        raise ValueError("entry must be allowed and differ from stop")
    total = 0
    for mem in case["memory"]:
        size = number(mem.get("size", len(_hex(mem.get("data", "")))))
        data = _hex(mem.get("data", ""))
        if size <= 0 or len(data) > size:
            raise ValueError("memory size must contain its data")
        address, _ = span(mem["address"], size, bits)
        if any(address < hi and lo < address + size for lo, hi in ranges):
            raise ValueError("initial memory must not overwrite vendor instructions")
        total += size
    if total > 16 * 1024 * 1024:
        raise ValueError("emulated initial memory exceeds 16 MiB")
    hooks = case.get("hooks", [])
    observations = case.get("observations", [])
    if not hooks and not observations:
        raise ValueError("case must capture a HID report or an observed record")
    hook_addrs = []
    for hook in hooks:
        hook_addrs.append(number(hook["at"]))
        if hook["kind"] not in KINDS or not hook.get("evidence"):
            raise ValueError("HID hooks need a known report kind and evidence citation")
        if not 0 <= hook.get("stack_pop", 0) <= 256:
            raise ValueError("hook stack_pop out of range")
    for stub in case.get("stubs", []):
        hook_addrs.append(number(stub["at"]))
        if stub["kind"] not in {"memset", "memcpy", "return"} or not stub.get("evidence"):
            raise ValueError("only documented memset, memcpy and pure-return stubs are supported")
        if not 0 <= stub.get("stack_pop", 0) <= 256:
            raise ValueError("stub stack_pop out of range")
    if len(hook_addrs) != len(set(hook_addrs)) or stop in hook_addrs:
        raise ValueError("ambiguous hook/stub/stop address")
    for observation in observations:
        if observation["kind"] not in KINDS:
            raise ValueError("unknown observation kind")
        if not 0 < number(observation["length"]) <= 65536:
            raise ValueError("observation length out of range")
    if not case.get("inputs") or not case.get("evidence"):
        raise ValueError("case needs semantic inputs and static evidence citations")
    return source, case


def validate_fixture(fixture: dict, source: dict, case: dict) -> None:
    oracle = fixture["oracle"]
    if fixture.get("version") != 1 or oracle.get("kind") != "ghidra-pcode-host":
        raise ValueError("fixture is not a host p-code reference trace")
    if oracle["source"] != source or oracle["case_sha256"] != case_digest(source, case):
        raise ValueError("fixture source or case provenance differs from its manifest")
    if oracle["case_id"] != case["id"] or oracle["inputs"] != case["inputs"]:
        raise ValueError("fixture semantic inputs differ from the case")
    if oracle["entry"] != case["entry"] or oracle["stop"] != case["stop"]:
        raise ValueError("fixture execution boundaries differ from the case")
    if not 0 < oracle["instructions"] <= case.get("max_steps", 100000):
        raise ValueError("invalid emulation instruction count")
    if not oracle["ghidra_version"] or not oracle["language"]:
        raise ValueError("fixture is missing emulator identity")
    if not oracle["language"].startswith(f"x86:LE:{case['bits']}:"):
        raise ValueError("fixture language differs from the case ABI")
    dispatches = oracle.get("dispatches")
    stubs = oracle.get("stub_calls")
    if not isinstance(dispatches, int) or not isinstance(stubs, list) or \
            not oracle["instructions"] <= dispatches <= case.get("max_steps", 100000) or \
            dispatches != oracle["instructions"] + len(stubs) + len(fixture["reports"]):
        raise ValueError("fixture dispatch/helper metadata is inconsistent")
    if oracle.get("unspecified_registers") != "zero":
        raise ValueError("fixture lacks deterministic register initialization")
    outputs = fixture["reports"] + fixture["observations"]
    if not outputs:
        raise ValueError("trace produced no bytes")
    for output in outputs:
        if output["kind"] not in KINDS or not 0 < len(_hex(output["data"])) <= 65536:
            raise ValueError("invalid captured output")
    hooks = {number(h["at"]): h for h in case.get("hooks", [])}
    for report in fixture["reports"]:
        hook = hooks.get(number(report["call"]))
        if hook is None or report["kind"] != hook["kind"]:
            raise ValueError("captured report differs from a declared HID hook")
        length = len(_hex(report["data"]))
        if "value" in hook["length"] and length != number(hook["length"]["value"]):
            raise ValueError("captured report length differs from its hook")
        if not within_memory(report["buffer"], length, case):
            raise ValueError("captured report is outside declared memory")
        if "value" in hook["buffer"] and number(report["buffer"]) != number(hook["buffer"]["value"]):
            raise ValueError("captured report address differs from its hook")
    defined_stubs = {number(s["at"]): s for s in case.get("stubs", [])}
    for called in stubs:
        stub = defined_stubs.get(number(called["at"]))
        if stub is None or called["kind"] != stub["kind"]:
            raise ValueError("recorded helper differs from a declared stub")
        if stub["kind"] in {"memcpy", "memset"}:
            if not within_memory(called["dest"], called["length"], case) or \
                    number(called["return"]) != number(called["dest"]):
                raise ValueError("recorded helper write is outside declared memory")
        elif "value" in stub["return"] and number(called["return"]) != number(stub["return"]["value"]):
            raise ValueError("recorded helper return differs from its declaration")
    required = case.get("expected_reports")
    if required is not None and len(fixture["reports"]) != required:
        raise ValueError(f"expected {required} intercepted reports")
    if len(fixture["observations"]) != len(case.get("observations", [])):
        raise ValueError("missing observed record")
    for captured, observation in zip(fixture["observations"], case.get("observations", [])):
        if captured["id"] != observation["id"] or captured["kind"] != observation["kind"] or \
                len(_hex(captured["data"])) != number(observation["length"]):
            raise ValueError("captured observation differs from its declaration")
        if not within_memory(captured["address"], observation["length"], case):
            raise ValueError("captured observation is outside declared memory")
        if "value" in observation["address"] and \
                number(captured["address"]) != number(observation["address"]["value"]):
            raise ValueError("captured observation address differs from its declaration")


def run_case(source: dict, case: dict, *, ghidra: Path, scratch: Path,
             timeout: int) -> dict:
    binary = Path(source["binary"])
    if digest(binary) != source["sha256"]:
        raise ValueError("vendor binary SHA256 does not match the reviewed source")
    # qinda's /tmp is a small tmpfs. All JVM temp files and Ghidra projects
    # are constrained to the explicitly selected on-disk research directory.
    scratch = scratch.resolve()
    if not scratch.is_relative_to(Path("/mnt/storage/qindamouse-re")):
        raise ValueError("scratch must be under /mnt/storage/qindamouse-re/")
    if any(part.startswith(".") for part in scratch.parts):
        raise ValueError("Ghidra scratch path must not contain dot-prefixed directories")
    scratch.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="trace-", dir=scratch) as work:
        work = Path(work)
        request = {"source": source, "case": case,
                   "case_sha256": case_digest(source, case)}
        req = work / "request.json"
        out = work / "trace.json"
        req.write_text(json.dumps(request))
        env = dict(os.environ, TMPDIR=str(work))
        # Keep Java's own temporary files off /tmp as well.
        env["JAVA_TOOL_OPTIONS"] = f"-Djava.io.tmpdir={work}"
        command = [str(ghidra / "support/analyzeHeadless"), str(work), "project",
                   "-import", str(binary), "-noanalysis", "-deleteProject",
                   "-scriptPath", str(LAB), "-postScript", "VendorTrace.java",
                   str(req), str(out), "-log", str(work / "ghidra.log"),
                   "-scriptlog", str(work / "script.log")]
        run = subprocess.run(command, env=env, capture_output=True, text=True, timeout=timeout)
        if run.returncode or not out.exists():
            raise RuntimeError("Ghidra trace failed:\n" + (run.stdout + run.stderr)[-10000:])
        fixture = json.loads(out.read_text())
        validate_fixture(fixture, source, case)
        if digest(binary) != source["sha256"]:
            raise ValueError("vendor binary changed during the trace")
        return fixture


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("manifest", type=Path)
    ap.add_argument("case")
    ap.add_argument("--output", type=Path)
    ap.add_argument("--validate", type=Path, help="validate provenance without running Ghidra")
    ap.add_argument("--check", type=Path, help="regenerate and compare an existing fixture")
    ap.add_argument("--ghidra", type=Path, default=Path("/opt/ghidra"))
    ap.add_argument("--scratch", type=Path,
                    default=Path("/mnt/storage/qindamouse-re/verification-lab"))
    ap.add_argument("--timeout", type=int, default=600)
    args = ap.parse_args(argv)
    try:
        source, case = load_case(args.manifest, args.case)
        if args.validate:
            validate_fixture(json.loads(args.validate.read_text()), source, case)
            print(f"{args.case}: fixture provenance valid (no emulation run)")
            return 0
        fixture = run_case(source, case, ghidra=args.ghidra, scratch=args.scratch,
                           timeout=args.timeout)
        if args.check and fixture != json.loads(args.check.read_text()):
            raise ValueError("regenerated trace differs from the committed fixture")
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(fixture, indent=2) + "\n")
        print(f"{args.case}: {len(fixture['reports'])} boundary captures, "
              f"{len(fixture['observations'])} stop observations, "
              f"{fixture['oracle']['instructions']} emulated instructions")
        return 0
    except (KeyError, ValueError, OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        ap.exit(1, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
