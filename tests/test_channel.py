"""Shared configuration channel arbitration and bounded USB failure behavior."""
import errno
import os
from pathlib import Path
import select
import tempfile
import unittest
from unittest.mock import Mock,patch

from qindamouse.channel import Channel
from qindamouse.driver import driver_class
from qindamouse.hidraw import HidrawDevice,HidrawError
from qindamouse.transport import HidTransport,TransportError


class ChannelTests(unittest.TestCase):
    def test_nested_transactions_and_separate_process_style_handles(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'XDG_RUNTIME_DIR':tmp}):
            first,other=Channel('one-physical-mouse'),Channel('one-physical-mouse')
            with first.transaction(.1):
                with first.transaction(.1):self.assertEqual(first.depth,2)
                with self.assertRaises(TimeoutError):
                    with other.transaction(.03):self.fail('another handle acquired an occupied channel')
                with Channel('another-mouse').transaction(.1):pass
            with other.transaction(.1):pass
            self.assertIsNone(first.fd)
            self.assertIsNone(other.fd)

    def test_exception_releases_lock_and_untrusted_directory_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'XDG_RUNTIME_DIR':tmp}):
            channel=Channel('mouse')
            with self.assertRaises(ValueError):
                with channel.transaction(.1):raise ValueError('protocol failure')
            with Channel('mouse').transaction(.1):pass
            folder=Path(tmp)/'qindamouse'/'channel-locks';folder.chmod(0o777)
            with self.assertRaises(PermissionError):
                with channel.transaction(.1):pass
            folder.chmod(0o700)

    def test_dispatcher_subclass_overrides_are_also_serialized(self):
        from qindamouse.drivers.asus_rog import Rog64Driver,SpathaDriver
        for cls in (driver_class('razer'),driver_class('logitech-hidpp'),Rog64Driver,SpathaDriver):
            for name in ('open','read','status','execute','write','backup','restore','run_operation'):
                self.assertTrue(getattr(getattr(cls,name),'_protocol_transaction',False),(cls,name))

    def test_short_writes_fail_once_and_are_not_resent(self):
        transport=HidTransport('/dev/synthetic');transport._dev=Mock()
        for name in ('send_feature','write'):
            method=getattr(transport._dev,name);method.return_value=2
            with self.assertRaisesRegex(TransportError,'short.*not retried'):
                getattr(transport,name)(b'1234')
            method.assert_called_once_with(b'1234')

    def test_busy_probe_keeps_candidates_and_does_not_open(self):
        from qindamouse import registry
        from qindamouse.driver import HidNode
        from contextlib import contextmanager
        @contextmanager
        def busy():
            raise TransportError('configuration channel busy')
            yield
        transport=Mock();transport.transaction=busy
        spec=registry.spec('logitech-g305')
        result=registry.probe(HidNode(b'/dev/synthetic',0x046d,0xc539),spec.family,[spec],lambda _:transport)
        self.assertEqual(result,[spec]);transport.open.assert_not_called()

    def test_continuous_input_drain_is_bounded(self):
        dev=HidrawDevice.__new__(HidrawDevice);dev.read=Mock(return_value=b'report')
        self.assertEqual(dev.drain(),512)
        self.assertEqual(dev.read.call_count,512)

    def test_usb_disconnect_poll_event_is_not_an_empty_timeout(self):
        dev=HidrawDevice.__new__(HidrawDevice);dev.fd=42;dev.path='/dev/synthetic'
        with patch('qindamouse.hidraw.select.poll') as poll:
            poll.return_value.poll.return_value=[(42,select.POLLHUP)]
            with self.assertRaises(HidrawError) as caught:dev.read(64,0)
        self.assertEqual(caught.exception.errno,errno.ENODEV)

    def test_packaged_rule_refresh_targets_supported_usb_parents_only(self):
        from qindamouse.usb_access import refresh_commands
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);usb=root/'bus/usb/devices';usb.mkdir(parents=True)
            for name,vid,pid in [('supported','1532','0099'),('unrelated','1234','abcd'),
                                 ('bootloader','1532','110e')]:
                parent=usb/name;parent.mkdir()
                (parent/'idVendor').write_text(vid);(parent/'idProduct').write_text(pid)
            commands=refresh_commands(root,input_service=True)
            self.assertEqual(len(commands),3)
            self.assertTrue(all('supported' in ' '.join(cmd) for cmd in commands))
            self.assertFalse(any('unrelated' in ' '.join(cmd) or 'bootloader' in ' '.join(cmd) for cmd in commands))
            self.assertTrue(all('--action=change' in cmd and '--settle' in cmd for cmd in commands))


if __name__=='__main__':unittest.main()
