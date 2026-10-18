"""Command-line access to the library: list, read, report, apply, backup.

    python3 -m qindamouse.cli nodes            every hidraw node (find unknown mice)
    python3 -m qindamouse.cli list             supported mice that are connected
    python3 -m qindamouse.cli read [-d ID] [--json]
    python3 -m qindamouse.cli report [-d ID]   Markdown for a hardware-test issue
    python3 -m qindamouse.cli apply FILE [-d ID] [--dry-run]
    python3 -m qindamouse.cli backup [-d ID]
    python3 -m qindamouse.cli parity [ID]      Windows features each model still lacks

``report`` only reads. It is how an owner confirms a decoded mouse, so a
spec can move from ``decoded`` to ``read-verified``.
"""
from __future__ import annotations

import argparse
import json
import platform
import sys
from pathlib import Path

from . import __version__, actions as act, keys, registry
from .driver import WriteBlocked
from .session import DeviceEntry, MouseSession, SessionError, _json_default


def _hex(value) -> str:
    return "-" if value is None else f"{value:04x}"


def cmd_nodes(args) -> int:
    for n in registry.enumerate_nodes():
        usages = " ".join(f"{p:04x}:{u:04x}" for p, u in n.usages) or "-"
        if (n.vid, n.pid) in registry.BOOTLOADERS:
            print(f"{n.path.decode()}  {n.vid:04x}:{n.pid:04x}  BOOTLOADER "
                  f"({registry.BOOTLOADERS[(n.vid, n.pid)]}); QindaMouse will not touch it")
            continue
        print(f"{n.path.decode()}  {n.vid:04x}:{n.pid:04x}  bus {n.bus:02x}  "
              f"if {'-' if n.interface is None else n.interface}  usages {usages}  "
              f"ids {list(n.report_ids) or '-'}  {n.manufacturer} {n.product}".rstrip())
    return 0


def _pick(session: MouseSession, device: str | None) -> DeviceEntry:
    entries = session.discover(include_demo=bool(device and device.startswith("demo:")))
    if device and device.startswith("demo:"):
        wanted = device[5:]
        entries = [e for e in entries if e.demo and e.spec.id == wanted]
    elif device:
        entries = [e for e in entries if not e.demo and e.spec.id == device]
    else:
        entries = [e for e in entries if not e.demo]
    if not entries:
        raise SessionError("no matching mouse is connected (try `nodes` and `list`)")
    if len(entries) > 1 and not device:
        names = ", ".join(sorted({e.spec.id for e in entries}))
        raise SessionError(f"several mice are connected ({names}); choose one with -d")
    return entries[0]


def cmd_list(args) -> int:
    session = MouseSession()
    found = session.discover(include_demo=args.demo)
    if not found:
        print("No supported mouse is connected.")
    for e in found:
        where = "demo" if e.demo else e.node.path.decode()
        print(f"{e.spec.id:32} {e.spec.vendor} {e.spec.name}  [{e.spec.support}]  {where}")
    return 0


def _setting_lines(spec, values: dict, indent: str) -> list[str]:
    lines = []
    for setting_id, value in values.items():
        try:
            setting = spec.setting(setting_id)
            lines.append(f"{indent}{setting.label}: {setting.text(value)}")
        except KeyError:
            lines.append(f"{indent}{setting_id}: {value}")
    return lines


def _summary(spec, config) -> list[str]:
    lines = []
    for index, profile in enumerate(config.profiles):
        mark = " (active)" if index == config.active_profile else ""
        lines.append(f"Profile {index + 1}{mark}")
        keys_ = [b.id for b in spec.buttons] + [f"{b.id}@{l.id}" for l in spec.layers
                                                  for b in spec.buttons]
        for key in keys_ if spec.actions else ():   # no kinds: bindings are not read
            action = profile.buttons.get(key)
            text = act.describe(action, keys.key_name, keys.consumer_name) if action else "-"
            lines.append(f"  {spec.binding_label(key):24} {text}")
        if profile.dpi:
            stages = ", ".join(f"{s.x}" + (f"x{s.y}" if s.y else "")
                               for s in profile.dpi.stages if s.enabled)
            lines.append(f"  DPI: {stages} (stage {profile.dpi.active + 1} active)")
        if profile.polling:
            lines.append(f"  Polling: {profile.polling} Hz")
        for zone, state in profile.lighting.items():
            r, g, b = state.color
            lines.append(f"  Lighting {zone}: {state.mode} #{r:02x}{g:02x}{b:02x} "
                         f"{state.brightness}%")
        lines += _setting_lines(spec, profile.settings, "  ")
    lines += _setting_lines(spec, config.settings, "")
    for slot, macro in sorted(config.macros.items()):
        lines.append(f"Macro {slot + 1}: {macro.name or '(unnamed)'}, "
                     f"{len(macro.events)} events")
    for name, value in sorted(config.info.items()):      # firmware, serial, battery, ...
        if name != "demo" and not str(name).startswith('_'):
            text = ("yes" if value else "no") if isinstance(value, bool) else \
                f"{value} %" if name == "battery" else value
            lines.append(f"{str(name).replace('_', ' ').capitalize()}: {text}")
    return lines


def cmd_read(args) -> int:
    session = MouseSession()
    entry = _pick(session, args.device)
    config = session.connect(entry)
    try:
        if args.json:
            print(json.dumps({"device": entry.spec.id, "config": config.to_dict()},
                             indent=1, default=_json_default))
        else:
            print(f"{entry.spec.vendor} {entry.spec.name} [{entry.spec.support}]")
            print("\n".join(_summary(entry.spec, config)))
    finally:
        session.disconnect()
    return 0


def cmd_report(args) -> int:
    session = MouseSession()
    out = [f"## QindaMouse hardware report", "",
           f"- QindaMouse {__version__}, Python {platform.python_version()}, "
           f"kernel {platform.release()}"]
    try:
        entry = _pick(session, args.device)
    except SessionError as exc:
        out += [f"- No supported mouse selected: {exc}", "", "hidraw nodes:", "```"]
        for n in registry.enumerate_nodes():
            out.append(f"{n.vid:04x}:{n.pid:04x} if {n.interface} "
                       f"usages {[f'{p:04x}:{u:04x}' for p, u in n.usages]} {n.product}")
        out.append("```")
        print("\n".join(out))
        return 1
    n = entry.node
    out.append(f"- Mouse: {entry.spec.vendor} {entry.spec.name} (`{entry.spec.id}`), "
               f"support `{entry.spec.support}`")
    if n is None:
        out.append("- Node: demo (no hardware)")
    else:
        out.append(f"- Node: {n.vid:04x}:{n.pid:04x}, interface {n.interface}, usages "
                   f"{[f'{p:04x}:{u:04x}' for p, u in n.usages]}, product {n.product!r}")
    try:
        config = session.connect(entry)
    except Exception as exc:                    # report what went wrong, don't hide it
        out += ["- Read: **failed**", "", "```", f"{type(exc).__name__}: {exc}", "```"]
        print("\n".join(out))
        return 1
    try:
        out += ["- Read: ok", "", "Please check that this matches the mouse's current "
                "settings (as the vendor software shows them):", "", "```"]
        out += _summary(entry.spec, config)
        out += ["```"]
    finally:
        session.disconnect()
    print("\n".join(out))
    return 0


def cmd_apply(args) -> int:
    session = MouseSession()
    entry = _pick(session, args.device)
    session.connect(entry)
    try:
        session.import_config(Path(args.file))
        changes = session.changes()
        if not changes:
            print("Nothing to change.")
            return 0
        for change in changes:
            print("change:", change.describe(entry.spec))
        if args.dry_run:
            for step in session.plan():
                print("  ", step.describe())
            return 0
        try:
            session.commit(lambda i, n, label: print(f"[{i + 1}/{n}] {label}"))
        except WriteBlocked as exc:
            from .verification import write_block_reason
            print(f"Not written: {exc}", file=sys.stderr)
            if not write_block_reason(entry.spec):
                print("Enable it with: python3 -m qindamouse.cli "
                      f"experimental {entry.spec.id} on", file=sys.stderr)
            return 2
        print("Written.")
    finally:
        session.disconnect()
    return 0


def cmd_backup(args) -> int:
    session = MouseSession()
    entry = _pick(session, args.device)
    session.connect(entry)
    try:
        print(session.save_backup())
    finally:
        session.disconnect()
    return 0


def cmd_experimental(args) -> int:
    registry.spec(args.device_id)
    MouseSession().set_experimental(args.device_id, args.state == "on")
    print(f"experimental writes for {args.device_id}: {args.state}")
    return 0


def cmd_parity(args) -> int:
    """What each model's Windows software does that QindaMouse cannot yet."""
    from . import parity
    specs = registry.load_specs()
    if args.id:
        if args.id not in specs:
            print(f"error: no spec {args.id!r}", file=sys.stderr)
            return 1
        specs = {args.id: specs[args.id]}
    worst = 0
    for spec in sorted(specs.values(), key=lambda s: s.id):
        missing = parity.gaps(spec)
        if missing is None:
            print(f"{spec.id}: not audited")
            worst = max(worst, 1)
        elif missing:
            print(f"{spec.id}: missing " + ", ".join(parity.label(spec, f) for f in missing))
            worst = max(worst, 1)
        else:
            print(f"{spec.id}: full parity ({len(spec.windows)} features)")
    return worst


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="qindamouse-cli", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("nodes").set_defaults(fn=cmd_nodes)
    p = sub.add_parser("list")
    p.add_argument("--demo", action="store_true", help="include every spec as a demo device")
    p.set_defaults(fn=cmd_list)
    for name, fn in (("read", cmd_read), ("report", cmd_report), ("backup", cmd_backup)):
        p = sub.add_parser(name)
        p.add_argument("-d", "--device", help="device id, or demo:<id>")
        if name == "read":
            p.add_argument("--json", action="store_true")
        p.set_defaults(fn=fn)
    p = sub.add_parser("apply")
    p.add_argument("file")
    p.add_argument("-d", "--device")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(fn=cmd_apply)
    p = sub.add_parser("experimental")
    p.add_argument("device_id")
    p.add_argument("state", choices=("on", "off"))
    p.set_defaults(fn=cmd_experimental)
    p = sub.add_parser("parity")
    p.add_argument("id", nargs="?", help="one device id (default: every spec)")
    p.set_defaults(fn=cmd_parity)
    args = parser.parse_args(argv)
    try:
        return args.fn(args)
    except (SessionError, OSError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
