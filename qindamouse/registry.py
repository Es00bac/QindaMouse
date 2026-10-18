"""Device spec registry and hidraw discovery."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from .driver import HidNode
from .model import DeviceSpec, SpecError, spec_from_dict

DEVICES_DIR = Path(__file__).resolve().parent / "devices"

# AGENT-GUARD: USB ids a mouse takes on in bootloader/firmware-update mode.
# QindaMouse never matches, opens or probes these; a spec listing one fails to
# load. Talking to a bootloader can erase or brick a mouse. Add any new
# bootloader id a protocol agent finds, with its source.
BOOTLOADERS: dict[tuple[int, int], str] = {
    (0x1532, 0x110E): "Razer USB bootloader (firmware updater BLVID/BLPID)",
    (0x0C45, 0x7900): "SONiX bootloader (ROG Armoury II device list)",
    # Logitech mice: LGS 9.04.49 LCore.exe firmware table 0x1410ae510 (model, PID,
    # firmware, bootloader PID, updater), looked up by bootloader PID at 0x1402ca710.
    # The address is the entry's PID store. docs/protocols/logitech.md has the table.
    (0x046D, 0xAAB3): "Logitech G502 c07d bootloader (LGS LCore.exe 0x14002a55a)",
    (0x046D, 0xAAB4): "Logitech G402 c07e bootloader (LGS LCore.exe 0x14002a5b8)",
    (0x046D, 0xAAB5): "Logitech G302 c07f bootloader (LGS LCore.exe 0x14002a616)",
    (0x046D, 0xAAB6): "Logitech G303 c080 bootloader (LGS LCore.exe 0x14002a6cd)",
    (0x046D, 0xAABA): "Logitech G900 c081 bootloader (LGS LCore.exe 0x14002a9a8)",
    (0x046D, 0xAABF): "Logitech G502 RGB c332 bootloader (LGS LCore.exe 0x14002aa57)",
    (0x046D, 0xAAC4): "Logitech G403 wireless c082 bootloader (LGS LCore.exe 0x14002ac6f)",
    (0x046D, 0xAAC6): "Logitech G403 c083 bootloader (LGS LCore.exe 0x14002ad1e)",
    (0x046D, 0xAAC7): "Logitech G203 c084 bootloader (LGS LCore.exe 0x14002ae82)",
    (0x046D, 0xAAC9): "Logitech G Pro c085 bootloader (LGS LCore.exe 0x14002ac16)",
    (0x046D, 0xAAD8): "Logitech G903 c086/4067 bootloader (LGS LCore.exe 0x14002b1fb)",
    (0x046D, 0xAADF): "Logitech PRO Wireless c088/4079 bootloader (LGS LCore.exe 0x14002b3af)",
    (0x046D, 0xAAE6): "Logitech G502 HERO c08b bootloader (LGS LCore.exe 0x14002b4ba)",
    (0x046D, 0xAAE7): "Logitech PRO HERO c08c bootloader (LGS LCore.exe 0x14002b461)",
    (0x046D, 0xAAF0): "Logitech MX518 c08e bootloader (LGS LCore.exe 0x14002b513)",
    (0x046D, 0xAABE): "Logitech DFU id the G403 updater waits for (G403Update.exe 0x412880)",
    # Logitech firmware-update modes from G HUB's device database (core depot
    # data/devices/devices_0001/0002.json, decrypted devices_0004/0016.json and
    # receivers_*.json): the extra "modes" interface of each model or receiver.
    (0x046D, 0xAAF7): "Logitech G903 LIGHTSPEED (HERO) c091/4087 DFU (G HUB devices_0001 g903_hero)",
    (0x046D, 0xAAFD): "Logitech G203 LIGHTSYNC c092 DFU (G HUB devices_0001 g203_lightsync)",
    (0x046D, 0xAB28): "Logitech G102 LIGHTSYNC c09d DFU (G HUB devices_0001 g203_lightsync)",
    (0x046D, 0xAAF2): "Logitech G403 HERO c08f DFU (G HUB devices_0002 g403_hero)",
    (0x046D, 0xAAEF): "Logitech G502 LIGHTSPEED c08d/407f DFU (G HUB devices_0002 g502_wireless)",
    (0x046D, 0xAAF6): "Logitech G703 LIGHTSPEED (HERO) c090/4086 DFU (G HUB devices_0002 g703_hero)",
    (0x046D, 0xAB00): "Logitech PRO X SUPERLIGHT c094/4093 DFU (G HUB devices_0001 pro_x_wireless_mouse)",
    (0x046D, 0xAB0B): "Logitech G502 X PLUS c095/4099 DFU (G HUB devices_0004 g502x_plus)",
    (0x046D, 0xAB12): "Logitech G502 X LIGHTSPEED c098/409f DFU (G HUB devices_0004 g502x_lightspeed)",
    (0x046D, 0xAB1C): "Logitech PRO X SUPERLIGHT 2 c09b/40a9 DFU (G HUB devices_0016)",
    (0x046D, 0xAACA): "Logitech POWERPLAY receiver c53a DFU (G HUB receivers_0001 c53a)",
    (0x046D, 0xAB30): "Logitech G304/G305 receiver c53f DFU (G HUB receivers_0001 c53f)",
    (0x046D, 0xAB06): "Logitech LIGHTSPEED receiver c547 DFU (G HUB receivers_0001 c547)",
    (0x046D, 0xAB24): "Logitech PRO LIGHTSPEED receiver c54d DFU (G HUB receivers_0002 c54d)",
    (0x046D, 0xAAFC): "Logitech LIGHTSPEED receiver c543 DFU (G HUB receivers_0004 c543)",
    (0x0603, 0x1021): "Sinowealth update mode (Glorious Model O FM 1-0-9 updater, 0x48cb3a)",
    # ASUS ROG/TUF (ROG Armoury II 3.00.44 Mouse/<model>/config.ini "Bootloader" ids,
    # Define.BOOTLOADER_*PID in the model modules, firmware image device descriptors).
    # A Spatha in its bootloader keeps 181c/1824 and reports bcdDevice 0xD000; the
    # asus-rog driver refuses such a node.
    (0x0B05, 0x1850): "ROG Gladius II bootloader (config.ini; P502_BL hex descriptor)",
    (0x0B05, 0x1851): "ROG Pugio bootloader (config.ini; P503_BL hex descriptor)",
    (0x0B05, 0x187C): "ROG Gladius II Origin bootloader (config.ini; P504_BL hex)",
    (0x0B05, 0x18B2): "ROG Gladius II Origin COD bootloader (config.ini)",
    (0x0B05, 0x18CE): "ROG Gladius II Origin PNK LTD bootloader (config.ini)",
    (0x0B05, 0x18DE): "ROG Gladius II Core bootloader (config.ini)",
    (0x0B05, 0x189F): "ROG Gladius II Wireless bootloader (config.ini)",
    (0x0B05, 0x18A1): "ROG Gladius II Wireless receiver bootloader (Define)",
    (0x0B05, 0x1907): "ROG Pugio II bootloader (config.ini)",
    (0x0B05, 0x1909): "ROG Pugio II receiver bootloader (Define; P705 dongle image)",
    (0x0B05, 0x18E2): "ROG Strix Impact II bootloader (config.ini)",
    (0x0B05, 0x18B5): "ROG Strix Carry bootloader (config.ini)",
    (0x0B05, 0x18E4): "ROG Chakram bootloader (config.ini)",
    (0x0B05, 0x18E6): "ROG Chakram receiver bootloader (config.ini; P704 dongle image)",
    (0x0B05, 0x1911): "TUF Gaming M3 bootloader (config.ini)",
    (0x0B05, 0x189A): "TUF Gaming M5 bootloader (Define; SM9320 image descriptor)",
    (0x04D9, 0x8022): "Holtek USB ISP bootloader (Holtek ISPDLL ConnectToBootloader, "
                      "Sharkoon SGM1 and Havit MS735 firmware updaters)",
    # Beken BK3633: the M.M.O. 7+ "Ver1.22 Upgrade" Update.exe sends feature 10 08 00..
    # (0x403073) and then drives the mouse as a745:0033 (0x4030c5); docs/protocols/beken.md.
    (0xA745, 0x0033): "Beken BK3633 bootloader (M.M.O. 7+ Update.exe 0x4030c5)",
}
# CompX mice in firmware-recovery mode (usage page ff02): ATK HUB 3.2.28
# static/filter-B6RHekbD.js CompxRecoveryFilter, the boot filters of its upgrade dialog.
BOOTLOADERS.update({(0x3554, pid): "CompX firmware recovery (ATK HUB CompxRecoveryFilter)"
                    for pid in (0xF2FF, 0xF400, 0xF401, 0xF402, 0xF403, 0xF404, 0xF405, 0xF406,
                                0xF408, 0xF40A, 0xF40C, 0xF40D, 0xF40E, 0xF40F, 0xF410)})


@lru_cache(maxsize=None)
def load_specs(directory: Path = DEVICES_DIR) -> dict[str, DeviceSpec]:
    specs: dict[str, DeviceSpec] = {}
    for path in sorted(directory.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SpecError(f"{path.name}: {exc}") from None
        spec = spec_from_dict(data)
        if spec.id != path.stem:
            raise SpecError(f"{path.name}: id {spec.id!r} does not match the file name")
        for usb in spec.usb:
            if (usb.vid, usb.pid) in BOOTLOADERS:
                raise SpecError(f"{path.name}: {usb.vid:04x}:{usb.pid:04x} is a bootloader "
                                f"({BOOTLOADERS[(usb.vid, usb.pid)]}); never match it")
        specs[spec.id] = spec
    return specs


def spec(device_id: str) -> DeviceSpec:
    try:
        return load_specs()[device_id]
    except KeyError:
        raise SpecError(f"unknown device {device_id!r}") from None


def enumerate_nodes() -> list[HidNode]:
    """Every hidraw interface the kernel exposes, read from sysfs."""
    from .hidraw import enumerate_hidraw
    nodes = []
    for info in enumerate_hidraw():
        page, usage = info.usages[0] if info.usages else (None, None)
        nodes.append(HidNode(
            path=info.path, vid=info.vid, pid=info.pid, interface=info.interface,
            usage_page=page, usage=usage, product=info.product,
            manufacturer=info.manufacturer, serial=info.serial,
            bus=info.bus, usages=info.usages, report_ids=info.report_ids,
            release=info.release, report_descriptor=info.report_descriptor,
            physical_id=info.physical_id,connection_id=info.connection_id))
    return nodes


def connection_signature(nodes=None) -> tuple:
    """Topology, connection generation and access, including late udev ACLs.

    A receiver can change its paired mouse without changing this signature;
    callers must also refresh receiver discovery periodically.
    """
    import os
    from hashlib import sha256
    rows=[]
    for node in enumerate_nodes() if nodes is None else nodes:
        try:
            stat=os.stat(node.path)
            access=(stat.st_ino,stat.st_rdev,stat.st_mode,stat.st_ctime_ns,
                    os.access(node.path,os.R_OK|os.W_OK))
        except OSError as exc:
            access=(0,0,0,0,exc.errno)
        rows.append((node.path,node.vid,node.pid,node.interface,node.physical_id,
                     node.connection_id,node.release,sha256(node.report_descriptor).digest(),access))
    return tuple(sorted(rows,key=lambda row:row[0]))


def match(nodes: list[HidNode] | None = None,
          specs: dict[str, DeviceSpec] | None = None,
          opener=None) -> list[tuple[DeviceSpec, HidNode]]:
    """Pair connected nodes with specs: one entry per (device, config interface).

    A spec's ``usb`` entries name the configuration interface; when several
    nodes of one physical mouse match, the first match in ``usb`` order wins.

    A ``receiver`` usb entry names a wireless receiver that several models
    share. The specs matched through one receiver node are grouped by family
    and that family's ``Driver.probe`` says which of them are paired to it;
    ``opener(node)`` returns the transport it asks through (default: the
    hidraw node). A receiver that cannot be opened or answered keeps all of
    its candidates, so connecting reports the real problem.

    Rebrands can share one controller's USB ids: a spec whose entry names the
    node's ``product`` string outranks specs that match the same mouse by ids
    only.
    """
    nodes = enumerate_nodes() if nodes is None else nodes
    nodes = [n for n in nodes if (n.vid, n.pid) not in BOOTLOADERS]
    specs = load_specs() if specs is None else specs
    found: list[tuple[DeviceSpec, HidNode]] = []
    receivers: dict[tuple[bytes, str], tuple[HidNode, list[DeviceSpec]]] = {}
    named: set[tuple[str, bytes]] = set()      # (spec id, node path) matched by product
    claimed: set[tuple[str, int, int, str]] = set()
    for s in specs.values():
        for want in s.usb:
            ordered=nodes if want.preferred_interface is None else sorted(
                nodes,key=lambda node:node.interface!=want.preferred_interface)
            for node in ordered:
                key = (s.id, *node.physical_key)
                if key in claimed or not want.matches(node):
                    continue
                claimed.add(key)
                if want.product:
                    named.add((s.id, node.path))
                if want.receiver:
                    receivers.setdefault((node.path, s.family), (node, []))[1].append(s)
                else:
                    found.append((s, node))
    for (_, family), (node, candidates) in receivers.items():
        found += [(s, node) for s in probe(node, family, candidates, opener)]
    mice = {n.physical_key for s, n in found if (s.id, n.path) in named}
    return [(s, n) for s, n in found
            if (s.id, n.path) in named or n.physical_key not in mice]


# AGENT-NOTE: discovery runs on every rescan (hotplug, CLI, the Holtek driver's
# reconnect); a short-lived cache keeps receivers from being queried each time
# while a mouse paired a moment later still appears on the next refresh.
PROBE_TTL_S = 5.0
_probe_cache: dict[tuple, tuple[float, tuple[str, ...]]] = {}


def probe(node: HidNode, family: str, candidates: list[DeviceSpec],
          opener=None) -> list[DeviceSpec]:
    """``candidates`` (one family, one receiver node) that its driver confirms."""
    # Keep pending candidates visible without opening an unverified collection.
    # This must precede both the cache and opener: family open() is not used here.
    if any(s.driver.get("hardware_transport_pending") for s in candidates):
        return list(candidates)
    import time
    from .driver import DriverError, NotSupported, driver_class
    from .transport import HidTransport, TransportError
    try:
        cls = driver_class(family)
    except NotSupported:
        return list(candidates)
    key = (node.path, node.physical_key,node.connection_id,node.report_descriptor, family,
           tuple(sorted(s.id for s in candidates)))
    now=time.monotonic()
    for expired in [k for k,(saved,_) in _probe_cache.items() if now-saved>=PROBE_TTL_S]:
        _probe_cache.pop(expired,None)
    cached = _probe_cache.get(key)
    if opener is None and cached:
        return [s for s in candidates if s.id in cached[1]]
    transport = opener(node) if opener else HidTransport(node.path)
    from contextlib import nullcontext
    try:
        with getattr(transport,'transaction',nullcontext)():
            try:
                transport.open()
                present = cls.probe(node, transport, list(candidates))
            finally:
                transport.close()
    except (TransportError, DriverError, OSError):
        return list(candidates)
    ids = tuple(s.id for s in present)
    if opener is None:
        _probe_cache[key] = (time.monotonic(), ids)
    return [s for s in candidates if s.id in ids]
