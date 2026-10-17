#!/usr/bin/env python3
"""Second-model review of one family's decoded protocol (GPT 6 Astra via Codex).

    python3 lab/astra_review.py corsair --evidence /mnt/storage/qindamouse-re/evidence/corsair

Astra reads the protocol document, the driver, the specs and the tests, and
the evidence the family's decoder exported (REA/Ghidra function listings,
tables, config excerpts), and reports every statement the evidence does not
support. Only host configuration software is in scope. Pass --vendor once
per exact configuration file or directory; do not pass an entire vendor
catalogue. It runs in Codex's read-only sandbox.

The result is written to docs/verification/<family>-astra.json and .md; the
exit status is 1 while critical or major findings remain.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCHEMA = Path(__file__).resolve().parent / "astra_findings.schema.json"
MODEL = "gpt-6-astra"

DRIVERS = {"logitech": ["hidpp.py", "logitech_g600.py"], "holtek-redragon": ["holtek_redragon.py"],
           "asus-rog": ["asus_rog.py"]}
DOCS = {"logitech": "logitech.md", "areson": "areson-oem.md"}
TESTS = {
    "logitech": ["test_driver_hidpp*.py", "test_driver_logitech*.py"],
    "areson": ["test_driver_areson.py", "test_driver_areson_oem.py"],
    "holtek": ["test_driver_holtek.py"],
    "holtek-redragon": ["test_driver_holtek_redragon.py"],
}

PROMPT = """Review the decoded USB HID protocol of the {family} mouse family in QindaMouse,
a Linux configuration tool for gaming mice. The protocol was worked out from
the vendor's Windows host configuration software for interoperability.
Your task is to check it, without changing files or executing vendor code.

Scope: only host-side configuration commands, records, model tables and
default profiles in the exact vendor paths listed below. Do not inspect
firmware/update images, bootloaders, update modes, updater checks or updater
directories, including any such material mentioned in evidence. Firmware
updates are explicitly excluded by docs/VERIFICATION.md. A firmware-update
entry in a spec's windows list must remain a gap, and is not a review defect.
Do not open hardware, hidraw nodes, operating-system device APIs or a network.

Files:
- protocol document: {doc}
- driver: {drivers}
- device specs: {specs}
- tests: {tests}
- evidence exported by the decoder (function listings, tables, excerpts): {evidence}
- permitted host configuration vendor files/directories, read-only: {vendor}

Check, statement by statement:
1. Every fact in the protocol document (report ids, lengths, command bytes,
   field offsets and encodings, checksums, value tables, sequences, timing)
   against the evidence and the vendor files. Cite the address or file you
   checked.
2. That the driver encodes and decodes exactly what the document states
   (read the code paths that build and parse reports).
3. That the expected bytes in the tests come from the evidence, not from the
   driver itself.
4. That nothing the driver sends goes beyond what the vendor software sends
   for the same setting.
5. That static decompilation or disassembly is called static, and a traced
   claim has a genuine emulated host-function run with binary SHA256,
   function address, inputs and captured output. Driver-generated expected
   values, copied constants and handcrafted transcripts are not execution
   traces. Missing trace coverage remains a gap, even if static bytes agree.
6. That the specs' Windows-feature audit records gaps honestly and does not
   count an unimplemented or unsupported feature as covered.

Report each discrepancy or unsupported statement as a finding (critical: a
wrong byte the driver would send or a misread value; major: an unsupported
fact the driver relies on; minor: a documentation error; note: anything
else worth a look). List the statements you confirmed. Do not modify any
file.
"""


def _paths(family: str, repo: Path) -> dict:
    drivers = [repo / "qindamouse/drivers" / f for f in
               DRIVERS.get(family, [family.replace("-", "_") + ".py"])]
    doc = repo / "docs/protocols" / DOCS.get(family, f"{family}.md")
    specs = []
    for path in sorted((repo / "qindamouse/devices").glob("*.json")):
        fam = json.loads(path.read_text()).get("family", "")
        if fam == family or (family == "logitech" and fam.startswith("logitech")):
            specs.append(path)
    patterns = TESTS.get(family, [f"test_driver_{family.replace('-', '_')}.py"])
    tests = sorted({path for pattern in patterns for path in (repo / "tests").glob(pattern)})
    return {"doc": doc, "drivers": drivers, "specs": specs, "tests": tests}


def render_md(family: str, result: dict) -> str:
    lines = [f"# {family}: second-model review", "",
             f"Reviewer: {MODEL} (Codex, read-only), {time.strftime('%Y-%m-%d')}.", "",
             result["summary"], "", "## Findings", ""]
    for f in result["findings"] or [{"severity": "none", "location": "", "statement": "No findings.",
                                     "evidence_shows": "", "suggested_fix": ""}]:
        lines += [f"- **{f['severity']}** {f['location']}: {f['statement']}",
                  f"  - evidence: {f['evidence_shows']}" if f["evidence_shows"] else "",
                  f"  - fix: {f['suggested_fix']}" if f["suggested_fix"] else ""]
    lines += ["", "## Confirmed", ""] + [f"- {c}" for c in result["confirmed"]]
    return "\n".join(line for line in lines if line != "") + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("family")
    ap.add_argument("--evidence", required=True, help="folder of exported evidence")
    ap.add_argument("--vendor", action="append", required=True,
                    help="exact host configuration file/directory; repeat as needed (no updater trees)")
    ap.add_argument("--repo", default=str(ROOT))
    ap.add_argument("--timeout", type=int, default=3600)
    args = ap.parse_args(argv)
    repo = Path(args.repo).resolve()
    p = _paths(args.family, repo)
    inputs = [p["doc"], *p["drivers"], Path(args.evidence), *map(Path, args.vendor)]
    missing = [str(x) for x in inputs if not x.exists()]
    if missing:
        print(f"missing: {', '.join(missing)}", file=sys.stderr)
        return 2
    prompt = PROMPT.format(family=args.family, doc=p["doc"],
                           drivers=", ".join(map(str, p["drivers"])),
                           specs=", ".join(map(str, p["specs"])) or "(none)",
                           tests=", ".join(map(str, p["tests"])) or "(none)",
                           evidence=args.evidence, vendor=", ".join(args.vendor))
    out_dir = repo / "docs/verification"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_json = out_dir / f"{args.family}-astra.json"
    cmd = ["codex", "exec", "-m", MODEL, "-s", "read-only", "--skip-git-repo-check",
           "--ephemeral", "--color", "never", "-C", str(repo),
           "--output-schema", str(SCHEMA), "-o", str(out_json), "-"]
    run = subprocess.run(cmd, input=prompt, text=True, capture_output=True,
                         timeout=args.timeout)
    if run.returncode != 0 or not out_json.exists():
        print(run.stderr[-2000:], file=sys.stderr)
        return 2
    result = json.loads(out_json.read_text())
    out_json.write_text(json.dumps(result, indent=1) + "\n")
    (out_dir / f"{args.family}-astra.md").write_text(render_md(args.family, result))
    open_ = [f for f in result["findings"] if f["severity"] in ("critical", "major")]
    print(f"{args.family}: {len(result['confirmed'])} confirmed, {len(result['findings'])} "
          f"findings ({len(open_)} critical or major)")
    return 1 if open_ else 0


if __name__ == "__main__":
    sys.exit(main())
