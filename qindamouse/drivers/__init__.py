"""Bundled drivers; importing this package registers them.

Each chip family is one module. Drivers use only the standard library and
``self.transport``; they never import hidapi, pyusb or a D-Bus binding.
"""
from . import (areson, asus_rog, compx, demo, hidpp, holtek, logitech_g600,  # noqa: F401
               razer, sinowealth)
