"""Receiver discovery must honor a family's transport verification lock."""
from dataclasses import replace
import unittest
from unittest.mock import patch

from qindamouse import registry
from qindamouse.driver import HidNode
from qindamouse.transport import RecordingTransport


class RegistryTransportPendingTests(unittest.TestCase):
    def test_pending_candidate_prevents_open_and_probe(self):
        real = registry.spec("logitech-g305")
        spec = replace(real, driver={**real.driver, "hardware_transport_pending": "pending test proof"})
        node = HidNode(b"synthetic", 0x046d, 0xc539)
        with patch("qindamouse.driver.driver_class") as driver_class:
            found = registry.probe(node, spec.family, [spec],
                                   opener=lambda node: self.fail("pending receiver was opened"))
        self.assertEqual(found, [spec])
        driver_class.assert_not_called()

    def test_cleared_candidate_still_uses_normal_probe(self):
        real = registry.spec("logitech-g305")
        spec = replace(real, driver={**real.driver, "hardware_transport_pending": ""})
        node = HidNode(b"synthetic", 0x046d, 0xc539)
        transport = RecordingTransport()
        with patch("qindamouse.driver.driver_class") as driver_class:
            driver_class.return_value.probe.return_value = [spec]
            found = registry.probe(node, spec.family, [spec], opener=lambda node: transport)
        self.assertEqual(found, [spec])
        driver_class.return_value.probe.assert_called_once_with(node, transport, [spec])
        self.assertFalse(transport.opened)
