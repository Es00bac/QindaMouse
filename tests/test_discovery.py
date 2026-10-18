"""Physical identity, udev races and stable-node receiver hotplug; no USB I/O."""
from dataclasses import replace
import importlib.util
import os
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock,patch

from qindamouse import registry
from qindamouse.driver import HidNode
from qindamouse.model import UsbMatch
from qindamouse.session import DeviceEntry,MouseSession
from qindamouse.transport import RecordingTransport,TransportError


class PhysicalDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.spec=registry.spec('utechsmart-venus-mmo')
        self.node=HidNode(b'/dev/hidraw2',0x04d9,0xfc55,interface=2,
                          physical_id='/usb/port-A',connection_id='1/HID-A')

    def test_identical_mice_with_empty_or_duplicate_serials_are_separate(self):
        for serial in ['', 'vendor-duplicate']:
            a=replace(self.node,serial=serial)
            b=replace(a,path=b'/dev/hidraw8',physical_id='/usb/port-B')
            self.assertEqual(registry.match([a,b],{self.spec.id:self.spec}),[(self.spec,a),(self.spec,b)])
        a=replace(self.node,physical_id='',serial='')
        b=replace(a,path=b'/dev/hidraw8')
        self.assertEqual(registry.match([a,b],{self.spec.id:self.spec}),[(self.spec,a),(self.spec,b)])

    def test_rebrand_product_ranking_is_local_to_one_physical_mouse(self):
        named=replace(self.spec,id='named',usb=(UsbMatch(0x04d9,0xfc55,interface=2,product='Brand X'),))
        a=replace(self.node,product='Brand X Mouse')
        b=replace(self.node,path=b'/dev/hidraw8',physical_id='/usb/port-B')
        matches=registry.match([a,b],{self.spec.id:self.spec,named.id:named})
        self.assertEqual({(s.id,n.physical_id) for s,n in matches},
                         {('named',a.physical_id),(self.spec.id,b.physical_id)})

    def test_missing_required_interface_or_revision_is_not_a_match(self):
        self.assertFalse(UsbMatch(0x04d9,0xfc55,interface=2).matches(replace(self.node,interface=None)))
        self.assertFalse(UsbMatch(0x04d9,0xfc55,release=(0x100,0x200)).matches(self.node))

    def test_connection_generation_and_acl_change_both_change_signature(self):
        stat=SimpleNamespace(st_ino=1,st_rdev=2,st_mode=0o20600,st_ctime_ns=3)
        with patch('os.stat',return_value=stat),patch('os.access',return_value=False):
            before=registry.connection_signature([self.node])
            unplugged=registry.connection_signature([replace(self.node,connection_id='2/HID-B')])
        with patch('os.stat',return_value=stat),patch('os.access',return_value=True):
            access=registry.connection_signature([self.node])
        self.assertNotEqual(before,unplugged)
        self.assertNotEqual(before,access)

    def test_receiver_cache_does_not_survive_reused_node_after_replug(self):
        spec=registry.spec('logitech-g305');a=replace(self.node,vid=0x046d,pid=0xc539)
        registry._probe_cache.clear();self.addCleanup(registry._probe_cache.clear)
        with patch('qindamouse.driver.driver_class') as cls,\
                patch('qindamouse.transport.HidTransport',side_effect=lambda path:RecordingTransport()),\
                patch('time.monotonic',return_value=10):
            cls.return_value.probe.side_effect=[[spec],[]]
            self.assertEqual(registry.probe(a,spec.family,[spec]),[spec])
            self.assertEqual(registry.probe(a,spec.family,[spec]),[spec])
            self.assertEqual(registry.probe(replace(a,connection_id='new'),spec.family,[spec]),[])
            self.assertEqual(cls.return_value.probe.call_count,2)

    def test_failed_driver_initialization_closes_its_transport(self):
        with tempfile.TemporaryDirectory() as tmp:
            session=MouseSession(Path(tmp)/'config',Path(tmp)/'data')
            for failed in ['open','read']:
                driver=Mock();getattr(driver,failed).side_effect=TransportError('initializing')
                with patch('qindamouse.session.driver_class',return_value=Mock(return_value=driver)):
                    with self.assertRaises(TransportError):session.connect(DeviceEntry(self.spec,self.node))
                driver.close.assert_called_once()
                self.assertIsNone(session.entry)


@unittest.skipUnless(importlib.util.find_spec('PyQt6') and importlib.util.find_spec('PyQt6.QtGui'),
                     'optional Qt GUI is not installed')
class HotplugTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
        from PyQt6.QtGui import QGuiApplication
        cls.app=QGuiApplication.instance() or QGuiApplication([])

    def setUp(self):
        from qindamouse.ui.backend import MouseBackend
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.session=MouseSession(Path(self.tmp.name)/'config',Path(self.tmp.name)/'data')
        self.backend=MouseBackend(self.session,demo_specs=[],demo_only=True)
        self.addCleanup(self.backend.shutdown)
        self.backend._demo_only=False
        self.backend._connected=Mock()
        spec=registry.spec('utechsmart-venus-mmo')
        self.entry=DeviceEntry(spec,HidNode(b'/dev/synthetic',0x04d9,0xfc55,2,
                                           physical_id='/usb/A',connection_id='first'))

    def test_receiver_pairing_appears_without_usb_topology_change(self):
        self.session.discover=Mock(side_effect=[[],[self.entry]])
        self.backend._connect_device=Mock(return_value=True)
        with patch.object(self.backend,'_signature',return_value=('stable',)),\
                patch('qindamouse.ui.backend.time.monotonic') as clock:
            clock.return_value=0;self.backend._hotplug()
            clock.return_value=6;self.backend._hotplug()
        self.backend._connect_device.assert_called_once_with(self.entry.key,automatic=True)

    def test_transient_scan_error_preserves_connected_mouse(self):
        self.session.entry=self.entry;self.backend._entries={self.entry.key:self.entry}
        self.session.discover=Mock(side_effect=OSError('temporary sysfs error'))
        self.backend.scan()
        self.assertIs(self.session.entry,self.entry)
        self.assertIn(self.entry.key,self.backend._entries)

    def test_late_permissions_retry_without_replug(self):
        self.session.discover=Mock(return_value=[self.entry])
        self.session.connect=Mock(side_effect=TransportError('permission not ready'))
        self.backend.report=Mock()
        with patch.object(self.backend,'_signature',return_value=('stable',)),\
                patch('qindamouse.ui.backend.time.monotonic') as clock:
            clock.return_value=0;self.backend._hotplug()
            clock.return_value=1;self.backend._hotplug()
            self.assertEqual(self.session.connect.call_count,1)
            clock.return_value=6;self.backend._hotplug()
        self.assertEqual(self.session.connect.call_count,2)
        self.backend.report.assert_called_once()  # repeated identical errors do not flood dialogs

    def test_reused_hidraw_path_reopens_a_new_kernel_connection(self):
        self.session.entry=self.entry;self.backend._entries={self.entry.key:self.entry}
        new=replace(self.entry,node=replace(self.entry.node,connection_id='second'))
        self.session.discover=Mock(return_value=[new]);self.backend._connect_device=Mock(return_value=True)
        self.backend.scan()
        self.assertIsNone(self.session.entry)
        self.backend._connect_device.assert_called_once_with(new.key,automatic=True)

    def test_transient_status_failure_recovers_without_reconnecting_or_losing_edits(self):
        driver=Mock();driver.status.side_effect=[TransportError('device waking'),{'dpi':1600}]
        self.session.driver=driver
        original=object();self.session.staged=original
        with patch('qindamouse.ui.backend.time.monotonic') as clock:
            clock.return_value=0;self.backend._poll_status()
            clock.return_value=1;self.backend._poll_status()
            self.assertEqual(driver.status.call_count,1)
            clock.return_value=3;self.backend._poll_status()
        self.assertEqual(self.backend.status['dpi'],1600)
        self.assertIs(self.session.staged,original)
        self.assertEqual(self.backend._status_failures,0)

    def test_onboard_profile_change_rereads_clean_state_and_preserves_staged_edits(self):
        self.session.entry=self.entry
        self.session.driver=Mock();self.session.driver.status.return_value={'configuration_changed':True,'dpi':800}
        self.backend._connect_device=Mock()
        for edits in [[],[object()]]:
            self.session.changes=Mock(return_value=edits)
            self.backend._connect_device.reset_mock()
            self.backend._poll_status()
            self.assertEqual(self.backend._connect_device.call_count,0 if edits else 1)

    def test_physical_mouse_takes_over_a_clean_demo_but_preserves_staged_edits(self):
        demo=DeviceEntry(self.entry.spec,None)
        for changes in [[],[object()]]:
            self.session.entry=demo;self.backend._entries={demo.key:demo}
            self.session.discover=Mock(return_value=[self.entry]);self.session.changes=Mock(return_value=changes)
            self.backend._connect_device=Mock(return_value=True)
            self.backend.scan()
            self.assertEqual(self.backend._connect_device.call_count,0 if changes else 1)


if __name__=='__main__':unittest.main()
