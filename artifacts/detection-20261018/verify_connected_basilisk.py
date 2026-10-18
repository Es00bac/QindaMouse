"""Check the installed Basilisk driver as a normal user, GET commands only.

Run outside the checkout with PYTHONPATH=/usr/share/qindamouse. User bindings
and serial data are deliberately absent from the verification record.
"""
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import subprocess

from qindamouse import registry
from qindamouse.driver import driver_class
from qindamouse.transport import HidTransport


class ReadOnly(HidTransport):
    def __init__(self,path):
        super().__init__(path);self.commands=[]

    def send_feature(self,data):
        assert data[8]&0x80,'configuration writes are disabled during verification'
        self.commands.append(f'{int.from_bytes(data[7:9],"big"):04x}')
        return super().send_feature(data)


assert os.geteuid()!=0,'run this check without sudo'
assert registry.__file__.startswith('/usr/share/qindamouse/')
spec=registry.spec('razer-basilisk-v3')
found=[(s,n) for s,n in registry.match() if s.id==spec.id]
assert len(found)==1,'one attached Basilisk V3 is required for this physical read check'
_,node=found[0]
assert os.access(node.path,os.R_OK|os.W_OK),'packaged udev access is not active'
transport=ReadOnly(node.path)
driver=driver_class(spec.family)(spec,transport,node=node)
try:
    driver.open();config=driver.read();status=driver.status()
    report={'time_utc':datetime.now(timezone.utc).isoformat(),
        'installed_version':subprocess.check_output(['portageq','match','/','app-misc/qindamouse'],text=True).strip(),
        'unprivileged':True,'module':registry.__file__,'model':spec.id,
        'usb':f'{node.vid:04x}:{node.pid:04x}','configuration_node':os.fsdecode(node.path),
        'interface':node.interface,'connection_generation':node.connection_id,
        'access_read_write':True,'firmware':config.info['firmware'],
        'live_dpi':status['dpi'],'polling_hz':config.profile().polling,
        'stages':[{'x':stage.x,'y':stage.y} for stage in config.profile().dpi.stages],
        'bindings_read':len(config.profile().buttons),
        'wheel_settings_read':list(config.profile().settings),
        'get_commands':transport.commands,'configuration_writes':0}
    Path(__file__).with_name('installed-device-read.json').write_text(json.dumps(report,indent=2)+'\n')
    print({k:v for k,v in report.items() if k not in ('get_commands','stages')})
finally:
    driver.close()
