"""Exact Synapse 4 client and captured read replies; no physical writes."""
from copy import deepcopy
from dataclasses import replace
from functools import reduce
import json
from operator import xor
from pathlib import Path
import unittest

from qindamouse import actions as act,registry
from qindamouse.driver import DriverError,HidNode,NotSupported,WriteStep
from qindamouse.drivers.razer import _report
from qindamouse.drivers.razer_protocol25 import RazerProtocol25Driver
from qindamouse.model import DpiConfig,DpiStage
from qindamouse.transport import RecordingTransport

FIXTURES=Path(__file__).parent/'fixtures/razer-basilisk-v3'
SPEC=registry.spec('razer-basilisk-v3')
NODE=HidNode(b'/dev/synthetic',0x1532,0x0099,interface=3,
    report_descriptor=bytes.fromhex('050c0901a1010600ff0902150025017508955ab101c0'))


class Firmware:
    """Independent byte-addressed device state; accepts only audited commands."""
    def __init__(self):
        capture=json.loads((FIXTURES/'live-read.json').read_text())
        self.table=bytearray.fromhex(capture['dpi_stages'])
        self.current=bytes.fromhex(capture['current_dpi'])
        self.table[8:10]=b'\x12\x34'  # opaque Z survives edits
        self.profile=1;self.polling=1;self.settings={0x0294:0,0x0296:0,0x0297:0}
        self.bindings={};self.request=None;self.writes=[];self.stale=False;self.busy=False
        self.damage=lambda r:r

    def __call__(self,op,arg,length):
        if op=='feature':
            assert len(arg)==91 and arg[89]==reduce(xor,arg[3:89],0)
            self.request=bytes(arg);size=int.from_bytes(arg[5:7],'big')
            command=int.from_bytes(arg[7:9],'big');body=bytes(arg[9:9+size])
            if command==0x0005:self.polling=body[0]
            elif command==0x0406:self.table[:len(body)]=body
            elif command==0x0405:self.current=body
            elif command==0x020c:self.bindings[body[:3]]=body
            elif command in (0x0214,0x0216,0x0217):self.settings[command|0x80]=body[1]
            elif command not in (0x0081,0x0085,0x0485,0x0486,0x0584,0x028c,0x0294,0x0296,0x0297):
                raise AssertionError(f'Unexpected command {command:04x}')
            if command in (0x0005,0x0406,0x0405,0x020c,0x0214,0x0216,0x0217):self.writes.append(self.request)
        elif op=='get-feature':
            request=self.request;cmd=int.from_bytes(request[7:9],'big');prefix=request[9:12]
            if cmd==0x0081:payload=b'\1\2'
            elif cmd==0x0085:payload=bytes((self.polling,))
            elif cmd==0x0485:payload=self.current
            elif cmd==0x0486:payload=bytes(self.table)
            elif cmd==0x0584:payload=bytes((self.profile,))
            elif cmd==0x028c:
                payload=self.bindings.get(prefix,prefix+bytes((2,2,0,4,0,0,0)))
                if prefix[1]==52:payload=prefix+b'\x03\x03\xaa\xbb\x01\0\0'  # opaque macro record
                payload=payload[:2]+b'\0'+payload[3:]  # firmware 1.2 mode-zero quirk
            elif cmd in self.settings:payload=bytes((1,self.settings[cmd]))
            else:payload=b''                  # status-only setter acknowledgement
            reply=bytearray(91);reply[1]=1 if self.busy else 2;reply[2]=request[2]
            reply[5:7]=len(payload).to_bytes(2,'big');reply[7:9]=request[7:9]
            reply[9:9+len(payload)]=payload
            if self.stale:reply[2]=0;self.stale=False
            reply[89]=reduce(xor,reply[3:89],0)
            return self.damage(reply)
        return b''


def connected():
    fw=Firmware();transport=RecordingTransport(fw)
    driver=RazerProtocol25Driver(SPEC,transport,node=NODE)
    return fw,transport,driver,driver.read()


class BasiliskTests(unittest.TestCase):
    def test_selects_configuration_feature_not_mouse_keyboard_or_pro(self):
        nodes=[replace(NODE,path=f'/dev/synthetic{i}'.encode(),interface=i,
                       report_descriptor=b'\x75\x08\x95\x08\x81\x02') for i in range(3)]+[NODE]
        self.assertEqual(registry.match(nodes,specs={SPEC.id:SPEC}),[(SPEC,NODE)])
        for wrong in [replace(NODE,pid=0x00aa),replace(NODE,report_descriptor=b''),replace(NODE,report_descriptor=b'\x75')]:
            self.assertEqual(registry.match([wrong],{SPEC.id:SPEC}),[])
            d=RazerProtocol25Driver(SPEC,RecordingTransport(),node=wrong)
            with self.assertRaises(NotSupported):d.open()
            self.assertEqual(d.transport.sent,[])

    def test_reads_captured_sensor_state_both_layers_and_wheel_without_writes(self):
        fw,t,d,c=connected()
        self.assertEqual(c.info['firmware'],'1.2');self.assertEqual(c.profile().polling,1000)
        self.assertEqual([s.x for s in c.profile().dpi.stages],[400,800,1600,3200,6400])
        self.assertEqual(c.profile().dpi.active,2);self.assertEqual(len(c.profile().buttons),26)
        self.assertEqual(c.profile().buttons['tilt-left'],{'kind':'preserve'})
        self.assertEqual(bytes.fromhex(c.info['_razer_bindings']['sniper@hypershift'])[2],1)
        self.assertEqual(d.plan(c,c.copy()),[]);self.assertEqual(fw.writes,[])
        self.assertEqual(d.status(),{'dpi':1600});self.assertEqual(fw.writes,[])
        self.assertFalse(d.backup()['restore_supported'])
        from qindamouse.session import DeviceEntry
        from qindamouse.ui.present import device_map
        rows=device_map(DeviceEntry(SPEC,NODE),c,False,True)['info']
        self.assertFalse(any(str(row['key']).startswith('_') for row in rows))
        self.assertNotIn(c.info['_razer_dpi_table'],str(rows))
        from qindamouse.cli import _summary
        self.assertNotIn(c.info['_razer_dpi_table'],'\n'.join(_summary(SPEC,c)))

    def test_original_vendor_framer_matches_full_wire_buffers(self):
        for path in FIXTURES.glob('*.json'):
            fixture=json.loads(path.read_text())
            if 'oracle' not in fixture:continue
            self.assertEqual(fixture['oracle']['kind'],'vendor-js-framer')
            fw=Firmware();t=RecordingTransport(fw);d=RazerProtocol25Driver(SPEC,t,node=NODE)
            report=_report(fixture['command'],bytes.fromhex(fixture['payload']))
            d._exchange(report)
            self.assertEqual(next(data for op,data in t.sent if op=='feature').hex(),fixture['report'],path.name)

    def test_writes_roundtrip_xy_polling_layers_and_wheel_preserving_unknown_records(self):
        fw,t,d,old=connected();changed=old.copy()
        changed.profile().dpi.stages[1]=DpiStage(1800,2000)
        changed.profile().dpi.active=1;changed.profile().polling=500
        changed.profile().buttons['sniper@hypershift']=act.make('key',usage=5,mods=3)
        changed.profile().settings.update({'wheel-mode':1,'smart-reel':True,'scroll-acceleration':True})
        before=deepcopy(old.info['_razer_bindings']);d.write(old,changed)
        actual=d.read()
        self.assertEqual(actual.profile().dpi.stages[1],DpiStage(1800,2000))
        self.assertEqual(actual.profile().polling,500)
        self.assertEqual(actual.profile().buttons['sniper@hypershift'],act.make('key',usage=5,mods=3))
        self.assertEqual(fw.table[8:10],b'\x12\x34')
        for key,raw in before.items():
            if key!='sniper@hypershift':self.assertEqual(actual.info['_razer_bindings'][key],raw,key)
        self.assertEqual(changed.info,actual.info)
        self.assertEqual(d.plan(actual,actual.copy()),[])
        # A subsequent apply uses the updated device snapshot.
        next_config=actual.copy();next_config.profile().polling=125;d.write(actual,next_config)
        self.assertEqual(d.read().profile().polling,125)

    def test_default_button_codec_and_supported_actions_are_canonical(self):
        fw,t,d,old=connected()
        for key in old.profile().buttons:
            changed=old.copy();changed.profile().buttons[key]={'kind':'default'}
            d.execute(d.plan(old,changed))
        self.assertTrue(fw.writes)
        for action in [act.make('key',usage=0xe4),act.make('mouse',button='forward'),
                       act.make('scroll',dir='left'),act.make('dpi',op='shift',dpi=800),
                       {'kind':'disabled'},{'kind':'double-click'},{'kind':'layer-shift'}]:
            changed=old.copy();changed.profile().buttons['back']=action
            d.execute(d.plan(old,changed))

    def test_profile_change_invalid_batch_and_unknown_commands_fail_before_writes(self):
        fw,t,d,old=connected();changed=old.copy();changed.profile().polling=500
        valid=d.plan(old,changed)
        for steps in [valid+[WriteStep('feature',_report(0x0504,b'\2'))],
                      [WriteStep('feature',_report(0x0405,b'\1\x06\x40\x06\x40\0\0'))],
                      [WriteStep('feature',valid[0].data[:-1])]]:
            with self.assertRaises(NotSupported):d.execute(steps)
            self.assertEqual(fw.writes,[])
        fw.profile=2
        with self.assertRaisesRegex(DriverError,'profile changed'):d.execute(valid)
        self.assertEqual(fw.writes,[])

    def test_bad_reply_busy_timeout_and_stale_reply_never_resend_write(self):
        for damage in [lambda r:r[:-1],lambda r:r[:89]+b'\xff\0']:
            fw,t,d,old=connected();fw.damage=damage
            changed=old.copy();changed.profile().polling=500
            with self.assertRaises(DriverError):d.execute(d.plan(old,changed))
            self.assertEqual(fw.writes,[])  # profile read fails before a setter
        fw,t,d,old=connected();fw.busy=True
        with self.assertRaises(DriverError):d._exchange(_report(0x0005,b'\2'))
        self.assertEqual(len(fw.writes),1)
        fw,t,d,old=connected();fw.stale=True
        self.assertEqual(d.status(),{'dpi':1600})
        self.assertEqual(fw.writes,[])
        ids=[data[2] for op,data in t.sent if op=='feature']
        self.assertTrue(all(a!=b for a,b in zip(ids,ids[1:])))

    def test_invalid_dpi_shapes_and_unsupported_features_never_write(self):
        fw,t,d,old=connected()
        for dpi in [DpiConfig([],0),DpiConfig([DpiStage(101)],0),DpiConfig([DpiStage(800)],2),
                    DpiConfig([DpiStage(800,27000)],0),DpiConfig([DpiStage(True)],0)]:
            changed=old.copy();changed.profile().dpi=dpi
            with self.assertRaises(NotSupported):d.plan(old,changed)
        with self.assertRaises(NotSupported):d.factory_config()
        self.assertEqual(fw.writes,[])


if __name__=='__main__':unittest.main()
