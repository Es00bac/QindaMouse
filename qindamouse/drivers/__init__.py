"""Bundled drivers; importing this package registers them.

Each chip family is one module. Drivers use only the standard library and
``self.transport``; they never import hidapi, pyusb or a D-Bus binding.
"""
from . import areson, demo, holtek  # noqa: F401
