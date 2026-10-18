"""Refresh packaged udev rules for attached supported mice after an upgrade.

Run by the Portage post-install hook as root. Hotplug itself remains udev's
job. No USB reset, unbind, device settings, manual chmod or world access.
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess

from . import registry


def refresh_commands(sys_root=Path('/sys'), *, input_service=False):
    supported={(u.vid,u.pid) for s in registry.load_specs().values() for u in s.usb}
    usb=sys_root/'bus/usb/devices'
    commands=[]
    for entry in sorted(usb.iterdir()) if usb.is_dir() else ():
        try:
            ids=tuple(int((entry/name).read_text().strip(),16) for name in ('idVendor','idProduct'))
        except (OSError,ValueError):continue
        if ids not in supported or ids in registry.BOOTLOADERS:continue
        parent=str(entry.resolve())
        base=['udevadm','trigger','--action=change','--settle']
        commands.append([*base,parent])
        commands.append([*base,'--subsystem-match=hidraw','--parent-match='+parent])
        if input_service:
            commands.append([*base,'--subsystem-match=input','--parent-match='+parent])
    if input_service and (sys_root/'class/misc/uinput').exists():
        commands.append(['udevadm','trigger','--action=change','--settle',str(sys_root/'class/misc/uinput')])
    return commands


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input-service',action='store_true')
    parser.add_argument('--dry-run',action='store_true')
    args=parser.parse_args(argv)
    if not args.dry_run and os.geteuid()!=0:parser.error('udev rule refresh needs root')
    failed=False
    for command in refresh_commands(input_service=args.input_service):
        if args.dry_run:
            print(' '.join(command));continue
        try:subprocess.run(command,check=True,timeout=15)
        except (OSError,subprocess.SubprocessError) as exc:
            print(f'QindaMouse: udev access refresh failed: {exc}');failed=True
    return int(failed)


if __name__=='__main__':raise SystemExit(main())
